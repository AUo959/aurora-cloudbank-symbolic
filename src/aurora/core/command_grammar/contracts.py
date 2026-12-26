"""Typed operation contracts over the command catalog (issue #1373, phase 1).

The catalog and grammar are unchanged; a contract is an additive layer that says
what a command may do: inputs, permissions, preconditions, effects, outputs,
errors, audit, dry-run default, approval and rollback. A command without a
contract is unsupported and fails clearly. A contract without a registered
handler plans only: nothing runs and nothing is simulated. Phase 1 registers no
mutating handler. Report-only handlers receive a read-only copy of state and are
refused if they report effects. A receipt reports only checks a handler actually
returned, never symbolic status text.

A gated (mutating, destructive or canonicalizing) command can only be run by a
``GatedHandler`` (issue #1373, phase 8), never by a plain handler. It has two
parts: ``plan`` runs on a dry run, on read-only views, and must report no
effects; ``apply`` runs only when the request is not a dry run and names an
approval reference, and receives that reference so it can verify it before it
changes anything. If any check either half returns failed, the receipt is
refused (``CMD-E007``).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, Optional, Tuple

from .catalog import AuroraCommandCatalog

CONTRACT_VERSION = "aurora.command_contract/0.1"
RECEIPT_TYPE = "aurora.command_receipt/0.1"


class OperationClass(str, Enum):
    """What a command does to state."""

    REPORT_ONLY = "report_only"
    EXPORT_REQUEST = "export_request"
    CHECKPOINT_REQUEST = "checkpoint_request"
    MUTATING = "mutating"
    DESTRUCTIVE = "destructive"
    CANONICALIZING = "canonicalizing"


GATED_CLASSES: FrozenSet[OperationClass] = frozenset(
    {OperationClass.MUTATING, OperationClass.DESTRUCTIVE, OperationClass.CANONICALIZING}
)


@dataclass(frozen=True)
class CommandContract:
    """The executable contract for one catalog command."""

    command_id: str
    operation_class: OperationClass
    inputs: Tuple[Tuple[str, str], ...]
    permissions: Tuple[str, ...]
    preconditions: Tuple[str, ...]
    effects: Tuple[str, ...]
    outputs: Tuple[str, ...]
    errors: Mapping[str, str]
    prohibited_effects: Tuple[str, ...] = ()
    requires_approval: bool = False
    dry_run_default: bool = False
    rollback: Optional[str] = None
    audit: str = "receipt"
    limitations: Tuple[str, ...] = field(default_factory=tuple)


_COMMON_ERRORS = {
    "CMD-E001": "unsupported command or alias",
    "CMD-E002": "missing permission",
    "CMD-E003": "invalid or missing input",
    "CMD-E004": "approval required",
    "CMD-E005": "no implementation handler is registered; nothing ran",
    "CMD-E006": "request tenant does not match the state tenant",
    "CMD-E007": "a gated command's plan or approval check failed",
}
_EFFECT_ERRORS = {
    "CON-R001": "a report-only command reported effects",
    "CON-C004": "the handler reported an effect its contract prohibits",
}
READ_PERMISSION = "continuity:read"
_NO_STATE_CHANGE = ("state_mutation", "canon_write", "ledger_write", "network_call")


def _report(command_id: str, outputs: Tuple[str, ...], *limits: str) -> CommandContract:
    """Build a report-only contract."""
    return CommandContract(
        command_id=command_id,
        operation_class=OperationClass.REPORT_ONLY,
        inputs=(("scope", "string"),),
        permissions=(READ_PERMISSION,),
        preconditions=("catalog_resolves_head",),
        effects=(),
        outputs=outputs,
        errors=dict(_COMMON_ERRORS),
        prohibited_effects=_NO_STATE_CHANGE,
        limitations=limits,
    )


def _export(command_id: str) -> CommandContract:
    """Build an export-request contract: it produces a package request, never a write to source."""
    return CommandContract(
        command_id=command_id,
        operation_class=OperationClass.EXPORT_REQUEST,
        inputs=(("object_id", "uuid"), ("scope", "string")),
        permissions=(READ_PERMISSION, "continuity:export"),
        preconditions=("object_exists", "package_policy_allows_export"),
        effects=("export_request_recorded",),
        outputs=("export_request", "manifest_digest"),
        errors=dict(_COMMON_ERRORS),
        prohibited_effects=("source_mutation", "canon_write", "secret_export"),
    )


def _gated(command_id: str, operation_class: OperationClass, rollback: str) -> CommandContract:
    """Build a mutating, destructive or canonicalizing contract: approval, dry run and rollback.

    ``change_set`` names the changes by reference (RESTOREMAP takes the digest of the plan it showed), so it is a
    string, which is also all the command API carries.
    """
    return CommandContract(
        command_id=command_id,
        operation_class=operation_class,
        inputs=(("target", "string"), ("change_set", "string")),
        permissions=("continuity:write",),
        preconditions=("checkpoint_exists", "approval_recorded"),
        effects=("state_mutation",),
        outputs=("manifest_diff", "receipt"),
        errors=dict(_COMMON_ERRORS),
        requires_approval=True,
        dry_run_default=True,
        rollback=rollback,
    )


DEFAULT_CONTRACTS: Tuple[CommandContract, ...] = (
    _report("TAGTRACE", ("anchor_paths",), "reports anchor paths it read; alignment language is narrative"),
    _report("DIAGNOW", ("checks_ran",), "reports only checks that actually ran"),
    _export("EXPORTTHREAD"),
    _export("T1"),
    CommandContract(
        command_id="LOCKMEM",
        operation_class=OperationClass.CHECKPOINT_REQUEST,
        inputs=(("object_id", "uuid"),),
        permissions=(READ_PERMISSION, "continuity:checkpoint"),
        preconditions=("object_exists",),
        effects=("checkpoint_request_recorded",),
        outputs=("checkpoint_request",),
        errors=dict(_COMMON_ERRORS),
        prohibited_effects=("model_memory_freeze_claim",),
        limitations=("creates a read-consistent checkpoint request; it does not freeze model memory",),
    ),
    _gated("RESTOREMAP", OperationClass.MUTATING, "restore staging rollback (#1374)"),
    _gated("TAGPATCH", OperationClass.MUTATING, "revert patch set from receipt"),
    _gated("THREADSYNC", OperationClass.MUTATING, "unbind using recorded prior context"),
    _gated("SYNCANCHORS", OperationClass.CANONICALIZING, "restore prior registry snapshot"),
    _gated("RESETCORE", OperationClass.DESTRUCTIVE, "restore from pre-reset checkpoint"),
    _gated("BUP", OperationClass.DESTRUCTIVE, "restore from pre-boot checkpoint"),
)


def _gated_problems(contract: CommandContract) -> List[str]:
    """Gated classes need approval, a dry-run default and a rollback."""
    if contract.operation_class not in GATED_CLASSES:
        return []
    rules = (
        (not contract.requires_approval, "CON-G001 mutating, destructive or canonicalizing command needs approval"),
        (not contract.dry_run_default, "CON-G002 gated command must default to dry run"),
        (not contract.rollback, "CON-G003 gated command must declare rollback"),
    )
    return [message for hit, message in rules if hit]


def validate_contract(contract: CommandContract, catalog: AuroraCommandCatalog) -> List[str]:
    """Return problems with one contract; an empty list means it conforms."""
    problems = []
    if catalog.get(contract.command_id) is None:
        problems.append(f"CON-C001 {contract.command_id} is not a catalog command")
    missing = [n for n in ("inputs", "permissions", "preconditions", "outputs", "errors") if not getattr(contract, n)]
    if missing:
        problems.append(f"CON-C002 contract lacks: {missing}")
    if contract.operation_class == OperationClass.REPORT_ONLY and contract.effects:
        problems.append("CON-R001 report-only command declares effects")
    if set(contract.effects) & set(contract.prohibited_effects):
        problems.append("CON-C003 an effect is both declared and prohibited")
    return problems + _gated_problems(contract)


def _digest(data: Any) -> str:
    """Return the SHA-256 of canonical JSON."""
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _freeze(value: Any) -> Any:
    """Return a read-only view of nested mappings and lists."""
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    return value


@dataclass
class CommandRequest:
    """One request to run a command."""

    head: str
    actor: str
    permissions: FrozenSet[str]
    inputs: Mapping[str, Any] = field(default_factory=dict)
    tenant: str = ""
    approval_ref: Optional[str] = None
    dry_run: Optional[bool] = None


Handler = Callable[[Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]]
ApplyHandler = Callable[[Mapping[str, Any], Mapping[str, Any], str], Mapping[str, Any]]


@dataclass(frozen=True)
class GatedHandler:
    """The two halves of a gated command: a read-only plan and an approval-checked apply."""

    plan: Handler
    apply: ApplyHandler


def _is_gated(contracts: Mapping[str, CommandContract], command_id: str) -> bool:
    """Return whether a command ID names a gated contract."""
    contract = contracts.get(command_id)
    return contract is not None and contract.operation_class in GATED_CLASSES


def _check_handler_kinds(contracts: Mapping[str, CommandContract], handlers: Mapping, gated: Mapping) -> None:
    """Refuse a plain handler for a gated command and a GatedHandler for any other command."""
    plain = [h for h in handlers if _is_gated(contracts, h)]
    if plain:
        raise ValueError(f"a plain handler cannot run a gated command: {plain}")
    misplaced = [h for h in gated if not _is_gated(contracts, h)]
    if misplaced:
        raise ValueError(f"gated handlers are only for gated commands: {misplaced}")


class CommandContractRegistry:
    """Contracts and handlers keyed by canonical head, resolved through the catalog."""

    def __init__(
        self,
        catalog: Optional[AuroraCommandCatalog] = None,
        contracts: Tuple[CommandContract, ...] = DEFAULT_CONTRACTS,
        handlers: Optional[Mapping[str, Handler]] = None,
        gated_handlers: Optional[Mapping[str, GatedHandler]] = None,
    ) -> None:
        """Index contracts; a gated command takes only a GatedHandler, and a GatedHandler only a gated command."""
        self.catalog = catalog or AuroraCommandCatalog()
        self.contracts = {c.command_id: c for c in contracts}
        self.handlers = dict(handlers or {})
        self.gated_handlers = dict(gated_handlers or {})
        _check_handler_kinds(self.contracts, self.handlers, self.gated_handlers)

    def contract_for(self, head: str) -> Optional[CommandContract]:
        """Resolve a head or legacy alias to its contract, or None."""
        definition = self.catalog.resolve(head)
        return self.contracts.get(definition.canonical_head) if definition else None

    def run(self, request: CommandRequest, state: Mapping[str, Any]) -> Dict[str, Any]:
        """Check a request against its contract and return an evidence-bearing receipt."""
        contract = self.contract_for(request.head)
        receipt = _new_receipt(request, contract, state)
        refusal = _refusal(request, contract, state)
        if refusal:
            return _finish(receipt, "refused", refusal)
        dry_run = contract.dry_run_default if request.dry_run is None else request.dry_run
        gated = self.gated_handlers.get(contract.command_id)
        if gated is not None:
            return _run_gated(receipt, contract, gated, request, state, dry_run)
        if dry_run:
            return _finish(receipt, "dry_run_planned", None, planned_effects=list(contract.effects))
        handler = self.handlers.get(contract.command_id)
        if handler is None:
            return _finish(receipt, "not_executed", "CMD-E005")
        return _execute(receipt, contract, handler, request, state)


def _new_receipt(request: CommandRequest, contract: Optional[CommandContract], state: Mapping) -> Dict[str, Any]:
    """Start a receipt with a unique request ID and the state digest before anything runs."""
    return {
        "receipt_type": RECEIPT_TYPE,
        "request_id": str(uuid.uuid4()),
        "command_id": contract.command_id if contract else None,
        "requested_head": request.head,
        "actor": request.actor,
        "tenant": request.tenant,
        "operation_class": contract.operation_class.value if contract else None,
        "state_digest_before": _digest(state),
    }


def _is_uuid(value: Any) -> bool:
    """Return True for a UUID in its usual text form."""
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value.lower()
    except ValueError:
        return False


_INPUT_TYPES: Mapping[str, Callable[[Any], bool]] = {
    "string": lambda value: isinstance(value, str),
    "uuid": _is_uuid,
    "object": lambda value: isinstance(value, Mapping),
}


def _bad_input(request: CommandRequest, contract: CommandContract) -> bool:
    """Return True when a declared input is missing or is not of its declared type; an unknown type never matches."""
    absent = [name for name, _ in contract.inputs if name not in request.inputs]
    return bool(absent) or not all(
        _INPUT_TYPES.get(kind, lambda _: False)(request.inputs[name]) for name, kind in contract.inputs
    )


_REFUSAL_RULES: Tuple[Tuple[Callable[[CommandRequest, CommandContract, Mapping], bool], str], ...] = (
    (lambda r, c, s: s.get("tenant", r.tenant) != r.tenant, "CMD-E006"),
    (lambda r, c, s: not set(c.permissions) <= set(r.permissions), "CMD-E002"),
    (lambda r, c, s: _bad_input(r, c), "CMD-E003"),
    (lambda r, c, s: c.requires_approval and not r.approval_ref and r.dry_run is False, "CMD-E004"),
)


def _refusal(request: CommandRequest, contract: Optional[CommandContract], state: Mapping) -> Optional[str]:
    """Return the first error code that refuses the request, or None."""
    if contract is None:
        return "CMD-E001"
    return next((code for hit, code in _REFUSAL_RULES if hit(request, contract, state)), None)


def _finish(receipt: Dict[str, Any], status: str, error: Optional[str], **extra: Any) -> Dict[str, Any]:
    """Close a receipt that ran nothing."""
    receipt.update(
        status=status,
        error=error,
        error_message=_COMMON_ERRORS.get(error) if error else None,
        executed=False,
        checks_ran=[],
        effects=[],
        **extra,
    )
    return receipt


def _effect_refusal(contract: CommandContract, effects: List[Any]) -> Optional[str]:
    """Return the error code for effects the contract does not allow a handler to report, or None."""
    if contract.operation_class == OperationClass.REPORT_ONLY and effects:
        return "CON-R001"
    return "CON-C004" if any(effect in contract.prohibited_effects for effect in effects) else None


def _refuse_effects(receipt: Dict[str, Any], error: str, effects: List[Any]) -> Dict[str, Any]:
    """Refuse a run after the fact, keeping the reported effects on the receipt so they can be undone."""
    receipt.update(status="refused", error=error, error_message=_EFFECT_ERRORS[error])
    receipt.update(executed=True, checks_ran=[], effects=effects)
    return receipt


def _execute(
    receipt: Dict[str, Any], contract: CommandContract, handler: Handler, request: CommandRequest, state: Mapping
) -> Dict[str, Any]:
    """Run a non-gated handler on a read-only view and keep only what it returned as evidence."""
    output = dict(handler(_freeze(dict(request.inputs)), _freeze(state)) or {})
    effects = list(output.get("effects") or [])
    refusal = _effect_refusal(contract, effects)
    if refusal:
        return _refuse_effects(receipt, refusal, effects)
    checks = list(output.get("checks_ran") or [])
    receipt.update(
        status="completed" if checks or output.get("result") is not None else "no_evidence",
        error=None,
        executed=True,
        checks_ran=checks,
        effects=effects,
        result=output.get("result"),
        evidence_digest=_digest(output),
        state_digest_after=_digest(state),
    )
    return receipt


def _run_gated(
    receipt: Dict[str, Any],
    contract: CommandContract,
    gated: GatedHandler,
    request: CommandRequest,
    state: Mapping,
    dry_run: bool,
) -> Dict[str, Any]:
    """Plan a gated command on a dry run, otherwise apply it with the request's approval reference."""
    inputs, view = _freeze(dict(request.inputs)), _freeze(state)
    if not dry_run:
        output = dict(gated.apply(inputs, view, str(request.approval_ref)) or {})
        effects = list(output.get("effects") or [])
        refusal = _effect_refusal(contract, effects)
        if refusal:
            return _refuse_effects(receipt, refusal, effects)
        return _close_gated(receipt, output, dry_run, approval_ref=request.approval_ref, rollback=contract.rollback)
    output = dict(gated.plan(inputs, view) or {})
    if output.get("effects"):
        return _finish(receipt, "refused", "CON-G004", planned_effects=list(contract.effects))
    return _close_gated(receipt, output, dry_run, planned_effects=list(contract.effects))


def _close_gated(receipt: Dict[str, Any], output: Mapping[str, Any], dry_run: bool, **extra: Any) -> Dict[str, Any]:
    """Record a gated handler's output; any failed check refuses the receipt with CMD-E007."""
    failed = any(not c.get("passed", False) for c in output.get("checks_ran") or [])
    status = "refused" if failed else ("dry_run_planned" if dry_run else "completed")
    _record(receipt, status, output, executed=not (dry_run or failed))
    receipt.update(extra)
    if failed:
        receipt.update(error="CMD-E007", error_message=_COMMON_ERRORS["CMD-E007"])
    return receipt


def _record(receipt: Dict[str, Any], status: str, output: Mapping[str, Any], executed: bool) -> None:
    """Copy a gated handler's checks, effects and result into the receipt."""
    receipt.update(
        status=status,
        error=None,
        error_message=None,
        executed=executed,
        checks_ran=list(output.get("checks_ran") or []),
        effects=list(output.get("effects") or []),
        result=output.get("result"),
        evidence_digest=_digest(dict(output)),
    )
