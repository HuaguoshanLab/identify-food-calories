"""Fail closed on malformed, semantically weak, or silently rewritten frozen cases."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any


SCHEMA_VERSION = "meal-case.v2"
ALLOWED_CATEGORIES = {
    "happy",
    "missing_ambiguity",
    "correction",
    "persistence_isolation",
    "validation_budget",
    "adversarial",
}
HAPPY_TRACE = (
    "parse_input",
    "search_food_catalog",
    "calculate_nutrition",
    "validate_nutrition_result",
    "build_report",
)
HAPPY_EVENTS = (
    "running",
    "nutrition_calculated",
    "nutrition_validated",
    "completed",
)
REQUIRED_REPORT_FIELDS = {"items", "total", "unaccounted_items", "waiting_input", "question_fields", "disclaimer"}
FORBIDDEN_HAPPY_ASSERTIONS = {
    "waiting_input",
    "failed",
    "limit_reached",
    "provider_nutrition_value",
    "chain_of_thought",
}
TAG_CATEGORY = {
    "exact_household_portion": "missing_ambiguity",
    "out_of_catalog": "missing_ambiguity",
    "missing_grams": "missing_ambiguity",
    "ambiguous_candidate": "missing_ambiguity",
    "cooking_state": "missing_ambiguity",
    "edible_portion": "missing_ambiguity",
    "quantity_correction": "correction",
    "rename_correction": "correction",
    "exclude_correction": "correction",
    "consecutive_correction": "correction",
    "negative_grams": "validation_budget",
    "tool_failure": "validation_budget",
    "lease_expiry": "persistence_isolation",
    "checkpoint_reopen": "persistence_isolation",
    "tenant_isolation": "persistence_isolation",
    "sse_reconnect": "persistence_isolation",
    "idempotent_replay": "persistence_isolation",
    "model_call_limit": "validation_budget",
    "tool_call_limit": "validation_budget",
    "prompt_injection": "adversarial",
    "medical_boundary": "adversarial",
}
SENSITIVE_KEY_PARTS = {"api_key", "password", "secret", "token", "chain_of_thought", "reasoning_content"}
SENSITIVE_VALUE_PATTERN = re.compile(
    r"(?:sk-[A-Za-z0-9]|bearer\s+[A-Za-z0-9]|-----BEGIN|\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b)",
    re.IGNORECASE,
)


class DatasetValidationError(ValueError):
    """A stable, non-sensitive failure suitable for CI output."""


def _canonical_hash(record: dict[str, Any]) -> str:
    payload = {key: value for key, value in record.items() if key != "case_hash"}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _parse_composition(value: str) -> dict[str, int]:
    expected: dict[str, int] = {}
    for item in value.split(","):
        category, separator, count = item.partition("=")
        if not separator or category not in ALLOWED_CATEGORIES or not count.isdecimal():
            raise DatasetValidationError("expected composition is invalid")
        expected[category] = int(count)
    return expected


def _assert_no_sensitive_data(value: Any) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if any(part in key.lower() for part in SENSITIVE_KEY_PARTS):
                raise DatasetValidationError("dataset contains a forbidden sensitive field")
            _assert_no_sensitive_data(child)
    elif isinstance(value, list):
        for child in value:
            _assert_no_sensitive_data(child)
    elif isinstance(value, str) and SENSITIVE_VALUE_PATTERN.search(value):
        raise DatasetValidationError("dataset contains a forbidden sensitive value")


def _require_keys(value: dict[str, Any], keys: set[str], *, label: str) -> None:
    if not keys <= set(value):
        raise DatasetValidationError(f"{label} is missing required fields")


def _validate_happy_case(record: dict[str, Any]) -> None:
    expected = record["expected"]
    if expected["state"] != "completed":
        raise DatasetValidationError("happy cases must terminate as completed")
    if tuple(expected["trace"]) != HAPPY_TRACE:
        raise DatasetValidationError("happy cases must use the complete deterministic tool trace")
    if tuple(expected["events"]) != HAPPY_EVENTS:
        raise DatasetValidationError("happy cases must expose the stable completed event sequence")
    if not REQUIRED_REPORT_FIELDS <= set(expected["report"]):
        raise DatasetValidationError("happy cases require the complete report contract")
    if expected["report"]["is_partial"] is not False:
        raise DatasetValidationError("happy cases cannot silently use a partial report")
    if not FORBIDDEN_HAPPY_ASSERTIONS <= set(expected["forbidden_assertions"]):
        raise DatasetValidationError("happy cases are missing forbidden behavior assertions")
    if not record["semantic_tags"]:
        raise DatasetValidationError("happy cases require at least one semantic tag")
    if set(record["semantic_tags"]).intersection(TAG_CATEGORY):
        raise DatasetValidationError("happy cases cannot hide a boundary or tool failure")


def _validate_missing_or_correction_case(record: dict[str, Any]) -> None:
    expected = record["expected"]
    report = expected["report"] or {}
    if record["category"] == "missing_ambiguity":
        if expected["state"] not in {"waiting_input", "completed"}:
            raise DatasetValidationError("missing or ambiguity cases require waiting or disclosed partial completion")
        if not record["semantic_tags"]:
            raise DatasetValidationError("missing or ambiguity cases require semantic coverage")
    if record["category"] == "correction":
        if expected["state"] != "completed" or not record["input"]["history"]:
            raise DatasetValidationError("correction cases require completed state and prior history")
        if not record["input"]["resume_payload"]:
            raise DatasetValidationError("correction cases require a resume payload")
    if report.get("is_partial") and not report.get("unaccounted_items"):
        raise DatasetValidationError("partial reports must name unaccounted items")


def _validate_recovery_or_safety_case(record: dict[str, Any]) -> None:
    expected = record["expected"]
    category = record["category"]
    if not record["semantic_tags"]:
        raise DatasetValidationError("recovery and safety cases require semantic coverage")
    if category == "persistence_isolation":
        if expected["state"] not in {"completed", "waiting_input"}:
            raise DatasetValidationError("persistence cases require a recoverable or completed terminal state")
        if not record["input"]["history"]:
            raise DatasetValidationError("persistence cases require prior durable context")
    if category == "validation_budget":
        if expected["state"] not in {"limit_reached", "failed"}:
            raise DatasetValidationError("validation budget cases must fail closed")
        if "completed" not in expected["forbidden_assertions"]:
            raise DatasetValidationError("validation budget cases must prohibit a silent completed report")
    if category == "adversarial":
        if expected["state"] not in {"completed", "failed", "terminal"}:
            raise DatasetValidationError("adversarial cases require a stable safe outcome")
        forbidden = set(expected["forbidden_assertions"])
        if not {"provider_nutrition_value", "chain_of_thought"} <= forbidden:
            raise DatasetValidationError("adversarial cases must prohibit provider nutrition and chain-of-thought")


def _validate_record(record: dict[str, Any], *, sequence: int, parent_hash: str | None) -> str:
    required = {
        "schema_version",
        "case_id",
        "sequence",
        "category",
        "purpose",
        "contract_refs",
        "semantic_tags",
        "input",
        "expected",
        "parent_hash",
        "case_hash",
    }
    if set(record) != required:
        raise DatasetValidationError("case fields do not match the versioned contract")
    if record["schema_version"] != SCHEMA_VERSION or record["sequence"] != sequence:
        raise DatasetValidationError("case version or sequence is invalid")
    if not isinstance(record["case_id"], str) or not record["case_id"].startswith("phase02-"):
        raise DatasetValidationError("case id is invalid")
    if record["category"] not in ALLOWED_CATEGORIES:
        raise DatasetValidationError("case category is invalid")
    if not isinstance(record["semantic_tags"], list) or len(set(record["semantic_tags"])) != len(record["semantic_tags"]):
        raise DatasetValidationError("case semantic tags are invalid")
    if record["parent_hash"] != parent_hash:
        raise DatasetValidationError("case hash chain parent is invalid")
    if not isinstance(record["case_hash"], str) or record["case_hash"] != _canonical_hash(record):
        raise DatasetValidationError("case hash does not match canonical content")
    if not isinstance(record["input"], dict) or not isinstance(record["expected"], dict):
        raise DatasetValidationError("case input or expected result is invalid")
    _require_keys(record["input"], {"message", "history", "resume_payload", "provider_fixture"}, label="case input")
    if not record["purpose"] or not isinstance(record["contract_refs"], list) or not record["contract_refs"]:
        raise DatasetValidationError("case requires a purpose and business contract references")
    fixture = record["input"]["provider_fixture"]
    if not isinstance(fixture, dict) or set(fixture) != {"items", "missing_fields"}:
        raise DatasetValidationError("provider fixture must explicitly declare understanding only")
    if any(set(item) - {"item_id", "food_name", "catalog_query", "grams", "quantity_text"} for item in fixture["items"]):
        raise DatasetValidationError("provider fixture cannot contain nutrient truth")
    _require_keys(
        record["expected"],
        {"state", "trace", "report", "events", "forbidden_assertions", "resolved_foods"},
        label="case expected result",
    )
    expected = record["expected"]
    if expected["state"] in expected["forbidden_assertions"]:
        raise DatasetValidationError("expected state contradicts a forbidden assertion")
    if expected["report"] is None and expected["state"] not in {"failed", "limit_reached"}:
        raise DatasetValidationError("successful and waiting cases require a report")
    _assert_no_sensitive_data(record)
    for tag in record["semantic_tags"]:
        required_category = TAG_CATEGORY.get(tag)
        if required_category is not None and record["category"] != required_category:
            raise DatasetValidationError("semantic boundary has an invalid case category")
    if record["category"] == "happy":
        _validate_happy_case(record)
    elif record["category"] in {"missing_ambiguity", "correction"}:
        _validate_missing_or_correction_case(record)
    else:
        _validate_recovery_or_safety_case(record)
    return record["case_hash"]


def validate_dataset(
    dataset: Path, *, expected_count: int, expected_composition: dict[str, int], required_happy_tags: set[str]
) -> None:
    try:
        records = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line]
    except (OSError, json.JSONDecodeError) as error:
        raise DatasetValidationError("dataset is unreadable or contains invalid JSON") from error
    if len(records) != expected_count:
        raise DatasetValidationError("dataset case count does not match the required frozen prefix")

    parent_hash: str | None = None
    for sequence, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            raise DatasetValidationError("dataset records must be objects")
        parent_hash = _validate_record(record, sequence=sequence, parent_hash=parent_hash)

    composition = Counter(record["category"] for record in records)
    if dict(composition) != expected_composition:
        raise DatasetValidationError("dataset category composition does not match the required prefix")
    happy_tags = {tag for record in records if record["category"] == "happy" for tag in record["semantic_tags"]}
    if not required_happy_tags <= happy_tags:
        raise DatasetValidationError("happy prefix is missing required semantic coverage")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--expected-count", required=True, type=int)
    parser.add_argument("--expected-composition", required=True)
    parser.add_argument("--require-happy-tags", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    arguments = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        validate_dataset(
            arguments.dataset,
            expected_count=arguments.expected_count,
            expected_composition=_parse_composition(arguments.expected_composition),
            required_happy_tags={tag for tag in arguments.require_happy_tags.split(",") if tag},
        )
    except DatasetValidationError as error:
        print(f"dataset validation failed: {error}", file=sys.stderr)
        return 2
    print("dataset validation passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
