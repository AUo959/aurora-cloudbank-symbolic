"""Tests for opt-in resupply, repair and air screen (gumas-logistics-v0.1, fidelity packet P6).

Unit tests use small records. Tests that resolve canon run only when
GUMAS_CANONREC_ROOT names a clean CanonRec checkout at the pinned commit.
"""

from __future__ import annotations

import copy
import json
import os
from unittest import TestCase

import pytest

from simulation.runtime.gumas_asymmetric import AsymmetricScenarioError, logistics, resolve_asymmetric_inputs
from simulation.runtime.gumas_asymmetric.logistics import UNKNOWN, apply_logistics, load_logistics_calibration
from simulation.runtime.gumas_damage_disposition.repair import repair_armor
from simulation.runtime.gumas_sensing_weapons.logistics import screen_adjust_q1000, step_resupply

CHECK = TestCase()
CANONREC_ROOT = os.environ.get("GUMAS_CANONREC_ROOT")
needs_canonrec = pytest.mark.skipif(not CANONREC_ROOT, reason="GUMAS_CANONREC_ROOT not set")
CALIBRATION = "simulation/calibration/gumas/GUMAS__CALIBRATION__LOGISTICS__v0.1__2026-12-21.json"
SCENARIO = "simulation/scenarios/gumas/SCENARIO__P17_JUDICATOR_PRIME_LOGISTICS__v0.1__2026-12-21.json"
KM = 1_000_000_000


def _ship(ship_id, side="loyalist", x_km=0, disposition=None, **physical):
    base = {"armor_integrity_milliunits": 10_000, "armor_current_milliunits": 10_000}
    base.update(physical)
    return {
        "ship_id": ship_id,
        "side_id": side,
        "disposition": disposition,
        "position_um": [x_km * KM, 0, 0],
        "physical": base,
        "resources_q1000": {"ammunition": 1000, "energy": 1000, "supply": 1000},
    }


def _fields(name):
    return dict(load_logistics_calibration(CALIBRATION)["functions"][name]["fields"])


@pytest.mark.unit
def test_screen_covers_friendly_ships_in_range_only():
    carrier = _ship("C", air_screen=_fields("air_screen"))
    near, far, enemy = _ship("N", x_km=500), _ship("F", x_km=5_000), _ship("E", side="rebel", x_km=10)
    vessels = {v["ship_id"]: v for v in (carrier, near, far, enemy)}
    CHECK.assertEqual(screen_adjust_q1000(near, vessels), -40)
    CHECK.assertEqual(screen_adjust_q1000(carrier, vessels), -40)
    CHECK.assertEqual(screen_adjust_q1000(far, vessels), 0)
    CHECK.assertEqual(screen_adjust_q1000(enemy, vessels), 0)
    carrier["disposition"] = "destroyed"
    CHECK.assertEqual(screen_adjust_q1000(near, vessels), 0)


@pytest.mark.unit
def test_a_screen_that_would_make_ships_easier_to_hit_is_rejected(tmp_path, monkeypatch):
    calibration = load_logistics_calibration(CALIBRATION)
    calibration.pop("_source")
    path = tmp_path / "calibration.json"
    monkeypatch.setattr(logistics, "repo_file", lambda _: path)
    monkeypatch.setattr(logistics, "repo_relative", str)
    for value, accepted in ((-150, True), (0, True), (1, False), (40, False), (-151, False)):
        changed = copy.deepcopy(calibration)
        changed["functions"]["air_screen"]["fields"]["hit_chance_adjust_q1000"] = value
        path.write_text(json.dumps(changed), encoding="utf-8")
        if accepted:
            load_logistics_calibration("calibration.json")
            continue
        with pytest.raises(AsymmetricScenarioError):
            load_logistics_calibration("calibration.json")


