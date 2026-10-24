"""Import verified evidence into separate Fake and real-text Langfuse Datasets.

Only the export representation changes. The local evaluator remains authoritative.
The dataset-run-items adapter is for the pinned server 3.63.0, not the v4 API.
"""

from __future__ import annotations

import os
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

from evals.contracts import Case, ContractError, Dataset, digest, load_dataset
from evals.reporting import verify_report
from evals.langfuse_results import METRIC_NAMES, evaluation_details


METRIC_DESCRIPTIONS = {
    "case_pass_rate": "全部业务断言通过的用例比例；分母为全部用例。",
    "recall_at_3": "正向相关目标在前3个结果中的召回比例；没有正向标签的用例不参与平均。",
    "mrr_at_3": "首个相关结果排名的倒数；只统计有正向标签的检索用例，未命中为0。",
    "retrieval_action_accuracy": "检索PASS/ASK动作符合预期的比例；分母为全部检索用例。",
    "food_and_grams_accuracy": "食物身份和克数全部匹配的比例；只统计有应计入食物的用例。",
    "nutrition_totals_accuracy": "四项营养总量全部匹配的比例；只统计有应计入食物和预期总量的用例。",
}


def trace_name(case: Case) -> str:
    label = {"meal": "餐食分析", "vision": "图片流程", "search": "食物检索"}[case.suite]
    scenario = case.scenario
    if case.suite == "search" and ":" in case.scenario:
        scenario_code, kind = case.scenario.split(":", 1)
        scenario = {
            "normal": {"exact": "精确匹配", "non_exact": "非精确候选召回"}.get(
                kind, kind
            ),
            "ambiguous_name": "名称歧义需追问",
            "single_ingredient_only": "单一原料不可冒充完整菜品",
            "insufficient_candidates": "候选不足需追问",
            "no_candidates": "无候选需追问",
            "revoked_filtered": "排除已撤销目录项",
            "ineligible_filtered": "排除不合格目录项",
            "old_version_filtered": "排除旧版本目录项",
            "incomplete_metadata_filtered": "排除元数据不完整目录项",
            "embedding_timeout": "向量服务超时降级",
            "embedding_contract_failure": "向量响应异常降级",
            "vector_index_missing": "向量索引缺失降级",
            "repeat_three_times": "重复检索排序稳定",
        }.get(scenario_code, scenario)
    return f"评测 · {label} · {scenario} [{case.id}]"


def safe_input(case: Case) -> dict[str, Any]:
    value = {
        "case_id": case.id,
        "scenario": case.scenario,
        "user_input": case.user_input,
    }
    if case.suite == "meal":
        # Resume results need their preceding user input, never the scripted provider response.
        args = case.execution["input"]
        value.update(history=args["history"], resume_payload=args["resume_payload"])
    return value


def metric_points(case: Case, row: dict[str, Any]) -> dict[str, float]:
    values = {"case_pass_rate": float(row["passed"])}
    if case.suite == "search":
        values["retrieval_action_accuracy"] = float(row["checks"].get("action", False))
        if case.expected["target_food_ids"]:
            metrics = row["ranking_metrics"]
            values["recall_at_3"] = metrics["recall_at_3"]
            values["mrr_at_3"] = metrics["reciprocal_rank"]
    elif case.expected["foods"]:
        values["food_and_grams_accuracy"] = float(
            row["checks"].get("food_identity_and_grams", False)
        )
        if case.expected["totals"] is not None:
            values["nutrition_totals_accuracy"] = float(
                row["checks"].get("totals", False)
            )
    return values


def safe_output(case: Case, row: dict[str, Any]) -> dict[str, Any]:
    observed = row["observed"]
    if case.suite == "search":
        direct = observed.get("graph_semantics", {}).get("direct", {})
        return {
            "ranking": observed.get("ranking", []),
            **{
                key: observed[key]
                for key in (
                    "execution_error",
                    "provider_error",
                    "embedding_used",
                    "channel",
                )
                if key in observed
            },
            "retrieval": {
                key: direct[key]
                for key in ("action", "selected_id", "candidate_ids", "relation_labels")
                if key in direct
            },
        }
    fields = (
        "status",
        "foods",
        "question_fields",
        "unaccounted_names",
        "is_partial",
        "report_present",
        "totals",
        "estimated",
        "terminal",
        "provider_calls",
        "execution_error",
    )
    return {key: observed[key] for key in fields if key in observed}


def stable_id(value: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "food-agent-evaluation:" + value))


def export_profile(dataset: Dataset, report: dict[str, Any]) -> dict[str, str]:
    if dataset.evidence == "synthetic" and report["mode"] == "fake":
        return {
            "dataset_prefix": "food-agent/",
            "run_prefix": "fake",
            "trace_prefix": "评测",
            "description": "合成Agent流程回归；Fake Provider。指标不代表真实模型或生产检索效果。",
        }
    if (
        dataset.evidence == "independently_reviewed"
        and report["mode"] == "model-replay"
        and isinstance(report.get("capture_hash"), str)
        and len(report["capture_hash"]) == 64
        and report.get("evidence_scope", {}).get("real_reasoning") is True
        and all(case.suite == "meal" for case in dataset.cases)
    ):
        return {
            "dataset_prefix": "food-agent/real-text/",
            "run_prefix": "real-text-replay",
            "trace_prefix": "真实文字评测",
            "description": "独立审核文字样本；真实模型采集后隔离回放，不代表真实Embedding召回率、真实图片质量或在线端到端时延。",
        }
    raise ContractError(
        "export requires synthetic Fake regression or independently reviewed text labels with real capture/replay evidence"
    )


