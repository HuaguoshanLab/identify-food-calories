"""Isolated browser fixture: replace only model observations and one tool fault.

Run after scripts/run_initialized_app.py --prepare-only through tests/run_pg.py.
Authentication, public API, catalog, ledger, PostgreSQL saver and graph are real.
No fixture writes accounts, tokens, runtime policies or business rows.
"""

from __future__ import annotations

import argparse

import uvicorn

from app.core.config import Settings, validate_test_database_configuration
from app.nutrition.schemas import NutritionAction, NutritionValidationResult
from app.providers.reasoning.dto import ParsedMealDTO, ParseMealRequest
from app.providers.reasoning.fake import (
    FakeReasoningModelProvider,
    RiceOnlyFakeReasoningModelProvider,
)
from app.agent.tools import SessionNutritionToolAdapter


class ClarificationProvider(RiceOnlyFakeReasoningModelProvider):
    async def parse_meal(self, request: ParseMealRequest):
        fields = {
            "鸡肉180g，做法不清楚": ("鸡肉", "preparation"),
            "带骨鸡胸肉180g，包含骨头": ("鸡胸肉", "edible_portion"),
        }
        if request.meal_description in fields:
            name, field = fields[request.meal_description]
            self.queue_parse_result(
                ParsedMealDTO.model_validate(
                    {
                        "items": [
                            {"item_id": "chicken", "food_name": name, "grams": "180"}
                        ],
                        "missing_fields": [
                            {
                                "item_id": "chicken",
                                "field": field,
                                "prompt_key": "confirm_" + field,
                            }
                        ],
                    }
                )
            )
            return await FakeReasoningModelProvider.parse_meal(self, request)
        return await super().parse_meal(request)


class FaultTools(SessionNutritionToolAdapter):
    def validate_nutrition_result(self, request):
        if (
            request.calculation.food is not None
            and request.calculation.food.canonical_name.startswith("Rice,")
        ):
            return NutritionValidationResult(
                action=NutritionAction.BLOCK,
                rule_id="browser.synthetic-block.v1",
                safe_message="Synthetic validation rejection",
            )
        return super().validate_nutrition_result(request)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18990)
    args = parser.parse_args()
    settings = Settings(_env_file=None)
    validate_test_database_configuration(settings)
    import app.main as application

    application.create_reasoning_provider = (
        lambda *_args, **_kwargs: ClarificationProvider()
    )
    application.SessionNutritionToolAdapter = FaultTools
    uvicorn.run(
        application.create_app(settings),
        host="127.0.0.1",
        port=args.port,
        access_log=False,
    )


if __name__ == "__main__":
    main()
