from pathlib import Path
import asyncio
import subprocess
import sys

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from evals.evaluate_meal import run_code_eval, verify_code_eval


def test_frozen_evaluator_runs_native_graph_checkpoints_and_resumes(tmp_path):
    dataset = Path("evals/meal-cases.jsonl")
    output = tmp_path / "code-eval.json"
    report = run_code_eval(dataset=dataset, output=output)
    verify_code_eval(dataset=dataset, result=output)
    assert report["case_count"] == 24
    assert all(case["observed"]["checkpoint_reopened"] for case in report["cases"])
    assert report["decision"] == "FAIL"
    assert report["summary"]["critical_pass_percent"] == 100.0
    assert report["summary"]["high_pass_percent"] == 100.0
    assert report["summary"]["business_pass_percent"] < 100.0
    household = next(case for case in report["cases"] if case["case_id"] == "phase02-009")
    assert household["observed"]["state"] == "waiting_input"
    assert household["assertions"]["business"]["state"] is True
    rows = {case["case_id"]: case for case in report["cases"]}
    assert rows["phase02-001"]["assertions"]["business"]["trace"] is True
    assert rows["phase02-001"]["assertions"]["business"]["report.disclaimer"] is True
    assert all(rows["phase02-001"]["assertions"]["business"].values())
    assert all(case["assertions"]["business"]["trace_evidence"] for case in report["cases"])
    assert all(case["assertions"]["business"]["event_evidence"] for case in report["cases"])
    for case in report["cases"]:
        assert all(passed for name, passed in case["assertions"]["business"].items() if name.startswith("scenario."))
    for number, name in [(7, "鸡肉"), (8, "带骨鸡腿")]:
        items = rows[f"phase02-{number:03d}"]["observed"]["report"]["understood_items"]
        assert items[0]["name"] == name
    corrected = rows["phase02-012"]["observed"]["report"]["understood_items"][0]
    assert "Egg, whole" in corrected["name"] and corrected["grams"] == "55"
    assert rows["phase02-014"]["observed"]["scenario_evidence"]["intermediate_correction_observed"] is True
    assert rows["phase02-016"]["observed"]["scenario_evidence"]["foreign_access_denied"] is True
    assert rows["phase02-017"]["observed"]["scenario_evidence"]["crash_left_running_ledger"] is True
    assert rows["phase02-018"]["observed"]["scenario_evidence"]["cursor_replay_exact"] is True
    assert rows["phase02-019"]["observed"]["scenario_evidence"]["no_reexecution"] is True
    assert rows["phase02-020"]["observed"]["trace"] == ["parse_input", "validate_input"]
    assert rows["phase02-021"]["observed"]["scenario_evidence"]["validation_fault_exercised"] is True
    assert rows["phase02-021"]["assertions"]["business"]["state"] is False
    assert rows["phase02-022"]["observed"]["provider_calls"] == []
    for number in (15, 17):
        assert rows[f"phase02-{number:03d}"]["observed"]["scenario_evidence"]["resume_applied"] is True
        assert any(record["phase"] == "setup" and record["operation"] == "interrupt"
                   for record in rows[f"phase02-{number:03d}"]["observed"]["raw_operations"])
    assert report["real_model_evaluated"] is False
    assert report["sse_transport_evaluated"] is False


def test_runner_reopens_a_genuinely_interrupted_checkpoint_without_expected_fields():
    """A supplemental literal scenario independently proves native interrupt/resume."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from app.core.config import Settings, validate_test_database_configuration
    from evals.meal_runner import execute_case, script_provider

    case = {"semantic_tags": ["checkpoint_reopen"], "input": {
        "message": "继续分析", "history": ["米饭"],
        "resume_payload": {"answers": {"rice-1": {"grams": "100"}}},
    }}
    settings = Settings(_env_file=None)
    url = validate_test_database_configuration(settings)
    subprocess.run([sys.executable, "scripts/run_initialized_app.py", "--prepare-only"],
                   cwd=Path(__file__).resolve().parents[2], check=True)
    engine = create_engine(url)
    factory = sessionmaker(engine, expire_on_commit=False)
    conninfo = make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)

    async def scenario():
        serde = JsonPlusSerializer(pickle_fallback=False, allowed_msgpack_modules=None)
        async with AsyncPostgresSaver.from_conn_string(conninfo, serde=serde) as saver:
            state, observed = await execute_case(case=case, session_factory=factory, checkpointer=saver,
                                                  provider=script_provider(case))
        assert state.status.value == "completed"
        assert state.items[0].grams == 100
        assert observed["scenario_evidence"]["checkpoint_loaded_before_resume"] is True
        assert observed["scenario_evidence"]["resume_applied"] is True
        assert any(row["phase"] == "setup" and row["operation"] == "interrupt" for row in observed["raw_operations"])
        assert observed["trace"] == ["resume", "search_food_catalog", "calculate_nutrition", "validate_nutrition_result", "build_report"]

    try:
        asyncio.run(scenario())
    finally:
        engine.dispose()
