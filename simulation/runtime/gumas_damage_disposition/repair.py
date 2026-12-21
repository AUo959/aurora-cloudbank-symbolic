"""Armor repair for Phase 7 (amendment 2026-12-21c, fidelity packet P6).

A ship whose ``physical`` block carries ``repair_drones`` restores armor, after
damage and shield regeneration, on every friendly ship in action within range
(itself included) that was not hit this step. A ship in reach of several
repairers is repaired once, by the strongest. Hull is never repaired in battle
and damage states are left as they are. Ships without repairers in reach are
unaffected, so runs without ``repair_drones`` keep their receipts.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, MutableMapping

from simulation.runtime.gumas_movement_geometry.geometry import round_half_even_fraction, separation_um

from .constants import REPAIR_DRONES_FIELD, SHIELD_REGEN_EXCLUDED_DISPOSITIONS


def _in_action(vessel: Mapping[str, Any]) -> bool:
    return str(vessel.get("disposition") or "") not in SHIELD_REGEN_EXCLUDED_DISPOSITIONS


def _repairers(vessels: Mapping[str, Mapping[str, Any]]) -> list[str]:
    return [
        ship_id for ship_id in sorted(vessels)
        if REPAIR_DRONES_FIELD in (vessels[ship_id].get("physical") or {}) and _in_action(vessels[ship_id])
    ]


def _best_rate(ship: Mapping[str, Any], repairers: list[str], vessels: Mapping[str, Mapping[str, Any]]) -> int:
    best = 0
    for repairer_id in repairers:
        repairer = vessels[repairer_id]
        spec = repairer["physical"][REPAIR_DRONES_FIELD]
        if repairer["side_id"] != ship["side_id"]:
            continue
        if separation_um(repairer["position_um"], ship["position_um"]) <= int(spec["range_m"]) * 1_000_000:
            best = max(best, int(spec["armor_permille_per_step"]))
    return best


def repair_armor(
    vessels: MutableMapping[str, MutableMapping[str, Any]],
    hit_ship_ids: Iterable[str],
) -> list[dict[str, Any]]:
    """Repair armor on eligible ships, in ship order; return the receipts."""
    repairers = _repairers(vessels)
    if not repairers:
        return []
    hit = frozenset(hit_ship_ids)
    receipts = []
    for ship_id in sorted(vessels):
        ship = vessels[ship_id]
        if ship_id in hit or not _in_action(ship):
            continue
        physical = ship["physical"]
        missing = int(physical["armor_integrity_milliunits"]) - int(physical["armor_current_milliunits"])
        rate = _best_rate(ship, repairers, vessels)
        amount = min(missing, round_half_even_fraction(int(physical["armor_integrity_milliunits"]) * rate, 1000))
        if amount <= 0:
            continue
        before = int(physical["armor_current_milliunits"])
        physical["armor_current_milliunits"] = before + amount
        receipts.append({"ship_id": ship_id, "armor_before_milliunits": before, "repaired_milliunits": amount})
    return receipts
