"""Tests for opt-in point defence and target profile (gumas-point-defense-v0.1, fidelity packet P3).

Unit tests use small records. Tests that resolve canon run only when
GUMAS_CANONREC_ROOT names a clean CanonRec checkout at the pinned commit.
"""

from __future__ import annotations

import json
import os
from unittest import TestCase

import pytest

from simulation.runtime.gumas_asymmetric import AsymmetricScenarioError, resolve_asymmetric_inputs
from simulation.runtime.gumas_asymmetric.point_defense import (
    UNKNOWN,
    apply_point_defense,
    class_presence,
    craft_leg_assumption,
    load_point_defense_calibration,
)
from simulation.runtime.gumas_sensing_weapons import boarding
from simulation.runtime.gumas_sensing_weapons.kernel import Phase6Error, _target_profile_q1000

CHECK = TestCase()
CANONREC_ROOT = os.environ.get("GUMAS_CANONREC_ROOT")
needs_canonrec = pytest.mark.skipif(not CANONREC_ROOT, reason="GUMAS_CANONREC_ROOT not set")

CALIBRATION = (
    "simulation/calibration/gumas/GUMAS__CALIBRATION__POINT_DEFENSE_AND_TARGET_PROFILE__v0.1__2026-12-20.json"
)
SIZE_CALIBRATION = "simulation/calibration/gumas/GUMAS__CALIBRATION__SIZE_TIER__v0.1__2026-12-19.json"
JUDICATOR = {
    "class_id": "CLASS-JUDICATOR-01",
    "instance": 1,
    "vessel_id": "vessel_gu_001",
    "source_path": "canon/L2/entities/mobile_assets/vessel_gu_001.json",
}
ABSENT = {"status": UNKNOWN, "anchors": [], "source": None}


def _t0(tier: str | None = "capital", vessel_id: str | None = None) -> dict:
    vessel = {
        "ship_id": "LOY-X-01",
        "side_id": "loyalist",
        "canonrec_class_id": "cls_x",
        "physical": {"hull_integrity_milliunits": 9000},
        "provenance": {},
    }
    if tier:
        vessel["size_tier"] = {"tier": tier}
    if vessel_id:
        vessel["vessel_id"] = vessel_id
    return {"run_identity": {}, "vessels": [vessel], "t0_sha256": "stale"}


def _presence(status: str = "PRESENT") -> dict:
    if status != "PRESENT":
        return {"loyalist": {"cls_x": dict(ABSENT)}}
    return {"loyalist": {"cls_x": {"status": "PRESENT", "anchors": ["key_features: point defense"], "source": "x"}}}


def _scenario(loyalist_bindings=(), point_defense: bool = True) -> dict:
    def side(bindings):
        spec = {"authority_id": "org_galactic_union", "composition": "control", "doctrine": {"source": "derived"}}
        if bindings:
            spec["vessel_bindings"] = [dict(item) for item in bindings]
        return spec

    scenario = {
        "schema": "aurora://simulation/gumas/asymmetric_scenario/v0.1",
        "scenario_id": "TEST-POINT-DEFENSE",
        "version": "0.1",
        "base_scenario": {"baseline_id": "SIM-L2-FR-P17-EQUAL-001", "baseline_version": "1.2"},
        "sides": {"loyalist": side(loyalist_bindings), "rebel": side(())},
        "size_tiers": {"calibration": SIZE_CALIBRATION},
    }
    if point_defense:
        scenario["point_defense"] = {"calibration": CALIBRATION}
    return scenario


@pytest.mark.unit
def test_profile_follows_size_tier_and_rehashes():
    calibration = load_point_defense_calibration(CALIBRATION)
    for tier, expected in (("light", -50), ("escort", 0), ("capital", 50), ("super_capital", 75), (None, 0)):
        out = apply_point_defense(_t0(tier), _presence("absent"), {}, calibration)
        CHECK.assertEqual(out["vessels"][0]["physical"]["target_profile_adjust_q1000"], expected)
        CHECK.assertNotEqual(out["t0_sha256"], "stale")


