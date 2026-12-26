"""Deterministic Phase-6 sensing, EW, targeting, and effective-salvo kernel."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from simulation.runtime.gumas_movement_geometry.geometry import (
    round_half_even_fraction,
    separation_um,
)
from simulation.runtime.gumas_movement_geometry.kernel import (
    _hash_without_field as _movement_hash_without_field,
    _verify_motion_state,
    occulted_by_p17,
)
from simulation.runtime.gumas_command_policy.policy import (
    _source_identity as _command_policy_source_identity,
)

from .boarding import step_boarding
from .logistics import screen_adjust_q1000, step_resupply
from .missions import fired_on_by, mission_mode, restricted_objectives, step_missions
from .mounts import (
    intercept_draw,
    intercept_rate_q1000,
    mount_fields,
    mount_targets,
    ship_mounts,
    split_cost,
)
from .thermal import fire_block_reason, heat_by_ship, next_heat_by_ship, salvo_heat_q1000
from .constants import (
    ACTIVE_JAM_TRACK_MULTIPLIER_Q1000,
    BOARDING_COMMITTED_FIELD,
    BOARDING_OPERATIONS_FIELD,
    CANONICAL_JSON_PROFILE,
    CLASSIFY_HOSTILE_Q1000,
    CLASSIFY_SUSPECT_Q1000,
    CONTACT_MIN_Q1000,
    DECEPTION_IDENTITY_MULTIPLIER_Q1000,
    DECEPTION_TRACK_MULTIPLIER_Q1000,
    EW_MODES,
    BOARDING_MISSIONS_FIELD,
    DETACHMENTS_AVAILABLE_FIELD,
    AIR_SCREEN_FIELD_RECORD,
    FIRE_HEAT_FIELD,
    FIRE_CONTACT_THRESHOLD_Q1000,
    FIRE_ELIGIBLE_CLASSIFICATIONS,
    HOSTILE_TRACK_MEMORY_FIELD,
    LOGISTICS_EXPENDITURE_Q1000,
    PASSIVE_TRACK_BONUS_Q1000,
    PHASE6_CONTRACT_ID,
    PHASE6_VERSION,
    PRIMARY_TARGETS_FIELD,
    PROTECTED_DISPOSITIONS,
    PROTECT_NETWORK_MULTIPLIER_Q1000,
    TACTICAL_INTENSITY_Q1000,
    TARGET_PROFILE_BOUND_Q1000,
    TARGET_PROFILE_FIELD,
)


class Phase6Error(RuntimeError):
    """Raised when Phase-6 state cannot be resolved under the pinned contract."""


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_canonical(value: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def _hash_without_field(value: Mapping[str, Any], field: str) -> str:
    return sha256_canonical({key: item for key, item in value.items() if key != field})


def _source_identity() -> dict[str, Any]:
    directory = Path(__file__).resolve().parent
    names = ("boarding.py", "constants.py", "kernel.py", "logistics.py", "missions.py", "mounts.py", "thermal.py")
    modules: dict[str, str] = {}
    bundle = hashlib.sha256()
    for name in names:
        data = (directory / name).read_bytes()
        modules[name] = hashlib.sha256(data).hexdigest()
        bundle.update(name.encode("ascii"))
        bundle.update(b"\0")
        bundle.update(data)
        bundle.update(b"\0")
    return {"module_sha256": modules, "bundle_sha256": bundle.hexdigest()}


def _clamp(value: int, low: int = 0, high: int = 1000) -> int:
    return max(low, min(high, int(value)))


def _require_q1000(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Phase6Error(f"{label} must be an integer q1000 value")
    if not 0 <= value <= 1000:
        raise Phase6Error(f"{label} outside q1000 bounds: {value}")
    return int(value)


def _capability_q1000(vessel: Mapping[str, Any], name: str) -> int:
    """Read a Phase-3 capability without requiring a richer post-T0 schema.

    Phase 3 intentionally preserves direct capability fields under their
    calibrated output names and folds sensors/mobility into invertible physical
    calibration fields. Synthetic tests may provide the original short names.
    """
    capabilities = vessel.get("capability_q1000", {}) or {}
    if name in capabilities:
        return _require_q1000(
            capabilities[name], f"{vessel['ship_id']}.{name}"
        )

    aliases = {
        "electronic_warfare": "electronic_warfare_q1000",
        "stealth": "stealth_q1000",
    }
    alias = aliases.get(name)
    if alias and alias in capabilities:
        return _require_q1000(
            capabilities[alias], f"{vessel['ship_id']}.{alias}"
        )

    physical = vessel.get("physical", {}) or {}
    if name == "sensors":
        sensor_range_m = int(physical.get("sensor_range_m", -1))
        if sensor_range_m < 3_000_000:
            raise Phase6Error(
                f"{vessel['ship_id']}.sensor_range_m outside Phase-3 calibration"
            )
        return _clamp(
            round_half_even_fraction(
                (sensor_range_m - 3_000_000) * 1000,
                15_000_000,
            )
        )
    if name == "mobility":
        max_accel_mm_s2 = int(physical.get("max_accel_mm_s2", -1))
        if max_accel_mm_s2 < 5_000:
            raise Phase6Error(
                f"{vessel['ship_id']}.max_accel_mm_s2 outside Phase-3 calibration"
            )
        return _clamp(
            round_half_even_fraction(
                (max_accel_mm_s2 - 5_000) * 1000,
                115_000,
            )
        )
    raise Phase6Error(f"required Phase-6 capability missing: {vessel['ship_id']}.{name}")


def _verify_command_receipt(receipt: Mapping[str, Any]) -> None:
    recorded = str(receipt.get("decision_sha256") or "")
    actual = _hash_without_field(receipt, "decision_sha256")
    if not recorded or recorded != actual:
        raise Phase6Error("command decision receipt hash mismatch")
    expected_policy = _command_policy_source_identity()["bundle_sha256"]
    if str(receipt.get("policy_source_sha256") or "") != expected_policy:
        raise Phase6Error("command policy source identity mismatch")
    orders = receipt.get("orders") or {}
    specialist = orders.get("specialist_intents") or {}
    tactical = str(specialist.get("tactical") or "")
    ew_mode = str(specialist.get("ew_sensors") or "")
    logistics = str(specialist.get("logistics") or "")
    navigation = str(specialist.get("navigation") or "")
    if tactical not in TACTICAL_INTENSITY_Q1000:
        raise Phase6Error(f"unsupported tactical intent: {tactical}")
    if ew_mode not in EW_MODES:
        raise Phase6Error(f"unsupported EW intent: {ew_mode}")
    if logistics not in LOGISTICS_EXPENDITURE_Q1000:
        raise Phase6Error(f"unsupported logistics intent: {logistics}")
    if not navigation:
        raise Phase6Error("command receipt missing navigation intent")


def _command_by_fleet(receipts: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for fleet_id, receipt in sorted(receipts.items()):
        _verify_command_receipt(receipt)
        if str(receipt.get("fleet_id") or "") != fleet_id:
            raise Phase6Error("command receipt fleet key mismatch")
        specialist = receipt["orders"]["specialist_intents"]
        result[fleet_id] = {
            "decision_sha256": str(receipt["decision_sha256"]),
            "strategic_posture": str(receipt["orders"]["strategic_posture"]),
            "tactical": str(specialist["tactical"]),
            "ew_sensors": str(specialist["ew_sensors"]),
            "logistics": str(specialist["logistics"]),
            "navigation": str(specialist["navigation"]),
        }
    return result


def _range_quality_q1000(distance_um: int, maximum_range_um: int) -> int:
    if maximum_range_um <= 0:
        raise Phase6Error("range must be positive")
    fraction = _clamp(round_half_even_fraction(distance_um * 1000, maximum_range_um))
    return 250 + round_half_even_fraction(750 * (1000 - fraction), 1000)


def _vessel_lookup(state: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    vessels = sorted(state.get("vessels", []), key=lambda item: item["ship_id"])
    lookup: dict[str, Mapping[str, Any]] = {}
    for vessel in vessels:
        ship_id = str(vessel.get("ship_id") or "")
        if not ship_id or ship_id in lookup:
            raise Phase6Error(f"invalid or duplicate vessel id: {ship_id}")
        lookup[ship_id] = vessel
    return lookup


def _ew_strength(vessel: Mapping[str, Any]) -> int:
    capability = _capability_q1000(vessel, "electronic_warfare")
    readiness = _require_q1000(
        vessel.get("readiness_q1000", {}).get("ew"),
        f"{vessel['ship_id']}.readiness.ew",
    )
    return round_half_even_fraction(capability * readiness, 1000)


def _sensor_candidate(
    observer: Mapping[str, Any],
    target: Mapping[str, Any],
    elapsed_ms: int,
) -> dict[str, Any] | None:
    sensor_range_um = int(observer["physical"]["sensor_range_m"]) * 1_000_000
    distance_um = separation_um(observer["position_um"], target["position_um"])
    if distance_um > sensor_range_um:
        return None
    if occulted_by_p17(observer["position_um"], target["position_um"], elapsed_ms):
        return None
    range_quality = _range_quality_q1000(distance_um, sensor_range_um)
    sensors = _capability_q1000(observer, "sensors")
    readiness = _require_q1000(
        observer.get("readiness_q1000", {}).get("sensors"),
        f"{observer['ship_id']}.readiness.sensors",
    )
    stealth = _capability_q1000(target, "stealth")
    raw = _clamp(
        round_half_even_fraction(
            4 * sensors + 3 * range_quality + 3 * readiness - 5 * stealth,
            10,
        )
    )
    if raw < CONTACT_MIN_Q1000:
        return None
    return {
        "observer_ship_id": str(observer["ship_id"]),
        "target_ship_id": str(target["ship_id"]),
        "distance_um": distance_um,
        "sensor_range_um": sensor_range_um,
        "range_quality_q1000": range_quality,
        "raw_contact_q1000": raw,
    }


def _jam_effects(
    observer: Mapping[str, Any],
    vessels: Sequence[Mapping[str, Any]],
    commands: Mapping[str, Mapping[str, Any]],
    elapsed_ms: int,
) -> tuple[list[dict[str, Any]], int, int]:
    observer_fleet = str(observer["fleet_id"])
    observer_command = commands[observer_fleet]
    defender_ew = _ew_strength(observer)
    if observer_command["ew_sensors"] == "PROTECT_NETWORK":
        defender_ew = round_half_even_fraction(
            defender_ew * PROTECT_NETWORK_MULTIPLIER_Q1000, 1000
        )
    track_loss = 0
    identity_loss = 0
    details = []
    for jammer in sorted(vessels, key=lambda item: item["ship_id"]):
        if jammer["side_id"] == observer["side_id"]:
            continue
        if str(jammer.get("disposition") or "") in PROTECTED_DISPOSITIONS:
            continue
        jammer_command = commands[str(jammer["fleet_id"])]
        mode = jammer_command["ew_sensors"]
        if mode not in {"ACTIVE_JAM", "DECEPTIVE_EMISSIONS"}:
            continue
        ew_range_um = int(jammer["physical"]["sensor_range_m"]) * 1_000_000
        distance_um = separation_um(jammer["position_um"], observer["position_um"])
        if distance_um > ew_range_um:
            continue
        if occulted_by_p17(jammer["position_um"], observer["position_um"], elapsed_ms):
            continue
        range_quality = _range_quality_q1000(distance_um, ew_range_um)
        pressure = round_half_even_fraction(_ew_strength(jammer) * range_quality, 1000)
        net = max(0, pressure - defender_ew)
        if mode == "ACTIVE_JAM":
            track_delta = round_half_even_fraction(
                net * ACTIVE_JAM_TRACK_MULTIPLIER_Q1000, 1000
            )
            identity_delta = 0
        else:
            track_delta = round_half_even_fraction(
                net * DECEPTION_TRACK_MULTIPLIER_Q1000, 1000
            )
            identity_delta = round_half_even_fraction(
                net * DECEPTION_IDENTITY_MULTIPLIER_Q1000, 1000
            )
        track_loss += track_delta
        identity_loss += identity_delta
        details.append(
            {
                "source_ship_id": str(jammer["ship_id"]),
                "mode": mode,
                "range_quality_q1000": range_quality,
                "jam_pressure_q1000": pressure,
                "defender_protection_q1000": defender_ew,
                "net_jam_q1000": net,
                "track_loss_q1000": track_delta,
                "identity_loss_q1000": identity_delta,
            }
        )
    return details, track_loss, identity_loss


def _track_key(observer: Mapping[str, Any], target: Mapping[str, Any]) -> str:
    return f"{observer['ship_id']}|{target['ship_id']}"


def _hostile_track_memory(state: Mapping[str, Any]) -> frozenset[str]:
    """Observer|target pairs confirmed hostile on the previous Phase-6 step.

    Amendment 2026-11-28d: a confirmation survives while the same observer
    keeps an unbroken contact on the same target. A pair drops out the first
    step its contact is lost (out of sensor range, occulted, or observer
    destroyed), and must then be re-confirmed from identity quality.
    """
    memory = state.get(HOSTILE_TRACK_MEMORY_FIELD, [])
    if not isinstance(memory, list) or not all(isinstance(item, str) for item in memory):
        raise Phase6Error("hostile track memory must be a list of observer|target keys")
    return frozenset(memory)


def _confirmed_track_keys(contacts: Sequence[Mapping[str, Any]]) -> list[str]:
    return sorted(
        f"{contact['observer_ship_id']}|{contact['target_ship_id']}"
        for contact in contacts
        if contact["classification"] == "hostile_confirmed"
    )


def _classify_with_memory(identity_quality: int, remembered: bool) -> tuple[str, str]:
    classification = _classification(identity_quality)
    if classification != "hostile_confirmed" and remembered:
        return "hostile_confirmed", "unbroken_track_memory"
    return classification, "identity_quality"


def _classification(identity_quality: int) -> str:
    if identity_quality >= CLASSIFY_HOSTILE_Q1000:
        return "hostile_confirmed"
    if identity_quality >= CLASSIFY_SUSPECT_Q1000:
        return "suspected_hostile"
    return "unknown"


def build_observation_state(
    state: Mapping[str, Any],
    command_receipts_by_fleet: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    _verify_motion_state(state)
    commands = _command_by_fleet(command_receipts_by_fleet)
    vessels = sorted(state["vessels"], key=lambda item: item["ship_id"])
    fleets = {str(vessel["fleet_id"]) for vessel in vessels}
    if fleets != set(commands):
        raise Phase6Error("command receipts do not cover exactly the active fleets")
    elapsed_ms = int(state["elapsed_ms"])
    remembered = _hostile_track_memory(state)
    contacts = []
    for observer in vessels:
        if str(observer.get("disposition") or "") == "destroyed":
            continue
        ew_details, track_loss, identity_loss = _jam_effects(
            observer, vessels, commands, elapsed_ms
        )
        passive_bonus = (
            PASSIVE_TRACK_BONUS_Q1000
            if commands[str(observer["fleet_id"])]["ew_sensors"] == "PASSIVE_TRACK"
            else 0
        )
        for target in vessels:
            if observer["side_id"] == target["side_id"]:
                continue
            candidate = _sensor_candidate(observer, target, elapsed_ms)
            if candidate is None:
                continue
            raw = int(candidate["raw_contact_q1000"])
            track = _clamp(raw + passive_bonus - track_loss)
            identity = _clamp(raw - identity_loss)
            classification, basis = _classify_with_memory(
                identity, _track_key(observer, target) in remembered
            )
            contact = {
                **candidate,
                "line_of_sight_clear": True,
                "ew_effects": copy.deepcopy(ew_details),
                "passive_track_bonus_q1000": passive_bonus,
                "contact_quality_q1000": track,
                "identity_quality_q1000": identity,
                "classification": classification,
                "classification_basis": basis,
            }
            contact["contact_sha256"] = sha256_canonical(contact)
            contacts.append(contact)
    observation: dict[str, Any] = {
        "schema": "aurora://simulation/gumas/phase6_observation_state/v1.0",
        "phase6_contract_id": PHASE6_CONTRACT_ID,
        "phase6_version": PHASE6_VERSION,
        "phase6_source_identity": _source_identity(),
        "canonical_json_profile": CANONICAL_JSON_PROFILE,
        "source_state_sha256": str(state["state_sha256"]),
        "macrostep_index": int(state["macrostep_index"]),
        "elapsed_ms": elapsed_ms,
        "command_decision_sha256_by_fleet": {
            fleet: commands[fleet]["decision_sha256"] for fleet in sorted(commands)
        },
        "contacts": sorted(
            contacts,
            key=lambda item: (item["observer_ship_id"], item["target_ship_id"]),
        ),
    }
    observation["observation_state_sha256"] = _hash_without_field(
        observation, "observation_state_sha256"
    )
    return observation


def _weapon_proximity(distance_um: int, weapon_range_um: int) -> int:
    return _clamp(1000 - round_half_even_fraction(distance_um * 1000, weapon_range_um))


def _target_score(contact: Mapping[str, Any], target: Mapping[str, Any], weapon_range_um: int) -> int:
    proximity = _weapon_proximity(int(contact["distance_um"]), weapon_range_um)
    firepower = int(target["physical"]["firepower_milliunits"])
    threat = _clamp(round_half_even_fraction(firepower * 1000, 20_000))
    return 5 * int(contact["contact_quality_q1000"]) + 3 * threat + 2 * proximity


def _child_draw(
    seed_u64: int,
    macrostep_index: int,
    shooter_id: str,
    target_id: str,
    shot_ordinal: int,
    source_sha256: str,
) -> tuple[int, str, str]:
    if not 0 <= int(seed_u64) < 2**64:
        raise Phase6Error("seed_u64 outside unsigned 64-bit range")
    material = (
        "AURORA::GUMAS::PHASE6::SHOT::"
        f"{int(seed_u64):016x}::{int(macrostep_index)}::{shooter_id}::"
        f"{target_id}::{int(shot_ordinal)}::{source_sha256}"
    )
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    u64 = int.from_bytes(digest[:8], "big", signed=False)
    return (
        u64 * 1000 // (2**64),
        hashlib.sha256(material.encode("utf-8")).hexdigest(),
        material,
    )


def _target_profile_q1000(target: Mapping[str, Any]) -> int:
    """Signed P3 size-tier hit-chance term; 0 for a ship without one."""
    value = (target.get("physical") or {}).get(TARGET_PROFILE_FIELD, 0)
    if isinstance(value, bool) or not isinstance(value, int) or abs(value) > TARGET_PROFILE_BOUND_Q1000:
        raise Phase6Error(f"{target['ship_id']}.{TARGET_PROFILE_FIELD} outside +/-{TARGET_PROFILE_BOUND_Q1000}")
    return int(value)


def _profile_record(target_profile: int) -> dict[str, int]:
    """Attempt field for a non-zero target profile; empty otherwise, so unprofiled runs keep their schema."""
    return {TARGET_PROFILE_FIELD: target_profile} if target_profile else {}


def _fire_eligible(
    shooter: Mapping[str, Any],
    contact: Mapping[str, Any],
    target: Mapping[str, Any],
    tactical: str,
    weapon_range_um: int,
) -> bool:
    if contact["observer_ship_id"] != shooter["ship_id"]:
        return False
    if str(target.get("disposition") or "") in PROTECTED_DISPOSITIONS:
        return False
    if contact["classification"] not in FIRE_ELIGIBLE_CLASSIFICATIONS[tactical]:
        return False
    if int(contact["contact_quality_q1000"]) < FIRE_CONTACT_THRESHOLD_Q1000[tactical]:
        return False
    return int(contact["distance_um"]) <= weapon_range_um


def _ranked_contacts(
    shooter: Mapping[str, Any],
    contacts: Sequence[Mapping[str, Any]],
    vessels_by_id: Mapping[str, Mapping[str, Any]],
    tactical: str,
    blocked: frozenset[str] = frozenset(),
) -> list[tuple[int, Mapping[str, Any]]]:
    """Eligible contacts for a shooter, best first (score, then target id); ``blocked`` targets are skipped."""
    if tactical == "HOLD_FIRE":
        return []
    weapon_range_um = int(shooter["physical"]["effective_weapon_range_m"]) * 1_000_000
    eligible = []
    for contact in contacts:
        target = vessels_by_id[contact["target_ship_id"]]
        if str(target["ship_id"]) in blocked:
            continue
        if not _fire_eligible(shooter, contact, target, tactical, weapon_range_um):
            continue
        score = _target_score(contact, target, weapon_range_um)
        eligible.append((score, str(target["ship_id"]), contact))
    eligible.sort(key=lambda item: (-item[0], item[1]))
    return [(score, contact) for score, _, contact in eligible]


def _hit_chance(
    shooter: Mapping[str, Any],
    contact: Mapping[str, Any],
    target: Mapping[str, Any],
    commands: Mapping[str, Mapping[str, Any]],
    weapons_readiness: int,
    screen_q1000: int = 0,
) -> tuple[int, int, int]:
    """Return (hit chance, proximity, target profile) for one shot; ``screen_q1000`` is the P6 air-screen term."""
    weapon_range_um = int(shooter["physical"]["effective_weapon_range_m"]) * 1_000_000
    proximity = _weapon_proximity(int(contact["distance_um"]), weapon_range_um)
    target_evasion = _capability_q1000(target, "mobility")
    if commands[str(target["fleet_id"])]["navigation"] == "EVASIVE_VECTOR":
        target_evasion = _clamp(target_evasion + 150)
    target_profile = _target_profile_q1000(target)
    hit_chance = _clamp(
        50
        + round_half_even_fraction(500 * int(contact["contact_quality_q1000"]), 1000)
        + round_half_even_fraction(200 * proximity, 1000)
        + round_half_even_fraction(200 * weapons_readiness, 1000)
        - round_half_even_fraction(250 * target_evasion, 1000)
        + target_profile
        + screen_q1000,
        25,
        975,
    )
    return hit_chance, proximity, target_profile


def _selection(shooter_id: str, target_id: str | None, reason: str, score: int | None = None) -> dict[str, Any]:
    record: dict[str, Any] = {
        "shooter_ship_id": shooter_id,
        "selected_target_ship_id": target_id,
        "reason": reason,
    }
    if score is not None:
        record["target_score"] = score
    return record


def _rejected_attempt(macrostep: int, shooter_id: str, target_id: str, reason: str) -> dict[str, Any]:
    return {
        "attempt_id": sha256_canonical(
            {
                "macrostep_index": macrostep,
                "shooter": shooter_id,
                "target": target_id,
                "ordinal": 0,
                "rejected": reason,
            }
        ),
        "shooter_ship_id": shooter_id,
        "target_ship_id": target_id,
        "fired": False,
        "rejection_reason": reason,
    }


def _intercept_record(
    ctx: Mapping[str, Any], shooter_id: str, target_id: str, mount: Mapping[str, Any], rate: int
) -> dict[str, Any]:
    """Interception draw fields for a guided mount; empty when no rate applies."""
    if rate <= 0:
        return {}
    draw, material = intercept_draw(
        ctx["seed_u64"], ctx["macrostep"], shooter_id, target_id, int(mount["ordinal"]), ctx["source_sha"]
    )
    return {
        "intercept_chance_q1000": rate,
        "intercept_draw_q1000": draw,
        "intercept_material": material,
        "intercepted": draw < rate,
    }


def _shot_effect(ctx: Mapping[str, Any], attempt: Mapping[str, Any]) -> dict[str, Any] | None:
    """Effect descriptor for a shot that delivered damage; None otherwise."""
    delivered = int(attempt["delivered_effect_milliunits"])
    if delivered <= 0:
        return None
    return {
        "effect_id": sha256_canonical(
            {"attempt_id": attempt["attempt_id"], "delivered_effect_milliunits": delivered}
        ),
        "attempt_id": attempt["attempt_id"],
        "source_ship_id": attempt["shooter_ship_id"],
        "target_ship_id": attempt["target_ship_id"],
        "delivered_effect_milliunits": delivered,
        "impact_quality_q1000": attempt["impact_quality_q1000"],
        "source_state_sha256": ctx["state_sha256"],
    }


def _shot_outcome(
    fire: Mapping[str, Any], mount: Mapping[str, Any], hit: bool, hit_chance: int, draw: int
) -> dict[str, int]:
    """Base, impact and delivered effect of one mount's shot."""
    base_effect = round_half_even_fraction(
        int(fire["shooter"]["physical"]["firepower_milliunits"])
        * fire["salvo"]
        * fire["readiness"]
        * int(mount["firepower_share_permille"]),
        1_000_000_000,
    )
    impact_quality = _clamp(500 + round_half_even_fraction(hit_chance - draw, 2), 250, 1000) if hit else 0
    delivered = round_half_even_fraction(base_effect * impact_quality, 1000) if hit else 0
    return {
        "base_effect_milliunits": base_effect,
        "impact_quality_q1000": impact_quality,
        "delivered_effect_milliunits": delivered,
    }


