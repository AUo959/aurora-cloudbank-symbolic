#!/usr/bin/env python3
"""Test how much the station gains by ordering its own parts and answering Earth's proposals.

Usage: PYTHONPATH=. python simulation/l1_operator_feedback_adjudication.py
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

from l1_operator import OperatorSimulation
from l1_operator_cargo_adjudication import SEEDS, cargo_plan, cargo_scenario
from l1_operator_feedback import (
    ORDERED,
    SCHEDULED,
    STUDY_YEAR_DAYS,
    FeedbackOperatorSimulation,
    LocalLink,
    PartPool,
    PartsPlan,
    RuntimeLink,
)
from l1_operator_model import load_operator_model
from l1_operator_runtime import OperatorRehearsal
from l1_runtime import OrionL1Runtime

INTERVAL_DAYS = 28
LOAD_KG = 45000
PEOPLE = 78
GROWTH = (6, 6, 6)
SHELVES = (0, 60, 120, 180)
CASES = (
    *((supply, shelf, False) for supply in (ORDERED, SCHEDULED) for shelf in SHELVES),
    (ORDERED, SHELVES[-1], True),
)


class RecordedInspections(LocalLink):
    """Replay the inspection days a live station had."""

    def __init__(self, days: Sequence[int]) -> None:
        """Hold the recorded days."""
        super().__init__()
        self.days = set(days)

    def inspected(self, simulation: OperatorSimulation) -> bool:
        """Return whether the live station inspected on this day."""
        return simulation.day in self.days


class WatchedLink(RuntimeLink):
    """A live link that remembers which days the station inspected."""

    def __init__(self, runtime: OrionL1Runtime) -> None:
        """Start with no days recorded."""
        super().__init__(runtime)
        self.days: List[int] = []

    def inspected(self, simulation: OperatorSimulation) -> bool:
        """Record the day when the station inspects."""
        inspected = super().inspected(simulation)
        if inspected:
            self.days.append(simulation.day)
        return inspected


def part_pools(model: Dict[str, Any]) -> Tuple[PartPool, ...]:
    """Build the part pools from the pinned design study."""
    pools = model["design_studies"]["inputs"]["D-PART-POOLS"]["value"]
    return tuple(PartPool(system, row["kg"], row["renewals_per_year"]) for system, row in pools.items())


def parts_case(model: Dict[str, Any], supply: str, shelf: int, lost: bool) -> Dict[str, Any]:
    """Run one way of supplying parts and keep the worst result across seeds."""
    scenario, plan = cargo_scenario(model, INTERVAL_DAYS, PEOPLE, lost), cargo_plan(model, LOAD_KG)
    parts = PartsPlan(part_pools(model), shelf, supply)
    runs = [FeedbackOperatorSimulation(replace(scenario, seed=seed), plan, parts).run() for seed in SEEDS]
    return {
        "supply": supply,
        "shelf_days": shelf,
        "one_launch_lost": lost,
        "faults_found": [run["event_counts"]["fault_found"] for run in runs],
        "faults_that_waited": [run["faults_that_waited"] for run in runs],
        "longest_wait_days": max(max(run["longest_wait_days"].values()) for run in runs),
        "replay_digests": [run["replay_digest"] for run in runs],
    }


def growth_case(model: Dict[str, Any], shelf: int) -> Dict[str, Any]:
    """Propose three waves of growth and record when the station says yes or no."""
    base = replace(cargo_scenario(model, INTERVAL_DAYS, PEOPLE), expansion_waves=GROWTH)
    outcomes = []
    for seed in SEEDS:
        run = FeedbackOperatorSimulation(
            replace(base, seed=seed), cargo_plan(model, LOAD_KG), PartsPlan(part_pools(model), shelf)
        )
        run.run()
        refusals = [event["reason"] for event in run.events if event["kind"] == "expansion_declined"]
        accepted = [event["day"] for event in run.events if event["kind"] == "expansion_accepted"]
        outcomes.append({"refusals": refusals, "accepted_on_days": accepted})
    return {"shelf_days": shelf, "waves_proposed": list(GROWTH), "by_seed": outcomes}


def live_station(model: Dict[str, Any], days: int = STUDY_YEAR_DAYS) -> Dict[str, Any]:
    """Run with the live station, then repeat alone with the same inspection days."""
    scenario = replace(cargo_scenario(model, INTERVAL_DAYS, PEOPLE), days=days, expansion_waves=GROWTH)
    plan, parts = cargo_plan(model, LOAD_KG), PartsPlan(part_pools(model), SHELVES[-1])
    runtime = OrionL1Runtime()
    runtime.init_run(cloudbank_revision="0" * 40, seed=scenario.seed, persist=False)
    link = WatchedLink(runtime)
    joined = OperatorRehearsal(
        runtime, lambda ledger: FeedbackOperatorSimulation(scenario, plan, parts, ledger, link)
    ).run()
    alone = FeedbackOperatorSimulation(scenario, plan, parts, link=RecordedInspections(link.days)).run()
    return {
        "days": days,
        "inspections": len(link.days),
        "messages_through_the_station": len(runtime.state.communications),
        "matches_standalone_run": joined == alone,
        "operator_summary": joined,
    }


def build_receipt(model: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Return the complete deterministic record."""
    model = model or load_operator_model()
    pools = part_pools(model)
    yearly = sum(pool.kg * pool.renewals_per_year for pool in pools)
    return {
        "receipt_id": "ORION_L1__RECEIPT__OPERATOR_FEEDBACK__v1.0__2026-12-24",
        "layer": "L1",
        "canon_status": "run_state",
        "seeds": list(SEEDS),
        "parts_kg_per_year": round(yearly),
        "parts_cases": [parts_case(model, *case) for case in CASES],
        "growth_cases": [growth_case(model, shelf) for shelf in (SHELVES[0], SHELVES[-1])],
        "live_station": live_station(model),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Write the receipt to standard output."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    sys.stdout.write(json.dumps(build_receipt(), indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
