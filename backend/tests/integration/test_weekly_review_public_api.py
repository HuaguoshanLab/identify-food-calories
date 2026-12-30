"""Verify the public cache across requests, including a fresh database session."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dashboard.models import WeeklyReviewResult
from app.main import create_app
from app.providers.reasoning.dto import WeeklyReviewOutputDTO
from app.providers.reasoning.fake import FakeReasoningModelProvider
from tests.integration.test_direct_memory_public_api import (
    FRONTEND_ORIGIN,
    _prepare_database,
    _register_and_login,
    _settings,
)


def test_success_is_committed_and_reused_by_get_and_refresh(test_engine, monkeypatch) -> None:
    _prepare_database()
    with TestClient(create_app(_settings()), base_url=FRONTEND_ORIGIN) as admin:
        admin_token = _register_and_login(admin, label="weekly-admin", bootstrap_admin=True)

    def configure(client, *, version: int, enabled: bool) -> str:
        configured = client.post(
            "/api/v1/admin/runtime-config",
            headers={
                "Authorization": f"Bearer {admin_token}", "Origin": FRONTEND_ORIGIN,
                "Idempotency-Key": f"weekly-review-policy-{version}", "If-Match": str(version - 1),
            },
            json={
                "provider": "deepseek", "model_alias": "deepseek-flash", "enabled": enabled,
                "single_call_cap_usd": "0.03", "period_cap_usd": "3", "input_usd_per_m": "0.2",
                "output_usd_per_m": "0.8", "reason": "weekly review policy test", "confirm": True,
            },
        )
        assert configured.status_code == 201, configured.text
        assert configured.json()["version"] == version
        return configured.json()["id"]

    suggestion = "可以试着在相近的时间规律记录每一餐。"
    entered = Event()
    release = Event()

    class PausedProvider(FakeReasoningModelProvider):
        async def generate_weekly_review(self, request):
            if not entered.is_set():
                entered.set()
                assert release.wait(timeout=6), "a concurrent refresh waited for the model"
            return await super().generate_weekly_review(request)

    provider = PausedProvider()
    for _ in range(3):
        provider.queue_weekly_review_result(WeeklyReviewOutputDTO.model_validate({
            "suggestions": [{"category": "meal_regularity", "text": suggestion}],
            "disclaimer": "仅基于已记录数据，供一般饮食参考，不构成医疗建议。",
        }))
    monkeypatch.setattr("app.dashboard.api.create_reasoning_provider", lambda *args, **kwargs: provider)
    with TestClient(create_app(_settings()), base_url=FRONTEND_ORIGIN) as client:
        first_policy = configure(client, version=1, enabled=True)
        token = _register_and_login(client, label="weekly")
        headers = {"Origin": FRONTEND_ORIGIN, "Authorization": f"Bearer {token}"}
        owner = client.get("/api/v1/users/me", headers=headers)
        assert owner.status_code == 200, owner.text
        user_id = uuid.UUID(owner.json()["id"])
        records = "/api/v1/meal-records"
        confirmed = client.post(
            records + "/dashboard-time-zone-confirmations", headers=headers, json={"time_zone": "UTC"}
        )
        assert confirmed.status_code == 200, confirmed.text
        now = datetime.now(UTC)
        monday = (now - timedelta(days=now.weekday() + 7)).replace(hour=8, minute=0, second=0, microsecond=0)
        for index in range(8):
            analyzed = client.post("/api/v1/agent/threads", headers=headers, json={"input_text": "米饭 100 克"})
            assert analyzed.status_code == 201, analyzed.text
            saved = client.post(records, headers=headers, json={
                "thread_id": analyzed.json()["thread_id"],
                "analysis_revision": analyzed.json()["revision"],
                "time_zone": "UTC",
                "command_key": uuid.uuid4().hex,
                "consumed_at": (monday + timedelta(days=index // 2, hours=index % 2 * 4)).isoformat(),
                "meal_slot": "breakfast" if index % 2 == 0 else "lunch",
            })
            assert saved.status_code == 201, saved.text

        path = "/api/v1/dashboard/weekly-review"
        params = {"week_start": monday.date().isoformat()}
        lookup = select(WeeklyReviewResult).where(
            WeeklyReviewResult.user_id == user_id, WeeklyReviewResult.week_start == monday.date()
        )
        with ThreadPoolExecutor(max_workers=1) as worker:
            pending = worker.submit(client.get, path, headers=headers, params=params)
            try:
                assert entered.wait(timeout=5)
                with Session(test_engine) as observer:
                    running = observer.scalars(lookup).one()
                    assert running.status == "running" and running.advice is None
                concurrent = client.post(path + "/refresh", headers=headers, params=params)
                assert concurrent.status_code == 200, concurrent.text
                assert concurrent.json()["status"] == "retryable_error"
                assert concurrent.json()["suggestions"] == []
            finally:
                release.set()
            first = pending.result(timeout=5)
        assert first.status_code == 200, first.text
        assert first.json()["coverage_days"] == 4 and first.json()["meal_count"] == 8
        assert first.json()["status"] == "success" and first.json()["suggestions"] == [suggestion], first.text
        assert client.get(path, headers=headers, params=params).json() == first.json()
        assert client.post(path + "/refresh", headers=headers, params=params).json() == first.json()
        assert len(provider.calls) == 1

        with Session(test_engine) as session:
            row = session.scalars(lookup).one()
            assert row.status == "completed" and suggestion in row.advice

        configure(client, version=2, enabled=False)
        denied = client.post(path + "/refresh", headers=headers, params=params)
        assert denied.status_code == 200 and denied.json()["status"] == "safety_abstain"
        assert denied.json()["suggestions"] == [] and denied.json()["totals"] == first.json()["totals"]
        assert len(provider.calls) == 1

        current_policy = configure(client, version=3, enabled=True)
        assert client.get(path, headers=headers, params=params).json() == first.json()
        assert client.post(path + "/refresh", headers=headers, params=params).json() == first.json()
        assert len(provider.calls) == 2
        with Session(test_engine) as session:
            rows = session.scalars(lookup).all()
            assert len(rows) == 2
            assert {row.runtime_config_version.split(":")[-1] for row in rows} == {first_policy, current_policy}
            assert all(row.status == "completed" and suggestion in row.advice for row in rows)
