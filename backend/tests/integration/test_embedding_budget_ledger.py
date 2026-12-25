"""Retiring all vector calls also removes their database budget and provider."""
from importlib.util import find_spec

from sqlalchemy import inspect


def test_vector_budget_tables_are_removed(test_engine) -> None:
    assert not any("embedding_provider" in name for name in inspect(test_engine).get_table_names())


def test_retired_embedding_provider_cannot_be_started() -> None:
    spec = find_spec("app.providers.embedding")
    # A stale __pycache__ may leave an empty namespace directory locally.
    assert spec is None or spec.loader is None
    assert find_spec("app.core.embedding_budget") is None
