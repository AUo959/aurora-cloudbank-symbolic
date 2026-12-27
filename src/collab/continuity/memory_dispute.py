"""Memory disputes and arbitration decisions over sourced interpretive memory (issue #1527, phase 1).

Builds on the #1371 interpretive records instead of defining a second memory model: the
interpretations in a dispute are ``InterpretiveRecord`` entries. A dispute keeps every
interpretation it names. A decision is a new, append-only evidence record; it never
rewrites or erases a source or a competing interpretation. ``preserve_parallel`` and
``unresolved`` are valid outcomes. A score can inform review but is never a verdict.
L2 simulation doctrine (for example the Thermax precedent) cannot reach L1 authority
through a dispute or a decision. Nothing here writes to a store, deletes, contains or
adjudicates on its own.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from .ids import IdentifierError, require_aware
from .interpretive import DERIVED_KINDS, InterpretiveRecord, RecordKind
from .policy import Problem

DISPUTE_RECORD_VERSION = "aurora.continuity_memory_dispute/0.1"


class ConflictType(str, Enum):
    DIVERGENT_INTERPRETATION = "divergent_interpretation"
    PROVENANCE_CONFLICT = "provenance_conflict"
    UNAUTHORIZED_MODIFICATION = "unauthorized_modification"
    SUSPECTED_OBFUSCATION = "suspected_obfuscation"
    DELETION_DISPUTE = "deletion_dispute"
    IDENTITY_BOUNDARY = "identity_boundary"
    OTHER = "other"


class DisputeStatus(str, Enum):
    OPEN = "open"
    PAUSED = "paused"
    UNDER_REVIEW = "under_review"
    ADJUDICATED = "adjudicated"
    APPEALED = "appealed"
    UNRESOLVED = "unresolved"
    CLOSED = "closed"


class Layer(str, Enum):
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class ArbiterType(str, Enum):
    ARBITRATION_PANEL = "arbitration_panel"
    HUMAN_OPERATOR = "human_operator"
    GOVERNED_PROCESS = "governed_process"


class Outcome(str, Enum):
    PRESERVE_PARALLEL = "preserve_parallel"
    PREFER_INTERPRETATION = "prefer_interpretation"
    SUPERSEDE_INTERPRETATION = "supersede_interpretation"
    REDACT = "redact"
    QUARANTINE = "quarantine"
    REJECT = "reject"
    UNRESOLVED = "unresolved"


# Downstream steps a decision may request. Each is only a request: the owning lane acts.
REQUESTABLE_ACTIONS = frozenset({
    "mark_preferred", "mark_superseded", "request_redaction", "request_quarantine",
    "notify_owner", "open_appeal", "request_l1_review",
})
# Steps no decision may request, because they rewrite history or cross separation of duties.
FORBIDDEN_ACTIONS = frozenset({
    "delete_source", "delete_interpretation", "rewrite_memory", "reconstruct_memory",
    "investigate", "contain", "promote_to_canon", "grant_l1_authority",
})
REVIEW_REQUIRED = frozenset({ConflictType.SUSPECTED_OBFUSCATION, ConflictType.UNAUTHORIZED_MODIFICATION})
NEEDS_TARGET = frozenset({Outcome.PREFER_INTERPRETATION, Outcome.SUPERSEDE_INTERPRETATION})


@dataclass(frozen=True)
class MemoryDispute:
    dispute_id: str
    memory_ref: str
    interpretation_refs: tuple[str, ...]
    conflict_type: ConflictType
    status: DisputeStatus
    source_layer: Layer
    created_at: datetime
    evidence_refs: tuple[str, ...] = ()
    policy_refs: tuple[str, ...] = ()
    consent_refs: tuple[str, ...] = ()
    score_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class ArbitrationDecision:
    decision_id: str
    dispute_id: str
    arbiter_type: ArbiterType
    outcome: Outcome
    rationale: str
    created_at: datetime
    evidence_refs: tuple[str, ...] = ()
    policy_refs: tuple[str, ...] = ()
    target_interpretation: str | None = None
    appeal_available: bool = True
    downstream_actions: tuple[str, ...] = ()
    supersedes_decision: str | None = None


def _time(owner: str, value: datetime) -> list[Problem]:
    try:
        require_aware(value, "created_at")
    except IdentifierError:
        return [Problem("DSP-P002", f"{owner}: created_at must carry a timezone")]
    return []


def _ref_problems(d: MemoryDispute, by_id: dict[str, InterpretiveRecord]) -> list[Problem]:
    out: list[Problem] = []
    memory = by_id.get(d.memory_ref)
    if memory is None or memory.kind is not RecordKind.RAW_REFERENCE:
        out.append(Problem("DSP-P003", f"{d.dispute_id}: memory_ref must name a raw-reference record"))
    for ref in d.interpretation_refs:
        record = by_id.get(ref)
        if record is None or record.kind not in DERIVED_KINDS:
            out.append(Problem("DSP-P004", f"{d.dispute_id}: {ref} is not a known interpretation"))
    return out


def _dispute_problems(d: MemoryDispute, by_id: dict[str, InterpretiveRecord]) -> list[Problem]:
    out = _time(d.dispute_id, d.created_at) + _ref_problems(d, by_id)
    minimum = 2 if d.conflict_type is ConflictType.DIVERGENT_INTERPRETATION else 1
    if len(set(d.interpretation_refs)) < minimum:
        out.append(Problem("DSP-P005", f"{d.dispute_id}: {d.conflict_type.value} needs {minimum} interpretation(s)"))
    if d.conflict_type in REVIEW_REQUIRED and not d.evidence_refs:
        out.append(Problem("DSP-P006", f"{d.dispute_id}: {d.conflict_type.value} must carry its evidence"))
    if d.conflict_type is ConflictType.IDENTITY_BOUNDARY and not d.consent_refs:
        out.append(Problem("DSP-P007", f"{d.dispute_id}: an identity-boundary dispute must cite its consent records"))
    return out


def _action_problems(dec: ArbitrationDecision, dispute: MemoryDispute) -> list[Problem]:
    out: list[Problem] = []
    for action in dec.downstream_actions:
        if action in FORBIDDEN_ACTIONS:
            out.append(Problem("DSP-D004", f"{dec.decision_id}: {action} is never a decision's to request"))
        elif action not in REQUESTABLE_ACTIONS:
            out.append(Problem("DSP-D005", f"{dec.decision_id}: unknown downstream action {action}"))
    if dispute.source_layer is Layer.L2 and "request_l1_review" in dec.downstream_actions and not dec.policy_refs:
        out.append(Problem("DSP-D006", f"{dec.decision_id}: L2 doctrine reaches L1 only through a cited policy"))
    return out


def _basis_problems(dec: ArbitrationDecision, dispute: MemoryDispute) -> list[Problem]:
    out: list[Problem] = []
    basis = set(dec.evidence_refs) - set(dispute.score_refs)
    if dec.outcome not in (Outcome.PRESERVE_PARALLEL, Outcome.UNRESOLVED) and not basis:
        out.append(Problem("DSP-D007", f"{dec.decision_id}: a score is not a verdict; cite evidence beyond scores"))
    if dec.outcome in NEEDS_TARGET and dec.target_interpretation not in dispute.interpretation_refs:
        out.append(Problem("DSP-D008", f"{dec.decision_id}: {dec.outcome.value} must name one of the disputed interpretations"))
    if not dec.rationale.strip():
        out.append(Problem("DSP-D009", f"{dec.decision_id}: needs a rationale"))
    return out


def _sequence_problems(dec: ArbitrationDecision, prior: list[ArbitrationDecision]) -> list[Problem]:
    out: list[Problem] = []
    if prior and dec.supersedes_decision not in {e.decision_id for e in prior}:
        out.append(Problem("DSP-D002", f"{dec.decision_id}: a later decision must name the one it follows"))
    if dec.supersedes_decision and not any(e.appeal_available for e in prior):
        out.append(Problem("DSP-D003", f"{dec.decision_id}: the earlier decision allowed no appeal"))
    return out


def _decision_problems(dec: ArbitrationDecision, disputes: dict[str, MemoryDispute],
                       earlier: dict[str, ArbitrationDecision]) -> list[Problem]:
    out = _time(dec.decision_id, dec.created_at)
    dispute = disputes.get(dec.dispute_id)
    if dispute is None:
        return out + [Problem("DSP-D001", f"{dec.decision_id}: unknown dispute {dec.dispute_id}")]
    prior = [e for e in earlier.values() if e.dispute_id == dec.dispute_id]
    return out + _sequence_problems(dec, prior) + _action_problems(dec, dispute) + _basis_problems(dec, dispute)


def validate(records: Sequence[InterpretiveRecord], disputes: Sequence[MemoryDispute],
             decisions: Sequence[ArbitrationDecision]) -> list[Problem]:
    """Validate disputes and an append-only decision log. Reads only."""
    by_id = {r.memory_id: r for r in records}
    problems: list[Problem] = []
    by_dispute: dict[str, MemoryDispute] = {}
    for dispute in disputes:
        if dispute.dispute_id in by_dispute:
            problems.append(Problem("DSP-P001", f"{dispute.dispute_id}: duplicate dispute ID"))
        by_dispute[dispute.dispute_id] = dispute
        problems += _dispute_problems(dispute, by_id)
    earlier: dict[str, ArbitrationDecision] = {}
    for decision in decisions:
        if decision.decision_id in earlier:
            problems.append(Problem("DSP-D010", f"{decision.decision_id}: decisions are append-only; ID reused"))
            continue
        problems += _decision_problems(decision, by_dispute, earlier)
        earlier[decision.decision_id] = decision
    return problems


def current_state(dispute: MemoryDispute, decisions: Sequence[ArbitrationDecision]) -> dict[str, object]:
    """Project where a dispute stands without changing any record: every interpretation stays listed."""
    log = [d for d in decisions if d.dispute_id == dispute.dispute_id]
    state: dict[str, object] = {
        "dispute_id": dispute.dispute_id,
        "interpretations": list(dispute.interpretation_refs),
        "decisions": [d.decision_id for d in log],
        "outcome": None,
        "preferred": None,
        "appeal_available": True,
        "source_layer": dispute.source_layer.value,
        "grants_l1_authority": False,
    }
    if log:
        latest = log[-1]
        preferred = latest.outcome is Outcome.PREFER_INTERPRETATION
        state.update(outcome=latest.outcome.value, appeal_available=latest.appeal_available,
                     preferred=latest.target_interpretation if preferred else None)
    return state
