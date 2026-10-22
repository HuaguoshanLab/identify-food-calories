"""Fail-closed contracts for meal machine-evaluation artifacts."""

from __future__ import annotations

import json
import copy
import asyncio
from pathlib import Path

import pytest

from tests.eval_fixtures import current_meal_fixture


def _dataset() -> Path:
    return Path("evals/meal-cases.jsonl")


def test_code_eval_rejects_expected_only_static_results(tmp_path: Path) -> None:
    from evals.evaluate_meal import EvaluationContractError, verify_code_eval

    records = [json.loads(line) for line in _dataset().read_text(encoding="utf-8").splitlines()]
    static_result = {
        "schema_version": "meal-code-eval.v1",
        "dataset_hash": "not-a-real-dataset-hash",
        "cases": [
            {"case_id": record["case_id"], "observed": record["expected"]}
            for record in records
        ],
    }
    result_path = tmp_path / "static.json"
    result_path.write_text(json.dumps(static_result), encoding="utf-8")

    with pytest.raises(EvaluationContractError, match="execution evidence"):
        verify_code_eval(dataset=_dataset(), result=result_path)


def test_code_eval_hashes_the_real_provider_runtime_path() -> None:
    """A release cannot certify Fake-only behavior while main selects a different provider."""

    from evals.evaluate_meal import _implementation_hashes

    hashes = _implementation_hashes(Path(__file__).resolve().parents[2])

    assert {"provider_factory", "deepseek_adapter", "runtime"} <= set(hashes)


@pytest.mark.parametrize("number,name,grams,item_id", [
    (7, "鸡肉", "120", "chicken-1"),
    (8, "带骨鸡腿", "180", "leg-1"),
    (12, "米饭", "100", "item-1"),
    (14, "水煮蛋", "50", "egg-1"),
])
def test_runner_parser_preserves_scenario_food_and_initial_history(number, name, grams, item_id) -> None:
    from evals.evaluate_meal import _script_provider
    from app.providers.reasoning.dto import ParseMealRequest

    record = json.loads(_dataset().read_text().splitlines()[number - 1])
    provider = _script_provider(record)
    result = asyncio.run(provider.parse_meal(ParseMealRequest(
        meal_description=record["input"]["history"][0] if record["input"]["history"] else record["input"]["message"])))
    item = result.value.items[0]
    assert item.food_name == name
    assert str(item.grams) == grams
    assert item.item_id == item_id


def test_disclaimer_terminal_punctuation_is_a_semantic_format_adapter() -> None:
    from evals.evaluate_meal import _score_case

    record = json.loads(_dataset().read_text().splitlines()[0])
    actual = _matching_observation(record)
    actual["report"]["disclaimer"] += "。"
    assert all(_score_case(record, actual)["business"].values())
    actual["report"]["disclaimer"] = "本服务可替代医疗建议。"
    assert _score_case(record, actual)["business"]["report.disclaimer"] is False


def test_runner_provider_does_not_read_frozen_expectations() -> None:
    from evals.evaluate_meal import _script_provider
    from app.providers.reasoning.dto import ParseMealRequest

    record = json.loads(_dataset().read_text().splitlines()[6])
    changed = copy.deepcopy(record)
    changed["expected"] = object()
    request = ParseMealRequest(meal_description=record["input"]["message"])
    first = asyncio.run(_script_provider(record).parse_meal(request))
    second = asyncio.run(_script_provider(changed).parse_meal(request))
    assert first.value == second.value


def test_numeric_format_adaptation_does_not_guess_catalog_identity() -> None:
    from evals.evaluate_meal import _score_case

    record = json.loads(_dataset().read_text().splitlines()[0])
    actual = _matching_observation(record)
    actual["resolved_foods"][0]["quantity_grams"] = "150.000"
    assert _score_case(record, actual)["business"]["resolved_foods"] is True
    actual["resolved_foods"][0]["stable_id"] = "fdc-foundation-rice-white-cooked"
    assert _score_case(record, actual)["business"]["resolved_foods"] is False


