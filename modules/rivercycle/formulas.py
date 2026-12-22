"""Versioned RiverCycle Phase 1 formulas.

Each function returns a :class:`Reading`. A reading is an instrument value
with a unit, a range and the formula that made it; when the inputs cannot
support a value the reading says why instead of guessing.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Sequence

from .types import Reading

FORMULAS: dict[str, str] = {
    "rc.flow.v1": "packets in window / (window minutes / 60)",
    "rc.pressure.backlog.v1": "inbound messages with status 'queued' at the frame tick",
    "rc.pressure.backlog_ratio.v1": "queued inbound messages / inbound messages sent at or before the frame tick",
    "rc.pressure.fleet_operating.v1": "fleet entities with status 'operating' / fleet entities",
    "rc.social.per_crew_load.v1": "inbound messages in window / current human crew complement",
    "rc.social.character_action_rate.v1": "character actions in window / (window minutes / 60)",
    "rc.entropy.event_kind.v1": "Shannon entropy of event kinds in window / log2(max(known kinds, observed kinds))",
    "rc.coherence.ledger_linkage.v1": "window events with a station record and resolvable fleet transitions / window events",
    "rc.recovery.delivery_latency.v1": "mean ticks from send to station delivery record, messages delivered in window",
}


def _missing(
    name: str, unit: str, status: str, reason: str, formula_id: str, rng=(None, None)
) -> Reading:
    return Reading(
        name=name,
        status=status,
        unit=unit,
        value_range=rng,
        formula_id=formula_id,
        reason=reason,
    )


def flow(
    channel: str,
    available: bool,
    count: int,
    window_minutes: int | None,
    *,
    name: str | None = None,
    formula_id: str = "rc.flow.v1",
    unit: str = "packets/hour",
) -> Reading:
    name, fid = name or f"flow.{channel}", formula_id
    if not available:
        return _missing(
            name,
            unit,
            "unavailable",
            "channel field absent from run export",
            fid,
            (0.0, None),
        )
    if not window_minutes:
        return _missing(
            name,
            unit,
            "not_applicable",
            "no elapsed simulation time in window",
            fid,
            (0.0, None),
        )
    return Reading(
        name, "derived", unit, count / (window_minutes / 60.0), (0.0, None), fid
    )


def backlog(queued: int | None) -> Reading:
    name, unit, fid = (
        "pressure.communications_backlog",
        "messages",
        "rc.pressure.backlog.v1",
    )
    if queued is None:
        return _missing(
            name,
            unit,
            "unavailable",
            "communications field absent from run export",
            fid,
            (0.0, None),
        )
    return Reading(name, "observed", unit, float(queued), (0.0, None), fid)


def ratio(
    name: str,
    unit: str,
    fid: str,
    numerator: int | None,
    denominator: int | None,
    absent: str,
    empty: str,
) -> Reading:
    if numerator is None or denominator is None:
        return _missing(name, unit, "unavailable", absent, fid, (0.0, 1.0))
    if denominator == 0:
        return _missing(name, unit, "not_applicable", empty, fid, (0.0, 1.0))
    return Reading(name, "derived", unit, numerator / denominator, (0.0, 1.0), fid)


def per_crew_load(
    inbound_in_window: int | None, crew_complement: int | None, quarantined: bool
) -> Reading:
    name, unit, fid = (
        "social.per_crew_message_load",
        "messages/person",
        "rc.social.per_crew_load.v1",
    )
    if crew_complement is None:
        why = (
            "current human crew complement is quarantined"
            if quarantined
            else "current human crew complement is unresolved"
        )
        return _missing(name, unit, "unavailable", why, fid, (0.0, None))
    if inbound_in_window is None:
        return _missing(
            name,
            unit,
            "unavailable",
            "communications field absent from run export",
            fid,
            (0.0, None),
        )
    if crew_complement <= 0:
        return _missing(
            name, unit, "not_applicable", "crew complement is zero", fid, (0.0, None)
        )
    return Reading(
        name, "derived", unit, inbound_in_window / crew_complement, (0.0, None), fid
    )


def event_kind_entropy(
    kinds: Sequence[str] | None, known_kinds: Iterable[str]
) -> Reading:
    name, unit, fid = (
        "entropy.event_kind",
        "normalized bits",
        "rc.entropy.event_kind.v1",
    )
    if kinds is None:
        return _missing(
            name,
            unit,
            "unavailable",
            "events field absent from run export",
            fid,
            (0.0, 1.0),
        )
    if len(kinds) < 2:
        return _missing(
            name,
            unit,
            "not_applicable",
            "fewer than two events in window",
            fid,
            (0.0, 1.0),
        )
    counts = Counter(kinds)
    total = len(kinds)
    bits = -sum((c / total) * math.log2(c / total) for c in counts.values())
    alphabet = max(len(set(known_kinds)), len(counts))
    return Reading(name, "derived", unit, bits / math.log2(alphabet), (0.0, 1.0), fid)


def mean_latency(latencies: Sequence[int] | None) -> Reading:
    name, unit, fid = (
        "recovery.message_delivery_latency",
        "ticks",
        "rc.recovery.delivery_latency.v1",
    )
    if latencies is None:
        return _missing(
            name,
            unit,
            "unavailable",
            "communications or station records absent from run export",
            fid,
            (0.0, None),
        )
    if not latencies:
        return _missing(
            name,
            unit,
            "not_applicable",
            "no message delivered in window",
            fid,
            (0.0, None),
        )
    return Reading(
        name, "derived", unit, sum(latencies) / len(latencies), (0.0, None), fid
    )
