"""Tests for staged restore, approved mutation, failure atomicity and rollback (issue #1374, phases 3-5)."""

import json
import tempfile
from pathlib import Path

import pytest

from modules.insight_ledger.ledger_core import InsightLedger
from src.collab.continuity import (
    AssetChange,
    AssetEvent,
    AssetSpec,
    AssetType,
    ContinuityAssetRegistry,
    ContinuityIdentityRegistry,
    ObjectKind,
)
from src.collab.continuity.checkpoint import create_checkpoint, write_checkpoint
from src.collab.continuity.identity import NotFoundError
from src.collab.continuity.restore import (
    RestoreApproval,
    RestoreError,
    RestoreJournal,
    RestoreStatus,
    accept_baseline,
    apply_restore,
    rollback_restore,
    stage_restore,
)

NS = "aurora-project"
ACTOR = "olivia.nguyen"


class _Env:
    """Source registries holding a checkpointed object, and an empty target."""

    def __init__(self, tmpdir):
        """Build the source state, write a checkpoint, and open an empty target."""
        self.source_ledger = InsightLedger(storage_path=f"{tmpdir}/src", auto_checkpoint=0)
        self.source = (ContinuityIdentityRegistry(), ContinuityAssetRegistry(self.source_ledger))
        identity, assets = self.source
        self.obj = identity.create_object(NS, ObjectKind.THREAD, "Continuity thread")
        identity.register_alias(NS, self.obj.object_id, "orion-thread", "Orion thread")
        identity.rename_alias(NS, "orion-thread", "orion-thread-2", "Orion thread")
        self.asset = assets.create_asset(NS, AssetSpec(AssetType.DESIGN, "Restore order", self.obj.object_id), ACTOR)
        self.package = Path(tmpdir) / "cp"
        write_checkpoint(create_checkpoint(identity, assets, NS, self.obj.object_id, ACTOR), self.package)
        self.target = (
            ContinuityIdentityRegistry(),
            ContinuityAssetRegistry(InsightLedger(storage_path=f"{tmpdir}/dst", auto_checkpoint=0)),
        )
        self.journal = RestoreJournal()

    def stage(self, registries=None):
        """Stage the package against the target (or the given registries)."""
        identity, assets = registries or self.target
        return stage_restore(identity, assets, NS, self.package)

    def apply(self, stage, registries=None):
        """Apply a staged plan with a matching approval."""
        identity, assets = registries or self.target
        approval = RestoreApproval(stage.stage_id, stage.plan_sha256, "travis")
        return apply_restore(identity, assets, self.journal, stage, approval)


