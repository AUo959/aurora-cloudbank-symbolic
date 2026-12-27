"""Marla Osei's desk: bringing someone aboard in five phases, on evidence."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .department import HRDepartment, load_department


@dataclass
class OnboardingPlan:
    """One person's way aboard. Every finished task names the record that shows it."""

    name: str
    role: str
    manager: str
    buddy: str
    phase: str
    done: Dict[str, str] = field(default_factory=dict)
    finished: bool = False


class OnboardingDesk:
    """Runs onboarding plans and refuses to move someone on without the work done."""

    def __init__(self, department: Optional[HRDepartment] = None) -> None:
        """Take phases, tasks and the threshold from the department's config."""
        self.department = department or load_department()
        policy = self.department.config["onboarding"]
        self._tasks: Dict[str, List[str]] = {phase["id"]: list(phase["tasks"]) for phase in policy["phases"]}
        self._advance_at: float = policy["advance_at"]
        self.plans: Dict[str, OnboardingPlan] = {}

    def start(self, name: str, role: str, manager: str, buddy: Optional[str] = None) -> OnboardingPlan:
        """Open a plan in pre-arrival. The specialist is the buddy unless someone else is named."""
        if not all(value.strip() for value in (name, role, manager)):
            raise ValueError("Onboarding needs a name, a role and a manager")
        if name in self.plans:
            raise ValueError(f"{name} already has an onboarding plan")
        chosen = buddy or self.department.lead("onboarding").name
        plan = OnboardingPlan(name, role, manager, chosen, next(iter(self._tasks)))
        self.plans[name] = plan
        return plan

    def complete(self, name: str, task: str, evidence: str) -> None:
        """Record one finished task of the current phase with its evidence."""
        plan = self.plans[name]
        if task not in self._tasks[plan.phase]:
            raise ValueError(f"{task} is not a {plan.phase} task")
        if not evidence.strip():
            raise ValueError("A finished task needs evidence")
        plan.done[task] = evidence

    def status(self, name: str) -> Dict[str, Any]:
        """Return where someone is and what is still open."""
        plan = self.plans[name]
        tasks = self._tasks[plan.phase]
        still_open = [task for task in tasks if task not in plan.done]
        return {
            "name": plan.name,
            "role": plan.role,
            "manager": plan.manager,
            "buddy": plan.buddy,
            "phase": plan.phase,
            "completion": 1 - len(still_open) / len(tasks),
            "open_tasks": still_open,
            "finished": plan.finished,
        }

    def advance(self, name: str) -> Dict[str, Any]:
        """Move someone to the next phase once enough of this one is done."""
        plan = self.plans[name]
        status = self.status(name)
        if plan.finished:
            raise ValueError(f"{name} has finished onboarding")
        if status["completion"] < self._advance_at:
            raise ValueError(f"{name} still has open {plan.phase} tasks: {', '.join(status['open_tasks'])}")
        phases = list(self._tasks)
        position = phases.index(plan.phase) + 1
        if position == len(phases):
            plan.finished = True
        else:
            plan.phase = phases[position]
        return self.status(name)
