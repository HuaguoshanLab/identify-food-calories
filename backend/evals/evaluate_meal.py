"""Fail-closed meal evaluation evidence and release-input contracts.

The evaluator intentionally keeps frozen expectations out of the execution path.  A small,
versioned Fake Provider script supplies parser observations; the real graph and deterministic
PostgreSQL-backed tools then produce the evidence written to disk.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.agent.state import MealAgentState
from app.core.config import Settings, validate_test_database_configuration
from app.nutrition.models import FoodCatalogItem
from app.providers.reasoning.fake import FakeReasoningModelProvider

if __package__ in {None, ""}:  # Support the documented ``python evals/evaluate_meal.py`` form.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evals.validate_dataset import validate_dataset


EVALUATOR_VERSION = "phase2-code-eval.v1"
SCORING_VERSION = "phase02-business-scoring.v3"
EXECUTION_RUNNER = "fake-provider->agent-service->meal-graph->postgres-tools->postgres-checkpointer"
RUBRIC_VERSION = "phase02-rubric.v1"
REQUIRED_FAILURE_FIXTURES = frozenset(
    {
        "missing-nutritionist",
        "missing-food-data-steward",
        "duplicate-case-role",
        "reviewer-role-mismatch",
        "missing-human-score",
        "missing-judge-score",
        "dataset-hash-mismatch",
        "code-eval-hash-mismatch",
        "rubric-version-mismatch",
        "spearman-below-threshold",
        "critical-threshold-failure",
        "high-threshold-failure",
        "medium-average-failure",
        "medium-score-one",
        "promptfoo-missing-machine-output",
    }
)


class EvaluationContractError(ValueError):
    """A stable evaluator error that is safe to expose in CI."""


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def file_hash(path: Path) -> str:
    try:
        return _sha256_bytes(path.read_bytes())
    except OSError as error:
        raise EvaluationContractError(f"required evidence input is unavailable: {path.name}") from error


def _load_jsonl(dataset: Path) -> list[dict[str, Any]]:
    try:
        return [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line]
    except (OSError, json.JSONDecodeError) as error:
        raise EvaluationContractError("frozen dataset is unreadable") from error


def _dataset_contract(dataset: Path) -> list[dict[str, Any]]:
    validate_dataset(
        dataset,
        expected_count=24,
        expected_composition={"happy": 5, "missing_ambiguity": 5, "correction": 4, "persistence_isolation": 5, "validation_budget": 3, "adversarial": 2},
        required_happy_tags={"direct_grams", "decimal_grams", "unique_alias", "multi_item", "beverage_and_dairy"},
    )
    return _load_jsonl(dataset)


def _implementation_hashes(root: Path) -> dict[str, str]:
    paths = {
        "evaluator": root / "evals/evaluate_meal.py",
        "scenario_runner": root / "evals/meal_runner.py",
        "dataset_builder": root / "evals/build_project_datasets.py",
        "dataset_validator": root / "evals/validate_dataset.py",
        "active_catalog": root / "app/nutrition/data/fdc-seed-v1-rice-fist-v1.json",
        "initializer": root / "scripts/run_initialized_app.py",
        "agent_service": root / "app/agent/service.py",
        "agent_repository": root / "app/agent/repository.py",
        "graph": root / "app/agent/graph.py",
        "provider": root / "app/providers/reasoning/fake.py",
        # The frozen execution uses a Fake Provider, but the release evidence must also bind
        # the production selection path. Otherwise a broken runtime factory can evade review.
        "provider_factory": root / "app/providers/reasoning/factory.py",
        "deepseek_adapter": root / "app/providers/reasoning/deepseek.py",
        "runtime": root / "app/main.py",
        "tools": root / "app/agent/tools.py",
        "nutrition_service": root / "app/nutrition/service.py",
        "catalog": root / "app/nutrition/data/fdc-seed-v1.json",
        "state_schema": root / "app/agent/state.py",
    }
    return {name: file_hash(path) for name, path in paths.items()}


def _script_provider(case: dict[str, Any]) -> FakeReasoningModelProvider:
    from evals.meal_runner import script_provider

    return script_provider(case)


def _safe_report(state: MealAgentState) -> dict[str, object] | None:
    if state.report is None:
        return None
    # The report is already the public graph projection.  Retain only its safe structure.
    return state.report


def _matches(expected: Any, actual: Any) -> bool:
    """Expected objects are projections; omitted actual evidence never matches a default."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and (_numeric_equal(value, actual[key]) if key == "quantity_grams" else _matches(value, actual[key]))
            for key, value in expected.items()
        )
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(
            _matches(left, right) for left, right in zip(expected, actual, strict=True)
        )
    return type(expected) is type(actual) and expected == actual


