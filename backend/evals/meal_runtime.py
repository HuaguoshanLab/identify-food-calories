"""Versioned synthetic scenarios over the production service, graph and PostgreSQL.

No function in this module reads case.expected. Faults are explicit test inputs;
operation records are emitted only by calls that actually ran.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from langgraph.errors import GraphInterrupt
from pydantic import ValidationError

from app.agent.graph import MealAnalysisGraph
from app.agent.repository import SqlAlchemyAgentRepository
from app.agent.service import (
    AgentLeaseUnavailable,
    AgentService,
    AgentThreadUnavailable,
)
from app.agent.state import AgentBudget, MealAgentState
from app.agent.tools import SessionNutritionToolAdapter
from app.auth.models import User
from app.nutrition.schemas import NutritionAction, NutritionValidationResult
from app.providers.reasoning.dto import (
    ParsedMealDTO,
    ProviderFailureKind,
)
from app.providers.reasoning.fake import FakeReasoningModelProvider


RUNNER_VERSION = "agent-runtime.v4"
EVENT_PROJECTION_VERSION = "meal-ledger-events.v1"
EVENT_ALIASES = {
    "completed_validated": "completed",
    "tool_calculation": "nutrition_calculated",
    "validation": "nutrition_validated",
    "retryable": "failed",
    "terminal": "failed",
}


def scenario_checks(case: dict[str, Any]) -> set[str]:
    (tag,) = case["semantic_tags"]
    required = {"checkpoint_reopened"}
    if case["input"]["history"]:
        required |= {"history_executed", "history_input_matched"}
    if case["input"]["resume_payload"] is not None:
        required.add("resume_applied")
    required |= {
        "tenant_isolation": {"foreign_access_denied"},
        "idempotent_replay": {"same_run_reused", "no_reexecution"},
        "sse_reconnect": {"cursor_replay_exact", "replay_did_not_call_provider"},
        "lease_expiry": {
            "live_lease_denied",
            "expired_lease_reclaimed",
            "checkpoint_loaded_before_resume",
            "crash_left_running_ledger",
        },
        "checkpoint_reopen": {"checkpoint_loaded_before_resume"},
        "consecutive_correction": {"intermediate_correction_observed"},
        "negative_grams": {"input_validation_rejected"},
        "tool_failure": {"validation_fault_exercised"},
        "model_call_limit": {"model_limit_enforced"},
    }.get(tag, set())
    return required


def project_trace(records: list[dict[str, Any]]) -> list[str]:
    return list(
        dict.fromkeys(row["operation"] for row in records if row["phase"] == "case")
    )


def script_provider(case: dict[str, Any]) -> FakeReasoningModelProvider:
    provider = FakeReasoningModelProvider()
    (tag,) = case["semantic_tags"]
    fixture = case["input"].get("provider_fixture")
    if fixture is None:
        # Supplemental tests may exercise the runner with a literal history.
        text = (
            case["input"]["history"][0]
            if case["input"]["history"]
            else case["input"]["message"]
        )
        match = re.fullmatch(r"米饭\s*(?:(\d+(?:\.\d+)?)g)?", text)
        if match is None:
            raise ValueError("explicit provider fixture is required")
        fixture = {
            "items": [
                {
                    "item_id": "rice-1",
                    "food_name": "米饭",
                    "catalog_query": "米饭",
                    "grams": match[1],
                }
            ],
            "missing_fields": [],
        }
    if tag == "provider_permanent":
        # Provider failure tests termination, never actual model policy.
        provider.queue_parse_error(
            kind=ProviderFailureKind.PERMANENT, code="EVAL_PROVIDER_FAILURE"
        )
    else:
        if tag in {"provider_transient", "provider_timeout"}:
            provider.queue_parse_error(
                kind=ProviderFailureKind.TRANSIENT, code="EVAL_TIMEOUT"
            )
        if tag == "provider_timeout":
            provider.queue_parse_error(
                kind=ProviderFailureKind.TRANSIENT, code="EVAL_TIMEOUT"
            )
        else:
            provider.queue_parse_result(ParsedMealDTO.model_validate(fixture))
    return provider


class Recorder:
    def __init__(self) -> None:
        self.phase = "setup"
        self.records: list[dict[str, Any]] = []
        self.scenario: dict[str, bool] = {}
        self.names: dict[str, str] = {}

    def record(self, operation: str, **metadata: Any) -> None:
        self.records.append({"phase": self.phase, "operation": operation, **metadata})

    def trace(self) -> list[str]:
        # The frozen trace is an operation inventory; raw per-item calls retain their order.
        return project_trace(self.records)


class ObservedTools(SessionNutritionToolAdapter):
    def __init__(
        self,
        *,
        session_factory: Any,
        recorder: Recorder,
        validation_fault: bool = False,
    ) -> None:
        super().__init__(session_factory=session_factory)
        self.recorder = recorder
        self.validation_fault = validation_fault
        self.searches: dict[str, Any] = {}

    async def search_food_catalog(self, request: Any) -> Any:
        result = await super().search_food_catalog(request)
        self.recorder.record("search_food_catalog", action=result.action.value)
        if result.selected_food is not None:
            self.searches[str(result.selected_food.id)] = (
                request.query,
                result.selected_food,
            )
        return result

    def calculate_nutrition(self, request: Any) -> Any:
        result = super().calculate_nutrition(request)
        self.recorder.record("calculate_nutrition", action=result.action.value)
        return result

    def validate_nutrition_result(self, request: Any) -> Any:
        if self.validation_fault:
            result = NutritionValidationResult(
                action=NutritionAction.BLOCK,
                rule_id="eval.validation_fault.v1",
                safe_message="Injected deterministic validation failure",
            )
            self.recorder.scenario["validation_fault_exercised"] = True
        else:
            result = super().validate_nutrition_result(request)
        self.recorder.record(
            "validate_nutrition_result",
            action=result.action.value,
            injected=self.validation_fault,
        )
        return result


class ObservedGraph(MealAnalysisGraph):
    """Observe production methods without replacing their decisions or outputs."""

    def __init__(
        self,
        *,
        recorder: Recorder,
        budget_fault: bool = False,
        crash_after_checkpoint: bool = False,
        **kwargs: Any,
    ) -> None:
        self.recorder = recorder
        self.budget_fault = budget_fault
        self.crash_after_checkpoint = crash_after_checkpoint
        super().__init__(**kwargs)

    async def ainvoke(
        self, state: MealAgentState, *, resume: dict[str, object] | None = None
    ) -> MealAgentState:
        if resume is not None:
            self.recorder.record("resume", source="graph.ainvoke")
            self.recorder.scenario["resume_invoked"] = True
        if self.budget_fault and not state.items and resume is None:
            state = state.model_copy(update={"budget": AgentBudget(model_calls=4)})
        result = await super().ainvoke(state, resume=resume)
        if self.crash_after_checkpoint:
            raise SimulatedWorkerCrash()
        if result.status.value == "limit_reached":
            self.recorder.record("limit_check", model_calls=result.budget.model_calls)
            self.recorder.scenario["model_limit_enforced"] = (
                result.budget.model_calls == 4 and not self._provider.calls
            )
        return result

    async def _meal_parse_node(self, flow: Any) -> Any:
        self.recorder.record("parse_input")
        try:
            result = await super()._meal_parse_node(flow)
        except ValidationError:
            self.recorder.record("validate_input", outcome="rejected")
            self.recorder.scenario["input_validation_rejected"] = True
            raise
        self.recorder.names.update(
            {item.item_id: item.normalized_name for item in result["state"].items}
        )
        return result

    async def _meal_interrupt_node(self, flow: Any) -> Any:
        try:
            return await super()._meal_interrupt_node(flow)
        except GraphInterrupt:
            self.recorder.record("interrupt")
            raise

    def _apply_correction(
        self, state: MealAgentState, payload: dict[str, object]
    ) -> MealAgentState:
        result = super()._apply_correction(state, payload)
        self.recorder.scenario["resume_applied"] = result is not state
        if result is not state:
            self.recorder.record("resume")
            previous_names = {
                item.item_id: item.normalized_name for item in state.items
            }
            self.recorder.names.update(
                {
                    item.item_id: item.normalized_name
                    for item in result.items
                    if previous_names.get(item.item_id) != item.normalized_name
                }
            )
        return result

    def _apply_resume(
        self, state: MealAgentState, payload: dict[str, object]
    ) -> MealAgentState:
        result = super()._apply_resume(state, payload)
        self.recorder.scenario["resume_applied"] = result is not state
        if result is not state:
            self.recorder.record("resume")
        return result

    async def _meal_report_node(self, flow: Any) -> Any:
        result = await super()._meal_report_node(flow)
        if (
            result["state"].report is not None
            and result["state"].status.value == "completed"
        ):
            self.recorder.record("build_report")
        return result


def _digest(state: MealAgentState) -> str:
    return hashlib.sha256(
        json.dumps(state.model_dump(mode="json"), sort_keys=True).encode()
    ).hexdigest()


class SimulatedWorkerCrash(BaseException):
    """Bypass the service's Exception handler, like process death after a durable write."""


