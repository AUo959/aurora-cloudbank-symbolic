from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from simulation.runtime.gumas_battle_orchestrator import (
    Phase9Error,
    derive_live_observations,
    execute_macrostep,
    initialize_run_context,
)
from simulation.runtime.gumas_battle_orchestrator.identity import hash_without_field
from simulation.runtime.gumas_movement_geometry.constants import (
    MACROSTEP_MS,
    P17_AXES_UM,
    Q12,
)
from simulation.runtime.gumas_movement_geometry.kernel import (
    _hash_without_field as state_hash,
    initialize_motion_state,
)

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / (
    "simulation/baselines/gumas/" "GUMAS__BASELINE__FLASH_REBELLION_PLANETOID_EQUAL_FLEETS__v1.2__2026-08-11.json"
)


def _baseline():
    return json.loads(BASELINE.read_text(encoding="utf-8"))


def _t0_vessel(index: int, side: str, fleet: str):
    sign = -1 if side == "loyalist" else 1
    return {
        "ship_id": f"{side}-ship-{index:02d}",
        "side_id": side,
        "fleet_id": fleet,
        "baseline_class_id": "synthetic-baseline-class",
        "canonrec_class_id": "synthetic-canonrec-class",
        "organization_id": "synthetic-organization",
        "role": "synthetic-role",
        "formation_slot": index,
        "position_m": [sign * 6_000_000, index * 10_000, 2_000_000],
        "velocity_mm_s": [0, 0, 0],
        "attitude": {
            "frame": "P17_SCENARIO_INERTIAL_XYZ",
            "forward_q12": [-sign * Q12, 0, 0],
            "up_q12": [0, 0, Q12],
        },
        "physical": {
            "max_accel_mm_s2": 50_000,
            "firepower_milliunits": 10_000,
            "shield_capacity_milliunits": 10_000,
            "shield_current_milliunits": 10_000,
            "armor_integrity_milliunits": 10_000,
            "armor_current_milliunits": 10_000,
            "hull_integrity_milliunits": 10_000,
            "hull_current_milliunits": 10_000,
            "effective_weapon_range_m": 1_500_000,
            "sensor_range_m": 3_000_000,
        },
        "capability_q1000": {
            "sensors": 600,
            "mobility": 500,
            "electronic_warfare_q1000": 500,
            "stealth_q1000": 500,
            "carrier_projection_q1000": 250,
        },
        "resources_q1000": {
            "fuel": 1000,
            "energy": 1000,
            "ammunition": 1000,
            "supply": 1000,
        },
        "readiness_q1000": {
            "overall": 1000,
            "sensors": 1000,
            "ew": 1000,
            "propulsion": 1000,
            "weapons": 1000,
            "damage_control": 1000,
        },
        "command": {},
        "morale_q1000": 1000,
        "cohesion_q1000": 1000,
        "damage_state": "undamaged",
        "disposition": "combat_capable",
        "provenance": {"test_fixture": True},
    }


def _synthetic_run():
    baseline = _baseline()
    vessels = []
    for side, data in sorted(baseline["sides"].items()):
        vessels.extend(_t0_vessel(index, side, data["fleet_id"]) for index in range(19))
    t0 = {
        "schema": "aurora://simulation/gumas/deterministic_t0_physical_state/v1.0",
        "run_identity": {"test_fixture": True},
        "planetoid": {
            "semi_axes_m": {
                "a": P17_AXES_UM[0] // 1_000_000,
                "b": P17_AXES_UM[1] // 1_000_000,
                "c": P17_AXES_UM[2] // 1_000_000,
            },
            "integration_step_ms": MACROSTEP_MS,
        },
        "vessels": sorted(vessels, key=lambda item: item["ship_id"]),
    }
    t0["t0_sha256"] = state_hash(t0, "t0_sha256")
    state = initialize_motion_state(t0)
    context = initialize_run_context(t0, state, baseline)
    return baseline, t0, state, context


def _rehash_state(state):
    state["state_sha256"] = state_hash(state, "state_sha256")


