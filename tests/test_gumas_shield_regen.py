"""Phase-7 shield regeneration (amendment 2026-11-29d)."""
from __future__ import annotations

import pytest

from simulation.runtime.gumas_damage_disposition.regen import regenerate_shields

pytestmark = pytest.mark.unit


def _vessel(shield, *, capacity=10_000, energy=500, disposition="combat_capable", damage_state="shield_damaged"):
    return {
        "disposition": disposition,
        "damage_state": damage_state,
        "physical": {"shield_capacity_milliunits": capacity, "shield_current_milliunits": shield},
        "resources_q1000": {"energy": energy},
    }


def test_unhit_ship_regains_fifteen_per_thousand_and_pays_energy():
    vessels = {"S": _vessel(0)}
    receipts = regenerate_shields(vessels, [])
    assert vessels["S"]["physical"]["shield_current_milliunits"] == 150
    assert vessels["S"]["resources_q1000"]["energy"] == 499
    assert receipts == [
        {
            "ship_id": "S",
            "shield_before_milliunits": 0,
            "regenerated_milliunits": 150,
            "shield_after_milliunits": 150,
            "energy_cost_q1000": 1,
        }
    ]


def test_hit_disabled_full_and_drained_ships_do_not_regenerate():
    vessels = {
        "HIT": _vessel(0),
        "DIS": _vessel(0, disposition="disabled"),
        "FULL": _vessel(10_000, damage_state="undamaged"),
        "DRY": _vessel(0, energy=0),
    }
    assert regenerate_shields(vessels, ["HIT"]) == []
    assert all(v["physical"]["shield_current_milliunits"] in (0, 10_000) for v in vessels.values())


def test_regeneration_caps_at_capacity_and_clears_shield_damage():
    vessels = {"S": _vessel(9_900)}
    receipts = regenerate_shields(vessels, [])
    assert receipts[0]["regenerated_milliunits"] == 100
    assert vessels["S"]["physical"]["shield_current_milliunits"] == 10_000
    assert vessels["S"]["damage_state"] == "undamaged"


def test_empty_shield_recharges_in_about_eleven_minutes():
    vessels = {"S": _vessel(0, capacity=16_580, energy=1000)}
    steps = 0
    while vessels["S"]["physical"]["shield_current_milliunits"] < 16_580:
        regenerate_shields(vessels, [])
        steps += 1
    assert 66 <= steps <= 68  # 10 s macrosteps
