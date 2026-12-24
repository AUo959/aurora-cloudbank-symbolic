from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIMULATION_PATH = str(ROOT / "simulation")
if SIMULATION_PATH not in sys.path:
    sys.path.insert(0, SIMULATION_PATH)

import l1_builder_adjudication as adjudication  # noqa: E402
import l1_builder_charter as charter  # noqa: E402
from l1_builder import YARD, BuilderSimulation  # noqa: E402
from l1_builder_model import (  # noqa: E402
    DEPENDENCIES,
    MASS_SPLITS,
    PEOPLE_LAST,
    BuildScenario,
    carrier_hours_per_tonne,
    load_builder_model,
)
from l1_builder_name_screen import BUILD_RECEIPT, RECEIPTS, screen_receipt  # noqa: E402

from modules.gumas.naming import NameRegistry, RegistryEntry  # noqa: E402

NAME_RECEIPT = RECEIPTS / "ORION_L1__RECEIPT__BUILDER_NAME_SCREEN__v1.0__2026-12-24.json"
MODEL = load_builder_model()
STATION_T = MODEL["evidence"]["B-MASS"]["value"]
BASE = BuildScenario(launches_per_year=240, hours_per_tonne=carrier_hours_per_tonne(MODEL) * 10)
pytestmark = [pytest.mark.unit, pytest.mark.simulation]


def _registry(*names):
    return NameRegistry(RegistryEntry(name, f"entity_{index}", "FACTION") for index, name in enumerate(names))


@pytest.fixture(scope="module")
def recorded():
    return json.loads(BUILD_RECEIPT.read_text(encoding="utf-8"))


def test_the_recorded_build_study_replays_exactly(recorded):
    assert json.loads(json.dumps(adjudication.build_receipt())) == recorded


@pytest.mark.parametrize("seed", [7, 42, 99])
def test_material_is_conserved_from_factory_to_station(seed):
    run = BuilderSimulation(MODEL, replace(BASE, seed=seed))
    result = run.run()
    launched = run.fabricated_t - run.on_pad_t
    assert run.station_mass() == pytest.approx(STATION_T)
    assert run.installed[YARD] + run.station_mass() + run.in_orbit_t == pytest.approx(launched * run.rates.retention)
    assert result["launches"] * run.rates.cargo_per_launch() >= launched + run.supplies_t - 1e-3


def test_nothing_is_assembled_before_what_it_stands_on_is_verified():
    run = BuilderSimulation(MODEL, BASE)
    while "commissioned" not in run.milestones and run.month < 1800:
        run.month += 1
        run._employ()
        run._launch()
        run._assemble()
        started = {package for package in DEPENDENCIES if run.installed[package] > 0}
        assert all(run.passed.issuperset((YARD, *DEPENDENCIES[package])) for package in started)
        run._verify()
        run.history.append(run.station_mass())
    assert "commissioned" in run.milestones


def test_a_build_that_runs_out_of_time_reports_no_completion():
    result = BuilderSimulation(MODEL, replace(BASE, horizon_years=5)).run()
    assert result["years_to_commissioned"] is None
    assert result["mass_share_at_first_crew"] is None


def test_closing_the_ring_first_contradicts_people_aboard_during_expansion(recorded):
    aboard = {
        (row["order"], row["mass_split"]): row["people_aboard_while_building"] for row in recorded["build_orders"]
    }
    assert all(aboard["livable_core_first", split] for split in MASS_SPLITS)
    assert not any(aboard["ring_first", split] for split in MASS_SPLITS)


@pytest.mark.parametrize(
    "change",
    [
        {"launches_per_year": 0},
        {"mass_split": "guess"},
        {"builders": 0},
        {"order": PEOPLE_LAST[:-1]},
        {"order": ("ring", "core", "docking", "rotating_joint", "power_thermal", "life_support")},
    ],
)
def test_impossible_plans_are_rejected(change):
    with pytest.raises(ValueError):
        BuilderSimulation(MODEL, replace(BASE, **change))


def test_the_name_root_comes_from_the_vessel_records():
    designations = charter.fleet_designations(MODEL)
    assert len(designations) == len(MODEL["fleet_records"])
    assert charter.shared_root(designations.values()) == "Orion Research"
    assert charter.shared_root([*designations.values(), "Lunar Survey Craft"]) == ""


def test_more_sponsors_outlast_one():
    assert charter.finish_rate(MODEL, 4, 0.05, 240) > charter.finish_rate(MODEL, 1, 0.05, 240)
    assert charter.finish_rate(MODEL, 1, 1e-9, 240) == 1.0


def test_the_form_follows_the_funding_result():
    pooled = {row["form"]: row["verdict"] for row in charter.judge_forms(MODEL, True)}
    single = {row["form"]: row["verdict"] for row in charter.judge_forms(MODEL, False)}
    assert [form for form, verdict in pooled.items() if verdict == "implied"] == ["Consortium"]
    assert pooled["Agency"] == "disfavored"
    assert "implied" not in single.values()


def test_a_name_that_canon_already_uses_does_not_pass(tmp_path, recorded):
    receipt = screen_receipt(recorded, _registry("Orion Research Consortium"), tmp_path, "0" * 40)
    assert receipt["derived_name"] is None
    (tmp_path / "record.md").write_text("The Orion Research Consortium is a trade body.", encoding="utf-8")
    assert screen_receipt(recorded, _registry("Other Body"), tmp_path, "0" * 40)["derived_name"] is None


def test_the_recorded_name_follows_from_the_recorded_build(tmp_path, recorded):
    screened = json.loads(NAME_RECEIPT.read_text(encoding="utf-8"))
    replay = screen_receipt(recorded, _registry("Other Body"), tmp_path, "0" * 40)
    assert [row["name"] for row in replay["screens"]] == [row["name"] for row in screened["screens"]]
    assert screened["derived_name"] == replay["derived_name"] == "Orion Research Consortium"
    assert MODEL["unknown"]["member_bodies"].startswith("UNKNOWN")
