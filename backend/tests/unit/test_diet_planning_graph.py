"""RED contracts for the bounded, tool-only diet-planning subgraph."""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.agent.graph import DietPlanningGraph
from app.agent.state import DietPlanningAction, DietPlanningState, MealAgentState
from app.agent.tools import PlanningToolAdapter
from app.planning.schemas import (
    DailyTarget,
    MealSlot,
    PlanValidationAction,
    PlanValidationResult,
    PlannedMeal,
    PlanningNutritionValues,
    PlanningProfileInput,
    PreferenceReview,
    TargetCalculationResult,
    TargetRange,
)


def _profile() -> PlanningProfileInput:
    return PlanningProfileInput.model_validate(
        {
            "height_cm": "170",
            "weight_kg": "65",
            "age_years": 30,
            "formula_variant": "mifflin_st_jeor_female",
            "activity_level": "moderate",
            "goal": "loss",
            "goal_speed": "gradual_loss",
        }
    )


def _preferences(*, confirmed: bool = True) -> PreferenceReview:
    return PreferenceReview(
        confirmed=confirmed,
        exclusions=("花生",),
        taste_preferences=("清淡",),
    )


def _target() -> DailyTarget:
    return DailyTarget(
        energy_kcal=TargetRange(lower=Decimal("1700"), upper=Decimal("1900")),
        carbohydrate_g=TargetRange(lower=Decimal("190"), upper=Decimal("300")),
        protein_g=TargetRange(lower=Decimal("50"), upper=Decimal("130")),
        fat_g=TargetRange(lower=Decimal("40"), upper=Decimal("70")),
    )


def _meal(slot: MealSlot, name: str) -> PlannedMeal:
    return PlannedMeal(
        slot=slot,
        recipe_id=uuid.uuid4(),
        display_name=name,
        portion_description="一份",
        portion_grams=Decimal("100"),
        method_tags=("快手",),
        flavour_tags=("清淡",),
        matched_preference_summaries=("偏好：清淡",),
        matched_exclusion_summaries=(),
        nutrients=PlanningNutritionValues(
            energy_kcal=Decimal("600"),
            protein_g=Decimal("30"),
            fat_g=Decimal("20"),
            carbohydrate_g=Decimal("70"),
        ),
    )


class FakePlanningTools(PlanningToolAdapter):
    """A narrow graph-port fake; graph tests must not reach services or repositories."""

    def menu_history(self, *, user_id, thread_id):
        from app.planning.variety import MenuHistory
        return MenuHistory()

    def __init__(
        self,
        *,
        composition_action: PlanValidationAction = PlanValidationAction.PASS,
        validation_action: PlanValidationAction = PlanValidationAction.PASS,
    ) -> None:
        self.target_calls = 0
        self.compose_calls = 0
        self.validate_calls = 0
        self.validated_meals: list[tuple[PlannedMeal, ...]] = []
        self.upsert_calls: list[tuple[uuid.UUID, PlanningProfileInput, str]] = []
        self.capture_calls: list[tuple[uuid.UUID, uuid.UUID, str]] = []
        self.replacement_calls: list[tuple[MealSlot, str]] = []
        self._composition_action = composition_action
        self._validation_action = validation_action

    def calculate_daily_target(
        self, *, profile: PlanningProfileInput, preferences: PreferenceReview
    ) -> TargetCalculationResult:
        self.target_calls += 1
        if not preferences.confirmed:
            return TargetCalculationResult(
                action=PlanValidationAction.NEEDS_INPUT,
                safe_message="请确认偏好。",
            )
        return TargetCalculationResult(
            action=PlanValidationAction.PASS,
            target=_target(),
            safe_message="目标已计算。",
        )

    async def suggest_meals(self, constraints):
        from app.providers.reasoning.fake import FakeReasoningModelProvider
        if constraints["replace"]:
            self.replacement_calls.append((MealSlot(constraints["slots"][0]), constraints["intent"]))
        else:
            self.compose_calls += 1
        if self._composition_action != PlanValidationAction.PASS:
            raise ValueError("invalid model response")
        result, metadata = await FakeReasoningModelProvider().suggest_meals(constraints)
        names = {"breakfast": "燕麦早餐", "lunch": "鸡胸肉午餐", "dinner": "豆腐晚餐"}
        for dish in result.meals:
            dish.name = names[dish.slot]
            if constraints["replace"] and constraints["replace"] != "清淡鸡丝午餐":
                dish.name = constraints["food"] or "清淡鸡丝午餐"
        return result, metadata

    def validate_daily_plan(
        self, *, target: DailyTarget, meals: tuple[PlannedMeal, ...], allow_target_relaxation: bool
    ) -> PlanValidationResult:
        self.validate_calls += 1
        self.validated_meals.append(meals)
        return PlanValidationResult(
            action=self._validation_action,
            rule_id="planning-validation-pass",
            relaxed_metric="energy_or_macro" if self._validation_action is PlanValidationAction.RELAX else None,
            safe_message="餐单已校验。",
        )

    def upsert_planning_profile(
        self, *, user_id: uuid.UUID, profile: PlanningProfileInput, command_key: str
    ) -> None:
        self.upsert_calls.append((user_id, profile, command_key))

    def capture_explicit_preferences(
        self, *, user_id: uuid.UUID, run_id: uuid.UUID, statement: str
    ) -> tuple[object, ...]:
        self.capture_calls.append((user_id, run_id, statement))
        return ()

