"""Resolve an asymmetric two-side battle: per-side authority, fleet and doctrine.

The frozen Phase-3 T0 constructor builds both sides from one composition and
one manifest, and asserts material symmetry. It is a frozen input source, so
it is not changed here. Instead each side's T0 is built with the unchanged
constructor from that side's own composition and manifest (a symmetric T0 per
side), and the two halves are spliced: every vessel of side S comes from the
T0 built for side S. Formation slots and attitudes depend only on the side and
the frozen centroids, so the splice is geometrically identical to building each
side alone. The spliced snapshot is re-hashed and labelled asymmetric.

When both sides share the control composition and authority, the spliced
vessels are identical to the control T0's vessels (tested).
"""

from __future__ import annotations

import collections
import copy
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Mapping

from simulation.runtime.canonrec_tactical.resolver import canonical_json_bytes, sha256_json
from simulation.runtime.gumas_battle_controls.inputs import control_documents
from simulation.runtime.gumas_battle_orchestrator import authority_doctrine_binding, initialize_run_context
from simulation.runtime.gumas_movement_geometry.kernel import initialize_motion_state
from simulation.runtime.gumas_physical_t0.constructor import construct_t0_state

from .doctrine import (
    load_doctrine_record,
    non_evidence_reasons,
    record_doctrine_binding,
    standing_guidance_values,
)
from .overlay import DRAFT_CERTAINTY, DraftOverlayResolver
from .paths import repo_file
from .scenario_errors import AsymmetricScenarioError
from .boarding_missions import (
    apply_boarding_missions,
    class_lattice,
    embarked_forces,
    load_boarding_mission_calibration,
    mission_assumptions,
)
from .logistics import apply_logistics, class_texts, load_logistics_calibration
from .propellant import apply_propellant
from .point_defense import apply_point_defense, class_presence, craft_leg_assumption, load_point_defense_calibration
from .size_tiers import apply_size_tiers, class_hull_type, load_size_calibration
from .weapon_mounts import apply_weapon_mounts, class_weapons, load_weapon_mount_calibration, mount_spec
from .vessel_fits import apply_vessel_fits, check_unique_placement, pin_vessel_sources, resolver_bindings

SCENARIO_SCHEMA = "aurora://simulation/gumas/asymmetric_scenario/v0.1"
ASYMMETRIC_VERSION = "0.1.0"
MODE_EXPLORATORY = "exploratory"
MODE_EVIDENCE = "evidence"
DOCTRINE_SOURCES = ("derived", "record")


@dataclass(frozen=True)
class AsymmetricInputs:
    scenario: dict[str, Any]
    mode: str
    baseline: dict[str, Any]
    manifests_by_side: dict[str, dict[str, Any]]
    t0: dict[str, Any]
    initial_state: dict[str, Any]
    run_context: dict[str, Any]
    doctrine_by_side: dict[str, dict[str, Any]]
    non_evidence_reasons: List[str] = field(default_factory=list)

    @property
    def evidence_grade(self) -> bool:
        return not self.non_evidence_reasons


def load_scenario(path: str | Path) -> dict[str, Any]:
    scenario = json.loads(repo_file(path).read_text(encoding="utf-8"))
    if scenario.get("schema") != SCENARIO_SCHEMA:
        raise AsymmetricScenarioError("unsupported asymmetric scenario schema")
    return scenario


