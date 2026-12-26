"""Tests for sourced interpretive memory records and read-only adapters (issue #1371, phase 1)."""

import json
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
import pytest

from src.aurora_orchestrator.institutional_memory import OrchestrationMemory, Pattern
from src.collab.continuity.entities import VerificationStatus
from src.collab.continuity.interpretive import (
    CanonConflict,
    CompressionManifest,
    Disposition,
    DriftAnnotation,
    DriftSeverity,
    InterpretiveRecord,
    OmittedItem,
    RecordKind,
    ReviewStatus,
    SourceRef,
    open_reviews,
    report,
    validate_records,
)
from src.collab.continuity.interpretive_adapters import (
    from_memory_retrieval,
    from_orchestration_memory,
    from_pattern,
    map_records,
)

REPO = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((REPO / "schemas/continuity/continuity_interpretive_record.v0.1.schema.json").read_text())
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)


def _raw(memory_id="raw-1", **kw):
    """Return a raw reference record."""
    base = dict(
        memory_id=memory_id,
        kind=RecordKind.RAW_REFERENCE,
        creator="olivia",
        created_at=NOW,
        content_ref=f"store:{memory_id}",
    )
    base.update(kw)
    return InterpretiveRecord(**base)


def _summary(**kw):
    """Return a summary that condenses raw-1 and omits raw-2 without retaining it."""
    base = dict(
        memory_id="sum-1",
        kind=RecordKind.SUMMARY,
        creator="aurora",
        created_at=NOW,
        confidence=0.7,
        sources=(SourceRef("raw-1"),),
        compression=CompressionManifest(
            condensed=("raw-1",), omitted=(OmittedItem("raw-2", "private", retained=False),)
        ),
    )
    base.update(kw)
    return InterpretiveRecord(**base)


def _codes(problems):
    """Return problem codes."""
    return {p.code for p in problems}


@pytest.mark.unit
def test_complete_set_validates_and_serializes():
    """A raw record and an honest summary pass, and both match the schema."""
    records = [_raw(), _summary()]
    assert validate_records(records) == []
    for record in records:
        jsonschema.validate(record.to_dict(), SCHEMA)


@pytest.mark.unit
@pytest.mark.parametrize(
    "record,code",
    [
        (_raw(creator=""), "MEM-P001"),
        (_raw(created_at=datetime(2026, 12, 19)), "MEM-P002"),
        (_raw(confidence=1.5), "MEM-P003"),
        (_raw(content_ref=None), "MEM-P004"),
        (_summary(verification_status=VerificationStatus.VERIFIED), "MEM-P005"),
    ],
)
def test_provenance_gaps_are_reported(record, code):
    """Identity, creator, time, confidence, sources and self-verification are checked."""
    assert code in _codes(validate_records([_raw("raw-1"), record] if record.memory_id != "raw-1" else [record]))


@pytest.mark.unit
def test_summary_must_name_what_it_condenses():
    """A summary with no manifest, or condensing an uncited item, fails lineage."""
    assert "MEM-L001" in _codes(validate_records([_raw(), _summary(compression=None)]))
    bad = _summary(compression=CompressionManifest(condensed=("raw-1", "raw-9")))
    assert "MEM-L002" in _codes(validate_records([_raw(), bad]))


@pytest.mark.unit
def test_omitted_material_cannot_claim_retention_without_location():
    """Compression cannot claim the omitted content is kept unless it says where."""
    manifest = CompressionManifest(condensed=("raw-1",), omitted=(OmittedItem("raw-2", "size", retained=True),))
    assert "MEM-L003" in _codes(validate_records([_raw(), _summary(compression=manifest)]))


@pytest.mark.unit
def test_lineage_rejects_self_reference_unknown_sources_and_dangling_supersession():
    """Self-citation, unlocated sources and a missing replacement are reported."""
    records = [
        _raw("a", sources=(SourceRef("a"),)),
        _raw("b", sources=(SourceRef("ghost"),)),
        _raw("c", sources=(SourceRef("ext", digest="d" * 64),)),
        _raw("d", disposition=Disposition.SUPERSEDED, superseded_by="nowhere"),
    ]
    problems = validate_records(records)
    assert {"MEM-L004", "MEM-L005", "MEM-L006"} <= _codes(problems)
    assert not any(p.message.startswith("c:") for p in problems)


