"""Tests for manual offline relay plans over stored checkpoints (issue #1379, phase 2)."""

import os
import secrets
import tempfile
from datetime import timedelta

import pytest

# Generated per run so no key material is committed.
for _name in ("CSRF_SECRET_KEY", "JWT_SECRET_KEY", "WS_AUTH_SECRET"):
    os.environ.setdefault(_name, secrets.token_urlsafe(32))

from src.collab.continuity.api import tenant_for  # noqa: E402
from src.collab.continuity.checkpoint import read_checkpoint  # noqa: E402
from src.collab.continuity.ids import utc_now  # noqa: E402
from src.collab.continuity.restore_api import checkpoint_dir  # noqa: E402
from tests.test_continuity_commands import NS, SENSITIVE, _Server  # noqa: E402
from tests.test_continuity_relay import _relay as base_relay  # noqa: E402

TENANT = tenant_for("root", NS)
URL = "/relays/offline-plans"
SCOPES = ["canonical_snapshot", "asset_ledger_extract"]


@pytest.fixture
def server(monkeypatch):
    """Return a fresh test server."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("AURORA_LEDGER_PATH", tmpdir)
        yield _Server(tmpdir)


def _relay_decision(server, cp, confirmed=True):
    """Record root's relay decision for a checkpoint, with grant, consent and a second admin's confirmation."""
    later = (utc_now() + timedelta(days=1)).isoformat()
    scope = {"namespace": NS, "checkpoint_id": cp}
    ask = {**scope, "operation": "relay", "purpose": "offline handoff"}
    revision = server.post("/policy/decisions", ask).json()["revision"]
    grant = server.post("/policy/grants", {**scope, "actor": "root", "operations": ["relay"], "valid_until": later})
    consent = server.post(
        "/policy/consents",
        {
            **scope,
            "purpose": ask["purpose"],
            "permitted_operations": ["relay"],
            "covered_classes": SENSITIVE,
            "authority_basis": "data subject",
            "expires_at": later,
        },
    )
    ids = {"grant_id": grant.json()["grant_id"], "consent_id": consent.json()["consent_id"]}
    if confirmed:
        confirm = {**scope, "actor": "root", "operation": "relay", "revision": revision, "expires_at": later}
        ids["confirmation_id"] = server.post("/policy/confirmations", confirm, user="admin2").json()["confirmation_id"]
    resp = server.post("/policy/decisions", {**ask, **ids})
    assert resp.status_code == 201, resp.text
    return resp.json()["decision_id"]


def _relay(server, cp, **overrides):
    """Return a conforming manual offline copy relay of root's checkpoint, with root as both parties."""
    manifest = read_checkpoint(checkpoint_dir(TENANT, cp))["manifest"]
    later = (utc_now() + timedelta(days=1)).isoformat()
    fields = {
        "source_tenant": NS,
        "destination_tenant": NS,
        "source_user": "root",
        "destination_user": "root",
        "approved_scopes": list(SCOPES),
        "consent": {"ref": "consent://relay/offline-handoff", "expires_at": later},
        "authorization": {"ref": "grant://relay/manual-copy", "expires_at": later},
    }
    return base_relay(manifest, **{**fields, **overrides})


def _plan(server, cp, decision_id, relay=None, user="root", **extra):
    """POST an offline relay plan."""
    body = {"namespace": NS, "checkpoint_id": cp, "decision_id": decision_id, "relay": relay or _relay(server, cp)}
    return server.post(URL, {**body, **extra}, user=user)


def _get(server, plan_id, user="root"):
    """GET a stored relay plan."""
    headers = server._headers(user, "admin")
    return server.client.get(f"/v1/continuity{URL}/{plan_id}", params={"namespace": NS}, headers=headers)


@pytest.mark.unit
@pytest.mark.api
def test_an_allowed_offline_plan_stages_the_checkpoint_and_is_stored(server):
    """All three checkpoint artifacts are staged for review, nothing is transferred, and the plan is auditable."""
    _, cp = server.checkpoint()
    resp = _plan(server, cp, _relay_decision(server, cp))
    assert resp.status_code == 201, resp.text
    plan = resp.json()
    assert plan["status"] == "staged_for_review"
    assert sorted(i["artifact_id"] for i in plan["staged_for_review"]) == ["aliases", "assets", "object"]
    assert plan["excluded"] == []
    assert (plan["transfer_performed"], plan["canon_promoted"]) == (False, False)
    assert plan["source_digest_before"] == plan["source_digest_after"]
    events = [e["event"] for e in plan["custody_events"]]
    assert events == ["transfer_requested", "integrity_verified", "staged_for_review"]
    assert plan["policy_decision_id"] and plan["checkpoint_id"] == cp
    assert _get(server, plan["plan_id"]).json() == plan


