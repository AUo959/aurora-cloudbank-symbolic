"""HTTP surface for continuity checkpoints and restores (issue #1374, phase 6).

Same guarantees as the identity and asset routes: every route needs a JWT;
every route here mutates or reveals tenant state, so all of them also need a
CSRF token and a role above observer. Namespaces are tenant-scoped.

Checkpoints are written only under the server's checkpoint directory and are
addressed by checkpoint ID, never by a caller-supplied path. Staged plans live
in process memory; the restore journal is persisted when
``AURORA_CONTINUITY_RESTORE_JOURNAL`` names a file. Applying a plan is the
explicit approval: the caller must repeat the stage ID and plan digest it was
shown.
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from src.middleware.fastapi_security import limiter
from src.security.oauth2 import User

from .api import (
    HANDLED_ERRORS,
    NAMESPACE_PATTERN,
    WRITE_RATE_LIMIT,
    get_asset_registry,
    get_identity_registry,
    http_error,
    require_write,
    tenant_namespace,
)
from .checkpoint import CheckpointError, create_checkpoint, write_checkpoint
from .ids import is_object_id
from .restore import (
    RestoreApproval,
    RestoreError,
    RestoreJournal,
    StagedRestore,
    accept_baseline,
    apply_restore,
    rollback_restore,
    stage_restore,
)

logger = logging.getLogger(__name__)

restore_router = APIRouter()
NOT_FOUND = "Not found"
ERROR_RESPONSES: Dict[int | str, Dict[str, Any]] = {
    403: {"description": "No current policy decision allows this restore"},
    404: {"description": "Unknown checkpoint, plan, or restore for this tenant"},
    409: {"description": "Package or plan rejected"},
    422: {"description": "Invalid identifier"},
}

CHECKPOINT_DIR_ENV = "AURORA_CONTINUITY_CHECKPOINT_DIR"
JOURNAL_ENV = "AURORA_CONTINUITY_RESTORE_JOURNAL"
DEFAULT_CHECKPOINT_DIR = "continuity_checkpoints"
MAX_STAGED = 100


class _State:
    """Process-wide restore state; tests may replace it with configure_restore_state."""

    checkpoint_root: Optional[Path] = None
    journal: Optional[RestoreJournal] = None
    staged: "OrderedDict[str, Tuple[str, StagedRestore]]" = OrderedDict()
    lock = threading.RLock()


def configure_restore_state(checkpoint_root: Path, journal: RestoreJournal) -> None:
    """Install the checkpoint directory and journal (for tests and embedding applications)."""
    _State.checkpoint_root = Path(checkpoint_root)
    _State.journal = journal
    _State.staged = OrderedDict()


def _checkpoint_root() -> Path:
    """Return the server-side checkpoint directory."""
    if _State.checkpoint_root is None:
        _State.checkpoint_root = Path(os.environ.get(CHECKPOINT_DIR_ENV, DEFAULT_CHECKPOINT_DIR))
    return _State.checkpoint_root


def _journal() -> RestoreJournal:
    """Return the restore journal, persisted when the environment names a file."""
    if _State.journal is None:
        path = os.environ.get(JOURNAL_ENV)
        _State.journal = RestoreJournal(path=Path(path) if path else None)
    return _State.journal


def _checkpoint_dir(ns: str, checkpoint_id: str) -> Path:
    """Return the directory for a tenant's checkpoint; the ID must be a UUIDv7."""
    if not is_object_id(checkpoint_id):
        raise HTTPException(status_code=422, detail="checkpoint_id must be a UUIDv7")
    # Directory names are digests, so no request text ever becomes a path component.
    key = hashlib.sha256(f"{ns}/{checkpoint_id}".encode("utf-8")).hexdigest()
    root = os.path.realpath(_checkpoint_root())
    candidate = os.path.realpath(os.path.join(root, key[:2], key))
    if not candidate.startswith(root + os.sep):
        raise HTTPException(status_code=422, detail="invalid checkpoint location")
    return Path(candidate)


checkpoint_dir = _checkpoint_dir


def _restore_error(exc: Exception) -> HTTPException:
    """Map restore and checkpoint errors to HTTP errors without echoing internal detail."""
    if isinstance(exc, (RestoreError, CheckpointError)):
        return HTTPException(status_code=409, detail=type(exc).__name__)
    return http_error(exc)


def _public_receipt(receipt: Dict[str, Any], namespace: str) -> Dict[str, Any]:
    """Return a receipt with the caller's namespace in place of the storage namespace."""
    out = dict(receipt)
    out["namespace"] = namespace
    return out


# -- request models ----------------------------------------------------------------


class CheckpointCreate(BaseModel):
    """Create a checkpoint of one continuity object."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)
    object_id: str = Field(min_length=36, max_length=36)


class RestoreStage(BaseModel):
    """Stage a restore from a stored checkpoint."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)
    checkpoint_id: str = Field(min_length=36, max_length=36)


class RestoreApply(BaseModel):
    """Approve and apply a staged plan."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)
    stage_id: str = Field(min_length=36, max_length=36)
    plan_sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    decision_id: str = Field(min_length=36, max_length=36)
    note: str = Field(default="", max_length=2000)


class RestoreAction(BaseModel):
    """Roll back or accept an applied restore."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)


# -- routes ------------------------------------------------------------------------


