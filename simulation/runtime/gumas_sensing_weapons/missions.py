"""Deterministic Phase-6 boarding missions (amendment 2026-12-21b, fidelity packet P5).

A ship whose ``physical`` block carries ``embarked_detachments`` commits them as
a mission instead of the single opportunistic launch of amendment 2026-11-29b.

Lifecycle, one transition per macrostep at most:

``PREPARE`` (1 step) -> ``SUPPRESS`` until the objective's shields fall to the
launch threshold (abort after a step limit) -> ``INSERT``: the craft close at
the boarding speed, point defence may intercept them (P3), and the mission
aborts if the shields recover above the threshold; on contact the suit leg
(P3) and one assault draw decide -> ``SECURE`` (command seized) or ``ABORT``
-> ``RECOVER`` for a set number of steps, shorter with a recovery lattice ->
survivors rejoin the carrier's reserve and can be committed again.

A side commits only when a carrier holds a weapons-quality contact on the
enemy command node within its own weapon reach, the commit leaves at least the
reserve floor uncommitted, and the estimated insertion time fits inside the
survival window. Refusals are recorded with their reason.

A mission whose carrier is out of action before ``INSERT`` aborts: its craft
never launch.

During ``INSERT`` the side holds fire on the objective only from the step in
which waiting for the craft is expected to take it out of action sooner than
the guns alone would (amendment 2026-12-26; see ``_hold_estimate``). While it holds,
a ship the objective fired on in the previous step may still fire on it
(self-defence, logged on the attempt). Every parameter is scenario calibration on the carrying ship.
Without ``embarked_detachments`` on any ship, nothing here runs.
"""
from __future__ import annotations

import hashlib
from typing import Any, Mapping, Sequence

from simulation.runtime.gumas_movement_geometry.constants import MACROSTEP_MS
from simulation.runtime.gumas_movement_geometry.geometry import round_half_even_fraction, separation_um

from .boarding import (
    _command_nodes,
    _craft_intercept_rate,
    _craft_intercepted,
    _enemy_node,
    _launch_contact,
    _success_chance,
    _suit_leg,
)
from .constants import (
    BOARDING_LAUNCH_MAX_SHIELD_Q1000,
    BOARDING_MISSION_PARAMETERS_FIELD,
    BOARDING_MISSIONS_FIELD,
    DETACHMENTS_AVAILABLE_FIELD,
    EMBARKED_DETACHMENTS_FIELD,
    MISSION_ABOARD_STATES,
    MISSION_RESTRICTED_STATES,
    PRIMARY_TARGETS_FIELD,
    PROTECTED_DISPOSITIONS,
    RECOVERY_LATTICE_FIELD,
)


def advance_um(params: Mapping[str, Any]) -> int:
    """Distance the insertion craft close per macrostep."""
    return int(params["insertion_closing_speed_um_s"]) * MACROSTEP_MS // 1000


def mission_mode(vessels: Sequence[Mapping[str, Any]]) -> bool:
    """True when any ship carries embarked detachments."""
    return any(EMBARKED_DETACHMENTS_FIELD in (v.get("physical") or {}) for v in vessels)


def available_by_ship(state: Mapping[str, Any], vessels_by_id: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    """Uncommitted detachments per carrier, from the state or, on the first step, from T0."""
    recorded = state.get(DETACHMENTS_AVAILABLE_FIELD)
    if recorded is not None:
        return {str(ship): int(count) for ship, count in recorded.items()}
    return {
        ship_id: int(vessel["physical"][EMBARKED_DETACHMENTS_FIELD])
        for ship_id, vessel in sorted(vessels_by_id.items())
        if EMBARKED_DETACHMENTS_FIELD in (vessel.get("physical") or {})
    }


def restricted_objectives(state: Mapping[str, Any]) -> dict[str, frozenset[str]]:
    """Objectives each side may not fire on this step."""
    out: dict[str, set[str]] = {}
    for mission in state.get(BOARDING_MISSIONS_FIELD) or []:
        if mission["state"] in MISSION_RESTRICTED_STATES and mission.get("hold_fire"):
            out.setdefault(str(mission["side_id"]), set()).add(str(mission["objective_ship_id"]))
    return {side: frozenset(ids) for side, ids in out.items()}


def fired_on_by(state: Mapping[str, Any], objective_id: str) -> str | None:
    """The ship the objective made its primary target last step, if any."""
    return (state.get(PRIMARY_TARGETS_FIELD) or {}).get(objective_id)


def _params(vessel: Mapping[str, Any]) -> Mapping[str, Any]:
    return vessel["physical"][BOARDING_MISSION_PARAMETERS_FIELD]


def _shield_q1000(vessel: Mapping[str, Any]) -> int:
    physical = vessel.get("physical") or {}
    capacity = int(physical.get("shield_capacity_milliunits") or 0)
    if capacity <= 0:
        return 0
    return round_half_even_fraction(int(physical.get("shield_current_milliunits") or 0) * 1000, capacity)


def _out_of_action(vessel: Mapping[str, Any]) -> bool:
    return str(vessel.get("disposition") or "") in PROTECTED_DISPOSITIONS


def _enter(mission: dict[str, Any], new_state: str, macrostep: int, **fields: Any) -> dict[str, Any]:
    mission = dict(mission)
    mission.update(fields)
    mission["state"] = new_state
    mission["state_since_macrostep"] = macrostep
    mission["history"] = [*mission["history"], {"state": new_state, "macrostep_index": macrostep}]
    return mission


def _assault_draw(seed_u64: int, mission_id: str, source_sha256: str) -> int:
    material = f"AURORA::GUMAS::PHASE6::MISSION_ASSAULT::{int(seed_u64):016x}::{mission_id}::{source_sha256}"
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=False) * 1000 // (2**64)


