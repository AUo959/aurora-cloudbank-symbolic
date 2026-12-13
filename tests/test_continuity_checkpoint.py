"""Tests for read-consistent continuity checkpoints and receipts (issue #1374, phase 2)."""

import json
import tempfile
import threading

import pytest

from modules.insight_ledger.ledger_core import InsightLedger
from src.collab.continuity import AssetSpec, AssetType, ContinuityAssetRegistry, ContinuityIdentityRegistry, ObjectKind
from src.collab.continuity.checkpoint import (
    MANIFEST_FILE,
    RECEIPT_FILE,
    CheckpointError,
    create_checkpoint,
    read_checkpoint,
    write_checkpoint,
)
from src.collab.continuity.identity import NotFoundError
from src.collab.continuity.ids import is_object_id

NS = "aurora-project"


@pytest.fixture
def registries(monkeypatch):
    """Return identity and asset registries over a fresh ledger."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("AURORA_LEDGER_PATH", tmpdir)
        identity = ContinuityIdentityRegistry()
        assets = ContinuityAssetRegistry(InsightLedger(storage_path=tmpdir, auto_checkpoint=0))
        yield identity, assets
        identity.close()


@pytest.fixture
def populated(registries):
    """Return registries plus one object with a renamed alias and two assets."""
    identity, assets = registries
    obj = identity.create_object(NS, ObjectKind.THREAD, "Continuity thread")
    identity.register_alias(NS, obj.object_id, "orion-thread", "Orion thread")
    identity.rename_alias(NS, "orion-thread", "orion-thread-2", "Orion thread")
    for title in ("Restore order spec", "Rollback test"):
        assets.create_asset(NS, AssetSpec(AssetType.DESIGN, title, object_id=obj.object_id), actor="olivia.nguyen")
    other = identity.create_object(NS, ObjectKind.THREAD, "Unrelated")
    assets.create_asset(NS, AssetSpec(AssetType.DESIGN, "Elsewhere", object_id=other.object_id), actor="olivia.nguyen")
    return identity, assets, obj


@pytest.mark.unit
def test_checkpoint_returns_stable_id_valid_manifest_and_receipt(populated):
    """Return a UUIDv7 checkpoint ID, a manifest that validates, and a receipt with counts."""
    identity, assets, obj = populated
    cp = create_checkpoint(identity, assets, NS, obj.object_id, actor="olivia.nguyen")
    assert is_object_id(cp.checkpoint_id)
    assert cp.manifest["export_id"] == cp.checkpoint_id
    assert cp.manifest["restore_order"] == ["object", "aliases", "assets"]
    receipt = cp.receipt
    assert receipt["checkpoint_id"] == cp.checkpoint_id
    assert receipt["counts"] == {"aliases": 2, "assets": 2}
    assert receipt["ledger_events_seen"] == 3
    assert receipt["mutations_performed"] == 0
    assert receipt["validation"].get("error", 0) == 0


@pytest.mark.unit
def test_checkpoint_scopes_assets_to_the_object(populated):
    """Leave out assets that belong to other objects."""
    identity, assets, obj = populated
    cp = create_checkpoint(identity, assets, NS, obj.object_id, actor="olivia.nguyen")
    titles = {a["title"] for a in json.loads(cp.files["assets.json"])}
    assert titles == {"Restore order spec", "Rollback test"}


@pytest.mark.unit
def test_unchanged_state_gives_same_state_digest_and_new_checkpoint_id(populated):
    """Give each checkpoint its own ID while identical state hashes identically."""
    identity, assets, obj = populated
    first = create_checkpoint(identity, assets, NS, obj.object_id, actor="olivia.nguyen")
    second = create_checkpoint(identity, assets, NS, obj.object_id, actor="olivia.nguyen")
    assert first.checkpoint_id != second.checkpoint_id
    assert first.receipt["state_sha256"] == second.receipt["state_sha256"]
    assert first.files == second.files


@pytest.mark.unit
def test_state_change_changes_state_digest(populated):
    """Change the state digest after a new asset is registered."""
    identity, assets, obj = populated
    before = create_checkpoint(identity, assets, NS, obj.object_id, actor="olivia.nguyen")
    assets.create_asset(NS, AssetSpec(AssetType.DESIGN, "Late", object_id=obj.object_id), actor="olivia.nguyen")
    after = create_checkpoint(identity, assets, NS, obj.object_id, actor="olivia.nguyen")
    assert before.receipt["state_sha256"] != after.receipt["state_sha256"]


@pytest.mark.unit
def test_written_checkpoint_verifies_and_detects_tampering(populated, tmp_path):
    """Verify every checksum on disk, then flag an edited artifact."""
    identity, assets, obj = populated
    cp = create_checkpoint(identity, assets, NS, obj.object_id, actor="olivia.nguyen")
    names = write_checkpoint(cp, tmp_path / "cp")
    assert MANIFEST_FILE in names
    assert RECEIPT_FILE in names
    loaded = read_checkpoint(tmp_path / "cp")
    assert loaded["report"].passed
    assert loaded["report"].checksums_verified == 3
    (tmp_path / "cp" / "assets.json").write_text("[]\n", encoding="utf-8")
    codes = {f.code for f in read_checkpoint(tmp_path / "cp")["report"].findings}
    assert "PKG-C006" in codes


@pytest.mark.unit
def test_receipt_records_no_paths(populated, tmp_path):
    """Keep file system paths out of the receipt."""
    identity, assets, obj = populated
    cp = create_checkpoint(identity, assets, NS, obj.object_id, actor="olivia.nguyen")
    write_checkpoint(cp, tmp_path / "cp")
    assert str(tmp_path) not in (tmp_path / "cp" / RECEIPT_FILE).read_text(encoding="utf-8")


@pytest.mark.unit
def test_write_refuses_non_empty_directory(populated, tmp_path):
    """Refuse to write over existing files."""
    identity, assets, obj = populated
    cp = create_checkpoint(identity, assets, NS, obj.object_id, actor="olivia.nguyen")
    (tmp_path / "keep.txt").write_text("x", encoding="utf-8")
    with pytest.raises(CheckpointError):
        write_checkpoint(cp, tmp_path)


@pytest.mark.unit
def test_read_missing_manifest_returns_none(tmp_path):
    """Return None for a directory with no manifest."""
    assert read_checkpoint(tmp_path) is None


@pytest.mark.unit
def test_other_namespace_object_is_not_found(populated):
    """Treat an object from another namespace as not found."""
    identity, assets, obj = populated
    with pytest.raises(NotFoundError):
        create_checkpoint(identity, assets, "other-tenant", obj.object_id, actor="olivia.nguyen")


@pytest.mark.unit
def test_actor_is_required(populated):
    """Require a named actor."""
    identity, assets, obj = populated
    with pytest.raises(CheckpointError):
        create_checkpoint(identity, assets, NS, obj.object_id, actor=" ")


@pytest.mark.unit
def test_checkpoint_blocks_concurrent_asset_writes(populated):
    """Hold the asset lock during capture so a concurrent write lands before or after, never between."""
    identity, assets, obj = populated
    results = {}
    with identity.read_lock(), assets.read_lock():
        writer = threading.Thread(
            target=lambda: results.setdefault(
                "asset",
                assets.create_asset(NS, AssetSpec(AssetType.DESIGN, "Racing", object_id=obj.object_id), "racer"),
            )
        )
        writer.start()
        writer.join(timeout=0.2)
        blocked = writer.is_alive()
        cp = create_checkpoint(identity, assets, NS, obj.object_id, actor="olivia.nguyen")
    writer.join(timeout=5)
    assert blocked
    assert cp.receipt["counts"]["assets"] == 2
    assert "asset" in results
