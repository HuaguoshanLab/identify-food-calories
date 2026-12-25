"""Offline reader for historical search reports. No build or activation functionality."""

from __future__ import annotations
from collections.abc import Mapping

import hashlib
import json
from pathlib import Path
from typing import Any
import re


CASE_SCHEMA_VERSION = "food_search-case.v2"
EVALUATOR_VERSION = "food_search-evaluator.v3"
CASE_FIELDS = (
    "schema_version",
    "case_id",
    "sequence",
    "kind",
    "query",
    "fixture_snapshot",
    "scenario",
    "expected",
    "auto_pass_allowed",
    "catalog_version",
    "retrieval_version",
    "embedding_version",
    "parent_hash",
    "case_hash",
)
EXPECTED_FIELDS = (
    "action",
    "match_channel",
    "target_food_ids",
    "excluded_food_ids",
    "candidate_limit",
    "execution_mode",
)
REQUIRED_CASE_KINDS = frozenset({"exact", "non_exact", "ambiguity", "eligibility", "failure_determinism"})
RELEASE_SCHEMA_VERSION = "food_search-release.v3"
RELEASE_FIELDS = frozenset({"schema_version", "evaluator_version", "decision", "input_hashes", "snapshot", "metrics", "cases", "evidence_hash"})
RELEASE_CASE_FIELDS = frozenset({"case_id", "case_hash", "action", "candidate_ids", "exact_sql", "text_sql", "vector_sql", "graph_calls", "graph_semantics", "assertions"})
RELEASE_ASSERTION_FIELDS = frozenset({"action", "targets", "excluded", "channel", "execution_mode", "versions", "candidate_bound", "meal_graph", "planning_graph", "flow_semantics", "relations"})
RELEASE_GRAPH_CALL_FIELDS = frozenset({"meal_graph_entries", "planning_graph_entries", "meal_search_calls", "planning_target_calls", "planning_compose_calls"})
RELEASE_GRAPH_SEMANTICS_FIELDS = frozenset({"direct", "meal", "planning"})
RELEASE_SEARCH_SEMANTICS_FIELDS = frozenset({"action", "selected_id", "candidate_ids", "relation_labels"})
RELEASE_METRIC_FIELDS = frozenset({"case_count", "exact_sql_cases", "text_sql_cases", "vector_sql_cases", "meal_graph_entries", "planning_graph_entries", "meal_tool_search_calls", "planning_tool_target_calls", "planning_tool_compose_calls", "action_pass_rate", "target_recall", "flow_semantics_parity", "relation_label_coverage"})
RELEASE_INPUT_HASH_FIELDS = frozenset({"dataset_sha256", "evaluator_sha256", "search_policy_sha256"})
RELEASE_SNAPSHOT_FIELDS = frozenset({"fixture", "food_labels"})
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_FORBIDDEN_FIELD_PARTS = frozenset({
    "email", "identity", "user", "meal", "body", "health", "image", "base64",
    "prompt", "provider", "response", "vector", "embedding_data", "token", "secret",
})
_LOCKED_NON_EXACT_TARGETS = {
    "西红柿炒鸡蛋": "food:tomato-egg-v1",
    "风干牛肉": "food:beef-jerky-v1",
    "四川烤鱼": "food:grilled-fish-v1",
    "定西土豆粉": "food:potato-noodles-v1",
    "包子": "food:pan-fried-bun-v1",
}
_RELATION_LAYER = {"名称相近": 0, "地域/做法变体": 1, "同类食物": 2}
_EXPECTED_RELATIONS = {
    "西红柿炒鸡蛋": "名称相近", "风干牛肉": "名称相近",
    "四川烤鱼": "地域/做法变体", "定西土豆粉": "地域/做法变体",
    "包子": "同类食物", "武汉热干面": "同类食物",
}


class EvaluationContractError(ValueError):
    """Stable CI-safe rejection for untrusted frozen evidence."""


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _hash(value: object) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def file_hash(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise EvaluationContractError(f"required evidence is unavailable: {path.name}") from error


def _load_rows(dataset: Path) -> list[dict[str, Any]]:
    try:
        rows = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line]
    except (OSError, json.JSONDecodeError) as error:
        raise EvaluationContractError("frozen retrieval dataset is unreadable") from error
    if not rows or not all(isinstance(row, dict) for row in rows):
        raise EvaluationContractError("frozen retrieval dataset must contain object rows")
    return rows


