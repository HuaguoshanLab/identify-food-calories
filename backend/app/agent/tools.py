"""Tool adapter boundary between graph orchestration and deterministic nutrition services."""

from __future__ import annotations

from app.core.tracing import traced

import uuid
from decimal import Decimal
from app.core.logging import observed
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal
from typing import Protocol

from sqlalchemy.orm import Session

from app.planning.selection import MealSelectionPolicy
from app.planning.variety import MealHint, MenuHistory, repeated_slots
from app.nutrition.estimates import validate_serving as _validate_serving
from app.nutrition.estimates import resize_estimate as _resize_estimate
from app.nutrition.estimates import (
    assess_visual_portion, footprint_volume, minor_count_dispute, reliable_visual_portion,
    small_meal_impact, visual_weight,
)
from app.nutrition.household import cooked_cut_grams, cooked_strip_grams
from app.nutrition.estimates import RULE as PORTION_RULE, SOURCE as ESTIMATE_SOURCE

__all__ = ["validate_serving", "resize_estimate", "PORTION_RULE", "ESTIMATE_SOURCE",
           "assess_visual_portion", "visual_weight", "cooked_strip_grams", "reliable_visual_portion",
           "footprint_volume", "minor_count_dispute", "small_meal_impact", "cooked_cut_grams"]
from app.core.tracing import DisabledTracingRuntime, TracingRuntime
from app.retrieval.ports import RetrievedContextItem
from app.memory.ports import MemoryProvider
from app.planning.schemas import (
    DailyTarget,
    PlanValidationResult,
    PlanningProfileInput,
    PreferenceReview,
    MealSlot,
    PlannedMeal,
    TargetCalculationResult,
)
from app.planning.schemas import PlanningProfileWrite


@dataclass(frozen=True, slots=True)
class CapturedPreferenceSummary:
    """Validated preference effect without storage identifiers; temporary effects are not saved."""

    category: Literal["goal", "avoidance", "stable_preference"]
    canonical_text: str
    scope: Literal["long_term", "current_plan"] = "long_term"


class NutritionToolAdapter(Protocol):
    """The graph's complete nutrition authority; it never receives a Repository."""

    def retrieve_personal_context(
        self, *, user_id: uuid.UUID, query: str, catalog_version: str | None = None
    ) -> list[RetrievedContextItem]: ...

    def capture_explicit_preferences(
        self, *, user_id: uuid.UUID, run_id: uuid.UUID, statement: str
    ) -> tuple[CapturedPreferenceSummary, ...]: ...


class PlanningToolAdapter(Protocol):
    """The planning graph's complete authority; it never receives a Session or repository."""

    def menu_history(self, *, user_id: uuid.UUID, thread_id: uuid.UUID) -> MenuHistory: ...

    def calculate_daily_target(
        self, *, profile: PlanningProfileInput, preferences: PreferenceReview
    ) -> TargetCalculationResult: ...

    def validate_daily_plan(
        self, *, target: DailyTarget, meals: tuple[PlannedMeal, ...], allow_target_relaxation: bool
    ) -> PlanValidationResult: ...

    def upsert_planning_profile(
        self, *, user_id: uuid.UUID, profile: PlanningProfileInput, command_key: str
    ) -> None: ...

    def capture_explicit_preferences(
        self, *, user_id: uuid.UUID, run_id: uuid.UUID, statement: str
    ) -> tuple[CapturedPreferenceSummary, ...]: ...


@traced("nutrition.validate_nutrition_result")
def validate_serving(values: dict[str, Decimal], grams: Decimal) -> dict[str, Decimal]:
    return _validate_serving(values, grams)


@traced("nutrition.validate_nutrition_result")
def resize_estimate(snapshot: dict[str, str], grams: Decimal) -> dict[str, Decimal]:
    return _resize_estimate(snapshot, grams)