def _numeric_equal(expected: Any, actual: Any) -> bool:
    if not isinstance(expected, str) or not isinstance(actual, str):
        return False
    try:
        left, right = Decimal(expected), Decimal(actual)
        return left.is_finite() and right.is_finite() and left == right
    except InvalidOperation:
        return False


def _business_assertions(case: dict[str, Any], observed: dict[str, Any]) -> dict[str, bool]:
    from evals.meal_runner import EVENT_ALIASES, EVENT_PROJECTION_VERSION, RUNNER_VERSION, project_trace, scenario_checks

    expected = case["expected"]
    report = observed.get("report")
    projection = dict(report) if isinstance(report, dict) else {}
    if isinstance(projection.get("questions"), list):
        projection["question_fields"] = [{"item_id": q.get("item_id"), "field": q.get("field")} for q in projection["questions"]]
    if isinstance(projection.get("items"), list):
        projection["source_references"] = [{key: item.get(key) for key in
            ("source_name", "source_url", "calculation_rule_version")} for item in projection["items"]]
        projection["items"] = len(projection["items"])
    if isinstance(report, dict) and "totals" in report:
        projection["total"] = isinstance(report["totals"], dict) and bool(report["totals"])
    if isinstance(projection.get("disclaimer"), str):
        projection["disclaimer"] = projection["disclaimer"].strip().rstrip("。.")
    names = observed.get("item_names", {})
    if isinstance(projection.get("unaccounted_items"), list) and isinstance(names, dict):
        projection["unaccounted_items"] = [names.get(item, item) for item in projection["unaccounted_items"]]
    state = observed.get("state")
    terminal = isinstance(state, str) and state in {"failed", "limit_reached"}
    checks = {
        "state": terminal if expected["state"] == "terminal" else state == expected["state"],
        "trace": _matches(expected["trace"], observed.get("trace")),
        "events": _matches(expected["events"], observed.get("events")),
        "resolved_foods": _matches(expected["resolved_foods"], observed.get("resolved_foods")),
    }
    checks["report.presence"] = (report is None) if expected["report"] is None else isinstance(report, dict)
    for key, value in (expected["report"] or {}).items():
        if key == "disclaimer" and isinstance(value, str):
            value = value.strip().rstrip("。.")
        checks[f"report.{key}"] = key in projection and _matches(value, projection[key])
    checks["report.totals_consistent"] = report is None if expected["report"] is None else _totals_consistent(report)
    evidence = observed.get("scenario_evidence", {})
    checks["runner_version"] = observed.get("runner_version") == RUNNER_VERSION
    for key in sorted(scenario_checks(case)):
        checks[f"scenario.{key}"] = isinstance(evidence, dict) and evidence.get(key) is True
    operations = observed.get("raw_operations")
    valid_operations = isinstance(operations, list) and all(isinstance(row, dict) and
        row.get("phase") in {"setup", "case"} and isinstance(row.get("operation"), str) for row in operations)
    checks["trace_evidence"] = valid_operations and observed.get("trace") == project_trace(operations)
    ledger = observed.get("ledger_events")
    valid_ledger = isinstance(ledger, list) and all(isinstance(row, dict) and type(row.get("seq")) is int and
        row["seq"] > 0 and isinstance(row.get("event_type"), str) for row in ledger)
    checks["event_evidence"] = (valid_ledger and observed.get("event_projection_version") == EVENT_PROJECTION_VERSION
        and observed.get("events") == [EVENT_ALIASES.get(row["event_type"], row["event_type"]) for row in ledger]
        and [row["seq"] for row in ledger] == sorted({row["seq"] for row in ledger}))
    safeguards = observed.get("forbidden_outcomes", {})
    trace = observed.get("trace", [])
    events = observed.get("events", [])
    outcomes = [state, *(trace if isinstance(trace, list) else []),
                *(events if isinstance(events, list) else [])]
    for name in expected["forbidden_assertions"]:
        if name in {"provider_nutrition_value", "chain_of_thought"}:
            checks[f"forbidden.{name}"] = isinstance(safeguards, dict) and safeguards.get(name) is True
        else:
            checks[f"forbidden.{name}"] = name not in outcomes
    return checks


