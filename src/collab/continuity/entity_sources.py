"""Read-only adapters from current registry surfaces to entity records (issue #1370, phase 1).

Each adapter reads one registry file and maps what that file states into
``EntityRecord`` values. Adapters never write, never mint IDs and never infer a
field the source does not state: an unstated layer is ``unknown``, an unstated
lifecycle is empty, and every record starts ``unverified`` because no surface
carries a verification step. Source confidence is kept verbatim and is not
verification.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from .entities import (
    AliasKind,
    AliasRef,
    AnchorFields,
    EntityLayer,
    EntityNature,
    EntityRecord,
    EvidenceRef,
    Identifier,
    LifecycleStatus,
    SourceRef,
    layer_from_signals,
)

STAFF_SCHEME = "orion_staff_id"
LAYER_PREFIXES = {"L1_": "L1", "L2_": "L2", "L3_": "L3", "LAYER_1": "L1", "LAYER_2": "L2", "LAYER_3": "L3"}

STAFF_GROUP_NATURE = {
    "human_staff": EntityNature.HUMAN,
    "ai_core": EntityNature.SOFTWARE,
    "l1_relay_agents": EntityNature.SOFTWARE,
    "halo_system_entities": EntityNature.SOFTWARE,
    # simulation/CODEX_PHASE6_TECHNICAL_REGISTER.json describes each L3 framework as an engine or system
    # (e.g. Axiomera: "Moral reasoning engine and ethical arbitration system"), so the source states software.
    "l3_framework_systems": EntityNature.SOFTWARE,
}
# Canon statements that settle a layer the mirror's own fields disagree on (legacy L2_ ids), keyed by registry group.
CANON_LAYER_STATEMENTS = {
    "l1_relay_agents": ("L1", "CanonRec:canon/L1/station/RELAY_AGENTS.md", "Relay agents are L1 station systems."),
    "halo_system_entities": ("L1", "CanonRec:canon/AURORA.md", "Relay agents and HALO live at L1."),
}
# Registry groups renamed after canon settled relay residency at L1 (CanonRec canon/L1/station/RELAY_AGENTS.md).
# A registry still written with the old key loads under the current one.
LEGACY_STAFF_GROUP_KEYS = {"l1_relay_agents": "l2_relay_agents"}
TERMINAL_CLASS_NATURE = {
    "human_l1": EntityNature.HUMAN,
    "ai_core": EntityNature.SOFTWARE,
    "continuity_system": EntityNature.SOFTWARE,
    "l1_relay": EntityNature.SOFTWARE,
    "l2_relay": EntityNature.SOFTWARE,  # deprecated alias of l1_relay
}
LEGACY_TYPE_NATURE = {"AI_AGENT": EntityNature.SOFTWARE, "HUMAN_OPERATOR": EntityNature.HUMAN}
LEGACY_STATUS_LIFECYCLE = {"ACTIVE": LifecycleStatus.ACTIVE, "PENDING_ONBOARD": LifecycleStatus.PROPOSED}


class SourceLoadError(ValueError):
    """Raised when a registry surface cannot be read or contained."""


@dataclass(frozen=True)
class OrphanAnchor:
    """An anchor that names no entity."""

    surface: str
    pointer: str
    anchors: AnchorFields
    reason: str


@dataclass(frozen=True)
class QuarantinedReference:
    """A name a source says must not become an entity."""

    surface: str
    pointer: str
    reference: str
    reason: str
    possible_referent: Optional[str]


@dataclass
class SurfaceLoad:
    """Everything read from one registry surface."""

    surface: str
    path: str
    file_digest: str
    records: List[EntityRecord] = field(default_factory=list)
    orphan_anchors: List[OrphanAnchor] = field(default_factory=list)
    quarantined: List[QuarantinedReference] = field(default_factory=list)


def record_digest(raw: Any) -> str:
    """Return the SHA-256 of a raw source record in canonical JSON."""
    text = json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def contained_path(root: str, relative: str) -> str:
    """Return root/relative after checking it stays inside root."""
    base = os.path.realpath(root)
    target = os.path.realpath(os.path.join(base, relative))
    if not target.startswith(base + os.sep):
        raise SourceLoadError(f"path escapes the repository root: {relative}")
    return target


def file_digest(root: str, relative: str) -> str:
    """Return the SHA-256 of a source file's bytes."""
    with open(contained_path(root, relative), "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def _read_json(root: str, relative: str) -> Any:
    """Read one JSON source file."""
    try:
        with open(contained_path(root, relative), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as exc:
        raise SourceLoadError(f"cannot read {relative}: {type(exc).__name__}") from exc


def _signals(*values: Optional[str]) -> List[str]:
    """Return the layer each value names by prefix."""
    found = []
    for value in values:
        for prefix, layer in LAYER_PREFIXES.items():
            if isinstance(value, str) and value.upper().startswith(prefix):
                found.append(layer)
    return found


def _source(surface: str, path: str, pointer: str, raw: Any) -> SourceRef:
    """Build the source reference for one raw record."""
    return SourceRef(surface=surface, path=path, pointer=pointer, record_digest=record_digest(raw))


def _evidence(path: Optional[str], claim: str = "", repository: str = "", confidence: str = "") -> List[EvidenceRef]:
    """Return a one-item evidence list, or an empty one when path is unset."""
    if not path:
        return []
    return [EvidenceRef(path=path, claim=claim, repository=repository, confidence=confidence)]


# --- ORION_STATION_CANONICAL_STAFF_REGISTRY.json -------------------------------------------------

STAFF_PATH = "ORION_STATION_CANONICAL_STAFF_REGISTRY.json"


def _staff_identifiers(raw: Mapping[str, Any]) -> Tuple[Identifier, ...]:
    """Return the staff ID and any registry designation."""
    ids = []
    if raw.get("id"):
        ids.append(Identifier(value=raw["id"], scheme=STAFF_SCHEME))
    if raw.get("registry_designation"):
        ids.append(Identifier(value=raw["registry_designation"], scheme="registry_designation"))
    return tuple(ids)


def _staff_record(group: str, index: int, raw: Mapping[str, Any], key: Optional[str] = None) -> EntityRecord:
    """Map one staff registry entry; ``key`` is the JSON key it was read from when that differs from ``group``."""
    signals = _signals(raw.get("entity_type"), raw.get("id"), raw.get("triplex_role"))
    name = raw.get("name")
    layer, evidence = layer_from_signals(signals), _evidence(raw.get("source"), claim=raw.get("role", ""))
    if group in CANON_LAYER_STATEMENTS:
        canon_layer, canon_source, claim = CANON_LAYER_STATEMENTS[group]
        layer = EntityLayer(canon_layer)
        evidence += _evidence(canon_source, claim=claim)
    return EntityRecord(
        source=_source("orion_staff_registry", STAFF_PATH, f"/{key or group}/{index}", raw),
        display_name=name,
        entity_nature=STAFF_GROUP_NATURE[group],
        canonical_ref=raw.get("canon_entity_id"),
        layer=layer,
        residency_context=raw.get("division"),
        source_declared_type=raw.get("entity_type") or group,
        source_confidence=raw.get("identity_confidence"),
        identifiers=_staff_identifiers(raw),
        aliases=(AliasRef(alias=name, kind=AliasKind.DISPLAY),) if name else (),
        evidence=tuple(evidence),
        layer_signals=tuple(signals),
    )


def _staff_unresolved(index: int, raw: Mapping[str, Any]) -> EntityRecord:
    """Map an unresolved staff slot; it has no name and no identity."""
    return EntityRecord(
        source=_source("orion_staff_registry", STAFF_PATH, f"/unresolved_entries/{index}", raw),
        display_name=None,
        entity_nature=EntityNature.HUMAN if raw.get("entity_type") == "HUMAN" else EntityNature.UNKNOWN,
        source_declared_type=raw.get("entity_type"),
        identifiers=(Identifier(value=raw["registry_slot"], scheme="unresolved_slot", status=raw.get("status", "")),),
        notes=("unresolved_slot", raw.get("reason", "")),
    )


def load_staff_registry(root: str) -> SurfaceLoad:
    """Load the reconstructed Orion Station staff registry."""
    data = _read_json(root, STAFF_PATH)
    load = SurfaceLoad("orion_staff_registry", STAFF_PATH, file_digest(root, STAFF_PATH))
    for group in STAFF_GROUP_NATURE:
        key = group
        if group not in data and LEGACY_STAFF_GROUP_KEYS.get(group) in data:
            key = LEGACY_STAFF_GROUP_KEYS[group]
        for index, raw in enumerate(data.get(key) or []):
            load.records.append(_staff_record(group, index, raw, key))
    for index, raw in enumerate(data.get("unresolved_entries") or []):
        load.records.append(_staff_unresolved(index, raw))
    return load


# --- config/l1_character_identity_registry.json --------------------------------------------------

IDENTITY_PATH = "config/l1_character_identity_registry.json"


def _identity_evidence(raw: Mapping[str, Any]) -> Tuple[EvidenceRef, ...]:
    """Collect the identity authority and every identifier source."""
    refs: List[EvidenceRef] = []
    authority = raw.get("identity_authority") or {}
    refs.extend(_evidence_from(authority))
    for ident in raw.get("identifiers") or []:
        for src in ident.get("sources") or []:
            refs.extend(_evidence_from(src))
    return tuple(refs)


def _evidence_from(src: Mapping[str, Any]) -> List[EvidenceRef]:
    """Map one source mapping to evidence."""
    return _evidence(src.get("path"), src.get("claim", ""), src.get("repository", ""), src.get("confidence", ""))


def _identity_record(index: int, raw: Mapping[str, Any]) -> EntityRecord:
    """Map one character identity entry, keeping its identifier history."""
    idents = tuple(
        Identifier(value=i["identifier"], scheme=STAFF_SCHEME, status=i.get("status", ""))
        for i in raw.get("identifiers") or []
        if i.get("identifier")
    )
    return EntityRecord(
        source=_source("l1_character_identity", IDENTITY_PATH, f"/entities/{index}", raw),
        display_name=raw.get("preferred_name"),
        entity_nature=EntityNature.HUMAN if raw.get("entity_type") == "human" else EntityNature.UNKNOWN,
        canonical_ref=raw.get("entity_key"),
        source_declared_type=raw.get("entity_type"),
        source_confidence=raw.get("identity_confidence"),
        identifiers=idents,
        aliases=tuple(AliasRef(alias=a, kind=AliasKind.DISPLAY) for a in raw.get("name_aliases") or []),
        evidence=_identity_evidence(raw),
    )


def _quarantined(index: int, raw: Mapping[str, Any]) -> QuarantinedReference:
    """Map a quarantined reference."""
    return QuarantinedReference(
        surface="l1_character_identity",
        pointer=f"/quarantined_references/{index}",
        reference=raw.get("reference", ""),
        reason=raw.get("reason", ""),
        possible_referent=raw.get("possible_referent"),
    )


def load_character_identity(root: str) -> SurfaceLoad:
    """Load the L1 character identity overlay (non-authoritative runtime projection)."""
    data = _read_json(root, IDENTITY_PATH)
    load = SurfaceLoad("l1_character_identity", IDENTITY_PATH, file_digest(root, IDENTITY_PATH))
    load.records.extend(_identity_record(i, raw) for i, raw in enumerate(data.get("entities") or []))
    load.quarantined.extend(_quarantined(i, raw) for i, raw in enumerate(data.get("quarantined_references") or []))
    return load


# --- config/mesh/terminals/l1_terminal_registry.v1.json ------------------------------------------

TERMINAL_PATH = "config/mesh/terminals/l1_terminal_registry.v1.json"


def _terminal_aliases(raw: Mapping[str, Any]) -> Tuple[AliasRef, ...]:
    """Return display, terminal and agent aliases for a terminal profile."""
    aliases = [AliasRef(alias=a, kind=AliasKind.TERMINAL) for a in raw.get("aliases") or []]
    for key in ("owner_display_name", "canon_preferred_name"):
        if raw.get(key):
            aliases.append(AliasRef(alias=raw[key], kind=AliasKind.DISPLAY))
    if raw.get("owner_agent_id"):
        aliases.append(AliasRef(alias=raw["owner_agent_id"], kind=AliasKind.AGENT))
    return tuple(aliases)


def _terminal_record(index: int, raw: Mapping[str, Any]) -> EntityRecord:
    """Map one terminal profile to the entity its owner fields describe."""
    signals = [s for s in (raw.get("canon_layer"), raw.get("l1_station_layer")) if s]
    context = raw.get("station_context") or {}
    return EntityRecord(
        source=_source("l1_terminal_registry", TERMINAL_PATH, f"/profiles/{index}", raw),
        display_name=raw.get("owner_display_name"),
        entity_nature=TERMINAL_CLASS_NATURE.get(raw.get("owner_class"), EntityNature.UNKNOWN),
        layer=layer_from_signals(signals),
        canonical_ref=raw.get("canon_entity_id"),
        residency_context=context.get("role_or_function"),
        source_declared_type=raw.get("canon_type") or raw.get("owner_class"),
        aliases=_terminal_aliases(raw),
        anchors=AnchorFields(symbolic_tag=raw.get("terminal_namespace"), terminal_id=raw.get("terminal_id")),
        evidence=tuple(EvidenceRef(path=p) for p in raw.get("source_pointers") or []),
        layer_signals=tuple(signals),
    )


def load_terminal_registry(root: str) -> SurfaceLoad:
    """Load the L1 terminal registry overlay."""
    data = _read_json(root, TERMINAL_PATH)
    load = SurfaceLoad("l1_terminal_registry", TERMINAL_PATH, file_digest(root, TERMINAL_PATH))
    for index, raw in enumerate(data.get("profiles") or []):
        record = _terminal_record(index, raw)
        if record.canonical_ref is None and raw.get("owner_class") in (None, "unresolved"):
            load.orphan_anchors.append(
                OrphanAnchor(load.surface, record.source.pointer, record.anchors, "terminal names no entity")
            )
            continue
        load.records.append(record)
    return load


# --- staff_registry.json (legacy generic registry) -----------------------------------------------

LEGACY_PATH = "staff_registry.json"


def _legacy_record(group: str, key: str, raw: Mapping[str, Any]) -> EntityRecord:
    """Map one legacy crew registry entry."""
    declared = raw.get("type")
    nature = LEGACY_TYPE_NATURE.get(declared, EntityNature.UNKNOWN)
    if nature is EntityNature.UNKNOWN and str(declared).startswith("SYSTEM"):
        nature = EntityNature.SOFTWARE
    return EntityRecord(
        source=_source("legacy_staff_registry", LEGACY_PATH, f"/crew_registry/{group}/{key}", raw),
        display_name=raw.get("name"),
        entity_nature=nature,
        lifecycle_status=LEGACY_STATUS_LIFECYCLE.get(raw.get("status")),
        residency_context=raw.get("station_role"),
        source_declared_type=declared,
        identifiers=(Identifier(value=raw["id"], scheme="legacy_staff_id"),) if raw.get("id") else (),
        aliases=(AliasRef(alias=raw["name"], kind=AliasKind.DISPLAY),) if raw.get("name") else (),
    )


def load_legacy_staff(root: str) -> SurfaceLoad:
    """Load the legacy generic crew registry."""
    data = _read_json(root, LEGACY_PATH).get("crew_registry") or {}
    load = SurfaceLoad("legacy_staff_registry", LEGACY_PATH, file_digest(root, LEGACY_PATH))
    for group in ("agents", "human_staff"):
        for key, raw in (data.get(group) or {}).items():
            load.records.append(_legacy_record(group, key, raw))
    return load


# --- .nexus/anchors/registry.json ----------------------------------------------------------------

NEXUS_PATH = ".nexus/anchors/registry.json"


def load_nexus_anchors(root: str) -> SurfaceLoad:
    """Load the Nexus anchor registry; its anchors name no entity."""
    data = _read_json(root, NEXUS_PATH)
    load = SurfaceLoad("nexus_anchor_registry", NEXUS_PATH, file_digest(root, NEXUS_PATH))
    for index, raw in enumerate(data.get("anchors") or []):
        anchors = AnchorFields(symbolic_tag=data.get("seed"), anchor_code=raw.get("id"))
        load.orphan_anchors.append(
            OrphanAnchor(load.surface, f"/anchors/{index}", anchors, "anchor record carries no entity reference")
        )
    return load


Loader = Callable[[str], SurfaceLoad]

DEFAULT_LOADERS: Tuple[Loader, ...] = (
    load_staff_registry,
    load_character_identity,
    load_terminal_registry,
    load_legacy_staff,
    load_nexus_anchors,
)

SKIPPED_SURFACES: Dict[str, str] = {
    "agents/qgia_agent_registry_full.json": "partial snapshot of a runtime-generated population (10 of 551 records)",
    "config/l1_embodiment_registry.json": "facilities and components, not entities",
    "simulation/L1_CANON_CHARACTER_ROSTER.md": "prose; phase 1 reads machine-readable surfaces only",
    "CANON_INDEX.md": "index of authorities, not an entity registry",
}


def load_surfaces(root: str, loaders: Iterable[Loader] = DEFAULT_LOADERS) -> List[SurfaceLoad]:
    """Run every loader against root."""
    return [loader(root) for loader in loaders]


__all__ = [
    "DEFAULT_LOADERS",
    "OrphanAnchor",
    "QuarantinedReference",
    "SKIPPED_SURFACES",
    "SourceLoadError",
    "SurfaceLoad",
    "file_digest",
    "load_surfaces",
    "record_digest",
]
