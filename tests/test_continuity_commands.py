"""Tests for live continuity commands over the #1373 contracts (issue #1373, phases 2-4)."""

import hashlib
import json
import os
import secrets
import sqlite3
import subprocess
import sys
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
from src.collab.continuity import commands as commands_module  # noqa: E402
from src.collab.continuity.api import router, set_registries, tenant_for  # noqa: E402
from src.collab.continuity.assets import AssetSpec, AssetType, ContinuityAssetRegistry  # noqa: E402
from src.collab.continuity.checkpoint import read_checkpoint  # noqa: E402
from src.collab.continuity.command_store import CommandStore, CommandStoreError, snapshot_digest  # noqa: E402
from src.collab.continuity.commands import (  # noqa: E402
    REPO_ROOT,
    asset_snapshot,
    diagnow_handler,
    export_handler,
    ledger_check,
    lockmem_handler,
    tagtrace_handler,
)
from src.collab.continuity.commands_api import export_dir, set_command_store, set_export_root  # noqa: E402
from src.collab.continuity.entities import AnchorFields  # noqa: E402
from src.collab.continuity.entity_sources import OrphanAnchor  # noqa: E402
from src.collab.continuity.entity_sources import (  # noqa: E402
    DEFAULT_LOADERS,
    SourceLoadError,
    SurfaceLoad,
    file_digest,
)
from src.collab.continuity.export_package import ExportPackageError, build_export_package  # noqa: E402
from src.collab.continuity.identity import ContinuityIdentityRegistry, ObjectKind  # noqa: E402
from src.collab.continuity.ids import utc_now  # noqa: E402
from src.collab.continuity.package import canonical_digest  # noqa: E402
from src.collab.continuity.policy_api import set_policy_store  # noqa: E402
from src.collab.continuity.policy_ledger import ledger_sink  # noqa: E402
from src.collab.continuity.policy_store import PolicyStore  # noqa: E402
from src.collab.continuity.restore import RestoreJournal  # noqa: E402
from src.collab.continuity.restore_api import configure_restore_state  # noqa: E402
from src.middleware.fastapi_security import generate_csrf_token, limiter  # noqa: E402
from src.security.oauth2 import OAuth2Handler  # noqa: E402

BASE = "/v1/continuity/commands"
SENSITIVE = [
    "personal_data",
    "private_communications",
    "identity_linked_memory",
    "confidential_work",
    "cross_user_context",
    "restricted_ip",
    "sensitive_operational",
]
NS = "aurora-project"


