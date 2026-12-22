"""On/off comparison harness for RiverCycle Phase 1.

Runs the same seeded L1 schedule twice, once with RiverCycle observing after
every tick and once without, and compares a deterministic projection of the
two runs. Phase 1 passes only when the projections and replay-generator
counters match exactly. The harness also times the observer.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .observer import observe_run_export
from .types import RiverMediumFrame

SIMULATION_DIR = Path(__file__).resolve().parents[2] / "simulation"
# Phase 0 baseline receipt: CloudBank a436a5dd, seed 1337.
BASELINE_REVISION = "a436a5dd" + "0" * 32
BASELINE_SEED = 1337


def _runtime_class() -> Any:
    if str(SIMULATION_DIR) not in sys.path:
        sys.path.insert(0, str(SIMULATION_DIR))
    from l1_runtime import OrionL1Runtime

    return OrionL1Runtime


@dataclass(frozen=True)
class Schedule:
    """A seeded L1 schedule: ticks to advance and messages to send before a tick."""

    seed: int = BASELINE_SEED
    ticks: int = 12
    elapsed_minutes: int = 15
    messages: Mapping[int, Sequence[str]] = field(
        default_factory=lambda: {0: ("status check",)}
    )
    cloudbank_revision: str = BASELINE_REVISION


@dataclass
class RunResult:
    projection: dict[str, Any]
    rng_counter: int
    frames: list[RiverMediumFrame]
    observe_seconds: float


def _event_projection(event: Mapping[str, Any]) -> list[Any]:
    keys = (
        "tick",
        "kind",
        "summary",
        "elapsed_minutes",
        "cause",
        "fleet_transition_ids",
    )
    return [event.get(k) for k in keys]


def _message_projection(message: Mapping[str, Any]) -> list[Any]:
    return [
        message.get(k)
        for k in ("tick", "direction", "status", "delivered_tick", "content")
    ]


def _items(container: Any, key: str) -> list[Any]:
    value = container.get(key) if isinstance(container, Mapping) else None
    return value if isinstance(value, list) else []


def _fleet_projection(export: Mapping[str, Any]) -> tuple[list[Any], dict[str, Any]]:
    fleet = export.get("fleet") if isinstance(export.get("fleet"), Mapping) else {}
    entities = (
        fleet.get("entities") if isinstance(fleet.get("entities"), Mapping) else {}
    )
    transitions = [
        [t.get("transition_id"), t.get("fleet_id"), t.get("tick"), t.get("after")]
        for t in _items(fleet, "transitions")
    ]
    return transitions, {k: v.get("status") for k, v in sorted(entities.items())}


def deterministic_projection(export: Mapping[str, Any]) -> dict[str, Any]:
    """The parts of an L1 export that a seeded run must reproduce exactly.

    Event and message ids are uuid4 values, so they are left out; everything
    else that the world process decides is kept.
    """
    transitions, fleet_status = _fleet_projection(export)
    return {
        "tick": export["manifest"].get("tick"),
        "events": [_event_projection(e) for e in _items(export, "events")],
        "fleet_transitions": transitions,
        "fleet_status": fleet_status,
        "communications": [
            _message_projection(m) for m in _items(export, "communications")
        ],
        "character_actions": [
            a.get("action_id") for a in _items(export, "character_actions")
        ],
        "staffing_actions": [
            a.get("action_id") for a in _items(export.get("staffing"), "actions")
        ],
    }


def projection_digest(projection: Mapping[str, Any]) -> str:
    payload = json.dumps(projection, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def run_schedule(
    schedule: Schedule, *, observe: bool, window_ticks: int = 4
) -> RunResult:
    runtime = _runtime_class()()
    runtime.init_run(
        cloudbank_revision=schedule.cloudbank_revision,
        seed=schedule.seed,
        persist=False,
    )
    frames: list[RiverMediumFrame] = []
    spent = 0.0
    for tick in range(schedule.ticks):
        for content in schedule.messages.get(tick, ()):
            runtime.send_communication(content)
        runtime.advance(schedule.elapsed_minutes)
        if observe:
            started = time.perf_counter()
            frames.append(
                observe_run_export(runtime.export_state(), window_ticks=window_ticks)
            )
            spent += time.perf_counter() - started
    export = runtime.export_state()
    return RunResult(
        deterministic_projection(export), runtime._rng._counter, frames, spent
    )


def compare(
    schedule: Schedule | None = None, *, window_ticks: int = 4
) -> dict[str, Any]:
    """Run the schedule with RiverCycle off and on and report whether they match."""
    schedule = schedule or Schedule()
    started = time.perf_counter()
    off = run_schedule(schedule, observe=False, window_ticks=window_ticks)
    off_seconds = time.perf_counter() - started
    on = run_schedule(schedule, observe=True, window_ticks=window_ticks)
    off_digest, on_digest = (
        projection_digest(off.projection),
        projection_digest(on.projection),
    )
    return {
        "seed": schedule.seed,
        "ticks": schedule.ticks,
        "window_ticks": window_ticks,
        "projection_digest_off": off_digest,
        "projection_digest_on": on_digest,
        "projections_match": off_digest == on_digest,
        "rng_counter_off": off.rng_counter,
        "rng_counter_on": on.rng_counter,
        "rng_untouched": off.rng_counter == on.rng_counter,
        "frames": len(on.frames),
        "observe_seconds_total": on.observe_seconds,
        "observe_seconds_per_tick": on.observe_seconds / max(1, len(on.frames)),
        "run_seconds_off": off_seconds,
        "last_frame": on.frames[-1].to_dict() if on.frames else None,
    }


_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
FIXTURE_FIELDS = (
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
    "governance_receipts",
)
FIXTURE_SCHEDULE = Schedule(
    ticks=8, messages={0: ("status check",), 3: ("request maintenance summary",)}
)


def fixture_export(schedule: Schedule = FIXTURE_SCHEDULE) -> dict[str, Any]:
    """A run export with uuid4 values and wall-clock time replaced, so it is byte-stable.

    Each uuid is renamed by order of first appearance, which keeps every
    cross-reference (a station record's subject, a delivery record) intact.
    """
    runtime = _runtime_class()()
    runtime.init_run(
        cloudbank_revision=schedule.cloudbank_revision,
        seed=schedule.seed,
        persist=False,
    )
    for tick in range(schedule.ticks):
        for content in schedule.messages.get(tick, ()):
            runtime.send_communication(content)
        runtime.advance(schedule.elapsed_minutes)
    export = runtime.export_state()
    text = json.dumps(
        {k: export.get(k) for k in FIXTURE_FIELDS}, sort_keys=True, default=str
    )
    names: dict[str, str] = {}
    text = _UUID.sub(
        lambda m: names.setdefault(m.group(0), f"fixture-{len(names) + 1:04d}"), text
    )
    data = json.loads(text)
    data["manifest"]["created_at"] = "fixture"
    return data