def test_genesis_live_observation_replay_and_mapping_order_are_exact():
    baseline, _, state, context = _synthetic_run()
    first = execute_macrostep(state, baseline, context)
    replay = execute_macrostep(copy.deepcopy(state), copy.deepcopy(baseline), context)
    reversed_baseline = copy.deepcopy(baseline)
    reversed_baseline["sides"] = dict(reversed(list(reversed_baseline["sides"].items())))
    reordered = execute_macrostep(copy.deepcopy(state), reversed_baseline, context)

    assert first == replay == reordered
    assert first["ledger_entry"]["previous_ledger_entry_sha256"] == "GENESIS"
    assert first["ledger_entry"]["run0_executed"] is False
    assert first["reporter_invoked"] is False
    assert first["can_continue"] is True
    for side, observation in first["observations_by_side"].items():
        assert observation["contact_quality"] == 0
        assert observation["uncertainty"] == 1000
        assert observation["negotiation_signal"] == 0
        assert len(observation) == 16
        assert all(type(value) is int and 0 <= value <= 1000 for value in observation.values())
        receipt = first["observation_receipts_by_side"][side]
        assert receipt["enemy_raw_material_state_used"] is False
        assert receipt["source_phase6_receipt_sha256"] == "GENESIS"


def test_unseen_enemy_material_does_not_leak_but_own_state_is_causal():
    baseline, _, state, context = _synthetic_run()
    original, _ = derive_live_observations(state, baseline, context)

    enemy_mutation = copy.deepcopy(state)
    rebel = next(v for v in enemy_mutation["vessels"] if v["side_id"] == "rebel")
    rebel["physical"]["hull_current_milliunits"] = 1
    rebel["readiness_q1000"]["weapons"] = 1
    rebel["resources_q1000"]["ammunition"] = 1
    _rehash_state(enemy_mutation)
    mutated, _ = derive_live_observations(enemy_mutation, baseline, context)
    assert mutated["loyalist"] == original["loyalist"]
    assert mutated["rebel"]["own_damage"] > original["rebel"]["own_damage"]

    own_mutation = copy.deepcopy(state)
    loyal = next(v for v in own_mutation["vessels"] if v["side_id"] == "loyalist")
    loyal["resources_q1000"]["fuel"] = 0
    loyal["resources_q1000"]["ammunition"] = 0
    _rehash_state(own_mutation)
    changed, _ = derive_live_observations(own_mutation, baseline, context)
    assert changed["loyalist"]["logistics_strain"] > original["loyalist"]["logistics_strain"]
    assert changed["loyalist"]["withdrawal_viability"] <= original["loyalist"]["withdrawal_viability"]


def test_continuation_consumes_prior_resolution_and_hash_chains_ledger():
    baseline, _, state, context = _synthetic_run()
    first = execute_macrostep(state, baseline, context)
    second = execute_macrostep(first["committed_state"], baseline, context, first["checkpoint"])
    replay = execute_macrostep(
        copy.deepcopy(first["committed_state"]),
        copy.deepcopy(baseline),
        context,
        copy.deepcopy(first["checkpoint"]),
    )
    assert second == replay
    assert second["ledger_entry"]["previous_ledger_entry_sha256"] == first["ledger_entry"]["ledger_entry_sha256"]
    assert second["ledger_entry"]["macrostep_index"] == 2
    for side, receipt in second["observation_receipts_by_side"].items():
        assert receipt["decision_epoch"] == 1
        assert (
            receipt["source_phase8_resolution_state_sha256"]
            == first["phase8_resolution_state"]["resolution_state_sha256"]
        )
        assert (
            receipt["prior_live_observation_receipt_sha256"]
            == first["observation_receipts_by_side"][side]["live_observation_receipt_sha256"]
        )


