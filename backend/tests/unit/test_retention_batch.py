"""Regression contracts for bounded maintenance scheduling and aggregate tracing."""

import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

from app.agent.retention import RetentionWorker
from app.agent.service import RetentionPolicy, RetentionSweep
from app.core.tracing import suppress_tracing
from tests.unit.test_tracing_coverage import Client, runtime


NOW = datetime(2026, 10, 21, tzinfo=UTC)


def worker():
    return RetentionWorker(
        session_factory=Mock(), checkpointer=Mock(), image_safety=Mock(),
        policy=RetentionPolicy(7, 30, timedelta(hours=23, minutes=55), timedelta(minutes=5)),
        now=lambda: NOW,
    )


def test_overdue_or_failed_work_waits_for_poll_instead_of_busy_looping():
    subject = worker()
    assert subject._next_delay(NOW - timedelta(days=1)) == timedelta(minutes=5)
    assert subject._next_delay(NOW) == timedelta(minutes=5)
    assert subject._next_delay(NOW + timedelta(seconds=2)) == timedelta(seconds=2)
    assert subject._next_delay(None) == timedelta(minutes=5)
    assert subject._next_delay(NOW + timedelta(hours=1)) == timedelta(minutes=5)


def test_many_deletions_export_one_batch_and_idle_cycles_export_nothing():
    from app.agent.checkpoint_tracing import TracedCheckpointSaver
    from langgraph.checkpoint.memory import InMemorySaver

    subject = worker()
    client = Client()
    subject._tracing = runtime(client)
    subject._checkpointer = TracedCheckpointSaver(InMemorySaver(), subject._tracing)
    subject._try_claim_postgres_lease = lambda: object()
    subject._release_postgres_lease = lambda _: None
    entries = tuple((f"private-thread-{i}", f"private-user-{i}") for i in range(50))
    sweep = RetentionSweep(entries, (), (), (), None)
    idle = RetentionSweep((), (), (), (), None)
    selections = iter([sweep, idle, idle, idle])
    subject._select_sweep = lambda: next(selections)
    subject._delete_thread_images = lambda **_: (0, True)
    subject._service = lambda: (Mock(), SimpleNamespace(finalize_thread_deletion=lambda **_: True))

    async def scenario():
        assert await subject._sweep_and_next_delay() == timedelta(minutes=5)
        assert await subject._sweep_and_next_delay() == timedelta(minutes=5)

    asyncio.run(scenario())
    assert len(client.records) == 1
    record = client.records[0]
    assert record["name"] == "后台维护 · 数据清理批次摘要"
    output = record["updates"][0]["output"]
    assert output["cleared_checkpoint_namespaces"] == 50
    assert output["deleted_threads"] == 50
    assert output["status"] == "completed"
    assert isinstance(output["elapsed_ms"], int)
    assert "private" not in str(client.records)


def test_failed_batch_retries_later_and_exports_safe_failure_summary():
    subject = worker()
    client = Client()
    subject._tracing = runtime(client)
    subject._try_claim_postgres_lease = lambda: object()
    subject._release_postgres_lease = Mock()
    subject._select_sweep = Mock(side_effect=RuntimeError("private database password"))
    assert asyncio.run(subject._sweep_and_next_delay()) == timedelta(minutes=5)
    subject._release_postgres_lease.assert_called_once()
    assert len(client.records) == 1
    assert client.records[0]["updates"][0]["metadata"]["status.code"] == "failed"
    assert "private" not in str(client.records)