@pytest.mark.unit
def test_absent_text_is_unknown_and_adds_no_point_defense():
    out = apply_point_defense(_t0(), _presence("absent"), {}, load_point_defense_calibration(CALIBRATION))
    vessel = out["vessels"][0]
    CHECK.assertNotIn("point_defense_q1000", vessel["physical"])
    CHECK.assertEqual(vessel["point_defense"]["status"], UNKNOWN)
    CHECK.assertEqual(out["run_identity"]["point_defense"]["point_defense_ship_ids"], [])


@pytest.mark.unit
def test_present_sets_point_defense_and_suit_attrition_but_no_craft_rate():
    out = apply_point_defense(_t0(), _presence(), {}, load_point_defense_calibration(CALIBRATION))
    vessel = out["vessels"][0]
    CHECK.assertEqual(vessel["physical"]["point_defense_q1000"], 1000)
    CHECK.assertEqual(vessel["physical"]["point_defense_suit_attrition_permille"], 21)
    CHECK.assertNotIn("point_defense_craft_intercept_q1000_per_step", vessel["physical"])
    CHECK.assertEqual(vessel["point_defense"]["craft_leg_provenance"], UNKNOWN)
    CHECK.assertEqual(out["run_identity"]["point_defense"]["craft_leg"]["provenance"], UNKNOWN)


@pytest.mark.unit
def test_stated_craft_rate_is_a_scenario_assumption():
    craft = craft_leg_assumption({"craft_leg_assumption": {"intercept_q1000_per_step": 40, "basis": "test"}})
    out = apply_point_defense(_t0(), _presence(), {}, load_point_defense_calibration(CALIBRATION), craft)
    vessel = out["vessels"][0]
    CHECK.assertEqual(vessel["physical"]["point_defense_craft_intercept_q1000_per_step"], 40)
    CHECK.assertEqual(vessel["point_defense"]["craft_leg_provenance"], "SCENARIO_ASSUMPTION")
    CHECK.assertIsNone(craft_leg_assumption({}))
    with pytest.raises(AsymmetricScenarioError):
        craft_leg_assumption({"craft_leg_assumption": {"intercept_q1000_per_step": 40}})
    with pytest.raises(AsymmetricScenarioError):
        craft_leg_assumption({"craft_leg_assumption": {"intercept_q1000_per_step": 1001, "basis": "x"}})


@pytest.mark.unit
def test_vessel_fit_canon_kit_wins_over_class():
    fit = {"vessel_id": "v1", "kit_anchors": [{"text": "AI-coordinated point defense", "certainty": "CANON"}]}
    out = apply_point_defense(
        _t0(vessel_id="v1"), _presence("absent"), {"loyalist": {"v1": fit}}, load_point_defense_calibration(CALIBRATION)
    )
    CHECK.assertEqual(out["vessels"][0]["point_defense"]["source"], "vessel_fit")


@pytest.mark.unit
def test_class_presence_needs_canon_certainty_and_a_listed_field():
    calibration = load_point_defense_calibration(CALIBRATION)
    record = {"canonical_capabilities": ["Layered shielding", "AI-coordinated point defense"]}
    CHECK.assertEqual(class_presence(record, "CANON", calibration)["status"], "PRESENT")
    CHECK.assertEqual(class_presence(record, "DRAFT", calibration)["status"], UNKNOWN)
    unlisted = {"staged_specifications": {"primary_armament_model": "point defense"}}
    CHECK.assertEqual(class_presence(unlisted, "CANON", calibration)["status"], UNKNOWN)


@pytest.mark.unit
def test_calibration_refuses_profile_beyond_bound(tmp_path, monkeypatch):
    data = json.loads(open(CALIBRATION, encoding="utf-8").read())
    data["target_profile_adjust_q1000"]["capital"] = 151
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr("simulation.runtime.gumas_asymmetric.point_defense.repo_file", lambda _: path)
    monkeypatch.setattr("simulation.runtime.gumas_asymmetric.point_defense.repo_relative", lambda _: "bad.json")
    with pytest.raises(AsymmetricScenarioError):
        load_point_defense_calibration("bad.json")


