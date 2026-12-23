"""Live continuity commands over the #1373 operation contracts (issue #1373, phases 2-8).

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
- ``LOCKMEM`` (checkpoint request, issue #1373 phase 4) records a checkpoint
  request for one continuity object: its assets' IDs, revisions and dispositions
  read under the projection lock at one ledger position, with a digest. It does
  not freeze model memory and captures no checkpoint; an unknown object records
  nothing.
- ``EXPORTTHREAD`` (export request, phase 5) records an export request for one
  stored checkpoint of the object. The policy names no separate export
  operation; exporting copies a package revision, so the caller's stored
  ``copy`` decision for that checkpoint is re-evaluated now (and the
  re-evaluation recorded), exactly as restore apply does. Nothing is packaged
  or written outside the command store; a refused or unknown checkpoint
  records nothing. ``T1`` ("export a symbolic thread capsule") shares the export
  contract and runs the same handler: a capsule export is a checkpoint copy.
- ``RESTOREMAP`` (mutating, phase 8, ``restoremap.py``) is the first gated
  command. A dry run stages a stored checkpoint and returns its plan digest; a
  real run repeats the digest, names the caller's ``copy`` decision as its
  approval reference, and applies the plan only after the decision is
  re-evaluated and bound to that checkpoint's manifest.
- ``POST /v1/continuity/commands`` (``commands_api.py``) takes a head (or legacy alias), inputs and an
  optional dry-run flag and returns the registry's receipt, which is stored;
  ``GET /v1/continuity/commands/receipts/{request_id}`` returns it again to the
  same tenant. Only an admin holds the command permissions here (``continuity:read``,
  ``continuity:checkpoint``, ``continuity:export`` and, for RESTOREMAP,
  ``continuity:write``), because the ledger checks report system-wide counts.
  Every other command answers honestly: unsupported, refused, planned as a dry
  run, or ``CMD-E005`` (no handler, nothing ran).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from src.aurora.core.command_grammar.contracts import CommandContractRegistry, Handler

from .command_store import CommandStore
from .entity_sources import DEFAULT_LOADERS, Loader, SurfaceLoad
from .restoremap import restoremap_handler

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


def _object_check(identity: Any, namespace: str, object_id: str) -> Dict[str, Any]:
    """Report whether the object exists in the caller's namespace (an invalid ID does not)."""
    from .identity import RegistryError

    try:
        identity.get_object(namespace, object_id)
    except (RegistryError, ValueError) as exc:  # NotFoundError and IdentifierError
        return {"check": "object_exists", "passed": False, "error": type(exc).__name__}
    return {"check": "object_exists", "passed": True}


def asset_snapshot(assets: Any, namespace: str, object_id: str) -> Dict[str, Any]:
    """Return one object's assets (ID, revision, disposition) at one ledger position, read under the lock."""
    with assets.read_lock():
        records = assets.list_assets(namespace, object_id)
        position = assets.event_count
    listed = sorted(
        ({"asset_id": r.asset_id, "revision": r.revision, "disposition": r.disposition.value} for r in records),
        key=lambda a: a["asset_id"],
    )
    return {"ledger_position": position, "assets": listed}


def lockmem_handler(
    identity: Callable[[], Any], assets: Callable[[], Any], store: Callable[[], CommandStore]
) -> Handler:
    """Return the LOCKMEM handler: record a read-consistent checkpoint request; nothing is frozen."""

    def run(inputs: Mapping[str, Any], state: Mapping[str, Any]) -> Mapping[str, Any]:
        namespace, object_id = state.get("tenant", ""), str(inputs.get("object_id", ""))
        exists = _object_check(identity(), namespace, object_id)
        if not exists["passed"]:
            return {"checks_ran": [exists], "result": {"recorded": False, "reason": "object_not_found"}}
        snapshot = asset_snapshot(assets(), namespace, object_id)
        request = store().record_checkpoint_request(namespace, str(state.get("actor", "")), object_id, snapshot)
        snapshot_check = {"check": "read_consistent_snapshot", "passed": True, "assets": len(snapshot["assets"])}
        return {
            "checks_ran": [exists, snapshot_check],
            "effects": ["checkpoint_request_recorded"],
            "result": {"recorded": True, "checkpoint_request": request},
        }

    return run


def _http_failure(check: str, exc: Any) -> Dict[str, Any]:
    """Turn an HTTP-layer refusal into a failed check that keeps its status and problem codes."""
    detail = getattr(exc, "detail", None)
    codes = sorted(detail.get("problems", [])) if isinstance(detail, dict) else []
    return {"check": check, "passed": False, "status": getattr(exc, "status_code", None), "problem_codes": codes}


