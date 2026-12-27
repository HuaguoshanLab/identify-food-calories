"""FastAPI application entry point."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from app.planning.selection import MealSelectionPolicy
from app.core.logging import configure_logging, current_request_id, RequestLoggingMiddleware
from app.auth.api import router as auth_router, users_router
from app.admin.api import router as admin_router
from app.agent.api import router as agent_router
from app.records.api import router as meal_records_router
from app.dashboard.api import router as dashboard_router
from app.planning.api import router as planning_profile_router
from app.planning.archive_api import router as planning_archive_router
from app.memory.api import router as memories_router
from app.memory.providers import create_memory_provider
from app.memory.repository import SqlAlchemyMemoryLedgerRepository
from app.memory.service import MemoryService
from app.agent.graph import AgentRuntime, AgentRuntimeFactory, DietPlanningGraph, MealAnalysisGraph, RoutedAgentGraph
from app.agent.supervisor import PostgresLeaseSupervisor
from app.agent.checkpoint_tracing import TracedCheckpointSaver
from app.agent.service import RetentionPolicy
from app.agent.tools import SessionNutritionToolAdapter
from app.accounts.api import router as account_recovery_router
from app.core.config import Settings, get_settings
from app.core.config import runtime_database_url
from app.core.database import create_session_factory
from app.core.provision import verify_runtime_schema
from app.providers.reasoning.factory import create_reasoning_provider
from app.providers.vision.factory import create_vision_provider
from app.providers.vision.ports import VisionModelProvider
from app.images.repository import PrivateTemporaryImageRepository
from app.images.service import ImageSafetyService
from app.core.tracing import TracingRuntime, create_tracing_runtime, tracing_scope, TracingContextMiddleware


class PersistedAgentRuntimeFactory:
    """Create all long-lived runtime resources once; setup remains a deployment CLI concern."""

    def __init__(
        self,
        settings: Settings,
        *,
        retention_now: Callable[[], datetime] | None = None,
        vision_provider: VisionModelProvider | None = None,
    ) -> None:
        self._settings = settings
        self._retention_now = retention_now or (lambda: datetime.now(UTC))
        self._vision_provider = vision_provider
        self._checkpoint_pool: AsyncConnectionPool[AsyncConnection[DictRow]] | None = None
        self._tracing_runtime: TracingRuntime | None = None

    async def create(self) -> AgentRuntime:
        if self._tracing_runtime is None:
            self._tracing_runtime = create_tracing_runtime(self._settings)
        tracing_runtime = self._tracing_runtime
        database_url = runtime_database_url(self._settings)
        session_factory = create_session_factory(self._settings)
        with tracing_scope(tracing_runtime):
            memory_provider = create_memory_provider(self._settings)
            provider = create_reasoning_provider(self._settings, tracing=tracing_runtime)
        tools = SessionNutritionToolAdapter(
            planning_selection_policy=MealSelectionPolicy(max_target_deviation=self._settings.planning_max_target_deviation),
            session_factory=session_factory,
            memory_provider=memory_provider,
            tracing=tracing_runtime,
        )
        with tracing_scope(tracing_runtime):
            vision_provider = self._vision_provider or create_vision_provider(self._settings)
        image_safety = ImageSafetyService(
            tracing=tracing_runtime,
            repository=PrivateTemporaryImageRepository(self._settings.image_temporary_directory),
            max_bytes=self._settings.image_max_bytes,
            max_pixels=self._settings.image_max_pixels,
            ttl_seconds=self._settings.image_ttl_seconds,
        )
        supervisor = PostgresLeaseSupervisor(
            session_factory=session_factory,
            holder_id=f"fastapi-agent-runtime:{uuid.uuid4().hex}",
            lease_duration=timedelta(seconds=60),
            tracing=tracing_runtime,
        )
        await supervisor.start()
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
        from sqlalchemy.engine import make_url

        conninfo = make_url(database_url).set(drivername="postgresql").render_as_string(
            hide_password=False
        )
        # Saver 内部串行使用游标。借出前检查唯一的连接，断线时只换连接，不重放图或写操作。
        pool = AsyncConnectionPool[AsyncConnection[DictRow]](
            conninfo,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row, "connect_timeout": 5},
            min_size=1,
            max_size=1,
            open=False,
            timeout=5,
            check=AsyncConnectionPool.check_connection,
        )
        await pool.open(wait=True, timeout=5)
        self._checkpoint_pool = pool
        saver = AsyncPostgresSaver(
            pool,
            serde=JsonPlusSerializer(pickle_fallback=False, allowed_msgpack_modules=None),
        )
        checkpointer = TracedCheckpointSaver(saver, tracing_runtime)

        async def check_checkpoint_connection() -> None:
            # 业务库和检查点使用不同连接。借出时已探活，无需读取任何用户的会话。
            async with asyncio.timeout(2), pool.connection():
                pass

        meal_graph = MealAnalysisGraph(
            provider=provider,
            vision_provider=vision_provider,
            vision_model_alias=self._settings.qwen_model or "fake-vision-v1",
            vision_pixel_budget=self._settings.vision_max_pixels,
            tools=tools,
            checkpointer=checkpointer,
        )
        graph = RoutedAgentGraph(
            meal_graph=meal_graph,
            diet_planning_graph=DietPlanningGraph(
                provider=provider,
                tools=tools,
                checkpointer=checkpointer,
            ),
        )
        await supervisor.start_retention(
            checkpointer=checkpointer,
            policy=RetentionPolicy(
                checkpoint_event_days=self._settings.retention_checkpoint_event_days,
                audit_days=self._settings.retention_audit_days,
                deletion_due_delta=self._settings.retention_deletion_due_delta,
                poll_interval=timedelta(seconds=self._settings.retention_poll_interval_seconds),
            ),
            image_safety=image_safety,
            memory_provider_work=lambda: _process_memory_provisioning(
                session_factory=session_factory,
                provider=memory_provider,
                settings=self._settings,
                now=self._retention_now,
            ),
            memory_cleanup=lambda: _process_memory_deletions(
                session_factory=session_factory,
                provider=memory_provider,
                settings=self._settings,
                now=self._retention_now,
            ),
            now=self._retention_now,
        )
        return AgentRuntime(
            graph=graph,
            tools=tools,
            checkpointer=checkpointer,
            check_checkpoint_connection=check_checkpoint_connection,
            supervisor=supervisor,
            session_factory=session_factory,
            image_safety=image_safety,
            tracing=tracing_runtime,
        )

    async def close(self, runtime: AgentRuntime | None) -> None:
        try:
            if runtime is not None:
                await cast(PostgresLeaseSupervisor, runtime.supervisor).stop()
        finally:
            if self._checkpoint_pool is not None:
                await self._checkpoint_pool.close()
                self._checkpoint_pool = None
            if self._tracing_runtime is not None:
                try:
                    self._tracing_runtime.flush()
                finally:
                    self._tracing_runtime.shutdown()
                    self._tracing_runtime = None


@asynccontextmanager
async def _agent_lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Give later runtime wiring one lifecycle owner rather than per-request setup."""

    factory: AgentRuntimeFactory = application.state.agent_runtime_factory
    runtime = await factory.create()
    application.state.agent_runtime = runtime
    try:
        yield
    finally:
        await factory.close(runtime)


