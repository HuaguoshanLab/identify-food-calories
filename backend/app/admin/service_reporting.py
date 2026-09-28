"""Admin reporting use cases; authorization and transaction ownership are shared."""

from __future__ import annotations

import uuid

import base64

import hashlib

import hmac



from datetime import datetime, timedelta


from typing import Literal, cast

from app.admin.models import (
    AdminAuditEvent,
)


from app.agent.models import AgentInvocation, AgentRun







from app.admin.schemas import (
    AdminAuditEventResponse,
    AdminAuditPageResponse,
    AdminRunDetailResponse,
    AdminRunInvocationResponse,
    AdminRunMetricsResponse,
    AdminRunPageResponse,
)

from app.auth.models import UserRole



from app.admin.errors import (
    AdminAuditCursorInvalid,
    AdminRunCursorInvalid,
)
from app.admin.service_base import AdminServiceBase



class AdminReportingService(AdminServiceBase):
    def list_audit_events(
        self,
        *,
        limit: int,
        cursor: str | None,
        action: str | None = None,
        object_type: str | None = None,
        object_id: str | None = None,
        actor: str | None = None,
        reason: str | None = None,
        occurred_after: datetime | None = None,
        occurred_before: datetime | None = None,
    ) -> AdminAuditPageResponse:
        """Return an allowlisted, signed keyset page for a previously authorized read."""

        cursor_position = self._decode_cursor(cursor) if cursor else None
        events = self._repository.list_audit_events(
            limit=limit + 1,
            cursor_position=cursor_position,
            action=action,
            object_type=object_type,
            object_id=object_id,
            actor_identifier=self._audit_actor_identifier(actor),
            reason=reason,
            occurred_after=occurred_after,
            occurred_before=occurred_before,
        )
        has_more = len(events) > limit
        visible = events[:limit]
        next_cursor = self._encode_cursor(visible[-1]) if has_more and visible else None
        return AdminAuditPageResponse(
            items=[self._audit_response(event) for event in visible],
            next_cursor=next_cursor,
        )


    def get_run_metrics(
        self, *, actor_user_id: uuid.UUID, **filters: object
    ) -> AdminRunMetricsResponse:
        """Read aggregate evidence with an explicit server-owned UTC window."""

        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        requested_upper = filters.get("occurred_before")
        upper = requested_upper if isinstance(requested_upper, datetime) else self._now()
        requested_lower = filters.get("occurred_after")
        lower = requested_lower if isinstance(requested_lower, datetime) else upper - timedelta(hours=24)
        if requested_upper is not None and not isinstance(requested_upper, datetime):
            raise ValueError("run metric window must contain datetime values")
        if requested_lower is not None and not isinstance(requested_lower, datetime):
            raise ValueError("run metric window must contain datetime values")
        normalized_filters = {
            **filters,
            "occurred_after": lower,
            "occurred_before": upper,
        }
        return cast(
            AdminRunMetricsResponse,
            self._repository.run_metrics(**normalized_filters),
        )


    def list_agent_runs(
        self,
        *,
        actor_user_id: uuid.UUID,
        limit: int,
        cursor: str | None,
        **filters: object,
    ) -> AdminRunPageResponse:
        """Page terminal runs by signed finished-at/UUID position, never offset."""

        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        position = self._decode_run_cursor(cursor) if cursor else None
        runs = self._repository.list_runs(
            limit=limit + 1, cursor_position=position, **filters
        )
        has_more = len(runs) > limit
        visible = runs[:limit]
        return AdminRunPageResponse(
            items=[
                self._run_response(run, include_invocations=False) for run in visible
            ],
            next_cursor=self._encode_run_cursor(visible[-1])
            if has_more and visible
            else None,
        )


    def get_agent_run(
        self, *, actor_user_id: uuid.UUID, run_id: uuid.UUID
    ) -> AdminRunDetailResponse:
        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        run = self._repository.get_run(run_id)
        if run is None:
            raise KeyError("agent run not found")
        return self._run_response(run, include_invocations=True)


    def _audit_actor_identifier(self, actor: str | None) -> str | None:
        """Accept an administrator email while keeping old opaque-ID filters valid."""

        if actor is None or actor.startswith("system:"):
            return actor
        user = self._repository.get_user_by_email(actor.casefold())
        return str(user.id) if user is not None else actor


    def _audit_actor_label(self, actor_identifier: str) -> str:
        """Resolve the label at the admin-only projection boundary, never in the client."""

        if actor_identifier == "system:bootstrap":
            return "系统初始化"
        try:
            actor_id = uuid.UUID(actor_identifier)
        except ValueError:
            return "管理员"
        user = self._repository.get_user_by_id(actor_id)
        return user.email if user is not None else "已删除的管理员"


    def _audit_response(self, event: AdminAuditEvent) -> AdminAuditEventResponse:
        return AdminAuditEventResponse(
            id=event.id,
            actor_identifier=event.actor_identifier,
            actor_label=self._audit_actor_label(event.actor_identifier),
            occurred_at=event.occurred_at,
            action=event.action,
            object_type=event.object_type,
            object_id=event.object_id,
            reason=event.reason,
            # Full classification remains in authoritative audit storage; the
            # public audit contract exposes its three bounded display fields.
            before={key: value for key, value in event.before_diff.items() if key != "classification"},
            after={key: value for key, value in event.after_diff.items() if key != "classification"},
            related_version=event.related_version,
            command_key=event.command_key,
        )


    def _run_response(
        self, run: AgentRun, *, include_invocations: bool
    ) -> AdminRunDetailResponse:
        # Do not add User, Event, image, Provider, or graph State fields here: this
        # boundary is the explicit ledger minimisation gate for admin UI consumers.
        invocations = (
            self._repository.list_run_invocations(run.id) if include_invocations else []
        )
        return AdminRunDetailResponse(
            id=run.id,
            status=cast(Literal["completed", "failed", "limit_reached"], run.status),
            graph_version=run.graph_version,
            model_provider=run.model_provider,
            model_version=run.model_version,
            graph_steps=run.graph_steps,
            model_calls=run.model_calls,
            tool_calls=run.tool_calls,
            elapsed_ms=run.elapsed_ms,
            estimated_cost_usd=run.estimated_cost_usd,
            failure_code=run.failure_code,
            failure_stage=run.failure_stage,
            failure_class=run.failure_class,
            finished_at=cast(datetime, run.finished_at),
            invocations=[
                self._invocation_response(invocation) for invocation in invocations
            ],
        )


    @staticmethod
    def _invocation_response(invocation: AgentInvocation) -> AdminRunInvocationResponse:
        return AdminRunInvocationResponse(
            node_name=invocation.node_name,
            status=cast(
                Literal["prepared", "completed", "failed", "outcome_unknown"],
                invocation.status,
            ),
            attempt=invocation.attempt,
            cost_usd=invocation.cost_usd,
            failure_code=invocation.failure_code,
            safe_result_digest=invocation.safe_result_digest,
        )


    def _encode_run_cursor(self, run: AgentRun) -> str:
        if self._cursor_secret is None or run.finished_at is None:
            raise AdminRunCursorInvalid("run cursor is unavailable")
        payload = f"{run.finished_at.isoformat()}|{run.id}".encode("utf-8")
        signature = hmac.new(self._cursor_secret, payload, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(payload + b"." + signature).decode("ascii")


    def _decode_run_cursor(self, cursor: str) -> tuple[datetime, uuid.UUID]:
        if self._cursor_secret is None:
            raise AdminRunCursorInvalid("run cursor is unavailable")
        try:
            decoded = base64.urlsafe_b64decode(cursor.encode("ascii"))
            payload, signature = decoded.rsplit(b".", 1)
            expected = hmac.new(self._cursor_secret, payload, hashlib.sha256).digest()
            finished_raw, run_raw = payload.decode("utf-8").split("|", 1)
            finished_at, run_id = (
                datetime.fromisoformat(finished_raw),
                uuid.UUID(run_raw),
            )
        except (ValueError, UnicodeDecodeError, TypeError):
            raise AdminRunCursorInvalid("invalid run cursor") from None
        if finished_at.tzinfo is None or not hmac.compare_digest(signature, expected):
            raise AdminRunCursorInvalid("invalid run cursor")
        return finished_at, run_id


    def _encode_cursor(self, event: AdminAuditEvent) -> str:
        if self._cursor_secret is None:
            raise AdminAuditCursorInvalid("audit cursor secret is unavailable")
        payload = f"{event.occurred_at.isoformat()}|{event.id}".encode("utf-8")
        signature = hmac.new(self._cursor_secret, payload, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(payload + b"." + signature).decode("ascii")


    def _decode_cursor(self, cursor: str) -> tuple[datetime, uuid.UUID]:
        if self._cursor_secret is None:
            raise AdminAuditCursorInvalid("audit cursor secret is unavailable")
        try:
            decoded = base64.urlsafe_b64decode(cursor.encode("ascii"))
            payload, signature = decoded.rsplit(b".", 1)
            expected = hmac.new(self._cursor_secret, payload, hashlib.sha256).digest()
            occurred_raw, event_raw = payload.decode("utf-8").split("|", 1)
            occurred_at = datetime.fromisoformat(occurred_raw)
            event_id = uuid.UUID(event_raw)
        except (ValueError, UnicodeDecodeError, TypeError):
            raise AdminAuditCursorInvalid("invalid audit cursor") from None
        if occurred_at.tzinfo is None or not hmac.compare_digest(signature, expected):
            raise AdminAuditCursorInvalid("invalid audit cursor")
        return occurred_at, event_id
