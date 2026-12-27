"""Glyphon Phase 1 (#1532): read-only semantic drift check on a fixed fixture."""

import copy

import pytest

from src.entities import glyphon
from src.entities.framework_evaluation import FrameworkRequest

PRIOR = [
    {"term": "Relay Agent", "meaning": "An L1 crew member who relays between layers.", "source_ref": "canon@a1#relay"},
    {"term": "Station Hour", "meaning": "One hour of station operations.", "source_ref": "canon@a1#hour"},
    {"term": "Watch", "meaning": "A four-hour duty period.", "source_ref": "canon@a1#watch"},
]
CURRENT = [
    {"term": "Relay", "meaning": "An L1 crew member who relays  between layers.", "source_ref": "canon@b2#relay"},
    {"term": "Station Hour", "meaning": "One hour of simulated time.", "source_ref": "canon@b2#hour"},
    {"term": "Watch", "meaning": "A four-hour duty period.", "source_ref": "canon@b2#watch"},
]
MAPPINGS = [{"from": "Relay Agent", "to": "Relay", "ref": "rename-log#12"}]


def _request(**state):
    base = {"prior": PRIOR, "current": CURRENT, "mappings": MAPPINGS}
    base.update(state)
    return FrameworkRequest(framework_id="glyphon", request_id="fixture-1", operation_type="semantic_comparison",
                            input_state=base, layer_context="L3", source_refs=("fixture:glyphon-phase1",))


def _kinds(result):
    return sorted(f.kind for f in result.findings)


def test_known_rename_and_one_unexplained_change():
    result = glyphon.evaluate(_request())
    assert result.status == "caution"
    assert _kinds(result) == ["known_rename", "meaning_changed", "unchanged"]
    changed = next(f for f in result.findings if f.kind == "meaning_changed")
    assert changed.details["prior"]["meaning"] == "One hour of station operations."
    assert changed.details["current"]["meaning"] == "One hour of simulated time."
    assert {"canon@a1#hour", "canon@b2#hour"} <= set(changed.evidence)


def test_result_is_advisory_and_never_mutates():
    request = _request()
    before = copy.deepcopy(request.input_state)
    result = glyphon.evaluate(request)
    assert request.input_state == before
    assert result.mutation_performed is False
    assert result.authorizes_l1_action is False
    assert result.confidence is None


def test_deterministic_content_and_order():
    first, second = glyphon.evaluate(_request()), glyphon.evaluate(_request())
    assert first == second
    assert first.deterministic_receipt.startswith("l3r-")
    reordered = glyphon.evaluate(_request(prior=list(reversed(PRIOR)), current=list(reversed(CURRENT))))
    assert [f.finding_id for f in reordered.findings] == [f.finding_id for f in first.findings]


def test_unmapped_removal_is_insufficient_evidence_not_a_guess():
    result = glyphon.evaluate(_request(mappings=[]))
    assert result.status == "insufficient_evidence"
    assert "unexplained_removal" in _kinds(result)
    assert "new_term" in _kinds(result)


def test_rename_that_changes_meaning_is_flagged():
    current = [dict(CURRENT[0], meaning="A message courier."), *CURRENT[1:]]
    assert "rename_with_meaning_change" in _kinds(glyphon.evaluate(_request(current=current)))


def test_matching_records_pass():
    result = glyphon.evaluate(_request(prior=PRIOR[2:], current=CURRENT[2:], mappings=[]))
    assert result.status == "pass"
    assert result.recommendations == ()


def test_not_applicable_and_missing_inputs():
    other = FrameworkRequest(framework_id="glyphon", request_id="r", operation_type="fleet_movement",
                             input_state={}, layer_context="L2")
    assert glyphon.evaluate(other).status == "not_applicable"
    assert glyphon.evaluate(_request(current=[])).status == "insufficient_evidence"


@pytest.mark.parametrize("edit, match", [
    ({"prior": [{"term": "x"}]}, "missing meaning, source_ref"),
    ({"current": [CURRENT[0], CURRENT[0]]}, "duplicate term"),
])
def test_malformed_records_are_refused(edit, match):
    with pytest.raises(glyphon.GlyphonInputError, match=match):
        glyphon.evaluate(_request(**edit))


def test_wrong_framework_is_refused():
    request = FrameworkRequest(framework_id="sentari", request_id="r", operation_type="semantic_comparison",
                               input_state={}, layer_context="L3")
    with pytest.raises(glyphon.GlyphonInputError):
        glyphon.evaluate(request)


def test_getter_sits_beside_the_existing_frameworks():
    assert glyphon.get_glyphon() is glyphon.evaluate