class _Server:
    """A test app whose asset and policy ledgers live in a temporary directory."""

    def __init__(self, tmpdir):
        """Install registries over fresh ledgers and build a client."""
        self.asset_ledger = InsightLedger(storage_path=str(Path(tmpdir) / "assets"), auto_checkpoint=0)
        self.policy_ledger = InsightLedger(storage_path=str(Path(tmpdir) / "policy"), auto_checkpoint=0)
        self.assets = ContinuityAssetRegistry(self.asset_ledger)
        self.identity = ContinuityIdentityRegistry()
        set_registries(self.identity, self.assets)
        self.commands = CommandStore()
        set_command_store(self.commands)
        configure_restore_state(Path(tmpdir) / "checkpoints", RestoreJournal(path=Path(tmpdir) / "journal.json"))
        set_export_root(Path(tmpdir) / "exports")
        self.sink = {"fail": False}
        self.store = PolicyStore(audit=self._audit)
        set_policy_store(self.store, self.policy_ledger)
        app = FastAPI()
        app.state.limiter = limiter
        app.include_router(router)
        self.client = TestClient(app)

    def _audit(self, event):
        """Publish to the policy ledger unless a failure is being simulated."""
        if self.sink["fail"]:
            raise OSError("ledger unavailable")
        ledger_sink(self.policy_ledger)(event)

    @staticmethod
    def _headers(user, role):
        """Return auth and CSRF headers for a caller."""
        token = OAuth2Handler.create_access_token({"sub": user, "role": role})
        return {"Authorization": f"Bearer {token}", "X-CSRF-Token": generate_csrf_token(f"{user}-session")}

    def run(self, head, inputs=None, role="admin", user="root", **extra):
        """POST a command and return the response."""
        body = {"namespace": NS, "head": head, "inputs": inputs or {}, **extra}
        return self.client.post(BASE, json=body, headers=self._headers(user, role))

    def receipt(self, request_id, namespace=NS, role="admin", user="root"):
        """GET a stored receipt and return the response."""
        url = f"{BASE}/receipts/{request_id}"
        return self.client.get(url, params={"namespace": namespace}, headers=self._headers(user, role))

    def post(self, path, body, user="root", role="admin"):
        """POST to another continuity route as the given caller."""
        return self.client.post(f"/v1/continuity{path}", json=body, headers=self._headers(user, role))

    def checkpoint(self):
        """Create root's object and a stored checkpoint of it; return (object_id, checkpoint_id)."""
        obj = self.post("/objects", {"namespace": NS, "object_kind": "thread", "title": "T"}).json()
        resp = self.post("/checkpoints", {"namespace": NS, "object_id": obj["object_id"]})
        assert resp.status_code == 201, resp.text
        return obj["object_id"], resp.json()["checkpoint_id"]

    def copy_decision(self, cp, authorized=True):
        """Record root's copy decision for a checkpoint, with full authority when asked; return its ID."""
        body = {"namespace": NS, "checkpoint_id": cp, "operation": "copy", "purpose": "cold storage export"}
        if authorized:
            body.update(self._authority(cp, self.post("/policy/decisions", body).json()["revision"]))
        resp = self.post("/policy/decisions", body)
        assert resp.status_code == 201, resp.text
        return resp.json()["decision_id"]

    def _authority(self, cp, revision):
        """Issue root a grant, consent and (from a second admin) confirmation for copying this revision."""
        later = (utc_now() + timedelta(days=1)).isoformat()
        scope = {"namespace": NS, "checkpoint_id": cp}
        grant = self.post("/policy/grants", {**scope, "actor": "root", "operations": ["copy"], "valid_until": later})
        consent = self.post(
            "/policy/consents",
            {
                **scope,
                "purpose": "cold storage export",
                "permitted_operations": ["copy"],
                "covered_classes": SENSITIVE,
                "authority_basis": "data subject",
                "expires_at": later,
            },
        )
        confirmation = self.post(
            "/policy/confirmations",
            {**scope, "actor": "root", "operation": "copy", "revision": revision, "expires_at": later},
            user="admin2",
        )
        return {
            "grant_id": grant.json()["grant_id"],
            "consent_id": consent.json()["consent_id"],
            "confirmation_id": confirmation.json()["confirmation_id"],
        }

    def package(self, export_request_id, method="post", user="root", role="admin"):
        """POST or GET the export package for an export request."""
        call = getattr(self.client, method)
        url = f"{BASE}/exports/{export_request_id}/package"
        return call(url, params={"namespace": NS}, headers=self._headers(user, role))

    def thread(self, user="root"):
        """Create a continuity object in the caller's storage namespace and return its ID."""
        return self.identity.create_object(tenant_for(user, NS), ObjectKind.THREAD, "thread").object_id


@pytest.fixture
def server(monkeypatch):
    """Return a fresh test server."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("AURORA_LEDGER_PATH", tmpdir)
        yield _Server(tmpdir)


def _checks(receipt):
    """Return the receipt's checks keyed by name."""
    return {c["check"]: c for c in receipt["checks_ran"]}


@pytest.mark.unit
@pytest.mark.api
def test_diagnow_runs_real_checks_and_reports_them(server):
    """DIAGNOW verifies both ledgers and the outbox, and the receipt lists exactly those checks."""
    server.assets.create_asset(NS, AssetSpec(AssetType.CODE, "x"), "travis")
    server.store.record_decision("t", "root", {"operation": "copy", "allowed": False, "problems": []})
    resp = server.run("DIAGNOW", {"scope": "continuity"})
    assert resp.status_code == 200, resp.text
    receipt = resp.json()
    assert receipt["status"] == "completed"
    assert receipt["executed"] is True
    assert receipt["effects"] == []
    checks = _checks(receipt)
    assert set(checks) == {"asset_ledger", "policy_ledger", "policy_audit_outbox"}
    # Each ledger starts with a genesis entry.
    assert checks["asset_ledger"]["entries"] == 2
    assert checks["policy_ledger"]["entries"] == 2
    assert checks["asset_ledger"]["verified_entries"] == 2
    assert receipt["result"] == {"passed": True, "scope": "continuity"}


