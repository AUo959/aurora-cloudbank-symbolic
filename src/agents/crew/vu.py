"""
Vu - Helena Vu Agent
Cultural & HR Director of Orion Station

Agent: Vu
Full Name: Helena Vu
Crew ID: HR_001
Symbolic Tag: s.tag::culture.hr.helena_vu
Canon: ORION.ENTITY.0016 and canon/L1/station/HUMAN_RESOURCES.md in CanonRec

Vu answers through modules.hr.department. The agent returns only what the caller's evidence or the
crew records support, and says so when something has not been measured.
"""

from datetime import date
from typing import Any, Awaitable, Callable, Dict, List

from modules.hr.department import (
    Candidate,
    DepartmentReading,
    MediationDesk,
    OnboardingDesk,
    StrategySession,
    SurveyAnswer,
    load_department,
    read_culture,
    role_need_matrix,
)

from .base_agent import (
    AgentRole,
    BaseCrewAgent,
    ClearanceLevel,
    CrewAgentCapability,
    get_crew_agent,
    register_crew_agent,
)

ENDPOINT = "/api/crew/vu/process"
CAPABILITIES = {
    "Crew Welfare": "Report welfare and culture as group patterns from answers people agreed to share",
    "Conflict Mediation": "Route a reported conflict to a mediator who is not a party to it",
    "Onboarding": "Open an onboarding plan and show its first tasks",
    "Workforce Planning": "Turn workload evidence into a Role-Need Matrix",
    "HR Strategy Session": "Work through the Pilot's staffing ideas and end with a recommendation",
}


def _reading(row: Dict[str, Any]) -> DepartmentReading:
    return DepartmentReading(**{**row, "required_capabilities": tuple(row.get("required_capabilities", ()))})


def _candidate(row: Dict[str, Any]) -> Candidate:
    return Candidate(**{**row, "capabilities": tuple(row["capabilities"])})


def _need(context: Dict[str, Any], key: str) -> str:
    value = context.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"HR needs {key} to do this")
    return value


class Vu(BaseCrewAgent):
    """Helena Vu, who directs Human Resources and answers to Alex Thorne."""

    def __init__(self) -> None:
        """Register Vu's post. Canon records no clearance or deck for HR."""
        clearance = ClearanceLevel.L3_OPERATIONS  # The framework needs a value; canon gives none.
        super().__init__(
            agent_id="HR_001",
            surname="Vu",
            full_name="Helena Vu",
            role=AgentRole.HR,
            clearance=clearance,
            specializations=[
                "organizational_empathy",
                "conflict_mediation",
                "psychological_continuity",
                "ethical_hr_management",
                "cultural_integration",
                "crew_welfare",
            ],
            capabilities=[
                CrewAgentCapability(name, description, ENDPOINT, clearance.value)
                for name, description in CAPABILITIES.items()
            ],
            location="Orion Station; deck not recorded",
            division="Command & Ethics",
            symbolic_tag="s.tag::culture.hr.helena_vu",
            model="claude-sonnet-5-6",
            relay_liaison="Aurora Core",
            glyph_liaison="Axiomera",
        )
        self.department = load_department()
        self._tasks: Dict[str, Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]] = {
            "department": self._describe,
            "crew_welfare": self._assess_culture,
            "cultural_assessment": self._assess_culture,
            "conflict_resolution": self._route_conflict,
            "ethical_onboarding": self._plan_onboarding,
            "talent_development": self._plan_workforce,
            "strategy_session": self._hold_session,
        }

    async def _execute_task(self, task_type: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """Run one HR task on the evidence in its context."""
        task = self._tasks.get(task_type)
        if task is None:
            raise ValueError(f"Unknown task type for Vu: {task_type}")
        return {"task": task_type, "agent": self.surname, **await task(context)}

    async def _describe(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Describe the department: its people, functions, limits and unknowns."""
        return {"status": "on_record", "department": self.department.describe()}

    async def _assess_culture(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Report culture and welfare from consented answers, as group results only."""
        answers = [SurveyAnswer(**row) for row in context.get("answers", [])]
        report = read_culture(answers, self.department)
        return {
            "status": report.status,
            "scores": report.scores,
            "concerns": list(report.concerns),
            "respondents": report.respondents,
            "note": report.note,
        }

    async def _route_conflict(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Name who handles a reported conflict. The account is neither kept nor repeated."""
        desk = MediationDesk(self.department)
        parties = tuple(context.get("parties", ()))
        case = desk.open(parties, context.get("severity", 2), _need(context, "account"), hour=0)
        return {
            "status": "needs_mediation",
            "handler": case.handler,
            "escalate_after_hours": self.department.config["mediation"]["escalate_after_hours"],
            "closes_when": "every party agrees to the outcome",
        }

    async def _plan_onboarding(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Open an onboarding plan. Nothing in it is done until someone records evidence."""
        desk = OnboardingDesk(self.department)
        name = _need(context, "crew_member")
        desk.start(name, _need(context, "role"), _need(context, "manager"), context.get("buddy"))
        return {"status": "planned", "plan": desk.status(name)}

    async def _plan_workforce(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Build a Role-Need Matrix from the readings supplied."""
        readings = [_reading(row) for row in context.get("readings", [])]
        candidates = [_candidate(row) for row in context.get("candidates", [])]
        rows: List[Dict[str, Any]] = [row.to_dict() for row in role_need_matrix(readings, candidates)]
        return {
            "status": "recommendation" if rows else "unmeasured",
            "role_need_matrix": rows,
            "decided_by": self.department.decided_by,
        }

    async def _hold_session(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Run a strategy session over the Pilot's ideas and return its record."""
        session = StrategySession(
            [_reading(row) for row in context.get("readings", [])],
            department=self.department,
        )
        for row in context.get("candidates", []):
            session.add_candidate(_candidate(row))
        session.open()
        for idea in context.get("ideas", []):
            session.raise_idea(
                idea["why"],
                department=idea["department"],
                role=idea["role"],
                as_of=idea.get("as_of") or date.today().isoformat(),
                capabilities=idea.get("capabilities", ()),
            )
        return session.close()


# Auto-register agent
def get_vu() -> Vu:
    """Get or create Vu agent instance."""
    existing = get_crew_agent('vu')
    if existing:
        return existing

    agent = Vu()
    register_crew_agent(agent)
    return agent
