#!/usr/bin/env python3
"""Give an unnamed, already present crew member a minimal run record.

A hire adds a person to the station. This does not: the person was part of the
complement before anyone looked, so the complement stays the same.
"""

from __future__ import annotations

import copy
from dataclasses import asdict
from typing import Any, Dict, Optional

from l1_staffing import (
    PersonnelRecord,
    StaffingDemand,
    StaffingRunState,
    ensure_active_seat,
    minimal_personnel_record,
)
from l1_staffing_validation import BACKGROUND_IDENTIFICATION, stable_id


def identified_background_count(staffing: StaffingRunState) -> int:
    """Count crew this run has already picked out of the background."""
    return sum(action["action_type"] == BACKGROUND_IDENTIFICATION for action in staffing.actions)


def background_limit(population: Any) -> Optional[int]:
    """Return the most unnamed crew there can be: the complement if known, else capacity."""
    ceiling = population.current_human_crew_complement
    if ceiling is None:
        ceiling = population.crew_capacity
    return None if ceiling is None else max(0, ceiling - population.identified_human_records)


def identify_background_crew(
    staffing: StaffingRunState,
    assignment: StaffingDemand,
    *,
    limit: Optional[int],
    receipt_id: str,
    tick: int,
) -> Dict[str, Any]:
    """Record an existing crew member's post without inventing who they are."""
    staffing.validate()
    assignment.validate()
    if assignment.engagement_class != "employee":
        raise ValueError("contractors and visitors are not part of the crew complement")
    if limit is not None and identified_background_count(staffing) >= limit:
        raise ValueError("no unidentified crew remain in the complement")
    if not receipt_id:
        raise ValueError("background identification requires governance receipt identity")
    ensure_active_seat(staffing, assignment)
    person = _existing_person(staffing, assignment)
    staffing.personnel[person.personnel_id] = person
    action = {
        "action_id": stable_id("staffing-action", BACKGROUND_IDENTIFICATION, person.personnel_id, str(tick)),
        "action_type": BACKGROUND_IDENTIFICATION,
        "demand_id": assignment.demand_id,
        "personnel_id": person.personnel_id,
        "staffing_seat": assignment.staffing_seat,
        "receipt_id": receipt_id,
        "tick": tick,
        "rationale": "An existing crew member became relevant; the crew complement is unchanged.",
        "demand_provenance": assignment.provenance,
        "before": None,
        "after": asdict(person),
        "canon_status": "run_state",
    }
    staffing.actions.append(action)
    staffing.validate()
    return copy.deepcopy(action)


def _existing_person(staffing: StaffingRunState, assignment: StaffingDemand) -> PersonnelRecord:
    person = minimal_personnel_record(staffing, assignment, BACKGROUND_IDENTIFICATION)
    person.arrival_provenance = f"existing_complement:{assignment.provenance}"
    person.shift_status = "unrecorded"
    return person


__all__ = ["background_limit", "identified_background_count", "identify_background_crew"]
