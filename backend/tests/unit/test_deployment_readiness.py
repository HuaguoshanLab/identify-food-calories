"""Deployment must reject the wrong target and an incomplete runtime schema."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings
from app.main import create_app


def test_ready_rejects_reachable_database_with_missing_schema():
    class ReachableDatabase:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def execute(self, statement):
            if str(statement) != "SELECT 1":
                raise RuntimeError("missing schema")

    app = create_app(Settings(_env_file=None))
    app.state.agent_runtime = SimpleNamespace(session_factory=ReachableDatabase)
    response = TestClient(app).get("/api/v1/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_provision_refuses_unexpected_database_before_any_ddl():
    from app.core.provision import deployment_database_url

    with pytest.raises(ValueError, match="target"):
        deployment_database_url(Settings(_env_file=None), expected_database="food_agent")


def test_provision_uses_guarded_test_database():
    from app.core.provision import deployment_database_url

    settings = Settings(
        app_env="test",
        test_database_url="postgresql+psycopg://postgres:postgres@localhost:55432/food_agent_test",
        _env_file=None,
    )
    assert deployment_database_url(settings, expected_database="food_agent_test") == settings.test_database_url
