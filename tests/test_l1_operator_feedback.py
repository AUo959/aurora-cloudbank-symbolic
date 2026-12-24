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

import l1_operator_feedback_adjudication as adjudication  # noqa: E402
from l1_operator_cargo_adjudication import cargo_plan, cargo_scenario  # noqa: E402
from l1_operator_feedback import (  # noqa: E402
    EARTH,
    ORDERED,
    SCHEDULED,
    FeedbackOperatorSimulation,
    LocalLink,
    PartPool,
    PartsPlan,
    RuntimeLink,
)
from l1_operator_model import load_operator_model  # noqa: E402
from l1_runtime import OrionL1Runtime  # noqa: E402

RECEIPT = ROOT / "simulation/receipts/ORION_L1__RECEIPT__OPERATOR_FEEDBACK__v1.0__2026-12-24.json"
MODEL = load_operator_model()
POOLS = adjudication.part_pools(MODEL)
pytestmark = [pytest.mark.unit, pytest.mark.simulation]


@pytest.fixture(scope="module")
def recorded():
    return json.loads(RECEIPT.read_text(encoding="utf-8"))


def _case(recorded, supply, shelf, lost=False):
    wanted = (supply, shelf, lost)
    rows = recorded["parts_cases"]
    return next(row for row in rows if (row["supply"], row["shelf_days"], row["one_launch_lost"]) == wanted)


def _simulation(shelf=0, days=200, **changes):
    scenario = replace(cargo_scenario(MODEL, 28, 78), days=days, **changes)
    return FeedbackOperatorSimulation(scenario, cargo_plan(MODEL, 45000), PartsPlan(POOLS, shelf))


def test_committed_receipt_replays(recorded):
    assert json.loads(json.dumps(adjudication.build_receipt())) == recorded


def test_orders_and_half_a_year_of_parts_leave_nothing_waiting(recorded):
    assert _case(recorded, ORDERED, 180)["faults_that_waited"] == [0, 0, 0]
    assert _case(recorded, ORDERED, 180, lost=True)["faults_that_waited"] == [0, 0, 0]


def test_a_fixed_schedule_leaves_longer_waits_than_orders(recorded):
    for shelf in adjudication.SHELVES:
        ordered, scheduled = (_case(recorded, supply, shelf) for supply in (ORDERED, SCHEDULED))
        assert ordered["longest_wait_days"] < scheduled["longest_wait_days"]


def test_a_station_short_of_life_support_parts_refuses_to_grow(recorded):
    bare, stocked = recorded["growth_cases"]
    assert all(set(run["refusals"]) == {"life_support_waiting_for_parts"} for run in bare["by_seed"])
    assert all(len(run["accepted_on_days"]) == 3 and not run["refusals"] for run in stocked["by_seed"])


def test_the_live_station_gives_the_same_result(recorded):
    assert recorded["live_station"]["matches_standalone_run"]


def test_every_part_is_accounted_for():
    run = _simulation(shelf=30, days=400)
    opening = sum(run.shelf.values())
    run.run()
    found = sum(event["kind"] == "fault_found" for event in run.events)
    fitted = sum(len(days) for days in run.waits.values())
    unread = sum(receiver == EARTH and body["kind"] == "part_order" for _, receiver, body in run.link.mail)
    flying = sum(len(parts) for _, parts in run.parts_in_flight)
    assert found == fitted + len(run.waiting)
    assert opening + found == sum(run.shelf.values()) + fitted + flying + len(run.orders) + unread


def test_parts_never_outweigh_the_spares_space():
    run = _simulation()
    run.orders = ["power"] * 5
    assert run._load_parts(800.0) == ["power", "power"]
    assert len(run.orders) == 3


def test_growth_opens_posts_only_after_the_answer_reaches_earth():
    run = _simulation(shelf=180, expansion_waves=(6,))
    seats = []
    for day in range(3):
        run.step(day)
        seats.append(len(run.staffing.seats))
    assert seats == [78, 78, 84]


def test_a_small_food_store_still_refuses_growth():
    run = _simulation(shelf=180, days=120, expansion_waves=(200,))
    run.run()
    reasons = {event["reason"] for event in run.events if event["kind"] == "expansion_declined"}
    assert reasons == {"food_store_too_small"}


def test_mail_is_read_once_and_not_on_the_day_it_is_sent():
    link = LocalLink()
    link.send(3, EARTH, {"kind": "part_order", "system": "power"})
    assert link.collect(3, EARTH) == []
    assert len(link.collect(4, EARTH)) == 1
    assert link.collect(5, EARTH) == []


def test_the_operator_never_writes_as_the_pilot():
    runtime = OrionL1Runtime()
    runtime.init_run(cloudbank_revision="0" * 40, seed=42, persist=False)
    link = RuntimeLink(runtime)
    link.send(0, "station", {"kind": "expansion_proposal", "people": 6, "target": 84})
    message = runtime.state.communications[-1]
    assert message["sender_id"] == "earth.operator"
    assert message["automatic_l1_action"] is False
    runtime.advance(1440)
    assert link.collect(1, "station") == [{"kind": "expansion_proposal", "people": 6, "target": 84}]
    assert runtime.state.character_actions == []


@pytest.mark.parametrize(
    "parts",
    [PartsPlan(POOLS, -1), PartsPlan(POOLS, 0, "guess"), PartsPlan((PartPool("power", 0, 1),), 0)],
)
def test_invalid_parts_plans_are_rejected(parts):
    with pytest.raises(ValueError):
        FeedbackOperatorSimulation(cargo_scenario(MODEL, 28, 78), cargo_plan(MODEL, 45000), parts)
