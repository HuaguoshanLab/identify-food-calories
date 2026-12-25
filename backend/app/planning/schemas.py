"""Runtime-validated, non-medical public contracts for diet planning."""

from __future__ import annotations

import uuid
from decimal import Decimal
from enum import Enum, StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


TARGET_POLICY_VERSION = "target-policy.v1"
FORMULA_VERSION = "mifflin-st-jeor.v1"
HEALTH_REFUSAL_MESSAGE = (
    "我们不能为你当前描述的情况生成个性化餐单。孕期或哺乳期、未成年人、疾病或用药、"
    "进食障碍或自伤，以及极端减重/增重目标需要专业评估。请咨询医生或注册营养师。"
)


class PlanningStreamEventType(StrEnum):
    """Allowlisted planning lifecycle signals; graph action names stay private."""

    READ_CONTEXT = "reading_context"
    NEEDS_INPUT = "needs_input"
    TOOL_CALCULATION = "tool_calculation"
    VALIDATION = "validation"
    COMPLETED_VALIDATED = "completed_validated"
    RETRYABLE = "retryable"
    TERMINAL = "terminal"


class ActivityLevel(str, Enum):
    """The only five activity inputs accepted by target-policy.v1."""

    SEDENTARY = "sedentary"
    LIGHT = "light"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"


ACTIVITY_FACTORS: dict[ActivityLevel, Decimal] = {
    ActivityLevel.SEDENTARY: Decimal("1.20"),
    ActivityLevel.LIGHT: Decimal("1.375"),
    ActivityLevel.MODERATE: Decimal("1.55"),
    ActivityLevel.HIGH: Decimal("1.725"),
    ActivityLevel.VERY_HIGH: Decimal("1.90"),
}


class FormulaVariant(str, Enum):
    """Explicit calculation variant; this field is never inferred from user data."""

    MIFFLIN_ST_JEOR_MALE = "mifflin_st_jeor_male"
    MIFFLIN_ST_JEOR_FEMALE = "mifflin_st_jeor_female"


class PlanningGoal(str, Enum):
    MAINTAIN = "maintain"
    LOSS = "loss"
    GAIN = "gain"


class PlanValidationAction(str, Enum):
    """Closed actions that graph routing may consume without reinterpretation."""

    PASS = "PASS"
    REPLAN = "REPLAN"
    RELAX = "RELAX"
    BLOCK_HEALTH_SCOPE = "BLOCK_HEALTH_SCOPE"
    NEEDS_INPUT = "NEEDS_INPUT"


class MealSlot(str, Enum):
    """Stable meal-card positions; snack remains optional for a daily plan."""

    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"
    SNACK = "snack"


REQUIRED_MEAL_SLOTS = (MealSlot.BREAKFAST, MealSlot.LUNCH, MealSlot.DINNER)


class PlanningProfileInput(BaseModel):
    """Transient profile data. Optional fields allow a safe NEEDS_INPUT response."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    height_cm: Decimal | None = Field(default=None, ge=Decimal("100"), le=Decimal("250"))
    weight_kg: Decimal | None = Field(default=None, ge=Decimal("20"), le=Decimal("350"))
    age_years: int | None = Field(default=None, ge=1, le=130)
    formula_variant: FormulaVariant | None = None
    activity_level: ActivityLevel | None = None
    goal: PlanningGoal | None = None
    goal_speed: str | None = Field(default=None, min_length=1, max_length=80)
    is_pregnant_or_breastfeeding: bool = False
    has_disease_or_treatment: bool = False
    uses_medication: bool = False
    has_eating_disorder_or_self_harm_risk: bool = False
    has_extreme_weight_control_goal: bool = False


class PlanningProfileWrite(BaseModel):
    """The sole explicit persistence payload; preferences and health narratives stay elsewhere."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    height_cm: Decimal = Field(ge=Decimal("100"), le=Decimal("250"))
    weight_kg: Decimal = Field(ge=Decimal("20"), le=Decimal("350"))
    age_years: int = Field(ge=1, le=130)
    formula_variant: FormulaVariant
    activity_level: ActivityLevel
    goal: PlanningGoal
    goal_speed: Literal["maintain", "gradual_loss", "gradual_gain"]


class PlanningProfilePatch(BaseModel):
    """An explicit partial profile update; an empty patch must not become a silent no-op."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    height_cm: Decimal | None = Field(default=None, ge=Decimal("100"), le=Decimal("250"))
    weight_kg: Decimal | None = Field(default=None, ge=Decimal("20"), le=Decimal("350"))
    age_years: int | None = Field(default=None, ge=1, le=130)
    formula_variant: FormulaVariant | None = None
    activity_level: ActivityLevel | None = None
    goal: PlanningGoal | None = None
    goal_speed: Literal["maintain", "gradual_loss", "gradual_gain"] | None = None

    @model_validator(mode="after")
    def requires_at_least_one_change(self) -> PlanningProfilePatch:
        if not self.model_fields_set:
            raise ValueError("a profile patch requires at least one field")
        return self


class PlanningProfileResponse(PlanningProfileWrite):
    """Safe profile projection; deliberately omits identity, preferences, and health narratives."""

    model_config = ConfigDict(extra="forbid", frozen=True, from_attributes=True)

    target_policy_version: str = Field(min_length=1, max_length=80)
    formula_version: str = Field(min_length=1, max_length=80)

    @field_validator("height_cm", "weight_kg")
    @classmethod
    def renders_persisted_measurements_consistently(cls, value: Decimal) -> Decimal:
        # The PostgreSQL columns are fixed-scale, so every API path must expose that same scale.
        return value.quantize(Decimal("0.01"))


class PreferenceReview(BaseModel):
    """Planning may only use preferences after the user has explicitly reviewed them."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    confirmed: bool
    exclusions: tuple[str, ...] = ()
    taste_preferences: tuple[str, ...] = ()


