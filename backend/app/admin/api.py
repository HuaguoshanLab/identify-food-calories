"""HTTP-only admin probe; authorization truth remains in AdminService."""

from __future__ import annotations

from app.core.logging import current_request_id

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.admin.repository import SqlAlchemyAdminRepository
from app.admin.schemas import (
    AdminAuditPageResponse,
    AdminAuditQuery,
    AdminRunDetailResponse,
    AdminRunMetricsResponse,
    AdminRunPageResponse,
    AdminRunQuery,
    AdminProbeResponse,
    AdminRoleChangeCommand,
    AdminRoleChangeResponse,
    AdminRoleListResponse,
    AdminUserPageResponse,
    AdminUserQuery,
    RuntimeConfigCommand,
    RuntimeConfigResponse,
    ModelServiceSummary,
    ModelServicesResponse,
)
from app.admin.service import (
    AdminAuditCursorInvalid,
    AdminPermissionDenied,
    AdminRoleChangeDenied,
    AdminRunCursorInvalid,
    AdminService,
    RuntimeConfigConflict,
)
from app.auth.api import AuthenticatedPrincipal
from app.auth.models import UserRole
from app.core.database import get_session
from fastapi import Request


router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


def get_admin_service(
    request: Request, session: Session = Depends(get_session)
) -> AdminService:
    """Bind the request transaction without allowing routes to touch ORM models."""

    return AdminService(
        repository=SqlAlchemyAdminRepository(session),
        commit=session.commit,
        rollback=session.rollback,
        cursor_secret=request.app.state.settings.secret_key.get_secret_value(),
    )


@router.get("/probe", response_model=AdminProbeResponse)
def probe(
    principal: AuthenticatedPrincipal,
    admin_service: AdminService = Depends(get_admin_service),
) -> AdminProbeResponse | JSONResponse:
    """Prove the endpoint is protected by session validation plus current DB RBAC."""

    try:
        admin_service.require_role(user_id=principal, required_role=UserRole.ADMIN)
    except AdminPermissionDenied:
        return _forbidden()
    return AdminProbeResponse()


@router.get("/users", response_model=AdminUserPageResponse)
def list_users(principal: AuthenticatedPrincipal, query: AdminUserQuery = Query(), admin_service: AdminService = Depends(get_admin_service)) -> AdminUserPageResponse | JSONResponse:
    try:
        return admin_service.list_users(actor_user_id=principal, query=query)
    except AdminPermissionDenied:
        return _forbidden()


@router.get("/roles", response_model=AdminRoleListResponse)
def list_roles(principal: AuthenticatedPrincipal, admin_service: AdminService = Depends(get_admin_service)) -> AdminRoleListResponse | JSONResponse:
    try:
        return admin_service.list_roles(actor_user_id=principal)
    except AdminPermissionDenied:
        return _forbidden()


@router.patch("/users/{target_user_id}/role", response_model=AdminRoleChangeResponse)
def change_user_role(target_user_id: uuid.UUID, command: AdminRoleChangeCommand, principal: AuthenticatedPrincipal, idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=160), admin_service: AdminService = Depends(get_admin_service)) -> AdminRoleChangeResponse | JSONResponse:
    try:
        return admin_service.change_user_role(actor_user_id=principal, target_user_id=target_user_id, after_role=UserRole(command.role), reason=command.reason, command_key=idempotency_key)
    except AdminPermissionDenied:
        return _forbidden()
    except KeyError as error:
        raise HTTPException(status_code=404, detail="user not found") from error
    except AdminRoleChangeDenied as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post(
    "/runtime-config",
    response_model=RuntimeConfigResponse,
    status_code=status.HTTP_201_CREATED,
)
def configure_runtime(
    command: RuntimeConfigCommand,
    principal: AuthenticatedPrincipal,
    if_match: int = Header(alias="If-Match", ge=0),
    idempotency_key: str = Header(
        alias="Idempotency-Key", min_length=16, max_length=160
    ),
    admin_service: AdminService = Depends(get_admin_service),
) -> RuntimeConfigResponse | JSONResponse:
    """Create an immutable future-only policy version after fresh DB RBAC."""

    try:
        return admin_service.configure_runtime(
            actor_user_id=principal,
            command=command,
            command_key=idempotency_key,
            expected_version=if_match,
        )
    except AdminPermissionDenied:
        return _forbidden()
    except RuntimeConfigConflict as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="runtime config command conflict",
        ) from error


