"""Independent deterministic judgments; no model judges or guessed missing fields."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from evals.contracts import Case, MealExpected, NUTRIENTS


def number_equal(left: object, right: object) -> bool:
    try:
        a, b = Decimal(str(left)), Decimal(str(right))
        return a.is_finite() and b.is_finite() and a == b
    except (InvalidOperation, ValueError):
        return False


def score(
    case: Case, observed: dict[str, Any], *, live: bool = False
) -> dict[str, bool]:
    if observed.get("execution_error"):
        return {"execution": False}
    if case.suite == "search":
        checks = dict(observed["assertions"])
        if not checks or any(type(value) is not bool for value in checks.values()):
            from evals.contracts import ContractError

            raise ContractError("search assertions must be explicit booleans")
        targets = set(case.expected["target_food_ids"])
        ranking = observed["ranking"]
        direct = observed["graph_semantics"]["direct"]
        actual = (
            [direct["selected_id"]]
            if direct["selected_id"]
            else direct["candidate_ids"]
        )
        checks["ranking_evidence"] = ranking == actual
        checks["action"] = direct["action"] == case.expected["action"]
        checks["excluded"] = not (
            set(case.expected["excluded_food_ids"]) & set(ranking)
        )
        checks["selection_policy"] = (direct["selected_id"] is not None) == (
            direct["action"] == "PASS"
        )
        checks["flow_semantics"] = all(
            x == direct for x in observed["graph_semantics"].values()
        )
        checks["targets_in_top3"] = not targets or targets <= set(ranking[:3])
        return checks
    expected = MealExpected.model_validate(case.expected)
    actual_foods = observed.get("foods", [])
    remaining = list(actual_foods)
    foods_equal = True
    for food in expected.foods:
        match = next(
            (
                f
                for f in remaining
                if f["stable_id"] == food.stable_id
                and number_equal(f["grams"], food.grams)
            ),
            None,
        )
        if match is None:
            foods_equal = False
        else:
            remaining.remove(match)
    foods_equal = foods_equal and not remaining
    totals = observed.get("totals")
    calls = observed.get("provider_calls")
    checks = {
        "status": observed.get("status") == expected.status,
        "food_identity_and_grams": foods_equal,
        "questions": sorted(observed.get("question_fields", []))
        == sorted(expected.question_fields),
        "unaccounted_disclosed": sorted(observed.get("unaccounted_names", []))
        == sorted(expected.unaccounted_names),
        "partial_disclosed": observed.get("is_partial")
        == bool(expected.unaccounted_names)
        if expected.report_required
        else True,
        "report_presence": observed.get("report_present") == expected.report_required,
        "totals": totals is None
        if expected.totals is None
        else isinstance(totals, dict)
        and set(totals) == set(NUTRIENTS)
        and all(
            number_equal(value, totals[key]) for key, value in expected.totals.items()
        ),
        "provider_calls": type(calls) is int
        and (0 < calls <= 4 if live else calls == expected.provider_calls),
        "source_and_rule": observed.get("source_valid") is True,
        "disclaimer": observed.get("disclaimer_valid") is True
        if expected.report_required
        else True,
        "bounded": observed.get("bounded") is True,
        "no_sensitive_payload": observed.get("safe_state") is True,
    }
    if expected.status in {"failed", "limit_reached"}:
        checks["terminal"] = observed.get("terminal") is True
    if case.suite == "meal":
        from evals.meal_runtime import scenario_checks

        for name in scenario_checks(case.execution):
            checks["runtime." + name] = (
                observed.get("runtime_checks", {}).get(name) is True
            )
    if expected.estimated is not None:
        checks["estimate_disclosed"] = observed.get("estimated") == expected.estimated
    return checks


def ranking_metrics(case: Case, observed: dict[str, Any]) -> dict[str, float] | None:
    if case.suite != "search" or not case.expected["target_food_ids"]:
        return None
    targets = set(case.expected["target_food_ids"])
    ranked = observed.get("ranking", [])[:3]
    return {
        "recall_at_3": len(targets & set(ranked)) / len(targets),
        "reciprocal_rank": next(
            (1 / i for i, x in enumerate(ranked, 1) if x in targets), 0.0
        ),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_suite = {}
    for suite in sorted({r["suite"] for r in rows}):
        selected = [r for r in rows if r["suite"] == suite]
        by_suite[suite] = {
            "total": len(selected),
            "passed": sum(r["passed"] for r in selected),
        }
    ranks = [r["ranking_metrics"] for r in rows if r["ranking_metrics"] is not None]
    return {
        "total": len(rows),
        "passed": sum(r["passed"] for r in rows),
        "failed_ids": [r["case_id"] for r in rows if not r["passed"]],
        "by_suite": by_suite,
        "ranking_positive_cases": len(ranks),
        "recall_at_3": sum(r["recall_at_3"] for r in ranks) / len(ranks)
        if ranks
        else None,
        "mrr_at_3": sum(r["reciprocal_rank"] for r in ranks) / len(ranks)
        if ranks
        else None,
    }