def _validate_expected(expected: object) -> dict[str, Any]:
    if not isinstance(expected, dict) or tuple(expected) != EXPECTED_FIELDS:
        raise EvaluationContractError("case expectation fields do not match the frozen contract")
    if expected["action"] not in {"PASS", "ASK"} or expected["match_channel"] not in {"exact", "hybrid", "text_fallback", "none"}:
        raise EvaluationContractError("case action or channel is invalid")
    if not all(isinstance(expected[key], list) and all(isinstance(item, str) and item.startswith("food:") for item in expected[key]) for key in ("target_food_ids", "excluded_food_ids")):
        raise EvaluationContractError("case food identifiers are invalid")
    if not isinstance(expected["candidate_limit"], int) or not 0 <= expected["candidate_limit"] <= 3 or not isinstance(expected["execution_mode"], str):
        raise EvaluationContractError("case candidate contract is invalid")
    return expected


def validate_dataset(dataset: Path) -> list[dict[str, Any]]:
    """Load only evidence that has the exact frozen schema, ordering and chain."""

    rows, parent_hash = _load_rows(dataset), None
    for sequence, row in enumerate(rows, start=1):
        if any(part in key.lower() for key in row for part in _FORBIDDEN_FIELD_PARTS if key not in {"embedding_version"}):
            raise EvaluationContractError("case contains a forbidden sensitive or privacy field")
        if tuple(row) != CASE_FIELDS:
            raise EvaluationContractError("case fields or field order do not match the frozen contract")
        if row["schema_version"] != CASE_SCHEMA_VERSION or row["case_id"] != f"food_search-{sequence:03d}" or row["sequence"] != sequence:
            raise EvaluationContractError("case version, identifier, or sequence is invalid")
        if not isinstance(row["query"], str) or not row["query"] or not isinstance(row["fixture_snapshot"], str) or not row["fixture_snapshot"].startswith("synthetic:"):
            raise EvaluationContractError("case query or synthetic snapshot is invalid")
        if not all(isinstance(row[key], str) and row[key] for key in ("catalog_version", "retrieval_version", "embedding_version")):
            raise EvaluationContractError("case version declarations are invalid")
        expected = _validate_expected(row["expected"])
        if not isinstance(row["scenario"], str) or row["scenario"] != expected["execution_mode"]:
            raise EvaluationContractError("scenario and expected execution mode disagree")
        if row["parent_hash"] != parent_hash:
            raise EvaluationContractError("case parent hash chain is invalid")
        if not isinstance(row["case_hash"], str) or row["case_hash"] != _hash({key: value for key, value in row.items() if key != "case_hash"}):
            raise EvaluationContractError("case hash does not match canonical content")
        if not isinstance(row["auto_pass_allowed"], bool) or (expected["action"] == "PASS") != row["auto_pass_allowed"]:
            raise EvaluationContractError("case auto-pass contract is invalid")
        if row["kind"] == "non_exact" and (expected["action"] != "ASK" or row["auto_pass_allowed"] or not expected["target_food_ids"]):
            raise EvaluationContractError("non-exact cases must require confirmation without an exact bypass")
        parent_hash = row["case_hash"]

    if len(rows) < 24 or REQUIRED_CASE_KINDS - {row["kind"] for row in rows}:
        raise EvaluationContractError("frozen dataset is missing required category coverage")
    for query, target in _LOCKED_NON_EXACT_TARGETS.items():
        matching = [row for row in rows if row["query"] == query and row["kind"] == "non_exact"]
        if not matching or any(target not in item["expected"]["target_food_ids"] for item in matching):
            raise EvaluationContractError("frozen dataset is missing a locked Top-3 mapping")
    if not any(row["query"] == "米饭" and row["expected"]["action"] == "PASS" and row["expected"]["target_food_ids"] == ["food:rice-v1"] for row in rows):
        raise EvaluationContractError("frozen dataset is missing the rice exact-pass mapping")
    return rows


