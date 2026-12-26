"""Tests for opt-in multiple weapon mounts (gumas-weapon-mounts-v0.1, fidelity packet P4).

Unit tests use small records. Tests that resolve canon run only when
GUMAS_CANONREC_ROOT names a clean CanonRec checkout at the pinned commit.
"""

from __future__ import annotations

import os
from unittest import TestCase

import pytest

from simulation.runtime.gumas_asymmetric import AsymmetricScenarioError, resolve_asymmetric_inputs
from simulation.runtime.gumas_asymmetric.weapon_mounts import (
    UNKNOWN,
    apply_weapon_mounts,
    build_mounts,
    class_weapons,
    load_weapon_mount_calibration,
    mount_spec,
    read_weapons,
)
from simulation.runtime.gumas_sensing_weapons import kernel, mounts

CHECK = TestCase()
CANONREC_ROOT = os.environ.get("GUMAS_CANONREC_ROOT")
needs_canonrec = pytest.mark.skipif(not CANONREC_ROOT, reason="GUMAS_CANONREC_ROOT not set")

CALIBRATION = "simulation/calibration/gumas/GUMAS__CALIBRATION__WEAPON_MOUNTS__v0.1__2026-12-21.json"
SIZE_CALIBRATION = "simulation/calibration/gumas/GUMAS__CALIBRATION__SIZE_TIER__v0.1__2026-12-19.json"
PD_CALIBRATION = (
    "simulation/calibration/gumas/GUMAS__CALIBRATION__POINT_DEFENSE_AND_TARGET_PROFILE__v0.1__2026-12-20.json"
)
JUDICATOR = {
    "class_id": "CLASS-JUDICATOR-01",
    "instance": 1,
    "vessel_id": "vessel_gu_001",
    "source_path": "canon/L2/entities/mobile_assets/vessel_gu_001.json",
}
NO_WEAPONS = {"kinds": {}, "anchors": [], "source": None}


def _cal():
    return load_weapon_mount_calibration(CALIBRATION)


def _weapons(*texts):
    return {**read_weapons(list(texts), _cal()), "source": "x"}


def _kinds(built):
    return [m["weapon_kind"] for m in built["mounts"]]


@pytest.mark.unit
def test_canon_count_before_the_weapon_term_sets_the_mounts():
    text = "Six primary plasma-lance installations: two axial and four arc lances"
    built = build_mounts("S", _weapons(text), "escort", _cal())
    CHECK.assertEqual(_kinds(built), ["directed_energy"] * 6)
    CHECK.assertEqual(built["count_provenance"], "DERIVED_FROM_CANON_TEXT")
    CHECK.assertEqual(sum(m["firepower_share_permille"] for m in built["mounts"]), 1000)
    CHECK.assertEqual([m["ordinal"] for m in built["mounts"]], [1, 2, 3, 4, 5, 6])


@pytest.mark.unit
def test_every_weapon_kind_in_one_text_is_read_with_its_own_count():
    found = read_weapons(["Six plasma lances, two railguns and missiles"], _cal())
    CHECK.assertEqual(found["kinds"], {"directed_energy": 6, "kinetic": 2, "guided": None})
    CHECK.assertEqual(found["anchors"], ["Six plasma lances, two railguns and missiles"])
    built = build_mounts("S", {**found, "source": "x"}, "capital", _cal())
    CHECK.assertEqual(_kinds(built), ["directed_energy"] * 6 + ["kinetic"] * 2 + ["guided"])
    CHECK.assertEqual(built["count_provenance"], "MIXED")


@pytest.mark.unit
def test_overlapping_terms_name_one_weapon_and_order_follows_the_text():
    CHECK.assertEqual(read_weapons(["Two plasma lances"], _cal())["kinds"], {"directed_energy": 2})
    mixed = read_weapons(["Railgun array and four ion cannons"], _cal())["kinds"]
    CHECK.assertEqual(list(mixed.items()), [("kinetic", None), ("directed_energy", 4)])


