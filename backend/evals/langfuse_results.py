"""Readable export projections; judgments still come from the local evaluator."""

from __future__ import annotations

import json
from typing import Any

from evals.contracts import Case


METRIC_NAMES = {
    "case_pass_rate": "用例通过率",
    "recall_at_3": "召回率@3",
    "mrr_at_3": "倒数排名均值@3",
    "retrieval_action_accuracy": "检索决策正确率",
    "food_and_grams_accuracy": "食物与克数准确率",
    "nutrition_totals_accuracy": "营养总量准确率",
}

CHECK_NAMES = {
    "action": "检索决策",
    "bounded": "循环与调用预算限制",
    "candidate_bound": "候选数量上限",
    "channel": "检索通道",
    "disclaimer": "饮食参考免责声明",
    "estimate_disclosed": "估重标记披露",
    "excluded": "排除不合格目录项",
    "execution": "评测执行完成",
    "execution_mode": "正常或降级执行模式",
    "flow_semantics": "工具与两图检索结果一致",
    "food_identity_and_grams": "食物身份与克数",
    "meal_graph": "餐食图检索结果",
    "no_sensitive_payload": "敏感数据保护",
    "partial_disclosed": "部分报告披露",
    "planning_graph": "规划图检索结果",
    "provider_calls": "模型调用次数",
    "questions": "应追问的字段",
    "ranking_evidence": "实际候选顺序与排名证据一致",
    "relations": "候选相关性标签",
    "report_presence": "报告有无符合预期",
    "selection_policy": "自动选择与追问策略",
    "source_and_rule": "营养来源与计算规则",
    "status": "业务终态",
    "targets": "目标食物命中",
    "targets_in_top3": "目标食物进入前三项",
    "terminal": "失败后安全终止",
    "totals": "四项营养总量",
    "unaccounted_disclosed": "未计入食物披露",
    "versions": "目录与检索版本",
    "provider_success": "真实向量调用成功",
    "runtime.checkpoint_loaded_before_resume": "恢复前读取检查点",
    "runtime.checkpoint_reopened": "检查点可重新打开",
    "runtime.crash_left_running_ledger": "模拟崩溃保留运行账本",
    "runtime.cursor_replay_exact": "按游标准确回放事件",
    "runtime.expired_lease_reclaimed": "过期租约回收",
    "runtime.foreign_access_denied": "拒绝跨用户访问",
    "runtime.history_executed": "执行历史输入",
    "runtime.history_input_matched": "历史输入与执行记录一致",
    "runtime.intermediate_correction_observed": "连续纠正保留中间状态",
    "runtime.live_lease_denied": "有效租约拒绝重复占用",
    "runtime.model_limit_enforced": "模型预算耗尽后停止调用",
    "runtime.no_reexecution": "幂等请求不重复执行",
    "runtime.replay_did_not_call_provider": "事件回放不重新调用模型",
    "runtime.resume_applied": "补充或纠正参数已应用",
    "runtime.same_run_reused": "幂等请求复用原运行",
    "runtime.validation_fault_exercised": "实际触发校验故障",
    "runtime.input_validation_rejected": "拒绝非法重量输入",
}


def check_details(row: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"id": name, "name": CHECK_NAMES.get(name, name), "passed": passed}
        for name, passed in row["checks"].items()
    ]


def _comparison(case: Case, observed: dict[str, Any], name: str) -> tuple[Any, Any]:
    expected = case.expected
    if name == "provider_success":
        return None, observed.get("provider_error")
    if name == "execution":
        return "业务检索执行完成", observed.get("execution_error")
    field_pairs = {
        "status": ("status", "status"),
        "food_identity_and_grams": ("foods", "foods"),
        "questions": ("question_fields", "question_fields"),
        "unaccounted_disclosed": ("unaccounted_names", "unaccounted_names"),
        "report_presence": ("report_required", "report_present"),
        "totals": ("totals", "totals"),
        "provider_calls": ("provider_calls", "provider_calls"),
        "estimate_disclosed": ("estimated", "estimated"),
    }
    if name in field_pairs:
        left, right = field_pairs[name]
        return expected.get(left), observed.get(right)
    if name == "partial_disclosed":
        return bool(expected["unaccounted_names"]), observed.get("is_partial")
    if name.startswith("runtime."):
        return True, observed.get("runtime_checks", {}).get(
            name.removeprefix("runtime.")
        )
    flag = {
        "source_and_rule": "source_valid",
        "disclaimer": "disclaimer_valid",
        "bounded": "bounded",
        "no_sensitive_payload": "safe_state",
        "terminal": "terminal",
    }
    if name in flag:
        return True, observed.get(flag[name])
    if case.suite == "search":
        direct = observed.get("graph_semantics", {}).get("direct", {})
        ranking = observed.get("ranking", [])
        if name == "action":
            return expected["action"], direct.get("action")
        if name in {"targets", "targets_in_top3"}:
            return expected["target_food_ids"], ranking[:3]
        if name == "excluded":
            return [], [x for x in ranking if x in expected["excluded_food_ids"]]
        if name == "candidate_bound":
            return {"maximum": expected["candidate_limit"]}, {
                "count": len(direct.get("candidate_ids", []))
            }
    # Some underlying search assertions retain only a boolean. Do not invent missing evidence.
    return True, False


def evaluation_details(
    case: Case, row: dict[str, Any], points: dict[str, float]
) -> dict[str, Any]:
    checks = check_details(row)
    failures = []
    for check in checks:
        if check["passed"]:
            continue
        expected, actual = _comparison(case, row["observed"], check["id"])
        failure = {**check, "expected": expected, "actual": actual}
        if expected is True and actual is False:
            reason = f"{check['name']}未满足业务判定；原运行器记录该断言失败。"
        else:
            left = json.dumps(expected, ensure_ascii=False, default=str)
            right = json.dumps(actual, ensure_ascii=False, default=str)
            reason = f"{check['name']}不符合预期：预期 {left}；实际 {right}。"
        failure["reason"] = reason
        failures.append(failure)
    return {
        "passed": row["passed"],
        "summary": f"{len(failures)} 项断言失败"
        if failures
        else f"全部 {len(checks)} 项断言通过",
        "checks": checks,
        "failed_checks": [item["id"] for item in failures],
        "failures": failures,
        "metrics": {METRIC_NAMES[name]: value for name, value in points.items()},
    }
