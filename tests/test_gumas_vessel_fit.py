"""Tests for opt-in named-vessel fits (resolver vessel_fit v1.0, packet P1).

The witnesses follow the P1 review matrix in ORIONCORE
reports/analysis/simulation_rebaseline_20261129/P1_REVIEW_MATRIX.md. Tests that
resolve canon run only when GUMAS_CANONREC_ROOT names a clean CanonRec checkout
at the pinned commit.
"""

from __future__ import annotations

import copy
import os
from unittest import TestCase

import pytest

from simulation.runtime.canonrec_tactical.resolver import CanonRecResolutionError, sha256_json
from simulation.runtime.canonrec_tactical.vessel_fit import (
    VESSEL_FIT_VERSION,
    crew_complement,
    excluded_fields,
    kit_anchors,
)
from simulation.runtime.gumas_asymmetric import AsymmetricScenarioError, resolve_asymmetric_inputs
from simulation.runtime.gumas_asymmetric.overlay import DraftOverlayResolver
from simulation.runtime.gumas_battle_controls.inputs import control_documents

CHECK = TestCase()
CANONREC_ROOT = os.environ.get("GUMAS_CANONREC_ROOT")
needs_canonrec = pytest.mark.skipif(not CANONREC_ROOT, reason="GUMAS_CANONREC_ROOT not set")

VESSELS = "canon/L2/entities/mobile_assets"
JUDICATOR = {
    "class_id": "CLASS-JUDICATOR-01",
    "instance": 1,
    "vessel_id": "vessel_gu_001",
    "source_path": f"{VESSELS}/vessel_gu_001.json",
}


def _binding(class_id: str, instance: int, vessel_id: str) -> dict:
    return {
        "class_id": class_id,
        "instance": instance,
        "vessel_id": vessel_id,
        "source_path": f"{VESSELS}/{vessel_id}.json",
    }


def _scenario(loyalist_bindings=(), rebel_bindings=()) -> dict:
    def side(bindings):
        spec = {"authority_id": "org_galactic_union", "composition": "control", "doctrine": {"source": "derived"}}
        if bindings:
            spec["vessel_bindings"] = [dict(item) for item in bindings]
        return spec

    return {
        "schema": "aurora://simulation/gumas/asymmetric_scenario/v0.1",
        "scenario_id": "TEST-VESSEL-FIT",
        "version": "0.1",
        "base_scenario": {"baseline_id": "SIM-L2-FR-P17-EQUAL-001", "baseline_version": "1.2"},
        "sides": {"loyalist": side(loyalist_bindings), "rebel": side(rebel_bindings)},
    }


def _vessels(inputs) -> dict:
    return {vessel["ship_id"]: vessel for vessel in inputs.t0["vessels"]}


def _resolver(extra_vessels=()) -> DraftOverlayResolver:
    _, _, source_set = control_documents()
    source_set = copy.deepcopy(source_set)
    for vessel_id in extra_vessels:
        source_set["sources"].append({"kind": "vessel", "path": f"{VESSELS}/{vessel_id}.json", "id": vessel_id})
    return DraftOverlayResolver(CANONREC_ROOT, source_set)


@pytest.mark.unit
def test_fit_reads_only_self_certified_fields():
    record = {
        "certainty": "CANON",
        "crew_approx": 900,
        "crew_approx_certainty": "STAGING",
        "specifications": {"primary_weapons": ["Plasma lances"]},
        "specifications_certainty": "STAGING",
        "selected_architecture_promotions": {"certainty": "CANON", "fields": ["Twelve hardened cells"]},
        "combat_defense_architecture": {"certainty": "MIXED", "shield_sectors": 12},
        "derived_capabilities": {"class_typical_complement": 2500},
    }
    CHECK.assertEqual(crew_complement(record)["certainty"], "UNKNOWN")
    anchors = kit_anchors(record)
    CHECK.assertEqual([a["text"] for a in anchors], ["Twelve hardened cells"])
    CHECK.assertEqual(anchors[0]["stated_count"], 12)
    reasons = {item["field"]: item["reason"] for item in excluded_fields(record)}
    CHECK.assertIn("MIXED", reasons["combat_defense_architecture"])
    CHECK.assertTrue(reasons["derived_capabilities"].startswith("protected"))


