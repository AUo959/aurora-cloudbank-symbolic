"""Export packages built from recorded export requests (issue #1373, phase 6).

An export request (``EXPORTTHREAD`` or ``T1``) names one stored checkpoint, the
manifest digest its copy decision was bound to, and that decision. Packaging copies
the checkpoint's artifacts unchanged into a new continuity package whose export ID
is the request ID. The source manifest must still hash to the recorded digest, every
artifact checksum must verify, and the new manifest must pass the phase 1 validator.

The package is written to disk and described by a receipt; it is not signed, sent or
published, and no live record changes. Integrity is reported as verified because the
checksums were checked when it was built; signature status stays ``unsigned``.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Dict, Mapping

from .checkpoint import Checkpoint
from .ids import utc_now
from .package import canonical_digest, safe_child, summarize, validate_manifest

RECEIPT_TYPE = "aurora.continuity_export_package.receipt/0.1"


class ExportPackageError(ValueError):
    """Raised when an export request cannot be packaged."""


def _source_files(manifest: Mapping[str, Any], root: Path) -> Dict[str, bytes]:
    """Read every included artifact named by the source manifest."""
    files: Dict[str, bytes] = {}
    for artifact in manifest.get("artifacts", []):
        if artifact.get("inclusion_state") != "included":
            continue
        target = safe_child(root, str(artifact.get("path", "")))
        if target is None or not target.is_file():
            raise ExportPackageError("source artifact missing")
        files[str(artifact["path"])] = target.read_bytes()
    return files


def _export_manifest(source: Mapping[str, Any], request: Mapping[str, Any], actor: str, at: str) -> Dict[str, Any]:
    """Return the package manifest: the source manifest under the request's export ID."""
    manifest = copy.deepcopy(dict(source))
    manifest["export_id"] = request["export_request_id"]
    manifest["created_by"] = actor
    manifest["created_at"] = at
    manifest["source_checkpoint_id"] = request["checkpoint_id"]
    manifest["known_limitations"] = list(source.get("known_limitations", [])) + [
        "Export package copied unchanged from one checkpoint; unsigned and not sent anywhere."
    ]
    dimensions = dict(source.get("policy_dimensions", {}))
    dimensions["integrity_status"] = {
        "status": "verified",
        "evidence": {"digest_algorithm": "sha256", "digest": request["manifest_digest"], "checked_at": at},
    }
    manifest["policy_dimensions"] = dimensions
    return manifest


def build_export_package(
    source: Mapping[str, Any], root: Path, request: Mapping[str, Any], decision_id: str, actor: str
) -> Checkpoint:
    """Package a checkpoint for one export request; raise ExportPackageError if anything fails to verify."""
    if canonical_digest(source) != request.get("manifest_digest"):
        raise ExportPackageError("checkpoint manifest changed since the export request")
    if source.get("object_id") != request.get("object_id"):
        raise ExportPackageError("checkpoint does not capture the requested object")
    if not validate_manifest(source, root).passed:
        raise ExportPackageError("source checkpoint failed validation")
    files = _source_files(source, root)
    at = utc_now().isoformat()
    manifest = _export_manifest(source, request, actor, at)
    report = validate_manifest(manifest, root)
    if not report.passed:
        raise ExportPackageError("export manifest failed validation")
    receipt = {
        "receipt_type": RECEIPT_TYPE,
        "export_request_id": request["export_request_id"],
        "checkpoint_id": request["checkpoint_id"],
        "object_id": manifest["object_id"],
        "namespace": manifest["namespace"],
        "scope": request.get("scope", ""),
        "created_by": actor,
        "created_at": at,
        "source_manifest_sha256": request["manifest_digest"],
        "manifest_sha256": canonical_digest(manifest),
        "artifact_sha256": {a["artifact_id"]: a["sha256"] for a in manifest["artifacts"]},
        "decision_id": decision_id,
        "validation": summarize(report),
        "signed": False,
        "sent": False,
        "mutations_performed": 0,
    }
    return Checkpoint(request["export_request_id"], manifest, receipt, files)
