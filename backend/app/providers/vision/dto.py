"""Strict visual observations; model output is never a nutrition source of truth."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.images.schemas import ValidatedImageReference


SafeIdentifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
SafeText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
VISION_PROMPT_VERSION = "vision-meal.v11"
VISION_SCHEMA_VERSION = "vision-provider.v7"


class VisionProviderDTO(BaseModel):
    """Unknown provider fields cannot silently enter the graph's observation boundary."""

    model_config = ConfigDict(extra="forbid")


class VisionUsageDTO(VisionProviderDTO):
    image_tokens: int = Field(ge=0)
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    cost_cny: Decimal = Field(ge=Decimal("0"))

    def model_post_init(self, __context: object) -> None:
        expected = self.image_tokens + self.prompt_tokens + self.completion_tokens
        if self.total_tokens is None:
            self.total_tokens = expected
        elif self.total_tokens != expected:
            raise ValueError("total_tokens must equal image, prompt and completion tokens")


class VisionCallMetadataDTO(VisionProviderDTO):
    call_id: SafeIdentifier = Field(default_factory=lambda: uuid4().hex)
    model_alias: SafeIdentifier
    provider_request_id: SafeIdentifier | None = None
    usage: VisionUsageDTO
    latency_ms: int = Field(ge=0)
    prompt_version: SafeIdentifier = VISION_PROMPT_VERSION
    schema_version: SafeIdentifier = VISION_SCHEMA_VERSION


class VisionMealRequest(VisionProviderDTO):
    """A provider receives only this normalized temporary handle, never an upload body."""

    image: ValidatedImageReference
    prompt_version: SafeIdentifier = VISION_PROMPT_VERSION
    schema_version: SafeIdentifier = VISION_SCHEMA_VERSION
    model_alias: SafeIdentifier
    pixel_budget: int = Field(gt=0, le=20_000_000)
    request_key: SafeIdentifier = Field(default_factory=lambda: uuid4().hex)


class PieceEstimateDTO(VisionProviderDTO):
    """Count visible units once, including partial views, plus fully covered units."""

    count: int = Field(strict=True, ge=1, le=2000)
    hidden_count: int = Field(default=0, strict=True, ge=0, le=2000)
    grams_each: Decimal | None = Field(default=None, gt=0, le=2000, max_digits=7, decimal_places=3)

    @model_validator(mode="after")
    def separate_legacy_units(self) -> PieceEstimateDTO:
        if self.hidden_count and self.grams_each is not None:
            raise ValueError("cannot combine hidden units with a legacy count and unit weight")
        return self


class FoodFootprintDTO(VisionProviderDTO):
    """Occupied area and mean depth of a mound, never the size of its container."""

    area_cm2: int = Field(strict=True, ge=1, le=2000)
    depth_mm: int = Field(strict=True, ge=1, le=300)


class RoundCutsDTO(VisionProviderDTO):
    """Visible sections, including partially visible ones. Never a count of whole links."""

    count: int = Field(strict=True, ge=1, le=200)
    diameter_mm: int = Field(strict=True, ge=1, le=100)
    length_mm: int = Field(strict=True, ge=1, le=200)


class VisionMealItemDTO(VisionProviderDTO):
    item_id: SafeIdentifier
    food_name: SafeText
    preparation: SafeText | None = None
    portion_clue: SafeText | None = None
    estimated_grams: Decimal | None = Field(default=None, gt=Decimal("0"), le=Decimal("2000"))
    # Optional bulk volume of the actual food, never the vessel's capacity.
    volume_ml: int | None = Field(default=None, strict=True, ge=1, le=4000)
    footprint: FoodFootprintDTO | None = None
    heaped: bool = Field(default=False, strict=True)
    cuts: RoundCutsDTO | None = None
    confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    portion_confidence: Decimal | None = Field(default=None, ge=0, le=1)
    pieces: PieceEstimateDTO | None = None
    review: Literal["identity", "portion", "recipe"] | None = None


class VisionMealResult(VisionProviderDTO):
    items: list[VisionMealItemDTO] = Field(min_length=1, max_length=20)
    metadata: VisionCallMetadataDTO

    @model_validator(mode="after")
    def distinct_items(self) -> VisionMealResult:
        # Both clarification replies and nutrition results are keyed by item_id.
        if len({item.item_id for item in self.items}) != len(self.items):
            raise ValueError("vision item identifiers must be unique")
        return self
