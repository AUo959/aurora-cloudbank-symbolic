"""Deterministic Phase-6 boarding: insertion-team launch, transit, and assault.

Amendment 2026-11-29b. A dedicated boarding ship commits its one insertion team
against the enemy command node when it holds a weapons-quality contact on it
within its own weapon reach and the target's shields are failing. The team
closes at a fixed speed relative to the target. On arrival it is repelled if
the target's shields are up; otherwise it assaults, and a deterministic draw
decides whether the command ship is seized. A seizure is handed to Phase 7 as
a boarding effect; Phase 6 itself applies no damage.

Amendment 2026-12-20 (P3). A target whose physical block carries point defence
attrits the party: in flight, one draw per macrostep at a scenario-stated craft
interception rate (none when no rate is stated); on arrival, the suit leg cuts
party strength by the stated suit attrition. Targets without these fields are
unaffected.
"""
from __future__ import annotations

import hashlib
from typing import Any, Mapping, Sequence

from simulation.runtime.gumas_movement_geometry.constants import MACROSTEP_MS
from simulation.runtime.gumas_movement_geometry.geometry import round_half_even_fraction

from .constants import (
    BOARDING_CLOSING_SPEED_UM_S,
    BOARDING_COMMITTED_FIELD,
    BOARDING_LAUNCH_MAX_SHIELD_Q1000,
    BOARDING_MIN_CAPABILITY_Q1000,
    BOARDING_OPERATIONS_FIELD,
    BOARDING_SUCCESS_BASE_Q1000,
    BOARDING_SUCCESS_BOUNDS_Q1000,
    BOARDING_SUCCESS_DEFENSE_WEIGHT_Q1000,
    BOARDING_SUCCESS_DISRUPTION_WEIGHT_Q1000,
    BOARDING_SUCCESS_PARTY_WEIGHT_Q1000,
    BOARDING_TARGET_ROLE,
    FIRE_CONTACT_THRESHOLD_Q1000,
    FIRE_ELIGIBLE_CLASSIFICATIONS,
    POINT_DEFENSE_CRAFT_INTERCEPT_FIELD,
    POINT_DEFENSE_FIELD,
    POINT_DEFENSE_SUIT_ATTRITION_FIELD,
    PROTECTED_DISPOSITIONS,
)


def _boarding_capability(vessel: Mapping[str, Any]) -> int:
    capabilities = vessel.get("capability_q1000") or {}
    return int(capabilities.get("boarding_q1000", capabilities.get("boarding", 0)) or 0)


def _shield_fraction_q1000(vessel: Mapping[str, Any]) -> int:
    physical = vessel.get("physical") or {}
    capacity = int(physical.get("shield_capacity_milliunits") or 0)
    if capacity <= 0:
        return 0
    return round_half_even_fraction(int(physical.get("shield_current_milliunits") or 0) * 1000, capacity)


