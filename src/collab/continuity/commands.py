"""Live continuity commands over the #1373 operation contracts (issue #1373, phase 2).

Phase 1 defined contracts and a registry that refuses unsupported heads, enforces
permissions, inputs, tenant and approval, plans gated commands as dry runs and
runs no mutating handler. This phase registers the first real handler and an
authenticated route that runs requests through that registry unchanged:

- ``DIAGNOW`` (report-only, scope ``continuity``) runs the checks it names and
  nothing else: hash-chain verification of the continuity asset ledger and the
  policy ledger, and the count of policy audit events committed but not yet
  published. Each check reports what it measured; the receipt lists only these.
- ``POST /v1/continuity/commands`` takes a head (or legacy alias), inputs and an
  optional dry-run flag and returns the registry's receipt. Only an admin holds
  ``continuity:read`` here, because the ledger checks report system-wide counts.
  Every other command answers honestly: unsupported, refused, planned as a dry
  run, or ``CMD-E005`` (no handler, nothing ran).
"""

from __future__ import annotations

import logging
from typing import Annotated, Any, Callable, Dict, List, Mapping

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from src.aurora.core.command_grammar.contracts import READ_PERMISSION, CommandContractRegistry, CommandRequest, Handler
from src.middleware.fastapi_security import limiter
from src.security.oauth2 import User

from .api import NAMESPACE_PATTERN, WRITE_RATE_LIMIT, get_asset_registry, tenant_for
from .policy_api import get_policy_ledger, get_policy_store, require_admin

logger = logging.getLogger(__name__)

commands_router = APIRouter(prefix="/commands")
DIAGNOSTIC_SCOPE = "continuity"
ADMIN_PERMISSIONS = frozenset({READ_PERMISSION})


def ledger_check(name: str, ledger: Any) -> Dict[str, Any]:
    """Verify one ledger's hash chain and report what was verified."""
    report = ledger.verify_integrity()
    failed = len(report.get("failed_entries") or [])
    return {
        "check": name,
        "passed": bool(report.get("chain_intact")) and failed == 0,
        "entries": report.get("total_entries", 0),
        "verified_entries": report.get("verified_entries", 0),
        "failed_entries": failed,
    }


def diagnow_handler(ledgers: Callable[[], Mapping[str, Any]], pending_audit: Callable[[], int]) -> Handler:
    """Return the DIAGNOW handler: read-only continuity self-checks over the given ledgers and outbox."""

    def run(inputs: Mapping[str, Any], state: Mapping[str, Any]) -> Mapping[str, Any]:
        if inputs.get("scope") != DIAGNOSTIC_SCOPE:
            return {"result": None, "checks_ran": []}
        checks: List[Dict[str, Any]] = [
            ledger_check(name, ledger) for name, ledger in sorted(ledgers().items()) if ledger is not None
        ]
        pending = pending_audit()
        checks.append({"check": "policy_audit_outbox", "passed": pending == 0, "pending_events": pending})
        return {"checks_ran": checks, "result": {"passed": all(c["passed"] for c in checks), "scope": DIAGNOSTIC_SCOPE}}

    return run


def _continuity_ledgers() -> Dict[str, Any]:
    """Return the ledgers DIAGNOW verifies."""
    return {"asset_ledger": get_asset_registry().ledger, "policy_ledger": get_policy_ledger()}


def command_registry() -> CommandContractRegistry:
    """Return the contract registry with the handlers that are live in this phase."""
    handler = diagnow_handler(_continuity_ledgers, lambda: get_policy_store().pending_audit_count())
    return CommandContractRegistry(handlers={"DIAGNOW": handler})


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