def test_suppression_covers_explicit_runtimes_threads_and_restores_after_error():
    client = Client()
    tracing = runtime(client)

    async def scenario():
        entered = asyncio.Event()
        release = asyncio.Event()

        def in_thread():
            with tracing.span("checkpoint.delete", {}):
                pass

        async def maintenance():
            try:
                with suppress_tracing():
                    await asyncio.to_thread(in_thread)
                    entered.set()
                    await release.wait()
                    raise ValueError("private")
            except ValueError:
                pass
            with tracing.span("retention.sweep", {}):
                pass

        task = asyncio.create_task(maintenance())
        await entered.wait()
        with tracing.span("agent.run", {"operation.name": "meal_analysis.text"}):
            with tracing.span("checkpoint.write", {}):
                pass
        release.set()
        await task

    asyncio.run(scenario())
    assert [record["metadata"]["span.name"] for record in client.records] == [
        "agent.run", "checkpoint.write", "retention.sweep",
    ]


def test_stale_cleanup_candidate_never_calls_saver_and_closes_session():
    subject = worker()
    session = Mock()
    service = Mock()
    service.prepare_checkpoint_cleanup.return_value = False
    subject._service = lambda: (session, service)
    subject._delete_checkpoint_thread = Mock(side_effect=AssertionError("must not delete"))
    counters = {}
    asyncio.run(subject._apply_sweep(RetentionSweep((), (("thread", "user", 2),), (), (), None), counters))
    subject._delete_checkpoint_thread.assert_not_called()
    service.purge_expired_thread_events.assert_not_called()
    session.close.assert_called_once()


def test_checkpoint_failure_preserves_completed_counters_and_leaves_marker_uncommitted():
    subject = worker()
    client = Client()
    subject._tracing = runtime(client)
    subject._try_claim_postgres_lease = lambda: object()
    subject._release_postgres_lease = lambda _: None
    subject._select_sweep = lambda: RetentionSweep((), (("thread", "user", 2),), (), (), None)
    session, service = Mock(), Mock()
    service.prepare_checkpoint_cleanup.return_value = True
    subject._service = lambda: (session, service)

    async def fail(_):
        raise OSError("private saver credentials")

    subject._delete_checkpoint_thread = fail
    assert asyncio.run(subject._sweep_and_next_delay()) == timedelta(minutes=5)
    service.purge_expired_thread_events.assert_not_called()
    session.close.assert_called_once()
    assert client.records[0]["updates"][0]["output"]["cleared_checkpoint_namespaces"] == 0
    assert "private" not in str(client.records)


def test_trace_export_failure_cannot_change_cleanup_counts_or_delay():
    subject = worker()

    class BrokenTracing:
        @contextmanager
        def span(self, *_):
            raise RuntimeError("private export failure")
            yield

    subject._tracing = BrokenTracing()
    subject._try_claim_postgres_lease = lambda: object()
    subject._release_postgres_lease = lambda _: None
    subject._select_sweep = lambda: RetentionSweep((), (), (), (), None)
    subject._memory_provider_work = lambda: (2, 0)
    assert asyncio.run(subject._sweep_and_next_delay()) == timedelta(minutes=5)
    assert subject.last_stats.provisioned_memories == 2


def test_phoenix_suppression_keeps_only_allowlisted_batch_metrics():
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from app.core.config import Settings
    from app.core.tracing import create_tracing_runtime

    exporter = InMemorySpanExporter()
    tracing = create_tracing_runtime(Settings(
        _env_file=None, tracing_enabled=True, tracing_backend="phoenix",
        tracing_collector_endpoint="https://collector.example/v1/traces",
        tracing_service_name="test", tracing_service_version="test", tracing_hmac_key="test",
    ), exporter=exporter)
    try:
        with suppress_tracing():
            with tracing.span("checkpoint.delete", {}):
                pass
        with tracing.span("retention.sweep", {"count.deleted_runs": 3, "private": "hidden"}) as span:
            span.update(output={"private": "hidden"}, attributes={"latency.ms": 123, "private": "hidden"})
        spans = exporter.get_finished_spans()
        assert len(spans) == 1
        assert spans[0].name == "retention.sweep"
        assert spans[0].attributes["count.deleted_runs"] == 3
        assert spans[0].attributes["latency.ms"] == 123
        assert "private" not in str(spans[0].attributes)
    finally:
        tracing.shutdown()
