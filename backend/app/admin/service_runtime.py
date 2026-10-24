"""Admin runtime use cases; authorization and transaction ownership are shared."""

from __future__ import annotations

import uuid








from typing import Literal, cast

from app.admin.models import (
    AdminAuditEvent,
)


from app.agent.models import AgentRuntimeConfigVersion

from app.agent.ports import RuntimeConfigAdmission






from app.admin.schemas import (
    RuntimeConfigCommand,
    RuntimeConfigResponse,
)

from app.auth.models import UserRole



from app.admin.errors import (
    RuntimeConfigConflict,
    RuntimeAdmissionDenied,
)
from app.admin.service_base import AdminServiceBase



class AdminRuntimeService(AdminServiceBase):
    def configure_runtime(
        self,
        *,
        actor_user_id: uuid.UUID,
        command: RuntimeConfigCommand,
        command_key: str,
        expected_version: int | None = None,
    ) -> RuntimeConfigResponse:
        """Append a non-secret policy version; old runs keep their prior snapshots."""

        payload = command.model_dump(exclude={"reason", "confirm"})
        request_hash = self._request_hash(
            "runtime_config", payload | {"reason": command.reason}
        )
        actor = self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        self._repository.acquire_runtime_config_lock()
        active = self._repository.get_active_runtime_config()
        if expected_version is not None and expected_version != (
            active.version if active else 0
        ):
            raise RuntimeConfigConflict("runtime config version conflict")
        existing = self._repository.get_runtime_config_command(command_key)
        if existing is not None:
            if self._runtime_request_hash(existing) != request_hash:
                raise RuntimeConfigConflict(
                    "runtime config idempotency key payload mismatch"
                )
            return self._runtime_response(existing)
        now = self._now()
        version = AgentRuntimeConfigVersion(
            id=uuid.uuid4(),
            version=self._repository.next_runtime_config_version(),
            **payload,
            reason=command.reason,
            actor_user_id=actor.id,
            command_key=command_key,
            created_at=now,
        )
        self._repository.add_runtime_config_version(version)
        self._repository.add_audit_event(
            AdminAuditEvent(
                id=uuid.uuid4(),
                actor_identifier=str(actor.id),
                occurred_at=now,
                action="runtime_config.configure",
                object_type="agent_runtime_config_version",
                object_id=str(version.id),
                reason=command.reason,
                before_diff={},
                after_diff=self._runtime_audit_payload(version),
                related_version=str(version.version),
                command_key=command_key,
            )
        )
        try:
            self._commit()
        except Exception:
            self._rollback()
            raise
        return self._runtime_response(version)


    def read_runtime_config(self, *, actor_user_id: uuid.UUID) -> RuntimeConfigResponse:
        """Return the current safe policy only after a fresh database role read."""

        self.require_role(user_id=actor_user_id, required_role=UserRole.ADMIN)
        active = self._repository.get_active_runtime_config()
        if active is None:
            raise KeyError("runtime config not found")
        return self._runtime_response(active)


    def admit_runtime_call(self) -> RuntimeConfigAdmission:
        """Freeze the active policy before a new Agent run reaches provider work.

        This is intentionally not an admin command: ordinary authenticated users may
        use an already-approved service policy, while only configuration mutation
        requires DB-RBAC.
        """

        self._repository.acquire_runtime_config_lock()
        active = self._repository.get_active_runtime_config()
        if active is None or not active.enabled:
            raise RuntimeAdmissionDenied("reasoning provider is disabled")
        if active.model_alias != "deepseek-flash":
            raise RuntimeAdmissionDenied("reasoning model policy is retired; configure deepseek-flash with current prices")
        if active.single_call_cap_usd <= 0 or active.period_cap_usd <= 0:
            raise RuntimeAdmissionDenied("reasoning provider has no callable budget")
        response = self._runtime_response(active)
        return RuntimeConfigAdmission(
            version_id=response.id, snapshot=self.runtime_snapshot(response)
        )


    @staticmethod
    def runtime_snapshot(config: RuntimeConfigResponse) -> dict[str, object]:
        """The only ledger payload admissible for an already-approved future call."""

        return {
            "version": config.version,
            "provider": config.provider,
            "model_alias": config.model_alias,
            "enabled": config.enabled,
            "single_call_cap_usd": str(config.single_call_cap_usd),
            "period_cap_usd": str(config.period_cap_usd),
            "input_usd_per_m": str(config.input_usd_per_m),
            "output_usd_per_m": str(config.output_usd_per_m),
        }


    @staticmethod
    def _runtime_request_hash(version: AgentRuntimeConfigVersion) -> str:
        return AdminServiceBase._request_hash(
            "runtime_config",
            {
                "provider": version.provider,
                "model_alias": version.model_alias,
                "enabled": version.enabled,
                "single_call_cap_usd": version.single_call_cap_usd,
                "period_cap_usd": version.period_cap_usd,
                "input_usd_per_m": version.input_usd_per_m,
                "output_usd_per_m": version.output_usd_per_m,
                "reason": version.reason,
            },
        )


    @staticmethod
    def _runtime_audit_payload(version: AgentRuntimeConfigVersion) -> dict[str, object]:
        return {
            "version": version.version,
            "provider": version.provider,
            "model_alias": version.model_alias,
            "enabled": version.enabled,
            "single_call_cap_usd": str(version.single_call_cap_usd),
            "period_cap_usd": str(version.period_cap_usd),
            "input_usd_per_m": str(version.input_usd_per_m),
            "output_usd_per_m": str(version.output_usd_per_m),
        }


    @staticmethod
    def _runtime_response(version: AgentRuntimeConfigVersion) -> RuntimeConfigResponse:
        return RuntimeConfigResponse(
            id=version.id,
            version=version.version,
            provider=cast(Literal["deepseek"], version.provider),
            model_alias=cast(Literal["deepseek-v4-flash", "deepseek-flash"], version.model_alias),
            enabled=version.enabled,
            single_call_cap_usd=version.single_call_cap_usd,
            period_cap_usd=version.period_cap_usd,
            input_usd_per_m=version.input_usd_per_m,
            output_usd_per_m=version.output_usd_per_m,
            created_at=version.created_at,
        )