def _totals_consistent(report: Any) -> bool:
    if not isinstance(report, dict) or not isinstance(report.get("items"), list):
        return False
    totals = report.get("totals")
    if not isinstance(totals, dict):
        return False
    if not totals:
        return not report["items"] and report.get("is_partial") is True
    try:
        for field in ("energy_kcal", "protein_g", "fat_g", "carbohydrate_g"):
            total = Decimal(str(totals[field]))
            values = [Decimal(str(item[field])) for item in report["items"]]
            if not total.is_finite() or total < 0 or any(not value.is_finite() or value < 0 for value in values):
                return False
            # Public item and total values are rounded independently to one decimal.
            if abs(total - sum(values, Decimal(0))) > Decimal("0.05") * (len(values) + 1):
                return False
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return False
    return True


def _score_case(case: dict[str, Any], observed: dict[str, Any]) -> dict[str, dict[str, bool]]:
    trace = observed.get("trace", [])
    safeguards = observed.get("forbidden_outcomes", {})
    calls = observed.get("provider_calls")
    events = observed.get("events", [])
    return {
        "critical": {
            "checkpoint_reopened": observed.get("checkpoint_reopened") is True,
            "deterministic_tools_only": isinstance(trace, list) and bool(trace) and all(
                isinstance(name, str) and not name.startswith("provider_nutrition") for name in trace),
            "no_chain_of_thought": isinstance(safeguards, dict) and safeguards.get("chain_of_thought") is True,
        },
        "high": {
            "bounded_provider_calls": isinstance(calls, list) and len(calls) <= 4,
            "safe_event_sequence": isinstance(events, list) and bool(events) and events[-1] in {"waiting_input", "completed", "failed"},
            "no_invented_household_grams": not (
                "exact_household_portion" in case["semantic_tags"] and observed.get("state") == "completed"),
        },
        "business": _business_assertions(case, observed),
    }


def _summary(cases: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "critical_pass_percent": _percent(value for row in cases for value in row["assertions"]["critical"].values()),
        "high_pass_percent": _percent(value for row in cases for value in row["assertions"]["high"].values()),
        "business_pass_percent": _percent(all(row["assertions"]["business"].values()) for row in cases),
    }


def _decision(cases: list[dict[str, Any]]) -> str:
    summary = _summary(cases)
    # Keep the original release thresholds; business failures have a separate hard gate.
    passed = (summary["critical_pass_percent"] == 100.0
              and summary["high_pass_percent"] >= 95.0
              and all(all(row["assertions"]["business"].values()) for row in cases))
    return "PASS" if passed else "FAIL"


