"""Trace timing, privacy, failure isolation and request/thread context contracts."""

import asyncio
from contextlib import contextmanager
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.tracing import (
    DisabledTracingRuntime, TracingContextMiddleware, create_tracing_runtime,
    current_tracing, traced, tracing_scope,
)
from app.nutrition.schemas import FoodSearchInput, NutritionValues, QualifiedFood
from app.nutrition.service import NutritionService
from app.providers.embedding.fake import FakeEmbeddingProvider


class Client:
    def __init__(self, failure=None):
        self.records = []
        self.active = 0
        self.failure = failure
        self.exit_errors = []

    @contextmanager
    def start_as_current_observation(self, **payload):
        if self.failure == "start":
            raise RuntimeError("sensitive SDK error")
        updates = []
        self.records.append({**payload, "updates": updates})

        def update(**values):
            if self.failure == "update":
                raise RuntimeError("sensitive SDK error")
            updates.append(values)

        self.active += 1
        try:
            yield SimpleNamespace(update=update, set_trace_io=update)
        except BaseException as error:
            self.exit_errors.append(error)
            raise
        finally:
            self.active -= 1
            if self.failure == "exit":
                raise RuntimeError("sensitive SDK error")

    def flush(self):
        pass

    def shutdown(self):
        pass


def runtime(client):
    return create_tracing_runtime(Settings(
        _env_file=None, tracing_enabled=True, tracing_backend="langfuse",
        tracing_service_name="test", tracing_service_version="test", tracing_hmac_key="test-key",
        langfuse_public_key="pk-test", langfuse_secret_key="sk-test", langfuse_base_url="http://localhost:3001",
    ), langfuse_client=client)


@pytest.mark.parametrize("failure", ["start", "update", "exit"])
def test_exporter_failures_preserve_business_result_and_original_exception(failure):
    client = Client(failure)
    tracing = runtime(client)

    class Service:
        @traced("records.save")
        def save(self, *, fail=False):
            if fail:
                raise original
            return "private result"

    original = ValueError("private business error")
    with tracing_scope(tracing):
        assert Service().save() == "private result"
        with pytest.raises(ValueError) as raised:
            Service().save(fail=True)
    assert raised.value is original
    assert client.exit_errors == []
    assert "private" not in str(client.records)
    assert isinstance(current_tracing(), DisabledTracingRuntime)


def test_graph_interrupt_is_preserved_without_exporting_its_payload():
    from langgraph.errors import GraphInterrupt

    client = Client()
    interrupted = GraphInterrupt(("private checkpoint state",))
    with pytest.raises(GraphInterrupt) as caught:
        with runtime(client).span("graph.meal.clarification", {}):
            raise interrupted
    assert caught.value is interrupted
    assert client.exit_errors == []
    assert "private" not in str(client.records)
    assert client.records[0]["updates"][-1]["metadata"]["status.code"] == "interrupted"


@pytest.mark.parametrize("path", ["exact", "legacy", "hybrid", "failed"])
def test_search_span_starts_before_database_and_covers_whole_lookup(monkeypatch, path):
    import uuid
    import app.nutrition.service as nutrition_module

    clock = [100.0]
    monkeypatch.setattr(nutrition_module.time, "monotonic", lambda: clock[0])
    client = Client()
    rice = QualifiedFood(
        id=uuid.uuid4(), canonical_name="米饭", catalog_version="test", prepared_state="熟制",
        source_name="test", source_url="https://example.test", license_name="CC0", aliases=("米饭",),
        nutrients_per_100g=NutritionValues(energy_kcal=130, protein_g=2.7, fat_g=.3, carbohydrate_g=28.2),
    )

    def lookup(**kwargs):
        assert client.active == 1, "database work started outside the search span"
        clock[0] += 2.75
        if path == "failed":
            raise ConnectionError("private database error")
        return [rice] if path == "exact" else []

    repository = SimpleNamespace(search_qualified_foods=lookup)
    search = SimpleNamespace(find_current_qualified_exact=lookup, find_text_candidates=lambda **kw: [])
    service = NutritionService(
        repository=repository, search_repository=None if path == "legacy" else search,
        embedding_provider=FakeEmbeddingProvider(), tracing=runtime(client),
    )
    if path == "failed":
        with pytest.raises(ConnectionError):
            asyncio.run(service.search_food_catalog(FoodSearchInput(query="米饭")))
        assert client.records[0]["updates"][-1]["metadata"]["status.code"] == "failed"
    else:
        result = asyncio.run(service.search_food_catalog(FoodSearchInput(query="米饭")))
        assert result.action.value == ("PASS" if path == "exact" else "ASK")
        metrics = client.records[0]["updates"][-1]["metadata"]
        assert metrics["latency.ms"] == 2750
        assert metrics["latency.bucket"] == "over_2s"
        assert metrics["match.channel"] == {"exact": "exact", "legacy": "legacy", "hybrid": "text"}[path]
    assert client.active == 0
    assert client.exit_errors == []


