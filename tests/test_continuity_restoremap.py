"""Tests for RESTOREMAP, the first gated continuity command (issue #1373, phase 8)."""

import os
import secrets
import tempfile
from pathlib import Path

import pytest

# Generated per run so no key material is committed.
for _name in ("CSRF_SECRET_KEY", "JWT_SECRET_KEY", "WS_AUTH_SECRET"):
    os.environ.setdefault(_name, secrets.token_urlsafe(32))

from modules.insight_ledger.ledger_core import InsightLedger  # noqa: E402
from src.collab.continuity.api import set_registries, tenant_for  # noqa: E402
from src.collab.continuity.assets import ContinuityAssetRegistry  # noqa: E402
from src.collab.continuity.identity import ContinuityIdentityRegistry, NotFoundError  # noqa: E402
from src.collab.continuity.restore import RestoreStatus  # noqa: E402
from src.collab.continuity.restore_api import _journal  # noqa: E402
from tests.test_continuity_commands import NS, _Server  # noqa: E402

TENANT = tenant_for("root", NS)
UNKNOWN_ID = "0190a3b4-0000-7000-8000-000000000000"


@pytest.fixture
def server(monkeypatch):
    """Return a fresh test server."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("AURORA_LEDGER_PATH", tmpdir)
        srv = _Server(tmpdir)
        srv.tmp = Path(tmpdir)
        yield srv


def _wipe(server):
    """Swap in empty registries, as after data loss."""
    server.identity = ContinuityIdentityRegistry()
    server.assets = ContinuityAssetRegistry(InsightLedger(storage_path=str(server.tmp / "fresh"), auto_checkpoint=0))
    set_registries(server.identity, server.assets)


def _restoremap(server, cp, change_set="-", **extra):
    """Run RESTOREMAP for a checkpoint and return the receipt."""
    return server.run("RESTOREMAP", {"target": cp, "change_set": change_set}, **extra).json()


def _checks(receipt):
    """Return the receipt's checks keyed by name."""
    return {c["check"]: c for c in receipt["checks_ran"]}


def _lost_checkpoint(server):
    """Checkpoint an object, record an allowing copy decision, then lose the registries; return the IDs."""
    object_id, cp = server.checkpoint()
    decision_id = server.copy_decision(cp)
    _wipe(server)
    return object_id, cp, decision_id


def _restored(server, object_id):
    """Return whether the object exists again in root's namespace."""
    try:
        server.identity.get_object(TENANT, object_id)
    except NotFoundError:
        return False
    return True


@pytest.mark.unit
@pytest.mark.api
def test_a_dry_run_stages_the_checkpoint_and_changes_nothing(server):
    """By default RESTOREMAP plans: it returns the plan digest and counts, and restores nothing."""
    object_id, cp, _ = _lost_checkpoint(server)
    receipt = _restoremap(server, cp)
    assert receipt["status"] == "dry_run_planned", receipt
    assert receipt["executed"] is False
    assert receipt["effects"] == []
    assert receipt["planned_effects"] == ["state_mutation"]
    assert set(_checks(receipt)) == {"checkpoint_exists", "plan_staged"}
    assert len(receipt["result"]["plan_sha256"]) == 64
    assert receipt["result"]["counts"]["additions"] == 1
    assert not _restored(server, object_id)


@pytest.mark.unit
@pytest.mark.api
def test_an_approved_plan_is_applied_and_can_be_rolled_back(server):
    """The shown plan plus an allowing copy decision restores the object; the restore can be rolled back."""
    object_id, cp, decision_id = _lost_checkpoint(server)
    plan = _restoremap(server, cp)["result"]["plan_sha256"]
    receipt = _restoremap(server, cp, plan, dry_run=False, approval_ref=decision_id)
    assert receipt["status"] == "completed", receipt
    assert receipt["executed"] is True
    assert receipt["effects"] == ["state_mutation"]
    assert receipt["approval_ref"] == decision_id
    assert receipt["rollback"] == "restore staging rollback (#1374)"
    checks = _checks(receipt)
    assert all(c["passed"] for c in checks.values())
    assert list(checks) == [
        "checkpoint_exists",
        "plan_staged",
        "plan_unchanged",
        "policy_decision",
        "decision_bound_to_checkpoint",
        "restore_applied",
    ]
    assert _restored(server, object_id)
    restore_id = receipt["result"]["restore"]["restore_id"]
    assert receipt["result"]["policy_decision_id"] == checks["policy_decision"]["decision_id"]
    back = server.post(f"/restores/{restore_id}/rollback", {"namespace": NS})
    assert back.status_code == 200, back.text
    assert _journal().status(restore_id) is RestoreStatus.ROLLED_BACK


