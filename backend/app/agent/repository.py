"""Flush-only SQLAlchemy adapter for the Agent ledger repository port."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.agent.models import (
    AgentDeletionIntent,
    AgentEvent,
    AgentImage,
    AgentInvocation,
    AgentLease,
    AgentRun,
    AgentThread,
    AgentVisionInvocation,
)
from app.dashboard.models import WeeklyReviewResult
from app.planning.models import PlanningCompletionProjection
from app.records.models import MealRecord


class SqlAlchemyAgentRepository:
    """Persistence adapter only; service code owns transactions and policy decisions."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add_thread(self, thread: AgentThread) -> AgentThread:
        self._session.add(thread)
        self._session.flush()
        return thread

    def get_analysis_record_link(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, run_id: uuid.UUID | None = None
    ) -> tuple[uuid.UUID, bool] | None:
        # Prefer an active record across all revisions. A deleted record only
        # prevents replaying its own source run, never a later analysis.
        active = MealRecord.deleted_at.is_(None)
        row = self._session.execute(
            select(MealRecord.id, MealRecord.deleted_at.is_not(None)).where(
                MealRecord.user_id == user_id, MealRecord.agent_thread_id == thread_id,
                or_(active, MealRecord.source_run_id == run_id) if run_id else active,
            ).order_by(active.desc(), MealRecord.created_at.desc(), MealRecord.id.desc()).limit(1)
        ).first()
        return (row[0], row[1]) if row else None

    def get_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, for_update: bool = False
    ) -> AgentThread | None:
        statement = select(AgentThread).where(
            AgentThread.id == thread_id, AgentThread.user_id == user_id
        )
        if for_update:
            # Admission may have read this thread before a concurrent correction committed.
            statement = statement.with_for_update().execution_options(populate_existing=True)
        return self._session.scalar(statement)

    def add_run(self, run: AgentRun) -> AgentRun:
        self._session.add(run)
        self._session.flush()
        return run

    def get_run_for_command_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, command_key: str, for_update: bool = False
    ) -> AgentRun | None:
        statement = select(AgentRun).where(
            AgentRun.thread_id == thread_id,
            AgentRun.user_id == user_id,
            AgentRun.command_key == command_key,
        )
        if for_update:
            statement = statement.with_for_update()
        return self._session.scalar(statement)

    def get_run_for_user(
        self, *, run_id: uuid.UUID, user_id: uuid.UUID, for_update: bool = False
    ) -> AgentRun | None:
        statement = select(AgentRun).where(AgentRun.id == run_id, AgentRun.user_id == user_id)
        if for_update:
            statement = statement.with_for_update()
        return self._session.scalar(statement)

    def next_event_seq_for_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID
    ) -> int:
        # Locking the owning thread serializes sequence allocation without a read-then-
        # compare race on events.  A mismatched tenant never reaches event metadata.
        thread = self.get_thread_for_user(thread_id=thread_id, user_id=user_id, for_update=True)
        if thread is None:
            raise LookupError("agent thread is unavailable")
        return int(
            self._session.scalar(
                select(func.coalesce(func.max(AgentEvent.seq), 0)).where(
                    AgentEvent.thread_id == thread_id,
                    AgentEvent.user_id == user_id,
                )
            )
            or 0
        ) + 1

    def add_event(self, event: AgentEvent) -> AgentEvent:
        self._session.add(event)
        self._session.flush()
        return event

    def list_events_for_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, after_seq: int = 0
    ) -> list[AgentEvent]:
        return list(
            self._session.scalars(
                select(AgentEvent)
                .where(
                    AgentEvent.thread_id == thread_id,
                    AgentEvent.user_id == user_id,
                    AgentEvent.seq > after_seq,
                )
                .order_by(AgentEvent.seq)
            )
        )

    def get_latest_run_for_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID
    ) -> AgentRun | None:
        return self._session.scalar(
            select(AgentRun)
            .where(AgentRun.thread_id == thread_id, AgentRun.user_id == user_id)
            .order_by(AgentRun.created_at.desc(), AgentRun.id.desc()).limit(1)
        )

    def get_invocation_for_user_for_update(
        self,
        *,
        run_id: uuid.UUID,
        user_id: uuid.UUID,
        node_name: str,
        item_key: str,
        input_version: str,
        operation_version: str,
        request_hash: str,
    ) -> AgentInvocation | None:
        return self._session.scalar(
            select(AgentInvocation)
            .where(
                AgentInvocation.run_id == run_id,
                AgentInvocation.user_id == user_id,
                AgentInvocation.node_name == node_name,
                AgentInvocation.item_key == item_key,
                AgentInvocation.input_version == input_version,
                AgentInvocation.operation_version == operation_version,
                AgentInvocation.request_hash == request_hash,
            )
            .with_for_update()
        )

    def add_invocation(self, invocation: AgentInvocation) -> AgentInvocation:
        self._session.add(invocation)
        self._session.flush()
        return invocation

    def add_image(self, image: AgentImage) -> AgentImage:
        self._session.add(image)
        self._session.flush()
        return image

    def get_image_for_user(
        self, *, image_id: uuid.UUID, user_id: uuid.UUID, for_update: bool = False
    ) -> AgentImage | None:
        statement = select(AgentImage).where(AgentImage.id == image_id, AgentImage.user_id == user_id)
        if for_update:
            statement = statement.with_for_update()
        return self._session.scalar(statement)

    def get_image_for_thread_for_user(
        self, *, thread_id: uuid.UUID, image_id: uuid.UUID, user_id: uuid.UUID, for_update: bool = False
    ) -> AgentImage | None:
        statement = select(AgentImage).where(
            AgentImage.id == image_id,
            AgentImage.thread_id == thread_id,
            AgentImage.user_id == user_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return self._session.scalar(statement)

    def get_image_for_run_for_user(
        self, *, run_id: uuid.UUID, user_id: uuid.UUID
    ) -> AgentImage | None:
        return self._session.scalar(
            select(AgentImage)
            .where(AgentImage.run_id == run_id, AgentImage.user_id == user_id)
            .order_by(AgentImage.created_at)
        )

    def list_images_for_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, include_deleted: bool = False
    ) -> list[AgentImage]:
        statement = select(AgentImage).where(
            AgentImage.thread_id == thread_id,
            AgentImage.user_id == user_id,
        )
        if not include_deleted:
            statement = statement.where(AgentImage.deleted_at.is_(None))
        return list(self._session.scalars(statement.order_by(AgentImage.created_at, AgentImage.id)))

    def list_images_expiring_before(self, *, cutoff: datetime) -> list[AgentImage]:
        return list(
            self._session.scalars(
                select(AgentImage)
                .join(AgentThread, AgentThread.id == AgentImage.thread_id)
                .where(
                    AgentImage.expires_at <= cutoff,
                    AgentImage.deleted_at.is_(None),
                    AgentImage.user_id == AgentThread.user_id,
                )
                .order_by(AgentImage.expires_at, AgentImage.id)
            )
        )

    def add_vision_invocation(self, invocation: AgentVisionInvocation) -> AgentVisionInvocation:
        self._session.add(invocation)
        self._session.flush()
        return invocation

    def get_vision_invocation_for_image_for_update(
        self, *, image_id: uuid.UUID, user_id: uuid.UUID, request_key: str
    ) -> AgentVisionInvocation | None:
        return self._session.scalar(
            select(AgentVisionInvocation)
            .where(
                AgentVisionInvocation.image_id == image_id,
                AgentVisionInvocation.user_id == user_id,
                AgentVisionInvocation.request_key == request_key,
            )
            .with_for_update()
        )

    def get_lease_for_run_for_update(
        self, *, run_id: uuid.UUID, user_id: uuid.UUID
    ) -> AgentLease | None:
        # Ownership travels through the run join, never from a caller-provided run UUID.
        return self._session.scalar(
            select(AgentLease)
            .join(AgentRun, AgentLease.run_id == AgentRun.id)
            .where(AgentLease.run_id == run_id, AgentRun.user_id == user_id)
            .with_for_update()
        )

    def add_lease(self, lease: AgentLease) -> AgentLease:
        self._session.add(lease)
        self._session.flush()
        return lease

    def delete_lease(self, lease: AgentLease) -> None:
        self._session.delete(lease)
        self._session.flush()

    def add_deletion_intent(self, intent: AgentDeletionIntent) -> AgentDeletionIntent:
        self._session.add(intent)
        self._session.flush()
        return intent

    def get_deletion_intent_for_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, for_update: bool = False
    ) -> AgentDeletionIntent | None:
        statement = select(AgentDeletionIntent).where(
            AgentDeletionIntent.thread_id == thread_id,
            AgentDeletionIntent.user_id == user_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return self._session.scalar(statement)

    def list_due_deletion_intents(self, *, due_at: datetime) -> list[AgentDeletionIntent]:
        # This join makes the retention worker prove tenant binding in SQL before it receives
        # any deletion candidate; a thread UUID is never sufficient authorization.
        return list(
            self._session.scalars(
                select(AgentDeletionIntent)
                .join(AgentThread, AgentThread.id == AgentDeletionIntent.thread_id)
                .where(
                    AgentDeletionIntent.status == "pending",
                    AgentDeletionIntent.purge_after <= due_at,
                    AgentDeletionIntent.user_id == AgentThread.user_id,
                )
                .order_by(AgentDeletionIntent.purge_after, AgentDeletionIntent.id)
            )
        )

    def list_threads_inactive_before(self, *, cutoff: datetime) -> list[AgentThread]:
        return list(
            self._session.scalars(
                select(AgentThread)
                .where(
                    AgentThread.deleted_at.is_(None),
                    AgentThread.last_activity_at <= cutoff,
                    or_(AgentThread.checkpoint_cleared_revision.is_(None),
                        AgentThread.checkpoint_cleared_revision < AgentThread.revision),
                )
                .order_by(AgentThread.last_activity_at, AgentThread.id)
            )
        )

    def delete_events_for_thread_for_user(self, *, thread_id: uuid.UUID, user_id: uuid.UUID) -> int:
        result = cast(
            CursorResult[Any],
            self._session.execute(
                delete(AgentEvent).where(
                    AgentEvent.thread_id == thread_id,
                    AgentEvent.user_id == user_id,
                )
            ),
        )
        self._session.flush()
        return int(result.rowcount or 0)

    def list_runs_updated_before(self, *, cutoff: datetime) -> list[AgentRun]:
        return list(
            self._session.scalars(
                self._prunable_runs().where(AgentRun.updated_at <= cutoff)
                .order_by(AgentRun.updated_at, AgentRun.id)
            )
        )

    @staticmethod
    def _prunable_runs() -> Select[tuple[AgentRun]]:
        # These FK-only existence checks preserve durable business provenance,
        # including soft-deleted records. No meal/profile/advice payload is read.
        return select(AgentRun).join(AgentThread, AgentThread.id == AgentRun.thread_id).where(
            AgentRun.user_id == AgentThread.user_id,
            ~select(MealRecord.id).where(or_(
                MealRecord.source_run_id == AgentRun.id, MealRecord.agent_run_id == AgentRun.id,
            )).exists(),
            ~select(PlanningCompletionProjection.id).where(
                PlanningCompletionProjection.completed_run_id == AgentRun.id,
            ).exists(),
            ~select(WeeklyReviewResult.id).where(WeeklyReviewResult.agent_run_id == AgentRun.id).exists(),
        )

    def delete_run_for_user(self, *, run_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        run = self.get_run_for_user(run_id=run_id, user_id=user_id, for_update=True)
        if run is None:
            return False
        if self._session.scalar(self._prunable_runs().where(AgentRun.id == run_id)) is None:
            return False
        self._session.delete(run)
        self._session.flush()
        return True

    def delete_thread_for_user(self, *, thread_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        thread = self.get_thread_for_user(thread_id=thread_id, user_id=user_id, for_update=True)
        if thread is None:
            return False
        self._session.delete(thread)
        self._session.flush()
        return True

    def earliest_pending_deletion_at(self) -> datetime | None:
        return self._session.scalar(
            select(func.min(AgentDeletionIntent.purge_after)).where(
                AgentDeletionIntent.status == "pending"
            )
        )

    def earliest_thread_activity_at(self) -> datetime | None:
        return self._session.scalar(
            select(func.min(AgentThread.last_activity_at)).where(
                AgentThread.deleted_at.is_(None),
                or_(AgentThread.checkpoint_cleared_revision.is_(None),
                    AgentThread.checkpoint_cleared_revision < AgentThread.revision),
            )
        )

    def earliest_run_updated_at(self) -> datetime | None:
        candidates = self._prunable_runs().subquery()
        return self._session.scalar(select(func.min(candidates.c.updated_at)))

    def earliest_image_expiry_at(self) -> datetime | None:
        return self._session.scalar(
            select(func.min(AgentImage.expires_at)).where(AgentImage.deleted_at.is_(None))
        )
