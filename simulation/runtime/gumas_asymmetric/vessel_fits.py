"""Opt-in named-vessel fits for asymmetric scenarios (resolver ``vessel_fit``).

A side spec may carry ``vessel_bindings``: each names a baseline class token,
a 1-based roster instance and a CanonRec vessel record. The side's T0 is still
built by the frozen constructor from class resolutions; afterwards each bound
hull is re-calibrated from its vessel fit with the same physical equations, so
an unbound hull, and every class-only scenario, is byte-identical to before.

Fail-closed rules: unknown class tokens, out-of-range or repeated instances,
and one named vessel placed on more than one side are refused. Class, faction
and certainty checks are the resolver's.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

from simulation.runtime.gumas_physical_t0.constructor import _calibrate_physical

from .scenario_errors import AsymmetricScenarioError

VESSEL_SOURCE_KIND = "vessel"


def side_bindings(spec: Mapping[str, Any]) -> List[Dict[str, Any]]:
    return [dict(item) for item in spec.get("vessel_bindings", []) or []]


def pin_vessel_sources(source_set: Dict[str, Any], sides: Mapping[str, Any]) -> None:
    """Add every bound vessel record to the pinned source set, once."""
    pinned = {entry["path"] for entry in source_set["sources"]}
    for side_id in sorted(sides):
        for binding in side_bindings(sides[side_id]):
            path = str(binding["source_path"])
            if path in pinned:
                continue
            entry = {"kind": VESSEL_SOURCE_KIND, "path": path, "id": str(binding["vessel_id"])}
            source_set["sources"].append(entry)
            pinned.add(path)


def check_unique_placement(sides: Mapping[str, Any]) -> None:
    """A named vessel exists once: refuse placing it on two sides or twice on one."""
    seen: Dict[str, str] = {}
    for side_id in sorted(sides):
        slots = set()
        for binding in side_bindings(sides[side_id]):
            vessel_id = str(binding["vessel_id"])
            if vessel_id in seen:
                raise AsymmetricScenarioError(
                    f"named vessel {vessel_id} placed more than once ({seen[vessel_id]}, {side_id})"
                )
            seen[vessel_id] = side_id
            slot = (str(binding["class_id"]), int(binding["instance"]))
            if slot in slots:
                raise AsymmetricScenarioError(f"{side_id}: roster instance {slot} bound twice")
            slots.add(slot)


def resolver_bindings(spec: Mapping[str, Any], mapping: Mapping[str, str]) -> List[Dict[str, str]]:
    """Translate baseline class tokens to CanonRec class ids for the resolver."""
    out: List[Dict[str, str]] = []
    for binding in side_bindings(spec):
        token = str(binding["class_id"])
        if token not in mapping:
            raise AsymmetricScenarioError(f"vessel binding names a class outside the side roster: {token}")
        out.append({"vessel_id": str(binding["vessel_id"]), "class_id": str(mapping[token])})
    return out


def _bound_vessel(own: Sequence[Dict[str, Any]], token: str, instance: int) -> Dict[str, Any]:
    hulls = sorted((v for v in own if v["baseline_class_id"] == token), key=lambda v: v["ship_id"])
    if not 1 <= instance <= len(hulls):
        raise AsymmetricScenarioError(f"vessel binding instance {instance} outside 1..{len(hulls)} for {token}")
    return hulls[instance - 1]


def _refit(vessel: Dict[str, Any], fit: Mapping[str, Any], calibration: Mapping[str, Any]) -> None:
    physical, direct = _calibrate_physical(fit["capability_vector"]["values"], calibration)
    for current, capacity in (
        ("shield_current_milliunits", "shield_capacity_milliunits"),
        ("armor_current_milliunits", "armor_integrity_milliunits"),
        ("hull_current_milliunits", "hull_integrity_milliunits"),
    ):
        physical[current] = physical[capacity]
    vessel["physical"] = dict(sorted(physical.items()))
    vessel["capability_q1000"] = dict(sorted(direct.items()))
    vessel["vessel_id"] = str(fit["vessel_id"])
    vessel["vessel_name"] = fit["identity"]["name"]
    vessel["provenance"]["identity"] = str(fit["identity_provenance"])
    vessel["provenance"]["capability_vector"] = str(fit["capability_vector"]["provenance"])
    vessel["provenance"]["canonrec_vessel_fit_sha256"] = str(fit["resolution_sha256"])


def apply_vessel_fits(
    own: Sequence[Dict[str, Any]],
    spec: Mapping[str, Any],
    manifest: Mapping[str, Any],
    calibration: Mapping[str, Any],
) -> List[Dict[str, str]]:
    """Re-calibrate each bound hull from its fit; return the binding record."""
    fits = {str(fit["vessel_id"]): fit for fit in manifest.get("vessel_fits", [])}
    applied: List[Dict[str, str]] = []
    for binding in side_bindings(spec):
        vessel = _bound_vessel(own, str(binding["class_id"]), int(binding["instance"]))
        fit = fits[str(binding["vessel_id"])]
        _refit(vessel, fit, calibration)
        applied.append(
            {"ship_id": vessel["ship_id"], "vessel_id": fit["vessel_id"], "fit_sha256": fit["resolution_sha256"]}
        )
    return sorted(applied, key=lambda item: item["ship_id"])