@pytest.mark.parametrize("mutation", ["operation", "ledger_sequence", "scenario", "real_model"])
def test_runner_evidence_cannot_be_replaced_with_assertion_bits(mutation) -> None:
    from evals.evaluate_meal import _score_case

    record = json.loads(_dataset().read_text().splitlines()[0])
    actual = _matching_observation(record)
    if mutation == "operation":
        actual["raw_operations"] = []
    elif mutation == "ledger_sequence":
        actual["ledger_events"][1]["seq"] = actual["ledger_events"][0]["seq"]
    elif mutation == "scenario":
        actual["scenario_evidence"]["checkpoint_reopened"] = False
    else:
        actual["runner_version"] = "unverified-runner"
    assert not all(_score_case(record, actual)["business"].values())


def test_real_ledger_events_do_not_invent_missing_legacy_stages() -> None:
    from evals.evaluate_meal import _score_case

    record = json.loads(_dataset().read_text().splitlines()[0])
    actual = _matching_observation(record)
    actual["ledger_events"] = [{"seq": 1, "event_type": "running"}, {"seq": 2, "event_type": "completed_validated"}]
    actual["events"] = ["running", "completed"]
    scores = _score_case(record, actual)["business"]
    assert scores["event_evidence"] is True
    assert scores["events"] is False


def test_unaccounted_identifiers_are_resolved_only_from_recorded_item_names() -> None:
    from evals.evaluate_meal import _score_case

    record = json.loads(_dataset().read_text().splitlines()[9])
    actual = _matching_observation(record)
    actual["report"]["unaccounted_items"] = ["unknown-1"]
    actual["item_names"] = {"unknown-1": "火星菜"}
    assert _score_case(record, actual)["business"]["report.unaccounted_items"] is True
    actual["item_names"] = {}
    assert _score_case(record, actual)["business"]["report.unaccounted_items"] is False


def test_code_eval_rejects_rehashed_wrong_business_scores(tmp_path: Path, synthetic_code_evidence: Path) -> None:
    from evals import evaluate_meal as evaluator

    payload = json.loads(synthetic_code_evidence.read_text())
    payload["cases"][0]["observed"]["state"] = "failed"
    payload.pop("evidence_hash")
    payload["evidence_hash"] = evaluator._sha256_bytes(evaluator._canonical_json(payload))
    result = tmp_path / "wrong-business.json"
    result.write_text(json.dumps(payload))

    with pytest.raises(evaluator.EvaluationContractError):
        evaluator.verify_code_eval(dataset=_dataset(), result=result)


def _matching_observation(record):
    """Unit-test input only: never used as runner or committed execution evidence."""
    from evals.meal_runner import EVENT_PROJECTION_VERSION, RUNNER_VERSION, scenario_checks

    expected = record["expected"]
    nutrients = dict.fromkeys(("energy_kcal", "protein_g", "fat_g", "carbohydrate_g"), "0.0")
    report = copy.deepcopy(expected["report"])
    if report is not None:
        count = report["items"]
        totals = report.get("totals", dict(nutrients))
        references = report.pop("source_references", [])
        report["items"] = [{**(dict(totals) if index == 0 else dict(nutrients)),
                            **(references[index] if index < len(references) else {})} for index in range(count)]
        report["totals"] = totals if report.pop("total") else {}
        report["questions"] = report.pop("question_fields")
    # The partial fixture explicitly declares no total; there are no item amounts to sum.
    return {
        "state": "failed" if expected["state"] == "terminal" else expected["state"],
        "trace": copy.deepcopy(expected["trace"]), "events": copy.deepcopy(expected["events"]),
        "report": report, "resolved_foods": copy.deepcopy(expected["resolved_foods"]),
        "forbidden_outcomes": {"provider_nutrition_value": True, "chain_of_thought": True},
        "provider_calls": ["parse_meal"], "checkpoint_reopened": True, "state_digest": "0" * 64,
        "runner_version": RUNNER_VERSION, "event_projection_version": EVENT_PROJECTION_VERSION,
        "raw_operations": [{"phase": "case", "operation": operation} for operation in expected["trace"]],
        "ledger_events": [{"seq": index, "event_type": event} for index, event in enumerate(expected["events"], 1)],
        "scenario_evidence": dict.fromkeys(scenario_checks(record), True),
    }


