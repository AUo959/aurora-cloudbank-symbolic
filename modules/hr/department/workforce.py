"""Turn workload evidence into a Role-Need Matrix through the governed L1 staffing engine."""

from __future__ import annotations

import sys
from dataclasses import asdict, dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .department import PROJECT_ROOT

SIMULATION_DIR = PROJECT_ROOT / "simulation"
MEASURES = ("workload_utilization", "sustained_overtime_hours", "uncovered_shifts", "attrition_or_leave")
FLAGS = (
    "program_expansion",
    "new_capability_requirement",
    "safety_constraint",
    "separation_of_duties",
    "succession_risk",
)
URGENT = {"safety_or_ethics_constraint", "uncovered_shifts"}


@dataclass(frozen=True)
class DepartmentReading:
    """What a named source says about one role. None means nobody has measured it."""

    department: str
    role: str
    source: str
    as_of: str
    required_capabilities: Tuple[str, ...] = ()
    workload_utilization: Optional[float] = None
    sustained_overtime_hours: Optional[float] = None
    uncovered_shifts: Optional[int] = None
    attrition_or_leave: Optional[int] = None
    program_expansion: bool = False
    new_capability_requirement: bool = False
    safety_constraint: bool = False
    separation_of_duties: bool = False
    succession_risk: bool = False

    def __post_init__(self) -> None:
        """Refuse a reading that names no department, role, source or date."""
        if not all(value.strip() for value in (self.department, self.role, self.source, self.as_of)):
            raise ValueError("A reading needs a department, a role, a source and a date")

    @property
    def unmeasured(self) -> Tuple[str, ...]:
        """Name the measures that nobody has taken."""
        return tuple(name for name in MEASURES if getattr(self, name) is None)

    @property
    def has_evidence(self) -> bool:
        """Report whether anything at all was measured or flagged."""
        return len(self.unmeasured) < len(MEASURES) or any(getattr(self, name) for name in FLAGS)


@dataclass(frozen=True)
class Candidate:
    """Someone aboard who was assessed for a move, with the evidence for what they can do."""

    entity_id: str
    name: str
    department: str
    role: str
    capabilities: Tuple[str, ...]
    source: str
    overloaded: bool = False


@dataclass(frozen=True)
class RoleNeed:
    """One row of the Role-Need Matrix."""

    department: str
    role: str
    recommendation: str
    person: Optional[str]
    priority: str
    reasons: Tuple[str, ...]
    unmeasured: Tuple[str, ...]
    source: str
    as_of: str
    explanation: str

    def to_dict(self) -> Dict[str, Any]:
        """Return the row as plain data."""
        return asdict(self)


def _staffing() -> Any:
    """Import the L1 staffing engine, whose modules import each other by bare name."""
    if str(SIMULATION_DIR) not in sys.path:
        sys.path.append(str(SIMULATION_DIR))
    import l1_staffing

    return l1_staffing


def _seat(department: str, role: str) -> str:
    return "HR-REVIEW-" + "-".join("".join(c if c.isalnum() else " " for c in f"{department} {role}").upper().split())


def _demand(reading: DepartmentReading) -> Any:
    seat = _seat(reading.department, reading.role)
    return _staffing().StaffingDemand(
        demand_id=f"{seat}@{reading.as_of}",
        department=reading.department,
        role=reading.role,
        staffing_seat=seat,
        provenance=reading.source,
        required_capabilities=tuple(reading.required_capabilities),
        **{name: getattr(reading, name) or 0 for name in MEASURES},
        **{name: getattr(reading, name) for name in FLAGS},
    )


def _run_state(candidates: Iterable[Candidate]) -> Any:
    engine = _staffing()
    personnel = {
        person.entity_id: engine.PersonnelRecord(
            personnel_id=person.entity_id,
            employment_status="active",
            department=person.department,
            role=person.role,
            staffing_seat=f"CURRENT-{person.entity_id}",
            clearance_envelope=["unassigned_pending_review"],
            shift_status="unknown",
            workload_status="overloaded" if person.overloaded else "available_for_review",
            arrival_provenance=person.source,
            capabilities=list(person.capabilities),
        )
        for person in candidates
    }
    return engine.StaffingRunState(personnel=personnel)


def _priority(reasons: Sequence[str]) -> str:
    if URGENT.intersection(reasons):
        return "high"
    return "medium" if len(reasons) > 1 else "low"


def _row(reading: DepartmentReading, recommendation: str, explanation: str, **changes: Any) -> RoleNeed:
    values: Dict[str, Any] = {"person": None, "priority": "none", "reasons": ()}
    return RoleNeed(
        department=reading.department,
        role=reading.role,
        recommendation=recommendation,
        unmeasured=reading.unmeasured,
        source=reading.source,
        as_of=reading.as_of,
        explanation=explanation,
        **{**values, **changes},
    )


def _need(reading: DepartmentReading, candidates: List[Candidate]) -> RoleNeed:
    if not reading.has_evidence:
        return _row(reading, "measure_first", "Nothing about this role has been measured yet.")
    decision = _staffing().plan_staffing_action(_run_state(candidates), _demand(reading))
    if decision.action_type == "no_action":
        return _row(reading, "no_change", "No measured signal reaches a staffing threshold.")
    found = {"reasons": decision.reasons, "priority": _priority(decision.reasons)}
    if decision.personnel_id is not None:
        person = next(entry for entry in candidates if entry.entity_id == decision.personnel_id)
        kind = "reassign" if decision.action_type == "internal_reassignment" else "promote_acting"
        why = f"{person.name} was assessed as able to do this ({person.source})."
        return _row(reading, kind, why, person=person.name, **found)
    if not candidates:
        why = "Nobody aboard has been assessed for this role. Look at the crew before opening a post."
        return _row(reading, "assess_crew_first", why, **found)
    why = f"None of the {len(candidates)} people assessed can take this on, so HR would open a vacancy."
    return _row(reading, "open_vacancy", why, **found)


def role_need_matrix(
    readings: Iterable[DepartmentReading],
    candidates: Iterable[Candidate] = (),
) -> List[RoleNeed]:
    """Rank what each reading supports. This is a recommendation and it moves nobody."""
    people = list(candidates)
    order = {"high": 0, "medium": 1, "low": 2, "none": 3}
    rows = [_need(reading, people) for reading in readings]
    return sorted(rows, key=lambda row: (order[row.priority], row.department, row.role))
