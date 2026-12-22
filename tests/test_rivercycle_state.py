"""RiverCycle state engine and Narrative River projection (issue #1528)."""

from __future__ import annotations

import copy
import dataclasses

import pytest

from modules.narrative_river.models import (
    ChannelCondition,
    EvidenceClaim,
    IncomingFlow,
    NarrativeReservoir,
    NarrativeSediment,
)
from modules.rivercycle.harness import (
    BASELINE_REVISION,
    _runtime_class,
    deterministic_projection,
)
from modules.rivercycle.narrative_projection import PROJECTION_ID, project_for_narrative
from modules.rivercycle.state_engine import derive_state
from modules.rivercycle.state_types import (
    Evidence,
    FeedbackReturn,
    Pressure,
    Reservoir,
    RiverCycleState,
    Sediment,
    equivalence_view,
)

EV = (Evidence("communications", 0, 0),)


def _run(seed: int = 1337, *, derive: bool, ticks: int = 6):
    runtime = _runtime_class()()
    runtime.init_run(cloudbank_revision=BASELINE_REVISION, seed=seed, persist=False)
    states: list[RiverCycleState] = []
    for tick in range(ticks):
        if tick in (0, 3):
            runtime.send_communication(f"message at {tick}")
        if derive:
            states.append(
                derive_state(runtime.export_state(), states[-1] if states else None)
            )
        runtime.advance(15)
    if derive:
        states.append(derive_state(runtime.export_state(), states[-1]))
    return runtime, states


def _resolve(export: dict, evidence: Evidence):
    ledger = export
    for part in evidence.ledger.split("."):
        ledger = ledger[part]
    if isinstance(evidence.index, int):
        return ledger[evidence.index]
    return (
        ledger[evidence.index] if isinstance(ledger, dict) else evidence.index in ledger
    )


def test_same_export_gives_identical_state():
    runtime, _ = _run(derive=False)
    export = runtime.export_state()
    assert derive_state(export).to_dict() == derive_state(export).to_dict()


def test_replay_equivalence_across_runs():
    _, first = _run(derive=True)
    _, second = _run(derive=True)
    assert [equivalence_view(s.to_dict()) for s in first] == [
        equivalence_view(s.to_dict()) for s in second
    ]
    assert [s.state_id for s in first] == [s.state_id for s in second]


def test_deriving_state_changes_nothing_in_the_run():
    plain, _ = _run(derive=False)
    observed, _ = _run(derive=True)
    assert deterministic_projection(plain.export_state()) == deterministic_projection(
        observed.export_state()
    )
    assert plain._rng._counter == observed._rng._counter


def test_export_is_not_mutated():
    runtime, _ = _run(derive=False)
    export = runtime.export_state()
    before = copy.deepcopy(export)
    derive_state(export)
    assert export == before


def _cited(state: RiverCycleState) -> list[Evidence]:
    cited = [
        e for item in state.pressures + state.feedback_returns for e in item.evidence
    ]
    cited += [e for r in state.reservoirs for e in r.evidence]
    cited += [s.origin for s in state.sediment]
    return cited + [e for s in state.sediment for e in s.resolved_by]


def test_every_record_cites_evidence_that_exists_in_the_export():
    runtime, states = _run(derive=True)
    export = runtime.export_state()
    cited = [e for e in _cited(states[-1]) if e.ledger != "manifest.active_quarantines"]
    assert cited
    assert all(_resolve(export, e) for e in cited)
    assert all(flow.evidence for state in states for flow in state.flows)


def test_pressure_narrows_without_naming_a_response():
    names = {f.name for f in dataclasses.fields(Pressure)}
    assert not names & {
        "response",
        "outcome",
        "action",
        "decision",
        "prescribed_response",
    }
    with pytest.raises(ValueError):
        Pressure("p", "t", "s", 1.5, "u", "n", "f", EV)
    with pytest.raises(ValueError):
        Pressure("p", "t", "s", 0.5, "u", "n", "f", ())


def test_reservoir_conserves_what_flows_in():
    _, states = _run(derive=True)
    for state in states:
        for reservoir in state.reservoirs:
            assert reservoir.inflow == reservoir.released + reservoir.held
    with pytest.raises(ValueError):
        Reservoir("r", "t", inflow=2, released=1, held=0, unit="m", evidence=EV)


def _of_type(state: RiverCycleState, kind: str) -> list[Sediment]:
    return [s for s in state.sediment if s.sediment_type == kind]


def test_sediment_persists_until_evidence_resolves_it():
    _, states = _run(derive=True)
    for state in states:
        quarantines = _of_type(state, "quarantined_fact")
        assert [s.status for s in quarantines] == ["active", "active"]
    messages = _of_type(states[-1], "undelivered_message")
    assert [s.status for s in messages] == ["resolved", "resolved"]
    assert [s.resolved_by[0].ledger for s in messages] == ["station_records"] * 2
    with pytest.raises(ValueError):
        Sediment("s", "t", "d", 0, EV[0], status="resolved")


def test_sediment_without_resolution_evidence_stays_active():
    runtime, states = _run(derive=True, ticks=1)
    first = states[0]
    export = runtime.export_state()
    export["station_records"] = []
    state = derive_state(export, first)
    message = [s for s in state.sediment if s.sediment_type == "undelivered_message"]
    assert message and message[0].status == "active"


def test_feedback_separates_observation_candidate_and_approval():
    _, states = _run(derive=True)
    returns = states[-1].feedback_returns
    assert returns and all(
        r.stage == "candidate" and r.approval_ref is None for r in returns
    )
    with pytest.raises(ValueError):
        FeedbackReturn("f", "approved", "o", "seen", "implies", EV)
    with pytest.raises(ValueError):
        FeedbackReturn("f", "candidate", "o", "seen", None, EV)
    approved = FeedbackReturn(
        "f", "approved", "o", "seen", "implies", EV, approval_ref="receipt-1"
    )
    with pytest.raises(ValueError):
        dataclasses.replace(states[-1], feedback_returns=(approved,))


def test_state_refuses_actor_interpretations_and_mutation():
    state = derive_state(_run(derive=False)[0].export_state())
    with pytest.raises(ValueError):
        dataclasses.replace(state, actor_interpretations=({"actor_id": "x"},))
    with pytest.raises(ValueError):
        dataclasses.replace(state, mutation_policy="apply")
    with pytest.raises(ValueError):
        dataclasses.replace(state, canon_status="canon")


def test_narrative_projection_validates_and_keeps_provenance():
    _, states = _run(derive=True)
    projection = project_for_narrative(states[-1])
    assert projection["projection_id"] == PROJECTION_ID
    assert projection["actor_interpretations"] == []
    models = {
        "incoming_flows": IncomingFlow,
        "sediment": NarrativeSediment,
        "reservoirs": NarrativeReservoir,
        "channel_conditions": ChannelCondition,
        "evidence_state": EvidenceClaim,
    }
    for key, model in models.items():
        for item in projection[key]:
            model(**item)
    for item in projection["incoming_flows"] + projection["evidence_state"]:
        assert item["provenance"]
        assert all(p["authority_status"] == "draft" for p in item["provenance"])
    assert all(c["status"] == "instrument_output" for c in projection["evidence_state"])
