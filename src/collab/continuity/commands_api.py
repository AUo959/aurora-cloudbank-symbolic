"""HTTP routes for continuity commands (issue #1373, phases 2-7); the handlers live in ``commands.py``."""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import sqlite3
import uuid
from pathlib import Path as FilePath
from typing import Annotated, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

from src.aurora.core.command_grammar.contracts import READ_PERMISSION, CommandRequest
from src.middleware.fastapi_security import limiter
from src.security.oauth2 import User

from .api import NAMESPACE_PATTERN, WRITE_RATE_LIMIT, get_asset_registry, get_identity_registry, tenant_for
from .checkpoint import (
    MANIFEST_FILE,
    RECEIPT_FILE,
    Checkpoint,
    CheckpointError,
    encode_artifact,
    read_checkpoint,
    write_checkpoint,
)
from .checkpoint_capture import CaptureError, capture_request
from .command_store import CommandStore, CommandStoreError
from .commands import command_registry
from .export_package import ExportPackageError, build_export_package
from .policy_api import require_admin, require_allowed
from .policy_decision import Operation
from .restore_api import checkpoint_dir

logger = logging.getLogger(__name__)

commands_router = APIRouter(prefix="/commands")
CHECKPOINT_PERMISSION = "continuity:checkpoint"
EXPORT_PERMISSION = "continuity:export"
WRITE_PERMISSION = "continuity:write"
ADMIN_PERMISSIONS = frozenset({READ_PERMISSION, CHECKPOINT_PERMISSION, EXPORT_PERMISSION, WRITE_PERMISSION})
COMMAND_DB_ENV = "AURORA_CONTINUITY_COMMAND_DB"
EXPORT_DIR_ENV = "AURORA_CONTINUITY_EXPORT_DIR"
DEFAULT_EXPORT_DIR = "continuity_exports"
REQUEST_ID_PATTERN = r"^[0-9a-f-]{36}$"
PACKAGE_RESPONSES = {
    403: {"description": "Caller is not an admin, or the copy decision no longer allows the export"},
    404: {"description": "No such export request (or package) for this tenant"},
    409: {"description": "Already packaged, or the checkpoint no longer verifies"},
    503: {"description": "Storing or writing the package failed; the call can be retried"},
}
CAPTURE_RESPONSES = {
    403: {"description": "Caller is not an admin"},
    404: {"description": "No such checkpoint request (or capture) for this tenant"},
    409: {"description": "Already captured, or the object's assets changed since the request"},
    503: {"description": "Storing or writing the checkpoint failed; the call can be retried"},
}


class _Store:
    """Lazily created process-wide store; tests may replace it."""

    store: Optional[CommandStore] = None
    export_root: Optional[FilePath] = None


def get_command_store() -> CommandStore:
    """Return the shared command store (AURORA_CONTINUITY_COMMAND_DB, default in memory)."""
    if _Store.store is None:
        _Store.store = CommandStore(os.environ.get(COMMAND_DB_ENV, ":memory:"))
    return _Store.store


def set_command_store(store: CommandStore) -> None:
    """Install a store (for tests and embedding applications)."""
    _Store.store = store


def set_export_root(root: FilePath) -> None:
    """Install the directory that export packages are written under (for tests and embedding applications)."""
    _Store.export_root = FilePath(root)


def export_dir(tenant: str, export_request_id: str) -> FilePath:
    """Return the digest-named directory for one tenant's export package."""
    root = os.path.realpath(_Store.export_root or os.environ.get(EXPORT_DIR_ENV, DEFAULT_EXPORT_DIR))
    key = hashlib.sha256(f"{tenant}/{export_request_id}".encode("utf-8")).hexdigest()
    candidate = os.path.realpath(os.path.join(root, key[:2], key))
    if not candidate.startswith(root + os.sep):
        raise HTTPException(status_code=422, detail="invalid export location")
    return FilePath(candidate)