def create_app(
    settings: Settings | None = None, *, runtime_factory: AgentRuntimeFactory | None = None
) -> FastAPI:
    """Build the HTTP application from already validated runtime settings."""

    active_settings = settings or get_settings()
    configure_logging(active_settings.log_level, active_settings.log_format)
    application = FastAPI(
        title="Food Agent API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=_agent_lifespan,
    )
    application.state.settings = active_settings
    application.state.agent_runtime_factory = runtime_factory or PersistedAgentRuntimeFactory(active_settings)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=active_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
    application.add_middleware(RequestLoggingMiddleware, cors_origins=active_settings.cors_origins)
    application.add_middleware(TracingContextMiddleware)
    application.include_router(auth_router)
    application.include_router(users_router)
    application.include_router(admin_router)
    application.include_router(account_recovery_router)
    application.include_router(agent_router)
    application.include_router(meal_records_router)
    application.include_router(dashboard_router)
    application.include_router(planning_profile_router)
    application.include_router(planning_archive_router)
    application.include_router(memories_router)

    @application.exception_handler(RequestValidationError)
    async def validation_error(
        _request: Request, _error: RequestValidationError
    ) -> JSONResponse:
        # Raw Pydantic errors may contain submitted secrets; expose only a stable code.
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "请求字段不符合要求。",
                    "request_id": current_request_id(),
                }
            },
        )

    @application.exception_handler(Exception)
    async def internal_error(_request: Request, _error: Exception) -> JSONResponse:
        # Provider/database exceptions stay server-side and never become response details.
        return JSONResponse(
            status_code=500,
            headers={"X-Request-ID": _request.state.request_id},
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "服务暂时不可用，请稍后重试。",
                    "request_id": _request.state.request_id,
                }
            },
        )

    @application.get("/api/v1/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": "v1"}

    @application.get("/api/v1/ready", tags=["system"], response_model=None)
    async def ready() -> dict[str, str] | JSONResponse:
        """Prove both runtime initialization and database reachability for deployment probes."""

        runtime = cast(AgentRuntime | None, getattr(application.state, "agent_runtime", None))
        if runtime is None:
            return JSONResponse(status_code=503, content={"status": "unavailable"})

        def probe_database() -> None:
            with cast(Any, runtime.session_factory)() as session:
                verify_runtime_schema(session)

        try:
            await asyncio.to_thread(probe_database)
            await runtime.check_checkpoint_connection()
        except Exception:
            return JSONResponse(status_code=503, content={"status": "unavailable"})
        return {"status": "ready", "version": "v1"}

    return application


def _process_memory_deletions(*, session_factory: Callable[[], Any], provider: object, settings: Settings, now: Callable[[], datetime]) -> tuple[int, int]:
    """Keep external cleanup inside the lifespan-owned PostgreSQL lease cycle."""
    session = session_factory()
    try:
        return MemoryService(
            repository=SqlAlchemyMemoryLedgerRepository(session), provider=cast(Any, provider), now=now,
            commit=session.commit, rollback=session.rollback,
            retry_max_attempts=settings.memory_retry_max_attempts,
            retry_backoff_seconds=settings.memory_retry_backoff_seconds,
        ).process_due_deletions()
    finally:
        session.close()


def _process_memory_provisioning(*, session_factory: Callable[[], Any], provider: object, settings: Settings, now: Callable[[], datetime]) -> tuple[int, int]:
    """The lifespan lease is the only caller that may drain direct-write intents."""
    session = session_factory()
    try:
        return MemoryService(
            repository=SqlAlchemyMemoryLedgerRepository(session), provider=cast(Any, provider), now=now,
            commit=session.commit, rollback=session.rollback,
            retry_max_attempts=settings.memory_retry_max_attempts,
            retry_backoff_seconds=settings.memory_retry_backoff_seconds,
        ).process_due_provisioning()
    finally:
        session.close()


app = create_app()
