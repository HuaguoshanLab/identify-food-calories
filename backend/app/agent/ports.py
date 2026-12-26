"""Narrow persistence interfaces consumed by Agent application services."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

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

@dataclass(frozen=True, slots=True)
class RuntimeConfigAdmission:
    """Non-secret policy evidence supplied through the admin-owned admission port."""

    version_id: uuid.UUID
    snapshot: dict[str, object]


class RuntimeConfigAdmitter(Protocol):
    """Narrow policy port: Agent code cannot query admin tables directly."""

    def admit_runtime_call(self) -> RuntimeConfigAdmission: ...


class AgentRepository(Protocol):
    """Every user-facing lookup takes user_id so ownership is proved in SQL."""

    def add_thread(self, thread: AgentThread) -> AgentThread: ...

    def get_analysis_record_link(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, run_id: uuid.UUID | None = None
    ) -> tuple[uuid.UUID, bool] | None: ...

    def get_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, for_update: bool = False
    ) -> AgentThread | None: ...

    def add_run(self, run: AgentRun) -> AgentRun: ...

    def get_run_for_command_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, command_key: str, for_update: bool = False
    ) -> AgentRun | None: ...

    def get_run_for_user(
        self, *, run_id: uuid.UUID, user_id: uuid.UUID, for_update: bool = False
    ) -> AgentRun | None: ...

    def next_event_seq_for_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID
    ) -> int: ...

    def add_event(self, event: AgentEvent) -> AgentEvent: ...

    def list_events_for_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, after_seq: int = 0
    ) -> list[AgentEvent]: ...

    def get_latest_run_for_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID
    ) -> AgentRun | None: ...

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
    ) -> AgentInvocation | None: ...

    def add_invocation(self, invocation: AgentInvocation) -> AgentInvocation: ...

    def add_image(self, image: AgentImage) -> AgentImage: ...

    def get_image_for_user(
        self, *, image_id: uuid.UUID, user_id: uuid.UUID, for_update: bool = False
    ) -> AgentImage | None: ...

    def get_image_for_thread_for_user(
        self, *, thread_id: uuid.UUID, image_id: uuid.UUID, user_id: uuid.UUID, for_update: bool = False
    ) -> AgentImage | None: ...

    def get_image_for_run_for_user(
        self, *, run_id: uuid.UUID, user_id: uuid.UUID
    ) -> AgentImage | None: ...

    def list_images_for_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, include_deleted: bool = False
    ) -> list[AgentImage]: ...

    def list_images_expiring_before(self, *, cutoff: datetime) -> list[AgentImage]: ...

    def add_vision_invocation(self, invocation: AgentVisionInvocation) -> AgentVisionInvocation: ...

    def get_vision_invocation_for_image_for_update(
        self, *, image_id: uuid.UUID, user_id: uuid.UUID, request_key: str
    ) -> AgentVisionInvocation | None: ...

    def get_lease_for_run_for_update(
        self, *, run_id: uuid.UUID, user_id: uuid.UUID
    ) -> AgentLease | None: ...

    def add_lease(self, lease: AgentLease) -> AgentLease: ...

    def delete_lease(self, lease: AgentLease) -> None: ...

    def add_deletion_intent(self, intent: AgentDeletionIntent) -> AgentDeletionIntent: ...

    def get_deletion_intent_for_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, for_update: bool = False
    ) -> AgentDeletionIntent | None: ...

    def list_due_deletion_intents(self, *, due_at: datetime) -> list[AgentDeletionIntent]: ...

    def list_threads_inactive_before(self, *, cutoff: datetime) -> list[AgentThread]: ...

    def delete_events_for_thread_for_user(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID
    ) -> int: ...

    def list_runs_updated_before(self, *, cutoff: datetime) -> list[AgentRun]: ...

    def delete_run_for_user(self, *, run_id: uuid.UUID, user_id: uuid.UUID) -> bool: ...

    def delete_thread_for_user(self, *, thread_id: uuid.UUID, user_id: uuid.UUID) -> bool: ...

    def earliest_pending_deletion_at(self) -> datetime | None: ...

    def earliest_thread_activity_at(self) -> datetime | None: ...

    def earliest_run_updated_at(self) -> datetime | None: ...

    def earliest_image_expiry_at(self) -> datetime | None: ...