def _state(*, preferences: PreferenceReview | None = None, save_profile: bool = False) -> DietPlanningState:
    return DietPlanningState(
        user_id=uuid.uuid4(),
        thread_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        command_key="diet-plan-command-key-0001",
        profile=_profile(),
        preferences=preferences or _preferences(),
        save_profile=save_profile,
        graph_version="diet-planning-graph.v1",
        prompt_version="diet-planning-command.v1",
        tool_version="planning-tools.v1",
        next_action=DietPlanningAction.READ_CONTEXT,
    )


def test_confirmed_profile_runs_only_through_tools_and_returns_exactly_three_safe_slots() -> None:
    tools = FakePlanningTools()
    state = _state(save_profile=True)

    completed = asyncio.run(DietPlanningGraph(provider=tools, tools=tools).ainvoke(state))

    assert completed.status.value == "completed"
    assert completed.report is not None
    assert tuple(meal["slot"] for meal in completed.report["meals"]) == (
        "breakfast",
        "lunch",
        "dinner",
    )
    assert tools.target_calls == tools.compose_calls == tools.validate_calls == 1
    assert [meal.display_name for meal in tools.validated_meals[0]] == [
        "燕麦早餐", "鸡胸肉午餐", "豆腐晚餐"
    ]
    assert tools.upsert_calls == [(state.user_id, state.profile, state.command_key)]
    import json

    serialized = json.dumps(completed.report, ensure_ascii=False)
    for forbidden in ("prompt", "provider", "candidate", "tool_output", "cost", "recipe_id"):
        assert forbidden not in serialized


def test_unconfirmed_preferences_stop_before_target_or_recipe_calls_and_never_persist_profile() -> None:
    tools = FakePlanningTools()

    waiting = asyncio.run(DietPlanningGraph(provider=tools, tools=tools).ainvoke(
        _state(preferences=_preferences(confirmed=False), save_profile=True)
    ))

    assert waiting.status.value == "waiting_input"
    assert waiting.report == {"stage": "needs_input", "message": "请确认本次资料与饮食偏好后继续。"}
    assert tools.target_calls == tools.compose_calls == tools.validate_calls == 0
    assert tools.upsert_calls == []


def test_deterministic_composition_failure_stops_without_identical_retries() -> None:
    tools = FakePlanningTools(composition_action=PlanValidationAction.REPLAN)

    stopped = asyncio.run(DietPlanningGraph(provider=tools, tools=tools).ainvoke(_state()))

    assert stopped.status.value == "limit_reached"
    assert stopped.replan_count == 0
    assert tools.compose_calls == 1
    assert tools.validate_calls == 0
    assert stopped.report == {"stage": "needs_input", "message": "未生成符合要求的餐单，请调整偏好或稍后重试。"}


def test_hard_validation_failure_is_not_recomputed_or_relaxed() -> None:
    tools = FakePlanningTools(validation_action=PlanValidationAction.REPLAN)
    stopped = asyncio.run(DietPlanningGraph(provider=tools, tools=tools).ainvoke(_state()))
    assert stopped.status.value == "limit_reached"
    assert tools.compose_calls == tools.validate_calls == 1
    assert stopped.report == {"stage": "needs_input", "message": "餐单已校验。"}


