"""Opt-in point defence and target profile for asymmetric scenarios (fidelity packet P3).

A scenario may name a point-defence calibration. Two Phase-6 inputs are then
written into each ship's ``physical`` block:

- ``target_profile_adjust_q1000``: a signed hit-chance term from the ship's P2
  size tier. It needs the scenario's ``size_tiers``; without a tier it is 0.
- ``point_defense_q1000``: set only where CANON text states point defence (a
  bound vessel's CANON kit anchors, else the class record's CANON list fields).
  Ships without such text get status ``UNKNOWN`` and no field; absence is never
  asserted.

A scenario may also state an assumed craft-leg interception rate. No source
gives one, so it is carried only as a ``SCENARIO_ASSUMPTION`` and is otherwise
recorded as ``UNKNOWN``. Scenarios without ``point_defense`` are untouched.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Mapping, Optional, Sequence

from simulation.runtime.canonrec_tactical.resolver import canonical_json_bytes, sha256_json, term_matches

from .paths import repo_file, repo_relative
from .scenario_errors import AsymmetricScenarioError

POINT_DEFENSE_SCHEMA = "aurora://simulation/gumas/point_defense_calibration/v0.1"
POINT_DEFENSE_VERSION = "gumas-point-defense-v0.1"
CALIBRATION_PROVENANCE = "SCENARIO_LOCAL_CALIBRATION"
ASSUMPTION_PROVENANCE = "SCENARIO_ASSUMPTION"
PRESENCE_PROVENANCE = "DERIVED_FROM_CANON_TEXT"
UNKNOWN = "UNKNOWN"
PROFILE_FIELD = "target_profile_adjust_q1000"
POINT_DEFENSE_FIELD = "point_defense_q1000"
CRAFT_INTERCEPT_FIELD = "point_defense_craft_intercept_q1000_per_step"
SUIT_ATTRITION_FIELD = "point_defense_suit_attrition_permille"


def load_point_defense_calibration(path: str) -> Dict[str, Any]:
    """Load and validate a point-defence calibration from the repository."""
    resolved = repo_file(path)
    calibration = json.loads(resolved.read_text(encoding="utf-8"))
    if calibration.get("schema") != POINT_DEFENSE_SCHEMA:
        raise AsymmetricScenarioError("unsupported point-defence calibration schema")
    bound = int(calibration["target_profile_bound_q1000"])
    for tier_id, value in sorted(calibration["target_profile_adjust_q1000"].items()):
        if abs(int(value)) > bound:
            raise AsymmetricScenarioError(f"target profile for {tier_id} exceeds the bound {bound}")
    if not 0 <= int(calibration["suit_leg_attrition_permille"]) <= 1000:
        raise AsymmetricScenarioError("suit-leg attrition outside 0..1000")
    calibration["_source"] = {"path": repo_relative(resolved), "sha256": sha256_json(calibration)}
    return calibration


def craft_leg_assumption(spec: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Return the scenario's stated craft-leg rate, or None when it states none."""
    stated = spec.get("craft_leg_assumption")
    if not stated:
        return None
    rate = stated.get("intercept_q1000_per_step")
    if isinstance(rate, bool) or not isinstance(rate, int) or not 0 <= rate <= 1000:
        raise AsymmetricScenarioError("craft_leg_assumption.intercept_q1000_per_step must be an int in 0..1000")
    if not str(stated.get("basis") or "").strip():
        raise AsymmetricScenarioError("craft_leg_assumption needs a stated basis")
    return {"intercept_q1000_per_step": rate, "basis": str(stated["basis"]), "provenance": ASSUMPTION_PROVENANCE}


def _strings(value: Any) -> List[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if isinstance(item, str)]
    return []


def _matching(texts: Sequence[str], terms: Sequence[str]) -> List[str]:
    return [text for text in texts if any(term_matches(text, term) for term in terms)]


def class_presence(record: Mapping[str, Any], certainty: str, calibration: Mapping[str, Any]) -> Dict[str, Any]:
    """Point-defence presence stated by a CANON class record's list fields."""
    if str(certainty).upper() != "CANON":
        return {"status": UNKNOWN, "anchors": [], "source": None}
    anchors: List[str] = []
    for field in calibration["presence_fields"]:
        texts = _matching(_strings(record.get(field)), calibration["presence_terms"])
        anchors.extend(f"{field}: {text}" for text in texts)
    if not anchors:
        return {"status": UNKNOWN, "anchors": [], "source": None}
    return {"status": "PRESENT", "anchors": anchors, "source": "class_record"}


