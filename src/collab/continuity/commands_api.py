"""HTTP routes for continuity commands (issue #1373, phases 2-5); the handlers live in ``commands.py``."""

from __future__ import annotations

import logging
import os
from typing import Annotated, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

from src.aurora.core.command_grammar.contracts import READ_PERMISSION, CommandRequest
from src.middleware.fastapi_security import limiter
from src.security.oauth2 import User

from .api import NAMESPACE_PATTERN, WRITE_RATE_LIMIT, tenant_for
from .command_store import CommandStore
from .commands import command_registry
from .policy_api import require_admin

logger = logging.getLogger(__name__)

commands_router = APIRouter(prefix="/commands")
CHECKPOINT_PERMISSION = "continuity:checkpoint"
EXPORT_PERMISSION = "continuity:export"
ADMIN_PERMISSIONS = frozenset({READ_PERMISSION, CHECKPOINT_PERMISSION, EXPORT_PERMISSION})
COMMAND_DB_ENV = "AURORA_CONTINUITY_COMMAND_DB"
REQUEST_ID_PATTERN = r"^[0-9a-f-]{36}$"


class _Store:
    """Lazily created process-wide store; tests may replace it."""

    store: Optional[CommandStore] = None


def get_command_store() -> CommandStore:
    """Return the shared command store (AURORA_CONTINUITY_COMMAND_DB, default in memory)."""
    if _Store.store is None:
        _Store.store = CommandStore(os.environ.get(COMMAND_DB_ENV, ":memory:"))
    return _Store.store


def set_command_store(store: CommandStore) -> None:
    """Install a store (for tests and embedding applications)."""
    _Store.store = store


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