def meal_portion_guide(
    target: DailyTarget, fixed: list[PlannedMeal], slot: MealSlot | None,
) -> dict[str, dict[str, int]]:
    """Suggest portion sizes from the existing target; never substitute for actual estimates."""
    metrics = ("energy_kcal", "carbohydrate_g", "protein_g", "fat_g")
    totals = {}
    for metric in metrics:
        bounds = getattr(target, metric)
        midpoint = (bounds.lower + bounds.upper) / 2
        remaining = midpoint - sum(getattr(meal.nutrients, metric) for meal in fixed)
        totals[metric] = max(0, round(remaining))
    if slot is not None:
        return {slot.value: totals}
    breakfast = {k: round(v * Decimal("0.30")) for k, v in totals.items()}
    lunch = {k: round(v * Decimal("0.38")) for k, v in totals.items()}
    dinner = {k: v - breakfast[k] - lunch[k] for k, v in totals.items()}
    return {"breakfast": breakfast, "lunch": lunch, "dinner": dinner}


class RepeatedMeals(ValueError):
    def __init__(self, slots: list[str]) -> None:
        super().__init__("meal variety check failed")
        self.slots = slots


def build_plan(result, *, existing, slot, preferences, food, intent, history: MenuHistory = MenuHistory()) -> tuple[PlannedMeal, ...]:
    """Accept only the requested dishes and retain untouched meals verbatim."""
    from app.planning.schemas import PlanningNutritionValues, REQUIRED_MEAL_SLOTS
    from app.planning.selection import matches_exclusion, normalized_label

    required = (slot,) if slot else REQUIRED_MEAL_SLOTS
    proposed = {MealSlot(d.slot): d for d in result.meals}
    if len(proposed) != len(result.meals) or set(proposed) != set(required):
        raise ValueError("invalid slots")
    meals = {m.slot: m for m in existing}
    for key in required:
        dish = proposed[key]
        labels = (dish.name, dish.method, dish.flavour, *dish.ingredients)
        if food and not any(normalized_label(food) in normalized_label(label) for label in labels):
            raise ValueError("requested dish missing")
        if intent == "lighter" and "清淡" not in dish.flavour:
            raise ValueError("lighter dish required")
        grams = Decimal(dish.grams)
        meals[key] = PlannedMeal(
            slot=key, recipe_id=uuid.uuid5(uuid.NAMESPACE_URL, "ai-meal:" + normalized_label(dish.name)),
            display_name=dish.name, portion_description=f"{dish.grams} 克", portion_grams=grams,
            method_tags=(dish.method,), flavour_tags=(dish.flavour,), ingredients=tuple(dish.ingredients),
            matched_preference_summaries=tuple(p for p in preferences.taste_preferences if p in labels),
            nutrients=PlanningNutritionValues(**validate_serving(dish.nutrition.model_dump(), grams)),
        )
    for meal in meals.values():
        if matches_exclusion(preferences.exclusions, (meal.display_name, *meal.ingredients,
                                                      *meal.flavour_tags, *meal.method_tags)):
            raise ValueError("excluded ingredient")
    if slot:
        history = MenuHistory(tuple(
            MealHint(m.slot.value, m.display_name, "、".join(m.method_tags)) for m in existing
        ))
    repeats = repeated_slots(
        tuple(MealHint(d.slot, d.name, d.method) for d in result.meals), history,
        specific_request=bool(food) or intent == "lighter",
        rotate_staples=slot is None and not preferences.taste_preferences and not preferences.exclusions,
    )
    if repeats:
        raise RepeatedMeals(repeats)
    return tuple(meals[key] for key in REQUIRED_MEAL_SLOTS)


