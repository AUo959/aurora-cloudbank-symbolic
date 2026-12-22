"""Passive RiverCycle observer over an L1 run export.

``observe_run_export`` reads a run export (``OrionL1Runtime.export_state()``)
and returns a :class:`RiverMediumFrame`. It works on a deep copy, never calls
the runtime, never touches the runtime's replay generator and writes nothing.
"""

from __future__ import annotations

import copy
import hashlib
from collections.abc import Callable, Mapping
from typing import Any

from . import formulas
from .types import (
    Reading,
    RiverChannel,
    RiverDecisionLog,
    RiverMediumFrame,
    RiverNutrient,
    RiverPacket,
    Riverthread808Frame,
)

# Event kinds the L1 autonomous world process can emit (simulation/l1_runtime_support.py
# event_for_roll). Used only as the entropy alphabet; unknown kinds still count.
KNOWN_EVENT_KINDS = (
    "routine_shift_handoff",
    "maintenance_queue_progress",
    "research_queue_progress",
    "no_material_event",
)
CREW_QUARANTINE = "current_crew_81"
LOGISTICS_CHANNELS = (
    "fleet_transitions",
    "communications_inbound",
    "communications_outbound",
)
MEMORY_NUTRIENTS = (
    "station_records",
    "governed_records",
    "pilot_knowledge",
    "character_knowledge",
)

# The only run-export fields RiverCycle reads. Each is deep-copied before use, so
# nothing the observer does can reach the runtime's own objects.
READ_FIELDS = (
    "manifest",
    "events",
    "communications",
    "fleet",
    "staffing",
    "character_actions",
    "station_records",
    "governed_records",
    "pilot_knowledge",
    "character_knowledge",
)


class RiverCycleInputError(ValueError):
    """The run export lacks what RiverCycle needs to place a frame at all."""


def _fleet_transitions(export: Mapping[str, Any]) -> Any:
    fleet = export.get("fleet")
    return fleet.get("transitions") if isinstance(fleet, Mapping) else None


def _staffing_actions(export: Mapping[str, Any]) -> Any:
    staffing = export.get("staffing")
    return staffing.get("actions") if isinstance(staffing, Mapping) else None


def _messages(direction: str) -> Callable[[Mapping[str, Any]], Any]:
    def pick(export: Mapping[str, Any]) -> Any:
        messages = export.get("communications")
        if not isinstance(messages, list):
            return None
        return [
            m
            for m in messages
            if isinstance(m, Mapping) and m.get("direction") == direction
        ]

    return pick


# channel id -> (source field label, accessor, id key, kind key)
CHANNELS: dict[str, tuple[str, Callable[[Mapping[str, Any]], Any], str, str]] = {
    "events": ("events", lambda e: e.get("events"), "event_id", "kind"),
    "communications_inbound": (
        "communications",
        _messages("earth_to_orion"),
        "message_id",
        "status",
    ),
    "communications_outbound": (
        "communications",
        _messages("station_to_earth"),
        "message_id",
        "status",
    ),
    "fleet_transitions": (
        "fleet.transitions",
        _fleet_transitions,
        "transition_id",
        "fleet_id",
    ),
    "staffing_actions": (
        "staffing.actions",
        _staffing_actions,
        "action_id",
        "action_type",
    ),
    "character_actions": (
        "character_actions",
        lambda e: e.get("character_actions"),
        "action_id",
        "action_type",
    ),
}
# Governance receipts carry no tick, so they cannot be placed in a window and are
# not a Phase 1 channel.


def _tick_of(item: Any) -> int | None:
    tick = item.get("tick") if isinstance(item, Mapping) else None
    return tick if isinstance(tick, int) and not isinstance(tick, bool) else None


def _in_window(tick: int | None, end: int, width: int) -> bool:
    return tick is not None and end - width < tick <= end


def _packets(
    channel: str, items: list[Any], id_key: str, kind_key: str, end: int, width: int
) -> list[RiverPacket]:
    out = []
    for index, item in enumerate(items):
        tick = _tick_of(item)
        if not _in_window(tick, end, width):
            continue
        out.append(
            RiverPacket(
                packet_id=str(item.get(id_key, f"{channel}:{index}")),
                channel=channel,
                tick=tick,
                kind=str(item.get(kind_key, "unknown")),
                provenance="run_export_ledger",
            )
        )
    return out


def _channel(
    channel: str, export: Mapping[str, Any], end: int, width: int
) -> tuple[RiverChannel, list[RiverPacket]]:
    source, accessor, id_key, kind_key = CHANNELS[channel]
    items = accessor(export)
    if not isinstance(items, list):
        return RiverChannel(
            channel, source, False, 0, 0, "field absent from run export"
        ), []
    packets = _packets(channel, items, id_key, kind_key, end, width)
    return RiverChannel(channel, source, True, len(packets), len(items)), packets


