"""Public registration creates only an active ordinary account. No email claim is forged."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.agent.graph import NoopAgentRuntimeFactory
from app.auth.models import User, VerificationChallenge, AuthSession
from app.auth.security import password_matches
from app.core.database import get_session
from app.main import create_app


@pytest.fixture
def client(db_session):
    app = create_app(runtime_factory=NoopAgentRuntimeFactory())
    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app) as client:
        yield client


def test_registration_login_duplicate_and_no_mail(client, db_session):
    email = f"direct-{uuid.uuid4()}@example.test"
    password = "valid test password"
    payload = {"email": email.upper(), "password": password}
    response = client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201
    assert response.json() == {"status": "REGISTERED", "next_action": "login"}
    assert "set-cookie" not in response.headers
    user = db_session.scalar(select(User).where(User.email == email))
    assert user.is_active and user.email_verified_at is None and user.role == "user"
    assert user.password_hash != password and password_matches(password=password, password_hash=user.password_hash)
    for model in (VerificationChallenge, AuthSession):
        assert db_session.scalar(select(func.count()).select_from(model).where(model.user_id == user.id)) == 0
    duplicate = client.post("/api/v1/auth/register", json={"email": email, "password": "changed password"})
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "ACCOUNT_EXISTS"
    assert client.post("/api/v1/auth/login", json=payload).status_code == 200
    assert client.post("/api/v1/auth/login", json={"email": email, "password": "changed password"}).status_code == 401


@pytest.mark.parametrize("path,method", [("context", "GET"), ("verify", "POST"), ("resend", "POST")])
def test_no_registration_challenge_api(client, path, method):
    url = "/api/v1/auth/register/" + path
    assert client.request(method, url).status_code == 404
    assert url not in client.app.openapi()["paths"]


@pytest.mark.parametrize("change", [
    {"email": "invalid"}, {"password": "x" * 11}, {"password": "x" * 129},
    {"role": "admin"}, {"email_verified_at": "2026-12-01"}, {"code": "123456"},
])
def test_registration_rejects_invalid_credentials_and_extra_fields(client, change):
    payload = {"email": "a@example.test", "password": "correct password", **change}
    assert client.post("/api/v1/auth/register", json=payload).status_code == 422
