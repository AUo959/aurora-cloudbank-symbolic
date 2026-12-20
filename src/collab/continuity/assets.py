"""Continuity Asset Registry backed by the Insight Ledger (issue #1368, phase 2).

Assets are concepts, decisions, risks, designs and other intended work that need
an explicit lifecycle disposition so they are not lost and rediscovered. Every
disposition change is an append-only event in the existing Insight Ledger, which
stays the only integrity-bearing store. The current state of each asset is a
projection rebuilt from those events.

Evidence gates: ``implemented`` requires structured implementation evidence and
``validated`` requires acceptance evidence. A conversation statement, capsule
summary, or documentation-only claim is not accepted as either.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from modules.insight_ledger.ledger_core import InsightLedger
from modules.insight_ledger.schemas import AuditQuery, InsightRecord, InsightType

from .classification import StateClassification
from .ids import new_object_id, parse_timestamp, require_aware, require_namespace, require_object_id, utc_now

LEDGER_SOURCE = "continuity_asset_registry"
LEDGER_PAGE = 10_000
STALE_UNRESOLVED_AFTER = timedelta(days=90)


class AssetType(str, Enum):
    """Kinds of continuity asset."""

    CONCEPT = "concept"
    REQUIREMENT = "requirement"
    DESIGN = "design"
    CODE = "code"
    CONFIGURATION = "configuration"
    DATASET = "dataset"
    BENCHMARK = "benchmark"
    FILE = "file"
    SCENARIO = "scenario"
    DECISION = "decision"
    RISK = "risk"
    QUESTION = "question"
    DEPENDENCY = "dependency"
    TERMINOLOGY = "terminology"


class Disposition(str, Enum):
    """Lifecycle disposition of an asset."""

    UNRESOLVED = "unresolved"
    PROPOSED = "proposed"
    UNDER_REVIEW = "under_review"
    DEFERRED = "deferred"
    IMPLEMENTED = "implemented"
    VALIDATED = "validated"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"
    BLOCKED = "blocked"


RESTORED_EVENT = "asset.restored"
RESTORE_REVERTED_EVENT = "asset.restore_reverted"


class AssetEvent(str, Enum):
    """Append-only disposition events."""

    CREATED = "asset.created"
    PROPOSED = "asset.proposed"
    REVIEW_STARTED = "asset.review_started"
    DEFERRED = "asset.deferred"
    BLOCKED = "asset.blocked"
    IMPLEMENTED = "asset.implemented"
    VALIDATED = "asset.validated"
    REJECTED = "asset.rejected"
    SUPERSEDED = "asset.superseded"
    ARCHIVED = "asset.archived"


class EvidenceKind(str, Enum):
    """Typed evidence. Only implementation and acceptance evidence can open a gate."""

    IMPLEMENTATION = "implementation"
    ACCEPTANCE = "acceptance"
    TEST_RESULT = "test_result"
    REVIEW = "review"
    REFERENCE = "reference"
    STATEMENT = "statement"


D = Disposition
EVENT_TARGET: Dict[AssetEvent, Disposition] = {
    AssetEvent.CREATED: D.UNRESOLVED,
    AssetEvent.PROPOSED: D.PROPOSED,
    AssetEvent.REVIEW_STARTED: D.UNDER_REVIEW,
    AssetEvent.DEFERRED: D.DEFERRED,
    AssetEvent.BLOCKED: D.BLOCKED,
    AssetEvent.IMPLEMENTED: D.IMPLEMENTED,
    AssetEvent.VALIDATED: D.VALIDATED,
    AssetEvent.REJECTED: D.REJECTED,
    AssetEvent.SUPERSEDED: D.SUPERSEDED,
    AssetEvent.ARCHIVED: D.ARCHIVED,
}

_OPEN = {D.PROPOSED, D.UNDER_REVIEW, D.DEFERRED, D.BLOCKED, D.REJECTED, D.SUPERSEDED, D.ARCHIVED}
ALLOWED_TRANSITIONS: Dict[Disposition, frozenset] = {
    D.UNRESOLVED: frozenset(_OPEN | {D.IMPLEMENTED}),
    D.PROPOSED: frozenset((_OPEN - {D.PROPOSED}) | {D.IMPLEMENTED}),
    D.UNDER_REVIEW: frozenset((_OPEN - {D.UNDER_REVIEW}) | {D.IMPLEMENTED}),
    D.DEFERRED: frozenset(_OPEN - {D.DEFERRED}),
    D.BLOCKED: frozenset(_OPEN - {D.BLOCKED}),
    D.IMPLEMENTED: frozenset({D.VALIDATED, D.UNDER_REVIEW, D.SUPERSEDED, D.ARCHIVED}),
    D.VALIDATED: frozenset({D.SUPERSEDED, D.ARCHIVED}),
    D.REJECTED: frozenset({D.PROPOSED, D.ARCHIVED}),
    D.SUPERSEDED: frozenset({D.ARCHIVED}),
    D.ARCHIVED: frozenset({D.PROPOSED}),
}
OPEN_DISPOSITIONS = frozenset({D.UNRESOLVED, D.PROPOSED, D.UNDER_REVIEW, D.DEFERRED, D.BLOCKED})


class AssetRegistryError(ValueError):
    """Raised when an asset operation is invalid."""


class AssetNotFoundError(AssetRegistryError):
    """Raised when an asset is not visible in the given namespace."""


class EvidenceGateError(AssetRegistryError):
    """Raised when a transition lacks the evidence its gate requires."""


class ConcurrencyError(AssetRegistryError):
    """Raised when expected_revision does not match the asset's current revision."""


