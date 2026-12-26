"""Opt-in multiple weapon mounts for asymmetric scenarios (fidelity packet P4).

A scenario may name a weapon-mount calibration. Each ship then gets a
``weapon_mounts`` block in ``physical``: a fire mode and a list of mounts, each
with a weapon kind and an equal share of the ship's firepower. Phase 6 fires
one attempt per mount instead of one blended salvo.

Weapon kinds come only from CANON text: a bound vessel fit's CANON kit anchors,
else the class record's CANON list fields. A mount count comes from the same
text when it states one ("Six primary plasma-lance installations"); otherwise
it is scenario calibration by the ship's P2 size tier, at least one mount per
stated kind. A ship whose canon text names no weapon gets mounts of kind
``UNKNOWN``; no kind is guessed.

A scenario may also state an assumed missile interception rate for
point-defended ships. No source gives one, so it is a ``SCENARIO_ASSUMPTION``
and is otherwise ``UNKNOWN`` (no interception draw). Scenarios without
``weapon_mounts`` are untouched.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from simulation.runtime.canonrec_tactical.resolver import (
    canonical_json_bytes,
    normalize_match_text,
    sha256_json,
    term_matches,
)

from .paths import repo_file, repo_relative
from .scenario_errors import AsymmetricScenarioError

WEAPON_MOUNT_SCHEMA = "aurora://simulation/gumas/weapon_mount_calibration/v0.1"
WEAPON_MOUNT_VERSION = "gumas-weapon-mounts-v0.1"
CALIBRATION_PROVENANCE = "SCENARIO_LOCAL_CALIBRATION"
ASSUMPTION_PROVENANCE = "SCENARIO_ASSUMPTION"
CANON_TEXT_PROVENANCE = "DERIVED_FROM_CANON_TEXT"
UNKNOWN = "UNKNOWN"
MOUNTS_FIELD = "weapon_mounts"
MISSILE_INTERCEPT_FIELD = "point_defense_missile_intercept_q1000"
FIRE_MODES = ("massed", "split")
KINDS = ("directed_energy", "kinetic", "guided")


def load_weapon_mount_calibration(path: str) -> Dict[str, Any]:
    """Load and validate a weapon-mount calibration from the repository."""
    resolved = repo_file(path)
    calibration = json.loads(resolved.read_text(encoding="utf-8"))
    if calibration.get("schema") != WEAPON_MOUNT_SCHEMA:
        raise AsymmetricScenarioError("unsupported weapon-mount calibration schema")
    maximum = int(calibration["max_mounts"])
    for tier_id, count in sorted(calibration["mounts_by_size_tier"].items()):
        if not 1 <= int(count) <= maximum:
            raise AsymmetricScenarioError(f"mount count for {tier_id} outside 1..{maximum}")
    for rule in calibration["weapon_terms"]:
        if not rule["kinds"] or any(kind not in KINDS for kind in rule["kinds"]):
            raise AsymmetricScenarioError(f"weapon term {rule['term']!r} names an unknown kind")
    calibration["_source"] = {"path": repo_relative(resolved), "sha256": sha256_json(calibration)}
    return calibration


def _missile_assumption(stated: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Validate a stated missile interception rate; None when the scenario states none."""
    if not stated:
        return None
    rate = stated.get("intercept_q1000")
    if isinstance(rate, bool) or not isinstance(rate, int) or not 0 <= rate <= 1000:
        raise AsymmetricScenarioError("missile_intercept_assumption.intercept_q1000 must be an int in 0..1000")
    if not str(stated.get("basis") or "").strip():
        raise AsymmetricScenarioError("missile_intercept_assumption needs a stated basis")
    return {"intercept_q1000": rate, "basis": str(stated["basis"]), "provenance": ASSUMPTION_PROVENANCE}


