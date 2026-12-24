#!/usr/bin/env python3
"""Test ways for the station's 2020s dates and its 2081 construction both to be true.

The Pilot, 2026-12-24: "think of Orion's station as existing throughout a cross-section of space-time".
Four readings are compared: one calendar as written, a fixed offset taken from the v2.6 dossier's two dates, an earlier
station that stood before the 2081 one, and a station that runs now as a simulation and is built later. Each is tested
against the build simulation, one crew member's career, and a record that gives station time and real time together.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from math import floor
from typing import Any, Dict, List, Optional, Sequence

from l1_builder_history import activation_months, build_timings, load_history
from l1_builder_model import DAYS_PER_MONTH, MONTHS_PER_YEAR, load_builder_model

DAYS_PER_YEAR = DAYS_PER_MONTH * MONTHS_PER_YEAR


def synclock_offset(calendar: Dict[str, Any]) -> Dict[str, Any]:
    """Read the dossier's two dates against each other."""
    year, day = map(int, calendar["synclock"].split("."))
    written = date.fromisoformat(calendar["document_date"])
    day_number = written.timetuple().tm_yday
    return {
        "synclock": calendar["synclock"],
        "document_date": calendar["document_date"],
        "document_day_number": day_number,
        "days_apart_read_as_a_day_number": abs(day - day_number),
        "days_apart_read_as_a_decimal_year": round(abs(day / 1000 * DAYS_PER_YEAR - day_number)),
        "chance_of_so_close_a_day_by_luck": round((2 * abs(day - day_number) + 1) / DAYS_PER_YEAR, 3),
        "offset_years": year - written.year,
    }


def _year(value: str) -> float:
    """Return a date as a decimal year."""
    day = date.fromisoformat(value)
    return day.year + (day.timetuple().tm_yday - 1) / DAYS_PER_YEAR


def fits(evidence: Dict[str, Any], row: Dict[str, Any], start: int, offset: int) -> bool:
    """Return whether every run of one team has people aboard by the expansion and full mass by the readout."""
    aboard = start + row["years_to_first_crew"][1] <= _year(evidence["B-EXPANSION"]["value"]) + offset
    finished = start + row["years_to_full_mass"][1] <= _year(evidence["B-READOUT-DATE"]["value"]) + offset
    return aboard and finished


def offset_result(evidence: Dict[str, Any], timings: List[Dict[str, Any]], start: int, offset: int) -> Dict[str, Any]:
    """List the teams whose build agrees with the dated records at one offset."""
    passed = [[row["builders"], row["launches_per_year"]] for row in timings if fits(evidence, row, start, offset)]
    return {
        "offset_years": offset,
        "teams_that_fit": passed,
        "teams_tested": len(timings),
        "expansion": round(_year(evidence["B-EXPANSION"]["value"]) + offset, 1),
        "readout": round(_year(evidence["B-READOUT-DATE"]["value"]) + offset, 1),
    }


def smallest_offset(evidence: Dict[str, Any], timings: List[Dict[str, Any]], start: int) -> int:
    """Return the least offset at which any team fits."""
    offset = 0
    while not any(fits(evidence, row, start, offset) for row in timings):
        offset += 1
    return offset


def own_year_checks(evidence: Dict[str, Any], start: int, offset: int) -> Dict[str, Any]:
    """Shift the dates already given in the station's own years, to show that the offset must not touch them."""
    dossier = evidence["B-DOSSIER-CLOCK"]["value"]
    own = {"project_reflex": evidence["B-REFLEX"]["value"], "first_platforms": start}
    return {
        name: {
            "as_written": year,
            "if_shifted": year + offset,
            "shift_puts_it_after_the_dossier": year + offset > dossier,
        }
        for name, year in own.items()
    }


def career_check(career: Dict[str, Any], offset: int) -> Dict[str, Any]:
    """Follow one person from real programs, whose dates cannot move, to a station whose dates move by the offset."""
    joined = career["joined_station"] + offset
    return {
        "left_real_programs": career["on_real_world_programs"][1],
        "joined_station": joined,
        "age_on_joining": joined - career["born"],
        "one_lifetime": joined - career["on_real_world_programs"][1] <= 1,
    }


def paired_clock_offset(clock: Dict[str, str]) -> Dict[str, Any]:
    """Return how far station time ran from real time in the one record that gives both."""
    station, real = (datetime.fromisoformat(clock[key]) for key in ("station", "real"))
    return {"years_apart": station.year - real.year, "minutes_apart": round((station - real).total_seconds() / 60)}


def earlier_station_starts(
    evidence: Dict[str, Any], timings: List[Dict[str, Any]], joined: int
) -> List[Dict[str, Any]]:
    """Return the latest year each team could start and still have a crewed station in 2023, complete in 2025."""
    readout = _year(evidence["B-READOUT-DATE"]["value"])
    return [
        {
            "builders": row["builders"],
            "launches_per_year": row["launches_per_year"],
            "start_by": floor(min(joined - row["years_to_first_crew"][1], readout - row["years_to_full_mass"][1])),
        }
        for row in timings
    ]


def readings(offset_fits: Dict[int, bool], careers: Dict[int, Dict[str, Any]], offset: int) -> Dict[str, Any]:
    """Judge each way of reading the dates.

    The first two are computed. The last two free the 2020s dates from the 2081 build, so they fit both checks by
    design, and what separates them is whether any record supports them.
    """
    return {
        "one_calendar_as_written": {
            "construction_fits": offset_fits[0],
            "career_fits": careers[0]["one_lifetime"],
            "has_a_source": True,
        },
        "fixed_offset": {
            "construction_fits": offset_fits[offset],
            "career_fits": careers[offset]["one_lifetime"],
            "has_a_source": True,
        },
        "earlier_station": {"construction_fits": True, "career_fits": True, "has_a_source": False},
        "runs_now_and_is_built_later": {"construction_fits": True, "career_fits": True, "has_a_source": True},
    }


def build_receipt() -> Dict[str, Any]:
    """Return the complete deterministic record."""
    model, history = load_builder_model(), load_history()
    evidence, start = model["evidence"], history["claims"]["H-FIRST-PLATFORMS"]["value"]
    timings = build_timings(model, activation_months(history))
    dates = history["calendar"]
    derived = synclock_offset(dates)
    shifts = (0, derived["offset_years"])
    results = {shift: offset_result(evidence, timings, start, shift) for shift in shifts}
    careers = {shift: career_check(dates["career"], shift) for shift in shifts}
    return {
        "receipt_id": "ORION_L1__RECEIPT__BUILDER_CALENDAR__v1.0__2026-12-24",
        "layer": "L1",
        "canon_status": "run_state",
        "dossier": derived,
        "records_as_written": results[0],
        "records_with_the_offset": results[derived["offset_years"]],
        "career_as_written": careers[0],
        "career_with_the_offset": careers[derived["offset_years"]],
        "paired_clock": paired_clock_offset(dates["paired_clock"]),
        "earlier_station_must_start_by": earlier_station_starts(evidence, timings, dates["career"]["joined_station"]),
        "readings": readings(
            {shift: bool(result["teams_that_fit"]) for shift, result in results.items()}, careers, shifts[1]
        ),
        "dates_that_must_not_shift": own_year_checks(evidence, start, derived["offset_years"]),
        "smallest_offset_that_fits_any_team": smallest_offset(evidence, timings, start),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Write the receipt to standard output."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    sys.stdout.write(json.dumps(build_receipt(), indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
