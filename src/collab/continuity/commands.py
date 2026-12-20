"""Live continuity commands over the #1373 operation contracts (issue #1373, phase 2).

Phase 1 defined contracts and a registry that refuses unsupported heads, enforces
permissions, inputs, tenant and approval, plans gated commands as dry runs and
runs no mutating handler. This phase registers the first real handler and an
authenticated route that runs requests through that registry unchanged:

- ``DIAGNOW`` (report-only, scope ``continuity``) runs the checks it names and
  nothing else: hash-chain verification of the continuity asset ledger and the
  policy ledger, and the count of policy audit events committed but not yet
  published. Each check reports what it measured; the receipt lists only these.
- ``TAGTRACE`` (report-only, scope ``anchors``) reads the registry surfaces the
  #1370 reconciler reads and lists every anchor each states, with its source
  pointer and either the entity it is attached to or why it is orphaned. A
  surface that cannot be read is a failed check, not an empty one. Alignment
  language stays narrative; nothing is inferred beyond what the files say.
- ``POST /v1/continuity/commands`` (``commands_api.py``) takes a head (or legacy alias), inputs and an
  optional dry-run flag and returns the registry's receipt. Only an admin holds
  ``continuity:read`` here, because the ledger checks report system-wide counts.
  Every other command answers honestly: unsupported, refused, planned as a dry
  run, or ``CMD-E005`` (no handler, nothing ran).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping

from src.aurora.core.command_grammar.contracts import CommandContractRegistry, Handler

from .entity_sources import DEFAULT_LOADERS, Loader, SurfaceLoad

logger = logging.getLogger(__name__)

DIAGNOSTIC_SCOPE = "continuity"
ANCHOR_SCOPE = "anchors"
MAX_ANCHOR_PATHS = 500
REPO_ROOT = str(Path(__file__).resolve().parents[3])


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


def _anchor_paths(load: SurfaceLoad) -> List[Dict[str, Any]]:
    """Return every anchor one surface states, linked or orphaned, with its source pointer."""
    orphaned = {o.pointer for o in load.orphan_anchors}
    linked = [
        {"pointer": r.source.pointer, "anchors": vars(r.anchors), "canonical_ref": r.canonical_ref, "orphan": None}
        for r in load.records
        if not r.anchors.is_empty() and r.source.pointer not in orphaned
    ]
    orphans = [
        {"pointer": o.pointer, "anchors": vars(o.anchors), "canonical_ref": None, "orphan": o.reason}
        for o in load.orphan_anchors
    ]
    return [{"surface": load.surface, "path": load.path, **entry} for entry in linked + orphans]


def _read_surface(loader: Loader, root: str) -> Dict[str, Any]:
    """Run one read-only loader; return its check and anchor paths, or the read failure."""
    try:
        load = loader(root)
    except (OSError, ValueError) as exc:  # includes SourceLoadError (a ValueError)
        return {"check": {"check": loader.__name__, "passed": False, "error": type(exc).__name__}, "paths": []}
    paths = _anchor_paths(load)
    check = {"check": load.surface, "passed": True, "file_digest": load.file_digest, "anchors": len(paths)}
    return {"check": check, "paths": paths}


def tagtrace_handler(root: str = REPO_ROOT, loaders: Iterable[Loader] = DEFAULT_LOADERS) -> Handler:
    """Return the TAGTRACE handler: list the anchor paths each registry surface states, without writing."""

    def run(inputs: Mapping[str, Any], state: Mapping[str, Any]) -> Mapping[str, Any]:
        if inputs.get("scope") != ANCHOR_SCOPE:
            return {"result": None, "checks_ran": []}
        reads = [_read_surface(loader, root) for loader in loaders]
        paths = [p for read in reads for p in read["paths"]]
        result = {
            "anchor_paths": paths[:MAX_ANCHOR_PATHS],
            "total": len(paths),
            "truncated": len(paths) > MAX_ANCHOR_PATHS,
            "orphaned": sum(1 for p in paths if p["orphan"]),
        }
        return {"checks_ran": [read["check"] for read in reads], "result": result}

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
    handlers = {"DIAGNOW": diagnow_handler(_continuity_ledgers, _pending_audit), "TAGTRACE": tagtrace_handler()}
    return CommandContractRegistry(handlers=handlers)
