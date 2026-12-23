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

import l1_operator_adjudication as adjudication  # noqa: E402
from l1_operator import OperatorSimulation  # noqa: E402
from l1_operator_model import (  # noqa: E402
    SupplyLine,
    baseline_scenario,
    load_operator_model,
)

RECEIPT = ROOT / "simulation/receipts/ORION_L1__RECEIPT__OPERATOR_SIMULATION__v1.0__2026-12-23.json"
pytestmark = [pytest.mark.unit, pytest.mark.simulation]


def _run(scenario):
    simulation = OperatorSimulation(scenario)
    return simulation, simulation.run()


def _quiet(scenario, **policy):
    """Remove random early departures so personnel arithmetic is exact."""
    settings = {"early_departure_rate_per_year": 0.0, **policy}
    return replace(scenario, personnel=replace(scenario.personnel, **settings))


def test_replay_is_deterministic_and_seed_sensitive():
    first = _run(baseline_scenario(seed=42))[1]
    assert first == _run(baseline_scenario(seed=42))[1]
    assert first["replay_digest"] != _run(baseline_scenario(seed=43))[1]["replay_digest"]


def test_operator_identity_stays_unknown():
    model = load_operator_model()
    assert all(value.startswith("UNKNOWN") for value in model["unknown"].values())


def test_ledger_never_names_the_pilot_or_a_canon_person():
    simulation, _ = _run(baseline_scenario())
    ledger = json.dumps(simulation.events).lower()
    assert "pilot" not in ledger
    assert {event["actor"].split(".")[0] for event in simulation.events} == {"operator", "station"}
    assert all(record.persona_resolution == "minimal" for record in simulation.staffing.personnel.values())


def test_complement_matches_the_governed_staffing_ledger():
    simulation, summary = _run(baseline_scenario())
    change = summary["complement_end"] - summary["complement_start"]
    assert simulation.staffing.human_complement_delta == change
    assert summary["complement_end"] + sum(
        seat not in simulation.occupants for seat in simulation.staffing.seats
    ) == len(simulation.staffing.seats)


def test_sources_as_written_cannot_feed_the_station():
    summary = _run(baseline_scenario())[1]
    assert summary["food_short_days"] > 0


def test_food_draw_and_store_are_conserved():
    base = _quiet(baseline_scenario(days=30), tour_days=5000)
    simulation, summary = _run(replace(base, lines=()))
    drawn = base.food.daily_draw_kg(base.initial_complement) * 30
    assert simulation.totals.food_kg == pytest.approx(base.food.opening_kg - drawn)
    assert summary["food_short_days"] == 0


def test_arrivals_keep_inside_the_documented_transit():
    simulation, _ = _run(baseline_scenario())
    launches = [event["day"] for event in simulation.events if event["kind"] == "launched"]
    arrivals = [event["day"] for event in simulation.events if event["kind"] == "shipment_received"]
    assert arrivals
    assert all(45 <= arrival - launch <= 70 for launch, arrival in zip(launches, arrivals))


def test_cancelled_launch_keeps_the_crew_ashore_not_lost():
    base = baseline_scenario()
    cancelled = replace(base.lines[0], cancelled_launches=(1,))
    simulation, _ = _run(replace(base, lines=(cancelled,)))
    assert [event["index"] for event in simulation.events if event["kind"] == "launch_cancelled"] == [1]
    assert not [event for event in simulation.events if event["kind"] == "crew_joined" and 225 <= event["day"] <= 250]


def test_no_launch_carries_more_people_than_its_seats():
    base = _quiet(baseline_scenario(), crew_seats_per_window=5)
    simulation, _ = _run(base)
    loads = [event["passengers"] for event in simulation.events if event["kind"] == "launched"]
    assert max(loads) == 5


