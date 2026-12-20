"""HTTP tests for continuity checkpoints and restores (issue #1374, phase 6)."""

import hashlib
import json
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
from src.collab.continuity.policy_decision import CONSENT_CLASSES  # noqa: E402
from src.collab.continuity.policy_store import PolicyStore  # noqa: E402
from src.collab.continuity.restore import RestoreJournal, RestoreStatus  # noqa: E402
from src.collab.continuity.restore_api import checkpoint_dir, configure_restore_state  # noqa: E402
from src.middleware.fastapi_security import generate_csrf_token, limiter  # noqa: E402
from src.security.oauth2 import OAuth2Handler, User  # noqa: E402

BASE = "/v1/continuity"
NS = "aurora-project"


class _Server:
    """A test app with fresh registries, checkpoint directory and persisted journal."""

    def __init__(self, tmpdir):
        """Install registries and restore state, and build a client."""
        self.tmp = Path(tmpdir)
        self.identity = ContinuityIdentityRegistry()
        self.assets = ContinuityAssetRegistry(InsightLedger(storage_path=tmpdir, auto_checkpoint=0))
        set_registries(self.identity, self.assets)
        self.journal_path = self.tmp / "journal.json"
        configure_restore_state(self.tmp / "checkpoints", RestoreJournal(path=self.journal_path))
        set_policy_store(PolicyStore())
        app = FastAPI()
        app.state.limiter = limiter
        app.include_router(router)
        self.client = TestClient(app)

    def post(self, path, body, user="alice", role="relay_operator", csrf=True):
        """POST with JWT and CSRF headers."""
        token = OAuth2Handler.create_access_token({"sub": user, "role": role})
        headers = {"Authorization": f"Bearer {token}"}
        if csrf:
            headers["X-CSRF-Token"] = generate_csrf_token(f"{user}-session")
        return self.client.post(f"{BASE}{path}", json=body, headers=headers)

    def seeded_checkpoint(self):
        """Create an object with an alias, checkpoint it, and return (object_id, checkpoint_id)."""
        obj = self.post("/objects", {"namespace": NS, "object_kind": "thread", "title": "Thread"}).json()
        alias = {"namespace": NS, "object_id": obj["object_id"], "display_alias": "orion", "title": "Orion"}
        assert self.post("/aliases", alias).status_code == 201
        resp = self.post("/checkpoints", {"namespace": NS, "object_id": obj["object_id"]})
        assert resp.status_code == 201, resp.text
        return obj["object_id"], resp.json()["checkpoint_id"]

    def allowed_decision(self, checkpoint_id, user="alice"):
        """Record grant, consent and confirmation for a restore (a copy) and return an allowing decision ID."""
        later = (utc_now() + timedelta(days=1)).isoformat()
        scope = {"namespace": NS, "checkpoint_id": checkpoint_id}
        ask = {**scope, "operation": "copy", "purpose": "restore after data loss"}
        revision = self.post("/policy/decisions", ask, user=user).json()["revision"]
        grant = {**scope, "actor": user, "operations": ["copy"], "valid_until": later}
        consent = {**scope, "purpose": ask["purpose"], "permitted_operations": ["copy"], "expires_at": later}
        consent.update({"covered_classes": sorted(c.value for c in CONSENT_CLASSES), "authority_basis": "owner"})
        confirm = {**scope, "actor": user, "operation": "copy", "revision": revision, "expires_at": later}
        ids = {
            "grant_id": self.post("/policy/grants", grant, user="root", role="admin").json()["grant_id"],
            "consent_id": self.post("/policy/consents", consent, user=user).json()["consent_id"],
            "confirmation_id": self.post("/policy/confirmations", confirm, user="root", role="admin").json()[
                "confirmation_id"
            ],
        }
        decision = self.post("/policy/decisions", {**ask, **ids}, user=user).json()
        assert decision["allowed"], decision
        return decision["decision_id"]

    def apply_body(self, stage, checkpoint_id):
        """Return an apply request naming the staged plan and an allowing decision."""
        body = {"namespace": NS, "stage_id": stage["stage_id"], "plan_sha256": stage["plan_sha256"]}
        return {**body, "decision_id": self.allowed_decision(checkpoint_id)}

    def wipe(self):
        """Swap in empty registries, as after data loss."""
        self.identity = ContinuityIdentityRegistry()
        self.assets = ContinuityAssetRegistry(InsightLedger(storage_path=str(self.tmp / "fresh"), auto_checkpoint=0))
        set_registries(self.identity, self.assets)


@pytest.fixture
def server(monkeypatch):
    """Return a fresh test server."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("AURORA_LEDGER_PATH", tmpdir)
        yield _Server(tmpdir)


@pytest.mark.unit
@pytest.mark.api
def test_checkpoint_receipt_uses_public_namespace(server):
    """Return a receipt that shows the caller's namespace, not the storage prefix."""
    object_id, checkpoint_id = server.seeded_checkpoint()
    assert len(checkpoint_id) == 36
    resp = server.post("/checkpoints", {"namespace": NS, "object_id": object_id})
    assert resp.json()["receipt"]["namespace"] == NS


