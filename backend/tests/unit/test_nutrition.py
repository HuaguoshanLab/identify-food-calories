"""Full-serving estimates are validated without lookup or multiplying by grams."""

import asyncio
import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.nutrition.estimates import (
    assess_visual_portion, high_impact_portion, reconcile_count, resize, resize_estimate, validate_serving, visual_weight,
)
from app.providers.reasoning.dto import ParsedMealDTO, ServingDTO, MealSuggestionsDTO
from app.providers.reasoning.fake import FakeReasoningModelProvider
from app.agent.graph import MealAnalysisGraph, GRAPH_VERSION
from app.agent.state import MealAgentState
from app.agent.tools import build_plan
from app.planning.schemas import PreferenceReview

TOTAL = {"energy_kcal": "357.8", "protein_g": "24", "fat_g": "10", "carbohydrate_g": "43"}


def test_visual_weight_reconciles_whole_and_piece_estimates_without_a_food_lookup():
    assert visual_weight(Decimal("80"), None) == (80, False)
    assert visual_weight(None, (9, Decimal("12.52"))) == (Decimal("112.7"), False)
    assert visual_weight(Decimal("180"), (4, Decimal("30"))) == (120, False)
    assert visual_weight(Decimal("181"), (4, Decimal("30"))) == (120, True)
    assert visual_weight(Decimal("120"), (4, Decimal("65"))) == (260, True)
    assert visual_weight(Decimal("120"), (1, Decimal("65"))) == (120, True)
    assert visual_weight(Decimal("120"), (4, Decimal("510"))) == (None, True)


def test_large_or_dense_portions_do_not_rely_on_food_identity_confidence():
    assert high_impact_portion(Decimal(30), Decimal(120), Decimal("0.99"))
    assert not high_impact_portion(Decimal(15), Decimal(90), Decimal("0.99"))
    assert high_impact_portion(Decimal(180), Decimal(300), Decimal("0.79"))
    assert not high_impact_portion(Decimal(180), Decimal(300), Decimal("0.80"))
    assert high_impact_portion(Decimal(180), Decimal(210), Decimal("0.59"))
    assert not high_impact_portion(Decimal(180), Decimal(210), None)
    assert not high_impact_portion(Decimal(30), Decimal(120), Decimal("0.99"), corroborated=True)
    assert high_impact_portion(Decimal(30), Decimal(120), Decimal("0.3"), corroborated=True)


@pytest.mark.parametrize(("grams", "energy", "confidence", "identity", "review"), [
    (30, 120, "0.80", "0.90", "advisory"), (30, 120, "0.79", "0.99", "impact"),
    (30, 120, "0.95", "0.89", "impact"), (30, 120, None, "0.90", "impact"),
    (15, 90, "0.9", "0.92", None), (60, 300, "0.95", "0.95", "impact"),
    (200, 320, "0.79", "0.99", "impact"), (200, 320, "0.8", "0.99", None),
    (120, 60, "0.59", "0.98", "impact"),
])
def test_only_confident_dense_portions_below_300_kcal_get_a_nonblocking_note(
    grams, energy, confidence, identity, review,
):
    assert assess_visual_portion(
        Decimal(grams), Decimal(energy), identity=Decimal(identity),
        confidence=None if confidence is None else Decimal(confidence),
    ) == (grams, review)


