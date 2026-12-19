"""Read-only entity reconciliation across registry surfaces (issue #1370, phase 1).

Records join into one cluster only on strong keys: a CanonRec entity key or a
shared registry identifier. A shared display name never joins records; it becomes
a candidate link for review. The report lists duplicate and conflicting IDs,
conflicting aliases, orphaned anchors, provenance gaps, layer disagreements and
unresolved mappings, and proposes a migration action per cluster that keeps every
original source reference. Nothing is written to any source registry, and the
report proves it by digesting each source file before and after.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from .entities import AliasKind, EntityLayer, EntityRecord
from .entity_sources import (
    DEFAULT_LOADERS,
    SKIPPED_SURFACES,
    SurfaceLoad,
    file_digest,
    load_surfaces,
)
from .ids import IdentifierError, normalize_alias

REPORT_VERSION = "aurora.continuity_entity_reconciliation/0.1"
JOIN_SCHEMES = frozenset({"orion_staff_id"})


@dataclass(frozen=True)
class Finding:
    """One reconciliation finding."""

    code: str
    severity: str
    subject: str
    detail: str
    record_keys: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the finding."""
        return {
            "code": self.code,
            "severity": self.severity,
            "subject": self.subject,
            "detail": self.detail,
            "record_keys": list(self.record_keys),
        }


class _UnionFind:
    """Minimal union-find over record keys."""

    def __init__(self, keys: Iterable[str]) -> None:
        """Start with every key in its own set."""
        self.parent = {k: k for k in keys}

    def find(self, key: str) -> str:
        """Return the set representative for key."""
        while self.parent[key] != key:
            self.parent[key] = self.parent[self.parent[key]]
            key = self.parent[key]
        return key

    def union(self, a: str, b: str) -> None:
        """Merge the sets holding a and b."""
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def _norm(text: Optional[str]) -> Optional[str]:
    """Return the normalized alias form, or None when text has no usable characters."""
    if not text:
        return None
    try:
        return normalize_alias(text)
    except IdentifierError:
        return None


def _strong_keys(record: EntityRecord) -> List[Tuple[str, ...]]:
    """Return the keys that may join this record to others."""
    keys: List[Tuple[str, ...]] = []
    if record.canonical_ref:
        keys.append(("canon", record.canonical_ref))
    for ident in record.identifiers:
        if ident.scheme in JOIN_SCHEMES:
            keys.append(("id", ident.scheme, ident.value))
    return keys


def cluster_records(records: Sequence[EntityRecord]) -> List[List[EntityRecord]]:
    """Group records that share a CanonRec key or a joinable registry identifier."""
    uf = _UnionFind(r.record_key for r in records)
    first_holder: Dict[Tuple[str, ...], str] = {}
    for record in records:
        for key in _strong_keys(record):
            holder = first_holder.setdefault(key, record.record_key)
            uf.union(holder, record.record_key)
    groups: Dict[str, List[EntityRecord]] = defaultdict(list)
    for record in records:
        groups[uf.find(record.record_key)].append(record)
    return sorted(groups.values(), key=lambda g: g[0].record_key)


def _keys(records: Iterable[EntityRecord]) -> Tuple[str, ...]:
    """Return sorted record keys."""
    return tuple(sorted(r.record_key for r in records))


def _canonical_refs(cluster: Sequence[EntityRecord]) -> Set[str]:
    """Return the distinct CanonRec keys in a cluster."""
    return {r.canonical_ref for r in cluster if r.canonical_ref}


def _explicit_layers(cluster: Sequence[EntityRecord]) -> Set[str]:
    """Return the distinct stated layers in a cluster, ignoring unknown."""
    return {r.layer.value for r in cluster if r.layer is not EntityLayer.UNKNOWN}


def _cluster_label(cluster: Sequence[EntityRecord]) -> str:
    """Return a human label for a cluster."""
    refs = sorted(_canonical_refs(cluster))
    if refs:
        return refs[0]
    names = sorted(r.display_name for r in cluster if r.display_name)
    return names[0] if names else cluster[0].record_key


