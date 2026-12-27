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

import l1_operator_cargo_adjudication as adjudication  # noqa: E402
from l1_operator import OperatorSimulation  # noqa: E402
from l1_operator_cargo import (  # noqa: E402
    EVEN_SPLIT,
    LIFE_SUPPORT_FIRST,
    CargoOperatorSimulation,
    CargoPlan,
    share_hold,
)
from l1_operator_model import StationFood, SupplyLine, baseline_scenario, load_operator_model  # noqa: E402
from l1_operator_runtime import OperatorRehearsal  # noqa: E402
from l1_runtime import OrionL1Runtime  # noqa: E402
from l1_runtime_support import GovernanceError  # noqa: E402

RECEIPT = ROOT / "simulation/receipts/ORION_L1__RECEIPT__OPERATOR_CARGO_AND_RUNTIME__v1.0__2026-12-23.json"
MODEL = load_operator_model()
NEEDS = {"food": 6000.0, "water": 2000.0, "spares": 50000.0}
pytestmark = [pytest.mark.unit, pytest.mark.simulation]


def _runtime(**options):
    runtime = OrionL1Runtime()
    runtime.init_run(cloudbank_revision="0" * 40, seed=42, **{"persist": False, **options})
    return runtime


@pytest.mark.parametrize("capacity", [1000.0, 8000.0, 20000.0, 90000.0])
@pytest.mark.parametrize("policy", [LIFE_SUPPORT_FIRST, EVEN_SPLIT])
def test_a_hold_is_never_overfilled_or_oversupplied(capacity, policy):
    loaded = share_hold(NEEDS, capacity, policy)
    assert sum(loaded.values()) <= capacity + 1e-6
    assert all(loaded[kind] <= NEEDS[kind] for kind in NEEDS)


def test_life_support_loads_before_spares():
    assert share_hold(NEEDS, 4000.0, LIFE_SUPPORT_FIRST) == {"food": 3000.0, "water": 1000.0, "spares": 0.0}
    assert share_hold(NEEDS, 10000.0, LIFE_SUPPORT_FIRST)["spares"] == 2000.0


def test_every_kilogram_loaded_is_accounted_for():
    scenario = adjudication.cargo_scenario(MODEL, 28, 78)
    plan = adjudication.cargo_plan(MODEL, 45000)
    run = CargoOperatorSimulation(scenario, plan)
    run.run()
    in_transit = sum(item.food_kg + sum(item.other_kg.values()) for item in run.shipments)
    spares_used = plan.spares_kg_per_day * scenario.days - run.spares_backlog_kg
    drawn = sum(run.loaded_kg.values()) - in_transit - run.surplus_kg - spares_used
    held = run.totals.food_kg + run.water_kg - scenario.food.opening_kg - plan.water.opening_kg
    consumed = drawn - held
    daily = scenario.food.daily_draw_kg(78) + plan.water.daily_draw_kg(78)
    assert 0 < consumed <= daily * scenario.days


def test_a_slow_freight_load_does_not_stop_a_fast_line_from_resupplying():
    lines = (
        SupplyLine("freight", 1000, transit_days=(100, 100)),
        SupplyLine("courier", 1, transit_days=(1, 1)),
    )
    food = StationFood(store_kg=1000.0, opening_kg=1000.0, kg_per_person_day=1.0)
    scenario = replace(baseline_scenario(MODEL, days=90), initial_complement=1, food=food, lines=lines, load_kg=5000.0)
    water = StationFood(store_kg=10.0, opening_kg=10.0, kg_per_person_day=1.0)
    run = CargoOperatorSimulation(scenario, CargoPlan(water=water, spares_kg_per_day=0.0))
    assert run.run()["water_short_days"] == 0


@pytest.mark.parametrize(
    "change",
    [{"policy": "guess"}, {"spares_kg_per_day": -1.0}, {"line_loads": (("intermediate", 0.0),)}],
)
def test_invalid_plans_are_rejected(change):
    plan = replace(adjudication.cargo_plan(MODEL, 5000), **change)
    with pytest.raises(ValueError):
        CargoOperatorSimulation(baseline_scenario(MODEL), plan)


def test_the_station_runtime_does_not_change_the_operator_result():
    scenario = baseline_scenario(MODEL, days=200)
    runtime = _runtime()
    joined = OperatorRehearsal(runtime, lambda ledger: OperatorSimulation(scenario, ledger)).run()
    assert joined == OperatorSimulation(scenario).run()
    assert runtime.state.manifest.tick == 200


def test_personnel_changes_reach_the_governed_station_ledger():
    runtime = _runtime()
    scenario = baseline_scenario(MODEL, days=200)
    rehearsal = OperatorRehearsal(runtime, lambda ledger: OperatorSimulation(scenario, ledger))
    rehearsal.run()
    actions = runtime.state.staffing.actions
    staffing_events = [event for event in runtime.state.events if event["kind"] == "governed_staffing_action"]
    assert actions
    assert len(staffing_events) == len(actions) == len(runtime.state.governance_receipts)
    assert all(receipt.receipt_id.startswith("simulated-") for receipt in runtime.state.governance_receipts)
    assert runtime.state.manifest.population.current_human_crew_complement is None


def test_station_records_what_arrived_but_not_operator_decisions():
    runtime = _runtime()
    scenario = baseline_scenario(MODEL, days=200)
    OperatorRehearsal(runtime, lambda ledger: OperatorSimulation(scenario, ledger)).run()
    subjects = {item.subject for item in runtime.state.station_records if item.subject.startswith("operator:")}
    assert "operator:shipment_received" in subjects
    assert not subjects & {"operator:launched", "operator:personnel_approved"}


def test_rehearsal_refuses_a_persisted_run(tmp_path):
    runtime = _runtime(persist=True, run_root=tmp_path)
    with pytest.raises(GovernanceError):
        OperatorRehearsal(runtime, lambda ledger: OperatorSimulation(baseline_scenario(MODEL), ledger))


def test_rehearsal_refuses_a_run_already_under_way():
    runtime = _runtime()
    runtime.advance()
    with pytest.raises(ValueError):
        OperatorRehearsal(runtime, lambda ledger: OperatorSimulation(baseline_scenario(MODEL), ledger))


def test_committed_receipt_replays():
    receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
    assert receipt == json.loads(json.dumps(adjudication.build_receipt()))
