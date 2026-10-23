"""Optional mirror of locally verified scores, including failed cases."""

from __future__ import annotations

from typing import Any, Callable

from evals.contracts import Dataset
from evals.langfuse_dataset import METRIC_DESCRIPTIONS, metric_points, trace_name
from evals.langfuse_results import METRIC_NAMES, check_details


def publish(
    report: dict[str, Any],
    *,
    dataset: Dataset | None = None,
    client_factory: Callable[[], Any] | None = None,
) -> None:
    if client_factory is None:
        from langfuse import Langfuse

        client_factory = Langfuse
    client = client_factory()
    cases = {case.id: case for case in dataset.cases} if dataset else {}
    for case in report["cases"]:
        # Strict projection: case labels/versions/scores only, never inputs or model output.
        metadata = {
            k: report[k]
            for k in (
                "dataset_version",
                "dataset_hash",
                "schema_version",
                "mode",
                "evidence_hash",
                "decision",
            )
        }
        metadata.update(
            case_id=case["case_id"],
            case_hash=case["case_hash"],
            suite=case["suite"],
            passed=case["passed"],
        )
        label = cases.get(case["case_id"])
        points = (
            metric_points(label, case)
            if label
            else {"case_pass_rate": float(case["passed"])}
        )
        checks = check_details(case)
        # This mode exports judgments only; actual inputs/results remain local.
        output = {
            "evaluation": {
                "passed": case["passed"],
                "checks": checks,
                "failures": [
                    {
                        "id": c["id"],
                        "name": c["name"],
                        "reason": f"{c['name']}未满足业务判定；实际业务结果保留在本地报告。",
                    }
                    for c in checks
                    if not c["passed"]
                ],
            }
        }
        with client.start_as_current_observation(
            name=trace_name(label)
            if label
            else f"评测 · {case['suite']} [{case['case_id']}]",
            as_type="evaluator",
            metadata=metadata,
            output=output,
        ) as observation:
            observation.set_trace_io(output=output)
            for name, value in points.items():
                client.create_score(
                    name=METRIC_NAMES[name],
                    value=value,
                    trace_id=observation.trace_id,
                    data_type="NUMERIC",
                    comment=METRIC_DESCRIPTIONS[name],
                )
    client.flush()
