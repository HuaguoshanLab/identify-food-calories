"""Real retrieval CLI: paid capture, guarded PostgreSQL replay, verification, export."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from evals.contracts import ContractError, ROOT, digest, file_hash, source_hashes
from evals.reporting import write_report
from evals.retrieval_capture import capture, load_capture
from evals.retrieval_contracts import DATASET, RetrievalLabel, load_reviewed
from evals.scoring import ranking_metrics, score, summarize


def scoring_cases(dataset):
    return [
        RetrievalLabel.model_validate(row).scoring_case() for row in dataset["cases"]
    ]


def build_report(dataset_path, capture_path, observations, binding):
    dataset = load_reviewed(dataset_path)
    captured = load_capture(capture_path, dataset_path)
    rows = []
    for case, observed in zip(scoring_cases(dataset), observations, strict=True):
        checks = score(case, observed)
        rows.append(
            {
                "case_id": case.id,
                "suite": "search",
                "case_hash": digest(case.model_dump(mode="json")),
                "observed": observed,
                "checks": checks,
                "passed": bool(checks) and all(checks.values()),
                "ranking_metrics": ranking_metrics(case, observed),
            }
        )
    channels = {}
    for channel in sorted({row["observed"]["channel"] for row in rows}):
        subset = [row for row in rows if row["observed"]["channel"] == channel]
        channels[channel] = summarize(subset)
    report = {
        "schema_version": "real-retrieval-evaluation.v1",
        "dataset_version": dataset["dataset_version"],
        "dataset_hash": file_hash(dataset_path),
        "source_hashes": source_hashes(),
        "mode": "real-retrieval-replay",
        "annotation_status": dataset["evidence"],
        "capture_hash": file_hash(capture_path),
        "started_at": datetime.now(UTC).isoformat(),
        "cases": rows,
        "summary": summarize(rows),
        "channel_breakdown": channels,
        "decision": "PASS" if all(row["passed"] for row in rows) else "FAIL",
        "index_binding": binding,
        "capture_budget": {
            key: captured[key]
            for key in (
                "max_cost_cny",
                "reserved_cost_cny",
                "http_requests",
                "price_snapshot",
            )
        },
        "evidence_scope": {
            "real_reasoning": False,
            "real_embedding_quality": True,
            "real_images": False,
            "production_index": False,
            "postgres_retrieval": True,
            "scope": "24-item reviewed reference catalog; real capture and isolated SQL replay; not online latency",
        },
    }
    report["capture_budget"]["known_cost_cny"] = str(
        sum(
            (
                Decimal(row["result"]["metadata"]["usage"]["cost_cny"])
                for row in captured["cases"]
                if row["result"]
            ),
            Decimal(0),
        )
    )
    report["evidence_hash"] = digest(report)
    return report


def verify_report(path, dataset_path, capture_path):
    report = json.loads(path.read_bytes())
    captured = load_capture(capture_path, dataset_path)
    from evals.retrieval_runtime import document_vectors, vector_manifest_hash

    binding = report["index_binding"]
    expected_plan = {
        key: value for key, value in captured["plan"].items() if key != "entries"
    }
    if (
        any(binding.get(key) != value for key, value in expected_plan.items())
        or binding.get("vector_content_sha256")
        != vector_manifest_hash(captured["plan"], document_vectors(captured))
        or set(binding.get("publication_stable_ids", {}).values())
        != {entry["stable_id"] for entry in captured["plan"]["entries"]}
        or binding.get("transaction") != "rollback-only"
        or binding.get("production_activation") is not False
    ):
        raise ContractError("retrieval report index binding mismatch")
    rebuilt = build_report(
        dataset_path,
        capture_path,
        [row["observed"] for row in report["cases"]],
        binding,
    )
    # The timestamp is provenance, not a value recomputed during deterministic re-scoring.
    rebuilt["started_at"] = report["started_at"]
    rebuilt["evidence_hash"] = digest(
        {key: value for key, value in rebuilt.items() if key != "evidence_hash"}
    )
    if report != rebuilt:
        raise ContractError("retrieval report scores, source or evidence hash mismatch")
    return report


def run(dataset_path, capture_path, output):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.core.config import Settings, validate_test_database_configuration
    from evals.retrieval_runtime import execute

    dataset = load_reviewed(dataset_path)
    captured = load_capture(capture_path, dataset_path)
    url = validate_test_database_configuration(Settings(_env_file=None))
    subprocess.run(
        [sys.executable, "scripts/run_initialized_app.py", "--prepare-only"],
        cwd=ROOT,
        check=True,
    )
    engine = create_engine(url, pool_pre_ping=True)
    sources = source_hashes()
    try:
        with engine.connect() as connection, connection.begin() as transaction:
            with Session(
                bind=connection, join_transaction_mode="create_savepoint"
            ) as session:
                observations, binding = execute(dataset, captured, session)
            transaction.rollback()
    finally:
        engine.dispose()
    if sources != source_hashes():
        raise ContractError("sources changed during retrieval replay")
    report = build_report(dataset_path, capture_path, observations, binding)
    write_report(report, output)
    return verify_report(output, dataset_path, capture_path)


def publish(path, dataset_path, capture_path, *, client_factory=None):
    report = verify_report(path, dataset_path, capture_path)
    dataset = load_reviewed(dataset_path)
    from evals.langfuse_dataset import _publish_verified

    return _publish_verified(
        SimpleNamespace(
            cases=scoring_cases(dataset),
            dataset_version=dataset["dataset_version"],
            evidence=dataset["evidence"],
        ),
        report,
        {
            "dataset_prefix": "food-agent/real-retrieval/",
            "run_prefix": "real-retrieval-replay",
            "trace_prefix": "真实检索评测",
            "description": "人工审核相关性标签；真实 DashScope Embedding + 固定24项参考目录 + 隔离 PostgreSQL 检索。不是生产活动索引或在线时延。",
        },
        client_factory=client_factory,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=["check", "capture", "run", "verify", "publish"]
    )
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--allow-paid", action="store_true")
    parser.add_argument("--publish-langfuse", action="store_true")
    parser.add_argument("--max-cost-cny", type=Decimal, default=Decimal(0))
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            from evals.retrieval_contracts import catalog_plan

            dataset = load_reviewed(args.dataset)
            print(
                json.dumps(
                    {
                        "cases": len(dataset["cases"]),
                        **{
                            key: value
                            for key, value in catalog_plan(dataset).items()
                            if key != "entries"
                        },
                    }
                )
            )
            return 0
        if args.capture is None or (
            args.command in {"run", "verify", "publish"} and args.report is None
        ):
            raise ContractError("capture and report paths are required")
        if args.command == "capture":
            result = asyncio.run(
                capture(
                    args.dataset,
                    args.capture,
                    allow_paid=args.allow_paid,
                    max_cost=args.max_cost_cny,
                )
            )
            print(
                json.dumps(
                    {key: result[key] for key in ("http_requests", "reserved_cost_cny")}
                )
            )
            return 0 if all(row["result"] is not None for row in result["cases"]) else 1
        if args.command == "publish":
            if not args.publish_langfuse:
                raise ContractError("explicit --publish-langfuse is required")
            print(
                json.dumps(
                    publish(args.report, args.dataset, args.capture), ensure_ascii=False
                )
            )
            return 0
        report = (
            run(args.dataset, args.capture, args.report)
            if args.command == "run"
            else verify_report(args.report, args.dataset, args.capture)
        )
        print(
            json.dumps(
                {"decision": report["decision"], **report["summary"]},
                ensure_ascii=False,
            )
        )
        return 0 if report["decision"] == "PASS" else 1
    except (ContractError, ValueError, KeyError, TypeError, OSError) as error:
        print(
            "Real retrieval contract error: "
            + (
                str(error) if isinstance(error, ContractError) else type(error).__name__
            ),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
