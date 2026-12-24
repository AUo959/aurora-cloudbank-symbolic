from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIMULATION_PATH = str(ROOT / "simulation")
if SIMULATION_PATH not in sys.path:
    sys.path.insert(0, SIMULATION_PATH)

import l1_builder_calendar as calendar  # noqa: E402
from l1_builder_history import load_history  # noqa: E402

pytestmark = [pytest.mark.unit, pytest.mark.simulation]
RECEIPT = ROOT / "simulation/receipts/ORION_L1__RECEIPT__BUILDER_CALENDAR__v1.0__2026-12-24.json"


@pytest.fixture(scope="module")
def recorded():
    return json.loads(RECEIPT.read_text(encoding="utf-8"))


def test_the_recorded_result_replays_exactly(recorded):
    assert json.loads(json.dumps(calendar.build_receipt())) == recorded


def test_the_two_dates_are_quoted_from_the_dossier():
    dossier = json.loads((ROOT / "simulation/ORION_STATION_TECHNICAL_REGISTER_v2.6.json").read_text(encoding="utf-8"))
    text, dates = json.dumps(dossier), load_history()["calendar"]
    assert f"Earth Synclock {dates['synclock']}" in text
    assert dates["document_date"] in text


def test_no_build_fits_the_dates_as_written_and_most_fit_with_the_offset(recorded):
    assert recorded["records_as_written"]["teams_that_fit"] == []
    shifted = recorded["records_with_the_offset"]
    assert len(shifted["teams_that_fit"]) == shifted["teams_tested"] - 1


def test_dates_already_in_the_stations_years_must_not_shift(recorded):
    checks = recorded["dates_that_must_not_shift"].values()
    assert all(check["shift_puts_it_after_the_dossier"] for check in checks)


def test_the_builds_alone_do_not_single_out_the_offset(recorded):
    assert recorded["smallest_offset_that_fits_any_team"] < recorded["dossier"]["offset_years"]


def test_a_fixed_offset_breaks_a_crew_members_career(recorded):
    assert recorded["career_as_written"]["one_lifetime"]
    shifted = recorded["career_with_the_offset"]
    assert not shifted["one_lifetime"]
    assert shifted["age_on_joining"] > 120


def test_station_time_and_real_time_share_a_year(recorded):
    assert recorded["paired_clock"]["years_apart"] == 0


def test_an_earlier_station_would_have_to_start_long_before_its_first_record(recorded):
    assert max(row["start_by"] for row in recorded["earlier_station_must_start_by"]) < 2020


def test_only_the_running_simulation_reading_fits_and_has_a_source(recorded):
    passed = [name for name, checks in recorded["readings"].items() if all(checks.values())]
    assert passed == ["runs_now_and_is_built_later"]
