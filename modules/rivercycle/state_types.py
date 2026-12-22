"""RiverCycle state contract (issue #1528, Phase 1: passive deterministic state).

These records describe flow, pressure and feedback in an L1 run. They are
derived from the run export, carry the ledger evidence they came from and
change nothing. Pressure narrows what is possible; no record here names a
response, an outcome or an actor's choice.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from typing import Any

STATE_SCHEMA_ID = "aurora.rivercycle.state/v1"
STATE_SCHEMA_VERSION = "1.0.0"
SEDIMENT_STATUSES = ("active", "resolved", "superseded")
FEEDBACK_STAGES = ("observed", "candidate", "approved")


@dataclass(frozen=True)
class Evidence:
    """A pointer into the run export.

    ``ledger`` and ``index`` are replay-stable. ``ledger_id`` is the record's
    own id in that run (uuid4 for events and messages), kept for audit and left
    out of the replay-equivalence view.
    """

    ledger: str
    index: int | str
    tick: int | None
    ledger_id: str | None = None

    @property
    def ref(self) -> str:
        return f"{self.ledger}[{self.index}]"


@dataclass(frozen=True)
class Flow:
    flow_id: str
    flow_type: str
    source_id: str
    target_id: str
    carrier: str
    tick: int
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True)
class Pressure:
    """A condition that narrows choices. It holds no response or outcome."""

    pressure_id: str
    pressure_type: str
    subject_id: str
    magnitude: float
    unit: str
    narrows: str
    formula_id: str
    evidence: tuple[Evidence, ...]

    def __post_init__(self) -> None:
        if not 0.0 <= self.magnitude <= 1.0:
            raise ValueError(
                f"pressure {self.pressure_id}: magnitude must be in [0, 1]"
            )
        if not self.evidence:
            raise ValueError(f"pressure {self.pressure_id}: a pressure needs evidence")


@dataclass(frozen=True)
class Sediment:
    """Unresolved residue. It stays active until evidence resolves or supersedes it."""

    sediment_id: str
    sediment_type: str
    description: str
    origin_tick: int | None
    origin: Evidence
    status: str = "active"
    resolved_tick: int | None = None
    resolved_by: tuple[Evidence, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in SEDIMENT_STATUSES:
            raise ValueError(f"unknown sediment status: {self.status}")
        if self.status != "active" and not self.resolved_by:
            raise ValueError(f"sediment {self.sediment_id}: resolution needs evidence")


@dataclass(frozen=True)
class Reservoir:
    """A buffer that delays pressure. What flows in is either released or still held."""

    reservoir_id: str
    reservoir_type: str
    inflow: int
    released: int
    held: int
    unit: str
    evidence: tuple[Evidence, ...]

    def __post_init__(self) -> None:
        if min(self.inflow, self.released, self.held) < 0:
            raise ValueError(
                f"reservoir {self.reservoir_id}: counts cannot be negative"
            )
        if self.inflow != self.released + self.held:
            raise ValueError(
                f"reservoir {self.reservoir_id}: inflow must equal released plus held"
            )


@dataclass(frozen=True)
class ChannelState:
    channel_id: str
    source_field: str
    state: str
    reason: str | None = None


@dataclass(frozen=True)
class NutrientState:
    nutrient_id: str
    records_new: int
    records_total: int


@dataclass(frozen=True)
class FeedbackReturn:
    """A downstream result that may bear on its origin.

    ``observed`` is the outcome seen in the ledger. ``candidate`` adds a
    proposed implication for the origin. ``approved`` is only possible with an
    approval reference from governance; RiverCycle never approves and never
    changes the origin.
    """

    return_id: str
    stage: str
    origin_id: str
    observed_outcome: str
    candidate_implication: str | None
    evidence: tuple[Evidence, ...]
    approval_ref: str | None = None

    def __post_init__(self) -> None:
        if self.stage not in FEEDBACK_STAGES:
            raise ValueError(f"unknown feedback stage: {self.stage}")
        if (self.stage == "approved") != (self.approval_ref is not None):
            raise ValueError(
                f"feedback {self.return_id}: approval_ref goes with stage 'approved' only"
            )
        if self.stage != "observed" and not self.candidate_implication:
            raise ValueError(
                f"feedback {self.return_id}: a candidate names its implication"
            )


@dataclass(frozen=True)
class RiverCycleState:
    state_id: str
    simulation_ref: str
    tick: int
    source_state_hash: str
    previous_state_id: str | None
    flows: tuple[Flow, ...]
    pressures: tuple[Pressure, ...]
    sediment: tuple[Sediment, ...]
    reservoirs: tuple[Reservoir, ...]
    channel_conditions: tuple[ChannelState, ...]
    nutrients: tuple[NutrientState, ...]
    feedback_returns: tuple[FeedbackReturn, ...]
    unresolved_questions: tuple[str, ...]
    actor_interpretations: tuple[dict[str, Any], ...] = ()
    provenance: dict[str, Any] = field(default_factory=dict)
    schema_id: str = STATE_SCHEMA_ID
    schema_version: str = STATE_SCHEMA_VERSION
    canon_status: str = "run_scoped_state"
    mutation_policy: str = "none"

    def __post_init__(self) -> None:
        if self.canon_status != "run_scoped_state" or self.mutation_policy != "none":
            raise ValueError("RiverCycle state is run-scoped and mutates nothing")
        if self.actor_interpretations:
            raise ValueError("RiverCycle does not author actor interpretations")
        if any(r.stage == "approved" for r in self.feedback_returns):
            raise ValueError("Phase 1 state holds no approved upstream changes")

    def to_dict(self) -> dict[str, Any]:
        return {f.name: _plain(getattr(self, f.name)) for f in fields(self)}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))


def _plain(value: Any) -> Any:
    if hasattr(value, "__dataclass_fields__"):
        return {k: _plain(v) for k, v in asdict(value).items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value


def equivalence_view(state: dict[str, Any]) -> dict[str, Any]:
    """The replay-equivalence contract: equal views mean equivalent states.

    Drops the run id and every ``ledger_id`` (uuid4 values that differ between
    otherwise identical runs). Everything else must match.
    """

    def strip(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                k: strip(v)
                for k, v in value.items()
                if k not in {"ledger_id", "simulation_ref"}
            }
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value

    return strip(state)
