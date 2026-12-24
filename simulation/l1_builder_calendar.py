#!/usr/bin/env python3
"""Test whether one offset reconciles the station's dated records with the history of its builder.

The Pilot, 2026-12-24: "think of Orion's station as existing throughout a cross-section of space-time".
Here that means one station whose records can carry the reader's year or its own. The v2.6 dossier gives itself one date
of each kind. If its Synclock is a year and a day number, the pair fixes the offset. That offset is then tested against
records that played no part in setting it, and against the two dates that are already in the station's own years.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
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


def build_receipt() -> Dict[str, Any]:
    """Return the complete deterministic record."""
    model, history = load_builder_model(), load_history()
    evidence, start = model["evidence"], history["claims"]["H-FIRST-PLATFORMS"]["value"]
    timings = build_timings(model, activation_months(history))
    derived = synclock_offset(history["calendar"])
    return {
        "receipt_id": "ORION_L1__RECEIPT__BUILDER_CALENDAR__v1.0__2026-12-24",
        "layer": "L1",
        "canon_status": "run_state",
        "dossier": derived,
        "records_as_written": offset_result(evidence, timings, start, 0),
        "records_with_the_offset": offset_result(evidence, timings, start, derived["offset_years"]),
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
