"""Real PostgreSQL vertical proof: authenticated command → graph → tools → ledger/SSE."""

from __future__ import annotations

import os
import json
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.agent.models import AgentDeletionIntent, AgentEvent, AgentRun, AgentThread
from app.admin.repository import SqlAlchemyAdminRepository
from app.admin.schemas import RuntimeConfigCommand
from app.admin.service import AdminService
from app.auth.api import get_authentication_service
from app.auth.models import AuthSession, User, UserRole
from app.auth.repository import SqlAlchemyAuthRepository
from app.auth.security import issue_access_token
from app.auth.service import AuthenticationService
from app.core.config import Settings, validate_test_database_configuration
from app.main import create_app


BACKEND_ROOT = Path(__file__).resolve().parents[2]
SECRET = "agent-vertical-test-secret-with-at-least-forty-eight-bytes"


def _settings() -> Settings:
    return Settings(
        app_env="test",
        database_url="postgresql+psycopg://postgres:postgres@localhost:5432/food_agent_dev",
        test_database_url="postgresql+psycopg://postgres:postgres@localhost:55432/food_agent_test",
        secret_key=SECRET,
        _env_file=None,
    )


def _create_user(session: Session, *, label: str) -> tuple[User, AuthSession, str]:
    from tests.integration.test_meal_records import _enable_test_runtime_config
    _enable_test_runtime_config(session)
    now = datetime.now(UTC)
    user = User(
        id=uuid.uuid4(), email=f"agent-vertical-{label}-{uuid.uuid4().hex}@example.test",
        password_hash="argon2id-digest", role=UserRole.USER.value, is_active=True,
        email_verified_at=now, created_at=now, updated_at=now,
    )
    auth_session = AuthSession(
        id=uuid.uuid4(), user_id=user.id, family_id=uuid.uuid4(), created_at=now,
        last_seen_at=now, expires_at=now + timedelta(days=30),
    )
    session.add_all([user, auth_session])
    session.commit()
    token, _ = issue_access_token(
        secret_key=SECRET, user_id=user.id, role=UserRole.USER.value,
        issuer="food-agent-api", audience="food-agent-h5", issued_at=now, session_id=auth_session.id,
    )
    return user, auth_session, token


def test_direct_grams_real_pg_api_sse_and_checkpoint() -> None:
    """The first GREEN proves the persisted boundary, not an in-memory or SQLite substitute."""

    settings = _settings()
    test_url = validate_test_database_configuration(settings)
    subprocess.run([sys.executable, "scripts/run_initialized_app.py", "--prepare-only"], cwd=BACKEND_ROOT, env=os.environ.copy(), check=True)
    engine = create_engine(test_url)
    try:
        with Session(engine) as session:
            user, auth_session, token = _create_user(session, label="owner")
            _other, _other_session, other_token = _create_user(session, label="other")
            authentication = AuthenticationService(
                repository=SqlAlchemyAuthRepository(session), secret_key=SECRET,
                issuer="food-agent-api", audience="food-agent-h5", commit=session.commit, rollback=session.rollback,
            )
            application = create_app(settings)
            application.dependency_overrides[get_authentication_service] = lambda: authentication
            with TestClient(application) as client:
                headers = {
                    "Authorization": f"Bearer {token}",
                    "Prefer": "respond-async",
                }
                response = client.post(
                    "/api/v1/agent/threads",
                    json={"input_text": "米饭 100 克"},
                    headers=headers,
                )
                assert response.status_code == 201, response.text
                snapshot = response.json()
                assert snapshot["status"] == "partial"
                thread_id = snapshot["thread_id"]
                stream = client.get(
                    f"/api/v1/agent/threads/{thread_id}/events", headers=headers
                )
                assert stream.status_code == 200
                assert "event: agent" in stream.text and "米饭" not in stream.text and "130.0" not in stream.text
                snapshot = client.get(
                    f"/api/v1/agent/threads/{thread_id}", headers=headers
                ).json()
                assert snapshot["status"] == "completed"
                assert snapshot["report"]["totals"]["energy_kcal"] == "130.0"
                assert client.get(f"/api/v1/agent/threads/{thread_id}", headers={"Authorization": f"Bearer {other_token}"}).status_code == 404

            assert session.query(AgentThread).filter_by(user_id=user.id).count() == 1
            assert session.query(AgentRun).filter_by(user_id=user.id, status="completed").count() == 1
            assert session.query(AgentEvent).filter_by(user_id=user.id).count() >= 2
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM checkpoints")) >= 1
    finally:
        engine.dispose()


