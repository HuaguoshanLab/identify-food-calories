"""Context retrieval is safe guidance and must not change deterministic nutrition totals."""

from __future__ import annotations

import asyncio
import uuid
from unittest.mock import Mock

import pytest

from app.agent.graph import MealAnalysisGraph
from app.agent.runtime_errors import AgentRuntimeStageError
from app.agent.state import AgentNextAction, AgentRuntimeStatus, MealAgentState
from app.agent.tools import CapturedPreferenceSummary
from app.providers.reasoning.fake import RiceOnlyFakeReasoningModelProvider
from app.retrieval.ports import RetrievedContextItem


class MemoryTools:
    def __init__(self, capture=None):
        self.capture = capture

    def retrieve_personal_context(self, **kw):
        return FakeContextService().retrieve(**kw)

    def capture_explicit_preferences(self, user_id, run_id, statement):
        return self.capture.capture_explicit_preferences(
            user_id=user_id, source_run_id=run_id, statement=statement
        ) if self.capture else ()


class FakeContextService:
    def retrieve(self, *, user_id: uuid.UUID, query: str) -> list[RetrievedContextItem]:
        assert query in {"米饭 100 克", "米饭", "米饭 100 克，我不吃辣"}
        return [RetrievedContextItem(source="preference", summary="已参考你的忌口：不吃花生")]


class FakeExplicitPreferenceCaptureService:
    def __init__(self) -> None:
        self.calls: list[tuple[uuid.UUID, uuid.UUID, str]] = []

    def capture_explicit_preferences(
        self, *, user_id: uuid.UUID, source_run_id: uuid.UUID, statement: str
    ) -> tuple[CapturedPreferenceSummary, ...]:
        self.calls.append((user_id, source_run_id, statement))
        if statement == "米饭 100 克，我不吃辣":
            return (CapturedPreferenceSummary(category="avoidance", canonical_text="不吃辣"),)
        return ()


@pytest.mark.parametrize("tool,stage", [
    ("retrieve_personal_context", "context_retrieval"),
    ("capture_explicit_preferences", "preference_capture"),
])
def test_graph_preserves_safe_failure_metadata_across_async_boundaries(tool, stage):
    tools = MemoryTools()
    setattr(tools, tool, Mock(side_effect=RuntimeError("private user content")))
    graph = MealAnalysisGraph(provider=RiceOnlyFakeReasoningModelProvider(), tools=tools)
    state = MealAgentState(
        user_id=uuid.uuid4(), thread_id=uuid.uuid4(), run_id=uuid.uuid4(), messages=("米饭 100 克",),
        graph_version="v1", prompt_version="v1", tool_version="v1",
    )
    with pytest.raises(AgentRuntimeStageError) as failed:
        asyncio.run(graph.ainvoke(state))
    assert (failed.value.stage, failed.value.error_class) == (stage, "RuntimeError")
    assert "private user content" not in repr(failed.value)


def test_context_is_safe_report_metadata_and_does_not_change_nutrition_calculation() -> None:
    tools = MemoryTools()
    graph = MealAnalysisGraph(provider=RiceOnlyFakeReasoningModelProvider(), tools=tools)
    state = MealAgentState(user_id=uuid.uuid4(), thread_id=uuid.uuid4(), run_id=uuid.uuid4(), messages=("米饭 100 克",), graph_version="v1", prompt_version="v1", tool_version="v1", next_action=AgentNextAction.PARSE, status=AgentRuntimeStatus.ACCEPTED)
    result = asyncio.run(graph.ainvoke(state))
    assert result.report is not None
    assert result.report["totals"]["energy_kcal"] == "130.0"
    assert result.report["context_references"] == ["已参考你的忌口：不吃花生"]
    assert "food_id" not in result.report["context_references"][0]


def test_fresh_text_captures_explicit_preference_once_without_exposing_memory_internals() -> None:
    capture = FakeExplicitPreferenceCaptureService()
    tools = MemoryTools(capture)
    graph = MealAnalysisGraph(provider=RiceOnlyFakeReasoningModelProvider(), tools=tools)
    state = MealAgentState(user_id=uuid.uuid4(), thread_id=uuid.uuid4(), run_id=uuid.uuid4(), messages=("米饭 100 克，我不吃辣",), graph_version="v1", prompt_version="v1", tool_version="v1", next_action=AgentNextAction.PARSE, status=AgentRuntimeStatus.ACCEPTED)

    result = asyncio.run(graph.ainvoke(state))

    assert len(capture.calls) == 1
    assert result.report is not None
    assert result.report["totals"]["energy_kcal"] == "130.0"
    assert result.explicit_preference_capture_completed is True
    serialized = result.model_dump_json()
    assert "米饭 100 克，我不吃辣" not in serialized
    assert "不吃辣" not in serialized
    assert "direct-memory.v1" not in serialized
    assert "external_memory_id" not in serialized

    replay = asyncio.run(graph.ainvoke(result))
    assert replay.explicit_preference_capture_completed is True
    assert len(capture.calls) == 1


def test_only_fresh_text_can_attempt_direct_preference_capture() -> None:
    capture = FakeExplicitPreferenceCaptureService()
    tools = MemoryTools(capture)
    graph = MealAnalysisGraph(provider=RiceOnlyFakeReasoningModelProvider(), tools=tools)
    fresh = MealAgentState(user_id=uuid.uuid4(), thread_id=uuid.uuid4(), run_id=uuid.uuid4(), messages=("米饭 100 克",), graph_version="v1", prompt_version="v1", tool_version="v1", next_action=AgentNextAction.PARSE, status=AgentRuntimeStatus.ACCEPTED)

    result = asyncio.run(graph.ainvoke(fresh))

    assert len(capture.calls) == 1
    assert result.explicit_preference_capture_completed is True
    waiting = result.model_copy(update={"next_action": AgentNextAction.ASK_USER, "status": AgentRuntimeStatus.WAITING_INPUT})
    resumed = asyncio.run(graph.ainvoke(waiting, resume={"answers": {}}))
    assert resumed is waiting
    assert len(capture.calls) == 1
