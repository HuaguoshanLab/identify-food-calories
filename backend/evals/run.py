"""Unified CLI: regression, model capture/replay, verification, comparison and export."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from evals.contracts import (
    ContractError,
    DEFAULT_DATASET,
    MODEL_DATASET,
    ROOT,
    file_hash,
    load_dataset,
    source_hashes,
)
from evals.reporting import build_report, compare, verify_report, write_report


def run(
    dataset_path: Path, output: Path, *, responses: Path | None = None
) -> dict[str, Any]:
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url
    from sqlalchemy.orm import Session, sessionmaker
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from app.core.config import Settings, validate_test_database_configuration
    from evals.runtime import execute_meal, execute_vision

    dataset_hash = file_hash(dataset_path)
    responses_hash = file_hash(responses) if responses else None
    dataset = load_dataset(dataset_path)
    if (dataset.evidence == "synthetic") != (responses is None):
        raise ContractError(
            "model evaluation requires captured real responses; fake regression requires synthetic cases"
        )
    providers = {}
    if responses is not None:
        from evals.model_capture import replay_providers

        providers = replay_providers(responses, dataset_path)
    sources = source_hashes()
    url = validate_test_database_configuration(Settings(_env_file=None))
    subprocess.run(
        [sys.executable, "scripts/run_initialized_app.py", "--prepare-only"],
        cwd=ROOT,
        check=True,
    )
    engine = create_engine(url, pool_pre_ping=True)
    factory = sessionmaker(engine, expire_on_commit=False)
    observations = {}
    try:
        if any(c.suite == "search" for c in dataset.cases):
            from evals.food_search.evaluate import build_release

            with engine.connect() as conn, conn.begin() as transaction:
                with Session(
                    bind=conn, join_transaction_mode="create_savepoint"
                ) as session:
                    search = build_release(session=session)
                transaction.rollback()
            for row in search["cases"]:
                direct = row["graph_semantics"]["direct"]
                ranking = (
                    [direct["selected_id"]]
                    if direct["selected_id"]
                    else direct["candidate_ids"]
                )
                observations[row["case_id"]] = {
                    "assertions": row["assertions"],
                    "ranking": ranking,
                    "graph_semantics": row["graph_semantics"],
                }
        conninfo = (
            make_url(url)
            .set(drivername="postgresql")
            .render_as_string(hide_password=False)
        )

        async def execute() -> None:
            serde = JsonPlusSerializer(
                pickle_fallback=False, allowed_msgpack_modules=None
            )
            async with AsyncPostgresSaver.from_conn_string(
                conninfo, serde=serde
            ) as saver:
                for case in dataset.cases:
                    if case.suite == "search":
                        continue
                    try:
                        if case.suite == "meal":
                            result = await execute_meal(
                                case,
                                factory=factory,
                                saver=saver,
                                provider=providers.get(case.id),
                            )
                        else:
                            result = await execute_vision(case, factory=factory)
                        observations[case.id] = result
                    except Exception as error:
                        # Provider/DB bodies can contain sensitive data. Retain only the class.
                        observations[case.id] = {
                            "execution_error": type(error).__name__
                        }

        asyncio.run(execute())
    finally:
        engine.dispose()
    if (
        source_hashes() != sources
        or file_hash(dataset_path) != dataset_hash
        or (responses is not None and file_hash(responses) != responses_hash)
    ):
        raise ContractError("evaluation inputs changed during execution")
    report = build_report(
        dataset,
        dataset_path,
        [observations[c.id] for c in dataset.cases],
        mode="model-replay" if responses else "fake",
        sources=sources,
        capture_hash=responses_hash,
    )
    write_report(report, output)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ["run", "verify", "compare", "publish", "check"]:
        p = sub.add_parser(name)
        p.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
        if name != "check":
            p.add_argument("--report", type=Path, required=True)
        if name == "run":
            p.add_argument("--responses", type=Path)
        if name == "compare":
            p.add_argument("--baseline", type=Path, required=True)
        if name == "publish":
            p.add_argument("--publish-langfuse", action="store_true")
            p.add_argument(
                "--as-dataset",
                action="store_true",
                help="Import verified Fake regression or independently reviewed real-text replay into separate datasets",
            )
    p = sub.add_parser("capture")
    p.add_argument("--dataset", type=Path, default=MODEL_DATASET)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--allow-paid", action="store_true")
    p.add_argument("--max-requests", type=int, required=True)
    p.add_argument("--max-cost-usd", type=Decimal, required=True)
    p = sub.add_parser("acceptance")
    p.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    p.add_argument("--model-dataset", type=Path, default=MODEL_DATASET)
    p.add_argument("--regression", type=Path, required=True)
    p.add_argument("--model", type=Path, required=True)
    p.add_argument(
        "--scope", choices=["text-agent", "full-agent"], default="full-agent"
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "acceptance":
            from evals.acceptance import acceptance

            result = acceptance(
                regression=args.regression,
                model=args.model,
                model_dataset=args.model_dataset,
                dataset=args.dataset,
                scope=args.scope,
            )
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result["decision"] == "PASS" else 1
        if args.command == "check":
            dataset = load_dataset(args.dataset)
            print(
                json.dumps(
                    {"dataset": dataset.dataset_version, "cases": len(dataset.cases)}
                )
            )
            return 0
        if args.command == "capture":
            from evals.model_capture import capture

            result = asyncio.run(
                capture(
                    args.dataset,
                    args.output,
                    allow_paid=args.allow_paid,
                    max_requests=args.max_requests,
                    max_cost=args.max_cost_usd,
                )
            )
            print(
                json.dumps(
                    {
                        "captured": len(result["cases"]),
                        "http_requests": result["http_requests"],
                    }
                )
            )
            return 0 if all(r["result"] is not None for r in result["cases"]) else 1
        if args.command == "run":
            report = run(args.dataset, args.report, responses=args.responses)
        else:
            report = verify_report(args.report, args.dataset)
        if args.command == "compare":
            baseline = verify_report(args.baseline, args.dataset, current_source=False)
            result = compare(baseline, report)
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result["decision"] == "PASS" else 1
        if args.command == "publish":
            if not args.publish_langfuse:
                raise ContractError("--publish-langfuse is required")
            if args.as_dataset:
                from evals.langfuse_dataset import publish_dataset

                result = publish_dataset(args.report, args.dataset)
                print(json.dumps(result, ensure_ascii=False))
            else:
                from evals.langfuse_export import publish

                publish(report, dataset=load_dataset(args.dataset))
        print(
            json.dumps(
                {"decision": report["decision"], **report["summary"]},
                ensure_ascii=False,
            )
        )
        return 0 if report["decision"] == "PASS" else 1
    except (
        ContractError,
        ValueError,
        KeyError,
        TypeError,
        OSError,
        ValidationError,
    ) as error:
        print(
            "Evaluation contract error: "
            + (
                str(error) if isinstance(error, ContractError) else type(error).__name__
            ),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
