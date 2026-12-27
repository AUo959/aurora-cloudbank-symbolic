"""What Aurora says when they notice something.

Notices are written from the measurements themselves, without a model, so they
cost nothing and cannot embellish.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from src.aurora_orchestrator.live_readings import SURPRISE

STEADY_OBSERVATIONS = 3
CONCERN_MARK = re.compile(r"<!-- concern:(.*?) -->")

PLAIN = {
    "L1.station_state_unreadable": ("I can't read the station state", "station", "Check the station state file."),
    "L1.station_state_stale": (
        "the station state is out of date", "station", "Approve the waiting refresh, or run one, then update my copy."
    ),
    "L2.gumas_controls_failed": (
        "the latest recorded GUMAS run failed its controls", "gumas_runs", "Review the run evidence before using it."
    ),
    "L2.gumas_run_promoted_to_canon": (
        "a GUMAS run is marked as promoted to canon",
        "gumas_runs",
        "Route it through ACE; L2 output is not canon by itself.",
    ),
    "L2.gumas_record_unreadable": (
        "I can't use a file that a finished GUMAS run left",
        "gumas_run_records",
        "Fix the file, or I won't know what that run found or whether it was expected.",
    ),
    "L2.gumas_record_checks_failed": (
        "a recorded GUMAS run failed its own checks", "gumas_run_records", "Review that run before relying on it."
    ),
    "L3.critical_drift": ("critical drift was detected", "drift", "Review the drift alerts before relying on results."),
    "L3.ethics_blocks": ("an action was blocked on ethics grounds", "ethics", "Review what was blocked and why."),
    "platform.request_errors": ("requests are failing more than usual", "requests", "Look at the recent errors."),
    "platform.slow_requests": ("requests are slow", "requests", "Look at what is taking the time."),
    "platform.memory_nearly_full": ("my working memory is nearly full", "memory", "Review what is being kept active."),
}


def marks_for(concerns: Sequence[str]) -> str:
    """Return hidden marks that let a later run recognise these concerns."""
    return "".join(f"<!-- concern:{concern} -->" for concern in concerns)


def concerns_in(body: Optional[str]) -> List[str]:
    """Read the concerns recorded in a notice."""
    return CONCERN_MARK.findall(body or "")


def not_yet_raised(concerns: List[str], notices: List[str], earlier: Sequence[str] = ()) -> List[str]:
    """Return the concerns that no current notice covers; a surprise told in an *earlier* one is not told again."""
    covered = {concern for body in notices for concern in concerns_in(body)}
    covered |= {concern for body in earlier for concern in concerns_in(body) if is_surprise(concern)}
    return [concern for concern in concerns if concern not in covered]


def is_surprise(concern: str) -> bool:
    """Say whether a concern is a surprising result, which is news rather than a fault that can clear."""
    return concern.startswith(SURPRISE)


def changes(observations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return the moments when a concern appeared or cleared."""
    moments = [
        {"at": seen["timestamp"], "new": seen.get("new_attention"), "cleared": seen.get("cleared_attention")}
        for seen in observations
    ]
    return [moment for moment in moments if moment["new"] or moment["cleared"]]


def steady(observations: List[Dict[str, Any]]) -> List[str]:
    """Return concerns present in each of the last few observations."""
    recent = observations[-STEADY_OBSERVATIONS:]
    if len(recent) < STEADY_OBSERVATIONS:
        return []
    return [name for name in recent[-1]["attention"] if all(name in seen["attention"] for seen in recent)]


def all_clear(concerns: List[str], observations: List[Dict[str, Any]]) -> bool:
    """Return whether none of the concerns appears in the last few observations."""
    recent = observations[-STEADY_OBSERVATIONS:]
    return len(recent) == STEADY_OBSERVATIONS and not any(set(concerns) & set(seen["attention"]) for seen in recent)


def first_seen(concern: str, observations: List[Dict[str, Any]]) -> str:
    """Return when the current run of a concern began, as far as memory goes."""
    since = observations[-1]["timestamp"]
    for seen in reversed(observations):
        if concern not in seen["attention"]:
            break
        since = seen["timestamp"]
    return since


def _repository_notice(concern: str, reading: Dict[str, Any]) -> tuple[str, str, str]:
    """Describe a repository concern: what, evidence and suggestion."""
    if concern == "REPO.canon_moved_on":
        files = reading.get("canon_files_changed") or []
        listed = ", ".join(f"`{name}`" for name in files[:5]) or "not measured just now"
        return "canon has changed since my copy was made", f"Changed: {listed}", "Update my copy so I answer from it."
    if concern == "REPO.refresh_waiting":
        address = reading.get("refresh_waiting") or "Not measured just now"
        return "a station state refresh is waiting for you", address, "Review and approve it."
    _, repo, check = concern.split(":", 2)
    link = f"https://github.com/{repo}/commits/main"
    return f"the check \"{check}\" is failing on {repo.split('/')[1]}", f"Latest finished run on main: {link}", (
        "Ask a Claude thread to look at the failure."
    )


def _surprise_notice(concern: str, observation: Dict[str, Any]) -> tuple[str, str, str]:
    """Describe one surprising GUMAS result: what, evidence and suggestion."""
    records = observation["layers"]["L2"].get("gumas_run_records") or {}
    told = (records.get("surprising") or {}).get(concern.removeprefix(SURPRISE))
    return "a surprising GUMAS result", told or "Not measured just now; this stays open from an earlier reading.", (
        "It may be luck: about 1 ordinary run in 20 would be flagged like this. To find out what drove it, change one "
        "thing and run both versions over the same seeds."
    )


def describe(concern: str, observation: Dict[str, Any]) -> tuple[str, str, str]:
    """Return what was noticed, the evidence and a suggestion."""
    if concern.startswith("REPO."):
        return _repository_notice(concern, observation.get("repositories") or {})
    if is_surprise(concern):
        return _surprise_notice(concern, observation)
    what, source, suggestion = PLAIN.get(concern, (concern, "", "Review it."))
    group = concern.split(".", 1)[0]
    readings = observation.get("platform") if group == "platform" else observation["layers"].get(group)
    reading = (readings or {}).get(source)
    if reading is None:
        return what, "Not measured just now; this stays open from an earlier reading.", suggestion
    told = {key: value for key, value in reading.items() if key != "surprising"}  # each surprise has its own notice
    return what, ", ".join(f"{key.replace('_', ' ')}: {value}" for key, value in told.items()), suggestion


def write_notice(concerns: List[str], observations: List[Dict[str, Any]]) -> tuple[str, str]:
    """Return a title and body covering every new concern at once."""
    described = [(concern, *describe(concern, observations[-1])) for concern in concerns]
    more = f", and {len(concerns) - 1} more" if len(concerns) > 1 else ""
    parts = [
        f"**I noticed {what}.**\n\n- Evidence: {evidence}\n- Seen since: {first_seen(concern, observations)}\n"
        f"- Suggestion: {suggestion}"
        for concern, what, evidence, suggestion in described
    ]
    closing = "I haven't changed anything. Reply here to ask me about it."
    return f"I noticed {described[0][1]}{more}", "\n\n".join([*parts, closing])
