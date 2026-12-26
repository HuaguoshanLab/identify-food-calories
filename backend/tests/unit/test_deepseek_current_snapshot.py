"""Current model selection and conservative accounting stay independent of eval labels."""

import asyncio
import json
from decimal import Decimal

import httpx
import pytest
from pydantic import ValidationError

from app.admin.schemas import RuntimeConfigCommand
from app.providers.reasoning.deepseek import DeepSeekReasoningModelProvider
from app.providers.reasoning.dto import ParseMealRequest


def test_parse_and_reestimate_share_preparation_and_portion_rules():
    from app.providers.reasoning.deepseek import SERVING_INSTRUCTIONS

    operations = []

    def response(request):
        body = json.loads(request.content)
        operations.append(body["text"]["format"]["name"])
        assert body["instructions"].endswith(SERVING_INSTRUCTIONS)
        assert "raw, dry, cooked" in body["instructions"]
        assert "edible food as served" in body["instructions"]
        assert "Do not invent extra oil" in body["instructions"]
        assert "熟鸡胸肉" not in body["instructions"]
        assert "熟鸡胸肉" in body["input"][0]["content"]
        if operations[-1] == "estimate_foods":
            assert "without rounding the unit weight" in body["instructions"]
            assert "scale by the actual number given" in body["instructions"]
            assert "light coating" in body["instructions"]
            assert "FULL given portion" in body["instructions"]
        assert body["store"] is False
        item = {"item_id": "chicken", "nutrition": None}
        if operations[-1] == "parse_meal":
            item.update(food_name="熟鸡胸肉", grams="120")
        return httpx.Response(200, json={
            "status": "completed", "model": "deepseek-flash",
            "output": [{"type": "message", "content": [{
                "type": "output_text", "text": json.dumps({"items": [item]}),
            }]}],
            "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
        })

    provider = DeepSeekReasoningModelProvider(
        api_key="unit-test-key", model="deepseek-flash", timeout_seconds=20,
        price_snapshot={"input_usd_per_m": "0.30", "output_usd_per_m": "1.20"},
        transport=httpx.MockTransport(response),
    )
    parsed = asyncio.run(provider.parse_meal(ParseMealRequest(meal_description="熟鸡胸肉120g")))
    _, metadata = asyncio.run(provider.estimate_foods({"chicken": {"food": "熟鸡胸肉", "grams": "120"}}))
    assert operations == ["parse_meal", "estimate_foods"]
    assert parsed.metadata.prompt_version == "reasoning-parse.v4"
    assert metadata.prompt_version == "reasoning-estimate.v4"
    assert metadata.schema_version == "reasoning-estimate-schema.v2"


def test_reference_cup_is_an_independent_mass_and_does_not_replace_the_serving():
    def response(request):
        body = json.loads(request.content)
        assert json.loads(body["input"][0]["content"]) == {
            "side": {"food": "炒时蔬", "grams": "120", "cup_ml": "250"},
        }
        assert "cup_grams" in body["text"]["format"]["schema"]["$defs"]["FoodEstimateDTO"]["properties"]
        assert "Never use this cup as the amount eaten" in body["instructions"]
        assert "keep the total count as the serving" in body["instructions"]
        assert "combined macro grams" in body["instructions"]
        item = {"item_id": "side", "cup_grams": 160, "estimated_grams": 120, "nutrition": {
            "energy_kcal": 60, "protein_g": 3, "fat_g": 2, "carbohydrate_g": 7.5,
        }}
        return httpx.Response(200, json={
            "status": "completed", "model": "deepseek-flash",
            "output": [{"type": "message", "content": [{
                "type": "output_text", "text": json.dumps({"items": [item]}),
            }]}],
            "usage": {"input_tokens": 100, "output_tokens": 30, "total_tokens": 130},
        })

    provider = DeepSeekReasoningModelProvider(
        api_key="unit-test-key", model="deepseek-flash", timeout_seconds=20,
        price_snapshot={"input_usd_per_m": "0.30", "output_usd_per_m": "1.20"},
        transport=httpx.MockTransport(response),
    )
    reply, _ = asyncio.run(provider.estimate_foods({"side": {"food": "炒时蔬", "grams": "120", "cup_ml": "250"}}))
    entry, = reply.items
    assert entry.cup_grams == 160 and entry.estimated_grams == 120
    assert entry.nutrition.energy_kcal == 60


def test_current_flash_request_and_peak_price_accounting():
    def response(request):
        assert json.loads(request.content)["model"] == "deepseek-flash"
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "model": "deepseek-flash",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": '{"items":[{"item_id":"rice","food_name":"米饭","grams":"100"}]}',
                            }
                        ],
                    }
                ],
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "total_tokens": 120,
                },
            },
        )

    provider = DeepSeekReasoningModelProvider(
        api_key="unit-test-key",
        model="deepseek-flash",
        timeout_seconds=20,
        price_snapshot={"input_usd_per_m": "0.30", "output_usd_per_m": "1.20"},
        transport=httpx.MockTransport(response),
    )
    result = asyncio.run(
        provider.parse_meal(ParseMealRequest(meal_description="米饭100g"))
    )
    assert result.metadata.model_alias == "deepseek-flash"
    assert result.metadata.usage.cost_usd == Decimal("0.000054")


def test_retired_alias_is_not_a_new_runtime_policy():
    with pytest.raises(ValidationError):
        RuntimeConfigCommand(
            provider="deepseek",
            model_alias="deepseek-v4-flash",
            enabled=True,
            single_call_cap_usd="0.02",
            period_cap_usd="10",
            input_usd_per_m="0.30",
            output_usd_per_m="1.20",
            reason="reject silent alias rerouting",
            confirm=True,
        )


def test_unreviewed_text_capture_stops_before_provider_construction(
    tmp_path, monkeypatch
):
    from evals import model_capture
    from evals.contracts import ContractError, MODEL_DATASET

    monkeypatch.setattr(
        model_capture,
        "Settings",
        lambda **kwargs: pytest.fail("draft must stop before settings/provider"),
    )
    with pytest.raises(ContractError, match="independently reviewed"):
        asyncio.run(
            model_capture.capture(
                MODEL_DATASET,
                tmp_path / "capture.json",
                allow_paid=True,
                max_requests=16,
                max_cost=Decimal("0.10"),
            )
        )
    assert not (tmp_path / "capture.json").exists()
