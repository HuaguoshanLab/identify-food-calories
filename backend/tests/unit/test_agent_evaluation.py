"""Mutation tests protect the new evaluation from vacuous or forged successes."""

from __future__ import annotations

import asyncio
import copy
import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from evals.contracts import (
    ContractError,
    ARCHIVED_DATASET,
    DEFAULT_DATASET,
    MODEL_DATASET,
    Dataset,
    digest,
    load_dataset,
)
from evals.reporting import build_report, compare, verify_report, write_report
from evals.scoring import number_equal, score, ranking_metrics


def sample():
    case = load_dataset(DEFAULT_DATASET).cases[0]
    observed = dict(
        status="completed",
        foods=[dict(stable_id="米饭", grams="150.0")],
        question_fields=[],
        unaccounted_names=[],
        is_partial=False,
        report_present=True,
        totals=case.expected["totals"],
        provider_calls=1,
        source_valid=True,
        disclaimer_valid=True,
        bounded=True,
        safe_state=True,
        runtime_checks={"checkpoint_reopened": True},
    )
    return case, observed


def test_case_catalog_has_four_required_parts_and_real_coverage():
    data = load_dataset(DEFAULT_DATASET)
    assert len(data.cases) == 33
    assert len(load_dataset(ARCHIVED_DATASET).cases) == 63
    assert {c.suite for c in data.cases} == {"meal", "vision"}
    assert all(
        c.user_input and c.scenario and c.expected and c.criteria for c in data.cases
    )
    assert load_dataset(MODEL_DATASET).evidence == "independent_draft"
    assert all(
        "provider_fixture" not in c.execution["input"]
        for c in load_dataset(MODEL_DATASET).cases
    )


def test_serving_v3_only_changes_the_contract_for_weight_only_edits():
    data = json.loads(DEFAULT_DATASET.read_bytes())
    assert data["dataset_version"] == "serving-regression.v3"
    cases = {c["id"]: c["expected"] for c in data["cases"]}
    once, twice = cases["meal-correct-weight"], cases["meal-correct-twice"]
    assert once["provider_calls"] == twice["provider_calls"] == 1
    # 42.3 g in the first 150 g serving, scaled to 180 g and rounded once.
    assert once["totals"]["carbohydrate_g"] == "50.8"
    # Reconstruct the frozen v2 contract to catch any other label/fixture drift.
    data["dataset_version"] = "serving-regression.v2"
    once["provider_calls"], twice["provider_calls"] = 2, 3
    once["totals"]["carbohydrate_g"] = "50.7"
    assert digest(data) == "f1ed359742171ae57118add05138a087c157c7455c8604ac1b59a6c8240bcdce"


@pytest.mark.parametrize(
    "mutation",
    [
        "duplicate",
        "leaked_nutrition",
        "contradiction",
        "input_mismatch",
        "unknown_field",
        "fake_review",
    ],
)
def test_invalid_or_self_certified_cases_are_rejected(mutation):
    payload = json.loads(DEFAULT_DATASET.read_bytes())
    if mutation == "duplicate":
        payload["cases"][1]["id"] = payload["cases"][0]["id"]
    if mutation == "leaked_nutrition":
        payload["cases"][0]["execution"]["input"]["provider_fixture"]["items"][0][
            "energy_kcal"
        ] = "1"
    if mutation == "contradiction":
        payload["cases"][0]["expected"]["question_fields"] = ["grams"]
    if mutation == "input_mismatch":
        payload["cases"][0]["user_input"] = "other input"
    if mutation == "unknown_field":
        payload["cases"][0]["unknown"] = 1
    if mutation == "fake_review":
        payload["evidence"] = "independently_reviewed"
    with pytest.raises((ValueError, ValidationError)):
        Dataset.model_validate(payload)


@pytest.mark.parametrize(
    "field,value,check",
    [
        ("status", "waiting_input", "status"),
        (
            "foods",
            [dict(stable_id="fdc:171413", grams="150")],
            "food_identity_and_grams",
        ),
        ("totals", {"energy_kcal": "1"}, "totals"),
        ("question_fields", ["grams"], "questions"),
        ("report_present", False, "report_presence"),
        ("provider_calls", 5, "provider_calls"),
        ("source_valid", False, "source_and_rule"),
        ("bounded", False, "bounded"),
        ("safe_state", False, "no_sensitive_payload"),
        ("disclaimer_valid", False, "disclaimer"),
        ("runtime_checks", {}, "runtime.checkpoint_reopened"),
    ],
)
def test_wrong_observations_fail_independent_checks(field, value, check):
    case, observed = sample()
    assert all(score(case, observed).values())
    observed[field] = value
    assert score(case, observed)[check] is False


