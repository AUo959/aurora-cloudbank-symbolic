"""Sourced interpretive memory records and their validation (issue #1371, phase 1).

An interpretive record is a raw-content reference, a summary, a perspective or a
hypothesis, always with its sources, creator, time, confidence and verification
state. A summary is never canonical truth: it names what it condenses, and a
compression manifest names what it left out without claiming the omitted content
is retained. Drift and canonical conflicts are recorded and surfaced, never
silently reconciled. Nothing here writes to a store or claims model-internal memory.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .entities import VerificationStatus
from .ids import IdentifierError, require_aware
from .policy import Problem

INTERPRETIVE_RECORD_VERSION = "aurora.continuity_interpretive/0.1"


class RecordKind(str, Enum):
    """What the record is; only raw references point at original content."""

    RAW_REFERENCE = "raw_reference"
    SUMMARY = "summary"
    PERSPECTIVE = "perspective"
    HYPOTHESIS = "hypothesis"


class Disposition(str, Enum):
    """Lifecycle disposition; each is a distinct operation."""

    ACTIVE = "active"
    ARCHIVED = "archived"
    SUPERSEDED = "superseded"
    REDACTED = "redacted"
    PURGE_REQUESTED = "purge_requested"


class DriftSeverity(str, Enum):
    """Severity of a drift annotation."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ReviewStatus(str, Enum):
    """Open or closed state of a drift or conflict record. There is no automatic resolution."""

    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    REMEDIATED = "remediated"
    DISMISSED = "dismissed"


DERIVED_KINDS = frozenset({RecordKind.SUMMARY, RecordKind.PERSPECTIVE, RecordKind.HYPOTHESIS})
CLOSED_STATUSES = frozenset({ReviewStatus.REMEDIATED, ReviewStatus.DISMISSED})


@dataclass(frozen=True)
class SourceRef:
    """A pointer to what a record rests on: another record or an artifact."""

    ref: str
    digest: Optional[str] = None
    locator: Optional[str] = None


@dataclass(frozen=True)
class OmittedItem:
    """Material a compression left out. ``retained`` says whether it is still stored elsewhere."""

    ref: str
    reason: str
    retained: bool
    retained_at: Optional[str] = None


@dataclass(frozen=True)
class CompressionManifest:
    """What a summary condensed and what it omitted."""

    condensed: Tuple[str, ...]
    omitted: Tuple[OmittedItem, ...] = ()


@dataclass(frozen=True)
class DriftAnnotation:
    """A detected divergence with its detector, evidence, severity, status and remediation."""

    detector: str
    evidence: Tuple[str, ...]
    severity: DriftSeverity
    status: ReviewStatus = ReviewStatus.OPEN
    remediation: Optional[str] = None


@dataclass(frozen=True)
class CanonConflict:
    """An interpretation that diverges from a canonical fact; surfaced, never auto-reconciled."""

    canonical_ref: str
    claim: str
    canonical_statement_ref: str
    status: ReviewStatus = ReviewStatus.OPEN
    resolution_ref: Optional[str] = None


