"""Application transaction boundary for Agent threads, runs, events and invocations."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol, TypeVar
from functools import partial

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
from app.images.schemas import ValidatedImageReference
from app.agent.ports import AgentRepository, RuntimeConfigAdmitter
from app.agent.state import (
    AgentGraphKind,
    AgentNextAction,
    AgentRuntimeStatus,
    DietPlanningAction,
    DietPlanningState,
    MealAgentState,
    StateImageReference,
)
from app.agent.runtime_errors import AgentRuntimeStageError
from app.agent.schemas import DietPlanningStartCommand
from app.agent.weight import is_household_portion, parse_weight_grams
from app.planning.ports import PlanningCompletionProjectionWriter
from app.planning.archive_ports import PlanArchiveWriter
from app.planning.archive_schemas import PlanArchiveWrite, PlanReport, PlanComponentRecipeEvidence
from langgraph.types import Command
from langgraph.errors import GraphRecursionError


class AgentThreadUnavailable(LookupError):
    """Uniform missing/foreign-thread result; callers must not leak ownership details."""


class MealAlreadySaved(ValueError):
    """A confirmed meal must be edited through its record."""


class InvalidMealCorrection(ValueError):
    """An invalid edit must not replace a usable completed analysis."""


def _validate_corrections(state: MealAgentState, changes: object) -> None:
    known = {item.item_id for item in state.items}
    if not isinstance(changes, dict) or not changes or not changes.keys() <= known:
        raise InvalidMealCorrection
    for change in changes.values():
        if not isinstance(change, dict) or not change:
            raise InvalidMealCorrection
        if set(change) == {"exclude"} and change["exclude"] is True:
            continue
        if not change.keys() <= {"name", "grams"}:
            raise InvalidMealCorrection
        if "name" in change:
            name = change["name"]
            if not isinstance(name, str) or not 0 < len(name.strip()) <= 200:
                raise InvalidMealCorrection
            change["name"] = name.strip()


class AgentCommandConflict(ValueError):
    """A client idempotency key was reused for a different canonical command."""


class AgentLeaseUnavailable(RuntimeError):
    """Another worker currently owns the persisted execution lease."""


class AgentRuntimeAdmissionDenied(RuntimeError):
    """No new provider-facing run may start without an active policy snapshot."""


class PersistedAgentGraph(Protocol):
    """Narrow compiled-graph surface used by the application transaction boundary."""

    async def ainvoke(
        self,
        state: MealAgentState | DietPlanningState,
        *,
        resume: dict[str, object] | None = None,
    ) -> MealAgentState | DietPlanningState: ...

    async def aget_state(
        self, thread_id: object
    ) -> MealAgentState | DietPlanningState | None: ...


GRAPH_VERSION = "meal-agent-graph.v4"
PROMPT_VERSION = "reasoning-parse.v4"
TOOL_VERSION = "nutrition-tools-v1"
VISION_OPERATION_VERSION = "vision-meal.v1"
DIET_PLANNING_GRAPH_VERSION = "diet-planning-graph.v2"
DIET_PLANNING_PROMPT_VERSION = "diet-planning-command.v1"
DIET_PLANNING_TOOL_VERSION = "planning-tools.v2"


def safe_meal_stream_stage(event_type: str) -> str | None:
    """Translate the closed meal ledger vocabulary without exposing graph node names."""

    return {
        "running": "perception",
        "waiting_input": "awaiting_input",
        "tool_calculation": "tool_calculation",
        "validation": "validation",
        "completed_validated": "completed",
        "retryable": "retryable",
        "terminal": "terminal",
    }.get(event_type)


@dataclass(frozen=True, slots=True)
class RetentionPolicy:
    """Explicit retention periods supplied by the validated runtime configuration."""

    checkpoint_event_days: int
    audit_days: int
    deletion_due_delta: timedelta
    poll_interval: timedelta


@dataclass(frozen=True, slots=True)
class RetentionSweep:
    """Tenant-bound work selected by Service before the worker touches the saver."""

    due_deletions: tuple[tuple[uuid.UUID, uuid.UUID], ...]
    inactive_threads: tuple[tuple[uuid.UUID, uuid.UUID, int], ...]
    expired_runs: tuple[tuple[uuid.UUID, uuid.UUID], ...]
    expired_images: tuple[tuple[uuid.UUID, uuid.UUID], ...]
    next_eligible_at: datetime | None


def canonical_command_hash(command: dict[str, object]) -> str:
    """Hash canonical JSON; only the digest reaches durable idempotency metadata."""

    payload = json.dumps(command, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


T = TypeVar("T")


class AgentService:
    """Coordinates durable Agent state while keeping graph and ORM concerns separate."""

    def __init__(
        self,
        *,
        repository: AgentRepository,
        now: Callable[[], datetime] | None = None,
        commit: Callable[[], None] | None = None,
        rollback: Callable[[], None] | None = None,
        planning_completion_writer: PlanningCompletionProjectionWriter | None = None,
        planning_archive_writer: PlanArchiveWriter | None = None,
        runtime_config_admitter: RuntimeConfigAdmitter | None = None,
    ) -> None:
        self.sync_runner: Callable[[Callable[[], Any]], Awaitable[Any]] | None = None
        self._repository = repository
        self._now = now or (lambda: datetime.now(UTC))
        self._commit = commit or (lambda: None)
        self._rollback = rollback or (lambda: None)
        self._planning_completion_writer = planning_completion_writer
        self._planning_archive_writer = planning_archive_writer
        self._runtime_config_admitter = runtime_config_admitter

    async def run_sync(self, action: Callable[[], T]) -> T:
        if self.sync_runner is None:
            return action()
        return await self.sync_runner(action)

    def create_thread(self, *, user_id: uuid.UUID, thread_id: uuid.UUID | None = None) -> AgentThread:
        if thread_id is not None:
            existing = self._repository.get_thread_for_user(thread_id=thread_id, user_id=user_id)
            if existing is not None and existing.deleted_at is None:
                return existing
        now = self._now()
        thread = self._repository.add_thread(
            AgentThread(
                id=thread_id or uuid.uuid4(),
                user_id=user_id,
                status="open",
                revision=0,
                created_at=now,
                last_activity_at=now,
                deleted_at=None,
            )
        )
        self._commit_or_rollback()
        return thread

    def get_thread(self, *, thread_id: uuid.UUID, user_id: uuid.UUID) -> AgentThread:
        thread = self._repository.get_thread_for_user(thread_id=thread_id, user_id=user_id)
        if thread is None or thread.deleted_at is not None:
            raise AgentThreadUnavailable("agent thread is unavailable")
        return thread

    def meal_report_with_record(
        self, *, run: AgentRun, report: dict[str, object]
    ) -> dict[str, object]:
        """Project current record status without changing the original analysis event."""
        link = self._repository.get_analysis_record_link(
            thread_id=run.thread_id, user_id=run.user_id, run_id=run.id,
        )
        if link is None:
            return report
        record_id, deleted = link
        if deleted:
            return {**report, "record_deleted": True}
        return {**report, "saved_record_id": str(record_id)}

    def find_reusable_run(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, command_key: str,
        canonical_command: dict[str, object],
    ) -> AgentRun | None:
        """Resolve an acknowledged command before interpreting newer checkpoint state."""
        self.get_thread(thread_id=thread_id, user_id=user_id)
        existing = self._repository.get_run_for_command_for_user(
            thread_id=thread_id, user_id=user_id, command_key=command_key,
        )
        if existing is not None and existing.command_hash != canonical_command_hash(canonical_command):
            raise AgentCommandConflict("idempotency key payload mismatch")
        return existing

    def create_or_reuse_run(
        self,
        *,
        thread_id: uuid.UUID,
        user_id: uuid.UUID,
        command_key: str,
        canonical_command: dict[str, object],
        graph_kind: AgentGraphKind = AgentGraphKind.MEAL_ANALYSIS,
        runtime_config_version_id: uuid.UUID | None = None,
        runtime_config_snapshot: dict[str, object] | None = None,
    ) -> AgentRun:
        thread = self._repository.get_thread_for_user(
            thread_id=thread_id, user_id=user_id, for_update=True
        )
        if thread is None or thread.deleted_at is not None:
            raise AgentThreadUnavailable("agent thread is unavailable")
        command_hash = canonical_command_hash(canonical_command)
        existing = self._repository.get_run_for_command_for_user(
            thread_id=thread_id,
            user_id=user_id,
            command_key=command_key,
            for_update=True,
        )
        if existing is not None:
            if existing.command_hash != command_hash:
                raise AgentCommandConflict("idempotency key payload mismatch")
            # Lease admission uses a different connection and must never wait on our own row lock.
            self._commit_or_rollback()
            return existing
        if graph_kind is AgentGraphKind.MEAL_ANALYSIS and self._repository.get_analysis_record_link(
            thread_id=thread_id, user_id=user_id,
        ) is not None:
            raise MealAlreadySaved()
        if graph_kind is AgentGraphKind.DIET_PLANNING and self._planning_archive_writer is not None:
            self._planning_archive_writer.check_admission(user_id=user_id, thread_id=thread_id)
        if self._runtime_config_admitter is not None:
            if runtime_config_version_id is not None or runtime_config_snapshot is not None:
                raise ValueError("runtime config is injected by the admission port")
            admission = self._runtime_config_admitter.admit_runtime_call()
            runtime_config_version_id = admission.version_id
            runtime_config_snapshot = admission.snapshot
        self._validate_runtime_config_snapshot(
            version_id=runtime_config_version_id, snapshot=runtime_config_snapshot
        )
        now = self._now()
        run = self._repository.add_run(
            AgentRun(
                id=uuid.uuid4(),
                thread_id=thread_id,
                user_id=user_id,
                command_key=command_key,
                command_hash=command_hash,
                status="accepted",
                graph_version=(DIET_PLANNING_GRAPH_VERSION if graph_kind is AgentGraphKind.DIET_PLANNING else GRAPH_VERSION),
                prompt_version=(DIET_PLANNING_PROMPT_VERSION if graph_kind is AgentGraphKind.DIET_PLANNING else PROMPT_VERSION),
                tool_version=(DIET_PLANNING_TOOL_VERSION if graph_kind is AgentGraphKind.DIET_PLANNING else TOOL_VERSION),
                model_provider=None,
                model_version=None,
                runtime_config_version_id=runtime_config_version_id,
                runtime_config_snapshot=runtime_config_snapshot,
                graph_steps=0,
                model_calls=0,
                tool_calls=0,
                elapsed_ms=0,
                estimated_cost_usd=Decimal("0"),
                failure_code=None,
                created_at=now,
                updated_at=now,
                finished_at=None,
            )
        )
        thread.last_activity_at = now
        thread.revision += 1
        self._commit_or_rollback()
        return run

    async def execute_run(
        self,
        *,
        run_id: uuid.UUID,
        user_id: uuid.UUID,
        graph: PersistedAgentGraph,
        input_text: str | None = None,
        image_reference: StateImageReference | None = None,
        resume_payload: dict[str, object] | None = None,
        planning_command: DietPlanningStartCommand | None = None,
        graph_kind: AgentGraphKind = AgentGraphKind.MEAL_ANALYSIS,
    ) -> AgentRun:
        """Execute one accepted run after tenant ownership has been checked by the caller.

        The command body is transient: durable records receive only event type, progress and the
        deterministic report.  Provider request text and state messages never enter the ledger.
        """

        run = await self.run_sync(partial(self._prepare_run, run_id=run_id, user_id=user_id,
                                          resume_payload=resume_payload, graph_kind=graph_kind))
        if run.status == "completed" and resume_payload is None:
            return run
        try:
            try:
                previous = await graph.aget_state(run.thread_id)
            except Exception as error:
                return await self.run_sync(partial(self._fail_run,
                    run=run, user_id=user_id, code="RUNTIME_FAILURE",
                    stage="checkpoint_load", error_class=type(error).__name__[:80],
                ))
            if resume_payload is None and input_text is None and image_reference is None and planning_command is None:
                return await self.run_sync(partial(self._fail_run,
                    run=run, user_id=user_id, code="MISSING_AGENT_COMMAND"
                ))
            if resume_payload is not None and previous is not None:
                # Command is intentionally constructed at the API/service recovery boundary.  The
                # graph consumes only its validated JSON body and therefore never needs HTTP or ORM.
                command: Command = Command(resume=resume_payload)
                state = previous.model_copy(
                    update={
                        "run_id": run.id,
                        "tool_version": run.tool_version,
                        # Meal graph treats invalid answers as a no-op: preserve waiting
                        # so an input mistake cannot fall through to a terminal failure.
                        "status": previous.status if isinstance(previous, MealAgentState) else AgentRuntimeStatus.ACCEPTED,
                    }
                )
                finished = await graph.ainvoke(state, resume=command.resume)
            elif planning_command is not None:
                state = DietPlanningState(
                    user_id=user_id, thread_id=run.thread_id, run_id=run.id,
                    command_key=run.command_key, profile=planning_command.profile,
                    preferences=planning_command.preferences, save_profile=planning_command.save_profile,
                    graph_version=run.graph_version, prompt_version=run.prompt_version,
                    tool_version=run.tool_version, next_action=DietPlanningAction.READ_CONTEXT,
                    status=AgentRuntimeStatus.ACCEPTED,
                )
                finished = await graph.ainvoke(state)
            elif input_text is not None:
                state = MealAgentState(
                    user_id=user_id,
                    thread_id=run.thread_id,
                    run_id=run.id,
                    messages=(input_text,),
                    graph_version=run.graph_version,
                    prompt_version=run.prompt_version,
                    tool_version=run.tool_version,
                    next_action=AgentNextAction.PARSE,
                    status=AgentRuntimeStatus.ACCEPTED,
                )
                finished = await graph.ainvoke(state)
            elif image_reference is not None:
                state = MealAgentState(
                    user_id=user_id,
                    thread_id=run.thread_id,
                    run_id=run.id,
                    graph_version=run.graph_version,
                    prompt_version=run.prompt_version,
                    tool_version=run.tool_version,
                    next_action=AgentNextAction.VISION,
                    vision_image=image_reference,
                    vision_request_key=f"{run.id.hex}-{image_reference.image_id.hex}",
                    vision_invocation_status="prepared",
                    status=AgentRuntimeStatus.ACCEPTED,
                )
                finished = await graph.ainvoke(state)
            else:
                return await self.run_sync(partial(self._fail_run,
                    run=run, user_id=user_id, code="CHECKPOINT_UNAVAILABLE"
                ))
        except GraphRecursionError:
            return await self.run_sync(partial(self._fail_run,run=run, user_id=user_id, code="GRAPH_RECURSION_LIMIT"))
        except AgentRuntimeStageError as error:
            return await self.run_sync(partial(self._fail_run,
                run=run, user_id=user_id, code="RUNTIME_FAILURE",
                stage=error.stage, error_class=error.error_class,
            ))
        except Exception as error:
            # A failed provider/checkpoint call must never strand a run in "running".
            return await self.run_sync(partial(self._fail_run,
                run=run, user_id=user_id, code="RUNTIME_FAILURE",
                stage="graph_execution", error_class=type(error).__name__[:80],
            ))
        return await self.run_sync(partial(self._finish_run, run=run, user_id=user_id,
                                          previous=previous, finished=finished, graph_kind=graph_kind))

    def _prepare_run(self, *, run_id: uuid.UUID, user_id: uuid.UUID,
                     resume_payload: dict[str, object] | None, graph_kind: AgentGraphKind) -> AgentRun:
        run = self._repository.get_run_for_user(run_id=run_id, user_id=user_id, for_update=True)
        if run is None:
            raise AgentThreadUnavailable("agent run is unavailable")
        if run.status == "completed" and resume_payload is None:
            self._commit_or_rollback()
            return run
        self.get_thread(thread_id=run.thread_id, user_id=user_id)
        run.status = "running"
        run.updated_at = self._now()
        self._commit_or_rollback()
        self.append_safe_event(
            thread_id=run.thread_id,
            user_id=user_id,
            run_id=run.id,
            event_type=(DietPlanningAction.READ_CONTEXT.value if graph_kind is AgentGraphKind.DIET_PLANNING else "running"),
            payload={},
            safe_summary=("正在读取本次资料与饮食偏好。" if graph_kind is AgentGraphKind.DIET_PLANNING else "分析任务正在运行。"),
        )
        return run

    def _finish_run(self, *, run: AgentRun, user_id: uuid.UUID,
                    previous: MealAgentState | DietPlanningState | None,
                    finished: MealAgentState | DietPlanningState, graph_kind: AgentGraphKind) -> AgentRun:
        refreshed_run = self._repository.get_run_for_user(run_id=run.id, user_id=user_id, for_update=True)
        assert refreshed_run is not None
        run = refreshed_run
        if isinstance(finished, MealAgentState):
            self._sync_vision_invocation(state=finished, user_id=user_id)
        # A correction may create a new ledger run from an old thread checkpoint.  The state
        # counters deliberately remain cumulative for the safety limit, while each AgentRun must
        # record only work charged to that run; otherwise resumed model calls look duplicated.
        prior_budget = previous.budget if previous is not None else None
        run.graph_steps = max(
            run.graph_steps,
            finished.budget.graph_steps - (prior_budget.graph_steps if prior_budget else 0),
        )
        run.model_calls = max(
            run.model_calls,
            finished.budget.model_calls - (prior_budget.model_calls if prior_budget else 0),
        )
        run.tool_calls = max(
            run.tool_calls,
            finished.budget.tool_calls - (prior_budget.tool_calls if prior_budget else 0),
        )
        run.elapsed_ms = max(
            run.elapsed_ms,
            finished.budget.active_elapsed_ms - (prior_budget.active_elapsed_ms if prior_budget else 0),
        )
        run.estimated_cost_usd = max(
            run.estimated_cost_usd,
            finished.budget.estimated_cost_usd - (prior_budget.estimated_cost_usd if prior_budget else Decimal("0")),
        )
        run.updated_at = self._now()
        self._append_actual_stage_events(
            run=run, user_id=user_id, state=finished, graph_kind=graph_kind
        )
        # append_safe_event commits the run and its payload together. A separate
        # status commit lets a browser read 'completed' before the report exists.
        if finished.status is AgentRuntimeStatus.WAITING_INPUT:
            run.status = "waiting_input"
            run.finished_at = None
            self.append_safe_event(
                thread_id=run.thread_id,
                user_id=user_id,
                run_id=run.id,
                event_type=(DietPlanningAction.NEEDS_INPUT.value if graph_kind is AgentGraphKind.DIET_PLANNING else "waiting_input"),
                payload={"report": finished.report or {}},
                safe_summary=("请确认或补充资料后继续规划。" if graph_kind is AgentGraphKind.DIET_PLANNING else "需要补充信息后才能继续分析。"),
            )
            return run
        if finished.status is AgentRuntimeStatus.LIMIT_REACHED:
            run.status = "limit_reached"
            run.failure_code = "LIMIT_REACHED"
            run.finished_at = run.updated_at
            self.append_safe_event(
                thread_id=run.thread_id,
                user_id=user_id,
                run_id=run.id,
                event_type="terminal",
                payload={"report": finished.report or {}},
                safe_summary=("规划已达到有界调整上限。" if graph_kind is AgentGraphKind.DIET_PLANNING else "分析已达到本次运行上限。"),
            )
            return run
        if finished.status is AgentRuntimeStatus.COMPLETED and finished.report is not None:
            if graph_kind is AgentGraphKind.DIET_PLANNING and isinstance(finished, DietPlanningState):
                if not isinstance(finished, DietPlanningState) or finished.target is None:
                    return self._fail_run(
                        run=run, user_id=user_id, code="PLANNING_COMPLETION_INVALID"
                    )
                if self._planning_completion_writer is None:
                    # A completed planning run without a durable projection would let a later
                    # consumer guess from profile data, so this execution must fail closed.
                    return self._fail_run(
                        run=run, user_id=user_id, code="PLANNING_PROJECTION_UNAVAILABLE"
                    )
                try:
                    self._planning_completion_writer.record_validated_completion(
                        user_id=user_id,
                        run_id=run.id,
                        thread_id=run.thread_id,
                        target=finished.target,
                        source_profile=finished.profile,
                    )
                except Exception:
                    self._rollback()
                    reloaded = self._repository.get_run_for_user(
                        run_id=run.id, user_id=user_id, for_update=True
                    )
                    assert reloaded is not None
                    return self._fail_run(
                        run=reloaded, user_id=user_id, code="PLANNING_PROJECTION_FAILED"
                    )
            if isinstance(finished, DietPlanningState) and self._planning_archive_writer is not None:
                try:
                    if finished.target is None:
                        raise ValueError("completed plan requires a target")
                    thread = self.get_thread(thread_id=run.thread_id, user_id=user_id)
                    self._planning_archive_writer.record_completion(PlanArchiveWrite(
                        user_id=user_id, run_id=run.id, thread_id=run.thread_id,
                        started_at=thread.created_at, report=PlanReport.model_validate(finished.report),
                        recipe_ids=tuple(identity for meal in finished.meals for identity in meal.source_recipe_ids),
                        component_recipes=tuple(PlanComponentRecipeEvidence(
                            recipe_id=item.recipe_id,
                            recipe_version=f"managed-candidate.v{item.recipe_revision}",
                            catalog_version=item.catalog_version,
                            audit_version=f"candidate-revision.v{item.recipe_revision}",
                        ) for meal in finished.meals for item in meal.items),
                        target_version=finished.target.policy_version, formula_version=finished.target.formula_version,
                        graph_version=finished.graph_version, tool_version=finished.tool_version,
                    ))
                except Exception:
                    self._rollback()
                    reloaded = self._repository.get_run_for_user(run_id=run.id, user_id=user_id, for_update=True)
                    assert reloaded is not None
                    return self._fail_run(run=reloaded, user_id=user_id, code="PLAN_ARCHIVE_FAILED")
            run.status = "completed"
            run.finished_at = run.updated_at
            payload: dict[str, object] = {"report": finished.report}
            if isinstance(finished, MealAgentState):
                # Keep the basis alongside the validated event, outside the public
                # report. Saving a resized meal must not introduce a second rounding.
                bases = {
                    item.item_id: item.original_serving for item in finished.items
                    if item.original_serving is not None and item.nutrients is not None
                }
                if bases:
                    payload["original_servings"] = bases
            self.append_safe_event(
                thread_id=run.thread_id,
                user_id=user_id,
                run_id=run.id,
                event_type="completed_validated",
                payload=payload,
                safe_summary=("一日三餐计划已生成。" if graph_kind is AgentGraphKind.DIET_PLANNING else "分析报告已生成。"),
            )
            return run
        run.status = "failed"
        run.failure_code = (
            "OUTCOME_UNKNOWN"
            if isinstance(finished, MealAgentState) and finished.vision_invocation_status == "outcome_unknown"
            else "VISION_ANALYSIS_FAILED"
            if isinstance(finished, MealAgentState) and finished.vision_image is not None
            else "ANALYSIS_NOT_COMPLETED"
        )
        run.finished_at = run.updated_at
        self.append_safe_event(
            thread_id=run.thread_id,
            user_id=user_id,
            run_id=run.id,
            event_type=("terminal" if graph_kind is AgentGraphKind.DIET_PLANNING else "retryable"),
            payload={"report": finished.report or {}},
            safe_summary=("规划无法完成；请修改资料或咨询专业人士。" if graph_kind is AgentGraphKind.DIET_PLANNING else "分析未能完成。"),
        )
        return run

    def fail_dispatched_run(
        self, *, run_id: uuid.UUID, user_id: uuid.UUID, code: str
    ) -> AgentRun | None:
        """Ensure a detached infrastructure failure cannot strand an accepted run."""

        run = self._repository.get_run_for_user(
            run_id=run_id, user_id=user_id, for_update=True
        )
        if run is None or run.status in {"completed", "waiting_input", "limit_reached"}:
            self._commit_or_rollback()
            return run
        return self._fail_run(
            run=run, user_id=user_id, code=code,
            stage="dispatch", error_class="DetachedExecutionFailure",
        )

    def _fail_run(
        self, *, run: AgentRun, user_id: uuid.UUID, code: str,
        stage: str | None = None, error_class: str | None = None,
    ) -> AgentRun:
        """Persist a stable failure category without exposing library/provider exception text."""

        run.status = "failed"
        run.failure_code = code
        run.failure_stage = stage
        run.failure_class = error_class
        run.finished_at = self._now()
        run.updated_at = run.finished_at
        self._commit_or_rollback()
        self.append_safe_event(
            thread_id=run.thread_id,
            user_id=user_id,
            run_id=run.id,
            event_type=("terminal" if code in {"MISSING_AGENT_COMMAND", "CHECKPOINT_UNAVAILABLE", "GRAPH_RECURSION_LIMIT"} else "retryable"),
            payload={"run_id": str(run.id), "failure_code": code},
            safe_summary="分析暂时无法完成，请稍后重试。",
        )
        return run

    def _append_actual_stage_events(
        self,
        *,
        run: AgentRun,
        user_id: uuid.UUID,
        state: MealAgentState | DietPlanningState,
        graph_kind: AgentGraphKind,
    ) -> None:
        """Persist coarse progress only after the bounded graph work actually occurred.

        Tool summaries are already allowlisted digests. Their names select a user stage only;
        action, digest, report, provider output, and State never cross into the event payload.
        """

        names = tuple(summary.tool_name for summary in state.tool_summaries)
        if graph_kind is AgentGraphKind.DIET_PLANNING:
            calculated = any(
                name in {"calculate_targets", "compose_plan", "replace_planning_slot"}
                for name in names
            )
            validated = "validate_plan" in names
        else:
            calculated = any(name.startswith("calculate:") for name in names)
            validated = any(name.startswith("validate:") for name in names)
        if calculated:
            self.append_safe_event(
                thread_id=run.thread_id,
                user_id=user_id,
                run_id=run.id,
                event_type="tool_calculation",
                payload={},
                safe_summary="正在通过受控工具计算营养信息。",
            )
        if validated:
            self.append_safe_event(
                thread_id=run.thread_id,
                user_id=user_id,
                run_id=run.id,
                event_type="validation",
                payload={},
                safe_summary="正在校验计算结果与安全约束。",
            )

    async def resume_payload_for_text(
        self, *, graph: PersistedAgentGraph, thread_id: uuid.UUID, text: str,
        graph_kind: AgentGraphKind = AgentGraphKind.MEAL_ANALYSIS,
    ) -> dict[str, object] | None:
        """Turn the existing public text command into a narrow validated resume payload.

        The frozen API contract deliberately has no raw graph-state field.  The UI can submit a
        JSON object for multi-question controls, while a one-question text answer remains usable.
        Invalid text returns ``None`` and leaves the checkpoint waiting.
        """

        state = await graph.aget_state(thread_id)
        if state is None:
            return None
        if graph_kind is AgentGraphKind.DIET_PLANNING:
            if isinstance(state, DietPlanningState) and state.status in {
                AgentRuntimeStatus.COMPLETED, AgentRuntimeStatus.WAITING_INPUT
            }:
                if state.status is AgentRuntimeStatus.COMPLETED:
                    return {"feedback": text}
                if state.pending_recipe_candidates:
                    try:
                        candidate = json.loads(text)
                    except json.JSONDecodeError:
                        return None
                    if (
                        isinstance(candidate, dict)
                        and set(candidate) == {"recipe_id", "recipe_revision"}
                        and isinstance(candidate.get("recipe_id"), str)
                        and type(candidate.get("recipe_revision")) is int
                        and candidate["recipe_revision"] >= 1
                    ):
                        return candidate
                    return None
                if state.pending_food_candidates:
                    try:
                        candidate = json.loads(text)
                    except json.JSONDecodeError:
                        return None
                    if (
                        isinstance(candidate, dict)
                        and set(candidate) == {"candidate_id", "catalog_version"}
                        and isinstance(candidate.get("candidate_id"), str)
                        and isinstance(candidate.get("catalog_version"), str)
                    ):
                        return candidate
                    return None
                if state.report and state.report.get("input_choices"):
                    return {"slot": text.casefold()}
                return {"feedback": text}
            return None
        if isinstance(state, DietPlanningState):
            return None
        try:
            candidate = json.loads(text)
        except json.JSONDecodeError:
            candidate = None
        if isinstance(candidate, dict) and set(candidate) <= {"answers", "corrections"}:
            if "corrections" in candidate:
                if "answers" in candidate or state.status != AgentRuntimeStatus.COMPLETED:
                    raise InvalidMealCorrection
                _validate_corrections(state, candidate["corrections"])
            # Reject bad weights before changing run/lease/checkpoint state. Both UI JSON
            # and plain single-answer input share exactly one conversion contract.
            portion_ids = {q.item_id for q in state.clarification_questions if q.field == "grams"}
            for kind, entries in candidate.items():
                if isinstance(entries, dict):
                    for item_id, answer in entries.items():
                        if isinstance(answer, dict) and "grams" in answer and answer.get("exclude") is not True:
                            if kind == "answers" and item_id in portion_ids and is_household_portion(answer["grams"]):
                                answer["portion"] = answer.pop("grams").strip()
                            else:
                                answer["grams"] = format(parse_weight_grams(answer["grams"]), "f")
            return candidate
        if state.next_action is AgentNextAction.ASK_USER and len(state.clarification_questions) == 1:
            question = state.clarification_questions[0]
            if question.field == "grams" and is_household_portion(text):
                return {"answers": {question.item_id: {"portion": text.strip()}}}
            if question.field in {"grams", "edible_portion"}:
                return {"answers": {question.item_id: {"grams": format(parse_weight_grams(text), "f")}}}
            if question.field == "preparation":
                name = text.strip()
                return {"answers": {question.item_id: {"name": name}}} if 0 < len(name) <= 200 else None
            if question.field == "food":
                normalized = " ".join(text.casefold().split())
                for index, food in enumerate(question.candidates, start=1):
                    if normalized in {str(index), " ".join(food.label.casefold().split())}:
                        return {"answers": {question.item_id: {"candidate_id": str(food.food_id)}}}
        return None

    def append_safe_event(
        self,
        *,
        thread_id: uuid.UUID,
        user_id: uuid.UUID,
        run_id: uuid.UUID | None,
        event_type: str,
        payload: dict[str, object],
        safe_summary: str,
    ) -> AgentEvent:
        self.get_thread(thread_id=thread_id, user_id=user_id)
        if run_id is not None and self._repository.get_run_for_user(run_id=run_id, user_id=user_id) is None:
            raise AgentThreadUnavailable("agent run is unavailable")
        event = self._repository.add_event(
            AgentEvent(
                id=uuid.uuid4(),
                thread_id=thread_id,
                run_id=run_id,
                user_id=user_id,
                seq=self._repository.next_event_seq_for_thread_for_user(
                    thread_id=thread_id, user_id=user_id
                ),
                event_type=event_type,
                payload=payload,
                safe_summary=safe_summary,
                created_at=self._now(),
            )
        )
        self._commit_or_rollback()
        return event

    def latest_run_and_events(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, after_seq: int = 0
    ) -> tuple[AgentThread, AgentRun | None, list[AgentEvent]]:
        """Return only tenant-filtered business ledger data for snapshot/SSE presenters."""

        thread = self.get_thread(thread_id=thread_id, user_id=user_id)
        return (
            thread,
            self._repository.get_latest_run_for_thread_for_user(
                thread_id=thread_id, user_id=user_id
            ),
            self._repository.list_events_for_thread_for_user(
                thread_id=thread_id, user_id=user_id, after_seq=after_seq
            ),
        )

    def prepare_invocation(
        self,
        *,
        run_id: uuid.UUID,
        user_id: uuid.UUID,
        node_name: str,
        item_key: str,
        input_version: str,
        operation_version: str,
        request_hash: str,
    ) -> AgentInvocation:
        run = self._repository.get_run_for_user(run_id=run_id, user_id=user_id, for_update=True)
        if run is None:
            raise AgentThreadUnavailable("agent run is unavailable")
        existing = self._repository.get_invocation_for_user_for_update(
            run_id=run_id,
            user_id=user_id,
            node_name=node_name,
            item_key=item_key,
            input_version=input_version,
            operation_version=operation_version,
            request_hash=request_hash,
        )
        if existing is not None:
            return existing
        now = self._now()
        invocation = self._repository.add_invocation(
            AgentInvocation(
                id=uuid.uuid4(),
                thread_id=run.thread_id,
                run_id=run.id,
                user_id=user_id,
                node_name=node_name,
                item_key=item_key,
                input_version=input_version,
                operation_version=operation_version,
                request_hash=request_hash,
                runtime_config_version_id=run.runtime_config_version_id,
                price_cap_snapshot=self._price_cap_snapshot(run.runtime_config_snapshot),
                status="prepared",
                attempt=0,
                cost_usd=Decimal("0"),
                safe_result_digest=None,
                failure_code=None,
                created_at=now,
                updated_at=now,
            )
        )
        self._commit_or_rollback()
        return invocation

    @staticmethod
    def _validate_runtime_config_snapshot(
        *, version_id: uuid.UUID | None, snapshot: dict[str, object] | None
    ) -> None:
        """Reject unsafe caller data before it can become durable ledger metadata."""

        if (version_id is None) != (snapshot is None):
            raise ValueError("runtime config version and snapshot must be supplied together")
        if snapshot is None:
            return
        allowed = {
            "version", "provider", "model_alias", "enabled", "single_call_cap_usd",
            "period_cap_usd", "input_usd_per_m", "output_usd_per_m",
        }
        if set(snapshot) != allowed or any("key" in key or "endpoint" in key for key in snapshot):
            raise ValueError("runtime config snapshot contains unsupported or sensitive fields")

    @staticmethod
    def _price_cap_snapshot(snapshot: dict[str, object] | None) -> dict[str, object] | None:
        if snapshot is None:
            return None
        return {
            key: snapshot[key]
            for key in ("single_call_cap_usd", "period_cap_usd", "input_usd_per_m", "output_usd_per_m")
        }

    def record_validated_image(
        self,
        *,
        thread_id: uuid.UUID,
        run_id: uuid.UUID,
        user_id: uuid.UUID,
        reference: ValidatedImageReference,
    ) -> AgentImage:
        """Persist only an already-normalized image handle after proving tenant/run binding."""

        thread = self._repository.get_thread_for_user(
            thread_id=thread_id, user_id=user_id, for_update=True
        )
        run = self._repository.get_run_for_user(run_id=run_id, user_id=user_id, for_update=True)
        if thread is None or thread.deleted_at is not None or run is None or run.thread_id != thread_id:
            raise AgentThreadUnavailable("agent thread is unavailable")
        now = self._now()
        image = self._repository.add_image(
            AgentImage(
                id=uuid.uuid4(),
                thread_id=thread_id,
                run_id=run_id,
                user_id=user_id,
                digest_sha256=reference.digest_sha256,
                mime_type=reference.mime_type,
                width=reference.width,
                height=reference.height,
                byte_size=reference.byte_size,
                locator=reference.locator,
                status="ready",
                expires_at=reference.expires_at,
                deleted_at=None,
                created_at=now,
                updated_at=now,
            )
        )
        self._commit_or_rollback()
        return image

    def get_image_reference(
        self, *, thread_id: uuid.UUID, image_id: uuid.UUID, user_id: uuid.UUID
    ) -> tuple[AgentImage, ValidatedImageReference]:
        image = self._repository.get_image_for_thread_for_user(
            thread_id=thread_id, image_id=image_id, user_id=user_id
        )
        if image is None or image.deleted_at is not None or image.status not in {"ready", "processing"}:
            raise AgentThreadUnavailable("agent image is unavailable")
        return image, ValidatedImageReference(
            digest_sha256=image.digest_sha256,
            mime_type=image.mime_type,  # type: ignore[arg-type]
            width=image.width,
            height=image.height,
            byte_size=image.byte_size,
            locator=image.locator,
            created_at=image.created_at,
            expires_at=image.expires_at,
        )

    def get_image_for_run(self, *, run_id: uuid.UUID, user_id: uuid.UUID) -> AgentImage | None:
        """Expose an existing opaque image record only after the run's tenant check."""

        if self._repository.get_run_for_user(run_id=run_id, user_id=user_id) is None:
            raise AgentThreadUnavailable("agent run is unavailable")
        return self._repository.get_image_for_run_for_user(run_id=run_id, user_id=user_id)

    def images_for_thread_cleanup(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID
    ) -> tuple[tuple[AgentImage, ValidatedImageReference], ...]:
        # Pending user deletion deliberately hides the thread from public reads. Cleanup still
        # needs the same tenant-filtered records before the FK cascade removes their handles.
        images = self._repository.list_images_for_thread_for_user(
            thread_id=thread_id, user_id=user_id
        )
        return tuple((image, _image_reference(image)) for image in images)

    def image_for_cleanup(
        self, *, image_id: uuid.UUID, user_id: uuid.UUID
    ) -> tuple[AgentImage, ValidatedImageReference] | None:
        image = self._repository.get_image_for_user(image_id=image_id, user_id=user_id)
        if image is None or image.deleted_at is not None:
            return None
        return image, _image_reference(image)

    def prepare_vision_invocation(
        self,
        *,
        image_id: uuid.UUID,
        run_id: uuid.UUID,
        user_id: uuid.UUID,
        request_key: str,
        model_alias: str,
    ) -> AgentVisionInvocation:
        """Create/reuse a safe invocation record; unknown outcomes are never reset here."""

        image = self._repository.get_image_for_user(image_id=image_id, user_id=user_id, for_update=True)
        run = self._repository.get_run_for_user(run_id=run_id, user_id=user_id, for_update=True)
        if image is None or run is None or image.run_id != run_id or image.thread_id != run.thread_id:
            raise AgentThreadUnavailable("agent image is unavailable")
        existing = self._repository.get_vision_invocation_for_image_for_update(
            image_id=image_id, user_id=user_id, request_key=request_key
        )
        if existing is not None:
            return existing
        now = self._now()
        invocation = self._repository.add_vision_invocation(
            AgentVisionInvocation(
                id=uuid.uuid4(),
                image_id=image_id,
                thread_id=image.thread_id,
                run_id=run_id,
                user_id=user_id,
                request_key=request_key,
                model_alias=model_alias,
                provider_request_id=None,
                status="prepared",
                attempt=0,
                cost_cny=Decimal("0"),
                safe_result_digest=None,
                failure_code=None,
                created_at=now,
                updated_at=now,
            )
        )
        image.status = "processing"
        image.updated_at = now
        self._commit_or_rollback()
        return invocation

    def mark_image_deleted(self, *, image_id: uuid.UUID, user_id: uuid.UUID) -> AgentImage:
        """Record a completed filesystem deletion; callers perform the irreversible I/O first."""

        image = self._repository.get_image_for_user(image_id=image_id, user_id=user_id, for_update=True)
        if image is None:
            raise AgentThreadUnavailable("agent image is unavailable")
        now = self._now()
        image.status = "deleted"
        image.deleted_at = now
        image.updated_at = now
        self._commit_or_rollback()
        return image

    def mark_image_deletion_failed(self, *, image_id: uuid.UUID, user_id: uuid.UUID) -> AgentImage:
        """Keep a retryable lifecycle record when filesystem deletion could not be confirmed."""

        image = self._repository.get_image_for_user(image_id=image_id, user_id=user_id, for_update=True)
        if image is None:
            raise AgentThreadUnavailable("agent image is unavailable")
        image.status = "delete_failed"
        image.updated_at = self._now()
        self._commit_or_rollback()
        return image

    def _sync_vision_invocation(self, *, state: MealAgentState, user_id: uuid.UUID) -> None:
        """Persist only the completed safe invocation envelope after its checkpoint is durable."""

        if state.vision_image is None or not state.vision_request_key:
            return
        invocation = self._repository.get_vision_invocation_for_image_for_update(
            image_id=state.vision_image.image_id,
            user_id=user_id,
            request_key=state.vision_request_key,
        )
        if invocation is None:
            return
        now = self._now()
        invocation.status = state.vision_invocation_status or "failed"
        invocation.attempt = max(invocation.attempt, state.vision_attempts, 1)
        invocation.updated_at = now
        if state.vision_metadata is not None:
            invocation.model_alias = state.vision_metadata.model_alias
            invocation.provider_request_id = state.vision_metadata.provider_request_id
            invocation.cost_cny = state.vision_metadata.cost_cny
            invocation.safe_result_digest = hashlib.sha256(
                json.dumps(
                    [item.model_dump(mode="json") for item in state.items],
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
        elif invocation.status == "outcome_unknown":
            invocation.failure_code = "PROVIDER_OUTCOME_UNKNOWN"
        else:
            invocation.failure_code = "VISION_PROVIDER_FAILURE"
        self._commit_or_rollback()

    def claim_lease(
        self,
        *,
        run_id: uuid.UUID,
        user_id: uuid.UUID,
        holder_id: str,
        duration: timedelta,
    ) -> AgentLease:
        if duration <= timedelta(0):
            raise ValueError("lease duration must be positive")
        if self._repository.get_run_for_user(run_id=run_id, user_id=user_id, for_update=True) is None:
            raise AgentThreadUnavailable("agent run is unavailable")
        now = self._now()
        lease = self._repository.get_lease_for_run_for_update(run_id=run_id, user_id=user_id)
        # A claim is an execution attempt, not a renewal. No second caller may enter while
        # ownership is live, even if a process accidentally reuses the same holder label.
        if lease is not None and lease.expires_at > now:
            raise AgentLeaseUnavailable("agent run is leased")
        if lease is None:
            lease = self._repository.add_lease(
                AgentLease(
                    id=uuid.uuid4(),
                    run_id=run_id,
                    holder_id=holder_id,
                    acquired_at=now,
                    expires_at=now + duration,
                )
            )
        else:
            lease.holder_id = holder_id
            lease.acquired_at = now
            lease.expires_at = now + duration
        self._commit_or_rollback()
        return lease

    def release_lease(
        self, *, run_id: uuid.UUID, user_id: uuid.UUID, holder_id: str
    ) -> None:
        """Release only the exact attempt that acquired the live lease."""

        lease = self._repository.get_lease_for_run_for_update(
            run_id=run_id, user_id=user_id
        )
        if lease is None or lease.holder_id != holder_id:
            self._commit_or_rollback()
            return
        self._repository.delete_lease(lease)
        self._commit_or_rollback()

    def request_thread_deletion(
        self,
        *,
        thread_id: uuid.UUID,
        user_id: uuid.UUID,
        policy: RetentionPolicy,
    ) -> AgentDeletionIntent:
        """Persist an idempotent deletion deadline before a worker can act on it."""

        thread = self._repository.get_thread_for_user(
            thread_id=thread_id, user_id=user_id, for_update=True
        )
        if thread is None:
            raise AgentThreadUnavailable("agent thread is unavailable")
        existing = self._repository.get_deletion_intent_for_thread_for_user(
            thread_id=thread_id, user_id=user_id, for_update=True
        )
        if existing is not None:
            return existing
        requested_at = self._now()
        thread.status = "deleted"
        thread.deleted_at = requested_at
        thread.revision += 1
        intent = self._repository.add_deletion_intent(
            AgentDeletionIntent(
                id=uuid.uuid4(),
                thread_id=thread_id,
                user_id=user_id,
                status="pending",
                requested_at=requested_at,
                # Leave one bounded scheduler interval before the externally visible 24h SLA.
                purge_after=requested_at + policy.deletion_due_delta,
                completed_at=None,
            )
        )
        self._commit_or_rollback()
        return intent

    def retention_sweep(self, *, policy: RetentionPolicy) -> RetentionSweep:
        """Select exactly scoped expired records; callers own saver I/O and process leasing."""

        now = self._now()
        due_deletions = tuple(
            (intent.thread_id, intent.user_id)
            for intent in self._repository.list_due_deletion_intents(due_at=now)
        )
        inactive_threads = tuple(
            (thread.id, thread.user_id, thread.revision)
            for thread in self._repository.list_threads_inactive_before(
                cutoff=now - timedelta(days=policy.checkpoint_event_days)
            )
        )
        expired_runs = tuple(
            (run.id, run.user_id)
            for run in self._repository.list_runs_updated_before(
                cutoff=now - timedelta(days=policy.audit_days)
            )
        )
        expired_images = tuple(
            (image.id, image.user_id)
            for image in self._repository.list_images_expiring_before(cutoff=now)
        )
        candidates = [
            self._repository.earliest_pending_deletion_at(),
            _add_days(self._repository.earliest_thread_activity_at(), policy.checkpoint_event_days),
            _add_days(self._repository.earliest_run_updated_at(), policy.audit_days),
            self._repository.earliest_image_expiry_at(),
        ]
        return RetentionSweep(
            due_deletions=due_deletions,
            inactive_threads=inactive_threads,
            expired_runs=expired_runs,
            expired_images=expired_images,
            next_eligible_at=min((item for item in candidates if item is not None), default=None),
        )

    def finalize_thread_deletion(self, *, thread_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        """Delete only the exact tenant/thread after its saver namespace is gone."""

        deleted = self._repository.delete_thread_for_user(thread_id=thread_id, user_id=user_id)
        self._commit_or_rollback()
        return deleted

    def prepare_checkpoint_cleanup(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, revision: int, cutoff: datetime,
    ) -> bool:
        # Keep the row lock through saver deletion and ledger commit. A new command
        # must not advance the revision while its previous checkpoint is removed.
        thread = self._repository.get_thread_for_user(
            thread_id=thread_id, user_id=user_id, for_update=True,
        )
        return bool(
            thread is not None and thread.deleted_at is None
            and thread.revision == revision and thread.last_activity_at <= cutoff
            and (thread.checkpoint_cleared_revision is None or thread.checkpoint_cleared_revision < revision)
        )

    def purge_expired_thread_events(
        self, *, thread_id: uuid.UUID, user_id: uuid.UUID, revision: int,
    ) -> int:
        thread = self._repository.get_thread_for_user(
            thread_id=thread_id, user_id=user_id, for_update=True,
        )
        if thread is None or thread.revision != revision:
            raise AgentCommandConflict("checkpoint cleanup revision changed")
        deleted = self._repository.delete_events_for_thread_for_user(
            thread_id=thread_id, user_id=user_id
        )
        thread.checkpoint_cleared_revision = revision
        self._commit_or_rollback()
        return deleted

    def purge_expired_run(self, *, run_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        deleted = self._repository.delete_run_for_user(run_id=run_id, user_id=user_id)
        self._commit_or_rollback()
        return deleted

    def _commit_or_rollback(self) -> None:
        try:
            self._commit()
        except Exception:
            self._rollback()
            raise


def _add_days(value: datetime | None, days: int) -> datetime | None:
    return value + timedelta(days=days) if value is not None else None


def _image_reference(image: AgentImage) -> ValidatedImageReference:
    return ValidatedImageReference(
        digest_sha256=image.digest_sha256,
        mime_type=image.mime_type,  # type: ignore[arg-type]
        width=image.width,
        height=image.height,
        byte_size=image.byte_size,
        locator=image.locator,
        created_at=image.created_at,
        expires_at=image.expires_at,
    )