def _cluster_findings(cluster: Sequence[EntityRecord]) -> List[Finding]:
    """Return conflicts inside one cluster."""
    found: List[Finding] = []
    label = _cluster_label(cluster)
    refs = _canonical_refs(cluster)
    if len(refs) > 1:
        detail = f"records joined by a shared identifier carry different CanonRec keys: {sorted(refs)}"
        found.append(Finding("conflicting_canonical_refs", "error", label, detail, _keys(cluster)))
    layers = _explicit_layers(cluster)
    if len(layers) > 1:
        detail = f"surfaces state different layers for one entity: {sorted(layers)}"
        found.append(Finding("layer_disagreement", "warning", label, detail, _keys(cluster)))
    return found


def _gap_findings(record: EntityRecord, label: str, key: Tuple[str, ...]) -> List[Finding]:
    """Return provenance and identifier gaps in one record."""
    found: List[Finding] = []
    if not record.evidence and "unresolved_slot" not in record.notes:
        found.append(Finding("missing_provenance", "warning", label, "record cites no source evidence", key))
    if not record.canonical_ref and not record.identifiers:
        found.append(Finding("missing_identifier", "warning", label, "record has no identifier or CanonRec key", key))
    return found


def _record_findings(record: EntityRecord) -> List[Finding]:
    """Return gaps and layer conflicts in one record."""
    label = record.display_name or record.record_key
    key = (record.record_key,)
    found = _gap_findings(record, label, key)
    if record.layer is EntityLayer.UNKNOWN and len(set(record.layer_signals)) > 1:
        detail = f"fields name different layers: {list(record.layer_signals)}"
        found.append(Finding("layer_signals_conflict", "warning", label, detail, key))
    if "unresolved_slot" in record.notes:
        found.append(Finding("unresolved_slot", "info", label, record.notes[-1], key))
    return found


def _duplicate_id_findings(loads: Sequence[SurfaceLoad]) -> List[Finding]:
    """Return identifiers used by more than one record inside one surface."""
    found: List[Finding] = []
    for load in loads:
        holders: Dict[Tuple[str, str], List[str]] = defaultdict(list)
        for record in load.records:
            for ident in {(i.scheme, i.value) for i in record.identifiers}:
                holders[ident].append(record.record_key)
        for (scheme, value), keys in sorted(holders.items()):
            if len(keys) > 1:
                detail = f"{scheme} {value} appears on {len(keys)} records in {load.path}"
                found.append(Finding("duplicate_id", "error", value, detail, tuple(sorted(keys))))
    return found


def _alias_index(clusters: Sequence[Sequence[EntityRecord]]) -> Dict[Tuple[str, str], Set[int]]:
    """Map (alias kind group, normalized alias) to the clusters holding it."""
    index: Dict[Tuple[str, str], Set[int]] = defaultdict(set)
    for number, cluster in enumerate(clusters):
        for record in cluster:
            for alias in record.aliases:
                norm = _norm(alias.alias)
                group = "display" if alias.kind is AliasKind.DISPLAY else "handle"
                if norm:
                    index[(group, norm)].add(number)
    return index


def _alias_findings(
    clusters: Sequence[Sequence[EntityRecord]],
) -> Tuple[List[Finding], List[Dict[str, Any]]]:
    """Return conflicting aliases and name-only candidate links between clusters."""
    findings: List[Finding] = []
    links: List[Dict[str, Any]] = []
    for (group, alias), members in sorted(_alias_index(clusters).items()):
        if len(members) < 2:
            continue
        ordered = sorted(members)
        refs = [_canonical_refs(clusters[m]) for m in ordered]
        distinct_refs = set().union(*refs)
        keys = tuple(k for m in ordered for k in _keys(clusters[m]))
        if group == "handle" or len(distinct_refs) > 1:
            detail = f"alias held by {len(ordered)} separate entities"
            findings.append(Finding("conflicting_alias", "error", alias, detail, keys))
        else:
            links.append({"alias": alias, "clusters": ordered, "record_keys": list(keys), "basis": "display_name_only"})
    return findings, links


def _link_layer_findings(
    clusters: Sequence[Sequence[EntityRecord]], links: Sequence[Mapping[str, Any]]
) -> List[Finding]:
    """Return name-linked clusters whose stated layers differ, to check before a link is confirmed."""
    found = []
    for link in links:
        layers = set().union(*(_explicit_layers(clusters[c]) for c in link["clusters"]))
        if len(layers) > 1:
            detail = f"name-linked records state different layers: {sorted(layers)}"
            found.append(Finding("layer_disagreement", "warning", link["alias"], detail, tuple(link["record_keys"])))
    return found