def test_station_can_refuse_growth_the_operator_proposes():
    base = replace(baseline_scenario(), expansion_waves=(12,))
    simulation, summary = _run(base)
    kinds = summary["event_counts"]
    assert kinds["expansion_proposed"] == kinds["expansion_declined"]
    assert "expansion_accepted" not in kinds
    assert len(simulation.staffing.seats) == base.initial_complement


def test_station_accepts_growth_once_food_arrives_often_enough():
    base = replace(baseline_scenario(), expansion_waves=(12,))
    fed = replace(base, lines=(*base.lines, SupplyLine("intermediate", 30)))
    simulation, summary = _run(fed)
    assert summary["event_counts"]["expansion_accepted"] == 1
    assert len(simulation.staffing.seats) == base.initial_complement + 12


def test_passenger_line_carries_people_but_no_stock():
    base = _quiet(baseline_scenario())
    cargo = replace(base.lines[0], carries_crew=False)
    line = SupplyLine("passenger", 180, carries_crew=True, carries_stock=False, crew_seats=14, transit_days=(4, 4))
    simulation, _ = _run(replace(base, lines=(cargo, line)))
    launches = [event for event in simulation.events if event["kind"] == "launched"]
    received = [event for event in simulation.events if event["kind"] == "shipment_received"]
    assert max(event["passengers"] for event in launches if event["line"] == "passenger") == 14
    assert all(event["passengers"] == 0 for event in launches if event["line"] == "major")
    visits = [event for event in received if event["line"] == "passenger"]
    assert visits
    assert all(event["food_stored_kg"] == 0 and event["day"] % 180 == 4 for event in visits)


def test_passenger_line_does_not_count_as_food_cover():
    base = baseline_scenario()
    line = SupplyLine("passenger", 10, carries_crew=True, carries_stock=False)
    assert replace(base, lines=(*base.lines, line)).longest_planned_gap() == base.longest_planned_gap()


def test_shortages_before_the_settling_period_are_not_counted():
    base = _quiet(baseline_scenario(days=120), tour_days=5000)
    cut_off = replace(base, lines=())
    short = _run(cut_off)[1]
    settled = _run(replace(cut_off, settle_days=100))[1]
    assert short["first_food_short_day"] < 100
    assert settled["food_short_days"] == 20


def test_design_studies_are_pinned_and_labelled_as_proposals():
    studies = load_operator_model()["design_studies"]
    assert studies["status"].startswith("PROPOSED")
    assert len(studies["revision"]) == 40
    assert all(item["pull_request"] and len(item["sha256"]) == 64 for item in studies["inputs"].values())


def test_cargo_mass_needs_eleven_typical_loads():
    rows = {row["second_line_interval_days"]: row for row in adjudication.cargo_mass_cases(load_operator_model())}
    assert rows[30]["covers_demand"]
    assert not any(rows[interval]["covers_demand"] for interval in (None, 45, 60))


@pytest.mark.parametrize(
    "change",
    [
        {"days": 0},
        {"initial_complement": 0},
        {"transit_days": (70, 45)},
        {"expansion_waves": (0,)},
        {"lines": (SupplyLine("major", 0),)},
        {"lines": (SupplyLine("passenger", 180, crew_seats=0),)},
        {"lines": (SupplyLine("passenger", 180, transit_days=(4, 3)),)},
        {"settle_days": 1080},
        {"lines": (SupplyLine("major", 10), SupplyLine("major", 20))},
    ],
)
def test_invalid_scenarios_are_rejected(change):
    with pytest.raises(ValueError):
        OperatorSimulation(replace(baseline_scenario(), **change))


def test_committed_receipt_matches_the_code():
    receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
    model = load_operator_model()
    assert receipt["sourced_baseline"] == _run(baseline_scenario(model))[1]
    assert receipt["growth_cases"] == json.loads(json.dumps(adjudication.growth_cases(model)))
    assert receipt["operator_unknowns"] == model["unknown"]


@pytest.mark.slow
def test_full_receipt_replays():
    receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
    assert receipt == json.loads(json.dumps(adjudication.build_receipt()))