@router.get("/runtime-config", response_model=RuntimeConfigResponse)
def read_runtime_config(
    principal: AuthenticatedPrincipal,
    admin_service: AdminService = Depends(get_admin_service),
) -> RuntimeConfigResponse | JSONResponse:
    """Read the current non-secret policy after current database RBAC."""

    try:
        return admin_service.read_runtime_config(actor_user_id=principal)
    except AdminPermissionDenied:
        return _forbidden()
    except KeyError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="runtime config not found"
        ) from error


@router.get("/model-services", response_model=ModelServicesResponse)
def read_model_services(
    request: Request,
    principal: AuthenticatedPrincipal,
    admin_service: AdminService = Depends(get_admin_service),
) -> ModelServicesResponse | JSONResponse:
    """Return a safe inventory of all model-backed capabilities after fresh DB RBAC."""

    try:
        admin_service.require_role(user_id=principal, required_role=UserRole.ADMIN)
    except AdminPermissionDenied:
        return _forbidden()
    settings = request.app.state.settings
    return ModelServicesResponse(services=(
        ModelServiceSummary(
            capability="text_reasoning",
            provider_label="DeepSeek",
            model_label=settings.deepseek_model or "未配置",
            enabled=settings.reasoning_provider_mode == "deepseek" and bool(settings.deepseek_model),
            configuration_source="admin_policy",
            timeout_seconds=Decimal("20"),
            output_token_cap=800,
        ),
        ModelServiceSummary(
            capability="image_understanding",
            provider_label="阿里云百炼（通义千问）",
            model_label=settings.qwen_model or "未配置",
            enabled=settings.vision_provider_mode == "qwen" and bool(settings.qwen_model),
            configuration_source="server_environment",
            timeout_seconds=settings.vision_timeout_seconds,
            output_token_cap=800,
            pixel_cap=settings.vision_max_pixels,
        ),
    ))


@router.get("/audit", response_model=AdminAuditPageResponse)
def list_audit(
    principal: AuthenticatedPrincipal,
    query: AdminAuditQuery = Query(),
    admin_service: AdminService = Depends(get_admin_service),
) -> AdminAuditPageResponse | JSONResponse:
    """Read minimal audit evidence only after a fresh database role check."""

    try:
        admin_service.require_role(user_id=principal, required_role=UserRole.ADMIN)
        return admin_service.list_audit_events(**query.model_dump())
    except AdminPermissionDenied:
        return _forbidden()
    except AdminAuditCursorInvalid as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid audit cursor",
        ) from error


@router.get("/runs/metrics", response_model=AdminRunMetricsResponse)
def run_metrics(
    principal: AuthenticatedPrincipal,
    query: AdminRunQuery = Query(),
    admin_service: AdminService = Depends(get_admin_service),
) -> AdminRunMetricsResponse | JSONResponse:
    """Use the same validated terminal filters as the runs keyset endpoint."""

    try:
        return admin_service.get_run_metrics(
            actor_user_id=principal, **query.model_dump(exclude={"limit", "cursor"})
        )
    except AdminPermissionDenied:
        return _forbidden()


@router.get("/runs", response_model=AdminRunPageResponse)
def list_runs(
    principal: AuthenticatedPrincipal,
    query: AdminRunQuery = Query(),
    admin_service: AdminService = Depends(get_admin_service),
) -> AdminRunPageResponse | JSONResponse:
    try:
        values = query.model_dump()
        return admin_service.list_agent_runs(actor_user_id=principal, **values)
    except AdminPermissionDenied:
        return _forbidden()
    except AdminRunCursorInvalid as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid run cursor",
        ) from error


@router.get("/runs/{run_id}", response_model=AdminRunDetailResponse)
def get_run(
    run_id: uuid.UUID,
    principal: AuthenticatedPrincipal,
    admin_service: AdminService = Depends(get_admin_service),
) -> AdminRunDetailResponse | JSONResponse:
    try:
        return admin_service.get_agent_run(actor_user_id=principal, run_id=run_id)
    except AdminPermissionDenied:
        return _forbidden()
    except KeyError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="agent run not found"
        ) from error


def _authentication_required() -> JSONResponse:
    return _error(
        status_code=status.HTTP_401_UNAUTHORIZED,
        code="AUTHENTICATION_REQUIRED",
        message="登录状态无效或已过期，请重新登录。",
    )


def _forbidden() -> JSONResponse:
    return _error(
        status_code=status.HTTP_403_FORBIDDEN,
        code="ADMIN_PERMISSION_REQUIRED",
        message="当前账号没有管理员权限。",
    )


def _error(*, status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {"code": code, "message": message, "request_id": current_request_id()}
        },
    )