@pytest.mark.unit
def test_uncounted_kinds_take_the_size_tier_count():
    built = build_mounts("S", _weapons("Long-range rail cannons"), "capital", _cal())
    CHECK.assertEqual(_kinds(built), ["kinetic"] * 4)
    CHECK.assertEqual(built["count_provenance"], "SCENARIO_LOCAL_CALIBRATION")
    hybrid = build_mounts("S", _weapons("Hybrid energy/projectile weapons"), "light", _cal())
    CHECK.assertEqual(_kinds(hybrid), ["directed_energy", "kinetic"])


@pytest.mark.unit
def test_no_weapon_text_gives_unknown_kind_never_a_guess():
    built = build_mounts("S", NO_WEAPONS, "super_capital", _cal())
    CHECK.assertEqual(_kinds(built), [UNKNOWN] * 6)
    CHECK.assertEqual(built["kind_provenance"], UNKNOWN)


@pytest.mark.unit
def test_defensive_text_names_no_weapon():
    found = read_weapons(["Modular guided-interceptor and anti-missile cells", "AI-coordinated point defense"], _cal())
    CHECK.assertEqual(found["kinds"], {})


@pytest.mark.unit
def test_class_weapons_need_canon_certainty():
    record = {"key_features": ["Twin-linked rapid plasma cannons"]}
    CHECK.assertEqual(class_weapons(record, "CANON", _cal())["kinds"], {"directed_energy": None})
    CHECK.assertEqual(class_weapons(record, "DRAFT", _cal())["kinds"], {})


@pytest.mark.unit
def test_mount_spec_checks_fire_mode_and_missile_assumption():
    CHECK.assertEqual(mount_spec({})["fire_mode"], "massed")
    stated = mount_spec({"fire_mode": "split", "missile_intercept_assumption": {"intercept_q1000": 300, "basis": "t"}})
    CHECK.assertEqual(stated["missile"]["provenance"], "SCENARIO_ASSUMPTION")
    for bad in ({"fire_mode": "volley"}, {"missile_intercept_assumption": {"intercept_q1000": 300}}):
        with pytest.raises(AsymmetricScenarioError):
            mount_spec(bad)


def _t0(pd_status="PRESENT"):
    vessel = {
        "ship_id": "LOY-X-01",
        "side_id": "loyalist",
        "canonrec_class_id": "cls_x",
        "physical": {"firepower_milliunits": 9000},
        "provenance": {},
        "size_tier": {"tier": "escort"},
        "point_defense": {"status": pd_status},
    }
    return {"run_identity": {}, "vessels": [vessel], "t0_sha256": "stale"}


@pytest.mark.unit
def test_missile_rate_lands_only_on_point_defended_ships():
    spec = mount_spec({"missile_intercept_assumption": {"intercept_q1000": 300, "basis": "t"}})
    classes = {"loyalist": {"cls_x": NO_WEAPONS}}
    defended = apply_weapon_mounts(_t0(), classes, {}, _cal(), spec)["vessels"][0]
    CHECK.assertEqual(defended["physical"]["point_defense_missile_intercept_q1000"], 300)
    plain = apply_weapon_mounts(_t0(UNKNOWN), classes, {}, _cal(), spec)
    CHECK.assertNotIn("point_defense_missile_intercept_q1000", plain["vessels"][0]["physical"])
    CHECK.assertNotEqual(plain["t0_sha256"], "stale")


@pytest.mark.unit
def test_phase6_mount_contract_checks():
    good = {"ship_id": "s", "physical": {"weapon_mounts": {"fire_mode": "split", "mounts": [
        {"ordinal": 1, "mount_id": "s.M01", "weapon_kind": "guided", "firepower_share_permille": 600},
        {"ordinal": 2, "mount_id": "s.M02", "weapon_kind": "kinetic", "firepower_share_permille": 400},
    ]}}}
    CHECK.assertEqual(mounts.ship_mounts(good)[0], "split")
    CHECK.assertEqual(mounts.ship_mounts({"ship_id": "s", "physical": {}})[1][0]["mount_id"], None)
    bad = {"ship_id": "s", "physical": {"weapon_mounts": {"fire_mode": "split", "mounts": [
        {"ordinal": 1, "mount_id": "s.M01", "weapon_kind": "guided", "firepower_share_permille": 600},
    ]}}}
    with pytest.raises(mounts.MountError):
        mounts.ship_mounts(bad)