def publish_dataset(
    report_path: Path,
    dataset_path: Path,
    *,
    client_factory: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    # Complete validation before constructing a client or writing external data.
    report = verify_report(report_path, dataset_path)
    dataset = load_dataset(dataset_path)
    profile = export_profile(dataset, report)
    return _publish_verified(dataset, report, profile, client_factory=client_factory)


def _publish_verified(dataset, report, profile, *, client_factory=None):
    """Share only the export projection; each protocol validates before calling here."""
    dataset_name = f"{profile['dataset_prefix']}{dataset.dataset_version}-{report['dataset_hash'][:12]}"
    run_name = f"{profile['run_prefix']}-{digest(report['source_hashes'])[:12]}-{report['evidence_hash'][:12]}"
    grouped: dict[str, list[float]] = defaultdict(list)
    projections = []
    for case, row in zip(dataset.cases, report["cases"], strict=True):
        points = metric_points(case, row)
        for name, value in points.items():
            grouped[name].append(value)
        projections.append((case, row, points))
    aggregates = {
        name: {
            "value": sum(values) / len(values),
            "sample_count": len(values),
            "description": METRIC_DESCRIPTIONS[name],
        }
        for name, values in grouped.items()
    }
    metadata = {
        key: report[key]
        for key in (
            "dataset_version",
            "dataset_hash",
            "schema_version",
            "mode",
            "evidence_hash",
            "decision",
            "evidence_scope",
        )
    }
    metadata.update(
        evidence=dataset.evidence,
        evaluation_kind=profile["run_prefix"],
        capture_hash=report.get("capture_hash"),
        metrics=aggregates,
        metric_definitions=METRIC_DESCRIPTIONS,
        metric_names=METRIC_NAMES,
        presentation_version="core-metrics.zh.v1",
    )
    if "index_binding" in report:
        metadata["index_binding"] = report["index_binding"]
        metadata["capture_budget"] = report["capture_budget"]
        metadata["channel_breakdown"] = report["channel_breakdown"]
    if client_factory is None:
        from evals.langfuse_v3 import Langfuse3DatasetClient

        client_factory = Langfuse3DatasetClient
    client = client_factory()
    try:
        if not client.auth_check():
            raise ContractError("Langfuse project authentication failed")
        remote = client.create_dataset(
            name=dataset_name,
            description=profile["description"],
            metadata={
                "dataset_hash": report["dataset_hash"],
                "evidence": dataset.evidence,
                "evaluation_kind": profile["run_prefix"],
                "metric_definitions": METRIC_DESCRIPTIONS,
            },
        )
        run_id = None
        for case, row, points in projections:
            item_id = stable_id(report["dataset_hash"] + ":" + case.id)
            input_value = safe_input(case)
            client.create_dataset_item(
                dataset_name=dataset_name,
                id=item_id,
                input=input_value,
                expected_output=case.expected,
                metadata={
                    "case_id": case.id,
                    "case_hash": row["case_hash"],
                    "suite": case.suite,
                    "criteria": case.criteria,
                    "evidence": dataset.evidence,
                },
            )
            trace_id = digest({"report": report["evidence_hash"], "case": case.id})[:32]
            output = {
                **safe_output(case, row),
                "evaluation": evaluation_details(case, row, points),
            }
            with client.start_as_current_observation(
                name=trace_name(case).replace("评测", profile["trace_prefix"], 1),
                as_type="evaluator",
                trace_context={"trace_id": trace_id},
                input=input_value,
                output=output,
                metadata={
                    **metadata,
                    "case_id": case.id,
                    "suite": case.suite,
                    "operation.name": "agent.evaluation_case",
                },
            ) as observation:
                observation.set_trace_io(input=input_value, output=output)
                for name, value in points.items():
                    client.create_score(
                        name=METRIC_NAMES[name],
                        value=value,
                        trace_id=trace_id,
                        score_id=stable_id(trace_id + ":metric:" + name),
                        data_type="NUMERIC",
                        comment=METRIC_DESCRIPTIONS[name],
                    )
                observation_id = observation.id
            client.flush()
            # The pinned local server uses the 3.x run-link endpoint. No model executes here.
            linked = client.api.dataset_run_items.create(
                run_name=run_name,
                dataset_item_id=item_id,
                trace_id=trace_id,
                observation_id=observation_id,
                run_description=f"已在本地执行并验证的{len(dataset.cases)}例{profile['run_prefix']}结果镜像；Langfuse不重新调用模型。",
                metadata=metadata,
            )
            run_id = linked.dataset_run_id
        client.flush()
        saved = client.get_dataset_run(dataset_name=dataset_name, run_name=run_name)
        if {item.dataset_item_id for item in saved.dataset_run_items} != {
            stable_id(report["dataset_hash"] + ":" + case.id) for case in dataset.cases
        } or len(saved.dataset_run_items) != len(dataset.cases):
            raise ContractError("Langfuse dataset run coverage verification failed")
        base = os.environ.get("LANGFUSE_BASE_URL", "http://127.0.0.1:3001").rstrip("/")
        dataset_url = f"{base}/project/{remote.project_id}/datasets/{remote.id}"
        return {
            "dataset_name": dataset_name,
            "run_name": run_name,
            "dataset_url": dataset_url,
            "run_url": dataset_url + "/runs/" + str(run_id),
            "case_count": len(dataset.cases),
            "metrics": aggregates,
        }
    finally:
        close = getattr(client, "close", None)
        if close is not None:
            close()
