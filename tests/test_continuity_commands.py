"""Tests for live continuity commands over the #1373 contracts (issue #1373, phase 2)."""

import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

# Generated per run so no key material is committed.
for _name in ("CSRF_SECRET_KEY", "JWT_SECRET_KEY", "WS_AUTH_SECRET"):
    os.environ.setdefault(_name, secrets.token_urlsafe(32))

from modules.insight_ledger.ledger_core import InsightLedger  # noqa: E402
from src.collab.continuity import commands as commands_module  # noqa: E402
from src.collab.continuity.api import router, set_registries  # noqa: E402
from src.collab.continuity.assets import AssetSpec, AssetType, ContinuityAssetRegistry  # noqa: E402
from src.collab.continuity.commands import REPO_ROOT, diagnow_handler, ledger_check, tagtrace_handler  # noqa: E402
from src.collab.continuity.entities import AnchorFields  # noqa: E402
from src.collab.continuity.entity_sources import OrphanAnchor  # noqa: E402
from src.collab.continuity.entity_sources import (  # noqa: E402
    DEFAULT_LOADERS,
    SourceLoadError,
    SurfaceLoad,
    file_digest,
)
from src.collab.continuity.identity import ContinuityIdentityRegistry  # noqa: E402
from src.collab.continuity.policy_api import set_policy_store  # noqa: E402
from src.collab.continuity.policy_ledger import ledger_sink  # noqa: E402
from src.collab.continuity.policy_store import PolicyStore  # noqa: E402
from src.middleware.fastapi_security import generate_csrf_token, limiter  # noqa: E402
from src.security.oauth2 import OAuth2Handler  # noqa: E402

BASE = "/v1/continuity/commands"
NS = "aurora-project"


class _Server:
    """A test app whose asset and policy ledgers live in a temporary directory."""

    def __init__(self, tmpdir):
        """Install registries over fresh ledgers and build a client."""
        self.asset_ledger = InsightLedger(storage_path=str(Path(tmpdir) / "assets"), auto_checkpoint=0)
        self.policy_ledger = InsightLedger(storage_path=str(Path(tmpdir) / "policy"), auto_checkpoint=0)
        self.assets = ContinuityAssetRegistry(self.asset_ledger)
        set_registries(ContinuityIdentityRegistry(), self.assets)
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

    def run(self, head, inputs=None, role="admin", user="root", **extra):
        """POST a command and return the response."""
        token = OAuth2Handler.create_access_token({"sub": user, "role": role})
        headers = {"Authorization": f"Bearer {token}", "X-CSRF-Token": generate_csrf_token(f"{user}-session")}
        body = {"namespace": NS, "head": head, "inputs": inputs or {}, **extra}
        return self.client.post(BASE, json=body, headers=headers)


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
        ("EXPORTTHREAD", {"object_id": "x", "scope": "s"}, {}, "refused", "CMD-E002"),
        ("RESETCORE", {}, {}, "refused", "CMD-E002"),
    ],
)
def test_other_commands_answer_honestly(server, head, inputs, extra, status, error):
    """Unsupported, incomplete, handler-less and unpermitted commands run nothing."""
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