@pytest.mark.unit
def test_split_cost_sums_exactly_and_targets_follow_fire_mode():
    shares = [{"firepower_share_permille": s} for s in (167, 167, 167, 167, 166, 166)]
    CHECK.assertEqual(sum(mounts.split_cost(10, shares)), 10)
    CHECK.assertEqual(mounts.split_cost(10, [{"firepower_share_permille": 1000}]), [10])
    CHECK.assertEqual(mounts.mount_targets("split", ["a", "b"], 5), ["a", "b", "a", "b", "a"])
    CHECK.assertEqual(mounts.mount_targets("massed", ["a", "b"], 3), ["a", "a", "a"])


@pytest.mark.unit
def test_only_guided_mounts_meet_point_defense():
    target = {"physical": {"point_defense_q1000": 1000, "point_defense_missile_intercept_q1000": 400}}
    CHECK.assertEqual(mounts.intercept_rate_q1000({"weapon_kind": "guided"}, target), 400)
    CHECK.assertEqual(mounts.intercept_rate_q1000({"weapon_kind": "directed_energy"}, target), 0)
    no_rate = {"physical": {"point_defense_q1000": 1000}}
    CHECK.assertEqual(mounts.intercept_rate_q1000({"weapon_kind": "guided"}, no_rate), 0)


def _fire_ctx(weapon_mounts=None, target_physical=None):
    shooter_physical = {"firepower_milliunits": 10_000, "effective_weapon_range_m": 1_000_000}
    if weapon_mounts:
        shooter_physical["weapon_mounts"] = weapon_mounts
    shooter = {"ship_id": "A", "fleet_id": "fa", "physical": shooter_physical, "capability_q1000": {"mobility": 0}}
    targets = {
        tid: {
            "ship_id": tid,
            "fleet_id": "fb",
            "physical": dict(target_physical or {}),
            "capability_q1000": {"mobility": 0},
        }
        for tid in ("B", "C")
    }
    commands = {f: {"navigation": "HOLD", "tactical": "MAX_EFFECT_FIRE", "logistics": "SURGE_EXPENDITURE",
                    "decision_sha256": "d"} for f in ("fa", "fb")}
    ctx = {"vessels_by_id": {"A": shooter, **targets}, "commands": commands, "seed_u64": 7, "macrostep": 3,
           "source_sha": "src", "state_sha256": "st"}
    ranked = [
        (900, {"target_ship_id": tid, "distance_um": 1_000, "contact_quality_q1000": 1000, "contact_sha256": tid})
        for tid in ("B", "C")
    ]
    fire = {"shooter": shooter, "command": commands["fa"], "salvo": 1000, "readiness": 1000,
            "ammo_cost": 12, "energy_cost": 8}
    return ctx, fire, ranked


