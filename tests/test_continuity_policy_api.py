"""HTTP tests for continuity consent, grants, confirmations and decisions (issue #1380, phase 2)."""

import os
import secrets
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

# Generated per run so no key material is committed.
for _name in ("CSRF_SECRET_KEY", "JWT_SECRET_KEY", "WS_AUTH_SECRET"):
    os.environ.setdefault(_name, secrets.token_urlsafe(32))

from modules.insight_ledger.ledger_core import InsightLedger  # noqa: E402
from src.collab.continuity.api import router, set_registries, tenant_namespace  # noqa: E402
from src.collab.continuity.assets import ContinuityAssetRegistry  # noqa: E402
from src.collab.continuity.identity import ContinuityIdentityRegistry  # noqa: E402
from src.collab.continuity.ids import utc_now  # noqa: E402
from src.collab.continuity.policy_api import set_policy_store  # noqa: E402
from src.collab.continuity.policy_store import PolicyStore  # noqa: E402
from src.collab.continuity.restore import RestoreJournal  # noqa: E402
from src.collab.continuity.restore_api import checkpoint_dir, configure_restore_state  # noqa: E402
from src.middleware.fastapi_security import generate_csrf_token, limiter  # noqa: E402
from src.security.oauth2 import OAuth2Handler, User  # noqa: E402

BASE = "/v1/continuity"
NS = "aurora-project"
PURPOSE = "archive thread to cold storage"


def _later(days=1):
    """Return an ISO timestamp in the future."""
    return (utc_now() + timedelta(days=days)).isoformat()


class _Server:
    """A test app with fresh registries, checkpoint directory and policy store."""

    def __init__(self, tmpdir):
        """Install state and build a client."""
        self.tmp = Path(tmpdir)
        set_registries(
            ContinuityIdentityRegistry(),
            ContinuityAssetRegistry(InsightLedger(storage_path=tmpdir, auto_checkpoint=0)),
        )
        configure_restore_state(self.tmp / "checkpoints", RestoreJournal(path=self.tmp / "journal.json"))
        set_policy_store(PolicyStore())
        app = FastAPI()
        app.state.limiter = limiter
        app.include_router(router)
        self.client = TestClient(app)

    def post(self, path, body, user="alice", role="relay_operator"):
        """POST with JWT and CSRF headers."""
        token = OAuth2Handler.create_access_token({"sub": user, "role": role})
        headers = {"Authorization": f"Bearer {token}", "X-CSRF-Token": generate_csrf_token(f"{user}-session")}
        return self.client.post(f"{BASE}{path}", json=body, headers=headers)

    def checkpoint(self, user="alice"):
        """Create an object, checkpoint it, and return the checkpoint ID."""
        obj = self.post("/objects", {"namespace": NS, "object_kind": "thread", "title": "T"}, user=user).json()
        resp = self.post("/checkpoints", {"namespace": NS, "object_id": obj["object_id"]}, user=user)
        assert resp.status_code == 201, resp.text
        return resp.json()["checkpoint_id"]

    def decide(self, cp, operation="copy", classes=(), user="alice", **ids):
        """Ask for a decision and return the JSON body."""
        body = {"namespace": NS, "checkpoint_id": cp, "operation": operation, "purpose": PURPOSE}
        body.update({"content_classes": list(classes), **ids})
        resp = self.post("/policy/decisions", body, user=user)
        assert resp.status_code == 201, resp.text
        return resp.json()

    def grant(self, cp, operations=("copy",), actor="alice"):
        """Issue a grant as admin and return its ID."""
        body = {"namespace": NS, "actor": actor, "checkpoint_id": cp, "operations": list(operations)}
        resp = self.post("/policy/grants", {**body, "valid_until": _later()}, user="root", role="admin")
        assert resp.status_code == 201, resp.text
        return resp.json()["grant_id"]


def _codes(decision):
    """Return the problem codes of a decision."""
    return {p["code"] for p in decision["problems"]}