class CommandRun(BaseModel):
    """One command request."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)
    head: str = Field(min_length=1, max_length=40)
    inputs: Dict[str, str] = Field(default_factory=dict, max_length=8)
    dry_run: bool | None = None
    approval_ref: str | None = Field(default=None, min_length=36, max_length=36)


@commands_router.post("", responses={403: {"description": "Caller is not an admin"}})
@limiter.limit(WRITE_RATE_LIMIT)
async def run_command(payload: CommandRun, request: Request, user: Annotated[User, Depends(require_admin)]):
    """Run one command through its contract, store the receipt and return it."""
    tenant = tenant_for(user.username, payload.namespace)
    command = CommandRequest(
        head=payload.head,
        actor=user.username,
        permissions=ADMIN_PERMISSIONS,
        inputs={k: v[:200] for k, v in payload.inputs.items()},
        tenant=tenant,
        approval_ref=payload.approval_ref,
        dry_run=payload.dry_run,
    )
    state = {"tenant": tenant, "actor": user.username, "namespace": payload.namespace}
    receipt = command_registry().run(command, state)
    get_command_store().record_receipt(receipt)
    logger.info("continuity command receipt %s status %s", receipt["request_id"], receipt["status"])
    return receipt


@commands_router.get(
    "/receipts/{request_id}",
    responses={403: {"description": "Caller is not an admin"}, 404: {"description": "No such receipt for this tenant"}},
)
async def get_receipt(
    request_id: Annotated[str, Path(pattern=REQUEST_ID_PATTERN)],
    namespace: Annotated[str, Query(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)],
    request: Request,
    user: Annotated[User, Depends(require_admin)],
):
    """Return a stored receipt to the tenant that made the request."""
    receipt = get_command_store().receipt(tenant_for(user.username, namespace), request_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail="Receipt not found")
    return receipt


def _package(tenant: str, actor: str, namespace: str, export: Dict) -> Dict:
    """Re-check the copy decision, build the package from the stored checkpoint, store it and publish it."""
    decision_id, _ = require_allowed(
        tenant, actor, namespace, export["decision_id"], Operation.COPY, export["checkpoint_id"]
    )
    source = checkpoint_dir(tenant, export["checkpoint_id"])
    loaded = read_checkpoint(source)
    if loaded is None:
        raise HTTPException(status_code=409, detail="Checkpoint not found")
    try:
        package = build_export_package(loaded["manifest"], source, export, decision_id, actor)
        get_command_store().record_export_package(tenant, package.receipt, package.manifest, package.files)
    except (CheckpointError, CommandStoreError, ExportPackageError) as exc:
        raise HTTPException(status_code=409, detail=type(exc).__name__) from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="Export package could not be stored") from exc
    _publish(package, export_dir(tenant, export["export_request_id"]))
    return package.receipt


def _expected_files(package: Checkpoint) -> Dict[str, bytes]:
    """Return every file a published package consists of, byte for byte, as write_checkpoint writes them."""
    return {
        **package.files,
        MANIFEST_FILE: encode_artifact(package.manifest),
        RECEIPT_FILE: encode_artifact(package.receipt),
    }


def _published(target: FilePath, package: Checkpoint) -> bool:
    """Return whether the target holds exactly the stored package: every file present and byte-identical."""
    try:
        return target.is_dir() and all(
            (target / name).is_file() and (target / name).read_bytes() == blob
            for name, blob in _expected_files(package).items()
        )
    except OSError:
        return False


def _publish(package: Checkpoint, target: FilePath) -> None:
    """Write the stored package to its target through a unique staging directory.

    The database row is the record of truth; the files are a copy of it. A failed or interrupted publish leaves the
    row in place, and the next POST for the request rebuilds the files from it, so nothing is stranded.
    """
    staging = target.with_name(f"{target.name}.{uuid.uuid4().hex}.partial")
    try:
        write_checkpoint(package, staging)
        if target.exists():
            shutil.rmtree(target)
        os.replace(staging, target)
    except OSError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise HTTPException(status_code=503, detail="Stored but not yet written; retry") from exc


def _republish(tenant: str, actor: str, namespace: str, export: Dict) -> Dict:
    """Return the stored receipt, rewriting the package files first if they are missing or damaged.

    Rewriting copies the package again, so the copy decision is re-evaluated first, exactly as for the first write:
    a revoked consent or grant, or expired authority, stops it.
    """
    export_request_id = export["export_request_id"]
    contents = get_command_store().export_package_contents(tenant, export_request_id)
    target = export_dir(tenant, export_request_id)
    package = Checkpoint(export_request_id, contents["manifest"], contents["receipt"], contents["files"])
    if _published(target, package):
        raise HTTPException(status_code=409, detail="Export request already packaged")
    require_allowed(tenant, actor, namespace, export["decision_id"], Operation.COPY, export["checkpoint_id"])
    _publish(package, target)
    return contents["receipt"]


@commands_router.post("/exports/{export_request_id}/package", status_code=201, responses=PACKAGE_RESPONSES)
@limiter.limit(WRITE_RATE_LIMIT)
async def package_export(
    export_request_id: Annotated[str, Path(pattern=REQUEST_ID_PATTERN)],
    namespace: Annotated[str, Query(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)],
    request: Request,
    user: Annotated[User, Depends(require_admin)],
):
    """Build, write and record the export package for one of the caller's export requests."""
    tenant = tenant_for(user.username, namespace)
    store = get_command_store()
    export = store.export_request(tenant, export_request_id)
    if export is None:
        raise HTTPException(status_code=404, detail="Export request not found")
    if store.export_package(tenant, export_request_id) is not None:
        receipt = _republish(tenant, user.username, namespace, export)
    else:
        receipt = _package(tenant, user.username, namespace, export)
    logger.info("continuity export package written for request %s", export_request_id)
    return {**receipt, "namespace": namespace}


