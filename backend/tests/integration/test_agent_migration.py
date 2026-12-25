"""Real PostgreSQL proof that revision 0006 exactly materializes Agent metadata."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine.interfaces import Dialect
from sqlalchemy import create_engine, inspect, text

from app.agent import models as agent_models
from app.auth.models import Base
from app.core.config import Settings, validate_test_database_configuration


# Importing both modules is deliberate: one SQLAlchemy metadata object is the schema
# contract.  The migration may not create tables that the ORM does not declare.

AGENT_CORE_TABLES = {
    "agent_deletion_intents",
    "agent_events",
    "agent_images",
    "agent_invocations",
    "agent_leases",
    "agent_runs",
    "agent_threads",
    "agent_vision_invocations",
}


def _test_url() -> str:
    settings = Settings(
        app_env=os.environ.get("APP_ENV", ""),
        database_url=os.environ.get("DATABASE_URL", ""),
        test_database_url=os.environ.get("TEST_DATABASE_URL"),
        _env_file=None,
    )
    return validate_test_database_configuration(settings)


def _alembic(*arguments: str) -> None:
    environment = os.environ.copy()
    environment["APP_ENV"] = "test"
    subprocess.run(
        [sys.executable, "-m", "alembic", *arguments], check=True, env=environment
    )


def _metadata_table_names() -> set[str]:
    return set(Base.metadata.tables).intersection(AGENT_CORE_TABLES)


def _type_contract(
    column_type: object, *, dialect: Dialect | None = None
) -> tuple[str, int | None, int | None, int | None, bool | None]:
    """Keep reflection differences honest while preserving type parameters and timezone."""

    rendered_type = (
        column_type.compile(dialect=dialect)  # type: ignore[union-attr]
        if dialect is not None
        else str(column_type)
    )
    rendered = rendered_type.replace(" WITH TIME ZONE", "")
    return (
        rendered,
        getattr(column_type, "length", None),
        getattr(column_type, "precision", None),
        getattr(column_type, "scale", None),
        getattr(column_type, "timezone", None),
    )


def _assert_live_schema_matches_metadata(database_url: str) -> None:
    """Compare every 0005 ORM table's columns, named constraints, indexes and FKs."""

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        for table_name in sorted(AGENT_CORE_TABLES):
            model = Base.metadata.tables[table_name]
            columns = inspector.get_columns(table_name, schema="public")
            assert sorted([
                (column["name"], _type_contract(column["type"]), column["nullable"])
                for column in columns
            ]) == sorted([
                (
                    column.name,
                    _type_contract(column.type, dialect=engine.dialect),
                    column.nullable,
                )
                for column in model.columns
            ])
            assert tuple(inspector.get_pk_constraint(table_name)["constrained_columns"]) == tuple(
                column.name for column in model.primary_key.columns
            )

            assert {
                constraint["name"] for constraint in inspector.get_check_constraints(table_name)
            } == {
                constraint.name
                for constraint in model.constraints
                if constraint.__class__.__name__ == "CheckConstraint"
            }
            assert {
                (constraint["name"], tuple(constraint["column_names"]))
                for constraint in inspector.get_unique_constraints(table_name)
            } == {
                (constraint.name, tuple(column.name for column in constraint.columns))
                for constraint in model.constraints
                if constraint.__class__.__name__ == "UniqueConstraint"
            }
            assert {
                (index["name"], tuple(index["column_names"]), index["unique"])
                for index in inspector.get_indexes(table_name)
                if not index["unique"]
            } == {
                (index.name, tuple(column.name for column in index.columns), index.unique)
                for index in model.indexes
            }
            assert {
                (
                    tuple(foreign_key["constrained_columns"]),
                    foreign_key["referred_table"],
                    foreign_key["options"].get("ondelete"),
                )
                for foreign_key in inspector.get_foreign_keys(table_name)
            } == {
                (
                    tuple(element.parent.name for element in foreign_key.elements),
                    foreign_key.elements[0].column.table.name,
                    foreign_key.ondelete,
                )
                for foreign_key in model.foreign_key_constraints
            }
    finally:
        engine.dispose()


def test_0006_round_trip_matches_agent_and_nutrition_metadata_without_seed_data() -> None:
    test_url = _test_url()
    assert test_url != os.environ["DATABASE_URL"]
    try:
        _alembic("downgrade", "base")
        _alembic("upgrade", "0003")
        engine = create_engine(test_url)
        try:
            assert not AGENT_CORE_TABLES.intersection(
                inspect(engine).get_table_names(schema="public")
            )
        finally:
            engine.dispose()

        _alembic("upgrade", "0006")
        engine = create_engine(test_url)
        try:
            inspector = inspect(engine)
            assert agent_models.AgentRun.__tablename__ in AGENT_CORE_TABLES
            assert _metadata_table_names() == AGENT_CORE_TABLES
            assert AGENT_CORE_TABLES <= set(inspector.get_table_names(schema="public"))
            with engine.connect() as connection:
                assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0006"
                assert connection.scalar(text("SELECT count(*) FROM food_catalog_items")) == 0
        finally:
            engine.dispose()
        _alembic("upgrade", "head")
        _assert_live_schema_matches_metadata(test_url)
        engine = create_engine(test_url)
        try:
            names = set(inspect(engine).get_table_names())
            assert not {"food_catalog_items", "nutrition_sources", "controlled_recipes"} & names
            assert {"users", "meal_records", "meal_record_items", "diet_plan_versions"} <= names
        finally:
            engine.dispose()

        _alembic("downgrade", "0003")
        engine = create_engine(test_url)
        try:
            assert not AGENT_CORE_TABLES.intersection(
                inspect(engine).get_table_names(schema="public")
            )
        finally:
            engine.dispose()
    finally:
        _alembic("upgrade", "head")



def test_migrations_have_one_head_and_recipe_activation_contains_no_seed_insert() -> None:
    migration = Path("migrations/versions/0012_activate_controlled_recipes_v2.py")
    script = ScriptDirectory.from_config(Config("alembic.ini"))

    assert len(script.get_heads()) == 1
    assert script.get_revision("0012") is not None
    assert "INSERT" not in migration.read_text(encoding="utf-8").upper()
