"""Derive a RiverCycle state from an L1 run export (issue #1528, Phase 1).

``derive_state(export, previous=None)`` is a pure function. It deep-copies
the fields it reads, calls nothing in the runtime and returns a new
:class:`RiverCycleState`. Given the previous state of the same run, it carries
active sediment forward until the export shows evidence that resolves it.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping
from typing import Any

from .harness import deterministic_projection
from .observer import READ_FIELDS, RiverCycleInputError
from .state_types import (
    ChannelState,
    Evidence,
    FeedbackReturn,
    Flow,
    NutrientState,
    Pressure,
    Reservoir,
    RiverCycleState,
    Sediment,
)

INBOUND, OUTBOUND = "earth_to_orion", "station_to_earth"
STATION_ID = "ORION_STATION"
STATE_FORMULAS = {
    "rc.state.pressure.delivery_backlog.v1": "inbound messages still queued / inbound messages sent",
    "rc.state.pressure.fleet_unavailability.v1": "fleet entities not 'operating' / fleet entities",
}
UNRESOLVED_ALWAYS = (
    "Actor interpretations need actor-level simulation; RiverCycle does not author them.",
    "Exact delivery latency is quarantined (orion_exact_lagrange_point); only modeled latency is known.",
)


def _digest(*parts: Any) -> str:
    payload = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _tick(item: Any) -> int | None:
    value = item.get("tick") if isinstance(item, Mapping) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _list(export: Mapping[str, Any], key: str) -> list[Any]:
    value = export.get(key)
    return value if isinstance(value, list) else []


def _messages(
    export: Mapping[str, Any], direction: str
) -> list[tuple[int, Mapping[str, Any]]]:
    return [
        (i, m)
        for i, m in enumerate(_list(export, "communications"))
        if isinstance(m, Mapping) and m.get("direction") == direction
    ]


def _message_evidence(index: int, message: Mapping[str, Any]) -> Evidence:
    return Evidence("communications", index, _tick(message), message.get("message_id"))


def _delivery_records(export: Mapping[str, Any]) -> dict[str, Evidence]:
    out = {}
    for index, record in enumerate(_list(export, "station_records")):
        subject = record.get("subject") if isinstance(record, Mapping) else None
        if isinstance(subject, str) and subject.startswith("communication:"):
            out[subject.split(":", 1)[1]] = Evidence(
                "station_records", index, _tick(record), record.get("record_id")
            )
    return out


def _message_flows(export: Mapping[str, Any], since: int) -> list[Flow]:
    flows = []
    for index, message in _messages(export, INBOUND) + _messages(export, OUTBOUND):
        tick = _tick(message)
        if tick is None or tick < since:
            continue
        inbound = message.get("direction") == INBOUND
        source, target = ("Earth", STATION_ID) if inbound else (STATION_ID, "Earth")
        flows.append(
            Flow(
                flow_id=f"rc-flow-{_digest('communication', index, tick, message.get('direction'))}",
                flow_type="communication",
                source_id=source,
                target_id=target,
                carrier=str(message.get("direction")),
                tick=tick,
                evidence=(_message_evidence(index, message),),
            )
        )
    return flows


def _transition_flows(export: Mapping[str, Any], since: int) -> list[Flow]:
    fleet = export.get("fleet") if isinstance(export.get("fleet"), Mapping) else {}
    flows = []
    for index, item in enumerate(_list(fleet, "transitions")):
        tick = _tick(item)
        if tick is None or tick < since:
            continue
        before, after = item.get("before") or {}, item.get("after") or {}
        flows.append(
            Flow(
                flow_id=f"rc-flow-{_digest('fleet', item.get('transition_id'))}",
                flow_type="fleet_transition",
                source_id=f"{item.get('fleet_id')}:{before.get('status')}",
                target_id=f"{item.get('fleet_id')}:{after.get('status')}",
                carrier=str(item.get("cause")),
                tick=tick,
                evidence=(
                    Evidence(
                        "fleet.transitions", index, tick, item.get("transition_id")
                    ),
                ),
            )
        )
    return flows


def _backlog_pressure(export: Mapping[str, Any]) -> list[Pressure]:
    inbound = _messages(export, INBOUND)
    queued = [(i, m) for i, m in inbound if m.get("status") == "queued"]
    if not inbound:
        return []
    return [
        Pressure(
            pressure_id="rc-pressure-delivery-backlog",
            pressure_type="delivery_backlog",
            subject_id=INBOUND,
            magnitude=len(queued) / len(inbound),
            unit="fraction of inbound messages",
            narrows="Requests sent to the station wait for the next delivery window before anyone there can act on them.",
            formula_id="rc.state.pressure.delivery_backlog.v1",
            evidence=tuple(_message_evidence(i, m) for i, m in (queued or inbound)),
        )
    ]


def _mapping(container: Any, key: str) -> Mapping[str, Any]:
    value = container.get(key) if isinstance(container, Mapping) else None
    return value if isinstance(value, Mapping) else {}


def _fleet_pressure(export: Mapping[str, Any]) -> list[Pressure]:
    entities = _mapping(_mapping(export, "fleet"), "entities")
    if not entities:
        return []
    idle = sorted(
        k
        for k, v in entities.items()
        if isinstance(v, Mapping) and v.get("status") != "operating"
    )
    cited = idle or sorted(entities)
    return [
        Pressure(
            pressure_id="rc-pressure-fleet-unavailability",
            pressure_type="fleet_unavailability",
            subject_id="fleet",
            magnitude=len(idle) / len(entities),
            unit="fraction of fleet entities",
            narrows="Fewer craft are free to take a new tasking until more of the fleet is operating.",
            formula_id="rc.state.pressure.fleet_unavailability.v1",
            evidence=tuple(Evidence("fleet.entities", key, None) for key in cited),
        )
    ]


def _message_sediment(export: Mapping[str, Any]) -> list[Sediment]:
    return [
        Sediment(
            sediment_id=f"rc-sediment-{_digest('message', i, _tick(m))}",
            sediment_type="undelivered_message",
            description="An inbound message has not reached the station yet.",
            origin_tick=_tick(m),
            origin=_message_evidence(i, m),
        )
        for i, m in _messages(export, INBOUND)
        if m.get("status") == "queued"
    ]


def _quarantine_sediment(manifest: Mapping[str, Any]) -> list[Sediment]:
    return [
        Sediment(
            sediment_id=f"rc-sediment-{_digest('quarantine', name)}",
            sediment_type="quarantined_fact",
            description=f"Run fact '{name}' is quarantined and unresolved.",
            origin_tick=None,
            origin=Evidence("manifest.active_quarantines", name, manifest.get("tick")),
        )
        for name in manifest.get("active_quarantines") or ()
    ]


def _resolution(
    item: Sediment, export: Mapping[str, Any], deliveries: Mapping[str, Evidence]
) -> tuple[Evidence, ...]:
    manifest = export["manifest"]
    if item.sediment_type == "quarantined_fact":
        lifted = item.origin.index not in (manifest.get("active_quarantines") or ())
        return (
            (Evidence("manifest.active_quarantines", "absent", manifest.get("tick")),)
            if lifted
            else ()
        )
    delivery = deliveries.get(str(item.origin.ledger_id))
    return (delivery,) if delivery else ()


def _sediment(
    export: Mapping[str, Any], previous: RiverCycleState | None
) -> list[Sediment]:
    current = {
        s.sediment_id: s
        for s in _message_sediment(export) + _quarantine_sediment(export["manifest"])
    }
    deliveries = _delivery_records(export)
    carried = []
    for item in previous.sediment if previous else ():
        if item.sediment_id in current or item.status != "active":
            carried.append(current.pop(item.sediment_id, item))
            continue
        proof = _resolution(item, export, deliveries)
        carried.append(
            _resolved(item, proof, export["manifest"].get("tick")) if proof else item
        )
    return carried + sorted(current.values(), key=lambda s: s.sediment_id)


def _resolved(
    item: Sediment, proof: tuple[Evidence, ...], tick: int | None
) -> Sediment:
    return Sediment(
        **{
            **item.__dict__,
            "status": "resolved",
            "resolved_tick": tick,
            "resolved_by": proof,
        }
    )


def _reservoirs(export: Mapping[str, Any]) -> list[Reservoir]:
    inbound = _messages(export, INBOUND)
    if not isinstance(export.get("communications"), list):
        return []
    held = [(i, m) for i, m in inbound if m.get("status") == "queued"]
    return [
        Reservoir(
            reservoir_id="rc-reservoir-earth-to-orion-delivery-window",
            reservoir_type="delivery_window",
            inflow=len(inbound),
            released=len(inbound) - len(held),
            held=len(held),
            unit="messages",
            evidence=tuple(_message_evidence(i, m) for i, m in inbound),
        )
    ]


def _feedback(export: Mapping[str, Any]) -> list[FeedbackReturn]:
    deliveries = _delivery_records(export)
    out = []
    for index, message in _messages(export, INBOUND):
        record = deliveries.get(str(message.get("message_id")))
        if record is None:
            continue
        out.append(
            FeedbackReturn(
                return_id=f"rc-return-{_digest('delivery', index, _tick(message))}",
                stage="candidate",
                origin_id=str(message.get("sender_id")),
                observed_outcome="The message reached the station and has a station record.",
                candidate_implication="The sender could learn of the delivery only through a station-to-Earth reply; nothing is sent or recorded on their behalf.",
                evidence=(_message_evidence(index, message), record),
            )
        )
    return out


def _channels(export: Mapping[str, Any]) -> list[ChannelState]:
    sources = {
        "communications": export.get("communications"),
        "fleet.transitions": (export.get("fleet") or {}).get("transitions")
        if isinstance(export.get("fleet"), Mapping)
        else None,
        "station_records": export.get("station_records"),
        "events": export.get("events"),
    }
    return [
        ChannelState(name, name, "available")
        if isinstance(value, list)
        else ChannelState(name, name, "absent", "field absent from run export")
        for name, value in sources.items()
    ]


def _nutrients(export: Mapping[str, Any], since: int) -> list[NutrientState]:
    out = []
    for name in ("station_records", "governed_records", "pilot_knowledge"):
        records = _list(export, name)
        new = sum(1 for r in records if (_tick(r) or -1) >= since)
        out.append(NutrientState(name, new, len(records)))
    return out


def _unresolved(
    export: Mapping[str, Any], channels: list[ChannelState]
) -> tuple[str, ...]:
    missing = [
        f"Channel '{c.channel_id}' is absent, so its flows and pressures are unknown."
        for c in channels
        if c.state != "available"
    ]
    population = export["manifest"].get("population") or {}
    crew = (
        []
        if population.get("current_human_crew_complement") is not None
        else [
            "The current human crew complement is unresolved, so no per-person pressure is derived."
        ]
    )
    return UNRESOLVED_ALWAYS + tuple(crew + missing)


def _checked_export(run_export: Mapping[str, Any]) -> dict[str, Any]:
    manifest = run_export.get("manifest")
    if not isinstance(manifest, Mapping) or not isinstance(manifest.get("tick"), int):
        raise RiverCycleInputError(
            "run export has no manifest tick; RiverCycle cannot derive state"
        )
    return {
        key: copy.deepcopy(run_export[key]) for key in READ_FIELDS if key in run_export
    }


def _new_flows(
    export: Mapping[str, Any], previous: RiverCycleState | None
) -> tuple[Flow, ...]:
    since = previous.tick if previous else 0
    seen = {f.flow_id for f in previous.flows} if previous else set()
    flows = _message_flows(export, since) + _transition_flows(export, since)
    return tuple(f for f in flows if f.flow_id not in seen)


def _state_provenance(manifest: Mapping[str, Any]) -> dict[str, Any]:
    keys = ("cloudbank_revision", "canonrec_revision", "runtime_contract_version")
    return {
        "source": "OrionL1Runtime.export_state",
        **{key: manifest.get(key) for key in keys},
        "formulas": dict(STATE_FORMULAS),
    }


def derive_state(
    run_export: Mapping[str, Any], previous: RiverCycleState | None = None
) -> RiverCycleState:
    """Derive the RiverCycle state at the export's tick. Changes nothing."""
    export = _checked_export(run_export)
    manifest = export["manifest"]
    tick = manifest["tick"]
    if previous is not None and previous.tick > tick:
        raise ValueError("previous state is ahead of this export")
    source_hash = _digest(deterministic_projection(export))
    channels = _channels(export)
    previous_id = previous.state_id if previous else None
    return RiverCycleState(
        state_id=f"rc-state-{_digest(source_hash, tick, previous_id)}",
        simulation_ref=str(manifest.get("run_id")),
        tick=tick,
        source_state_hash=source_hash,
        previous_state_id=previous_id,
        flows=_new_flows(export, previous),
        pressures=tuple(_backlog_pressure(export) + _fleet_pressure(export)),
        sediment=tuple(_sediment(export, previous)),
        reservoirs=tuple(_reservoirs(export)),
        channel_conditions=tuple(channels),
        nutrients=tuple(_nutrients(export, previous.tick if previous else 0)),
        feedback_returns=tuple(_feedback(export)),
        unresolved_questions=_unresolved(export, channels),
        provenance=_state_provenance(manifest),
    )
