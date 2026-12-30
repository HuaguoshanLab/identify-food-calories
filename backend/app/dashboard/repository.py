"""Tenant-filtered SQL projections for persisted meal snapshots."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, cast

from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session

from app.dashboard.models import WeeklyReviewResult
from app.dashboard.ports import DashboardTimezone
from app.dashboard.schemas import DashboardHistoryCursor, DashboardHistoryRecord, DashboardNutritionTotals
from app.dashboard.weekly_review_dto import WeeklyReviewCacheEntry, WeeklyReviewCacheKey
from app.records.models import DashboardTimezonePreference, MealRecord, MealRecordItem


@dataclass(frozen=True)
class DashboardDailyAggregate:
    consumed_local_date: date
    totals: DashboardNutritionTotals
    meal_count: int


class SqlAlchemyDashboardRepository:
    """Every aggregate starts with tenant, active-row, and persisted-local-date predicates."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_dashboard_timezone_for_user(self, *, user_id: uuid.UUID) -> DashboardTimezone | None:
        """Read the one-time records-owned preference without inferring a fallback."""
        time_zone = self._session.scalar(
            select(DashboardTimezonePreference.time_zone).where(
                DashboardTimezonePreference.user_id == user_id
            )
        )
        return DashboardTimezone(time_zone=time_zone) if time_zone is not None else None

    def get_daily_aggregates(
        self, *, user_id: uuid.UUID, start_date: date, end_date: date
    ) -> list[DashboardDailyAggregate]:
        statement = (
            select(
                MealRecord.consumed_local_date,
                func.sum(MealRecord.energy_kcal),
                func.sum(MealRecord.protein_g),
                func.sum(MealRecord.fat_g),
                func.sum(MealRecord.carbohydrate_g),
                func.count(MealRecord.id),
            )
            .where(
                MealRecord.user_id == user_id,
                MealRecord.deleted_at.is_(None),
                MealRecord.consumed_local_date.is_not(None),
                MealRecord.consumed_local_date.between(start_date, end_date),
            )
            .group_by(MealRecord.consumed_local_date)
            .order_by(MealRecord.consumed_local_date.asc())
        )
        return [
            DashboardDailyAggregate(
                consumed_local_date=local_date,
                totals=DashboardNutritionTotals(
                    energy_kcal=Decimal(energy_kcal), protein_g=Decimal(protein_g), fat_g=Decimal(fat_g), carbohydrate_g=Decimal(carbohydrate_g)
                ),
                meal_count=int(meal_count),
            )
            for local_date, energy_kcal, protein_g, fat_g, carbohydrate_g, meal_count in self._session.execute(statement)
        ]

    def get_history_page(
        self, *, user_id: uuid.UUID, cursor: DashboardHistoryCursor | None, limit: int
    ) -> list[DashboardHistoryRecord]:
        statement = self._active_local_record_statement(user_id=user_id)
        if cursor is not None:
            statement = statement.where(
                or_(
                    MealRecord.consumed_local_date < cursor.consumed_local_date,
                    and_(
                        MealRecord.consumed_local_date == cursor.consumed_local_date,
                        MealRecord.consumed_at < cursor.consumed_at,
                    ),
                    and_(
                        MealRecord.consumed_local_date == cursor.consumed_local_date,
                        MealRecord.consumed_at == cursor.consumed_at,
                        MealRecord.id < cursor.record_id,
                    ),
                )
            )
        rows = self._session.execute(statement.order_by(
            MealRecord.consumed_local_date.desc(), MealRecord.consumed_at.desc(), MealRecord.id.desc()
        ).limit(limit))
        # The SQL predicate excludes NULL local dates, so this narrowed view is safe for cursor construction.
        return [cast(DashboardHistoryRecord, row) for row in rows]

    def claim_weekly_review(
        self, *, key: WeeklyReviewCacheKey, now: datetime, refresh: bool
    ) -> tuple[WeeklyReviewCacheEntry, bool]:
        """Serialize even the first insert. The service commits before calling the provider."""
        lock_key = ":".join(str(value) for value in key.model_dump(mode="json").values())
        self._session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"), {"lock_key": lock_key})
        row = self._session.scalar(
            select(WeeklyReviewResult).filter_by(**key.model_dump()).with_for_update()
        )
        owns_claim = False
        if row is None:
            row = WeeklyReviewResult(
                **key.model_dump(), status="running", result_digest=key.facts_digest,
                created_at=now, updated_at=now,
            )
            self._session.add(row)
            owns_claim = True
        elif refresh and row.status == "abstained" and row.abstention_code == "PROVIDER_TRANSIENT_FAILURE":
            row.status = "running"
            row.abstention_code = None
            row.updated_at = now
            owns_claim = True

        self._session.flush()
        return WeeklyReviewCacheEntry(
            id=row.id, status=row.status, updated_at=row.updated_at,
            result_digest=row.result_digest, advice=row.advice, abstention_code=row.abstention_code,
        ), owns_claim

    def finalize_weekly_review(
        self, *, user_id: uuid.UUID, result_id: uuid.UUID, now: datetime,
        status: Literal["completed", "abstained", "outcome_unknown"],
        result_digest: str, advice: str | None, abstention_code: str | None,
    ) -> None:
        """Never overwrite a terminal result or a different tenant's claim."""
        statement = (
            update(WeeklyReviewResult)
            .filter_by(id=result_id, user_id=user_id, status="running")
            .values(status=status, updated_at=now, result_digest=result_digest, advice=advice,
                    abstention_code=abstention_code)
            .returning(WeeklyReviewResult.id)
        )
        self._session.execute(statement).scalar_one()

    @staticmethod
    def _active_local_record_statement(*, user_id: uuid.UUID):
        # Keep one row per meal for keyset pagination, even for an empty or multi-item meal.
        names = select(func.array_agg(aggregate_order_by(MealRecordItem.display_name, MealRecordItem.position))).where(
            MealRecordItem.record_id == MealRecord.id,
            MealRecordItem.user_id == user_id,
            MealRecordItem.deleted_at.is_(None),
        ).scalar_subquery()
        return select(
            MealRecord.id, MealRecord.consumed_at, MealRecord.consumed_local_date, MealRecord.meal_slot,
            MealRecord.energy_kcal, MealRecord.protein_g, MealRecord.fat_g, MealRecord.carbohydrate_g,
            names.label("food_names"),
        ).where(
            MealRecord.user_id == user_id,
            MealRecord.deleted_at.is_(None),
            MealRecord.consumed_local_date.is_not(None),
        )
