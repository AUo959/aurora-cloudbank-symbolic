"""Replay and selective-inheritance declarations and their validation (issue #1378, phase 1).

A declaration describes a proposed replay or inheritance; validating it performs
nothing. Replay kind, determinism, source layer, execution mode and evidence
authority are separate fields. Replay preserves the source layer and execution
mode: L1 institutional rehearsal stays L1 and GUMAS or scenario-world simulation
stays L2. Full-runtime replay is representable but always refused in this phase.
Inheritance is provenance, not permission: consent and authorization map to
issue #1380 and ORIONCORE ``docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md``.
A passing result means the declaration conforms, never that replay happened.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, FrozenSet, List, Mapping, Sequence

from .classification import EvidenceAuthority, ExecutionMode, Layer
from .ids import IdentifierError, is_object_id, parse_timestamp, require_aware
from .package import is_sha256
from .policy import Problem
from .policy_records import find_plaintext_secrets

REPLAY_VERSION = "aurora.continuity_replay/0.1"
INHERITANCE_VERSION = "aurora.continuity_inheritance/0.1"

REPLAY_KINDS = frozenset({"none", "documentary", "contextual", "simulation", "full_runtime"})
DETERMINISM = frozenset({"not_applicable", "deterministic", "nondeterministic", "unknown"})
INHERITANCE_MODES = frozenset(
    {"none", "reference_only", "selective", "full_context", "checkpoint_based", "policy_filtered"}
)
L2_SYSTEMS = frozenset({"gumas", "scenario_world"})
EXECUTING_KINDS = frozenset({"simulation", "full_runtime"})
DETERMINISM_EVIDENCE = ("inputs_digest", "versions", "equivalence_contract", "reproduced_output_digest")
REPLAY_FIELDS = (
    "replay_kind",
    "determinism_status",
    "source_layer",
    "execution_mode",
    "evidence_authority",
    "entry_checkpoint",
    "deliverables",
    "dependencies",
    "initialization_order",
    "validation_steps",
    "non_reproducible",
    "external_calls",
    "requirements",
    "side_effects",
    "confirmation_gates",
    "limitations",
    "success_criteria",
)
NON_TRANSFERABLE: FrozenSet[str] = frozenset(
    {
        "plaintext_secrets",
        "credentials",
        "environment_tokens",
        "revoked_permissions",
        "expired_authorizations",
        "restricted_ip",
        "non_transferable",
        "l1_operational_authority",
        "unverified_provenance",
    }
)
SENSITIVE_SCOPES: FrozenSet[str] = frozenset(
    {"personal_data", "private_communications", "identity_linked_memory", "cross_user_context", "cross_tenant_context"}
)
CONFLICT_POLICIES = frozenset({"parent_wins", "child_wins", "stage_for_review", "reject"})
REVOCATION_BEHAVIORS = frozenset({"withdraw_inherited", "freeze_and_flag", "stage_for_review"})
INHERITANCE_FIELDS = (
    "inheritance_mode",
    "parent_object_id",
    "included_scopes",
    "excluded_scopes",
    "conflict_policy",
    "revocation_behavior",
    "tenant",
    "source_classification",
    "resulting_classification",
)


def enum_problem(code: str, name: str, value: Any, allowed: Any) -> List[Problem]:
    """Return a problem when value is not one of allowed."""
    values = {m.value for m in allowed} if isinstance(allowed, type) else allowed
    return [] if value in values else [Problem(code, f"{name} {value!r} is not one of {sorted(values)}")]


def missing_fields(decl: Mapping[str, Any], fields: Sequence[str], code: str) -> List[Problem]:
    """Return one problem listing absent fields. Empty lists count as declared."""
    absent = [f for f in fields if f not in decl or decl[f] is None]
    return [Problem(code, f"undeclared fields: {', '.join(absent)}")] if absent else []


def _dimension_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Check each independent replay dimension against its own vocabulary."""
    return (
        enum_problem("REP-D001", "replay_kind", decl.get("replay_kind"), REPLAY_KINDS)
        + enum_problem("REP-D002", "determinism_status", decl.get("determinism_status"), DETERMINISM)
        + enum_problem("REP-D003", "source_layer", decl.get("source_layer"), Layer)
        + enum_problem("REP-D004", "execution_mode", decl.get("execution_mode"), ExecutionMode)
        + enum_problem("REP-D005", "evidence_authority", decl.get("evidence_authority"), EvidenceAuthority)
    )