@pytest.mark.unit
@pytest.mark.api
def test_stage_apply_rollback_round_trip(server):
    """Restore a wiped object through stage and apply, then roll it back."""
    object_id, checkpoint_id = server.seeded_checkpoint()
    server.wipe()
    stage = server.post("/restores/stage", {"namespace": NS, "checkpoint_id": checkpoint_id}).json()
    assert len(stage["report"]["additions"]) == 2
    body = server.apply_body(stage, checkpoint_id)
    applied = server.post("/restores/apply", body)
    assert applied.status_code == 201, applied.text
    ns = tenant_namespace(User(username="alice", role="relay_operator"), NS)
    assert server.identity.get_object(ns, object_id).title == "Thread"
    restore_id = applied.json()["restore_id"]
    back = server.post(f"/restores/{restore_id}/rollback", {"namespace": NS})
    assert back.status_code == 200, back.text
    assert RestoreJournal(path=server.journal_path).status(restore_id) is RestoreStatus.ROLLED_BACK


@pytest.mark.unit
@pytest.mark.api
def test_apply_needs_the_shown_plan_digest(server):
    """Refuse an apply that does not repeat the staged plan digest."""
    _, checkpoint_id = server.seeded_checkpoint()
    server.wipe()
    stage = server.post("/restores/stage", {"namespace": NS, "checkpoint_id": checkpoint_id}).json()
    body = {**server.apply_body(stage, checkpoint_id), "plan_sha256": "0" * 64}
    assert server.post("/restores/apply", body).status_code == 409


@pytest.mark.unit
@pytest.mark.api
def test_accept_blocks_rollback(server):
    """Refuse rollback after the baseline is accepted."""
    _, checkpoint_id = server.seeded_checkpoint()
    server.wipe()
    stage = server.post("/restores/stage", {"namespace": NS, "checkpoint_id": checkpoint_id}).json()
    restore_id = server.post("/restores/apply", server.apply_body(stage, checkpoint_id)).json()["restore_id"]
    assert server.post(f"/restores/{restore_id}/accept", {"namespace": NS}).status_code == 200
    assert server.post(f"/restores/{restore_id}/rollback", {"namespace": NS}).status_code == 409


@pytest.mark.unit
@pytest.mark.api
def test_other_tenants_cannot_see_checkpoints_stages_or_restores(server):
    """Answer 404 to another user for every restore resource."""
    _, checkpoint_id = server.seeded_checkpoint()
    server.wipe()
    assert (
        server.post("/restores/stage", {"namespace": NS, "checkpoint_id": checkpoint_id}, user="bob").status_code == 404
    )
    stage = server.post("/restores/stage", {"namespace": NS, "checkpoint_id": checkpoint_id}).json()
    body = server.apply_body(stage, checkpoint_id)
    assert server.post("/restores/apply", body, user="bob").status_code == 404
    restore_id = server.post("/restores/apply", body).json()["restore_id"]
    assert server.post(f"/restores/{restore_id}/rollback", {"namespace": NS}, user="bob").status_code == 404


@pytest.mark.unit
@pytest.mark.api
def test_guards_and_input_validation(server):
    """Require CSRF and a writer role, and reject a non-UUIDv7 checkpoint ID."""
    body = {"namespace": NS, "checkpoint_id": "x" * 36}
    assert server.post("/restores/stage", body, csrf=False).status_code == 403
    assert server.post("/restores/stage", body, role="observer").status_code == 403
    assert server.post("/restores/stage", body).status_code == 422


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.security
def test_apply_needs_a_current_allowing_decision(server):
    """Refuse apply without a decision, with a denying one, or after the grant behind it is revoked."""
    _, checkpoint_id = server.seeded_checkpoint()
    server.wipe()
    stage = server.post("/restores/stage", {"namespace": NS, "checkpoint_id": checkpoint_id}).json()
    base = {"namespace": NS, "stage_id": stage["stage_id"], "plan_sha256": stage["plan_sha256"]}
    assert server.post("/restores/apply", base).status_code == 422
    ask = {"namespace": NS, "checkpoint_id": checkpoint_id, "operation": "copy", "purpose": "restore"}
    denied = server.post("/policy/decisions", ask).json()["decision_id"]
    assert server.post("/restores/apply", {**base, "decision_id": denied}).status_code == 403
    allowed = server.allowed_decision(checkpoint_id)
    token = OAuth2Handler.create_access_token({"sub": "alice", "role": "relay_operator"})
    stored = server.client.get(
        f"{BASE}/policy/decisions/{allowed}", params={"namespace": NS}, headers={"Authorization": f"Bearer {token}"}
    ).json()
    revoke = {"namespace": NS, "actor": "alice", "evidence": "access withdrawn"}
    path = f"/policy/grant/{stored['records']['grant']}/revoke"
    assert server.post(path, revoke, user="root", role="admin").status_code == 200
    refused = server.post("/restores/apply", {**base, "decision_id": allowed})
    assert refused.status_code == 403
    assert "POL-D012" in refused.json()["detail"]["problems"]


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.security
def test_apply_refuses_a_checkpoint_changed_after_staging(server):
    """A decision for a newer, valid revision cannot authorize applying the plan staged from the older one."""
    _, checkpoint_id = server.seeded_checkpoint()
    server.wipe()
    stage = server.post("/restores/stage", {"namespace": NS, "checkpoint_id": checkpoint_id}).json()
    directory = checkpoint_dir(tenant_namespace(User(username="alice"), NS), checkpoint_id)
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = next(a for a in manifest["artifacts"] if a["path"].endswith("object.json"))
    target = directory / entry["path"]
    obj = json.loads(target.read_text(encoding="utf-8"))
    obj["title"] = "Changed"
    target.write_text(json.dumps(obj), encoding="utf-8")
    entry["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    refused = server.post("/restores/apply", server.apply_body(stage, checkpoint_id))
    assert refused.status_code == 409, refused.text
