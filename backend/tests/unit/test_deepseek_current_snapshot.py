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