@pytest.fixture
def env(monkeypatch):
    """Return a fresh restore environment."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("AURORA_LEDGER_PATH", tmpdir)
        yield _Env(tmpdir)


def _ids(report, bucket):
    """Return the artifact names in one report bucket."""
    return sorted(i["artifact"] for i in report[bucket])


@pytest.mark.unit
def test_stage_reports_additions_without_mutating(env):
    """List every record as an addition on an empty target and write nothing."""
    stage = env.stage()
    assert _ids(stage.report, "additions") == ["aliases", "aliases", "assets", "object"]
    assert stage.report["mutations_performed"] == 0
    with pytest.raises(NotFoundError):
        env.target[0].get_object(NS, env.obj.object_id)


@pytest.mark.unit
def test_apply_requires_matching_approval(env):
    """Refuse an approval for another stage or plan."""
    stage = env.stage()
    identity, assets = env.target
    with pytest.raises(RestoreError):
        apply_restore(identity, assets, env.journal, stage, RestoreApproval("other", stage.plan_sha256, "travis"))
    with pytest.raises(RestoreError):
        apply_restore(identity, assets, env.journal, stage, RestoreApproval(stage.stage_id, "0" * 64, "travis"))


@pytest.mark.unit
def test_apply_restores_state_and_emits_receipt_with_diff(env):
    """Reproduce the source state in the target and describe the change."""
    receipt = env.apply(env.stage())
    identity, assets = env.target
    assert identity.resolve(NS, "orion-thread").via_previous_alias
    assert assets.get(NS, env.asset.asset_id).to_dict() == env.asset.to_dict()
    assert receipt["state_sha256_before"] is None
    src_cp = create_checkpoint(*env.source, NS, env.obj.object_id, ACTOR)
    assert receipt["state_sha256_after"] == src_cp.receipt["state_sha256"]
    assert receipt["manifest_diff"]["assets"]["added"] == [env.asset.asset_id]
    assert len(receipt["manifest_diff"]["aliases"]["added"]) == 2


@pytest.mark.unit
def test_restored_projection_survives_ledger_rebuild(env):
    """Rebuild the asset projection from the ledger and keep the restored record."""
    env.apply(env.stage())
    assets = env.target[1]
    assets.rebuild()
    assert assets.get(NS, env.asset.asset_id).title == "Restore order"


@pytest.mark.unit
def test_restaging_after_restore_is_all_unchanged(env):
    """Report everything unchanged once the restore landed."""
    env.apply(env.stage())
    report = env.stage().report
    assert not report["additions"]
    assert not report["conflicts"]
    assert len(report["unchanged"]) == 4


@pytest.mark.unit
def test_newer_current_asset_is_superseded_not_overwritten(env):
    """Keep a newer current revision and report the checkpoint copy as superseded."""
    assets = env.source[1]
    assets.record_event(NS, env.asset.asset_id, AssetChange(AssetEvent.PROPOSED, 1), ACTOR)
    report = env.stage(env.source).report
    assert _ids(report, "superseded") == ["assets"]
    assert not report["conflicts"]


@pytest.mark.unit
def test_alias_label_taken_is_a_conflict_and_blocks_apply(env):
    """Block the restore when another object already holds an alias label."""
    identity, _ = env.target
    other = identity.create_object(NS, ObjectKind.THREAD, "Squatter")
    identity.register_alias(NS, other.object_id, "orion-thread-2", "Squatter")
    stage = env.stage()
    assert _ids(stage.report, "conflicts") == ["aliases"]
    with pytest.raises(RestoreError):
        env.apply(stage)


@pytest.mark.unit
def test_state_change_after_staging_is_refused(env):
    """Refuse to apply a plan when the target changed after staging."""
    stage = env.stage()
    identity, _ = env.target
    identity.create_object(NS, ObjectKind.THREAD, "Late writer")
    other = identity.create_object(NS, ObjectKind.THREAD, "Alias taker")
    identity.register_alias(NS, other.object_id, "orion-thread", "Alias taker")
    with pytest.raises(RestoreError):
        env.apply(stage)


@pytest.mark.unit
def test_failed_restore_leaves_prior_state_intact(env, monkeypatch):
    """Undo identity rows when an asset write fails part-way."""
    stage = env.stage()
    identity, assets = env.target

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(assets, "restore_record", boom)
    with pytest.raises(RestoreError):
        env.apply(stage)
    with pytest.raises(NotFoundError):
        identity.get_object(NS, env.obj.object_id)
    assert identity.alias_holder(NS, "orion-thread") is None
    assert not env.journal.entries


@pytest.mark.unit
def test_rollback_withdraws_exactly_the_restore(env):
    """Remove only what the restore added and record it in the receipt."""
    receipt = env.apply(env.stage())
    identity, assets = env.target
    keeper = identity.create_object(NS, ObjectKind.THREAD, "Written after restore")
    back = rollback_restore(identity, assets, env.journal, receipt["restore_id"], ACTOR)
    assert back["state_sha256_after"] is None
    assert env.journal.status(receipt["restore_id"]) is RestoreStatus.ROLLED_BACK
    with pytest.raises(NotFoundError):
        identity.get_object(NS, env.obj.object_id)
    assert identity.get_object(NS, keeper.object_id).title == "Written after restore"
    assert not assets.list_assets(NS)
    assets.rebuild()
    assert not assets.list_assets(NS)


@pytest.mark.unit
def test_accepted_baseline_blocks_rollback(env):
    """Refuse rollback once the restored state is accepted as the new baseline."""
    receipt = env.apply(env.stage())
    identity, assets = env.target
    accepted = accept_baseline(identity, assets, env.journal, receipt["restore_id"], "travis")
    assert accepted["status"] == "accepted"
    with pytest.raises(RestoreError):
        rollback_restore(identity, assets, env.journal, receipt["restore_id"], ACTOR)


@pytest.mark.unit
def test_wrong_namespace_and_tampered_package_are_rejected(env):
    """Refuse a package staged into another namespace or with an edited artifact."""
    identity, assets = env.target
    with pytest.raises(RestoreError):
        stage_restore(identity, assets, "other-tenant", env.package)
    (env.package / "assets.json").write_text("[]\n", encoding="utf-8")
    with pytest.raises(RestoreError):
        env.stage()


@pytest.mark.unit
def test_receipts_record_no_paths(env):
    """Keep file system paths out of apply receipts."""
    receipt = env.apply(env.stage())
    assert str(env.package) not in json.dumps(receipt)


def test_package_paths_cannot_escape_the_package_directory(tmp_path):
    """A manifest path that climbs out of the package is refused."""
    from src.collab.continuity.restore import _contained

    package = tmp_path / "pkg"
    package.mkdir()
    with pytest.raises(RestoreError):
        _contained(package, "../outside.json")


@pytest.mark.unit
def test_journal_save_failure_undoes_the_restore(env, monkeypatch):
    """An apply whose journal cannot be persisted leaves no unjournaled additions behind."""
    stage = env.stage()
    identity, _ = env.target

    real_save = env.journal.save
    failing = {"on": True}

    def flaky_save():
        if failing["on"]:
            raise OSError("disk full")
        real_save()

    monkeypatch.setattr(env.journal, "save", flaky_save)
    with pytest.raises(RestoreError):
        env.apply(stage)
    with pytest.raises(NotFoundError):
        identity.get_object(NS, env.obj.object_id)
    assert not env.journal.entries
    failing["on"] = False
    restaged = env.stage()
    assert restaged.report["additions"]
