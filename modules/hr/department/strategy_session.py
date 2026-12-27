"""The live HR strategy session the Pilot asked for in April 2025."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional

from .department import HRDepartment, load_department
from .org_map import OrgMap, load_org_map
from .workforce import Candidate, DepartmentReading, RoleNeed, role_need_matrix

PILOT = "The Pilot"
Voice = Callable[[str, str, Mapping[str, Any]], str]


@dataclass(frozen=True)
class SessionTurn:
    """One thing said, with the facts behind it."""

    speaker: str
    text: str
    facts: Mapping[str, Any]


class StrategySession:
    """A conversation between the Pilot and HR that ends in a Role-Need Matrix.

    Facts come from the crew records and from readings with a source. An optional voice may reword what a
    staff member says; the facts recorded with each turn, and the matrix, do not pass through it.
    """

    def __init__(
        self,
        readings: Iterable[DepartmentReading] = (),
        candidates: Iterable[Candidate] = (),
        *,
        department: Optional[HRDepartment] = None,
        org_map: Optional[OrgMap] = None,
        voice: Optional[Voice] = None,
    ) -> None:
        """Set out the evidence that HR brings into the room."""
        self.department = department or load_department()
        self.org_map = org_map or load_org_map()
        self.readings: List[DepartmentReading] = list(readings)
        self.candidates: List[Candidate] = list(candidates)
        self.turns: List[SessionTurn] = []
        self.closed = False
        self._voice = voice

    def _say(self, function: str, text: str, facts: Mapping[str, Any]) -> SessionTurn:
        speaker = self.department.lead(function).name
        spoken = self._voice(speaker, text, facts) if self._voice else text
        turn = SessionTurn(speaker, spoken, facts)
        self.turns.append(turn)
        return turn

    def _hear(self, text: str) -> None:
        if self.closed:
            raise ValueError("This session has ended")
        if not text.strip():
            raise ValueError("Say something first")
        self.turns.append(SessionTurn(PILOT, text.strip(), {}))

    def open(self) -> List[SessionTurn]:
        """Start with what is known about the crew and what nobody has measured."""
        if self.turns:
            raise ValueError("This session has already started")
        findings = self.org_map.findings()
        thin = ", ".join(findings["divisions_with_one_person"]) or "none"
        self._say(
            "org_map",
            f"We have records for {findings['recorded_people']} people in {len(findings['divisions'])} divisions. "
            f"Divisions with one recorded person: {thin}. {findings['note']}",
            findings,
        )
        measured = [reading for reading in self.readings if reading.has_evidence]
        facts = {"readings": len(self.readings), "with_evidence": len(measured)}
        text = (
            f"I have {len(measured)} role readings with evidence to go through. Where do you want to grow?"
            if measured
            else "I have no workload readings, so I can't tell you who is stretched. Where do you want to grow?"
        )
        self._say("strategy_session", text, facts)
        return list(self.turns)

    def raise_idea(
        self,
        text: str,
        *,
        department: str,
        role: str,
        as_of: str,
        capabilities: Iterable[str] = (),
        new_capability: bool = False,
    ) -> SessionTurn:
        """Put one of the Pilot's ideas on the table and answer with who already does this work."""
        self._hear(text)
        needed = tuple(capabilities)
        self.readings.append(
            DepartmentReading(
                department=department,
                role=role,
                source="The Pilot, in this session",
                as_of=as_of,
                required_capabilities=needed,
                program_expansion=True,
                new_capability_requirement=new_capability,
            )
        )
        members = self.org_map.members(department)
        facts = {
            "department": department,
            "role": role,
            "recorded_members": [f"{record.name}, {record.role}" for record in members],
        }
        if members:
            heard = f"People on record in {department}: {'; '.join(facts['recorded_members'])}."
        else:
            heard = f"Nobody on record works in {department}, so this would be a new team."
        return self._say("recruitment", f"{heard} I've added {role} to the matrix.", facts)

    def ask(self, text: str, function: str) -> SessionTurn:
        """Ask the person who leads a function about it, and get the facts on record."""
        self._hear(text)
        if function == "org_map":
            findings = self.org_map.findings()
            loose = ", ".join(findings["people_without_a_current_division"]) or "nobody"
            return self._say(function, f"Still listed under an old staff grouping: {loose}.", findings)
        if function in ("workforce", "recruitment", "strategy_session"):
            rows = self.matrix()
            stated = "; ".join(f"{row.role} in {row.department}: {_words(row)}" for row in rows)
            return self._say(function, stated or "There is nothing on the table yet.", {"rows": len(rows)})
        spec = self.department.functions[function]
        return self._say(function, spec["does"], {"function": function})

    def add_candidate(self, candidate: Candidate) -> None:
        """Add someone whose fit was assessed, after checking that they are on record."""
        record = self.org_map.find(candidate.name)
        if record.entity_id != candidate.entity_id:
            raise ValueError(f"{candidate.name} is {record.entity_id}, not {candidate.entity_id}")
        self.candidates.append(replace(candidate, name=record.name))

    def matrix(self) -> List[RoleNeed]:
        """Return the Role-Need Matrix as the evidence stands now."""
        return role_need_matrix(self.readings, self.candidates)

    def close(self) -> Dict[str, Any]:
        """End the session with the matrix and hand the decision to whoever holds it."""
        if self.closed:
            raise ValueError("This session has ended")
        rows = self.matrix()
        self._say(
            "strategy_session",
            f"That gives us {len(rows)} rows. I'll take them to {self.department.decided_by}, who decides.",
            {"rows": len(rows)},
        )
        self.closed = True
        return {
            "session": "hr_strategy_session",
            "layer": "L1",
            "status": "recommendation",
            "decided_by": self.department.decided_by,
            "role_need_matrix": [row.to_dict() for row in rows],
            "transcript": [{"speaker": turn.speaker, "text": turn.text} for turn in self.turns],
            "crew_changed": False,
            "canon_source": self.department.config["canon_source"],
        }


def _words(row: RoleNeed) -> str:
    label = row.recommendation.replace("_", " ")
    return f"{label} ({row.person})" if row.person else label
