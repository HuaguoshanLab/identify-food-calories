"""Run the new evaluation on isolated PostgreSQL without requiring known defects to pass."""

from evals.contracts import DEFAULT_DATASET
from evals.reporting import verify_report
from evals.run import run


def test_evaluator_executes_graph_tools_checkpoints_and_independent_scores(tmp_path):
    path = tmp_path / "evaluation.json"
    report = run(DEFAULT_DATASET, path)
    assert verify_report(path, DEFAULT_DATASET) == report
    assert report["summary"]["total"] == 63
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
        elif row["suite"] in {"search", "vision"}:
            assert row["passed"], row
    # A real business failure must turn the release red; tests must not relabel it as correct.
    assert report["decision"] == (
        "PASS" if all(r["passed"] for r in rows.values()) else "FAIL"
    )
    assert report["evidence_scope"]["real_images"] is False