@dataclass(frozen=True)
class Evidence:
    """One typed evidence reference attached to a disposition event."""

    kind: EvidenceKind
    summary: str
    repository: Optional[str] = None
    revision: Optional[str] = None
    tests: Tuple[str, ...] = ()
    environment: Optional[str] = None
    timestamp: Optional[datetime] = None
    uri: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a JSON-ready mapping."""
        return {
            "kind": self.kind.value,
            "summary": self.summary,
            "repository": self.repository,
            "revision": self.revision,
            "tests": list(self.tests),
            "environment": self.environment,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "uri": self.uri,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Evidence":
        """Parse a mapping; timestamps must carry a timezone."""
        stamp = data.get("timestamp")
        return cls(
            kind=EvidenceKind(data["kind"]),
            summary=str(data.get("summary", "")),
            repository=data.get("repository"),
            revision=data.get("revision"),
            tests=tuple(data.get("tests") or ()),
            environment=data.get("environment"),
            timestamp=parse_timestamp(stamp, "evidence.timestamp") if stamp else None,
            uri=data.get("uri"),
        )


def _missing_implementation_fields(item: Evidence) -> List[str]:
    """Return the implementation-evidence fields that are empty."""
    required = {
        "repository": item.repository,
        "revision": item.revision,
        "tests": item.tests,
        "environment": item.environment,
        "timestamp": item.timestamp,
    }
    return [name for name, value in required.items() if not value]


def _gate_implemented(items: List[Evidence]) -> None:
    """Require one complete implementation-evidence item."""
    impl = [e for e in items if e.kind is EvidenceKind.IMPLEMENTATION]
    if not impl:
        raise EvidenceGateError("implemented requires implementation evidence (repo, revision, tests, env, time)")
    gaps = _missing_implementation_fields(impl[0])
    if gaps:
        raise EvidenceGateError(f"implementation evidence is missing: {', '.join(gaps)}")


def _gate_validated(items: List[Evidence]) -> None:
    """Require acceptance evidence with a revision and timestamp."""
    if not any(e.kind is EvidenceKind.ACCEPTANCE and e.revision and e.timestamp for e in items):
        raise EvidenceGateError("validated requires acceptance evidence with a revision and timestamp")


_GATES = {D.IMPLEMENTED: _gate_implemented, D.VALIDATED: _gate_validated}


def check_evidence_gate(target: Disposition, evidence: Iterable[Evidence]) -> None:
    """Raise EvidenceGateError if target needs evidence that is absent or incomplete."""
    items = list(evidence)
    for item in items:
        if item.timestamp is not None:
            require_aware(item.timestamp, "evidence.timestamp")
    gate = _GATES.get(target)
    if gate is not None:
        gate(items)


@dataclass(frozen=True)
class AssetSpec:
    """Fields for a new asset."""

    asset_type: AssetType
    title: str
    object_id: Optional[str] = None
    owner: Optional[str] = None
    review_date: Optional[datetime] = None
    classification: StateClassification = field(default_factory=StateClassification)


@dataclass(frozen=True)
class AssetChange:
    """One requested disposition change; expected_revision is the optimistic-concurrency check."""

    event: AssetEvent
    expected_revision: int
    evidence: Tuple[Evidence, ...] = ()
    superseded_by: Optional[str] = None
    review_date: Optional[datetime] = None
    note: str = ""

    def __post_init__(self) -> None:
        """Normalize the event and evidence types."""
        object.__setattr__(self, "event", AssetEvent(self.event))
        object.__setattr__(self, "evidence", tuple(self.evidence))


@dataclass(frozen=True)
class AssetRecord:
    """Projected current state of one asset."""

    asset_id: str
    namespace: str
    asset_type: AssetType
    title: str
    disposition: Disposition
    revision: int
    created_at: datetime
    updated_at: datetime
    object_id: Optional[str] = None
    owner: Optional[str] = None
    review_date: Optional[datetime] = None
    superseded_by: Optional[str] = None
    classification: StateClassification = field(default_factory=StateClassification)
    evidence: Tuple[Evidence, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a JSON-ready mapping."""
        return {
            "asset_id": self.asset_id,
            "namespace": self.namespace,
            "asset_type": self.asset_type.value,
            "title": self.title,
            "disposition": self.disposition.value,
            "revision": self.revision,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "object_id": self.object_id,
            "owner": self.owner,
            "review_date": self.review_date.isoformat() if self.review_date else None,
            "superseded_by": self.superseded_by,
            "classification": self.classification.to_dict(),
            "evidence": [e.to_dict() for e in self.evidence],
        }