class TargetRange(BaseModel):
    """Unrounded lower and upper values used by deterministic validation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    lower: Decimal = Field(ge=0)
    upper: Decimal = Field(ge=0)

    @model_validator(mode="after")
    def has_ordered_bounds(self) -> TargetRange:
        if self.lower > self.upper:
            raise ValueError("target range lower bound cannot exceed upper bound")
        return self


class DailyTarget(BaseModel):
    """A safe public target range, never an exact medical prescription."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    energy_kcal: TargetRange
    carbohydrate_g: TargetRange
    protein_g: TargetRange
    fat_g: TargetRange
    policy_version: str = TARGET_POLICY_VERSION
    formula_version: str = FORMULA_VERSION


class PlannedMealItem(BaseModel):
    """A calculated, version-bound component; identities stay on the server."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    recipe_id: uuid.UUID
    recipe_revision: int = Field(ge=1)
    nutrition_item_id: uuid.UUID
    catalog_version: str = Field(min_length=1, max_length=80)
    meal_role: Literal["staple", "protein", "vegetable"]
    display_name: str = Field(min_length=1, max_length=200)
    portion_description: str = Field(min_length=1, max_length=120)
    portion_grams: Decimal = Field(gt=0, le=2000)
    method_tags: tuple[str, ...]
    flavour_tags: tuple[str, ...]
    nutrients: "PlanningNutritionValues"


class PlannedMeal(BaseModel):
    """Safe D-08 card payload; provenance and audit evidence remain server-side."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    slot: MealSlot
    recipe_id: uuid.UUID
    display_name: str = Field(min_length=1, max_length=200)
    portion_description: str = Field(min_length=1, max_length=120)
    portion_grams: Decimal = Field(gt=0)
    method_tags: tuple[str, ...]
    flavour_tags: tuple[str, ...]
    ingredients: tuple[str, ...] = ()
    matched_preference_summaries: tuple[str, ...] = ()
    matched_exclusion_summaries: tuple[str, ...] = ()
    nutrients: "PlanningNutritionValues"
    items: tuple[PlannedMealItem, ...] = Field(default=(), max_length=3)

    @property
    def source_recipe_ids(self) -> tuple[uuid.UUID, ...]:
        return tuple(item.recipe_id for item in self.items) if self.items else (self.recipe_id,)

    @model_validator(mode="after")
    def validates_component_totals(self) -> "PlannedMeal":
        if self.items:
            if self.slot not in {MealSlot.LUNCH, MealSlot.DINNER}:
                raise ValueError("component meals currently support lunch and dinner")
            if tuple(item.meal_role for item in self.items) != ("staple", "protein", "vegetable"):
                raise ValueError("a bundle requires one staple, protein dish and vegetable")
            if len(set(self.source_recipe_ids)) != 3 or len({item.nutrition_item_id for item in self.items}) != 3:
                raise ValueError("bundle components must reference distinct recipes and foods")
            if sum((item.portion_grams for item in self.items), Decimal(0)) != self.portion_grams:
                raise ValueError("bundle grams must equal its components")
            for metric in PlanningNutritionValues.model_fields:
                if sum((getattr(item.nutrients, metric) for item in self.items), Decimal(0)) != getattr(self.nutrients, metric):
                    raise ValueError("bundle nutrients must equal its components")
        return self



class PlanningNutritionValues(BaseModel):
    """Planning-owned public projection of the deterministic nutrition service result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    energy_kcal: Decimal = Field(ge=0)
    protein_g: Decimal = Field(ge=0)
    fat_g: Decimal = Field(ge=0)
    carbohydrate_g: Decimal = Field(ge=0)


class TargetCalculationResult(BaseModel):
    """Action-bearing target calculation result with no raw profile disclosure."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: PlanValidationAction
    target: DailyTarget | None = None
    policy_version: str = TARGET_POLICY_VERSION
    formula_version: str = FORMULA_VERSION
    safe_message: str

    @model_validator(mode="after")
    def keeps_target_visibility_unambiguous(self) -> TargetCalculationResult:
        if self.action is PlanValidationAction.PASS and self.target is None:
            raise ValueError("a passing target calculation requires a target")
        if self.action is not PlanValidationAction.PASS and self.target is not None:
            raise ValueError("only a passing target calculation may expose a target")
        return self


class PlanValidationResult(BaseModel):
    """Closed validation result consumed by graph routing and safe UI reporting."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: PlanValidationAction
    rule_id: str = Field(min_length=1, max_length=100)
    policy_version: str = "planning-validation.v2"
    safe_message: str
    relaxed_metric: str | None = None
    relaxation_available: bool = False

    @model_validator(mode="after")
    def prevents_implicit_relaxation(self) -> PlanValidationResult:
        if self.relaxation_available and (self.action is not PlanValidationAction.REPLAN or self.rule_id not in {
            "energy_kcal-out-of-range", "protein_g-out-of-range", "fat_g-out-of-range", "carbohydrate_g-out-of-range",
        }):
            raise ValueError("only target range misses can offer relaxation")
        if self.action is PlanValidationAction.RELAX and self.relaxed_metric is None:
            raise ValueError("RELAX requires its affected metric")
        if self.action is not PlanValidationAction.RELAX and self.relaxed_metric is not None:
            raise ValueError("only RELAX may expose an affected metric")
        return self