@commands_router.get("/exports/{export_request_id}/package", responses=PACKAGE_RESPONSES)
async def get_export_package(
    export_request_id: Annotated[str, Path(pattern=REQUEST_ID_PATTERN)],
    namespace: Annotated[str, Query(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)],
    request: Request,
    user: Annotated[User, Depends(require_admin)],
):
    """Return the package receipt for one of the caller's export requests."""
    receipt = get_command_store().export_package(tenant_for(user.username, namespace), export_request_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail="Export package not found")
    return {**receipt, "namespace": namespace}


def _capture(tenant: str, actor: str, request_record: Dict) -> Dict:
    """Capture the requested checkpoint, store it as the record of truth, then publish it."""
    try:
        checkpoint = capture_request(get_identity_registry(), get_asset_registry(), tenant, request_record, actor)
        get_command_store().record_checkpoint_capture(tenant, checkpoint.receipt, checkpoint.manifest, checkpoint.files)
    except (CaptureError, CommandStoreError) as exc:
        raise HTTPException(status_code=409, detail=type(exc).__name__) from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="Captured checkpoint could not be stored") from exc
    _publish(checkpoint, checkpoint_dir(tenant, checkpoint.checkpoint_id))
    return checkpoint.receipt


def _recapture(tenant: str, contents: Dict) -> Dict:
    """Return the stored capture receipt, rewriting the checkpoint files first if they are missing or damaged."""
    receipt = contents["receipt"]
    checkpoint = Checkpoint(receipt["checkpoint_id"], contents["manifest"], receipt, contents["files"])
    target = checkpoint_dir(tenant, checkpoint.checkpoint_id)
    if _published(target, checkpoint):
        raise HTTPException(status_code=409, detail="Checkpoint request already captured")
    _publish(checkpoint, target)
    return receipt


@commands_router.post(
    "/checkpoint-requests/{checkpoint_request_id}/capture", status_code=201, responses=CAPTURE_RESPONSES
)
@limiter.limit(WRITE_RATE_LIMIT)
async def capture_checkpoint_request(
    checkpoint_request_id: Annotated[str, Path(pattern=REQUEST_ID_PATTERN)],
    namespace: Annotated[str, Query(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)],
    request: Request,
    user: Annotated[User, Depends(require_admin)],
):
    """Capture the checkpoint one of the caller's LOCKMEM requests asked for, if the object is unchanged."""
    tenant = tenant_for(user.username, namespace)
    store = get_command_store()
    request_record = store.checkpoint_request(tenant, checkpoint_request_id)
    if request_record is None:
        raise HTTPException(status_code=404, detail="Checkpoint request not found")
    contents = store.checkpoint_capture_contents(tenant, checkpoint_request_id)
    receipt = _recapture(tenant, contents) if contents else _capture(tenant, user.username, request_record)
    logger.info("continuity checkpoint captured for request %s", checkpoint_request_id)
    return {**receipt, "namespace": namespace}


@commands_router.get("/checkpoint-requests/{checkpoint_request_id}/capture", responses=CAPTURE_RESPONSES)
async def get_checkpoint_capture(
    checkpoint_request_id: Annotated[str, Path(pattern=REQUEST_ID_PATTERN)],
    namespace: Annotated[str, Query(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)],
    request: Request,
    user: Annotated[User, Depends(require_admin)],
):
    """Return the capture receipt for one of the caller's checkpoint requests."""
    receipt = get_command_store().checkpoint_capture(tenant_for(user.username, namespace), checkpoint_request_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail="Checkpoint capture not found")
    return {**receipt, "namespace": namespace}
