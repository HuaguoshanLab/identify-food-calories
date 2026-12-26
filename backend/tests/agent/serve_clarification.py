"""Isolated browser fixture: replace only model observations and one tool fault.

Run after scripts/run_initialized_app.py --prepare-only through tests/run_pg.py.
Authentication, public API, serving validation, ledger, PostgreSQL saver and graph are real.
No fixture writes accounts, tokens, runtime policies or business rows.
"""

from __future__ import annotations

import argparse
from decimal import Decimal

import uvicorn

from app.core.config import Settings, validate_test_database_configuration
from app.providers.reasoning.dto import ParsedMealDTO, ParseMealRequest, ServingDTO
from app.providers.reasoning.fake import (
    FakeReasoningModelProvider,
    RiceOnlyFakeReasoningModelProvider,
)
from app.providers.vision.dto import VisionMealItemDTO
from app.providers.vision.fake import FakeVisionModelProvider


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


    async def estimate_foods(self, items):
        if "rounds" in items:
            assert items == {
                "rounds": {"food": "煎香肠", "grams": "40"},
                "heap": {"food": "炒饭", "grams": "144", "cup_ml": "250"},
            }
            result, meta = await super().estimate_foods(items)
            rounds, heap = result.items
            rounds.nutrition = ServingDTO(energy_kcal=100, protein_g=6, fat_g=8, carbohydrate_g=1)
            heap.cup_grams = Decimal(200)
            heap.nutrition = ServingDTO(energy_kcal=216, protein_g=6, fat_g=8, carbohydrate_g=30)
            return result, meta
        if "garnish" in items:
            assert items["garnish"]["portion"].startswith("共4个")
            result, meta = await super().estimate_foods({
                "main": items["main"], "garnish": {"food": "蓝莓", "grams": "2"},
            })
            fruit = result.items[1]
            fruit.estimated_grams = Decimal(2)
            fruit.nutrition = ServingDTO(energy_kcal=1, protein_g=0, fat_g=0, carbohydrate_g="0.2")
            return result, meta
        if "vegetables" in items:
            assert items == {
                "vegetables": {"food": "烤蔬菜", "grams": "144", "cup_ml": "250"},
                "strips": {"food": "煎培根", "grams": "40"},
            }
            result, meta = await super().estimate_foods(items)
            vegetables, strips = result.items
            # Repeated scaling of the rounded display values would lose 0.1 kcal
            # on one item and gain it on the other, leaving the total unchanged.
            vegetables.cup_grams = Decimal(200)
            vegetables.nutrition = ServingDTO(
                energy_kcal=Decimal("72.3"), protein_g=Decimal("2.1"),
                fat_g=Decimal("2.9"), carbohydrate_g=Decimal("9.4"),
            )
            strips.nutrition = ServingDTO(
                energy_kcal=Decimal("202.7"), protein_g=Decimal("14.2"),
                fat_g=Decimal("16.2"), carbohydrate_g=Decimal(0),
            )
            return result, meta
        if "kernels" in items:
            assert items["kernels"]["portion"].startswith("共48个")
            result, meta = await super().estimate_foods({"kernels": {"food": "果仁", "grams": "60"}})
            item, = result.items
            item.estimated_grams = Decimal(60)
            item.nutrition = ServingDTO(energy_kcal=Decimal(360), protein_g=Decimal(12),
                                        fat_g=Decimal(32), carbohydrate_g=Decimal(6))
            return result, meta
        response, metadata = await super().estimate_foods(items)
        for entry in response.items:
            if items[entry.item_id]["food"] == "米饭":
                entry.nutrition.energy_kcal = Decimal("17000")
        return response, metadata


class ClarificationVision(FakeVisionModelProvider):
    async def analyze_meal_image(self, request):
        # Give each synthetic image its own response so scenarios can run alone.
        if (request.image.width, request.image.height) == (6, 2):
            provider = FakeVisionModelProvider()
            provider.queue_schema_invalid()
            return await provider.analyze_meal_image(request)
        if (request.image.width, request.image.height) == (5, 2):
            provider = FakeVisionModelProvider()
            provider.queue_result([
                VisionMealItemDTO(
                    item_id="rounds", food_name="香肠", preparation="煎", confidence=".95",
                    estimated_grams=40, portion_confidence=".88", heaped=True,
                    cuts={"count": 12, "diameter_mm": 25, "length_mm": 20},
                ),
                VisionMealItemDTO(
                    item_id="heap", food_name="炒饭", confidence=".95", estimated_grams=144,
                    portion_confidence=".9", heaped=True, volume_ml=125,
                    footprint={"area_cm2": 50, "depth_mm": 25},
                ),
            ])
            return await provider.analyze_meal_image(request)
        if (request.image.width, request.image.height) == (4, 2):
            provider = FakeVisionModelProvider()
            provider.queue_result([
                VisionMealItemDTO(
                    item_id="main", food_name="燕麦粥", confidence="0.95",
                    estimated_grams=150, portion_confidence="0.90",
                ),
                VisionMealItemDTO(
                    item_id="garnish", food_name="蓝莓", confidence="0.96",
                    estimated_grams=10, pieces={"count": 4}, portion_confidence="0.91",
                ),
            ])
            return await provider.analyze_meal_image(request)
        if (request.image.width, request.image.height) == (3, 2):
            provider = FakeVisionModelProvider()
            provider.queue_result([
                VisionMealItemDTO(
                    item_id="vegetables", food_name="烤蔬菜", confidence="0.95",
                    estimated_grams=144, volume_ml=125, portion_confidence="0.90",
                    footprint={"area_cm2": 50, "depth_mm": 25},
                ),
                VisionMealItemDTO(
                    item_id="strips", food_name="煎培根", confidence="0.96",
                    estimated_grams=40, pieces={"count": 4}, portion_confidence="0.91",
                ),
            ])
            return await provider.analyze_meal_image(request)
        if (request.image.width, request.image.height) == (1, 1):
            provider = FakeVisionModelProvider()
            provider.queue_result([VisionMealItemDTO(
                item_id="kernels", food_name="果仁", confidence="0.98", estimated_grams=35,
                pieces={"count": 36, "hidden_count": 12}, portion_confidence="0.9",
            )])
            return await provider.analyze_meal_image(request)
        return await super().analyze_meal_image(request)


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
    vision = ClarificationVision()
    vision.queue_result([
        VisionMealItemDTO(
            item_id="egg", food_name="水煮蛋", confidence="0.98", estimated_grams=40,
            pieces={"count": 2, "grams_each": 50}, portion_confidence="0.85",
        ),
        VisionMealItemDTO(
            item_id="chicken", food_name="鸡胸肉", confidence="0.93", estimated_grams=100,
            review="recipe", portion_confidence="0.88",
        ),
    ])
    factory = application.PersistedAgentRuntimeFactory(settings, vision_provider=vision)
    uvicorn.run(
        application.create_app(settings, runtime_factory=factory),
        host="127.0.0.1",
        port=args.port,
        access_log=False,
    )


if __name__ == "__main__":
    main()
