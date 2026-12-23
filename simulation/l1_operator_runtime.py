#!/usr/bin/env python3
"""Run the Earth-side operator against a live, in-memory Orion L1 runtime.

This is a rehearsal binding. The operator's consent receipts are simulated, so
the binding refuses any run that is persisted: simulated consent must never be
stored as if a person gave it.
"""

from __future__ import annotations

import uuid
from typing import Any, Callable, Dict

from l1_operator import OperatorSimulation
from l1_runtime import OrionL1Runtime
from l1_runtime_support import GovernanceError
from l1_runtime_types import EpistemicRecord, GovernanceReceipt
from l1_staffing import StaffingDemand

MINUTES_PER_DAY = 1440
STATION_NOTICES = ("shipment_received", "food_exhausted", "expansion_accepted", "expansion_declined")


class RuntimeLedger:
    """Send every personnel change through the governed runtime methods."""

    def __init__(self, runtime: OrionL1Runtime) -> None:
        """Bind to an initialized run that has no staff and is not persisted."""
        if runtime.state is None:
            raise RuntimeError("INIT has not created an L1 run")
        if runtime._run_root is not None:  # pylint: disable=protected-access
            raise GovernanceError("the operator rehearsal cannot write simulated consent into a persisted run")
        if runtime.state.manifest.tick or runtime.state.staffing.personnel:
            raise ValueError("the operator must join a fresh run")
        self.runtime = runtime
        self.staffing = runtime.state.staffing

    def hire(self, demand: StaffingDemand, receipt: GovernanceReceipt, _day: int) -> Dict[str, Any]:
        """Fill one seat through the runtime."""
        decision = self.runtime.plan_staffing(demand)
        return self.runtime.apply_staffing(demand, decision, receipt=receipt)

    def release(self, personnel_id: str, provenance: str, reason: str, receipt: GovernanceReceipt, _day: int) -> None:
        """Transfer one person off the station through the runtime."""
        self.runtime.transfer_personnel_off_station(
            personnel_id, provenance=provenance, rationale=reason, receipt=receipt
        )


class OperatorRehearsal:
    """Advance the station and its operator together, one Earth day at a time."""

    def __init__(
        self,
        runtime: OrionL1Runtime,
        build: Callable[[RuntimeLedger], OperatorSimulation],
    ) -> None:
        """Create the operator on top of the runtime's own staffing ledger."""
        self.runtime = runtime
        self.operator = build(RuntimeLedger(runtime))

    def run(self) -> Dict[str, Any]:
        """Run the whole scenario and return the operator summary."""
        for day in range(self.operator.scenario.days):
            self.step(day)
        self.operator.staffing.validate()
        return self.operator.summary()

    def step(self, day: int) -> None:
        """Advance the station one day, then let the operator act on it."""
        self.runtime.advance(MINUTES_PER_DAY)
        known = len(self.operator.events)
        self.operator.step(day)
        for event in self.operator.events[known:]:
            if event["actor"] == "station" and event["kind"] in STATION_NOTICES:
                self._record(event)

    def _record(self, event: Dict[str, Any]) -> None:
        """Put what the station itself saw into its own records."""
        state = self.runtime.state
        state.station_records.append(
            EpistemicRecord(
                record_id=str(uuid.uuid4()),
                subject=f"operator:{event['kind']}",
                value=dict(event),
                epistemic_class="station_record",
                provenance=f"operator-run:{self.operator.scenario.name}",
                confidence=1.0,
                tick=state.manifest.tick,
            )
        )


__all__ = ["OperatorRehearsal", "RuntimeLedger"]
