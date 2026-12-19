"""Tests for opt-in size tiers (gumas-size-tier-v0.1, fidelity packet P2).

Unit tests use small records. Tests that resolve canon run only when
GUMAS_CANONREC_ROOT names a clean CanonRec checkout at the pinned commit.
"""

from __future__ import annotations

import copy
import json
import os
from unittest import TestCase

import pytest

from simulation.runtime.gumas_asymmetric import AsymmetricScenarioError, resolve_asymmetric_inputs
from simulation.runtime.gumas_asymmetric.size_tiers import (
    UNKNOWN,
    apply_size_tiers,
    class_hull_type,
    load_size_calibration,
)

CHECK = TestCase()
CANONREC_ROOT = os.environ.get("GUMAS_CANONREC_ROOT")
needs_canonrec = pytest.mark.skipif(not CANONREC_ROOT, reason="GUMAS_CANONREC_ROOT not set")

CALIBRATION = "simulation/calibration/gumas/GUMAS__CALIBRATION__SIZE_TIER__v0.1__2026-12-19.json"
DURABILITY = ("shield_capacity_milliunits", "armor_integrity_milliunits", "hull_integrity_milliunits")
JUDICATOR = {
    "class_id": "CLASS-JUDICATOR-01",
    "instance": 1,
    "vessel_id": "vessel_gu_001",
    "source_path": "canon/L2/entities/mobile_assets/vessel_gu_001.json",
}


def _scenario(size_tiers: bool, loyalist_bindings=()) -> dict:
    def side(bindings):
        spec = {"authority_id": "org_galactic_union", "composition": "control", "doctrine": {"source": "derived"}}
        if bindings:
            spec["vessel_bindings"] = [dict(item) for item in bindings]
        return spec

    scenario = {
        "schema": "aurora://simulation/gumas/asymmetric_scenario/v0.1",
        "scenario_id": "TEST-SIZE-TIER",
        "version": "0.1",
        "base_scenario": {"baseline_id": "SIM-L2-FR-P17-EQUAL-001", "baseline_version": "1.2"},
        "sides": {"loyalist": side(loyalist_bindings), "rebel": side(())},
    }
    if size_tiers:
        scenario["size_tiers"] = {"calibration": CALIBRATION}
    return scenario


def _vessels(inputs) -> dict:
    return {vessel["ship_id"]: vessel for vessel in inputs.t0["vessels"]}


def _t0(physical: dict, class_id: str = "cls_x", side: str = "loyalist", **extra) -> dict:
    vessel = {"ship_id": "LOY-X-01", "side_id": side, "canonrec_class_id": class_id, "physical": dict(physical)}
    vessel.update(extra)
    vessel["provenance"] = {}
    return {"run_identity": {}, "vessels": [vessel], "t0_sha256": "stale"}


def _hulls(hull_type: str) -> dict:
    return {"loyalist": {"cls_x": {"hull_type": hull_type, "source_field": "class.division", "certainty": "CANON"}}}


PHYSICAL = {
    "firepower_milliunits": 14000,
    "shield_capacity_milliunits": 10001,
    "shield_current_milliunits": 10001,
    "armor_integrity_milliunits": 8000,
    "armor_current_milliunits": 8000,
    "hull_integrity_milliunits": 9000,
    "hull_current_milliunits": 9000,
}


@pytest.mark.unit
def test_hull_type_comes_from_class_hull_type_then_hull_type_division():
    calibration = load_size_calibration(CALIBRATION)
    record = {"class_hull_type": "supercarrier", "division": "flagship_command"}
    explicit = class_hull_type(record, "CANON", calibration)
    CHECK.assertEqual((explicit["hull_type"], explicit["source_field"]), ("supercarrier", "class.class_hull_type"))
    division = class_hull_type({"division": "frigate"}, "CANON", calibration)
    CHECK.assertEqual((division["hull_type"], division["source_field"]), ("frigate", "class.division"))


@pytest.mark.unit
@pytest.mark.parametrize("division", ["logistics", "special_operations", "flagship_command", None])
def test_role_divisions_stay_unknown(division):
    calibration = load_size_calibration(CALIBRATION)
    hull = class_hull_type({"division": division, "typical_complement": 600}, "CANON", calibration)
    CHECK.assertIsNone(hull["hull_type"])
    CHECK.assertEqual(hull["certainty"], UNKNOWN)


@pytest.mark.unit
def test_tier_scales_durability_only_and_rehashes():
    calibration = load_size_calibration(CALIBRATION)
    hulls = _hulls("battlecruiser")
    out = apply_size_tiers(_t0(PHYSICAL), hulls, {}, calibration)
    physical = out["vessels"][0]["physical"]
    CHECK.assertEqual(physical["firepower_milliunits"], 14000)
    CHECK.assertEqual(physical["hull_integrity_milliunits"], 18000)
    CHECK.assertEqual(physical["hull_current_milliunits"], 18000)
    CHECK.assertEqual(physical["shield_capacity_milliunits"], 20002)
    CHECK.assertEqual(out["vessels"][0]["size_tier"]["tier"], "capital")
    CHECK.assertEqual(out["vessels"][0]["provenance"]["size_tier"], "SCENARIO_LOCAL_CALIBRATION")
    CHECK.assertNotEqual(out["t0_sha256"], "stale")


