"""Memory disputes over interpretive memory (issue #1527, phase 1)."""

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from src.collab.continuity.interpretive import (
    InterpretiveRecord,
    RecordKind,
    SourceRef,
    validate_records,
)
from src.collab.continuity.memory_dispute import (
    ArbiterType,
    ArbitrationDecision,
    ConflictType,
    DisputeStatus,
    Layer,
    MemoryDispute,
    Outcome,
    current_state,
    validate,
)

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
RAW = InterpretiveRecord(memory_id="frag-7", kind=RecordKind.RAW_REFERENCE, creator="archive",
                         created_at=NOW, content_ref="store:frag-7")
A = InterpretiveRecord(memory_id="interp-a", kind=RecordKind.PERSPECTIVE, creator="crew-analyst",
                       created_at=NOW, confidence=0.6, sources=(SourceRef("frag-7"),), text="A reading.")
B = InterpretiveRecord(memory_id="interp-b", kind=RecordKind.HYPOTHESIS, creator="aurora",
                       created_at=NOW, confidence=0.4, sources=(SourceRef("frag-7"),), text="Another reading.")
RECORDS = (RAW, A, B)
DISPUTE = MemoryDispute(
    dispute_id="dsp-1", memory_ref="frag-7", interpretation_refs=("interp-a", "interp-b"),
    conflict_type=ConflictType.DIVERGENT_INTERPRETATION, status=DisputeStatus.UNDER_REVIEW,
    source_layer=Layer.L2, created_at=NOW, evidence_refs=("sherlock:case-1",),
    policy_refs=("thermax-precedent:L2-draft",), score_refs=("thermax:score-0.31",),
)


def _decision(**kw):
    base = {"decision_id": "dec-1", "dispute_id": "dsp-1", "arbiter_type": ArbiterType.ARBITRATION_PANEL,
            "outcome": Outcome.PRESERVE_PARALLEL, "rationale": "Both readings rest on the same fragment.",
            "created_at": NOW, "evidence_refs": ("sherlock:case-1",)}
    base.update(kw)
    return ArbitrationDecision(**base)


def _codes(problems):
    return {p.code for p in problems}


def test_competing_interpretations_coexist_with_their_own_provenance():
    assert validate_records(RECORDS) == []
    assert validate(RECORDS, [DISPUTE], [_decision()]) == []
    state = current_state(DISPUTE, [_decision()])
    assert state["interpretations"] == ["interp-a", "interp-b"]
    assert state["outcome"] == "preserve_parallel"
    assert state["grants_l1_authority"] is False


def test_unresolved_is_a_valid_outcome_without_evidence_beyond_the_dispute():
    assert validate(RECORDS, [DISPUTE], [_decision(outcome=Outcome.UNRESOLVED, evidence_refs=())]) == []


def test_preferring_one_reading_keeps_the_other_and_needs_a_real_target():
    prefer = _decision(outcome=Outcome.PREFER_INTERPRETATION, target_interpretation="interp-a")
    assert validate(RECORDS, [DISPUTE], [prefer]) == []
    state = current_state(DISPUTE, [prefer])
    assert state["preferred"] == "interp-a" and "interp-b" in state["interpretations"]
    assert "DSP-D008" in _codes(validate(RECORDS, [DISPUTE], [replace(prefer, target_interpretation="interp-z")]))


def test_a_score_alone_is_not_a_verdict():
    by_score = _decision(outcome=Outcome.SUPERSEDE_INTERPRETATION, target_interpretation="interp-b",
                         evidence_refs=("thermax:score-0.31",))
    assert "DSP-D007" in _codes(validate(RECORDS, [DISPUTE], [by_score]))


@pytest.mark.parametrize("action", ["delete_source", "delete_interpretation", "reconstruct_memory",
                                    "rewrite_memory", "investigate", "contain", "promote_to_canon"])
