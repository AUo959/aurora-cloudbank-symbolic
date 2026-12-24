#!/usr/bin/env python3
"""Derive what kind of body the builder was, and what it was called, from records and simulation.

The first half of the name comes from how the station's own fleet is designated. The second half is whichever kind of
body survives the evidence and the funding simulation. NameService then screens every survivor against canon.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from l1_builder_model import MONTHS_PER_YEAR, assumption

ROOT = Path(__file__).resolve().parents[1]
DRAWS = 1000
FINISH_BAR = 0.9
WITHDRAWAL_RATES = (0.01, 0.02, 0.05, 0.1)
SPONSOR_COUNTS = tuple(range(1, 9))
DESIGNATION_FIELDS = ("fleet_designation", "class")
Interval = Tuple[float, float]


def fleet_designations(model: Dict[str, Any], root: Path = ROOT) -> Dict[str, str]:
    """Read how each vessel record names the body it belongs to."""
    found = {}
    for relative in model["fleet_records"]:
        record = json.loads((root / relative).read_text(encoding="utf-8"))
        sections = [record, *(value for value in record.values() if isinstance(value, dict))]
        for field in DESIGNATION_FIELDS:
            names = [section[field] for section in sections if isinstance(section.get(field), str)]
            if names:
                found[Path(relative).stem] = names[0]
                break
    return found


def shared_root(designations: Iterable[str]) -> str:
    """Return the longest run of words that opens every designation."""
    split = [name.split() for name in designations]
    shared: List[str] = []
    for words in zip(*split):
        if len(set(words)) != 1:
            break
        shared.append(words[0])
    return " ".join(shared)


def _absences(rng: random.Random, rate: float, replacement: Sequence[int], horizon: int) -> List[Interval]:
    """Return the periods in which one sponsor's place stands empty."""
    gaps = []
    clock = rng.expovariate(rate / MONTHS_PER_YEAR)
    while clock < horizon:
        end = clock + rng.uniform(*replacement)
        gaps.append((clock, end))
        clock = end + rng.expovariate(rate / MONTHS_PER_YEAR)
    return gaps


def _survives(absences: List[List[Interval]], floor: float, grace: int, horizon: int) -> bool:
    """Return whether paying sponsors never stayed below the floor for longer than the grace period."""
    count = len(absences)
    changes = sorted((moment, step) for gaps in absences for gap in gaps for moment, step in zip(gap, (1, -1)))
    empty, funded_at = 0, 0.0
    for moment, step in changes:
        if (count - empty) / count >= floor:
            funded_at = moment
        if min(moment, horizon) - funded_at > grace:
            return False
        empty += step
    return True


def finish_rate(model: Dict[str, Any], sponsors: int, rate: float, months: int, seed: int = 42) -> float:
    """Return how often an institution with this many sponsors stays funded until the station is built."""
    rng = random.Random(f"{seed}:{sponsors}:{rate}:{months}")
    replacement = assumption(model, "sponsor_replacement_months")
    floor, grace = assumption(model, "funding_floor"), assumption(model, "funding_grace_months")
    finished = 0
    for _ in range(DRAWS):
        absences = [_absences(rng, rate, replacement, months) for _ in range(sponsors)]
        finished += _survives(absences, floor, grace, months)
    return round(finished / DRAWS, 3)


def funding_table(model: Dict[str, Any], months: int) -> List[Dict[str, Any]]:
    """Return finish rates by withdrawal rate and the fewest sponsors that clear the bar."""
    rows = []
    for rate in WITHDRAWAL_RATES:
        rates = {count: finish_rate(model, count, rate, months) for count in SPONSOR_COUNTS}
        enough = [count for count in SPONSOR_COUNTS if all(rates[more] >= FINISH_BAR for more in range(count, 9))]
        rows.append(
            {
                "sponsor_withdrawals_per_year": rate,
                "one_sponsor_finishes": rates[1],
                "finish_rate_by_sponsors": {str(count): value for count, value in rates.items()},
                "fewest_sponsors_for_90_percent": min(enough, default=None),
            }
        )
    return rows


def one_sponsor_record(tables: Iterable[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Return how one sponsor fares across every funding case, each case counting the same."""
    rates = [row["one_sponsor_finishes"] for table in tables for row in table]
    cleared = sum(rate >= FINISH_BAR for rate in rates)
    return {
        "cases": len(rates),
        "cases_cleared": cleared,
        "mean_finish_rate": round(sum(rates) / len(rates), 3),
        "best_finish_rate": max(rates),
        "many_sponsors_needed": cleared * 2 < len(rates),
    }


def judge_form(traits: Set[str], many_sponsors: bool) -> Tuple[str, str]:
    """Return a verdict and the evidence behind it for one kind of body."""
    if "executes" not in traits:
        return "ruled_out", "It built a station, bought equipment and flies a fleet, so it employs and owns"
    if "persists" not in traits:
        return "ruled_out", "Resupply, relief and mission control continue after the station is finished"
    if "commands" in traits:
        return "ruled_out", "Mission control proposes and the station disposes"
    if "one_sponsor" in traits and many_sponsors:
        return "disfavored", "One sponsor does not reliably outlast the build in most funding cases"
    if "many_sponsors" in traits and many_sponsors:
        return "implied", "The word itself means several bodies pooling resources, which the build requires"
    return "possible", "Fits, but the word does not say that several bodies sponsor it"


def judge_forms(model: Dict[str, Any], many_sponsors: bool) -> List[Dict[str, str]]:
    """Judge every kind of body the same way."""
    rows = []
    for form, traits in model["forms"].items():
        verdict, reason = judge_form(set(traits), many_sponsors)
        rows.append({"form": form, "verdict": verdict, "reason": reason})
    return rows


def canon_mentions(folder: Path, name: str) -> List[str]:
    """Return canon files that already use this name."""
    wanted = name.casefold()
    files = (path for path in sorted(folder.rglob("*")) if path.suffix in {".md", ".json", ".txt", ".yaml", ".ndjson"})
    return [
        str(path.relative_to(folder))
        for path in files
        if wanted in path.read_text(encoding="utf-8", errors="replace").casefold()
    ]


def screen_name(name: str, registry: Any, canon_folder: Path) -> Dict[str, Any]:
    """Check one name against the reserved canon names and the text of canon."""
    findings = registry.evaluate(name)
    initials = "".join(word[0] for word in name.split())
    blocks = [finding for finding in findings if finding["level"] == "BLOCK"]
    mentions = canon_mentions(canon_folder, name)
    return {
        "name": name,
        "blocks": blocks,
        "warnings": sorted(f"{item['kind']}: {item['name']}" for item in findings if item["level"] == "WARN"),
        "already_in_canon": mentions,
        "asset_code_in_use": bool(canon_mentions(canon_folder, f"{initials}-0")),
        "passes": not blocks and not mentions,
    }


def choose_name(forms: List[Dict[str, str]], screens: List[Dict[str, Any]]) -> Optional[str]:
    """Return the only implied name that passes canon, or nothing when the evidence leaves a tie."""
    implied = {row["form"] for row in forms if row["verdict"] == "implied"}
    names = [row["name"] for row in screens if row["passes"] and row["name"].split()[-1] in implied]
    return names[0] if len(names) == 1 else None


__all__ = [
    "FINISH_BAR",
    "canon_mentions",
    "choose_name",
    "finish_rate",
    "fleet_designations",
    "funding_table",
    "judge_form",
    "judge_forms",
    "one_sponsor_record",
    "screen_name",
    "shared_root",
]