def test_delete_thread_is_idempotent_and_hides_pending_thread_from_every_surface() -> None:
    """A pending deletion is already unavailable; UUIDs must not become an oracle."""

    settings = _settings()
    test_url = validate_test_database_configuration(settings)
    subprocess.run([sys.executable, "scripts/run_initialized_app.py", "--prepare-only"], cwd=BACKEND_ROOT, env=os.environ.copy(), check=True)
    engine = create_engine(test_url)
    try:
        with Session(engine) as session:
            owner, _owner_session, owner_token = _create_user(session, label="delete-owner")
            _other, _other_session, other_token = _create_user(session, label="delete-other")
            authentication = AuthenticationService(
                repository=SqlAlchemyAuthRepository(session), secret_key=SECRET,
                issuer="food-agent-api", audience="food-agent-h5", commit=session.commit, rollback=session.rollback,
            )
            application = create_app(settings)
            application.dependency_overrides[get_authentication_service] = lambda: authentication
            owner_headers = {"Authorization": f"Bearer {owner_token}"}
            other_headers = {"Authorization": f"Bearer {other_token}"}
            with TestClient(application) as client:
                created = client.post("/api/v1/agent/threads", json={"input_text": "米饭 100 克"}, headers=owner_headers)
                assert created.status_code == 201, created.text
                thread_id = created.json()["thread_id"]
                before = datetime.now(UTC)
                deleted = client.delete(f"/api/v1/agent/threads/{thread_id}", headers=owner_headers)
                assert deleted.status_code == 202, deleted.text
                body = deleted.json()
                assert body["status"] == "deletion_pending"
                due_at = datetime.fromisoformat(body["due_at"].replace("Z", "+00:00"))
                assert before <= due_at <= before + timedelta(hours=24)
                repeated = client.delete(f"/api/v1/agent/threads/{thread_id}", headers=owner_headers)
                assert repeated.status_code == 202
                assert repeated.json()["due_at"] == body["due_at"]
                for path, method in [
                    (f"/api/v1/agent/threads/{thread_id}", "get"),
                    (f"/api/v1/agent/threads/{thread_id}/events", "get"),
                    (f"/api/v1/agent/threads/{thread_id}/input", "post"),
                    (f"/api/v1/agent/threads/{thread_id}/retry", "post"),
                ]:
                    if method == "post" and path.endswith("/input"):
                        response = client.post(path, headers=owner_headers, json={"kind": "description", "text": "100 克"})
                    else:
                        response = getattr(client, method)(path, headers=owner_headers)
                    assert response.status_code == 404, (path, response.text)
                assert client.get(f"/api/v1/agent/threads/{thread_id}", headers=other_headers).status_code == 404
                assert client.delete(f"/api/v1/agent/threads/{uuid.uuid4()}", headers=other_headers).status_code == 404
            intent = session.query(AgentDeletionIntent).filter_by(thread_id=uuid.UUID(thread_id), user_id=owner.id).one()
            assert intent.status == "pending" and intent.purge_after == due_at
    finally:
        engine.dispose()