def _records(export: Mapping[str, Any], field: str) -> list[Any] | None:
    value = export.get(field)
    if field == "character_knowledge" and isinstance(value, Mapping):
        return [
            r
            for records in value.values()
            if isinstance(records, list)
            for r in records
        ]
    return value if isinstance(value, list) else None


def _nutrients(export: Mapping[str, Any], end: int, width: int) -> list[RiverNutrient]:
    out = []
    for field in MEMORY_NUTRIENTS:
        records = _records(export, field)
        if records is None:
            continue
        in_window = sum(1 for r in records if _in_window(_tick_of(r), end, width))
        out.append(RiverNutrient(field, field, in_window, len(records)))
    return out


def _window_minutes(export: Mapping[str, Any], end: int, width: int) -> int | None:
    events = export.get("events")
    if not isinstance(events, list):
        return None
    return sum(
        int(e.get("elapsed_minutes", 0))
        for e in events
        if isinstance(e, Mapping) and _in_window(_tick_of(e), end, width)
    )


def _queued_inbound(
    inbound: list[Any] | None, end: int
) -> tuple[int | None, int | None]:
    if inbound is None:
        return None, None
    sent = [m for m in inbound if (_tick_of(m) or 0) <= end]
    return sum(1 for m in sent if m.get("status") == "queued"), len(sent)


def _delivery_latencies(
    export: Mapping[str, Any], inbound: list[Any] | None, end: int, width: int
) -> list[int] | None:
    records = _records(export, "station_records")
    if inbound is None or records is None:
        return None
    sent_tick = {f"communication:{m.get('message_id')}": _tick_of(m) for m in inbound}
    return [
        _latency(record, sent_tick)
        for record in records
        if _delivered_in_window(record, sent_tick, end, width)
    ]


def _subject(record: Any) -> Any:
    return record.get("subject") if isinstance(record, Mapping) else None


def _delivered_in_window(
    record: Any, sent_tick: Mapping[str, int | None], end: int, width: int
) -> bool:
    return sent_tick.get(_subject(record)) is not None and _in_window(
        _tick_of(record), end, width
    )


def _latency(record: Any, sent_tick: Mapping[str, int | None]) -> int:
    return _tick_of(record) - sent_tick[_subject(record)]


def _event_linked(
    event: Mapping[str, Any], subjects: set[Any], known: set[Any]
) -> bool:
    if f"event:{event.get('event_id')}" not in subjects:
        return False
    return all(tid in known for tid in event.get("fleet_transition_ids", []))


def _linkage(
    export: Mapping[str, Any], window_events: list[Any]
) -> tuple[int | None, int]:
    records = _records(export, "station_records")
    transitions = _fleet_transitions(export)
    if records is None or not isinstance(transitions, list):
        return None, len(window_events)
    subjects = {_subject(r) for r in records}
    known = {t.get("transition_id") for t in transitions if isinstance(t, Mapping)}
    return sum(1 for e in window_events if _event_linked(e, subjects, known)), len(
        window_events
    )


def _fleet_counts(export: Mapping[str, Any]) -> tuple[int | None, int | None]:
    fleet = export.get("fleet")
    entities = fleet.get("entities") if isinstance(fleet, Mapping) else None
    if not isinstance(entities, Mapping):
        return None, None
    values = [v for v in entities.values() if isinstance(v, Mapping)]
    return sum(1 for v in values if v.get("status") == "operating"), len(values)


def _crew_complement(export: Mapping[str, Any]) -> int | None:
    population = export.get("manifest", {}).get("population")
    value = (
        population.get("current_human_crew_complement")
        if isinstance(population, Mapping)
        else None
    )
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _window_events(
    export: Mapping[str, Any], end: int, width: int
) -> list[Mapping[str, Any]]:
    events = export.get("events")
    if not isinstance(events, list):
        return []
    return [
        e
        for e in events
        if isinstance(e, Mapping) and _in_window(_tick_of(e), end, width)
    ]


def _pressure_readings(
    export: Mapping[str, Any], ctx: dict[str, Any], inbound: list[Any] | None
) -> list[Reading]:
    queued, sent = _queued_inbound(inbound, ctx["tick"])
    operating, fleet_total = _fleet_counts(export)
    inbound_in_window = (
        ctx["channels"]["communications_inbound"].packets_in_window
        if inbound is not None
        else None
    )
    return [
        formulas.backlog(queued),
        formulas.ratio(
            "pressure.communications_backlog_ratio",
            "fraction",
            "rc.pressure.backlog_ratio.v1",
            queued,
            sent,
            "communications field absent from run export",
            "no inbound message sent yet",
        ),
        formulas.ratio(
            "pressure.fleet_operating_fraction",
            "fraction",
            "rc.pressure.fleet_operating.v1",
            operating,
            fleet_total,
            "fleet entities absent from run export",
            "fleet has no entities",
        ),
        formulas.per_crew_load(
            inbound_in_window,
            _crew_complement(export),
            CREW_QUARANTINE in ctx["quarantines"],
        ),
    ]