@pytest.fixture
def synthetic_code_evidence(tmp_path: Path) -> Path:
    """Exercise real validation with synthetic observations and current source hashes."""
    from evals import evaluate_meal

    payload = current_meal_fixture("phase2-code-eval.json")
    payload["schema_version"] = evaluate_meal.EVALUATOR_VERSION
    payload["rubric_version"] = evaluate_meal.RUBRIC_VERSION
    payload["scoring_version"] = evaluate_meal.SCORING_VERSION
    payload["dataset_hash"] = evaluate_meal.file_hash(_dataset())
    payload.update(evidence_scope="synthetic_provider_real_service_graph_postgres",
                   real_model_evaluated=False, sse_transport_evaluated=False)
    payload["implementation_hashes"] = evaluate_meal._implementation_hashes(Path.cwd())
    records = [json.loads(line) for line in _dataset().read_text().splitlines()]
    for row, record in zip(payload["cases"], records, strict=True):
        row["case_id"] = record["case_id"]
        row["execution"]["runner"] = evaluate_meal.EXECUTION_RUNNER
        row["case_hash"] = record["case_hash"]
        row["observed"] = _matching_observation(record)
        row["assertions"] = evaluate_meal._score_case(record, row["observed"])
    payload["summary"] = evaluate_meal._summary(payload["cases"])
    payload["decision"] = evaluate_meal._decision(payload["cases"])
    payload.pop("evidence_hash")
    payload["evidence_hash"] = evaluate_meal._sha256_bytes(evaluate_meal._canonical_json(payload))
    path = tmp_path / "synthetic-code-eval.json"
    path.write_text(json.dumps(payload))
    return path


def test_code_eval_rejects_source_drift(monkeypatch: pytest.MonkeyPatch, synthetic_code_evidence: Path) -> None:
    from evals import evaluate_meal

    evidence = synthetic_code_evidence
    payload = json.loads(evidence.read_text(encoding="utf-8"))
    hashes = dict(payload["implementation_hashes"])
    hashes["runtime"] = "0" * 64 if hashes["runtime"] != "0" * 64 else "1" * 64
    monkeypatch.setattr(evaluate_meal, "_implementation_hashes", lambda _: hashes)

    with pytest.raises(evaluate_meal.EvaluationContractError, match="implementation hash is stale"):
        evaluate_meal.verify_code_eval(dataset=_dataset(), result=evidence)


@pytest.mark.parametrize("field,legacy", [
    ("schema_version", "phase2-code-eval.v1"),
    ("scoring_version", "phase02-business-scoring.v3"),
    ("rubric_version", "phase02-rubric.v1"),
])
def test_code_eval_rejects_rehashed_legacy_protocol_versions(synthetic_code_evidence, field, legacy):
    from evals import evaluate_meal as evaluator

    payload = json.loads(synthetic_code_evidence.read_text())
    payload[field] = legacy
    payload.pop("evidence_hash")
    payload["evidence_hash"] = evaluator._sha256_bytes(evaluator._canonical_json(payload))
    synthetic_code_evidence.write_text(json.dumps(payload))
    with pytest.raises(evaluator.EvaluationContractError, match="version"):
        evaluator.verify_code_eval(dataset=_dataset(), result=synthetic_code_evidence)


def test_release_failure_fixtures_cover_each_required_gate() -> None:
    from evals.evaluate_meal import REQUIRED_FAILURE_FIXTURES, load_failure_fixtures

    fixtures = load_failure_fixtures(Path("evals/release-failures.json"))
    assert REQUIRED_FAILURE_FIXTURES <= {fixture["id"] for fixture in fixtures}


