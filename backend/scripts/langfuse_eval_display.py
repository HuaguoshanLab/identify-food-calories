"""Clarify direct-only coverage in verified real-retrieval exports, without re-scoring.

This presentation-only adapter has a separate content hash. Captured model evidence,
evaluator source hashes, expected labels, assertion IDs and judgments stay immutable.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx

from evals.contracts import ContractError, digest, file_hash
from evals.langfuse_dataset import metric_points, safe_input, safe_output, trace_name
from evals.langfuse_results import evaluation_details
from evals.retrieval_contracts import DATASET, load_reviewed
from evals.retrieval_run import scoring_cases, verify_report

VERSION = "direct-retrieval-coverage.zh.v1"


def display_output(output):
    value = copy.deepcopy(output)
    for check in value["evaluation"]["checks"]:
        if check["id"] == "flow_semantics":
            check["name"] = "已执行入口的投影一致性（仅直接入口）"
    value["coverage"] = {
        "executed_entrypoints": ["direct"],
        "agent_graph_consistency": "未评测；本轮不证明餐食图与规划图的一致性",
    }
    return value


def update_display(report_path, capture_path, audit_path, *, allow_update):
    if not allow_update:
        raise ContractError("explicit --allow-update is required")
    report = verify_report(report_path, DATASET, capture_path)
    cases = scoring_cases(load_reviewed())
    token = (os.environ["LANGFUSE_PUBLIC_KEY"], os.environ["LANGFUSE_SECRET_KEY"])
    marker = {
        "evaluation.display_version": VERSION,
        "evaluation.display_source_sha256": file_hash(Path(__file__)),
    }
    prepared = []
    with httpx.Client(
        base_url=os.environ["LANGFUSE_BASE_URL"],
        auth=token,
        trust_env=False,
        timeout=20,
    ) as client:
        # Validate every target before modifying any remote object.
        for case, row in zip(cases, report["cases"], strict=True):
            ident = digest({"report": report["evidence_hash"], "case": case.id})[:32]
            response = client.get("/api/public/traces/" + ident)
            response.raise_for_status()
            trace = response.json()
            original = {
                **safe_output(case, row),
                "evaluation": evaluation_details(case, row, metric_points(case, row)),
            }
            projected = display_output(original)
            if (
                trace["name"] != trace_name(case).replace("评测", "真实检索评测", 1)
                or trace["input"] != safe_input(case)
                or trace["output"] not in [original, projected]
                or len(trace["observations"]) != 1
            ):
                raise ContractError(
                    "refusing display update for mismatched evaluation trace"
                )
            root = trace["observations"][0]
            if root["output"] not in [original, projected]:
                raise ContractError("root output differs from verified evaluation")
            prepared.append((ident, trace, root, projected))
        events = []
        now = datetime.now(UTC).isoformat()
        for ident, trace, root, output in prepared:
            events.extend(
                [
                    {
                        "id": str(
                            uuid.uuid5(uuid.NAMESPACE_URL, VERSION + ident + "trace")
                        ),
                        "timestamp": now,
                        "type": "trace-create",
                        "body": {
                            "id": ident,
                            "name": trace["name"],
                            "input": trace["input"],
                            "output": output,
                            "metadata": {**(trace.get("metadata") or {}), **marker},
                        },
                    },
                    {
                        "id": str(
                            uuid.uuid5(uuid.NAMESPACE_URL, VERSION + ident + "root")
                        ),
                        "timestamp": now,
                        "type": "span-update",
                        "body": {
                            "id": root["id"],
                            "traceId": ident,
                            "input": trace["input"],
                            "output": output,
                            "metadata": {**(root.get("metadata") or {}), **marker},
                        },
                    },
                ]
            )
        response = client.post("/api/public/ingestion", json={"batch": events})
        response.raise_for_status()
        if response.json().get("errors"):
            raise ContractError("Langfuse rejected display-only ingestion events")
        for attempt in range(5):
            complete = True
            for ident, trace, root, output in prepared:
                response = client.get("/api/public/traces/" + ident)
                response.raise_for_status()
                saved = response.json()
                complete &= (
                    saved["output"] == output
                    and len(saved["observations"]) == 1
                    and saved["observations"][0]["output"] == output
                    and saved["scores"] == trace["scores"]
                )
            if complete:
                break
            if attempt < 4:
                time.sleep(3)
        if not complete:
            raise ContractError("display update not confirmed by public API")
    audit = {
        "status": "PASS",
        "display_version": VERSION,
        **marker,
        "evaluation_evidence_hash": report["evidence_hash"],
        "updated_traces": len(prepared),
        "assertion_ids_and_verdicts_unchanged": True,
        "scores_unchanged": True,
        "expected_labels_unchanged": True,
        "trace_and_root_outputs_match": True,
    }
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n")
    return audit


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--allow-update", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            update_display(
                args.report, args.capture, args.audit, allow_update=args.allow_update
            ),
            ensure_ascii=False,
        )
    )
