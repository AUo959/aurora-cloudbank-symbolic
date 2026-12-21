"""Phase-6 resupply and air screen (amendment 2026-12-21c, fidelity packet P6).

Both read optional ``physical`` fields written by an opt-in asymmetric
scenario. A target with a friendly ``air_screen`` ship in action within range
(itself included) takes that screen's hit-chance adjustment; screens do not
stack. After fire, each ``resupply`` ship in action spends its own supply to
refill friendly ships' ammunition and energy within range, neediest first, up to
its per-step rate. Ships and states without these fields are unaffected.
"""
from __future__ import annotations

from typing import Any, Mapping, MutableMapping

from simulation.runtime.gumas_movement_geometry.geometry import separation_um

from .constants import AIR_SCREEN_FIELD, PROTECTED_DISPOSITIONS, RESUPPLY_FIELD

RESOURCE_CAP_Q1000 = 1000


def _in_action(vessel: Mapping[str, Any]) -> bool:
    return str(vessel.get("disposition") or "") not in PROTECTED_DISPOSITIONS


def _within(a: Mapping[str, Any], b: Mapping[str, Any], range_m: int) -> bool:
    return separation_um(a["position_um"], b["position_um"]) <= int(range_m) * 1_000_000


def screen_adjust_q1000(target: Mapping[str, Any], vessels_by_id: Mapping[str, Mapping[str, Any]]) -> int:
    """Strongest air-screen adjustment covering the target; 0 when none does."""
    best = 0
    for ship_id in sorted(vessels_by_id):
        screen = (vessels_by_id[ship_id].get("physical") or {}).get(AIR_SCREEN_FIELD)
        carrier = vessels_by_id[ship_id]
        if not screen or carrier["side_id"] != target["side_id"] or not _in_action(carrier):
            continue
        if _within(carrier, target, screen["range_m"]):
            best = min(best, int(screen["hit_chance_adjust_q1000"]))
    return best


def _need(resources: Mapping[str, Any]) -> int:
    return min(int(resources.get("ammunition", 0)), int(resources.get("energy", 0)))


def _give(receiver: MutableMapping[str, Any], budget: int) -> dict[str, int]:
    """Refill ammunition, then energy, from ``budget``; return what was given."""
    given = {}
    for key in ("ammunition", "energy"):
        room = RESOURCE_CAP_Q1000 - int(receiver[key])
        amount = min(room, budget - sum(given.values()))
        if amount > 0:
            receiver[key] = int(receiver[key]) + amount
            given[key] = amount
    return given


def _receivers(supplier_id: str, vessels: Mapping[str, Mapping[str, Any]], range_m: int) -> list[str]:
    supplier = vessels[supplier_id]
    ids = [
        ship_id for ship_id, vessel in vessels.items()
        if ship_id != supplier_id and vessel["side_id"] == supplier["side_id"] and _in_action(vessel)
        and _within(supplier, vessel, range_m)
    ]
    return sorted(ids, key=lambda ship_id: (_need(vessels[ship_id]["resources_q1000"]), ship_id))


def _supply_one(supplier_id: str, vessels: MutableMapping[str, MutableMapping[str, Any]]) -> list[dict[str, Any]]:
    supplier = vessels[supplier_id]
    spec = supplier["physical"][RESUPPLY_FIELD]
    budget = min(int(spec["rate_q1000_per_step"]), int(supplier["resources_q1000"].get("supply", 0)))
    transfers = []
    for receiver_id in _receivers(supplier_id, vessels, spec["range_m"]):
        if budget <= 0:
            break
        given = _give(vessels[receiver_id]["resources_q1000"], budget)
        if given:
            spent = sum(given.values())
            budget -= spent
            supplier["resources_q1000"]["supply"] = int(supplier["resources_q1000"]["supply"]) - spent
            transfers.append({"supplier_ship_id": supplier_id, "receiver_ship_id": receiver_id, **given})
    return transfers


def step_resupply(vessels: MutableMapping[str, MutableMapping[str, Any]]) -> list[dict[str, Any]]:
    """Run every in-action supplier once, in ship order; return the transfers."""
    transfers: list[dict[str, Any]] = []
    for ship_id in sorted(vessels):
        vessel = vessels[ship_id]
        if RESUPPLY_FIELD in (vessel.get("physical") or {}) and _in_action(vessel):
            transfers.extend(_supply_one(ship_id, vessels))
    return transfers
