"""Business regressions: missing details interrupt; unsafe tools terminate."""

import asyncio
import uuid
from decimal import Decimal

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.agent.graph import GRAPH_VERSION, MealAnalysisGraph
from app.agent.service import AgentService
from app.agent.state import AgentNextAction, AgentRuntimeStatus, MealAgentState
from app.agent.tools import NutritionServiceToolAdapter
from app.nutrition.schemas import (
    NutritionAction,
    NutritionValidationResult,
    NutritionValues,
    QualifiedFood,
)
from app.nutrition.service import NutritionService
from app.providers.reasoning.dto import ParsedMealDTO
from app.providers.reasoning.fake import FakeReasoningModelProvider


class Repository:
    def __init__(self):
        self.food = QualifiedFood(
            id=uuid.uuid4(),
            canonical_name="熟鸡胸肉",
            catalog_version="regression.v1",
            prepared_state="cooked",
            source_name="test-source",
            source_url="https://example.test/chicken",
            license_name="CC0",
            aliases=("鸡胸肉", "熟鸡胸肉"),
            nutrients_per_100g=NutritionValues(
                energy_kcal="165", protein_g="31.02", fat_g="3.57", carbohydrate_g="0"
            ),
        )
        self.searches = []

    def search_qualified_foods(self, *, normalized_query, limit):
        self.searches.append(normalized_query)
        return [self.food] if normalized_query in self.food.aliases else []

    def get_qualified_food(self, *, food_id, catalog_version):
        return (
            self.food
            if (food_id, catalog_version) == (self.food.id, self.food.catalog_version)
            else None
        )


def make_graph(*, fields=(), grams="180", blocked=False):
    repo = Repository()
    service = NutritionService(repository=repo)

    class Tools(NutritionServiceToolAdapter):
        def validate_nutrition_result(self, request):
            if blocked:
                return NutritionValidationResult(
                    action=NutritionAction.BLOCK,
                    rule_id="test.block.v1",
                    safe_message="目录校验拒绝",
                )
            return super().validate_nutrition_result(request)

    provider = FakeReasoningModelProvider()
    provider.queue_parse_result(
        ParsedMealDTO.model_validate(
            {
                "items": [
                    {"item_id": "chicken", "food_name": "鸡胸肉", "grams": grams}
                ],
                "missing_fields": [
                    {"item_id": "chicken", "field": f, "prompt_key": "confirm_" + f}
                    for f in fields
                ],
            }
        )
    )
    graph = MealAnalysisGraph(
        provider=provider, tools=Tools(service=service), checkpointer=InMemorySaver()
    )
    state = MealAgentState(
        user_id=uuid.uuid4(),
        thread_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        graph_version=GRAPH_VERSION,
        prompt_version="reasoning-parse.v2",
        tool_version="nutrition-tools-v1",
        messages=("鸡胸肉180g，信息待补充",),
    )
    return graph, state, repo, provider


@pytest.mark.parametrize(
    "field,answer,grams",
    [
        ("preparation", {"name": "熟鸡胸肉"}, "180"),
        ("edible_portion", {"grams": "120"}, "120"),
    ],
)
def test_missing_detail_interrupts_before_catalog_and_resumes_once(
    field, answer, grams
):
    graph, state, repo, provider = make_graph(fields=[field])

    async def run():
        waiting = await graph.ainvoke(state)
        assert waiting.status is AgentRuntimeStatus.WAITING_INPUT
        assert [q.field for q in waiting.clarification_questions] == [field]
        assert waiting.report["waiting_input"] is True
        assert repo.searches == []
        restored = await graph.aget_state(state.thread_id)
        result = await graph.ainvoke(restored, resume={"answers": {"chicken": answer}})
        assert result.status is AgentRuntimeStatus.COMPLETED
        assert result.missing_fields == ()
        assert result.items[0].grams == Decimal(grams)
        assert result.report["totals"]["energy_kcal"] == str(
            (Decimal(grams) * Decimal("1.65")).quantize(Decimal(".1"))
        )
        assert len(provider.calls) == 1

    asyncio.run(run())