def _attempt_header(
    ctx: Mapping[str, Any], fire: Mapping[str, Any], contact: Mapping[str, Any], ordinal: int
) -> dict[str, Any]:
    """Identity, command and contact fields of one fired attempt."""
    shooter_id = str(fire["shooter"]["ship_id"])
    target_id = str(contact["target_ship_id"])
    command = fire["command"]
    return {
        "attempt_id": sha256_canonical(
            {
                "macrostep_index": ctx["macrostep"],
                "shooter_ship_id": shooter_id,
                "target_ship_id": target_id,
                "shot_ordinal": ordinal,
                "phase6_source_sha256": ctx["source_sha"],
            }
        ),
        "shooter_ship_id": shooter_id,
        "target_ship_id": target_id,
        "command_decision_sha256": command["decision_sha256"],
        "contact_sha256": contact["contact_sha256"],
        "tactical_intent": command["tactical"],
        "logistics_intent": command["logistics"],
        "salvo_intensity_q1000": fire["salvo"],
        "distance_um": int(contact["distance_um"]),
        "contact_quality_q1000": int(contact["contact_quality_q1000"]),
    }


def _mount_shot(
    ctx: Mapping[str, Any],
    fire: Mapping[str, Any],
    mount: Mapping[str, Any],
    contact: Mapping[str, Any],
    costs: tuple[int, int],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Resolve one mount's shot; return the attempt and its effect, if any."""
    shooter_id = str(fire["shooter"]["ship_id"])
    target_id = str(contact["target_ship_id"])
    target = ctx["vessels_by_id"][target_id]
    screen = screen_adjust_q1000(target, ctx["vessels_by_id"])
    hit_chance, proximity, target_profile = _hit_chance(
        fire["shooter"], contact, target, ctx["commands"], fire["readiness"], screen
    )
    ordinal = int(mount["ordinal"])
    draw, material_sha, material = _child_draw(
        ctx["seed_u64"], ctx["macrostep"], shooter_id, target_id, ordinal, ctx["source_sha"]
    )
    interception = _intercept_record(ctx, shooter_id, target_id, mount, intercept_rate_q1000(mount, target))
    hit = draw < hit_chance and not interception.get("intercepted", False)
    attempt = _attempt_header(ctx, fire, contact, ordinal)
    attempt.update(
        {
            "proximity_q1000": proximity,
            "hit_chance_q1000": hit_chance,
            "draw_q1000": draw,
            "child_material_sha256": material_sha,
            "child_material": material,
            "hit": hit,
            "ammo_cost_q1000": costs[0],
            "energy_cost_q1000": costs[1],
            "fired": True,
            "rejection_reason": None,
        }
    )
    attempt.update(_shot_outcome(fire, mount, hit, hit_chance, draw))
    attempt.update(_profile_record(target_profile))
    attempt.update(mount_fields(mount))
    attempt.update(interception)
    if screen:
        attempt[AIR_SCREEN_FIELD_RECORD] = screen
    if target_id in fire.get("self_defence_targets", ()):
        attempt["self_defence"] = True
    return attempt, _shot_effect(ctx, attempt)


def _salvo_and_costs(command: Mapping[str, Any]) -> tuple[int, int, int]:
    salvo = round_half_even_fraction(
        TACTICAL_INTENSITY_Q1000[command["tactical"]] * LOGISTICS_EXPENDITURE_Q1000[command["logistics"]], 1000
    )
    ammo_cost = max(1, round_half_even_fraction(12 * salvo, 1000)) if salvo else 0
    energy_cost = max(1, round_half_even_fraction(8 * salvo, 1000)) if salvo else 0
    return salvo, ammo_cost, energy_cost


def _fire_mounts(
    ctx: Mapping[str, Any], fire: Mapping[str, Any], ranked: Sequence[tuple[int, Mapping[str, Any]]]
) -> dict[str, Any]:
    """Fire every mount of a cleared shooter and charge the ship once."""
    fire_mode, mounts = ship_mounts(fire["shooter"])
    targets = mount_targets(fire_mode, ranked, len(mounts))
    ammo_parts = split_cost(fire["ammo_cost"], mounts)
    energy_parts = split_cost(fire["energy_cost"], mounts)
    attempts, effects = [], []
    for index, mount in enumerate(mounts):
        attempt, effect = _mount_shot(ctx, fire, mount, targets[index][1], (ammo_parts[index], energy_parts[index]))
        attempts.append(attempt)
        if effect is not None:
            effects.append(effect)
    shooter_id = str(fire["shooter"]["ship_id"])
    score, primary = ranked[0]
    selection = _selection(shooter_id, str(primary["target_ship_id"]), "selected", score)
    if mounts[0]["mount_id"] is not None:
        selection["mount_target_ship_ids"] = [str(item[1]["target_ship_id"]) for item in targets]
    return {"attempts": attempts, "effects": effects, "selection": selection}


def _shooter_step(ctx: Mapping[str, Any], shooter_id: str) -> dict[str, Any]:
    """Resolve one shooter's step: its selection, attempts, effects and heat."""
    shooter = ctx["vessels_by_id"][shooter_id]
    command = ctx["commands"][str(shooter["fleet_id"])]
    tactical = command["tactical"]
    if str(shooter.get("disposition") or "") in PROTECTED_DISPOSITIONS:
        return {"selection": _selection(shooter_id, None, "shooter_not_combat_capable")}
    restricted = ctx["restricted"].get(str(shooter["side_id"]), frozenset())
    self_defence = frozenset(obj for obj in restricted if fired_on_by(ctx["state"], obj) == shooter_id)
    ranked = _ranked_contacts(shooter, ctx["contacts"], ctx["vessels_by_id"], tactical, restricted - self_defence)
    if not ranked:
        reason = "hold_fire" if tactical == "HOLD_FIRE" else "no_eligible_target"
        return {"selection": _selection(shooter_id, None, reason)}
    score, contact = ranked[0]
    target_id = str(contact["target_ship_id"])
    salvo, ammo_cost, energy_cost = _salvo_and_costs(command)
    readiness = _require_q1000(
        shooter.get("readiness_q1000", {}).get("weapons"), f"{shooter_id}.readiness.weapons"
    )
    resources = ctx["next_vessels"][shooter_id]["resources_q1000"]
    block_reason = fire_block_reason(resources, ammo_cost, energy_cost, ctx["heat"].get(shooter_id, 0), salvo)
    if block_reason is not None:
        return {
            "attempts": [_rejected_attempt(ctx["macrostep"], shooter_id, target_id, block_reason)],
            "selection": _selection(shooter_id, target_id, block_reason, score),
        }
    fire = {
        "shooter": shooter,
        "command": command,
        "salvo": salvo,
        "readiness": readiness,
        "ammo_cost": ammo_cost,
        "energy_cost": energy_cost,
        "self_defence_targets": self_defence,
    }
    outcome = _fire_mounts(ctx, fire, ranked)
    resources["ammunition"] = int(resources["ammunition"]) - ammo_cost
    resources["energy"] = int(resources["energy"]) - energy_cost
    outcome["heat_added"] = salvo_heat_q1000(salvo)
    return outcome


def _boarding_step(
    state: Mapping[str, Any],
    vessels_by_id: Mapping[str, Mapping[str, Any]],
    contacts: Sequence[Mapping[str, Any]],
    tactical_by_fleet: Mapping[str, str],
    draw_keys: tuple[int, str],
    selections: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    """Boarding for this step: P5 missions when any ship carries detachments, else the v1.2.0 launches."""
    seed_u64, source_sha = draw_keys
    if not mission_mode(list(vessels_by_id.values())):
        boarding, effects = step_boarding(state, vessels_by_id, contacts, tactical_by_fleet, seed_u64, source_sha)
        fields = {
            BOARDING_OPERATIONS_FIELD: boarding["in_flight"],
            BOARDING_COMMITTED_FIELD: boarding["committed_ship_ids"],
        }
        return boarding, effects, fields
    missions = step_missions(state, vessels_by_id, contacts, tactical_by_fleet, seed_u64, source_sha)
    boarding = {
        "launches": [],
        "resolutions": [],
        "in_flight": [],
        "committed_ship_ids": [],
        "missions": {key: missions[key] for key in ("committed", "completed", "refusals", "available", "draw_used")},
        "mission_states": [
            {"mission_id": m["mission_id"], "state": m["state"], "objective_ship_id": m["objective_ship_id"]}
            for m in missions["missions"]
        ],
    }
    fields = {
        BOARDING_OPERATIONS_FIELD: [],
        BOARDING_COMMITTED_FIELD: [],
        BOARDING_MISSIONS_FIELD: missions["missions"],
        DETACHMENTS_AVAILABLE_FIELD: missions["available"],
        PRIMARY_TARGETS_FIELD: {
            str(item["shooter_ship_id"]): str(item["selected_target_ship_id"])
            for item in selections
            if item.get("reason") == "selected"
        },
    }
    return boarding, missions["effects"], fields


def step_phase6_state(
    state: Mapping[str, Any],
    command_receipts_by_fleet: Mapping[str, Mapping[str, Any]],
    seed_u64: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    _verify_motion_state(state)
    commands = _command_by_fleet(command_receipts_by_fleet)
    observation = build_observation_state(state, command_receipts_by_fleet)
    vessels_by_id = _vessel_lookup(state)
    contacts = observation["contacts"]
    source_identity = _source_identity()
    source_sha = source_identity["bundle_sha256"]

    next_state = copy.deepcopy(dict(state))
    next_state.pop("state_sha256", None)
    next_state["parent_state_sha256"] = str(state["state_sha256"])
    next_vessels = {
        str(v["ship_id"]): copy.deepcopy(v) for v in next_state["vessels"]
    }
    attempts = []
    effects = []
    selections = []
    heat = heat_by_ship(state)
    heat_added: dict[str, int] = {}

    ctx = {
        "vessels_by_id": vessels_by_id,
        "next_vessels": next_vessels,
        "commands": commands,
        "contacts": contacts,
        "heat": heat,
        "seed_u64": seed_u64,
        "macrostep": int(state["macrostep_index"]),
        "source_sha": source_sha,
        "state_sha256": str(state["state_sha256"]),
        "state": state,
        "restricted": restricted_objectives(state),
    }
    for shooter_id in sorted(vessels_by_id):
        outcome = _shooter_step(ctx, shooter_id)
        selections.append(outcome["selection"])
        attempts.extend(outcome.get("attempts", []))
        effects.extend(outcome.get("effects", []))
        if "heat_added" in outcome:
            heat_added[shooter_id] = outcome["heat_added"]

    boarding, boarding_effects, boarding_fields = _boarding_step(
        state,
        vessels_by_id,
        contacts,
        {fleet: commands[fleet]["tactical"] for fleet in commands},
        (seed_u64, source_sha),
        selections,
    )
    next_state["vessels"] = [
        next_vessels[ship_id] for ship_id in sorted(next_vessels)
    ]
    next_state.update(boarding_fields)
    resupply = step_resupply(next_vessels)
    next_state[FIRE_HEAT_FIELD] = next_heat_by_ship(heat, heat_added, list(next_vessels))
    next_state["phase6_source_identity"] = source_identity
    next_state["last_observation_state_sha256"] = observation[
        "observation_state_sha256"
    ]
    next_state[HOSTILE_TRACK_MEMORY_FIELD] = _confirmed_track_keys(contacts)
    next_state["state_sha256"] = _movement_hash_without_field(
        next_state, "state_sha256"
    )

    fire_control = {
        "schema": "aurora://simulation/gumas/phase6_fire_control_state/v1.0",
        "source_state_sha256": str(state["state_sha256"]),
        "observation_state_sha256": observation["observation_state_sha256"],
        "selections": sorted(
            selections, key=lambda item: item["shooter_ship_id"]
        ),
        "weapon_attempts": sorted(
            attempts,
            key=lambda item: (
                item["shooter_ship_id"],
                item.get("target_ship_id") or "",
                item.get("mount_id") or "",
            ),
        ),
        "effect_descriptors": sorted(effects, key=lambda item: item["effect_id"]),
    }
    fire_control["fire_control_state_sha256"] = _hash_without_field(
        fire_control, "fire_control_state_sha256"
    )
    receipt = {
        "schema": "aurora://simulation/gumas/phase6_step_receipt/v1.0",
        "phase6_contract_id": PHASE6_CONTRACT_ID,
        "phase6_version": PHASE6_VERSION,
        "phase6_source_identity": source_identity,
        "prior_state_sha256": str(state["state_sha256"]),
        "next_state_sha256": next_state["state_sha256"],
        "macrostep_index": int(state["macrostep_index"]),
        "elapsed_ms": int(state["elapsed_ms"]),
        "observation_state_sha256": observation["observation_state_sha256"],
        "fire_control_state_sha256": fire_control[
            "fire_control_state_sha256"
        ],
        "command_decision_sha256_by_fleet": {
            fleet: commands[fleet]["decision_sha256"]
            for fleet in sorted(commands)
        },
        "contacts": observation["contacts"],
        "selections": fire_control["selections"],
        "weapon_attempts": fire_control["weapon_attempts"],
        "effect_descriptors": fire_control["effect_descriptors"],
        "boarding": boarding,
        "boarding_effect_descriptors": boarding_effects,
        **({"resupply_transfers": resupply} if resupply else {}),
        "deterministic_child_draw_used": any(
            item.get("fired") for item in attempts
        ) or any("draw_q1000" in item for item in boarding["resolutions"])
        or bool(boarding.get("intercept_draw_used"))
        or bool(boarding.get("missions", {}).get("draw_used")),
        "ambient_rng_used": False,
        "floating_authority_used": False,
        "damage_applied": False,
    }
    receipt["phase6_receipt_sha256"] = _hash_without_field(
        receipt, "phase6_receipt_sha256"
    )
    return next_state, receipt