@pytest.fixture
def server(monkeypatch):
    """Return a fresh test server."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("AURORA_LEDGER_PATH", tmpdir)
        yield _Server(tmpdir)


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.security
def test_copy_needs_a_grant_and_passes_with_one(server):
    """No grant denies; an admin grant for the caller allows a non-sensitive copy and both get receipts."""
    cp = server.checkpoint()
    denied = server.decide(cp)
    assert not denied["allowed"] and "POL-D010" in _codes(denied)
    assert denied["integrity_status"] == "verified"
    allowed = server.decide(cp, grant_id=server.grant(cp))
    assert allowed["allowed"], allowed
    token = OAuth2Handler.create_access_token({"sub": "alice", "role": "relay_operator"})
    stored = server.client.get(
        f"{BASE}/policy/decisions/{allowed['decision_id']}",
        params={"namespace": NS},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert stored.status_code == 200 and stored.json()["allowed"] is True


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.security
def test_only_admins_issue_grants_and_confirmations(server):
    """A non-admin cannot grant itself authority or confirm, and an admin cannot confirm its own action."""
    cp = server.checkpoint()
    grant = {"namespace": NS, "actor": "alice", "checkpoint_id": cp, "operations": ["copy"], "valid_until": _later()}
    assert server.post("/policy/grants", grant).status_code == 403
    confirm = {
        "namespace": NS,
        "actor": "root",
        "checkpoint_id": cp,
        "operation": "relay",
        "revision": "0" * 64,
        "expires_at": _later(),
    }
    assert server.post("/policy/confirmations", confirm).status_code == 403
    assert server.post("/policy/confirmations", confirm, user="root", role="admin").status_code == 403


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.security
def test_sensitive_copy_needs_consent_and_confirmation(server):
    """Personal data needs the caller's consent and another authority's confirmation for this revision."""
    cp = server.checkpoint()
    grant_id = server.grant(cp)
    first = server.decide(cp, classes=["personal_data"], grant_id=grant_id)
    assert {"POL-D020", "POL-D030"} <= _codes(first)
    consent = {
        "namespace": NS,
        "checkpoint_id": cp,
        "purpose": PURPOSE,
        "permitted_operations": ["copy"],
        "covered_classes": ["personal_data"],
        "authority_basis": "data subject",
        "expires_at": _later(),
    }
    consent_id = server.post("/policy/consents", consent).json()["consent_id"]
    confirm = {"namespace": NS, "actor": "alice", "checkpoint_id": cp, "operation": "copy"}
    confirm.update({"revision": first["revision"], "expires_at": _later()})
    confirmation_id = server.post("/policy/confirmations", confirm, user="root", role="admin").json()["confirmation_id"]
    ids = {"grant_id": grant_id, "consent_id": consent_id, "confirmation_id": confirmation_id}
    assert server.decide(cp, classes=["personal_data"], **ids)["allowed"]
    revoked = server.post(f"/policy/consent/{consent_id}/revoke", {"namespace": NS, "evidence": "withdrawn"})
    assert revoked.status_code == 200, revoked.text
    after = server.decide(cp, classes=["personal_data"], **ids)
    assert not after["allowed"] and "POL-D022" in _codes(after)


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.security
def test_revocation_rules_and_append_only(server):
    """Grants are revoked by admins only, once; a revoked grant denies."""
    cp = server.checkpoint()
    grant_id = server.grant(cp)
    body = {"namespace": NS, "actor": "alice", "evidence": "role change"}
    assert server.post(f"/policy/grant/{grant_id}/revoke", body).status_code == 403
    assert server.post(f"/policy/grant/{grant_id}/revoke", body, user="root", role="admin").status_code == 200
    assert server.post(f"/policy/grant/{grant_id}/revoke", body, user="root", role="admin").status_code == 409
    assert "POL-D012" in _codes(server.decide(cp, grant_id=grant_id))


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.security
def test_tampered_checkpoint_fails_integrity_and_tenants_are_isolated(server):
    """A changed artifact file fails integrity; another user's grant and checkpoint are invisible."""
    cp = server.checkpoint()
    directory = checkpoint_dir(tenant_namespace(User(username="alice"), NS), cp)
    victim = next(p for p in directory.rglob("*") if p.is_file() and p.name != "manifest.json")
    victim.write_bytes(victim.read_bytes() + b" ")
    tampered = server.decide(cp, grant_id=server.grant(cp))
    assert tampered["integrity_status"] == "failed" and "POL-D001" in _codes(tampered)
    other = server.decide(server.checkpoint(user="bob"), user="bob", grant_id=server.grant(cp))
    assert "POL-D010" in _codes(other)
    body = {"namespace": NS, "checkpoint_id": cp, "operation": "copy", "purpose": PURPOSE}
    assert server.post("/policy/decisions", body, user="bob").status_code == 404


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.security
def test_execution_stays_disabled(server):
    """Even a granted, confirmed execution is denied."""
    cp = server.checkpoint()
    decision = server.decide(cp, operation="execution", grant_id=server.grant(cp, operations=("execution",)))
    assert not decision["allowed"] and "POL-E001" in _codes(decision)