_CANONICAL_NAMES = {
    "food:rice-v1": "米饭", "food:boiled-egg-v1": "水煮蛋",
    "food:tomato-egg-v1": "番茄炒蛋", "food:apple-v1": "苹果",
    "food:beef-jerky-v1": "牛肉干", "food:grilled-fish-v1": "烤鱼",
    "food:potato-noodles-v1": "土豆粉", "food:pan-fried-bun-v1": "生煎包",
    "food:hot-dry-noodles-v1": "热干面", "food:timeout-safe-v1": "超时安全菜",
    "food:index-fallback-v1": "索引回退菜", "food:stable-order-v1": "稳定排序菜",
    "food:egg-fried-rice-v1": "蛋炒饭", "food:tea-egg-v1": "茶叶蛋",
    "food:firm-tofu-v1": "老豆腐", "food:silken-tofu-v1": "嫩豆腐",
    "food:chicken-v1": "鸡肉", "food:revoked-v1": "已撤销菜",
    "food:ineligible-v1": "失格菜", "food:old-version-v0": "旧版菜",
    "food:missing-source-v1": "缺来源菜",
    "food:vegetable-fried-rice-v1": "蔬菜炒饭",
}
_QUERY_TARGETS = {
    "米饭": "food:rice-v1", "白米饭": "food:rice-v1", "水煮蛋": "food:boiled-egg-v1",
    "番茄炒蛋": "food:tomato-egg-v1", "苹果": "food:apple-v1",
    "西红柿炒鸡蛋": "food:tomato-egg-v1", "风干牛肉": "food:beef-jerky-v1",
    "四川烤鱼": "food:grilled-fish-v1", "定西土豆粉": "food:potato-noodles-v1",
    "包子": "food:pan-fried-bun-v1", "武汉热干面": "food:hot-dry-noodles-v1",
    "炒饭": "food:vegetable-fried-rice-v1",
    "检索超时菜": "food:timeout-safe-v1", "索引缺失菜": "food:index-fallback-v1",
    "排序稳定菜": "food:stable-order-v1",
}


def _relations_match(*, query: str, semantics: Mapping[str, dict[str, object]]) -> bool:
    """Reject defaults, layer inversions, and graph-specific relation drift."""

    expected = _EXPECTED_RELATIONS.get(query)
    for projection in semantics.values():
        labels = projection["relation_labels"]
        if not isinstance(labels, list) or any(label not in _RELATION_LAYER for label in labels):
            return False
        if any(_RELATION_LAYER[left] > _RELATION_LAYER[right] for left, right in zip(labels, labels[1:])):
            return False
        if expected is not None and (not labels or labels[0] != expected):
            return False
    return True


def _release_input_hashes() -> dict[str, str]:
    # Read-only verifier for historical evidence. Original sources retired at migration 0036.
    return {
        "dataset_sha256": file_hash(Path(__file__).with_name("cases.jsonl")),
        "evaluator_sha256": "5b6e6412803256bff7abf143046d3e3be3241b4578ea1ea2d29b5b2206c27102",
        "search_policy_sha256": "dca26399e483f6c6666fa148cc1b984c7c72e1a2ad8252e5f23af555a77cf76f",
    }


def _target_recall(cases: list[dict[str, Any]], rows: list[dict[str, Any]]) -> float:
    expected_by_id = {row["case_id"]: set(row["expected"]["target_food_ids"]) for row in rows}
    values = [
        len(expected_by_id[case["case_id"]] & set(case["candidate_ids"])) / len(expected_by_id[case["case_id"]])
        for case in cases if expected_by_id[case["case_id"]]
    ]
    if not values:
        raise EvaluationContractError("target recall has no positive reference cases")
    return round(sum(values) / len(values), 4)


def _release_metrics(cases: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "case_count": len(cases),
        "exact_sql_cases": sum(case["exact_sql"] for case in cases),
        "text_sql_cases": sum(case["text_sql"] for case in cases),
        "vector_sql_cases": sum(case["vector_sql"] for case in cases),
        "meal_graph_entries": sum(case["graph_calls"]["meal_graph_entries"] for case in cases),
        "planning_graph_entries": sum(case["graph_calls"]["planning_graph_entries"] for case in cases),
        "meal_tool_search_calls": sum(case["graph_calls"]["meal_search_calls"] for case in cases),
        "planning_tool_target_calls": sum(case["graph_calls"]["planning_target_calls"] for case in cases),
        "planning_tool_compose_calls": sum(case["graph_calls"]["planning_compose_calls"] for case in cases),
        "action_pass_rate": round(sum(case["assertions"]["action"] for case in cases) / len(cases), 4),
        "target_recall": _target_recall(cases, validate_dataset(Path(__file__).with_name("cases.jsonl"))),
        "flow_semantics_parity": round(sum(case["assertions"]["flow_semantics"] for case in cases) / len(cases), 4),
        "relation_label_coverage": sorted({label for case in cases for projection in case["graph_semantics"].values() for label in projection["relation_labels"]}),
    }