def test_context_stays_isolated_across_concurrent_tasks_and_worker_threads():
    clients = [Client(), Client()]
    runtimes = [runtime(client) for client in clients]

    class Service:
        @traced("records.save")
        def save(self):
            return current_tracing()

    async def request(tracing):
        with tracing_scope(tracing):
            await asyncio.sleep(0)
            assert await asyncio.to_thread(Service().save) is tracing

    async def scenario():
        await asyncio.gather(*(request(tracing) for tracing in runtimes))
    asyncio.run(scenario())
    assert [len(client.records) for client in clients] == [1, 1]
    assert isinstance(current_tracing(), DisabledTracingRuntime)


def test_http_context_reaches_sync_dependencies_and_is_cleared():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    client = Client()
    tracing = runtime(client)
    app = FastAPI()
    app.state.agent_runtime = SimpleNamespace(tracing=tracing)
    app.add_middleware(TracingContextMiddleware)

    class Service:
        @traced("records.save")
        def save(self):
            return {"status": "saved"}

    @app.post("/save")
    def save():
        return Service().save()

    assert TestClient(app).post("/save").json() == {"status": "saved"}
    assert client.records[0]["name"] == "餐食记录 · 确认并保存"
    assert isinstance(current_tracing(), DisabledTracingRuntime)


def test_model_metrics_never_export_images_vectors_or_treat_cny_as_usd():
    from app.providers.embedding.dto import EmbeddingRequest
    from app.providers.vision.fake import FakeVisionModelProvider
    from tests.test_qwen_vision_provider import _request

    client = Client()
    with tracing_scope(runtime(client)):
        vision = FakeVisionModelProvider(fallback_meal=True)
        embedding = FakeEmbeddingProvider()
        embedding.queue_result(((0.123456789,) * 1024,))
        request = _request()
        asyncio.run(vision.analyze_meal_image(request))
        asyncio.run(embedding.embed(EmbeddingRequest(names=("米饭",), text_type="query", model_alias="test")))
    assert [record["as_type"] for record in client.records] == ["generation", "generation"]
    for record in client.records:
        metrics = next(update for update in record["updates"] if "usage_details" in update)
        assert metrics["metadata"]["cost.currency"] == "CNY"
        assert metrics["metadata"]["cost.cny"] == float(Decimal(0))
        assert "cost_details" not in metrics
    assert "0.123456789" not in str(client.records)
    assert request.image.locator not in str(client.records)
    assert request.image.digest_sha256 not in str(client.records)
    assert "米饭" not in str(client.records[1])
    assert not any("input" in update or "output" in update for update in client.records[1]["updates"])


