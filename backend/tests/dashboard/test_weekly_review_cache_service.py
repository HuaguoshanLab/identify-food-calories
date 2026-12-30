from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import uuid
from unittest.mock import Mock

import pytest

from app.dashboard.repository import DashboardDailyAggregate
from app.dashboard.ports import DashboardTimezone
from app.dashboard.schemas import DashboardNutritionTotals
from app.dashboard.service import WeeklyReviewService
from app.dashboard.weekly_review import WeeklyReviewRuntime
from app.dashboard.weekly_review_dto import WeeklyReviewCacheEntry
from app.dashboard.weekly_review_graph import WeeklyReviewGraphResult


class DailyRepository:
    def get_dashboard_timezone_for_user(self, *, user_id):
        del user_id
        return DashboardTimezone(time_zone="Asia/Shanghai")

    def get_daily_aggregates(self, *, user_id, start_date, end_date):
        return [
            DashboardDailyAggregate(
                consumed_local_date=start_date + timedelta(days=index), meal_count=2,
                totals=DashboardNutritionTotals(energy_kcal=Decimal("400"), protein_g=Decimal("20"), fat_g=Decimal("12.5"), carbohydrate_g=Decimal("45")),
            )
            for index in range(4)
        ]


class MemoryCache:
    def __init__(self) -> None:
        self.values = {}

    def claim_weekly_review(self, *, key, now, refresh):
        previous = self.values.get(key)
        if previous and not (refresh and previous.abstention_code == "PROVIDER_TRANSIENT_FAILURE"):
            return previous, False
        entry = WeeklyReviewCacheEntry(
            id=previous.id if previous else uuid.uuid4(), status="running", updated_at=now,
            result_digest=key.facts_digest,
        )
        self.values[key] = entry
        return entry, True

    def finalize_weekly_review(self, *, user_id, result_id, now, **updates):
        key = next(k for k, v in self.values.items() if v.id == result_id and k.user_id == user_id)
        assert self.values[key].status == "running"
        self.values[key] = replace(self.values[key], updated_at=now, **updates)


def _result(code="COMPLETED", suggestions=("eat consistently",)):
    return WeeklyReviewGraphResult(code, 1, {}, {}, suggestions)


def _service(cache, runner, **options):
    runtime = WeeklyReviewRuntime(version=options.pop("runtime_config_version", "runtime.v1"), run=runner)
    kwargs = dict(
        repository=DailyRepository(), cache_repository=cache, admit=lambda: runtime,
        now=lambda: datetime(2026, 9, 3, 9, tzinfo=UTC),
        commit=Mock(), rollback=Mock(),
    )
    return WeeklyReviewService(**(kwargs | options))


@pytest.mark.parametrize("version", ["prompt_version", "graph_version", "schema_version", "runtime_config_version"])
def test_cache_hit_has_zero_provider_calls_and_versions_change_key(version) -> None:
    runner = Mock(return_value=_result())
    cache = MemoryCache()
    user_id = uuid.uuid4()
    first = _service(cache, runner).get_public_weekly_review(user_id=user_id)
    second = _service(cache, runner).get_public_weekly_review(user_id=user_id, refresh=True)
    runner.assert_called_once()
    changed = _service(cache, runner, **{version: "v99"}).get_public_weekly_review(user_id=user_id)

    assert first == second == changed
    assert first.suggestions == ("eat consistently",)
    assert runner.call_count == 2
    original, modified = cache.values
    assert original != modified and getattr(modified, version) == "v99"
    assert {"user_id", "week_start", "facts_digest", "graph_version", "prompt_version",
            "schema_version", "runtime_config_version"} == set(original.model_dump())


def test_week_kind_and_user_are_part_of_cache_identity():
    cache = MemoryCache()
    runner = Mock(return_value=_result())
    user_id = uuid.uuid4()
    current = _service(cache, runner)
    current.get_public_weekly_review(user_id=user_id)
    current.get_public_weekly_review(user_id=uuid.uuid4())
    next_week = _service(cache, runner, now=lambda: datetime(2026, 9, 8, tzinfo=UTC))
    next_week.get_public_weekly_review(user_id=user_id, week_start=date(2026, 8, 31))
    key_a, key_b, completed = cache.values
    assert key_a.user_id != key_b.user_id and key_a.facts_digest == key_b.facts_digest
    assert key_a.week_start == completed.week_start and key_a.facts_digest != completed.facts_digest
    assert runner.call_count == 3


