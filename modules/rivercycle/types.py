"""RiverCycle Phase 1 data types (passive diagnostics, schema v1.0.0).

Every type here is an instrument record over an L1 run export. None of them
is a canon fact, a governance decision or an input back into the simulation.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

SCHEMA_VERSION = "1.0.0"
SCHEMA_ID = "aurora.rivercycle.telemetry/v1"

# How a value was obtained. "observed" is copied from the run export, "derived"
# is computed from observed values by a versioned formula, "inferred" adds an
# assumption, and the last two say why no value is given.
VALUE_STATUSES = ("observed", "derived", "inferred", "unavailable", "not_applicable")


@dataclass(frozen=True)
class Reading:
    """One instrument reading: a value, or the reason there is none."""

    name: str
    status: str
    unit: str
    value: float | None = None
    value_range: tuple[float | None, float | None] = (None, None)
    formula_id: str | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.status not in VALUE_STATUSES:
            raise ValueError(f"unknown reading status: {self.status}")
        has_value = self.value is not None
        if has_value != (self.status in {"observed", "derived", "inferred"}):
            raise ValueError(
                f"reading {self.name}: value presence does not match status {self.status}"
            )
        if not has_value and not self.reason:
            raise ValueError(f"reading {self.name}: a missing value needs a reason")

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["value_range"] = list(self.value_range)
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Reading:
        return cls(**{**data, "value_range": tuple(data["value_range"])})


@dataclass(frozen=True)
class RiverPacket:
    """One unit of flow: an event, message, transition or action in the ledger."""

    packet_id: str
    channel: str
    tick: int
    kind: str
    provenance: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RiverChannel:
    """A ledger path that packets move along, with its counts for one window."""

    channel_id: str
    source_field: str
    available: bool
    packets_in_window: int
    packets_total: int
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RiverNutrient:
    """Knowledge accrual: new epistemic records of one class in the window."""

    nutrient_id: str
    source_field: str
    records_in_window: int
    records_total: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RiverDecisionLog:
    """What the instrument itself did for one frame. It decides nothing in the run."""

    entries: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"entries": [dict(e) for e in self.entries]}


@dataclass(frozen=True)
class Riverthread808Frame:
    """Observation frame for the logistics and memory channels.

    Named for the domain of RIVERTHREAD_808 (ORION.ENTITY.0046, L1 Logistics &
    Memory Relay). It is an instrument view of those channels, not an action,
    statement or decision by the relay. Regulation is off in Phase 1.
    """

    relay_entity_id: str = "ORION.ENTITY.0046"
    mode: str = "observe_only"
    regulation_enabled: bool = False
    logistics_channels: tuple[str, ...] = ()
    memory_nutrients: tuple[str, ...] = ()
    relay_action: bool = False

    def __post_init__(self) -> None:
        if self.regulation_enabled or self.relay_action or self.mode != "observe_only":
            raise ValueError("RiverCycle Phase 1 frames are observe-only")

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["logistics_channels"] = list(self.logistics_channels)
        out["memory_nutrients"] = list(self.memory_nutrients)
        return out


@dataclass(frozen=True)
class RiverMediumFrame:
    """The full telemetry record for one observation of one run tick."""

    frame_id: str
    run_id: str
    seed: int | None
    tick: int
    window_ticks: int
    window_minutes: int
    channels: tuple[RiverChannel, ...]
    nutrients: tuple[RiverNutrient, ...]
    readings: tuple[Reading, ...]
    riverthread_808: Riverthread808Frame
    decision_log: RiverDecisionLog
    active_quarantines: tuple[str, ...] = ()
    schema_id: str = SCHEMA_ID
    schema_version: str = SCHEMA_VERSION
    phase: str = "phase1_passive_diagnostics"
    canon_status: str = "run_scoped_telemetry"
    provenance: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.phase != "phase1_passive_diagnostics":
            raise ValueError("RiverCycle frames are Phase 1 passive diagnostics only")
        if self.canon_status != "run_scoped_telemetry":
            raise ValueError("RiverCycle telemetry is run-scoped and never canon")

    def to_json(self) -> str:
        """Stable JSON text for one frame. Writing it anywhere is the caller's choice."""
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_id": self.schema_id,
            "schema_version": self.schema_version,
            "phase": self.phase,
            "canon_status": self.canon_status,
            "frame_id": self.frame_id,
            "run_id": self.run_id,
            "seed": self.seed,
            "tick": self.tick,
            "window_ticks": self.window_ticks,
            "window_minutes": self.window_minutes,
            "active_quarantines": list(self.active_quarantines),
            "channels": [c.to_dict() for c in self.channels],
            "nutrients": [n.to_dict() for n in self.nutrients],
            "readings": [r.to_dict() for r in self.readings],
            "riverthread_808": self.riverthread_808.to_dict(),
            "decision_log": self.decision_log.to_dict(),
            "provenance": dict(self.provenance),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RiverMediumFrame:
        r808 = dict(data["riverthread_808"])
        return cls(
            frame_id=data["frame_id"],
            run_id=data["run_id"],
            seed=data["seed"],
            tick=data["tick"],
            window_ticks=data["window_ticks"],
            window_minutes=data["window_minutes"],
            channels=tuple(RiverChannel(**c) for c in data["channels"]),
            nutrients=tuple(RiverNutrient(**n) for n in data["nutrients"]),
            readings=tuple(Reading.from_dict(r) for r in data["readings"]),
            riverthread_808=Riverthread808Frame(
                **{
                    **r808,
                    "logistics_channels": tuple(r808["logistics_channels"]),
                    "memory_nutrients": tuple(r808["memory_nutrients"]),
                }
            ),
            decision_log=RiverDecisionLog(tuple(data["decision_log"]["entries"])),
            active_quarantines=tuple(data["active_quarantines"]),
            schema_id=data["schema_id"],
            schema_version=data["schema_version"],
            phase=data["phase"],
            canon_status=data["canon_status"],
            provenance=dict(data["provenance"]),
        )