@needs_canonrec
def test_class_only_manifest_is_unchanged():
    resolver = _resolver()
    roster = [{"class_id": "cls_judicator", "count": 1}]
    plain = resolver.resolve_roster("org_galactic_union", roster)
    empty = resolver.resolve_roster("org_galactic_union", roster, [])
    CHECK.assertEqual(plain, empty)
    CHECK.assertEqual(plain["schema_version"], "1.1")
    CHECK.assertNotIn("vessel_fits", plain)


@needs_canonrec
def test_unbound_scenario_matches_control_t0_vessels():
    inputs = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario())
    CHECK.assertNotIn("vessel_fits_by_side", inputs.t0["run_identity"])
    CHECK.assertTrue(all("vessel_id" not in vessel for vessel in inputs.t0["vessels"]))


@needs_canonrec
def test_judicator_prime_fit_resolves_governing_crew_and_kit_only():
    inputs = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario([JUDICATOR]))
    manifest = inputs.manifests_by_side["loyalist"]
    CHECK.assertEqual(manifest["schema_version"], "1.2")
    fit = manifest["vessel_fits"][0]
    CHECK.assertEqual(fit["fit_version"], VESSEL_FIT_VERSION)
    CHECK.assertEqual(
        fit["crew_complement"], {"value": 12000, "certainty": "APPROX", "provenance": "CANON_DIRECT_VESSEL"}
    )
    counts = {a["text"]: a["stated_count"] for a in fit["kit_anchors"]}
    CHECK.assertEqual(counts["Six primary plasma-lance installations: two axial and four arc lances"], 6)
    CHECK.assertEqual(counts["Twelve hardened rapid-deployment cells"], 12)
    CHECK.assertEqual(fit["embarked_forces"]["sentinel_strength"], "UNKNOWN")
    excluded = {item["field"] for item in fit["excluded_fields"]}
    for field in (
        "functional_architecture",
        "combat_defense_architecture",
        "carrier_embarked_craft_architecture",
        "propulsion_power_architecture",
        "derived_capabilities",
        "recovered_profile",
    ):
        CHECK.assertIn(field, excluded)
    roster = {entry["class_id"]: entry for entry in manifest["roster"]}
    class_values = roster["cls_judicator"]["resolved"]["capability_vector"]["values"]
    fit_values = fit["capability_vector"]["values"]
    CHECK.assertEqual(fit_values["carrier_projection"], class_values["carrier_projection"])
    CHECK.assertEqual(fit_values["boarding"], class_values["boarding"])
    for override in fit["capability_vector"]["vessel_overrides"]:
        CHECK.assertTrue(override["matched"])


@needs_canonrec
def test_named_vessel_binds_one_instance_with_provenance():
    inputs = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario([JUDICATOR]))
    vessels = _vessels(inputs)
    prime, generic = vessels["LOY-JUDICATOR-01"], vessels["REB-JUDICATOR-01"]
    CHECK.assertEqual(prime["vessel_id"], "vessel_gu_001")
    CHECK.assertEqual(prime["provenance"]["identity"], "CANON_DIRECT_VESSEL")
    fit = inputs.manifests_by_side["loyalist"]["vessel_fits"][0]
    CHECK.assertEqual(prime["provenance"]["canonrec_vessel_fit_sha256"], fit["resolution_sha256"])
    CHECK.assertNotIn("vessel_id", generic)
    CHECK.assertEqual(generic["provenance"]["identity"], "CANON_DIRECT")
    CHECK.assertGreater(
        prime["physical"]["hull_integrity_milliunits"], generic["physical"]["hull_integrity_milliunits"]
    )
    CHECK.assertEqual(
        prime["capability_q1000"]["carrier_projection_q1000"], generic["capability_q1000"]["carrier_projection_q1000"]
    )
    CHECK.assertEqual(
        inputs.t0["run_identity"]["vessel_fits_by_side"],
        {
            "loyalist": [
                {"ship_id": "LOY-JUDICATOR-01", "vessel_id": "vessel_gu_001", "fit_sha256": fit["resolution_sha256"]}
            ]
        },
    )


