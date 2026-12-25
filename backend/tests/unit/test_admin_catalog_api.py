"""Every retired route must be absent even with a valid payload or an old bookmark."""

import pytest
from fastapi.testclient import TestClient
from app.agent.graph import NoopAgentRuntimeFactory
from app.main import create_app


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app(runtime_factory=NoopAgentRuntimeFactory())) as c:
        yield c


@pytest.mark.parametrize("method, path", [
    ('GET', '/catalog-drafts'),
    ('GET', '/recipe-candidates'),
    ('GET', '/recipe-candidates/template'),
    ('GET', '/recipe-candidates/export'),
    ('POST', '/recipe-candidates/import-preview'),
    ('POST', '/recipe-candidates/import'),
    ('POST', '/recipe-candidates/classification-preview'),
    ('POST', '/recipe-candidates/classification-backfill'),
    ('POST', '/recipe-candidates/classification-review'),
    ('POST', '/recipe-candidates/00000000-0000-0000-0000-000000000001'),
    ('GET', '/catalog-drafts/export'),
    ('GET', '/catalog-drafts/template'),
    ('POST', '/catalog-drafts/import-preview'),
    ('POST', '/catalog-drafts/import'),
    ('POST', '/catalog-drafts'),
    ('POST', '/catalog-drafts/preview'),
    ('GET', '/catalog-drafts/00000000-0000-0000-0000-000000000001'),
    ('GET', '/catalog-drafts/00000000-0000-0000-0000-000000000001/lifecycle-preview'),
    ('PATCH', '/catalog-drafts/00000000-0000-0000-0000-000000000001'),
    ('POST', '/catalog-drafts/00000000-0000-0000-0000-000000000001/review'),
    ('POST', '/catalog-drafts/00000000-0000-0000-0000-000000000001/publish'),
    ('POST', '/catalog-publications/00000000-0000-0000-0000-000000000001/disqualifications'),
    ('GET', '/catalog-publications/00000000-0000-0000-0000-000000000001/embedding-status'),
    ('POST', '/catalog-publications/00000000-0000-0000-0000-000000000001/embedding-retries'),
    ('POST', '/catalog-search-index-backfills'),
    ('POST', '/vector-space-builds'),
    ('GET', '/vector-space-builds'),
    ('GET', '/vector-space-builds/00000000-0000-0000-0000-000000000001'),
    ('POST', '/vector-space-builds/00000000-0000-0000-0000-000000000001/retries'),
    ('POST', '/vector-space-builds/00000000-0000-0000-0000-000000000001/activations'),
    ('POST', '/catalog-relation-evidence'),
    ('POST', '/catalog-relation-evidence/00000000-0000-0000-0000-000000000001/revocations'),
])
def test_retired_http_contract(client, method, path):
    assert client.request(method, "/api/v1/admin" + path, json={}).status_code == 404


def test_public_contract_preserves_system_functions(client):
    routes = client.app.openapi()["paths"]
    for path in ("users", "roles", "runs", "audit", "runtime-config", "model-services"):
        assert "/api/v1/admin/" + path in routes
    assert not any(any(term in path for term in ("catalog", "vector-space", "recipe-candidates"))
                   for path in routes)
