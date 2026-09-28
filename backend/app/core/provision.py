"""Explicit deployment DDL; application startup never provisions its own schema."""

from __future__ import annotations

import argparse
import asyncio
from functools import lru_cache
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import ConfigurationError, Settings, runtime_database_url


def migration_config() -> Config:
    return Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))


@lru_cache(maxsize=1)
def migration_heads() -> frozenset[str]:
    return frozenset(ScriptDirectory.from_config(migration_config()).get_heads())


def deployment_database_url(settings: Settings, *, expected_database: str) -> str:
    url = runtime_database_url(settings)
    if make_url(url).database != expected_database:
        raise ConfigurationError("deployment target does not match expected database")
    return url


async def setup_checkpointer(database_url: str) -> None:
    conninfo = make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    async with AsyncPostgresSaver.from_conn_string(
        conninfo, serde=JsonPlusSerializer(pickle_fallback=False, allowed_msgpack_modules=None)
    ) as saver:
        await saver.setup()


def verify_runtime_schema(session: Session) -> None:
    # Fail closed on partial provisioning or an application/schema version mismatch.
    # The probe is read-only and bounded; migrations belong to the deployment job.
    session.execute(text("SET LOCAL statement_timeout = '2000ms'"))
    revisions = frozenset(session.scalars(text("SELECT version_num FROM alembic_version")))
    if revisions != migration_heads():
        raise RuntimeError("application schema revision mismatch")
    versions = set(session.scalars(text("SELECT v FROM checkpoint_migrations")))
    if versions != set(range(len(AsyncPostgresSaver.MIGRATIONS))):
        raise RuntimeError("checkpoint schema revision mismatch")
    for query in (
        "SELECT thread_id, checkpoint_ns, checkpoint_id, checkpoint, metadata FROM checkpoints LIMIT 0",
        "SELECT thread_id, checkpoint_ns, channel, version, type, blob FROM checkpoint_blobs LIMIT 0",
        "SELECT thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, type, blob, task_path FROM checkpoint_writes LIMIT 0",
    ):
        session.execute(text(query))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-database", required=True)
    args = parser.parse_args()
    try:
        url = deployment_database_url(Settings(), expected_database=args.expected_database)
        command.upgrade(migration_config(), "head")
        asyncio.run(setup_checkpointer(url))
    except Exception:
        # Driver/configuration exceptions may contain credentials. Never print their payload.
        print("Database provisioning failed; verify target, configuration and migration state.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