def _command_nodes(vessels_by_id: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """Map side_id to its command-node ship id."""
    nodes: dict[str, str] = {}
    for ship_id in sorted(vessels_by_id):
        vessel = vessels_by_id[ship_id]
        if str(vessel.get("role") or "") == BOARDING_TARGET_ROLE:
            nodes[str(vessel["side_id"])] = ship_id
    return nodes


def _launch_contact(
    source: Mapping[str, Any],
    target_id: str,
    contacts: Sequence[Mapping[str, Any]],
    tactical: str,
) -> Mapping[str, Any] | None:
    reach_um = int(source["physical"]["effective_weapon_range_m"]) * 1_000_000
    for contact in contacts:
        if contact["observer_ship_id"] != source["ship_id"] or contact["target_ship_id"] != target_id:
            continue
        if contact["classification"] not in FIRE_ELIGIBLE_CLASSIFICATIONS[tactical]:
            return None
        if int(contact["contact_quality_q1000"]) < FIRE_CONTACT_THRESHOLD_Q1000[tactical]:
            return None
        return contact if int(contact["distance_um"]) <= reach_um else None
    return None


def _can_launch(source: Mapping[str, Any], committed: frozenset[str], tactical: str) -> bool:
    return (
        str(source["ship_id"]) not in committed
        and str(source.get("disposition") or "") not in PROTECTED_DISPOSITIONS
        and _boarding_capability(source) >= BOARDING_MIN_CAPABILITY_Q1000
        and tactical != "HOLD_FIRE"
    )


def _enemy_node(nodes: Mapping[str, str], side_id: str) -> str | None:
    return next((node for side, node in sorted(nodes.items()) if side != side_id), None)


def _target_open(target: Mapping[str, Any]) -> bool:
    return (
        str(target.get("disposition") or "") not in PROTECTED_DISPOSITIONS
        and _shield_fraction_q1000(target) <= BOARDING_LAUNCH_MAX_SHIELD_Q1000
    )


def _operation(
    state: Mapping[str, Any], source: Mapping[str, Any], target_id: str, contact: Mapping[str, Any]
) -> dict[str, Any]:
    source_id = str(source["ship_id"])
    material = f"AURORA::GUMAS::PHASE6::BOARDING::{source_id}::{target_id}::{int(state['macrostep_index'])}"
    return {
        "operation_id": hashlib.sha256(material.encode("utf-8")).hexdigest(),
        "source_ship_id": source_id,
        "target_ship_id": target_id,
        "launch_macrostep_index": int(state["macrostep_index"]),
        "launch_elapsed_ms": int(state["elapsed_ms"]),
        "launch_distance_um": int(contact["distance_um"]),
        "remaining_um": int(contact["distance_um"]),
        "party_strength_q1000": _boarding_capability(source),
        "contact_sha256": contact["contact_sha256"],
    }


def _launch_for(
    state: Mapping[str, Any],
    source: Mapping[str, Any],
    vessels_by_id: Mapping[str, Mapping[str, Any]],
    contacts: Sequence[Mapping[str, Any]],
    tactical: str,
) -> dict[str, Any] | None:
    target_id = _enemy_node(_command_nodes(vessels_by_id), str(source["side_id"]))
    if target_id is None or not _target_open(vessels_by_id[target_id]):
        return None
    contact = _launch_contact(source, target_id, contacts, tactical)
    return None if contact is None else _operation(state, source, target_id, contact)


def _launches(
    state: Mapping[str, Any],
    vessels_by_id: Mapping[str, Mapping[str, Any]],
    contacts: Sequence[Mapping[str, Any]],
    tactical_by_fleet: Mapping[str, str],
) -> list[dict[str, Any]]:
    committed = frozenset(str(item) for item in state.get(BOARDING_COMMITTED_FIELD, []) or [])
    launches = []
    for source_id in sorted(vessels_by_id):
        source = vessels_by_id[source_id]
        tactical = tactical_by_fleet[str(source["fleet_id"])]
        if not _can_launch(source, committed, tactical):
            continue
        operation = _launch_for(state, source, vessels_by_id, contacts, tactical)
        if operation is not None:
            launches.append(operation)
    return launches


def _assault_draw(seed_u64: int, operation_id: str, source_sha256: str) -> int:
    material = f"AURORA::GUMAS::PHASE6::BOARDING_ASSAULT::{int(seed_u64):016x}::{operation_id}::{source_sha256}"
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=False) * 1000 // (2**64)


def _success_chance(operation: Mapping[str, Any], target: Mapping[str, Any]) -> int:
    disruption = 1000 - int((target.get("readiness_q1000") or {}).get("overall", 1000))
    low, high = BOARDING_SUCCESS_BOUNDS_Q1000
    chance = (
        BOARDING_SUCCESS_BASE_Q1000
        + round_half_even_fraction(BOARDING_SUCCESS_PARTY_WEIGHT_Q1000 * int(operation["party_strength_q1000"]), 1000)
        + round_half_even_fraction(BOARDING_SUCCESS_DISRUPTION_WEIGHT_Q1000 * disruption, 1000)
        - round_half_even_fraction(BOARDING_SUCCESS_DEFENSE_WEIGHT_Q1000 * _boarding_capability(target), 1000)
    )
    return max(low, min(high, chance))


def _point_defense_int(target: Mapping[str, Any], field: str) -> int:
    value = (target.get("physical") or {}).get(field, 0)
    return 0 if isinstance(value, bool) or not isinstance(value, int) else max(0, min(1000, value))


def _suit_leg(operation: Mapping[str, Any], target: Mapping[str, Any]) -> dict[str, Any]:
    """Return the party strength after point-defence suit-leg attrition; empty when the target has none."""
    defense = _point_defense_int(target, POINT_DEFENSE_FIELD)
    attrition = _point_defense_int(target, POINT_DEFENSE_SUIT_ATTRITION_FIELD)
    if not defense or not attrition:
        return {}
    cut = round_half_even_fraction(attrition * defense, 1000)
    strength = int(operation["party_strength_q1000"])
    return {
        "party_strength_q1000": strength - round_half_even_fraction(strength * cut, 1000),
        "party_strength_before_point_defense_q1000": strength,
        "suit_leg_point_defense_attrition_permille": cut,
    }


def _craft_intercept_draw(seed_u64: int, operation_id: str, macrostep_index: int, source_sha256: str) -> int:
    material = (
        "AURORA::GUMAS::PHASE6::BOARDING_POINT_DEFENSE::"
        f"{int(seed_u64):016x}::{operation_id}::{int(macrostep_index)}::{source_sha256}"
    )
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=False) * 1000 // (2**64)


