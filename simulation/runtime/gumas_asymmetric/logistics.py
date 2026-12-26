"""Opt-in resupply, repair and air screen for asymmetric scenarios (fidelity packet P6).

A scenario may name a logistics calibration. Three support functions are then
written into a ship's ``physical`` block, each only where CANON text states it
(a bound vessel fit's CANON kit anchors, else the class record's CANON
``role``, ``key_features`` or ``canonical_capabilities``):

- ``resupply``: the ship refills friendly ships' ammunition and energy from its
  own supply (Reliant: "Fleet resupply"; Sustainer: "fleet replenishment");
- ``repair_drones``: the ship restores armor on friendly ships it can reach
  that were not hit this step (Palisade: "Autonomous repair drones");
- ``air_screen``: embarked fighters or interceptors make friendly ships near
  the ship harder to hit (Palisade: "Carrier for fighters"; Judicator Prime:
  "Tactical interceptors").

Rates and ranges are scenario calibration. Ships without such text get status
UNKNOWN and no field; absence is never asserted. Scenarios without
``logistics`` are untouched.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Mapping, Sequence

from simulation.runtime.canonrec_tactical.resolver import canonical_json_bytes, sha256_json, term_matches

from .paths import repo_file, repo_relative
from .scenario_errors import AsymmetricScenarioError

LOGISTICS_SCHEMA = "aurora://simulation/gumas/logistics_calibration/v0.1"
LOGISTICS_VERSION = "gumas-logistics-v0.1"
CALIBRATION_PROVENANCE = "SCENARIO_LOCAL_CALIBRATION"
PRESENCE_PROVENANCE = "DERIVED_FROM_CANON_TEXT"
UNKNOWN = "UNKNOWN"
FUNCTIONS = ("resupply", "repair_drones", "air_screen")


def _check_function(name: str, spec: Mapping[str, Any]) -> None:
    if not spec.get("terms"):
        raise AsymmetricScenarioError(f"logistics function {name} names no presence terms")
    if int(spec["fields"]["range_m"]) <= 0:
        raise AsymmetricScenarioError(f"logistics function {name} needs a positive range")


def load_logistics_calibration(path: str) -> Dict[str, Any]:
    """Load and validate a logistics calibration from the repository."""
    resolved = repo_file(path)
    calibration = json.loads(resolved.read_text(encoding="utf-8"))
    if calibration.get("schema") != LOGISTICS_SCHEMA:
        raise AsymmetricScenarioError("unsupported logistics calibration schema")
    if sorted(calibration["functions"]) != sorted(FUNCTIONS):
        raise AsymmetricScenarioError(f"logistics calibration must define exactly {FUNCTIONS}")
    for name, spec in sorted(calibration["functions"].items()):
        _check_function(name, spec)
    if not -150 <= int(calibration["functions"]["air_screen"]["fields"]["hit_chance_adjust_q1000"]) <= 0:
        raise AsymmetricScenarioError("air screen hit-chance adjustment must be in -150..0")
    calibration["_source"] = {"path": repo_relative(resolved), "sha256": sha256_json(calibration)}
    return calibration


def _strings(value: Any) -> List[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if isinstance(item, str)]
    return []


def _anchors(texts: Sequence[str], terms: Sequence[str]) -> List[str]:
    return [text for text in texts if any(term_matches(text, term) for term in terms)]


def class_texts(record: Mapping[str, Any], certainty: str, calibration: Mapping[str, Any]) -> List[str]:
    """The CANON class record's texts that may state a support function."""
    if str(certainty).upper() != "CANON":
        return []
    return [text for field in calibration["text_fields"] for text in _strings(record.get(field))]


def _fit_texts(vessel: Mapping[str, Any], fits: Mapping[str, Mapping[str, Any]]) -> List[str]:
    fit = fits.get(str(vessel.get("vessel_id") or ""))
    if fit is None:
        return []
    return [str(a["text"]) for a in fit.get("kit_anchors", []) if str(a.get("certainty")).upper() == "CANON"]


def _presence(texts: Sequence[str], spec: Mapping[str, Any], source: str) -> Dict[str, Any]:
    anchors = _anchors(texts, spec["terms"])
    return {"status": "PRESENT", "anchors": anchors, "source": source} if anchors else {"status": UNKNOWN}


def _function_presence(
    fit_texts: Sequence[str], class_text: Sequence[str], spec: Mapping[str, Any]
) -> Dict[str, Any]:
    """Vessel fit text first, else class text."""
    found = _presence(fit_texts, spec, "vessel_fit")
    return found if found["status"] == "PRESENT" else _presence(class_text, spec, "class_record")


def _apply_one(
    vessel: Dict[str, Any], texts: Mapping[str, Sequence[str]], calibration: Mapping[str, Any]
) -> Dict[str, Any]:
    physical = dict(vessel["physical"])
    record: Dict[str, Any] = {"ship_id": vessel["ship_id"]}
    for name in FUNCTIONS:
        spec = calibration["functions"][name]
        presence = _function_presence(texts["fit"], texts["class"], spec)
        record[name] = presence
        if presence["status"] == "PRESENT":
            physical[name] = dict(spec["fields"])
            vessel["provenance"][name] = PRESENCE_PROVENANCE
    vessel["physical"] = dict(sorted(physical.items()))
    return record


def apply_logistics(
    t0: Mapping[str, Any],
    class_texts_by_side: Mapping[str, Mapping[str, Sequence[str]]],
    fits_by_side: Mapping[str, Mapping[str, Mapping[str, Any]]],
    calibration: Mapping[str, Any],
) -> Dict[str, Any]:
    """Return a re-hashed copy of a spliced T0 with support functions applied where canon states them."""
    out = json.loads(canonical_json_bytes({k: v for k, v in t0.items() if k != "t0_sha256"}))
    applied: List[Dict[str, Any]] = []
    for vessel in out["vessels"]:
        side_id = str(vessel["side_id"])
        texts = {
            "fit": _fit_texts(vessel, fits_by_side.get(side_id, {})),
            "class": class_texts_by_side[side_id][str(vessel["canonrec_class_id"])],
        }
        applied.append(_apply_one(vessel, texts, calibration))
    out["run_identity"]["logistics"] = {
        "version": LOGISTICS_VERSION,
        "calibration": dict(calibration["_source"]),
        "provenance": CALIBRATION_PROVENANCE,
        "ships": applied,
        "ship_ids_by_function": {
            name: [item["ship_id"] for item in applied if item[name]["status"] == "PRESENT"] for name in FUNCTIONS
        },
    }
    out["t0_sha256"] = hashlib.sha256(canonical_json_bytes(out)).hexdigest()
    return out
