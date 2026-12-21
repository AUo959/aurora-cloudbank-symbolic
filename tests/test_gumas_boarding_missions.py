"""Tests for opt-in embarked forces and boarding missions (gumas-boarding-missions-v0.1, fidelity packet P5).

Unit tests use small records. Tests that resolve canon run only when
GUMAS_CANONREC_ROOT names a clean CanonRec checkout at the pinned commit.
"""

from __future__ import annotations

import json
import os
from unittest import TestCase

import pytest

from simulation.runtime.gumas_asymmetric import AsymmetricScenarioError, resolve_asymmetric_inputs
from simulation.runtime.gumas_asymmetric.boarding_missions import (
    embarked_forces,
    load_boarding_mission_calibration,
    mission_assumptions,
)
from simulation.runtime.gumas_sensing_weapons import missions

CHECK = TestCase()
CANONREC_ROOT = os.environ.get("GUMAS_CANONREC_ROOT")
needs_canonrec = pytest.mark.skipif(not CANONREC_ROOT, reason="GUMAS_CANONREC_ROOT not set")

CALIBRATION = "simulation/calibration/gumas/GUMAS__CALIBRATION__BOARDING_MISSIONS__v0.1__2026-12-21.json"
SCENARIOS = "simulation/scenarios/gumas/"
BASE = SCENARIOS + "SCENARIO__P17_JUDICATOR_PRIME_BOARDING_MISSIONS__v0.1__2026-12-21.json"


def _params(**overrides):
    params = dict(load_boarding_mission_calibration(CALIBRATION)["parameters"])
    params.update(overrides)
    return params


def _ship(ship_id, side, *, shield=0, position=(0, 0, 0), detachments=None, role="line", disposition=None, lattice=0):
    physical = {
        "shield_capacity_milliunits": 1000,
        "shield_current_milliunits": shield,
        "effective_weapon_range_m": 10_000_000,
    }
    if detachments is not None:
        physical["embarked_detachments"] = detachments
        physical["boarding_mission"] = _params()
    if lattice:
        physical["recovery_lattice"] = 1
    return {
        "ship_id": ship_id,
        "side_id": side,
        "fleet_id": f"f-{side}",
        "role": role,
        "disposition": disposition,
        "position_um": list(position),
        "physical": physical,
        "capability_q1000": {"boarding_q1000": 300},
        "readiness_q1000": {"overall": 1000},
    }


def _contact(observer, target, distance_um):
    return {
        "observer_ship_id": observer,
        "target_ship_id": target,
        "classification": "hostile_confirmed",
        "contact_quality_q1000": 900,
        "distance_um": distance_um,
        "contact_sha256": f"{observer}>{target}",
    }


def _world(carrier_detachments=5, objective_shield=0, distance_um=400_000_000_000, **objective_kw):
    carrier = _ship("L-CARRIER", "loyalist", detachments=carrier_detachments)
    objective = _ship("R-FLAG", "rebel", shield=objective_shield, role="flagship_command",
                      position=(distance_um, 0, 0), **objective_kw)
    vessels = {carrier["ship_id"]: carrier, objective["ship_id"]: objective}
    contacts = [_contact("L-CARRIER", "R-FLAG", distance_um)]
    return vessels, contacts


def _state(macrostep=10, **fields):
    return {"macrostep_index": macrostep, "state_sha256": "s" * 64, **fields}


def _step(state, vessels, contacts, tactical="MAX_EFFECT_FIRE"):
    return missions.step_missions(state, vessels, contacts, {"f-loyalist": tactical, "f-rebel": tactical}, 7, "src")


@pytest.mark.unit
def test_commit_takes_the_mission_size_and_keeps_the_reserve_floor():
    vessels, contacts = _world()
    out = _step(_state(), vessels, contacts)
    mission = out["missions"][0]
    CHECK.assertEqual((mission["state"], mission["detachments"]), ("PREPARE", 4))
    CHECK.assertEqual(out["available"], {"L-CARRIER": 1})
    CHECK.assertEqual(mission["commit_estimate"]["reserve_after"], 1)


@pytest.mark.unit
def test_commit_that_would_breach_the_reserve_floor_is_refused():
    vessels, contacts = _world(carrier_detachments=1)
    out = _step(_state(), vessels, contacts)
    CHECK.assertEqual(out["missions"], [])
    CHECK.assertEqual(out["refusals"][0]["refusal"], "reserve_floor")


@pytest.mark.unit
def test_insertion_longer_than_the_survival_window_is_not_committed():
    vessels, contacts = _world(distance_um=3_000_000_000_000)
    out = _step(_state(), vessels, contacts)
    CHECK.assertEqual(out["refusals"][0]["refusal"], "insertion_exceeds_survival_window")


@pytest.mark.unit
def test_no_detachments_means_no_mission_mode():
    vessels, _ = _world()
    CHECK.assertTrue(missions.mission_mode(list(vessels.values())))
    for vessel in vessels.values():
        vessel["physical"].pop("embarked_detachments", None)
    CHECK.assertFalse(missions.mission_mode(list(vessels.values())))


def _run(vessels, contacts, steps, start=10, state=None):
    state = state or _state(start)
    history = []
    for offset in range(steps):
        out = _step({**state, "macrostep_index": start + offset}, vessels, contacts)
        history.append(out)
        state = {**state, "boarding_missions": out["missions"], "embarked_detachments_available": out["available"]}
    return history