def _craft_intercept_rate(target: Mapping[str, Any]) -> int:
    """Per-step chance that the target's point defence stops an insertion craft; 0 means no draw is made."""
    if str(target.get("disposition") or "") in PROTECTED_DISPOSITIONS or not _point_defense_int(
        target, POINT_DEFENSE_FIELD
    ):
        return 0
    return _point_defense_int(target, POINT_DEFENSE_CRAFT_INTERCEPT_FIELD)


def _craft_intercepted(
    operation: Mapping[str, Any], target: Mapping[str, Any], macrostep_index: int, seed_u64: int, source_sha256: str
) -> dict[str, Any] | None:
    """Return the resolved operation if point defence intercepts the craft this step, else None.

    An out-of-action defender fires no point defence.
    """
    rate = _craft_intercept_rate(target)
    if not rate:
        return None
    draw = _craft_intercept_draw(seed_u64, str(operation["operation_id"]), macrostep_index, source_sha256)
    if draw >= rate:
        return None
    result = dict(operation)
    result.update(
        {"outcome": "intercepted_by_point_defense", "intercept_rate_q1000": rate, "intercept_draw_q1000": draw}
    )
    return result


def _arrival(
    operation: Mapping[str, Any],
    target: Mapping[str, Any],
    seed_u64: int,
    source_sha256: str,
) -> dict[str, Any]:
    result = dict(operation)
    result["remaining_um"] = 0
    if str(target.get("disposition") or "") in PROTECTED_DISPOSITIONS:
        result["outcome"] = "target_out_of_action"
        return result
    if int((target.get("physical") or {}).get("shield_current_milliunits") or 0) > 0:
        result["outcome"] = "repelled_by_shields"
        return result
    result.update(_suit_leg(operation, target))
    chance = _success_chance(result, target)
    draw = _assault_draw(seed_u64, str(operation["operation_id"]), source_sha256)
    result.update({"success_chance_q1000": chance, "draw_q1000": draw})
    result["outcome"] = "command_seized" if draw < chance else "assault_failed"
    return result


def _advance(
    state: Mapping[str, Any],
    vessels_by_id: Mapping[str, Mapping[str, Any]],
    seed_u64: int,
    source_sha256: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    advance_um = BOARDING_CLOSING_SPEED_UM_S * MACROSTEP_MS // 1000
    in_flight: list[dict[str, Any]] = []
    resolved: list[dict[str, Any]] = []
    for raw in state.get(BOARDING_OPERATIONS_FIELD, []) or []:
        operation = dict(raw)
        target = vessels_by_id[str(operation["target_ship_id"])]
        intercepted = _craft_intercepted(operation, target, int(state["macrostep_index"]), seed_u64, source_sha256)
        if intercepted is not None:
            resolved.append(intercepted)
            continue
        operation["remaining_um"] = max(0, int(operation["remaining_um"]) - advance_um)
        if operation["remaining_um"] > 0:
            in_flight.append(operation)
            continue
        resolved.append(_arrival(operation, target, seed_u64, source_sha256))
    return in_flight, resolved


def _seizure_effects(resolved: Sequence[Mapping[str, Any]], state_sha256: str) -> list[dict[str, Any]]:
    effects = [
        {
            "boarding_effect_id": item["operation_id"],
            "kind": "command_seized",
            "source_ship_id": item["source_ship_id"],
            "target_ship_id": item["target_ship_id"],
            "source_state_sha256": state_sha256,
        }
        for item in resolved
        if item["outcome"] == "command_seized"
    ]
    return sorted(effects, key=lambda item: item["boarding_effect_id"])


def step_boarding(
    state: Mapping[str, Any],
    vessels_by_id: Mapping[str, Mapping[str, Any]],
    contacts: Sequence[Mapping[str, Any]],
    tactical_by_fleet: Mapping[str, str],
    seed_u64: int,
    source_sha256: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Advance in-flight teams, resolve arrivals, and launch new teams.

    Returns the boarding receipt and the boarding effect descriptors for Phase 7.
    """
    in_flight, resolved = _advance(state, vessels_by_id, seed_u64, source_sha256)
    intercept_drawn = any(
        _craft_intercept_rate(vessels_by_id[str(item["target_ship_id"])])
        for item in state.get(BOARDING_OPERATIONS_FIELD, []) or []
    )
    launches = _launches(state, vessels_by_id, contacts, tactical_by_fleet)
    prior = {str(item) for item in state.get(BOARDING_COMMITTED_FIELD, []) or []}
    receipt = {
        "launches": launches,
        "resolutions": sorted(resolved, key=lambda item: item["operation_id"]),
        "in_flight": sorted(in_flight + launches, key=lambda item: item["operation_id"]),
        "committed_ship_ids": sorted(prior | {item["source_ship_id"] for item in launches}),
        **({"intercept_draw_used": True} if intercept_drawn else {}),
    }
    return receipt, _seizure_effects(resolved, str(state["state_sha256"]))