def test_initial_target_relaxation_completes_with_a_public_deviation() -> None:
    tools = FakePlanningTools(validation_action=PlanValidationAction.RELAX)

    completed = asyncio.run(DietPlanningGraph(provider=tools, tools=tools).ainvoke(_state()))

    assert completed.status.value == "completed"
    assert completed.report is not None
    assert completed.report["stage"] == "complete"
    assert set(completed.report["relaxation"]) == {
        "metric", "original_range", "plan_value", "deviation", "reason"
    }


def test_planning_and_meal_checkpoints_use_incompatible_versioned_codecs() -> None:
    planning = _state()

    with pytest.raises(ValidationError):
        MealAgentState.model_validate(planning.model_dump(mode="json"))
    with pytest.raises(ValidationError):
        DietPlanningState.model_validate(
            MealAgentState(
                user_id=uuid.uuid4(),
                thread_id=uuid.uuid4(),
                run_id=uuid.uuid4(),
                messages=("米饭 100 克",),
                graph_version="meal-agent-graph.v1",
                prompt_version="reasoning-parse.v1",
                tool_version="nutrition-tools-v1",
            ).model_dump(mode="json")
        )


def test_explicit_lunch_feedback_replaces_only_lunch_and_captures_once() -> None:
    tools = FakePlanningTools()
    original = asyncio.run(DietPlanningGraph(provider=tools, tools=tools).ainvoke(_state()))

    adjusted = asyncio.run(
        DietPlanningGraph(provider=tools, tools=tools).ainvoke(
            original, resume={"feedback": "午餐换清淡一些"}
        )
    )

    assert adjusted.status.value == "completed"
    assert [meal.display_name for meal in adjusted.meals] == [
        "燕麦早餐",
        "清淡鸡丝午餐",
        "豆腐晚餐",
    ]
    assert adjusted.preferences.exclusions == ("花生",)
    assert tools.replacement_calls == [(MealSlot.LUNCH, "lighter")]
    assert tools.capture_calls == [(original.user_id, original.run_id, "午餐换清淡一些")]
    assert adjusted.report is not None
    assert adjusted.report["adjustment"] == {
        "changed_slots": ["lunch"],
        "matched_constraint": "清淡",
        "range_status": adjusted.report["adjustment"]["range_status"],
    }

    replay = asyncio.run(DietPlanningGraph(provider=tools, tools=tools).ainvoke(adjusted))
    assert replay == adjusted
    assert len(tools.capture_calls) == 1


def test_named_food_is_generated_without_catalog_and_exclusion_is_checked():
    tools = FakePlanningTools()
    graph = DietPlanningGraph(provider=tools, tools=tools)
    initial = asyncio.run(graph.ainvoke(_state()))
    replaced = asyncio.run(graph.ainvoke(initial, resume={"feedback": "午餐换成新创蔬菜汤"}))
    assert replaced.meals[1].display_name == "新创蔬菜汤"
    assert replaced.meals[0] == initial.meals[0]
    blocked = asyncio.run(graph.ainvoke(initial, resume={"feedback": "午餐换成花生汤"}))
    assert blocked.status.value == "limit_reached"
    assert "meals" not in blocked.report


def test_ambiguous_feedback_requires_a_closed_three_slot_choice_and_invalid_resume_is_noop() -> None:
    tools = FakePlanningTools()
    original = asyncio.run(DietPlanningGraph(provider=tools, tools=tools).ainvoke(_state()))

    waiting = asyncio.run(
        DietPlanningGraph(provider=tools, tools=tools).ainvoke(original, resume={"feedback": "换清淡"})
    )

    assert waiting.status.value == "waiting_input"
    assert waiting.report == {
        "stage": "needs_input",
        "message": "请选择要调整的餐次。",
        "input_choices": ["breakfast", "lunch", "dinner"],
    }
    invalid = asyncio.run(
        DietPlanningGraph(provider=tools, tools=tools).ainvoke(waiting, resume={"slot": "snack"})
    )
    assert invalid is waiting
    assert tools.replacement_calls == []


