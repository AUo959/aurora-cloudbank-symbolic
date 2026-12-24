#!/usr/bin/env python3
"""Ask what kind of body could have built Orion's 2020s prototype and kept it secret.

The leak model is Grimes (2016, corrected): each person who knows has the same small chance of exposing it each year.
Nothing here names the builder. It only rules kinds of body in or out.
"""

from __future__ import annotations

import argparse
import json
import sys
from math import exp, log
from typing import Any, Dict, List, Optional, Sequence

from l1_builder import BuilderSimulation
from l1_builder_history import LABOR_MULTIPLES, TEAMS, load_history
from l1_builder_model import MONTHS_PER_YEAR, BuildScenario, carrier_hours_per_tonne, load_builder_model

SHARES_WHO_KNOW = (1.0, 0.1, 0.01)
YEARS_KEPT = (10, 20, 30, 50)
ODDS = (0.5, 0.95)


class WatchedBuild(BuilderSimulation):
    """A build that also records how many people work on it each month."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Start with no staff recorded."""
        super().__init__(*args, **kwargs)
        self.people: List[float] = []

    def _employ(self) -> None:
        super()._employ()
        in_orbit = self.rates.builders if "first_launch" in self.milestones else 0
        self.people.append(self.ground_staff + in_orbit)


def odds_kept(people: Sequence[float], share: float, leak_rate: float) -> float:
    """Return the chance that nobody exposes the work, given the monthly head count and the share who know."""
    hazard = sum(1 - (1 - leak_rate) ** (count * share) for count in people) / MONTHS_PER_YEAR
    return exp(-hazard)


def largest_circle(odds: float, years: int, leak_rate: float) -> int:
    """Return how many people can know for this many years at the given odds of staying secret."""
    return int(log(1 + log(odds) / years) / log(1 - leak_rate))


def build_row(model: Dict[str, Any], rates: Dict[str, float], team: Sequence[int], labor: int) -> Dict[str, Any]:
    """Run one ordinary build and ask how likely it was to stay secret."""
    builders, launches = team
    hours = carrier_hours_per_tonne(model) * labor
    build = WatchedBuild(model, BuildScenario(launches, hours, builders=builders))
    result = build.run()
    return {
        "builders": builders,
        "launches_per_year": launches,
        "labor_multiple": labor,
        "launches": result["launches"],
        "peak_people": round(max(build.people)),
        "odds_kept_secret": {
            name: {str(share): round(odds_kept(build.people, share, rate), 3) for share in SHARES_WHO_KNOW}
            for name, rate in rates.items()
        },
    }


def launch_check(rows: List[Dict[str, Any]], record: Dict[str, int]) -> Dict[str, Any]:
    """Compare the launches a build needs with every orbital launch on the public record."""
    needed = [row["launches"] for row in rows]
    span = [min(needed), max(needed)]
    rates = sorted({row["launches_per_year"] for row in rows})
    return {
        "launches_needed": span,
        "share_of_all_launches_on_record": [round(count / record["all_time"], 2) for count in span],
        "yearly_rates_tested": rates,
        "world_record_year": record["busiest_year"],
        "rates_above_the_world_record": [rate for rate in rates if rate > record["busiest_year"]],
    }


def build_receipt() -> Dict[str, Any]:
    """Return the complete deterministic record."""
    model, secrecy = load_builder_model(), load_history()["prototype_secrecy"]
    rates = {name: row["per_person_per_year"] for name, row in secrecy["leak_rates"].items()}
    rows = [build_row(model, rates, team, labor) for team in TEAMS for labor in LABOR_MULTIPLES]
    return {
        "receipt_id": "ORION_L1__RECEIPT__PROTOTYPE_SECRECY__v1.0__2026-12-24",
        "layer": "L1",
        "canon_status": "run_state",
        "builder": "UNKNOWN",
        "ordinary_builds": rows,
        "launches": launch_check(rows, secrecy["orbital_launches"]),
        "largest_circle_that_can_know": {
            name: {str(odds): {str(years): largest_circle(odds, years, rate) for years in YEARS_KEPT} for odds in ODDS}
            for name, rate in rates.items()
        },
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Write the receipt to standard output."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    sys.stdout.write(json.dumps(build_receipt(), indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