def test_real_pg_api_resumes_same_waiting_run_without_repeating_the_parse() -> None:
    """A public text reply resumes the same tenant-bound checkpoint, then permits a correction."""

    settings = _settings()
    test_url = validate_test_database_configuration(settings)
    subprocess.run([sys.executable, "scripts/run_initialized_app.py", "--prepare-only"], cwd=BACKEND_ROOT, env=os.environ.copy(), check=True)
    engine = create_engine(test_url)
    try:
        with Session(engine) as session:
            user, _auth_session, token = _create_user(session, label="clarification")
            # This older vertical test predates mandatory runtime admission. Configure
            # the isolated Fake-provider app explicitly, without bypassing admission.
            admin, _, _ = _create_user(session, label="weight-test-admin")
            admin.role = UserRole.ADMIN.value
            session.commit()
            AdminService(repository=SqlAlchemyAdminRepository(session), commit=session.commit, rollback=session.rollback).configure_runtime(
                actor_user_id=admin.id, command_key=f"weight-test-{uuid.uuid4()}",
                command=RuntimeConfigCommand(provider="deepseek", model_alias="deepseek-flash", enabled=True,
                    single_call_cap_usd="0.03", period_cap_usd="3", input_usd_per_m="0.2", output_usd_per_m="0.8",
                    reason="isolated fake-provider weight recovery test", confirm=True),
            )
            authentication = AuthenticationService(
                repository=SqlAlchemyAuthRepository(session), secret_key=SECRET,
                issuer="food-agent-api", audience="food-agent-h5", commit=session.commit, rollback=session.rollback,
            )
            application = create_app(settings)
            application.dependency_overrides[get_authentication_service] = lambda: authentication
            headers = {"Authorization": f"Bearer {token}"}
            with TestClient(application) as client:
                created = client.post("/api/v1/agent/threads", json={"input_text": "米饭"}, headers=headers)
                assert created.status_code == 201, created.text
                waiting = created.json()
                assert waiting["status"] == "waiting"
                assert len(waiting["report"]["questions"]) == 1
                thread_id = waiting["thread_id"]
                first_run = session.query(AgentRun).filter_by(thread_id=uuid.UUID(thread_id)).one()
                # Fresh text also passes the explicit-preference capture tool once.
                assert first_run.model_calls == 1 and first_run.tool_calls == 1

                item_id = waiting["report"]["questions"][0]["item_id"]
                for bad_weight in ("100kg", "100斤", "100ml", "0", "-1", "NaN"):
                    invalid = client.post(
                        f"/api/v1/agent/threads/{thread_id}/input",
                        json={"kind": "description", "text": json.dumps({"answers": {item_id: {"grams": bad_weight}}})}, headers=headers,
                    )
                    assert invalid.status_code == 422, invalid.text
                    assert invalid.json()["error"]["code"] == "INVALID_WEIGHT"
                    unchanged = client.get(f"/api/v1/agent/threads/{thread_id}", headers=headers).json()
                    assert unchanged == waiting

                # Other invalid answers can reach the graph: a no-op must remain waiting,
                # not become ANALYSIS_NOT_COMPLETED after Service prepares a resume.
                invalid_target = client.post(
                    f"/api/v1/agent/threads/{thread_id}/input",
                    json={"kind": "description", "text": '{"answers":{"unknown":{"grams":"100g"}}}'}, headers=headers,
                )
                assert invalid_target.status_code == 202
                assert invalid_target.json()["status"] == "waiting"

                resumed = client.post(
                    f"/api/v1/agent/threads/{thread_id}/input",
                    json={"kind": "description", "text": "0.1 kg"}, headers=headers,
                )
                assert resumed.status_code == 202, resumed.text
                snapshot = client.get(f"/api/v1/agent/threads/{thread_id}", headers=headers).json()
                assert snapshot["status"] == "completed"
                session.expire_all()
                same_run = session.query(AgentRun).filter_by(id=first_run.id).one()
                assert same_run.model_calls == 1 and same_run.tool_calls == 2

                for change in [{"name": "   "}, {"name": "米饭", "energy_kcal": "1"}]:
                    invalid = client.post(
                        f"/api/v1/agent/threads/{thread_id}/input", headers=headers,
                        json={"kind": "description", "text": json.dumps({"corrections": {"rice-1": change}})},
                    )
                    assert invalid.status_code == 422
                    assert invalid.json()["error"]["code"] == "INVALID_CORRECTION"
                    assert client.get(f"/api/v1/agent/threads/{thread_id}", headers=headers).json() == snapshot
                assert session.query(AgentRun).filter_by(thread_id=uuid.UUID(thread_id)).count() == 1

                correction = client.post(
                    f"/api/v1/agent/threads/{thread_id}/input",
                    json={"kind": "description", "text": '{"corrections":{"rice-1":{"grams":"3两"}}}'}, headers=headers,
                )
                assert correction.status_code == 202, correction.text
                assert correction.json()["status"] == "completed", correction.text
                corrected = client.get(f"/api/v1/agent/threads/{thread_id}", headers=headers).json()
                assert corrected["report"]["totals"]["energy_kcal"] == "195.0"
                latest = session.query(AgentRun).filter_by(thread_id=uuid.UUID(thread_id)).order_by(AgentRun.created_at.desc()).first()
                # A new run records the calculation but no additional inference.
                assert latest is not None and latest.model_calls == 0 and latest.tool_calls == 2
                assert latest.estimated_cost_usd == 0
                assert session.query(AgentRun).filter_by(user_id=user.id).count() == 2

                # Tiny portions round the displayed protein to zero. Saving this
                # portion must keep the original basis private and recoverable.
                small = client.post(
                    f"/api/v1/agent/threads/{thread_id}/input",
                    json={"kind": "description", "text": '{"corrections":{"rice-1":{"grams":"1"}}}'},
                    headers=headers,
                )
                assert small.status_code == 202
                review = client.get(f"/api/v1/agent/threads/{thread_id}", headers=headers)
                assert "original_serving" not in review.text
                assert review.json()["report"]["totals"]["protein_g"] == "0.0"
                saved = client.post("/api/v1/meal-records", headers=headers, json={
                    "thread_id": thread_id, "analysis_revision": review.json()["revision"],
                    "time_zone": "UTC", "command_key": "round-trip-across-confirmation",
                })
                assert saved.status_code == 201 and "original_serving" not in saved.text
                record = saved.json()
                restored = client.patch(f"/api/v1/meal-records/{record['id']}", headers=headers, json={
                    "consumed_at": record["consumed_at"], "time_zone": "UTC",
                    "items": [{"item_id": record["items"][0]["id"], "grams": "100"}],
                })
                assert restored.status_code == 200
                for key, value in snapshot["report"]["totals"].items():
                    assert Decimal(restored.json()[key]) == Decimal(value)
    finally:
        engine.dispose()


def test_reused_command_releases_locks_before_second_connection_claims(test_engine) -> None:
    from app.agent.repository import SqlAlchemyAgentRepository
    from app.agent.service import AgentService

    with Session(test_engine, expire_on_commit=False) as first:
        user, _, _ = _create_user(first, label="replay-lock")
        service = AgentService(repository=SqlAlchemyAgentRepository(first), commit=first.commit, rollback=first.rollback)
        thread = service.create_thread(user_id=user.id)
        args = dict(thread_id=thread.id, user_id=user.id, command_key="replay-lock", canonical_command={"kind": "description"})
        run = service.create_or_reuse_run(**args)
        assert service.create_or_reuse_run(**args).id == run.id
        with Session(test_engine) as second:
            second.execute(text("SET LOCAL lock_timeout = '500ms'"))
            assert SqlAlchemyAgentRepository(second).get_run_for_user(run_id=run.id, user_id=user.id, for_update=True) is not None
            assert SqlAlchemyAgentRepository(second).get_thread_for_user(thread_id=thread.id, user_id=user.id, for_update=True) is not None
            second.rollback()