def test_contact_damage_memory_and_closing_pressure_are_side_local():
    baseline, _, state, context = _synthetic_run()
    first = execute_macrostep(state, baseline, context)
    committed = first["committed_state"]
    loyal_id = next(v["ship_id"] for v in committed["vessels"] if v["side_id"] == "loyalist")
    rebel_id = next(v["ship_id"] for v in committed["vessels"] if v["side_id"] == "rebel")

    def contact(distance):
        value = {
            "observer_ship_id": loyal_id,
            "target_ship_id": rebel_id,
            "distance_um": distance,
            "contact_quality_q1000": 800,
            "identity_quality_q1000": 700,
            "classification": "hostile_confirmed",
        }
        value["contact_sha256"] = hash_without_field(value, "contact_sha256")
        return value

    effect_id = "attributable-effect"
    phase6 = {
        "contacts": [contact(1_100_000_000_000)],
        "effect_descriptors": [
            {
                "effect_id": effect_id,
                "source_ship_id": loyal_id,
                "target_ship_id": rebel_id,
            }
        ],
    }
    phase6["phase6_receipt_sha256"] = hash_without_field(phase6, "phase6_receipt_sha256")
    phase7 = {
        "target_damage_receipts": [
            {
                "target_ship_id": rebel_id,
                "effect_ids": [effect_id],
                "hull": {"new_hull_loss_q1000": 200},
            }
        ]
    }
    phase7["phase7_receipt_sha256"] = hash_without_field(phase7, "phase7_receipt_sha256")
    observed, receipts = derive_live_observations(
        committed,
        baseline,
        context,
        previous_phase6_receipt=phase6,
        previous_phase7_receipt=phase7,
        previous_resolution_state=first["phase8_resolution_state"],
        previous_phase8_receipt=first["phase8_receipt"],
        previous_observation_receipts_by_side=first["observation_receipts_by_side"],
    )
    assert observed["loyalist"]["contact_quality"] > 0
    assert observed["loyalist"]["enemy_damage_estimate"] > 0
    assert observed["rebel"]["contact_quality"] == 0
    assert receipts["loyalist"]["enemy_damage_estimate_q1000_by_target"][rebel_id] == 200

    phase6_next = {
        "contacts": [contact(900_000_000_000)],
        "effect_descriptors": [],
    }
    phase6_next["phase6_receipt_sha256"] = hash_without_field(phase6_next, "phase6_receipt_sha256")
    phase7_next = {"target_damage_receipts": []}
    phase7_next["phase7_receipt_sha256"] = hash_without_field(phase7_next, "phase7_receipt_sha256")
    observed_next, receipts_next = derive_live_observations(
        committed,
        baseline,
        context,
        previous_phase6_receipt=phase6_next,
        previous_phase7_receipt=phase7_next,
        previous_resolution_state=first["phase8_resolution_state"],
        previous_phase8_receipt=first["phase8_receipt"],
        previous_observation_receipts_by_side=receipts,
    )
    assert observed_next["loyalist"]["enemy_closing_pressure"] > 0
    assert receipts_next["loyalist"]["enemy_damage_estimate_q1000_by_target"][rebel_id] == 200


def test_roster_ledger_and_source_identity_mutations_fail_closed():
    baseline, _, state, context = _synthetic_run()
    roster_mutation = copy.deepcopy(state)
    roster_mutation["vessels"][0]["side_id"] = "third-party"
    _rehash_state(roster_mutation)
    with pytest.raises(Phase9Error, match="roster"):
        execute_macrostep(roster_mutation, baseline, context)

    first = execute_macrostep(state, baseline, context)
    bad_checkpoint = copy.deepcopy(first["checkpoint"])
    bad_checkpoint["ledger_entry"]["previous_committed_state_sha256"] = "0" * 64
    with pytest.raises(Phase9Error, match="ledger"):
        execute_macrostep(first["committed_state"], baseline, context, bad_checkpoint)

    bad_context = copy.deepcopy(context)
    bad_context["accepted_source_identities"]["phase9_orchestrator"]["bundle_sha256"] = "0" * 64
    bad_context["run_identity_sha256"] = hash_without_field(bad_context, "run_identity_sha256")
    with pytest.raises(Phase9Error, match="source identity drift"):
        execute_macrostep(state, baseline, bad_context)


