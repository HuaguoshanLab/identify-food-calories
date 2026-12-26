"""Run the new evaluation on isolated PostgreSQL without requiring known defects to pass."""

import asyncio

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy.orm import sessionmaker

from app.providers.reasoning.dto import ParseMealResult
from evals.contracts import DEFAULT_DATASET, load_dataset
from evals.model_capture import ReplayProvider
from evals.reporting import verify_report
from evals.run import run
from evals.runtime import execute_meal
from evals.scoring import score


@pytest.mark.parametrize("has_nutrition", [True, False])
def test_replay_does_not_fill_missing_nutrition_from_fake(test_engine, has_nutrition):
    case = load_dataset(DEFAULT_DATASET).cases[0]
    fixture = case.execution["input"].pop("provider_fixture")
    if not has_nutrition:
        del fixture["items"][0]["nutrition"]
    captured = ParseMealResult.model_validate(
        {
            "value": fixture,
            "metadata": {
                "model_alias": "test-replay",
                "latency_ms": 1,
                "usage": {"prompt_tokens": 20, "completion_tokens": 10, "cost_usd": "0.001"},
            },
        }
    )
    observed = asyncio.run(
        execute_meal(
            case,
            factory=sessionmaker(test_engine, expire_on_commit=False),
            saver=InMemorySaver(),
            provider=ReplayProvider(captured),
        )
    )
    if has_nutrition:
        assert all(score(case, observed, live=True).values()), observed
        assert observed["model_aliases"] == ["test-replay"]
    else:
        assert observed["execution_error"] == "INCOMPLETE_MODEL_CAPTURE"
        assert observed["totals"] is None
        assert score(case, observed, live=True) == {"execution": False}


def test_evaluator_executes_graph_tools_checkpoints_and_independent_scores(tmp_path):
    path = tmp_path / "evaluation.json"
    report = run(DEFAULT_DATASET, path)
    assert verify_report(path, DEFAULT_DATASET) == report
    assert report["summary"]["total"] == 33
    rows = {r["case_id"]: r for r in report["cases"]}
    assert all("execution_error" not in r["observed"] for r in rows.values())
    for id in [
        "meal-grams",
        "meal-decimal",
        "meal-alias",
        "meal-multi",
        "meal-weight",
        "meal-bowl",
        "meal-fist",
        "meal-unknown",
        "meal-resume",
        "meal-correct-weight",
        "meal-correct-food",
        "meal-correct-twice",
        "meal-isolation",
        "meal-idempotency",
        "meal-events",
        "meal-crash",
        "meal-budget",
        "meal-provider-fail",
        "meal-provider-retry",
        "meal-provider-timeout",
        "meal-injection",
    ]:
        assert rows[id]["passed"], rows[id]
    for row in rows.values():
        if row["suite"] == "meal":
            assert row["observed"]["runtime_checks"]["checkpoint_reopened"]
        elif row["suite"] == "vision":
            assert row["passed"], row
    # A real business failure must turn the release red; tests must not relabel it as correct.
    assert report["decision"] == (
        "PASS" if all(r["passed"] for r in rows.values()) else "FAIL"
    )
    assert report["evidence_scope"]["real_images"] is False