@restore_router.post("/checkpoints", status_code=201, responses=ERROR_RESPONSES)
@limiter.limit(WRITE_RATE_LIMIT)
async def create_checkpoint_route(payload: CheckpointCreate, request: Request, user: User = Depends(require_write)):
    """Create a read-consistent checkpoint and store it server-side."""
    ns = tenant_namespace(user, payload.namespace)
    try:
        cp = create_checkpoint(get_identity_registry(), get_asset_registry(), ns, payload.object_id, user.username)
        write_checkpoint(cp, _checkpoint_dir(ns, cp.checkpoint_id))
    except (CheckpointError, *HANDLED_ERRORS) as exc:
        raise _restore_error(exc) from exc
    logger.info("continuity checkpoint created")
    return {"checkpoint_id": cp.checkpoint_id, "receipt": _public_receipt(cp.receipt, payload.namespace)}


@restore_router.post("/restores/stage", status_code=201, responses=ERROR_RESPONSES)
@limiter.limit(WRITE_RATE_LIMIT)
async def stage_restore_route(payload: RestoreStage, request: Request, user: User = Depends(require_write)):
    """Validate and reconcile a stored checkpoint; nothing is written."""
    ns = tenant_namespace(user, payload.namespace)
    directory = _checkpoint_dir(ns, payload.checkpoint_id)
    if not directory.is_dir():
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    try:
        stage = stage_restore(get_identity_registry(), get_asset_registry(), ns, directory)
    except (RestoreError, *HANDLED_ERRORS) as exc:
        raise _restore_error(exc) from exc
    with _State.lock:
        _State.staged[stage.stage_id] = (ns, stage)
        while len(_State.staged) > MAX_STAGED:
            _State.staged.popitem(last=False)
    return {"stage_id": stage.stage_id, "plan_sha256": stage.plan_sha256, "report": stage.report}


def _staged_for(ns: str, stage_id: str) -> StagedRestore:
    """Return a staged plan owned by the tenant, or raise 404."""
    with _State.lock:
        owner, stage = _State.staged.get(stage_id, (None, None))
    if owner != ns or stage is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return stage


@restore_router.post("/restores/apply", status_code=201, responses=ERROR_RESPONSES)
@limiter.limit(WRITE_RATE_LIMIT)
async def apply_restore_route(payload: RestoreApply, request: Request, user: User = Depends(require_write)):
    """Apply a staged plan; the request is the approval, repeats the plan digest and names a policy decision.

    Restoring writes a package's content back into live records, so it is a ``copy`` under the continuity policy:
    the named decision is re-evaluated now (grant, consent, confirmation, integrity) and must still allow it.
    """
    from .policy_api import require_allowed
    from .policy_decision import Operation

    ns = tenant_namespace(user, payload.namespace)
    stage = _staged_for(ns, payload.stage_id)
    policy_decision, revision = require_allowed(
        ns, user.username, payload.namespace, payload.decision_id, Operation.COPY, stage.checkpoint_id
    )
    if revision != stage.package.get("manifest_sha256"):
        raise HTTPException(status_code=409, detail="Checkpoint changed since staging; stage it again")
    approval = RestoreApproval(payload.stage_id, payload.plan_sha256, user.username, payload.note)
    try:
        receipt = apply_restore(get_identity_registry(), get_asset_registry(), _journal(), stage, approval)
    except (RestoreError, *HANDLED_ERRORS) as exc:
        raise _restore_error(exc) from exc
    with _State.lock:
        _State.staged.pop(payload.stage_id, None)
    logger.info("continuity restore applied")
    return {**_public_receipt(receipt, payload.namespace), "policy_decision_id": policy_decision}


def _owned_restore(ns: str, restore_id: str) -> None:
    """Raise 404 unless the restore exists and belongs to the tenant."""
    journal = _journal()
    entry = journal.entries.get(restore_id)
    if entry is None or entry.namespace != ns:
        raise HTTPException(status_code=404, detail=NOT_FOUND)


@restore_router.post("/restores/{restore_id}/rollback", responses=ERROR_RESPONSES)
@limiter.limit(WRITE_RATE_LIMIT)
async def rollback_restore_route(
    restore_id: str, payload: RestoreAction, request: Request, user: User = Depends(require_write)
):
    """Withdraw exactly what a restore added, until its baseline is accepted."""
    ns = tenant_namespace(user, payload.namespace)
    _owned_restore(ns, restore_id)
    try:
        receipt = rollback_restore(get_identity_registry(), get_asset_registry(), _journal(), restore_id, user.username)
    except (RestoreError, *HANDLED_ERRORS) as exc:
        raise _restore_error(exc) from exc
    logger.info("continuity restore rolled back")
    return _public_receipt(receipt, payload.namespace)


@restore_router.post("/restores/{restore_id}/accept", responses=ERROR_RESPONSES)
@limiter.limit(WRITE_RATE_LIMIT)
async def accept_restore_route(
    restore_id: str, payload: RestoreAction, request: Request, user: User = Depends(require_write)
):
    """Accept a restored state as the new baseline; rollback is refused afterwards."""
    ns = tenant_namespace(user, payload.namespace)
    _owned_restore(ns, restore_id)
    try:
        receipt = accept_baseline(get_identity_registry(), get_asset_registry(), _journal(), restore_id, user.username)
    except (RestoreError, *HANDLED_ERRORS) as exc:
        raise _restore_error(exc) from exc
    return _public_receipt(receipt, payload.namespace)