@pytest.mark.unit
def test_phase6_profile_reader_defaults_and_bounds():
    CHECK.assertEqual(_target_profile_q1000({"ship_id": "x", "physical": {}}), 0)
    CHECK.assertEqual(_target_profile_q1000({"ship_id": "x", "physical": {"target_profile_adjust_q1000": -50}}), -50)
    with pytest.raises(Phase6Error):
        _target_profile_q1000({"ship_id": "x", "physical": {"target_profile_adjust_q1000": 151}})


@pytest.mark.unit
def test_suit_leg_cuts_party_strength_only_against_point_defense():
    operation = {"party_strength_q1000": 990}
    defended = {"physical": {"point_defense_q1000": 1000, "point_defense_suit_attrition_permille": 21}}
    cut = boarding._suit_leg(operation, defended)
    CHECK.assertEqual(cut["party_strength_q1000"], 969)
    CHECK.assertEqual(cut["suit_leg_point_defense_attrition_permille"], 21)
    CHECK.assertEqual(boarding._suit_leg(operation, {"physical": {}}), {})


@pytest.mark.unit
def test_craft_leg_needs_point_defense_and_a_stated_rate():
    operation = {"operation_id": "op"}
    no_rate = {"physical": {"point_defense_q1000": 1000}}
    CHECK.assertIsNone(boarding._craft_intercepted(operation, no_rate, 5, 1, "src"))
    certain = {"physical": {"point_defense_q1000": 1000, "point_defense_craft_intercept_q1000_per_step": 1000}}
    result = boarding._craft_intercepted(operation, certain, 5, 1, "src")
    CHECK.assertEqual(result["outcome"], "intercepted_by_point_defense")
    undefended = {"physical": {"point_defense_craft_intercept_q1000_per_step": 1000}}
    CHECK.assertIsNone(boarding._craft_intercepted(operation, undefended, 5, 1, "src"))


@pytest.mark.unit
@pytest.mark.parametrize("disposition", ["destroyed", "disabled", "surrendered"])
def test_out_of_action_defender_fires_no_point_defense(disposition):
    physical = {"point_defense_q1000": 1000, "point_defense_craft_intercept_q1000_per_step": 1000}
    target = {"disposition": disposition, "physical": physical}
    CHECK.assertIsNone(boarding._craft_intercepted({"operation_id": "op"}, target, 5, 1, "src"))


@needs_canonrec
def test_scenario_without_point_defense_has_no_p3_fields():
    vessels = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario(point_defense=False)).t0["vessels"]
    CHECK.assertFalse(any("target_profile_adjust_q1000" in v["physical"] for v in vessels))
    CHECK.assertFalse(any("point_defense" in v for v in vessels))


@needs_canonrec
def test_judicator_prime_point_defense_comes_from_its_canon_specifications():
    inputs = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario([JUDICATOR]))
    record = inputs.t0["run_identity"]["point_defense"]
    prime = next(v for v in inputs.t0["vessels"] if v.get("vessel_id") == "vessel_gu_001")
    CHECK.assertEqual(prime["point_defense"]["source"], "vessel_fit")
    CHECK.assertEqual(prime["physical"]["point_defense_q1000"], 1000)
    CHECK.assertEqual(prime["physical"]["target_profile_adjust_q1000"], 75)
    CHECK.assertIn(prime["ship_id"], record["point_defense_ship_ids"])
    CHECK.assertEqual(record["craft_leg"]["provenance"], UNKNOWN)


@needs_canonrec
def test_mirrored_control_sides_stay_symmetric():
    vessels = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario()).t0["vessels"]

    def summary(side):
        rows = [v for v in vessels if v["side_id"] == side]
        return sorted(
            (v["canonrec_class_id"], v["physical"]["target_profile_adjust_q1000"], v["point_defense"]["status"])
            for v in rows
        )

    CHECK.assertEqual(summary("loyalist"), summary("rebel"))
