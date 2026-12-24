from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIMULATION_PATH = str(ROOT / "simulation")
if SIMULATION_PATH not in sys.path:
    sys.path.insert(0, SIMULATION_PATH)

import l1_builder_history as history  # noqa: E402

pytestmark = [pytest.mark.unit, pytest.mark.simulation]
RECEIPT = ROOT / "simulation/receipts/ORION_L1__RECEIPT__BUILDER_RECOVERED_HISTORY__v1.0__2026-12-24.json"


@pytest.fixture(scope="module")
def recorded():
    return json.loads(RECEIPT.read_text(encoding="utf-8"))


def test_the_recorded_result_replays_exactly(recorded):
    assert json.loads(json.dumps(history.build_receipt())) == recorded


def test_activation_can_mean_a_working_core_but_not_a_finished_or_crewed_station(recorded):
    dates = recorded["dates"]
    activated = history.load_history()["claims"]["H-FIRST-PLATFORMS"]["value"]
    activated += dates["years_from_first_platforms_to_activation"]
    assert dates["core_verified_by_activation_in_some_builds"]
    assert not dates["whole_station_finished_by_activation_in_some_builds"]
    assert dates["first_crew_possible_between"][0] > activated


def test_the_story_follows_reflex_and_fails_on_the_fleet_clock(recorded):
    assert recorded["dates"]["after_project_reflex"]
    assert not recorded["dates"]["fits_the_fleet_and_readout_clock"]


def test_the_name_is_labelled_recovered_and_no_rejected_name_is_a_claim(recorded):
    story = history.load_history()
    assert recorded["name"]["origin"] == "recovered, not derived"
    claims = json.dumps(story["claims"])
    assert not any(name in claims for name in story["set_aside"])


def test_every_claim_records_when_it_was_said_and_how_the_pilot_answered():
    assert all(claim["said_at"] and claim["response"] for claim in history.load_history()["claims"].values())


def test_a_history_from_another_layer_is_refused(tmp_path):
    path = tmp_path / "history.json"
    path.write_text(json.dumps({"layer": "L2", "canon_status": "run_state"}), encoding="utf-8")
    with pytest.raises(ValueError, match="L1 run state"):
        history.load_history(path)