def test_checkpoint_wrapper_preserves_native_interrupt_reopen_resume_and_deletion():
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import START, END, StateGraph
    from langgraph.types import Command, interrupt
    from app.agent.checkpoint_tracing import TracedCheckpointSaver

    client = Client()
    tracing = runtime(client)
    delegate = InMemorySaver()

    class Node:
        @traced("graph.meal.clarification")
        def ask(self, state):
            answer = interrupt({"private": state["private"]})
            return {"private": answer}

    def compile_graph():
        builder = StateGraph(dict)
        builder.add_node("ask", Node().ask)
        builder.add_edge(START, "ask")
        builder.add_edge("ask", END)
        return builder.compile(checkpointer=TracedCheckpointSaver(delegate, tracing))

    async def scenario():
        config = {"configurable": {"thread_id": "private-thread-id"}}
        with tracing.span("agent.run", {"operation.name": "meal_analysis.text"}):
            waiting = await compile_graph().ainvoke({"private": "private input"}, config=config)
            assert "__interrupt__" in waiting
        reopened = compile_graph()
        with tracing.span("agent.run", {"operation.name": "meal_analysis.resume"}):
            snapshot = await reopened.aget_state(config)
            assert snapshot.next == ("ask",)
            completed = await reopened.ainvoke(Command(resume="private answer"), config=config)
            assert completed["private"] == "private answer"
        saver = TracedCheckpointSaver(delegate, tracing)
        assert len([item async for item in saver.alist(config)]) >= 2
        await saver.adelete_thread("private-thread-id")
        assert await saver.aget_tuple(config) is None

    asyncio.run(scenario())
    operations = {record["metadata"]["span.name"] for record in client.records}
    assert {"checkpoint.read", "checkpoint.write", "checkpoint.writes", "checkpoint.list", "checkpoint.delete"} <= operations
    assert "private" not in str(client.records)
    assert client.exit_errors == []


def test_tool_reports_closed_decision_without_serializing_business_result():
    client = Client()

    class Tool:
        @traced("nutrition.validate_nutrition_result")
        def validate(self):
            return SimpleNamespace(action="BLOCK", profile="private health profile")

    with tracing_scope(runtime(client)):
        assert Tool().validate().action == "BLOCK"
    assert client.records[0]["updates"][0]["metadata"]["status.code"] == "BLOCK"
    assert "private" not in str(client.records)


def test_weekly_provider_exports_counters_without_facts_or_generated_advice():
    import json
    import httpx
    from app.providers.reasoning.deepseek import DeepSeekReasoningModelProvider
    from app.providers.reasoning.dto import WeeklyReviewRequest

    private_advice = "可以按自己的节奏丰富日常食物种类。"
    output = {
        "suggestions": [{"category": "food_variety", "text": private_advice}],
        "disclaimer": "仅基于已记录数据，供一般饮食参考，不构成医疗建议。",
    }

    def response(request):
        return httpx.Response(200, json={
            "status": "completed", "output": [{"type": "message", "content": [{
                "type": "output_text", "text": json.dumps(output),
            }]}], "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        })

    request = WeeklyReviewRequest.model_validate({"facts": {
        "facts_version": "test", "week_start": "2026-10-12", "week_end_exclusive": "2026-10-19",
        "week_kind": "completed", "coverage_days": 7, "meal_count": 21,
        "totals": {"energy_kcal": 987654, "protein_g": 100, "fat_g": 100, "carbohydrate_g": 100},
        "allowed_patterns": ["food_variety"], "coverage_sufficient": True,
    }})
    client = Client()
    provider = DeepSeekReasoningModelProvider(
        api_key="private-key", model="deepseek-v4-flash", timeout_seconds=20,
        price_snapshot={"input_usd_per_m": "1", "output_usd_per_m": "2"},
        transport=httpx.MockTransport(response), tracing=runtime(client),
    )
    result = asyncio.run(provider.generate_weekly_review(request))
    assert result.value.suggestions[0].text == private_advice
    assert client.records[0]["name"] == "模型生成 · 饮食周复盘"
    exported = str(client.records)
    assert all(value not in exported for value in ["987654", private_advice, "private-key", "2026-10-12"])
    assert client.records[0]["updates"][1]["output"] == {"suggestion_count": 1}


@pytest.mark.parametrize(("kind", "names", "label"), [
    ("query", ("私有查询",), "向量模型 · 生成查询向量"),
    ("document", ("私有条目甲", "私有条目乙"), "向量模型 · 生成目录索引向量"),
])
def test_embedding_distinguishes_query_from_catalog_batch_without_exporting_text(kind, names, label):
    from app.providers.embedding.dto import EmbeddingRequest
    client = Client()
    with tracing_scope(runtime(client)):
        provider = FakeEmbeddingProvider()
        provider.queue_result(tuple((0.25,) * 1024 for _ in names))
        result = asyncio.run(provider.embed(EmbeddingRequest(names=names, text_type=kind, model_alias="test")))
    assert result.input_count == len(names)
    assert client.records[0]["name"] == label
    assert client.records[0]["metadata"]["count.inputs"] == len(names)
    assert all(name not in str(client.records) for name in names)