def _side_roster(
    spec: Mapping[str, Any], baseline: Mapping[str, Any], calibration: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Return (baseline-style composition, baseline->CanonRec class map) for one side."""
    if spec["composition"] == "control":
        composition = copy.deepcopy(baseline["fleet_template"]["composition"])
        mapping = dict(calibration["identity_mapping"]["baseline_class_to_canonrec"])
        return composition, mapping
    composition: list[dict[str, Any]] = []
    mapping: dict[str, str] = {}
    for item in spec["composition"]:
        class_id = str(item["class_id"])
        if class_id in mapping:
            raise AsymmetricScenarioError(f"duplicate baseline class in side composition: {class_id}")
        mapping[class_id] = str(item["canonrec_class_id"])
        composition.append({key: item[key] for key in ("class_id", "class_name", "count", "role")})
    return composition, mapping


def _draft_resolutions(manifest: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {
        str(entry["class_id"]): entry["resolved"]
        for entry in manifest.get("roster", [])
        if entry["resolved"].get("canonical_status") == DRAFT_CERTAINTY
    }


def _own_vessels(side_id: str, snapshot: Mapping[str, Any], manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Copy one side's vessels, relabelling DRAFT hulls with their overlay provenance.

    The frozen constructor stamps every vessel CANON_DIRECT / DERIVED_FROM_CANON;
    a DRAFT class must not leave the splice carrying that claim.
    """
    drafts = _draft_resolutions(manifest)
    own = [copy.deepcopy(v) for v in snapshot["vessels"] if v["side_id"] == side_id]
    if not own:
        raise AsymmetricScenarioError(f"side T0 has no vessels for {side_id}")
    for vessel in own:
        resolved = drafts.get(str(vessel["canonrec_class_id"]))
        if resolved is not None:
            vessel["provenance"]["identity"] = str(resolved["identity_provenance"])
            vessel["provenance"]["capability_vector"] = str(resolved["capability_vector"]["provenance"])
    return own


def _label_asymmetric(
    base: dict[str, Any],
    side_t0: Mapping[str, Mapping[str, Any]],
    manifests: Mapping[str, Mapping[str, Any]],
) -> None:
    """Record per-side identities and replace the symmetry block of a spliced T0."""
    side_ids = sorted(side_t0)
    by_side = {side_id: str(manifests[side_id]["manifest_sha256"]) for side_id in side_ids}
    base["run_identity"].update(
        {
            "resolved_manifest_sha256": sha256_json(by_side),
            "resolved_manifest_sha256_by_side": by_side,
            "source_t0_sha256_by_side": {side_id: str(side_t0[side_id]["t0_sha256"]) for side_id in side_ids},
            "asymmetric_splice_version": ASYMMETRIC_VERSION,
        }
    )
    per_side = collections.Counter(v["side_id"] for v in base["vessels"])
    base["symmetry"] = {
        "material_symmetry_verified": False,
        "asymmetric_sides": True,
        "per_side_t0_constructed_by_frozen_constructor": True,
        "vessels_per_side": {side_id: per_side[side_id] for side_id in side_ids},
        "total_vessels": len(base["vessels"]),
    }


def _fitted_vessels(
    side_id: str,
    side_t0: Mapping[str, Mapping[str, Any]],
    manifests: Mapping[str, Mapping[str, Any]],
    fit_context: tuple[Mapping[str, Any], Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """One side's spliced vessels, with any named-vessel fits applied."""
    sides, calibration = fit_context
    own = _own_vessels(side_id, side_t0[side_id], manifests[side_id])
    applied = apply_vessel_fits(own, sides[side_id], manifests[side_id], calibration)
    return own, applied


def _splice_t0(
    side_t0: Mapping[str, Mapping[str, Any]],
    manifests: Mapping[str, Mapping[str, Any]],
    fit_context: tuple[Mapping[str, Any], Mapping[str, Any]],
) -> dict[str, Any]:
    side_ids = sorted(side_t0)
    base = copy.deepcopy(side_t0[side_ids[0]])
    base.pop("t0_sha256", None)
    spliced: list[dict[str, Any]] = []
    fits_by_side: dict[str, list[dict[str, str]]] = {}
    for side_id in side_ids:
        own, applied = _fitted_vessels(side_id, side_t0, manifests, fit_context)
        spliced.extend(own)
        if applied:
            fits_by_side[side_id] = applied
    vessels = sorted(spliced, key=lambda item: item["ship_id"])
    if len({v["ship_id"] for v in vessels}) != len(vessels):
        raise AsymmetricScenarioError("duplicate ship ids after splice")
    base["vessels"] = vessels
    base["fleets"] = {side_id: copy.deepcopy(side_t0[side_id]["fleets"][side_id]) for side_id in side_ids}
    _label_asymmetric(base, side_t0, manifests)
    if fits_by_side:
        base["run_identity"]["vessel_fits_by_side"] = fits_by_side
    base["t0_sha256"] = hashlib.sha256(canonical_json_bytes(base)).hexdigest()
    return base


def _apply_scenario_size_tiers(
    t0: dict[str, Any],
    scenario: Mapping[str, Any],
    resolver: DraftOverlayResolver,
    manifests: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Apply the scenario's opt-in size tiers (P2); return the T0 unchanged without them."""
    spec = scenario.get("size_tiers")
    if not spec:
        return t0
    calibration = load_size_calibration(str(spec["calibration"]))
    class_hulls: dict[str, dict[str, dict[str, Any]]] = {}
    fits_by_side: dict[str, dict[str, Mapping[str, Any]]] = {}
    for side_id, manifest in sorted(manifests.items()):
        class_hulls[side_id] = {
            str(entry["class_id"]): class_hull_type(*resolver.class_record(str(entry["class_id"])), calibration)
            for entry in manifest.get("roster", [])
        }
        fits_by_side[side_id] = {str(fit["vessel_id"]): fit for fit in manifest.get("vessel_fits", [])}
    return apply_size_tiers(t0, class_hulls, fits_by_side, calibration)


def _apply_scenario_point_defense(
    t0: dict[str, Any],
    scenario: Mapping[str, Any],
    resolver: DraftOverlayResolver,
    manifests: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Apply the scenario's opt-in point defence and target profiles (P3); return the T0 unchanged without them."""
    spec = scenario.get("point_defense")
    if not spec:
        return t0
    calibration = load_point_defense_calibration(str(spec["calibration"]))
    presence: dict[str, dict[str, dict[str, Any]]] = {}
    fits_by_side: dict[str, dict[str, Mapping[str, Any]]] = {}
    for side_id, manifest in sorted(manifests.items()):
        presence[side_id] = {
            str(entry["class_id"]): class_presence(*resolver.class_record(str(entry["class_id"])), calibration)
            for entry in manifest.get("roster", [])
        }
        fits_by_side[side_id] = {str(fit["vessel_id"]): fit for fit in manifest.get("vessel_fits", [])}
    return apply_point_defense(t0, presence, fits_by_side, calibration, craft_leg_assumption(spec))


def _apply_scenario_weapon_mounts(
    t0: dict[str, Any],
    scenario: Mapping[str, Any],
    resolver: DraftOverlayResolver,
    manifests: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Apply the scenario's opt-in weapon mounts (P4); return the T0 unchanged without them."""
    spec = scenario.get("weapon_mounts")
    if not spec:
        return t0
    calibration = load_weapon_mount_calibration(str(spec["calibration"]))
    weapons: dict[str, dict[str, dict[str, Any]]] = {}
    fits_by_side: dict[str, dict[str, Mapping[str, Any]]] = {}
    for side_id, manifest in sorted(manifests.items()):
        weapons[side_id] = {
            str(entry["class_id"]): class_weapons(*resolver.class_record(str(entry["class_id"])), calibration)
            for entry in manifest.get("roster", [])
        }
        fits_by_side[side_id] = {str(fit["vessel_id"]): fit for fit in manifest.get("vessel_fits", [])}
    return apply_weapon_mounts(t0, weapons, fits_by_side, calibration, mount_spec(spec))


def _apply_scenario_boarding_missions(
    t0: dict[str, Any],
    scenario: Mapping[str, Any],
    resolver: DraftOverlayResolver,
    manifests: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Apply the scenario's opt-in embarked forces and mission parameters (P5); return the T0 unchanged without them."""
    spec = scenario.get("boarding_missions")
    if not spec:
        return t0
    calibration = load_boarding_mission_calibration(str(spec["calibration"]))
    lattice: dict[str, dict[str, bool]] = {}
    fits_by_side: dict[str, dict[str, Mapping[str, Any]]] = {}
    for side_id, manifest in sorted(manifests.items()):
        lattice[side_id] = {
            str(entry["class_id"]): class_lattice(*resolver.class_record(str(entry["class_id"])), calibration)
            for entry in manifest.get("roster", [])
        }
        fits_by_side[side_id] = {str(fit["vessel_id"]): fit for fit in manifest.get("vessel_fits", [])}
    return apply_boarding_missions(
        t0, lattice, fits_by_side, calibration, embarked_forces(spec), mission_assumptions(spec)
    )


def _apply_scenario_logistics(
    t0: dict[str, Any],
    scenario: Mapping[str, Any],
    resolver: DraftOverlayResolver,
    manifests: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Apply the scenario's opt-in resupply, repair and air screen (P6); return the T0 unchanged without them."""
    spec = scenario.get("logistics")
    if not spec:
        return t0
    calibration = load_logistics_calibration(str(spec["calibration"]))
    texts: dict[str, dict[str, list[str]]] = {}
    fits_by_side: dict[str, dict[str, Mapping[str, Any]]] = {}
    for side_id, manifest in sorted(manifests.items()):
        texts[side_id] = {
            str(entry["class_id"]): class_texts(*resolver.class_record(str(entry["class_id"])), calibration)
            for entry in manifest.get("roster", [])
        }
        fits_by_side[side_id] = {str(fit["vessel_id"]): fit for fit in manifest.get("vessel_fits", [])}
    return apply_logistics(t0, texts, fits_by_side, calibration)


def _apply_scenario_propellant(t0: dict[str, Any], scenario: Mapping[str, Any]) -> dict[str, Any]:
    """Apply the scenario's stated delta-v budgets; return the T0 unchanged without them."""
    spec = scenario.get("propellant")
    return apply_propellant(t0, spec) if spec else t0


def _pin_side_authorities(source_set: dict[str, Any], sides: Mapping[str, Any]) -> None:
    """Add each side's authority record to the pinned source set when it is not already there."""
    pinned_paths = {entry["path"] for entry in source_set["sources"]}
    for side_id in sorted(sides):
        extra = sides[side_id].get("authority_source")
        if extra and extra["path"] not in pinned_paths:
            source_set["sources"].append(dict(extra))
            pinned_paths.add(extra["path"])


def _resolve_side(
    resolver: DraftOverlayResolver,
    spec: Mapping[str, Any],
    baseline: Mapping[str, Any],
    calibration: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve one side's manifest and build its T0 with the frozen constructor."""
    composition, mapping = _side_roster(spec, baseline, calibration)
    roster = [{"class_id": mapping[item["class_id"]], "count": int(item["count"])} for item in composition]
    manifest = resolver.resolve_roster(str(spec["authority_id"]), roster, resolver_bindings(spec, mapping))
    side_baseline = copy.deepcopy(dict(baseline))
    side_baseline["fleet_template"]["composition"] = composition
    side_calibration = copy.deepcopy(dict(calibration))
    side_calibration["identity_mapping"]["organization_id"] = str(spec["authority_id"])
    side_calibration["identity_mapping"]["baseline_class_to_canonrec"] = mapping
    side_calibration["authority_boundary"]["control_manifest_sha256"] = manifest["manifest_sha256"]
    return manifest, construct_t0_state(side_baseline, side_calibration, manifest)


def _side_doctrine(
    side_id: str, doctrine_spec: Mapping[str, Any], source: str, manifest: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """Return (Phase-9 binding, run metadata, non-evidence reasons) for one side."""
    if source not in DOCTRINE_SOURCES:
        raise AsymmetricScenarioError(f"unknown doctrine source for {side_id}: {source}")
    if source == "derived":
        binding = authority_doctrine_binding(manifest)
        meta: dict[str, Any] = {"source": "derived", "provenance": "DERIVED_FROM_CANON"}
        reasons: list[str] = []
    else:
        loaded = load_doctrine_record(doctrine_spec["path"])
        record = loaded["record"]
        binding = record_doctrine_binding(record, manifest)
        reasons = [f"{side_id}: {reason}" for reason in non_evidence_reasons(record)]
        meta = {
            "source": "record",
            "record_id": record["record_id"],
            "record_source": loaded["source"],
            "certainty": record["certainty"],
            "axis_provenance": {axis: entry["provenance"] for axis, entry in sorted(record["axes"].items())},
            "standing_guidance": standing_guidance_values(record),
            "standing_guidance_provenance": {
                key: entry["provenance"] for key, entry in sorted(record["standing_guidance"].items())
            },
        }
    meta["doctrine_q1000"] = dict(binding["doctrine_q1000"])
    return binding, meta, reasons


def _run_baseline(baseline: Mapping[str, Any], scenario: Mapping[str, Any]) -> dict[str, Any]:
    run_baseline = copy.deepcopy(dict(baseline))
    for side_id, spec in sorted(scenario["sides"].items()):
        if spec.get("allegiance"):
            run_baseline["sides"][side_id]["allegiance"] = str(spec["allegiance"])
    run_baseline["asymmetric_scenario_id"] = str(scenario["scenario_id"])
    return run_baseline


def _check_scenario(scenario: Mapping[str, Any], baseline: Mapping[str, Any], mode: str) -> None:
    if mode not in (MODE_EXPLORATORY, MODE_EVIDENCE):
        raise AsymmetricScenarioError(f"unknown mode: {mode}")
    base_ref = scenario["base_scenario"]
    if (baseline["baseline_id"], str(baseline["version"])) != (base_ref["baseline_id"], base_ref["baseline_version"]):
        raise AsymmetricScenarioError("scenario base does not match the frozen baseline")
    if set(scenario["sides"]) != set(baseline["sides"]):
        raise AsymmetricScenarioError("scenario sides differ from the frozen baseline sides")


def _resolve_fleets(
    resolver: DraftOverlayResolver,
    sides: Mapping[str, Any],
    baseline: Mapping[str, Any],
    calibration: Mapping[str, Any],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], list[str]]:
    reasons: list[str] = []
    manifests: dict[str, dict[str, Any]] = {}
    side_t0: dict[str, dict[str, Any]] = {}
    for side_id in sorted(sides):
        manifests[side_id], side_t0[side_id] = _resolve_side(resolver, sides[side_id], baseline, calibration)
        if "draft_overlay" in manifests[side_id]:
            drafts = manifests[side_id]["draft_overlay"]["draft_class_ids"]
            reasons.append(f"{side_id} fleet uses DRAFT classes {drafts}")
    return manifests, side_t0, reasons


def _resolve_doctrines(
    sides: Mapping[str, Any],
    manifests: Mapping[str, Mapping[str, Any]],
    doctrine_overrides: Mapping[str, str] | None,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], list[str]]:
    overrides = dict(doctrine_overrides or {})
    reasons: list[str] = []
    bindings: dict[str, dict[str, Any]] = {}
    doctrine_meta: dict[str, dict[str, Any]] = {}
    for side_id in sorted(sides):
        doctrine_spec = sides[side_id]["doctrine"]
        source = overrides.get(side_id, doctrine_spec["source"])
        bindings[side_id], doctrine_meta[side_id], side_reasons = _side_doctrine(
            side_id, doctrine_spec, source, manifests[side_id]
        )
        reasons.extend(side_reasons)
    return bindings, doctrine_meta, reasons


def resolve_asymmetric_inputs(
    canonrec_root: str | Path,
    scenario: Mapping[str, Any],
    *,
    mode: str = MODE_EXPLORATORY,
    doctrine_overrides: Mapping[str, str] | None = None,
    seed_u64: int | None = None,
) -> AsymmetricInputs:
    """Resolve per-side manifests, the spliced T0 and a per-side-doctrine run context.

    ``seed_u64`` replaces the frozen baseline's seed and nothing else.
    """
    scenario = copy.deepcopy(dict(scenario))
    baseline, calibration, source_set = control_documents()
    if seed_u64 is not None:
        baseline = copy.deepcopy(baseline)
        baseline["determinism"]["seed_u64"] = seed_u64
    _check_scenario(scenario, baseline, mode)
    sides = scenario["sides"]
    _pin_side_authorities(source_set, sides)
    check_unique_placement(sides)
    pin_vessel_sources(source_set, sides)
    resolver = DraftOverlayResolver(
        canonrec_root,
        source_set,
        overlay_dir=scenario.get("draft_class_overlay"),
        allow_draft=(mode == MODE_EXPLORATORY),
    )

    manifests, side_t0, reasons = _resolve_fleets(resolver, sides, baseline, calibration)
    bindings, doctrine_meta, doctrine_reasons = _resolve_doctrines(sides, manifests, doctrine_overrides)
    reasons.extend(doctrine_reasons)

    if mode == MODE_EVIDENCE and reasons:
        raise AsymmetricScenarioError("evidence mode refuses non-evidence inputs: " + "; ".join(reasons))

    t0 = _splice_t0(side_t0, manifests, (sides, calibration))
    t0 = _apply_scenario_size_tiers(t0, scenario, resolver, manifests)
    t0 = _apply_scenario_point_defense(t0, scenario, resolver, manifests)
    t0 = _apply_scenario_weapon_mounts(t0, scenario, resolver, manifests)
    t0 = _apply_scenario_boarding_missions(t0, scenario, resolver, manifests)
    t0 = _apply_scenario_logistics(t0, scenario, resolver, manifests)
    t0 = _apply_scenario_propellant(t0, scenario)
    initial_state = initialize_motion_state(t0)
    run_baseline = _run_baseline(baseline, scenario)
    run_context = initialize_run_context(t0, initial_state, run_baseline, authority_doctrine_by_side=bindings)
    return AsymmetricInputs(
        scenario=scenario,
        mode=mode,
        baseline=run_baseline,
        manifests_by_side=manifests,
        t0=t0,
        initial_state=initial_state,
        run_context=run_context,
        doctrine_by_side=doctrine_meta,
        non_evidence_reasons=reasons,
    )
