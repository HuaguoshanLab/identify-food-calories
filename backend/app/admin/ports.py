"""Persistence capabilities consumed by admin authorization services."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Protocol

from app.admin.models import (
    AdminAuditEvent,
    AdminRoleAudit,
)
from app.agent.models import AgentInvocation, AgentRun, AgentRuntimeConfigVersion
from app.auth.models import User
from app.admin.schemas import AdminUserQuery


class AdminRepository(Protocol):
    def acquire_bootstrap_lock(self) -> None: ...

    def get_user_by_id(self, user_id: uuid.UUID) -> User | None: ...

    def get_user_by_email(self, normalized_email: str) -> User | None: ...

    def get_user_for_update(self, user_id: uuid.UUID) -> User | None: ...

    def has_active_admin(self) -> bool: ...

    def count_active_admins(self) -> int: ...

    def list_users(self, *, query: AdminUserQuery, limit: int, offset: int) -> tuple[list[User], int]: ...

    def count_users_by_role(self) -> dict[str, int]: ...

    def add_audit(self, audit: AdminRoleAudit) -> AdminRoleAudit: ...

    def add_audit_event(self, event: AdminAuditEvent) -> AdminAuditEvent: ...

    def get_audit_event_by_command_key(
        self, command_key: str
    ) -> AdminAuditEvent | None: ...

    def acquire_runtime_config_lock(self) -> None: ...

    def get_runtime_config_command(
        self, command_key: str
    ) -> AgentRuntimeConfigVersion | None: ...

    def get_active_runtime_config(self) -> AgentRuntimeConfigVersion | None: ...

    def next_runtime_config_version(self) -> int: ...

    def add_runtime_config_version(
        self, version: AgentRuntimeConfigVersion
    ) -> AgentRuntimeConfigVersion: ...

    def list_audit_events(
        self,
        *,
        limit: int,
        cursor_position: tuple[datetime, uuid.UUID] | None,
        action: str | None = None,
        object_type: str | None = None,
        object_id: str | None = None,
        actor_identifier: str | None = None,
        reason: str | None = None,
        occurred_after: datetime | None = None,
        occurred_before: datetime | None = None,
    ) -> list[AdminAuditEvent]: ...

    def run_metrics(self, **filters: object) -> object: ...

    def list_runs(
        self,
        *,
        limit: int,
        cursor_position: tuple[datetime, uuid.UUID] | None,
        **filters: object,
    ) -> list[AgentRun]: ...

    def get_run(self, run_id: uuid.UUID) -> AgentRun | None: ...

    def list_run_invocations(self, run_id: uuid.UUID) -> list[AgentInvocation]: ...