@pytest.mark.unit
def test_lifecycle_runs_in_order_and_survivors_rejoin():
    vessels, contacts = _world()
    history = _run(vessels, contacts, 20)
    completed = [m for out in history for m in out["completed"]]
    CHECK.assertTrue(completed, "a mission should complete within 20 steps")
    states = [h["state"] for h in completed[0]["history"]]
    CHECK.assertEqual(states[:3], ["PREPARE", "SUPPRESS", "INSERT"])
    CHECK.assertIn(states[3], ("SECURE", "ABORT"))
    CHECK.assertEqual(states[4], "RECOVER")
    rejoined = completed[0]["rejoined_detachments"]
    CHECK.assertEqual(rejoined, completed[0]["survivors"])


@pytest.mark.unit
def test_shields_recovering_before_contact_abort_rather_than_repel():
    vessels, contacts = _world()
    history = _run(vessels, contacts, 3)
    mission = history[-1]["missions"][0]
    CHECK.assertEqual(mission["state"], "INSERT")
    vessels["R-FLAG"]["physical"]["shield_current_milliunits"] = 600
    state = _state(13, boarding_missions=[mission], embarked_detachments_available=history[-1]["available"])
    out = _step(state, vessels, contacts)
    aborted = next(m for m in out["missions"] if m["mission_id"] == mission["mission_id"])
    CHECK.assertEqual((aborted["state"], aborted["outcome"]), ("ABORT", "shields_recovered"))


@pytest.mark.unit
def test_recovery_lattice_shortens_recover():
    vessels, _ = _world()
    mission = {"source_ship_id": "L-CARRIER", "params": _params()}
    ctx = {"vessels_by_id": vessels}
    plain = missions._recover_steps(mission, ctx)
    vessels["L-CARRIER"]["physical"]["recovery_lattice"] = 1
    CHECK.assertLess(missions._recover_steps(mission, ctx), plain)


@pytest.mark.unit
def test_restriction_covers_insert_only_and_self_defence_reads_last_step():
    state = {
        "boarding_missions": [
            {"side_id": "loyalist", "objective_ship_id": "R-FLAG", "state": "INSERT"},
            {"side_id": "loyalist", "objective_ship_id": "R-OTHER", "state": "SUPPRESS"},
        ],
        "phase6_primary_targets": {"R-FLAG": "L-ESCORT"},
    }
    CHECK.assertEqual(missions.restricted_objectives(state), {"loyalist": frozenset({"R-FLAG"})})
    CHECK.assertEqual(missions.fired_on_by(state, "R-FLAG"), "L-ESCORT")


@pytest.mark.unit
def test_same_inputs_give_the_same_mission_records():
    first = _run(*_world(), 20)
    second = _run(*_world(), 20)
    CHECK.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))


@pytest.mark.unit
def test_embarked_forces_and_assumptions_need_a_basis():
    with pytest.raises(AsymmetricScenarioError):
        embarked_forces({"embarked_forces": {"loyalist": [{"class_id": "X", "instance": 1, "detachments": 2}]}})
    with pytest.raises(AsymmetricScenarioError):
        mission_assumptions({"assumptions": {"insertion_closing_speed_um_s": 1}})
    with pytest.raises(AsymmetricScenarioError):
        mission_assumptions({"assumptions": {"loss_permille_secured": 0, "basis": "x"}})
    CHECK.assertEqual(mission_assumptions({}), {})


@needs_canonrec
def test_side_without_stated_strength_is_recorded_and_judicator_prime_has_its_lattice():
    from simulation.runtime.gumas_asymmetric.scenario import load_scenario

    inputs = resolve_asymmetric_inputs(CANONREC_ROOT, load_scenario(BASE))
    record = inputs.t0["run_identity"]["boarding_missions"]
    CHECK.assertEqual(record["sides_without_stated_strength"], ["rebel"])
    prime = next(c for c in record["carriers"] if c["ship_id"] == "LOY-JUDICATOR-01")
    CHECK.assertEqual(prime["recovery_lattice"], "CANON_TEXT")


@needs_canonrec
def test_scenario_without_missions_carries_no_p5_fields():
    from simulation.runtime.gumas_asymmetric.scenario import load_scenario

    scenario = load_scenario(BASE)
    scenario.pop("boarding_missions")
    vessels = resolve_asymmetric_inputs(CANONREC_ROOT, scenario).t0["vessels"]
    CHECK.assertFalse(any("embarked_detachments" in v["physical"] for v in vessels))


@pytest.mark.unit
def test_restricted_objective_is_skipped_unless_it_fired_on_the_shooter():
    from simulation.runtime.gumas_sensing_weapons import kernel

    shooter = {"ship_id": "L-ESCORT", "physical": {"effective_weapon_range_m": 10_000_000, "firepower_milliunits": 1}}
    target = {"ship_id": "R-FLAG", "disposition": None, "physical": {"firepower_milliunits": 1000}}
    contact = _contact("L-ESCORT", "R-FLAG", 1_000)
    ranked = kernel._ranked_contacts(shooter, [contact], {"R-FLAG": target}, "MAX_EFFECT_FIRE")
    CHECK.assertEqual(len(ranked), 1)
    blocked = kernel._ranked_contacts(shooter, [contact], {"R-FLAG": target}, "MAX_EFFECT_FIRE", frozenset({"R-FLAG"}))
    CHECK.assertEqual(blocked, [])
