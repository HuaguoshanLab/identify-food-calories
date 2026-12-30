from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy.exc import IntegrityError, NoResultFound

from app.auth.models import User, UserRole
from app.dashboard.models import WeeklyReviewResult
from app.dashboard.ports import DashboardTimezone
from app.dashboard.repository import DashboardDailyAggregate, SqlAlchemyDashboardRepository
from app.dashboard.schemas import DashboardNutritionTotals
from app.dashboard.service import WeeklyReviewService
from app.dashboard.weekly_review import WeeklyReviewRuntime
from app.dashboard.weekly_review_dto import WeeklyReviewCacheKey
from app.dashboard.weekly_review_graph import WeeklyReviewGraphResult


pytestmark = pytest.mark.skipif(
    __import__("os").environ.get("APP_ENV") != "test",
    reason="requires the guarded PostgreSQL test environment",
)


def test_cache_key_is_value_object_and_does_not_store_review_payload() -> None:
    key = WeeklyReviewCacheKey(
        user_id=uuid.uuid4(), week_start=date(2026, 8, 31), facts_digest="a" * 64,
        graph_version="weekly-review-graph-v1", prompt_version="weekly-review-prompt-v1",
        schema_version="weekly-review-schema-v1", runtime_config_version="weekly-review-runtime-v1",
    )
    assert "prompt" not in key.model_dump(exclude={"prompt_version"})
    assert "facts" not in key.model_dump(exclude={"facts_digest"})


def test_postgres_enforces_one_safe_result_per_full_versioned_key(db_session) -> None:
    now = datetime(2026, 9, 2, tzinfo=UTC)
    user = User(id=uuid.uuid4(), email=f"weekly-review-{uuid.uuid4().hex}@example.test", password_hash="digest", role=UserRole.USER.value, is_active=True, email_verified_at=now, created_at=now, updated_at=now)
    db_session.add(user)
    db_session.flush()
    key = WeeklyReviewCacheKey(user_id=user.id, week_start=date(2026, 8, 31), facts_digest="a" * 64, graph_version="weekly-review-graph-v1", prompt_version="weekly-review-prompt-v1", schema_version="weekly-review-schema-v1", runtime_config_version="weekly-review-runtime-v1")
    repository = SqlAlchemyDashboardRepository(db_session)
    saved, owned = repository.claim_weekly_review(key=key, now=now, refresh=False)
    assert owned and saved.status == "running"
    assert repository.claim_weekly_review(key=key, now=now, refresh=True) == (saved, False)
    success = dict(result_id=saved.id, status="completed", advice="keep logging meals",
                   abstention_code=None, result_digest="b" * 64, now=now)
    with pytest.raises(NoResultFound):
        repository.finalize_weekly_review(user_id=uuid.uuid4(), **success)
    repository.finalize_weekly_review(user_id=user.id, **success)
    completed, owned = repository.claim_weekly_review(key=key, now=now, refresh=True)
    assert not owned and completed.id == saved.id
    assert completed.status == "completed" and completed.advice == "keep logging meals"
    with pytest.raises(NoResultFound):
        repository.finalize_weekly_review(user_id=user.id, **success)
    db_session.add(WeeklyReviewResult(user_id=user.id, week_start=key.week_start, facts_digest=key.facts_digest, graph_version=key.graph_version, prompt_version=key.prompt_version, schema_version=key.schema_version, runtime_config_version=key.runtime_config_version, status="completed", advice="duplicate", abstention_code=None, result_digest="c" * 64, agent_run_id=None, created_at=now, updated_at=now))
    with pytest.raises(IntegrityError):
        db_session.flush()


@pytest.mark.parametrize("status,reason,retry", [
    ("outcome_unknown", None, False),
    ("abstained", "SAFETY_ABSTAIN", False),
    ("abstained", "PROVIDER_TRANSIENT_FAILURE", True),
])
def test_only_explicit_refresh_reclaims_transient_failure(db_session, status, reason, retry):
    now = datetime(2026, 9, 2, tzinfo=UTC)
    user = User(id=uuid.uuid4(), email=f"review-{uuid.uuid4().hex}@example.test", password_hash="digest",
                role=UserRole.USER.value, is_active=True, created_at=now, updated_at=now)
    db_session.add(user)
    db_session.flush()
    key = WeeklyReviewCacheKey(user_id=user.id, week_start=date(2026, 8, 31), facts_digest="a" * 64,
                               graph_version="g", prompt_version="p", schema_version="s", runtime_config_version="r")
    repository = SqlAlchemyDashboardRepository(db_session)
    row, owned = repository.claim_weekly_review(key=key, now=now, refresh=False)
    assert owned
    repository.finalize_weekly_review(user_id=user.id, result_id=row.id, status=status, now=now,
                                      advice=None, abstention_code=reason, result_digest=key.facts_digest)
    existing, owned = repository.claim_weekly_review(key=key, now=now, refresh=False)
    assert not owned and existing.status == status and existing.abstention_code == reason
    refreshed, owned = repository.claim_weekly_review(key=key, now=now, refresh=True)
    assert owned is retry and refreshed.id == row.id
    assert refreshed.status == ("running" if retry else status)
    assert repository.claim_weekly_review(key=key, now=now, refresh=True) == (refreshed, False)


def test_failed_final_commit_preserves_claim_and_never_repeats_a_completed_call(db_session):
    now = datetime(2026, 9, 4, tzinfo=UTC)
    user_id = uuid.uuid4()
    db_session.add(User(id=user_id, email=f"claim-{user_id}@example.test", password_hash="digest",
                        role=UserRole.USER.value, is_active=True, created_at=now, updated_at=now))
    facts = Mock()
    facts.get_dashboard_timezone_for_user.return_value = DashboardTimezone(time_zone="UTC")
    facts.get_daily_aggregates.return_value = [
        DashboardDailyAggregate(
            consumed_local_date=date(2026, 8, 31) + timedelta(days=offset), meal_count=2,
            totals=DashboardNutritionTotals(energy_kcal=800, protein_g=40, fat_g=20, carbohydrate_g=115),
        )
        for offset in range(4)
    ]
    runner = Mock(return_value=WeeklyReviewGraphResult("COMPLETED", 1, {}, {}, ("keep logging meals",)))
    runtime = WeeklyReviewRuntime(version="test", run=runner)
    commits = 0

    def commit():
        nonlocal commits
        commits += 1
        if commits == 2:
            raise RuntimeError("interrupted after provider response")
        db_session.commit()

    service = WeeklyReviewService(
        repository=facts, cache_repository=SqlAlchemyDashboardRepository(db_session),
        admit=lambda: runtime, commit=commit, rollback=db_session.rollback, now=lambda: now,
    )
    with pytest.raises(RuntimeError, match="interrupted after provider response"):
        service.get_public_weekly_review(user_id=user_id)
    assert service.get_public_weekly_review(user_id=user_id, refresh=True).status == "retryable_error"
    now += timedelta(minutes=1)
    for refresh in (False, True):
        response = service.get_public_weekly_review(user_id=user_id, refresh=refresh)
        assert response.status == "safety_abstain" and not response.suggestions
    runner.assert_called_once()
