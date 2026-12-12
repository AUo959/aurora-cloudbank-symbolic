"""Phase-6 sustained-fire heat model (amendment 2026-11-29c)."""
from __future__ import annotations

import pytest

from simulation.runtime.gumas_sensing_weapons.constants import FIRE_HEAT_FIELD
from simulation.runtime.gumas_sensing_weapons.thermal import (
    fire_block_reason,
    heat_by_ship,
    next_heat_by_ship,
    salvo_heat_q1000,
)

pytestmark = pytest.mark.unit
STOCKED = {"ammunition": 1000, "energy": 1000}


def _duty_cycle(salvo_q1000, steps=200):
    heat, fired = {}, 0
    for _ in range(steps):
        added = {}
        if fire_block_reason(STOCKED, 1, 1, heat.get("S", 0), salvo_q1000) is None:
            added["S"] = salvo_heat_q1000(salvo_q1000)
            fired += 1
        heat = next_heat_by_ship(heat, added, ["S"])
    return fired


def test_state_without_heat_field_starts_cold():
    assert heat_by_ship({}) == {}
    assert heat_by_ship({FIRE_HEAT_FIELD: {"S": 250}}) == {"S": 250}


def test_resources_are_checked_before_heat():
    assert fire_block_reason({"ammunition": 0, "energy": 1000}, 1, 1, 0, 800) == "insufficient_resources"
    assert fire_block_reason(STOCKED, 1, 1, 600, 800) == "thermal_limit"
    assert fire_block_reason(STOCKED, 1, 1, 520, 800) is None


def test_heat_dissipates_and_cold_ships_are_omitted():
    assert next_heat_by_ship({"S": 200}, {}, ["S"]) == {}
    assert next_heat_by_ship({"S": 400}, {"S": 480}, ["S", "T"]) == {"S": 580}


def test_sustained_rate_is_set_by_dissipation():
    max_effect = _duty_cycle(800)
    controlled = _duty_cycle(520)
    assert 120 <= max_effect <= 130  # ~62% of 200 steps
    assert controlled >= 190  # ~96%
    # Long-run delivered intensity is close for both postures.
    assert abs(max_effect * 800 - controlled * 520) <= 0.05 * controlled * 520
