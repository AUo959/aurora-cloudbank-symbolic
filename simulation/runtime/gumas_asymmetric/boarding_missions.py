"""Opt-in embarked forces and boarding missions for asymmetric scenarios (fidelity packet P5).

A scenario may name a boarding-mission calibration and state, per side, which
hulls carry how many 12-person Sentinel detachments. No source gives a Sentinel
wing's strength (Judicator Functional Architecture 8.2: it "must not be
inferred from facility capacity"), so every stated count is a
``SCENARIO_ASSUMPTION`` with a required basis and there is no default. A side
with no stated strength commits no missions, and the run records that.

Each carrying ship gets ``embarked_detachments`` and the mission parameters in
``physical``, plus ``recovery_lattice`` where CANON text states one. Phase 6
then runs the P5 mission lifecycle instead of the single launch. Scenarios
without ``boarding_missions`` are untouched.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Mapping, Optional, Sequence

from simulation.runtime.canonrec_tactical.resolver import canonical_json_bytes, sha256_json, term_matches

from .paths import repo_file, repo_relative
from .scenario_errors import AsymmetricScenarioError
from .vessel_fits import _bound_vessel

BOARDING_MISSION_SCHEMA = "aurora://simulation/gumas/boarding_mission_calibration/v0.1"
BOARDING_MISSION_VERSION = "gumas-boarding-missions-v0.1"
CALIBRATION_PROVENANCE = "SCENARIO_LOCAL_CALIBRATION"
ASSUMPTION_PROVENANCE = "SCENARIO_ASSUMPTION"
UNKNOWN = "UNKNOWN"
EMBARKED_FIELD = "embarked_detachments"
PARAMETERS_FIELD = "boarding_mission"
LATTICE_FIELD = "recovery_lattice"
PARAMETER_KEYS = (
    "detachments_per_mission",
    "reserve_floor_detachments",
    "party_strength_q1000_by_detachments",
    "suppress_limit_steps",
    "survival_window_steps",
    "shield_regen_q1000_per_step",
    "recover_steps",
    "recover_steps_with_lattice",
    "loss_permille_secured",
    "loss_permille_failed_assault",
    "insertion_closing_speed_um_s",
    "gun_rate_window_steps",
)
ASSUMABLE_KEYS = ("insertion_closing_speed_um_s",)


def _bad_q1000(value: Any) -> bool:
    return not 0 <= int(value) <= 1000


def _check_parameters(parameters: Mapping[str, Any]) -> None:
    missing = sorted(set(PARAMETER_KEYS) - set(parameters))
    if missing:
        raise AsymmetricScenarioError(f"boarding-mission calibration lacks {missing}")
    strengths = list(parameters["party_strength_q1000_by_detachments"])
    losses = [parameters["loss_permille_secured"], parameters["loss_permille_failed_assault"]]
    if not strengths or any(_bad_q1000(value) for value in strengths + losses):
        raise AsymmetricScenarioError("party strengths and loss rates must be q1000 values")
    if int(parameters["detachments_per_mission"]) < 1:
        raise AsymmetricScenarioError("detachments_per_mission must be at least 1")
    if not _positive_int(parameters["gun_rate_window_steps"]):
        raise AsymmetricScenarioError("gun_rate_window_steps must be a positive int")


def load_boarding_mission_calibration(path: str) -> Dict[str, Any]:
    """Load and validate a boarding-mission calibration from the repository."""
    resolved = repo_file(path)
    calibration = json.loads(resolved.read_text(encoding="utf-8"))
    if calibration.get("schema") != BOARDING_MISSION_SCHEMA:
        raise AsymmetricScenarioError("unsupported boarding-mission calibration schema")
    _check_parameters(calibration["parameters"])
    calibration["_source"] = {"path": repo_relative(resolved), "sha256": sha256_json(calibration)}
    return calibration


def _check_entry(side_id: str, entry: Mapping[str, Any]) -> Dict[str, Any]:
    count = entry.get("detachments")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise AsymmetricScenarioError(f"{side_id}: embarked detachments must be a positive int")
    if not str(entry.get("basis") or "").strip():
        raise AsymmetricScenarioError(f"{side_id}: embarked detachments need a stated basis")
    return {
        "class_id": str(entry["class_id"]),
        "instance": int(entry["instance"]),
        "detachments": count,
        "basis": str(entry["basis"]),
    }


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def mission_assumptions(spec: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate scenario-stated overrides of assumable mission parameters; each needs a basis."""
    stated = spec.get("assumptions") or {}
    unknown = sorted(set(stated) - set(ASSUMABLE_KEYS) - {"basis"})
    if unknown:
        raise AsymmetricScenarioError(f"boarding-mission assumptions may set only {ASSUMABLE_KEYS}: {unknown}")
    values = {key: stated[key] for key in ASSUMABLE_KEYS if key in stated}
    return _checked_assumptions(values, stated.get("basis")) if values else {}