@pytest.mark.unit
@pytest.mark.api
def test_diagnow_reports_pending_audit_events(server):
    """An unpublished policy event makes the outbox check fail and the overall result fail."""
    server.sink["fail"] = True
    server.store.record_decision("t", "root", {"operation": "copy", "allowed": False, "problems": []})
    receipt = server.run("DIAGNOW", {"scope": "continuity"}).json()
    assert _checks(receipt)["policy_audit_outbox"] == {
        "check": "policy_audit_outbox",
        "passed": False,
        "pending_events": 1,
    }
    assert receipt["result"]["passed"] is False


@pytest.mark.unit
@pytest.mark.api
def test_diagnow_detects_a_tampered_ledger(server):
    """Editing a ledger entry on disk fails that ledger's check."""
    server.assets.create_asset(NS, AssetSpec(AssetType.CODE, "x"), "travis")
    entries = server.asset_ledger.entries_file
    lines = entries.read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    first["content"] = first["content"] + " (edited)"
    entries.write_text("\n".join([json.dumps(first)] + lines[1:]) + "\n", encoding="utf-8")
    receipt = server.run("DIAGNOW", {"scope": "continuity"}).json()
    assert _checks(receipt)["asset_ledger"]["passed"] is False
    assert receipt["result"]["passed"] is False


@pytest.mark.unit
@pytest.mark.api
def test_unknown_scope_runs_nothing_and_is_not_success(server):
    """A scope DIAGNOW does not cover produces no checks and no success."""
    receipt = server.run("DIAGNOW", {"scope": "everything"}).json()
    assert receipt["status"] == "no_evidence"
    assert receipt["checks_ran"] == []


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.parametrize(
    "head, inputs, extra, status, error",
    [
        ("NOTACOMMAND", {}, {}, "refused", "CMD-E001"),
        ("DIAGNOW", {}, {}, "refused", "CMD-E003"),
        ("RESETCORE", {"target": "core", "change_set": "x"}, {"dry_run": False}, "refused", "CMD-E004"),
        (
            "RESETCORE",
            {"target": "core", "change_set": "x"},
            {"dry_run": False, "approval_ref": "0190a3b4-0000-7000-8000-000000000000"},
            "not_executed",
            "CMD-E005",
        ),
    ],
)
def test_other_commands_answer_honestly(server, head, inputs, extra, status, error):
    """Unsupported, incomplete, unapproved and handler-less commands run nothing."""
    receipt = server.run(head, inputs, **extra).json()
    assert receipt["status"] == status
    assert receipt["error"] == error
    assert receipt["executed"] is False


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.parametrize("role", ["relay_operator", "observer"])
def test_only_admins_can_run_commands(server, role):
    """Non-admin callers are refused before any command runs."""
    assert server.run("DIAGNOW", {"scope": "continuity"}, role=role, user="alice").status_code == 403


@pytest.mark.unit
@pytest.mark.api
def test_receipts_have_unique_request_ids(server):
    """Each executed command gets its own request ID."""
    ids = {server.run("DIAGNOW", {"scope": "continuity"}).json()["request_id"] for _ in range(3)}
    assert len(ids) == 3


@pytest.mark.unit
def test_diagnow_handler_does_not_change_state(server):
    """The handler reads ledgers and the outbox count and writes neither."""
    entries = server.asset_ledger.entries_file
    before = (entries.read_bytes(), server.store.pending_audit_count())
    handler = diagnow_handler(lambda: {"asset_ledger": server.asset_ledger}, server.store.pending_audit_count)
    output = handler({"scope": "continuity"}, {})
    after = (entries.read_bytes(), server.store.pending_audit_count())
    assert after == before
    assert ledger_check("asset_ledger", server.asset_ledger)["entries"] == 1
    assert [c["check"] for c in output["checks_ran"]] == ["asset_ledger", "policy_audit_outbox"]


@pytest.mark.unit
def test_handlers_import_without_the_http_layer():
    """The handler module imports in a fresh process without loading the continuity HTTP API first."""
    code = (
        "import sys; from src.collab.continuity.commands import command_registry, diagnow_handler; "
        "sys.exit(int('src.collab.continuity.api' in sys.modules))"
    )
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


