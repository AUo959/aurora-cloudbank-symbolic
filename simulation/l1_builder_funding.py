#!/usr/bin/env python3
"""Ask what Orion would have cost to build and supply, and what kinds of sponsor could have paid.

Prices and sponsor sizes are real ones from the 2020s. No record says who paid, and nothing here settles it.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from itertools import islice
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from l1_builder import BuilderSimulation
from l1_builder_charter import absences
from l1_builder_history import LABOR_MULTIPLES, REFERENCE_BUILDERS, SEEDS, TEAMS, activation_months, load_history
from l1_builder_model import (
    MONTHS_PER_YEAR,
    BuildScenario,
    Draws,
    assumption,
    carrier_hours_per_tonne,
    load_builder_model,
    study_input,
)
from l1_operator_model import load_operator_model

FUNDING_PATH = Path(__file__).resolve().parents[1] / "config" / "l1_builder_funding.json"
CADENCE = 240
WITHDRAWALS = 0.02
STUDY_YEAR_DAYS = 360
BILLION = 1e9


class FundingEnded(Exception):
    """Too few sponsors paid for too long, and the institution closed."""


def load_funding(path: Path = FUNDING_PATH) -> Dict[str, Any]:
    """Load the sourced prices and sponsor sizes."""
    funding = json.loads(path.read_text(encoding="utf-8"))
    if funding.get("layer") != "L1" or funding.get("canon_status") != "run_state":
        raise ValueError("funding must be L1 run state")
    return funding


class PricedBuild(BuilderSimulation):
    """A build that keeps an account of what it spends, with no limit on money."""

    def __init__(self, model: Dict[str, Any], scenario: BuildScenario, hour: float, launch: float) -> None:
        """Open the books with nothing spent."""
        super().__init__(model, scenario)
        self.launch_price = launch
        self.staff_price = hour * self.rates.worker_hours / (1 + assumption(model, "support_share"))
        self.yard_price = hour * self.rates.worker_hours * self.rates.builders
        self.spent = {"ground": 0.0, "launches": 0.0, "yard": 0.0}
        self.monthly_spending: List[float] = []

    def _employ(self) -> None:
        super()._employ()
        self.spent["ground"] += self.ground_staff * self.staff_price

    def _launch(self) -> None:
        super()._launch()
        self.spent["launches"] = self.launches * self.launch_price
        if self.launches:
            self.spent["yard"] += self.yard_price
        self.monthly_spending.append(self.total_spent() - sum(self.monthly_spending))

    def total_spent(self) -> float:
        """Return everything spent so far."""
        return sum(self.spent.values())

    def peak_year(self) -> float:
        """Return the most spent in any 12 months."""
        months = self.monthly_spending
        return max(sum(islice(months, start, start + MONTHS_PER_YEAR)) for start in range(len(months)))


class FundedBuild(PricedBuild):
    """A build that can only spend what its sponsors have paid in."""

    def __init__(self, *args: Any, sponsors: Sequence[float], withdrawals: float = 0.0) -> None:
        """Sign up the sponsors, each paying a fixed sum a year while it stays."""
        super().__init__(*args)
        self.sponsors = sponsors
        self.received = 0.0
        self.unfunded_months = 0
        horizon = self.scenario.horizon_years * MONTHS_PER_YEAR
        draws = Draws(f"funding:{self.scenario.seed}")
        replacement = assumption(self.model, "sponsor_replacement_months")
        self.gaps = [absences(draws, withdrawals, replacement, horizon) if withdrawals else [] for _ in sponsors]

    def run(self) -> Dict[str, Any]:
        """Advance until the station is commissioned, the money ends or the horizon is reached."""
        try:
            return super().run()
        except FundingEnded:
            return self.summary()

    def balance(self) -> float:
        """Return money received and not yet spent."""
        return self.received - self.total_spent()

    def _employ(self) -> None:
        """Collect this month's money, then hire no more people than it can pay."""
        self._collect()
        growth = 1 + assumption(self.model, "staff_growth_per_year") / MONTHS_PER_YEAR
        affordable = max(0.0, self.balance() - self._committed()) / self.staff_price
        self.ground_staff = max(self._opening(), min(self.ground_staff, affordable / growth))
        super()._employ()

    def _committed(self) -> float:
        """Return what the loads now ready and the yard's payroll will cost this month."""
        cargo = self.rates.cargo_per_launch()
        flights = self.on_pad_t // cargo
        supplies = self.supplies_due_t + self._supplies_needed()
        if supplies:
            flights = max(flights, math.ceil(supplies / cargo))
        yard = self.yard_price if self.launches or flights else 0.0
        return flights * self.launch_price + yard

    def _collect(self) -> None:
        """Take in the month's contributions, and close if too few sponsors have paid for too long."""
        paying = [not any(start <= self.month < end for start, end in gaps) for gaps in self.gaps]
        self.income = sum(sum_ for sum_, pays in zip(self.sponsors, paying) if pays) / MONTHS_PER_YEAR
        self.received += self.income
        short = sum(paying) / len(paying) < assumption(self.model, "funding_floor")
        self.unfunded_months = self.unfunded_months + 1 if short else 0
        if self.unfunded_months > assumption(self.model, "funding_grace_months"):
            raise FundingEnded

    def _pace(self) -> float:
        """Return the share of the full launch rate that this month's income can sustain."""
        full = self.scenario.launches_per_year / MONTHS_PER_YEAR
        support = 1 + assumption(self.model, "support_share")
        hours = self.rates.cargo_per_launch() * self.scenario.hours_per_tonne
        ground = hours / self.rates.worker_hours * support * self.staff_price
        left = self.income - (self.yard_price if self.launches else 0.0)
        return max(0.0, min(1.0, left / (full * (ground + self.launch_price))))

    def _monthly_need_t(self) -> float:
        return super()._monthly_need_t() * self._pace()

    def _load_ready(self, cargo: float) -> bool:
        """Launch only what the account can still pay for in this month, after the yard's payroll."""
        due = self.yard_price + self.launches * self.launch_price - self.spent["launches"]
        return self.balance() - due >= self.launch_price and super()._load_ready(cargo)


