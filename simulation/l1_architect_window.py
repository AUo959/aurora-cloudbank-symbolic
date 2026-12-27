#!/usr/bin/env python3
"""Ask when Varya Lin must have drawn the station's core structural logic, and for which iteration of the station.

Canon says she drew it before Orion was crewed and as an architect outside the crew. When, and for whom, is UNKNOWN.
The build cannot say when she drew it. It can say the last moment the drawing could still have shaped the station.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from math import floor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from l1_builder import YARD, BuilderSimulation
from l1_builder_history import LABOR_MULTIPLES, SEEDS, TEAMS, load_history
from l1_builder_model import MASS_SPLITS, MONTHS_PER_YEAR, BuildScenario, carrier_hours_per_tonne, load_builder_model

EVIDENCE_PATH = Path(__file__).resolve().parents[1] / "config" / "l1_architect_window.json"
UNLIMITED_LAUNCHES = 100_000
UNLIMITED_BUILDERS = 100_000
# A latest date is an extreme. With three seeds it moved a year by luck; with these it stays put.
LATEST_DATE_SEEDS = tuple(range(1, 21))


class DesignedBuild(BuilderSimulation):
    """A build that notes when the design of its core is finished."""

    def _employ(self) -> None:
        super()._employ()
        if self.designed_t >= (self.mass[YARD] + self.mass["core"]) / self.rates.retention:
            self._mark("core_designed")


def load_evidence(path: Path = EVIDENCE_PATH) -> Dict[str, Any]:
    """Load what the records say about the drawing."""
    evidence = json.loads(path.read_text(encoding="utf-8"))
    if evidence.get("layer") != "L1" or evidence.get("canon_status") != "run_state":
        raise ValueError("architect evidence must be L1 run state")
    return evidence


def lead_times(
    model: Dict[str, Any], teams: Sequence[Tuple[int, int]], seeds: Sequence[int] = SEEDS
) -> List[Dict[str, Any]]:
    """Return how long before the first crew each team opens and finishes designing the core."""
    rows = []
    for builders, launches in teams:
        opened, designed = [], []
        for labor in LABOR_MULTIPLES:
            for split in MASS_SPLITS:
                for seed in seeds:
                    hours = carrier_hours_per_tonne(model) * labor
                    build = DesignedBuild(
                        model, BuildScenario(launches, hours, mass_split=split, seed=seed, builders=builders)
                    )
                    build.run()
                    crewed = build.milestones["first_crew_possible"]
                    opened.append(crewed / MONTHS_PER_YEAR)
                    designed.append((crewed - build.milestones["core_designed"]) / MONTHS_PER_YEAR)
        rows.append(
            {
                "builders": builders,
                "launches_per_year": launches,
                "years_from_opening_to_first_crew": [round(min(opened), 1), round(max(opened), 1)],
                "years_from_core_design_to_first_crew": [round(min(designed), 1), round(max(designed), 1)],
            }
        )
    return rows


def without_launch_limits(model: Dict[str, Any]) -> Dict[str, Any]:
    """Return a copy of the model in which lift is ready at once, as secret technology might allow."""
    free = copy.deepcopy(model)
    free["assumptions"]["launch_ramp_years"]["value"] = 1 / MONTHS_PER_YEAR
    return free


def crewed_by(model: Dict[str, Any], history: Dict[str, Any]) -> Dict[str, float]:
    """Return the latest moment each record allows for the prototype's first crew."""
    year, month, _ = map(int, model["evidence"]["B-BREACH"]["value"].split("-"))
    return {
        "a_crew_member_joined_in_2023": history["calendar"]["career"]["joined_station"] + 1.0,
        "people_aboard_at_the_2024_breach": year + month / MONTHS_PER_YEAR,
    }


def last_year(rows: List[Dict[str, Any]], crewed: float) -> int:
    """Return the latest year in which any team could still be settling the core's design."""
    return floor(crewed - min(row["years_from_core_design_to_first_crew"][0] for row in rows))


def iterations(claims: Dict[str, Any], history: Dict[str, Any], settled: Sequence[int]) -> Dict[str, Any]:
    """Set the drawing beside each iteration of the station, taking the record dates as written."""
    held = int(claims["A-HELD"]["value"][:4])
    joined = int(claims["A-JOINED"]["value"][:4])
    station = history["claims"]["H-FIRST-PLATFORMS"]["value"]
    late_century = claims["A-LATE-CENTURY"]["value"]
    return {
        "prototype": {
            "core_design_settled_by": max(settled),
            "years_before_she_joined_the_crew": joined - max(settled),
            "she_was_outside_the_crew": max(settled) < joined,
        },
        "station_from_2081": {
            "drawing_exists_by": held,
            "years_before_first_platforms": station - held,
            "builder_founded": history["claims"]["H-BUILDER"]["founded"],
            "builder_could_have_commissioned_it": held >= late_century,
        },
    }


def build_receipt() -> Dict[str, Any]:
    """Return the complete deterministic record."""
    model, history, evidence = load_builder_model(), load_history(), load_evidence()
    ordinary = lead_times(model, TEAMS)
    free = lead_times(without_launch_limits(model), [(UNLIMITED_BUILDERS, UNLIMITED_LAUNCHES)], LATEST_DATE_SEEDS)
    settled = {
        record: {"ordinary_launches": last_year(ordinary, crewed), "secret_lift": last_year(free, crewed)}
        for record, crewed in crewed_by(model, history).items()
    }
    return {
        "receipt_id": "ORION_L1__RECEIPT__ARCHITECT_WINDOW__v1.0__2026-12-26",
        "layer": "L1",
        "canon_status": "run_state",
        "date_drawn": "UNKNOWN",
        "commissioned_by": "UNKNOWN",
        "ordinary_builds": ordinary,
        "build_without_launch_limits": free[0],
        "prototype_core_design_settled_by": settled,
        "iterations": iterations(
            evidence["claims"], history, [year for row in settled.values() for year in row.values()]
        ),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Write the receipt to standard output."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    sys.stdout.write(json.dumps(build_receipt(), indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
