"""HTTP and capsule integration tests for continuity identity and assets (issue #1368, phase 3)."""

import os
import tempfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

os.environ.setdefault("CSRF_SECRET_KEY", "test-csrf-secret-continuity-api")
os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key-continuity-api-12345678")
os.environ.setdefault("WS_AUTH_SECRET", "test-ws-secret-continuity-api")

from modules.insight_ledger.ledger_core import InsightLedger  # noqa: E402
from src.collab.capsule_schema import MultiRepoCapsule  # noqa: E402
from src.collab.continuity.api import router, set_registries, tenant_namespace  # noqa: E402
from src.collab.continuity.assets import AssetSpec, AssetType, ContinuityAssetRegistry  # noqa: E402
from src.collab.continuity.capsule_link import (  # noqa: E402
    adopt_capsule,
    attach_continuity,
    check_capsule_refs,
    continuity_block,
)
from src.collab.continuity.identity import ContinuityIdentityRegistry, ObjectKind  # noqa: E402
from src.middleware.fastapi_security import generate_csrf_token, limiter  # noqa: E402
from src.security.oauth2 import OAuth2Handler, User  # noqa: E402

NOW = "2026-12-13T12:00:00+00:00"


@pytest.fixture
def registries(monkeypatch):
    """Install fresh in-memory identity and ledger-backed asset registries."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("AURORA_LEDGER_PATH", tmpdir)
        identity = ContinuityIdentityRegistry()
        assets = ContinuityAssetRegistry(InsightLedger(storage_path=tmpdir, auto_checkpoint=0))
        set_registries(identity, assets)
        yield identity, assets
        identity.close()


@pytest.fixture
def client(registries):
    """Return a client for an app that mounts only the continuity router."""
    app = FastAPI()
    app.state.limiter = limiter
    app.include_router(router)
    return TestClient(app)


def _headers(username, role="relay_operator", csrf=True):
    """Return JWT (and optionally CSRF) headers for a user."""
    token = OAuth2Handler.create_access_token({"sub": username, "role": role})
    headers = {"Authorization": f"Bearer {token}"}
    if csrf:
        headers["X-CSRF-Token"] = generate_csrf_token(f"{username}-session")
    return headers


def _object(client, user="alice", namespace="aurora-project"):
    """Create an object and return its JSON."""
    body = {"namespace": namespace, "object_kind": "workstream", "title": "Preservation Review"}
    resp = client.post("/v1/continuity/objects", json=body, headers=_headers(user))
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.unit
@pytest.mark.api
def test_requires_jwt_and_csrf(client):
    """Refuse anonymous calls, writes without CSRF, and observer writes."""
    body = {"namespace": "aurora-project", "object_kind": "thread", "title": "t"}
    assert client.post("/v1/continuity/objects", json=body).status_code == 401
    no_csrf = client.post("/v1/continuity/objects", json=body, headers=_headers("alice", csrf=False))
    assert no_csrf.status_code == 403
    observer = client.post("/v1/continuity/objects", json=body, headers=_headers("olive", role="observer"))
    assert observer.status_code == 403


@pytest.mark.unit
@pytest.mark.api
def test_alias_lifecycle_over_http(client):
    """Register, rename, and resolve old and new aliases; duplicates get 409."""
    obj = _object(client)
    assert obj["namespace"] == "aurora-project"
    body = {"namespace": "aurora-project", "object_id": obj["object_id"], "display_alias": "LUMEN-PRESERVATION"}
    assert client.post("/v1/continuity/aliases", json=body, headers=_headers("alice")).status_code == 201
    other = _object(client)
    dup = {**body, "object_id": other["object_id"]}
    assert client.post("/v1/continuity/aliases", json=dup, headers=_headers("alice")).status_code == 409
    rename = {"namespace": "aurora-project", "new_display_alias": "lumen-review"}
    resp = client.patch("/v1/continuity/aliases/lumen-preservation", json=rename, headers=_headers("alice"))
    assert resp.status_code == 200, resp.text
    old = client.get("/v1/continuity/aliases/resolve/aurora-project/lumen-preservation", headers=_headers("alice"))
    assert old.json() == {
        "object_id": obj["object_id"],
        "alias": "lumen-preservation",
        "current_alias": "lumen-review",
        "via_previous_alias": True,
    }


@pytest.mark.unit
@pytest.mark.api
def test_tenants_cannot_see_each_other(client):
    """Give the same namespace name a separate space per user."""
    obj = _object(client, user="alice")
    body = {"namespace": "aurora-project", "object_id": obj["object_id"], "display_alias": "secret-plan"}
    client.post("/v1/continuity/aliases", json=body, headers=_headers("alice"))
    peek = client.get("/v1/continuity/aliases/resolve/aurora-project/secret-plan", headers=_headers("mallory"))
    assert peek.status_code == 404
    asset = client.post(
        "/v1/continuity/assets",
        json={"namespace": "aurora-project", "asset_type": "risk", "title": "r"},
        headers=_headers("alice"),
    ).json()
    leak = client.get(f"/v1/continuity/assets/{asset['asset_id']}?namespace=aurora-project", headers=_headers("bob"))
    assert leak.status_code == 404


@pytest.mark.unit
@pytest.mark.api
def test_asset_events_enforce_gates_and_revisions(client):
    """Return 422 for a missing evidence gate and 409 for a stale revision."""
    asset = client.post(
        "/v1/continuity/assets",
        json={"namespace": "aurora-project", "asset_type": "code", "title": "Sandbox fix"},
        headers=_headers("alice"),
    ).json()
    url = f"/v1/continuity/assets/{asset['asset_id']}/events"
    no_evidence = {"namespace": "aurora-project", "event": "asset.implemented", "expected_revision": 1}
    assert client.post(url, json=no_evidence, headers=_headers("alice")).status_code == 422
    evidence = {
        "kind": "implementation",
        "summary": "merged",
        "repository": "AUo959/aurora-cloudbank-symbolic",
        "revision": "acd1857b",
        "tests": ["tests/test_sandbox.py"],
        "environment": "ci",
        "timestamp": NOW,
    }
    ok = client.post(url, json={**no_evidence, "evidence": [evidence]}, headers=_headers("alice"))
    assert ok.status_code == 201, ok.text
    assert ok.json()["disposition"] == "implemented"
    stale = client.post(url, json={**no_evidence, "event": "asset.archived"}, headers=_headers("alice"))
    assert stale.status_code == 409
    listed = client.get("/v1/continuity/assets?namespace=aurora-project", headers=_headers("alice")).json()
    assert listed["count"] == 1


@pytest.mark.unit
@pytest.mark.api
def test_unknown_classification_is_rejected(client):
    """Refuse a canon_status outside the governance vocabulary."""
    body = {
        "namespace": "aurora-project",
        "asset_type": "design",
        "title": "d",
        "classification": {"canon_status": "canon"},
    }
    assert client.post("/v1/continuity/assets", json=body, headers=_headers("alice")).status_code == 422


@pytest.mark.unit
def test_capsule_carries_references_not_history(registries):
    """Attach object, alias and open-asset references to a v2.1 capsule and round-trip them."""
    identity, assets = registries
    ns = tenant_namespace(User(username="alice"), "aurora-project")
    capsule = MultiRepoCapsule(capsule_id="capsule_legacy_001", title="Legacy")
    object_id = adopt_capsule(identity, ns, capsule)
    identity.register_alias(ns, object_id, "legacy-capsule", "Legacy")
    asset = assets.create_asset(ns, AssetSpec(AssetType.QUESTION, "Open question", object_id=object_id), "alice")
    attach_continuity(capsule, continuity_block(identity, assets, ns, object_id))
    restored = MultiRepoCapsule.from_dict(capsule.to_dict())
    assert restored.capsule_version == "2.1"
    assert restored.capsule_id == "capsule_legacy_001"
    assert restored.continuity["object_id"] == object_id
    assert restored.continuity["unresolved_asset_refs"] == [asset.asset_id]
    assert restored.continuity["unresolved_asset_counts"]["unresolved"] == 1
    assert "evidence" not in str(restored.continuity)
    assert adopt_capsule(identity, ns, restored) == object_id
    assert check_capsule_refs(assets, ns, restored) == []
    other_ns = tenant_namespace(User(username="bob"), "aurora-project")
    assert [w.code for w in check_capsule_refs(assets, other_ns, restored)] == ["capsule_ref_missing"]


@pytest.mark.unit
def test_capsule_without_continuity_is_unchanged(registries):
    """Keep pre-2.1 capsules byte-compatible: no continuity key unless attached."""
    del registries
    capsule = MultiRepoCapsule(capsule_id="c1")
    assert "continuity" not in capsule.to_dict()
    assert capsule.capsule_version == "2.0"
    assert identity_kind_values() >= {"capsule", "thread"}


def identity_kind_values():
    """Return the object kind values."""
    return {k.value for k in ObjectKind}