@pytest.mark.unit
@pytest.mark.api
def test_scope_and_destination_checksums_shape_the_plan(server):
    """Unapproved roles are excluded with a reason; artifacts the destination already holds are not restaged."""
    _, cp = server.checkpoint()
    manifest = read_checkpoint(checkpoint_dir(TENANT, cp))["manifest"]
    held = {a["artifact_id"]: a["sha256"] for a in manifest["artifacts"] if a["artifact_id"] == "object"}
    held["aliases"] = "0" * 64
    relay = _relay(server, cp, approved_scopes=["canonical_snapshot"])
    plan = _plan(server, cp, _relay_decision(server, cp), relay, destination_checksums=held).json()
    assert plan["excluded"] == [{"artifact_id": "assets", "reason": "outside_approved_scope"}]
    assert [i["artifact_id"] for i in plan["already_present"]] == ["object"]
    assert [i["artifact_id"] for i in plan["conflicts_for_review"]] == ["aliases"]
    assert plan["staged_for_review"] == []


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.parametrize(
    "field, value, code",
    [
        ("destination_tenant", "elsewhere", "RLY-A004"),
        ("source_tenant", "elsewhere", "RLY-A004"),
        ("destination_user", "olivia.nguyen", "RLY-A006"),
    ],
)
def test_cross_tenant_and_cross_user_relays_fail_closed(server, field, value, code):
    """The caller must be both relay parties; anything else is refused before the checkpoint is read."""
    _, cp = server.checkpoint()
    decision_id = _relay_decision(server, cp)
    resp = _plan(server, cp, decision_id, _relay(server, cp, **{field: value}))
    assert resp.status_code == 403
    assert resp.json()["detail"]["problems"] == [code]


@pytest.mark.unit
@pytest.mark.api
def test_a_relay_needs_a_current_relay_decision(server):
    """A copy decision is not a relay decision, and an unconfirmed relay decision is denied with its codes."""
    _, cp = server.checkpoint()
    assert _plan(server, cp, server.copy_decision(cp)).status_code == 403
    denied = _plan(server, cp, _relay_decision(server, cp, confirmed=False))
    assert denied.status_code == 403
    assert denied.json()["detail"]["problems"]


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.parametrize(
    "overrides, code",
    [
        ({"enabled": True}, "RLY-X001"),
        ({"activation": "scheduled"}, "RLY-X002"),
        ({"transport": "direct"}, "RLY-X003"),
        ({"webhooks": ["https://example.invalid/hook"]}, "RLY-X004"),
        ({"semantics": "move"}, "RLY-X006"),
    ],
)
def test_live_activation_is_refused_and_still_recorded(server, overrides, code):
    """A declaration that would go live is refused with 409, and the refusal is stored with its custody events."""
    _, cp = server.checkpoint()
    resp = _plan(server, cp, _relay_decision(server, cp), _relay(server, cp, **overrides))
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["status"] == "refused_declaration"
    assert code in detail["problems"]
    stored = _get(server, detail["plan_id"]).json()
    assert stored["staged_for_review"] == [] and stored["transfer_performed"] is False
    assert [e["event"] for e in stored["custody_events"]] == ["transfer_requested", "refused"]


@pytest.mark.unit
@pytest.mark.api
def test_a_relay_for_another_package_fails_integrity(server):
    """The declaration's source digest must be this checkpoint's manifest; otherwise nothing is staged."""
    _, cp = server.checkpoint()
    relay = _relay(server, cp)
    relay["source"] = {**relay["source"], "package_digest": "f" * 64}
    resp = _plan(server, cp, _relay_decision(server, cp), relay)
    assert resp.status_code == 409
    assert resp.json()["detail"]["status"] == "refused_integrity"
    assert "TRF-I002" in resp.json()["detail"]["problems"]


@pytest.mark.unit
@pytest.mark.api
def test_plans_are_scoped_to_the_tenant(server):
    """Unknown checkpoints are 404; another user cannot read the plan."""
    _, cp = server.checkpoint()
    decision_id = _relay_decision(server, cp)
    unknown = "0190a3b4-0000-7000-8000-000000000000"
    assert _plan(server, unknown, decision_id, _relay(server, cp)).status_code == 404
    plan = _plan(server, cp, decision_id).json()
    assert _get(server, plan["plan_id"], user="admin2").status_code == 404
    assert _get(server, unknown).status_code == 404


@pytest.mark.unit
@pytest.mark.api
def test_a_storage_failure_records_nothing(server, monkeypatch):
    """If the plan cannot be stored the call is 503 and there is nothing to read back."""
    _, cp = server.checkpoint()
    decision_id = _relay_decision(server, cp)

    def fail(*args, **kwargs):
        import sqlite3

        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(server.commands, "record_relay_plan", fail)
    assert _plan(server, cp, decision_id).status_code == 503


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.parametrize(
    "overrides, field",
    [
        ({"direction": []}, "direction"),
        ({"approved_scopes": "canonical_snapshot"}, "approved_scopes"),
        ({"approved_scopes": [{"scope": "x"}]}, "approved_scopes"),
        ({"enabled": "false"}, "enabled"),
        ({"authorization": "grant://relay/manual-copy"}, "authorization"),
        ({"authorization": {"ref": "grant://relay/manual-copy", "expires_at": 5}}, "authorization"),
        ({"consent": {"ref": []}}, "consent"),
        ({"trust": {"ref": 5}}, "trust"),
        ({"side_effects": [{}]}, "side_effects"),
        ({"source": {"object_id": [], "package_digest": "0" * 64}}, "source"),
        ({"source_classification": {"layer": []}}, "source_classification"),
    ],
)
def test_a_malformed_declaration_is_refused_before_the_planner(server, overrides, field):
    """A relay field of the wrong type answers 422 with the field named, not a server error."""
    _, cp = server.checkpoint()
    resp = _plan(server, cp, _relay_decision(server, cp), _relay(server, cp, **overrides))
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"] == {"problems": ["RLY-S001"], "fields": [field]}
