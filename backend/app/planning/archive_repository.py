"""Tenant-bound archive adapter; commits belong to the calling application service."""

import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth.models import User
from app.agent.models import AgentThread, AgentEvent
from app.records.models import DashboardTimezonePreference, MealRecord, MealRecordItem
from app.planning.archive_schemas import RecordedPlanMeal
from app.planning.models import DietPlan, DietPlanVersion


class SqlAlchemyPlanArchiveRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def lock_owner(self, user_id: uuid.UUID) -> None:
        # A stable parent row also serializes the first plan, when no day row exists yet.
        self.session.execute(
            select(User.id).where(User.id == user_id).with_for_update()
        ).scalar_one()

    def time_zone(self, user_id: uuid.UUID) -> str | None:
        return self.session.scalar(
            select(DashboardTimezonePreference.time_zone).where(
                DashboardTimezonePreference.user_id == user_id
            )
        )

    def recorded_meals(self, user_id: uuid.UUID, plan_id: uuid.UUID) -> tuple[RecordedPlanMeal, ...]:
        rows = self.session.execute(
            select(
                MealRecord.id.label("record_id"), MealRecord.source_plan_slot.label("slot"),
                MealRecord.source_plan_version.label("version"), MealRecordItem.display_name.label("name"),
                MealRecordItem.grams, MealRecord.energy_kcal, MealRecord.consumed_at,
            ).join(MealRecordItem, MealRecordItem.record_id == MealRecord.id).where(
                MealRecord.user_id == user_id, MealRecord.source_plan_id == plan_id,
                MealRecord.deleted_at.is_(None), MealRecordItem.user_id == user_id,
                MealRecordItem.position == 0, MealRecordItem.deleted_at.is_(None),
            )
        )
        return tuple(RecordedPlanMeal.model_validate(row) for row in rows.mappings())

    def thread_start(self, user_id: uuid.UUID, thread_id: uuid.UUID) -> datetime | None:
        return self.session.scalar(select(AgentThread.created_at).where(
            AgentThread.user_id == user_id, AgentThread.id == thread_id,
        ))

    def recent_versions(self, user_id: uuid.UUID, day: date) -> list[tuple[date, DietPlanVersion]]:
        # Latest version per previous day, plus up to three versions for today.
        rows = self.session.execute(
            select(DietPlan.plan_date, DietPlanVersion)
            .join(DietPlanVersion, DietPlanVersion.plan_id == DietPlan.id)
            .where(
                DietPlan.user_id == user_id,
                DietPlanVersion.user_id == user_id,
                DietPlan.deleted_at.is_(None),
                DietPlanVersion.report.is_not(None),
                DietPlan.plan_date.between(day - timedelta(days=7), day),
                (DietPlanVersion.version == DietPlan.current_version)
                | ((DietPlan.plan_date == day) & (DietPlanVersion.version > DietPlan.current_version - 3)),
            )
            .order_by(DietPlan.plan_date.desc(), DietPlanVersion.version.desc())
            .limit(10)
        )
        return [(date_, version) for date_, version in rows]

    def by_id(self, user_id: uuid.UUID, plan_id: uuid.UUID) -> DietPlan | None:
        return self.session.scalar(
            select(DietPlan)
            .where(DietPlan.user_id == user_id, DietPlan.id == plan_id)
            .execution_options(populate_existing=True)
        )

    def latest_deletion(self, user_id: uuid.UUID, day: date) -> datetime | None:
        return self.session.scalar(
            select(DietPlan.deleted_at)
            .where(
                DietPlan.user_id == user_id,
                DietPlan.plan_date == day,
                DietPlan.deleted_at.is_not(None),
            )
            .order_by(DietPlan.deleted_at.desc())
            .limit(1)
        )

    def by_date(self, user_id: uuid.UUID, day: date) -> DietPlan | None:
        return self.session.scalar(
            select(DietPlan)
            .where(
                DietPlan.user_id == user_id,
                DietPlan.plan_date == day,
                DietPlan.deleted_at.is_(None),
            )
            .execution_options(populate_existing=True)
        )

    def by_thread(self, user_id: uuid.UUID, thread_id: uuid.UUID) -> DietPlan | None:
        return self.session.scalar(
            select(DietPlan)
            .join(DietPlanVersion, DietPlanVersion.plan_id == DietPlan.id)
            .where(
                DietPlan.user_id == user_id,
                DietPlanVersion.user_id == user_id,
                DietPlanVersion.source_thread_id == thread_id,
            )
            .execution_options(populate_existing=True)
        )

    def by_run(self, user_id: uuid.UUID, run_id: uuid.UUID) -> DietPlanVersion | None:
        return self.session.scalar(
            select(DietPlanVersion).where(
                DietPlanVersion.user_id == user_id,
                DietPlanVersion.source_run_id == run_id,
            )
        )

    def version(
        self, user_id: uuid.UUID, plan_id: uuid.UUID, number: int
    ) -> DietPlanVersion | None:
        return self.session.scalar(
            select(DietPlanVersion).where(
                DietPlanVersion.user_id == user_id,
                DietPlanVersion.plan_id == plan_id,
                DietPlanVersion.version == number,
            )
        )

    def history(
        self, user_id: uuid.UUID, before: date | None, limit: int
    ) -> list[DietPlan]:
        query = select(DietPlan).where(
            DietPlan.user_id == user_id, DietPlan.deleted_at.is_(None)
        )
        if before is not None:
            query = query.where(DietPlan.plan_date < before)
        return list(
            self.session.scalars(query.order_by(DietPlan.plan_date.desc()).limit(limit))
        )

    def add_plan(self, plan: DietPlan) -> None:
        self.session.add(plan)
        self.session.flush()

    def add_version(self, version: DietPlanVersion) -> None:
        self.session.add(version)
        self.session.flush()

    def flush(self) -> None:
        self.session.flush()

    def erase_snapshots(self, user_id: uuid.UUID, plan_id: uuid.UUID) -> None:
        # Retain only idempotency tombstones so delayed completion cannot resurrect deleted food data.
        self.session.execute(
            update(DietPlanVersion)
            .where(
                DietPlanVersion.user_id == user_id, DietPlanVersion.plan_id == plan_id
            )
            .values(report=None, totals=None, provenance=None)
        )

    def resumable(self, user_id: uuid.UUID, thread_id: uuid.UUID) -> bool:
        thread = self.session.scalar(
            select(AgentThread).where(
                AgentThread.user_id == user_id,
                AgentThread.id == thread_id,
                AgentThread.deleted_at.is_(None),
            )
        )
        if thread is None:
            return False
        event = self.session.scalar(
            select(AgentEvent.id)
            .where(AgentEvent.user_id == user_id, AgentEvent.thread_id == thread_id)
            .limit(1)
        )
        return event is not None