def scenario(model: Dict[str, Any], labor: int, seed: int = 42) -> BuildScenario:
    """Return the reference yard and launch rate at one labor intensity."""
    return BuildScenario(CADENCE, carrier_hours_per_tonne(model) * labor, seed=seed, builders=REFERENCE_BUILDERS)


def cost_row(model: Dict[str, Any], funding: Dict[str, Any], labor: int, price: str) -> Dict[str, Any]:
    """Price one build that never runs short of money."""
    hour = funding["prices"]["dollars_per_labor_hour"]["value"]
    launch = funding["prices"]["dollars_per_launch"]["value"][price]
    build = PricedBuild(model, scenario(model, labor), hour, launch)
    build.run()
    total, length = build.total_spent(), build.month / MONTHS_PER_YEAR
    return {
        "labor_multiple": labor,
        "launch_price": price,
        "billions": {name: round(value / BILLION, 1) for name, value in build.spent.items()},
        "total_billions": round(total / BILLION, 1),
        "years": round(length, 1),
        "average_billions_a_year": round(total / length / BILLION, 1),
        "peak_billions_a_year": round(build.peak_year() / BILLION, 1),
        "average_share_of_world_civil_space": round(
            total / length / funding["world"]["civil_space_budgets"]["value"], 2
        ),
    }


