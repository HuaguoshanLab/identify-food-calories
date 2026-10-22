"""Contract tests for the optional, payload-free Langfuse release mirror."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import httpx

from evals.food_search.langfuse_publish import LangfusePublishError, publish_release
from evals.food_search.langfuse_retention import (
    HttpLangfuseRetentionClient,
    RetentionFailure,
    TraceRecord,
    main as retention_main,
    purge_detailed_experiments,
)


RELEASE = Path(__file__).parents[2] / "evals" / "food_search" / "release.json"


class _FakeObservation:
    def __init__(self) -> None:
        self.updates: list[dict[str, object]] = []

    def __enter__(self) -> _FakeObservation:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def update(self, **payload: object) -> None:
        self.updates.append(payload)


class _FakeLangfuse:
    def __init__(self) -> None:
        self.observations: list[tuple[dict[str, object], _FakeObservation]] = []
        self.scores: list[dict[str, object]] = []
        self.flushed = False

    def start_as_current_observation(self, **payload: object) -> _FakeObservation:
        observation = _FakeObservation()
        self.observations.append((payload, observation))
        return observation

    def create_score(self, **payload: object) -> None:
        self.scores.append(payload)

    def flush(self) -> None:
        self.flushed = True


def _release_copy(tmp_path: Path) -> Path:
    destination = tmp_path / "release.json"
    destination.write_bytes(RELEASE.read_bytes())
    return destination


def _write_rehashed_release(path: Path, payload: dict[str, object]) -> None:
    evidence = {key: value for key, value in payload.items() if key != "evidence_hash"}
    payload["evidence_hash"] = hashlib.sha256(
        json.dumps(evidence, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _make_contract_fail(payload: dict[str, object]) -> None:
    payload["decision"] = "FAIL"
    case = payload["cases"][0]
    # A FAIL must describe a real output mismatch, not a forged assertion bit.
    case["action"] = "ASK"
    for projection in case["graph_semantics"].values():
        projection.update(action="ASK", selected_id=None,
                          candidate_ids=["food:rice-v1"], relation_labels=["同类食物"])
    case["assertions"].update(action=False, candidate_bound=False, channel=False)
    payload["metrics"]["action_pass_rate"] = round(
        sum(case["assertions"]["action"] for case in payload["cases"]) / len(payload["cases"]), 4
    )


def _all_values(value: object) -> list[str]:
    if isinstance(value, dict):
        return [*map(str, value.keys()), *[item for nested in value.values() for item in _all_values(nested)]]
    if isinstance(value, list | tuple):
        return [item for nested in value for item in _all_values(nested)]
    return [str(value)]


def test_publish_mirrors_pass_and_fail_cases_with_only_safe_projection(tmp_path: Path) -> None:
    release = _release_copy(tmp_path)
    payload = json.loads(release.read_text(encoding="utf-8"))
    _make_contract_fail(payload)
    _write_rehashed_release(release, payload)
    original = release.read_bytes()
    client = _FakeLangfuse()

    result = publish_release(release, client_factory=lambda: client)

    assert result.published_cases == 30
    assert all(observation["name"] == "food_search.frozen_case" for observation, _ in client.observations)
    assert all(score["name"].startswith("food_search.") for score in client.scores)
    assert client.flushed is True
    assert len(client.observations) == 30
    # The mirror emits one categorical score for every frozen assertion.  Keep
    # this coupled to the release contract rather than the superseded five-key
    # assertion set, so adding a fail-closed check cannot silently drop a score.
    assert len(client.scores) == sum(
        len(case["assertions"]) for case in payload["cases"]
    )
    assert {"PASS", "ASK"} <= {payload["metadata"]["action"] for payload, _ in client.observations}
    assert "FAIL" in {score["value"] for score in client.scores}
    exported = _all_values(client.observations) + _all_values(client.scores)
    # Safe aggregate score names may contain words such as ``meal_graph``; this
    # assertion instead proves no human payload from the frozen report leaks.
    forbidden_payload = ("米饭", "番茄炒蛋", "must-not-export", "image-data", "secret-value")
    assert not any(part in value for part in forbidden_payload for value in exported)
    assert release.read_bytes() == original
    assert result.evidence_hash == payload["evidence_hash"]


@pytest.mark.parametrize(
    "field",
    [
        "query", "candidate_text", "user_id", "meal_body", "health_goal", "image",
        "base64", "prompt", "provider_response", "vector", "secret", "thought", "unknown",
    ],
)
def test_publish_rejects_sensitive_or_unknown_fields_before_client_creation(tmp_path: Path, field: str) -> None:
    release = _release_copy(tmp_path)
    payload = json.loads(release.read_text(encoding="utf-8"))
    payload["cases"][0][field] = "must-not-export"
    release.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    called = False

    def factory() -> _FakeLangfuse:
        nonlocal called
        called = True
        return _FakeLangfuse()

    with pytest.raises(LangfusePublishError, match="allowlist"):
        publish_release(release, client_factory=factory)

    assert called is False


def test_publish_mirrors_hash_bound_fail_release_and_preserves_report_bytes(tmp_path: Path) -> None:
    release = _release_copy(tmp_path)
    payload = json.loads(release.read_text(encoding="utf-8"))
    _make_contract_fail(payload)
    _write_rehashed_release(release, payload)
    original = release.read_bytes()

    client = _FakeLangfuse()
    result = publish_release(release, client_factory=lambda: client)

    assert release.read_bytes() == original
    assert result.published_cases == 30
    assert all(payload["metadata"]["release_decision"] == "FAIL" for payload, _ in client.observations)


def test_publish_rejects_rehashed_pass_with_false_assertion_before_client_creation(tmp_path: Path) -> None:
    release = _release_copy(tmp_path)
    payload = json.loads(release.read_text(encoding="utf-8"))
    payload["cases"][0]["assertions"]["action"] = False
    payload["metrics"]["action_pass_rate"] = round(
        sum(case["assertions"]["action"] for case in payload["cases"]) / len(payload["cases"]), 4
    )
    _write_rehashed_release(release, payload)
    called = False

    def factory() -> _FakeLangfuse:
        nonlocal called
        called = True
        return _FakeLangfuse()

    with pytest.raises(LangfusePublishError, match="strict frozen allowlist contract"):
        publish_release(release, client_factory=factory)

    assert called is False


class _FakeRetentionClient:
    def __init__(self, traces: list[TraceRecord], *, delayed_deletions: int = 0) -> None:
        self._traces = list(traces)
        self._delayed_deletions = delayed_deletions
        self._pending: set[str] = set()
        self.list_calls = 0
        self.deleted: list[tuple[str, ...]] = []

    def list_traces(self, *, cutoff_utc: datetime, page: int, limit: int) -> tuple[TraceRecord, ...]:
        self.list_calls += 1
        if self._pending and self.list_calls > self._delayed_deletions:
            self._traces = [trace for trace in self._traces if trace.trace_id not in self._pending]
            self._pending.clear()
        overdue = [trace for trace in self._traces if trace.timestamp_utc <= cutoff_utc]
        start = (page - 1) * limit
        return tuple(overdue[start : start + limit])

    def delete_traces(self, trace_ids: tuple[str, ...]) -> None:
        self.deleted.append(trace_ids)
        self._pending.update(trace_ids)


def _trace(trace_id: str, *, days_old: int, now: datetime, action: str) -> TraceRecord:
    return TraceRecord(trace_id=trace_id, timestamp_utc=now - timedelta(days=days_old), action=action)


def test_retention_keeps_29_days_and_purges_30_days_or_older_for_pass_and_fail() -> None:
    now = datetime(2026, 9, 11, 12, tzinfo=UTC)
    client = _FakeRetentionClient(
        [
            _trace("29-pass", days_old=29, now=now, action="PASS"),
            _trace("30-pass", days_old=30, now=now, action="PASS"),
            _trace("30-fail", days_old=30, now=now, action="FAIL"),
            _trace("31-fail", days_old=31, now=now, action="FAIL"),
        ]
    )

    report = purge_detailed_experiments(
        client=client,
        now=lambda: now,
        page_size=2,
        batch_size=2,
        max_pages=8,
        max_attempts=3,
        deadline_seconds=1,
        sleep=lambda _seconds: None,
    )

    assert report.as_json() == {
        "cutoff_utc": "2026-08-12T12:00:00Z",
        "scanned": 3,
        "requested": 3,
        "verified_deleted": 3,
        "remaining_overdue": 0,
        "status": "PASS",
    }
    assert {trace_id for batch in client.deleted for trace_id in batch} == {"30-pass", "30-fail", "31-fail"}


@pytest.mark.parametrize("new_count,legacy_count", [(0, 2), (2, 0), (2, 2)])
def test_http_retention_paginates_current_and_legacy_names_without_widening_scope(monkeypatch, new_count, legacy_count):
    """Renaming the publisher must not orphan older traces or select online traces."""
    now = datetime(2026, 10, 21, tzinfo=UTC)
    rows = [{"id": f"{name}-{index}", "name": name,
             "timestamp": (now - timedelta(days=31)).isoformat()}
            for name, count in (("food_search.frozen_case", new_count), ("phase063.frozen_case", legacy_count))
            for index in range(count)]
    rows.append({"id": "online", "name": "user.request", "timestamp": (now - timedelta(days=60)).isoformat()})
    requested_names = set()
    deleted = set()

    def handle(request):
        if request.method == "DELETE":
            deleted.update(json.loads(request.content)["traceIds"])
            return httpx.Response(200, json={})
        params = request.url.params
        requested_names.add(params["name"])
        assert params["name"] in {"food_search.frozen_case", "phase063.frozen_case"}
        eligible = [row for row in rows if row["name"] == params["name"] and row["id"] not in deleted]
        start = (int(params["page"]) - 1) * int(params["limit"])
        return httpx.Response(200, json={"data": eligible[start:start + int(params["limit"])]})

    original_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original_client(transport=httpx.MockTransport(handle), **kwargs))
    client = HttpLangfuseRetentionClient(base_url="https://langfuse.example.test", public_key="test-public",
                                       secret_key="test-secret", timeout_seconds=1)
    try:
        report = purge_detailed_experiments(client=client, now=lambda: now, page_size=1,
            batch_size=2, max_pages=8, deadline_seconds=2, sleep=lambda _: None)
    finally:
        client.close()
    assert requested_names == {"food_search.frozen_case", "phase063.frozen_case"}
    assert report.verified_deleted == new_count + legacy_count
    assert "online" not in deleted


def test_http_retention_rejects_unrelated_trace_returned_by_remote_filter(monkeypatch):
    now = datetime(2026, 10, 21, tzinfo=UTC)
    deleted = []

    def handle(request):
        if request.method == "DELETE":
            deleted.append(request)
        return httpx.Response(200, json={"data": [{"id": "online", "name": "user.request",
            "timestamp": (now - timedelta(days=60)).isoformat()}]})

    original_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original_client(transport=httpx.MockTransport(handle), **kwargs))
    client = HttpLangfuseRetentionClient(base_url="https://langfuse.example.test", public_key="test-public",
                                       secret_key="test-secret", timeout_seconds=1)
    try:
        with pytest.raises(RetentionFailure, match="RETENTION_LIST_INVALID"):
            purge_detailed_experiments(client=client, now=lambda: now, deadline_seconds=2)
    finally:
        client.close()
    assert not deleted


def test_retention_paginates_and_requeries_asynchronous_deletions_without_writing_files() -> None:
    now = datetime(2026, 9, 11, tzinfo=UTC)
    client = _FakeRetentionClient(
        [_trace(f"old-{index}", days_old=31, now=now, action="PASS" if index % 2 else "FAIL") for index in range(5)],
        delayed_deletions=5,
    )

    report = purge_detailed_experiments(
        client=client,
        now=lambda: now,
        page_size=2,
        batch_size=2,
        max_pages=8,
        max_attempts=6,
        deadline_seconds=1,
        sleep=lambda _seconds: None,
    )

    assert report.requested == 5
    assert report.verified_deleted == 5
    assert report.status == "PASS"
    assert len(client.deleted) == 3


def test_retention_fails_closed_when_async_deletion_cannot_be_verified() -> None:
    now = datetime(2026, 9, 11, 12, tzinfo=UTC)
    client = _FakeRetentionClient([_trace("old", days_old=31, now=now, action="FAIL")], delayed_deletions=99)

    with pytest.raises(RetentionFailure, match="RETENTION_UNVERIFIED"):
        purge_detailed_experiments(
            client=client,
            now=lambda: now,
            page_size=2,
            batch_size=2,
            max_pages=8,
            max_attempts=2,
            deadline_seconds=1,
            sleep=lambda _seconds: None,
        )


def test_retention_rejects_pages_that_exceed_the_configured_bound() -> None:
    now = datetime(2026, 9, 11, 12, tzinfo=UTC)
    client = _FakeRetentionClient([_trace(f"old-{index}", days_old=31, now=now, action="PASS") for index in range(3)])

    with pytest.raises(RetentionFailure, match="RETENTION_PAGE_LIMIT"):
        purge_detailed_experiments(
            client=client,
            now=lambda: now,
            page_size=1,
            batch_size=1,
            max_pages=2,
            max_attempts=2,
            deadline_seconds=1,
            sleep=lambda _seconds: None,
        )


def test_retention_cli_emits_only_exact_ephemeral_json_and_safe_failure_codes(capsys: pytest.CaptureFixture[str]) -> None:
    now = datetime(2026, 9, 11, 12, tzinfo=UTC)
    client = _FakeRetentionClient([_trace("old", days_old=31, now=now, action="FAIL")])

    code = retention_main(
        ["purge", "--older-than", "30d", "--verify", "--format", "json"],
        client_factory=lambda: client,
        now=lambda: now,
        sleep=lambda _seconds: None,
    )

    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out) == {
        "cutoff_utc": "2026-08-12T12:00:00Z",
        "scanned": 1,
        "requested": 1,
        "verified_deleted": 1,
        "remaining_overdue": 0,
        "status": "PASS",
    }
    assert captured.err == ""