@pytest.mark.unit
@pytest.mark.api
def test_tagtrace_lists_anchor_paths_from_every_surface(server):
    """TAGTRACE reads each registry surface and counts the anchor paths it lists."""
    receipt = server.run("TAGTRACE", {"scope": "anchors"}).json()
    assert receipt["status"] == "completed"
    checks = receipt["checks_ran"]
    assert len(checks) == len(DEFAULT_LOADERS)
    assert all(c["passed"] for c in checks)
    assert receipt["result"]["total"] == sum(c["anchors"] for c in checks)


@pytest.mark.unit
@pytest.mark.api
def test_tagtrace_paths_carry_pointers_and_unchanged_digests(server):
    """Each path names its pointer and either an entity or an orphan reason; source files are unchanged."""
    receipt = server.run("TAGTRACE", {"scope": "anchors"}).json()
    listed = receipt["result"]["anchor_paths"]
    assert all(p["pointer"].startswith("/") for p in listed)
    assert all(p["canonical_ref"] or p["orphan"] for p in listed)
    paths = {p["surface"]: p["path"] for p in listed}
    digests = {c["check"]: c["file_digest"] for c in receipt["checks_ran"] if c["check"] in paths}
    assert digests == {surface: file_digest(REPO_ROOT, path) for surface, path in paths.items()}


def _fake_surface(root):
    """Return a surface with one orphaned anchor."""
    load = SurfaceLoad("fake_surface", "fake.json", "digest")
    load.orphan_anchors.append(OrphanAnchor("fake_surface", "/anchors/0", AnchorFields(anchor_code="A1"), "no entity"))
    return load


def _broken_surface(root):
    """Fail like an unreadable registry."""
    raise SourceLoadError("unreadable")


@pytest.mark.unit
def test_tagtrace_reports_an_unreadable_surface_as_a_failed_check():
    """A surface that cannot be read fails its check; the others are still read."""
    output = tagtrace_handler(root="/nonexistent", loaders=(_broken_surface, _fake_surface))({"scope": "anchors"}, {})
    assert output["checks_ran"][0] == {"check": "_broken_surface", "passed": False, "error": "SourceLoadError"}
    assert output["checks_ran"][1]["passed"] is True
    assert output["result"]["orphaned"] == 1
    assert output["result"]["anchor_paths"][0]["orphan"] == "no entity"


@pytest.mark.unit
def test_tagtrace_truncates_long_listings(monkeypatch):
    """Listings beyond the cap are cut and marked truncated, with the full total kept."""
    monkeypatch.setattr(commands_module, "MAX_ANCHOR_PATHS", 1)
    output = tagtrace_handler(loaders=(_fake_surface, _fake_surface))({"scope": "anchors"}, {})
    assert output["result"]["total"] == 2
    assert len(output["result"]["anchor_paths"]) == 1
    assert output["result"]["truncated"] is True


@pytest.mark.unit
def test_tagtrace_other_scope_runs_nothing():
    """A scope TAGTRACE does not cover reads nothing."""
    assert tagtrace_handler(loaders=(_broken_surface,))({"scope": "everything"}, {}) == {
        "result": None,
        "checks_ran": [],
    }


@pytest.mark.unit
@pytest.mark.api
def test_lockmem_records_a_checkpoint_request_for_the_object(server):
    """LOCKMEM lists the object's assets at one ledger position and records the request with its digest."""
    object_id = server.thread()
    tenant = tenant_for("root", NS)
    asset = server.assets.create_asset(tenant, AssetSpec(AssetType.CODE, "x", object_id=object_id), "root")
    server.assets.create_asset(tenant, AssetSpec(AssetType.CODE, "other"), "root")
    receipt = server.run("LOCKMEM", {"object_id": object_id}, dry_run=False).json()
    assert receipt["status"] == "completed", receipt
    assert receipt["effects"] == ["checkpoint_request_recorded"]
    request = receipt["result"]["checkpoint_request"]
    expected = {
        "ledger_position": server.assets.event_count,
        "assets": [{"asset_id": asset.asset_id, "revision": 1, "disposition": asset.disposition.value}],
    }
    assert request["snapshot"] == expected
    assert request["snapshot_digest"] == snapshot_digest(expected)
    assert server.commands.checkpoint_requests(tenant, object_id) == [request]


