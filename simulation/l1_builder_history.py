#!/usr/bin/env python3
"""Test a recovered founding story of Orion's builder against the build simulation and the dated records.

The story was found in an old chat export, not produced here. The simulation can reject it or leave it standing.
It cannot prove it, and a name that survives is a recovered name rather than a derived one.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from l1_builder import BuilderSimulation
from l1_builder_adjudication import CADENCES, LABOR_MULTIPLES, SEEDS, YARDS
from l1_builder_founding import FOUNDINGS, found, load_cases, rename_rate
from l1_builder_model import (
    MASS_SPLITS,
    MONTHS_PER_YEAR,
    BuildScenario,
    Draws,
    carrier_hours_per_tonne,
    load_builder_model,
)

HISTORY_PATH = Path(__file__).resolve().parents[1] / "config" / "l1_builder_history.json"
REFERENCE_BUILDERS = 400
TEAMS = (*((REFERENCE_BUILDERS, cadence) for cadence in CADENCES[:-1]), *YARDS)
KEPT_NAME_RUNS = 10 * FOUNDINGS


def load_history(path: Path = HISTORY_PATH) -> Dict[str, Any]:
    """Load the recovered claims."""
    history = json.loads(path.read_text(encoding="utf-8"))
    if history.get("layer") != "L1" or history.get("canon_status") != "run_state":
        raise ValueError("recovered history must be L1 run state")
    return history


def activation_months(history: Dict[str, Any]) -> int:
    """Return the longest time the story allows between its first platforms and its activation."""
    year, month, _ = map(int, history["claims"]["H-ACTIVATED"]["value"].split("-"))
    return (year - history["claims"]["H-FIRST-PLATFORMS"]["value"]) * MONTHS_PER_YEAR + month - 1


def build_run(model: Dict[str, Any], scenario: BuildScenario, allowed: int) -> Dict[str, float]:
    """Run one build and time everything from its first launch."""
    run = BuilderSimulation(model, scenario)
    run.run()
    first = run.milestones["first_launch"]
    since = {
        "verified_core": run.gates["core"] - first,
        "first_crew": run.milestones["first_crew_possible"] - first,
        "full_mass": run.milestones["full_mass"] - first,
    }
    return {
        "years_from_opening_to_first_launch": first / MONTHS_PER_YEAR,
        **{f"years_to_{name}": months / MONTHS_PER_YEAR for name, months in since.items()},
        "mass_share_at_activation": run.history[first + allowed - 1] / model["evidence"]["B-MASS"]["value"],
    }


def build_timings(model: Dict[str, Any], allowed: int) -> List[Dict[str, Any]]:
    """Return the range of every timing for each size of yard and launch rate."""
    hours = carrier_hours_per_tonne(model)
    rows = []
    for builders, cadence in TEAMS:
        runs = [
            build_run(
                model,
                BuildScenario(cadence, hours * multiple, mass_split=split, seed=seed, builders=builders),
                allowed,
            )
            for multiple in LABOR_MULTIPLES
            for split in MASS_SPLITS
            for seed in SEEDS
        ]
        spans = {key: [round(min(r[key] for r in runs), 2), round(max(r[key] for r in runs), 2)] for key in runs[0]}
        rows.append({"builders": builders, "launches_per_year": cadence, **spans})
    return rows


def _extremes(timings: List[Dict[str, Any]], key: str) -> List[float]:
    """Return the lowest and highest value of one timing across every team."""
    return [min(row[key][0] for row in timings), max(row[key][1] for row in timings)]


def date_checks(model: Dict[str, Any], history: Dict[str, Any], timings: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Set the story's dates beside the simulated durations and the dated records."""
    claims, evidence = history["claims"], model["evidence"]
    start = claims["H-FIRST-PLATFORMS"]["value"]
    allowed = activation_months(history) / MONTHS_PER_YEAR
    prepared = _extremes(timings, "years_from_opening_to_first_launch")
    full = [round(start + years, 1) for years in _extremes(timings, "years_to_full_mass")]
    core = _extremes(timings, "years_to_verified_core")
    crew = _extremes(timings, "years_to_first_crew")
    return {
        "years_from_first_platforms_to_activation": round(allowed, 2),
        "work_must_have_begun_between": [round(start - years, 1) for years in reversed(prepared)],
        "core_verified_by_activation_in_some_builds": core[0] <= allowed,
        "whole_station_finished_by_activation_in_some_builds": full[0] <= start + allowed,
        "first_crew_possible_between": [round(start + years, 1) for years in crew],
        "full_mass_reached_between": full,
        "after_project_reflex": start > evidence["B-REFLEX"]["value"],
        "always_finished_by_the_dossier_clock": full[1] <= evidence["B-DOSSIER-CLOCK"]["value"],
        "fits_the_fleet_and_readout_clock": start < int(evidence["B-READOUT-DATE"]["value"][:4]),
    }


def name_checks(model: Dict[str, Any], history: Dict[str, Any]) -> Dict[str, Any]:
    """Ask how ordinary such a name is for each purpose, and whether it would have lasted to the dossier's date."""
    cases = load_cases()
    without = {}
    for label, share in {"wider_work": 0.0, "one_station": 1.0}.items():
        draws = Draws(f"history:{label}")
        without[label] = sum(not found(draws, cases, share)[0] for _ in range(FOUNDINGS)) / FOUNDINGS
    age = model["evidence"]["B-DOSSIER-CLOCK"]["value"] - history["claims"]["H-BODY-EXISTS"]["value"]
    draws, rate = Draws("history:kept_name"), rename_rate(cases)
    kept = sum(draws.wait(rate) > age for _ in range(KEPT_NAME_RUNS)) / KEPT_NAME_RUNS
    return {
        "name": history["claims"]["H-BUILDER"]["value"],
        "origin": "recovered, not derived",
        "share_of_foundings_whose_name_omits_the_station": without,
        "years_to_the_dossier_clock": age,
        "chance_it_still_has_its_founding_name": round(kept, 2),
    }


def build_receipt() -> Dict[str, Any]:
    """Return the complete deterministic record."""
    model, history = load_builder_model(), load_history()
    timings = build_timings(model, activation_months(history))
    return {
        "receipt_id": "ORION_L1__RECEIPT__BUILDER_RECOVERED_HISTORY__v1.0__2026-12-24",
        "layer": "L1",
        "canon_status": "run_state",
        "dates": date_checks(model, history, timings),
        "name": name_checks(model, history),
        "timings": timings,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Write the receipt to standard output."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    sys.stdout.write(json.dumps(build_receipt(), indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
