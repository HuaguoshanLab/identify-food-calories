"""Dataset scores keep explicit denominators and mirror both success and failure."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from evals.contracts import (
    ContractError,
    ARCHIVED_DATASET,
    DEFAULT_DATASET,
    MODEL_DATASET,
    Dataset,
    digest,
    load_dataset,
)
from evals.langfuse_dataset import (
    metric_points,
    publish_dataset,
    safe_output,
    stable_id,
)


def test_no_targets_or_empty_foods_do_not_inflate_metrics():
    data = load_dataset(ARCHIVED_DATASET)
    unknown = next(
        c
        for c in data.cases
        if c.suite == "search" and not c.expected["target_food_ids"]
    )
    row = {"passed": False, "checks": {"action": False}, "ranking_metrics": None}
    assert metric_points(unknown, row) == {
        "case_pass_rate": 0,
        "retrieval_action_accuracy": 0,
    }
    missing = next(c for c in data.cases if c.id == "meal-weight")
    assert metric_points(missing, {"passed": True, "checks": {"totals": True}}) == {
        "case_pass_rate": 1
    }


def test_numeric_metrics_preserve_rank_and_incorrect_nutrition():
    data = load_dataset(ARCHIVED_DATASET)
    positive = next(
        c for c in data.cases if c.suite == "search" and c.expected["target_food_ids"]
    )
    values = metric_points(
        positive,
        {
            "passed": True,
            "checks": {"action": True},
            "ranking_metrics": {"recall_at_3": 1, "reciprocal_rank": 0.5},
        },
    )
    assert values["mrr_at_3"] == 0.5
    meal = next(c for c in data.cases if c.id == "meal-grams")
    assert metric_points(
        meal,
        {"passed": False, "checks": {"food_identity_and_grams": True, "totals": False}},
    ) == {
        "case_pass_rate": 0,
        "food_and_grams_accuracy": 1,
        "nutrition_totals_accuracy": 0,
    }


def test_nested_provider_data_is_not_exported():
    case = next(c for c in load_dataset(ARCHIVED_DATASET).cases if c.suite == "search")
    output = safe_output(
        case,
        {
            "observed": {
                "api_key": "forbidden",
                "ranking": ["food:rice-v1"],
                "graph_semantics": {
                    "direct": {
                        "action": "PASS",
                        "api_key": "forbidden",
                        "selected_id": "food:rice-v1",
                        "candidate_ids": [],
                    }
                },
            }
        },
    )
    assert "forbidden" not in str(output)
    assert output["retrieval"]["selected_id"] == "food:rice-v1"


def test_invalid_evidence_is_rejected_before_constructing_client(monkeypatch):
    from evals import langfuse_dataset as module

    constructed = []

    def fail(*args):
        raise ContractError("stale report")

    monkeypatch.setattr(module, "verify_report", fail)
    with pytest.raises(ContractError):
        publish_dataset(
            Path("report"),
            DEFAULT_DATASET,
            client_factory=lambda: constructed.append(True),
        )
    assert constructed == []


def test_real_text_export_has_separate_identity_and_requires_reviewed_capture():
    from evals.langfuse_dataset import export_profile

    draft = load_dataset(MODEL_DATASET)
    report = {
        "mode": "model-replay",
        "capture_hash": "a" * 64,
        "evidence_scope": {"real_reasoning": True},
    }
    with pytest.raises(ContractError, match="independently reviewed"):
        export_profile(draft, report)
    payload = draft.model_dump(mode="json")
    payload.update(
        evidence="independently_reviewed",
        review={
            "reviewer": "unit-test reviewer, not a real approval",
            "label_source": "unit-test fixture only",
            "reviewed_cases_sha256": digest(
                [c.model_dump(mode="json") for c in draft.cases]
            ),
        },
    )
    reviewed = Dataset.model_validate(payload)
    profile = export_profile(reviewed, report)
    assert profile["dataset_prefix"] == "food-agent/real-text/"
    assert profile["run_prefix"] == "real-text-replay"
    assert profile["trace_prefix"] == "真实文字评测"
    for invalid in [
        {**report, "mode": "fake"},
        {**report, "capture_hash": None},
        {**report, "evidence_scope": {"real_reasoning": False}},
    ]:
        with pytest.raises(ContractError):
            export_profile(reviewed, invalid)
    row = {"passed": True, "checks": {"food_identity_and_grams": True, "totals": True}}
    assert set(metric_points(reviewed.cases[0], row)) == {
        "case_pass_rate",
        "food_and_grams_accuracy",
        "nutrition_totals_accuracy",
    }


def test_unreviewed_real_export_stops_before_external_client(monkeypatch):
    from evals import langfuse_dataset as module

    constructed = []
    monkeypatch.setattr(
        module,
        "verify_report",
        lambda *args: {
            "mode": "model-replay",
            "capture_hash": "a" * 64,
            "evidence_scope": {"real_reasoning": True},
        },
    )
    monkeypatch.setattr(
        module, "load_dataset", lambda *args: load_dataset(MODEL_DATASET)
    )
    with pytest.raises(ContractError, match="independently reviewed"):
        publish_dataset(
            Path("report"),
            MODEL_DATASET,
            client_factory=lambda: constructed.append(True),
        )
    assert constructed == []


@pytest.mark.parametrize("mode", ["fake", "model-replay"])
def test_dataset_run_contains_failed_case_and_stable_ids(monkeypatch, mode):
    from evals import langfuse_dataset as module

    original = load_dataset(DEFAULT_DATASET if mode == "fake" else MODEL_DATASET)
    case = original.cases[0]
    data = original.model_copy(update={"cases": [case]})
    if mode == "model-replay":
        payload = data.model_dump(mode="json")
        payload.update(
            evidence="independently_reviewed",
            review={
                "reviewer": "unit-test reviewer, not a real approval",
                "label_source": "unit-test fixture only",
                "reviewed_cases_sha256": digest([case.model_dump(mode="json")]),
            },
        )
        data = Dataset.model_validate(payload)
    report = {
        "dataset_hash": "a" * 64,
        "source_hashes": {},
        "dataset_version": data.dataset_version,
        "schema_version": "agent-evaluator.v3",
        "mode": mode,
        "capture_hash": "d" * 64 if mode == "model-replay" else None,
        "evidence_hash": "b" * 64,
        "decision": "FAIL",
        "evidence_scope": {"real_reasoning": mode == "model-replay"},
        "cases": [
            {
                "case_id": case.id,
                "case_hash": "c" * 64,
                "passed": False,
                "checks": {"food_identity_and_grams": True, "totals": False},
                "observed": {"status": "failed", "api_key": "forbidden"},
            }
        ],
    }
    monkeypatch.setattr(module, "verify_report", lambda *args: report)
    monkeypatch.setattr(module, "load_dataset", lambda *args: data)
    items = []
    links = []
    scores = []
    observations = []
    trace_io = []

    class Client:
        def auth_check(self):
            return True

        def create_dataset(self, **kw):
            return SimpleNamespace(id="dataset", project_id="project")

        def create_dataset_item(self, **kw):
            items.append(kw)

        @contextmanager
        def start_as_current_observation(self, **kw):
            assert "forbidden" not in str(kw)
            observations.append(kw)
            yield SimpleNamespace(
                id="observation", set_trace_io=lambda **args: trace_io.append(args)
            )

        def create_score(self, **kw):
            scores.append(kw)

        def flush(self):
            pass

        def get_dataset_run(self, **kw):
            return SimpleNamespace(
                dataset_run_items=[
                    SimpleNamespace(dataset_item_id=x["id"]) for x in items
                ]
            )

        @property
        def api(self):
            def create(**kw):
                links.append(kw)
                return SimpleNamespace(dataset_run_id="run")

            return SimpleNamespace(dataset_run_items=SimpleNamespace(create=create))

    result = publish_dataset(Path("report"), DEFAULT_DATASET, client_factory=Client)
    assert result["case_count"] == 1
    assert result["metrics"]["nutrition_totals_accuracy"] == {
        "value": 0,
        "sample_count": 1,
        "description": module.METRIC_DESCRIPTIONS["nutrition_totals_accuracy"],
    }
    assert items[0]["id"] == stable_id("a" * 64 + ":" + case.id)
    assert items[0]["expected_output"] == case.expected
    assert "provider_fixture" not in str(items)
    assert observations[0]["name"] == (
        "评测 · 餐食分析 · 明确克数 [meal-grams]"
        if mode == "fake"
        else "真实文字评测 · 餐食分析 · 明确克数 [model-grams]"
    )
    assert observations[0]["metadata"]["evidence"] == data.evidence
    assert observations[0]["metadata"]["mode"] == mode
    if mode == "model-replay":
        assert result["dataset_name"].startswith("food-agent/real-text/")
        assert result["run_name"].startswith("real-text-replay-")
        assert "real_embedding_quality" not in observations[0]["metadata"]
        assert set(s["name"] for s in scores).isdisjoint({"召回率@3", "倒数排名均值@3"})
    assert trace_io == [
        {"input": items[0]["input"], "output": observations[0]["output"]}
    ]
    assert trace_io[0]["output"]["evaluation"]["failed_checks"] == ["totals"]
    details = trace_io[0]["output"]["evaluation"]
    assert details["checks"] == [
        {"id": "food_identity_and_grams", "name": "食物身份与克数", "passed": True},
        {"id": "totals", "name": "四项营养总量", "passed": False},
    ]
    assert details["failures"][0]["name"] == "四项营养总量"
    assert details["failures"][0]["expected"] == case.expected["totals"]
    assert details["failures"][0]["actual"] is None
    assert "实际" in details["failures"][0]["reason"]
    assert len(links) == 1
    assert next(s for s in scores if s["name"] == "用例通过率")["value"] == 0
    assert {s["name"] for s in scores} == {
        "用例通过率",
        "食物与克数准确率",
        "营养总量准确率",
    }
    assert all(s["data_type"] == "NUMERIC" for s in scores)
    assert len({s["score_id"] for s in scores}) == len(scores)


def test_failure_details_explain_actual_mismatches_without_changing_verdict():
    from evals.langfuse_results import evaluation_details

    cases = load_dataset(DEFAULT_DATASET).cases
    case = next(c for c in cases if c.id == "meal-preparation")
    row = {
        "passed": False,
        "checks": {"status": False, "questions": False},
        "observed": {
            "status": "completed",
            "question_fields": [],
            "api_key": "forbidden",
        },
    }
    details = evaluation_details(case, row, {"case_pass_rate": 0})
    assert details["failures"][0]["expected"] == "waiting_input"
    assert details["failures"][0]["actual"] == "completed"
    assert details["failures"][1]["expected"] == ["preparation"]
    assert details["failures"][1]["actual"] == []
    assert "forbidden" not in str(details)
    assert details["passed"] is False
    assert all(c["passed"] is False for c in details["checks"])
    search = next(c for c in load_dataset(ARCHIVED_DATASET).cases if c.id == "food_search-020")
    excluded = search.expected["excluded_food_ids"][0]
    failure = evaluation_details(
        search,
        {
            "passed": False,
            "checks": {"excluded": False},
            "observed": {"ranking": [excluded]},
        },
        {},
    )["failures"][0]
    assert failure["actual"] == [excluded]
    assert failure["expected"] == []
    assert "不合格" in failure["name"]


def test_dataset_input_preserves_resume_context_without_provider_fixture():
    from evals.langfuse_dataset import safe_input, trace_name

    data = load_dataset(DEFAULT_DATASET)
    case = next(c for c in data.cases if c.id == "meal-resume")
    value = safe_input(case)
    assert value["history"] == ["米饭"]
    assert value["resume_payload"] == {"answers": {"rice-1": {"grams": "100"}}}
    assert "provider_fixture" not in str(value)
    assert len({trace_name(c) for c in data.cases}) == len(data.cases)
    search = next(c for c in load_dataset(ARCHIVED_DATASET).cases if c.id == "food_search-021")
    assert trace_name(search) == "评测 · 食物检索 · 向量服务超时降级 [food_search-021]"


def test_pinned_server_adapter_accepts_actual_v3_shape_without_fabricated_v4_fields(
    monkeypatch,
):
    import httpx
    from evals.langfuse_v3 import Langfuse3DatasetClient

    for key, value in {
        "LANGFUSE_BASE_URL": "http://example.test",
        "LANGFUSE_PUBLIC_KEY": "pk-test",
        "LANGFUSE_SECRET_KEY": "sk-test",
    }.items():
        monkeypatch.setenv(key, value)
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.path == "/api/public/datasets" and request.method == "GET":
            return httpx.Response(200, json={"data": []})
        if request.url.path == "/api/public/dataset-items":
            return httpx.Response(200, json={"id": "item", "datasetId": "dataset"})
        if request.url.path == "/api/public/dataset-run-items":
            return httpx.Response(200, json={"datasetRunId": "run"})
        if "/runs/" in request.url.path:
            return httpx.Response(
                200, json={"datasetRunItems": [{"datasetItemId": "item"}]}
            )
        return httpx.Response(200, json={"id": "dataset", "projectId": "project"})

    http = httpx.Client(
        base_url="http://example.test", transport=httpx.MockTransport(handler)
    )
    client = Langfuse3DatasetClient(
        http_client=http, tracing=SimpleNamespace(flush=lambda: None)
    )
    try:
        assert client.auth_check()
        assert client.create_dataset(name="synthetic").project_id == "project"
        client.create_dataset_item(
            dataset_name="synthetic", expected_output={"status": "completed"}, id="item"
        )
        assert (
            client.api.dataset_run_items.create(
                run_name="run",
                dataset_item_id="item",
                trace_id="trace",
                observation_id="span",
                run_description="synthetic",
                metadata={},
            ).dataset_run_id
            == "run"
        )
        assert (
            client.get_dataset_run(dataset_name="synthetic", run_name="run")
            .dataset_run_items[0]
            .dataset_item_id
            == "item"
        )
    finally:
        client.close()
    assert not any("/projects" in url for url in seen)
