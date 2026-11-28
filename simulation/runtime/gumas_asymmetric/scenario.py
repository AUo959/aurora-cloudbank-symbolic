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
from .overlay import DraftOverlayResolver

ROOT = Path(__file__).resolve().parents[3]
SCENARIO_SCHEMA = "aurora://simulation/gumas/asymmetric_scenario/v0.1"
ASYMMETRIC_VERSION = "0.1.0"
MODE_EXPLORATORY = "exploratory"
MODE_EVIDENCE = "evidence"
DOCTRINE_SOURCES = ("derived", "record")


class AsymmetricScenarioError(RuntimeError):
    """Raised when an asymmetric scenario fails closed."""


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
    path = Path(path)
    path = path if path.is_absolute() else ROOT / path
    scenario = json.loads(path.read_text(encoding="utf-8"))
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


def _splice_t0(side_t0: Mapping[str, Mapping[str, Any]], manifests: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    side_ids = sorted(side_t0)
    base = copy.deepcopy(side_t0[side_ids[0]])
    base.pop("t0_sha256", None)
    vessels: list[dict[str, Any]] = []
    for side_id in side_ids:
        own = [copy.deepcopy(v) for v in side_t0[side_id]["vessels"] if v["side_id"] == side_id]
        if not own:
            raise AsymmetricScenarioError(f"side T0 has no vessels for {side_id}")
        vessels.extend(own)
        base["fleets"][side_id] = copy.deepcopy(side_t0[side_id]["fleets"][side_id])
    vessels.sort(key=lambda item: item["ship_id"])
    if len({v["ship_id"] for v in vessels}) != len(vessels):
        raise AsymmetricScenarioError("duplicate ship ids after splice")
    base["vessels"] = vessels
    by_side = {side_id: str(manifests[side_id]["manifest_sha256"]) for side_id in side_ids}
    identity = base["run_identity"]
    identity["resolved_manifest_sha256"] = sha256_json(by_side)
    identity["resolved_manifest_sha256_by_side"] = by_side
    identity["source_t0_sha256_by_side"] = {side_id: str(side_t0[side_id]["t0_sha256"]) for side_id in side_ids}
    identity["asymmetric_splice_version"] = ASYMMETRIC_VERSION
    base["symmetry"] = {
        "material_symmetry_verified": False,
        "asymmetric_sides": True,
        "per_side_t0_constructed_by_frozen_constructor": True,
        "vessels_per_side": {
            side_id: sum(1 for v in vessels if v["side_id"] == side_id) for side_id in side_ids
        },
        "total_vessels": len(vessels),
    }
    base["t0_sha256"] = hashlib.sha256(canonical_json_bytes(base)).hexdigest()
    return base


def resolve_asymmetric_inputs(
    canonrec_root: str | Path,
    scenario: Mapping[str, Any],
    *,
    mode: str = MODE_EXPLORATORY,
    doctrine_overrides: Mapping[str, str] | None = None,
) -> AsymmetricInputs:
    """Resolve per-side manifests, the spliced T0 and a per-side-doctrine run context."""
    if mode not in (MODE_EXPLORATORY, MODE_EVIDENCE):
        raise AsymmetricScenarioError(f"unknown mode: {mode}")
    scenario = copy.deepcopy(dict(scenario))
    baseline, calibration, source_set = control_documents()
    base_ref = scenario["base_scenario"]
    if baseline["baseline_id"] != base_ref["baseline_id"] or str(baseline["version"]) != base_ref["baseline_version"]:
        raise AsymmetricScenarioError("scenario base does not match the frozen baseline")
    sides = scenario["sides"]
    if set(sides) != set(baseline["sides"]):
        raise AsymmetricScenarioError("scenario sides differ from the frozen baseline sides")

    pinned_paths = {entry["path"] for entry in source_set["sources"]}
    for side_id in sorted(sides):
        extra = sides[side_id].get("authority_source")
        if extra and extra["path"] not in pinned_paths:
            source_set["sources"].append(dict(extra))
            pinned_paths.add(extra["path"])

    resolver = DraftOverlayResolver(
        canonrec_root,
        source_set,
        overlay_dir=scenario.get("draft_class_overlay"),
        allow_draft=(mode == MODE_EXPLORATORY),
    )

    reasons: list[str] = []
    manifests: dict[str, dict[str, Any]] = {}
    side_t0: dict[str, dict[str, Any]] = {}
    for side_id in sorted(sides):
        spec = sides[side_id]
        composition, mapping = _side_roster(spec, baseline, calibration)
        roster = [{"class_id": mapping[item["class_id"]], "count": int(item["count"])} for item in composition]
        manifest = resolver.resolve_roster(str(spec["authority_id"]), roster)
        manifests[side_id] = manifest
        if "draft_overlay" in manifest:
            reasons.append(f"{side_id} fleet uses DRAFT classes {manifest['draft_overlay']['draft_class_ids']}")
        side_baseline = copy.deepcopy(baseline)
        side_baseline["fleet_template"]["composition"] = composition
        side_calibration = copy.deepcopy(calibration)
        side_calibration["identity_mapping"]["organization_id"] = str(spec["authority_id"])
        side_calibration["identity_mapping"]["baseline_class_to_canonrec"] = mapping
        side_calibration["authority_boundary"]["control_manifest_sha256"] = manifest["manifest_sha256"]
        side_t0[side_id] = construct_t0_state(side_baseline, side_calibration, manifest)

    t0 = _splice_t0(side_t0, manifests)
    initial_state = initialize_motion_state(t0)

    run_baseline = copy.deepcopy(baseline)
    for side_id in sorted(sides):
        if sides[side_id].get("allegiance"):
            run_baseline["sides"][side_id]["allegiance"] = str(sides[side_id]["allegiance"])
    run_baseline["asymmetric_scenario_id"] = str(scenario["scenario_id"])

    overrides = dict(doctrine_overrides or {})
    bindings: dict[str, dict[str, Any]] = {}
    doctrine_meta: dict[str, dict[str, Any]] = {}
    for side_id in sorted(sides):
        doctrine_spec = dict(sides[side_id]["doctrine"])
        source = overrides.get(side_id, doctrine_spec["source"])
        if source not in DOCTRINE_SOURCES:
            raise AsymmetricScenarioError(f"unknown doctrine source for {side_id}: {source}")
        if source == "derived":
            bindings[side_id] = authority_doctrine_binding(manifests[side_id])
            doctrine_meta[side_id] = {"source": "derived", "provenance": "DERIVED_FROM_CANON"}
            continue
        loaded = load_doctrine_record(doctrine_spec["path"])
        record = loaded["record"]
        bindings[side_id] = record_doctrine_binding(record, manifests[side_id])
        side_reasons = non_evidence_reasons(record)
        reasons.extend(f"{side_id}: {reason}" for reason in side_reasons)
        doctrine_meta[side_id] = {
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
    for side_id in sorted(sides):
        doctrine_meta[side_id]["doctrine_q1000"] = dict(bindings[side_id]["doctrine_q1000"])

    if mode == MODE_EVIDENCE and reasons:
        raise AsymmetricScenarioError("evidence mode refuses non-evidence inputs: " + "; ".join(reasons))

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
