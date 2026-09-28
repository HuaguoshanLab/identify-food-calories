from decimal import Decimal

from app.nutrition.schemas import NutritionCalculationInput
from app.nutrition.service import NutritionService
from app.nutrition.snapshot import NutritionScanSnapshot
from app.planning.schemas import PreferenceReview, REQUIRED_MEAL_SLOTS, PlanValidationAction
from app.planning.service import PlanningService
from tests.planning.test_planning_service import FakePlanningRepository, qualified_food, managed_candidate


class Catalog:
    def __init__(self, foods):
        self.foods = {(food.id, food.catalog_version): food for food in foods}
        self.calls = []

    def get_qualified_foods(self, identities):
        self.calls.append(identities)
        return {identity: self.foods[identity] for identity in identities if identity in self.foods}


def test_portion_variants_reuse_lookup_but_recalculate_and_recheck_eligibility():
    food = qualified_food(name="早餐", energy="600")
    catalog = Catalog([food])
    snapshot = NutritionScanSnapshot(catalog)
    service = NutritionService(repository=snapshot)
    snapshot.prefetch(((food.id, food.catalog_version),))
    small, large = [service.calculate_nutrition(NutritionCalculationInput(
        food_id=food.id, catalog_version=food.catalog_version, grams=grams
    )) for grams in (Decimal(100), Decimal(150))]
    assert len(catalog.calls) == 1
    assert large.nutrients.energy_kcal == small.nutrients.energy_kcal * Decimal("1.5")
    catalog.foods.clear()
    assert snapshot.is_current() is False
    snapshot.clear()
    assert snapshot.get_qualified_food(food_id=food.id, catalog_version=food.catalog_version) is None


def test_planning_rejects_catalog_change_and_does_not_reuse_snapshot_next_scan():
    foods = [qualified_food(name=slot.value, energy="600") for slot in REQUIRED_MEAL_SLOTS]
    catalog = Catalog(foods)
    snapshot = NutritionScanSnapshot(catalog)
    service = PlanningService(
        repository=FakePlanningRepository(candidates=[managed_candidate(slot=slot, food=food)
            for slot, food in zip(REQUIRED_MEAL_SLOTS, foods, strict=True)]),
        nutrition_port=NutritionService(repository=snapshot), nutrition_snapshot=snapshot,
    )
    original = snapshot.is_current

    def changed():
        catalog.foods.clear()
        return original()

    snapshot.is_current = changed
    result = service.compose_daily_meals(catalog_version=None, preferences=PreferenceReview(confirmed=True))
    assert result.action is PlanValidationAction.NEEDS_INPUT
    assert not result.meals
    assert "目录已变更" in result.safe_message
    snapshot.is_current = original
    result = service.compose_daily_meals(catalog_version=None, preferences=PreferenceReview(confirmed=True))
    assert not result.meals
