#!/usr/bin/env python3
"""Test whether Orion could have grown out of Project Reflex, and what each such history does to the builder's name.

The dossier that names Project Reflex keeps a different clock from the fleet records and the technical readout. Each
clock is tested on its own, and the two are never merged. Three histories are then run where the lineage fits: the body
founded for Reflex goes on to build Orion, a new body is founded for Orion, or a body is founded for the whole chain.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from l1_builder_founding import FOUNDINGS, SETTLED, found, load_cases, rename_rate
from l1_builder_model import Draws, load_builder_model

RECEIPTS = Path(__file__).resolve().parent / "receipts"
BUILD_RECEIPT = RECEIPTS / "ORION_L1__RECEIPT__BUILDER_INSTITUTION__v1.0__2026-12-24.json"
HISTORIES = {
    "founded_for_reflex": {"first_project": "Reflex", "one_project": 1.0},
    "founded_for_orion": {"first_project": "Orion", "one_project": 1.0},
    "founded_for_the_chain": {"first_project": "Orion", "one_project": 0.0},
}


def clocks(model: Dict[str, Any], build_years: Dict[str, float]) -> List[Dict[str, Any]]:
    """Ask, on each clock, whether the station fits between Project Reflex and the record that describes it finished."""
    evidence = model["evidence"]
    reflex = evidence["B-REFLEX"]["value"]
    finished = {
        "dossier": evidence["B-DOSSIER-CLOCK"]["value"],
        "fleet_and_readout": int(evidence["B-READOUT-DATE"]["value"][:4]),
    }
    return [
        {
            "clock": name,
            "reflex": reflex,
            "station_described": year,
            "years_available": year - reflex,
            "spare_years": {case: round(year - reflex - years, 1) for case, years in build_years.items()},
            "reflex_can_precede_the_build": all(year - reflex >= years for years in build_years.values()),
        }
        for name, year in finished.items()
    ]


def live_through(draws: Draws, cases: List[Dict[str, Any]], name: Tuple[str, str], years: float, build: float) -> Any:
    """Carry a name to the present, letting it follow the body's current project as often as real renamings did."""
    renamings = [renaming for case in cases for renaming in case["names"][1:]]
    root, form = name
    clock = draws.wait(rename_rate(cases))
    while clock < years:
        renaming = renamings[int(draws.fraction() * len(renamings))]
        form = renaming["form"]
        if renaming.get("follows_new_facility_name") and clock > years - build:
            root = "Orion"
        clock += draws.wait(rename_rate(cases))
    return root, form


def run_history(cases: List[Dict[str, Any]], history: str, window: float, build: float) -> Dict[str, Any]:
    """Run one history many times and return whose name the body ends up with."""
    draws = Draws(f"lineage:{history}:{window}:{build}")
    plan = HISTORIES[history]
    names: Counter[Tuple[str, str]] = Counter()
    for _ in range(FOUNDINGS):
        takes_name, form = found(draws, cases, plan["one_project"])
        root = plan["first_project"] if takes_name else "neither"
        life = window if history == "founded_for_reflex" else draws.between(build, window)
        names[live_through(draws, cases, (root, form), life, build)] += 1
    roots: Counter[str] = Counter()
    for (root, _), count in names.items():
        roots[root] += count
    (root, form), most = min(names.items(), key=lambda item: (-item[1], item[0]))
    return {
        "history": history,
        "build_years": build,
        "named_after": {name: roots[name] / FOUNDINGS for name in ("Orion", "Reflex", "neither")},
        "commonest_outcome": {"named_after": root, "form": form, "share": most / FOUNDINGS},
        "settled": most / FOUNDINGS >= SETTLED,
    }


def build_receipt(model: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Return the complete deterministic record."""
    model = model or load_builder_model()
    build_years = json.loads(BUILD_RECEIPT.read_text(encoding="utf-8"))["body"]["build_years_tested"]
    tested = clocks(model, build_years)
    cases = load_cases()
    outcomes = [
        run_history(cases, history, clock["years_available"], years)
        for clock in tested
        if clock["reflex_can_precede_the_build"]
        for history in HISTORIES
        for years in build_years.values()
    ]
    return {
        "receipt_id": "ORION_L1__RECEIPT__BUILDER_LINEAGE__v1.0__2026-12-24",
        "layer": "L1",
        "canon_status": "run_state",
        "date_conflict": "OPEN: Project Reflex is dated 2038 and the fleet records and readout 2023 to 2025",
        "clocks": tested,
        "runs_per_case": FOUNDINGS,
        "outcomes": outcomes,
        "settles_on_a_name": bool(outcomes) and all(row["settled"] for row in outcomes),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Write the receipt to standard output."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    sys.stdout.write(json.dumps(build_receipt(), indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