@pytest.mark.parametrize("outcome,expected", [
    (RuntimeError("private model error"), "outcome_unknown"),
    (_result("PROVIDER_OUTCOME_UNKNOWN"), "outcome_unknown"),
    (_result("WEEKLY_REVIEW_TIMEOUT"), "outcome_unknown"),
    (_result("WEEKLY_REVIEW_SAFETY_REJECTED"), "abstained"),
    (_result("PROVIDER_FAILURE"), "abstained"),
    (_result(suggestions=()), "abstained"),
    (_result(suggestions=("a" * 500,)), "abstained"),
])
def test_unsafe_or_uncertain_outcome_is_never_replayed(outcome, expected):
    cache = MemoryCache()
    runner = Mock(side_effect=[outcome])
    service = _service(cache, runner)
    user_id = uuid.uuid4()
    for refresh in (False, False, True):
        response = service.get_public_weekly_review(user_id=user_id, refresh=refresh)
        assert response.status == "safety_abstain" and not response.suggestions
    entry, = cache.values.values()
    assert entry.status == expected and entry.advice is None
    assert "private" not in str(entry)
    runner.assert_called_once()


def test_transient_failure_retries_only_on_refresh_and_preserves_the_key():
    cache = MemoryCache()
    runner = Mock(side_effect=[_result("PROVIDER_TRANSIENT_FAILURE"), _result()])
    service = _service(cache, runner)
    user_id = uuid.uuid4()
    for _ in range(2):
        assert service.get_public_weekly_review(user_id=user_id).status == "retryable_error"
    runner.assert_called_once()
    assert service.get_public_weekly_review(user_id=user_id, refresh=True).status == "success"
    assert len(cache.values) == 1 and runner.call_count == 2


def test_corrupt_payload_cannot_leak_or_trigger_another_request():
    cache = MemoryCache()
    runner = Mock(return_value=_result())
    service = _service(cache, runner)
    user_id = uuid.uuid4()
    service.get_public_weekly_review(user_id=user_id)
    key, = cache.values
    cache.values[key] = replace(cache.values[key], advice='["unexpected text"]')
    review = service.get_public_weekly_review(user_id=user_id, refresh=True)
    assert review.status == "safety_abstain" and review.suggestions == ()
    runner.assert_called_once()


def test_uncommitted_claim_never_calls_runner():
    cache = MemoryCache()
    runner = Mock()
    rollback = Mock()
    service = _service(cache, runner, commit=Mock(side_effect=RuntimeError("commit failed")), rollback=rollback)
    with pytest.raises(RuntimeError, match="commit failed"):
        service.get_public_weekly_review(user_id=uuid.uuid4())
    runner.assert_not_called()
    rollback.assert_called_once()


def test_public_composition_rejects_disabled_policy_before_claim_and_provider(monkeypatch):
    from app.admin.service import AdminService, RuntimeAdmissionDenied
    from app.dashboard import api

    from app.providers.reasoning.fake import FakeReasoningModelProvider

    class Repository(DailyRepository, MemoryCache):
        pass

    repository = Repository()
    session = Mock()
    admission = Mock(side_effect=RuntimeAdmissionDenied("private configuration detail"))
    factory = Mock(return_value=FakeReasoningModelProvider())
    monkeypatch.setattr(api, "SqlAlchemyDashboardRepository", lambda _session: repository)
    monkeypatch.setattr(AdminService, "admit_runtime_call", admission)
    monkeypatch.setattr(api, "create_reasoning_provider", factory)
    service = next(api.get_weekly_review_service(session))
    review = service.get_public_weekly_review(user_id=uuid.uuid4(), refresh=True)
    assert (review.coverage_days, review.meal_count) == (4, 8)
    assert review.status == "safety_abstain" and review.suggestions == ()
    assert "private" not in review.model_dump_json()
    factory.assert_not_called()
    admission.assert_called_once()
    assert not repository.values
    session.rollback.assert_called_once()
    session.commit.assert_not_called()