def test_multiple_missing_fields_for_same_item_are_answered_in_sequence():
    graph, state, repo, _ = make_graph(fields=["preparation", "edible_portion"])

    async def run():
        waiting = await graph.ainvoke(state)
        assert waiting.clarification_questions[0].field == "preparation"
        waiting = await graph.ainvoke(
            waiting, resume={"answers": {"chicken": {"name": "熟鸡胸肉"}}}
        )
        assert waiting.status is AgentRuntimeStatus.WAITING_INPUT
        assert waiting.clarification_questions[0].field == "edible_portion"
        assert repo.searches == []
        done = await graph.ainvoke(
            waiting, resume={"answers": {"chicken": {"grams": "120"}}}
        )
        assert done.status is AgentRuntimeStatus.COMPLETED

    asyncio.run(run())


@pytest.mark.parametrize(
    "answer", [{"name": ""}, {"name": "x" * 201}, {"name": 123}, {"grams": "120"}]
)
def test_invalid_preparation_answer_keeps_checkpoint_waiting(answer):
    graph, state, repo, _ = make_graph(fields=["preparation"])

    async def run():
        waiting = await graph.ainvoke(state)
        done = await graph.ainvoke(waiting, resume={"answers": {"chicken": answer}})
        assert done.status is AgentRuntimeStatus.WAITING_INPUT
        assert done.items == waiting.items
        assert repo.searches == []

    asyncio.run(run())


def test_validation_block_stops_without_report_or_weight_question():
    graph, state, _, _ = make_graph(blocked=True)
    result = asyncio.run(graph.ainvoke(state))
    assert result.status is AgentRuntimeStatus.FAILED
    assert result.next_action is AgentNextAction.STOP
    assert result.report is None
    assert result.clarification_questions == ()
    assert result.validation_issues
    assert any(s.action == "BLOCK" for s in result.tool_summaries)


@pytest.mark.parametrize(
    "field,text,answer",
    [
        ("preparation", "熟鸡胸肉", {"name": "熟鸡胸肉"}),
        ("edible_portion", "0.12kg", {"grams": "120.00"}),
    ],
)
def test_public_text_resume_maps_details_to_validated_answers(field, text, answer):
    graph, state, _, _ = make_graph(fields=[field])

    async def run():
        await graph.ainvoke(state)
        service = AgentService(repository=object())
        payload = await service.resume_payload_for_text(
            graph=graph, thread_id=state.thread_id, text=text
        )
        assert payload is not None
        value = payload["answers"]["chicken"]
        if field == "edible_portion":
            assert Decimal(value["grams"]) == 120
        else:
            assert value == answer

    asyncio.run(run())


def test_invalid_answer_can_be_corrected_then_missing_grams_are_asked():
    graph, state, _, provider = make_graph(fields=["preparation"], grams=None)
    state = state.model_copy(update={"messages": ("鸡胸肉，做法和重量不清楚",)})

    async def run():
        waiting = await graph.ainvoke(state)
        rejected = await graph.ainvoke(
            waiting, resume={"answers": {"chicken": {"name": ""}}}
        )
        assert rejected.status is AgentRuntimeStatus.WAITING_INPUT
        waiting = await graph.ainvoke(
            rejected, resume={"answers": {"chicken": {"name": "熟鸡胸肉"}}}
        )
        assert [q.field for q in waiting.clarification_questions] == ["grams"]
        done = await graph.ainvoke(
            waiting, resume={"answers": {"chicken": {"grams": "120"}}}
        )
        assert done.status is AgentRuntimeStatus.COMPLETED
        assert done.missing_fields == ()
        assert len(provider.calls) == 1

    asyncio.run(run())


def test_block_on_correction_discards_previous_success_report():
    graph, state, _, _ = make_graph()

    async def run():
        done = await graph.ainvoke(state)
        assert done.report["totals"]["energy_kcal"] == "297.0"
        graph._tools.validate_nutrition_result = (
            lambda request: NutritionValidationResult(
                action=NutritionAction.BLOCK,
                rule_id="changed-source-block",
                safe_message="当前目录拒绝计算",
            )
        )
        failed = await graph.ainvoke(
            done, resume={"corrections": {"chicken": {"grams": "120"}}}
        )
        assert failed.status is AgentRuntimeStatus.FAILED
        assert failed.report is None
        assert failed.next_action is AgentNextAction.STOP

    asyncio.run(run())
