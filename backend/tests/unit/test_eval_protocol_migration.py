"""Protocol renaming must preserve every frozen business input and expectation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from evals.build_project_datasets import chain
from evals.evaluate_meal import _dataset_contract
from evals.evaluate_vision import EvaluationContractError as VisionContractError, validate_vision_dataset
from evals.food_search.evaluate import EvaluationContractError as SearchContractError, validate_dataset
from evals.validate_dataset import DatasetValidationError


# Captured before the protocol migration; only protocol metadata is excluded.
DATASETS = [
    ("meal", "meal-cases.jsonl", "meal-case.v2", "phase02",
     "e6a6f9f38d2e236b3042a3d95edbaf0b6bfa3bf2db0e706446dfd71a2bceef79"),
    ("vision", "vision-cases.jsonl", "vision-case.v2", "phase03",
     "0fdb138f1393c1c760238dfd2920069d5f13e663e8886a953c5101395cb523a5"),
    ("food_search", "food_search/cases.jsonl", "food_search-case.v2", "phase063",
     "48a0a51ca78020e41835b0a22f07a2ae1ac20febbd08ec33280c33504ca24bd2"),
]


@pytest.mark.parametrize("domain,filename,schema,legacy,digest", DATASETS)
def test_business_contract_is_unchanged_by_protocol_rename(domain, filename, schema, legacy, digest):
    rows = [json.loads(line) for line in (Path("evals") / filename).read_text().splitlines()]
    assert [row["case_id"] for row in rows] == [f"{domain}-{n:03d}" for n in range(1, len(rows) + 1)]
    assert {row["schema_version"] for row in rows} == {schema}
    semantic = [{k: v for k, v in row.items()
                 if k not in {"case_id", "schema_version", "parent_hash", "case_hash"}} for row in rows]
    actual = hashlib.sha256(json.dumps(semantic, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")).encode()).hexdigest()
    assert actual == digest


@pytest.mark.parametrize("domain,filename,schema,legacy,digest", DATASETS)
def test_current_validators_reject_rehashed_legacy_case_identifiers(
    tmp_path, domain, filename, schema, legacy, digest,
):
    rows = [json.loads(line) for line in (Path("evals") / filename).read_text().splitlines()]
    dataset = tmp_path / "legacy.jsonl"
    dataset.write_text(chain(rows, legacy, schema))
    validator, error = {
        "meal": (_dataset_contract, DatasetValidationError),
        "vision": (validate_vision_dataset, VisionContractError),
        "food_search": (validate_dataset, SearchContractError),
    }[domain]
    with pytest.raises(error, match="id|identifier"):
        validator(dataset)


def test_current_meal_gates_reject_original_historical_evidence():
    from evals.evaluate_meal import EvaluationContractError, verify_code_eval
    from evals.release_meal import verify_release

    history = Path("tests/fixtures/eval_history")
    with pytest.raises(EvaluationContractError, match="schema"):
        verify_code_eval(dataset=Path("evals/meal-cases.jsonl"), result=history / "phase2-code-eval.json")
    with pytest.raises(EvaluationContractError, match="schema"):
        verify_release(history / "phase2-release.json")


@pytest.mark.parametrize("field,legacy", [
    ("schema_version", "phase063-release.v3"), ("evaluator_version", "phase063-evaluator.v3"),
])
def test_food_search_rejects_legacy_versions_even_with_valid_evidence_hash(tmp_path, field, legacy):
    from evals.food_search.evaluate import _hash, verify_release

    payload = json.loads(Path("evals/food_search/release.json").read_text())
    payload[field] = legacy
    payload.pop("evidence_hash")
    payload["evidence_hash"] = _hash(payload)
    report = tmp_path / "legacy-release.json"
    report.write_text(json.dumps(payload))
    with pytest.raises(SearchContractError, match="version"):
        verify_release(report)
