"""Staged restore, approved mutation, failure atomicity and rollback (issue #1374, phases 3 to 5).

Restoring a checkpoint happens in three steps, and only the last one mutates:

1. ``stage_restore`` validates the package (schema, checksums, namespace) and
   reconciles it against current state. The report lists additions, conflicts,
   records the current state has moved past (superseded), unchanged records and
   unresolved references, and carries a plan digest. Nothing is written.
2. ``apply_restore`` needs an approval naming the stage ID and plan digest. It
   refuses when the plan has conflicts or unresolved references, or when state
   changed since staging. It only adds records that are missing: it never
   overwrites, so imported content is never silently merged. Identity rows go
   in one SQLite transaction; assets are reinstated as ``asset.restored`` ledger
   events. If any step fails, the steps already taken are undone and the prior
   state is left intact.
3. ``rollback_restore`` withdraws exactly what a restore added, until
   ``accept_baseline`` accepts the restored state; after that, rollback is
   refused. The asset ledger stays append-only: rollback appends
   ``asset.restore_reverted`` events rather than deleting history.

Every apply, rollback and acceptance returns an audit receipt with a manifest
diff (what was added or withdrawn per artifact) and before/after state digests.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .assets import AssetNotFoundError, AssetRecord, ContinuityAssetRegistry, record_from_dict
from .checkpoint import ARTIFACT_LAYOUT, CHECKPOINT_FORMAT, MANIFEST_FILE, capture_state
from .identity import ContinuityIdentityRegistry, NotFoundError, alias_from_dict, object_from_dict
from .ids import new_object_id, require_namespace, utc_now
from .package import canonical_digest, validate_manifest

RESTORE_RECEIPT = "aurora.continuity_restore.receipt/0.1"
MISSING = "missing from current state"
JOURNAL_FORMAT = "aurora.continuity_restore.journal/0.1"


class RestoreError(ValueError):
    """Raised when a package cannot be staged, applied, rolled back or accepted."""


class RestoreStatus(str, Enum):
    """Lifecycle of an applied restore."""

    APPLIED = "applied"
    ROLLED_BACK = "rolled_back"
    ACCEPTED = "accepted"


@dataclass(frozen=True)
class StagedRestore:
    """A validated, reconciled package awaiting approval. Holds no registry references."""

    stage_id: str
    checkpoint_id: str
    namespace: str
    object_id: str
    package: Dict[str, Any]
    report: Dict[str, Any]
    plan_sha256: str


@dataclass(frozen=True)
class RestoreApproval:
    """An explicit approval for one staged plan."""

    stage_id: str
    plan_sha256: str
    approved_by: str
    note: str = ""


@dataclass
class _JournalEntry:
    """What one restore added, so it can be rolled back exactly."""

    restore_id: str
    namespace: str
    object_id: str
    added: Dict[str, List[str]]
    status: RestoreStatus = RestoreStatus.APPLIED


@dataclass
class RestoreJournal:
    """Record of applied restores and their rollback eligibility; persisted to JSON when path is set."""

    path: Optional[Path] = None
    entries: Dict[str, _JournalEntry] = field(default_factory=dict)
    lock: threading.RLock = field(default_factory=threading.RLock)

    def __post_init__(self) -> None:
        """Load persisted entries, if any."""
        if self.path is not None and Path(self.path).is_file():
            data = json.loads(Path(self.path).read_text(encoding="utf-8"))
            for item in data.get("entries", []):
                entry = _JournalEntry(
                    item["restore_id"],
                    item["namespace"],
                    item["object_id"],
                    item["added"],
                    RestoreStatus(item["status"]),
                )
                self.entries[entry.restore_id] = entry

    def save(self) -> None:
        """Write the journal atomically (temp file, then rename) when a path is set."""
        if self.path is None:
            return
        target = Path(self.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        items = [
            {
                "restore_id": e.restore_id,
                "namespace": e.namespace,
                "object_id": e.object_id,
                "added": e.added,
                "status": e.status.value,
            }
            for e in self.entries.values()
        ]
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(json.dumps({"format": JOURNAL_FORMAT, "entries": items}, indent=2) + "\n", encoding="utf-8")
        tmp.replace(target)

    def status(self, restore_id: str) -> RestoreStatus:
        """Return the status of a restore."""
        return self.entry(restore_id).status

    def entry(self, restore_id: str) -> _JournalEntry:
        """Return a journal entry or raise RestoreError."""
        entry = self.entries.get(restore_id)
        if entry is None:
            raise RestoreError(f"unknown restore {restore_id}")
        return entry


# -- loading -----------------------------------------------------------------------


def _contained(root: Path, relative: str) -> Path:
    """Return a path inside the package root, or raise RestoreError for one that escapes it."""
    base = os.path.realpath(root)
    candidate = os.path.realpath(os.path.join(base, relative))
    if not candidate.startswith(base + os.sep):
        raise RestoreError("package path escapes the package directory")
    return Path(candidate)


def _read_valid_manifest(root: Path) -> Dict[str, Any]:
    """Read the manifest and verify schema and checksums, or raise RestoreError."""
    manifest_path = _contained(root, MANIFEST_FILE)
    if not manifest_path.is_file():
        raise RestoreError("package has no manifest")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    report = validate_manifest(manifest, root)
    if not report.passed:
        codes = sorted({f.code for f in report.findings if f.severity == "error"})
        raise RestoreError(f"package failed validation: {', '.join(codes)}")
    return manifest


def _check_scope(manifest: Mapping[str, Any], namespace: str) -> None:
    """Require the target namespace and the checkpoint reader version."""
    if manifest.get("namespace") != namespace:
        raise RestoreError("package namespace does not match the target namespace")
    if (manifest.get("compatibility") or {}).get("minimum_reader_version") != CHECKPOINT_FORMAT:
        raise RestoreError(f"package is not a {CHECKPOINT_FORMAT} checkpoint")


def load_package(directory: Path, namespace: str) -> Dict[str, Any]:
    """Validate a checkpoint package on disk and return its parsed artifacts."""
    require_namespace(namespace)
    root = Path(directory)
    manifest = _read_valid_manifest(root)
    _check_scope(manifest, namespace)
    paths = {a["artifact_id"]: a["path"] for a in manifest["artifacts"]}
    content = {
        aid: json.loads(_contained(root, paths[aid]).read_text(encoding="utf-8")) for aid, _, _, _ in ARTIFACT_LAYOUT
    }
    content["checkpoint_id"] = manifest["export_id"]
    # The revision a policy decision names (policy_api uses the same digest), so apply can bind the two.
    content["manifest_sha256"] = canonical_digest(manifest)
    return content


# -- reconciliation ----------------------------------------------------------------


def _item(artifact: str, record_id: str, reason: str) -> Dict[str, str]:
    """Return one reconciliation line."""
    return {"artifact": artifact, "id": record_id, "reason": reason}


def _new_report() -> Dict[str, List[Dict[str, str]]]:
    """Return an empty reconciliation report."""
    return {"additions": [], "conflicts": [], "superseded": [], "unchanged": [], "unresolved_references": []}


def _reconcile_object(identity: ContinuityIdentityRegistry, ns: str, obj: Mapping[str, Any], report: dict) -> bool:
    """Classify the checkpointed object; return True when it already exists."""
    try:
        current = identity.get_object(ns, obj["object_id"]).to_dict()
    except NotFoundError:
        report["additions"].append(_item("object", obj["object_id"], MISSING))
        parent = obj.get("parent_id")
        if parent and not _object_exists(identity, ns, parent):
            report["unresolved_references"].append(_item("object", obj["object_id"], f"parent {parent} missing"))
        return False
    bucket = "unchanged" if current == dict(obj) else "conflicts"
    report[bucket].append(_item("object", obj["object_id"], "identical" if bucket == "unchanged" else "differs"))
    return True


def _object_exists(identity: ContinuityIdentityRegistry, ns: str, object_id: str) -> bool:
    """Return True when the object is visible in the namespace."""
    try:
        identity.get_object(ns, object_id)
    except NotFoundError:
        return False
    return True


def _reconcile_alias(
    identity: ContinuityIdentityRegistry, ns: str, alias: Mapping[str, Any], current: Dict[str, dict], report: dict
) -> None:
    """Classify one checkpointed alias against the current alias table."""
    alias_id = alias["alias_id"]
    if alias_id in current:
        same = current[alias_id] == dict(alias)
        report["unchanged" if same else "superseded"].append(
            _item("aliases", alias_id, "identical" if same else "current state has moved on")
        )
        return
    holder = identity.alias_holder(ns, alias["alias"])
    if holder is not None:
        report["conflicts"].append(_item("aliases", alias_id, f"label {alias['alias']} held by {holder}"))
    else:
        report["additions"].append(_item("aliases", alias_id, MISSING))


def _reconcile_asset(assets: ContinuityAssetRegistry, ns: str, record: Mapping[str, Any], report: dict) -> None:
    """Classify one checkpointed asset by revision against the projection."""
    asset_id = record["asset_id"]
    try:
        current = assets.get(ns, asset_id).to_dict()
    except AssetNotFoundError:
        report["additions"].append(_item("assets", asset_id, MISSING))
        return
    if current == dict(record):
        report["unchanged"].append(_item("assets", asset_id, "identical"))
    elif current["revision"] > record["revision"]:
        report["superseded"].append(_item("assets", asset_id, "current revision is newer; kept"))
    else:
        report["conflicts"].append(_item("assets", asset_id, "checkpoint differs at the same or a later revision"))


def reconcile(
    identity: ContinuityIdentityRegistry, assets: ContinuityAssetRegistry, ns: str, package: Mapping[str, Any]
) -> Dict[str, Any]:
    """Return the reconciliation report for a loaded package against current state (read-only)."""
    report = _new_report()
    obj = package["object"]
    exists = _reconcile_object(identity, ns, obj, report)
    current_aliases = {a.alias_id: a.to_dict() for a in identity.alias_history(ns, obj["object_id"])} if exists else {}
    for alias in package["aliases"]:
        _reconcile_alias(identity, ns, alias, current_aliases, report)
    for record in package["assets"]:
        _reconcile_asset(assets, ns, record, report)
    return report


def stage_restore(
    identity: ContinuityIdentityRegistry, assets: ContinuityAssetRegistry, namespace: str, directory: Path
) -> StagedRestore:
    """Validate and reconcile a checkpoint package without mutating anything."""
    package = load_package(directory, namespace)
    with identity.read_lock(), assets.read_lock():
        report = reconcile(identity, assets, namespace, package)
    plan_sha = canonical_digest({"package": package, "report": report})
    report = dict(report, mutations_performed=0, plan_sha256=plan_sha)
    return StagedRestore(
        stage_id=new_object_id(),
        checkpoint_id=package["checkpoint_id"],
        namespace=namespace,
        object_id=package["object"]["object_id"],
        package=package,
        report=report,
        plan_sha256=plan_sha,
    )


# -- mutation ----------------------------------------------------------------------


def _check_approval(stage: StagedRestore, approval: RestoreApproval) -> None:
    """Require an approval that names this stage and plan, and a plan with no blockers."""
    if not isinstance(approval.approved_by, str) or not approval.approved_by.strip():
        raise RestoreError("approval must name who approved it")
    if approval.stage_id != stage.stage_id or approval.plan_sha256 != stage.plan_sha256:
        raise RestoreError("approval does not match this staged plan")
    blockers = len(stage.report["conflicts"]) + len(stage.report["unresolved_references"])
    if blockers:
        raise RestoreError(f"plan has {blockers} conflict(s) or unresolved reference(s); resolve and re-stage")


def _additions(stage: StagedRestore) -> Tuple[list, list, List[AssetRecord]]:
    """Return the objects, aliases and assets the plan adds."""
    wanted = {(i["artifact"], i["id"]) for i in stage.report["additions"]}
    pkg = stage.package
    objects = [object_from_dict(pkg["object"])] if ("object", pkg["object"]["object_id"]) in wanted else []
    aliases = [alias_from_dict(a) for a in pkg["aliases"] if ("aliases", a["alias_id"]) in wanted]
    records = [record_from_dict(r) for r in pkg["assets"] if ("assets", r["asset_id"]) in wanted]
    return objects, aliases, records


def _state_digest(identity, assets, ns: str, object_id: str) -> Optional[str]:
    """Return the state digest for the object, or None when it does not exist."""
    try:
        state = capture_state(identity, assets, ns, object_id)
    except NotFoundError:
        return None
    return canonical_digest({k: state[k] for k in ("object", "aliases", "assets")})


def _receipt(action: str, entry: _JournalEntry, actor: str, before: Optional[str], after: Optional[str]) -> dict:
    """Return an audit receipt for one mutating action (no file system paths)."""
    return {
        "receipt_type": RESTORE_RECEIPT,
        "receipt_id": new_object_id(),
        "action": action,
        "restore_id": entry.restore_id,
        "namespace": entry.namespace,
        "object_id": entry.object_id,
        "actor": actor,
        "at": utc_now().isoformat(),
        "status": entry.status.value,
        "manifest_diff": {artifact: {"added": ids} for artifact, ids in entry.added.items()},
        "state_sha256_before": before,
        "state_sha256_after": after,
    }


def _write_additions(identity, assets, ns: str, adds: tuple, actor: str, restore_id: str) -> None:
    """Write identity rows in one transaction, then assets; undo everything if any step fails."""
    objects, aliases, records = adds
    try:
        identity.import_records(objects, aliases)
    except ValueError as exc:
        raise RestoreError("restore failed; prior state left intact") from exc
    written: List[str] = []
    try:
        for record in records:
            assets.restore_record(record, actor, restore_id)
            written.append(record.asset_id)
    except Exception as exc:
        _undo_additions(identity, assets, ns, (objects, aliases, written), actor, restore_id)
        raise RestoreError("restore failed; prior state left intact") from exc


def _undo_additions(identity, assets, ns: str, added: tuple, actor: str, restore_id: str) -> None:
    """Withdraw restored assets (by ID, newest first) and identity rows."""
    objects, aliases, asset_ids = added
    for asset_id in reversed(asset_ids):
        assets.revert_restored(ns, asset_id, actor, restore_id)
    identity.remove_records([o.object_id for o in objects], [a.alias_id for a in aliases])


def _persist_entry(identity, assets, journal: RestoreJournal, entry: _JournalEntry, adds: tuple, actor: str) -> None:
    """Record the journal entry durably; if that fails, undo the additions so no unjournaled restore remains."""
    journal.entries[entry.restore_id] = entry
    try:
        journal.save()
    except OSError as exc:
        journal.entries.pop(entry.restore_id, None)
        objects, aliases, records = adds
        _undo_additions(
            identity,
            assets,
            entry.namespace,
            (objects, aliases, [r.asset_id for r in records]),
            actor,
            entry.restore_id,
        )
        raise RestoreError("restore journal could not be saved; prior state left intact") from exc


def apply_restore(
    identity: ContinuityIdentityRegistry,
    assets: ContinuityAssetRegistry,
    journal: RestoreJournal,
    stage: StagedRestore,
    approval: RestoreApproval,
) -> Dict[str, Any]:
    """Apply an approved plan (additions only) and return its audit receipt."""
    _check_approval(stage, approval)
    ns, actor = stage.namespace, approval.approved_by.strip()
    with journal.lock, identity.read_lock(), assets.read_lock():
        fresh = canonical_digest({"package": stage.package, "report": reconcile(identity, assets, ns, stage.package)})
        if fresh != stage.plan_sha256:
            raise RestoreError("state changed since staging; re-stage the package")
        before = _state_digest(identity, assets, ns, stage.object_id)
        adds = _additions(stage)
        restore_id = new_object_id()
        _write_additions(identity, assets, ns, adds, actor, restore_id)
        entry = _JournalEntry(
            restore_id,
            ns,
            stage.object_id,
            {
                "object": [o.object_id for o in adds[0]],
                "aliases": [a.alias_id for a in adds[1]],
                "assets": [r.asset_id for r in adds[2]],
            },
        )
        _persist_entry(identity, assets, journal, entry, adds, actor)
        receipt = _receipt("apply", entry, actor, before, _state_digest(identity, assets, ns, stage.object_id))
    receipt["stage_id"] = stage.stage_id
    receipt["checkpoint_id"] = stage.checkpoint_id
    return receipt


def rollback_restore(
    identity: ContinuityIdentityRegistry,
    assets: ContinuityAssetRegistry,
    journal: RestoreJournal,
    restore_id: str,
    actor: str,
) -> Dict[str, Any]:
    """Withdraw exactly what a restore added; refused once its baseline was accepted."""
    with journal.lock, identity.read_lock(), assets.read_lock():
        entry = journal.entry(restore_id)
        if entry.status is not RestoreStatus.APPLIED:
            raise RestoreError(f"restore is {entry.status.value}; rollback is not available")
        before = _state_digest(identity, assets, entry.namespace, entry.object_id)
        for asset_id in reversed(entry.added["assets"]):
            assets.revert_restored(entry.namespace, asset_id, actor, restore_id)
        identity.remove_records(entry.added["object"], entry.added["aliases"])
        entry.status = RestoreStatus.ROLLED_BACK
        try:
            journal.save()
        except OSError as exc:
            raise RestoreError("rolled back, but the restore journal could not be saved") from exc
        after = _state_digest(identity, assets, entry.namespace, entry.object_id)
        return _receipt("rollback", entry, actor, before, after)


def accept_baseline(
    identity: ContinuityIdentityRegistry,
    assets: ContinuityAssetRegistry,
    journal: RestoreJournal,
    restore_id: str,
    actor: str,
) -> Dict[str, Any]:
    """Accept a restored state as the new baseline; rollback is refused afterwards."""
    with journal.lock:
        entry = journal.entry(restore_id)
        if entry.status is not RestoreStatus.APPLIED:
            raise RestoreError(f"restore is {entry.status.value}; only an applied restore can be accepted")
        entry.status = RestoreStatus.ACCEPTED
        try:
            journal.save()
        except OSError as exc:
            entry.status = RestoreStatus.APPLIED
            raise RestoreError("restore journal could not be saved; baseline not accepted") from exc
        digest = _state_digest(identity, assets, entry.namespace, entry.object_id)
        return _receipt("accept_baseline", entry, actor, digest, digest)
