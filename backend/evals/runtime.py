"""Real graph/service/tool execution, with explicit fake faults and isolated PostgreSQL."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from app.agent.graph import GRAPH_VERSION, MealAnalysisGraph
from app.agent.state import AgentNextAction, MealAgentState, StateImageReference
from app.providers.reasoning.dto import (
    FoodEstimatesDTO, ParseMealRequest, ParseMealResult, ProviderCallError,
    ProviderCallMetadataDTO, ProviderFailureKind,
)
from app.providers.reasoning.fake import FakeReasoningModelProvider
from app.providers.reasoning.ports import MealEstimationProvider
from app.providers.vision.dto import VISION_PROMPT_VERSION, VisionMealItemDTO
from app.providers.vision.fake import FakeVisionModelProvider
from evals.contracts import Case
from evals.meal_runtime import ObservedTools, Recorder, execute_case, script_provider
from evals.model_capture import ReplayProvider


class TrackedProvider:
    """Track only safe call metadata; never expose credentials or provider bodies."""

    def __init__(self, provider: MealEstimationProvider) -> None:
        self.provider = provider
        self.calls: list[str] = []
        self.cost_usd = Decimal(0)
        self.model_aliases: set[str] = set()

    async def estimate_foods(self, items: dict[str, dict[str, str]]) -> tuple[FoodEstimatesDTO, ProviderCallMetadataDTO]:
        self.calls.append("estimate_foods")
        result, metadata = await self.provider.estimate_foods(items)
        self.cost_usd += metadata.usage.cost_usd
        self.model_aliases.add(metadata.model_alias)
        return result, metadata

    async def parse_meal(self, request: ParseMealRequest) -> ParseMealResult:
        self.calls.append("parse_meal")
        try:
            result = await self.provider.parse_meal(request)
        except ProviderCallError as error:
            if error.metadata is not None:
                self.cost_usd += error.metadata.usage.cost_usd
                self.model_aliases.add(error.metadata.model_alias)
            raise
        self.cost_usd += result.metadata.usage.cost_usd
        self.model_aliases.add(result.metadata.model_alias)
        return result


async def execute_meal(
    case: Case, *, factory: Any, saver: Any, provider: ReplayProvider | None = None
) -> dict[str, Any]:
    # Deliberately pass only execution input; expectations cannot script observations.
    tracked = TrackedProvider(provider or script_provider(case.execution))
    state, evidence = await execute_case(
        case=case.execution,
        session_factory=factory,
        checkpointer=saver,
        provider=tracked,
    )
    observed = project_state(state, factory=factory, status=evidence["state"])
    if provider is not None and tracked.calls != ["parse_meal"]:
        # The graph handles provider failures. Missing evidence must still fail scoring,
        # including cases that expect the graph itself to fail.
        observed["execution_error"] = "INCOMPLETE_MODEL_CAPTURE"
    observed["unaccounted_names"] = [
        evidence["item_names"].get(name, name) for name in observed["unaccounted_names"]
    ]
    observed.update(
        provider_calls=len(tracked.calls),
        runtime_checks=evidence["scenario_evidence"],
        cost_usd=str(tracked.cost_usd),
        model_aliases=sorted(tracked.model_aliases),
    )
    return observed


async def execute_vision(case: Case, *, factory: Any) -> dict[str, Any]:
    vision = FakeVisionModelProvider()
    fault = case.execution["fault"]
    if fault:
        kind = {
            "transient": ProviderFailureKind.TRANSIENT,
            "timeout": ProviderFailureKind.TRANSIENT,
            "outcome_unknown": ProviderFailureKind.OUTCOME_UNKNOWN,
            "permanent": ProviderFailureKind.PERMANENT,
        }[fault]
        vision.queue_error(kind=kind, code="EVAL_VISION_FAILURE")
    if fault == "timeout":
        vision.queue_error(
            kind=ProviderFailureKind.TRANSIENT, code="EVAL_VISION_TIMEOUT"
        )
    elif fault in {None, "transient"}:
        vision.queue_result(
            [VisionMealItemDTO.model_validate(x) for x in case.execution["items"]]
        )
    recorder = Recorder()
    recorder.phase = "case"
    reasoning = TrackedProvider(FakeReasoningModelProvider())
    graph = MealAnalysisGraph(
        provider=reasoning,
        vision_provider=vision,
        tools=ObservedTools(session_factory=factory, recorder=recorder),
        checkpointer=InMemorySaver(),
    )
    now = datetime.now(UTC)
    state = MealAgentState(
        user_id=uuid.uuid4(),
        thread_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        graph_version=GRAPH_VERSION,
        prompt_version=VISION_PROMPT_VERSION,
        tool_version="nutrition-tools-v1",
        next_action=AgentNextAction.VISION,
        vision_invocation_status="prepared",
        vision_image=StateImageReference(
            image_id=uuid.uuid4(),
            digest_sha256="a" * 64,
            mime_type="image/jpeg",
            width=12,
            height=8,
            byte_size=12,
            locator="b" * 32 + ".jpg",
            created_at=now,
            expires_at=now + timedelta(minutes=5),
            status="ready",
        ),
    )
    result = await graph.ainvoke(state)
    observed = project_state(result, factory=factory)
    observed.update(
        provider_calls=len(vision.calls) + len(reasoning.calls),
        runtime_checks={},
        cost_usd="0",
        model_aliases=["fake-vision-v1", *sorted(reasoning.model_aliases)],
    )
    return observed


def project_state(
    state: MealAgentState | None, *, factory: Any, status: str | None = None
) -> dict[str, Any]:
    if state is None:
        return {"execution_error": "MISSING_GRAPH_STATE"}
    report = state.report
    source_valid = True
    foods = []
    raw_items = (report or {}).get("items", [])
    if not isinstance(raw_items, list):
        return {"execution_error": "INVALID_REPORT_ITEMS"}
    report_items = {x["item_id"]: x for x in raw_items}
    names = {x.item_id: x.normalized_name for x in state.items}
    for item in state.items:
        if item.nutrients is None or item.item_id in state.unaccounted_items:
            continue
        foods.append({"stable_id": item.normalized_name, "grams": str(item.grams)})
        public = report_items.get(item.item_id, {})
        source_valid &= (
            public.get("source_name") == "AI 估算"
            and public.get("source_url") is None
            and public.get("calculation_rule_version") == "serving.v1"
        )
    serialized = state.model_dump_json().casefold()
    b = state.budget
    return dict(
        status=status or state.status.value,
        terminal=state.next_action is AgentNextAction.STOP,
        foods=foods,
        question_fields=[q.field for q in state.clarification_questions],
        unaccounted_names=[names.get(x, x) for x in state.unaccounted_items],
        is_partial=report.get("is_partial") if report else None,
        report_present=report is not None,
        totals=report.get("totals") if report else None,
        source_valid=source_valid,
        disclaimer_valid=bool(
            report
            and str(report.get("disclaimer", "")).strip().rstrip("。.")
            == "普通饮食参考，不替代医疗建议"
        ),
        bounded=b.model_calls <= 4
        and b.tool_calls <= 12
        and b.graph_steps <= 12
        and b.active_elapsed_ms <= 45000
        and b.estimated_cost_usd <= Decimal(".02"),
        safe_state=not any(
            key in serialized
            for key in ("base64", "chain_of_thought", "api_key", "raw_response")
        ),
        estimated=bool(foods)
        and all(x.is_estimated for x in state.items if x.nutrients is not None),
        budget=b.model_dump(mode="json"),
    )