@pytest.mark.unit
@pytest.mark.api
def test_lockmem_dry_run_records_nothing(server):
    """A dry run only plans; no checkpoint request is stored."""
    object_id = server.thread()
    receipt = server.run("LOCKMEM", {"object_id": object_id}, dry_run=True).json()
    assert receipt["status"] == "dry_run_planned"
    assert receipt["planned_effects"] == ["checkpoint_request_recorded"]
    assert server.commands.checkpoint_requests(tenant_for("root", NS), object_id) == []


@pytest.mark.unit
@pytest.mark.api
def test_lockmem_refuses_an_object_id_that_is_not_a_uuid(server):
    """An object_id of the wrong type is refused before the handler runs and stores no request."""
    receipt = server.run("LOCKMEM", {"object_id": "not-an-id"}, dry_run=False).json()
    assert (receipt["status"], receipt["error"]) == ("refused", "CMD-E003")
    assert receipt["executed"] is False
    assert server.commands.checkpoint_requests(tenant_for("root", NS), "not-an-id") == []


@pytest.mark.unit
@pytest.mark.api
def test_lockmem_unknown_object_records_nothing(server):
    """An unknown object fails the existence check and stores no request."""
    object_id = "0190a3c5-7b1e-7c2d-8e3f-4a5b6c7d8e9f"
    receipt = server.run("LOCKMEM", {"object_id": object_id}, dry_run=False).json()
    assert receipt["effects"] == []
    assert receipt["result"] == {"recorded": False, "reason": "object_not_found"}
    assert _checks(receipt)["object_exists"]["passed"] is False
    assert server.commands.checkpoint_requests(tenant_for("root", NS), object_id) == []


@pytest.mark.unit
@pytest.mark.api
def test_lockmem_cannot_reach_another_tenants_object(server):
    """An object in another caller's namespace reads as not found."""
    object_id = server.thread(user="someone-else")
    receipt = server.run("LOCKMEM", {"object_id": object_id}, dry_run=False).json()
    assert receipt["result"]["recorded"] is False


@pytest.mark.unit
@pytest.mark.api
def test_receipts_are_stored_and_returned_to_their_tenant_only(server):
    """A stored receipt comes back unchanged to its tenant; other namespaces and callers get 404."""
    receipt = server.run("DIAGNOW", {"scope": "continuity"}).json()
    resp = server.receipt(receipt["request_id"])
    assert resp.status_code == 200, resp.text
    assert resp.json() == receipt
    assert server.receipt(receipt["request_id"], namespace="other").status_code == 404
    assert server.receipt(receipt["request_id"], user="admin2").status_code == 404
    assert server.receipt(receipt["request_id"], role="observer", user="alice").status_code == 403
    assert server.receipt("not-a-request-id").status_code == 422


@pytest.mark.unit
def test_command_store_is_append_only():
    """A request ID is stored once; a receipt without a tenant is refused."""
    store = CommandStore()
    store.record_receipt({"request_id": "r1", "tenant": "t", "status": "completed"})
    with pytest.raises(CommandStoreError):
        store.record_receipt({"request_id": "r1", "tenant": "t", "status": "refused"})
    with pytest.raises(CommandStoreError):
        store.record_receipt({"request_id": "r2", "status": "completed"})
    assert store.receipt("t", "r1")["status"] == "completed"
    assert store.receipt("other", "r1") is None


@pytest.mark.unit
def test_lockmem_handler_reads_under_the_projection_lock(server):
    """The snapshot is taken while holding the registry's read lock and writes nothing to the asset ledger."""
    object_id = server.thread()
    entries = server.asset_ledger.entries_file
    before = entries.read_bytes()
    seen = []

    class _Watched:
        def __init__(self, inner):
            self.inner = inner

        def read_lock(self):
            seen.append("lock")
            return self.inner.read_lock()

        def list_assets(self, *args):
            return self.inner.list_assets(*args)

        @property
        def event_count(self):
            return self.inner.event_count

    snapshot = asset_snapshot(_Watched(server.assets), tenant_for("root", NS), object_id)
    handler = lockmem_handler(lambda: server.identity, lambda: server.assets, lambda: server.commands)
    output = handler({"object_id": object_id}, {"tenant": tenant_for("root", NS), "actor": "root"})
    assert seen == ["lock"]
    assert snapshot == {"ledger_position": server.assets.event_count, "assets": []}
    assert output["result"]["checkpoint_request"]["requested_by"] == "root"
    assert entries.read_bytes() == before


