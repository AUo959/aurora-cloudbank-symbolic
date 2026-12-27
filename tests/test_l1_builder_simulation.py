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
import l1_builder_founding as founding  # noqa: E402
from l1_builder import YARD, BuilderSimulation  # noqa: E402
from l1_builder_model import (  # noqa: E402
    DEPENDENCIES,
    MASS_SPLITS,
    PEOPLE_LAST,
    BuildScenario,
    Draws,
    carrier_hours_per_tonne,
    load_builder_model,
)

RECEIPT = ROOT / "simulation" / "receipts" / "ORION_L1__RECEIPT__BUILDER_INSTITUTION__v1.0__2026-12-24.json"
MODEL = load_builder_model()
STATION_T = MODEL["evidence"]["B-MASS"]["value"]
BASE = BuildScenario(launches_per_year=240, hours_per_tonne=carrier_hours_per_tonne(MODEL) * 10)
pytestmark = [pytest.mark.unit, pytest.mark.simulation]


@pytest.fixture(scope="module")
def recorded():
    return json.loads(RECEIPT.read_text(encoding="utf-8"))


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


@pytest.mark.parametrize("seed", [7, 42, 99])
def test_the_builders_are_supplied_in_every_month_they_live_at_the_yard(seed):
    run = BuilderSimulation(MODEL, replace(BASE, seed=seed))
    owed, late = [], []
    launch = run._launch

    def watched_launch():
        lost = run.launches_lost
        launch()
        owed.append(run.supplies_due_t)
        late.append(run.launches_lost > lost)

    run._launch = watched_launch
    run.run()
    assert run.supplies_t > 0
    assert not any(due > 1e-6 and not lost for due, lost in zip(owed, late))


def test_supplies_fly_even_when_no_hardware_is_ready():
    run = BuilderSimulation(MODEL, BASE)
    run.passed.add(YARD)
    run.launch_credit, run.milestones["first_launch"], run.month = 1.0, 0, 36
    run._launch()
    assert run.on_pad_t == 0
    assert run.launches >= 1
    assert run.supplies_t > 0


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


def test_more_sponsors_outlast_one():
    assert charter.finish_rate(MODEL, 4, 0.05, 240) > charter.finish_rate(MODEL, 1, 0.05, 240)
    assert charter.finish_rate(MODEL, 1, 1e-9, 240) == 1.0


def test_delegates_always_reach_one_of_their_own_proposals():
    proposals = [(True, "none"), (False, "Institute"), (False, "Council")]
    assert {founding.agree(Draws(seed), proposals) for seed in range(50)} == set(proposals)
    assert founding.agree(Draws(1), proposals[:1] * 4) == proposals[0]


def test_a_body_founded_for_wider_work_never_takes_the_stations_name(recorded):
    rows = recorded["body"]["founding"]["outcomes"]
    by_view = {row["delegates_founding_one_station"]: row["takes_the_stations_name"] for row in rows}
    assert by_view[0.0] == 0
    assert by_view[1.0] > by_view[0.5] > by_view[0.25] > 0


def test_a_name_settles_only_when_foundings_agree():
    real = founding.load_cases()
    alike = [
        {**case, "carries_facility_name": True, "names": [{**name, "form": "Institute"} for name in case["names"]]}
        for case in real
    ]
    assert founding.founding_outcomes(alike, 1.0, 40)["settled"]
    assert not founding.founding_outcomes(real, 1.0, 40)["settled"]


def test_the_recorded_study_claims_no_name(recorded):
    assert recorded["body"]["founding"]["settles_on_a_name"] is False
    assert MODEL["unknown"]["name"].startswith("UNKNOWN")
    assert MODEL["unknown"]["member_bodies"].startswith("UNKNOWN")