def _system_readings(
    export: Mapping[str, Any], ctx: dict[str, Any], inbound: list[Any] | None
) -> list[Reading]:
    end, width, minutes = ctx["tick"], ctx["window_ticks"], ctx["window_minutes"]
    channels, packets = ctx["channels"], ctx["packets"]
    actions = channels["character_actions"]
    kinds = (
        [p.kind for p in packets["events"]] if channels["events"].available else None
    )
    linked, total_events = _linkage(export, _window_events(export, end, width))
    return [
        formulas.flow(
            "character_actions",
            actions.available,
            actions.packets_in_window,
            minutes,
            name="social.character_action_rate",
            formula_id="rc.social.character_action_rate.v1",
            unit="actions/hour",
        ),
        formulas.event_kind_entropy(kinds, KNOWN_EVENT_KINDS),
        formulas.ratio(
            "coherence.ledger_linkage",
            "fraction",
            "rc.coherence.ledger_linkage.v1",
            linked,
            total_events,
            "station records or fleet transitions absent from run export",
            "no events in window",
        ),
        formulas.mean_latency(_delivery_latencies(export, inbound, end, width)),
    ]


def _readings(export: Mapping[str, Any], ctx: dict[str, Any]) -> list[Reading]:
    inbound = _messages("earth_to_orion")(export)
    flows = [
        formulas.flow(cid, ch.available, ch.packets_in_window, ctx["window_minutes"])
        for cid, ch in ctx["channels"].items()
        if cid != "character_actions"
    ]
    return (
        flows
        + _pressure_readings(export, ctx, inbound)
        + _system_readings(export, ctx, inbound)
    )


def _frame_id(run_id: str, tick: int, width: int) -> str:
    digest = hashlib.sha256(
        f"{run_id}:{tick}:{width}:rivercycle-v1".encode()
    ).hexdigest()
    return f"rc-frame-{digest[:16]}"


def _decision_log(readings: list[Reading]) -> RiverDecisionLog:
    fields = ("name", "formula_id", "status", "reason")
    return RiverDecisionLog(
        tuple(
            dict(
                zip(
                    ("reading", *fields[1:]),
                    (getattr(r, f) for f in fields),
                    strict=True,
                )
            )
            for r in readings
        )
    )


def _provenance(manifest: Mapping[str, Any]) -> dict[str, Any]:
    keys = ("runtime_contract_version", "cloudbank_revision", "canonrec_revision")
    return {
        "source": "OrionL1Runtime.export_state",
        **{key: manifest.get(key) for key in keys},
        "formulas": dict(formulas.FORMULAS),
    }


def _manifest(run_export: Mapping[str, Any], window_ticks: int) -> Mapping[str, Any]:
    if window_ticks < 1:
        raise ValueError("window_ticks must be at least 1")
    manifest = run_export.get("manifest")
    if not isinstance(manifest, Mapping) or not isinstance(manifest.get("tick"), int):
        raise RiverCycleInputError(
            "run export has no manifest tick; RiverCycle cannot place a frame"
        )
    return manifest


def _context(export: Mapping[str, Any], tick: int, width: int) -> dict[str, Any]:
    channels, packets = {}, {}
    for cid in CHANNELS:
        channels[cid], packets[cid] = _channel(cid, export, tick, width)
    return {
        "tick": tick,
        "window_ticks": width,
        "window_minutes": _window_minutes(export, tick, width),
        "channels": channels,
        "packets": packets,
        "quarantines": tuple(export["manifest"].get("active_quarantines") or ()),
    }


def observe_run_export(
    run_export: Mapping[str, Any], *, window_ticks: int = 4
) -> RiverMediumFrame:
    """Build one passive telemetry frame from an L1 run export."""
    _manifest(run_export, window_ticks)
    export = {
        key: copy.deepcopy(run_export[key]) for key in READ_FIELDS if key in run_export
    }
    manifest = export["manifest"]
    tick = manifest["tick"]
    ctx = _context(export, tick, window_ticks)
    readings = _readings(export, ctx)
    run_id = str(manifest.get("run_id"))
    return RiverMediumFrame(
        frame_id=_frame_id(run_id, tick, window_ticks),
        run_id=run_id,
        seed=manifest.get("seed"),
        tick=tick,
        window_ticks=window_ticks,
        window_minutes=ctx["window_minutes"] or 0,
        channels=tuple(ctx["channels"].values()),
        nutrients=tuple(_nutrients(export, tick, window_ticks)),
        readings=tuple(readings),
        riverthread_808=Riverthread808Frame(
            logistics_channels=LOGISTICS_CHANNELS, memory_nutrients=MEMORY_NUTRIENTS
        ),
        decision_log=_decision_log(readings),
        active_quarantines=ctx["quarantines"],
        provenance=_provenance(manifest),
    )
