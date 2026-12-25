"""Real PostgreSQL proof for the fixed migration → checkpoint → seed chain."""

from __future__ import annotations

import os
import subprocess
import sys
import asyncio
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from alembic.config import Config
from alembic.script import ScriptDirectory

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.agent.supervisor import PostgresLeaseSupervisor
from app.core.config import Settings, validate_test_database_configuration
from app.main import PersistedAgentRuntimeFactory, create_app


BACKEND_ROOT = Path(__file__).resolve().parents[2]
SEED_HASH = "9009d03d802589038efc7fe996fcf62f8ff2424f7a555f8ba6d86c378794a91f"


class _SpyTracingRuntime:
    """A memory-only exporter seam for lifecycle and privacy assertions."""

    def __init__(self) -> None:
        self.spans: list[dict[str, object]] = []
        self.flushes = 0
        self.shutdowns = 0

    @contextmanager
    def span(self, _name: str, attributes: dict[str, object], *, end_on_exit: bool = True):
        recorded = dict(attributes)
        self.spans.append(recorded)

        def update(*, attributes: dict[str, object] | None = None, **_payload: object) -> None:
            if attributes is not None:
                recorded.update(attributes)

        # Retrieval timing and channel are known at completion, not at span creation.
        yield SimpleNamespace(update=update, end=lambda: None)

    def scoped_hmac(self, _value: str) -> str:
        return "test-fingerprint"

    def flush(self) -> None:
        self.flushes += 1

    def shutdown(self) -> None:
        self.shutdowns += 1


def test_hybrid_tracing_runtime_is_shared_and_lifecycle_owned(monkeypatch: object) -> None:
    """The real factory wires one safe telemetry runtime and the app closes it once."""

    settings = Settings(
        _env_file=None,
        app_env="test",
        test_database_url="postgresql+psycopg://postgres:postgres@localhost:55432/food_agent_test",
    )
    tracing = _SpyTracingRuntime()
    monkeypatch.setattr("app.main.create_tracing_runtime", lambda _settings: tracing)  # type: ignore[attr-defined]
    application = create_app(settings)
    factory = application.state.agent_runtime_factory
    assert isinstance(factory, PersistedAgentRuntimeFactory)

    async def search() -> None:
        runtime = application.state.agent_runtime
        assert runtime.tools._tracing is tracing  # type: ignore[attr-defined]
        assert runtime.supervisor._tracing is tracing  # type: ignore[attr-defined]
        assert not hasattr(runtime.tools, "search_food_catalog")
        assert not hasattr(runtime.supervisor, "start_embedding_worker")

    from fastapi.testclient import TestClient

    with TestClient(application):
        asyncio.run(search())

    forbidden = {"query", "vector", "candidate", "user", "meal", "body", "health"}
    assert not any(forbidden & set(attributes) for attributes in tracing.spans)
    assert tracing.flushes == 1
    assert tracing.shutdowns == 1


def test_prepare_only_is_idempotent_and_keeps_database_targets_distinct() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    test_url = validate_test_database_configuration(settings)
    development_url = make_url(settings.database_url)
    isolated_url = make_url(test_url)
    assert development_url.port == 5432
    assert development_url.database == "food_agent_dev"
    assert isolated_url.port == 55432
    assert isolated_url.database == "food_agent_test"
    assert development_url.render_as_string(hide_password=False) != isolated_url.render_as_string(
        hide_password=False
    )

    command = [sys.executable, "scripts/run_initialized_app.py", "--prepare-only"]
    for _ in range(2):
        subprocess.run(command, cwd=BACKEND_ROOT, env=os.environ.copy(), check=True)

    engine = create_engine(test_url)
    try:
        supervisor = PostgresLeaseSupervisor(
            session_factory=sessionmaker(engine), holder_id="bootstrap-test"
        )
        asyncio.run(supervisor.start())
        assert supervisor.started is True
        asyncio.run(supervisor.stop())
        table_names = set(inspect(engine).get_table_names())
        assert {"checkpoints", "checkpoint_blobs", "checkpoint_writes"} <= table_names
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
            assert not any(t.startswith(("catalog_", "food_catalog_", "nutrition_catalog")) for t in table_names)
            assert {"meal_record_items", "diet_plans", "agent_runs"} <= table_names
            assert not {"managed_recipe_candidates", "controlled_recipes"} & table_names
    finally:
        engine.dispose()
