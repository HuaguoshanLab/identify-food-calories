"""Admin base use cases; authorization and transaction ownership are shared."""

from __future__ import annotations

import uuid


import hashlib


import json

from collections.abc import Callable

from datetime import UTC, datetime



from app.admin.models import (
    AdminAuditEvent,
)





from app.admin.ports import AdminRepository





from app.auth.models import User, UserRole



from app.admin.errors import (
    AdminPermissionDenied,
    AdminRoleChangeDenied,
)



class AdminServiceBase:
    def __init__(
        self,
        *,
        repository: AdminRepository,
        now: Callable[[], datetime] | None = None,
        commit: Callable[[], None] | None = None,
        rollback: Callable[[], None] | None = None,
        cursor_secret: str | None = None,
    ) -> None:
        self._repository = repository
        self._now = now or (lambda: datetime.now(UTC))
        self._commit = commit or (lambda: None)
        self._rollback = rollback or (lambda: None)
        self._cursor_secret = cursor_secret.encode("utf-8") if cursor_secret else None
        self._last_lifecycle_at: datetime | None = None


    def require_role(self, *, user_id: uuid.UUID, required_role: UserRole) -> User:
        """Read the active role from PostgreSQL; JWT claims are never authorization truth."""

        user = self._repository.get_user_by_id(user_id)
        if user is None or not user.is_active or user.role != required_role.value:
            raise AdminPermissionDenied("database role does not permit this operation")
        return user


    def record_command_audit(
        self,
        *,
        actor_user_id: uuid.UUID,
        action: str,
        object_type: str,
        object_id: str,
        reason: str,
        before: dict[str, object],
        after: dict[str, object],
        related_version: str | None,
        command_key: str,
    ) -> AdminAuditEvent:
        """Append evidence in the caller's command transaction after current DB RBAC.

        Concrete admin mutations call this helper before their sole commit.  The
        helper is deliberately unable to accept raw HTTP or Provider data.
        """

        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        normalized = self._normalized_command_fields(
            action=action,
            object_type=object_type,
            object_id=object_id,
            reason=reason,
            command_key=command_key,
        )
        event = self._repository.add_audit_event(
            AdminAuditEvent(
                id=uuid.uuid4(),
                actor_identifier=str(actor.id),
                occurred_at=self._now(),
                action=normalized["action"],
                object_type=normalized["object_type"],
                object_id=normalized["object_id"],
                reason=normalized["reason"],
                before_diff=self._safe_diff(before),
                after_diff=self._safe_diff(after),
                related_version=related_version.strip() if related_version else None,
                command_key=normalized["command_key"],
            )
        )
        try:
            self._commit()
        except Exception:
            self._rollback()
            raise
        return event


    @staticmethod
    def _normalized_command_fields(**values: str) -> dict[str, str]:
        normalized = {key: value.strip() for key, value in values.items()}
        if any(not value for value in normalized.values()):
            raise AdminRoleChangeDenied(
                "action, object, reason and idempotency key must be non-empty"
            )
        return normalized


    @staticmethod
    def _safe_diff(value: dict[str, object]) -> dict[str, object]:
        """Require a shallow, scalar field diff rather than an opaque payload blob."""

        if not value or any(
            not isinstance(key, str) or not key.strip() for key in value
        ):
            raise AdminRoleChangeDenied("audit diff must contain named fields")
        prohibited = {
            "email",
            "password",
            "secret",
            "token",
            "image",
            "base64",
            "provider",
            "state",
            "prompt",
        }
        if any(any(term in key.casefold() for term in prohibited) for key in value):
            raise AdminRoleChangeDenied(
                "audit diff contains a prohibited sensitive field"
            )
        if any(
            isinstance(item, (dict, list, tuple, set, bytes)) for item in value.values()
        ):
            raise AdminRoleChangeDenied("audit diff values must be scalar")
        return dict(value)


    @staticmethod
    def _request_hash(operation: str, payload: dict[str, object]) -> str:
        normalized = json.dumps(
            {"operation": operation, "payload": payload},
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        )
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


    def _commit_catalog_mutation(self) -> None:
        try:
            self._commit()
        except Exception:
            self._rollback()
            raise