def _fit_presence(
    vessel: Mapping[str, Any], fits: Mapping[str, Mapping[str, Any]], terms: Sequence[str]
) -> Dict[str, Any]:
    fit = fits.get(str(vessel.get("vessel_id") or ""))
    if fit is None:
        return {"status": UNKNOWN, "anchors": [], "source": None}
    texts = [str(a["text"]) for a in fit.get("kit_anchors", []) if str(a.get("certainty")).upper() == "CANON"]
    anchors = _matching(texts, terms)
    if not anchors:
        return {"status": UNKNOWN, "anchors": [], "source": None}
    return {"status": "PRESENT", "anchors": anchors, "source": "vessel_fit"}


def _point_defense_fields(calibration: Mapping[str, Any], craft: Optional[Mapping[str, Any]]) -> Dict[str, int]:
    fields = {
        POINT_DEFENSE_FIELD: int(calibration["present_q1000"]),
        SUIT_ATTRITION_FIELD: int(calibration["suit_leg_attrition_permille"]),
    }
    if craft is not None:
        fields[CRAFT_INTERCEPT_FIELD] = int(craft["intercept_q1000_per_step"])
    return fields


def _point_defense_record(presence: Mapping[str, Any], craft: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    record = {"status": presence["status"], "source": presence["source"], "anchors": list(presence["anchors"])}
    if presence["status"] == "PRESENT":
        record["craft_leg_intercept_q1000_per_step"] = craft["intercept_q1000_per_step"] if craft else UNKNOWN
        record["craft_leg_provenance"] = ASSUMPTION_PROVENANCE if craft else UNKNOWN
    return record


def _apply_one(
    vessel: Dict[str, Any],
    presence: Mapping[str, Any],
    calibration: Mapping[str, Any],
    craft: Optional[Mapping[str, Any]],
) -> Dict[str, Any]:
    tier = str((vessel.get("size_tier") or {}).get("tier") or UNKNOWN)
    profile = int(calibration["target_profile_adjust_q1000"].get(tier, 0))
    physical = dict(vessel["physical"])
    physical[PROFILE_FIELD] = profile
    vessel["provenance"]["target_profile"] = CALIBRATION_PROVENANCE
    if presence["status"] == "PRESENT":
        physical.update(_point_defense_fields(calibration, craft))
        vessel["provenance"]["point_defense"] = PRESENCE_PROVENANCE
    vessel["physical"] = dict(sorted(physical.items()))
    vessel["point_defense"] = _point_defense_record(presence, craft)
    return {
        "ship_id": vessel["ship_id"],
        "size_tier": tier,
        PROFILE_FIELD: profile,
        "point_defense": presence["status"],
    }


def apply_point_defense(
    t0: Mapping[str, Any],
    class_presence_by_side: Mapping[str, Mapping[str, Mapping[str, Any]]],
    fits_by_side: Mapping[str, Mapping[str, Mapping[str, Any]]],
    calibration: Mapping[str, Any],
    craft: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Return a re-hashed copy of a spliced T0 with point defence and target profiles applied."""
    out = json.loads(canonical_json_bytes({k: v for k, v in t0.items() if k != "t0_sha256"}))
    applied: List[Dict[str, Any]] = []
    for vessel in out["vessels"]:
        side_id = str(vessel["side_id"])
        presence = _fit_presence(vessel, fits_by_side.get(side_id, {}), calibration["presence_terms"])
        if presence["status"] == UNKNOWN:
            presence = class_presence_by_side[side_id][str(vessel["canonrec_class_id"])]
        applied.append(_apply_one(vessel, presence, calibration, craft))
    out["run_identity"]["point_defense"] = {
        "version": POINT_DEFENSE_VERSION,
        "calibration": dict(calibration["_source"]),
        "provenance": CALIBRATION_PROVENANCE,
        "craft_leg": dict(craft) if craft else {"intercept_q1000_per_step": UNKNOWN, "provenance": UNKNOWN},
        "ships": applied,
        "point_defense_ship_ids": [item["ship_id"] for item in applied if item["point_defense"] == "PRESENT"],
    }
    out["t0_sha256"] = hashlib.sha256(canonical_json_bytes(out)).hexdigest()
    return out
