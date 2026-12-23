#!/usr/bin/env python3
"""Use the operator simulation to test competing readings of the L1 sources.

Usage: python simulation/l1_operator_adjudication.py [--output PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from l1_operator import OperatorSimulation
from l1_operator_model import (
    OperatorScenario,
    StationFood,
    SupplyLine,
    baseline_scenario,
    load_operator_model,
)

Mapper = Callable[..., Iterable[Any]]

SEEDS = (7, 42, 99, 808, 1453)
ROTATION_SEEDS = SEEDS[:3]
LAUNCH_PHASES = (0, 45, 90, 135)
INTERMEDIATE_INTERVALS = (30, 45, 60, 75, 90, 120)
TOURS = (360, 720, 1080)
SEAT_COUNTS = (12, 18, 24, 40)
# One mid-run launch; the opening phase has settled by then.
CANCELLED_MAJOR = 2
# Midway between two majors, so a major arrival cannot hide the lost launch.
CANCELLED_INTERMEDIATE_DAY = 630


def _run(scenario: OperatorScenario) -> Dict[str, Any]:
    return OperatorSimulation(scenario).run()


def _with_lines(
    scenario: OperatorScenario,
    phase: int,
    intermediate: Optional[int] = None,
    cancel: Optional[str] = None,
) -> OperatorScenario:
    """Place the major line at a phase and optionally add a second food line."""
    major = replace(scenario.lines[0], first_launch_day=phase)
    if cancel == "major":
        major = replace(major, cancelled_launches=(CANCELLED_MAJOR,))
    lines = [major]
    if intermediate is not None:
        cancelled = (CANCELLED_INTERMEDIATE_DAY // intermediate,) if cancel == "intermediate" else ()
        lines.append(SupplyLine("intermediate", intermediate, cancelled_launches=cancelled))
    return replace(scenario, lines=tuple(lines))


def _food_outcome(
    scenario: OperatorScenario,
    intermediate: Optional[int] = None,
    cancel: Optional[str] = None,
) -> Dict[str, Any]:
    """Score one reading at its best launch phase and across every phase."""
    phases = []
    for phase in LAUNCH_PHASES:
        placed = _with_lines(scenario, phase, intermediate, cancel)
        runs = [_run(replace(placed, seed=seed)) for seed in SEEDS]
        phases.append(
            {
                "first_launch_day": phase,
                "runs_without_shortage": sum(run["food_short_days"] == 0 for run in runs),
                "worst_short_days": max(run["food_short_days"] for run in runs),
                "min_food_cover_days": min(run["min_food_cover_days"] for run in runs),
            }
        )
    best = min(phases, key=lambda item: (item["worst_short_days"], -item["min_food_cover_days"]))
    return {
        "best_phase": best,
        "runs_per_phase": len(SEEDS),
        "holds_at_best_phase": best["worst_short_days"] == 0,
        "holds_at_every_phase": all(item["worst_short_days"] == 0 for item in phases),
        "worst_short_days_any_phase": max(item["worst_short_days"] for item in phases),
    }


def _store_days(food: StationFood, days: float) -> StationFood:
    """Add a protected food reserve on top of the documented store."""
    extra = food.store_kg / 90 * days
    return replace(food, store_kg=food.store_kg + extra, opening_kg=food.opening_kg + extra)


def food_readings(model: Dict[str, Any], mapper: Mapper = map) -> List[Dict[str, Any]]:
    """Test what the self-sufficiency and reserve figures can mean for food."""
    base = baseline_scenario(model)
    share = model["evidence"]["E-SELF-SUFFICIENT"]["value"]
    reserve = model["evidence"]["E-RESERVE-180"]["value"]
    all_local = replace(base.food, local_kg_per_day=0.0, local_share=share)
    eaten = base.initial_complement * base.food.kg_per_person_day
    readings: Tuple[Tuple[str, OperatorScenario, Optional[str]], ...] = (
        ("major_launches_only", base, None),
        (
            "87_percent_includes_food",
            replace(base, food=all_local),
            f"Hydroponics yields 12 kg a week, {base.food.local_kg_per_day / eaten:.1%} of food eaten",
        ),
        (
            "separate_180_day_food_reserve",
            replace(base, food=_store_days(base.food, reserve)),
            "The readout gives the food reserve as 90 days",
        ),
    )
    scenarios = [scenario for _, scenario, _ in readings]
    none = [None] * len(readings)
    nominal = mapper(_food_outcome, scenarios)
    cancelled = mapper(_food_outcome, scenarios, none, ["major"] * len(readings))
    return [
        {
            "reading": name,
            "source_conflict": conflict,
            "nominal": plain,
            "one_major_launch_cancelled": stressed,
        }
        for (name, _, conflict), plain, stressed in zip(readings, nominal, cancelled)
    ]


def intermediate_line_sweep(model: Dict[str, Any], mapper: Mapper = map) -> List[Dict[str, Any]]:
    """Find how often a second food line must fly to keep the station fed."""
    base = [baseline_scenario(model)] * len(INTERMEDIATE_INTERVALS)
    results = [
        mapper(_food_outcome, base, INTERMEDIATE_INTERVALS, [cancel] * len(base))
        for cancel in (None, "major", "intermediate")
    ]
    return [
        {
            "interval_days": interval,
            "nominal": nominal,
            "one_major_launch_cancelled": major,
            "one_intermediate_launch_cancelled": intermediate,
        }
        for interval, nominal, major, intermediate in zip(INTERMEDIATE_INTERVALS, *results)
    ]


def _rotation_row(base: OperatorScenario, tour: int, seats: int) -> Dict[str, Any]:
    """Return the share of person-days served beyond the planned tour."""
    policy = replace(base.personnel, tour_days=tour, crew_seats_per_window=seats)
    runs = [_run(replace(base, personnel=policy, seed=seed)) for seed in ROTATION_SEEDS]
    person_days = base.initial_complement * base.days
    late = sum(run["overdue_person_days"] for run in runs) / (len(runs) * person_days)
    return {"tour_days": tour, "crew_seats": seats, "overdue_share": round(late, 4)}


def rotation_sweep(model: Dict[str, Any], mapper: Mapper = map) -> List[Dict[str, Any]]:
    """Measure how late reliefs run for each tour length and seat count."""
    base = _with_lines(baseline_scenario(model, days=2160), 0, 45)
    pairs = [(tour, seats) for tour in TOURS for seats in SEAT_COUNTS]
    tours, seat_counts = zip(*pairs)
    return list(mapper(_rotation_row, [base] * len(pairs), tours, seat_counts))


def _growth_run(scenario: OperatorScenario) -> Dict[str, Any]:
    """Run one growth scenario and report when the station filled."""
    simulation = OperatorSimulation(scenario)
    summary = simulation.run()
    joined = [
        item["day"] for item in simulation.events if item["kind"] == "crew_joined" and item["reason"] == "expansion"
    ]
    declined = [item for item in simulation.events if item["kind"] == "expansion_declined"]
    return {
        "scenario": scenario.name,
        "start": scenario.initial_complement,
        "target": scenario.initial_complement + sum(scenario.expansion_waves),
        "posts_filled_by_expansion": len(joined),
        "last_expansion_arrival_day": max(joined, default=None),
        "first_refusal": declined[0] if declined else None,
        "food_short_days": summary["food_short_days"],
        "replay_digest": summary["replay_digest"],
    }


def growth_cases(model: Dict[str, Any], mapper: Mapper = map) -> List[Dict[str, Any]]:
    """Let the operator propose growth and record what the station answers."""
    base = baseline_scenario(model, days=2160)
    residential = replace(base, expansion_waves=(12, 12, 10))
    founding = replace(base, initial_complement=4, expansion_waves=(6, 5, 7, 4, 9, 1, 6))
    cases = (
        replace(_with_lines(residential, 0), name="grow_to_112_major_only"),
        replace(_with_lines(residential, 0, 60), name="grow_to_112_intermediate_60"),
        replace(_with_lines(residential, 0, 30), name="grow_to_112_intermediate_30"),
        replace(_with_lines(founding, 0, 45), name="recovered_waves_one_at_a_time"),
        replace(
            _with_lines(replace(founding, expansion_waves=(38,)), 0, 45),
            name="same_people_one_wave",
        ),
    )
    return list(mapper(_growth_run, cases))


def build_receipt(model: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Run every test and return the complete deterministic record."""
    model = model or load_operator_model()
    sections = {
        "food_readings": food_readings,
        "intermediate_line_sweep": intermediate_line_sweep,
        "rotation_sweep": rotation_sweep,
        "growth_cases": growth_cases,
    }
    with ProcessPoolExecutor() as pool:
        results = {name: build(model, pool.map) for name, build in sections.items()}
    return {
        "receipt_id": "ORION_L1__RECEIPT__OPERATOR_SIMULATION__v1.0__2026-12-23",
        "layer": "L1",
        "canon_status": "run_state",
        "execution_mode": "l1_simulated_institutional_rehearsal",
        "canonrec_revision": model["canonrec_revision"],
        "seeds": list(SEEDS),
        "rotation_seeds": list(ROTATION_SEEDS),
        "launch_phases": list(LAUNCH_PHASES),
        "assumptions": {key: item["value"] for key, item in model["assumptions"].items()},
        "operator_unknowns": model["unknown"],
        "sourced_baseline": _run(baseline_scenario(model)),
        **results,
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