def _synthetic_signoff_payload() -> dict[str, object]:
    """Exercise validator identity rules without producing a human-signoff artifact."""
    from evals.evaluate_meal import RUBRIC_VERSION, file_hash

    records = [json.loads(line) for line in _dataset().read_text(encoding="utf-8").splitlines()]
    dataset_hash = file_hash(_dataset())
    code_eval_hash = file_hash(Path("tests/fixtures/eval_history/phase2-code-eval.json"))
    reviewers = [
        {"pseudonym": "yu-nutritionist", "role": "nutritionist"},
        {"pseudonym": "chen-food-data-admin", "role": "food_composition_data_steward"},
    ]
    confirmations = {
        "food_code": True,
        "blocking_fields": True,
        "household_portion_auditability": True,
        "authoritative_values": True,
        "hard_validation": True,
    }
    reviews: list[dict[str, object]] = []
    judge_scores: list[dict[str, object]] = []
    for record in records:
        is_medium = record["category"] == "missing_ambiguity"
        for reviewer in reviewers:
            review: dict[str, object] = {
                "case_id": record["case_id"],
                "role": reviewer["role"],
                "pseudonym": reviewer["pseudonym"],
                "rubric_version": RUBRIC_VERSION,
                "dataset_hash": dataset_hash,
                "code_eval_hash": code_eval_hash,
                "confirmations": copy.deepcopy(confirmations),
            }
            if is_medium:
                review["medium_human_score"] = 4
            reviews.append(review)
        if is_medium:
            judge_scores.append(
                {
                    "case_id": record["case_id"],
                    "rubric_version": RUBRIC_VERSION,
                    "dataset_hash": dataset_hash,
                    "code_eval_hash": code_eval_hash,
                    "score": 4,
                }
            )
    return {
        "schema_version": "expert-signoff.v1",
        "rubric_version": RUBRIC_VERSION,
        "dataset_hash": dataset_hash,
        "code_eval_hash": code_eval_hash,
        "reviewers": reviewers,
        "reviews": reviews,
        "judge_scores": judge_scores,
    }


def _rebind_release_inputs(signoff: dict[str, object], promptfoo: dict[str, object], code_eval: Path) -> None:
    """Keep synthetic release assertions independent from the committed human evidence."""

    from evals.evaluate_meal import file_hash

    dataset_hash = file_hash(_dataset())
    signoff["dataset_hash"] = dataset_hash
    promptfoo["dataset_hash"] = dataset_hash
    code_eval_hash = file_hash(code_eval)
    signoff["code_eval_hash"] = code_eval_hash
    reviews = signoff.get("reviews")
    judges = signoff.get("judge_scores")
    assert isinstance(reviews, list) and isinstance(judges, list)
    for review in reviews:
        assert isinstance(review, dict)
        review["code_eval_hash"] = code_eval_hash
        review["dataset_hash"] = dataset_hash
    for judge in judges:
        assert isinstance(judge, dict)
        judge["code_eval_hash"] = code_eval_hash
        judge["dataset_hash"] = dataset_hash
    promptfoo["code_eval_hash"] = code_eval_hash


def _validate_signoff_without_machine_evidence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, payload: dict[str, object]) -> None:
    from evals import evaluate_meal

    monkeypatch.setattr(evaluate_meal, "verify_code_eval", lambda **_: {})
    signoff = tmp_path / "expert-signoff.json"
    signoff.write_text(json.dumps(payload), encoding="utf-8")
    evaluate_meal.validate_signoff(
        dataset=_dataset(), code_eval=Path("tests/fixtures/eval_history/phase2-code-eval.json"), signoff=signoff
    )