def test_adjustment_relaxes_only_energy_or_macro_and_fourth_command_skips_composition() -> None:
    tools = FakePlanningTools()
    original = asyncio.run(DietPlanningGraph(provider=tools, tools=tools).ainvoke(_state()))
    current = original

    for _ in range(3):
        current = asyncio.run(
            DietPlanningGraph(provider=tools, tools=tools).ainvoke(
                current, resume={"feedback": "午餐换清淡一些"}
            )
        )

    assert current.status.value == "completed"
    assert current.replan_count == 3
    assert current.report is not None
    assert current.report["adjustment"]["changed_slots"] == ["lunch"]
    calls_before_fourth = len(tools.replacement_calls)
    fourth = asyncio.run(
        DietPlanningGraph(provider=tools, tools=tools).ainvoke(
            current, resume={"feedback": "午餐换清淡一些"}
        )
    )
    assert fourth.status.value == "limit_reached"
    assert fourth.report == {
        "stage": "needs_input",
        "code": "LIMIT_REACHED",
        "message": "本次计划已达到三次调整上限；请新建计划或修改资料与目标。",
    }
    assert len(tools.replacement_calls) == calls_before_fourth


def test_relaxation_projection_contains_only_energy_or_macro_range_details() -> None:
    initial_tools = FakePlanningTools()
    original = asyncio.run(DietPlanningGraph(provider=initial_tools, tools=initial_tools).ainvoke(_state()))
    adjusting_tools = FakePlanningTools(validation_action=PlanValidationAction.RELAX)

    adjusted = asyncio.run(
        DietPlanningGraph(provider=adjusting_tools, tools=adjusting_tools).ainvoke(
            original, resume={"feedback": "午餐换清淡一些"}
        )
    )

    assert adjusted.report is not None
    relaxation = adjusted.report["adjustment"]["relaxation"]
    assert relaxation["metric"] in {"energy_kcal", "carbohydrate_g", "protein_g", "fat_g"}
    assert set(relaxation) == {"metric", "original_range", "plan_value", "deviation", "reason"}


def test_temporary_adjustment_preferences_are_applied_to_the_current_plan_once() -> None:
    from app.agent.tools import CapturedPreferenceSummary

    class TemporaryTools(FakePlanningTools):
        def capture_explicit_preferences(self, *, user_id, run_id, statement):
            self.capture_calls.append((user_id, run_id, statement))
            return (
                CapturedPreferenceSummary(category="avoidance", canonical_text="不吃辣", scope="current_plan"),
                CapturedPreferenceSummary(category="stable_preference", canonical_text="清淡", scope="current_plan"),
            )

        async def suggest_meals(self, constraints):
            if constraints["replace"]:
                assert constraints["exclusions"] == ("花生", "辣")
                assert constraints["tastes"] == ("清淡",)
            return await super().suggest_meals(constraints)

    tools = TemporaryTools()
    graph = DietPlanningGraph(provider=tools, tools=tools)
    original = asyncio.run(graph.ainvoke(_state()))
    adjusted = asyncio.run(graph.ainvoke(original, resume={"feedback": "今天午餐换清淡一些，不吃辣"}))
    assert adjusted.status.value == "completed"
    assert len(tools.capture_calls) == 1
    assert original.preferences.exclusions == ("花生",)
    assert asyncio.run(graph.ainvoke(adjusted)) == adjusted
    assert len(tools.capture_calls) == 1


def test_range_relaxation_reuses_meals_without_spending_adjustment_count():
    class RangeMissTools(FakePlanningTools):
        def validate_daily_plan(self, *, target, meals, allow_target_relaxation):
            self.validate_calls += 1
            self.validated_meals.append(meals)
            return PlanValidationResult(
                action=PlanValidationAction.RELAX if allow_target_relaxation else PlanValidationAction.REPLAN,
                rule_id="energy_kcal-target-relaxation" if allow_target_relaxation else "energy_kcal-out-of-range",
                relaxed_metric="energy_kcal" if allow_target_relaxation else None,
                relaxation_available=not allow_target_relaxation,
                safe_message="能量目标存在偏差。",
            )
    tools = RangeMissTools()
    completed = asyncio.run(DietPlanningGraph(provider=tools, tools=tools).ainvoke(_state()))
    assert completed.status.value == "completed"
    assert completed.replan_count == 0
    assert tools.compose_calls == 1
    assert tools.validate_calls == 2
    assert tools.validated_meals[0] is tools.validated_meals[1]
    assert "能量目标存在偏差" in str(completed.report)


