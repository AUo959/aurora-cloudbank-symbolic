"""Sustained-fire heat model for Phase 6 (amendment 2026-11-29c)."""
from __future__ import annotations

from typing import Any, Mapping

from simulation.runtime.gumas_movement_geometry.geometry import round_half_even_fraction

from .constants import (
    FIRE_HEAT_CAPACITY_Q1000,
    FIRE_HEAT_DISSIPATION_Q1000,
    FIRE_HEAT_FIELD,
    FIRE_HEAT_PER_FULL_SALVO_Q1000,
)


def heat_by_ship(state: Mapping[str, Any]) -> dict[str, int]:
    """Heat carried into this step; a state without the field starts cold."""
    raw = state.get(FIRE_HEAT_FIELD) or {}
    return {str(ship): int(value) for ship, value in raw.items()}


def salvo_heat_q1000(salvo_q1000: int) -> int:
    if salvo_q1000 <= 0:
        return 0
    return max(1, round_half_even_fraction(FIRE_HEAT_PER_FULL_SALVO_Q1000 * salvo_q1000, 1000))


def fire_block_reason(
    resources: Mapping[str, Any],
    ammo_cost: int,
    energy_cost: int,
    heat_q1000: int,
    salvo_q1000: int,
) -> str | None:
    """Why a selected shot cannot fire this step, or None when it can."""
    if int(resources.get("ammunition", 0)) < ammo_cost or int(resources.get("energy", 0)) < energy_cost:
        return "insufficient_resources"
    if heat_q1000 + salvo_heat_q1000(salvo_q1000) > FIRE_HEAT_CAPACITY_Q1000:
        return "thermal_limit"
    return None


def next_heat_by_ship(
    heat: Mapping[str, int],
    added: Mapping[str, int],
    ship_ids: list[str],
) -> dict[str, int]:
    """Add this step's salvo heat, then dissipate; cold ships are omitted."""
    result: dict[str, int] = {}
    for ship_id in sorted(ship_ids):
        value = int(heat.get(ship_id, 0)) + int(added.get(ship_id, 0)) - FIRE_HEAT_DISSIPATION_Q1000
        if value > 0:
            result[ship_id] = value
    return result
