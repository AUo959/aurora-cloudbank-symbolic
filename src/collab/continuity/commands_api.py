"""HTTP routes for continuity commands (issue #1373, phases 2-6); the handlers live in ``commands.py``."""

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

from .api import NAMESPACE_PATTERN, WRITE_RATE_LIMIT, tenant_for
from .checkpoint import CheckpointError, read_checkpoint, write_checkpoint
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
ADMIN_PERMISSIONS = frozenset({READ_PERMISSION, CHECKPOINT_PERMISSION, EXPORT_PERMISSION})
COMMAND_DB_ENV = "AURORA_CONTINUITY_COMMAND_DB"
EXPORT_DIR_ENV = "AURORA_CONTINUITY_EXPORT_DIR"
DEFAULT_EXPORT_DIR = "continuity_exports"
REQUEST_ID_PATTERN = r"^[0-9a-f-]{36}$"
PACKAGE_RESPONSES = {
    403: {"description": "Caller is not an admin, or the copy decision no longer allows the export"},
    404: {"description": "No such export request (or package) for this tenant"},
    409: {"description": "Already packaged, or the checkpoint no longer verifies"},
    503: {"description": "The package receipt could not be stored; nothing was kept, so the call can be retried"},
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
    """Re-check the copy decision, build the package from the stored checkpoint, write it and store its receipt."""
    decision_id, _ = require_allowed(
        tenant, actor, namespace, export["decision_id"], Operation.COPY, export["checkpoint_id"]
    )
    source = checkpoint_dir(tenant, export["checkpoint_id"])
    loaded = read_checkpoint(source)
    if loaded is None:
        raise HTTPException(status_code=409, detail="Checkpoint not found")
    try:
        package = build_export_package(loaded["manifest"], source, export, decision_id, actor)
        _write_and_record(package, export_dir(tenant, export["export_request_id"]), tenant)
    except (CheckpointError, CommandStoreError, ExportPackageError) as exc:
        raise HTTPException(status_code=409, detail=type(exc).__name__) from exc
    return package.receipt


def _write_and_record(package, target: FilePath, tenant: str) -> None:
    """Write the package beside its target, commit by storing the receipt, then move it into place.

    The receipt insert is the single commit point: of two concurrent attempts only one can store a receipt, and only
    that one moves its files to the target. A loser, or a failed insert, removes its own staging directory and never
    touches the target, so a committed package is never overwritten.
    """
    staging = target.with_name(f"{target.name}.{uuid.uuid4().hex}.partial")
    write_checkpoint(package, staging)
    try:
        get_command_store().record_export_package(tenant, package.receipt)
    except CommandStoreError:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    except sqlite3.Error as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise HTTPException(status_code=503, detail="Export package receipt could not be stored") from exc
    if target.exists():
        # The receipt is ours alone, so anything already here is a leftover from an earlier failed attempt.
        shutil.rmtree(target)
    os.replace(staging, target)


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
        raise HTTPException(status_code=409, detail="Export request already packaged")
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
