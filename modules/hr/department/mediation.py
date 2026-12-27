"""Lior Venn's desk: conflicts that someone reported, handled in confidence."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Set, Tuple

from .department import HRDepartment, load_department


@dataclass
class MediationCase:
    """A reported conflict. What was said stays in the case and out of every summary."""

    case_id: str
    parties: Tuple[str, ...]
    severity: int
    account: str
    opened_hour: float
    handler: str
    agreed: Set[str] = field(default_factory=set)
    closed: bool = False


class MediationDesk:
    """Opens cases from reports only; HR does not infer conflict by watching people."""

    def __init__(self, department: Optional[HRDepartment] = None) -> None:
        """Set the line of handlers: the mediator, the director, then whoever decides."""
        self.department = department or load_department()
        policy = self.department.config["mediation"]
        self._severities: Dict[int, str] = {int(key): name for key, name in policy["severities"].items()}
        self._hours: float = policy["escalate_after_hours"]
        self._line = (
            self.department.lead("mediation").name,
            self.department.director.name,
            self.department.decided_by,
        )
        self.cases: Dict[str, MediationCase] = {}

    def _handler(self, parties: Tuple[str, ...], start: int) -> str:
        for name in self._line[start:]:
            if name not in parties:
                return name
        raise ValueError("Everyone who could handle this case is a party to it; it needs someone outside HR's line")

    def open(self, parties: Tuple[str, ...], severity: int, account: str, hour: float) -> MediationCase:
        """Open a case from a report. A party to a conflict never mediates it."""
        named = tuple(dict.fromkeys(party.strip() for party in parties if party.strip()))
        if len(named) < 2 or not account.strip():
            raise ValueError("A case needs at least two parties and an account of what happened")
        if severity not in self._severities:
            raise ValueError(f"Severity must be one of {sorted(self._severities)}")
        start = {1: 0, 2: 0, 3: 1, 4: 2}[severity]
        case_id = f"HR-CASE-{len(self.cases) + 1:04d}"
        case = MediationCase(case_id, named, severity, account, hour, self._handler(named, start))
        self.cases[case_id] = case
        return case

    def escalate(self, case_id: str, hour: float) -> MediationCase:
        """Pass an open case up the line once its time is used."""
        case = self._open_case(case_id)
        if hour - case.opened_hour < self._hours:
            raise ValueError(f"{case_id} has {self._hours - hour + case.opened_hour:g} hours left with {case.handler}")
        position = self._line.index(case.handler) + 1
        if position == len(self._line):
            raise ValueError(f"{case.handler} is the last step")
        case.handler = self._handler(case.parties, position)
        case.opened_hour = hour
        return case

    def agree(self, case_id: str, party: str) -> bool:
        """Record one party's agreement, and close the case when every party has agreed."""
        case = self._open_case(case_id)
        if party not in case.parties:
            raise ValueError("Only a party to the case can agree to its outcome")
        case.agreed.add(party)
        case.closed = case.agreed == set(case.parties)
        return case.closed

    def _open_case(self, case_id: str) -> MediationCase:
        case = self.cases[case_id]
        if case.closed:
            raise ValueError(f"{case_id} is closed")
        return case

    def summary(self) -> Dict[str, Any]:
        """Count cases without naming anyone or repeating what they said."""
        still_open = [case for case in self.cases.values() if not case.closed]
        return {
            "reported": len(self.cases),
            "open": len(still_open),
            "closed_by_agreement": len(self.cases) - len(still_open),
            "open_by_severity": {
                name: sum(case.severity == level for case in still_open) for level, name in self._severities.items()
            },
        }
