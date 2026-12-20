"""HTTP route for continuity commands (issue #1373, phase 2); the handlers live in ``commands.py``."""

from __future__ import annotations

import logging
from typing import Annotated, Dict

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from src.aurora.core.command_grammar.contracts import READ_PERMISSION, CommandRequest
from src.middleware.fastapi_security import limiter
from src.security.oauth2 import User

from .api import NAMESPACE_PATTERN, WRITE_RATE_LIMIT, tenant_for
from .commands import command_registry
from .policy_api import require_admin

logger = logging.getLogger(__name__)

commands_router = APIRouter(prefix="/commands")
ADMIN_PERMISSIONS = frozenset({READ_PERMISSION})


class CommandRun(BaseModel):
    """One command request."""

    namespace: str = Field(min_length=1, max_length=40, pattern=NAMESPACE_PATTERN)
    head: str = Field(min_length=1, max_length=40)
    inputs: Dict[str, str] = Field(default_factory=dict, max_length=8)
    dry_run: bool | None = None


@commands_router.post("", responses={403: {"description": "Caller is not an admin"}})
@limiter.limit(WRITE_RATE_LIMIT)
async def run_command(payload: CommandRun, request: Request, user: Annotated[User, Depends(require_admin)]):
    """Run one command through its contract and return the receipt."""
    tenant = tenant_for(user.username, payload.namespace)
    command = CommandRequest(
        head=payload.head,
        actor=user.username,
        permissions=ADMIN_PERMISSIONS,
        inputs={k: v[:200] for k, v in payload.inputs.items()},
        tenant=tenant,
        dry_run=payload.dry_run,
    )
    receipt = command_registry().run(command, {"tenant": tenant})
    logger.info("continuity command receipt %s status %s", receipt["request_id"], receipt["status"])
    return receipt