def _export(server, object_id, cp, decision_id, head="EXPORTTHREAD"):
    """Run an export command for real and return the receipt."""
    inputs = {"object_id": object_id, "scope": "cold-storage", "checkpoint_id": cp, "decision_id": decision_id}
    return server.run(head, inputs, dry_run=False).json()


@pytest.mark.unit
@pytest.mark.api
def test_exportthread_records_a_request_under_an_allowed_copy_decision(server):
    """An allowed copy decision is re-evaluated and the request names the checkpoint, digest and new decision."""
    object_id, cp = server.checkpoint()
    receipt = _export(server, object_id, cp, server.copy_decision(cp))
    assert receipt["status"] == "completed", receipt
    assert receipt["effects"] == ["export_request_recorded"]
    check = _checks(receipt)["policy_decision"]
    request = receipt["result"]["export_request"]
    assert request["decision_id"] == check["decision_id"]
    assert request["manifest_digest"] == check["revision"] == receipt["result"]["manifest_digest"]
    assert request["object_id"] == object_id
    assert server.commands.export_requests(tenant_for("root", NS), cp) == [request]


@pytest.mark.unit
@pytest.mark.api
def test_exportthread_refuses_a_denied_decision_and_records_nothing(server):
    """A copy decision without authority stays denied at run time; its problem codes are reported."""
    object_id, cp = server.checkpoint()
    receipt = _export(server, object_id, cp, server.copy_decision(cp, authorized=False))
    check = _checks(receipt)["policy_decision"]
    assert check["passed"] is False
    assert check["status"] == 403
    assert check["problem_codes"]
    assert receipt["effects"] == []
    assert server.commands.export_requests(tenant_for("root", NS), cp) == []


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.parametrize("case", ["missing_decision", "other_object", "bad_checkpoint"])
def test_exportthread_needs_the_objects_own_checkpoint_and_a_decision(server, case):
    """A missing decision, another object's checkpoint or a malformed checkpoint ID records nothing."""
    object_id, cp = server.checkpoint()
    decision = server.copy_decision(cp)
    other_object, _ = server.checkpoint()
    args = {
        "missing_decision": (object_id, cp, ""),
        "other_object": (other_object, cp, decision),
        "bad_checkpoint": (object_id, "not-a-checkpoint", decision),
    }[case]
    receipt = _export(server, *args)
    assert receipt["result"]["recorded"] is False
    assert receipt["effects"] == []
    assert server.commands.export_requests(tenant_for("root", NS), cp) == []


@pytest.mark.unit
def test_export_handler_writes_only_when_authorized():
    """The handler records nothing when its authorization check fails."""
    store = CommandStore()
    denied = export_handler(lambda i, s: {"check": "policy_decision", "passed": False}, lambda: store)
    output = denied({"checkpoint_id": "cp"}, {"tenant": "t"})
    assert output["result"] == {"recorded": False, "reason": "policy_decision"}
    assert store.export_requests("t", "cp") == []


@pytest.mark.unit
@pytest.mark.api
def test_t1_exports_a_thread_capsule_through_the_same_gate(server):
    """T1 shares the export contract: allowed under a copy decision, recorded with its own command ID."""
    object_id, cp = server.checkpoint()
    receipt = _export(server, object_id, cp, server.copy_decision(cp), head="T1")
    assert receipt["command_id"] == "T1"
    assert receipt["effects"] == ["export_request_recorded"]
    denied = _export(server, object_id, cp, "", head="T1")
    assert denied["result"]["recorded"] is False
    assert len(server.commands.export_requests(tenant_for("root", NS), cp)) == 1


def _exported(server):
    """Record an allowed export request for a fresh checkpoint; return (checkpoint_id, export request)."""
    object_id, cp = server.checkpoint()
    receipt = _export(server, object_id, cp, server.copy_decision(cp))
    return cp, receipt["result"]["export_request"]