def _checkpoint_of_object(tenant: str, checkpoint_id: str, object_id: str) -> Dict[str, Any]:
    """Report whether the tenant's stored checkpoint exists and captures this object."""
    from fastapi import HTTPException

    from .checkpoint import read_checkpoint
    from .restore_api import checkpoint_dir

    try:
        loaded = read_checkpoint(checkpoint_dir(tenant, checkpoint_id))
    except HTTPException as exc:
        return _http_failure("checkpoint_of_object", exc)
    except (OSError, ValueError) as exc:
        return {"check": "checkpoint_of_object", "passed": False, "error": type(exc).__name__}
    found = loaded is not None and loaded["manifest"].get("object_id") == object_id
    return {"check": "checkpoint_of_object", "passed": found}


def authorize_export(inputs: Mapping[str, Any], state: Mapping[str, Any]) -> Dict[str, Any]:
    """Re-evaluate the caller's stored copy decision for the checkpoint now; report it as one check."""
    tenant, checkpoint_id = state.get("tenant", ""), str(inputs.get("checkpoint_id", ""))
    owned = _checkpoint_of_object(tenant, checkpoint_id, str(inputs.get("object_id", "")))
    if not owned["passed"]:
        return owned
    return authorize_copy(state, str(inputs.get("decision_id", "")), checkpoint_id)


def export_handler(
    authorize: Callable[[Mapping, Mapping], Dict[str, Any]], store: Callable[[], CommandStore]
) -> Handler:
    """Return the EXPORTTHREAD handler: record an export request only under an allowed copy decision."""

    def run(inputs: Mapping[str, Any], state: Mapping[str, Any]) -> Mapping[str, Any]:
        check = authorize(inputs, state)
        if not check["passed"]:
            return {"checks_ran": [check], "result": {"recorded": False, "reason": check["check"]}}
        request = store().record_export_request(
            str(state.get("tenant", "")),
            str(state.get("actor", "")),
            {
                "object_id": str(inputs.get("object_id", "")),
                "checkpoint_id": str(inputs.get("checkpoint_id", "")),
                "manifest_digest": check["revision"],
                "decision_id": check["decision_id"],
                "scope": str(inputs.get("scope", "")),
            },
        )
        return {
            "checks_ran": [check],
            "effects": ["export_request_recorded"],
            "result": {"recorded": True, "export_request": request, "manifest_digest": check["revision"]},
        }

    return run


def locate_checkpoint(tenant: str, checkpoint_id: str) -> Tuple[Optional[Path], Dict[str, Any]]:
    """Return the tenant's stored checkpoint directory and a ``checkpoint_exists`` check."""
    from fastapi import HTTPException

    from .restore_api import checkpoint_dir

    try:
        directory = checkpoint_dir(tenant, checkpoint_id)
    except HTTPException as exc:
        return None, _http_failure("checkpoint_exists", exc)
    found = directory.is_dir()
    return (directory if found else None), {"check": "checkpoint_exists", "passed": found}


def authorize_copy(state: Mapping[str, Any], decision_id: str, checkpoint_id: str) -> Dict[str, Any]:
    """Re-evaluate the caller's copy decision for the checkpoint now; report it as one check."""
    from fastapi import HTTPException

    from .policy_api import require_allowed
    from .policy_decision import Operation

    try:
        decision, revision = require_allowed(
            str(state.get("tenant", "")),
            str(state.get("actor", "")),
            str(state.get("namespace", "")),
            decision_id,
            Operation.COPY,
            checkpoint_id,
        )
    except HTTPException as exc:
        return _http_failure("policy_decision", exc)
    return {"check": "policy_decision", "passed": True, "decision_id": decision, "revision": revision}


def _restore_journal() -> Any:
    """Return the shared restore journal."""
    from .restore_api import _journal

    return _journal()


def _identity_registry() -> Any:
    """Return the shared identity registry (imported here so this module never imports the HTTP layer)."""
    from .api import get_identity_registry

    return get_identity_registry()


def _asset_registry() -> Any:
    """Return the shared asset registry."""
    from .api import get_asset_registry

    return get_asset_registry()


def _command_store() -> CommandStore:
    """Return the shared command store."""
    from .commands_api import get_command_store

    return get_command_store()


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
    handlers = {
        "DIAGNOW": diagnow_handler(_continuity_ledgers, _pending_audit),
        "TAGTRACE": tagtrace_handler(),
        "LOCKMEM": lockmem_handler(_identity_registry, _asset_registry, _command_store),
        "EXPORTTHREAD": export_handler(authorize_export, _command_store),
        "T1": export_handler(authorize_export, _command_store),
    }
    gated = {
        "RESTOREMAP": restoremap_handler(
            _identity_registry, _asset_registry, _restore_journal, locate_checkpoint, authorize_copy
        ),
    }
    return CommandContractRegistry(handlers=handlers, gated_handlers=gated)
