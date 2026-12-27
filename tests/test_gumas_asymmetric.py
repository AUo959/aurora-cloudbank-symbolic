"""Tests for GUMAS asymmetric battles (per-side authority, fleet and doctrine).

Resolution tests run only when ``GUMAS_CANONREC_ROOT`` names a clean CanonRec
checkout at the pinned commit, like the Phase-11 controls tests.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from simulation.runtime.gumas_asymmetric import (
    MODE_EVIDENCE,
    DoctrineRecordError,
    load_scenario,
    resolve_asymmetric_inputs,
    validate_doctrine_record,
)
from simulation.runtime.gumas_asymmetric.doctrine import doctrine_vector, non_evidence_reasons
from simulation.runtime.gumas_movement_geometry.kernel import _verify_t0_snapshot

ROOT = Path(__file__).resolve().parents[1]
DRAFTS = ROOT / "simulation/drafts/velar_remnant"
DOCTRINE = DRAFTS / "DRAFT__DOCTRINE__VELAR_IMPERIAL_LOYALIST__v0.1__2026-11-28.json"
SCENARIO = DRAFTS / "SCENARIO__P17_UNION_VS_VELAR_LOYALIST__v0.1__2026-11-28.json"

CANONREC_ROOT = os.environ.get("GUMAS_CANONREC_ROOT")
needs_canonrec = pytest.mark.skipif(not CANONREC_ROOT, reason="GUMAS_CANONREC_ROOT not set")


def _doctrine() -> dict:
    return json.loads(DOCTRINE.read_text(encoding="utf-8"))


@pytest.mark.unit
def test_velar_draft_doctrine_record_is_valid_and_non_evidence():
    record = _doctrine()
    validate_doctrine_record(record)
    vector = doctrine_vector(record)
    assert vector["centralization"] == 750
    assert vector["coordination"] == 380
    reasons = non_evidence_reasons(record)
    assert any("certainty is DRAFT" in reason for reason in reasons)
    assert any("withdrawal_hull_preservation_q1000" in reason for reason in reasons)


@pytest.mark.unit
@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda r: r["axes"].pop("aggression"), "axes must be exactly"),
        (lambda r: r["axes"]["boarding_preference"].update(value_q1000=600), "GAP axis"),
        (lambda r: r["axes"]["coordination"].update(value_q1000=1001), "integer in"),
        (lambda r: r["axes"]["coordination"].update(provenance="GUESS"), "provenance must be"),
        (lambda r: r["axes"]["coordination"].update(basis=""), "basis is required"),
        (lambda r: r["standing_guidance"]["roe_posture"].update(value="kill_all"), "value must be one of"),
        (lambda r: r["standing_guidance"]["rout_resistance_attrition_q1000"].update(value="high"), "integer in"),
        (lambda r: r["standing_guidance"].pop("cohesion_basis"), "standing_guidance must be exactly"),
    ],
)
def test_doctrine_record_fails_closed(mutate, message):
    record = _doctrine()
    mutate(record)
    with pytest.raises(DoctrineRecordError, match=message):
        validate_doctrine_record(record)


@pytest.mark.unit
def test_draft_classes_are_draft_and_velar_bound():
    for path in sorted((DRAFTS / "ship_classes").glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        assert record["certainty"] == "DRAFT"
        assert record["faction_bindings"] == ["velar_imperium"]
        assert record["entity_id"].startswith("cls_draft_velar_")


@needs_canonrec
@pytest.mark.integration
def test_velar_scenario_resolves_per_side():
    inputs = resolve_asymmetric_inputs(CANONREC_ROOT, load_scenario(SCENARIO))
    _verify_t0_snapshot(inputs.t0)
    orgs = {}
    for vessel in inputs.t0["vessels"]:
        orgs.setdefault(vessel["side_id"], set()).add(vessel["organization_id"])
    assert orgs == {"loyalist": {"org_galactic_union"}, "rebel": {"org_imperial_loyalists"}}
    assert inputs.t0["symmetry"]["vessels_per_side"] == {"loyalist": 19, "rebel": 19}
    doctrine = inputs.run_context["authority_doctrine_by_side"]
    assert doctrine["rebel"]["doctrine_q1000"]["centralization"] == 750
    assert doctrine["loyalist"]["doctrine_q1000"] != doctrine["rebel"]["doctrine_q1000"]
    assert not inputs.evidence_grade
    provenance = {
        side: {(v["provenance"]["identity"], v["provenance"]["capability_vector"])
               for v in inputs.t0["vessels"] if v["side_id"] == side}
        for side in ("loyalist", "rebel")
    }
    assert provenance == {
        "loyalist": {("CANON_DIRECT", "DERIVED_FROM_CANON")},
        "rebel": {("DRAFT_OVERLAY", "DERIVED_FROM_DRAFT")},
    }


@needs_canonrec
@pytest.mark.integration
def test_evidence_mode_refuses_draft_inputs():
    with pytest.raises(Exception, match="DRAFT"):
        resolve_asymmetric_inputs(CANONREC_ROOT, load_scenario(SCENARIO), mode=MODE_EVIDENCE)


@needs_canonrec
@pytest.mark.integration
def test_symmetric_splice_reproduces_control_t0_vessels():
    from simulation.runtime.gumas_battle_controls.constants import VARIANT_CONTROL
    from simulation.runtime.gumas_battle_controls.inputs import resolve_inputs

    control = resolve_inputs(Path(CANONREC_ROOT), VARIANT_CONTROL)
    scenario = copy.deepcopy(load_scenario(SCENARIO))
    scenario["sides"]["rebel"] = copy.deepcopy(scenario["sides"]["loyalist"])
    scenario.pop("draft_class_overlay")
    inputs = resolve_asymmetric_inputs(CANONREC_ROOT, scenario, mode=MODE_EVIDENCE)
    assert inputs.evidence_grade
    assert inputs.t0["vessels"] == control.t0["vessels"]
    assert inputs.t0["fleets"] == control.t0["fleets"]
    assert (
        inputs.run_context["authority_doctrine_by_side"]
        == control.run_context["authority_doctrine_by_side"]
    )
    assert inputs.manifests_by_side["rebel"]["manifest_sha256"] == control.manifest["manifest_sha256"]


@needs_canonrec
@pytest.mark.integration
def test_record_doctrine_must_match_side_authority():
    scenario = copy.deepcopy(load_scenario(SCENARIO))
    scenario["sides"]["loyalist"]["doctrine"] = copy.deepcopy(scenario["sides"]["rebel"]["doctrine"])
    with pytest.raises(DoctrineRecordError, match="authority"):
        resolve_asymmetric_inputs(CANONREC_ROOT, scenario)


@needs_canonrec
@pytest.mark.integration
def test_draft_class_refused_without_exploratory_overlay():
    from simulation.runtime.canonrec_tactical.resolver import CanonRecResolutionError
    from simulation.runtime.gumas_asymmetric import DraftOverlayResolver
    from simulation.runtime.gumas_battle_controls.inputs import control_documents

    _, _, source_set = control_documents()
    source_set["sources"].append(
        {"kind": "organization", "path": "canon/L2/entities/organizations/org_imperial_loyalists.json"}
    )
    resolver = DraftOverlayResolver(CANONREC_ROOT, source_set, overlay_dir=DRAFTS / "ship_classes")
    with pytest.raises(CanonRecResolutionError, match="exploratory"):
        resolver.resolve_class("cls_draft_velar_line_cruiser", "org_imperial_loyalists")
    permissive = DraftOverlayResolver(
        CANONREC_ROOT, source_set, overlay_dir=DRAFTS / "ship_classes", allow_draft=True
    )
    with pytest.raises(CanonRecResolutionError, match="not bound"):
        permissive.resolve_class("cls_draft_velar_line_cruiser", "org_galactic_union")


@pytest.mark.unit
def test_paths_outside_repository_are_refused(tmp_path):
    from simulation.runtime.gumas_asymmetric.paths import UnsafePathError, output_dir, repo_file

    with pytest.raises(UnsafePathError):
        repo_file("/etc/passwd")
    with pytest.raises(UnsafePathError):
        load_scenario("../../etc/passwd")
    assert output_dir(tmp_path) == tmp_path.resolve()
    with pytest.raises(UnsafePathError):
        output_dir("/etc/gumas_out")


@pytest.mark.integration
@needs_canonrec
def test_another_seed_changes_nothing_but_the_seed():
    scenario = load_scenario(SCENARIO)
    frozen = resolve_asymmetric_inputs(CANONREC_ROOT, scenario)
    other = resolve_asymmetric_inputs(CANONREC_ROOT, scenario, seed_u64=7)
    assert other.run_context["seed_u64"] == 7
    assert other.initial_state["vessels"] == frozen.initial_state["vessels"]
    assert other.t0["t0_sha256"] != frozen.t0["t0_sha256"]
    other.baseline["determinism"]["seed_u64"] = frozen.baseline["determinism"]["seed_u64"]
    assert other.baseline == frozen.baseline
