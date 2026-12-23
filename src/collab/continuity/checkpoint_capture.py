"""Capture the checkpoint that a LOCKMEM request asked for (issue #1373, phase 7).

``LOCKMEM`` records a checkpoint request: an object's assets (ID, revision,
disposition) at one ledger position, with a digest. Capturing the request takes
a read-consistent checkpoint of the object now (``create_checkpoint``) and
accepts it only when the object's assets are still exactly the ones the request
listed. If any asset was added, removed, revised or re-dispositioned since, the
capture is refused and nothing is written: the request then describes a state
that no longer exists, and a new ``LOCKMEM`` request is the way forward.

The ledger position may move between request and capture because of other
objects' events; both positions are recorded in the receipt so the gap is visible.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping

from .checkpoint import Checkpoint, CheckpointError, create_checkpoint
from .command_store import snapshot_digest
from .identity import RegistryError
from .ids import IdentifierError

RECEIPT_TYPE = "aurora.continuity_checkpoint_capture.receipt/0.1"


class CaptureError(ValueError):
    """The request cannot be captured: the object is gone or its assets changed since the request."""


def captured_assets(checkpoint: Checkpoint) -> List[Dict[str, Any]]:
    """Return the checkpoint's assets in the request's snapshot form (ID, revision, disposition), sorted by ID."""
    records = json.loads(checkpoint.files["assets.json"].decode("utf-8"))
    listed = ({"asset_id": r["asset_id"], "revision": r["revision"], "disposition": r["disposition"]} for r in records)
    return sorted(listed, key=lambda a: a["asset_id"])


def _capture_receipt(checkpoint: Checkpoint, request: Mapping[str, Any], actor: str) -> Dict[str, Any]:
    """Extend the checkpoint receipt with the request it fulfils and both ledger positions."""
    return {
        **checkpoint.receipt,
        "capture_receipt_type": RECEIPT_TYPE,
        "checkpoint_request_id": request["checkpoint_request_id"],
        "requested_by": request["requested_by"],
        "requested_at": request["requested_at"],
        "captured_by": actor,
        "requested_snapshot_digest": request["snapshot_digest"],
        "ledger_position_at_request": request["snapshot"]["ledger_position"],
        "assets_match_request": True,
    }


def capture_request(identity: Any, assets: Any, namespace: str, request: Mapping[str, Any], actor: str) -> Checkpoint:
    """Return a checkpoint of the requested object whose assets match the request; raise CaptureError otherwise."""
    if snapshot_digest(request["snapshot"]) != request["snapshot_digest"]:
        raise CaptureError("checkpoint request snapshot does not match its digest")
    try:
        checkpoint = create_checkpoint(identity, assets, namespace, request["object_id"], actor)
    except (CheckpointError, RegistryError, IdentifierError) as exc:
        raise CaptureError(f"cannot capture the requested object: {type(exc).__name__}") from exc
    if captured_assets(checkpoint) != request["snapshot"]["assets"]:
        raise CaptureError("the object's assets changed since the checkpoint request")
    receipt = _capture_receipt(checkpoint, request, actor)
    return Checkpoint(checkpoint.checkpoint_id, checkpoint.manifest, receipt, dict(checkpoint.files))
