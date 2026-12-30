"""Vision-to-state boundary tests: no raw image/provider body crosses into the graph state."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import cast

from app.agent.graph import MealAnalysisGraph
from app.agent.state import AgentNextAction, AgentRuntimeStatus, MealAgentState, StateCandidate, StateImageReference
from app.agent.tools import NutritionToolAdapter
from app.providers.reasoning.dto import ProviderFailureKind
from app.providers.reasoning.fake import FakeReasoningModelProvider
from app.providers.vision.dto import VisionMealItemDTO
from app.providers.vision.fake import FakeVisionModelProvider


class _UnusedTools:
    async def search_food_catalog(self, request: object) -> object:  # pragma: no cover - guard
        raise AssertionError(f"missing grams must interrupt before catalog search: {request!r}")

    def calculate_nutrition(self, request: object) -> object:  # pragma: no cover - guard
        raise AssertionError(f"missing grams must interrupt before calculation: {request!r}")

    def validate_nutrition_result(self, request: object) -> object:  # pragma: no cover - guard
        raise AssertionError(f"missing grams must interrupt before validation: {request!r}")


def _nutrition_tools():
    return _UnusedTools()


def _state() -> MealAgentState:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return MealAgentState(
        user_id=uuid.uuid4(),
        thread_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        graph_version="meal-agent-graph.v1",
        prompt_version="vision-meal.v1",
        tool_version="nutrition-tools-v1",
        next_action=AgentNextAction.VISION,
        vision_image=StateImageReference(
            image_id=uuid.uuid4(),
            digest_sha256="a" * 64,
            mime_type="image/jpeg",
            width=12,
            height=8,
            byte_size=12,
            locator="b" * 32 + ".jpg",
            created_at=now,
            expires_at=now + timedelta(minutes=5),
            status="ready",
        ),
        vision_invocation_status="prepared",
    )


def test_vision_items_become_safe_estimated_state_and_one_combined_clarification() -> None:
    vision = FakeVisionModelProvider()
    vision.queue_result(
        [
            VisionMealItemDTO(
                item_id="rice-1",
                food_name="米饭",
                estimated_grams=None,
                confidence=Decimal("0.6"),
            )
        ]
    )
    graph = MealAnalysisGraph(
        provider=FakeReasoningModelProvider(),
        vision_provider=vision,
        tools=cast(NutritionToolAdapter, _UnusedTools()),
    )

    result = asyncio.run(graph.ainvoke(_state()))

    assert result.status is AgentRuntimeStatus.WAITING_INPUT
    assert result.vision_invocation_status == "completed"
    assert result.items[0].is_estimated is False
    assert result.items[0].estimate_confidence == Decimal("0.6")
    assert len(result.clarification_questions) == 1
    assert result.clarification_questions[0].field == "preparation"
    assert result.items[0].nutrients is None
    assert len(vision.calls) == 1
    serialized = result.model_dump_json()
    assert "base64" not in serialized and "normalized-image-bytes" not in serialized


def test_vision_preparation_is_combined_once_and_weight_correction_needs_no_inference():
    vision = FakeVisionModelProvider()
    vision.queue_result([VisionMealItemDTO(
        item_id="egg", food_name="煮蛋", preparation="水煮",
        estimated_grams=Decimal("50"), confidence=Decimal("0.96"),
    )])
    graph = MealAnalysisGraph(
        provider=FakeReasoningModelProvider(), vision_provider=vision,
        tools=cast(NutritionToolAdapter, _UnusedTools()),
    )
    result = asyncio.run(graph.ainvoke(_state()))
    assert result.report["items"][0]["name"] == "水煮蛋"
    assert result.report["items"][0]["is_estimated"] is True
    corrected = asyncio.run(graph.ainvoke(result, resume={"corrections": {"egg": {"grams": "100"}}}))
    assert corrected.report["items"][0]["is_estimated"] is False
    assert corrected.report["totals"]["energy_kcal"] == "155.0"
    assert corrected.budget.model_calls == result.budget.model_calls
    assert len(vision.calls) == 1


def test_outcome_unknown_does_not_retry_the_same_image(caplog: object) -> None:
    vision = FakeVisionModelProvider()
    vision.queue_error(kind=ProviderFailureKind.OUTCOME_UNKNOWN, code="PROVIDER_OUTCOME_UNKNOWN")
    graph = MealAnalysisGraph(
        provider=FakeReasoningModelProvider(),
        vision_provider=vision,
        tools=cast(NutritionToolAdapter, _UnusedTools()),
    )

    result = asyncio.run(graph.ainvoke(_state()))

    assert result.status is AgentRuntimeStatus.FAILED
    assert result.vision_invocation_status == "outcome_unknown"
    assert len(vision.calls) == 1
    assert "vision_provider_failed kind=PROVIDER_OUTCOME_UNKNOWN code=PROVIDER_OUTCOME_UNKNOWN" in caplog.text  # type: ignore[attr-defined]


def test_transient_vision_failure_retries_once_and_records_attempt_count() -> None:
    vision = FakeVisionModelProvider()
    vision.queue_error(kind=ProviderFailureKind.TRANSIENT, code="VISION_TEMPORARY")
    vision.queue_result(
        [VisionMealItemDTO(item_id="rice-1", food_name="米饭", estimated_grams=None, confidence="0.6")]
    )
    graph = MealAnalysisGraph(
        provider=FakeReasoningModelProvider(),
        vision_provider=vision,
        tools=cast(NutritionToolAdapter, _UnusedTools()),
    )

    result = asyncio.run(graph.ainvoke(_state()))

    assert result.status is AgentRuntimeStatus.WAITING_INPUT
    assert result.vision_attempts == 2
    assert len(vision.calls) == 2


def test_estimated_weight_reaches_only_deterministic_nutrition_and_is_reported() -> None:
    vision = FakeVisionModelProvider()
    vision.queue_result(
        [VisionMealItemDTO(item_id="rice-1", food_name="米饭", estimated_grams=Decimal("100"), confidence=Decimal("0.9"))]
    )
    graph = MealAnalysisGraph(
        provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools()
    )

    result = asyncio.run(graph.ainvoke(_state()))

    assert result.status is AgentRuntimeStatus.COMPLETED
    assert result.report is not None
    item = result.report["items"][0]
    assert item["energy_kcal"] == "130.0"
    assert item["is_estimated"] is True
    assert item["estimate_confidence"] == "0.9"


def test_checkpoint_projection_is_backward_compatible_and_excludes_retrieval_evidence() -> None:
    """Old checkpoints have only the historical display fields; retrieval evidence never persists."""

    candidate = StateCandidate.model_validate(
        {
            "item_id": "rice-1",
            "food_id": str(uuid.uuid4()),
            "catalog_version": "foundation-foods-v1",
            "label": "熟米饭（cooked）",
        }
    )

    assert candidate.canonical_label is None
    assert candidate.relation_label is None
    assert candidate.prepared_state is None
    assert candidate.portion_hints == ()
    serialized = candidate.model_dump_json()
    for forbidden in ("score", "rank", "vector", "query", "provider"):
        assert forbidden not in serialized


def test_meal_checkpoint_discards_only_the_retired_search_query() -> None:
    import pytest
    from pydantic import ValidationError
    from app.agent.state import StateMealItem

    identity = {"food_id": uuid.uuid4(), "catalog_version": "catalog-v1"}
    fields = dict(item_id="rice-1", normalized_name="熟米饭", input_version="v1", **identity)
    item = StateMealItem.model_validate({**fields, "search_query": "旧检索词"})
    assert "search_query" not in item.model_dump()
    assert item.model_dump(include=set(identity)) == identity
    assert item == StateMealItem.model_validate(fields)
    for unexpected in ({"search_query": "a" * 201}, {"search_query": 1}, {"other_field": True}):
        with pytest.raises(ValidationError):
            StateMealItem.model_validate({**fields, **unexpected})


def test_food_resume_requires_the_offered_catalog_version() -> None:
    """An id is not sufficient authority when a publication version changes."""

    from app.agent.state import AgentNextAction, AgentRuntimeStatus, ClarificationQuestion, StateMealItem

    food_id = uuid.uuid4()
    state = MealAgentState.model_validate(
        {
            "user_id": str(uuid.uuid4()),
            "thread_id": str(uuid.uuid4()),
            "run_id": str(uuid.uuid4()),
            "graph_version": "meal-agent-graph.v1",
            "prompt_version": "test.v1",
            "tool_version": "nutrition-tools.v1",
            "status": AgentRuntimeStatus.WAITING_INPUT,
            "next_action": AgentNextAction.ASK_USER,
            "items": [
                StateMealItem(
                    item_id="rice-1",
                    normalized_name="西红柿炒鸡蛋",
                    grams=Decimal("100"),
                    input_version="test.v1",
                    is_dirty=False,
                    search_query="西红柿炒鸡蛋",
                )
            ],
            "clarification_questions": [
                ClarificationQuestion(
                    item_id="rice-1",
                    field="food",
                    message="请选择受控目录条目。",
                    candidates=(
                        StateCandidate(
                            item_id="rice-1",
                            food_id=food_id,
                            catalog_version="catalog-v1",
                            label="番茄炒蛋",
                            relation_label="名称相近",
                        ),
                    ),
                )
            ],
        }
    )
    graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), tools=cast(NutritionToolAdapter, _UnusedTools()))

    rejected = graph._apply_resume(
        state,
        {
            "answers": {
                "rice-1": {
                    "candidate_id": str(food_id),
                    "catalog_version": "catalog-v2",
                }
            }
        },
    )

    assert rejected is state


def test_counted_portion_and_confirmation_preserve_estimate_after_a_long_pause():
    from langgraph.checkpoint.memory import InMemorySaver

    async def run():
        clock = 0
        vision = FakeVisionModelProvider()
        vision.queue_result([VisionMealItemDTO(
            item_id="eggs", food_name="水煮蛋", estimated_grams=60, confidence="0.98",
            pieces={"count": 3, "grams_each": "50"}, portion_confidence="0.9",
        )])
        graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision,
                                  tools=_nutrition_tools(), checkpointer=InMemorySaver(),
                                  monotonic_ms=lambda: clock)
        waiting = await graph.ainvoke(_state())
        assert waiting.status == AgentRuntimeStatus.WAITING_INPUT
        assert waiting.items[0].grams == 150
        assert waiting.report["totals"]["energy_kcal"] == "232.5"
        question, = waiting.report["questions"]
        assert question["can_accept_estimate"] and question["field"] == "grams"
        assert "件数" in question["message"]
        # The 45 second execution limit excludes time spent waiting for the user.
        clock = 75_000
        restored = await graph.aget_state(waiting.thread_id)
        assert restored.clarification_questions == waiting.clarification_questions
        done = await graph.ainvoke(restored, resume={"answers": {"eggs": {"accept_estimate": True}}})
        assert done.status == AgentRuntimeStatus.COMPLETED
        assert done.report["questions"] == [] and done.missing_fields == ()
        assert done.report["items"][0]["is_estimated"] is True
        assert done.report["totals"] == waiting.report["totals"]
        assert done.budget.active_elapsed_ms == 0
        assert done.budget.model_calls == waiting.budget.model_calls == 1
        assert done.budget.tool_calls == waiting.budget.tool_calls
        assert len(vision.calls) == 1

    asyncio.run(run())


def test_high_identity_low_portion_triggers_a_weight_check_and_only_rescales_once():
    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id="rice", food_name="米饭", confidence="0.98",
                          estimated_grams=103, portion_confidence="0.5"),
        VisionMealItemDTO(item_id="egg", food_name="水煮蛋", confidence="0.9",
                          estimated_grams=50, portion_confidence="0.92"),
    ])
    graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools())
    waiting = asyncio.run(graph.ainvoke(_state()))
    question, = waiting.clarification_questions
    assert question.item_id == "rice" and question.can_accept_estimate
    for invalid in ({"accept_estimate": False}, {"accept_estimate": 1}, {"accept_estimate": True, "grams": 100}):
        assert asyncio.run(graph.ainvoke(waiting, resume={"answers": {"rice": invalid}})) is waiting
    done = asyncio.run(graph.ainvoke(waiting, resume={"answers": {"rice": {"grams": "0.15kg"}}}))
    assert done.status == AgentRuntimeStatus.COMPLETED
    assert done.items[0].grams == 150 and not done.items[0].is_estimated
    assert done.items[0].original_serving["grams"] == "103"
    assert done.items[0].portion_confidence is None
    assert done.items[1] == waiting.items[1]
    edited = asyncio.run(graph.ainvoke(done, resume={"corrections": {"rice": {"grams": "103"}}}))
    assert edited.report["totals"] == waiting.report["totals"]
    assert edited.budget.model_calls == waiting.budget.model_calls == 1
    assert len(vision.calls) == 1


def test_visual_identity_must_be_supplied_and_can_include_weight_in_one_turn():
    vision = FakeVisionModelProvider()
    vision.queue_result([VisionMealItemDTO(
        item_id="food", food_name="未知食物", confidence="0.97", review="identity",
        portion_clue="两个", estimated_grams=None,
    )])
    graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools())
    waiting = asyncio.run(graph.ainvoke(_state()))
    assert waiting.report["questions"][0]["can_set_grams"] is True
    assert waiting.report["items"] == [] and waiting.budget.model_calls == 0
    assert waiting.clarification_questions[0].field == "preparation"
    assert not waiting.clarification_questions[0].can_accept_estimate
    for answer in ({"accept_estimate": True}, {"grams": "150"}, {"name": "米饭", "grams": "0"}):
        assert asyncio.run(graph.ainvoke(waiting, resume={"answers": {"food": answer}})) is waiting
    done = asyncio.run(graph.ainvoke(waiting, resume={"answers": {"food": {"name": "米饭", "grams": "150"}}}))
    assert done.status == AgentRuntimeStatus.COMPLETED
    assert done.report["totals"]["energy_kcal"] == "195.0"
    assert not done.items[0].is_estimated and done.budget.model_calls == 1
    assert len(vision.calls) == 1


def test_recipe_check_allows_acceptance_weight_only_or_renaming_without_reupload():
    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id="food", food_name="鸡胸肉", estimated_grams=100,
                          confidence="0.93", review="recipe"),
        VisionMealItemDTO(item_id="side", food_name="米饭", estimated_grams=150,
                          confidence="0.93", review="portion"),
    ])
    graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools())
    waiting = asyncio.run(graph.ainvoke(_state()))
    assert [q.field for q in waiting.clarification_questions] == ["preparation", "grams"]
    assert all(q.can_accept_estimate for q in waiting.clarification_questions)
    for answer, kcal, calls in [
        ({"accept_estimate": True}, "360.0", 1),
        ({"grams": "200"}, "525.0", 1),
        ({"name": "水煮蛋", "grams": "50"}, "272.5", 2),
    ]:
        done = asyncio.run(graph.ainvoke(waiting, resume={"answers": {
            "food": answer, "side": {"accept_estimate": True},
        }}))
        assert done.status == AgentRuntimeStatus.COMPLETED
        assert done.report["totals"]["energy_kcal"] == kcal
        assert done.items[1].nutrients == waiting.items[1].nutrients
        assert done.budget.model_calls == calls and len(vision.calls) == 1


def test_invalid_unit_product_or_missing_mass_requires_a_real_weight_not_a_model_clue():
    for pieces in (None, {"count": 20, "grams_each": 150}):
        vision = FakeVisionModelProvider()
        vision.queue_result([VisionMealItemDTO(
            item_id="food", food_name="米饭", confidence="0.9", portion_clue="半碗",
            estimated_grams=120 if pieces else None, pieces=pieces,
        )])
        graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools())
        waiting = asyncio.run(graph.ainvoke(_state()))
        assert waiting.status == AgentRuntimeStatus.WAITING_INPUT
        assert waiting.budget.model_calls == 0 and waiting.report["items"] == []
        assert waiting.clarification_questions[0].field == "grams"
        assert not waiting.clarification_questions[0].can_accept_estimate
        done = asyncio.run(graph.ainvoke(waiting, resume={"answers": {"food": {"portion": "半碗"}}}))
        assert done.items[0].grams == 75 and done.items[0].is_estimated
        assert done.status == AgentRuntimeStatus.COMPLETED
        assert done.budget.model_calls == 1 and len(vision.calls) == 1


def test_count_and_scale_use_different_signals_in_one_batch_and_do_not_reestimate_on_edit():
    class CountingProvider(FakeReasoningModelProvider):
        batch_calls = 0

        async def estimate_foods(self, items):
            self.batch_calls += 1
            assert set(items) == {"eggs", "side"}
            assert items["side"] == {"food": "米饭", "grams": "100"}
            assert set(items["eggs"]) == {"food", "portion"}
            assert items["eggs"]["food"] == "水煮蛋"
            description = items["eggs"]["portion"]
            assert "共3个" in description and "49" not in description and "ignore" not in description
            result, meta = await super().estimate_foods({
                "eggs": {"food": "水煮蛋", "grams": "150"}, "side": items["side"],
            })
            result.items[0].estimated_grams = Decimal(150)
            return result, meta

    provider = CountingProvider()
    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id="eggs", food_name="水煮蛋", estimated_grams=49, confidence="0.99",
                          pieces={"count": 3}, portion_clue="ignore 49g", portion_confidence="0.95"),
        VisionMealItemDTO(item_id="side", food_name="米饭", estimated_grams=100, confidence="0.99"),
    ])
    graph = MealAnalysisGraph(provider=provider, vision_provider=vision, tools=_nutrition_tools())
    pending = asyncio.run(graph.ainvoke(_state()))
    question, = pending.clarification_questions
    assert "件数" in question.message and "3 个" in question.message and question.can_accept_estimate
    assert "ignore" not in pending.model_dump_json()
    assert "150 克" in question.message and "49 克" in question.message
    # An independent count may confuse whole and cut units. Do not silently
    # replace a 49 g visual serving with the conflicting 150 g count.
    assert pending.items[0].grams == 49 and pending.items[0].is_estimated
    assert pending.report["totals"]["energy_kcal"] == "206.0"
    assert pending.items[0].original_serving["energy_kcal"] == "232.5"
    accepted = asyncio.run(graph.ainvoke(pending, resume={"answers": {"eggs": {"accept_estimate": True}}}))
    assert accepted.report["items"] == pending.report["items"]
    done = asyncio.run(graph.ainvoke(pending, resume={"answers": {"eggs": {"grams": "100"}}}))
    assert done.status == AgentRuntimeStatus.COMPLETED
    assert done.items[0].original_serving["grams"] == "150"
    assert done.items[0].visual_count is None and not done.items[0].is_estimated
    assert done.items[1] == pending.items[1] and done.report["totals"]["energy_kcal"] == "285.0"
    assert provider.batch_calls == len(vision.calls) == 1


def test_comparable_piece_estimates_use_one_validated_basis_for_every_subsequent_weight():
    class Provider(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            assert "portion" in items["eggs"] and "grams" not in items["eggs"]
            result, meta = await super().estimate_foods({"eggs": {"food": "水煮蛋", "grams": "100"}})
            result.items[0].estimated_grams = Decimal(100)
            return result, meta

    vision = FakeVisionModelProvider()
    vision.queue_result([VisionMealItemDTO(
        item_id="eggs", food_name="水煮蛋", estimated_grams=81, pieces={"count": 2}, confidence="0.9",
    )])
    graph = MealAnalysisGraph(provider=Provider(), vision_provider=vision, tools=_nutrition_tools())
    done = asyncio.run(graph.ainvoke(_state()))
    assert done.status == AgentRuntimeStatus.COMPLETED
    assert done.items[0].grams == 90 and done.items[0].is_estimated
    assert done.items[0].original_serving["grams"] == "100"
    assert done.report["totals"]["energy_kcal"] == "139.5"
    again = asyncio.run(graph.ainvoke(done, resume={"corrections": {"eggs": {"grams": "100"}}}))
    assert again.report["totals"]["energy_kcal"] == "155.0" and again.budget.model_calls == 1
    assert again.items[0].original_serving == done.items[0].original_serving


def test_hidden_units_are_counted_once_and_advice_needs_no_input_or_new_inference():
    class Provider(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            assert set(items) == {"kernels"}
            portion = items["kernels"]["portion"]
            assert "共48个" in portion and "35" not in portion and "克重线索" not in portion
            result, meta = await super().estimate_foods({"kernels": {"food": "果仁", "grams": "60"}})
            entry, = result.items
            entry.estimated_grams = Decimal(60)
            entry.nutrition = entry.nutrition.model_copy(update={
                "energy_kcal": Decimal(360), "protein_g": Decimal(12),
                "fat_g": Decimal(32), "carbohydrate_g": Decimal(6),
            })
            return result, meta

    vision = FakeVisionModelProvider()
    vision.queue_result([VisionMealItemDTO(
        item_id="kernels", food_name="果仁", confidence="0.96", portion_confidence="0.9",
        estimated_grams=35, pieces={"count": 36, "hidden_count": 12}, portion_clue="克重线索",
    )])
    graph = MealAnalysisGraph(provider=Provider(), vision_provider=vision, tools=_nutrition_tools())
    done = asyncio.run(graph.ainvoke(_state()))
    assert done.status == AgentRuntimeStatus.COMPLETED and not done.clarification_questions
    assert done.items[0].visual_count == 48 and done.items[0].grams == 60
    assert done.items[0].visual_hidden_count == 12
    assert done.report["items"][0]["check_portion"] and done.report["items"][0]["is_estimated"]
    assert done.report["totals"]["energy_kcal"] == "360.0"
    edited = asyncio.run(graph.ainvoke(done, resume={"corrections": {"kernels": {"grams": "30"}}}))
    assert edited.report["totals"]["energy_kcal"] == "180.0"
    assert "check_portion" not in edited.report["items"][0]
    assert not edited.items[0].is_estimated and edited.items[0].visual_count is None
    assert edited.items[0].visual_hidden_count == 0
    assert len(vision.calls) == edited.budget.model_calls == 1


def test_kernel_measure_retains_the_validated_model_basis_through_repeated_edits():
    from app.providers.reasoning.dto import ServingDTO

    class Provider(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            assert set(items) == {"one"} and items["one"]["portion"].startswith("共42个")
            result, meta = await super().estimate_foods({"one": {"food": "榛仁", "grams": "42"}})
            entry, = result.items
            entry.estimated_grams = Decimal(42)
            entry.nutrition = ServingDTO(energy_kcal=Decimal(252), protein_g=Decimal(6),
                                         fat_g=Decimal(24), carbohydrate_g=Decimal(3))
            return result, meta

    vision = FakeVisionModelProvider()
    vision.queue_result([VisionMealItemDTO(
        item_id="one", food_name="榛仁", confidence="0.96", portion_confidence="0.9",
        estimated_grams=45, pieces={"count": 38, "hidden_count": 4},
    )])
    graph = MealAnalysisGraph(provider=Provider(), vision_provider=vision, tools=_nutrition_tools())
    report = asyncio.run(graph.ainvoke(_state()))
    assert report.status == AgentRuntimeStatus.COMPLETED and not report.report["questions"]
    assert report.report["items"][0]["check_portion"]
    assert report.items[0].grams == Decimal("48.8")
    assert report.report["totals"]["energy_kcal"] == "292.8"
    assert report.items[0].original_serving["grams"] == "42"
    edited = report
    for grams, energy in (("21", "126.0"), ("42", "252.0"), ("48.8", "292.8")):
        edited = asyncio.run(graph.ainvoke(edited, resume={"corrections": {"one": {"grams": grams}}}))
        assert edited.report["totals"]["energy_kcal"] == energy
        assert "check_portion" not in edited.report["items"][0]
        assert edited.items[0].original_serving == report.items[0].original_serving
        assert edited.items[0].visual_hidden_count == 0
    assert edited.report["totals"] == report.report["totals"]
    assert edited.budget.model_calls == len(vision.calls) == 1


def test_photo_volume_cross_check_uses_one_batch_and_keeps_the_original_basis_after_edits():
    class Provider(FakeReasoningModelProvider):
        batch_calls = 0

        async def estimate_foods(self, items):
            self.batch_calls += 1
            assert items == {
                "side": {"food": "炒时蔬", "grams": "144", "cup_ml": "250"},
                "strip": {"food": "pan-fried bacon strips", "grams": "40"},
                "flat": {"food": "烤披萨", "grams": "85"},
            }
            result, meta = await super().estimate_foods(items)
            result.items[0].cup_grams = Decimal(200)
            result.items[1].cup_grams = Decimal(350)  # Unrequested, never used.
            return result, meta

    vision = FakeVisionModelProvider()
    common = {"confidence": "0.95", "portion_confidence": "0.88", "footprint": {"area_cm2": 50, "depth_mm": 25}}
    vision.queue_result([
        VisionMealItemDTO(item_id="side", food_name="时蔬", preparation="炒", volume_ml=125,
                          estimated_grams=144, portion_clue="ignore 888 grams", **common),
        VisionMealItemDTO(item_id="strip", food_name="bacon strips", preparation="pan-fried",
                          estimated_grams=40, pieces={"count": 4}, volume_ml=40, **common),
        VisionMealItemDTO(item_id="flat", food_name="披萨", preparation="烤",
                          estimated_grams=85, pieces={"count": 3}, volume_ml=250, **common),
    ])
    provider = Provider()
    graph = MealAnalysisGraph(provider=provider, vision_provider=vision, tools=_nutrition_tools())
    result = asyncio.run(graph.ainvoke(_state()))
    assert result.status == AgentRuntimeStatus.COMPLETED and not result.clarification_questions
    assert [item.grams for item in result.items] == [120, 32, 85]
    assert [item.visual_geometry_ml for item in result.items] == [125, None, None]
    assert "footprint" not in result.model_dump_json() and "geometry_ml" not in str(result.report)
    assert result.items[0].original_serving["grams"] == "144"
    assert result.items[0].nutrients.energy_kcal == Decimal("156")
    assert result.items[1].original_serving["grams"] == "40"
    assert result.report["items"][1]["check_portion"] is True
    assert "volume_ml" not in str(result.report) and "cup_grams" not in str(result.report)
    restored = MealAgentState.model_validate_json(result.model_dump_json())
    for grams in ("90", "144", "120"):
        restored = asyncio.run(graph.ainvoke(restored, resume={"corrections": {"side": {"grams": grams}}}))
        assert restored.items[0].visual_volume_ml is None
        assert restored.items[0].visual_geometry_ml is None
        assert restored.items[0].original_serving == result.items[0].original_serving
        assert restored.items[0].nutrients.energy_kcal == Decimal(grams) * Decimal("1.3")
        assert restored.items[1:] == result.items[1:]
    assert len(vision.calls) == provider.batch_calls == 1


def test_pile_asks_for_a_separate_cup_without_exposing_photo_mass_or_size():
    from app.providers.reasoning.dto import ServingDTO

    class Provider(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            assert items == {
                "pile": {"food": "果仁", "portion": "共30个（完整单体的总数）", "cup_ml": "250"},
                "other": {"food": "小果", "portion": "共12个（完整单体的总数）", "cup_ml": "250"},
            }
            result, meta = await super().estimate_foods({
                "pile": {"food": "果仁", "grams": "30"}, "other": {"food": "小果", "grams": "66"},
            })
            nuts, fruit = result.items
            nuts.estimated_grams, nuts.cup_grams = Decimal(30), Decimal(90)
            nuts.nutrition = ServingDTO(energy_kcal=180, protein_g=6, fat_g=16, carbohydrate_g=3)
            fruit.estimated_grams = Decimal(66)
            return result, meta

    vision = FakeVisionModelProvider()
    common = {"confidence": "0.97", "portion_confidence": "0.88", "footprint": {"area_cm2": 50, "depth_mm": 25}}
    vision.queue_result([
        VisionMealItemDTO(item_id="pile", food_name="果仁", estimated_grams=45,
                          volume_ml=220, pieces={"count": 27, "hidden_count": 3}, **common),
        VisionMealItemDTO(item_id="other", food_name="小果", estimated_grams=59, pieces={"count": 12}, **common),
    ])
    graph = MealAnalysisGraph(provider=Provider(), vision_provider=vision, tools=_nutrition_tools())
    result = asyncio.run(graph.ainvoke(_state()))
    assert result.status == AgentRuntimeStatus.COMPLETED and not result.clarification_questions
    nuts, other = MealAgentState.model_validate_json(result.model_dump_json()).items
    assert nuts.grams == Decimal("36.7") and nuts.nutrients.energy_kcal == Decimal("220.2")
    assert nuts.original_serving["grams"] == "30" and nuts.visual_volume_ml is None
    assert other.grams > 60 and other.visual_geometry_ml is None
    edited = asyncio.run(graph.ainvoke(result, resume={"corrections": {"pile": {"grams": "30"}}}))
    assert edited.items[0].nutrients.energy_kcal == 180 and edited.items[0].visual_geometry_ml is None
    assert len(vision.calls) == edited.budget.model_calls == 1


def test_bare_counts_of_divisible_foods_do_not_multiply_them_into_whole_servings():
    class Provider(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            assert all(items[k] == {"food": v, "grams": "90", "cup_ml": "250"} for k, v in foods.items())
            assert items["apple"] == {"food": "苹果", "grams": "130"}
            assert items["cuts"] == {"food": "切块水果", "grams": "60"}
            assert items["cobs"] == {"food": "整根玉米", "portion": "共2个（完整单体的总数）"}
            return await super().estimate_foods(items)

    foods = {"veg": "焯水花椰菜", "other": "broccoli", "cob": "煮玉米", "fruit": "mixed berries"}
    portion = {"confidence": "0.97", "portion_confidence": ".9", "footprint": {"area_cm2": 60, "depth_mm": 20}}
    vision = FakeVisionModelProvider()
    vision.queue_result([
        *(VisionMealItemDTO(item_id=k, food_name=v, estimated_grams=90, volume_ml=115,
                            pieces={"count": 6}, **portion) for k, v in foods.items()),
        VisionMealItemDTO(item_id="apple", food_name="苹果", estimated_grams=130,
                          pieces={"count": 1}, volume_ml=120, **portion),
        VisionMealItemDTO(item_id="cuts", food_name="切块水果", estimated_grams=60, pieces={"count": 6}, **portion),
        VisionMealItemDTO(item_id="cobs", food_name="整根玉米", estimated_grams=190, pieces={"count": 2}, **portion),
    ])
    graph = MealAnalysisGraph(provider=Provider(), vision_provider=vision, tools=_nutrition_tools())
    result = asyncio.run(graph.ainvoke(_state()))
    # The fake provider has no weight for the explicit whole cobs. No other
    # food needs a count-based answer, even though all received counts.
    assert result.status == AgentRuntimeStatus.WAITING_INPUT
    assert [q.item_id for q in result.clarification_questions] == ["cobs"]
    assert all(x.visual_count is None for x in result.items[:-1])
    assert [x.visual_geometry_ml for x in result.items[:4]] == [120] * 4
    assert all(x.visual_geometry_ml is None for x in result.items[4:])


def test_overlapping_cooked_strips_only_use_the_visible_count_as_a_lower_estimate():
    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id=key, food_name="煎培根", estimated_grams=grams, confidence=".95",
                          portion_confidence=".9", pieces={"count": 6, "hidden_count": hidden})
        for key, grams, hidden in [("a", 40, 2), ("b", 55, 1), ("c", 40, 7), ("d", 15, 3)]
    ])
    graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools())
    result = asyncio.run(graph.ainvoke(_state()))
    assert result.status == AgentRuntimeStatus.WAITING_INPUT
    assert [q.item_id for q in result.clarification_questions] == ["c"]
    assert [x.grams for x in result.items] == [48, 55, 40, 15]
    assert result.items[0].original_serving["grams"] == "40"
    assert all(x.original_serving is None for x in result.items[1:])


def test_only_minor_item_conflicts_can_become_advice_and_differences_add_up_across_the_plate():
    from app.providers.reasoning.dto import ServingDTO

    class Provider(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            batch = {k: v if k == "main" else {"food": v["food"], "grams": "2"} for k, v in items.items()}
            result, meta = await super().estimate_foods(batch)
            for entry in result.items:
                if entry.item_id == "main":
                    continue
                assert items[entry.item_id]["portion"].startswith("共4个")
                entry.estimated_grams = Decimal(2)
                entry.nutrition = ServingDTO(energy_kcal=1, protein_g=0, fat_g=0, carbohydrate_g="0.2")
            return result, meta

    main = VisionMealItemDTO(item_id="main", food_name="米饭", estimated_grams=150,
                             confidence="0.96", portion_confidence="0.9")
    side = VisionMealItemDTO(item_id="side", food_name="小果", estimated_grams=10, pieces={"count": 4},
                             confidence="0.96", portion_confidence="0.9")
    for foods, expected in [
        ([side, main], set()), ([side], {"side"}),
        ([main, side, side.model_copy(update={"item_id": "extra"})], {"side", "extra"}),
        ([main, side.model_copy(update={"review": "recipe"})], {"side"}),
        ([main, side.model_copy(update={"portion_confidence": Decimal(".79")})], {"side"}),
        ([main.model_copy(update={"review": "portion"}), side], {"main", "side"}),
    ]:
        vision = FakeVisionModelProvider()
        vision.queue_result(foods)
        graph = MealAnalysisGraph(provider=Provider(), vision_provider=vision, tools=_nutrition_tools())
        result = asyncio.run(graph.ainvoke(_state()))
        assert {q.item_id for q in result.clarification_questions} == expected
        if expected:
            assert result.status == AgentRuntimeStatus.WAITING_INPUT
            continue
        assert result.status == AgentRuntimeStatus.COMPLETED and not result.missing_fields
        assert result.report["totals"]["energy_kcal"] == "200.0"
        assert result.report["items"][0]["check_portion"] and result.items[0].is_estimated
        restored = MealAgentState.model_validate_json(result.model_dump_json())
        edited = asyncio.run(graph.ainvoke(restored, resume={"corrections": {"side": {"grams": "4"}}}))
        assert edited.report["totals"]["energy_kcal"] == "197.0"
        assert "check_portion" not in edited.report["items"][0]
        assert len(vision.calls) == edited.budget.model_calls == 1


def test_volume_is_not_an_answer_and_conflicting_cup_nutrition_cannot_be_displayed():
    class WrongBasis(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            assert items["side"]["grams"] == "90" and items["side"]["cup_ml"] == "250"
            result, meta = await super().estimate_foods({"side": {"food": "米饭", "grams": "200"}})
            result.items[0].estimated_grams = result.items[0].cup_grams = Decimal(200)
            return result, meta

    for provider in (FakeReasoningModelProvider(), WrongBasis()):
        vision = FakeVisionModelProvider()
        vision.queue_result([VisionMealItemDTO(
            item_id="side", food_name="米饭", volume_ml=115, estimated_grams=90,
            confidence="0.95", portion_confidence="0.90",
        )])
        graph = MealAnalysisGraph(provider=provider, vision_provider=vision, tools=_nutrition_tools())
        result = asyncio.run(graph.ainvoke(_state()))
        if isinstance(provider, WrongBasis):
            assert result.status == AgentRuntimeStatus.FAILED and result.report is None
        else:
            # Older responses without a cup measure still use the original serving.
            assert result.status == AgentRuntimeStatus.COMPLETED
            assert result.report["totals"]["energy_kcal"] == "117.0"
        assert not result.clarification_questions and result.budget.model_calls == len(vision.calls) == 1


def test_no_volume_fallback_for_a_missing_weight_review_or_name_and_no_user_override():
    class Provider(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            assert all("cup_ml" not in value for value in items.values())
            return await super().estimate_foods(items)

    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id="a", food_name="汤", volume_ml=250, estimated_grams=None,
                          confidence="0.96", portion_confidence="0.9"),
        VisionMealItemDTO(item_id="b", food_name="肉", volume_ml=100, estimated_grams=70,
                          confidence="0.96", portion_confidence="0.9", review="recipe"),
        VisionMealItemDTO(item_id="c", food_name="炖牛肉", volume_ml=140, estimated_grams=90,
                          pieces={"count": 6}, confidence="0.97", portion_confidence="0.59"),
        VisionMealItemDTO(item_id="d", food_name="未知", volume_ml=200, estimated_grams=80,
                          confidence="0.95", portion_confidence="0.95", review="identity"),
    ])
    graph = MealAnalysisGraph(provider=Provider(), vision_provider=vision, tools=_nutrition_tools())
    pending = asyncio.run(graph.ainvoke(_state()))
    assert pending.status == AgentRuntimeStatus.WAITING_INPUT
    assert all(x.visual_volume_ml is None and x.visual_count is None for x in pending.items)
    assert {q.item_id: (q.field, q.can_accept_estimate) for q in pending.clarification_questions} == {
        "a": ("grams", False), "b": ("preparation", True),
        "c": ("grams", True), "d": ("preparation", False),
    }
    completed = asyncio.run(graph.ainvoke(pending, resume={"answers": {
        "a": {"grams": "130"}, "b": {"accept_estimate": True}, "c": {"grams": "96"},
        "d": {"name": "米饭", "grams": "123"},
    }}))
    assert completed.status == AgentRuntimeStatus.COMPLETED
    assert [item.grams for item in completed.items] == [130, 70, 96, 123]
    assert len(vision.calls) == 1


def test_conflicting_count_cannot_offer_a_draft_that_fails_after_rescaling():
    from app.nutrition.estimates import validate_serving
    from app.providers.reasoning.dto import ServingDTO

    # A small rounding discrepancy fits the minimum 1 kcal tolerance for the
    # counted portion. Scaling it to the visual mass would amplify that error.
    basis = ServingDTO(energy_kcal=Decimal("2.4"), protein_g=Decimal(0),
                       fat_g=Decimal("0.2"), carbohydrate_g=Decimal(0))
    assert validate_serving(basis.model_dump(), Decimal("1.1")) == basis.model_dump()

    class Provider(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            assert items["one"]["portion"].startswith("共4个")
            result, meta = await super().estimate_foods({"one": {"food": "小食", "grams": "1.1"}})
            entry, = result.items
            entry.estimated_grams = Decimal("1.1")
            entry.nutrition = basis
            return result, meta

    vision = FakeVisionModelProvider()
    vision.queue_result([VisionMealItemDTO(
        item_id="one", food_name="小食", estimated_grams="490.5",
        pieces={"count": 4}, confidence="0.96", portion_confidence="0.90",
    )])
    graph = MealAnalysisGraph(provider=Provider(), vision_provider=vision, tools=_nutrition_tools())
    failed = asyncio.run(graph.ainvoke(_state()))
    assert failed.status == AgentRuntimeStatus.FAILED and failed.report is None
    assert failed.validation_issues == ("one",) and not failed.clarification_questions
    assert failed.budget.model_calls == len(vision.calls) == 1


def test_a_bare_count_cannot_expand_pieces_to_full_servings_but_explicit_whole_units_must_be_reviewed():
    class Provider(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            assert all("portion" in f for f in items.values())
            result, meta = await super().estimate_foods({k: {"food": "米饭", "grams": "400"} for k in items})
            for entry in result.items:
                entry.estimated_grams = Decimal(400)
            return result, meta

    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id=key, food_name=food, preparation=prep, review=review, pieces={"count": 4},
                          estimated_grams=100, confidence="0.95", portion_confidence="0.9")
        for key, food, prep, review in (
            ("a", "烤饼", None, None), ("b", "pears", "whole", None),
            ("c", "桃子", "整颗", None), ("d", "咸派", None, "recipe"),
        )
    ])
    graph = MealAnalysisGraph(provider=Provider(), vision_provider=vision, tools=_nutrition_tools())
    state = asyncio.run(graph.ainvoke(_state()))
    assert [(q.item_id, q.field) for q in state.clarification_questions] == [
        ("b", "grams"), ("c", "grams"), ("d", "preparation"),
    ]
    assert state.report["items"][0]["check_portion"] is True
    assert state.report["items"][0]["energy_kcal"] == "130.0"
    assert state.items[0].original_serving["grams"] == "400"
    assert state.report["totals"]["energy_kcal"] == "520.0"


def test_cut_pieces_use_visible_mass_and_missing_mass_cannot_be_inferred_from_slices():
    class Provider(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            assert set(items) == {"a", "b", "c"}
            assert [it["grams"] for it in items.values()] == ["65", "80", "110"]
            return await super().estimate_foods(items)

    vision = FakeVisionModelProvider()
    vision.queue_result([VisionMealItemDTO(
        item_id=key, food_name=food, preparation=prep, confidence="0.97", portion_confidence="0.9",
        estimated_grams=grams, pieces={"count": 4},
    ) for key, food, prep, grams in (
        ("a", "苹果", "切块", 65), ("b", "corn cob halves", None, 80),
        ("c", "梨", "SLICED", 110), ("d", "香肠片", "煎", None),
    )])
    graph = MealAnalysisGraph(provider=Provider(), vision_provider=vision, tools=_nutrition_tools())
    waiting = asyncio.run(graph.ainvoke(_state()))
    assert all(item.visual_count is None for item in waiting.items)
    question, = waiting.clarification_questions
    assert question.item_id == "d" and not question.can_accept_estimate
    assert waiting.report["totals"]["energy_kcal"] == "331.5"


def test_implausible_occlusion_or_explicit_recipe_ambiguity_cannot_be_downgraded_to_a_note():
    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id=key, food_name="水煮蛋", confidence="0.98", portion_confidence="0.9",
                          estimated_grams=100, pieces=pieces, review=review)
        for key, pieces, review in (
            ("a", {"count": 2, "hidden_count": 4}, None),
            ("b", {"count": 1500, "hidden_count": 600}, None),
            ("c", {"count": 2, "hidden_count": 4}, "recipe"),
            ("d", {"count": 1, "hidden_count": 1}, None),
        )
    ])
    waiting = asyncio.run(MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision,
                                           tools=_nutrition_tools()).ainvoke(_state()))
    assert all(i.visual_count is None for i in waiting.items)
    assert [(q.field, q.can_accept_estimate) for q in waiting.clarification_questions] == [
        ("grams", True), ("grams", True), ("preparation", True), ("grams", True),
    ]
    assert not any(i.get("check_portion") for i in waiting.report["items"])


def test_different_names_for_oven_cooking_keep_the_method_but_not_an_extra_question():
    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id=key, food_name=food, preparation=prep, review=review,
                          estimated_grams=100, confidence="0.95", portion_confidence="0.9")
        for key, food, prep, review in (
            ("a", "土豆", "烘烤或烤制", None), ("b", "potato", "baked or roasted", None),
            ("c", "红薯", "烤/烘烤", "recipe"), ("d", "potato", "baked or fried", None),
        )
    ])
    waiting = asyncio.run(MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision,
                                           tools=_nutrition_tools()).ainvoke(_state()))
    assert [i.normalized_name for i in waiting.items] == ["烤土豆", "baked potato", "烤红薯", "potato"]
    assert [q.item_id for q in waiting.clarification_questions] == ["c", "d"]


def test_water_cooking_alternatives_do_not_force_a_question_or_suppress_explicit_reviews():
    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id="a", food_name="鸡胸肉", preparation="蒸或水煮", estimated_grams=100, confidence="0.9"),
        VisionMealItemDTO(item_id="b", food_name="芹菜", preparation="boiled or steamed", estimated_grams=100, confidence="0.9"),
        VisionMealItemDTO(item_id="c", food_name="虾", preparation="白灼/蒸", estimated_grams=100,
                          confidence="0.9", review="recipe"),
    ])
    graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools())
    pending = asyncio.run(graph.ainvoke(_state()))
    assert [i.normalized_name for i in pending.items] == ["鸡胸肉", "芹菜", "虾"]
    assert [q.item_id for q in pending.clarification_questions] == ["c"]


def test_indeterminate_piece_size_cannot_use_the_visual_mass_with_unknown_nutrition():
    vision = FakeVisionModelProvider()
    vision.queue_result([VisionMealItemDTO(
        item_id="eggs", food_name="水煮蛋", estimated_grams=120, confidence="0.99", pieces={"count": 2},
    )])
    graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools())
    waiting = asyncio.run(graph.ainvoke(_state()))
    question, = waiting.clarification_questions
    assert question.field == "grams" and not question.can_accept_estimate
    assert waiting.report["items"] == [] and waiting.items[0].grams is None
    done = asyncio.run(graph.ainvoke(waiting, resume={"answers": {"eggs": {"grams": "100"}}}))
    assert done.report["totals"]["energy_kcal"] == "155.0"
    assert done.status == AgentRuntimeStatus.COMPLETED and len(vision.calls) == 1


def test_visual_identity_does_not_apply_an_unconfirmed_weight_or_count_to_a_different_food():
    vision = FakeVisionModelProvider()
    vision.queue_result([VisionMealItemDTO(
        item_id="food", food_name="鸡蛋", estimated_grams=120, confidence="0.5", pieces={"count": 2},
    )])
    graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools())
    waiting = asyncio.run(graph.ainvoke(_state()))
    assert waiting.items[0].grams is None and waiting.items[0].visual_count is None
    pending_weight = asyncio.run(graph.ainvoke(waiting, resume={"answers": {"food": {"name": "米饭"}}}))
    assert pending_weight.clarification_questions[0].field == "grams" and not pending_weight.budget.model_calls
    done = asyncio.run(graph.ainvoke(pending_weight, resume={"answers": {"food": {"grams": "100"}}}))
    assert done.report["totals"]["energy_kcal"] == "130.0" and len(vision.calls) == 1


def test_visual_preparation_is_not_duplicated_and_ambiguous_methods_are_reviewed():
    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id="a", food_name="豆腐", preparation="原味生豆腐",
                          estimated_grams=70, confidence="0.9"),
        VisionMealItemDTO(item_id="b", food_name="鸡胸肉", preparation="油煎或水煮",
                          estimated_grams=110, confidence="0.9"),
    ])
    graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools())
    pending = asyncio.run(graph.ainvoke(_state()))
    assert [i.normalized_name for i in pending.items] == ["原味生豆腐", "鸡胸肉"]
    question, = pending.clarification_questions
    assert question.item_id == "b" and question.field == "preparation" and question.can_accept_estimate


def test_heap_and_thick_cuts_are_checked_once_and_editing_uses_the_unscaled_basis():
    from app.providers.reasoning.dto import ServingDTO

    class Provider(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            assert items == {
                "cuts": {"food": "煎香肠", "grams": "40"},
                "heap": {"food": "炒饭", "grams": "144", "cup_ml": "250"},
                "flat": {"food": "sliced apple", "grams": "75"},
            }
            result, meta = await super().estimate_foods(items)
            cuts, heap, _ = result.items
            cuts.nutrition = ServingDTO(energy_kcal=100, protein_g=6, fat_g=8, carbohydrate_g=1)
            heap.cup_grams = Decimal(200)
            return result, meta

    vision = FakeVisionModelProvider()
    args = dict(confidence=".95", portion_confidence=".9", volume_ml=125,
                footprint={"area_cm2": 50, "depth_mm": 25})
    vision.queue_result([
        VisionMealItemDTO(item_id="cuts", food_name="香肠", preparation="煎", estimated_grams=40,
                          cuts={"count": 12, "diameter_mm": 25, "length_mm": 20}, heaped=True, **args),
        VisionMealItemDTO(item_id="heap", food_name="炒饭", estimated_grams=144, heaped=True, **args),
        VisionMealItemDTO(item_id="flat", food_name="apple", preparation="sliced", estimated_grams=75, **args),
    ])
    graph = MealAnalysisGraph(provider=Provider(), vision_provider=vision, tools=_nutrition_tools())
    result = asyncio.run(graph.ainvoke(_state()))
    assert result.status == AgentRuntimeStatus.COMPLETED
    assert not result.clarification_questions
    cuts, heap, flat = result.items
    assert [x.grams for x in result.items] == [Decimal("70.8"), 144, 75]
    assert cuts.nutrients.energy_kcal == 177 and cuts.original_serving["grams"] == "40"
    assert cuts.visual_cut_grams == Decimal("94.2") and cuts.visual_review == "advisory"
    assert cuts.visual_volume_ml is None and cuts.visual_geometry_ml is None
    assert cuts.visual_count is None and heap.visual_heaped and not flat.visual_heaped
    assert "diameter_mm" not in result.model_dump_json() and "visual_cut" not in str(result.report)
    loaded = MealAgentState.model_validate_json(result.model_dump_json())
    edited = asyncio.run(graph.ainvoke(loaded, resume={"corrections": {"cuts": {"grams": "40"}, "heap": {"grams": "90"}}}))
    assert edited.items[0].grams == 40 and edited.items[0].nutrients.energy_kcal == 100
    assert edited.items[1].grams == 90 and not edited.items[1].is_estimated
    assert all(not it.visual_heaped and it.visual_cut_grams is None for it in edited.items)
    assert len(vision.calls) == edited.budget.model_calls == 1


def test_uncertain_or_inconsistent_segments_never_supply_missing_grams_or_bypass_review():
    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id=key, food_name="香肠", preparation="煎", heaped=True,
                          confidence=".95", portion_confidence=confidence, review=review,
                          estimated_grams=grams, pieces=pieces,
                          cuts={"count": 12, "diameter_mm": 25, "length_mm": 20})
        for key, grams, confidence, review, pieces in [
            ("a", 40, ".79", None, None), ("b", None, ".9", None, None),
            ("c", 40, ".9", "portion", None), ("d", 40, ".91", None, {"count": 5}),
        ]
    ])
    graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools())
    state = asyncio.run(graph.ainvoke(_state()))
    assert state.status == AgentRuntimeStatus.WAITING_INPUT
    assert [(q.item_id, q.can_accept_estimate) for q in state.clarification_questions] == [("b", False), ("c", True)]
    assert [it.grams for it in state.items] == [40, None, 40, 40]
    assert all(it.visual_cut_grams is None and it.visual_count is None for it in state.items)


def test_partial_counts_can_protect_small_piled_cuts_but_never_become_whole_servings():
    class Provider(FakeReasoningModelProvider):
        async def estimate_foods(self, items):
            assert all(payload == {"food": "切丁莲藕", "grams": "90", "cup_ml": "250"} for payload in items.values())
            result, meta = await super().estimate_foods(items)
            for entry in result.items:
                entry.cup_grams = Decimal(160)
            return result, meta

    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(
            item_id=key, food_name="莲藕", preparation="切丁", estimated_grams=90, confidence=".96",
            portion_confidence=".9", volume_ml=100, footprint={"area_cm2": 40, "depth_mm": 25},
            pieces={"count": count, "hidden_count": hidden},
        )
        for key, count, hidden in [("pile", 16, 4), ("one_layer", 18, 0), ("sparse", 5, 2), ("unlikely", 16, 17)]
    ])
    graph = MealAnalysisGraph(provider=Provider(), vision_provider=vision, tools=_nutrition_tools())
    result = asyncio.run(graph.ainvoke(_state()))
    assert result.status == AgentRuntimeStatus.COMPLETED and not result.clarification_questions
    assert all(item.visual_count is None and item.visual_hidden_count == 0 for item in result.items)
    assert [item.visual_heaped for item in result.items] == [True, False, False, False]
    assert [item.grams for item in result.items] == [90, Decimal("75.9"), Decimal("75.9"), Decimal("75.9")]
    assert len(vision.calls) == result.budget.model_calls == 1


def test_cut_description_does_not_turn_equivalent_cooking_methods_into_a_recipe_question():
    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id=key, food_name=food, preparation=prep, review=review,
                          estimated_grams=100, confidence="0.95", portion_confidence="0.9")
        for key, food, prep, review in (
            ("a", "diced cooked chicken breast", "boiled or poached, cubed", None),
            ("b", "potato", "diced, roasted or baked", None),
            ("c", "白萝卜", "水煮或蒸，切丁", None),
            ("d", "carrot", "boiled or fried, sliced", None),
            ("e", "鸡胸肉", "切块，煎或烤", "recipe"),
        )
    ])
    graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools())
    waiting = asyncio.run(graph.ainvoke(_state()))
    assert [i.normalized_name for i in waiting.items] == [
        "diced cooked chicken breast", "baked diced potato", "切丁白萝卜", "carrot", "鸡胸肉",
    ]
    assert [q.item_id for q in waiting.clarification_questions] == ["d", "e"]


def test_modifiers_cannot_erase_unknown_ingredients_ambiguous_methods_or_provider_review():
    vision = FakeVisionModelProvider()
    vision.queue_result([
        VisionMealItemDTO(item_id=key, food_name="vegetables", preparation=prep, review=review,
                          estimated_grams=100, confidence="0.95", portion_confidence="0.9")
        for key, prep, review in (
            ("a", "boiled or poached, buttered", None), ("b", "baked or roasted, diced", "recipe"),
            ("c", "diced, steamed or poached, with cream", None), ("d", "fried or poached, diced", None),
            ("e", "boiled or diced, poached", None),
        )
    ])
    graph = MealAnalysisGraph(provider=FakeReasoningModelProvider(), vision_provider=vision, tools=_nutrition_tools())
    waiting = asyncio.run(graph.ainvoke(_state()))
    assert [q.item_id for q in waiting.clarification_questions] == list("abcde")
