"""Phase-6 boarding (amendment 2026-11-29b) and its Phase-7 seizure."""
from __future__ import annotations

import pytest

from simulation.runtime.gumas_damage_disposition.kernel import _apply_target_damage, _validate_boarding_effects
from simulation.runtime.gumas_sensing_weapons.boarding import step_boarding
from simulation.runtime.gumas_sensing_weapons.constants import (
    BOARDING_COMMITTED_FIELD,
    BOARDING_OPERATIONS_FIELD,
)

pytestmark = pytest.mark.unit
KM = 1_000_000_000  # micrometres


def _ship(ship_id, side, *, role="frigate", boarding=400, shield=0, disposition="combat_capable", overall=1000):
    return {
        "ship_id": ship_id,
        "side_id": side,
        "fleet_id": f"F-{side}",
        "role": role,
        "disposition": disposition,
        "capability_q1000": {"boarding_q1000": boarding},
        "physical": {
            "effective_weapon_range_m": 5_000_000,
            "shield_capacity_milliunits": 1000,
            "shield_current_milliunits": shield,
            "armor_integrity_milliunits": 1000,
            "armor_current_milliunits": 1000,
            "hull_integrity_milliunits": 1000,
            "hull_current_milliunits": 1000,
        },
        "readiness_q1000": {
            "overall": overall, "sensors": 1000, "ew": 1000,
            "propulsion": 1000, "weapons": 1000, "damage_control": 1000,
        },
        "damage_state": "undamaged",
        "morale_q1000": 900,
        "cohesion_q1000": 900,
    }


def _contact(observer, target, distance_km, *, quality=900, classification="hostile_confirmed"):
    return {
        "observer_ship_id": observer,
        "target_ship_id": target,
        "distance_um": distance_km * KM,
        "contact_quality_q1000": quality,
        "classification": classification,
        "contact_sha256": f"{observer}->{target}",
    }


def _world(*, target_shield=0, distance_km=4000, boarder_capability=990):
    vessels = {
        "A-SO": _ship("A-SO", "a", role="special_operations", boarding=boarder_capability),
        "A-FL": _ship("A-FL", "a", role="flagship_command", boarding=440, shield=1000),
        "B-FL": _ship("B-FL", "b", role="flagship_command", boarding=440, shield=target_shield),
    }
    contacts = [_contact("A-SO", "B-FL", distance_km)]
    return vessels, contacts


def _state(ops=(), committed=(), index=10):
    return {
        "macrostep_index": index,
        "elapsed_ms": index * 10_000,
        "state_sha256": "s" * 64,
        BOARDING_OPERATIONS_FIELD: list(ops),
        BOARDING_COMMITTED_FIELD: list(committed),
    }


TACTICAL = {"F-a": "MAX_EFFECT_FIRE", "F-b": "MAX_EFFECT_FIRE"}


def test_only_dedicated_boarding_ships_launch_at_a_failing_command_node():
    vessels, contacts = _world()
    receipt, effects = step_boarding(_state(), vessels, contacts, TACTICAL, 7, "x" * 64)
    assert [(item["source_ship_id"], item["target_ship_id"]) for item in receipt["launches"]] == [("A-SO", "B-FL")]
    assert receipt["committed_ship_ids"] == ["A-SO"]
    assert not effects
    line_ship, _ = _world(boarder_capability=620)
    assert not step_boarding(_state(), line_ship, contacts, TACTICAL, 7, "x" * 64)[0]["launches"]
    shielded, _ = _world(target_shield=900)
    assert not step_boarding(_state(), shielded, contacts, TACTICAL, 7, "x" * 64)[0]["launches"]
    hold = {"F-a": "HOLD_FIRE", "F-b": "HOLD_FIRE"}
    assert not step_boarding(_state(), vessels, contacts, hold, 7, "x" * 64)[0]["launches"]
    out_of_reach = [_contact("A-SO", "B-FL", 6000)]
    assert not step_boarding(_state(), vessels, out_of_reach, TACTICAL, 7, "x" * 64)[0]["launches"]


def test_one_team_per_ship_and_transit_takes_distance_over_closing_speed():
    vessels, contacts = _world(distance_km=400)
    receipt, _ = step_boarding(_state(), vessels, contacts, TACTICAL, 7, "x" * 64)
    ops = receipt["in_flight"]
    assert not step_boarding(_state(ops, ["A-SO"]), vessels, contacts, TACTICAL, 7, "x" * 64)[0]["launches"]
    steps = 0
    while ops:
        steps += 1
        receipt, _ = step_boarding(_state(ops, ["A-SO"], 11 + steps), vessels, contacts, TACTICAL, 7, "x" * 64)
        ops = [item for item in receipt["in_flight"] if not item.get("outcome")]
    # 400 km at 8 km/s is 50 s, five 10 s macrosteps.
    assert steps == 5
    assert receipt["resolutions"][0]["outcome"] in {"command_seized", "assault_failed"}


def test_arrival_is_repelled_by_restored_shields_and_replays_exactly():
    vessels, contacts = _world(distance_km=50)
    launched = step_boarding(_state(), vessels, contacts, TACTICAL, 7, "x" * 64)[0]["in_flight"]
    vessels["B-FL"]["physical"]["shield_current_milliunits"] = 10
    repelled = step_boarding(_state(launched, ["A-SO"], 11), vessels, contacts, TACTICAL, 7, "x" * 64)[0]
    assert repelled["resolutions"][0]["outcome"] == "repelled_by_shields"
    vessels["B-FL"]["physical"]["shield_current_milliunits"] = 0
    first = step_boarding(_state(launched, ["A-SO"], 11), vessels, contacts, TACTICAL, 7, "x" * 64)
    assert first == step_boarding(_state(launched, ["A-SO"], 11), vessels, contacts, TACTICAL, 7, "x" * 64)
    resolution = first[0]["resolutions"][0]
    assert 50 <= resolution["success_chance_q1000"] <= 950
    assert (resolution["outcome"] == "command_seized") == bool(first[1])


def test_seizure_disables_the_command_ship_without_physical_damage():
    target = _ship("B-FL", "b", role="flagship_command")
    effect = {
        "boarding_effect_id": "op1",
        "kind": "command_seized",
        "source_ship_id": "A-SO",
        "target_ship_id": "B-FL",
        "source_state_sha256": "s" * 64,
    }
    receipt_in = {"prior_state_sha256": "s" * 64, "boarding_effect_descriptors": [effect]}
    seized = _validate_boarding_effects(receipt_in, {"B-FL": target})
    after, receipt = _apply_target_damage(target, [], seized["B-FL"])
    assert after["disposition"] == "disabled"
    assert after["physical"]["hull_current_milliunits"] == 1000
    assert receipt["physical_disposition"] == {"before": "combat_capable", "after": "disabled"}
    assert receipt["readiness"]["delta"]["overall"] == -1000
    assert receipt["boarding_effect_ids"] == ["op1"]
