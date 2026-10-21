"""The input preflight and background execution must share one live business trace."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from starlette.requests import Request

import app.agent.api as api
from app.agent.checkpoint_tracing import TracedCheckpointSaver
from app.agent.graph import MealAnalysisGraph
from app.agent.schemas import AgentInputRequest
from app.agent.service import AgentService
from app.agent.supervisor import PostgresLeaseSupervisor
from app.core.config import Settings
from app.core.tracing import create_tracing_runtime
from app.providers.reasoning.dto import ParsedMealDTO, ParsedMealItemDTO
from app.providers.reasoning.fake import FakeReasoningModelProvider
from tests.unit.test_runtime_foundation import _initial_state, _RecordingNutritionTools


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("correction", [False, True])
def test_input_preflight_and_execution_share_one_trace_until_background_finishes(monkeypatch, asynchronous, correction):
    exporter = InMemorySpanExporter()
    tracing = create_tracing_runtime(Settings(
        _env_file=None, tracing_enabled=True, tracing_collector_endpoint="https://collector.example/v1/traces",
        tracing_hmac_key="audit-only", tracing_service_name="test", tracing_service_version="test",
    ), exporter=exporter)

    async def scenario():
        gate = asyncio.Event()
        if not asynchronous:
            gate.set()
        provider = FakeReasoningModelProvider()
        provider.queue_parse_result(ParsedMealDTO(items=[ParsedMealItemDTO(
            item_id="rice-1", food_name="米饭", grams="100" if correction else None,
        )]))
        state = _initial_state("米饭 100 克" if correction else "米饭")
        graph = MealAnalysisGraph(
            provider=provider, tools=_RecordingNutritionTools(),
            checkpointer=TracedCheckpointSaver(InMemorySaver(), tracing),
        )
        with tracing.span("agent.run", {}):
            previous = await graph.ainvoke(state)
        exporter.clear()
        latest = SimpleNamespace(id=state.run_id, status="completed" if correction else "waiting_input", graph_version="meal-test")
        parser = AgentService(repository=Mock())
        executions = []

        class Service:
            async def run_sync(self, action):
                return action()

            def latest_run_and_events(self, **kwargs):
                return object(), latest, []

            async def resume_payload_for_text(self, **kwargs):
                return await parser.resume_payload_for_text(**kwargs)

            def create_or_reuse_run(self, **kwargs):
                return SimpleNamespace(id=state.run_id, status="accepted")

            async def execute_run(self, **kwargs):
                executions.append(kwargs)
                await gate.wait()
                completed = await graph.ainvoke(previous, resume=kwargs["resume_payload"])
                assert completed.status.value == "completed"
                return SimpleNamespace(status="completed", model_calls=0, tool_calls=3, elapsed_ms=20)

        service = Service()
        supervisor = PostgresLeaseSupervisor(session_factory=Mock(), holder_id="test", tracing=tracing)
        supervisor.claim = Mock(return_value=SimpleNamespace(holder_id="test"))
        supervisor.release = Mock()
        await supervisor.start()
        runtime = SimpleNamespace(tracing=tracing, supervisor=supervisor, graph=SimpleNamespace(for_kind=lambda _: graph))

        @asynccontextmanager
        async def scope(_):
            yield service

        monkeypatch.setattr(api, "_service_scope", scope)
        request = Request({
            "type": "http", "app": SimpleNamespace(state=SimpleNamespace(agent_runtime=runtime)),
            "headers": [(b"prefer", b"respond-async")] if asynchronous else [],
        })
        text = '{"corrections":{"rice-1":{"grams":"150"}}}' if correction else "100"
        try:
            response = await api.submit_agent_input(
                thread_id=state.thread_id, payload=AgentInputRequest(kind="description", text=text),
                request=request, principal=state.user_id, command_key=None, service=service,
            )
            assert str(response.thread_id) == str(state.thread_id)
            if asynchronous:
                # The HTTP response must not end the still-running root observation.
                assert all(span.name != "agent.run" for span in exporter.get_finished_spans())
            gate.set()
            await supervisor.stop()
            spans = exporter.get_finished_spans()
            assert len(executions) == 1
            roots = [span for span in spans if span.parent is None]
            assert [span.name for span in roots] == ["agent.run"]
            assert len({span.context.trace_id for span in spans}) == 1
            root = roots[0]
            assert any(span.name == "agent.input.prepare" for span in spans)
            assert any(span.name == "checkpoint.read" for span in spans)
            assert all(root.start_time <= span.start_time <= span.end_time <= root.end_time for span in spans)
            operation = "meal_analysis.correct" if correction else "meal_analysis.resume"
            assert root.attributes["operation.name"] == operation
            assert "米饭" not in str([dict(span.attributes) for span in spans])
        finally:
            gate.set()
            await supervisor.stop()

    try:
        asyncio.run(scenario())
    finally:
        tracing.shutdown()


@pytest.mark.parametrize("stage", ["scope", "execution", "duplicate", "cancelled"])
def test_detached_failure_or_duplicate_finishes_transferred_trace(monkeypatch, stage):
    from unittest.mock import AsyncMock
    from app.agent.service import AgentLeaseUnavailable
    from app.core.tracing import trace_operation
    from tests.unit.test_agent_trace_operations import RecordingLangfuse, tracing_runtime

    client = RecordingLangfuse()
    tracing = tracing_runtime(client)
    service = SimpleNamespace(run_sync=AsyncMock(), fail_dispatched_run=Mock())

    @asynccontextmanager
    async def scope(_):
        if stage == "scope":
            raise RuntimeError("secret database error")
        yield service

    monkeypatch.setattr(api, "_service_scope", scope)
    error = (
        AgentLeaseUnavailable() if stage == "duplicate" else
        asyncio.CancelledError() if stage == "cancelled" else RuntimeError("secret execution error")
    )
    monkeypatch.setattr(api, "_execute", AsyncMock(side_effect=error))
    with trace_operation(tracing, "agent.run", {}) as operation:
        operation.transfer()
    command = dict(runtime=SimpleNamespace(), operation_trace=operation, run_id="run", user_id="user")
    if stage == "duplicate":
        asyncio.run(api._execute_detached(**command))
    else:
        with pytest.raises(asyncio.CancelledError if stage == "cancelled" else RuntimeError):
            asyncio.run(api._execute_detached(**command))
    root, = client.observations
    assert root.ends == 1
    assert root.trace_io[-1] == {"output": {"status": "already_running" if stage == "duplicate" else "failed"}}
    assert "secret" not in str(root.updates)
    assert service.run_sync.await_count == (1 if stage == "execution" else 0)


def test_invalid_input_closes_preflight_without_execution(monkeypatch):
    import uuid
    from unittest.mock import AsyncMock
    from app.agent.weight import InvalidWeightInput
    from tests.unit.test_agent_trace_operations import RecordingLangfuse, tracing_runtime

    client = RecordingLangfuse()
    tracing = tracing_runtime(client)
    latest = SimpleNamespace(id=uuid.uuid4(), status="waiting_input", graph_version="meal-test")
    service = SimpleNamespace(
        run_sync=AsyncMock(return_value=(object(), latest, [])), latest_run_and_events=Mock(),
        resume_payload_for_text=AsyncMock(side_effect=InvalidWeightInput("请输入有效重量")),
    )
    runtime = SimpleNamespace(tracing=tracing, graph=SimpleNamespace(for_kind=lambda _: object()))
    request = Request({"type": "http", "app": SimpleNamespace(state=SimpleNamespace(agent_runtime=runtime)), "headers": []})
    execute = AsyncMock()
    monkeypatch.setattr(api, "_start_execution", execute)
    result = asyncio.run(api.submit_agent_input(
        thread_id=uuid.uuid4(), payload=AgentInputRequest(kind="description", text="secret invalid input"),
        request=request, principal=uuid.uuid4(), command_key=None, service=service,
    ))
    assert result.status_code == 422
    execute.assert_not_awaited()
    root, prepare = client.observations
    assert root.ends == 1
    assert prepare.payload["name"] == "输入处理 · 解析补充信息与读取检查点"
    assert root.trace_io[-1] == {"output": {"status": "invalid_input"}}
    assert "secret" not in str(root.updates)
