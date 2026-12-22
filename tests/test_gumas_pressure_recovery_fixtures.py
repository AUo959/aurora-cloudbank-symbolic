"""Invariant checks for the GUMAS pressure and recovery scenario fixtures (#1469).

The fixtures declare inputs and measures only. These tests hold them to the
spec's source, agency and quarantine invariants. They run no simulation.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

FIXTURE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "gumas_pressure_recovery"
    / "scenarios.v0.1.json"
)
DATA = json.loads(FIXTURE.read_text())
SCENARIOS = DATA["scenarios"]
IDS = [s["fixture_id"] for s in SCENARIOS]

# State fields from the canon GUMAS state model (CanonRec c597209,
# L2_GUMAS_ENGINE__API_REFERENCE__v1.1__NAMING_INTEGRATED__2026-02-09.md).
CANON_FIELDS = {
    "factions": {
        "military_strength",
        "economic_strength",
        "technology_level",
        "population_stability",
        "trust_scores",
        "reputation",
        "verification_demand",
        "deal_discount",
        "coalition_invite_weight",
        "economic_potential",
    },
    "leaders": {
        "dominant_bias",
        "secondary_biases",
        "bias_intensity",
        "plasticity",
        "evidence_gain_multiplier",
        "risk_tolerance",
        "diplomacy_openness",
        "escalation_threshold",
        "oversight_resistance",
        "public_legitimacy",
        "elite_support",
        "institutional_control",
        "war_pressure",
        "war_losses",
        "betrayals",
        "scandals",
        "economic_shock",
    },
    "conflicts": {
        "phase",
        "war_cost_estimate",
        "stalemate_index",
        "internal_pressure",
        "mediation_available",
        "deescalation_probability",
        "eligible_compromises",
        "turns_active",
        "casualty_index",
    },
}
CANON_EVENT_TYPES = {
    "military_escalation",
    "diplomatic_overture",
    "espionage_exposure",
    "economic_shock",
    "leader_change",
    "treaty_proposal",
    "treaty_violation",
    "intelligence_leak",
    "humanitarian_crisis",
    "technology_breakthrough",
    "cultural_movement",
    "internal_coup",
    "mediation_offer",
    "trade_agreement",
    "economic_boom",
    "infrastructure_investment",
}
# Mechanics in root tools/mech_gov_001.py at 25649ea.
ROOT_MECHANICS = {
    "MECH-GOV-001",
    "MECH-GOV-002",
    "MECH-GOV-003",
    "MECH-DIP-001",
    "MECH-DIP-002",
    "MECH-DIP-003",
    "MECH-SOC-001",
    "MECH-SOC-002",
    "MECH-SOC-003",
    "MECH-SOC-005",
    "MECH-SOC-006",
    "MECH-SOC-007",
    "MECH-REB-004",
    "MECH-POW-001",
    "MECH-TER-001",
    "MECH-ECO-001",
    "MECH-CUL-002",
}
REQUIRED_CLASSES = {
    "crisis_adaptation",
    "successful_recovery",
    "partial_recovery",
    "failure",
    "relapse",
    "conflicting_strategies",
}
INVARIANTS = {
    "INV-SRC-1",
    "INV-AG-1",
    "INV-AG-2",
    "INV-AG-3",
    "INV-DET-1",
    "INV-Q-1",
    "INV-REC-1",
}
FORBIDDEN_KEYS = {
    "expected_outcome",
    "target_outcome",
    "target_state",
    "expected_state",
    "target_score",
    "decision",
    "decisions",
    "forced_action",
    "reward",
}


def _keys(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def test_fixture_set_is_not_canon_and_covers_every_class():
    assert DATA["canon_status"] == "not_canon"
    assert DATA["authority"] == "synthetic_fixture"
    assert {s["scenario_class"] for s in SCENARIOS} == REQUIRED_CLASSES
    assert len(IDS) == len(set(IDS))


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_every_value_and_event_names_a_declared_source(scenario):
    sources = DATA["sources"]
    for item in scenario["initial_conditions"] + scenario["scheduled_events"]:
        assert item["source"] in sources
        assert sources[item["source"]]["kind"] in {"canon", "design", "hypothesis"}


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_initial_conditions_use_canon_state_fields(scenario):
    for item in scenario["initial_conditions"]:
        group, _entity, field = item["variable"].split(".")
        assert field in CANON_FIELDS[group], item["variable"]


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_events_and_mechanics_are_known(scenario):
    assert {e["event_type"] for e in scenario["scheduled_events"]} <= CANON_EVENT_TYPES
    assert all(0 <= e["turn"] < scenario["turns"] for e in scenario["scheduled_events"])
    assert set(scenario["mechanics"]) <= ROOT_MECHANICS
    assert set(scenario["invariants"]) <= INVARIANTS


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_no_outcome_target_or_decision_is_declared(scenario):
    assert not _keys(scenario) & FORBIDDEN_KEYS


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_quarantined_inputs_are_never_causal(scenario):
    conditions = {c["variable"] for c in scenario["initial_conditions"]}
    for unknown in scenario["unknown_inputs"]:
        assert unknown["causal_use"] is False
        assert unknown["variable"] not in conditions


def test_fixture_names_are_placeholders_not_canon_entities():
    for scenario in SCENARIOS:
        for item in scenario["initial_conditions"]:
            assert item["variable"].split(".")[1].startswith("FIXTURE_")
        assert all(f.startswith("FIXTURE_") for f in scenario["factions"])


def test_success_and_failure_share_mechanics():
    by_class = {s["scenario_class"]: set(s["mechanics"]) for s in SCENARIOS}
    assert by_class["successful_recovery"] & by_class["failure"]