@pytest.mark.unit
def test_resupply_serves_the_neediest_first_and_spends_supply():
    supplier = _ship("S", resupply=_fields("resupply"))
    low, lower = _ship("A", x_km=100), _ship("B", x_km=100)
    low["resources_q1000"].update(ammunition=990, energy=1000)
    lower["resources_q1000"].update(ammunition=900, energy=950)
    vessels = {v["ship_id"]: v for v in (supplier, low, lower)}
    transfers = step_resupply(vessels)
    CHECK.assertEqual(transfers[0]["receiver_ship_id"], "B")
    CHECK.assertEqual(sum(t.get("ammunition", 0) + t.get("energy", 0) for t in transfers), 50)
    CHECK.assertEqual(supplier["resources_q1000"]["supply"], 950)
    CHECK.assertLessEqual(lower["resources_q1000"]["ammunition"], 1000)


@pytest.mark.unit
def test_resupply_never_exceeds_the_cap_or_the_supply():
    supplier = _ship("S", resupply=_fields("resupply"))
    supplier["resources_q1000"]["supply"] = 7
    receiver = _ship("A", x_km=100)
    receiver["resources_q1000"].update(ammunition=995, energy=1000)
    vessels = {"S": supplier, "A": receiver}
    step_resupply(vessels)
    CHECK.assertEqual(receiver["resources_q1000"]["ammunition"], 1000)
    CHECK.assertEqual(supplier["resources_q1000"]["supply"], 2)


@pytest.mark.unit
def test_repair_restores_armor_on_unhit_friendly_ships_in_range():
    repairer = _ship("R", repair_drones=_fields("repair_drones"))
    damaged, hit, far = _ship("D", x_km=100), _ship("H", x_km=100), _ship("F", x_km=5_000)
    for ship in (damaged, hit, far):
        ship["physical"]["armor_current_milliunits"] = 9_000
    vessels = {v["ship_id"]: v for v in (repairer, damaged, hit, far)}
    receipts = repair_armor(vessels, ["H"])
    CHECK.assertEqual([r["ship_id"] for r in receipts], ["D"])
    CHECK.assertEqual(damaged["physical"]["armor_current_milliunits"], 9_050)
    CHECK.assertEqual(hit["physical"]["armor_current_milliunits"], 9_000)


@pytest.mark.unit
def test_no_repairers_means_no_repair_record():
    CHECK.assertEqual(repair_armor({"A": _ship("A")}, []), [])


@pytest.mark.unit
def test_absent_text_is_unknown_and_adds_no_function():
    t0 = {
        "run_identity": {},
        "t0_sha256": "stale",
        "vessels": [
            {"ship_id": "X", "side_id": "loyalist", "canonrec_class_id": "cls_x", "physical": {}, "provenance": {}}
        ],
    }
    out = apply_logistics(t0, {"loyalist": {"cls_x": ["Ablative armor"]}}, {}, load_logistics_calibration(CALIBRATION))
    CHECK.assertEqual(out["vessels"][0]["physical"], {})
    CHECK.assertEqual(out["run_identity"]["logistics"]["ships"][0]["resupply"]["status"], UNKNOWN)
    CHECK.assertNotEqual(out["t0_sha256"], "stale")


@needs_canonrec
def test_functions_come_from_canon_text():
    from simulation.runtime.gumas_asymmetric.scenario import load_scenario

    inputs = resolve_asymmetric_inputs(CANONREC_ROOT, load_scenario(SCENARIO))
    by_function = inputs.t0["run_identity"]["logistics"]["ship_ids_by_function"]
    CHECK.assertEqual(by_function["resupply"], ["LOY-RELIANT-01", "REB-RELIANT-01"])
    CHECK.assertEqual(by_function["repair_drones"], ["LOY-PALISADE-01", "REB-PALISADE-01"])
    CHECK.assertIn("LOY-JUDICATOR-01", by_function["air_screen"])
    CHECK.assertNotIn("REB-JUDICATOR-01", by_function["air_screen"])
