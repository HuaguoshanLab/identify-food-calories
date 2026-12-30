from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
import uuid

import pytest

from app.dashboard.repository import DashboardDailyAggregate
from app.dashboard.ports import DashboardTimezone
from app.dashboard.schemas import DashboardNutritionTotals
from app.dashboard.service import (
    DashboardTimezonePreconditionError,
    WeeklyReviewService,
    WeeklyReviewWeekStartInvalid,
)


class FactsRepository:
    def __init__(self, rows: list[DashboardDailyAggregate], timezone: str | None = "Asia/Shanghai") -> None:
        self.rows = rows
        self.timezone = timezone
        self.aggregate_calls: list[tuple[date, date]] = []

    def get_daily_aggregates(self, *, user_id: uuid.UUID, start_date: date, end_date: date):
        self.aggregate_calls.append((start_date, end_date))
        return [row for row in self.rows if start_date <= row.consumed_local_date <= end_date]

    def get_dashboard_timezone_for_user(self, *, user_id: uuid.UUID) -> DashboardTimezone | None:
        del user_id
        return DashboardTimezone(time_zone=self.timezone) if self.timezone is not None else None


def _aggregate(day: date, count: int = 1) -> DashboardDailyAggregate:
    return DashboardDailyAggregate(
        consumed_local_date=day, meal_count=count,
        totals=DashboardNutritionTotals(energy_kcal=Decimal("500"), protein_g=Decimal("30"), fat_g=Decimal("15"), carbohydrate_g=Decimal("40")),
    )


def _review_service(repository, *, now, runner=None):
    def unexpected(*args):
        pytest.fail("insufficient or invalid facts must stop before model work and writes")

    return WeeklyReviewService(
        repository=repository, cache_repository=object(), admit=runner or unexpected,
        commit=unexpected, rollback=unexpected, now=now,
    )


def test_facts_use_monday_and_return_deterministic_insufficient_coverage() -> None:
    provider_calls = 0

    def provider():
        nonlocal provider_calls
        provider_calls += 1
        return "should never run"

    service = _review_service(
        repository=FactsRepository([_aggregate(date(2026, 8, 31), 2), _aggregate(date(2026, 9, 2), 2)]),
        runner=provider, now=lambda: datetime(2026, 9, 3, 9, tzinfo=UTC),
    )
    review = service.get_public_weekly_review(user_id=uuid.uuid4())

    assert review.week_start == date(2026, 8, 31)
    assert review.coverage_days == 2
    assert review.meal_count == 4
    assert review.status == "insufficient_coverage" and review.suggestions == ()
    assert provider_calls == 0


def test_weekly_facts_use_local_monday_across_dst_and_fail_closed_before_provider() -> None:
    instant = datetime(2026, 3, 9, 0, 30, tzinfo=UTC)
    shanghai_repository = FactsRepository([_aggregate(date(2026, 3, 9), 1)], "Asia/Shanghai")
    los_angeles_repository = FactsRepository([_aggregate(date(2026, 3, 8), 1)], "America/Los_Angeles")

    shanghai = _review_service(
        repository=shanghai_repository, now=lambda: instant
    ).get_public_weekly_review(user_id=uuid.uuid4())
    los_angeles = _review_service(
        repository=los_angeles_repository, now=lambda: instant
    ).get_public_weekly_review(user_id=uuid.uuid4())

    assert shanghai.week_start == date(2026, 3, 9)
    assert los_angeles.week_start == date(2026, 3, 2)

    for timezone in (None, "Mars/Olympus", "/invalid-timezone"):
        invalid = FactsRepository([], timezone)
        with pytest.raises(DashboardTimezonePreconditionError):
            _review_service(repository=invalid, now=lambda: instant).get_public_weekly_review(user_id=uuid.uuid4())
        assert invalid.aggregate_calls == []


def test_weekly_review_rejects_an_explicit_current_local_monday_but_allows_a_completed_week() -> None:
    instant = datetime(2026, 3, 9, 0, 30, tzinfo=UTC)
    repository = FactsRepository([], "Asia/Shanghai")
    service = _review_service(
        repository=repository,
        now=lambda: instant,
    )

    with pytest.raises(WeeklyReviewWeekStartInvalid):
        service.get_public_weekly_review(user_id=uuid.uuid4(), week_start=date(2026, 3, 9))

    completed = service.get_public_weekly_review(user_id=uuid.uuid4(), week_start=date(2026, 3, 2))

    assert completed.week_start == date(2026, 3, 2)