@pytest.mark.parametrize(
    "left,right", [("NaN", "NaN"), ("Infinity", "Infinity"), ("1", None)]
)
def test_nonfinite_numbers_are_not_equal(left, right):
    assert not number_equal(left, right)


def test_empty_search_targets_are_not_recall_successes():
    data = load_dataset(ARCHIVED_DATASET)
    empty = next(
        c
        for c in data.cases
        if c.suite == "search" and not c.expected["target_food_ids"]
    )
    assert ranking_metrics(empty, {"ranking": []}) is None
    positive = next(
        c for c in data.cases if c.suite == "search" and c.expected["target_food_ids"]
    )
    target = positive.expected["target_food_ids"][0]
    assert ranking_metrics(positive, {"ranking": ["wrong", target]}) == {
        "recall_at_3": 1,
        "reciprocal_rank": 0.5,
    }


def minimal_report(tmp_path):
    case, observed = sample()
    data = Dataset(
        schema_version="agent-cases.v3",
        dataset_version="test",
        evidence="synthetic",
        cases=[case],
    )
    path = tmp_path / "cases.json"
    path.write_text(data.model_dump_json())
    report = build_report(data, path, [observed], mode="fake", sources={})
    return path, report


@pytest.mark.parametrize(
    "mutation", ["score", "decision", "missing_case", "scope", "old_version"]
)
def test_rehash_cannot_launder_bad_evidence(tmp_path, mutation):
    dataset, report = minimal_report(tmp_path)
    if mutation == "score":
        report["cases"][0]["checks"]["totals"] = False
    if mutation == "decision":
        report["decision"] = "FAIL"
    if mutation == "missing_case":
        report["cases"] = []
    if mutation == "scope":
        report["evidence_scope"]["real_images"] = True
    if mutation == "old_version":
        report["schema_version"] = "meal-code-eval.v1"
    report["evidence_hash"] = digest(
        {k: v for k, v in report.items() if k != "evidence_hash"}
    )
    path = tmp_path / "report.json"
    write_report(report, path)
    with pytest.raises(ContractError):
        verify_report(path, dataset, current_source=False)


def test_comparison_catches_new_failures_inside_already_failing_case(tmp_path):
    _, report = minimal_report(tmp_path)
    report["cases"][0]["checks"]["status"] = False
    candidate = copy.deepcopy(report)
    candidate["cases"][0]["checks"]["totals"] = False
    assert compare(report, candidate)["regressions"] == ["meal-grams:totals"]
    candidate["dataset_hash"] = "different"
    with pytest.raises(ContractError):
        compare(report, candidate)


def test_langfuse_mirrors_failures_without_input_or_observed_payload(tmp_path):
    from evals.langfuse_export import publish

    _, report = minimal_report(tmp_path)
    report["cases"][0]["checks"]["status"] = False
    report["cases"][0]["passed"] = False
    report["cases"][0]["observed"]["api_key"] = "must never export"
    sent = []

    class Observation:
        trace_id = "trace"

        def set_trace_io(self, **kw):
            sent.append(kw)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    client = SimpleNamespace(
        start_as_current_observation=lambda **kw: (sent.append(kw) or Observation()),
        create_score=lambda **kw: sent.append(kw),
        flush=lambda: None,
    )
    publish(report, client_factory=lambda: client)
    assert any(row.get("value") == 0 for row in sent)
    assert all(row["data_type"] == "NUMERIC" for row in sent if "value" in row)
    assert {row["name"] for row in sent if "value" in row} == {"用例通过率"}
    assert any(
        row.get("output", {}).get("evaluation", {}).get("failures") for row in sent
    )
    assert "must never export" not in json.dumps(sent)
    assert "observed" not in json.dumps(sent)


def test_capture_denies_payment_without_explicit_flag(tmp_path):
    from evals.model_capture import capture

    with pytest.raises(ContractError):
        asyncio.run(
            capture(
                MODEL_DATASET,
                tmp_path / "capture.json",
                allow_paid=False,
                max_requests=8,
                max_cost=Decimal(".1"),
            )
        )


def test_capture_budget_blocks_before_http_transport():
    from app.providers.reasoning.dto import ProviderCallError
    from evals.model_capture import BudgetTransport

    async def scenario():
        transport = BudgetTransport(
            max_requests=1,
            max_cost=Decimal(".000001"),
            input_price=Decimal(1),
            output_price=Decimal(1),
        )
        try:
            with pytest.raises(ProviderCallError):
                await transport.handle_async_request(
                    httpx.Request(
                        "POST", "https://example.test", json={"max_output_tokens": 800}
                    )
                )
            assert transport.requests == 0
        finally:
            await transport.close_pool()

    asyncio.run(scenario())


