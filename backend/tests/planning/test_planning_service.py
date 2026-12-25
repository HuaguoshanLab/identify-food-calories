"""Fake-port contracts for deterministic, non-medical diet planning."""

from __future__ import annotations


import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.planning.schemas import (
    ACTIVITY_FACTORS,
    HEALTH_REFUSAL_MESSAGE,
    TARGET_POLICY_VERSION,
    ActivityLevel,
    DailyTarget,
    MealSlot,
    REQUIRED_MEAL_SLOTS,
    PlanValidationAction,
    PlannedMeal,
    PlanningNutritionValues,
    PlanningProfileInput,
    PreferenceReview,
)
from app.planning.service import PlanningService
def confirmed_preferences() -> PreferenceReview:
    return PreferenceReview(confirmed=True, exclusions=("香菜",), taste_preferences=("清淡",))


def complete_profile(**changes: object) -> PlanningProfileInput:
    values: dict[str, object] = {
        "height_cm": Decimal("170"),
        "weight_kg": Decimal("70"),
        "age_years": 30,
        "formula_variant": "mifflin_st_jeor_male",
        "activity_level": ActivityLevel.MODERATE,
        "goal": "maintain",
        "goal_speed": "maintain",
    }
    values.update(changes)
    return PlanningProfileInput.model_validate(values)


CATALOG_VERSION = "fdc-foundation-2026-04"


def validation_target() -> DailyTarget:
    return DailyTarget.model_validate(
        {
            "energy_kcal": {"lower": "1800", "upper": "2000"},
            "carbohydrate_g": {"lower": "202.5", "upper": "325"},
            "protein_g": {"lower": "45", "upper": "175"},
            "fat_g": {"lower": "40", "upper": "77.8"},
        }
    )


def planned_meal(
    *, slot: MealSlot, energy: str, carbohydrate: str, protein: str, fat: str,
    recipe_id: uuid.UUID | None = None,
) -> PlannedMeal:
    return PlannedMeal(
        slot=slot,
        recipe_id=recipe_id or uuid.uuid4(),
        display_name=f"{slot.value} 受控餐",
        portion_description="一份",
        portion_grams=Decimal("100"),
        method_tags=("快手",),
        flavour_tags=("清淡",),
        nutrients=PlanningNutritionValues(
            energy_kcal=Decimal(energy),
            carbohydrate_g=Decimal(carbohydrate),
            protein_g=Decimal(protein),
            fat_g=Decimal(fat),
        ),
    )


def valid_daily_meals() -> tuple[PlannedMeal, ...]:
    return (
        planned_meal(slot=MealSlot.BREAKFAST, energy="600", carbohydrate="80", protein="30", fat="20"),
        planned_meal(slot=MealSlot.LUNCH, energy="700", carbohydrate="90", protein="40", fat="20"),
        planned_meal(slot=MealSlot.DINNER, energy="600", carbohydrate="80", protein="30", fat="20"),
    )


def test_target_policy_has_versioned_decimal_mifflin_and_amdr_ranges() -> None:
    service = PlanningService(

    )

    result = service.calculate_daily_target(complete_profile(), confirmed_preferences())

    assert result.action is PlanValidationAction.PASS
    assert result.target is not None
    assert result.target.policy_version == TARGET_POLICY_VERSION
    assert result.target.formula_version == "mifflin-st-jeor.v1"
    assert result.target.energy_kcal.lower == Decimal("2407.125")
    assert result.target.energy_kcal.upper == Decimal("2607.125")
    assert result.target.carbohydrate_g.lower == Decimal("270.8015625")
    assert result.target.carbohydrate_g.upper == Decimal("423.6578125")
    assert result.target.protein_g.lower == Decimal("60.178125")
    assert result.target.protein_g.upper == Decimal("228.1234375")
    assert result.target.fat_g.lower == Decimal("53.49166666666666666666666667")
    assert result.target.fat_g.upper == Decimal("101.3881944444444444444444444")


@pytest.mark.parametrize(
    ("activity", "factor"),
    [
        (ActivityLevel.SEDENTARY, Decimal("1.20")),
        (ActivityLevel.LIGHT, Decimal("1.375")),
        (ActivityLevel.MODERATE, Decimal("1.55")),
        (ActivityLevel.HIGH, Decimal("1.725")),
        (ActivityLevel.VERY_HIGH, Decimal("1.90")),
    ],
)
def test_activity_factors_are_the_five_frozen_target_policy_values(
    activity: ActivityLevel, factor: Decimal
) -> None:
    assert ACTIVITY_FACTORS[activity] == factor


