"""Live continuity commands over the #1373 operation contracts (issue #1373, phase 2).

Phase 1 defined contracts and a registry that refuses unsupported heads, enforces
permissions, inputs, tenant and approval, plans gated commands as dry runs and
runs no mutating handler. This phase registers the first real handler and an
authenticated route that runs requests through that registry unchanged:

- ``DIAGNOW`` (report-only, scope ``continuity``) runs the checks it names and
  nothing else: hash-chain verification of the continuity asset ledger and the
  policy ledger, and the count of policy audit events committed but not yet
  published. Each check reports what it measured; the receipt lists only these.
- ``POST /v1/continuity/commands`` (``commands_api.py``) takes a head (or legacy alias), inputs and an
  optional dry-run flag and returns the registry's receipt. Only an admin holds
  ``continuity:read`` here, because the ledger checks report system-wide counts.
  Every other command answers honestly: unsupported, refused, planned as a dry
  run, or ``CMD-E005`` (no handler, nothing ran).
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Mapping

from src.aurora.core.command_grammar.contracts import CommandContractRegistry, Handler

logger = logging.getLogger(__name__)

DIAGNOSTIC_SCOPE = "continuity"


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
    """Return the ledgers DIAGNOW verifies (imported here so this module never imports the HTTP layer)."""
    from .api import get_asset_registry
    from .policy_api import get_policy_ledger

    return {"asset_ledger": get_asset_registry().ledger, "policy_ledger": get_policy_ledger()}


def _pending_audit() -> int:
    """Return the shared policy store's unpublished audit event count."""
    from .policy_api import get_policy_store

    return get_policy_store().pending_audit_count()


def command_registry() -> CommandContractRegistry:
    """Return the contract registry with the handlers that are live in this phase."""
    return CommandContractRegistry(handlers={"DIAGNOW": diagnow_handler(_continuity_ledgers, _pending_audit)})