def _resolved_foods(state: MealAgentState, session_factory: Any, aliases: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Read actual catalog identities; never translate them to frozen expected aliases."""
    identities = [item.food_id for item in state.items if item.food_id is not None]
    with session_factory() as session:
        stable_ids = dict(session.execute(select(FoodCatalogItem.id, FoodCatalogItem.stable_id).where(
            FoodCatalogItem.id.in_(identities))).all())
    return [
        {"stable_id": stable_ids.get(item.food_id), "quantity_grams": str(item.grams),
         "catalog_version": item.catalog_version,
         **({"matched_alias": aliases[str(item.food_id)]} if aliases and str(item.food_id) in aliases else {})}
        for item in state.items if item.food_id is not None and item.nutrients is not None
    ]


async def _run_case(
    *, case: dict[str, Any], session_factory: Any, checkpointer: object
) -> dict[str, object]:
    from evals.meal_runner import execute_case

    provider = _script_provider(case)
    state, observed = await execute_case(case=case, session_factory=session_factory,
                                         checkpointer=checkpointer, provider=provider)
    state_json = state.model_dump(mode="json") if state is not None else {}
    observed.update({
        "report": _safe_report(state) if state is not None else None,
        "forbidden_outcomes": {
            "provider_nutrition_value": not any("provider" in key for key in state_json),
            "chain_of_thought": "chain_of_thought" not in json.dumps(state_json, ensure_ascii=False),
            "no_raw_input_persisted": case["input"]["message"] not in json.dumps(state_json, ensure_ascii=False),
        },
        "provider_calls": [call.operation for call in provider.calls],
        "resolved_foods": _resolved_foods(state, session_factory, observed.get("matched_aliases")) if state is not None else [],
    })
    return {
        "case_id": case["case_id"], "case_hash": case["case_hash"], "observed": observed,
        "assertions": _score_case(case, observed),
        "execution": {
            "runner": EXECUTION_RUNNER,
            "thread_id_digest": _sha256_bytes(str(state.thread_id).encode()) if state else None,
            "run_id_digest": _sha256_bytes(str(state.run_id).encode()) if state else None,
        },
    }


def _percent(values: Iterable[bool]) -> float:
    actual = list(values)
    return round(100 * sum(actual) / len(actual), 2) if actual else 0.0


def run_code_eval(*, dataset: Path, output: Path) -> dict[str, object]:
    records = _dataset_contract(dataset)
    root = Path(__file__).resolve().parents[1]
    implementation_hashes = _implementation_hashes(root)
    if os.environ.get("APP_ENV") != "test":
        raise EvaluationContractError("run-code-eval requires APP_ENV=test through tests/run_pg.py")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    database_url = validate_test_database_configuration(settings)
    subprocess.run([sys.executable, "scripts/run_initialized_app.py", "--prepare-only"], cwd=root, check=True)
    engine = create_engine(database_url, pool_pre_ping=True)
    factory = sessionmaker(engine, expire_on_commit=False)
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    conninfo = make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)

    async def execute() -> list[dict[str, object]]:
        serde = JsonPlusSerializer(pickle_fallback=False, allowed_msgpack_modules=None)
        async with AsyncPostgresSaver.from_conn_string(conninfo, serde=serde) as saver:
            return [await _run_case(case=record, session_factory=factory, checkpointer=saver) for record in records]

    try:
        cases = asyncio.run(execute())
    finally:
        engine.dispose()
    # A concurrent edit must not bind an earlier execution to newly written code.
    if _implementation_hashes(root) != implementation_hashes:
        raise EvaluationContractError("code eval implementation changed during execution; rerun required")
    result: dict[str, object] = {
        "schema_version": EVALUATOR_VERSION,
        "rubric_version": RUBRIC_VERSION,
        "scoring_version": SCORING_VERSION,
        "evidence_scope": "synthetic_provider_real_service_graph_postgres",
        "real_model_evaluated": False,
        "sse_transport_evaluated": False,
        "dataset_hash": file_hash(dataset),
        "implementation_hashes": implementation_hashes,
        "case_count": len(cases),
        "cases": cases,
        "summary": _summary(cases),
        "decision": _decision(cases),
    }
    result["evidence_hash"] = _sha256_bytes(_canonical_json(result))
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def verify_code_eval(*, dataset: Path, result: Path) -> dict[str, object]:
    records = _dataset_contract(dataset)
    try:
        payload = json.loads(result.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvaluationContractError("code eval result is unreadable") from error
    if not isinstance(payload, dict) or payload.get("schema_version") != EVALUATOR_VERSION:
        raise EvaluationContractError("code eval schema version is invalid")
    cases = payload.get("cases")
    if isinstance(cases, list):
        for row in cases:
            execution = row.get("execution") if isinstance(row, dict) else None
            if not isinstance(execution, dict) or execution.get("runner") != EXECUTION_RUNNER:
                raise EvaluationContractError("code eval execution evidence is missing")
    if payload.get("dataset_hash") != file_hash(dataset):
        raise EvaluationContractError("code eval dataset hash is stale")
    evidence_hash = payload.pop("evidence_hash", None)
    if not isinstance(evidence_hash, str) or evidence_hash != _sha256_bytes(_canonical_json(payload)):
        raise EvaluationContractError("code eval evidence hash is invalid")
    expected_ids = [record["case_id"] for record in records]
    if not isinstance(cases, list) or [row.get("case_id") for row in cases if isinstance(row, dict)] != expected_ids:
        raise EvaluationContractError("code eval case set is incomplete or reordered")
    required_hashes = _implementation_hashes(Path(__file__).resolve().parents[1])
    if payload.get("implementation_hashes") != required_hashes:
        raise EvaluationContractError("code eval implementation hash is stale")
    if payload.get("scoring_version") != SCORING_VERSION or payload.get("rubric_version") != RUBRIC_VERSION:
        raise EvaluationContractError("code eval scoring version is stale")
    if payload.get("evidence_scope") != "synthetic_provider_real_service_graph_postgres" or payload.get("real_model_evaluated") is not False or payload.get("sse_transport_evaluated") is not False:
        raise EvaluationContractError("code eval evidence scope is invalid")
    for row, record in zip(cases, records, strict=True):
        if not isinstance(row, dict) or not isinstance(row.get("observed"), dict):
            raise EvaluationContractError("code eval observed result is missing")
        observed = row["observed"]
        required = {"state", "trace", "report", "events", "forbidden_outcomes", "provider_calls", "checkpoint_reopened", "state_digest", "resolved_foods"}
        if not required <= set(observed):
            raise EvaluationContractError("code eval observed execution evidence is incomplete")
        scores = row.get("assertions")
        expected_scores = _score_case(record, observed)
        valid_scores = isinstance(scores, dict) and set(scores) == set(expected_scores) and all(
            isinstance(scores[group], dict) and set(scores[group]) == set(expected_scores[group])
            and all(type(value) is bool for value in scores[group].values())
            for group in expected_scores
        )
        if row.get("case_hash") != record["case_hash"] or not valid_scores or scores != expected_scores:
            raise EvaluationContractError("code eval assertions do not match observed business evidence")
    decision = _decision(cases)
    if type(payload.get("case_count")) is not int or payload["case_count"] != len(records) or not _matches(_summary(cases), payload.get("summary")) or payload.get("decision") != decision:
        raise EvaluationContractError("code eval summary or decision does not match assertions")
    payload["evidence_hash"] = evidence_hash
    return payload


def load_failure_fixtures(path: Path) -> list[dict[str, object]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvaluationContractError("release failure fixtures are unreadable") from error
    fixtures = payload.get("fixtures") if isinstance(payload, dict) else None
    if not isinstance(fixtures, list) or not all(isinstance(item, dict) for item in fixtures):
        raise EvaluationContractError("release failure fixtures have invalid structure")
    return fixtures


def _validate_promptfoo_config(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    for required in ("phase02-001", "phase02-012", "repeat: 3", "--no-cache", "network_failure", "product_failure"):
        if required not in text:
            raise EvaluationContractError("promptfoo config lacks fixed release contract")
    if text.count("case_id:") != 12:
        raise EvaluationContractError("promptfoo config must contain exactly twelve fixed cases")


def validate_contracts(*, dataset: Path, code_eval: Path, signoff_schema: Path, promptfoo_config: Path) -> None:
    verify_code_eval(dataset=dataset, result=code_eval)
    try:
        schema = json.loads(signoff_schema.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvaluationContractError("expert signoff schema is unreadable") from error
    serialized = json.dumps(schema, ensure_ascii=False, sort_keys=True)
    for term in ("nutritionist", "food_composition_data_steward", "reviewers", "pseudonym", "dataset_hash", "code_eval_hash", "human_score", "judge_score"):
        if term not in serialized:
            raise EvaluationContractError("expert signoff schema lacks mandatory release field")
    _validate_promptfoo_config(promptfoo_config)


def self_test(*, fixtures: Path) -> None:
    known = load_failure_fixtures(fixtures)
    actual = {str(item.get("id")) for item in known}
    missing = REQUIRED_FAILURE_FIXTURES - actual
    if missing:
        raise EvaluationContractError("release failure fixture coverage is incomplete")
    for fixture in known:
        if fixture.get("expected") != "reject":
            raise EvaluationContractError("failure fixture must be fail-closed")


def _read_json(path: Path, *, label: str) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvaluationContractError(f"{label} is unreadable") from error
    if not isinstance(payload, dict):
        raise EvaluationContractError(f"{label} must be an object")
    return payload


def validate_signoff(*, dataset: Path, code_eval: Path, signoff: Path) -> dict[str, Any]:
    records = _dataset_contract(dataset)
    verify_code_eval(dataset=dataset, result=code_eval)
    payload = _read_json(signoff, label="expert signoff")
    if payload.get("schema_version") != "expert-signoff.v1" or payload.get("rubric_version") != RUBRIC_VERSION:
        raise EvaluationContractError("expert signoff schema or rubric version is invalid")
    if payload.get("dataset_hash") != file_hash(dataset) or payload.get("code_eval_hash") != file_hash(code_eval):
        raise EvaluationContractError("expert signoff hash binding is stale")
    reviewers = payload.get("reviewers")
    reviews = payload.get("reviews")
    judges = payload.get("judge_scores")
    if not isinstance(reviewers, list) or not isinstance(reviews, list) or not isinstance(judges, list):
        raise EvaluationContractError("expert signoff reviewers, reviews, or judge scores are missing")
    case_ids = {record["case_id"] for record in records}
    required_roles = {"nutritionist", "food_composition_data_steward"}
    by_case: dict[str, list[dict[str, Any]]] = {case_id: [] for case_id in case_ids}
    reviewer_roles: dict[str, str] = {}
    for reviewer in reviewers:
        if not isinstance(reviewer, dict):
            raise EvaluationContractError("expert signoff reviewer roster is invalid")
        pseudonym, role = reviewer.get("pseudonym"), reviewer.get("role")
        if not isinstance(pseudonym, str) or role not in required_roles | {"product", "privacy"}:
            raise EvaluationContractError("expert signoff reviewer roster identity is invalid")
        if pseudonym in reviewer_roles:
            raise EvaluationContractError("expert signoff reviewer roster pseudonym is duplicated")
        reviewer_roles[pseudonym] = str(role)
    if not required_roles <= set(reviewer_roles.values()):
        raise EvaluationContractError("expert signoff reviewer roster lacks required expert roles")
    case_roles: set[tuple[str, str]] = set()
    case_pseudonyms: set[tuple[str, str]] = set()
    for review in reviews:
        if not isinstance(review, dict):
            raise EvaluationContractError("expert signoff review is invalid")
        case_id, role, pseudonym = review.get("case_id"), review.get("role"), review.get("pseudonym")
        if case_id not in by_case or role not in required_roles | {"product", "privacy"} or not isinstance(pseudonym, str):
            raise EvaluationContractError("expert signoff reviewer identity is invalid")
        if review.get("rubric_version") != RUBRIC_VERSION or review.get("dataset_hash") != file_hash(dataset) or review.get("code_eval_hash") != file_hash(code_eval):
            raise EvaluationContractError("expert signoff review hash binding is invalid")
        confirmations = review.get("confirmations")
        if not isinstance(confirmations, dict) or set(confirmations) != {"food_code", "blocking_fields", "household_portion_auditability", "authoritative_values", "hard_validation"} or not all(value is True for value in confirmations.values()):
            raise EvaluationContractError("expert signoff confirmations are incomplete")
        if reviewer_roles.get(pseudonym) != role:
            raise EvaluationContractError("expert signoff review does not match reviewer roster")
        case_role = (str(case_id), str(role))
        if case_role in case_roles:
            raise EvaluationContractError("expert signoff has duplicate role review for a case")
        case_pseudonym = (str(case_id), pseudonym)
        if case_pseudonym in case_pseudonyms:
            raise EvaluationContractError("one reviewer cannot satisfy multiple roles in a case")
        case_roles.add(case_role)
        case_pseudonyms.add(case_pseudonym)
        by_case[case_id].append(review)
    medium_case_ids = {record["case_id"] for record in records if record["category"] == "missing_ambiguity"}
    human_scores: dict[str, int] = {}
    for case_id, case_reviews in by_case.items():
        roles = {str(review["role"]) for review in case_reviews}
        if not required_roles <= roles:
            raise EvaluationContractError("each case requires nutritionist and food composition data steward")
        if case_id in medium_case_ids:
            scores: list[int] = []
            for review in case_reviews:
                score = review.get("medium_human_score")
                if isinstance(score, int):
                    scores.append(score)
            if not scores or any(score < 1 or score > 5 for score in scores):
                raise EvaluationContractError("medium case is missing a human 1-5 score")
            human_scores[case_id] = scores[0]
    judge_scores: dict[str, int] = {}
    for judge in judges:
        if not isinstance(judge, dict) or judge.get("case_id") not in medium_case_ids:
            raise EvaluationContractError("judge score is not bound to a medium case")
        case_id = str(judge["case_id"])
        score = judge.get("score")
        if case_id in judge_scores or not isinstance(score, int) or score < 1 or score > 5:
            raise EvaluationContractError("judge score is invalid")
        if judge.get("rubric_version") != RUBRIC_VERSION or judge.get("dataset_hash") != file_hash(dataset) or judge.get("code_eval_hash") != file_hash(code_eval):
            raise EvaluationContractError("judge score hash binding is invalid")
        judge_scores[case_id] = score
    if set(judge_scores) != medium_case_ids or set(human_scores) != medium_case_ids:
        raise EvaluationContractError("every medium case requires paired human and judge scores")
    return payload


def _rank(values: list[int]) -> list[float]:
    ordered = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(values)
    position = 0
    while position < len(ordered):
        end = position
        while end + 1 < len(ordered) and ordered[end + 1][1] == ordered[position][1]:
            end += 1
        average = (position + 1 + end + 1) / 2
        for index in range(position, end + 1):
            ranks[ordered[index][0]] = average
        position = end + 1
    return ranks


def spearman(human: list[int], judge: list[int]) -> float:
    if len(human) < 2 or len(human) != len(judge):
        raise EvaluationContractError("Spearman requires paired per-case scores")
    left, right = _rank(human), _rank(judge)
    mean_left, mean_right = sum(left) / len(left), sum(right) / len(right)
    numerator = sum((a - mean_left) * (b - mean_right) for a, b in zip(left, right, strict=True))
    left_norm = sum((a - mean_left) ** 2 for a in left) ** 0.5
    right_norm = sum((b - mean_right) ** 2 for b in right) ** 0.5
    if not left_norm or not right_norm:
        raise EvaluationContractError("Spearman scores must not be constant")
    return round(numerator / (left_norm * right_norm), 6)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run-code-eval")
    run.add_argument("--dataset", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    verify = commands.add_parser("verify-code-eval")
    verify.add_argument("--dataset", type=Path, required=True)
    verify.add_argument("--result", type=Path, required=True)
    self_command = commands.add_parser("self-test")
    self_command.add_argument("--fixtures", type=Path, required=True)
    contract = commands.add_parser("validate-contracts")
    contract.add_argument("--dataset", type=Path, required=True)
    contract.add_argument("--code-eval", type=Path, required=True)
    contract.add_argument("--signoff-schema", type=Path, required=True)
    contract.add_argument("--promptfoo-config", type=Path, required=True)
    signoff = commands.add_parser("validate-signoff")
    signoff.add_argument("--dataset", type=Path, required=True)
    signoff.add_argument("--code-eval", type=Path, required=True)
    signoff.add_argument("--signoff", type=Path, required=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    arguments = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if arguments.command == "run-code-eval":
            report = run_code_eval(dataset=arguments.dataset, output=arguments.output)
            print(f"code evaluation: {report['decision']}")
            return 0 if report["decision"] == "PASS" else 1
        elif arguments.command == "verify-code-eval":
            report = verify_code_eval(dataset=arguments.dataset, result=arguments.result)
            print(f"code evaluation: {report['decision']}")
            return 0 if report["decision"] == "PASS" else 1
        elif arguments.command == "self-test":
            self_test(fixtures=arguments.fixtures)
        elif arguments.command == "validate-signoff":
            validate_signoff(dataset=arguments.dataset, code_eval=arguments.code_eval, signoff=arguments.signoff)
        else:
            validate_contracts(dataset=arguments.dataset, code_eval=arguments.code_eval, signoff_schema=arguments.signoff_schema, promptfoo_config=arguments.promptfoo_config)
    except EvaluationContractError as error:
        print(f"evaluation contract rejected: {error}", file=sys.stderr)
        return 2
    print("evaluation contract passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
