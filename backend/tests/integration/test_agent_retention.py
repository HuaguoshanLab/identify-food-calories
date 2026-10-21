"""Real PostgreSQL proof for D-18's lifespan-owned retention scheduler."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.agent.supervisor import PostgresLeaseSupervisor
from app.agent.retention import _RETENTION_ADVISORY_LOCK_KEY
from app.agent.service import AgentService, RetentionPolicy
from app.agent.repository import SqlAlchemyAgentRepository
from app.agent.models import AgentThread
from app.auth.api import get_authentication_service
from app.auth.models import AuthSession, User, UserRole
from app.auth.repository import SqlAlchemyAuthRepository
from app.auth.security import issue_access_token
from app.auth.service import AuthenticationService
from app.core.config import Settings, validate_test_database_configuration
from app.main import PersistedAgentRuntimeFactory, create_app
from app.memory.providers import FakeMemoryProvider
from app.memory.repository import SqlAlchemyMemoryLedgerRepository
from app.memory.service import MemoryService


BACKEND_ROOT = Path(__file__).resolve().parents[2]
SECRET = "agent-retention-test-secret-with-at-least-forty-eight-bytes"


@dataclass
class FakeClock:
    value: datetime

    def now(self) -> datetime:
        return self.value

    def set(self, value: datetime) -> None:
        self.value = value


def _settings() -> Settings:
    return Settings(
        app_env="test",
        database_url="postgresql+psycopg://postgres:postgres@localhost:5432/food_agent_dev",
        test_database_url="postgresql+psycopg://postgres:postgres@localhost:55432/food_agent_test",
        secret_key=SECRET,
        retention_checkpoint_event_days=7,
        retention_audit_days=30,
        retention_deletion_sla_hours=24,
        retention_poll_interval_seconds=300,
        _env_file=None,
    )


def _create_user(session: Session, *, label: str) -> tuple[User, str]:
    from tests.integration.test_meal_records import _enable_test_runtime_config
    _enable_test_runtime_config(session)
    now = datetime.now(UTC)
    user = User(
        id=uuid.uuid4(),
        email=f"agent-retention-{label}-{uuid.uuid4().hex}@example.test",
        password_hash="argon2id-digest",
        role=UserRole.USER.value,
        is_active=True,
        email_verified_at=now,
        created_at=now,
        updated_at=now,
    )
    auth_session = AuthSession(
        id=uuid.uuid4(),
        user_id=user.id,
        family_id=uuid.uuid4(),
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(days=30),
    )
    session.add_all([user, auth_session])
    session.commit()
    token, _ = issue_access_token(
        secret_key=SECRET,
        user_id=user.id,
        role=UserRole.USER.value,
        issuer="food-agent-api",
        audience="food-agent-h5",
        issued_at=now,
        session_id=auth_session.id,
    )
    return user, token


def _wait_for_automatic_sweep(client: TestClient, worker: object, *, after: int) -> int:
    """Wait for the lifespan task; this deliberately does not call a cleanup API."""

    async def wait_after_clock_change() -> int:
        # The first completion may belong to a sweep that sampled the old clock.
        # Fence it, then wake another automatic sweep under the current clock.
        completed = await worker.wait_for_sweep(after=after)
        worker.wake()
        return await worker.wait_for_sweep(after=completed)

    return client.portal.call(wait_after_clock_change)  # type: ignore[no-any-return,union-attr]


def test_lifespan_retention_enforces_exact_boundaries_and_tenant_isolation() -> None:
    """No direct cleanup call: FastAPI owns worker start, wake and durable retention work."""

    if os.environ.get("APP_ENV") != "test":
        return
    settings = _settings()
    test_url = validate_test_database_configuration(settings)
    subprocess.run(
        [sys.executable, "scripts/run_initialized_app.py", "--prepare-only"],
        cwd=BACKEND_ROOT,
        env=os.environ.copy(),
        check=True,
    )
    engine = create_engine(test_url)
    try:
        with Session(engine) as session:
            owner, owner_token = _create_user(session, label="owner")
            other, other_token = _create_user(session, label="other")
            authentication = AuthenticationService(
                repository=SqlAlchemyAuthRepository(session),
                secret_key=SECRET,
                issuer="food-agent-api",
                audience="food-agent-h5",
                commit=session.commit,
                rollback=session.rollback,
            )
            clock = FakeClock(datetime.now(UTC))
            application = create_app(
                settings,
                runtime_factory=PersistedAgentRuntimeFactory(settings, retention_now=clock.now),
            )
            application.dependency_overrides[get_authentication_service] = lambda: authentication
            with TestClient(application) as client:
                owner_headers = {"Authorization": f"Bearer {owner_token}"}
                other_headers = {"Authorization": f"Bearer {other_token}"}
                owner_created = client.post(
                    "/api/v1/agent/threads",
                    json={"input_text": "米饭 100 克"},
                    headers=owner_headers,
                )
                other_created = client.post(
                    "/api/v1/agent/threads",
                    json={"input_text": "米饭 100 克"},
                    headers=other_headers,
                )
                assert owner_created.status_code == 201, owner_created.text
                assert other_created.status_code == 201, other_created.text
                owner_thread = uuid.UUID(owner_created.json()["thread_id"])
                other_thread = uuid.UUID(other_created.json()["thread_id"])
                worker = cast_worker(application)

                deletion = client.delete(
                    f"/api/v1/agent/threads/{owner_thread}", headers=owner_headers
                )
                assert deletion.status_code == 202, deletion.text
                requested_at, purge_after = session.execute(
                    text(
                        "SELECT requested_at, purge_after FROM agent_deletion_intents "
                        "WHERE thread_id = :thread_id AND user_id = :user_id"
                    ),
                    {"thread_id": owner_thread, "user_id": owner.id},
                ).one()
                assert purge_after == requested_at + timedelta(hours=24, minutes=-5)
                # Before due_at no automatic cycle may remove the user-owned namespace.
                clock.set(purge_after - timedelta(microseconds=1))
                before_due = worker.completed_sweeps
                worker.wake()
                _wait_for_automatic_sweep(client, worker, after=before_due)
                assert session.execute(
                    text("SELECT count(*) FROM agent_threads WHERE id = :thread_id"),
                    {"thread_id": owner_thread},
                ).scalar_one() == 1

                clock.set(purge_after)
                at_due = worker.completed_sweeps
                worker.wake()
                _wait_for_automatic_sweep(client, worker, after=at_due)
                session.expire_all()
                assert session.execute(
                    text("SELECT count(*) FROM agent_threads WHERE id = :thread_id"),
                    {"thread_id": owner_thread},
                ).scalar_one() == 0
                for checkpoint_table in (
                    "checkpoints",
                    "checkpoint_blobs",
                    "checkpoint_writes",
                ):
                    assert session.execute(
                        text(
                            f"SELECT count(*) FROM {checkpoint_table} "  # noqa: S608 - fixed allowlist
                            "WHERE thread_id = :thread_id"
                        ),
                        {"thread_id": str(owner_thread)},
                    ).scalar_one() == 0
                # A second tenant must remain completely untouched by the owner's cascade.
                assert session.execute(
                    text("SELECT count(*) FROM agent_threads WHERE id = :thread_id AND user_id = :user_id"),
                    {"thread_id": other_thread, "user_id": other.id},
                ).scalar_one() == 1
                assert session.execute(
                    text("SELECT count(*) FROM checkpoints WHERE thread_id = :thread_id"),
                    {"thread_id": str(other_thread)},
                ).scalar_one() > 0

                async def load_other_checkpoint():
                    return await application.state.agent_runtime.checkpointer.aget_tuple(
                        {"configurable": {"thread_id": str(other_thread)}}
                    )

                other_checkpoint = client.portal.call(load_other_checkpoint)
                assert other_checkpoint is not None
                checkpoint_state = other_checkpoint.checkpoint["channel_values"]["state"]
                assert uuid.UUID(str(checkpoint_state["thread_id"])) == other_thread

                activity = clock.now()
                session.execute(
                    text("UPDATE agent_threads SET last_activity_at = :activity WHERE id = :thread_id"),
                    {"activity": activity, "thread_id": other_thread},
                )
                session.commit()
                clock.set(activity + timedelta(days=7) - timedelta(microseconds=1))
                before_checkpoint_boundary = worker.completed_sweeps
                worker.wake()
                _wait_for_automatic_sweep(client, worker, after=before_checkpoint_boundary)
                assert session.execute(
                    text("SELECT count(*) FROM agent_events WHERE thread_id = :thread_id"),
                    {"thread_id": other_thread},
                ).scalar_one() > 0

                clock.set(activity + timedelta(days=7))
                at_checkpoint_boundary = worker.completed_sweeps
                worker.wake()
                _wait_for_automatic_sweep(client, worker, after=at_checkpoint_boundary)
                assert session.execute(
                    text("SELECT count(*) FROM agent_events WHERE thread_id = :thread_id"),
                    {"thread_id": other_thread},
                ).scalar_one() == 0
                assert session.execute(
                    text("SELECT count(*) FROM checkpoints WHERE thread_id = :thread_id"),
                    {"thread_id": str(other_thread)},
                ).scalar_one() == 0

                # A fresh service models another worker/process: cleanup completion must
                # survive restart and cannot be inferred from in-memory scheduler state.
                with Session(engine) as observer:
                    policy = RetentionPolicy(7, 30, timedelta(hours=23, minutes=55), timedelta(minutes=5))
                    after_cleanup = AgentService(
                        repository=SqlAlchemyAgentRepository(observer), now=clock.now,
                    ).retention_sweep(policy=policy)
                    assert after_cleanup.inactive_threads == ()
                    assert after_cleanup.next_eligible_at is None or after_cleanup.next_eligible_at > clock.now()

                run_id = session.execute(
                    text("SELECT id FROM agent_runs WHERE thread_id = :thread_id"),
                    {"thread_id": other_thread},
                ).scalar_one()
                updated_at = clock.now()
                session.execute(
                    text("UPDATE agent_runs SET updated_at = :updated_at WHERE id = :run_id"),
                    {"updated_at": updated_at, "run_id": run_id},
                )
                session.commit()
                clock.set(updated_at + timedelta(days=30) - timedelta(microseconds=1))
                before_audit_boundary = worker.completed_sweeps
                worker.wake()
                _wait_for_automatic_sweep(client, worker, after=before_audit_boundary)
                assert session.execute(
                    text("SELECT count(*) FROM agent_runs WHERE id = :run_id"),
                    {"run_id": run_id},
                ).scalar_one() == 1

                clock.set(updated_at + timedelta(days=30))
                at_audit_boundary = worker.completed_sweeps
                worker.wake()
                _wait_for_automatic_sweep(client, worker, after=at_audit_boundary)
                assert session.execute(
                    text("SELECT count(*) FROM agent_runs WHERE id = :run_id"),
                    {"run_id": run_id},
                ).scalar_one() == 0
    finally:
        engine.dispose()


def cast_worker(application: object):
    runtime = application.state.agent_runtime
    supervisor = runtime.supervisor
    assert isinstance(supervisor, PostgresLeaseSupervisor)
    worker = supervisor.retention_worker
    assert worker is not None
    return worker


def test_checkpoint_cleanup_completion_survives_restart_and_new_activity_reenables_retention() -> None:
    if os.environ.get("APP_ENV") != "test":
        return
    settings = _settings()
    subprocess.run(
        [sys.executable, "scripts/run_initialized_app.py", "--prepare-only"],
        cwd=BACKEND_ROOT, env=os.environ.copy(), check=True,
    )
    engine = create_engine(validate_test_database_configuration(settings))
    now = datetime.now(UTC)
    old = now - timedelta(days=7)
    policy = RetentionPolicy(7, 30, timedelta(hours=23, minutes=55), timedelta(minutes=5))
    try:
        with Session(engine) as session:
            owner, _ = _create_user(session, label="cleanup-owner")
            other, _ = _create_user(session, label="cleanup-other")
            thread = AgentThread(
                id=uuid.uuid4(), user_id=owner.id, status="completed", revision=3,
                created_at=old, last_activity_at=old,
            )
            session.add(thread)
            session.commit()
            thread_id, owner_id, other_id = thread.id, owner.id, other.id

        def select_sweep():
            with Session(engine) as session:
                return AgentService(repository=SqlAlchemyAgentRepository(session), now=lambda: now).retention_sweep(policy=policy)

        # Empty events are not evidence of completion: a crashed execution can still
        # have checkpoint state. A migrated NULL marker must remain eligible once.
        assert select_sweep().inactive_threads == ((thread_id, owner_id, 3),)
        with Session(engine) as session:
            service = AgentService(
                repository=SqlAlchemyAgentRepository(session), now=lambda: now,
                commit=session.commit, rollback=session.rollback,
            )
            assert not service.prepare_checkpoint_cleanup(thread_id=thread_id, user_id=other_id, revision=3, cutoff=old)
            assert not service.prepare_checkpoint_cleanup(thread_id=thread_id, user_id=owner_id, revision=2, cutoff=old)
            assert service.prepare_checkpoint_cleanup(thread_id=thread_id, user_id=owner_id, revision=3, cutoff=old)
            # The worker calls this only after saver deletion succeeds.
            assert service.purge_expired_thread_events(thread_id=thread_id, user_id=owner_id, revision=3) == 0
        assert select_sweep().inactive_threads == ()
        assert select_sweep().next_eligible_at is None

        # Revision admission is the existing new-command contract; cleanup must not
        # modify last_activity_at to manufacture a new retention period.
        with Session(engine) as session:
            thread = session.get(AgentThread, thread_id)
            assert thread is not None
            assert thread.last_activity_at == old
            assert thread.checkpoint_cleared_revision == 3
            thread.revision = 4
            thread.last_activity_at = now
            session.commit()
        assert select_sweep().inactive_threads == ()
        assert select_sweep().next_eligible_at == now + timedelta(days=7)
        now += timedelta(days=7)
        assert select_sweep().inactive_threads == ((thread_id, owner_id, 4),)
        for action, target in (("downgrade", "0032"), ("upgrade", "head")):
            subprocess.run(
                [sys.executable, "-m", "alembic", action, target],
                cwd=BACKEND_ROOT, env=os.environ.copy(), check=True,
            )
        with Session(engine) as session:
            thread = session.get(AgentThread, thread_id)
            assert thread is not None and thread.revision == 4
            assert thread.last_activity_at == now - timedelta(days=7)
            assert thread.checkpoint_cleared_revision is None
    finally:
        engine.dispose()


def test_audit_cleanup_keeps_business_references_and_only_schedules_prunable_runs() -> None:
    from app.dashboard.models import WeeklyReviewResult
    from app.planning.models import PlanningCompletionProjection, PlanningProfile
    from app.records.models import MealRecord

    if os.environ.get("APP_ENV") != "test":
        return
    settings = _settings()
    subprocess.run(
        [sys.executable, "scripts/run_initialized_app.py", "--prepare-only"],
        cwd=BACKEND_ROOT, env=os.environ.copy(), check=True,
    )
    engine = create_engine(validate_test_database_configuration(settings))
    now = datetime.now(UTC)
    old = now - timedelta(days=31)
    try:
        with Session(engine) as session:
            owner, _ = _create_user(session, label="audit-refs")
            repo = SqlAlchemyAgentRepository(session)
            service = AgentService(repository=repo, now=lambda: old, commit=session.commit)
            runs = []
            for index in range(5):
                thread = service.create_thread(user_id=owner.id)
                runs.append(service.create_or_reuse_run(
                    thread_id=thread.id, user_id=owner.id, command_key=f"audit-{index}",
                    canonical_command={"kind": "synthetic-test"},
                ))
            # Different source/analysis references must both pin their parent run.
            meal = MealRecord(
                id=uuid.uuid4(), user_id=owner.id, source_run_id=runs[0].id,
                agent_thread_id=runs[0].thread_id, agent_run_id=runs[1].id,
                command_key="audit-refs-meal", consumed_at=old, created_at=old, updated_at=old,
                nutrition_catalog_version="test", calculation_version="test",
                energy_kcal=130, protein_g=3, fat_g=1, carbohydrate_g=28,
                deleted_at=old,  # A soft delete does not release the RESTRICT FK.
            )
            profile = PlanningProfile(
                id=uuid.uuid4(), user_id=owner.id, height_cm=170, weight_kg=65, age_years=30,
                formula_variant="mifflin_st_jeor_female", activity_level="moderate",
                goal="maintain", goal_speed="maintain", target_policy_version="test",
                formula_version="test", revision=1, created_at=old, updated_at=old,
            )
            session.add_all([meal, profile])
            session.flush()
            projection = PlanningCompletionProjection(
                id=uuid.uuid4(), user_id=owner.id, profile_id=profile.id, profile_revision=1,
                completed_thread_id=runs[2].thread_id, completed_run_id=runs[2].id,
                target_version="test", completed_at=old,
                energy_kcal_lower=1, energy_kcal_upper=2, protein_g_lower=1, protein_g_upper=2,
                fat_g_lower=1, fat_g_upper=2, carbohydrate_g_lower=1, carbohydrate_g_upper=2,
            )
            review = WeeklyReviewResult(
                id=uuid.uuid4(), user_id=owner.id, week_start=old.date(), facts_digest="a" * 64,
                graph_version="test", prompt_version="test", schema_version="test",
                runtime_config_version="test", status="abstained", abstention_code="TEST",
                result_digest="b" * 64, agent_run_id=runs[3].id, created_at=old, updated_at=old,
            )
            session.add_all([projection, review])
            session.commit()
            assert [run.id for run in repo.list_runs_updated_before(cutoff=now)] == [runs[4].id]
            assert repo.earliest_run_updated_at() == old
            for run in runs[:4]:
                assert not service.purge_expired_run(run_id=run.id, user_id=owner.id)
            assert service.purge_expired_run(run_id=runs[4].id, user_id=owner.id)
            assert repo.list_runs_updated_before(cutoff=now) == []
            assert repo.earliest_run_updated_at() is None
            for retained in (meal, projection, review):
                assert session.get(type(retained), retained.id) is not None
    finally:
        engine.dispose()


def test_postgres_retention_lease_allows_one_worker_and_recovers_after_connection_loss() -> None:
    """A database lease, unlike an in-memory lock, survives multi-worker deployment safely."""

    if os.environ.get("APP_ENV") != "test":
        return
    test_url = validate_test_database_configuration(_settings())
    subprocess.run(
        [sys.executable, "scripts/run_initialized_app.py", "--prepare-only"],
        cwd=BACKEND_ROOT,
        env=os.environ.copy(),
        check=True,
    )
    first_engine = create_engine(test_url)
    second_engine = create_engine(test_url)
    first = Session(first_engine)
    second = Session(second_engine)
    try:
        assert first.scalar(
            text("SELECT pg_try_advisory_lock(:lock_key)"),
            {"lock_key": _RETENTION_ADVISORY_LOCK_KEY},
        ) is True
        assert second.scalar(
            text("SELECT pg_try_advisory_lock(:lock_key)"),
            {"lock_key": _RETENTION_ADVISORY_LOCK_KEY},
        ) is False
        # Closing the first worker's DB connection models a process crash: PostgreSQL releases
        # its session advisory locks, so another worker can resume without a manual repair.
        first.close()
        first_engine.dispose()
        assert second.scalar(
            text("SELECT pg_try_advisory_lock(:lock_key)"),
            {"lock_key": _RETENTION_ADVISORY_LOCK_KEY},
        ) is True
    finally:
        first.close()
        second.close()
        first_engine.dispose()
        second_engine.dispose()


def test_postgres_provisioning_windows_keep_delete_final() -> None:
    """The worker's claim/recheck/bind transactions make delete win in every external-I/O window."""

    if os.environ.get("APP_ENV") != "test":
        return
    settings = _settings()
    test_url = validate_test_database_configuration(settings)
    subprocess.run(
        [sys.executable, "scripts/run_initialized_app.py", "--prepare-only"],
        cwd=BACKEND_ROOT,
        env=os.environ.copy(),
        check=True,
    )
    engine = create_engine(test_url)
    provider = FakeMemoryProvider()
    now = datetime.now(UTC)

    def service(session: Session) -> MemoryService:
        return MemoryService(
            repository=SqlAlchemyMemoryLedgerRepository(session),
            provider=provider,
            now=lambda: now,
            commit=session.commit,
            rollback=session.rollback,
            retry_backoff_seconds=1,
        )

    try:
        with Session(engine) as creator:
            user = User(
                id=uuid.uuid4(),
                email=f"memory-race-{uuid.uuid4().hex}@example.test",
                password_hash="argon2id-digest",
                role=UserRole.USER.value,
                is_active=True,
                email_verified_at=now,
                created_at=now,
                updated_at=now,
            )
            creator.add(user)
            creator.commit()
            before_claim = service(creator).create_direct(
                user_id=user.id, category="avoidance", canonical_text="不吃辣"
            )
            service(creator).delete_memory(memory_id=before_claim.id, user_id=user.id)
            assert service(creator).process_due_provisioning() == (0, 0)
            assert provider.direct_records == {}

            claimed = service(creator).create_direct(
                user_id=user.id, category="avoidance", canonical_text="不吃花生"
            )
            intent = SqlAlchemyMemoryLedgerRepository(creator).claim_due_provisioning(
                due_at=now, now=now
            )
            assert intent is not None
            provision, _previous = intent
            creator.commit()
            with Session(engine) as deleter:
                service(deleter).delete_memory(memory_id=claimed.id, user_id=user.id)
            assert SqlAlchemyMemoryLedgerRepository(creator).recheck_claimed_provision(
                provision_id=provision.id, user_id=user.id, now=now
            ) is None
            creator.commit()
            assert provider.direct_records == {}

            post_create = service(creator).create_direct(
                user_id=user.id, category="avoidance", canonical_text="不吃香菜"
            )
            intent = SqlAlchemyMemoryLedgerRepository(creator).claim_due_provisioning(
                due_at=now, now=now
            )
            assert intent is not None
            provision, _previous = intent
            creator.commit()
            locked = SqlAlchemyMemoryLedgerRepository(creator).recheck_claimed_provision(
                provision_id=provision.id, user_id=user.id, now=now
            )
            assert locked is not None
            ledger, provision = locked
            creator.commit()
            external_id = provider.create_direct(
                user_id=user.id,
                category=ledger.category,
                canonical_text=ledger.canonical_text,
                request_key=provision.request_key,
            )
            with Session(engine) as deleter:
                service(deleter).delete_memory(memory_id=post_create.id, user_id=user.id)
            assert SqlAlchemyMemoryLedgerRepository(creator).bind_provision_or_schedule_deletion(
                provision_id=provision.id,
                user_id=user.id,
                external_id=external_id,
                now=now,
            ) is False
            creator.commit()
            # The claim-window delete is an intentional no-op cleanup; the post-create delete
            # reopens its own intent and removes the actual remote record in the same sweep.
            assert service(creator).process_due_deletions() == (2, 0)
            assert service(creator).list_memories(user_id=user.id) == []
            assert provider.direct_records == {}
    finally:
        engine.dispose()
