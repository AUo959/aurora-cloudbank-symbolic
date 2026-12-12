"""Deterministic Phase-8 morale, withdrawal, surrender, ceasefire, and termination."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

from simulation.runtime.gumas_command_policy import policy as command_policy
from simulation.runtime.gumas_damage_disposition import kernel as phase7_kernel
from simulation.runtime.gumas_damage_disposition.normalization import normalizer_source_identity
from simulation.runtime.gumas_movement_geometry.geometry import round_half_even_fraction
from simulation.runtime.gumas_movement_geometry.kernel import _hash_without_field as movement_hash_without_field

from .constants import (
    ACTIVE_PHYSICAL_DISPOSITIONS,
    BATTLE_SHOCK_WEIGHTS_Q1000,
    CANONICAL_JSON_PROFILE,
    CEASEFIRE_OFFER_TTL_MACROSTEPS,
    COHESION_LOSS_WEIGHTS_Q1000,
    COMMAND_NODE_LOSS_COHESION_Q1000,
    COMMAND_NODE_LOSS_MORALE_Q1000,
    COMMAND_NODE_ROLE,
    CONTACT_LAPSE_WINDOW_MS,
    HARD_LIMIT_MS,
    KNOWN_STRATEGIC_POSTURES,
    MORALE_LOSS_WEIGHTS_Q1000,
    MUTUAL_DISENGAGE_REQUIRED_STREAK,
    PHASE8_CONTRACT_ID,
    PHASE8_VERSION,
    ROUT_BREAK_WEIGHTS_Q1000,
    ROUT_MIN_MARGIN_Q1000,
    ROUT_THRESHOLD_BASE_Q1000,
    ROUT_THRESHOLD_RESOLVE_SPAN_Q1000,
    ROUT_WINDOW_MS,
    STANDOFF_WINDOW_MS,
    SURRENDER_MAX_COMBAT_EFFECTIVE_FRACTION_Q1000,
    SURRENDER_MAX_FLEET_MORALE_Q1000,
    SURRENDER_PRESSURE_WEIGHTS_Q1000,
    SURRENDER_THRESHOLD_BASE_Q1000,
    SURRENDER_THRESHOLD_RESOLVE_SPAN_Q1000,
    SURVIVING_PHYSICAL_DISPOSITIONS,
    WITHDRAWAL_BOUNDARY_UM,
    WITHDRAWAL_SUCCESS_FRACTION_Q1000,
)


class Phase8Error(RuntimeError):
    """Raised when Phase-8 input violates the pinned contract."""


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def _hash_without_field(value: Mapping[str, Any], field: str) -> str:
    return hashlib.sha256(canonical_json_bytes({k: v for k, v in value.items() if k != field})).hexdigest()


def _source_identity() -> dict[str, Any]:
    directory = Path(__file__).resolve().parent
    modules: dict[str, str] = {}
    bundle = hashlib.sha256()
    for name in ("constants.py", "kernel.py"):
        data = (directory / name).read_bytes()
        modules[name] = hashlib.sha256(data).hexdigest()
        bundle.update(name.encode("ascii")); bundle.update(b"\0"); bundle.update(data); bundle.update(b"\0")
    return {"module_sha256": modules, "bundle_sha256": bundle.hexdigest()}


def _q1000(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 1000:
        raise Phase8Error(f"{label} must be integer q1000")
    return int(value)


def _nonnegative_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise Phase8Error(f"{label} must be a non-negative integer")
    return int(value)


def _mean_q1000(values: Sequence[int]) -> int:
    return round_half_even_fraction(sum(values), len(values)) if values else 0


def _weighted_q1000(terms: Mapping[str, int], weights: Mapping[str, int]) -> int:
    total = sum(int(terms[key]) * int(weight) for key, weight in weights.items())
    return max(0, min(1000, round_half_even_fraction(total, 1000)))


def _phase7_composite_source_sha256() -> str:
    payload = {
        "damage_core_source_identity": phase7_kernel._source_identity(),
        "semantic_normalizer_source_identity": normalizer_source_identity(),
    }
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def _verify_phase7(state: Mapping[str, Any], receipt: Mapping[str, Any]) -> None:
    recorded_state = str(state.get("state_sha256") or "")
    if not recorded_state or recorded_state != movement_hash_without_field(state, "state_sha256"):
        raise Phase8Error("Phase-7 state hash mismatch")
    recorded_receipt = str(receipt.get("phase7_receipt_sha256") or "")
    if not recorded_receipt or recorded_receipt != phase7_kernel._hash_without_field(receipt, "phase7_receipt_sha256"):
        raise Phase8Error("Phase-7 receipt hash mismatch")
    if str(receipt.get("next_state_sha256") or "") != recorded_state:
        raise Phase8Error("Phase-7 receipt does not bind current state")
    if dict(receipt.get("phase7_source_identity") or {}) != phase7_kernel._source_identity():
        raise Phase8Error("Phase-7 damage-core source identity mismatch")
    if dict(receipt.get("phase7_semantic_normalizer_source_identity") or {}) != normalizer_source_identity():
        raise Phase8Error("Phase-7 semantic normalizer identity mismatch")
    if str(receipt.get("phase7_composite_source_sha256") or "") != _phase7_composite_source_sha256():
        raise Phase8Error("Phase-7 composite source identity mismatch")
    if receipt.get("morale_mutated") is not False or receipt.get("cohesion_mutated") is not False:
        raise Phase8Error("Phase-7 receipt unexpectedly claims morale/cohesion mutation")
    if receipt.get("termination_decision_made") is not False:
        raise Phase8Error("Phase-7 receipt unexpectedly claims termination")


def _baseline_identity(baseline: Mapping[str, Any]) -> dict[str, str]:
    return {"baseline_id": str(baseline["baseline_id"]), "baseline_version": str(baseline["version"])}


def _side_fleet_map(baseline: Mapping[str, Any]) -> dict[str, str]:
    sides = baseline.get("sides")
    if not isinstance(sides, Mapping) or len(sides) != 2:
        raise Phase8Error("Phase 8 requires exactly two frozen sides")
    result = {str(side): str(data["fleet_id"]) for side, data in sides.items()}
    if any(not side or not fleet for side, fleet in result.items()) or len(set(result.values())) != 2:
        raise Phase8Error("invalid side/fleet mapping")
    return dict(sorted(result.items()))


def _verify_command_receipts(command_receipts: Mapping[str, Any], baseline: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    side_to_fleet = _side_fleet_map(baseline)
    expected_baseline = _baseline_identity(baseline)
    expected_source = command_policy._source_identity()
    result: dict[str, dict[str, Any]] = {}
    for side, fleet in side_to_fleet.items():
        raw = command_receipts.get(fleet)
        if not isinstance(raw, Mapping):
            raise Phase8Error(f"missing command receipt for {fleet}")
        receipt = copy.deepcopy(dict(raw))
        recorded = str(receipt.get("decision_sha256") or "")
        payload = {k: v for k, v in receipt.items() if k != "decision_sha256"}
        if not recorded or recorded != command_policy.sha256_canonical(payload):
            raise Phase8Error(f"command receipt hash mismatch for {fleet}")
        if str(receipt.get("policy_source_sha256") or "") != expected_source["bundle_sha256"]:
            raise Phase8Error(f"command policy source mismatch for {fleet}")
        if str(receipt.get("policy_module_sha256") or "") != expected_source["policy_module_sha256"]:
            raise Phase8Error(f"command module source mismatch for {fleet}")
        if str(receipt.get("coefficient_table_sha256") or "") != expected_source["coefficient_table_sha256"]:
            raise Phase8Error(f"command coefficient source mismatch for {fleet}")
        if str(receipt.get("side_id") or "") != side or str(receipt.get("fleet_id") or "") != fleet:
            raise Phase8Error(f"command side/fleet mismatch for {fleet}")
        if dict(receipt.get("baseline_identity") or {}) != expected_baseline:
            raise Phase8Error(f"command baseline mismatch for {fleet}")
        posture = str((receipt.get("orders") or {}).get("strategic_posture") or "")
        if posture not in KNOWN_STRATEGIC_POSTURES:
            raise Phase8Error(f"unknown strategic posture for {fleet}: {posture}")
        result[side] = receipt
    if set(command_receipts) != set(side_to_fleet.values()):
        raise Phase8Error("unexpected command receipt fleet key")
    return result


def _verify_prior_resolution(prior: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if prior is None:
        return None
    recorded = str(prior.get("resolution_state_sha256") or "")
    if not recorded or recorded != _hash_without_field(prior, "resolution_state_sha256"):
        raise Phase8Error("prior Phase-8 resolution state hash mismatch")
    if dict(prior.get("phase8_source_identity") or {}) != _source_identity():
        raise Phase8Error("prior Phase-8 source identity mismatch")
    return copy.deepcopy(dict(prior))


def _vessels_by_side(state: Mapping[str, Any], side_to_fleet: Mapping[str, str]) -> dict[str, list[dict[str, Any]]]:
    result = {side: [] for side in side_to_fleet}
    seen: set[str] = set()
    vessels = state.get("vessels")
    if not isinstance(vessels, Sequence) or isinstance(vessels, (str, bytes)):
        raise Phase8Error("state.vessels must be a sequence")
    for raw in vessels:
        if not isinstance(raw, Mapping):
            raise Phase8Error("vessel must be a mapping")
        vessel = copy.deepcopy(dict(raw))
        ship_id = str(vessel.get("ship_id") or "")
        side = str(vessel.get("side_id") or "")
        fleet = str(vessel.get("fleet_id") or "")
        if not ship_id or ship_id in seen or side not in result or fleet != side_to_fleet[side]:
            raise Phase8Error(f"invalid vessel identity: {ship_id}")
        seen.add(ship_id)
        _q1000(vessel.get("morale_q1000"), f"{ship_id}.morale")
        _q1000(vessel.get("cohesion_q1000"), f"{ship_id}.cohesion")
        readiness = vessel.get("readiness_q1000") or {}
        _q1000(readiness.get("propulsion"), f"{ship_id}.propulsion readiness")
        _q1000(readiness.get("weapons"), f"{ship_id}.weapons readiness")
        position = vessel.get("position_um")
        velocity = vessel.get("velocity_um_s")
        if not isinstance(position, Sequence) or len(position) != 3 or not isinstance(velocity, Sequence) or len(velocity) != 3:
            raise Phase8Error(f"{ship_id} missing position/velocity")
        if any(isinstance(x, bool) or not isinstance(x, int) for x in [*position, *velocity]):
            raise Phase8Error(f"{ship_id} position/velocity must be integer")
        result[side].append(vessel)
    for side in result:
        result[side].sort(key=lambda item: str(item["ship_id"]))
        if not result[side]:
            raise Phase8Error(f"side {side} has no vessels in frozen roster")
    return result


def _damage_receipts_by_ship(phase7_receipt: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    result: dict[str, Mapping[str, Any]] = {}
    receipts = phase7_receipt.get("target_damage_receipts") or []
    if not isinstance(receipts, Sequence):
        raise Phase8Error("Phase-7 target damage receipts invalid")
    for receipt in receipts:
        ship_id = str(receipt.get("target_ship_id") or "")
        if not ship_id or ship_id in result:
            raise Phase8Error("invalid Phase-7 target damage receipt")
        result[ship_id] = receipt
    return result


def _command_node_id(side_vessels: Sequence[Mapping[str, Any]]) -> str | None:
    nodes = [str(v["ship_id"]) for v in side_vessels if str(v.get("role") or "") == COMMAND_NODE_ROLE]
    if len(nodes) > 1:
        raise Phase8Error(f"side has more than one command node: {nodes}")
    return nodes[0] if nodes else None


def _newly_incapacitated(target: Mapping[str, Any] | None) -> bool:
    disp = (target or {}).get("physical_disposition") or {}
    return str(disp.get("before")) in ACTIVE_PHYSICAL_DISPOSITIONS and str(disp.get("after")) in {"disabled", "destroyed"}


def _side_shock(side_vessels: Sequence[Mapping[str, Any]], damage_by_ship: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    total_max_hull = 0
    total_new_hull_loss = 0
    newly_incapacitated = 0
    for vessel in side_vessels:
        ship_id = str(vessel["ship_id"])
        physical = vessel.get("physical") or {}
        total_max_hull += _nonnegative_int(physical.get("hull_integrity_milliunits"), f"{ship_id}.hull max")
        target = damage_by_ship.get(ship_id)
        if target:
            hull = target.get("hull") or {}
            total_new_hull_loss += _nonnegative_int(hull.get("lost"), f"{ship_id}.new hull loss")
            if _newly_incapacitated(target):
                newly_incapacitated += 1
    if total_max_hull <= 0:
        raise Phase8Error("side maximum hull must be positive")
    fleet_hull_loss = max(0, min(1000, round_half_even_fraction(total_new_hull_loss * 1000, total_max_hull)))
    incapacity = round_half_even_fraction(newly_incapacitated * 1000, len(side_vessels))
    battle_shock = _weighted_q1000({"fleet_hull_loss": fleet_hull_loss, "new_incapacity": incapacity}, BATTLE_SHOCK_WEIGHTS_Q1000)
    node = _command_node_id(side_vessels)
    node_lost = node is not None and _newly_incapacitated(damage_by_ship.get(node))
    return {
        "fleet_hull_loss_q1000": fleet_hull_loss,
        "new_incapacity_q1000": incapacity,
        "newly_incapacitated_count": newly_incapacitated,
        "battle_shock_q1000": battle_shock,
        "command_node_ship_id": node,
        "command_node_lost": node_lost,
    }


def _mean_dissent(command_receipt: Mapping[str, Any]) -> int:
    specialists = command_receipt.get("specialists")
    if not isinstance(specialists, Mapping) or not specialists:
        raise Phase8Error("command receipt missing specialists")
    values = [_q1000(data.get("dissent_q1000"), f"{role}.dissent") for role, data in sorted(specialists.items())]
    return _mean_q1000(values)


def _update_morale_cohesion(side_vessels: Sequence[Mapping[str, Any]], damage_by_ship: Mapping[str, Mapping[str, Any]], shock: Mapping[str, int], command_receipt: Mapping[str, Any]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    mean_dissent = _mean_dissent(command_receipt)
    coupled_dissent = round_half_even_fraction(mean_dissent * shock["battle_shock_q1000"], 1000)
    updated: list[dict[str, Any]] = []
    for raw in side_vessels:
        vessel = copy.deepcopy(dict(raw))
        ship_id = str(vessel["ship_id"])
        target = damage_by_ship.get(ship_id)
        local_hull_loss = _nonnegative_int(((target or {}).get("hull") or {}).get("new_hull_loss_q1000", 0), f"{ship_id}.local hull loss")
        local_hull_loss = max(0, min(1000, local_hull_loss))
        if str(vessel.get("disposition")) != "destroyed":
            morale_loss = _weighted_q1000({"local_hull_loss": local_hull_loss, "fleet_hull_loss": shock["fleet_hull_loss_q1000"], "new_incapacity": shock["new_incapacity_q1000"]}, MORALE_LOSS_WEIGHTS_Q1000)
            cohesion_loss = _weighted_q1000({"fleet_hull_loss": shock["fleet_hull_loss_q1000"], "new_incapacity": shock["new_incapacity_q1000"], "shock_coupled_dissent": coupled_dissent}, COHESION_LOSS_WEIGHTS_Q1000)
            if shock["command_node_lost"]:
                morale_loss += COMMAND_NODE_LOSS_MORALE_Q1000
                cohesion_loss += COMMAND_NODE_LOSS_COHESION_Q1000
            vessel["morale_q1000"] = max(0, int(vessel["morale_q1000"]) - morale_loss)
            vessel["cohesion_q1000"] = max(0, int(vessel["cohesion_q1000"]) - cohesion_loss)
        updated.append(vessel)
    return updated, {"mean_dissent_q1000": mean_dissent, "shock_coupled_dissent_q1000": coupled_dissent}


def _aggregate_side(vessels: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    surviving = [v for v in vessels if str(v.get("disposition")) in SURVIVING_PHYSICAL_DISPOSITIONS]
    mobile = [v for v in surviving if str(v.get("disposition")) in ACTIVE_PHYSICAL_DISPOSITIONS and int((v.get("readiness_q1000") or {}).get("propulsion", 0)) >= 150]
    effective = [v for v in surviving if str(v.get("disposition")) in ACTIVE_PHYSICAL_DISPOSITIONS and int((v.get("readiness_q1000") or {}).get("weapons", 0)) >= 150]
    disabled = [v for v in surviving if str(v.get("disposition")) == "disabled"]
    destroyed = [v for v in vessels if str(v.get("disposition")) == "destroyed"]
    morale = _mean_q1000([int(v["morale_q1000"]) for v in surviving])
    cohesion = _mean_q1000([int(v["cohesion_q1000"]) for v in surviving])
    effective_fraction = round_half_even_fraction(len(effective) * 1000, len(surviving)) if surviving else 0
    hull_current = sum(int(v["physical"]["hull_current_milliunits"]) for v in surviving)
    hull_max = sum(int(v["physical"]["hull_integrity_milliunits"]) for v in surviving)
    hull_fraction = round_half_even_fraction(hull_current * 1000, hull_max) if hull_max else 0
    return {
        "surviving_ship_ids": sorted(str(v["ship_id"]) for v in surviving),
        "mobile_ship_ids": sorted(str(v["ship_id"]) for v in mobile),
        "combat_effective_ship_ids": sorted(str(v["ship_id"]) for v in effective),
        "disabled_ship_ids": sorted(str(v["ship_id"]) for v in disabled),
        "destroyed_ship_ids": sorted(str(v["ship_id"]) for v in destroyed),
        "fleet_morale_q1000": morale,
        "fleet_cohesion_q1000": cohesion,
        "combat_effective_fraction_q1000": max(0, min(1000, effective_fraction)),
        "surviving_hull_fraction_q1000": max(0, min(1000, hull_fraction)),
    }


def _update_offers(current_macrostep: int, commands_by_side: Mapping[str, Mapping[str, Any]], prior: Mapping[str, Any] | None) -> tuple[dict[str, int | None], dict[str, bool], dict[str, int]]:
    prior_offers = (prior or {}).get("ceasefire_offer_expiry_macrostep_by_side") or {}
    expiry: dict[str, int | None] = {}
    active: dict[str, bool] = {}
    sides = sorted(commands_by_side)
    for side in sides:
        posture = str(commands_by_side[side]["orders"]["strategic_posture"])
        prior_expiry = prior_offers.get(side)
        if posture == "CEASEFIRE_PROBE":
            value: int | None = current_macrostep + CEASEFIRE_OFFER_TTL_MACROSTEPS
        elif posture == "PRESS":
            value = None
        elif isinstance(prior_expiry, int) and not isinstance(prior_expiry, bool) and current_macrostep <= prior_expiry:
            value = prior_expiry
        else:
            value = None
        expiry[side] = value
        active[side] = value is not None and current_macrostep <= int(value)
    negotiation: dict[str, int] = {}
    for side in sides:
        opponent = next(other for other in sides if other != side)
        negotiation[side] = 1000 if active[opponent] else 0
    return expiry, active, negotiation


def _withdrawal_receipt(vessels: Sequence[Mapping[str, Any]], posture: str) -> dict[str, Any]:
    mobile = [v for v in vessels if str(v.get("disposition")) in ACTIVE_PHYSICAL_DISPOSITIONS and int((v.get("readiness_q1000") or {}).get("propulsion", 0)) >= 150]
    withdrawn: list[str] = []
    for v in mobile:
        p = [int(x) for x in v["position_um"]]
        vel = [int(x) for x in v["velocity_um_s"]]
        radius_sq = sum(x * x for x in p)
        outbound_dot = sum(a * b for a, b in zip(p, vel))
        if radius_sq >= WITHDRAWAL_BOUNDARY_UM * WITHDRAWAL_BOUNDARY_UM and outbound_dot > 0:
            withdrawn.append(str(v["ship_id"]))
    fraction = round_half_even_fraction(len(withdrawn) * 1000, len(mobile)) if mobile else 0
    success = posture == "DISENGAGE" and bool(mobile) and fraction >= WITHDRAWAL_SUCCESS_FRACTION_Q1000
    withdrawn_set = set(withdrawn)
    stranded = sorted(str(v["ship_id"]) for v in vessels if str(v.get("disposition")) != "destroyed" and str(v["ship_id"]) not in withdrawn_set) if success else []
    return {"boundary_um": WITHDRAWAL_BOUNDARY_UM, "intent": posture == "DISENGAGE", "mobile_ship_ids": sorted(str(v["ship_id"]) for v in mobile), "withdrawn_mobile_ship_ids": sorted(withdrawn), "withdrawn_mobile_fraction_q1000": max(0, min(1000, fraction)), "success": success, "stranded_or_abandoned_ship_ids": stranded}


def _surrender_receipt(command_receipt: Mapping[str, Any], aggregate: Mapping[str, Any], withdrawal: Mapping[str, Any], opponent_aggregate: Mapping[str, Any]) -> dict[str, Any]:
    posture = str(command_receipt["orders"]["strategic_posture"])
    commander = command_receipt["command_team_numeric"]["commander"]["attributes_q1000"]
    command_skill = _q1000(commander.get("command_skill"), "commander.command_skill")
    discipline = _q1000(commander.get("discipline"), "commander.discipline")
    casualty_aversion = _q1000(commander.get("casualty_aversion"), "commander.casualty_aversion")
    negotiation = _q1000(commander.get("negotiation_openness"), "commander.negotiation_openness")
    resolve = round_half_even_fraction(command_skill + discipline + (1000 - casualty_aversion) + (1000 - negotiation), 4)
    threshold = SURRENDER_THRESHOLD_BASE_Q1000 + round_half_even_fraction(resolve * SURRENDER_THRESHOLD_RESOLVE_SPAN_Q1000, 1000)
    obs = command_receipt.get("observation") or {}
    withdrawal_viability = _q1000(obs.get("withdrawal_viability"), "observation.withdrawal_viability")
    terms = {"combat_deficit": 1000 - int(aggregate["combat_effective_fraction_q1000"]), "hull_deficit": 1000 - int(aggregate["surviving_hull_fraction_q1000"]), "morale_deficit": 1000 - int(aggregate["fleet_morale_q1000"]), "cohesion_deficit": 1000 - int(aggregate["fleet_cohesion_q1000"]), "withdrawal_failure": 1000 - withdrawal_viability}
    pressure = _weighted_q1000(terms, SURRENDER_PRESSURE_WEIGHTS_Q1000)
    eligible = posture in {"CEASEFIRE_PROBE", "DISENGAGE"}
    predicate = bool(aggregate["surviving_ship_ids"]) and bool(opponent_aggregate["combat_effective_ship_ids"]) and not bool(withdrawal["success"]) and eligible and int(aggregate["combat_effective_fraction_q1000"]) <= SURRENDER_MAX_COMBAT_EFFECTIVE_FRACTION_Q1000 and int(aggregate["fleet_morale_q1000"]) <= SURRENDER_MAX_FLEET_MORALE_Q1000 and pressure >= threshold
    return {"eligible_posture": eligible, "commander_resolve_q1000": resolve, "surrender_threshold_q1000": threshold, "pressure_terms_q1000": terms, "surrender_pressure_q1000": pressure, "predicate": predicate}


def _optional_int(value: Any) -> int | None:
    return int(value) if isinstance(value, int) and not isinstance(value, bool) else None


def _effective_weapon_reach_um(effective: Mapping[str, Sequence[Mapping[str, Any]]]) -> int:
    reach_um = 0
    for side_vessels in effective.values():
        for vessel in side_vessels:
            range_m = (vessel.get("physical") or {}).get("effective_weapon_range_m")
            if isinstance(range_m, bool) or not isinstance(range_m, int) or range_m <= 0:
                raise Phase8Error(f"{vessel['ship_id']} effective weapon range must be a positive integer")
            reach_um = max(reach_um, range_m * 1_000_000)
    return reach_um


def _min_cross_side_separation_sq(effective: Mapping[str, Sequence[Mapping[str, Any]]], sides: Sequence[str]) -> int:
    first, second = sides
    return min(
        sum((int(a) - int(b)) ** 2 for a, b in zip(x["position_um"], y["position_um"]))
        for x in effective[first]
        for y in effective[second]
    )


def _lapse_start(lapsed: bool, prior_lapse: Mapping[str, Any], elapsed_ms: int) -> int | None:
    if not lapsed:
        return None
    prior_start = _optional_int(prior_lapse.get("lapse_started_elapsed_ms"))
    return prior_start if prior_start is not None else elapsed_ms


def _effective_vessels(sides: Sequence[str], vessels_by_side: Mapping[str, Sequence[Mapping[str, Any]]], aggregate: Mapping[str, Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
    effective_ids = {s: set(aggregate[s]["combat_effective_ship_ids"]) for s in sides}
    return {s: [v for v in vessels_by_side[s] if str(v["ship_id"]) in effective_ids[s]] for s in sides}


def _closing_and_lapsed(out_of_reach: bool, effect_count: int, separation: int, prior_separation: int | None) -> tuple[bool, bool]:
    if prior_separation is None:
        return False, False
    closing = separation < prior_separation
    return closing, out_of_reach and effect_count == 0 and not closing


def _contact_lapse_receipt(
    sides: Sequence[str],
    vessels_by_side: Mapping[str, Sequence[Mapping[str, Any]]],
    aggregate: Mapping[str, Mapping[str, Any]],
    effect_count: int,
    prior: Mapping[str, Any] | None,
    elapsed_ms: int,
) -> dict[str, Any]:
    """Track whether the two sides have physically broken contact.

    A step is lapsed when every cross-side pair of combat-effective ships is
    beyond the longest effective weapon range on either side, Phase 7 applied
    no effect, and the closest pair is not closing relative to the prior step.
    The lapse window starts at the first such step and resets on any other.
    """
    receipt: dict[str, Any] = {
        "min_effective_separation_um": None,
        "max_effective_weapon_range_um": None,
        "out_of_reach": False,
        "closing": False,
        "lapsed_this_step": False,
        "lapse_started_elapsed_ms": None,
        "lapse_duration_ms": 0,
        "window_ms": CONTACT_LAPSE_WINDOW_MS,
        "contact_broken": False,
    }
    effective = _effective_vessels(sides, vessels_by_side, aggregate)
    if not all(effective.values()):
        return receipt  # incapacity/annihilation already terminates this step
    reach_um = _effective_weapon_reach_um(effective)
    min_sq = _min_cross_side_separation_sq(effective, sides)
    separation = math.isqrt(min_sq)
    prior_lapse = (prior or {}).get("contact_lapse") or {}
    out_of_reach = min_sq > reach_um * reach_um
    closing, lapsed = _closing_and_lapsed(out_of_reach, effect_count, separation, _optional_int(prior_lapse.get("min_effective_separation_um")))
    start = _lapse_start(lapsed, prior_lapse, elapsed_ms)
    duration = 0 if start is None else elapsed_ms - start
    receipt.update(
        {
            "min_effective_separation_um": separation,
            "max_effective_weapon_range_um": reach_um,
            "out_of_reach": out_of_reach,
            "closing": closing,
            "lapsed_this_step": lapsed,
            "lapse_started_elapsed_ms": start,
            "lapse_duration_ms": duration,
            "contact_broken": lapsed and duration >= CONTACT_LAPSE_WINDOW_MS,
        }
    )
    return receipt


def _standoff_receipt(prior: Mapping[str, Any] | None, effect_count: int, elapsed_ms: int, both_effective: bool) -> dict[str, Any]:
    """Track time since the last weapon effect, starting at the first one.

    A battle that engaged and then produced no effect for STANDOFF_WINDOW_MS,
    while both sides still field combat-effective ships, is a standoff.
    """
    prior_last = _optional_int(((prior or {}).get("standoff") or {}).get("last_effect_elapsed_ms"))
    last_effect = elapsed_ms if effect_count > 0 else prior_last
    quiet_ms = 0 if last_effect is None else elapsed_ms - last_effect
    return {
        "last_effect_elapsed_ms": last_effect,
        "quiet_ms": quiet_ms,
        "window_ms": STANDOFF_WINDOW_MS,
        "standoff": both_effective and last_effect is not None and quiet_ms >= STANDOFF_WINDOW_MS,
    }


def _break_pressure(aggregate: Mapping[str, Any]) -> int:
    terms = {
        "morale_deficit": 1000 - int(aggregate["fleet_morale_q1000"]),
        "cohesion_deficit": 1000 - int(aggregate["fleet_cohesion_q1000"]),
        "combat_deficit": 1000 - int(aggregate["combat_effective_fraction_q1000"]),
    }
    return _weighted_q1000(terms, ROUT_BREAK_WEIGHTS_Q1000)


def _side_breaking(side: str, opponent: str, aggregate: Mapping[str, Mapping[str, Any]], pressure: Mapping[str, int], threshold: int) -> bool:
    return (
        bool(aggregate[side]["surviving_ship_ids"])
        and bool(aggregate[opponent]["combat_effective_ship_ids"])
        and pressure[side] >= threshold
        and pressure[side] - pressure[opponent] >= ROUT_MIN_MARGIN_Q1000
    )


def _breaking_since(breaking: bool, prior_side: Mapping[str, Any], elapsed_ms: int) -> int | None:
    if not breaking:
        return None
    prior_start = _optional_int(prior_side.get("breaking_since_elapsed_ms"))
    return prior_start if prior_start is not None else elapsed_ms


def _rout_receipt(sides: Sequence[str], aggregate: Mapping[str, Mapping[str, Any]], surrender: Mapping[str, Mapping[str, Any]], prior: Mapping[str, Any] | None, elapsed_ms: int, engaged: bool) -> dict[str, dict[str, Any]]:
    """Per-side rout state (amendment 2026-11-28f).

    A side is breaking when, after the first weapon effect, its break pressure
    reaches its resolve-scaled threshold and exceeds the opponent's by at least
    ROUT_MIN_MARGIN_Q1000 while the opponent still has combat-effective ships.
    It routs once it has been breaking continuously for ROUT_WINDOW_MS. No
    strategic posture is required: a rout is the loss of command control.
    """
    prior_rout = (prior or {}).get("rout_by_side") or {}
    pressure = {side: _break_pressure(aggregate[side]) for side in sides}
    result: dict[str, dict[str, Any]] = {}
    for side in sides:
        opponent = _other_side(sides, [side])
        resolve = int(surrender[side]["commander_resolve_q1000"])
        threshold = ROUT_THRESHOLD_BASE_Q1000 + round_half_even_fraction(resolve * ROUT_THRESHOLD_RESOLVE_SPAN_Q1000, 1000)
        breaking = engaged and _side_breaking(side, opponent, aggregate, pressure, threshold)
        start = _breaking_since(breaking, prior_rout.get(side) or {}, elapsed_ms)
        result[side] = {
            "break_pressure_q1000": pressure[side],
            "rout_threshold_q1000": threshold,
            "margin_over_opponent_q1000": pressure[side] - pressure[opponent],
            "breaking": breaking,
            "breaking_since_elapsed_ms": start,
            "window_ms": ROUT_WINDOW_MS,
            "routed": start is not None and elapsed_ms - start >= ROUT_WINDOW_MS,
        }
    return result


def _routed_sides(sides: Sequence[str], aggregate: Mapping[str, Mapping[str, Any]], surrender: Mapping[str, Mapping[str, Any]], prior: Mapping[str, Any] | None, elapsed_ms: int, standoff: Mapping[str, Any]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    rout = _rout_receipt(sides, aggregate, surrender, prior, elapsed_ms, standoff["last_effect_elapsed_ms"] is not None)
    return rout, [side for side in sides if rout[side]["routed"]]


_Decision = tuple[str, str | None, str | None]


def _other_side(sides: Sequence[str], excluded: Sequence[str]) -> str:
    return next(s for s in sides if s not in excluded)


def _annihilation_mode(ctx: Mapping[str, Any]) -> _Decision | None:
    annihilated = ctx["annihilated"]
    if len(annihilated) == 2:
        return "mutual_annihilation", None, None
    if len(annihilated) == 1:
        victor = _other_side(ctx["sides"], annihilated)
        return "annihilation", victor, victor
    return None


def _negotiated_mode(ctx: Mapping[str, Any]) -> _Decision | None:
    if all(ctx["active_offers"][s] for s in ctx["sides"]):
        return "mutual_ceasefire", None, None
    if len(ctx["surrendered"]) == 2:
        return "mutual_stand_down", None, None
    return None


def _incapacity_mode(ctx: Mapping[str, Any]) -> _Decision | None:
    incapacitated = ctx["incapacitated"]
    if len(incapacitated) == 2:
        return "mutual_incapacity", None, None
    if len(incapacitated) == 1:
        winner = _other_side(ctx["sides"], incapacitated)
        victor = winner if ctx["aggregate"][winner]["combat_effective_ship_ids"] else None
        return "combat_incapacity", victor, victor
    return None


def _surrender_mode(ctx: Mapping[str, Any]) -> _Decision | None:
    if len(ctx["surrendered"]) == 1:
        victor = _other_side(ctx["sides"], ctx["surrendered"])
        return "surrender", victor, victor
    return None


def _rout_mode(ctx: Mapping[str, Any]) -> _Decision | None:
    if len(ctx["routed"]) == 1:
        victor = _other_side(ctx["sides"], ctx["routed"])
        return "rout", victor, victor
    return None


def _separation_mode(ctx: Mapping[str, Any]) -> _Decision | None:
    withdrawn = ctx["withdrawn"]
    if ctx["disengage_streak"] >= MUTUAL_DISENGAGE_REQUIRED_STREAK:
        return "mutual_disengagement", None, None
    if len(withdrawn) == 2:
        return "mutual_withdrawal", None, None
    if len(withdrawn) == 1:
        opponent = _other_side(ctx["sides"], withdrawn)
        return "successful_withdrawal", None, opponent if ctx["aggregate"][opponent]["surviving_ship_ids"] else None
    if ctx["contact_broken"]:
        return "contact_broken", None, None
    if ctx["standoff"]:
        return "standoff_stalemate", None, None
    return None


def _clock_mode(ctx: Mapping[str, Any]) -> _Decision | None:
    return ("hard_limit_stalemate", None, None) if ctx["elapsed_ms"] >= HARD_LIMIT_MS else None


# Spec §10 termination precedence, highest first.
_TERMINATION_PRECEDENCE = (
    _annihilation_mode,
    _negotiated_mode,
    _incapacity_mode,
    _surrender_mode,
    _rout_mode,
    _separation_mode,
    _clock_mode,
)


def _side_classes(sides: Sequence[str], aggregate: Mapping[str, Mapping[str, Any]], withdrawal: Mapping[str, Mapping[str, Any]], surrender: Mapping[str, Mapping[str, Any]]) -> dict[str, list[str]]:
    classes: dict[str, list[str]] = {"annihilated": [], "incapacitated": [], "surrendered": [], "withdrawn": []}
    for side in sides:
        if not aggregate[side]["surviving_ship_ids"]:
            classes["annihilated"].append(side)
        elif not aggregate[side]["combat_effective_ship_ids"]:
            classes["incapacitated"].append(side)
        if surrender[side]["predicate"]:
            classes["surrendered"].append(side)
        if withdrawal[side]["success"]:
            classes["withdrawn"].append(side)
    return classes


def _first_decision(ctx: Mapping[str, Any]) -> _Decision:
    for rule in _TERMINATION_PRECEDENCE:
        decision = rule(ctx)
        if decision is not None:
            return decision
    return "ongoing", None, None


def _outcome(sides: Sequence[str], aggregate: Mapping[str, Mapping[str, Any]], active_offers: Mapping[str, bool], disengage_streak: int, withdrawal: Mapping[str, Mapping[str, Any]], surrender: Mapping[str, Mapping[str, Any]], elapsed_ms: int, physical_stops: Mapping[str, Any] | None = None) -> dict[str, Any]:
    stops = physical_stops or {}
    ctx: dict[str, Any] = {
        "sides": sides,
        "aggregate": aggregate,
        "active_offers": active_offers,
        "disengage_streak": disengage_streak,
        "elapsed_ms": elapsed_ms,
        "contact_broken": bool(stops.get("contact_broken")),
        "standoff": bool(stops.get("standoff")),
        "routed": sorted(stops.get("routed") or []),
        **_side_classes(sides, aggregate, withdrawal, surrender),
    }
    mode, victor, local_control = _first_decision(ctx)
    return {"terminated": mode != "ongoing", "termination_mode": mode, "victor_side_id": victor, "local_control_side_id": local_control, "withdrawn_side_ids": sorted(ctx["withdrawn"]), "surrendered_side_ids": sorted(ctx["surrendered"]), "incapacitated_side_ids": sorted(ctx["incapacitated"]), "annihilated_side_ids": sorted(ctx["annihilated"]), "routed_side_ids": sorted(ctx["routed"]) if mode == "rout" else [], "stalemate": mode in {"hard_limit_stalemate", "standoff_stalemate"}, "reason_code": mode}


def _engagement_and_protection(sides: Sequence[str], outcome: Mapping[str, Any], aggregate: Mapping[str, Mapping[str, Any]]) -> tuple[dict[str, str], list[str]]:
    status = {s: "engaged" for s in sides}
    protected: set[str] = set()
    mode = str(outcome["termination_mode"])
    if mode == "mutual_ceasefire":
        status = {s: "ceasefire" for s in sides}; protected.update(ship for s in sides for ship in aggregate[s]["surviving_ship_ids"])
    elif mode in {"mutual_disengagement", "mutual_withdrawal", "contact_broken", "standoff_stalemate"}:
        status = {s: "disengaged" for s in sides}; protected.update(ship for s in sides for ship in aggregate[s]["surviving_ship_ids"])
    elif mode in {"mutual_stand_down", "mutual_incapacity"}:
        value = "surrendered" if mode == "mutual_stand_down" else "incapacitated"
        status = {s: value for s in sides}; protected.update(ship for s in sides for ship in aggregate[s]["surviving_ship_ids"])
    else:
        for s in outcome["annihilated_side_ids"]: status[s] = "annihilated"
        for s in outcome["incapacitated_side_ids"]: status[s] = "incapacitated"; protected.update(aggregate[s]["surviving_ship_ids"])
        for s in outcome["surrendered_side_ids"]: status[s] = "surrendered"; protected.update(aggregate[s]["surviving_ship_ids"])
        for s in outcome["withdrawn_side_ids"]: status[s] = "withdrawn"; protected.update(aggregate[s]["surviving_ship_ids"])
        for s in outcome.get("routed_side_ids") or []: status[s] = "routed"; protected.update(aggregate[s]["surviving_ship_ids"])
    return dict(sorted(status.items())), sorted(protected)


def _assert_no_forbidden_mutation(before: Mapping[str, Any], after: Mapping[str, Any]) -> None:
    before_by_id = {str(v["ship_id"]): v for v in before["vessels"]}
    after_by_id = {str(v["ship_id"]): v for v in after["vessels"]}
    for ship_id in before_by_id:
        for field in ("position_um", "velocity_um_s", "physical", "readiness_q1000", "damage_state", "disposition"):
            if before_by_id[ship_id].get(field) != after_by_id[ship_id].get(field):
                raise Phase8Error(f"Phase 8 mutated forbidden vessel field {ship_id}.{field}")


def step_phase8_state(state: Mapping[str, Any], phase7_receipt: Mapping[str, Any], command_receipts_by_fleet: Mapping[str, Any], baseline: Mapping[str, Any], prior_resolution_state: Mapping[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Apply deterministic morale/resolution semantics after one accepted Phase-7 step."""
    _verify_phase7(state, phase7_receipt)
    prior = _verify_prior_resolution(prior_resolution_state)
    commands_by_side = _verify_command_receipts(command_receipts_by_fleet, baseline)
    side_to_fleet = _side_fleet_map(baseline)
    sides = sorted(side_to_fleet)
    vessels_by_side = _vessels_by_side(state, side_to_fleet)
    damage_by_ship = _damage_receipts_by_ship(phase7_receipt)

    shock_by_side = {side: _side_shock(vessels_by_side[side], damage_by_ship) for side in sides}
    dissent_by_side: dict[str, dict[str, int]] = {}
    updated_by_side: dict[str, list[dict[str, Any]]] = {}
    for side in sides:
        updated, dissent = _update_morale_cohesion(vessels_by_side[side], damage_by_ship, shock_by_side[side], commands_by_side[side])
        updated_by_side[side] = updated; dissent_by_side[side] = dissent

    aggregate = {side: _aggregate_side(updated_by_side[side]) for side in sides}
    macrostep = _nonnegative_int(state.get("macrostep_index"), "macrostep_index")
    elapsed_ms = _nonnegative_int(state.get("elapsed_ms"), "elapsed_ms")
    offer_expiry, active_offers, negotiation_signal = _update_offers(macrostep, commands_by_side, prior)
    qualifies_disengage = all(str(commands_by_side[s]["orders"]["strategic_posture"]) == "DISENGAGE" for s in sides) and int(phase7_receipt.get("effect_count", 0)) == 0
    prior_streak = int((prior or {}).get("mutual_disengage_streak", 0))
    disengage_streak = prior_streak + 1 if qualifies_disengage else 0

    withdrawal = {side: _withdrawal_receipt(updated_by_side[side], str(commands_by_side[side]["orders"]["strategic_posture"])) for side in sides}
    surrender = {}
    for side in sides:
        opponent = next(other for other in sides if other != side)
        surrender[side] = _surrender_receipt(commands_by_side[side], aggregate[side], withdrawal[side], aggregate[opponent])
    contact_lapse = _contact_lapse_receipt(sides, updated_by_side, aggregate, int(phase7_receipt.get("effect_count", 0)), prior, elapsed_ms)
    both_effective = all(aggregate[s]["combat_effective_ship_ids"] for s in sides)
    standoff = _standoff_receipt(prior, int(phase7_receipt.get("effect_count", 0)), elapsed_ms, both_effective)
    rout, routed = _routed_sides(sides, aggregate, surrender, prior, elapsed_ms, standoff)
    outcome = _outcome(sides, aggregate, active_offers, disengage_streak, withdrawal, surrender, elapsed_ms, {"contact_broken": bool(contact_lapse["contact_broken"]), "standoff": bool(standoff["standoff"]), "routed": routed})
    engagement, protected = _engagement_and_protection(sides, outcome, aggregate)

    source_identity = _source_identity()
    resolution_state: dict[str, Any] = {
        "schema": "aurora://simulation/gumas/phase8_resolution_state/v1.0",
        "phase8_contract_id": PHASE8_CONTRACT_ID,
        "phase8_version": PHASE8_VERSION,
        "phase8_source_identity": source_identity,
        "parent_phase7_state_sha256": str(state["state_sha256"]),
        "parent_phase7_receipt_sha256": str(phase7_receipt["phase7_receipt_sha256"]),
        "parent_resolution_state_sha256": str((prior or {}).get("resolution_state_sha256") or "") or None,
        "command_decision_sha256_by_side": {s: str(commands_by_side[s]["decision_sha256"]) for s in sides},
        "macrostep_index": macrostep,
        "elapsed_ms": elapsed_ms,
        "shock_by_side": shock_by_side,
        "dissent_by_side": dissent_by_side,
        "side_aggregate": aggregate,
        "ceasefire_offer_expiry_macrostep_by_side": offer_expiry,
        "active_ceasefire_offer_by_side": active_offers,
        "negotiation_signal_q1000_by_side": negotiation_signal,
        "mutual_disengage_streak": disengage_streak,
        "withdrawal_by_side": withdrawal,
        "contact_lapse": contact_lapse,
        "standoff": standoff,
        "rout_by_side": rout,
        "surrender_by_side": surrender,
        "engagement_status_by_side": engagement,
        "protected_ship_ids": protected,
        "terminal_outcome": outcome,
    }
    resolution_state["resolution_state_sha256"] = _hash_without_field(resolution_state, "resolution_state_sha256")

    next_state = copy.deepcopy(dict(state)); next_state.pop("state_sha256", None)
    next_state["parent_state_sha256"] = str(state["state_sha256"])
    updated_by_id = {str(v["ship_id"]): v for side in sides for v in updated_by_side[side]}
    next_state["vessels"] = [updated_by_id[str(v["ship_id"])] for v in sorted(state["vessels"], key=lambda item: str(item["ship_id"]))]
    next_state["phase8_source_identity"] = source_identity
    next_state["last_phase8_resolution_state_sha256"] = resolution_state["resolution_state_sha256"]
    next_state["state_sha256"] = movement_hash_without_field(next_state, "state_sha256")
    _assert_no_forbidden_mutation(state, next_state)

    receipt: dict[str, Any] = {
        "schema": "aurora://simulation/gumas/phase8_step_receipt/v1.0",
        "phase8_contract_id": PHASE8_CONTRACT_ID,
        "phase8_version": PHASE8_VERSION,
        "phase8_source_identity": source_identity,
        "canonical_json_profile": CANONICAL_JSON_PROFILE,
        "prior_state_sha256": str(state["state_sha256"]),
        "phase7_receipt_sha256": str(phase7_receipt["phase7_receipt_sha256"]),
        "next_state_sha256": str(next_state["state_sha256"]),
        "resolution_state_sha256": str(resolution_state["resolution_state_sha256"]),
        "command_decision_sha256_by_side": resolution_state["command_decision_sha256_by_side"],
        "terminal_outcome": outcome,
        "morale_or_cohesion_mutated": any(int(before["morale_q1000"]) != int(updated_by_id[str(before["ship_id"])]["morale_q1000"]) or int(before["cohesion_q1000"]) != int(updated_by_id[str(before["ship_id"])]["cohesion_q1000"]) for before in state["vessels"]),
        "physical_state_mutated": False,
        "ambient_rng_used": False,
        "floating_authority_used": False,
        "prose_inputs_used": False,
    }
    receipt["phase8_receipt_sha256"] = _hash_without_field(receipt, "phase8_receipt_sha256")
    return next_state, resolution_state, receipt
