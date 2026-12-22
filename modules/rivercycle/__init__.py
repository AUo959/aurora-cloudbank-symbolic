"""RiverCycle Phase 1: passive diagnostics over the L1 run export (issue #1467).

RiverCycle reads a run export and returns run-scoped telemetry frames. It does
not call the runtime, draw from the runtime's replay generator, inject events,
write memory or canon, or regulate anything. Phase 1 is diagnostic-only.

``derive_state`` (issue #1528) builds the passive flow, pressure and feedback
state, and ``project_for_narrative`` hands it to the Narrative River Adapter.
"""

from .formulas import FORMULAS
from .narrative_projection import PROJECTION_ID, project_for_narrative
from .observer import RiverCycleInputError, observe_run_export
from .state_engine import derive_state
from .state_types import RiverCycleState, equivalence_view
from .types import (
    SCHEMA_ID,
    SCHEMA_VERSION,
    VALUE_STATUSES,
    Reading,
    RiverChannel,
    RiverDecisionLog,
    RiverMediumFrame,
    RiverNutrient,
    RiverPacket,
    Riverthread808Frame,
)

__all__ = [
    "FORMULAS",
    "PROJECTION_ID",
    "SCHEMA_ID",
    "SCHEMA_VERSION",
    "VALUE_STATUSES",
    "Reading",
    "RiverChannel",
    "RiverCycleInputError",
    "RiverCycleState",
    "RiverDecisionLog",
    "RiverMediumFrame",
    "RiverNutrient",
    "RiverPacket",
    "Riverthread808Frame",
    "derive_state",
    "equivalence_view",
    "observe_run_export",
    "project_for_narrative",
]
