"""Tests for capturing the checkpoint a LOCKMEM request asked for (issue #1373, phase 7)."""

import json
import os
import secrets
import shutil
import sqlite3
import tempfile

import pytest

# Generated per run so no key material is committed.
for _name in ("CSRF_SECRET_KEY", "JWT_SECRET_KEY", "WS_AUTH_SECRET"):
    os.environ.setdefault(_name, secrets.token_urlsafe(32))

from src.collab.continuity.api import tenant_for  # noqa: E402
from src.collab.continuity.assets import AssetChange, AssetEvent, AssetSpec, AssetType  # noqa: E402
from src.collab.continuity.checkpoint import read_checkpoint  # noqa: E402
from src.collab.continuity.checkpoint_capture import CaptureError, capture_request, captured_assets  # noqa: E402
from src.collab.continuity.command_store import CommandStore  # noqa: E402
from src.collab.continuity.package import canonical_digest  # noqa: E402
from src.collab.continuity.restore_api import checkpoint_dir  # noqa: E402
from tests.test_continuity_commands import BASE, NS, _Server  # noqa: E402

TENANT = tenant_for("root", NS)
UNKNOWN_ID = "0190a3b4-0000-7000-8000-000000000000"


@pytest.fixture
def server(monkeypatch):
    """Return a fresh test server."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("AURORA_LEDGER_PATH", tmpdir)
        yield _Server(tmpdir)


def _capture(server, request_id, method="post", user="root", role="admin"):
    """POST or GET the capture of a checkpoint request."""
    call = getattr(server.client, method)
    url = f"{BASE}/checkpoint-requests/{request_id}/capture"
    return call(url, params={"namespace": NS}, headers=server._headers(user, role))


def _requested(server):
    """Create root's object with one asset and a LOCKMEM request for it; return (object_id, asset, request)."""
    object_id = server.thread()
    asset = server.assets.create_asset(TENANT, AssetSpec(AssetType.CODE, "x", object_id=object_id), "root")
    receipt = server.run("LOCKMEM", {"object_id": object_id}, dry_run=False).json()
    assert receipt["status"] == "completed", receipt
    return object_id, asset, receipt["result"]["checkpoint_request"]


@pytest.mark.unit
@pytest.mark.api
def test_capturing_a_request_writes_a_checkpoint_of_the_requested_state(server):
    """The checkpoint is written, verifies, holds the requested assets and names the request it fulfils."""
    object_id, asset, request = _requested(server)
    server.assets.create_asset(TENANT, AssetSpec(AssetType.CODE, "elsewhere"), "root")
    resp = _capture(server, request["checkpoint_request_id"])
    assert resp.status_code == 201, resp.text
    receipt = resp.json()
    assert receipt["checkpoint_request_id"] == request["checkpoint_request_id"]
    assert receipt["object_id"] == object_id
    assert receipt["namespace"] == NS
    assert receipt["assets_match_request"] is True
    assert receipt["requested_snapshot_digest"] == request["snapshot_digest"]
    assert receipt["ledger_position_at_request"] == request["snapshot"]["ledger_position"]
    # Another object's event moved the ledger, and the receipt shows it.
    assert receipt["ledger_events_seen"] > receipt["ledger_position_at_request"]
    assert receipt["mutations_performed"] == 0
    written = read_checkpoint(checkpoint_dir(TENANT, receipt["checkpoint_id"]))
    assert written["report"].passed
    assert written["report"].checksums_verified == 3
    assert canonical_digest(written["manifest"]) == receipt["manifest_sha256"]
    assets = json.loads((checkpoint_dir(TENANT, receipt["checkpoint_id"]) / "assets.json").read_text())
    assert [a["asset_id"] for a in assets] == [asset.asset_id]
    assert _capture(server, request["checkpoint_request_id"], method="get").json() == receipt


@pytest.mark.unit
@pytest.mark.api
def test_a_request_is_captured_once(server):
    """A second capture is refused and the first receipt stays."""
    _, _, request = _requested(server)
    first = _capture(server, request["checkpoint_request_id"]).json()
    assert _capture(server, request["checkpoint_request_id"]).status_code == 409
    assert _capture(server, request["checkpoint_request_id"], method="get").json() == first


@pytest.mark.unit
@pytest.mark.api
def test_capture_is_scoped_to_the_requesting_admin(server):
    """Unknown requests and other admins' requests are 404; non-admins are refused."""
    _, _, request = _requested(server)
    rid = request["checkpoint_request_id"]
    assert _capture(server, UNKNOWN_ID).status_code == 404
    assert _capture(server, rid, user="admin2").status_code == 404
    assert _capture(server, rid, method="get", user="admin2").status_code == 404
    assert _capture(server, rid, role="observer").status_code == 403
    assert _capture(server, rid, method="get").status_code == 404


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.parametrize("change", ["revise", "add"])
def test_capture_refuses_an_object_whose_assets_changed(server, change):
    """A revised or added asset since the request means the requested state is gone; nothing is written."""
    object_id, asset, request = _requested(server)
    if change == "revise":
        server.assets.record_event(TENANT, asset.asset_id, AssetChange(AssetEvent.PROPOSED, 1), "root")
    else:
        server.assets.create_asset(TENANT, AssetSpec(AssetType.CODE, "z", object_id=object_id), "root")
    resp = _capture(server, request["checkpoint_request_id"])
    assert resp.status_code == 409
    assert resp.json()["detail"] == "CaptureError"
    assert server.commands.checkpoint_capture(TENANT, request["checkpoint_request_id"]) is None