@dataclass(frozen=True)
class AssetWarning:
    """A non-blocking finding about an asset."""

    asset_id: str
    code: str
    message: str


class ContinuityAssetRegistry:
    """Asset registry whose event history lives in an InsightLedger."""

    def __init__(self, ledger: InsightLedger) -> None:
        """Bind to a ledger and rebuild the projection from its history."""
        self._ledger = ledger
        self._assets: Dict[str, AssetRecord] = {}
        self._lock = threading.RLock()
        self._event_count = 0
        self.rebuild()

    @property
    def ledger(self) -> InsightLedger:
        """Return the ledger holding this registry's events."""
        return self._ledger

    # -- projection --------------------------------------------------------------

    def rebuild(self) -> int:
        """Replay this registry's ledger events into the projection; return the event count."""
        self._assets = {}
        count = 0
        offset = 0
        while True:
            # offset counts ledger lines and limit counts matches, so read unfiltered pages and filter here.
            page = self._ledger.query_history(AuditQuery(limit=LEDGER_PAGE, offset=offset))
            for entry in page:
                if entry.source == LEDGER_SOURCE:
                    self._apply(entry.context or {})
                    count += 1
            if len(page) < LEDGER_PAGE:
                self._event_count = count
                return count
            offset += LEDGER_PAGE

    def _apply(self, event: Mapping[str, Any]) -> None:
        """Apply one serialized event to the projection."""
        kind = event.get("event")
        if kind == RESTORED_EVENT:
            self._assets[event["asset_id"]] = record_from_dict(event["record"])
            return
        if kind == RESTORE_REVERTED_EVENT:
            self._assets.pop(event["asset_id"], None)
            return
        if kind == AssetEvent.CREATED.value:
            self._assets[event["asset_id"]] = _record_from_created(event)
            return
        current = self._assets[event["asset_id"]]
        self._assets[current.asset_id] = _record_after(current, event)

    # -- commands ----------------------------------------------------------------

    def create_asset(self, namespace: str, spec: AssetSpec, actor: str) -> AssetRecord:
        """Register a new asset in the unresolved state."""
        require_namespace(namespace)
        if not isinstance(spec.title, str) or not spec.title.strip():
            raise AssetRegistryError("title is required")
        event = {
            "event": AssetEvent.CREATED.value,
            "asset_id": new_object_id(),
            "namespace": namespace,
            "asset_type": AssetType(spec.asset_type).value,
            "title": spec.title.strip(),
            "object_id": require_object_id(spec.object_id) if spec.object_id else None,
            "owner": spec.owner,
            "review_date": _iso(spec.review_date),
            "classification": spec.classification.to_dict(),
            "actor": actor,
            "at": utc_now().isoformat(),
            "revision": 1,
        }
        with self._lock:
            self._append(event, f"Asset created: {event['title']}")
            return self._assets[event["asset_id"]]

    def record_event(self, namespace: str, asset_id: str, change: AssetChange, actor: str) -> AssetRecord:
        """Append a disposition event after checking transition, evidence, supersession and revision."""
        with self._lock:
            current = self.get(namespace, asset_id)
            target = self._check_change(current, change)
            payload = {
                "event": change.event.value,
                "asset_id": asset_id,
                "namespace": namespace,
                "disposition": target.value,
                "evidence": [e.to_dict() for e in change.evidence],
                "superseded_by": change.superseded_by,
                "review_date": _iso(change.review_date),
                "note": change.note,
                "actor": actor,
                "at": utc_now().isoformat(),
                "revision": current.revision + 1,
            }
            self._append(payload, f"Asset {change.event.value}: {current.title}")
            return self._assets[asset_id]

    def _check_change(self, current: AssetRecord, change: AssetChange) -> Disposition:
        """Return the target disposition, or raise if the change is not allowed."""
        if change.event is AssetEvent.CREATED:
            raise AssetRegistryError("asset.created is only emitted by create_asset")
        if change.expected_revision != current.revision:
            raise ConcurrencyError(
                f"asset {current.asset_id} is at revision {current.revision}, not {change.expected_revision}"
            )
        target = EVENT_TARGET[change.event]
        if target not in ALLOWED_TRANSITIONS[current.disposition]:
            raise AssetRegistryError(f"{current.disposition.value} cannot move to {target.value}")
        check_evidence_gate(target, change.evidence)
        self._check_supersession(current, target, change.superseded_by)
        return target

    def _check_supersession(self, current: AssetRecord, target: Disposition, superseded_by: Optional[str]) -> None:
        """Require a same-namespace replacement for superseded, and reject self-reference or cycles."""
        if target is not D.SUPERSEDED:
            if superseded_by:
                raise AssetRegistryError("superseded_by is only valid with asset.superseded")
            return
        if not superseded_by:
            raise AssetRegistryError("asset.superseded requires superseded_by")
        replacement = self.get(current.namespace, superseded_by)
        seen = {current.asset_id}
        while replacement is not None:
            if replacement.asset_id in seen:
                raise AssetRegistryError(f"supersession cycle through {replacement.asset_id}")
            seen.add(replacement.asset_id)
            nxt = replacement.superseded_by
            replacement = self.get(current.namespace, nxt) if nxt else None

    def _append(self, event: Dict[str, Any], content: str) -> None:
        """Write the event to the ledger, then apply it to the projection."""
        self._ledger.record_insight(
            InsightRecord(
                insight_type=InsightType.AUDIT,
                content=content[:10000],
                context=event,
                source=LEDGER_SOURCE,
                tags=["continuity_asset", event["event"]],
            )
        )
        self._apply(event)
        self._event_count += 1

    def restore_record(self, record: AssetRecord, actor: str, restore_id: str) -> None:
        """Append an asset.restored event that reinstates a checkpointed record under its own ID."""
        with self._lock:
            if record.asset_id in self._assets:
                raise AssetRegistryError(f"asset {record.asset_id} already exists")
            event = {
                "event": RESTORED_EVENT,
                "asset_id": record.asset_id,
                "namespace": record.namespace,
                "record": record.to_dict(),
                "restore_id": restore_id,
                "actor": actor,
                "at": utc_now().isoformat(),
            }
            self._append(event, f"Asset restored: {record.title}")

    def revert_restored(self, namespace: str, asset_id: str, actor: str, restore_id: str) -> None:
        """Append an asset.restore_reverted event that withdraws a restored record from the projection."""
        with self._lock:
            current = self.get(namespace, asset_id)
            event = {
                "event": RESTORE_REVERTED_EVENT,
                "asset_id": asset_id,
                "namespace": namespace,
                "restore_id": restore_id,
                "actor": actor,
                "at": utc_now().isoformat(),
            }
            self._append(event, f"Asset restore reverted: {current.title}")

    # -- queries -----------------------------------------------------------------

    def read_lock(self) -> threading.RLock:
        """Return the projection lock, for read-consistent checkpoints spanning several queries."""
        return self._lock

    @property
    def event_count(self) -> int:
        """Return how many ledger events the projection has applied."""
        return self._event_count

    def get(self, namespace: str, asset_id: str) -> AssetRecord:
        """Return an asset visible in the namespace; other namespaces read as not found."""
        require_namespace(namespace)
        record = self._assets.get(asset_id)
        if record is None or record.namespace != namespace:
            raise AssetNotFoundError(f"asset {asset_id} not found in namespace {namespace}")
        return record

    def list_assets(
        self, namespace: str, object_id: Optional[str] = None, dispositions: Optional[Iterable[Disposition]] = None
    ) -> List[AssetRecord]:
        """Return assets in the namespace, optionally filtered by object and disposition."""
        require_namespace(namespace)
        wanted = set(dispositions) if dispositions is not None else None
        return [
            a
            for a in self._assets.values()
            if a.namespace == namespace
            and (object_id is None or a.object_id == object_id)
            and (wanted is None or a.disposition in wanted)
        ]

    def open_counts(self, namespace: str, object_id: Optional[str] = None) -> Dict[str, int]:
        """Return counts per open disposition, for capsule summaries."""
        counts = {d.value: 0 for d in (D.UNRESOLVED, D.PROPOSED, D.DEFERRED, D.BLOCKED, D.UNDER_REVIEW)}
        for asset in self.list_assets(namespace, object_id, OPEN_DISPOSITIONS):
            counts[asset.disposition.value] += 1
        return counts

    def warnings(self, namespace: str, now: Optional[datetime] = None) -> List[AssetWarning]:
        """Return aging and ownership warnings for open assets in the namespace."""
        moment = require_aware(now or utc_now(), "now")
        found: List[AssetWarning] = []
        for asset in self.list_assets(namespace, dispositions=OPEN_DISPOSITIONS):
            found.extend(_asset_warnings(asset, moment))
        return found