@pytest.mark.unit
@pytest.mark.api
def test_packaging_an_export_request_writes_a_verified_copy_of_the_checkpoint(server):
    """The package carries the request's export ID, verified checksums and a receipt that says nothing was sent."""
    cp, request = _exported(server)
    resp = server.package(request["export_request_id"])
    assert resp.status_code == 201, resp.text
    receipt = resp.json()
    assert receipt["export_request_id"] == request["export_request_id"]
    assert receipt["checkpoint_id"] == cp
    assert receipt["source_manifest_sha256"] == request["manifest_digest"]
    assert (receipt["signed"], receipt["sent"], receipt["mutations_performed"]) == (False, False, 0)
    assert receipt["namespace"] == NS
    written = read_checkpoint(export_dir(tenant_for("root", NS), request["export_request_id"]))
    assert written["report"].passed
    assert written["report"].checksums_verified == 3
    assert written["manifest"]["export_id"] == request["export_request_id"]
    assert written["manifest"]["source_checkpoint_id"] == cp
    assert written["manifest"]["policy_dimensions"]["integrity_status"]["status"] == "verified"
    assert written["manifest"]["policy_dimensions"]["signature_status"]["status"] == "unsigned"
    stored = server.package(request["export_request_id"], method="get")
    assert stored.json() == receipt


@pytest.mark.unit
@pytest.mark.api
def test_an_export_request_is_packaged_once(server):
    """A second packaging call is refused and the first receipt stays."""
    _, request = _exported(server)
    first = server.package(request["export_request_id"]).json()
    again = server.package(request["export_request_id"])
    assert again.status_code == 409
    assert server.package(request["export_request_id"], method="get").json() == first


@pytest.mark.unit
@pytest.mark.api
def test_packaging_is_scoped_to_the_requesting_admin(server):
    """Unknown requests and other admins' requests are 404; non-admins are refused."""
    _, request = _exported(server)
    rid = request["export_request_id"]
    assert server.package("0190a3b4-0000-7000-8000-000000000000").status_code == 404
    assert server.package(rid, user="admin2").status_code == 404
    assert server.package(rid, method="get", user="admin2").status_code == 404
    assert server.package(rid, role="observer").status_code == 403
    assert server.package(rid, method="get").status_code == 404


@pytest.mark.unit
@pytest.mark.api
def test_packaging_rechecks_the_copy_decision(server):
    """A request whose decision does not allow the copy now is refused with its problem codes."""
    object_id, cp = server.checkpoint()
    tenant = tenant_for("root", NS)
    fields = {"object_id": object_id, "checkpoint_id": cp, "manifest_digest": "0" * 64, "scope": "s"}
    request = server.commands.record_export_request(
        tenant, "root", {**fields, "decision_id": server.copy_decision(cp, authorized=False)}
    )
    resp = server.package(request["export_request_id"])
    assert resp.status_code == 403
    assert resp.json()["detail"]["problems"]
    assert server.commands.export_package(tenant, request["export_request_id"]) is None


@pytest.mark.unit
@pytest.mark.api
def test_packaging_refuses_a_checkpoint_that_changed_since_the_request(server):
    """An allowed decision is not enough when the manifest no longer hashes to the requested digest."""
    _, request = _exported(server)
    tenant = tenant_for("root", NS)
    stale = server.commands.record_export_request(tenant, "root", {**request, "manifest_digest": "f" * 64})
    resp = server.package(stale["export_request_id"])
    assert resp.status_code == 409
    assert resp.json()["detail"] == "ExportPackageError"
    assert not export_dir(tenant, stale["export_request_id"]).exists()


@pytest.mark.unit
def test_export_package_refuses_a_tampered_artifact(tmp_path):
    """A source file that no longer matches its checksum stops packaging."""
    blob = b"{}"
    manifest = {
        "manifest_version": "aurora.continuity_package/0.1",
        "export_id": "0190a3b4-0000-7000-8000-000000000001",
        "object_id": "0190a3b4-0000-7000-8000-000000000002",
        "namespace": "ns",
        "created_by": "root",
        "created_at": utc_now().isoformat(),
        "artifacts": [
            {
                "artifact_id": "object",
                "role": "canonical_snapshot",
                "path": "object.json",
                "media_type": "application/json",
                "inclusion_state": "included",
                "sha256": hashlib.sha256(blob).hexdigest(),
                "executable": False,
            }
        ],
    }
    (tmp_path / "object.json").write_bytes(b"tampered")
    request = {
        "export_request_id": "0190a3b4-0000-7000-8000-000000000003",
        "checkpoint_id": manifest["export_id"],
        "object_id": manifest["object_id"],
        "manifest_digest": canonical_digest(manifest),
    }
    with pytest.raises(ExportPackageError):
        build_export_package(manifest, tmp_path, request, "d", "root")