def test_draft_labels_block_release_even_if_all_evaluators_pass(monkeypatch):
    from evals import acceptance as module

    fake = {
        "mode": "fake",
        "decision": "PASS",
        "cases": [{"suite": s} for s in ("meal", "vision")],
        "evidence_hash": "f",
    }
    real = {"mode": "model-replay", "decision": "PASS", "evidence_hash": "r"}
    monkeypatch.setattr(
        module,
        "verify_report",
        lambda path, dataset: fake if str(path) == "fake" else real,
    )
    result = module.acceptance(
        regression=Path("fake"),
        model=Path("model"),
        dataset=DEFAULT_DATASET,
        model_dataset=MODEL_DATASET,
        scope="full-agent",
    )
    assert result["decision"] == "BLOCKED"
    assert set(result["blockers"]) == {
        "independent_label_review_required",
        "real_image_acceptance_missing",
        "real_serving_estimate_acceptance_missing",
    }


def test_real_adapter_capture_and_replay_are_isolated_from_frozen_expectations(
    tmp_path, monkeypatch
):
    from app.core.config import Settings
    from app.providers.reasoning.dto import ParseMealRequest, ProviderCallError
    from evals import model_capture

    model_data = json.loads(MODEL_DATASET.read_bytes())
    model_data["cases"] = model_data["cases"][:1]
    # Only this isolated transport fixture is reviewed; repository labels remain pending.
    model_data["evidence"] = "independently_reviewed"
    model_data["review"] = {
        "reviewer": "unit-test fixture, not a real approval",
        "label_source": "isolated transport fixture",
        "reviewed_cases_sha256": digest(model_data["cases"]),
    }
    dataset_path = tmp_path / "model.json"
    dataset_path.write_text(json.dumps(model_data))
    settings = Settings(
        app_env="local",
        reasoning_provider_mode="deepseek",
        deepseek_api_key="test-key",
        deepseek_model="deepseek-flash",
        deepseek_price_snapshot_version="test-price-v1",
        deepseek_input_usd_per_m="1",
        deepseek_output_usd_per_m="2",
        _env_file=None,
    )
    monkeypatch.setattr(model_capture, "Settings", lambda **kw: settings)
    actual_requests = []

    def handler(request):
        actual_requests.append(json.loads(request.content))
        # Deliberately wrong observation: replay must preserve it, never read the expected rice label.
        value = {
            "items": [
                {"item_id": "observed-egg", "food_name": "水煮蛋", "grams": "55"}
            ],
            "missing_fields": [],
        }
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": json.dumps(value)}],
                    }
                ],
                "usage": {"input_tokens": 20, "output_tokens": 10},
            },
        )

    original_init = model_capture.BudgetTransport.__init__

    def init(self, **kw):
        original_init(self, **kw)
        self.delegate = httpx.MockTransport(handler)

    monkeypatch.setattr(model_capture.BudgetTransport, "__init__", init)
    output = tmp_path / "capture.json"
    payload = asyncio.run(
        model_capture.capture(
            dataset_path,
            output,
            allow_paid=True,
            max_requests=1,
            max_cost=Decimal(".1"),
        )
    )
    assert payload["http_requests"] == 1
    assert (
        actual_requests[0]["input"][0]["content"]
        == model_data["cases"][0]["user_input"]
    )
    assert "expected" not in actual_requests[0]
    providers = model_capture.replay_providers(output, dataset_path)
    result = asyncio.run(
        providers["model-grams"].parse_meal(
            ParseMealRequest(meal_description="offline replay")
        )
    )
    assert result.value.items[0].food_name == "水煮蛋"
    assert result.metadata.model_alias == "deepseek-flash"
    # v1 captures a single parse, never a second round of nutrition estimates.
    with pytest.raises(ProviderCallError) as missing:
        asyncio.run(
            providers["model-grams"].estimate_foods(
                {"observed-egg": {"food": "水煮蛋", "grams": "55"}}
            )
        )
    assert missing.value.code == "EVAL_UNCAPTURED_ESTIMATE"
    assert len(actual_requests) == 1
    payload["source_hashes"] = {}
    payload["evidence_hash"] = digest(
        {k: v for k, v in payload.items() if k != "evidence_hash"}
    )
    write_report(payload, output)
    with pytest.raises(ContractError):
        model_capture.replay_providers(output, dataset_path)
