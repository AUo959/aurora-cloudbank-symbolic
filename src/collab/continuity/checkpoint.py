"""Read-consistent continuity checkpoints with evidence receipts (issue #1374, phase 2).

A checkpoint captures one continuity object, its full alias history and its
asset records while both registries are locked, so no write can land between
the reads. The result is an ordinary continuity package (manifest v0.1 plus
JSON artifacts) that the phase 1 validator accepts, and a receipt that records
digests and counts. Creating a checkpoint performs no mutation.

A checkpoint does not freeze model memory (LOCKMEM in older notes); it only
records registry state at one moment.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .assets import ContinuityAssetRegistry
from .identity import ContinuityIdentityRegistry
from .ids import new_object_id, require_namespace, require_object_id, utc_now
from .package import MANIFEST_VERSION, POLICY_DOCUMENT, canonical_digest, summarize, validate_manifest

CHECKPOINT_FORMAT = "aurora.continuity_checkpoint/0.1"
RECEIPT_TYPE = "aurora.continuity_checkpoint.receipt/0.1"
PROVENANCE_SOURCE = "src/collab/continuity"
MANIFEST_FILE = "manifest.json"
RECEIPT_FILE = "receipt.json"

# (artifact_id, role, file name, dependencies), in restore order.
ARTIFACT_LAYOUT = (
    ("object", "canonical_snapshot", "object.json", ()),
    ("aliases", "canonical_snapshot", "aliases.json", ("object",)),
    ("assets", "asset_ledger_extract", "assets.json", ("object",)),
)


class CheckpointError(ValueError):
    """Raised when a checkpoint cannot be created or written."""


@dataclass(frozen=True)
class Checkpoint:
    """A captured checkpoint: package manifest, artifact bytes and evidence receipt."""

    checkpoint_id: str
    manifest: Dict[str, Any]
    receipt: Dict[str, Any]
    files: Dict[str, bytes] = field(default_factory=dict)


def encode_artifact(data: Any) -> bytes:
    """Serialize artifact content deterministically (sorted keys, two-space indent, trailing newline)."""
    return (json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def capture_state(
    identity: ContinuityIdentityRegistry, assets: ContinuityAssetRegistry, namespace: str, object_id: str
) -> Dict[str, Any]:
    """Read the object, its aliases and its assets under both registry locks."""
    require_namespace(namespace)
    require_object_id(object_id)
    with identity.read_lock(), assets.read_lock():
        obj = identity.get_object(namespace, object_id)
        aliases = identity.alias_history(namespace, object_id)
        records = assets.list_assets(namespace, object_id=object_id)
        events_seen = assets.event_count
    return {
        "object": obj.to_dict(),
        "aliases": [a.to_dict() for a in aliases],
        "assets": sorted((r.to_dict() for r in records), key=lambda r: r["asset_id"]),
        "ledger_events_seen": events_seen,
    }


def _artifact_entry(artifact_id: str, role: str, name: str, deps: tuple, blob: bytes, captured_at: str) -> dict:
    """Return the manifest entry for one included JSON artifact."""
    entry = {
        "artifact_id": artifact_id,
        "role": role,
        "path": name,
        "media_type": "application/json",
        "inclusion_state": "included",
        "sha256": hashlib.sha256(blob).hexdigest(),
        "executable": False,
        "provenance": {"source": PROVENANCE_SOURCE, "format_version": CHECKPOINT_FORMAT, "captured_at": captured_at},
    }
    if deps:
        entry["depends_on"] = list(deps)
    return entry


def _manifest(checkpoint_id: str, state: Mapping[str, Any], files: Mapping[str, bytes], actor: str, at: str) -> dict:
    """Build the continuity package manifest that describes the checkpoint files."""
    obj = state["object"]
    artifacts = [_artifact_entry(aid, role, name, deps, files[name], at) for aid, role, name, deps in ARTIFACT_LAYOUT]
    return {
        "manifest_version": MANIFEST_VERSION,
        "export_id": checkpoint_id,
        "object_id": obj["object_id"],
        "namespace": obj["namespace"],
        "created_by": actor,
        "created_at": at,
        "policy_version": {"document": POLICY_DOCUMENT, "revision": "v1"},
        "classification": {"canon_status": "historical_state", "layer": "L3"},
        "canonical_snapshot_refs": ["object", "aliases"],
        "artifacts": artifacts,
        "restore_order": [aid for aid, _, _, _ in ARTIFACT_LAYOUT],
        "known_limitations": [
            "Covers one continuity object, its alias history and its asset records; child objects are separate.",
            "Asset records are the projected current state, not the full ledger event history.",
        ],
        "compatibility": {"minimum_reader_version": CHECKPOINT_FORMAT},
        "policy_dimensions": {
            "integrity_status": {"status": "unverified"},
            "signature_status": {"status": "unsigned"},
            "authorization_status": {"status": "absent"},
        },
    }


def _receipt(checkpoint_id: str, manifest: Mapping[str, Any], state: Mapping[str, Any], report) -> dict:
    """Build the evidence receipt for a checkpoint (no file system paths are recorded)."""
    return {
        "receipt_type": RECEIPT_TYPE,
        "checkpoint_id": checkpoint_id,
        "checkpoint_format": CHECKPOINT_FORMAT,
        "namespace": manifest["namespace"],
        "object_id": manifest["object_id"],
        "created_by": manifest["created_by"],
        "created_at": manifest["created_at"],
        "manifest_sha256": canonical_digest(manifest),
        "state_sha256": canonical_digest({k: state[k] for k in ("object", "aliases", "assets")}),
        "artifact_sha256": {a["artifact_id"]: a["sha256"] for a in manifest["artifacts"]},
        "counts": {"aliases": len(state["aliases"]), "assets": len(state["assets"])},
        "ledger_events_seen": state["ledger_events_seen"],
        "validation": summarize(report),
        "mutations_performed": 0,
    }


def create_checkpoint(
    identity: ContinuityIdentityRegistry,
    assets: ContinuityAssetRegistry,
    namespace: str,
    object_id: str,
    actor: str,
) -> Checkpoint:
    """Capture a read-consistent checkpoint and return it with a validated manifest and receipt."""
    if not isinstance(actor, str) or not actor.strip():
        raise CheckpointError("actor is required")
    state = capture_state(identity, assets, namespace, object_id)
    checkpoint_id = new_object_id()
    at = utc_now().isoformat()
    files = {name: encode_artifact(state[aid]) for aid, _, name, _ in ARTIFACT_LAYOUT}
    manifest = _manifest(checkpoint_id, state, files, actor.strip(), at)
    report = validate_manifest(manifest)
    if not report.passed:
        codes = sorted({f.code for f in report.findings if f.severity == "error"})
        raise CheckpointError(f"checkpoint manifest failed validation: {', '.join(codes)}")
    return Checkpoint(checkpoint_id, manifest, _receipt(checkpoint_id, manifest, state, report), files)


def write_checkpoint(checkpoint: Checkpoint, directory: Path) -> List[str]:
    """Write manifest, receipt and artifacts into a new or empty directory; return the written names."""
    target = Path(directory)
    if target.exists() and any(target.iterdir()):
        raise CheckpointError("checkpoint directory must be new or empty")
    target.mkdir(parents=True, exist_ok=True)
    written = []
    for name, blob in checkpoint.files.items():
        (target / name).write_bytes(blob)
        written.append(name)
    for name, data in ((MANIFEST_FILE, checkpoint.manifest), (RECEIPT_FILE, checkpoint.receipt)):
        (target / name).write_bytes(encode_artifact(data))
        written.append(name)
    return written


def read_checkpoint(directory: Path) -> Optional[Dict[str, Any]]:
    """Load a written checkpoint's manifest and verify its files; return None if the manifest is absent."""
    root = Path(directory)
    manifest_path = root / MANIFEST_FILE
    if not manifest_path.is_file():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    report = validate_manifest(manifest, root)
    return {"manifest": manifest, "report": report}
