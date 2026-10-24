"""Contract tests use mock HTTP and never measure or claim real model quality."""

import asyncio
import json
from decimal import Decimal

import httpx
import pytest

from evals.contracts import ContractError, digest, file_hash, source_hashes
from evals.retrieval_capture import (
    EmbeddingCaptureTransport,
    load_capture,
    request_plan,
)
from evals.retrieval_contracts import (
    DATASET,
    ROOT,
    RetrievalLabel,
    catalog_plan,
    load_reviewed,
)
from evals.scoring import ranking_metrics, score


def mock_capture(path):
    """Protocol fixture; synthetic vectors only verify execution and isolation."""
    from app.providers.embedding.dto import EmbeddingResult

    dataset = load_reviewed()
    plan = catalog_plan(dataset)
    rows = []
    for spec in request_plan(plan, dataset):
        result = EmbeddingResult.model_validate(
            {
                "input_count": len(spec["names"]),
                "vectors": [{"values": [1.0] + [0.0] * 1023} for _ in spec["names"]],
                "metadata": {
                    "model_alias": "text-embedding-v4",
                    "embedding_version": "unit-only",
                    "usage": {
                        "input_tokens": 1,
                        "total_tokens": 1,
                        "cost_cny": "0.0000005",
                    },
                    "latency_ms": 0,
                },
            }
        )
        rows.append({**spec, "result": result.model_dump(mode="json"), "error": None})
    payload = {
        "schema_version": "real-retrieval-capture.v1",
        "dataset_hash": file_hash(DATASET),
        "source_hashes": source_hashes(),
        "plan": plan,
        "price_snapshot": {"version": "unit-only"},
        "max_cost_cny": "1.00",
        "per_attempt_cny": "0.01",
        "http_requests": len(rows),
        "reserved_cost_cny": str(Decimal("0.01") * len(rows)),
        "cases": rows,
    }
    payload["evidence_hash"] = digest(payload)
    path.write_text(json.dumps(payload))
    return payload


def test_review_approval_preserves_both_original_case_sets():
    reviewed = load_reviewed()
    draft = json.loads((ROOT / "evals/retrieval-review-draft.json").read_bytes())
    assert reviewed["cases"] == draft["cases"]
    raw = json.loads((ROOT / "evals/model-cases.json").read_bytes())
    approved = json.loads((ROOT / "evals/model-cases-reviewed.json").read_bytes())
    assert raw["cases"] == approved["cases"]
    assert approved["evidence"] == reviewed["evidence"] == "independently_reviewed"


@pytest.mark.parametrize("mutation", ["draft", "labels", "catalog"])
def test_changed_labels_or_catalog_cannot_inherit_approval(tmp_path, mutation):
    value = load_reviewed()
    if mutation == "draft":
        value["evidence"] = "independent_draft"
    if mutation == "labels":
        value["cases"][0]["proposed_action"] = "ASK"
    if mutation == "catalog":
        value["source_catalog"]["sha256"] = "0" * 64
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(value))
    with pytest.raises(ContractError):
        load_reviewed(path)


def test_index_plan_is_independent_of_relevance_labels():
    data = load_reviewed()
    expected = catalog_plan(data)
    data["cases"] = []
    assert catalog_plan(data) == expected
    assert expected["food_count"] == 24 and expected["name_count"] == 94


def test_http_budget_stops_before_retry_reaches_vendor():
    calls = []
    transport = EmbeddingCaptureTransport(
        max_cost=Decimal("0.02"),
        per_attempt=Decimal("0.01"),
        delegate=httpx.MockTransport(
            lambda request: (calls.append(request) or httpx.Response(503))
        ),
    )

    def request():
        return httpx.Request(
            "POST",
            "https://example.test/embedding",
            json={"model": "text-embedding-v4", "input": {"texts": ["米饭"]}},
        )

    async def exercise():
        await transport.handle_async_request(request())
        await transport.handle_async_request(request())
        from app.providers.reasoning.dto import ProviderCallError

        with pytest.raises(ProviderCallError):
            await transport.handle_async_request(request())
        await transport.close_pool()

    asyncio.run(exercise())
    assert len(calls) == transport.requests == 2
    assert transport.reserved == Decimal("0.02")


