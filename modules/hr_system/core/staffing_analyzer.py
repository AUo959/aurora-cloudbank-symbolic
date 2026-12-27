"""
HR System - Staffing Analyzer
==============================
Anchor: T1-HRS-STAFFING-001
Team: AUo959-team
Ethics: Picard_Delta_3
DLP: CONFIDENTIAL

Staffing needs by department, from the crew records and from measured workload.
Without a workload reading it reports the need as unmeasured and recommends no change.
"""

import logging
from datetime import UTC, datetime
from typing import Any, Dict, List, Optional

from modules.hr.department import DepartmentReading, RoleNeed, load_org_map, role_need_matrix

logger = logging.getLogger(__name__)

UNMEASURED = "unmeasured"
TIMELINES = {
    "high": "Review now",
    "medium": "Review at the next HR strategy session",
    "low": "Review at the next HR strategy session",
}
ADDS_SOMEONE = {"reassign", "promote_acting", "assess_crew_first", "open_vacancy"}


class StaffingAnalyzer:
    """Read staffing needs through Orion's HR department (modules.hr.department)."""

    def __init__(self) -> None:
        """Load the recorded crew."""
        self._org_map = load_org_map()

    def analyze_department_needs(
        self,
        department: str,
        context_tag: Optional[str] = None,
        readings: Optional[List[DepartmentReading]] = None,
    ) -> Dict[str, Any]:
        """Analyze one department.

        Args:
            department: Words from a division name or a role, such as "engineering".
            context_tag: Optional DLP context tag.
            readings: Measured workload for roles in the department.

        Returns:
            Recorded headcount, and the change that the readings support. Headcount counts canon records,
            because the number of people aboard is unknown.
        """
        current = len(self._org_map.members(department))
        rows = role_need_matrix(readings or [])
        needed = [row for row in rows if row.recommendation in ADDS_SOMEONE]
        priority = self._priority(rows, needed)
        logger.info("Analyzed staffing: %d on record, %d roles needed", current, len(needed))
        return {
            "department": department,
            "current_staff": current,
            "recommended_staff": current + len(needed),
            "gap_analysis": {row.role: 1 for row in needed},
            "priority": priority,
            "rationale": self._rationale(department, current, rows),
            "estimated_impact": None,
            "timeline": TIMELINES.get(priority, "None until workload is measured"),
            "context_tag": context_tag or f"staffing_analysis_{datetime.now(UTC).isoformat()}",
        }

    @staticmethod
    def _priority(rows: List[RoleNeed], needed: List[RoleNeed]) -> str:
        if needed:
            return needed[0].priority
        return "low" if any(row.recommendation == "no_change" for row in rows) else UNMEASURED

    @staticmethod
    def _rationale(department: str, current: int, rows: List[RoleNeed]) -> str:
        head = f"{current} people on record work in {department}."
        if not rows:
            return f"{head} Nobody has measured workload there, so no change is recommended."
        return " ".join([head, *(f"{row.role}: {row.explanation}" for row in rows)])

    def get_department_list(self) -> List[str]:
        """Return the divisions that the crew records name."""
        return list(self._org_map.divisions())

    def get_organization_summary(self) -> Dict[str, Any]:
        """Summarize the whole crew on record."""
        divisions = self._org_map.divisions()
        total = sum(divisions.values())
        return {
            "total_current_staff": total,
            "total_recommended_staff": total,
            "total_gap": 0,
            "departments_analyzed": len(divisions),
            "high_priority_departments": [],
            "organization_capacity_utilization": None,
            "workload": UNMEASURED,
            "timestamp": datetime.now(UTC).isoformat(),
        }
