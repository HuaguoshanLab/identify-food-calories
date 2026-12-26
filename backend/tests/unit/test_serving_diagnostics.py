"""Supplemental measurements must never change strict evidence or hide missing cases."""

from decimal import Decimal

import pytest

from evals.contracts import ROOT, ContractError, load_dataset
from evals.reporting import build_report, verify_report, write_report
from evals.scoring import score
from evals.serving_diagnostics import describe_servings, diagnose_report
from evals.settings import Settings

REVIEWED = ROOT / "evals/model-cases-reviewed.json"


def _example():
    dataset = load_dataset(REVIEWED)
    observations = {case.id: {"execution_error": "INCOMPLETE_MODEL_CAPTURE"} for case in dataset.cases}
    egg = next(case for case in dataset.cases if case.id == "model-alias")
    observations[egg.id] = {
        "status": "completed",
        "foods": [{"stable_id": "水煮 煮蛋", "grams": "55.0"}],
        "question_fields": [],
        "unaccounted_names": [],
        "report_present": True,
        "is_partial": False,
        "source_valid": True,
        "totals": {**egg.expected["totals"], "energy_kcal": "77.0"},
    }
    return dataset, egg, observations


def test_legacy_aliases_measure_differences_but_do_not_change_strict_evidence(tmp_path):
    dataset, egg, observations = _example()
    report = build_report(dataset, REVIEWED, list(observations.values()), mode="model-replay",
                          sources={"historical.py": "a" * 64}, capture_hash="0" * 64)
    path = tmp_path / "original.json"
    write_report(report, path)
    original = path.read_bytes()
    diagnostics = diagnose_report(path, REVIEWED)
    assert diagnostics["matches_current_source"] is False
    assert diagnostics["release_evidence"] is False and "decision" not in diagnostics
    assert diagnostics["original_decision"] == "FAIL"
    assert diagnostics["comparable_meals"] == 1
    assert diagnostics["mean_absolute_error"]["energy_kcal"] == 8.2
    assert diagnostics["energy_mape_percent"] == round(8.2 / 85.2 * 100, 4)
    row = next(row for row in diagnostics["cases"] if row["case_id"] == egg.id)
    assert row["legacy_duplicated_name"] and row["names_and_grams_match"]
    assert Decimal(row["difference"]["energy_kcal"]) == Decimal("-8.2")
    assert not score(egg, observations[egg.id], live=True)["food_identity_and_grams"]
    assert path.read_bytes() == original
    with pytest.raises(ContractError, match="stale source"):
        verify_report(path, REVIEWED)
    report["decision"] = "PASS"
    write_report(report, path)
    with pytest.raises(ContractError, match="hash mismatch"):
        diagnose_report(path, REVIEWED)


@pytest.mark.parametrize("change,reason", [
    ({"foods": [{"stable_id": "煎蛋", "grams": "55"}]}, "food_mismatch"),
    ({"foods": [{"stable_id": "boiled egg", "grams": "55.01"}]}, "weight_mismatch"),
    ({"foods": [{"stable_id": "水煮蛋", "grams": "55"}] * 2}, "food_mismatch"),
    ({"execution_error": "INCOMPLETE_MODEL_CAPTURE"}, "execution_error"),
    ({"status": "waiting_input"}, "not_completed"),
    ({"is_partial": True}, "partial"),
    ({"unaccounted_names": ["未知食物"]}, "partial"),
    ({"totals": {}}, "invalid_totals"),
    ({"source_valid": False}, "missing_report_or_source"),
])
def test_missing_evidence_and_unmatched_meals_cannot_improve_metrics(change, reason):
    dataset, egg, observations = _example()
    observations[egg.id].update(change)
    diagnostics = describe_servings(dataset, observations)
    assert next(row for row in diagnostics["cases"] if row["case_id"] == egg.id)["excluded"] == reason
    assert diagnostics["energy_mape_percent"] is None
    assert diagnostics["comparable_meals"] == diagnostics["energy_mape_count"] == 0
    assert set(diagnostics["mean_absolute_error"].values()) == {None}


def test_diagnostic_matches_grams_per_food_in_any_order_but_never_just_total_weight():
    dataset, egg, observations = _example()
    multi = next(case for case in dataset.cases if case.id == "model-multi")
    foods = [{"stable_id": name, "grams": grams}
             for name, grams in [("鸡胸肉", "120"), ("米饭", "150"), ("西兰花", "80")]]
    observations[multi.id] = {**observations[egg.id], "foods": foods, "totals": multi.expected["totals"]}
    assert describe_servings(dataset, observations)["comparable_meals"] == 2
    foods[0]["grams"], foods[1]["grams"] = foods[1]["grams"], foods[0]["grams"]
    assert describe_servings(dataset, observations)["comparable_meals"] == 1
    observations.pop("model-weight")
    with pytest.raises(ContractError, match="incomplete"):
        describe_servings(dataset, observations)


def test_zero_reference_and_missing_reference_are_never_used_as_percent_denominators():
    dataset, egg, observations = _example()
    egg.expected["totals"]["energy_kcal"] = "0"
    observations["model-bowl"] = {**observations[egg.id], "estimated": True}
    diagnostics = describe_servings(dataset, observations)
    assert diagnostics["comparable_meals"] == 1
    assert diagnostics["energy_mape_count"] == 0 and diagnostics["energy_mape_percent"] is None
    assert next(r for r in diagnostics["cases"] if r["case_id"] == "model-bowl")["excluded"] == "no_complete_reference"


def test_evaluation_configuration_never_reads_project_dotenv(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    (tmp_path / ".env").write_text("DEEPSEEK_API_KEY=fixture-should-not-load\n")
    assert Settings().deepseek_api_key is None
