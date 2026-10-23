"""Recompute every judgment; bind reports to dataset and implementation bytes."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.contracts import (
    ContractError,
    Dataset,
    digest,
    file_hash,
    load_dataset,
    source_hashes,
)
from evals.scoring import ranking_metrics, score, summarize

VERSION = "agent-evaluator.v3"


def build_report(
    dataset: Dataset,
    path: Path,
    observations: list[dict[str, Any]],
    *,
    mode: str,
    sources: dict[str, str],
    capture_hash: str | None = None,
) -> dict[str, Any]:
    rows = []
    for case, observed in zip(dataset.cases, observations, strict=True):
        checks = score(case, observed, live=mode == "model-replay")
        rows.append(
            {
                "case_id": case.id,
                "suite": case.suite,
                "case_hash": digest(case.model_dump(mode="json")),
                "observed": observed,
                "checks": checks,
                "passed": bool(checks) and all(checks.values()),
                "ranking_metrics": ranking_metrics(case, observed),
            }
        )
    report = dict(
        schema_version=VERSION,
        dataset_version=dataset.dataset_version,
        dataset_hash=file_hash(path),
        source_hashes=sources,
        mode=mode,
        annotation_status=dataset.evidence,
        capture_hash=capture_hash,
        started_at=datetime.now(UTC).isoformat(),
        cases=rows,
        summary=summarize(rows),
        decision="PASS" if all(r["passed"] for r in rows) else "FAIL",
        evidence_scope={
            "real_reasoning": mode == "model-replay",
            "real_images": False,
            "real_embedding_quality": False,
            "sse_transport": False,
            "postgres_checkpointer": True,
        },
    )
    report["evidence_hash"] = digest(report)
    return report


def write_report(report: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    )
    temporary.replace(path)


def verify_report(
    path: Path, dataset_path: Path, *, current_source: bool = True
) -> dict[str, Any]:
    report = json.loads(path.read_bytes())
    required = {
        "schema_version",
        "dataset_version",
        "dataset_hash",
        "source_hashes",
        "mode",
        "annotation_status",
        "capture_hash",
        "started_at",
        "cases",
        "summary",
        "decision",
        "evidence_scope",
        "evidence_hash",
    }
    if (
        set(report) != required
        or report["schema_version"] != VERSION
        or report["mode"] not in {"fake", "model-replay"}
    ):
        raise ContractError("unsupported report protocol")
    if (
        digest({k: v for k, v in report.items() if k != "evidence_hash"})
        != report["evidence_hash"]
    ):
        raise ContractError("report hash mismatch")
    dataset = load_dataset(dataset_path)
    if (
        report["dataset_hash"] != file_hash(dataset_path)
        or report["dataset_version"] != dataset.dataset_version
        or report["annotation_status"] != dataset.evidence
    ):
        raise ContractError("report dataset mismatch")
    if (report["mode"] == "fake") != (dataset.evidence == "synthetic") or (
        report["mode"] == "model-replay"
    ) != (
        isinstance(report["capture_hash"], str) and len(report["capture_hash"]) == 64
    ):
        raise ContractError("provider evidence mode mismatch")
    if current_source and report["source_hashes"] != source_hashes():
        raise ContractError("stale source evidence; rerun evaluation")
    if len(report["cases"]) != len(dataset.cases):
        raise ContractError("incomplete report")
    for case, row in zip(dataset.cases, report["cases"], strict=True):
        if (
            set(row)
            != {
                "case_id",
                "suite",
                "case_hash",
                "observed",
                "checks",
                "passed",
                "ranking_metrics",
            }
            or row["case_id"] != case.id
            or row["suite"] != case.suite
            or row["case_hash"] != digest(case.model_dump(mode="json"))
        ):
            raise ContractError("case identity mismatch")
        checks = score(case, row["observed"], live=report["mode"] == "model-replay")
        if (
            row["checks"] != checks
            or type(row["passed"]) is not bool
            or row["passed"] != (bool(checks) and all(checks.values()))
            or row["ranking_metrics"] != ranking_metrics(case, row["observed"])
        ):
            raise ContractError("case scores were modified")
    if report["summary"] != summarize(report["cases"]) or report["decision"] != (
        "PASS" if all(r["passed"] for r in report["cases"]) else "FAIL"
    ):
        raise ContractError("aggregate scores were modified")
    scope = {
        "real_reasoning": report["mode"] == "model-replay",
        "real_images": False,
        "real_embedding_quality": False,
        "sse_transport": False,
        "postgres_checkpointer": True,
    }
    if report["evidence_scope"] != scope:
        raise ContractError("evidence scope mismatch")
    return report


def compare(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    if (baseline["dataset_hash"], baseline["mode"]) != (
        candidate["dataset_hash"],
        candidate["mode"],
    ):
        raise ContractError("cannot compare different datasets or provider modes")
    old = {r["case_id"]: r for r in baseline["cases"]}
    regressions = []
    improvements = []
    for row in candidate["cases"]:
        before = old[row["case_id"]]
        # An already failing case can still lose additional protections.
        for key in before["checks"].keys() | row["checks"].keys():
            if before["checks"].get(key) is True and row["checks"].get(key) is not True:
                regressions.append(row["case_id"] + ":" + key)
            if row["checks"].get(key) is True and before["checks"].get(key) is not True:
                improvements.append(row["case_id"] + ":" + key)
    return {
        "decision": "FAIL" if regressions else "PASS",
        "regressions": regressions,
        "improvements": improvements,
    }