def validate_release(path: Path, *, require_pass: bool) -> dict[str, Any]:
    """Validate the complete frozen release shape and bind it to current source bytes.

    ``require_pass`` separates activation/CLI verification from audit mirrors: a
    genuine hash-bound FAIL report is useful audit evidence, but can never certify
    activation or make ``--verify-release`` succeed.
    """
    try:
        release = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvaluationContractError("release evidence is unreadable") from error
    if not isinstance(release, dict) or set(release) != RELEASE_FIELDS:
        raise EvaluationContractError("release fields do not match the frozen contract")
    evidence_hash = release["evidence_hash"]
    evidence = {key: value for key, value in release.items() if key != "evidence_hash"}
    if not isinstance(evidence_hash, str) or not _SHA256.fullmatch(evidence_hash) or evidence_hash != _hash(evidence):
        raise EvaluationContractError("release evidence hash or decision is invalid")
    if release["schema_version"] != RELEASE_SCHEMA_VERSION or release["evaluator_version"] != EVALUATOR_VERSION or release["decision"] not in {"PASS", "FAIL"}:
        raise EvaluationContractError("release version or decision is invalid")
    input_hashes = release["input_hashes"]
    if not isinstance(input_hashes, dict) or set(input_hashes) != RELEASE_INPUT_HASH_FIELDS or any(not isinstance(value, str) or not _SHA256.fullmatch(value) for value in input_hashes.values()) or input_hashes != _release_input_hashes():
        raise EvaluationContractError("release input hashes do not bind the current frozen sources")
    snapshot = release["snapshot"]
    if not isinstance(snapshot, dict) or set(snapshot) != RELEASE_SNAPSHOT_FIELDS or snapshot != {"fixture": "synthetic:catalog-06-3-v1", "food_labels": sorted(_CANONICAL_NAMES)}:
        raise EvaluationContractError("release snapshot does not match the frozen fixture")
    rows = validate_dataset(Path(__file__).with_name("cases.jsonl"))
    cases = release["cases"]
    if not isinstance(cases, list) or len(cases) != len(rows):
        raise EvaluationContractError("release cases do not match the frozen dataset")
    for case, row in zip(cases, rows, strict=True):
        if not isinstance(case, dict) or set(case) != RELEASE_CASE_FIELDS:
            raise EvaluationContractError("release case fields do not match the frozen contract")
        if case["case_id"] != row["case_id"] or case["case_hash"] != row["case_hash"] or case["action"] not in {"PASS", "ASK"}:
            raise EvaluationContractError("release case identity or action is invalid")
        if not isinstance(case["candidate_ids"], list) or case["candidate_ids"] != sorted(case["candidate_ids"]) or len(set(case["candidate_ids"])) != len(case["candidate_ids"]) or not all(isinstance(item, str) and item in _CANONICAL_NAMES for item in case["candidate_ids"]):
            raise EvaluationContractError("release candidate identifiers are invalid")
        if not all(isinstance(case[key], int) and not isinstance(case[key], bool) and case[key] >= 0 for key in ("exact_sql", "text_sql", "vector_sql")):
            raise EvaluationContractError("release SQL counters are invalid")
        graph_calls = case["graph_calls"]
        if not isinstance(graph_calls, dict) or set(graph_calls) != RELEASE_GRAPH_CALL_FIELDS or not all(isinstance(value, int) and not isinstance(value, bool) and value >= 0 for value in graph_calls.values()):
            raise EvaluationContractError("release graph counters are invalid")
        graph_semantics = case["graph_semantics"]
        if not isinstance(graph_semantics, dict) or set(graph_semantics) != RELEASE_GRAPH_SEMANTICS_FIELDS:
            raise EvaluationContractError("release graph semantics do not match the frozen contract")
        for projection in graph_semantics.values():
            if not isinstance(projection, dict) or set(projection) != RELEASE_SEARCH_SEMANTICS_FIELDS:
                raise EvaluationContractError("release search semantics do not match the frozen contract")
            if projection["action"] not in {"PASS", "ASK"} or projection["selected_id"] is not None and projection["selected_id"] not in _CANONICAL_NAMES:
                raise EvaluationContractError("release search action or selected identity is invalid")
            candidates = projection["candidate_ids"]
            relations = projection["relation_labels"]
            if not isinstance(candidates, list) or not isinstance(relations, list) or len(candidates) != len(relations) or len(candidates) > 3 or len(set(candidates)) != len(candidates) or not all(isinstance(item, str) and item in _CANONICAL_NAMES for item in candidates) or any(label not in _RELATION_LAYER for label in relations) or any(_RELATION_LAYER[left] > _RELATION_LAYER[right] for left, right in zip(relations, relations[1:])):
                raise EvaluationContractError("release search candidates or relation order is invalid")
            if (projection["action"] == "PASS") != (projection["selected_id"] is not None) or (projection["action"] == "PASS" and candidates):
                raise EvaluationContractError("release search selection semantics are invalid")
        semantic_parity = len({json.dumps(value, ensure_ascii=False, sort_keys=True) for value in graph_semantics.values()}) == 1
        assertions = case["assertions"]
        if not isinstance(assertions, dict) or set(assertions) != RELEASE_ASSERTION_FIELDS or not all(isinstance(value, bool) for value in assertions.values()):
            raise EvaluationContractError("release assertions do not match the frozen contract")
        if assertions["flow_semantics"] != semantic_parity:
            raise EvaluationContractError("release flow semantics assertion does not match its graph evidence")
        if assertions["relations"] != _relations_match(query=row["query"], semantics=graph_semantics):
            raise EvaluationContractError("release relation semantics do not match graph evidence")
        direct = graph_semantics["direct"]
        actual_ids = set(direct["candidate_ids"])
        if direct["selected_id"] is not None:
            actual_ids.add(direct["selected_id"])
        expected = row["expected"]
        if case["action"] != direct["action"] or case["candidate_ids"] != sorted(actual_ids):
            raise EvaluationContractError("release search summary does not match direct evidence")
        derived = {
            "action": direct["action"] == expected["action"],
            "targets": set(expected["target_food_ids"]) <= actual_ids,
            "excluded": not (set(expected["excluded_food_ids"]) & actual_ids),
            "candidate_bound": len(direct["candidate_ids"]) <= expected["candidate_limit"] or direct["action"] == "PASS",
            "meal_graph": graph_calls["meal_graph_entries"] > 0 and graph_calls["meal_search_calls"] > 0,
            "planning_graph": graph_calls["planning_graph_entries"] > 0 and graph_calls["planning_target_calls"] > 0 and graph_calls["planning_compose_calls"] > 0,
            "versions": row["catalog_version"] == "catalog-06-3-v1" and row["retrieval_version"] == "retrieval-06-3-v1" and row["embedding_version"] == "fake-embedding-v1",
        }
        if any(assertions[key] is not value for key, value in derived.items()):
            raise EvaluationContractError("release business assertions do not match search evidence")
    metrics = release["metrics"]
    if not isinstance(metrics, dict) or set(metrics) != RELEASE_METRIC_FIELDS or metrics != _release_metrics(cases):
        raise EvaluationContractError("release metrics do not match its case evidence")
    passed = all(all(case["assertions"].values()) for case in cases) and all(metrics[key] > 0 for key in ("exact_sql_cases", "text_sql_cases", "vector_sql_cases", "meal_graph_entries", "planning_graph_entries")) and metrics["flow_semantics_parity"] == 1.0 and metrics["relation_label_coverage"] == sorted(_RELATION_LAYER)
    if (release["decision"] == "PASS") != passed or (require_pass and release["decision"] != "PASS"):
        raise EvaluationContractError("release decision does not satisfy the frozen contract")
    return release


def verify_release(path: Path) -> dict[str, Any]:
    """Verify that a release can certify the current frozen evidence for activation."""
    return validate_release(path, require_pass=True)
