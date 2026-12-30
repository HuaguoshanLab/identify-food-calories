"""Assemble a bounded graph only for the owner of a new weekly-review claim."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from app.agent.ports import RuntimeConfigAdmission
from app.dashboard.weekly_review_dto import WeeklyReviewFacts
from app.dashboard.weekly_review_graph import (
    WeeklyReviewGraph, WeeklyReviewGraphConfig, WeeklyReviewGraphResult,
)
from app.providers.reasoning.ports import ReasoningModelProvider


@dataclass(frozen=True, slots=True)
class WeeklyReviewRuntime:
    """Bind the cache key and provider to the same immutable, non-secret policy."""

    version: str
    run: Callable[[WeeklyReviewFacts, str], WeeklyReviewGraphResult]

    @classmethod
    def from_policy(
        cls, *, policy: RuntimeConfigAdmission, provider_mode: str,
        provider_factory: Callable[[], ReasoningModelProvider],
    ) -> WeeklyReviewRuntime:
        config = WeeklyReviewGraphConfig(
            runtime_config_version=f"weekly-review-runtime.v1:{provider_mode}:{policy.version_id}",
            provider_enabled=policy.snapshot.get("enabled") is True,
            # Keep the graph's original ceiling and apply the tighter approved limits.
            per_run_cost_cap_usd=min(
                Decimal("1"), Decimal(str(policy.snapshot["single_call_cap_usd"])),
                Decimal(str(policy.snapshot["period_cap_usd"])),
            ),
        )

        def run(facts: WeeklyReviewFacts, facts_digest: str) -> WeeklyReviewGraphResult:
            graph = WeeklyReviewGraph(provider=provider_factory(), config=config)
            return asyncio.run(graph.ainvoke(facts=_graph_facts(facts=facts), facts_digest=facts_digest))

        return cls(version=config.runtime_config_version, run=run)


def _graph_facts(*, facts: WeeklyReviewFacts) -> dict[str, object]:
    """Only deterministic aggregates cross into the graph's de-identified DTO."""
    return {
        "facts_version": "weekly-review-facts.v1",
        "week_start": facts.week_start,
        "week_end_exclusive": facts.week_start + timedelta(days=7),
        "week_kind": facts.week_kind,
        "coverage_days": facts.coverage_days,
        "meal_count": facts.meal_count,
        "totals": {key: int(value) for key, value in facts.totals.model_dump().items()},
        "allowed_patterns": ["meal_regularity"],
        "coverage_sufficient": facts.coverage_days >= 4 and facts.meal_count >= 8,
    }