_WARNING_RULES = (
    ("unowned", "unresolved asset has no owner", lambda a, now: a.disposition is D.UNRESOLVED and not a.owner),
    (
        "deferred_without_review",
        "deferred asset has no review date",
        lambda a, now: a.disposition is D.DEFERRED and a.review_date is None,
    ),
    (
        "review_overdue",
        "deferred asset is past its review date",
        lambda a, now: a.disposition is D.DEFERRED and a.review_date is not None and a.review_date < now,
    ),
    (
        "stale_unresolved",
        "unresolved for more than 90 days",
        lambda a, now: a.disposition is D.UNRESOLVED and now - a.created_at > STALE_UNRESOLVED_AFTER,
    ),
)


def _asset_warnings(asset: AssetRecord, now: datetime) -> List[AssetWarning]:
    """Return the warnings that apply to one open asset."""
    return [AssetWarning(asset.asset_id, code, msg) for code, msg, rule in _WARNING_RULES if rule(asset, now)]


def _iso(value: Optional[datetime]) -> Optional[str]:
    """Return a UTC ISO string for an aware datetime, or None."""
    return require_aware(value, "review_date").isoformat() if value else None


def record_from_dict(data: Mapping[str, Any]) -> AssetRecord:
    """Parse an AssetRecord.to_dict() mapping (used by checkpoint restore)."""
    review = data.get("review_date")
    return AssetRecord(
        asset_id=require_object_id(data["asset_id"], "asset_id"),
        namespace=require_namespace(data["namespace"]),
        asset_type=AssetType(data["asset_type"]),
        title=data["title"],
        disposition=Disposition(data["disposition"]),
        revision=int(data["revision"]),
        created_at=parse_timestamp(data["created_at"], "created_at"),
        updated_at=parse_timestamp(data["updated_at"], "updated_at"),
        object_id=data.get("object_id"),
        owner=data.get("owner"),
        review_date=parse_timestamp(review, "review_date") if review else None,
        superseded_by=data.get("superseded_by"),
        classification=StateClassification.from_dict(data.get("classification") or {}, strict=False),
        evidence=tuple(Evidence.from_dict(e) for e in data.get("evidence") or ()),
    )