@pytest.mark.parametrize(("whole", "counted", "count", "kcal", "expected", "review"), [
    (50, 60, 40, 300, 60, "advisory"),   # many small high-density units
    (30, 60, 40, 300, 60, "advisory"),
    (29, 60, 40, 300, 29, "conflict"),   # beyond a factor of two
    (100, 200, 60, 1100, 100, "conflict"),  # large absolute calorie discrepancy
    (30, 60, 10, 300, 30, "conflict"),   # too few units
    (60, 120, 15, 600, 60, "conflict"),  # too heavy per unit
    (60, 120, 15, 120, 60, "advisory"),  # difference exactly 60 kcal
    (60, 120, 15, 121, 60, "conflict"),
    (120, 60, 15, 60, 120, "advisory"),  # same check in either direction
    (80, 181, 10, 60, 80, "conflict"),   # difference over 100 g
    (10, 26, 2, 8, 10, "conflict"),      # ratio too large
    (100, 144, 2, 180, 120, None),
])
def test_visual_mass_decisions_limit_the_effect_of_a_disagreement(whole, counted, count, kcal, expected, review):
    kwargs = dict(visual_grams=Decimal(whole), count=count, identity=Decimal("0.95"))
    assert assess_visual_portion(
        Decimal(counted), Decimal(kcal), confidence=Decimal("0.88"), **kwargs,
    ) == (expected, review)
    if review == "advisory" and max(whole, counted) > min(whole, counted) * 1.5:
        assert assess_visual_portion(
            Decimal(counted), Decimal(kcal), confidence=Decimal("0.5"), **kwargs,
        ) == (whole, "conflict")


def test_visual_portion_checks_unit_scope_before_an_extreme_serving_conversion():
    args = dict(confidence=Decimal("0.91"), identity=Decimal("0.96"), count=4, visual_grams=Decimal(100))
    assert assess_visual_portion(Decimal(400), Decimal(600), **args) == (100, "advisory")
    assert assess_visual_portion(Decimal(400), Decimal(600), **args, whole_units=True) == (100, "conflict")
    assert assess_visual_portion(Decimal(400), Decimal(600), **{**args, "confidence": None}) == (100, "conflict")
    assert assess_visual_portion(Decimal(160), Decimal(80), **{**args, "count": 24}) == (100, "advisory")
    # Only the smaller of these two low-density portions has limited impact.
    handful = {**args, "count": 18, "visual_grams": Decimal(24)}
    assert assess_visual_portion(Decimal(90), Decimal(54), **handful) == (24, "advisory")
    assert assess_visual_portion(Decimal(90), Decimal(80), **handful) == (24, "conflict")


def test_hidden_units_cannot_overrule_the_visible_mass_or_an_extreme_ratio():
    args = dict(confidence=Decimal("0.95"), identity=Decimal("0.96"), count=60, visual_grams=Decimal(40))
    assert assess_visual_portion(Decimal(90), Decimal(540), **args) == (40, "conflict")
    assert assess_visual_portion(Decimal(90), Decimal(540), **args, hidden_count=12) == (90, "advisory")
    assert assess_visual_portion(Decimal(110), Decimal(660), **args, hidden_count=20) == (40, "conflict")
    for invalid in (-1, 31, 60):
        with pytest.raises(ValueError):
            assess_visual_portion(Decimal(90), Decimal(540), **args, hidden_count=invalid)


def test_count_reconciliation_is_symmetric_until_the_disagreement_requires_review():
    assert reconcile_count(Decimal(100), Decimal(144)) == (120, False)
    assert reconcile_count(Decimal(144), Decimal(100)) == (120, False)
    assert reconcile_count(Decimal(100), Decimal(150)) == (Decimal("122.5"), False)
    assert reconcile_count(Decimal(100), Decimal(151)) == (100, True)
    assert reconcile_count(Decimal(151), Decimal(100)) == (151, True)
    assert reconcile_count(Decimal(80), Decimal(660)) == (80, True)
    for invalid in ("NaN", "Infinity", "0", "-1", "2001"):
        with pytest.raises(ValueError):
            reconcile_count(Decimal(100), Decimal(invalid))
        with pytest.raises(ValueError):
            reconcile_count(Decimal(invalid), Decimal(100))


def state():
    return MealAgentState(user_id=uuid.uuid4(), thread_id=uuid.uuid4(), run_id=uuid.uuid4(),
                          graph_version=GRAPH_VERSION, prompt_version="test", tool_version="test",
                          messages=("秘制家常菜 250 克",))