def mount_spec(spec: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate the scenario's fire mode and optional missile interception assumption."""
    fire_mode = str(spec.get("fire_mode") or "massed")
    if fire_mode not in FIRE_MODES:
        raise AsymmetricScenarioError(f"weapon_mounts.fire_mode must be one of {FIRE_MODES}")
    return {"fire_mode": fire_mode, "missile": _missile_assumption(spec.get("missile_intercept_assumption"))}


def _strings(value: Any) -> List[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if isinstance(item, str)]
    return []


def _stated_count(tokens: Sequence[str], calibration: Mapping[str, Any]) -> Optional[int]:
    """The first count word or number in the tokens that lead up to a weapon term."""
    for token in tokens:
        if token.isdigit():
            return int(token)
        if token in calibration["count_words"]:
            return int(calibration["count_words"][token])
    return None


def _term_spans(tokens: Sequence[str], calibration: Mapping[str, Any]) -> List[Tuple[int, int, Sequence[str]]]:
    """Return (start, end, kinds) for each weapon term in the text; a longer term hides those it overlaps."""
    found = []
    for rule in calibration["weapon_terms"]:
        term = normalize_match_text(rule["term"]).split()
        size = len(term)
        found += [(i, i + size, rule["kinds"]) for i in range(len(tokens) - size + 1) if tokens[i:i + size] == term]
    spans: List[Tuple[int, int, Sequence[str]]] = []
    for start, end, kinds in sorted(found, key=lambda span: (span[0] - span[1], span[0])):
        if all(end <= other[0] or start >= other[1] for other in spans):
            spans.append((start, end, kinds))
    return sorted(spans, key=lambda span: span[0])


def _text_weapons(text: str, calibration: Mapping[str, Any]) -> List[Tuple[str, Optional[int], str]]:
    """Return (kind, stated count, text) for every weapon term one text names, in the order stated."""
    if any(term_matches(text, term) for term in calibration["exclude_terms"]):
        return []
    tokens, previous_end = normalize_match_text(text).split(), 0
    out: List[Tuple[str, Optional[int], str]] = []
    for start, end, kinds in _term_spans(tokens, calibration):
        count = _stated_count(tokens[previous_end:start], calibration) if len(kinds) == 1 else None
        out += [(kind, count, text) for kind in kinds]
        previous_end = end
    return out


def read_weapons(texts: Sequence[str], calibration: Mapping[str, Any]) -> Dict[str, Any]:
    """Weapon kinds in first-stated order, each with its largest stated count, and the anchors."""
    kinds: Dict[str, Optional[int]] = {}
    anchors: List[str] = []
    for text in texts:
        found = _text_weapons(text, calibration)
        if found:
            anchors.append(text)
        for kind, count, _ in found:
            previous = kinds.get(kind)
            kinds[kind] = count if previous is None else max(previous, count or 0)
    return {"kinds": kinds, "anchors": anchors}


def class_weapons(record: Mapping[str, Any], certainty: str, calibration: Mapping[str, Any]) -> Dict[str, Any]:
    """Weapons stated by a CANON class record's list fields."""
    if str(certainty).upper() != "CANON":
        return {"kinds": {}, "anchors": [], "source": None}
    texts = [text for field in calibration["weapon_text_fields"] for text in _strings(record.get(field))]
    return {**read_weapons(texts, calibration), "source": "class_record"}


def _fit_weapons(
    vessel: Mapping[str, Any], fits: Mapping[str, Mapping[str, Any]], calibration: Mapping[str, Any]
) -> Dict[str, Any]:
    fit = fits.get(str(vessel.get("vessel_id") or ""))
    if fit is None:
        return {"kinds": {}, "anchors": [], "source": None}
    texts = [str(a["text"]) for a in fit.get("kit_anchors", []) if str(a.get("certainty")).upper() == "CANON"]
    return {**read_weapons(texts, calibration), "source": "vessel_fit"}


def _tier_plan(kinds: Sequence[str], tier_count: int) -> List[Tuple[str, int]]:
    """Spread the size-tier count over the stated kinds, at least one mount each."""
    each, extra = divmod(max(tier_count, len(kinds)), len(kinds))
    return [(kind, each + (1 if index < extra else 0)) for index, kind in enumerate(kinds)]


def _plan_counts(weapons: Mapping[str, Any], tier_count: int) -> Tuple[List[Tuple[str, int]], str]:
    """Return (kind, mounts) pairs and the count provenance."""
    kinds: Mapping[str, Optional[int]] = weapons["kinds"]
    if not kinds:
        return [(UNKNOWN, tier_count)], CALIBRATION_PROVENANCE
    counted = [kind for kind, count in kinds.items() if count]
    if not counted:
        return _tier_plan(list(kinds), tier_count), CALIBRATION_PROVENANCE
    provenance = CANON_TEXT_PROVENANCE if len(counted) == len(kinds) else "MIXED"
    return [(kind, int(count or 1)) for kind, count in kinds.items()], provenance


def _equal_shares(count: int) -> List[int]:
    each, extra = divmod(1000, count)
    return [each + (1 if index < extra else 0) for index in range(count)]


def build_mounts(ship_id: str, weapons: Mapping[str, Any], tier: str, calibration: Mapping[str, Any]) -> Dict[str, Any]:
    """Return the ship's mount list and how its count and kinds were reached."""
    tier_count = int(calibration["mounts_by_size_tier"].get(tier, calibration["mounts_by_size_tier"][UNKNOWN]))
    plan, count_provenance = _plan_counts(weapons, tier_count)
    kinds = [kind for kind, count in plan for _ in range(count)]
    if len(kinds) > int(calibration["max_mounts"]):
        raise AsymmetricScenarioError(f"{ship_id}: {len(kinds)} mounts exceed the calibration maximum")
    shares = _equal_shares(len(kinds))
    mounts = [
        {
            "ordinal": index + 1,
            "mount_id": f"{ship_id}.M{index + 1:02d}",
            "weapon_kind": kind,
            "firepower_share_permille": shares[index],
        }
        for index, kind in enumerate(kinds)
    ]
    return {
        "mounts": mounts,
        "count_provenance": count_provenance,
        "kind_provenance": CANON_TEXT_PROVENANCE if weapons["kinds"] else UNKNOWN,
    }


def _apply_one(
    vessel: Dict[str, Any], weapons: Mapping[str, Any], calibration: Mapping[str, Any], spec: Mapping[str, Any]
) -> Dict[str, Any]:
    tier = str((vessel.get("size_tier") or {}).get("tier") or UNKNOWN)
    built = build_mounts(str(vessel["ship_id"]), weapons, tier, calibration)
    physical = dict(vessel["physical"])
    physical[MOUNTS_FIELD] = {"fire_mode": spec["fire_mode"], "mounts": built["mounts"]}
    point_defended = str((vessel.get("point_defense") or {}).get("status")) == "PRESENT"
    if point_defended and spec["missile"]:
        physical[MISSILE_INTERCEPT_FIELD] = int(spec["missile"]["intercept_q1000"])
    vessel["physical"] = dict(sorted(physical.items()))
    vessel["provenance"]["weapon_mounts"] = built["count_provenance"]
    return {
        "ship_id": vessel["ship_id"],
        "size_tier": tier,
        "mount_count": len(built["mounts"]),
        "weapon_kinds": sorted({m["weapon_kind"] for m in built["mounts"]}),
        "count_provenance": built["count_provenance"],
        "kind_provenance": built["kind_provenance"],
        "weapon_source": weapons.get("source"),
        "anchors": list(weapons["anchors"]),
    }


def apply_weapon_mounts(
    t0: Mapping[str, Any],
    class_weapons_by_side: Mapping[str, Mapping[str, Mapping[str, Any]]],
    fits_by_side: Mapping[str, Mapping[str, Mapping[str, Any]]],
    calibration: Mapping[str, Any],
    spec: Mapping[str, Any],
) -> Dict[str, Any]:
    """Return a re-hashed copy of a spliced T0 with weapon mounts applied to every ship."""
    out = json.loads(canonical_json_bytes({k: v for k, v in t0.items() if k != "t0_sha256"}))
    applied: List[Dict[str, Any]] = []
    for vessel in out["vessels"]:
        side_id = str(vessel["side_id"])
        weapons = _fit_weapons(vessel, fits_by_side.get(side_id, {}), calibration)
        if not weapons["kinds"]:
            weapons = class_weapons_by_side[side_id][str(vessel["canonrec_class_id"])]
        applied.append(_apply_one(vessel, weapons, calibration, spec))
    missile = spec["missile"]
    out["run_identity"]["weapon_mounts"] = {
        "version": WEAPON_MOUNT_VERSION,
        "calibration": dict(calibration["_source"]),
        "provenance": CALIBRATION_PROVENANCE,
        "fire_mode": spec["fire_mode"],
        "missile_intercept": dict(missile) if missile else {"intercept_q1000": UNKNOWN, "provenance": UNKNOWN},
        "ships": applied,
    }
    out["t0_sha256"] = hashlib.sha256(canonical_json_bytes(out)).hexdigest()
    return out