@dataclass(frozen=True)
class InterpretiveRecord:
    """One sourced interpretive record."""

    memory_id: str
    kind: RecordKind
    creator: str
    created_at: datetime
    sources: Tuple[SourceRef, ...] = ()
    confidence: Optional[float] = None
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    disposition: Disposition = Disposition.ACTIVE
    context_ids: Tuple[str, ...] = ()
    content_ref: Optional[str] = None
    text: Optional[str] = None
    superseded_by: Optional[str] = None
    compression: Optional[CompressionManifest] = None
    drift: Tuple[DriftAnnotation, ...] = ()
    conflicts: Tuple[CanonConflict, ...] = ()
    origin: str = ""
    legacy: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to the v0.1 JSON shape."""
        return {
            "record_version": INTERPRETIVE_RECORD_VERSION,
            "memory_id": self.memory_id,
            "kind": self.kind.value,
            "creator": self.creator,
            "created_at": self.created_at.isoformat() if isinstance(self.created_at, datetime) else self.created_at,
            "sources": [vars(s) for s in self.sources],
            "confidence": self.confidence,
            "verification_status": self.verification_status.value,
            "disposition": self.disposition.value,
            "context_ids": list(self.context_ids),
            "content_ref": self.content_ref,
            "has_text": self.text is not None,
            "superseded_by": self.superseded_by,
            "compression": _compression_dict(self.compression),
            "drift": [_drift_dict(d) for d in self.drift],
            "conflicts": [_conflict_dict(c) for c in self.conflicts],
            "origin": self.origin,
        }


def _compression_dict(manifest: Optional[CompressionManifest]) -> Optional[Dict[str, Any]]:
    """Serialize a compression manifest."""
    if manifest is None:
        return None
    return {"condensed": list(manifest.condensed), "omitted": [vars(o) for o in manifest.omitted]}


def _drift_dict(d: DriftAnnotation) -> Dict[str, Any]:
    """Serialize a drift annotation."""
    return {
        "detector": d.detector,
        "evidence": list(d.evidence),
        "severity": d.severity.value,
        "status": d.status.value,
        "remediation": d.remediation,
    }


def _conflict_dict(c: CanonConflict) -> Dict[str, Any]:
    """Serialize a canonical conflict."""
    return {
        "canonical_ref": c.canonical_ref,
        "claim": c.claim,
        "canonical_statement_ref": c.canonical_statement_ref,
        "status": c.status.value,
        "resolution_ref": c.resolution_ref,
    }


def _p(record: InterpretiveRecord, code: str, message: str) -> Problem:
    """Return a problem tagged with the record ID."""
    return Problem(code, f"{record.memory_id}: {message}")


def _time_problems(record: InterpretiveRecord) -> List[Problem]:
    """Check that created_at carries a timezone."""
    try:
        require_aware(record.created_at, "created_at")
    except IdentifierError:
        return [_p(record, "MEM-P002", "created_at must carry a timezone")]
    return []


def _confidence_ok(confidence: Optional[float]) -> bool:
    """Return True when confidence is unset or between 0 and 1."""
    return confidence is None or 0.0 <= confidence <= 1.0


def provenance_problems(record: InterpretiveRecord) -> List[Problem]:
    """Check identity, creator, time, confidence and sources."""
    problems = _time_problems(record)
    if not record.memory_id or not record.creator:
        problems.append(_p(record, "MEM-P001", "needs a memory ID and a creator"))
    if not _confidence_ok(record.confidence):
        problems.append(_p(record, "MEM-P003", "confidence must be between 0 and 1"))
    if not record.sources and record.content_ref is None:
        problems.append(_p(record, "MEM-P004", "cites no source and no content reference"))
    if record.verification_status is VerificationStatus.VERIFIED and record.kind in DERIVED_KINDS:
        problems.append(_p(record, "MEM-P005", "a derived record cannot be verified by itself; verify its sources"))
    return problems


def _summary_problems(record: InterpretiveRecord) -> List[Problem]:
    """Check that a summary names what it condenses and is honest about omissions."""
    if record.kind is not RecordKind.SUMMARY:
        return []
    if record.compression is None:
        return [_p(record, "MEM-L001", "summary has no compression manifest")]
    problems = []
    source_refs = {s.ref for s in record.sources}
    if not set(record.compression.condensed) <= source_refs:
        problems.append(_p(record, "MEM-L002", "condensed items must also be cited as sources"))
    for item in record.compression.omitted:
        if item.retained and not item.retained_at:
            problems.append(_p(record, "MEM-L003", f"omitted {item.ref} claims retention without saying where"))
    return problems


def lineage_problems(record: InterpretiveRecord, known: Set[str]) -> List[Problem]:
    """Check source lineage against the record set and summary manifests."""
    problems = []
    for source in record.sources:
        if source.ref == record.memory_id:
            problems.append(_p(record, "MEM-L004", "cites itself as a source"))
        elif source.ref not in known and not (source.digest or source.locator):
            problems.append(_p(record, "MEM-L005", f"source {source.ref} is neither a known record nor located"))
    if record.disposition is Disposition.SUPERSEDED and record.superseded_by not in known:
        problems.append(_p(record, "MEM-L006", "superseded record must name a known replacement"))
    return problems + _summary_problems(record)


def _disposition_problems(record: InterpretiveRecord) -> List[Problem]:
    """Check that redacted and purge-requested records do not still carry their text."""
    if record.disposition in (Disposition.REDACTED, Disposition.PURGE_REQUESTED) and record.text is not None:
        return [_p(record, "MEM-D001", f"{record.disposition.value} record still carries text")]
    return []


def _drift_problems(record: InterpretiveRecord) -> List[Problem]:
    """Check each drift annotation has a detector and evidence, and a closure reference when closed."""
    problems = []
    for d in record.drift:
        if not d.detector or not d.evidence:
            problems.append(_p(record, "MEM-R001", "drift needs a detector and evidence"))
        if d.status in CLOSED_STATUSES and not d.remediation:
            problems.append(_p(record, "MEM-R002", f"{d.status.value} drift needs a remediation or closure reference"))
    return problems


def review_problems(record: InterpretiveRecord) -> List[Problem]:
    """Check drift and conflict records are complete and that closures carry a reference."""
    problems = _drift_problems(record)
    for c in record.conflicts:
        if c.status in CLOSED_STATUSES and not c.resolution_ref:
            problems.append(_p(record, "MEM-R003", f"conflict with {c.canonical_ref} closed without a resolution"))
    return problems + _disposition_problems(record)


def validate_records(records: Sequence[InterpretiveRecord]) -> List[Problem]:
    """Validate a record set. Reads only."""
    known = {r.memory_id for r in records}
    problems: List[Problem] = []
    seen: Set[str] = set()
    for record in records:
        if record.memory_id in seen:
            problems.append(_p(record, "MEM-P006", "duplicate memory ID"))
        seen.add(record.memory_id)
        problems += provenance_problems(record) + lineage_problems(record, known) + review_problems(record)
    return problems


def open_reviews(records: Sequence[InterpretiveRecord]) -> Dict[str, List[Dict[str, Any]]]:
    """List open drift and conflict records so they are surfaced, not reconciled."""
    drift = [
        {"memory_id": r.memory_id, **_drift_dict(d)}
        for r in records
        for d in r.drift
        if d.status not in CLOSED_STATUSES
    ]
    conflicts = [
        {"memory_id": r.memory_id, **_conflict_dict(c)}
        for r in records
        for c in r.conflicts
        if c.status not in CLOSED_STATUSES
    ]
    return {"drift": drift, "conflicts": conflicts}


def report(records: Sequence[InterpretiveRecord]) -> Dict[str, Any]:
    """Build a read-only report over a record set."""
    problems = validate_records(records)
    by_kind: Dict[str, int] = {}
    for record in records:
        by_kind[record.kind.value] = by_kind.get(record.kind.value, 0) + 1
    return {
        "report_version": "aurora.continuity_interpretive_report/0.1",
        "mode": "read_only",
        "counts": {"records": len(records), "by_kind": by_kind, "problems": len(problems)},
        "problems": [p.to_dict() for p in problems],
        "open_reviews": open_reviews(records),
        "records": [r.to_dict() for r in records],
    }