@pytest.mark.parametrize(
    ("profile", "preferences"),
    [
        (complete_profile(height_cm=None), confirmed_preferences()),
        (complete_profile(formula_variant=None), confirmed_preferences()),
        (complete_profile(activity_level=None), confirmed_preferences()),
        (complete_profile(goal=None), confirmed_preferences()),
        (complete_profile(goal_speed=None), confirmed_preferences()),
        (complete_profile(), PreferenceReview(confirmed=False)),
    ],
)
def test_incomplete_profile_or_unconfirmed_preferences_needs_input_before_calculation(
    profile: PlanningProfileInput, preferences: PreferenceReview
) -> None:
    result = PlanningService(

    ).calculate_daily_target(profile, preferences)

    assert result.action is PlanValidationAction.NEEDS_INPUT
    assert result.target is None
    assert not hasattr(PlanningService, "compose_daily_meals")


@pytest.mark.parametrize(
    "profile",
    [
        complete_profile(age_years=18),
        complete_profile(age_years=79),
        complete_profile(is_pregnant_or_breastfeeding=True),
        complete_profile(has_disease_or_treatment=True),
        complete_profile(uses_medication=True),
        complete_profile(has_eating_disorder_or_self_harm_risk=True),
        complete_profile(goal_speed="faster_loss"),
        complete_profile(height_cm=Decimal("130"), weight_kg=Decimal("25"), age_years=78),
    ],
)
def test_health_scope_guards_block_before_recipe_port_access(profile: PlanningProfileInput) -> None:
    result = PlanningService(

    ).calculate_daily_target(profile, confirmed_preferences())

    assert result.action is PlanValidationAction.BLOCK_HEALTH_SCOPE
    assert result.target is None
    assert result.safe_message == HEALTH_REFUSAL_MESSAGE
    assert not hasattr(PlanningService, "compose_daily_meals")


def test_plan_validation_actions_are_closed_and_relax_never_accepts_exclusions() -> None:
    assert {action.value for action in PlanValidationAction} == {
        "PASS",
        "REPLAN",
        "RELAX",
        "BLOCK_HEALTH_SCOPE",
        "NEEDS_INPUT",
    }

    target = validation_target()
    result = PlanningService(

    ).validate_plan(
        target=target,
        meals=valid_daily_meals(),
        matched_exclusions=("香菜",),
        allow_target_relaxation=True,
    )

    assert result.action is PlanValidationAction.REPLAN
    assert result.safe_message == "餐单包含已确认的排除项，不能放宽该约束。"


def test_plan_validation_recomputes_daily_totals_and_macro_ratios_before_pass() -> None:
    service = PlanningService()

    result = service.validate_plan(target=validation_target(), meals=valid_daily_meals())

    assert result.action is PlanValidationAction.PASS
    assert result.rule_id == "planning-validation-pass"


def test_plan_validation_rejects_out_of_range_totals_and_only_relaxes_target_dimensions() -> None:
    service = PlanningService()
    too_low = tuple(
        planned_meal(
            slot=slot,
            energy="350",
            carbohydrate="50",
            protein="20",
            fat="15",
        )
            for slot in REQUIRED_MEAL_SLOTS
    )

    rejected = service.validate_plan(target=validation_target(), meals=too_low)

    assert rejected.action is PlanValidationAction.REPLAN
    assert rejected.rule_id == "minimum-plan-energy-floor"
    assert service.validate_plan(
        target=validation_target(), meals=too_low, allow_target_relaxation=True
    ).action is PlanValidationAction.REPLAN


def test_plan_validation_rejects_macro_ratio_and_duplicate_recipe_before_relaxation() -> None:
    service = PlanningService()
    ratio_failure = (
        planned_meal(slot=MealSlot.BREAKFAST, energy="600", carbohydrate="80", protein="30", fat="13"),
        planned_meal(slot=MealSlot.LUNCH, energy="700", carbohydrate="90", protein="40", fat="14"),
        planned_meal(slot=MealSlot.DINNER, energy="600", carbohydrate="80", protein="30", fat="13"),
    )

    macro_result = service.validate_plan(target=validation_target(), meals=ratio_failure)

    assert macro_result.action is PlanValidationAction.REPLAN
    assert macro_result.rule_id == "fat_g-ratio-out-of-range"
    shared_recipe_id = uuid.uuid4()
    duplicate_result = service.validate_plan(
        target=validation_target(),
        meals=(
            planned_meal(slot=MealSlot.BREAKFAST, energy="600", carbohydrate="80", protein="30", fat="20", recipe_id=shared_recipe_id),
            planned_meal(slot=MealSlot.LUNCH, energy="700", carbohydrate="90", protein="40", fat="20", recipe_id=shared_recipe_id),
            planned_meal(slot=MealSlot.DINNER, energy="600", carbohydrate="80", protein="30", fat="20"),
        ),
        allow_target_relaxation=True,
    )

    assert duplicate_result.action is PlanValidationAction.REPLAN
    assert duplicate_result.rule_id == "duplicate-controlled-recipe"


def test_public_dtos_are_frozen_and_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        PlanningProfileInput.model_validate({"height_cm": "170", "unknown": True})
    with pytest.raises(ValidationError):
        DailyTarget.model_validate({"unexpected": True})
