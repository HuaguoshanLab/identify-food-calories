"""Exercise provision/probe against the guarded PostgreSQL target, never SQLite."""

import asyncio
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.core.provision import setup_checkpointer, verify_runtime_schema


def test_checkpointer_setup_is_repeatable_and_schema_is_ready(test_engine):
    url = test_engine.url.render_as_string(hide_password=False)
    asyncio.run(setup_checkpointer(url))
    asyncio.run(setup_checkpointer(url))
    with Session(test_engine) as session:
        verify_runtime_schema(session)


@pytest.mark.parametrize("table", ["checkpoint_migrations", "checkpoints", "checkpoint_blobs", "checkpoint_writes"])
def test_missing_checkpoint_table_is_not_ready(test_engine, table):
    asyncio.run(setup_checkpointer(test_engine.url.render_as_string(hide_password=False)))
    # Transactional DDL rolls back even on failure; no shared test data is deleted.
    with test_engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text(f'ALTER TABLE "{table}" RENAME TO "probe_{uuid.uuid4().hex}"'))
            with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
                with pytest.raises(ProgrammingError):
                    verify_runtime_schema(session)
        finally:
            transaction.rollback()


def test_outdated_application_schema_is_not_ready(db_session):
    db_session.execute(text("UPDATE alembic_version SET version_num = 'outdated'"))
    with pytest.raises(RuntimeError, match="revision mismatch"):
        verify_runtime_schema(db_session)
