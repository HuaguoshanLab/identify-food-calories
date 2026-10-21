"""Tool adapter boundary between graph orchestration and deterministic nutrition services."""

from __future__ import annotations

from app.core.tracing import traced

import uuid
import logging
from app.core.logging import observed
import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal
from typing import Protocol

from sqlalchemy.orm import Session

from app.planning.selection import MealSelectionPolicy, PlanningSearchBudget
from app.nutrition.schemas import (
    FoodSearchInput,
    FoodSearchResult,
    NutritionCalculationInput,
    NutritionCalculationResult,
    NutritionValidationInput,
    NutritionValidationResult,
)
from app.nutrition.service import NutritionService
from app.core.tracing import DisabledTracingRuntime, TracingRuntime
from app.providers.embedding.ports import EmbeddingProvider
from app.retrieval.ports import RetrievedContextItem
from app.memory.ports import MemoryProvider
from app.planning.schemas import (
    CONTROLLED_RECIPE_VERSION,
    DailyTarget,
    MealCompositionResult,
    ManagedRecipeCandidate,
    PlanValidationAction,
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

    async def search_food_catalog(self, request: FoodSearchInput) -> FoodSearchResult: ...

    def calculate_nutrition(
        self, request: NutritionCalculationInput
    ) -> NutritionCalculationResult: ...

    def validate_nutrition_result(
        self, request: NutritionValidationInput
    ) -> NutritionValidationResult: ...

    def retrieve_personal_context(
        self, *, user_id: uuid.UUID, query: str, catalog_version: str | None = None
    ) -> list[RetrievedContextItem]: ...

    def capture_explicit_preferences(
        self, *, user_id: uuid.UUID, run_id: uuid.UUID, statement: str
    ) -> tuple[CapturedPreferenceSummary, ...]: ...


class PlanningToolAdapter(Protocol):
    """The planning graph's complete authority; it never receives a Session or repository."""

    async def search_food_catalog(self, request: FoodSearchInput) -> FoodSearchResult: ...

    def keep_replaceable_food_identities(
        self,
        *,
        identities: tuple[tuple[uuid.UUID, str], ...],
        affected_slot: MealSlot,
        current_recipe_id: uuid.UUID,
        preferences: PreferenceReview,
    ) -> tuple[tuple[uuid.UUID, str], ...]: ...

    def list_replacement_recipes(
        self, *, food_id: uuid.UUID, catalog_version: str, affected_slot: MealSlot,
        current_recipe_id: uuid.UUID, preferences: PreferenceReview,
    ) -> tuple[ManagedRecipeCandidate, ...]: ...

    def calculate_daily_target(
        self, *, profile: PlanningProfileInput, preferences: PreferenceReview
    ) -> TargetCalculationResult: ...

    def compose_daily_plan(
        self, *, user_id: uuid.UUID, target: DailyTarget, preferences: PreferenceReview, replan_count: int
    ) -> MealCompositionResult: ...

    def validate_daily_plan(
        self, *, target: DailyTarget, meals: tuple[PlannedMeal, ...], allow_target_relaxation: bool
    ) -> PlanValidationResult: ...

    def upsert_planning_profile(
        self, *, user_id: uuid.UUID, profile: PlanningProfileInput, command_key: str
    ) -> None: ...

    def capture_explicit_preferences(
        self, *, user_id: uuid.UUID, run_id: uuid.UUID, statement: str
    ) -> tuple[CapturedPreferenceSummary, ...]: ...

    def replace_planning_slot(
        self,
        *,
        user_id: uuid.UUID,
        target: DailyTarget,
        preferences: PreferenceReview,
        existing_meals: tuple[PlannedMeal, ...],
        affected_slot: MealSlot,
        feedback_intent: str,
        selected_food_id: uuid.UUID | None = None,
        selected_catalog_version: str | None = None,
        selected_recipe_id: uuid.UUID | None = None,
        selected_recipe_revision: int | None = None,
        replan_count: int,
    ) -> MealCompositionResult: ...


class NutritionServiceToolAdapter:
    """Adapter keeps graph imports stable if the nutrition implementation evolves."""

    def __init__(
        self,
        *,
        service: NutritionService,
        context_service: object | None = None,
        explicit_preference_capture_service: object | None = None,
    ) -> None:
        self._service = service
        self._context_service = context_service
        self._explicit_preference_capture_service = explicit_preference_capture_service

    @observed("tool")
    async def search_food_catalog(self, request: FoodSearchInput) -> FoodSearchResult:
        return await self._service.search_food_catalog(request)

    @observed("tool")
    def calculate_nutrition(
        self, request: NutritionCalculationInput
    ) -> NutritionCalculationResult:
        return self._service.calculate_nutrition(request)

    @observed("tool")
    def validate_nutrition_result(
        self, request: NutritionValidationInput
    ) -> NutritionValidationResult:
        return self._service.validate_nutrition_result(request)

    @observed("tool")
    def retrieve_personal_context(self, *, user_id: uuid.UUID, query: str, catalog_version: str | None = None) -> list[RetrievedContextItem]:
        if self._context_service is None:
            return []
        return self._context_service.retrieve(user_id=user_id, query=query, catalog_version=catalog_version)  # type: ignore[union-attr,attr-defined,arg-type]

    @observed("tool")
    def capture_explicit_preferences(
        self, *, user_id: uuid.UUID, run_id: uuid.UUID, statement: str
    ) -> tuple[CapturedPreferenceSummary, ...]:
        if self._explicit_preference_capture_service is None:
            return ()
        captured = self._explicit_preference_capture_service.capture_explicit_preferences(  # type: ignore[union-attr,attr-defined]
            user_id=user_id, source_run_id=run_id, statement=statement
        )
        return tuple(
            CapturedPreferenceSummary(category=ledger.category, canonical_text=ledger.canonical_text, scope=ledger.scope)
            for ledger in captured
        )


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
        embedding_provider: EmbeddingProvider | None = None,
        tracing: TracingRuntime | None = None,
        planning_search_budget: PlanningSearchBudget | None = None,
        planning_selection_policy: MealSelectionPolicy | None = None,
    ) -> None:
        self._planning_search_budget = planning_search_budget
        self._planning_selection_policy = planning_selection_policy
        self._session_factory = session_factory
        self._memory_provider = memory_provider
        self._embedding_provider = embedding_provider
        self._tracing = tracing or DisabledTracingRuntime()

    def _service(self) -> tuple[Session, NutritionService]:
        from app.nutrition.repository import SqlAlchemyNutritionRepository
        from app.nutrition.search_repository import SqlAlchemyHybridFoodSearchRepository

        session = self._session_factory()
        repository = SqlAlchemyNutritionRepository(session)
        return session, NutritionService(
            repository=repository,
            search_repository=SqlAlchemyHybridFoodSearchRepository(session),
            embedding_provider=self._embedding_provider,
            tracing=self._tracing,
        )

    @observed("tool")
    async def search_food_catalog(self, request: FoodSearchInput) -> FoodSearchResult:
        return await asyncio.to_thread(self._search_food_catalog_in_thread, request)

    def _search_food_catalog_in_thread(self, request: FoodSearchInput) -> FoodSearchResult:
        """Keep one synchronous Session confined to the worker thread that consumes it.

        The service owns an async embedding call, so the worker owns a short-lived event loop
        rather than leaking its Session back to the graph event loop.
        """

        session, service = self._service()
        try:
            with asyncio.Runner() as runner:
                return runner.run(service.search_food_catalog(request))
        finally:
            session.close()

    @observed("tool")
    def calculate_nutrition(
        self, request: NutritionCalculationInput
    ) -> NutritionCalculationResult:
        session, service = self._service()
        try:
            return service.calculate_nutrition(request)
        finally:
            session.close()

    @observed("tool")
    def validate_nutrition_result(
        self, request: NutritionValidationInput
    ) -> NutritionValidationResult:
        session, service = self._service()
        try:
            return service.validate_nutrition_result(request)
        finally:
            session.close()

    @observed("tool")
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

    def _planning_service(self):
        """Create deterministic planning services behind the same narrow runtime adapter."""

        from app.nutrition.repository import SqlAlchemyNutritionRepository
        from app.nutrition.service import NutritionService
        from app.planning.repository import SqlAlchemyPlanningProfileRepository
        from app.planning.service import PlanningService
        from app.nutrition.snapshot import NutritionScanSnapshot

        session = self._session_factory()
        repository = SqlAlchemyPlanningProfileRepository(session)
        nutrition_snapshot = NutritionScanSnapshot(SqlAlchemyNutritionRepository(session))
        return session, PlanningService(
            repository=repository,
            search_budget=self._planning_search_budget,
            selection_policy=self._planning_selection_policy,
            nutrition_snapshot=nutrition_snapshot,
            nutrition_port=NutritionService(
                repository=nutrition_snapshot,
                tracing=self._tracing,
            ),
        )

    @observed("tool")
    @traced("planning.target")
    def calculate_daily_target(
        self, *, profile: PlanningProfileInput, preferences: PreferenceReview
    ) -> TargetCalculationResult:
        session, service = self._planning_service()
        try:
            return service.calculate_daily_target(profile, preferences)
        finally:
            session.close()

    @observed("tool")
    @traced("planning.compose")
    def compose_daily_plan(
        self, *, user_id: uuid.UUID, target: DailyTarget, preferences: PreferenceReview, replan_count: int
    ) -> MealCompositionResult:
        # Managed candidates carry their catalog version.  Do not pin the planner to a seed
        # catalog, or newly imported admin candidates can never enter a meal plan.
        session, service = self._planning_service()
        try:
            return service.compose_daily_meals(
                user_id=user_id,
                target=target,
                catalog_version=None,
                preferences=preferences,
                recipe_version=CONTROLLED_RECIPE_VERSION,
            )
        finally:
            session.close()

    @observed("tool")
    @traced("planning.identities")
    def keep_replaceable_food_identities(
        self,
        *,
        identities: tuple[tuple[uuid.UUID, str], ...],
        affected_slot: MealSlot,
        current_recipe_id: uuid.UUID,
        preferences: PreferenceReview,
    ) -> tuple[tuple[uuid.UUID, str], ...]:
        session, service = self._planning_service()
        try:
            return service.keep_replaceable_food_identities(
                identities=identities,
                affected_slot=affected_slot,
                exclude_recipe_ids=(current_recipe_id,),
                preferences=preferences,
            )
        finally:
            session.close()

    @observed("tool")
    @traced("planning.recipes")
    def list_replacement_recipes(
        self, *, food_id: uuid.UUID, catalog_version: str, affected_slot: MealSlot,
        current_recipe_id: uuid.UUID, preferences: PreferenceReview,
    ) -> tuple[ManagedRecipeCandidate, ...]:
        session, service = self._planning_service()
        try:
            return service.list_replacement_recipes(
                food_id=food_id, catalog_version=catalog_version, affected_slot=affected_slot,
                exclude_recipe_ids=(current_recipe_id,), preferences=preferences,
            )
        finally:
            session.close()

    @observed("tool")
    @traced("planning.replace")
    def replace_planning_slot(
        self,
        *,
        user_id: uuid.UUID,
        target: DailyTarget,
        preferences: PreferenceReview,
        existing_meals: tuple[PlannedMeal, ...],
        affected_slot: MealSlot,
        feedback_intent: str,
        selected_food_id: uuid.UUID | None = None,
        selected_catalog_version: str | None = None,
        selected_recipe_id: uuid.UUID | None = None,
        selected_recipe_revision: int | None = None,
        replan_count: int,
    ) -> MealCompositionResult:
        # PlanningService owns candidate eligibility; this adapter only preserves untouched slots.
        session, service = self._planning_service()
        try:
            current = next((meal for meal in existing_meals if meal.slot is affected_slot), None)
            if current is None:
                return MealCompositionResult(action=PlanValidationAction.NEEDS_INPUT, safe_message="请选择早餐、午餐或晚餐。")
            replacement_plan = service.compose_daily_meals(
                user_id=user_id,
                target=target,
                fixed_meals=tuple(meal for meal in existing_meals if meal.slot is not affected_slot),
                feedback_intent=feedback_intent,
                catalog_version=None,
                preferences=preferences,
                recipe_version=CONTROLLED_RECIPE_VERSION,
                exclude_recipe_ids=(current.recipe_id,),
                required_food_id=selected_food_id,
                required_catalog_version=selected_catalog_version,
                required_slot=affected_slot,
                required_recipe_id=selected_recipe_id,
                required_recipe_revision=selected_recipe_revision,
            )
            if replacement_plan.action is not PlanValidationAction.PASS:
                return replacement_plan
            replacement = next(meal for meal in replacement_plan.meals if meal.slot is affected_slot)
            return MealCompositionResult(
                action=PlanValidationAction.PASS,
                meals=tuple(replacement if meal.slot is affected_slot else meal for meal in existing_meals),
                safe_message="已替换指定餐次并保留其余餐次。",
            )
        finally:
            session.close()

    @observed("tool")
    @traced("planning.validate")
    def validate_daily_plan(
        self, *, target: DailyTarget, meals: tuple[PlannedMeal, ...], allow_target_relaxation: bool
    ) -> PlanValidationResult:
        session, service = self._planning_service()
        try:
            result = service.validate_plan(
                target=target,
                meals=meals,
                allow_target_relaxation=allow_target_relaxation,
            )
            logging.getLogger("app.planning.diagnostics").info(
                "planning_validation action=%s rule=%s relaxation=%s",
                result.action.value, result.rule_id, allow_target_relaxation,
                extra={"event": "planning_validation", "reason": result.rule_id, "status": result.action.value, "metrics": {"relaxation": allow_target_relaxation}},
            )
            return result
        finally:
            session.close()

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
