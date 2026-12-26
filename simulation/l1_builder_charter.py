#!/usr/bin/env python3
"""Ask whether one sponsor could have carried the build, or whether several had to share it."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Sequence, Tuple

from l1_builder_model import MONTHS_PER_YEAR, Draws, assumption

DRAWS = 1000
FINISH_BAR = 0.9
WITHDRAWAL_RATES = (0.01, 0.02, 0.05, 0.1)
SPONSOR_COUNTS = tuple(range(1, 9))
Interval = Tuple[float, float]


def absences(draws: Draws, rate: float, replacement: Sequence[int], horizon: int) -> List[Interval]:
    """Return the periods in which one sponsor's place stands empty."""
    gaps = []
    clock = draws.wait(rate / MONTHS_PER_YEAR)
    while clock < horizon:
        end = clock + draws.between(*replacement)
        gaps.append((clock, end))
        clock = end + draws.wait(rate / MONTHS_PER_YEAR)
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
    draws = Draws(f"{seed}:{sponsors}:{rate}:{months}")
    replacement = assumption(model, "sponsor_replacement_months")
    floor, grace = assumption(model, "funding_floor"), assumption(model, "funding_grace_months")
    finished = 0
    for _ in range(DRAWS):
        gaps = [absences(draws, rate, replacement, months) for _ in range(sponsors)]
        finished += _survives(gaps, floor, grace, months)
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


__all__ = ["FINISH_BAR", "absences", "finish_rate", "funding_table", "one_sponsor_record"]