def _layer_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Keep the source layer and execution mode; refuse relabeling by metadata."""
    problems = []
    layer = decl.get("source_layer")
    if decl.get("result_layer", layer) != layer:
        problems.append(Problem("REP-L001", "replay cannot move a record to another layer"))
    if decl.get("result_execution_mode", decl.get("execution_mode")) != decl.get("execution_mode"):
        problems.append(Problem("REP-L002", "replay cannot change execution mode"))
    if decl.get("source_system") in L2_SYSTEMS and layer != Layer.L2.value:
        problems.append(Problem("REP-L003", "GUMAS and scenario-world simulation stay L2"))
    rehearsal = ExecutionMode.L1_SIMULATED_INSTITUTIONAL_REHEARSAL.value
    if decl.get("execution_mode") == rehearsal and layer != Layer.L1.value:
        problems.append(Problem("REP-L004", "L1 institutional rehearsal stays L1"))
    return problems


def _determinism_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Require structured evidence for a deterministic claim."""
    if decl.get("determinism_status") != "deterministic":
        return []
    evidence = decl.get("determinism_evidence") or {}
    absent = [k for k in DETERMINISM_EVIDENCE if not evidence.get(k)]
    if decl.get("replay_kind") == "simulation" and evidence.get("seed") in (None, ""):
        absent.append("seed")  # 0 is a valid seed
    return [Problem("REP-T001", f"deterministic claim lacks evidence: {', '.join(absent)}")] if absent else []


def _kind_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Refuse full runtime, and keep documentary and contextual replay free of execution."""
    kind = decl.get("replay_kind")
    if kind == "full_runtime":
        return [Problem("REP-K001", "full-runtime replay is unsupported until implementation evidence exists")]
    if kind not in EXECUTING_KINDS and (decl.get("side_effects") or decl.get("executes")):
        return [Problem("REP-K002", f"{kind} replay is inspection or context only and cannot have side effects")]
    if kind == "contextual" and decl.get("restores_model_state"):
        return [Problem("REP-K003", "contextual replay cannot claim hidden model-state recovery")]
    return []


def _gated_effects(decl: Mapping[str, Any]) -> set:
    """Return the effect names that have a confirmation gate."""
    return {g.get("effect") for g in decl.get("confirmation_gates") or [] if isinstance(g, Mapping)}


def _ungated_irreversible(decl: Mapping[str, Any]) -> List[str]:
    """Return irreversible effects with no confirmation gate."""
    gates = _gated_effects(decl)
    effects = [e for e in decl.get("side_effects") or [] if isinstance(e, Mapping)]
    return [str(e.get("name")) for e in effects if e.get("irreversible") and e.get("name") not in gates]


def _side_effect_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Every external call must be matched by a declared effect, and irreversible effects need a gate."""
    problems = []
    if decl.get("external_calls") and not decl.get("side_effects"):
        problems.append(Problem("REP-S001", "external calls declared with no side effects: hidden side effects"))
    for name in _ungated_irreversible(decl):
        problems.append(Problem("REP-S002", f"irreversible effect {name!r} has no confirmation gate"))
    if decl.get("replay_kind") in EXECUTING_KINDS and not decl.get("termination"):
        problems.append(Problem("REP-S003", "executing replay must declare rollback or safe termination"))
    return problems


def _checkpoint_problems(checkpoint: Any) -> List[Problem]:
    """Map the entry point to an issue #1374 checkpoint ID and manifest digest."""
    if not isinstance(checkpoint, Mapping):
        return [Problem("REP-C001", "entry_checkpoint must name a checkpoint_id and manifest_digest")]
    ok = is_object_id(checkpoint.get("checkpoint_id")) and is_sha256(checkpoint.get("manifest_digest"))
    return [] if ok else [Problem("REP-C001", "entry_checkpoint needs a UUIDv7 checkpoint_id and SHA-256 digest")]


def validate_replay(decl: Mapping[str, Any]) -> List[Problem]:
    """Validate a replay declaration. Nothing is imported, restored or run."""
    problems = missing_fields(decl, REPLAY_FIELDS, "REP-F001") + _dimension_problems(decl)
    if decl.get("replay_kind") != "none":
        problems += _checkpoint_problems(decl.get("entry_checkpoint"))
    for check in (_layer_problems, _determinism_problems, _kind_problems, _side_effect_problems):
        problems += check(decl)
    return problems + find_plaintext_secrets(decl)