def _checked_assumptions(values: Mapping[str, Any], basis: Any) -> Dict[str, Any]:
    if not str(basis or "").strip():
        raise AsymmetricScenarioError("boarding-mission assumptions need a stated basis")
    if not all(_positive_int(value) for value in values.values()):
        raise AsymmetricScenarioError("boarding-mission assumptions must be positive ints")
    return {"values": dict(values), "basis": str(basis), "provenance": ASSUMPTION_PROVENANCE}


def embarked_forces(spec: Mapping[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Validate the scenario's per-side embarked forces."""
    forces = spec.get("embarked_forces") or {}
    return {side: [_check_entry(side, entry) for entry in entries] for side, entries in sorted(forces.items())}


def lattice_stated(texts: Sequence[str], terms: Sequence[str]) -> bool:
    """True when CANON text states a recovery lattice."""
    return any(term_matches(text, term) for text in texts for term in terms)


def class_lattice(record: Mapping[str, Any], certainty: str, calibration: Mapping[str, Any]) -> bool:
    """A CANON class record's list fields state a recovery lattice."""
    if str(certainty).upper() != "CANON":
        return False
    texts = [
        str(item)
        for field in calibration["lattice_fields"]
        for item in (record.get(field) or [])
        if isinstance(item, str)
    ]
    return lattice_stated(texts, calibration["lattice_terms"])


def _fit_lattice(vessel: Mapping[str, Any], fits: Mapping[str, Mapping[str, Any]], terms: Sequence[str]) -> bool:
    fit = fits.get(str(vessel.get("vessel_id") or ""))
    if fit is None:
        return False
    texts = [str(a["text"]) for a in fit.get("kit_anchors", []) if str(a.get("certainty")).upper() == "CANON"]
    return lattice_stated(texts, terms)


def _embark(
    vessel: Dict[str, Any], entry: Mapping[str, Any], lattice: bool, parameters: Mapping[str, Any]
) -> Dict[str, Any]:
    physical = dict(vessel["physical"])
    physical[EMBARKED_FIELD] = int(entry["detachments"])
    physical[PARAMETERS_FIELD] = dict(parameters)
    if lattice:
        physical[LATTICE_FIELD] = 1
    vessel["physical"] = dict(sorted(physical.items()))
    vessel["provenance"]["embarked_detachments"] = ASSUMPTION_PROVENANCE
    return {
        "ship_id": vessel["ship_id"],
        "detachments": int(entry["detachments"]),
        "basis": entry["basis"],
        "recovery_lattice": "CANON_TEXT" if lattice else UNKNOWN,
    }


def _embark_side(
    vessels: Sequence[Dict[str, Any]],
    side_id: str,
    entries: Sequence[Mapping[str, Any]],
    context: Mapping[str, Any],
    parameters: Mapping[str, Any],
) -> List[Dict[str, Any]]:
    """Embark one side's stated forces; refuse a hull named twice."""
    own = [v for v in vessels if str(v["side_id"]) == side_id]
    records = []
    for entry in entries:
        vessel = _bound_vessel(own, entry["class_id"], entry["instance"])
        if EMBARKED_FIELD in vessel["physical"]:
            raise AsymmetricScenarioError(f"{side_id}: {vessel['ship_id']} given embarked forces twice")
        lattice = _fit_lattice(vessel, context["fits"].get(side_id, {}), context["terms"])
        lattice = lattice or context["lattice"][side_id].get(str(vessel["canonrec_class_id"]), False)
        records.append(_embark(vessel, entry, lattice, parameters))
    return records


def _run_record(
    calibration: Mapping[str, Any], carriers: List[Dict[str, Any]], assumptions: Mapping[str, Any], unstated: List[str]
) -> Dict[str, Any]:
    return {
        "version": BOARDING_MISSION_VERSION,
        "calibration": dict(calibration["_source"]),
        "provenance": CALIBRATION_PROVENANCE,
        "carriers": carriers,
        "assumptions": dict(assumptions),
        "sides_without_stated_strength": unstated,
    }


def apply_boarding_missions(
    t0: Mapping[str, Any],
    class_lattice_by_side: Mapping[str, Mapping[str, bool]],
    fits_by_side: Mapping[str, Mapping[str, Mapping[str, Any]]],
    calibration: Mapping[str, Any],
    forces: Mapping[str, Sequence[Mapping[str, Any]]],
    assumptions: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Return a re-hashed copy of a spliced T0 with embarked forces and mission parameters."""
    out = json.loads(canonical_json_bytes({k: v for k, v in t0.items() if k != "t0_sha256"}))
    stated = dict(assumptions or {})
    parameters = {**calibration["parameters"], **stated.get("values", {})}
    sides = sorted({str(v["side_id"]) for v in out["vessels"]})
    context = {"lattice": class_lattice_by_side, "fits": fits_by_side, "terms": calibration["lattice_terms"]}
    carriers: List[Dict[str, Any]] = []
    for side_id in sides:
        carriers.extend(_embark_side(out["vessels"], side_id, forces.get(side_id, []), context, parameters))
    unstated = [side_id for side_id in sides if not forces.get(side_id)]
    out["run_identity"]["boarding_missions"] = _run_record(calibration, carriers, stated, unstated)
    out["t0_sha256"] = hashlib.sha256(canonical_json_bytes(out)).hexdigest()
    return out
