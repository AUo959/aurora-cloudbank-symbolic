"""Opt-in size tiers for asymmetric scenarios (fidelity packet P2).

A scenario may name a size-tier calibration. Each ship's hull type is read from
canon (a bound vessel's fit, else the class ``class_hull_type``, else a class
``division`` that is itself a hull-type term) and selects a coarse tier. The
tier multiplies durability capacities only: shield, armor and hull. Per-hit
damage, firepower and every other field stay as the frozen constructor built
them, and mount count and carrier capacity wait for P4 and P5.

A ship with no stated hull type gets tier ``UNKNOWN`` and keeps its values
unchanged; no tier is guessed. Crew complement is never read. The tier table
and multipliers are scenario calibration, never canon. Scenarios without
``size_tiers`` are untouched, so Run 0 and the controls are byte-identical.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from simulation.runtime.canonrec_tactical.resolver import canonical_json_bytes, sha256_json

from .paths import repo_file, repo_relative
from .scenario_errors import AsymmetricScenarioError

SIZE_TIER_SCHEMA = "aurora://simulation/gumas/size_tier_calibration/v0.1"
SIZE_TIER_VERSION = "gumas-size-tier-v0.1"
SIZE_TIER_PROVENANCE = "SCENARIO_LOCAL_CALIBRATION"
UNKNOWN = "UNKNOWN"
CURRENT_FOR_CAPACITY: Mapping[str, str] = {
    "shield_capacity_milliunits": "shield_current_milliunits",
    "armor_integrity_milliunits": "armor_current_milliunits",
    "hull_integrity_milliunits": "hull_current_milliunits",
}


def load_size_calibration(path: str) -> Dict[str, Any]:
    """Load and validate a size-tier calibration from the repository."""
    resolved = repo_file(path)
    calibration = json.loads(resolved.read_text(encoding="utf-8"))
    if calibration.get("schema") != SIZE_TIER_SCHEMA:
        raise AsymmetricScenarioError("unsupported size-tier calibration schema")
    _check_tier_table(calibration)
    calibration["_source"] = {"path": repo_relative(resolved), "sha256": sha256_json(calibration)}
    return calibration


def _check_tier_table(calibration: Mapping[str, Any]) -> None:
    """Refuse a tier table whose hull types overlap or whose fields are not durability capacities."""
    seen: Dict[str, str] = {}
    for tier_id, tier in sorted(calibration["tiers"].items()):
        if int(tier["durability_multiplier_permille"]) <= 0:
            raise AsymmetricScenarioError(f"size tier {tier_id} has a non-positive multiplier")
        for hull_type in tier["hull_types"]:
            if hull_type in seen:
                raise AsymmetricScenarioError(f"hull type {hull_type} is in tiers {seen[hull_type]} and {tier_id}")
            seen[hull_type] = tier_id
    unknown_fields = sorted(set(calibration["scaled_fields"]) - set(CURRENT_FOR_CAPACITY))
    if unknown_fields:
        raise AsymmetricScenarioError(f"size tiers may scale durability capacities only: {unknown_fields}")


def _tier_for(hull_type: Optional[str], calibration: Mapping[str, Any]) -> Tuple[str, int]:
    """Return (tier id, multiplier) for a hull type, or the UNKNOWN tier."""
    for tier_id, tier in sorted(calibration["tiers"].items()):
        if hull_type in tier["hull_types"]:
            return tier_id, int(tier["durability_multiplier_permille"])
    return UNKNOWN, int(calibration["unknown_tier"]["durability_multiplier_permille"])


def _vessel_hull_type(vessel: Mapping[str, Any], fits: Mapping[str, Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Hull type from a bound vessel's CANON fit, when it states one."""
    fit = fits.get(str(vessel.get("vessel_id") or ""))
    hull_type = (fit or {}).get("identity", {}).get("class_hull_type")
    if not hull_type:
        return None
    return {"hull_type": str(hull_type), "source_field": "vessel.class_hull_type", "certainty": "CANON"}


def class_hull_type(record: Mapping[str, Any], certainty: str, calibration: Mapping[str, Any]) -> Dict[str, Any]:
    """Hull type from a class record: class_hull_type, else a division that names a hull type."""
    hull_types = {ht for tier in calibration["tiers"].values() for ht in tier["hull_types"]}
    stated = str(record.get("class_hull_type") or "")
    if stated:
        return {"hull_type": stated, "source_field": "class.class_hull_type", "certainty": certainty}
    division = str(record.get("division") or "")
    if division in hull_types:
        return {"hull_type": division, "source_field": "class.division", "certainty": certainty}
    return {"hull_type": None, "source_field": None, "certainty": UNKNOWN, "unstated_division": division or None}


def _scale(physical: Dict[str, int], fields: Sequence[str], multiplier: int) -> Dict[str, Dict[str, int]]:
    """Scale each capacity, reset its current value to full, and return before/after."""
    changes: Dict[str, Dict[str, int]] = {}
    for field in fields:
        before = int(physical[field])
        after = _round_half_even(before * multiplier, 1000)
        physical[field] = after
        physical[CURRENT_FOR_CAPACITY[field]] = after
        changes[field] = {"before": before, "after": after}
    return changes


def _round_half_even(numerator: int, denominator: int) -> int:
    quotient, remainder = divmod(numerator, denominator)
    doubled = remainder * 2
    if doubled > denominator or (doubled == denominator and quotient % 2 == 1):
        return quotient + 1
    return quotient


def _apply_one(vessel: Dict[str, Any], hull: Mapping[str, Any], calibration: Mapping[str, Any]) -> Dict[str, Any]:
    """Apply one ship's tier and return its record for the run identity."""
    tier_id, multiplier = _tier_for(hull.get("hull_type"), calibration)
    changes = _scale(vessel["physical"], calibration["scaled_fields"], multiplier)
    vessel["physical"] = dict(sorted(vessel["physical"].items()))
    vessel["size_tier"] = {
        "tier": tier_id,
        "durability_multiplier_permille": multiplier,
        "hull_type": hull.get("hull_type"),
        "hull_type_source_field": hull.get("source_field"),
        "hull_type_certainty": hull.get("certainty"),
    }
    vessel["provenance"]["size_tier"] = SIZE_TIER_PROVENANCE
    return {"ship_id": vessel["ship_id"], **vessel["size_tier"], "changes": changes}


def apply_size_tiers(
    t0: Mapping[str, Any],
    class_hulls: Mapping[str, Mapping[str, Mapping[str, Any]]],
    fits_by_side: Mapping[str, Mapping[str, Mapping[str, Any]]],
    calibration: Mapping[str, Any],
) -> Dict[str, Any]:
    """Return a re-hashed copy of a spliced T0 with size tiers applied to every ship."""
    out = json.loads(canonical_json_bytes({k: v for k, v in t0.items() if k != "t0_sha256"}))
    applied: List[Dict[str, Any]] = []
    for vessel in out["vessels"]:
        side_id = str(vessel["side_id"])
        hull = _vessel_hull_type(vessel, fits_by_side.get(side_id, {}))
        hull = hull or class_hulls[side_id][str(vessel["canonrec_class_id"])]
        applied.append(_apply_one(vessel, hull, calibration))
    out["run_identity"]["size_tiers"] = {
        "version": SIZE_TIER_VERSION,
        "calibration": dict(calibration["_source"]),
        "provenance": SIZE_TIER_PROVENANCE,
        "ships": applied,
        "unknown_ship_ids": [item["ship_id"] for item in applied if item["tier"] == UNKNOWN],
    }
    out["t0_sha256"] = hashlib.sha256(canonical_json_bytes(out)).hexdigest()
    return out
