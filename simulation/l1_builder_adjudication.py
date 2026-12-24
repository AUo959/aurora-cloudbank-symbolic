#!/usr/bin/env python3
"""Test which building institutions and build histories fit the station's records.

Usage: python simulation/l1_builder_adjudication.py [--output PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from l1_builder import BuilderSimulation
from l1_builder_charter import fleet_designations, funding_table, judge_forms, one_sponsor_record, shared_root
from l1_builder_model import (
    DAYS_PER_MONTH,
    MASS_SPLITS,
    MONTHS_PER_YEAR,
    PEOPLE_EARLY,
    PEOPLE_LAST,
    BuildScenario,
    Rates,
    carrier_hours_per_tonne,
    load_builder_model,
)
from l1_operator_model import food_from_model, load_operator_model

SEEDS = (7, 42, 99)
CADENCES = (60, 120, 240, 480)
LABOR_MULTIPLES = (1, 10, 100)
YARDS = ((400, 480), (800, 480), (800, 960), (1600, 960), (3200, 1920))
REFERENCE_CADENCE = 240
REFERENCE_MULTIPLE = 10
MEASURES = (
    "years_to_first_crew",
    "years_to_full_mass",
    "years_to_commissioned",
    "mass_share_at_first_crew",
    "peak_ground_staff",
    "launches",
)


def _span(values: Sequence[Any]) -> List[Any]:
    """Return the lowest and highest result across seeds."""
    return [min(values), max(values)]


def _ranges(results: List[Dict[str, Any]]) -> Dict[str, List[Any]]:
    """Return the range of every measure across seeds."""
    return {name: _span([result[name] for result in results]) for name in MEASURES}


def _expansion_lead(model: Dict[str, Any]) -> int:
    """Return the months between the recorded expansion and the full-mass readout."""
    dates = [date.fromisoformat(model["evidence"][key]["value"]) for key in ("B-EXPANSION", "B-READOUT-DATE")]
    return round((dates[1] - dates[0]).days / DAYS_PER_MONTH)


def _aboard_before(run: BuilderSimulation, lead: int) -> bool:
    """Return whether people could live aboard this long before the last tonne was installed."""
    return run.milestones["first_crew_possible"] < run.milestones["full_mass"] - lead


def build_case(model: Dict[str, Any], label: Dict[str, Any], **scenario: Any) -> Dict[str, Any]:
    """Run one institution on every seed and keep the range of each measure."""
    lead = _expansion_lead(model)
    runs = [BuilderSimulation(model, BuildScenario(seed=seed, **scenario)) for seed in SEEDS]
    results = [run.run() for run in runs]
    row = {**label, **_ranges(results)}
    row["mass_share_at_recorded_expansion"] = _span([run.mass_share_before_full(lead) for run in runs])
    row["people_aboard_while_building"] = all(_aboard_before(run, lead) for run in runs)
    row["replay_digests"] = [result["replay_digest"] for result in results]
    return row


def institution_sizes(model: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Sweep launch cadence against how much labor each tonne takes."""
    base = carrier_hours_per_tonne(model)
    return [
        build_case(
            model,
            {"launches_per_year": cadence, "labor_multiple_of_aircraft_carrier": multiple},
            launches_per_year=cadence,
            hours_per_tonne=base * multiple,
        )
        for cadence in CADENCES
        for multiple in LABOR_MULTIPLES
    ]


def build_orders(model: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Compare making the core livable first with closing the ring first, under each mass split."""
    hours = carrier_hours_per_tonne(model) * REFERENCE_MULTIPLE
    orders = {"livable_core_first": PEOPLE_EARLY, "ring_first": PEOPLE_LAST}
    return [
        build_case(
            model,
            {"order": name, "mass_split": split},
            launches_per_year=REFERENCE_CADENCE,
            hours_per_tonne=hours,
            order=order,
            mass_split=split,
        )
        for name, order in orders.items()
        for split in MASS_SPLITS
    ]


def yard_sizes(model: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Ask how much faster a larger assembly crew could finish."""
    hours = carrier_hours_per_tonne(model) * REFERENCE_MULTIPLE
    return [
        build_case(
            model,
            {"builders_in_orbit": builders, "launches_per_year": cadence},
            launches_per_year=cadence,
            hours_per_tonne=hours,
            builders=builders,
        )
        for builders, cadence in YARDS
    ]


def handover(model: Dict[str, Any]) -> Dict[str, Any]:
    """Compare what the builder flew with what the finished station needs from the operator."""
    operator = load_operator_model()
    study = {key: item["value"] for key, item in operator["design_studies"]["inputs"].items()}
    food = food_from_model(operator)
    people = operator["evidence"]["E-COMPLEMENT"]["value"]
    makeup_water = study["D-WATER-FLOW"] * (1 - study["D-WATER-RECOVERY"])
    life_support_t = people * (food.kg_per_person_day + makeup_water) * DAYS_PER_MONTH * MONTHS_PER_YEAR / 1000
    yearly_t = life_support_t + study["D-SPARES"] / 1000
    founders = model["evidence"]["B-FOUNDING-CREW"]["value"]
    return {
        "station_upkeep_t_per_year": round(yearly_t),
        "upkeep_launches_per_year": round(yearly_t / Rates.from_model(model).cargo_per_launch(), 1),
        "founding_crew": founders,
        "founding_crew_days_on_one_food_store": round(food.store_kg / (founders * food.kg_per_person_day)),
    }


def body(model: Dict[str, Any], sizes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Derive the kind of body and the first half of its name."""
    spans = [row["years_to_full_mass"] for row in sizes]
    lengths = {
        "shortest": min(low for low, _ in spans),
        "reference": next(
            row["years_to_full_mass"][0]
            for row in sizes
            if row["launches_per_year"] == REFERENCE_CADENCE
            and row["labor_multiple_of_aircraft_carrier"] == REFERENCE_MULTIPLE
        ),
        "longest": max(high for _, high in spans),
    }
    tables = {name: funding_table(model, round(length * MONTHS_PER_YEAR)) for name, length in lengths.items()}
    record = one_sponsor_record(tables.values())
    designations = fleet_designations(model)
    return {
        "build_years_tested": lengths,
        "funding": tables,
        "one_sponsor": record,
        "forms": judge_forms(model, record["many_sponsors_needed"]),
        "fleet_designations": designations,
        "name_root": shared_root(designations.values()),
    }


def build_receipt(model: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Return the complete deterministic record."""
    model = model or load_builder_model()
    sizes = institution_sizes(model)
    return {
        "receipt_id": "ORION_L1__RECEIPT__BUILDER_INSTITUTION__v1.0__2026-12-24",
        "layer": "L1",
        "canon_status": "run_state",
        "execution_mode": "l1_simulated_institutional_rehearsal",
        "canonrec_revision": model["canonrec_revision"],
        "design_studies": {key: model["design_studies"][key] for key in ("status", "repository", "revision")},
        "seeds": list(SEEDS),
        "carrier_hours_per_tonne": round(carrier_hours_per_tonne(model), 1),
        "institution_sizes": sizes,
        "build_orders": build_orders(model),
        "yard_sizes": yard_sizes(model),
        "handover": handover(model),
        "body": body(model, sizes),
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