def test_signoff_allows_a_stable_real_reviewer_to_sign_multiple_cases(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _validate_signoff_without_machine_evidence(monkeypatch, tmp_path, _synthetic_signoff_payload())


def test_signoff_rejects_duplicate_role_review_for_one_case(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from evals.evaluate_meal import EvaluationContractError

    payload = _synthetic_signoff_payload()
    reviews = payload["reviews"]
    assert isinstance(reviews, list)
    reviews.append(copy.deepcopy(reviews[0]))
    with pytest.raises(EvaluationContractError, match="duplicate role review"):
        _validate_signoff_without_machine_evidence(monkeypatch, tmp_path, payload)


def test_signoff_rejects_review_that_does_not_match_stable_roster_role(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from evals.evaluate_meal import EvaluationContractError

    payload = _synthetic_signoff_payload()
    reviews = payload["reviews"]
    assert isinstance(reviews, list) and isinstance(reviews[0], dict)
    reviews[0]["role"] = "food_composition_data_steward"
    with pytest.raises(EvaluationContractError, match="does not match reviewer roster"):
        _validate_signoff_without_machine_evidence(monkeypatch, tmp_path, payload)


@pytest.mark.parametrize("business_mismatch", [False, True])
def test_release_recomputes_metrics_from_hash_bound_pairs(
    tmp_path: Path, synthetic_code_evidence: Path, business_mismatch: bool
) -> None:
    from evals import evaluate_meal as evaluator
    from evals.release_meal import build_release, verify_release

    dataset = _dataset()
    code_eval = synthetic_code_evidence
    if business_mismatch:
        payload = json.loads(code_eval.read_text())
        row = payload["cases"][0]
        row["observed"]["state"] = "failed"
        record = json.loads(dataset.read_text().splitlines()[0])
        row["assertions"] = evaluator._score_case(record, row["observed"])
        payload["summary"] = evaluator._summary(payload["cases"])
        payload["decision"] = evaluator._decision(payload["cases"])
        payload.pop("evidence_hash")
        payload["evidence_hash"] = evaluator._sha256_bytes(evaluator._canonical_json(payload))
        code_eval.write_text(json.dumps(payload))
    signoff = current_meal_fixture("expert-signoff-phase2.json")
    promptfoo = current_meal_fixture("promptfoo-release-phase2-v4.json")
    _rebind_release_inputs(signoff, promptfoo, code_eval)
    medium_ids = [f"meal-{number:03d}" for number in range(6, 11)]
    paired_scores = dict(zip(medium_ids, [3, 4, 4, 5, 5], strict=True))
    for review in signoff["reviews"]:
        if review["case_id"] in medium_ids:
            review["medium_human_score"] = paired_scores[review["case_id"]]
    for judge in signoff["judge_scores"]:
        judge["score"] = paired_scores[judge["case_id"]]
    promptfoo["judge_scores"] = paired_scores
    for call in promptfoo["calls"]:
        if call["case_id"] in medium_ids:
            call["judge_score"] = paired_scores[call["case_id"]]
    signoff_path = tmp_path / "signoff.json"
    promptfoo_path = tmp_path / "promptfoo.json"
    release_path = tmp_path / "release.json"
    signoff_path.write_text(json.dumps(signoff), encoding="utf-8")
    promptfoo_path.write_text(json.dumps(promptfoo), encoding="utf-8")

    release = build_release(
        dataset=dataset,
        code_eval=code_eval,
        signoff=signoff_path,
        promptfoo=promptfoo_path,
        output=release_path,
    )

    assert release["metrics"]["spearman"] == 1.0
    assert release["checks"]["business_results_match"] is not business_mismatch
    if business_mismatch:
        assert release["decision"] == "FAIL"
        with pytest.raises(evaluator.EvaluationContractError, match="not PASS"):
            verify_release(release_path)
    else:
        assert release["decision"] == "PASS"
        assert verify_release(release_path)["decision"] == "PASS"


@pytest.mark.parametrize("mutation", ["state", "trace", "events", "food", "grams", "items", "total", "sum", "partial", "unaccounted", "questions", "source", "disclaimer", "forbidden"])
def test_wrong_business_result_fails_independently_of_safety_checks(mutation: str) -> None:
    from evals.evaluate_meal import _score_case

    record = json.loads(_dataset().read_text().splitlines()[0])
    actual = _matching_observation(record)
    assert all(_score_case(record, actual)["business"].values())
    if mutation == "state":
        actual["state"] = "failed"
    elif mutation in {"trace", "events"}:
        actual[mutation] = []
    elif mutation == "food":
        actual["resolved_foods"][0]["stable_id"] = "wrong-food"
    elif mutation == "grams":
        actual["resolved_foods"][0]["quantity_grams"] = "999"
    elif mutation == "items":
        actual["report"]["items"] = []
    elif mutation == "total":
        del actual["report"]["totals"]
    elif mutation == "sum":
        actual["report"]["totals"]["energy_kcal"] = "999"
    elif mutation == "partial":
        actual["report"]["is_partial"] = True
    elif mutation == "unaccounted":
        actual["report"]["unaccounted_items"] = ["missing"]
    elif mutation == "questions":
        del actual["report"]["questions"]
    elif mutation == "source":
        actual["report"]["items"][0]["source_url"] = "https://example.test/invented"
    elif mutation == "disclaimer":
        actual["report"]["disclaimer"] = "wrong"
    else:
        actual["forbidden_outcomes"]["chain_of_thought"] = False
    scores = _score_case(record, actual)
    assert not all(scores["business"].values())


@pytest.mark.parametrize("mutation", ["summary", "decision", "case_hash", "assertions", "boolean_type"])
def test_code_evidence_rejects_rehashed_scoring_tampering(synthetic_code_evidence: Path, mutation: str) -> None:
    from evals import evaluate_meal as evaluator

    payload = json.loads(synthetic_code_evidence.read_text())
    if mutation == "summary":
        payload["summary"]["business_pass_percent"] = 0
    elif mutation == "decision":
        payload["decision"] = "FAIL"
    elif mutation == "case_hash":
        payload["cases"][0]["case_hash"] = "0" * 64
    elif mutation == "assertions":
        payload["cases"][0]["assertions"]["business"] = {}
    else:
        payload["cases"][0]["assertions"]["business"]["state"] = 1
    payload.pop("evidence_hash")
    payload["evidence_hash"] = evaluator._sha256_bytes(evaluator._canonical_json(payload))
    synthetic_code_evidence.write_text(json.dumps(payload))
    with pytest.raises(evaluator.EvaluationContractError):
        evaluator.verify_code_eval(dataset=_dataset(), result=synthetic_code_evidence)


def test_cli_rejects_valid_business_fail_report(synthetic_code_evidence: Path) -> None:
    from evals import evaluate_meal as evaluator

    payload = json.loads(synthetic_code_evidence.read_text())
    record = json.loads(_dataset().read_text().splitlines()[0])
    row = payload["cases"][0]
    row["observed"]["resolved_foods"][0]["quantity_grams"] = "999"
    row["assertions"] = evaluator._score_case(record, row["observed"])
    payload["summary"] = evaluator._summary(payload["cases"])
    payload["decision"] = evaluator._decision(payload["cases"])
    payload.pop("evidence_hash")
    payload["evidence_hash"] = evaluator._sha256_bytes(evaluator._canonical_json(payload))
    synthetic_code_evidence.write_text(json.dumps(payload))

    assert payload["summary"]["critical_pass_percent"] == 100
    assert payload["summary"]["high_pass_percent"] >= 95
    assert evaluator.verify_code_eval(dataset=_dataset(), result=synthetic_code_evidence)["decision"] == "FAIL"
    assert evaluator.main(["verify-code-eval", "--dataset", str(_dataset()), "--result", str(synthetic_code_evidence)]) == 1


def test_release_verifier_rejects_rehashed_report_without_business_gate(tmp_path: Path) -> None:
    from evals.evaluate_meal import EvaluationContractError, _canonical_json, _sha256_bytes
    from evals.release_meal import verify_release

    payload = current_meal_fixture("phase2-release.json")
    payload["decision"] = "PASS"
    payload["checks"] = dict.fromkeys(payload["checks"], True)
    payload.pop("evidence_hash")
    payload["evidence_hash"] = _sha256_bytes(_canonical_json(payload))
    path = tmp_path / "missing-gate.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(EvaluationContractError, match="business-results gate"):
        verify_release(path)


def test_release_fails_closed_for_constant_real_medium_pairs(
    tmp_path: Path, synthetic_code_evidence: Path
) -> None:
    from evals.evaluate_meal import EvaluationContractError
    from evals.release_meal import build_release, verify_release

    release_path = tmp_path / "release.json"
    signoff = current_meal_fixture("expert-signoff-phase2.json")
    promptfoo = current_meal_fixture("promptfoo-release-phase2-v4.json")
    _rebind_release_inputs(signoff, promptfoo, synthetic_code_evidence)
    signoff_path = tmp_path / "signoff.json"
    promptfoo_path = tmp_path / "promptfoo.json"
    signoff_path.write_text(json.dumps(signoff), encoding="utf-8")
    promptfoo_path.write_text(json.dumps(promptfoo), encoding="utf-8")
    release = build_release(
        dataset=_dataset(),
        code_eval=synthetic_code_evidence,
        signoff=signoff_path,
        promptfoo=promptfoo_path,
        output=release_path,
    )

    assert release["decision"] == "FAIL"
    assert release["metrics"]["spearman"] is None
    assert release["checks"]["spearman_at_least_0_70"] is False
    with pytest.raises(EvaluationContractError, match="not PASS"):
        verify_release(release_path)
