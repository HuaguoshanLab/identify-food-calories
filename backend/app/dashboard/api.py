"""Authenticated HTTP boundary for strict dashboard read projections."""

from __future__ import annotations

from collections.abc import Generator
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.admin.repository import SqlAlchemyAdminRepository
from app.admin.service import AdminService, RuntimeAdmissionDenied
from app.auth.api import AuthenticatedPrincipal
from app.core.config import get_settings
from app.core.database import get_session
from app.dashboard.repository import SqlAlchemyDashboardRepository
from app.dashboard.schemas import DashboardHistoryPage, DashboardOverview, WeeklyReviewPublicResponse
from app.dashboard.service import (
    DashboardService,
    DashboardTimezonePreconditionError,
    InvalidDashboardCursor,
    WeeklyReviewService,
    WeeklyReviewWeekStartInvalid,
)
from app.dashboard.weekly_review import WeeklyReviewRuntime
from app.planning.repository import SqlAlchemyPlanningProfileRepository
from app.providers.reasoning.factory import create_reasoning_provider
from app.core.tracing import current_tracing


router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])
SessionDependency = Annotated[Session, Depends(get_session)]


def get_dashboard_service(session: SessionDependency) -> Generator[DashboardService, None, None]:
    """Composition injects the planning-owned narrow reader, never a profile into dashboard code."""
    yield DashboardService(
        repository=SqlAlchemyDashboardRepository(session),
        target_port=SqlAlchemyPlanningProfileRepository(session),
        cursor_secret=get_settings().secret_key.get_secret_value(),
    )


ServiceDependency = Annotated[DashboardService, Depends(get_dashboard_service)]


def get_weekly_review_service(session: SessionDependency) -> Generator[WeeklyReviewService, None, None]:
    """Compose facts cache and bounded graph below the HTTP boundary."""
    settings = get_settings()
    policies = AdminService(repository=SqlAlchemyAdminRepository(session))

    def admit() -> WeeklyReviewRuntime | None:
        try:
            policy = policies.admit_runtime_call()
        except RuntimeAdmissionDenied:
            return None
        return WeeklyReviewRuntime.from_policy(
            policy=policy,
            provider_mode="fake" if settings.app_env == "test" else settings.reasoning_provider_mode,
            provider_factory=lambda: create_reasoning_provider(
                settings, runtime_config=policy.snapshot, tracing=current_tracing(),
            ),
        )

    repository = SqlAlchemyDashboardRepository(session)
    yield WeeklyReviewService(
        repository=repository,
        cache_repository=repository,
        admit=admit,
        commit=session.commit,
        rollback=session.rollback,
    )


WeeklyReviewServiceDependency = Annotated[WeeklyReviewService, Depends(get_weekly_review_service)]


@router.get(
    "/overview", operation_id="getDashboardOverview", response_model=DashboardOverview,
    response_model_exclude_none=True,
)
def get_overview(
    principal: AuthenticatedPrincipal, service: ServiceDependency
) -> DashboardOverview:
    try:
        return service.get_overview(user_id=principal)
    except DashboardTimezonePreconditionError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Dashboard statistics timezone confirmation is required.",
        ) from None


@router.get(
    "/history", operation_id="getDashboardHistory", response_model=DashboardHistoryPage,
    response_model_exclude_none=True,
)
def get_history(
    principal: AuthenticatedPrincipal,
    service: ServiceDependency,
    cursor: str | None = Query(default=None, min_length=1, max_length=1024),
    limit: int = Query(default=20, ge=1, le=50),
) -> DashboardHistoryPage:
    try:
        return service.get_history(user_id=principal, cursor=cursor, limit=limit)
    except InvalidDashboardCursor:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Dashboard cursor is invalid.") from None


@router.get("/weekly-review", operation_id="getWeeklyReview", response_model=WeeklyReviewPublicResponse)
def get_weekly_review(
    principal: AuthenticatedPrincipal,
    service: WeeklyReviewServiceDependency,
    week_start: date | None = Query(default=None),
) -> WeeklyReviewPublicResponse:
    return _public_weekly_review(
        service=service, user_id=principal, week_start=week_start, refresh=False
    )


@router.post("/weekly-review/refresh", operation_id="refreshWeeklyReview", response_model=WeeklyReviewPublicResponse)
def refresh_weekly_review(
    principal: AuthenticatedPrincipal,
    service: WeeklyReviewServiceDependency,
    week_start: date | None = Query(default=None),
) -> WeeklyReviewPublicResponse:
    return _public_weekly_review(
        service=service, user_id=principal, week_start=week_start, refresh=True
    )


def _public_weekly_review(
    *, service: WeeklyReviewService, user_id, week_start: date | None, refresh: bool
) -> WeeklyReviewPublicResponse:
    try:
        return service.get_public_weekly_review(
            user_id=user_id, week_start=week_start, refresh=refresh
        )
    except DashboardTimezonePreconditionError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Dashboard statistics timezone confirmation is required.",
        ) from None
    except WeeklyReviewWeekStartInvalid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="week_start must be a completed local Monday.",
        ) from None