def _record_from_created(event: Mapping[str, Any]) -> AssetRecord:
    """Build the initial projection from an asset.created event."""
    at = parse_timestamp(event["at"], "at")
    review = event.get("review_date")
    return AssetRecord(
        asset_id=event["asset_id"],
        namespace=event["namespace"],
        asset_type=AssetType(event["asset_type"]),
        title=event["title"],
        disposition=D.UNRESOLVED,
        revision=int(event["revision"]),
        created_at=at,
        updated_at=at,
        object_id=event.get("object_id"),
        owner=event.get("owner"),
        review_date=parse_timestamp(review, "review_date") if review else None,
        classification=StateClassification.from_dict(event.get("classification") or {}, strict=False),
    )


def _record_after(current: AssetRecord, event: Mapping[str, Any]) -> AssetRecord:
    """Return the projection after a disposition event."""
    review = event.get("review_date")
    evidence = tuple(Evidence.from_dict(e) for e in event.get("evidence") or ())
    return AssetRecord(
        asset_id=current.asset_id,
        namespace=current.namespace,
        asset_type=current.asset_type,
        title=current.title,
        disposition=Disposition(event["disposition"]),
        revision=int(event["revision"]),
        created_at=current.created_at,
        updated_at=parse_timestamp(event["at"], "at"),
        object_id=current.object_id,
        owner=current.owner,
        review_date=parse_timestamp(review, "review_date") if review else current.review_date,
        superseded_by=event.get("superseded_by") or current.superseded_by,
        classification=current.classification,
        evidence=current.evidence + evidence,
    )