def test_decisions_cannot_erase_rewrite_investigate_or_contain(action):
    assert "DSP-D004" in _codes(validate(RECORDS, [DISPUTE], [_decision(downstream_actions=(action,))]))


def test_l2_doctrine_reaches_l1_only_through_a_cited_policy():
    asks_l1 = _decision(downstream_actions=("request_l1_review",), policy_refs=())
    assert "DSP-D006" in _codes(validate(RECORDS, [DISPUTE], [asks_l1]))
    assert validate(RECORDS, [DISPUTE], [replace(asks_l1, policy_refs=("continuity-policy:v1",))]) == []
    assert "DSP-D004" in _codes(validate(RECORDS, [DISPUTE], [_decision(downstream_actions=("grant_l1_authority",))]))


def test_decisions_are_append_only_and_appeals_follow_the_earlier_decision():
    first = _decision(outcome=Outcome.PREFER_INTERPRETATION, target_interpretation="interp-a")
    appeal = _decision(decision_id="dec-2", outcome=Outcome.PRESERVE_PARALLEL, supersedes_decision="dec-1")
    assert validate(RECORDS, [DISPUTE], [first, appeal]) == []
    assert current_state(DISPUTE, [first, appeal])["decisions"] == ["dec-1", "dec-2"]
    assert "DSP-D002" in _codes(validate(RECORDS, [DISPUTE], [first, replace(appeal, supersedes_decision=None)]))
    assert "DSP-D010" in _codes(validate(RECORDS, [DISPUTE], [first, replace(first, rationale="changed")]))
    closed = replace(first, appeal_available=False)
    assert "DSP-D003" in _codes(validate(RECORDS, [DISPUTE], [closed, appeal]))


@pytest.mark.parametrize("conflict", [ConflictType.SUSPECTED_OBFUSCATION, ConflictType.UNAUTHORIZED_MODIFICATION])
def test_manipulation_disputes_must_carry_evidence(conflict):
    dispute = replace(DISPUTE, conflict_type=conflict, interpretation_refs=("interp-a",), evidence_refs=())
    assert "DSP-P006" in _codes(validate(RECORDS, [dispute], []))
    assert validate(RECORDS, [replace(dispute, evidence_refs=("sherlock:case-2",))], []) == []


def test_deletion_and_identity_disputes():
    deletion = replace(DISPUTE, dispute_id="dsp-del", conflict_type=ConflictType.DELETION_DISPUTE,
                       interpretation_refs=("interp-b",))
    assert validate(RECORDS, [deletion], [_decision(dispute_id="dsp-del", outcome=Outcome.UNRESOLVED)]) == []
    identity = replace(DISPUTE, conflict_type=ConflictType.IDENTITY_BOUNDARY, interpretation_refs=("interp-a",))
    assert "DSP-P007" in _codes(validate(RECORDS, [identity], []))


def test_references_must_be_real_and_typed():
    divergent_one = replace(DISPUTE, interpretation_refs=("interp-a",))
    assert "DSP-P005" in _codes(validate(RECORDS, [divergent_one], []))
    wrong_memory = replace(DISPUTE, memory_ref="interp-a")
    assert "DSP-P003" in _codes(validate(RECORDS, [wrong_memory], []))
    raw_as_interp = replace(DISPUTE, interpretation_refs=("interp-a", "frag-7"))
    assert "DSP-P004" in _codes(validate(RECORDS, [raw_as_interp], []))
    assert "DSP-D001" in _codes(validate(RECORDS, [DISPUTE], [_decision(dispute_id="dsp-x")]))
    naive = replace(DISPUTE, created_at=datetime(2026, 12, 27, 12, 0))  # noqa: DTZ001 - naive on purpose
    assert "DSP-P002" in _codes(validate(RECORDS, [naive], []))


def test_validation_reads_only():
    before = (RECORDS, DISPUTE)
    validate(RECORDS, [DISPUTE], [_decision(downstream_actions=("delete_source",))])
    assert (RECORDS, DISPUTE) == before