def _mounts_spec(kind, count, mode):
    shares = [1000 // count + (1 if i < 1000 % count else 0) for i in range(count)]
    return {"fire_mode": mode, "mounts": [
        {"ordinal": i + 1, "mount_id": f"A.M{i + 1:02d}", "weapon_kind": kind, "firepower_share_permille": shares[i]}
        for i in range(count)
    ]}


@pytest.mark.unit
def test_unmounted_ship_fires_one_attempt_without_mount_fields():
    ctx, fire, ranked = _fire_ctx()
    out = kernel._fire_mounts(ctx, fire, ranked)
    CHECK.assertEqual(len(out["attempts"]), 1)
    CHECK.assertNotIn("mount_id", out["attempts"][0])
    CHECK.assertNotIn("mount_target_ship_ids", out["selection"])
    CHECK.assertEqual(out["attempts"][0]["ammo_cost_q1000"], 12)


@pytest.mark.unit
def test_mounts_split_the_salvo_and_its_cost():
    ctx, fire, ranked = _fire_ctx(_mounts_spec("kinetic", 4, "split"))
    out = kernel._fire_mounts(ctx, fire, ranked)
    attempts = out["attempts"]
    CHECK.assertEqual([a["target_ship_id"] for a in attempts], ["B", "C", "B", "C"])
    CHECK.assertEqual(out["selection"]["mount_target_ship_ids"], ["B", "C", "B", "C"])
    CHECK.assertEqual(sum(a["ammo_cost_q1000"] for a in attempts), 12)
    CHECK.assertEqual(sum(a["energy_cost_q1000"] for a in attempts), 8)
    CHECK.assertEqual(sum(a["base_effect_milliunits"] for a in attempts), 10_000)
    CHECK.assertEqual(len({a["attempt_id"] for a in attempts}), 4)
    CHECK.assertGreater(len({a["draw_q1000"] for a in attempts}), 1)


@pytest.mark.unit
def test_guided_mounts_are_intercepted_by_a_stated_rate():
    target_physical = {"point_defense_q1000": 1000, "point_defense_missile_intercept_q1000": 1000}
    ctx, fire, ranked = _fire_ctx(_mounts_spec("guided", 3, "massed"), target_physical)
    attempts = kernel._fire_mounts(ctx, fire, ranked)["attempts"]
    CHECK.assertTrue(all(a["intercepted"] and not a["hit"] for a in attempts))
    CHECK.assertTrue(all(a["delivered_effect_milliunits"] == 0 for a in attempts))
    ctx, fire, ranked = _fire_ctx(_mounts_spec("directed_energy", 3, "massed"), target_physical)
    attempts = kernel._fire_mounts(ctx, fire, ranked)["attempts"]
    CHECK.assertTrue(all("intercepted" not in a for a in attempts))


def _scenario(mounts_spec=None, bindings=()):
    def side(items):
        spec = {"authority_id": "org_galactic_union", "composition": "control", "doctrine": {"source": "derived"}}
        if items:
            spec["vessel_bindings"] = [dict(item) for item in items]
        return spec

    scenario = {
        "schema": "aurora://simulation/gumas/asymmetric_scenario/v0.1",
        "scenario_id": "TEST-WEAPON-MOUNTS",
        "version": "0.1",
        "base_scenario": {"baseline_id": "SIM-L2-FR-P17-EQUAL-001", "baseline_version": "1.2"},
        "sides": {"loyalist": side(bindings), "rebel": side(())},
        "size_tiers": {"calibration": SIZE_CALIBRATION},
        "point_defense": {"calibration": PD_CALIBRATION},
    }
    if mounts_spec:
        scenario["weapon_mounts"] = mounts_spec
    return scenario


@needs_canonrec
def test_scenario_without_mounts_has_no_p4_fields():
    vessels = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario()).t0["vessels"]
    CHECK.assertFalse(any("weapon_mounts" in v["physical"] for v in vessels))


@needs_canonrec
def test_judicator_prime_has_six_canon_lance_mounts():
    inputs = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario({"calibration": CALIBRATION}, [JUDICATOR]))
    prime = next(v for v in inputs.t0["vessels"] if v.get("vessel_id") == "vessel_gu_001")
    spec = prime["physical"]["weapon_mounts"]
    CHECK.assertEqual([m["weapon_kind"] for m in spec["mounts"]], ["directed_energy"] * 6)
    record = next(s for s in inputs.t0["run_identity"]["weapon_mounts"]["ships"] if s["ship_id"] == prime["ship_id"])
    CHECK.assertEqual(record["count_provenance"], "DERIVED_FROM_CANON_TEXT")
    CHECK.assertEqual(inputs.t0["run_identity"]["weapon_mounts"]["missile_intercept"]["provenance"], UNKNOWN)


@needs_canonrec
def test_mirrored_control_sides_stay_symmetric():
    vessels = resolve_asymmetric_inputs(CANONREC_ROOT, _scenario({"calibration": CALIBRATION})).t0["vessels"]

    def summary(side):
        return sorted(
            (v["canonrec_class_id"], tuple(m["weapon_kind"] for m in v["physical"]["weapon_mounts"]["mounts"]))
            for v in vessels if v["side_id"] == side
        )

    CHECK.assertEqual(summary("loyalist"), summary("rebel"))
