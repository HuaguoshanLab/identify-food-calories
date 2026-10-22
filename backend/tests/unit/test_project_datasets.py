"""The new baseline must be reproducible, sourced and independent of observations."""
import copy
import json
from pathlib import Path

import pytest

from evals.build_project_datasets import artifacts, meal_cases
from evals.validate_dataset import DatasetValidationError, _canonical_hash, validate_dataset


def test_project_datasets_equal_reviewable_declarations():
    generated = artifacts()
    assert [len(text.splitlines()) for text in generated.values()] == [24, 16, 30]
    for path, text in generated.items():
        assert path.read_text() == text


def test_meal_oracle_uses_catalog_identity_and_independent_reference_amounts():
    cases = meal_cases()
    rice = cases[0]["expected"]
    assert rice["resolved_foods"] == [{"stable_id": "fdc:169756", "quantity_grams": "150", "catalog_version": "foundation-foods-2026-08-rice-fist-v1"}]
    assert rice["report"]["totals"] == {
        "energy_kcal": "195.0", "protein_g": "4.0", "fat_g": "0.4", "carbohydrate_g": "42.3",
    }
    for case in cases:
        assert case["purpose"] and case["contract_refs"]
        assert case["expected"]["state"] not in case["expected"]["forbidden_assertions"]
    bowl = next(case for case in cases if "exact_household_portion" in case["semantic_tags"])
    assert bowl["category"] == "missing_ambiguity"
    assert bowl["expected"]["state"] == "waiting_input"
    for tag in ("checkpoint_reopen", "lease_expiry"):
        case = next(case for case in cases if tag in case["semantic_tags"])
        assert case["input"]["provider_fixture"]["items"][0]["grams"] is None
        assert case["input"]["resume_payload"]["answers"]["rice-1"]["grams"] == "100"


@pytest.mark.parametrize("mutation", ["contradiction", "nutrient_leak", "missing_source"])
def test_new_baseline_rejects_bad_contract_even_after_rehash(tmp_path, mutation):
    rows = [json.loads(line) for line in Path("evals/meal-cases.jsonl").read_text().splitlines()]
    rows = copy.deepcopy(rows)
    if mutation == "contradiction":
        rows[0]["expected"]["forbidden_assertions"].append(rows[0]["expected"]["state"])
    elif mutation == "nutrient_leak":
        rows[0]["input"]["provider_fixture"]["items"][0]["energy_kcal"] = "1"
    else:
        rows[0]["contract_refs"] = []
    parent = None
    for row in rows:
        row["parent_hash"] = parent
        row["case_hash"] = _canonical_hash(row)
        parent = row["case_hash"]
    path = tmp_path / "cases.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in rows))
    with pytest.raises(DatasetValidationError):
        validate_dataset(path, expected_count=24,
                         expected_composition={"happy": 5, "missing_ambiguity": 5, "correction": 4,
                                               "persistence_isolation": 5, "validation_budget": 3, "adversarial": 2},
                         required_happy_tags={"direct_grams"})
