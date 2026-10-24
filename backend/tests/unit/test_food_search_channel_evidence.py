"""Recall channel evidence must stay independent of post-recall identity filters."""

import asyncio
from decimal import Decimal

import pytest

from app.nutrition.schemas import FoodRelation, FoodSearchEvidence, FoodSearchInput
from app.nutrition.service import NutritionService
from app.providers.embedding.fake import FakeEmbeddingProvider
from app.providers.reasoning.dto import ProviderFailureKind
from evals.food_search.evaluate import _EvaluationTracing
from tests.unit.test_hybrid_food_search import (
    _HybridSearchRepository,
    _LegacyRepository,
    make_food,
)


@pytest.mark.parametrize("source", ["text", "vector", "fallback"])
@pytest.mark.parametrize("food_name", [None, "Potatoes, boiled", "Tofu"])
def test_empty_filtered_output_does_not_erase_actual_recall_channel(source, food_name):
    food = make_food(name=food_name) if food_name else None
    hits = (
        [
            FoodSearchEvidence(
                food=food,
                relation=FoodRelation.SAME_CLASS,
                **(
                    {"vector_rank": 1, "vector_score": Decimal("0.99")}
                    if source == "vector"
                    else {"text_rank": 1, "text_score": Decimal("0.99")}
                ),
            )
        ]
        if food
        else []
    )

    class Repository(_HybridSearchRepository):
        def find_vector_candidates(self, **kwargs):
            return hits if source == "vector" else []

        def get_current_qualified_food(self, **kwargs):
            return food

    provider = FakeEmbeddingProvider()
    if source == "fallback":
        provider.queue_error(kind=ProviderFailureKind.TRANSIENT, code="TEST_TIMEOUT")
    else:
        provider.queue_result(((1.0, *([0.0] * 1023)),))
    tracing = _EvaluationTracing()
    result = asyncio.run(
        NutritionService(
            repository=_LegacyRepository(),
            search_repository=Repository(
                exact=[], text=hits if source != "vector" else []
            ),
            embedding_provider=provider,
            tracing=tracing,
        ).search_food_catalog(FoodSearchInput(query="嫩豆腐"))
    )
    assert result.action.value == "ASK"
    assert [c.food_id for c in result.candidates] == (
        [food.id] if food_name == "Tofu" else []
    )
    expected_channel = (
        "text" if source == "fallback" else "text+vector" if hits else "none"
    )
    assert tracing.spans[-1]["match.channel"] == expected_channel


@pytest.mark.parametrize(
    "channel,fallback,expected",
    [
        ("exact", "none", "exact"),
        ("text+vector", "none", "hybrid"),
        ("none", "none", "none"),
        ("text", "embedding_timeout", "text_fallback"),
    ],
)
def test_evaluator_projects_only_the_measured_channel(channel, fallback, expected):
    from evals.food_search.evaluate import _observed_match_channel

    assert _observed_match_channel(
        {"match.channel": channel, "fallback.code": fallback}
    ) == expected


@pytest.mark.parametrize(
    "span",
    [
        {},
        {"fallback.code": "none"},
        {"match.channel": "text+vector"},
        {"match.channel": "fabricated", "fallback.code": "none"},
        {"match.channel": "text+vector", "fallback.code": "embedding_timeout"},
        {"match.channel": "text", "fallback.code": "none"},
    ],
)
def test_missing_or_contradictory_channel_evidence_is_rejected(span):
    from evals.food_search.evaluate import EvaluationContractError, _observed_match_channel

    with pytest.raises(EvaluationContractError):
        _observed_match_channel(span)
