"""Tenant-filtered SQLAlchemy adapter for the minimal planning profile authority."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.agent.models import AgentRun, AgentThread
from app.dashboard.ports import PlanningTargetEligibility
from app.planning.models import (
    PlanningCompletionProjection,
    PlanningProfile,
)
from app.planning.schemas import (
    ActivityLevel,
    FormulaVariant,
    PlanningGoal,
    PlanningProfileInput,
)


class SqlAlchemyPlanningProfileRepository:
    """Ownership is proved in SQL so profile IDs never become an existence oracle."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_profile_for_user(self, *, user_id: uuid.UUID, for_update: bool = False) -> PlanningProfile | None:
        statement = self._profile_statement(user_id=user_id)
        if for_update:
            statement = statement.with_for_update()
        return self._session.scalar(statement)

    def get_planning_profile(self, *, user_id: uuid.UUID) -> PlanningProfileInput | None:
        profile = self.get_profile_for_user(user_id=user_id)
        if profile is None:
            return None
        return PlanningProfileInput(
            height_cm=profile.height_cm, weight_kg=profile.weight_kg, age_years=profile.age_years,
            formula_variant=FormulaVariant(profile.formula_variant),
            activity_level=ActivityLevel(profile.activity_level),
            goal=PlanningGoal(profile.goal), goal_speed=profile.goal_speed,
        )

    def add_profile(self, profile: PlanningProfile) -> PlanningProfile:
        self._session.add(profile)
        self._session.flush()
        return profile

    def add_completion_projection(
        self, projection: PlanningCompletionProjection
    ) -> PlanningCompletionProjection:
        self._session.add(projection)
        self._session.flush()
        return projection

    def get_completion_projection_for_run_for_user(
        self, *, user_id: uuid.UUID, run_id: uuid.UUID, for_update: bool = False
    ) -> PlanningCompletionProjection | None:
        statement = select(PlanningCompletionProjection).where(
            PlanningCompletionProjection.user_id == user_id,
            PlanningCompletionProjection.completed_run_id == run_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return self._session.scalar(statement)

    def get_completion_projection_for_user(
        self, *, user_id: uuid.UUID, for_update: bool = False
    ) -> PlanningCompletionProjection | None:
        statement = select(PlanningCompletionProjection).where(
            PlanningCompletionProjection.user_id == user_id,
            PlanningCompletionProjection.revoked_at.is_(None),
        ).order_by(PlanningCompletionProjection.completed_at.desc(), PlanningCompletionProjection.id.desc())
        if for_update:
            statement = statement.with_for_update()
        return self._session.scalar(statement)

    def revoke_completion_projection_for_user(
        self, *, user_id: uuid.UUID, reason: str, revoked_at: datetime
    ) -> bool:
        projection = self.get_completion_projection_for_user(user_id=user_id, for_update=True)
        if projection is None:
            return False
        projection.revoked_at = revoked_at
        projection.revocation_reason = reason
        self._session.flush()
        return True

    def get_dashboard_target_eligibility(self, *, user_id: uuid.UUID) -> PlanningTargetEligibility:
        projection = self._session.scalar(
            select(PlanningCompletionProjection)
            .join(
                PlanningProfile,
                and_(
                    PlanningProfile.id == PlanningCompletionProjection.profile_id,
                    PlanningProfile.user_id == PlanningCompletionProjection.user_id,
                ),
            )
            .join(
                AgentThread,
                and_(
                    AgentThread.id == PlanningCompletionProjection.completed_thread_id,
                    AgentThread.user_id == PlanningCompletionProjection.user_id,
                ),
            )
            .join(
                AgentRun,
                and_(
                    AgentRun.id == PlanningCompletionProjection.completed_run_id,
                    AgentRun.thread_id == PlanningCompletionProjection.completed_thread_id,
                    AgentRun.user_id == PlanningCompletionProjection.user_id,
                ),
            )
            .where(
                PlanningCompletionProjection.user_id == user_id,
                PlanningCompletionProjection.revoked_at.is_(None),
                PlanningProfile.deleted_at.is_(None),
                PlanningProfile.revision == PlanningCompletionProjection.profile_revision,
                AgentRun.status == "completed",
            )
            .order_by(PlanningCompletionProjection.completed_at.desc(), PlanningCompletionProjection.id.desc())
        )
        return PlanningTargetEligibility.unavailable() if projection is None else PlanningTargetEligibility.from_projection(projection)

    @staticmethod
    def _profile_statement(*, user_id: uuid.UUID):
        return select(PlanningProfile).where(
            PlanningProfile.user_id == user_id, PlanningProfile.deleted_at.is_(None)
        )