@pytest.mark.unit
def test_capture_refuses_a_request_whose_snapshot_was_altered(server):
    """A request whose snapshot no longer hashes to its digest is refused before anything is read."""
    _, _, request = _requested(server)
    altered = {**request, "snapshot": {**request["snapshot"], "assets": []}}
    with pytest.raises(CaptureError, match="digest"):
        capture_request(server.identity, server.assets, TENANT, altered, "root")


@pytest.mark.unit
def test_capture_refuses_a_missing_object(server):
    """A request for an object that does not exist is refused as a capture error."""
    _, _, request = _requested(server)
    with pytest.raises(CaptureError, match="cannot capture"):
        capture_request(server.identity, server.assets, TENANT, {**request, "object_id": UNKNOWN_ID}, "root")


@pytest.mark.unit
def test_captured_assets_use_the_request_snapshot_form(server):
    """The comparison form is exactly what LOCKMEM records: ID, revision and disposition, sorted by ID."""
    _, asset, request = _requested(server)
    checkpoint = capture_request(server.identity, server.assets, TENANT, request, "root")
    assert captured_assets(checkpoint) == request["snapshot"]["assets"]
    assert captured_assets(checkpoint)[0]["asset_id"] == asset.asset_id


@pytest.mark.unit
@pytest.mark.api
def test_a_failed_store_writes_nothing_and_the_capture_can_be_retried(server, monkeypatch):
    """If the capture cannot be stored, no checkpoint files exist and a later call succeeds."""
    _, _, request = _requested(server)

    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(server.commands, "record_checkpoint_capture", fail)
    resp = _capture(server, request["checkpoint_request_id"])
    assert resp.status_code == 503
    root = checkpoint_dir(TENANT, UNKNOWN_ID).parent.parent
    assert not root.exists() or not any(root.rglob("manifest.json"))
    monkeypatch.undo()
    assert _capture(server, request["checkpoint_request_id"]).status_code == 201


@pytest.mark.unit
@pytest.mark.api
def test_an_interrupted_publish_is_rebuilt_from_the_store(server, monkeypatch):
    """The stored capture is the record of truth: a failed write returns 503, and a retry writes the same bytes."""
    _, _, request = _requested(server)
    rid = request["checkpoint_request_id"]

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    assert _capture(server, rid).status_code == 503
    receipt = server.commands.checkpoint_capture(TENANT, rid)
    target = checkpoint_dir(TENANT, receipt["checkpoint_id"])
    assert not target.exists()
    monkeypatch.undo()
    retried = _capture(server, rid)
    assert retried.status_code == 201, retried.text
    assert retried.json()["checkpoint_id"] == receipt["checkpoint_id"]
    assert read_checkpoint(target)["report"].passed
    assert _capture(server, rid).status_code == 409


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.parametrize("damage", ["delete_dir", "corrupt_manifest", "delete_receipt"])
def test_a_damaged_checkpoint_is_rebuilt_from_the_store(server, damage):
    """Missing or altered checkpoint files are rewritten byte for byte from the stored capture."""
    _, _, request = _requested(server)
    rid = request["checkpoint_request_id"]
    receipt = _capture(server, rid).json()
    target = checkpoint_dir(TENANT, receipt["checkpoint_id"])
    original = {p.name: p.read_bytes() for p in target.iterdir()}
    if damage == "delete_dir":
        shutil.rmtree(target)
    elif damage == "corrupt_manifest":
        (target / "manifest.json").write_text("{")
    else:
        (target / "receipt.json").unlink()
    assert _capture(server, rid).status_code == 201
    assert {p.name: p.read_bytes() for p in target.iterdir()} == original
    assert _capture(server, rid).status_code == 409


@pytest.mark.unit
@pytest.mark.api
def test_a_captured_checkpoint_can_be_exported(server):
    """LOCKMEM, capture, an allowed copy decision, EXPORTTHREAD and packaging chain end to end."""
    object_id, _, request = _requested(server)
    cp = _capture(server, request["checkpoint_request_id"]).json()["checkpoint_id"]
    inputs = {"object_id": object_id, "scope": "cold-storage", "checkpoint_id": cp, "decision_id": None}
    inputs["decision_id"] = server.copy_decision(cp)
    export = server.run("EXPORTTHREAD", inputs, dry_run=False).json()
    assert export["status"] == "completed", export
    package = server.package(export["result"]["export_request"]["export_request_id"])
    assert package.status_code == 201, package.text
    assert package.json()["checkpoint_id"] == cp


@pytest.mark.unit
def test_store_keeps_one_capture_per_request():
    """The store refuses a second capture for the same request and returns stored bytes unchanged."""
    store = CommandStore()
    receipt = {"checkpoint_request_id": UNKNOWN_ID, "checkpoint_id": UNKNOWN_ID}
    store.record_checkpoint_capture("t", receipt, {"m": 1}, {"a.json": b"\x00\x01"})
    with pytest.raises(ValueError, match="already captured"):
        store.record_checkpoint_capture("t", receipt, {}, {})
    assert store.checkpoint_capture_contents("t", UNKNOWN_ID)["files"] == {"a.json": b"\x00\x01"}
    assert store.checkpoint_capture("other", UNKNOWN_ID) is None
