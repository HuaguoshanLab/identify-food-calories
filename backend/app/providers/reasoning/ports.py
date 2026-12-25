"""Narrow async port used by graph nodes without importing a vendor SDK."""

from __future__ import annotations

from typing import Protocol

from app.providers.reasoning.dto import (
    ProviderCallMetadataDTO, FoodEstimatesDTO, MealSuggestionsDTO,
    ApplyCorrectionRequest,
    ApplyCorrectionResult,
    ParseMealRequest,
    ParseMealResult,
    WeeklyReviewRequest,
    WeeklyReviewResult,
)


class ReasoningModelProvider(Protocol):
    async def estimate_foods(self, items: dict[str, dict[str, str]]) -> tuple[FoodEstimatesDTO, ProviderCallMetadataDTO]: ...

    async def suggest_meals(self, constraints: dict[str, object]) -> tuple[MealSuggestionsDTO, ProviderCallMetadataDTO]: ...

    async def parse_meal(self, request: ParseMealRequest) -> ParseMealResult: ...

    async def apply_correction(
        self, request: ApplyCorrectionRequest
    ) -> ApplyCorrectionResult: ...

    async def generate_weekly_review(self, request: WeeklyReviewRequest) -> WeeklyReviewResult: ...
