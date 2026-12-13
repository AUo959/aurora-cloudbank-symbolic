"""Shield regeneration for Phase 7 (amendment 2026-11-29d)."""
from __future__ import annotations

from typing import Any, Iterable, MutableMapping

from simulation.runtime.gumas_movement_geometry.geometry import round_half_even_fraction

from .constants import (
    SHIELD_REGEN_ENERGY_COST_Q1000,
    SHIELD_REGEN_EXCLUDED_DISPOSITIONS,
    SHIELD_REGEN_PER_STEP_Q1000,
)


def _regen_amount(vessel: MutableMapping[str, Any]) -> int:
    """Shield a ship may regain this step, or 0 when it cannot regenerate."""
    if str(vessel.get("disposition") or "") in SHIELD_REGEN_EXCLUDED_DISPOSITIONS:
        return 0
    physical = vessel["physical"]
    shield_max = int(physical["shield_capacity_milliunits"])
    missing = shield_max - int(physical["shield_current_milliunits"])
    energy = int((vessel.get("resources_q1000") or {}).get("energy", 0))
    if missing <= 0 or energy < SHIELD_REGEN_ENERGY_COST_Q1000:
        return 0
    rate = max(1, round_half_even_fraction(shield_max * SHIELD_REGEN_PER_STEP_Q1000, 1000))
    return min(missing, rate)


def regenerate_shields(
    vessels: MutableMapping[str, MutableMapping[str, Any]],
    hit_ship_ids: Iterable[str],
) -> list[dict[str, Any]]:
    """Regenerate shields on every eligible ship not hit this step, in ship order."""
    hit = frozenset(hit_ship_ids)
    receipts: list[dict[str, Any]] = []
    for ship_id in sorted(vessels):
        vessel = vessels[ship_id]
        amount = 0 if ship_id in hit else _regen_amount(vessel)
        if not amount:
            continue
        physical = vessel["physical"]
        before = int(physical["shield_current_milliunits"])
        physical["shield_current_milliunits"] = before + amount
        vessel["resources_q1000"]["energy"] = (
            int(vessel["resources_q1000"]["energy"]) - SHIELD_REGEN_ENERGY_COST_Q1000
        )
        if (
            vessel.get("damage_state") == "shield_damaged"
            and before + amount == int(physical["shield_capacity_milliunits"])
        ):
            vessel["damage_state"] = "undamaged"
        receipts.append(
            {
                "ship_id": ship_id,
                "shield_before_milliunits": before,
                "regenerated_milliunits": amount,
                "shield_after_milliunits": before + amount,
                "energy_cost_q1000": SHIELD_REGEN_ENERGY_COST_Q1000,
            }
        )
    return receipts