@pytest.mark.unit
def test_light_tier_rounds_half_even():
    calibration = load_size_calibration(CALIBRATION)
    hulls = _hulls("interceptor")
    out = apply_size_tiers(_t0(PHYSICAL), hulls, {}, calibration)
    CHECK.assertEqual(out["vessels"][0]["physical"]["shield_capacity_milliunits"], 5000)


@pytest.mark.unit
def test_unknown_tier_leaves_values_unchanged():
    calibration = load_size_calibration(CALIBRATION)
    hulls = {"loyalist": {"cls_x": {"hull_type": None, "source_field": None, "certainty": UNKNOWN}}}
    out = apply_size_tiers(_t0(PHYSICAL), hulls, {}, calibration)
    CHECK.assertEqual({k: out["vessels"][0]["physical"][k] for k in PHYSICAL}, PHYSICAL)
    CHECK.assertEqual(out["run_identity"]["size_tiers"]["unknown_ship_ids"], ["LOY-X-01"])


@pytest.mark.unit
def test_bound_vessel_hull_type_wins_over_class():
    calibration = load_size_calibration(CALIBRATION)
    hulls = _hulls("frigate")
    fits = {"loyalist": {"vessel_x": {"identity": {"class_hull_type": "supercarrier"}}}}
    out = apply_size_tiers(_t0(PHYSICAL, vessel_id="vessel_x"), hulls, fits, calibration)
    tier = out["vessels"][0]["size_tier"]
    CHECK.assertEqual((tier["tier"], tier["hull_type_source_field"]), ("super_capital", "vessel.class_hull_type"))


@pytest.mark.unit
def test_calibration_refuses_overlapping_hull_types_and_non_durability_fields():
    base = json.loads(open(CALIBRATION, encoding="utf-8").read())
    overlap = copy.deepcopy(base)
    overlap["tiers"]["light"]["hull_types"].append("frigate")
    damage = copy.deepcopy(base)
    damage["scaled_fields"].append("firepower_milliunits")
    for name, doc, message in (("overlap", overlap, "frigate"), ("damage", damage, "durability")):
        path = f"simulation/calibration/gumas/_test_size_tier_{name}.json"
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(doc, handle)
        try:
            with pytest.raises(AsymmetricScenarioError, match=message):
                load_size_calibration(path)
        finally:
            os.remove(path)


@needs_canonrec
def test_scenario_without_size_tiers_is_unchanged():
    inputs = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario(False))
    CHECK.assertNotIn("size_tiers", inputs.t0["run_identity"])
    CHECK.assertTrue(all("size_tier" not in vessel for vessel in inputs.t0["vessels"]))


@needs_canonrec
def test_control_fleet_tiers_follow_canon_hull_types():
    plain = _vessels(resolve_asymmetric_inputs(CANONREC_ROOT, _scenario(False)))
    tiered = _vessels(resolve_asymmetric_inputs(CANONREC_ROOT, _scenario(True)))
    expected = {
        "LOY-JUDICATOR-01": ("super_capital", 4000),
        "LOY-AEGIS-01": ("capital", 2000),
        "LOY-PALISADE-01": ("capital", 2000),
        "LOY-VANGUARD-01": ("escort", 1000),
        "LOY-OBSIDIAN-01": ("escort", 1000),
        "LOY-PEREGRINE-01": ("light", 500),
        "LOY-RELIANT-01": (UNKNOWN, 1000),
        "LOY-SENTINEL-01": (UNKNOWN, 1000),
    }
    for ship_id, (tier, multiplier) in expected.items():
        CHECK.assertEqual(tiered[ship_id]["size_tier"]["tier"], tier, ship_id)
        for field in DURABILITY:
            before = plain[ship_id]["physical"][field]
            CHECK.assertEqual(tiered[ship_id]["physical"][field], (before * multiplier + 500) // 1000, ship_id)
        CHECK.assertEqual(
            tiered[ship_id]["physical"]["firepower_milliunits"], plain[ship_id]["physical"]["firepower_milliunits"]
        )


@needs_canonrec
def test_mirrored_sides_stay_materially_symmetric():
    vessels = _vessels(resolve_asymmetric_inputs(CANONREC_ROOT, _scenario(True)))
    for ship_id, vessel in vessels.items():
        if ship_id.startswith("LOY-"):
            CHECK.assertEqual(vessel["physical"], vessels["REB-" + ship_id[4:]]["physical"], ship_id)


@needs_canonrec
def test_judicator_prime_fit_is_tiered_from_its_vessel_record():
    inputs = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario(True, [JUDICATOR]))
    tier = _vessels(inputs)["LOY-JUDICATOR-01"]["size_tier"]
    CHECK.assertEqual(tier["hull_type_source_field"], "vessel.class_hull_type")
    CHECK.assertEqual(tier["tier"], "super_capital")
    record = inputs.t0["run_identity"]["size_tiers"]
    CHECK.assertEqual(record["calibration"]["path"], CALIBRATION)
    CHECK.assertEqual(sorted(record["unknown_ship_ids"])[:2], ["LOY-RELIANT-01", "LOY-SENTINEL-01"])
