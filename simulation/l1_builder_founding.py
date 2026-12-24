#!/usr/bin/env python3
"""Simulate the founding of the institution that built Orion Station, to see what name that process produces.

Delegates of the sponsoring bodies meet before there is a station. Each has a view of what they are founding and
proposes a name the way real bodies with that purpose were named. They talk until all
agree. The body then lives through the build, during which it may be renamed. A name counts as derived only when nearly every founding ends with it.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from l1_builder_model import Draws

CASES_PATH = Path(__file__).resolve().parents[1] / "config" / "l1_founding_cases.json"
ONE_FACILITY, WIDER = "one_facility", "wider_mission"
FOUNDINGS = 1000
SETTLED = 0.9
STATION_VIEW_SHARES = (0.0, 0.25, 0.5, 0.75, 1.0)
SPONSORS = (2, 8)
Proposal = Tuple[bool, str]


def load_cases(path: Path = CASES_PATH) -> List[Dict[str, Any]]:
    """Load the real foundings the delegates draw on."""
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    if {case["scope"] for case in cases} != {ONE_FACILITY, WIDER}:
        raise ValueError("founding cases must cover both kinds of purpose")
    return cases


def _pick(draws: Draws, options: Sequence[Any]) -> Any:
    """Return one option, each equally likely."""
    return options[int(draws.fraction() * len(options))]


def rename_rate(cases: List[Dict[str, Any]]) -> float:
    """Return renamings per year of existence across the real bodies whose lifetime is known."""
    known = [case for case in cases if case["observed_until"] is not None]
    renamed = sum(len(case["names"]) - 1 for case in known)
    return renamed / sum(case["observed_until"] - case["names"][0]["year"] for case in known)


def agree(draws: Draws, proposals: List[Proposal]) -> Proposal:
    """Let delegates take up one another's proposals until everyone holds the same one."""
    held = list(proposals)
    while len(set(held)) > 1:
        listener = int(draws.fraction() * len(held))
        held[listener] = _pick(draws, held)
    return held[0]


def found(draws: Draws, cases: List[Dict[str, Any]], station_view_share: float) -> Proposal:
    """Hold one founding meeting and return whether the body took the station's name, and its form."""
    proposals = []
    for _ in range(int(draws.between(SPONSORS[0], SPONSORS[1] + 1))):
        scope = ONE_FACILITY if draws.fraction() < station_view_share else WIDER
        precedent = _pick(draws, [case for case in cases if case["scope"] == scope])
        proposals.append((precedent["carries_facility_name"], precedent["names"][0]["form"]))
    return agree(draws, proposals)


def live(draws: Draws, cases: List[Dict[str, Any]], form: str, years: float) -> str:
    """Carry the form of the body through the build, renaming it as often as real bodies were renamed."""
    renamed = [name["form"] for case in cases for name in case["names"][1:]]
    clock = draws.wait(rename_rate(cases))
    while clock < years:
        form = _pick(draws, renamed)
        clock += draws.wait(rename_rate(cases))
    return form


def founding_outcomes(cases: List[Dict[str, Any]], station_view_share: float, years: float) -> Dict[str, Any]:
    """Repeat the founding and return how often each kind of name comes out."""
    draws = Draws(f"founding:{station_view_share}:{years}")
    names: Counter[Proposal] = Counter()
    changed = 0
    for _ in range(FOUNDINGS):
        takes_name, first = found(draws, cases, station_view_share)
        last = live(draws, cases, first, years)
        changed += first != last
        names[takes_name, last] += 1
    forms: Counter[str] = Counter()
    for (_, form), count in names.items():
        forms[form] += count
    (takes_name, form), most = min(names.items(), key=lambda item: (-item[1], item[0]))
    return {
        "delegates_founding_one_station": station_view_share,
        "build_years": years,
        "takes_the_stations_name": sum(count for (own, _), count in names.items() if own) / FOUNDINGS,
        "forms": {name: count / FOUNDINGS for name, count in sorted(forms.items())},
        "form_changed_during_build": changed / FOUNDINGS,
        "commonest_outcome": {"takes_the_stations_name": takes_name, "form": form, "share": most / FOUNDINGS},
        "settled": most / FOUNDINGS >= SETTLED,
    }


def check_against_real_foundings(cases: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Predict each real founding from the others and count how often the method is right."""
    own_name, form = 0, 0
    for case in cases:
        peers = [peer for peer in cases if peer is not case and peer["scope"] == case["scope"]]
        carried = sum(peer["carries_facility_name"] for peer in peers) * 2 > len(peers)
        forms = Counter(peer["names"][0]["form"] for peer in peers)
        guess = min(forms, key=lambda name: (-forms[name], name))
        own_name += carried == case["carries_facility_name"]
        form += guess == case["names"][0]["form"]
    return {"cases": len(cases), "whether_it_takes_the_facility_name": own_name, "form": form}


def founding_study(build_years: Sequence[float]) -> Dict[str, Any]:
    """Run every founding case and say whether the process settles on a name."""
    cases = load_cases()
    outcomes = [founding_outcomes(cases, share, years) for share in STATION_VIEW_SHARES for years in build_years]
    return {
        "foundings_per_case": FOUNDINGS,
        "share_needed_to_settle": SETTLED,
        "renamings_per_year": round(rename_rate(cases), 4),
        "correct_on_real_foundings": check_against_real_foundings(cases),
        "outcomes": outcomes,
        "settles_on_a_name": all(row["settled"] for row in outcomes),
    }


__all__ = [
    "STATION_VIEW_SHARES",
    "agree",
    "check_against_real_foundings",
    "found",
    "founding_outcomes",
    "founding_study",
    "live",
    "load_cases",
    "rename_rate",
]