def _anchor_findings(loads: Sequence[SurfaceLoad]) -> List[Finding]:
    """Return anchors that name no entity."""
    found = []
    for load in loads:
        for orphan in load.orphan_anchors:
            subject = orphan.anchors.terminal_id or orphan.anchors.anchor_code or orphan.pointer
            key = (f"{orphan.surface}:{orphan.pointer}",)
            found.append(Finding("orphaned_anchor", "warning", subject, orphan.reason, key))
    return found


def _quarantine_findings(loads: Sequence[SurfaceLoad]) -> List[Finding]:
    """Return names a source says must not be instantiated."""
    found = []
    for load in loads:
        for q in load.quarantined:
            detail = f"must not instantiate; possible referent {q.possible_referent or 'UNKNOWN'}: {q.reason}"
            found.append(Finding("quarantined_reference", "info", q.reference, detail, (f"{q.surface}:{q.pointer}",)))
    return found


def _source_refs(cluster: Sequence[EntityRecord]) -> List[Dict[str, str]]:
    """Return every original source reference in a cluster."""
    return [vars(r.source) for r in sorted(cluster, key=lambda r: r.record_key)]


def _action_for(cluster: Sequence[EntityRecord], conflicted: bool, linked: bool) -> str:
    """Choose the proposed migration action for one cluster."""
    if conflicted:
        return "hold_for_reconciliation"
    if any("unresolved_slot" in r.notes for r in cluster):
        return "resolve_slot_against_canonrec"
    if _canonical_refs(cluster):
        return "mint_entity_id_and_link_sources"
    if linked:
        return "confirm_name_link"
    return "resolve_canonical_ref"


def _migration_mapping(
    clusters: Sequence[Sequence[EntityRecord]],
    findings: Sequence[Finding],
    links: Sequence[Mapping[str, Any]],
) -> List[Dict[str, Any]]:
    """Return one proposed action per cluster, keeping all source references."""
    conflicted_keys = {k for f in findings if f.severity == "error" for k in f.record_keys}
    linked = {c for link in links for c in link["clusters"]}
    mapping = []
    for number, cluster in enumerate(clusters):
        conflicted = any(r.record_key in conflicted_keys for r in cluster)
        mapping.append(
            {
                "cluster": number,
                "label": _cluster_label(cluster),
                "canonical_refs": sorted(_canonical_refs(cluster)),
                "proposed_action": _action_for(cluster, conflicted, number in linked),
                "entity_id": None,
                "source_refs": _source_refs(cluster),
            }
        )
    return mapping


def _counts(findings: Sequence[Finding]) -> Dict[str, int]:
    """Count findings by code."""
    out: Dict[str, int] = defaultdict(int)
    for finding in findings:
        out[finding.code] += 1
    return dict(sorted(out.items()))


def build_report(loads: Sequence[SurfaceLoad]) -> Dict[str, Any]:
    """Reconcile loaded surfaces into a report. Pure: reads nothing and writes nothing."""
    records = [r for load in loads for r in load.records]
    clusters = cluster_records(records)
    findings: List[Finding] = []
    for cluster in clusters:
        findings.extend(_cluster_findings(cluster))
    for record in records:
        findings.extend(_record_findings(record))
    findings.extend(_duplicate_id_findings(loads))
    alias_findings, links = _alias_findings(clusters)
    findings.extend(alias_findings)
    findings.extend(_link_layer_findings(clusters, links))
    findings.extend(_anchor_findings(loads))
    findings.extend(_quarantine_findings(loads))
    return {
        "report_version": REPORT_VERSION,
        "mode": "read_only",
        "surfaces": [{"surface": s.surface, "path": s.path, "file_digest": s.file_digest} for s in loads],
        "skipped_surfaces": dict(SKIPPED_SURFACES),
        "counts": {"records": len(records), "clusters": len(clusters), "findings": _counts(findings)},
        "records": [r.to_dict() for r in records],
        "findings": [f.to_dict() for f in findings],
        "candidate_links": list(links),
        "migration_mapping": _migration_mapping(clusters, findings, links),
    }


def reconcile_repository(root: str, loaders=DEFAULT_LOADERS) -> Dict[str, Any]:
    """Load every surface under root, reconcile, and confirm no source file changed."""
    loads = load_surfaces(root, loaders)
    report = build_report(loads)
    after = {s.path: file_digest(root, s.path) for s in loads}
    report["sources_unchanged"] = all(after[s.path] == s.file_digest for s in loads)
    return report
