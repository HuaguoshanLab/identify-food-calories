"""High similarity cannot erase explicit food identity requirements."""

import asyncio
from decimal import Decimal

import pytest

from app.nutrition.schemas import FoodRelation, FoodSearchEvidence, FoodSearchInput
from app.nutrition.service import NutritionService
from app.providers.embedding.fake import FakeEmbeddingProvider
from tests.unit.test_hybrid_food_search import (
    _HybridSearchRepository,
    _LegacyRepository,
    make_food,
)


@pytest.mark.parametrize(
    "query,name",
    [
        ("嫩豆腐", "Firm tofu"),
        ("蛋炒饭", "米饭"),
        ("炸鸡翅", "Chicken breast, cooked, skinless"),
        ("silken tofu", "Extra firm tofu"),
        ("鸡肉拌饭", "鸡肉"),
        ("beef fried rice", "Beef, ground, lean, cooked"),
        ("烤鸡腿", "鸡胸肉"),
        ("deep-fried chicken wings", "Chicken breast, cooked"),
        ("蒸鸡翅", "油炸鸡翅"),
    ],
)
@pytest.mark.parametrize("channel", ["text", "vector"])
def test_incompatible_high_scoring_candidates_are_not_offered(query, name, channel):
    food = make_food(name=name, prepared_state="not_specified")
    hit = FoodSearchEvidence(
        food=food,
        relation=FoodRelation.SAME_CLASS,
        **(
            {"text_rank": 1, "text_score": Decimal("0.99")}
            if channel == "text"
            else {"vector_rank": 1, "vector_score": Decimal("0.99")}
        ),
    )

    class Repository(_HybridSearchRepository):
        def find_vector_candidates(self, **kwargs):
            return [hit] if channel == "vector" else []

        def get_current_qualified_food(self, **kwargs):
            return food

    repository = Repository(exact=[], text=[hit] if channel == "text" else [])
    provider = FakeEmbeddingProvider()
    provider.queue_result(((1.0, *([0.0] * 1023)),))
    result = asyncio.run(
        NutritionService(
            repository=_LegacyRepository(),
            search_repository=repository,
            embedding_provider=provider,
        ).search_food_catalog(FoodSearchInput(query=query))
    )
    assert result.action.value == "ASK"
    assert result.selected_food is None
    assert result.candidates == ()


@pytest.mark.parametrize(
    "query,name,relation",
    [
        ("嫩豆腐", "Silken tofu", FoodRelation.SAME_CLASS),
        ("内酯豆腐", "嫩豆腐", FoodRelation.SAME_CLASS),
        ("蛋炒饭", "Egg fried rice", FoodRelation.NAME_VARIANT),
        ("蒸鸡翅", "鸡翅, steamed", FoodRelation.SAME_CLASS),
        ("鸡胸脯肉", "Chicken breast, cooked", FoodRelation.SAME_CLASS),
        ("豆腐", "Firm tofu", FoodRelation.SAME_CLASS),
        ("嫩豆腐", "Tofu", FoodRelation.SAME_CLASS),
        ("鸡肉", "Chicken breast, cooked", FoodRelation.SAME_CLASS),
        ("红烧牛肉", "清炖牛肉", FoodRelation.REGIONAL_PREPARATION_VARIANT),
        ("蒸鸡翅", "烤鸡翅", FoodRelation.REGIONAL_PREPARATION_VARIANT),
    ],
)
def test_compatible_names_and_governed_preparation_variants_still_need_confirmation(
    query, name, relation
):
    food = make_food(name=name, prepared_state="not_specified")
    hit = FoodSearchEvidence(
        food=food, relation=relation, text_rank=1, text_score=Decimal("0.99")
    )
    repository = _HybridSearchRepository(exact=[], text=[hit])
    result = asyncio.run(
        NutritionService(
            repository=_LegacyRepository(),
            search_repository=repository,
            embedding_provider=FakeEmbeddingProvider(),
        ).search_food_catalog(FoodSearchInput(query=query))
    )
    assert result.action.value == "ASK"
    assert [candidate.food_id for candidate in result.candidates] == [food.id]


def test_identity_filter_runs_before_top_three_truncation():
    foods = [make_food(name="Firm tofu") for _ in range(3)] + [
        make_food(name="Silken tofu")
    ]
    hits = [
        FoodSearchEvidence(
            food=food,
            relation=FoodRelation.SAME_CLASS,
            text_rank=i + 1,
            text_score=Decimal("0.99") if i < 3 else Decimal("0.8"),
        )
        for i, food in enumerate(foods)
    ]
    repository = _HybridSearchRepository(exact=[], text=hits)
    result = asyncio.run(
        NutritionService(
            repository=_LegacyRepository(),
            search_repository=repository,
            embedding_provider=FakeEmbeddingProvider(),
        ).search_food_catalog(FoodSearchInput(query="嫩豆腐"))
    )
    assert [candidate.food_id for candidate in result.candidates] == [foods[3].id]


@pytest.mark.parametrize(
    "query,name", [("嫩豆腐", "Firm tofu"), ("炸鸡翅", "Chicken breast, cooked")]
)
def test_a_bad_controlled_alias_cannot_override_explicit_canonical_identity(
    query, name
):
    food = make_food(name=name, prepared_state="not_specified").model_copy(
        update={"aliases": (query,)}
    )
    repository = _HybridSearchRepository(exact=[food], text=[])
    result = asyncio.run(
        NutritionService(
            repository=_LegacyRepository(),
            search_repository=repository,
            embedding_provider=FakeEmbeddingProvider(),
        ).search_food_catalog(FoodSearchInput(query=query))
    )
    assert result.action.value == "ASK" and result.selected_food is None


def test_governed_preparation_variant_does_not_override_cut_or_type():
    from app.nutrition.food_identity import matches_food_identity

    for query, name in [("炸鸡翅", "烤鸡胸肉"), ("嫩豆腐", "老豆腐")]:
        assert not matches_food_identity(
            query,
            make_food(name=name),
            relation=FoodRelation.REGIONAL_PREPARATION_VARIANT,
        )


def test_legacy_fallback_also_rejects_incompatible_food():
    class Legacy(_LegacyRepository):
        def search_qualified_foods(self, **kwargs):
            return [make_food(name="米饭")]

    result = asyncio.run(
        NutritionService(repository=Legacy()).search_food_catalog(
            FoodSearchInput(query="蛋炒饭")
        )
    )
    assert result.action.value == "ASK" and result.candidates == ()


def test_re_materialization_checks_identity_again():
    food = make_food(name="Silken tofu", prepared_state="not_specified")
    hit = FoodSearchEvidence(
        food=food,
        relation=FoodRelation.SAME_CLASS,
        text_rank=1,
        text_score=Decimal("0.99"),
    )

    class Repository(_HybridSearchRepository):
        def get_current_qualified_food(self, **kwargs):
            return food.model_copy(update={"canonical_name": "Firm tofu"})

    result = asyncio.run(
        NutritionService(
            repository=_LegacyRepository(),
            search_repository=Repository(exact=[], text=[hit]),
            embedding_provider=FakeEmbeddingProvider(),
        ).search_food_catalog(FoodSearchInput(query="嫩豆腐"))
    )
    assert result.candidates == ()