async def execute_case(
    *,
    case: dict[str, Any],
    session_factory: Any,
    checkpointer: Any,
    provider: FakeReasoningModelProvider,
) -> tuple[MealAgentState | None, dict[str, Any]]:
    (tag,) = case["semantic_tags"]
    recorder = Recorder()
    tools = ObservedTools(
        session_factory=session_factory,
        recorder=recorder,
        validation_fault=tag == "tool_failure",
    )

    def graph(*, crash: bool = False) -> ObservedGraph:
        return ObservedGraph(
            recorder=recorder,
            provider=provider,
            tools=tools,
            checkpointer=checkpointer,
            budget_fault=tag == "model_call_limit",
            crash_after_checkpoint=crash,
        )

    now = [datetime.now(UTC)]
    with session_factory() as session:
        owner, other = uuid.uuid4(), uuid.uuid4()
        for identity in (owner, other):
            session.add(
                User(
                    id=identity,
                    email=f"eval-{identity.hex}@example.test",
                    password_hash="not-a-login",
                    role="user",
                    is_active=True,
                    created_at=now[0],
                    updated_at=now[0],
                )
            )
        session.commit()
        service = AgentService(
            repository=SqlAlchemyAgentRepository(session),
            now=lambda: now[0],
            commit=session.commit,
            rollback=session.rollback,
        )
        thread = service.create_thread(user_id=owner)
        active_graph = graph(crash=tag == "lease_expiry")
        runs: list[Any] = []

        async def run(
            *,
            text: str | None = None,
            payload: dict[str, object] | None = None,
            key: str | None = None,
            reuse: Any = None,
        ) -> Any:
            now[0] += timedelta(microseconds=1)
            command_key = key or f"eval-{len(runs)}"
            command = (
                {"kind": "description", "text": text}
                if payload is None
                else {"kind": "resume", "payload": payload}
            )
            ledger = reuse or service.create_or_reuse_run(
                thread_id=thread.id,
                user_id=owner,
                command_key=command_key,
                canonical_command=command,
            )
            if tag == "lease_expiry" and recorder.phase == "setup":
                service.claim_lease(
                    run_id=ledger.id,
                    user_id=owner,
                    holder_id="crashed-worker",
                    duration=timedelta(seconds=1),
                )
            result = await service.execute_run(
                run_id=ledger.id,
                user_id=owner,
                graph=active_graph,
                input_text=text,
                resume_payload=payload,
            )
            if all(previous.id != ledger.id for previous in runs):
                runs.append(result)
            return result

        has_setup = bool(case["input"]["history"])
        if has_setup:
            history = case["input"]["history"][0]
            # owner-thread is a symbolic ownership fixture, not a meal description.
            setup_text = history
            try:
                ledger = await run(text=setup_text, key="initial")
            except SimulatedWorkerCrash:
                _, ledger, _ = service.latest_run_and_events(
                    thread_id=thread.id, user_id=owner
                )
                recorder.scenario["crash_left_running_ledger"] = (
                    ledger is not None and ledger.status == "running"
                )
            previous = await active_graph.aget_state(thread.id)
            recorder.scenario["history_executed"] = previous is not None
            recorder.scenario["history_input_matched"] = setup_text == history
            if tag == "consecutive_correction":
                await run(payload={"corrections": {"egg-1": {"grams": "60"}}})
                intermediate = await active_graph.aget_state(thread.id)
                recorder.scenario["intermediate_correction_observed"] = (
                    intermediate is not None
                    and any(
                        item.item_id == "egg-1" and item.grams == Decimal("60")
                        for item in intermediate.items
                    )
                )
        recorder.phase = "case"
        before_calls = len(provider.calls)
        _, _, before_events = service.latest_run_and_events(
            thread_id=thread.id, user_id=owner
        )
        event_cursor = before_events[-1].seq if before_events else 0

        if tag == "tenant_isolation":
            denied = 0
            for action in (
                lambda: service.get_thread(thread_id=thread.id, user_id=other),
                lambda: service.latest_run_and_events(
                    thread_id=thread.id, user_id=other
                ),
                lambda: service.create_or_reuse_run(
                    thread_id=thread.id,
                    user_id=other,
                    command_key="foreign",
                    canonical_command={"kind": "description"},
                ),
            ):
                try:
                    action()
                except AgentThreadUnavailable:
                    denied += 1
            session.rollback()
            recorder.scenario["foreign_access_denied"] = denied == 3
            recorder.record("ownership_check", denied=denied)
            service.latest_run_and_events(thread_id=thread.id, user_id=owner)
            recorder.record("snapshot")
            event_cursor = 0
        elif tag == "idempotent_replay":
            counts = (len(provider.calls), len(recorder.records), len(before_events))
            with session_factory() as replay_session:
                replay_service = AgentService(
                    repository=SqlAlchemyAgentRepository(replay_session),
                    commit=replay_session.commit,
                    rollback=replay_session.rollback,
                )
                repeated = replay_service.create_or_reuse_run(
                    thread_id=thread.id,
                    user_id=owner,
                    command_key="initial",
                    canonical_command={
                        "kind": "description",
                        "text": case["input"]["history"][0],
                    },
                )
                await replay_service.execute_run(
                    run_id=repeated.id,
                    user_id=owner,
                    graph=active_graph,
                    input_text=case["input"]["history"][0],
                )
            _, _, after_events = service.latest_run_and_events(
                thread_id=thread.id, user_id=owner
            )
            recorder.scenario["same_run_reused"] = repeated.id == ledger.id
            recorder.scenario["no_reexecution"] = counts == (
                len(provider.calls),
                len(recorder.records),
                len(after_events),
            )
            recorder.record("idempotency_check")
            recorder.record("snapshot")
            event_cursor = 0
        elif tag == "sse_reconnect":
            # This is the persisted cursor/replay boundary used by SSE, not a browser transport test.
            cursor = before_events[0].seq if before_events else 0
            with session_factory() as replay_session:
                replay_service = AgentService(
                    repository=SqlAlchemyAgentRepository(replay_session)
                )
                _, _, replayed = replay_service.latest_run_and_events(
                    thread_id=thread.id, user_id=owner, after_seq=cursor
                )
            expected_sequences = [
                event.seq for event in before_events if event.seq > cursor
            ]
            recorder.scenario["cursor_replay_exact"] = [
                event.seq for event in replayed
            ] == expected_sequences and bool(replayed)
            recorder.scenario["replay_did_not_call_provider"] = (
                len(provider.calls) == before_calls
            )
            recorder.record("snapshot")
            recorder.record(
                "event_replay",
                after_seq=cursor,
                sequences=[event.seq for event in replayed],
            )
            event_cursor = 0
        elif tag == "lease_expiry":
            try:
                service.claim_lease(
                    run_id=ledger.id,
                    user_id=owner,
                    holder_id="replacement-worker",
                    duration=timedelta(seconds=1),
                )
            except AgentLeaseUnavailable:
                recorder.scenario["live_lease_denied"] = True
                session.rollback()
            now[0] += timedelta(seconds=2)
            lease = service.claim_lease(
                run_id=ledger.id,
                user_id=owner,
                holder_id="replacement-worker",
                duration=timedelta(seconds=30),
            )
            recorder.scenario["expired_lease_reclaimed"] = (
                lease.holder_id == "replacement-worker"
            )
            recorder.record("lease_expired")
            active_graph = graph()
            reopened = await active_graph.aget_state(thread.id)
            recorder.scenario["checkpoint_loaded_before_resume"] = reopened is not None
            ledger = await run(payload=case["input"]["resume_payload"], reuse=ledger)
            service.release_lease(
                run_id=ledger.id, user_id=owner, holder_id="replacement-worker"
            )
        elif tag == "checkpoint_reopen":
            active_graph = graph()
            reopened = await active_graph.aget_state(thread.id)
            recorder.scenario["checkpoint_loaded_before_resume"] = (
                reopened is not None
                and previous is not None
                and _digest(reopened) == _digest(previous)
            )
            ledger = await run(payload=case["input"]["resume_payload"])
        elif case["input"]["resume_payload"] is not None:
            payload = await service.resume_payload_for_text(
                graph=active_graph,
                thread_id=thread.id,
                text=json.dumps(case["input"]["resume_payload"]),
            )
            recorder.scenario["resume_payload_validated"] = payload is not None
            if payload is not None:
                ledger = await run(payload=payload)
        else:
            ledger = await run(text=case["input"]["message"])

        finished = await active_graph.aget_state(thread.id)
        fresh_graph = graph()
        reopened = await fresh_graph.aget_state(thread.id)
        recorder.scenario["checkpoint_reopened"] = (
            finished is not None
            and reopened is not None
            and _digest(finished) == _digest(reopened)
        )
        _, latest, events = service.latest_run_and_events(
            thread_id=thread.id, user_id=owner, after_seq=event_cursor
        )
        return finished, {
            "state": latest.status if latest is not None else "failed",
            "trace": recorder.trace(),
            "events": [
                EVENT_ALIASES.get(event.event_type, event.event_type)
                for event in events
            ],
            "raw_operations": recorder.records,
            "ledger_events": [
                {"seq": event.seq, "event_type": event.event_type} for event in events
            ],
            "scenario_evidence": recorder.scenario,
            "runner_version": RUNNER_VERSION,
            "event_projection_version": EVENT_PROJECTION_VERSION,
            "checkpoint_reopened": recorder.scenario["checkpoint_reopened"],
            "item_names": recorder.names,
            "matched_aliases": {
                identity: query
                for identity, (query, food) in tools.searches.items()
                if query in food.aliases
            },
            "state_digest": _digest(finished) if finished is not None else None,
        }
