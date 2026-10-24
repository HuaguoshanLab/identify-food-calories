"""Real PostgreSQL recall with synthetic vectors, never paid model quality."""

import asyncio
from datetime import UTC, datetime

import pytest

from app.nutrition.repository import SqlAlchemyNutritionRepository
from app.nutrition.schemas import FoodSearchInput
from app.nutrition.search_models import CatalogSearchEmbedding
from app.nutrition.search_repository import SqlAlchemyHybridFoodSearchRepository
from app.nutrition.service import NutritionService
from app.providers.embedding.fake import FakeEmbeddingProvider
from tests.integration.test_hybrid_food_search import (
    _index_name,
    _install_active_vector_space,
    _publish,
)


@pytest.mark.parametrize("include_generic_tofu", [False, True])
def test_tofu_search_filters_pgvector_neighbors_before_top_three(
    db_session, include_generic_tofu
):
    space = _install_active_vector_space(db_session)
    names = ["Potatoes, boiled", "Black beans, cooked", "米饭"]
    if include_generic_tofu:
        names.append("Tofu")
    publications = []
    for name in names:
        publication = _publish(
            db_session, canonical_name=name, aliases=[f"{name} fixture"]
        )
        publications.append(publication)
        indexed = _index_name(db_session, publication, name.casefold())
        # Wrong categories outrank the generic tofu. Similarity must not let
        # them occupy the three slots before the domain identity check runs.
        vector = [0.8, 0.6] if name == "Tofu" else [1.0, 0.0]
        db_session.add(
            CatalogSearchEmbedding(
                publication_id=publication.id,
                name_id=indexed.id,
                vector_space_id=space.id,
                embedding=[*vector, *([0.0] * 1022)],
                status="ready",
                created_at=datetime.now(UTC),
            )
        )
    db_session.flush()
    repository = SqlAlchemyHybridFoodSearchRepository(db_session)
    vector = (1.0, *([0.0] * 1023))
    raw = repository.find_vector_candidates(query_vector=vector, limit=12)
    assert {p.id for p in publications[:3]} <= {hit.food.id for hit in raw[:3]}
    provider = FakeEmbeddingProvider()
    provider.queue_result((vector,))
    result = asyncio.run(
        NutritionService(
            repository=SqlAlchemyNutritionRepository(db_session),
            search_repository=repository,
            embedding_provider=provider,
        ).search_food_catalog(FoodSearchInput(query="嫩豆腐"))
    )
    assert result.action.value == "ASK" and result.selected_food is None
    assert [c.food_id for c in result.candidates] == (
        [publications[-1].id] if include_generic_tofu else []
    )
