"""Describe portion and nutrient differences without changing any acceptance score."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from evals.contracts import (
    NUTRIENTS, ROOT, ContractError, Dataset, FoodLabel, MealExpected, load_dataset, source_hashes,
)
from evals.reporting import verify_report

# Only for interpreting the retired identifiers in the reviewed text set.
# Never strip preparation qualifiers or equate raw, fried and cooked dishes.
_HISTORICAL_NAMES = {
    "fdc:169756": "米饭",
    "fdc:171413": "水煮蛋",
    "fdc:172231": "鸡胸肉",
    "fdc:170457": "西兰花",
    "boiled egg": "水煮蛋",
    "水煮鸡蛋": "水煮蛋",
}
_DUPLICATE = re.compile(r"^([\u4e00-\u9fff]{1,2})([煮蒸炒煎炸烤炖焖烧卤烫拌煲煨熏])\s+\2(?=[\u4e00-\u9fff])")


def _portions(foods: list[FoodLabel]) -> Counter[tuple[str, Decimal]]:
    result: Counter[tuple[str, Decimal]] = Counter()
    for food in foods:
        name = _DUPLICATE.sub(r"\1\2", food.stable_id.strip())
        result[_HISTORICAL_NAMES.get(name.casefold(), name), food.grams] += 1
    return result


def _mean(values: list[Decimal]) -> float | None:
    return round(float(sum(values) / len(values)), 4) if values else None


def describe_servings(dataset: Dataset, observations: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Compare like-for-like complete servings only. Keep every exclusion visible."""
    if {case.id for case in dataset.cases} != observations.keys():
        raise ContractError("incomplete or unexpected diagnostic observations")
    rows = []
    errors: dict[str, list[Decimal]] = {key: [] for key in NUTRIENTS}
    percentages: list[Decimal] = []
    for case in dataset.cases:
        reference = MealExpected.model_validate(case.expected)
        observed = observations[case.id]
        foods = [] if observed.get("execution_error") else [
            FoodLabel.model_validate(item) for item in observed.get("foods", [])
        ]
        expected, actual = _portions(reference.foods), _portions(foods)
        names_match = (Counter(name for name, _ in expected.elements())
                       == Counter(name for name, _ in actual.elements()))
        row: dict[str, Any] = {
            "case_id": case.id,
            "status": observed.get("status"),
            "estimated": observed.get("estimated"),
            "questions": observed.get("question_fields"),
            "legacy_duplicated_name": any(_DUPLICATE.match(f.stable_id) for f in foods),
            "names_match": names_match if expected else None,
            "names_and_grams_match": expected == actual if expected else None,
            "matched_portions": sum((expected & actual).values()),
            "reference_portions": len(reference.foods),
        }
        rows.append(row)
        if observed.get("execution_error"):
            row["excluded"] = "execution_error"
        elif observed.get("status") != "completed" or observed.get("question_fields") != []:
            row["excluded"] = "not_completed"
        elif (observed.get("is_partial") is not False or observed.get("unaccounted_names") != []
              or reference.unaccounted_names):
            row["excluded"] = "partial"
        elif not expected or not reference.totals or reference.status != "completed":
            row["excluded"] = "no_complete_reference"
        elif not names_match:
            row["excluded"] = "food_mismatch"
        elif expected != actual:
            row["excluded"] = "weight_mismatch"
        elif observed.get("report_present") is not True or observed.get("source_valid") is not True:
            row["excluded"] = "missing_report_or_source"
        else:
            totals = observed.get("totals")
            if not isinstance(totals, dict) or set(totals) != set(NUTRIENTS):
                row["excluded"] = "invalid_totals"
                continue
            try:
                values = {key: Decimal(str(totals[key])) for key in NUTRIENTS}
            except InvalidOperation:
                row["excluded"] = "invalid_totals"
                continue
            if any(not value.is_finite() or value < 0 for value in values.values()):
                row["excluded"] = "invalid_totals"
                continue
            delta = {key: values[key] - reference.totals[key] for key in NUTRIENTS}
            row["difference"] = {key: str(value) for key, value in delta.items()}
            for key, value in delta.items():
                errors[key].append(abs(value))
            if reference.totals["energy_kcal"] > 0:
                percentages.append(abs(delta["energy_kcal"]) * 100 / reference.totals["energy_kcal"])
    return {
        "scope": "serving_diagnostics_only",
        "release_evidence": False,
        "comparable_meals": len(errors["energy_kcal"]),
        "mean_absolute_error": {key: _mean(values) for key, values in errors.items()},
        "energy_mape_percent": _mean(percentages),
        "energy_mape_count": len(percentages),
        "cases": rows,
    }


def diagnose_report(path: Path, dataset_path: Path) -> dict[str, Any]:
    # As with archived baselines in evals.run compare, recheck the hashes and
    # original judgments. Historical sources are never used for acceptance.
    report = verify_report(path, dataset_path, current_source=False)
    dataset = load_dataset(dataset_path)
    if dataset.evidence != "independently_reviewed" or report["mode"] != "model-replay":
        raise ContractError("diagnostics require a reviewed model replay")
    return {
        "matches_current_source": report["source_hashes"] == source_hashes(),
        "original_evidence_hash": report["evidence_hash"],
        "original_decision": report["decision"],
        **describe_servings(dataset, {row["case_id"]: row["observed"] for row in report["cases"]}),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, default=ROOT / "evals/model-cases-reviewed.json")
    args = parser.parse_args()
    print(json.dumps(diagnose_report(args.report, args.dataset), ensure_ascii=False, indent=2, allow_nan=False))
