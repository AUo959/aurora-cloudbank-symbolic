"""Canonical entity and anchor record contract (issue #1370, phase 1).

An ``EntityRecord`` describes one entity as one registry surface states it. Entity
nature, lifecycle, verification, layer and canon status are independent fields and
none is inferred from another. Records reuse the #1368 identity model: ``entity_id``
is a #1368 UUIDv7 object ID when one has been minted, and stays empty in the
read-only reconciliation phase. Names and aliases never establish identity.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from .classification import CanonStatus
from .ids import require_object_id

ENTITY_RECORD_VERSION = "aurora.continuity_entity/0.1"


class EntityNature(str, Enum):
    """What kind of entity this is, as the source states it."""

    HUMAN = "human"
    SOFTWARE = "software"
    FICTIONAL = "fictional"
    SIMULATED_ROLE = "simulated_role"
    PRESENTATION_ONLY = "presentation_only"
    UNKNOWN = "unknown"


class LifecycleStatus(str, Enum):
    """Lifecycle of the record; says nothing about identity proof or canon."""

    PROPOSED = "proposed"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    ARCHIVED = "archived"
    SUPERSEDED = "superseded"


class VerificationStatus(str, Enum):
    """Whether identity was verified; never implies canon, authority or real-world identity."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    DISPUTED = "disputed"
    NOT_APPLICABLE = "not_applicable"


class EntityLayer(str, Enum):
    """Layer as the source states it; a relabel never moves an entity between layers."""

    L1 = "L1"
    L2 = "L2"
    L3 = "L3"
    CROSS_LAYER_REFERENCE = "cross_layer_reference"
    ALL_LAYERS = "all_layers"
    UNKNOWN = "unknown"


class AliasKind(str, Enum):
    """Where an alias comes from. No kind can establish identity."""

    DISPLAY = "display"
    PRESENTATION = "presentation"
    TERMINAL = "terminal"
    AGENT = "agent"


class EntityRecordError(ValueError):
    """Raised when an entity record breaks the contract."""


@dataclass(frozen=True)
class SourceRef:
    """Where a record came from; preserved unchanged through every mapping."""

    surface: str
    path: str
    pointer: str
    record_digest: str

    @property
    def record_key(self) -> str:
        """Return the stable source-scoped key for the record."""
        return f"{self.surface}:{self.pointer}"


@dataclass(frozen=True)
class EvidenceRef:
    """A source claim backing a record. Confidence is the source's own wording."""

    path: str
    claim: str = ""
    repository: str = ""
    confidence: str = ""


@dataclass(frozen=True)
class Identifier:
    """A registry identifier (for example CMD_001) and its status in that registry."""

    value: str
    scheme: str
    status: str = "current"


@dataclass(frozen=True)
class AliasRef:
    """A name or handle that may point at an entity but cannot define it."""

    alias: str
    kind: AliasKind


@dataclass(frozen=True)
class AnchorFields:
    """Normalized anchor fields; every field is optional."""

    symbolic_tag: Optional[str] = None
    anchor_code: Optional[str] = None
    terminal_id: Optional[str] = None

    def is_empty(self) -> bool:
        """Return True when no anchor field is set."""
        return not (self.symbolic_tag or self.anchor_code or self.terminal_id)


@dataclass(frozen=True)
class EntityRecord:
    """One entity as one source states it, with independent classification fields."""

    source: SourceRef
    display_name: Optional[str]
    entity_nature: EntityNature = EntityNature.UNKNOWN
    layer: EntityLayer = EntityLayer.UNKNOWN
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    lifecycle_status: Optional[LifecycleStatus] = None
    canon_status: Optional[CanonStatus] = None
    entity_id: Optional[str] = None
    canonical_ref: Optional[str] = None
    residency_context: Optional[str] = None
    source_declared_type: Optional[str] = None
    source_confidence: Optional[str] = None
    identifiers: Tuple[Identifier, ...] = ()
    aliases: Tuple[AliasRef, ...] = ()
    anchors: AnchorFields = field(default_factory=AnchorFields)
    evidence: Tuple[EvidenceRef, ...] = ()
    layer_signals: Tuple[str, ...] = ()
    notes: Tuple[str, ...] = ()
    version: int = 1

    def __post_init__(self) -> None:
        """Check the fields that the type hints cannot."""
        if self.entity_id is not None:
            require_object_id(self.entity_id, "entity_id")
        if self.version < 1:
            raise EntityRecordError("version must be 1 or more")
        if self.verification_status is VerificationStatus.VERIFIED and not self.evidence:
            raise EntityRecordError("verified records need evidence")

    @property
    def record_key(self) -> str:
        """Return the source-scoped record key."""
        return self.source.record_key

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to the v0.1 JSON shape."""
        return {
            "record_version": ENTITY_RECORD_VERSION,
            "record_key": self.record_key,
            "entity_id": self.entity_id,
            "canonical_ref": self.canonical_ref,
            "display_name": self.display_name,
            "entity_nature": self.entity_nature.value,
            "lifecycle_status": _value(self.lifecycle_status),
            "verification_status": self.verification_status.value,
            "layer": self.layer.value,
            "canon_status": _value(self.canon_status),
            "residency_context": self.residency_context,
            "source_declared_type": self.source_declared_type,
            "source_confidence": self.source_confidence,
            "identifiers": [vars(i) for i in self.identifiers],
            "aliases": [{"alias": a.alias, "kind": a.kind.value} for a in self.aliases],
            "anchors": vars(self.anchors),
            "source": vars(self.source),
            "evidence": [vars(e) for e in self.evidence],
            "layer_signals": list(self.layer_signals),
            "notes": list(self.notes),
            "version": self.version,
        }


def _value(member: Optional[Enum]) -> Optional[str]:
    """Return an enum value or None."""
    return None if member is None else member.value


def layer_from_signals(signals: List[str]) -> EntityLayer:
    """Return ALL_LAYERS when a source says ALL, else the single layer the signals agree on, else UNKNOWN."""
    if "ALL" in signals:
        return EntityLayer.ALL_LAYERS
    distinct = {s for s in signals if s in {"L1", "L2", "L3"}}
    if len(distinct) == 1:
        return EntityLayer(distinct.pop())
    return EntityLayer.UNKNOWN