def _survivors(detachments: int, loss_permille: int) -> int:
    return detachments - round_half_even_fraction(detachments * loss_permille, 1000)


def _abort(mission: dict[str, Any], macrostep: int, reason: str, loss_permille: int) -> dict[str, Any]:
    survivors = _survivors(int(mission["detachments"]), loss_permille)
    return _enter(mission, "ABORT", macrostep, outcome=reason, survivors=survivors)


def insertion_steps(distance_um: int, params: Mapping[str, Any]) -> int:
    """Macrosteps the craft need to close ``distance_um``."""
    return max(1, -(-int(distance_um) // advance_um(params)))


def survival_window_steps(shield_q1000: int, params: Mapping[str, Any]) -> int:
    """Steps before unhit shields regenerate above the launch threshold."""
    regen = int(params["shield_regen_q1000_per_step"])
    return max(0, BOARDING_LAUNCH_MAX_SHIELD_Q1000 - shield_q1000) // regen if regen > 0 else 10**6


def _integrity_milliunits(vessel: Mapping[str, Any]) -> int:
    physical = vessel.get("physical") or {}
    return sum(int(physical.get(f"{layer}_current_milliunits") or 0) for layer in ("shield", "armor", "hull"))


def _observed(mission: dict[str, Any], ctx: Mapping[str, Any]) -> dict[str, Any]:
    """Record the objective's shield, armor and hull total for this step."""
    total = _integrity_milliunits(ctx["vessels_by_id"][mission["objective_ship_id"]])
    samples = [*mission.get("objective_integrity_milliunits", []), total]
    return {**mission, "objective_integrity_milliunits": samples}


def gun_steps(samples: Sequence[int], window: int) -> int | None:
    """Steps the guns need to finish the objective at the best rate they have shown; None if they did no damage.

    The best rate over any ``window`` steps is used, not the latest, because
    ships cool between salvos and a lull does not mean the guns have stopped.
    """
    span = min(window, len(samples) - 1)
    loss = max((samples[i] - samples[i + span] for i in range(len(samples) - span)), default=0)
    return -(-samples[-1] * span // loss) if loss > 0 else None


def _seizure_chance(mission: Mapping[str, Any], target: Mapping[str, Any], steps: int) -> int:
    """Chance that the craft arrive and the assault succeeds, against the target as it is now."""
    party = {"party_strength_q1000": int(mission["party_strength_q1000"])}
    party.update(_suit_leg(party, target))
    chance, survives = _success_chance(party, target), 1000 - _craft_intercept_rate(target)
    return round_half_even_fraction(chance * survives**steps, 1000**steps)


def _hold_estimate(mission: Mapping[str, Any], target: Mapping[str, Any]) -> dict[str, Any]:
    """Compare waiting for the craft with leaving the objective to the guns.

    The guns need G more steps. Waiting takes the I steps the craft still need
    and, if the assault fails, G steps after that: I + (1 - p) * G. Waiting is
    sooner than the guns alone exactly when I < p * G. If the guns have done no
    damage there is no G, and the hold gives nothing up.
    """
    steps = insertion_steps(int(mission["remaining_um"]), mission["params"])
    chance = _seizure_chance(mission, target, steps)
    guns = gun_steps(mission["objective_integrity_milliunits"], int(mission["params"]["gun_rate_window_steps"]))
    return {
        "insertion_steps": steps,
        "gun_steps": guns,
        "seizure_chance_q1000": chance,
        "hold_fire": guns is None or steps * 1000 < chance * guns,
    }


def _decide_hold(mission: dict[str, Any], target: Mapping[str, Any], macrostep: int) -> dict[str, Any]:
    """Start holding fire once the estimate favours the craft; a hold lasts until the mission leaves INSERT."""
    if mission.get("hold_fire"):
        return mission
    estimate = _hold_estimate(mission, target)
    held = {"hold_since_macrostep": macrostep} if estimate["hold_fire"] else {}
    return {**mission, "hold_fire": estimate["hold_fire"], "hold_estimate": estimate, **held}


def _step_suppress(mission: dict[str, Any], ctx: Mapping[str, Any]) -> dict[str, Any]:
    vessels = ctx["vessels_by_id"]
    target = vessels[mission["objective_ship_id"]]
    source = vessels[mission["source_ship_id"]]
    params, macrostep = mission["params"], ctx["macrostep"]
    if _out_of_action(target):
        return _abort(mission, macrostep, "objective_out_of_action", 0)
    distance = separation_um(source["position_um"], target["position_um"])
    shield = _shield_q1000(target)
    window = survival_window_steps(shield, params)
    steps = insertion_steps(distance, params)
    if shield <= BOARDING_LAUNCH_MAX_SHIELD_Q1000 and steps <= window:
        estimate = {"distance_um": distance, "insertion_steps": steps, "survival_window_steps": window}
        launched = _enter(mission, "INSERT", macrostep, remaining_um=distance, insert_estimate=estimate)
        return _decide_hold(launched, target, macrostep)
    if macrostep - int(mission["state_since_macrostep"]) >= int(params["suppress_limit_steps"]):
        return _abort(mission, macrostep, "suppress_timeout", 0)
    return mission


def _contact(
    mission: dict[str, Any], target: Mapping[str, Any], ctx: Mapping[str, Any]
) -> tuple[dict[str, Any], dict | None]:
    """Suit leg and assault on contact; return the mission and a seizure effect, if any."""
    params, macrostep = mission["params"], ctx["macrostep"]
    party = {"party_strength_q1000": int(mission["party_strength_q1000"])}
    party.update(_suit_leg(party, target))
    chance = _success_chance(party, target)
    draw = _assault_draw(ctx["seed_u64"], mission["mission_id"], ctx["source_sha"])
    assault = {
        "assault_strength_q1000": party["party_strength_q1000"],
        "success_chance_q1000": chance,
        "draw_q1000": draw,
        "draw_macrostep": macrostep,
    }
    if draw >= chance:
        aborted = _abort(mission, macrostep, "assault_failed", int(params["loss_permille_failed_assault"]))
        aborted.update(assault)
        return aborted, None
    survivors = _survivors(int(mission["detachments"]), int(params["loss_permille_secured"]))
    secured = _enter(mission, "SECURE", macrostep, outcome="command_seized", survivors=survivors, **assault)
    effect = {
        "boarding_effect_id": mission["mission_id"],
        "kind": "command_seized",
        "source_ship_id": mission["source_ship_id"],
        "target_ship_id": mission["objective_ship_id"],
        "source_state_sha256": ctx["state_sha256"],
    }
    return secured, effect


def _step_insert(mission: dict[str, Any], ctx: Mapping[str, Any]) -> tuple[dict[str, Any], dict | None]:
    target = ctx["vessels_by_id"][mission["objective_ship_id"]]
    macrostep = ctx["macrostep"]
    if _out_of_action(target):
        return _abort(mission, macrostep, "objective_out_of_action", 0), None
    if _shield_q1000(target) > BOARDING_LAUNCH_MAX_SHIELD_Q1000:
        return _abort(mission, macrostep, "shields_recovered", 0), None
    probe = {"operation_id": mission["mission_id"]}
    intercepted = _craft_intercepted(probe, target, macrostep, ctx["seed_u64"], ctx["source_sha"])
    if intercepted is not None:
        aborted = _abort(mission, macrostep, "intercepted_by_point_defense", 1000)
        aborted.update(intercept_draw_q1000=intercepted["intercept_draw_q1000"], draw_macrostep=macrostep)
        return aborted, None
    remaining = max(0, int(mission["remaining_um"]) - advance_um(mission["params"]))
    if _craft_intercept_rate(target):
        mission = {**mission, "draw_macrostep": macrostep}
    if remaining > 0:
        return _decide_hold({**mission, "remaining_um": remaining}, target, macrostep), None
    return _contact({**mission, "remaining_um": 0}, target, ctx)


def _recover_steps(mission: Mapping[str, Any], ctx: Mapping[str, Any]) -> int:
    source = ctx["vessels_by_id"][mission["source_ship_id"]]
    params = mission["params"]
    lattice = int((source.get("physical") or {}).get(RECOVERY_LATTICE_FIELD) or 0)
    return int(params["recover_steps_with_lattice"] if lattice else params["recover_steps"])


def step_mission(mission: dict[str, Any], ctx: Mapping[str, Any]) -> tuple[dict[str, Any], dict | None]:
    """Advance one mission by at most one state; return it and any boarding effect."""
    if mission["state"] in MISSION_ABOARD_STATES and _out_of_action(ctx["vessels_by_id"][mission["source_ship_id"]]):
        return _abort(mission, ctx["macrostep"], "carrier_out_of_action", 0), None
    return _advance_state(_track(mission, ctx), ctx)


def _track(mission: dict[str, Any], ctx: Mapping[str, Any]) -> dict[str, Any]:
    """Watch the objective until the hold starts; from then on the guns no longer show their rate."""
    watching = mission["state"] in MISSION_ABOARD_STATES | MISSION_RESTRICTED_STATES and not mission.get("hold_fire")
    return _observed(mission, ctx) if watching else mission


def _advance_state(mission: dict[str, Any], ctx: Mapping[str, Any]) -> tuple[dict[str, Any], dict | None]:
    state, macrostep = mission["state"], ctx["macrostep"]
    if state == "PREPARE":
        return _enter(mission, "SUPPRESS", macrostep), None
    if state == "SUPPRESS":
        return _step_suppress(mission, ctx), None
    if state == "INSERT":
        return _step_insert(mission, ctx)
    if state in ("SECURE", "ABORT"):
        return _enter(mission, "RECOVER", macrostep, recover_until=macrostep + _recover_steps(mission, ctx)), None
    return mission, None


def _finished(mission: Mapping[str, Any], ctx: Mapping[str, Any]) -> bool:
    return mission["state"] == "RECOVER" and ctx["macrostep"] >= int(mission["recover_until"])


def _returned(mission: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict[str, Any]:
    """Book a recovered mission: survivors rejoin a carrier still in action, else they are lost with it."""
    carrier = ctx["vessels_by_id"][mission["source_ship_id"]]
    survivors = int(mission["survivors"])
    rejoined = 0 if _out_of_action(carrier) else survivors
    return {**mission, "rejoined_detachments": rejoined, "lost_detachments": int(mission["detachments"]) - rejoined}


def _party_strength(params: Mapping[str, Any], detachments: int) -> int:
    table = [int(value) for value in params["party_strength_q1000_by_detachments"]]
    return table[min(detachments, len(table)) - 1]


def _mission_id(side_id: str, source_id: str, objective_id: str, macrostep: int) -> str:
    material = f"AURORA::GUMAS::PHASE6::MISSION::{side_id}::{source_id}::{objective_id}::{macrostep}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _side_available(available: Mapping[str, int], vessels_by_id: Mapping[str, Mapping[str, Any]], side_id: str) -> int:
    return sum(
        count for ship_id, count in available.items()
        if str(vessels_by_id[ship_id]["side_id"]) == side_id and not _out_of_action(vessels_by_id[ship_id])
    )


def _commit_size(
    carrier: Mapping[str, Any], available: Mapping[str, int], ctx: Mapping[str, Any]
) -> tuple[int, str | None]:
    """Detachments a carrier may commit now, or 0 and the refusal reason."""
    params = _params(carrier)
    side_total = _side_available(available, ctx["vessels_by_id"], str(carrier["side_id"]))
    size = min(int(params["detachments_per_mission"]), available[str(carrier["ship_id"])],
               side_total - int(params["reserve_floor_detachments"]))
    return (size, None) if size >= 1 else (0, "reserve_floor")


def _commit_for(carrier: Mapping[str, Any], available: dict[str, int], ctx: Mapping[str, Any]) -> dict[str, Any] | None:
    """A new mission, a refusal record, or None when the carrier has no objective in reach."""
    vessels = ctx["vessels_by_id"]
    side_id, carrier_id = str(carrier["side_id"]), str(carrier["ship_id"])
    objective_id = _enemy_node(_command_nodes(vessels), side_id)
    if objective_id is None or _out_of_action(vessels[objective_id]) or (side_id, objective_id) in ctx["engaged"]:
        return None
    contact = _launch_contact(carrier, objective_id, ctx["contacts"], ctx["tactical_by_ship"][carrier_id])
    if contact is None:
        return None
    params = _params(carrier)
    steps = insertion_steps(int(contact["distance_um"]), params)
    if steps > int(params["survival_window_steps"]):
        return {"refusal": "insertion_exceeds_survival_window", "carrier_ship_id": carrier_id, "insertion_steps": steps}
    size, reason = _commit_size(carrier, available, ctx)
    if reason:
        return {"refusal": reason, "carrier_ship_id": carrier_id}
    available[carrier_id] -= size
    macrostep = ctx["macrostep"]
    return {
        "mission_id": _mission_id(side_id, carrier_id, objective_id, macrostep),
        "side_id": side_id,
        "source_ship_id": carrier_id,
        "objective_ship_id": objective_id,
        "detachments": size,
        "party_strength_q1000": _party_strength(params, size),
        "params": dict(params),
        "commit_estimate": {"distance_um": int(contact["distance_um"]), "insertion_steps": steps,
                            "reserve_after": _side_available(available, vessels, side_id)},
        "objective_integrity_milliunits": [_integrity_milliunits(vessels[objective_id])],
        "state": "PREPARE",
        "state_since_macrostep": macrostep,
        "history": [{"state": "PREPARE", "macrostep_index": macrostep}],
    }


def _can_commit(carrier: Mapping[str, Any], available: Mapping[str, int], ctx: Mapping[str, Any]) -> bool:
    carrier_id = str(carrier["ship_id"])
    return (
        available.get(carrier_id, 0) >= 1
        and not _out_of_action(carrier)
        and ctx["tactical_by_ship"][carrier_id] != "HOLD_FIRE"
        and carrier_id not in ctx["busy_carriers"]
    )


def _commits(available: dict[str, int], ctx: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    missions, refusals = [], []
    for carrier_id in sorted(available):
        carrier = ctx["vessels_by_id"][carrier_id]
        if not _can_commit(carrier, available, ctx):
            continue
        outcome = _commit_for(carrier, available, ctx)
        if outcome is None:
            continue
        if "refusal" in outcome:
            refusals.append(outcome)
        else:
            missions.append(outcome)
            ctx["engaged"].add((outcome["side_id"], outcome["objective_ship_id"]))
    return missions, refusals


def _advance_all(
    missions: Sequence[Mapping[str, Any]], available: dict[str, int], ctx: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Step every mission; book finished ones back into ``available``."""
    active, completed, effects = [], [], []
    for raw in missions:
        mission, effect = step_mission(dict(raw), ctx)
        if effect is not None:
            effects.append(effect)
        if not _finished(mission, ctx):
            active.append(mission)
            continue
        booked = _returned(mission, ctx)
        available[booked["source_ship_id"]] += booked["rejoined_detachments"]
        completed.append(booked)
    return active, completed, effects


def step_missions(
    state: Mapping[str, Any],
    vessels_by_id: Mapping[str, Mapping[str, Any]],
    contacts: Sequence[Mapping[str, Any]],
    tactical_by_fleet: Mapping[str, str],
    seed_u64: int,
    source_sha256: str,
) -> dict[str, Any]:
    """Advance every mission one step, book recoveries, then commit new missions."""
    ctx = {
        "vessels_by_id": vessels_by_id,
        "contacts": contacts,
        "tactical_by_ship": {sid: tactical_by_fleet[str(v["fleet_id"])] for sid, v in vessels_by_id.items()},
        "seed_u64": seed_u64,
        "source_sha": source_sha256,
        "macrostep": int(state["macrostep_index"]),
        "state_sha256": str(state["state_sha256"]),
    }
    available = available_by_ship(state, vessels_by_id)
    active, completed, effects = _advance_all(state.get(BOARDING_MISSIONS_FIELD) or [], available, ctx)
    ctx["engaged"] = {(m["side_id"], m["objective_ship_id"]) for m in active}
    ctx["busy_carriers"] = {m["source_ship_id"] for m in active}
    committed, refusals = _commits(available, ctx)
    return {
        "missions": sorted(active + committed, key=lambda m: m["mission_id"]),
        "committed": [m["mission_id"] for m in committed],
        "completed": sorted(completed, key=lambda m: m["mission_id"]),
        "refusals": refusals,
        "available": dict(sorted(available.items())),
        "effects": sorted(effects, key=lambda e: e["boarding_effect_id"]),
        "draw_used": any(m.get("draw_macrostep") == ctx["macrostep"] for m in active + completed),
    }