def test_terminal_checkpoint_refuses_another_macrostep_before_command():
    baseline, _, state, context = _synthetic_run()
    first = execute_macrostep(state, baseline, context)
    committed = copy.deepcopy(first["committed_state"])
    checkpoint = copy.deepcopy(first["checkpoint"])

    resolution = checkpoint["phase8_resolution_state"]
    resolution["terminal_outcome"]["terminated"] = True
    resolution["terminal_outcome"]["termination_mode"] = "test_terminal"
    resolution["resolution_state_sha256"] = hash_without_field(resolution, "resolution_state_sha256")
    committed["last_phase8_resolution_state_sha256"] = resolution["resolution_state_sha256"]
    _rehash_state(committed)

    phase8 = checkpoint["phase8_receipt"]
    phase8["resolution_state_sha256"] = resolution["resolution_state_sha256"]
    phase8["next_state_sha256"] = committed["state_sha256"]
    phase8["terminal_outcome"] = copy.deepcopy(resolution["terminal_outcome"])
    phase8["phase8_receipt_sha256"] = hash_without_field(phase8, "phase8_receipt_sha256")

    ledger = checkpoint["ledger_entry"]
    ledger["phase8_next_state_sha256"] = committed["state_sha256"]
    ledger["phase8_resolution_state_sha256"] = resolution["resolution_state_sha256"]
    ledger["phase8_receipt_sha256"] = phase8["phase8_receipt_sha256"]
    ledger["terminal_outcome"] = copy.deepcopy(resolution["terminal_outcome"])
    ledger["ledger_entry_sha256"] = hash_without_field(ledger, "ledger_entry_sha256")

    with pytest.raises(Phase9Error, match="terminal checkpoint"):
        execute_macrostep(committed, baseline, context, checkpoint)


def test_position_for_advantage_reference_carries_track_velocity_and_standoff():
    from simulation.runtime.gumas_battle_orchestrator import orchestrator as orch

    def vessel(ship_id, fleet_id, side_id, position, velocity, weapon_range_m, disposition=None):
        item = {
            "ship_id": ship_id,
            "fleet_id": fleet_id,
            "side_id": side_id,
            "position_um": list(position),
            "velocity_um_s": list(velocity),
            "physical": {"effective_weapon_range_m": weapon_range_m},
        }
        if disposition:
            item["disposition"] = disposition
        return item

    state = {
        "state_sha256": "state",
        "vessels": [
            vessel("A1", "FA", "a", (0, 0, 0), (0, 0, 0), 5_000_000),
            vessel("A2", "FA", "a", (0, 0, 0), (0, 0, 0), 4_000_000),
            vessel("A3", "FA", "a", (0, 0, 0), (0, 0, 0), 1_000_000, disposition="destroyed"),
            vessel("B1", "FB", "b", (10, 0, 0), (2, 0, 0), 5_000_000),
            vessel("B2", "FB", "b", (30, 0, 0), (4, 0, 0), 5_000_000),
        ],
    }
    decisions = {
        "a": {"fleet_id": "FA", "orders": {"specialist_intents": {"navigation": "POSITION_FOR_ADVANTAGE"}}},
        "b": {"fleet_id": "FB", "orders": {"specialist_intents": {"navigation": "POSITION_FOR_ADVANTAGE"}}},
    }
    receipts = {
        "a": {
            "source_phase6_receipt_sha256": "p6",
            "selected_contact_evidence": [
                {"target_ship_id": "B1", "contact_quality_q1000": 600},
                {"target_ship_id": "B2", "contact_quality_q1000": 800},
            ],
        },
        "b": {"source_phase6_receipt_sha256": "p6", "selected_contact_evidence": []},
    }
    refs = orch._motion_references(state, decisions, receipts)
    assert set(refs) == {"FA"}
    assert refs["FA"]["position_um"] == [20, 0, 0]
    assert refs["FA"]["velocity_um_s"] == [3, 0, 0]
    # 800/1000 of the shortest active weapon range; the destroyed hull is ignored.
    assert refs["FA"]["standoff_um"] == 4_000_000 * 1_000_000 * 800 // 1000