@pytest.mark.unit
@pytest.mark.api
def test_running_for_real_needs_an_approval_reference(server):
    """Without a decision named as approval, a real run is refused before anything is staged."""
    _, cp, _ = _lost_checkpoint(server)
    receipt = _restoremap(server, cp, "x", dry_run=False)
    assert (receipt["status"], receipt["error"]) == ("refused", "CMD-E004")
    assert receipt["checks_ran"] == []


@pytest.mark.unit
@pytest.mark.api
def test_a_plan_other_than_the_shown_one_is_refused(server):
    """The request must repeat the current plan digest; otherwise nothing is evaluated or written."""
    object_id, cp, decision_id = _lost_checkpoint(server)
    receipt = _restoremap(server, cp, "0" * 64, dry_run=False, approval_ref=decision_id)
    assert (receipt["status"], receipt["error"]) == ("refused", "CMD-E007")
    assert _checks(receipt)["plan_unchanged"]["passed"] is False
    assert "policy_decision" not in _checks(receipt)
    assert receipt["effects"] == []
    assert not _restored(server, object_id)


@pytest.mark.unit
@pytest.mark.api
def test_a_decision_that_does_not_allow_the_copy_is_refused(server):
    """A decision without authority stays denied at run time; its problem codes are reported."""
    object_id, cp = server.checkpoint()
    denied = server.copy_decision(cp, authorized=False)
    _wipe(server)
    plan = _restoremap(server, cp)["result"]["plan_sha256"]
    receipt = _restoremap(server, cp, plan, dry_run=False, approval_ref=denied)
    assert (receipt["status"], receipt["error"]) == ("refused", "CMD-E007")
    check = _checks(receipt)["policy_decision"]
    assert (check["passed"], check["status"]) == (False, 403)
    assert check["problem_codes"]
    assert not _restored(server, object_id)


@pytest.mark.unit
@pytest.mark.api
def test_a_revoked_consent_stops_the_restore(server):
    """The decision is re-evaluated at run time, so revoking its consent after the plan was shown refuses it."""
    object_id, cp, decision_id = _lost_checkpoint(server)
    plan = _restoremap(server, cp)["result"]["plan_sha256"]
    consent = server.store.decision(TENANT, decision_id)["records"]["consent"]
    revoked = server.post(f"/policy/consent/{consent}/revoke", {"namespace": NS, "evidence": "withdrawn"})
    assert revoked.status_code == 200, revoked.text
    receipt = _restoremap(server, cp, plan, dry_run=False, approval_ref=decision_id)
    assert receipt["error"] == "CMD-E007"
    assert _checks(receipt)["policy_decision"]["passed"] is False
    assert not _restored(server, object_id)


@pytest.mark.unit
@pytest.mark.api
def test_a_decision_for_another_checkpoint_is_refused(server):
    """A copy decision for one checkpoint cannot approve restoring a different one."""
    _, other_cp = server.checkpoint()
    other_decision = server.copy_decision(other_cp)
    object_id, cp = server.checkpoint()
    _wipe(server)
    plan = _restoremap(server, cp)["result"]["plan_sha256"]
    receipt = _restoremap(server, cp, plan, dry_run=False, approval_ref=other_decision)
    assert receipt["error"] == "CMD-E007"
    assert _checks(receipt)["policy_decision"]["passed"] is False
    assert not _restored(server, object_id)


@pytest.mark.unit
@pytest.mark.api
def test_an_unknown_or_foreign_checkpoint_is_refused(server):
    """A checkpoint that does not exist for this tenant fails the first check, on a dry run and for real."""
    _, cp = server.checkpoint()
    for target in (UNKNOWN_ID, "not-a-uuid"):
        receipt = _restoremap(server, target)
        assert (receipt["status"], receipt["error"]) == ("refused", "CMD-E007")
        assert _checks(receipt)["checkpoint_exists"]["passed"] is False
    other = server.run("RESTOREMAP", {"target": cp, "change_set": "-"}, user="admin2").json()
    assert _checks(other)["checkpoint_exists"]["passed"] is False


@pytest.mark.unit
@pytest.mark.api
def test_non_admins_cannot_run_restoremap(server):
    """The commands route stays admin-only."""
    _, cp = server.checkpoint()
    resp = server.run("RESTOREMAP", {"target": cp, "change_set": "-"}, role="observer")
    assert resp.status_code == 403


@pytest.mark.unit
@pytest.mark.api
def test_approval_reference_must_be_an_id(server):
    """The route only accepts an approval reference shaped like a decision ID."""
    _, cp = server.checkpoint()
    resp = server.run("RESTOREMAP", {"target": cp, "change_set": "-"}, dry_run=False, approval_ref="yes")
    assert resp.status_code == 422
