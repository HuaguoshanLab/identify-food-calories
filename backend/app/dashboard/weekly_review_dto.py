"""Minimal, provider-safe value objects for the weekly review cache boundary."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.dashboard.schemas import DashboardNutritionTotals


class WeeklyReviewFacts(BaseModel):
    """Deterministic aggregates only; raw meal text and provider payloads never cross this DTO."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    week_start: date
    week_kind: Literal["current_to_date", "completed"]
    coverage_days: int = Field(ge=0, le=7)
    meal_count: int = Field(ge=0)
    totals: DashboardNutritionTotals
    approved_patterns: tuple[str, ...] = ()


class WeeklyReviewCacheKey(BaseModel):
    """All cache dimensions are explicit, so safety-version changes naturally miss."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    user_id: uuid.UUID
    week_start: date
    facts_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    graph_version: str = Field(min_length=1, max_length=80)
    prompt_version: str = Field(min_length=1, max_length=80)
    schema_version: str = Field(min_length=1, max_length=80)
    runtime_config_version: str = Field(min_length=1, max_length=80)


@dataclass(frozen=True)
class WeeklyReviewCacheEntry:
    """A snapshot that stays usable after releasing the transaction and its lock."""

    id: uuid.UUID
    status: str
    updated_at: datetime
    result_digest: str
    advice: str | None = None
    abstention_code: str | None = None