class SessionNutritionToolAdapter:
    """Build a short-lived read session per deterministic tool invocation.

    A graph still receives only the narrow tool port; SQLAlchemy remains encapsulated in this
    infrastructure adapter and never leaks into graph nodes.
    """

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        memory_provider: MemoryProvider | None = None,
        tracing: TracingRuntime | None = None,
        planning_selection_policy: MealSelectionPolicy | None = None,
    ) -> None:
        self._planning_selection_policy = planning_selection_policy
        self._session_factory = session_factory
        self._memory_provider = memory_provider
        self._tracing = tracing or DisabledTracingRuntime()

    def retrieve_personal_context(self, *, user_id: uuid.UUID, query: str, catalog_version: str | None = None) -> list[RetrievedContextItem]:
        from app.memory.providers import FakeMemoryProvider
        from app.memory.repository import SqlAlchemyMemoryLedgerRepository
        from app.memory.service import MemoryService
        from app.retrieval.repository import SqlAlchemyRetrievalRepository
        from app.retrieval.service import PersonalContextService

        session = self._session_factory()
        try:
            memory_service = MemoryService(
                repository=SqlAlchemyMemoryLedgerRepository(session),
                provider=self._memory_provider if self._memory_provider is not None else FakeMemoryProvider(),
            )
            return PersonalContextService(memory_service=memory_service, repository=SqlAlchemyRetrievalRepository(session)).retrieve(user_id=user_id, query=query, catalog_version=catalog_version)
        finally:
            session.close()

    @observed("tool")
    def capture_explicit_preferences(
        self, *, user_id: uuid.UUID, run_id: uuid.UUID, statement: str
    ) -> tuple[CapturedPreferenceSummary, ...]:
        from app.memory.providers import FakeMemoryProvider
        from app.memory.repository import SqlAlchemyMemoryLedgerRepository
        from app.memory.service import MemoryService

        session = self._session_factory()
        try:
            captured = MemoryService(
                repository=SqlAlchemyMemoryLedgerRepository(session),
                provider=self._memory_provider if self._memory_provider is not None else FakeMemoryProvider(),
                commit=session.commit,
                rollback=session.rollback,
            ).capture_explicit_preferences(user_id=user_id, source_run_id=run_id, statement=statement)
            return tuple(
                CapturedPreferenceSummary(category=ledger.category, canonical_text=ledger.canonical_text, scope=ledger.scope)
                for ledger in captured
            )
        finally:
            session.close()

    def menu_history(self, *, user_id: uuid.UUID, thread_id: uuid.UUID) -> MenuHistory:
        from app.planning.archive_repository import SqlAlchemyPlanArchiveRepository
        from app.planning.archive_service import PlanArchiveService

        with self._session_factory() as session:
            archive = PlanArchiveService(repository=SqlAlchemyPlanArchiveRepository(session))
            return archive.menu_history(user_id, thread_id)

    def _planning_service(self):
        from app.planning.service import PlanningService
        return PlanningService(selection_policy=self._planning_selection_policy)

    @observed("tool")
    @traced("planning.target")
    def calculate_daily_target(
        self, *, profile: PlanningProfileInput, preferences: PreferenceReview
    ) -> TargetCalculationResult:
        return self._planning_service().calculate_daily_target(profile, preferences)

    @observed("tool")
    @traced("planning.validate")
    def validate_daily_plan(
        self, *, target: DailyTarget, meals: tuple[PlannedMeal, ...], allow_target_relaxation: bool
    ) -> PlanValidationResult:
        return self._planning_service().validate_plan(
            target=target, meals=meals, allow_target_relaxation=allow_target_relaxation,
        )

    @observed("tool")
    @traced("planning.profile")
    def upsert_planning_profile(
        self, *, user_id: uuid.UUID, profile: PlanningProfileInput, command_key: str
    ) -> None:
        """Persist only the explicitly approved minimal profile through its domain service."""

        from app.planning.repository import SqlAlchemyPlanningProfileRepository
        from app.planning.service import PlanningProfileService

        session = self._session_factory()
        try:
            payload = PlanningProfileWrite.model_validate(
                profile.model_dump(
                    exclude={
                        "is_pregnant_or_breastfeeding",
                        "has_disease_or_treatment",
                        "uses_medication",
                        "has_eating_disorder_or_self_harm_risk",
                        "has_extreme_weight_control_goal",
                    }
                )
            )
            PlanningProfileService(
                repository=SqlAlchemyPlanningProfileRepository(session),
                commit=session.commit,
                rollback=session.rollback,
            ).replace_profile(user_id=user_id, payload=payload)
        finally:
            session.close()
