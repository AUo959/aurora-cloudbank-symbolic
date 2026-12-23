#!/usr/bin/env python3
"""Test what the operator's launches can carry when every need shares the hold.

Usage: PYTHONPATH=. python simulation/l1_operator_cargo_adjudication.py [--output PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from l1_operator import OperatorSimulation
from l1_operator_cargo import EVEN_SPLIT, LIFE_SUPPORT_FIRST, CargoOperatorSimulation, CargoPlan
from l1_operator_model import OperatorScenario, StationFood, SupplyLine, baseline_scenario, load_operator_model
from l1_operator_runtime import OperatorRehearsal
from l1_runtime import OrionL1Runtime

SEEDS = (7, 42, 99)
SECOND_LINE = "intermediate"
STUDY_YEAR_DAYS = 360
LOST_LAUNCH_DAY = 630
Case = Tuple[str, Optional[int], float, str, int, bool]
# (name, second-line interval, second-line load in kg, policy, people aboard, lose one launch)
CASES: Tuple[Case, ...] = (
    ("major_launches_only", None, 0, LIFE_SUPPORT_FIRST, 78, False),
    ("load_5t", 28, 5000, LIFE_SUPPORT_FIRST, 78, False),
    ("load_15t", 28, 15000, LIFE_SUPPORT_FIRST, 78, False),
    ("load_30t", 28, 30000, LIFE_SUPPORT_FIRST, 78, False),
    ("load_35t", 28, 35000, LIFE_SUPPORT_FIRST, 78, False),
    ("load_45t", 28, 45000, LIFE_SUPPORT_FIRST, 78, False),
    ("even_split_5t", 28, 5000, EVEN_SPLIT, 78, False),
    ("even_split_45t", 28, 45000, EVEN_SPLIT, 78, False),
    ("lost_launch_28_days", 28, 45000, LIFE_SUPPORT_FIRST, 78, True),
    ("lost_launch_14_days", 14, 20000, LIFE_SUPPORT_FIRST, 78, True),
    ("people_48", 28, 45000, LIFE_SUPPORT_FIRST, 48, False),
    ("people_112", 28, 45000, LIFE_SUPPORT_FIRST, 112, False),
)


def cargo_plan(model: Dict[str, Any], load_kg: Optional[float] = None, policy: str = LIFE_SUPPORT_FIRST) -> CargoPlan:
    """Build the water and spares accounts from the pinned design studies."""
    study = {key: item["value"] for key, item in model["design_studies"]["inputs"].items()}
    working = float(study["D-WATER-WORKING"])
    water = StationFood(working, working, study["D-WATER-FLOW"] * (1 - study["D-WATER-RECOVERY"]))
    loads = ((SECOND_LINE, load_kg),) if load_kg else ()
    return CargoPlan(water, study["D-SPARES"] / STUDY_YEAR_DAYS, loads, policy)


def cargo_scenario(model: Dict[str, Any], interval: Optional[int], people: int, lost: bool = False) -> OperatorScenario:
    """Fly the majors and an optional second line, judged after the first deliveries land."""
    base = baseline_scenario(model)
    lines = base.lines
    if interval:
        cancelled = (LOST_LAUNCH_DAY // interval,) if lost else ()
        lines = (*lines, SupplyLine(SECOND_LINE, interval, cancelled_launches=cancelled))
    settle = base.transit_days[1] + (interval or 0)
    return replace(base, lines=lines, initial_complement=people, settle_days=settle)


def _worst_results(runs: List[Dict[str, Any]], pipeline_kg: float) -> Dict[str, Any]:
    """Keep the worst value of each measure across seeds."""
    backlog = max(run["spares_backlog_kg"] for run in runs)
    return {
        "worst_food_short_days": max(run["food_short_days"] for run in runs),
        "worst_water_short_days": max(run["water_short_days"] for run in runs),
        "worst_spares_backlog_kg": backlog,
        "worst_spares_met_share": min(run["spares_met_share"] for run in runs),
        "spares_keep_up": backlog <= pipeline_kg,
        "replay_digests": [run["replay_digest"] for run in runs],
    }


def cargo_case(model: Dict[str, Any], case: Case) -> Dict[str, Any]:
    """Run one case and keep the worst result across seeds."""
    name, interval, load, policy, people, lost = case
    scenario = cargo_scenario(model, interval, people, lost)
    plan = cargo_plan(model, load or None, policy)
    runs = [CargoOperatorSimulation(replace(scenario, seed=seed), plan).run() for seed in SEEDS]
    # Spares still on order for one interval plus one transit are not a growing backlog.
    pipeline = plan.spares_kg_per_day * (scenario.transit_days[1] + (interval or scenario.lines[0].interval_days))
    row = {
        "case": name,
        "second_line_interval_days": interval,
        "second_line_load_kg": load or None,
        "policy": policy,
        "people": people,
        "one_launch_lost": lost,
    }
    return {**row, **_worst_results(runs, pipeline)}


def runtime_rehearsal(model: Dict[str, Any], days: int = 360) -> Dict[str, Any]:
    """Run the operator with the live station runtime and compare it with a standalone run."""
    scenario = replace(cargo_scenario(model, 28, 78), days=days)
    plan = cargo_plan(model, 45000)
    runtime = OrionL1Runtime()
    runtime.init_run(cloudbank_revision="0" * 40, seed=scenario.seed, persist=False)
    joined = OperatorRehearsal(runtime, lambda ledger: CargoOperatorSimulation(scenario, plan, ledger)).run()
    alone: OperatorSimulation = CargoOperatorSimulation(scenario, plan)
    return {
        "days": days,
        "station_ticks": runtime.state.manifest.tick,
        "matches_standalone_run": joined == alone.run(),
        "station_staffing": runtime.state.world_state["population"]["run_staffing"],
        "governance_receipts_simulated": len(runtime.state.governance_receipts),
        "operator_summary": joined,
    }


def build_receipt(model: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Return the complete deterministic record."""
    model = model or load_operator_model()
    # Forked workers inherit the coverage tracer of a test session and run many times slower.
    with ProcessPoolExecutor(mp_context=get_context("spawn")) as pool:
        rehearsal = pool.submit(runtime_rehearsal, model)
        cases = list(pool.map(partial(cargo_case, model), CASES))
        rehearsed = rehearsal.result()
    return {
        "receipt_id": "ORION_L1__RECEIPT__OPERATOR_CARGO_AND_RUNTIME__v1.0__2026-12-23",
        "layer": "L1",
        "canon_status": "run_state",
        "execution_mode": "l1_simulated_institutional_rehearsal",
        "canonrec_revision": model["canonrec_revision"],
        "design_studies": {key: model["design_studies"][key] for key in ("status", "repository", "revision")},
        "seeds": list(SEEDS),
        "cargo_cases": cases,
        "runtime_rehearsal": rehearsed,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Write the receipt to a file or standard output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write the receipt here instead of standard output")
    arguments = parser.parse_args(argv)
    rendered = json.dumps(build_receipt(), indent=2, sort_keys=True) + "\n"
    if arguments.output is None:
        sys.stdout.write(rendered)
    else:
        arguments.output.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
