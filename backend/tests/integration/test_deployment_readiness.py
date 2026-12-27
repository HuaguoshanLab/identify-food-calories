"""Exercise provision/probe against the guarded PostgreSQL target, never SQLite."""

import asyncio
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.core.config import Settings, validate_test_database_configuration
from app.core.provision import setup_checkpointer, verify_runtime_schema
from app.main import create_app


def test_checkpoint_recovers_after_server_disconnect_and_readiness_checks_it(test_engine):
    """只断开隔离测试库中本应用的检查点连接，验证下一次读取无需手动重启。"""
    settings = Settings(_env_file=None)
    asyncio.run(setup_checkpointer(validate_test_database_configuration(settings)))
    app = create_app(settings)
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}

    with TestClient(app) as client:
        saver = app.state.agent_runtime.checkpointer
        pool = app.state.agent_runtime_factory._checkpoint_pool

        async def checkpoint_pid():
            async with pool.connection() as conn:
                return conn.info.backend_pid

        assert client.get("/api/v1/ready").status_code == 200
        pid = client.portal.call(checkpoint_pid)
        with test_engine.connect() as admin:
            assert admin.scalar(text("SELECT pg_terminate_backend(:pid, 2000)"), {"pid": pid})
        # 先读取再探活，确保业务请求本身可以恢复，不能依赖探针预热。
        assert client.portal.call(saver.aget_tuple, config) is None
        assert client.portal.call(checkpoint_pid) != pid
        assert client.get("/api/v1/ready").status_code == 200
        client.portal.call(pool.close)
        response = client.get("/api/v1/ready")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable"}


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
