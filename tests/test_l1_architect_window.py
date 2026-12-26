from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIMULATION_PATH = str(ROOT / "simulation")
if SIMULATION_PATH not in sys.path:
    sys.path.insert(0, SIMULATION_PATH)

import l1_architect_window as window  # noqa: E402

pytestmark = [pytest.mark.unit, pytest.mark.simulation]
RECEIPT = ROOT / "simulation/receipts/ORION_L1__RECEIPT__ARCHITECT_WINDOW__v1.0__2026-12-26.json"


@pytest.fixture(scope="module")
def recorded():
    return json.loads(RECEIPT.read_text(encoding="utf-8"))


def test_the_recorded_result_replays_exactly(recorded):
    assert json.loads(json.dumps(window.build_receipt())) == recorded


def test_the_core_is_always_designed_after_opening_and_before_crew(recorded):
    for row in [*recorded["ordinary_builds"], recorded["build_without_launch_limits"]]:
        opened, designed = row["years_from_opening_to_first_crew"], row["years_from_core_design_to_first_crew"]
        assert 0 < designed[0] < opened[0]
        assert designed[1] < opened[1]


def test_removing_launch_limits_never_makes_the_design_due_earlier(recorded):
    for row in recorded["prototype_core_design_settled_by"].values():
        assert row["ordinary_launches"] <= row["secret_lift"]


def test_the_drawing_precedes_her_joining_the_crew(recorded):
    prototype = recorded["iterations"]["prototype"]
    assert prototype["she_was_outside_the_crew"]
    assert prototype["years_before_she_joined_the_crew"] >= 4


def test_the_later_builder_cannot_have_commissioned_the_drawing(recorded):
    assert not recorded["iterations"]["station_from_2081"]["builder_could_have_commissioned_it"]


def test_the_date_and_the_client_stay_unknown(recorded):
    assert recorded["date_drawn"] == recorded["commissioned_by"] == "UNKNOWN"
