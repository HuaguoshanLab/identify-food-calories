"""Public admin API contracts, separate from SQLAlchemy audit state."""

import uuid
from decimal import Decimal
from datetime import datetime
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class AdminProbeResponse(BaseModel):
    """Minimal backend-only proof that database RBAC granted access."""

    status: Literal["ADMIN_ACCESS_GRANTED"] = "ADMIN_ACCESS_GRANTED"


class AdminUserQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    search: str = Field(default="", max_length=320)
    role: Literal["user", "admin"] | None = None
    status: Literal["active", "inactive", "unverified"] | None = None
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=20, ge=1, le=100)

    @field_validator("search")
    @classmethod
    def normalize_search(cls, value: str) -> str:
        return value.strip().lower()


class AdminUserResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    email: str
    email_verified_at: datetime | None
    is_active: bool
    role: Literal["user", "admin"]
    created_at: datetime
    updated_at: datetime


class AdminUserPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: list[AdminUserResponse]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)


class AdminRoleResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Literal["user", "admin"]
    label: str
    description: str
    account_count: int = Field(ge=0)
    permissions: list[str]


class AdminRoleListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: list[AdminRoleResponse]


class AdminRoleChangeCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Literal["user", "admin"]
    reason: str = Field(min_length=1, max_length=500)
    confirm: Literal[True]

    @field_validator("reason")
    @classmethod
    def normalize_role_reason(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("reason must not be blank")
        return normalized


class AdminRoleChangeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    audit_id: uuid.UUID
    target_user_id: uuid.UUID
    before_role: Literal["user", "admin"]
    after_role: Literal["user", "admin"]
    occurred_at: datetime


class AdminAuditEventResponse(BaseModel):
    """Allowlisted audit projection; it cannot grow into a raw event payload."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    actor_identifier: str
    actor_label: str = Field(min_length=1, max_length=320)
    occurred_at: datetime
    action: str
    object_type: str
    object_id: str
    reason: str
    before: dict[str, object]
    after: dict[str, object]
    related_version: str | None
    command_key: str


class AdminAuditPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: list[AdminAuditEventResponse]
    next_cursor: str | None


class RuntimeConfigCommand(BaseModel):
    """Allowlisted, non-secret input for a future provider policy version."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: Literal["deepseek"]
    model_alias: Literal["deepseek-flash"]
    enabled: bool
    single_call_cap_usd: Decimal = Field(ge=0, le=1000, max_digits=12, decimal_places=6)
    period_cap_usd: Decimal = Field(ge=0, le=100000, max_digits=12, decimal_places=6)
    input_usd_per_m: Decimal = Field(ge=0, le=1000, max_digits=12, decimal_places=6)
    output_usd_per_m: Decimal = Field(ge=0, le=1000, max_digits=12, decimal_places=6)
    reason: str = Field(min_length=1, max_length=500)
    confirm: Literal[True]

    @field_validator("reason")
    @classmethod
    def normalize_runtime_reason(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("reason must not be blank")
        return normalized


class RuntimeConfigResponse(BaseModel):
    """Safe immutable configuration projection; no resolver secret can reach HTTP."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    version: int = Field(gt=0)
    provider: Literal["deepseek"]
    model_alias: Literal["deepseek-v4-flash", "deepseek-flash"]
    enabled: bool
    single_call_cap_usd: Decimal
    period_cap_usd: Decimal
    input_usd_per_m: Decimal
    output_usd_per_m: Decimal
    created_at: datetime


class ModelServiceSummary(BaseModel):
    """Non-secret operational facts for one configured model capability."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    capability: Literal["text_reasoning", "image_understanding"]
    provider_label: str = Field(min_length=1, max_length=80)
    model_label: str = Field(min_length=1, max_length=128)
    enabled: bool
    configuration_source: Literal["admin_policy", "server_environment"]
    timeout_seconds: Decimal = Field(gt=0, max_digits=6, decimal_places=2)
    output_token_cap: int | None = Field(default=None, ge=1, le=100_000)
    pixel_cap: int | None = Field(default=None, ge=1)


class ModelServicesResponse(BaseModel):
    """Complete safe model-service inventory; never contains credentials or endpoints."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    services: tuple[ModelServiceSummary, ...] = Field(min_length=2, max_length=2)


class AdminAuditQuery(BaseModel):
    """Bounded, read-only filters accepted by the audit timeline."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=16, max_length=500)
    action: str | None = Field(default=None, max_length=80)
    object_type: str | None = Field(default=None, max_length=80)
    object_id: str | None = Field(default=None, max_length=160)
    actor: str | None = Field(default=None, max_length=320)
    reason: str | None = Field(default=None, max_length=500)
    occurred_after: datetime | None = None
    occurred_before: datetime | None = None

    @field_validator("action", "object_type", "object_id", "actor", "reason")
    @classmethod
    def normalize_optional_filter(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("filter must not be blank")
        return normalized


class AdminRunQuery(BaseModel):
    """Bounded filters for terminal Agent ledger evidence only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=16, max_length=500)
    occurred_after: datetime | None = None
    occurred_before: datetime | None = None
    status: Literal["completed", "failed", "limit_reached"] | None = None
    graph_version: str | None = Field(default=None, min_length=1, max_length=80)
    model: str | None = Field(default=None, min_length=3, max_length=201)
    failure_node: str | None = Field(default=None, min_length=1, max_length=80)
    failure_code: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def validate_terminal_window_and_model(self) -> "AdminRunQuery":
        if (
            self.occurred_after is not None
            and self.occurred_before is not None
            and self.occurred_after > self.occurred_before
        ):
            raise ValueError("occurred_after must not be after occurred_before")
        if self.model is not None and self.model.count(":") != 1:
            raise ValueError("model must use provider:model_version")
        return self


class AdminRunMetricsResponse(BaseModel):
    """Shared server-side terminal-run metrics; browsers do not recalculate them."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    terminal_count: int = Field(ge=0)
    failure_ratio: Decimal = Field(ge=0, le=1)
    p50_elapsed_ms: int | None = Field(default=None, ge=0)
    p95_elapsed_ms: int | None = Field(default=None, ge=0)
    total_cost_usd: Decimal = Field(ge=0)
    from_: datetime = Field(serialization_alias="from", validation_alias="from")
    to: datetime


class AdminRunDetailResponse(BaseModel):
    """Whitelist projection: no email, raw request/image, body, State, or secrets."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    status: Literal["completed", "failed", "limit_reached"]
    graph_version: str
    model_provider: str | None
    model_version: str | None
    graph_steps: int = Field(ge=0)
    model_calls: int = Field(ge=0)
    tool_calls: int = Field(ge=0)
    elapsed_ms: int = Field(ge=0)
    estimated_cost_usd: Decimal = Field(ge=0)
    failure_code: str | None
    failure_stage: str | None = Field(default=None, max_length=80)
    failure_class: str | None = Field(default=None, max_length=80)
    finished_at: datetime
    invocations: list["AdminRunInvocationResponse"] = Field(default_factory=list)


class AdminRunInvocationResponse(BaseModel):
    """Allowlisted tool/node outcome; provider inputs and bodies never cross this boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    node_name: str
    status: Literal["prepared", "completed", "failed", "outcome_unknown"]
    attempt: int = Field(ge=0)
    cost_usd: Decimal = Field(ge=0)
    failure_code: str | None
    safe_result_digest: str | None


class AdminRunPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: list[AdminRunDetailResponse]
    next_cursor: str | None