@pytest.mark.unit
def test_dispositions_are_distinct_and_redaction_drops_text():
    """Redacted and purge-requested records cannot keep their text; archive can."""
    assert "MEM-D001" in _codes(validate_records([_raw(disposition=Disposition.REDACTED, text="kept")]))
    assert "MEM-D001" in _codes(validate_records([_raw(disposition=Disposition.PURGE_REQUESTED, text="kept")]))
    assert validate_records([_raw(disposition=Disposition.ARCHIVED, text="kept")]) == []
    assert len({d.value for d in Disposition}) == 5


@pytest.mark.unit
def test_drift_and_conflicts_are_surfaced_not_reconciled():
    """Open drift and conflicts appear in the report; closing either needs a reference."""
    drift = DriftAnnotation("drift_detector", ("ledger:42",), DriftSeverity.HIGH)
    conflict = CanonConflict("ORION.ENTITY.0010", "Karl Sorensen", "canon/L1/0010.md")
    record = _summary(drift=(drift,), conflicts=(conflict,))
    reviews = open_reviews([_raw(), record])
    assert reviews["drift"][0]["severity"] == "high"
    assert reviews["conflicts"][0]["canonical_ref"] == "ORION.ENTITY.0010"
    closed = _summary(
        drift=(DriftAnnotation("d", ("e",), DriftSeverity.LOW, ReviewStatus.REMEDIATED),),
        conflicts=(CanonConflict("X", "y", "z", ReviewStatus.DISMISSED),),
    )
    assert {"MEM-R002", "MEM-R003"} <= _codes(validate_records([_raw(), closed]))
    assert "MEM-R001" in _codes(
        validate_records([_raw(), _summary(drift=(DriftAnnotation("", (), DriftSeverity.LOW),))])
    )


@pytest.mark.unit
def test_memory_retrieval_entry_maps_without_copying_text():
    """A MemoryStore entry becomes a raw reference that points at the store and holds no text."""
    entry = {
        "id": "m1",
        "context_id": "ctx",
        "content": "secret notes",
        "created_at": "2026-12-19T12:00:00+00:00",
        "metadata": {"creator": "olivia"},
    }
    record = from_memory_retrieval(entry)
    assert record.kind is RecordKind.RAW_REFERENCE
    assert record.text is None
    assert record.content_ref == "memory_retrieval:m1"
    assert validate_records([record]) == []
    summary = from_memory_retrieval({**entry, "id": "m2", "metadata": {"type": "summary", "creator": "a"}})
    assert summary.kind is RecordKind.SUMMARY
    assert "MEM-L001" in _codes(validate_records([summary]))


@pytest.mark.unit
def test_orchestration_patterns_without_evidence_are_flagged():
    """A learned pattern is a hypothesis; without its source memories it fails provenance."""
    memory = OrchestrationMemory(
        memory_id="om1",
        decision_id="d1",
        execution_id="e1",
        timestamp="2026-12-19T12:00:00+00:00",
        decision={},
        outcome={},
        system_state_before={},
    )
    pattern = Pattern(
        pattern_id="p1",
        pattern_type="load",
        description="scale at noon",
        conditions={},
        recommended_action="scale",
        success_rate=0.9,
        sample_size=10,
        discovered_at="2026-12-19T12:00:00+00:00",
        last_updated="2026-12-19T12:00:00+00:00",
    )
    records = map_records(orchestration=[memory], patterns=[pattern])
    assert records[1].kind is RecordKind.HYPOTHESIS
    assert "MEM-P004" in _codes(validate_records(records))
    assert validate_records([from_orchestration_memory(memory), from_pattern(pattern, ["om1"])]) == []


@pytest.mark.unit
def test_report_is_read_only_and_counts():
    """The report counts kinds and problems and carries no text."""
    out = report([_raw(text="body"), _summary()])
    assert out["mode"] == "read_only"
    assert out["counts"]["by_kind"] == {"raw_reference": 1, "summary": 1}
    assert "body" not in json.dumps(out)


@pytest.mark.unit
def test_dismissed_drift_needs_a_reference():
    """Dismissing drift hides it from open reviews, so it needs a reference just as remediation does."""
    bare = DriftAnnotation("d", ("e",), DriftSeverity.LOW, ReviewStatus.DISMISSED)
    assert "MEM-R002" in _codes(validate_records([_raw(), _summary(drift=(bare,))]))
    explained = DriftAnnotation("d", ("e",), DriftSeverity.LOW, ReviewStatus.DISMISSED, "review:17 false positive")
    assert "MEM-R002" not in _codes(validate_records([_raw(), _summary(drift=(explained,))]))