def test_exhausted_tool_budget_stops_before_another_domain_call():
    tools = FakePlanningTools()
    state = _state()
    state = state.model_copy(update={"budget": state.budget.model_copy(update={"tool_calls": 12})})
    stopped = asyncio.run(DietPlanningGraph(provider=tools, tools=tools).ainvoke(state))
    assert stopped.status.value == "limit_reached"
    assert tools.target_calls == tools.compose_calls == tools.validate_calls == 0


@pytest.mark.parametrize("rule", ["confirmed-exclusion", "minimum-plan-energy-floor", "fat_g-ratio-out-of-range"])
def test_hard_constraint_cannot_offer_relaxation(rule):
    with pytest.raises(ValidationError, match="only target range"):
        PlanValidationResult(action=PlanValidationAction.REPLAN, rule_id=rule, relaxation_available=True, safe_message="不可放宽。")


@pytest.mark.parametrize("recover", [True, False])
def test_repeated_menu_only_retries_once_before_validation(recover):
    from app.planning.variety import MealHint, MenuHistory

    calls = []
    state = _state()

    class RepeatingTools(FakePlanningTools):
        def menu_history(self, *, user_id, thread_id):
            assert (user_id, thread_id) == (state.user_id, state.thread_id)
            return MenuHistory(
                previous=(MealHint("breakfast", "牛奶燕麦粥", "煮"),),
                recent=(MealHint("lunch", "虾仁面", "煮"),),
            )

        async def suggest_meals(self, constraints):
            calls.append(constraints)
            result, metadata = await super().suggest_meals(constraints)
            if recover and len(calls) == 2:
                result.meals[0].name = "小米粥"
            return result, metadata

    tools = RepeatingTools()
    result = asyncio.run(DietPlanningGraph(provider=tools, tools=tools).ainvoke(state))
    assert len(calls) == result.budget.model_calls == 2
    assert calls[0]["previous"] == [{"slot": "breakfast", "name": "牛奶燕麦粥", "method": "煮", "staple": "porridge"}]
    assert calls[0]["recent"][0]["name"] == "虾仁面"
    assert sum(m["energy_kcal"] for m in calls[0]["portion_guide"].values()) == 1800
    assert "rejected" not in calls[0]
    assert calls[1]["rejected"] == [{"slot": "breakfast", "name": "燕麦早餐"}]
    if recover:
        assert result.status.value == "completed" and tools.validate_calls == 1
        assert result.report["meals"][0]["display_name"] == "小米粥"
    else:
        assert result.status.value == "limit_reached" and tools.validate_calls == 0
        assert "过于相似" in result.report["message"]
        assert "meals" not in result.report


def test_menu_variety_blocks_cosmetic_changes_and_same_day_copies():
    from app.planning.variety import MealHint, MenuHistory, repeated_slots

    history = MenuHistory(
        previous=(
            MealHint("breakfast", "小米粥配茶叶蛋和凉拌黄瓜", "煮"),
            MealHint("lunch", "番茄牛腩配米饭和清炒油菜", "炖"),
            MealHint("dinner", "清蒸鲈鱼配杂粮饭和蒜蓉西兰花", "蒸"),
        ),
        earlier_today=(MealHint("dinner", "虾仁炒面", "炒"), MealHint("lunch", "土豆炖牛肉", "炖")),
        recent=(MealHint("lunch", "香菇豆腐面", "煮"),),
    )
    proposed = (
        MealHint("breakfast", "小米粥配蒸南瓜和鸡蛋", "煮"),
        MealHint("lunch", "番茄鸡胸肉配糙米饭和清炒西兰花", "炒"),
        MealHint("dinner", "清蒸鲈鱼配冬瓜汤和杂粮饭", "蒸"),
    )
    assert repeated_slots(proposed, history) == ["breakfast", "lunch", "dinner"]
    assert repeated_slots(proposed, history, rotate_staples=False) == ["breakfast", "dinner"]
    assert repeated_slots((MealHint("lunch", "虾仁·炒面", "炒"),), history) == ["lunch"]
    assert repeated_slots((MealHint("dinner", "番茄滑虾配馒头", "炒"),), history) == ["dinner"]
    assert repeated_slots((MealHint("lunch", "香菇豆腐面", "煮"),), history) == []
    assert repeated_slots((history.previous[1],), history, specific_request=True) == ["lunch"]