def _scope_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Fail closed on non-transferable classes and on overlapping include and exclude lists."""
    included = set(decl.get("included_scopes") or [])
    excluded = set(decl.get("excluded_scopes") or [])
    problems = []
    blocked = sorted(included & NON_TRANSFERABLE)
    if blocked:
        problems.append(Problem("INH-N001", f"non-transferable scopes cannot be inherited: {blocked}"))
    if included & excluded:
        problems.append(Problem("INH-N002", f"scopes both included and excluded: {sorted(included & excluded)}"))
    if decl.get("inheritance_mode") == "full_context" and not excluded >= NON_TRANSFERABLE:
        problems.append(Problem("INH-N003", "full-context inheritance must exclude every non-transferable class"))
    return problems


def live_ref(ref: Any, now: datetime, name: str) -> List[Problem]:
    """Check a consent or authorization reference is present, unrevoked and unexpired."""
    if not isinstance(ref, Mapping) or not ref.get("ref"):
        return [Problem("INH-A001", f"{name} reference required")]
    if ref.get("revoked"):
        return [Problem("INH-A002", f"{name} revoked")]
    try:
        expired = parse_timestamp(str(ref.get("expires_at")), "expires_at") <= now
    except IdentifierError:
        return [Problem("INH-A003", f"{name} needs a timezone-aware expires_at")]
    return [Problem("INH-A002", f"{name} expired")] if expired else []


def _authority_problems(decl: Mapping[str, Any], now: datetime) -> List[Problem]:
    """Sensitive or cross-boundary inheritance needs live consent and authorization references."""
    included = set(decl.get("included_scopes") or [])
    problems = []
    sensitive = bool(included & SENSITIVE_SCOPES)
    if sensitive or decl.get("inheritance_mode") not in ("none", "reference_only"):
        problems += live_ref(decl.get("authorization"), now, "authorization")
    if sensitive:
        problems += live_ref(decl.get("consent"), now, "consent")
    if decl.get("target_tenant", decl.get("tenant")) != decl.get("tenant"):
        problems.append(Problem("INH-A004", "cross-tenant inheritance is refused in this phase"))
    return problems


def _inheritance_shape_problems(decl: Mapping[str, Any]) -> List[Problem]:
    """Check modes, parent identity, conflict and revocation behavior, and classifications."""
    problems = enum_problem("INH-D001", "inheritance_mode", decl.get("inheritance_mode"), INHERITANCE_MODES)
    problems += enum_problem("INH-D002", "conflict_policy", decl.get("conflict_policy"), CONFLICT_POLICIES)
    problems += enum_problem("INH-D003", "revocation_behavior", decl.get("revocation_behavior"), REVOCATION_BEHAVIORS)
    if not is_object_id(decl.get("parent_object_id")):
        problems.append(Problem("INH-D004", "parent_object_id must be a #1368 UUIDv7 object ID"))
    source = decl.get("source_classification") or {}
    result = decl.get("resulting_classification") or {}
    if source.get("layer") != result.get("layer") or source.get("execution_mode") != result.get("execution_mode"):
        problems.append(Problem("INH-L001", "inheritance cannot change layer or execution mode"))
    if decl.get("inheritance_mode") == "checkpoint_based":
        problems += _checkpoint_problems(decl.get("inheritance_checkpoint"))
    if decl.get("copies_content"):
        problems.append(Problem("INH-D005", "inherited content is referenced, not copied, in this phase"))
    return problems


def validate_inheritance(decl: Mapping[str, Any], now: datetime) -> List[Problem]:
    """Validate an inheritance declaration at time now. Nothing is transferred."""
    now = require_aware(now, "now")
    problems = missing_fields(decl, INHERITANCE_FIELDS, "INH-F001") + _inheritance_shape_problems(decl)
    problems += _scope_problems(decl) + _authority_problems(decl, now)
    return problems + find_plaintext_secrets(decl)


def validation_result(kind: str, problems: List[Problem]) -> Dict[str, Any]:
    """Return a result that says the declaration conforms or not, and that nothing was performed."""
    return {
        "declaration": kind,
        "declaration_conforms": not problems,
        "replay_performed": False,
        "transfer_performed": False,
        "problems": [p.to_dict() for p in problems],
    }