@pytest.mark.unit
@pytest.mark.api
def test_a_failed_receipt_write_leaves_nothing_behind_and_can_be_retried(server, monkeypatch):
    """If storing the receipt fails, the written package is removed and a retry succeeds."""
    _, request = _exported(server)
    rid = request["export_request_id"]
    original = server.commands.record_export_package

    def locked(*args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(server.commands, "record_export_package", locked)
    assert server.package(rid).status_code == 503
    assert not export_dir(tenant_for("root", NS), rid).exists()
    monkeypatch.setattr(server.commands, "record_export_package", original)
    assert server.package(rid).status_code == 201
    assert server.package(rid, method="get").status_code == 200


@pytest.mark.unit
@pytest.mark.api
def test_a_stranded_package_directory_is_replaced(server):
    """A package directory with no stored receipt (a crash between write and record) does not block packaging."""
    _, request = _exported(server)
    rid = request["export_request_id"]
    stranded = export_dir(tenant_for("root", NS), rid)
    stranded.mkdir(parents=True)
    (stranded / "manifest.json").write_text("{}", encoding="utf-8")
    assert server.package(rid).status_code == 201
    assert read_checkpoint(stranded)["report"].passed


@pytest.mark.unit
@pytest.mark.api
def test_a_losing_concurrent_attempt_never_overwrites_the_committed_package(server, monkeypatch):
    """An attempt that passed the receipt check but lost the insert writes nothing over the committed package."""
    _, request = _exported(server)
    rid = request["export_request_id"]
    assert server.package(rid).status_code == 201
    target = export_dir(tenant_for("root", NS), rid)
    committed = (target / "manifest.json").read_bytes()
    monkeypatch.setattr(server.commands, "export_package", lambda *args: None)
    assert server.package(rid).status_code == 409
    assert (target / "manifest.json").read_bytes() == committed
    assert [p.name for p in target.parent.iterdir()] == [target.name]


@pytest.mark.unit
@pytest.mark.api
def test_an_interrupted_publish_is_rebuilt_from_the_stored_package(server, monkeypatch):
    """If moving the files into place fails after the package is stored, the next call rewrites them from the store."""
    _, request = _exported(server)
    rid = request["export_request_id"]
    target = export_dir(tenant_for("root", NS), rid)

    def broken(*args):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", broken)
        assert server.package(rid).status_code == 503
    receipt = server.package(rid, method="get").json()
    assert not target.exists()
    assert [p.name for p in target.parent.iterdir()] == []
    assert server.package(rid).status_code == 201
    written = read_checkpoint(target)
    assert written["report"].passed
    assert canonical_digest(written["manifest"]) == receipt["manifest_sha256"]
    assert server.package(rid).status_code == 409


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.parametrize(
    "name, damage", [("manifest.json", b"{"), ("manifest.json", b"{}"), ("receipt.json", None), ("receipt.json", b"{}")]
)
def test_a_damaged_published_package_is_rebuilt(server, name, damage):
    """A truncated, wrong or missing file on disk is treated as unpublished and rewritten from the store."""
    _, request = _exported(server)
    rid = request["export_request_id"]
    assert server.package(rid).status_code == 201
    target = export_dir(tenant_for("root", NS), rid)
    original = (target / name).read_bytes()
    if damage is None:
        (target / name).unlink()
    else:
        (target / name).write_bytes(damage)
    assert server.package(rid).status_code == 201
    assert (target / name).read_bytes() == original
    assert read_checkpoint(target)["report"].passed
    assert server.package(rid).status_code == 409


@pytest.mark.unit
@pytest.mark.api
def test_rebuilding_a_package_rechecks_the_copy_decision(server):
    """Once the consent is revoked, missing package files are not written again."""
    _, request = _exported(server)
    rid = request["export_request_id"]
    assert server.package(rid).status_code == 201
    target = export_dir(tenant_for("root", NS), rid)
    for path in target.iterdir():
        path.unlink()
    target.rmdir()
    decision = server.store.decision(tenant_for("root", NS), request["decision_id"])
    consent = decision["records"]["consent"]
    revoked = server.post(f"/policy/consent/{consent}/revoke", {"namespace": NS, "evidence": "withdrawn"})
    assert revoked.status_code in (200, 201), revoked.text
    resp = server.package(rid)
    assert resp.status_code == 403
    assert resp.json()["detail"]["problems"]
    assert not target.exists()
