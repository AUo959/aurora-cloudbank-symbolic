"""Read-only adapters from current memory stores to interpretive records (issue #1371, phase 1).

They map records already held in memory; they open no store, write nothing and add
no claim the source does not make. Missing provenance stays missing so the
validator reports it. Stored text is referenced, not copied into new records.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import datetime
from typing import Any, List, Mapping, Optional, Sequence

from .interpretive import InterpretiveRecord, RecordKind, SourceRef

SUMMARY_MARKERS = frozenset({"summary", "summarized", "condensed"})


def _parse_time(value: Any) -> Any:
    """Return an aware datetime when value parses as one; otherwise return value unchanged."""
    if isinstance(value, datetime):
        return value
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return value
    return parsed


def _kind_from_metadata(metadata: Mapping[str, Any]) -> RecordKind:
    """Return SUMMARY only when the metadata says so; otherwise a raw reference."""
    declared = str(metadata.get("type") or metadata.get("kind") or "").lower()
    return RecordKind.SUMMARY if declared in SUMMARY_MARKERS else RecordKind.RAW_REFERENCE


def from_memory_retrieval(entry: Mapping[str, Any]) -> InterpretiveRecord:
    """Map one ``modules.memory_retrieval.store.MemoryStore`` entry."""
    metadata = entry.get("metadata") or {}
    sources = tuple(SourceRef(ref=str(r)) for r in metadata.get("source_ids") or [])
    return InterpretiveRecord(
        memory_id=str(entry.get("id", "")),
        kind=_kind_from_metadata(metadata),
        creator=str(metadata.get("creator") or metadata.get("source") or ""),
        created_at=_parse_time(entry.get("created_at")),
        sources=sources,
        confidence=metadata.get("confidence"),
        context_ids=(str(entry.get("context_id")),) if entry.get("context_id") else (),
        content_ref=f"memory_retrieval:{entry.get('id')}",
        origin="modules.memory_retrieval",
    )


def _as_mapping(obj: Any) -> Mapping[str, Any]:
    """Return a dataclass or mapping as a mapping."""
    if is_dataclass(obj) and not isinstance(obj, type):
        return asdict(obj)
    return obj


def from_orchestration_memory(memory: Any) -> InterpretiveRecord:
    """Map one ``OrchestrationMemory``: a raw observation of a decision and its outcome."""
    m = _as_mapping(memory)
    return InterpretiveRecord(
        memory_id=str(m.get("memory_id", "")),
        kind=RecordKind.RAW_REFERENCE,
        creator="aurora_orchestrator",
        created_at=_parse_time(m.get("timestamp")),
        sources=(SourceRef(ref=f"decision:{m.get('decision_id')}", locator=f"execution:{m.get('execution_id')}"),),
        context_ids=(str(m.get("dlp_context_tag", "")),),
        content_ref=f"institutional_memory:{m.get('memory_id')}",
        origin="src.aurora_orchestrator.institutional_memory",
    )


def from_pattern(pattern: Any, evidence_ids: Optional[Sequence[str]] = None) -> InterpretiveRecord:
    """Map one learned ``Pattern``: a hypothesis whose sources are the memories it came from, if known."""
    p = _as_mapping(pattern)
    return InterpretiveRecord(
        memory_id=str(p.get("pattern_id", "")),
        kind=RecordKind.HYPOTHESIS,
        creator="aurora_orchestrator.pattern_extractor",
        created_at=_parse_time(p.get("discovered_at")),
        sources=tuple(SourceRef(ref=str(e)) for e in evidence_ids or ()),
        confidence=p.get("confidence"),
        text=p.get("description"),
        origin="src.aurora_orchestrator.institutional_memory",
    )


def map_records(
    memory_entries: Sequence[Mapping[str, Any]] = (),
    orchestration: Sequence[Any] = (),
    patterns: Sequence[Any] = (),
) -> List[InterpretiveRecord]:
    """Map every given record. Nothing is read from disk."""
    out = [from_memory_retrieval(e) for e in memory_entries]
    out += [from_orchestration_memory(m) for m in orchestration]
    out += [from_pattern(p) for p in patterns]
    return out
