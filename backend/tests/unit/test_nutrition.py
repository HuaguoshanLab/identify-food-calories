"""Full-serving estimates are validated without lookup or multiplying by grams."""

import asyncio
import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.nutrition.estimates import resize, validate_serving
from app.providers.reasoning.dto import ParsedMealDTO, ServingDTO, MealSuggestionsDTO
from app.providers.reasoning.fake import FakeReasoningModelProvider
from app.agent.graph import MealAnalysisGraph, GRAPH_VERSION
from app.agent.state import MealAgentState
from app.agent.tools import build_plan
from app.planning.schemas import PreferenceReview

TOTAL = {"energy_kcal": "357.8", "protein_g": "24", "fat_g": "10", "carbohydrate_g": "43"}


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