def test_real_capture_requires_review_before_settings_or_payment(tmp_path, monkeypatch):
    from evals import retrieval_capture

    monkeypatch.setattr(
        retrieval_capture,
        "Settings",
        lambda **kwargs: pytest.fail("unreviewed labels reached settings"),
    )
    with pytest.raises(ContractError, match="reviewed"):
        asyncio.run(
            retrieval_capture.capture(
                ROOT / "evals/retrieval-review-draft.json",
                tmp_path / "none",
                allow_paid=True,
                max_cost=Decimal("1"),
            )
        )


@pytest.mark.parametrize(
    "mutation", ["sources", "coverage", "budget", "space", "accounting"]
)
def test_capture_rehash_does_not_hide_invalid_evidence(tmp_path, mutation):
    path = tmp_path / "capture.json"
    value = mock_capture(path)
    if mutation == "sources":
        value["source_hashes"] = {}
    if mutation == "coverage":
        value["cases"].pop()
    if mutation == "budget":
        value["reserved_cost_cny"] = "1.01"
    if mutation == "space":
        value["plan"]["embedding_model"] = "fake"
    if mutation == "accounting":
        value["http_requests"] = 0
    value["evidence_hash"] = digest(
        {key: val for key, val in value.items() if key != "evidence_hash"}
    )
    path.write_text(json.dumps(value))
    with pytest.raises(ContractError):
        load_capture(path, DATASET)


def test_frozen_scorer_keeps_missed_targets_as_failures():
    case = RetrievalLabel.model_validate(load_reviewed()["cases"][0]).scoring_case()
    observed = {
        "assertions": {"versions": True},
        "ranking": [],
        "graph_semantics": {
            "direct": {"action": "ASK", "selected_id": None, "candidate_ids": []}
        },
    }
    assert score(case, observed)["action"] is False
    assert score(case, observed)["targets_in_top3"] is False
    assert ranking_metrics(case, observed) == {"recall_at_3": 0, "reciprocal_rank": 0}
    empty = next(
        RetrievalLabel.model_validate(row).scoring_case()
        for row in load_reviewed()["cases"]
        if not row["proposed_relevant_food_ids"]
    )
    assert ranking_metrics(empty, observed) is None


def test_query_failure_has_clear_chinese_reason_and_no_vector_export():
    from evals.langfuse_results import evaluation_details
    from evals.langfuse_dataset import safe_output

    case = RetrievalLabel.model_validate(load_reviewed()["cases"][0]).scoring_case()
    row = {
        "passed": False,
        "checks": {"execution": False},
        "observed": {
            "execution_error": "PROVIDER_TIMEOUT",
            "vectors": "must not export",
        },
    }
    details = evaluation_details(case, row, {"case_pass_rate": 0})
    assert "PROVIDER_TIMEOUT" in details["failures"][0]["reason"]
    assert "must not export" not in str(safe_output(case, row))


def test_publish_validates_before_constructing_client(monkeypatch):
    from evals import retrieval_run

    def invalid(*args):
        raise ContractError("tampered")

    monkeypatch.setattr(retrieval_run, "verify_report", invalid)
    with pytest.raises(ContractError, match="tampered"):
        retrieval_run.publish(
            None, None, None, client_factory=lambda: pytest.fail("unverified export")
        )


def test_real_search_export_profile_is_separate_from_fake_and_text(monkeypatch):
    from evals import retrieval_run, langfuse_dataset

    monkeypatch.setattr(
        retrieval_run, "verify_report", lambda *args: {"mode": "real-retrieval-replay"}
    )
    captured = []
    monkeypatch.setattr(
        langfuse_dataset,
        "_publish_verified",
        lambda data, report, profile, **kwargs: captured.append(
            (data, report, profile)
        ),
    )
    retrieval_run.publish(None, DATASET, None)
    dataset, report, profile = captured[0]
    assert dataset.evidence == "independently_reviewed"
    assert len(dataset.cases) == 30
    assert profile["dataset_prefix"] == "food-agent/real-retrieval/"
    assert profile["run_prefix"] == "real-retrieval-replay"
    assert profile["trace_prefix"] == "真实检索评测"