def consortium_row(
    model: Dict[str, Any], funding: Dict[str, Any], allowed: int, name: str, labor: int, price: str
) -> Dict[str, Any]:
    """Run one group of sponsors against one cost case, with members leaving and being replaced."""
    members = [
        funding["sponsors"][kind]["value"] for kind, count in funding["consortia"][name].items() for _ in range(count)
    ]
    hour = funding["prices"]["dollars_per_labor_hour"]["value"]
    launch = funding["prices"]["dollars_per_launch"]["value"][price]
    lengths, reached = [], []
    for seed in SEEDS:
        plan = scenario(model, labor, seed)
        build = FundedBuild(model, plan, hour, launch, sponsors=members, withdrawals=WITHDRAWALS)
        build.run()
        if "commissioned" in build.milestones:
            lengths.append(round(build.month / MONTHS_PER_YEAR, 1))
            reached.append(
                round((build.milestones["full_mass"] - build.milestones["first_launch"]) / MONTHS_PER_YEAR, 1)
            )
    return {
        "consortium": name,
        "billions_a_year_when_all_pay": round(sum(members) / BILLION, 2),
        "labor_multiple": labor,
        "launch_price": price,
        "finished": len(lengths),
        "runs": len(SEEDS),
        "years": [min(lengths), max(lengths)] if lengths else None,
        "years_from_first_launch_to_full_mass": [min(reached), max(reached)] if reached else None,
        "whole_by_the_dossier_date": len(reached) == len(SEEDS) and max(reached) <= allowed,
    }


def activation_cost(model: Dict[str, Any], funding: Dict[str, Any], price: str, months: int) -> Dict[str, Any]:
    """Price the months from first launch to activation for every build whose core is verified in time."""
    hour = funding["prices"]["dollars_per_labor_hour"]["value"]
    launch = funding["prices"]["dollars_per_launch"]["value"][price]
    yearly = []
    for builders, cadence in TEAMS:
        for labor in LABOR_MULTIPLES:
            plan = BuildScenario(cadence, carrier_hours_per_tonne(model) * labor, builders=builders)
            build = PricedBuild(model, plan, hour, launch)
            build.run()
            first = build.milestones["first_launch"]
            if build.gates["core"] - first <= months:
                yearly.append(
                    sum(islice(build.monthly_spending, first - 1, first - 1 + months)) / months * MONTHS_PER_YEAR
                )
    span = [min(yearly), max(yearly)]
    world = funding["world"]["civil_space_budgets"]["value"]
    return {
        "launch_price": price,
        "builds_in_time": len(yearly),
        "builds_tested": len(TEAMS) * len(LABOR_MULTIPLES),
        "billions_a_year": [round(value / BILLION, 1) for value in span],
        "share_of_world_civil_space": [round(value / world, 2) for value in span],
    }


def supply_cost(model: Dict[str, Any], funding: Dict[str, Any]) -> Dict[str, Any]:
    """Price a year of launches carrying the finished station's supplies."""
    demand = load_operator_model()["design_studies"]["inputs"]["D-MASS-DEMAND"]["value"] / 1000
    launches = demand / study_input(model, "D-DELIVERED-SHARE") / study_input(model, "D-LAUNCH-MASS")
    prices = funding["prices"]["dollars_per_launch"]["value"]
    return {
        "tonnes_a_year": round(demand, 1),
        "launches_a_year": round(launches, 1),
        "launch_billions_a_year": {name: round(launches * price / BILLION, 2) for name, price in prices.items()},
        "study_year_days": STUDY_YEAR_DAYS,
    }


def build_receipt() -> Dict[str, Any]:
    """Return the complete deterministic record."""
    model, funding = load_builder_model(), load_funding()
    prices = funding["prices"]["dollars_per_launch"]["value"]
    history = load_history()
    months = activation_months(history)
    allowed = model["evidence"]["B-DOSSIER-CLOCK"]["value"] - history["claims"]["H-FIRST-PLATFORMS"]["value"]
    cases = [(labor, price) for labor in LABOR_MULTIPLES for price in prices]
    return {
        "receipt_id": "ORION_L1__RECEIPT__BUILDER_FUNDING__v1.0__2026-12-26",
        "layer": "L1",
        "canon_status": "run_state",
        "funder": "UNKNOWN",
        "budget": "UNKNOWN",
        "sponsor_withdrawals_per_year": WITHDRAWALS,
        "costs": [cost_row(model, funding, *case) for case in cases],
        "consortia": [
            consortium_row(model, funding, allowed, name, *case) for name in funding["consortia"] for case in cases
        ],
        "years_from_first_platforms_to_the_dossier_date": allowed,
        "working_core_in_2084": [activation_cost(model, funding, price, months) for price in prices],
        "supply": supply_cost(model, funding),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Write the receipt to standard output."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    sys.stdout.write(json.dumps(build_receipt(), indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