def test_full_serving_is_used_verbatim_without_catalog_or_second_call():
    provider = FakeReasoningModelProvider()
    provider.queue_parse_result(ParsedMealDTO.model_validate({"items": [
        {"item_id": "one", "food_name": "秘制家常菜", "grams": 250, "nutrition": TOTAL},
    ]}))
    async def unexpected(*args):
        pytest.fail("complete totals require no extra inference")
    provider.estimate_foods = unexpected
    result = asyncio.run(MealAnalysisGraph(provider=provider, tools=object()).ainvoke(state()))
    assert result.status.value == "completed"
    assert result.report["items"][0]["source_name"] == "AI 估算"
    assert result.report["totals"]["energy_kcal"] == "357.8"
    assert result.budget.model_calls == 1


@pytest.mark.parametrize("field", list(TOTAL))
@pytest.mark.parametrize("invalid", ["-1", None, "NaN", "Infinity", "30000"])
def test_invalid_model_numbers_are_rejected(field, invalid):
    with pytest.raises(ValidationError):
        ServingDTO.model_validate({**TOTAL, field: invalid})


@pytest.mark.parametrize("grams", ["0", "-1", "2001", "NaN", "Infinity", "12"])
def test_impossible_portions_cannot_reach_a_report(grams):
    with pytest.raises(ValueError):
        validate_serving(ServingDTO.model_validate(TOTAL).model_dump(), Decimal(grams))


def test_weight_edits_preserve_the_original_report_even_after_rounding():
    original = {**TOTAL, "grams": "250"}
    assert resize(original, Decimal("125"))["energy_kcal"] == Decimal("178.9")
    assert resize(original, Decimal("3"))["energy_kcal"] == Decimal("4.3")
    assert resize(original, Decimal("250"))["energy_kcal"] == Decimal("357.8")
    assert original == {**TOTAL, "grams": "250"}


@pytest.mark.parametrize("invalid", [
    {"grams": "NaN"}, {"grams": "0"}, {"grams": "Infinity"}, {"fat_g": True},
    {"energy_kcal": "357.81"}, {"protein_g": "oops"}, {"extra": "10"},
    {"fat_g": "-1"}, {"fat_g": "1e9999999"}, {"carbohydrate_g": "300"},
])
def test_only_a_validated_rounded_estimate_can_be_scaled(invalid):
    with pytest.raises(ValueError):
        resize_estimate({**TOTAL, "grams": "250", **invalid}, Decimal("125"))


def test_resize_revalidates_the_new_portion_even_if_the_basis_is_valid():
    snapshot = {**TOTAL, "grams": "250"}
    assert resize_estimate(snapshot, Decimal("125")) == resize(snapshot, Decimal("125"))
    for grams in ("NaN", "0", "-50", "2000.001"):
        with pytest.raises(ValueError):
            resize_estimate(snapshot, Decimal(grams))


@pytest.mark.parametrize("defect", ["missing", "duplicate", "extra", "forbidden", "incoherent"])
def test_plan_rejects_invalid_proposals(defect):
    meals = [{"slot": slot, "name": slot, "ingredients": ["米"], "grams": 250,
              "method": "蒸", "flavour": "清淡", "nutrition": TOTAL}
             for slot in ["breakfast", "lunch", "dinner"]]
    if defect == "missing":
        meals.pop()
    if defect == "duplicate":
        meals[1]["slot"] = "breakfast"
    if defect == "extra":
        meals.append(dict(meals[0], slot="snack"))
    if defect == "forbidden":
        meals[1]["ingredients"].append("花生油")
    if defect == "incoherent":
        meals[2]["nutrition"] = dict(TOTAL, energy_kcal="2100")
    with pytest.raises(ValueError):
        build_plan(MealSuggestionsDTO.model_validate({"meals": meals}), existing=(), slot=None,
                   preferences=PreferenceReview(confirmed=True, exclusions=("不吃花生",)), food=None, intent=None)