@needs_canonrec
def test_two_instances_of_one_class_keep_separate_fits():
    bindings = [_binding("CLASS-VANGUARD-01", 1, "vessel_gu_005"), _binding("CLASS-VANGUARD-01", 3, "vessel_gu_011")]
    vessels = _vessels(resolve_asymmetric_inputs(CANONREC_ROOT, _scenario(bindings)))
    fitted = {sid: v.get("vessel_id") for sid, v in vessels.items() if sid.startswith("LOY-VANGUARD")}
    CHECK.assertEqual(
        fitted,
        {
            "LOY-VANGUARD-01": "vessel_gu_005",
            "LOY-VANGUARD-02": None,
            "LOY-VANGUARD-03": "vessel_gu_011",
            "LOY-VANGUARD-04": None,
        },
    )


@needs_canonrec
@pytest.mark.parametrize(
    "loyalist, rebel, message",
    [
        ([JUDICATOR], [JUDICATOR], "placed more than once"),
        ([JUDICATOR, dict(JUDICATOR, instance=1, vessel_id="vessel_gu_005")], [], "bound twice"),
        ([dict(JUDICATOR, instance=2)], [], "outside 1..1"),
        ([dict(JUDICATOR, class_id="CLASS-NOPE-01")], [], "outside the side roster"),
        ([_binding("CLASS-JUDICATOR-01", 1, "vessel_gu_005")], [], "belongs to class cls_vanguard"),
        ([_binding("CLASS-JUDICATOR-01", 1, "vessel_gu_013")], [], "belongs to class UNSTATED"),
    ],
)
def test_bad_bindings_fail_closed(loyalist, rebel, message):
    with pytest.raises((AsymmetricScenarioError, CanonRecResolutionError), match=message):
        resolve_asymmetric_inputs(CANONREC_ROOT, _scenario(loyalist, rebel))


@needs_canonrec
def test_vessel_must_be_pinned_and_faction_bound():
    resolver = _resolver(["vessel_gu_001"])
    with pytest.raises(CanonRecResolutionError, match="not present in pinned source set"):
        resolver.resolve_vessel("vessel_gu_003", "cls_aegis", "org_galactic_union")
    with pytest.raises(CanonRecResolutionError, match="not bound to authority"):
        resolver.resolve_vessel("vessel_gu_001", "cls_judicator", "polity_prime_construct")
    with pytest.raises(CanonRecResolutionError, match="More vessel fits than roster hulls"):
        resolver.resolve_roster(
            "org_galactic_union",
            [{"class_id": "cls_aegis", "count": 1}],
            [{"vessel_id": "vessel_gu_001", "class_id": "cls_judicator"}],
        )


@needs_canonrec
@pytest.mark.parametrize("allegiance", [None, "", "  "])
def test_vessel_without_allegiance_fails_closed(allegiance):
    resolver = _resolver(["vessel_gu_001"])
    record = resolver._records["vessel_gu_001"]["record"]
    if allegiance is None:
        record.pop("allegiance")
    else:
        record["allegiance"] = allegiance
    with pytest.raises(CanonRecResolutionError, match="states no allegiance"):
        resolver.resolve_vessel("vessel_gu_001", "cls_judicator", "org_galactic_union")


@needs_canonrec
def test_fit_resolution_is_deterministic():
    first = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario([JUDICATOR]))
    second = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario([JUDICATOR]))
    CHECK.assertEqual(first.t0["t0_sha256"], second.t0["t0_sha256"])
    CHECK.assertEqual(sha256_json(first.manifests_by_side), sha256_json(second.manifests_by_side))