def test_motion_references_ignore_contacts_assessed_out_of_action():
    from simulation.runtime.gumas_battle_orchestrator.orchestrator import _motion_references

    def ship(ship_id, fleet, position, disposition="combat_capable"):
        return {"ship_id": ship_id, "fleet_id": fleet, "position_um": list(position), "velocity_um_s": [0, 0, 0],
                "disposition": disposition, "physical": {"effective_weapon_range_m": 1_000_000}}

    state = {"state_sha256": "s", "vessels": [
        ship("A1", "FA", (0, 0, 0)),
        ship("B1", "FB", (10, 0, 0)),
        ship("B2", "FB", (1_000, 0, 0)),
    ]}
    decision = {"fleet_id": "FA", "orders": {"specialist_intents": {"navigation": "POSITION_FOR_ADVANTAGE"}}}
    contact = lambda target: {"target_ship_id": target, "contact_quality_q1000": 800}  # noqa: E731

    def receipt(targets, estimates):
        return {"source_phase6_receipt_sha256": "r",
                "selected_contact_evidence": [contact(target) for target in targets],
                "enemy_damage_estimate_q1000_by_target": estimates}

    assessed = receipt(["B1", "B2"], {"B1": 0, "B2": 850})
    refs = _motion_references(state, {"a": decision}, {"a": assessed})
    assert refs["FA"]["position_um"] == [10, 0, 0]
    assert _motion_references(state, {"a": decision}, {"a": receipt(["B2"], {"B1": 0, "B2": 900})}) == {}

    # Section 4.2: raw enemy disposition is never consulted. A wreck the side
    # has no attributable evidence for is still steered on.
    state["vessels"][2]["disposition"] = "destroyed"
    unassessed = receipt(["B1", "B2"], {"B1": 0, "B2": 849})
    assert _motion_references(state, {"a": decision}, {"a": unassessed})["FA"]["position_um"] == [505, 0, 0]


def test_threat_picture_uses_side_local_damage_evidence_not_raw_disposition():
    baseline, _, state, context = _synthetic_run()
    first = execute_macrostep(state, baseline, context)
    committed = first["committed_state"]
    loyal_id = next(v["ship_id"] for v in committed["vessels"] if v["side_id"] == "loyalist")
    rebel_ids = sorted(v["ship_id"] for v in committed["vessels"] if v["side_id"] == "rebel")
    contacted, uncontacted = rebel_ids[0], rebel_ids[1]

    contact = {
        "observer_ship_id": loyal_id,
        "target_ship_id": contacted,
        "distance_um": 1_100_000_000_000,
        "contact_quality_q1000": 800,
        "identity_quality_q1000": 700,
        "classification": "hostile_confirmed",
    }
    contact["contact_sha256"] = hash_without_field(contact, "contact_sha256")

    def observe(state_value, hull_loss):
        effect_id = "attributable-effect"
        phase6 = {
            "contacts": [contact],
            "effect_descriptors": [{"effect_id": effect_id, "source_ship_id": loyal_id, "target_ship_id": contacted}],
        }
        phase6["phase6_receipt_sha256"] = hash_without_field(phase6, "phase6_receipt_sha256")
        phase7 = {"target_damage_receipts": [
            {"target_ship_id": contacted, "effect_ids": [effect_id], "hull": {"new_hull_loss_q1000": hull_loss}}
        ]}
        phase7["phase7_receipt_sha256"] = hash_without_field(phase7, "phase7_receipt_sha256")
        observed, _ = derive_live_observations(
            state_value,
            baseline,
            context,
            previous_phase6_receipt=phase6,
            previous_phase7_receipt=phase7,
            previous_resolution_state=first["phase8_resolution_state"],
            previous_phase8_receipt=first["phase8_receipt"],
            previous_observation_receipts_by_side=first["observation_receipts_by_side"],
        )
        return observed["loyalist"]

    original = observe(committed, 200)
    assert original["contact_quality"] > 0

    # Hidden enemy dispositions, contacted or not, must not move the picture.
    for target in (uncontacted, contacted):
        mutated = copy.deepcopy(committed)
        next(v for v in mutated["vessels"] if v["ship_id"] == target)["disposition"] = "destroyed"
        _rehash_state(mutated)
        assert observe(mutated, 200) == original

    # The side's own attributable hull-loss evidence does remove the threat.
    assessed = observe(committed, 850)
    assert assessed["contact_quality"] == 0
    assert assessed["enemy_damage_estimate"] > original["enemy_damage_estimate"]
