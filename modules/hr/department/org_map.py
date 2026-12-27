"""Tomas Erien's map of the crew: divisions, teams, and where the record is thin."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Tuple

from .department import PROJECT_ROOT

REGISTRY_PATH = PROJECT_ROOT / "ORION_STATION_CANONICAL_STAFF_REGISTRY.json"
LEGACY_MARK = "Legacy"


@dataclass(frozen=True)
class CrewRecord:
    """One person with a canon record. A record does not prove that they are aboard."""

    entity_id: str
    name: str
    role: str
    division: str


@dataclass(frozen=True)
class OrgMap:
    """The recorded crew, grouped the way the staff registry groups them."""

    crew: Tuple[CrewRecord, ...]

    def divisions(self) -> Dict[str, int]:
        """Count recorded people in each division."""
        return dict(sorted(Counter(record.division for record in self.crew).items()))

    def members(self, department: str) -> Tuple[CrewRecord, ...]:
        """Return people whose division or role contains the given words."""
        wanted = department.strip().lower()
        if not wanted:
            raise ValueError("Name a department")
        return tuple(record for record in self.crew if wanted in f"{record.division} | {record.role}".lower())

    def find(self, name: str) -> CrewRecord:
        """Return one person by full recorded name, with or without a rank or title."""
        wanted = name.strip().lower()
        matches = [record for record in self.crew if wanted and _names(record, wanted)]
        if len(matches) != 1:
            raise KeyError(f"{name} matches {len(matches)} crew records")
        return matches[0]

    def findings(self) -> Dict[str, Any]:
        """Name the structural gaps that the records themselves show."""
        counts = self.divisions()
        return {
            "recorded_people": len(self.crew),
            "divisions": counts,
            "divisions_with_one_person": [name for name, count in counts.items() if count == 1],
            "people_without_a_current_division": [
                record.name for record in self.crew if record.division.startswith(LEGACY_MARK)
            ],
            "note": "Counts are canon records. The station's current complement is unknown.",
        }


def _names(record: CrewRecord, wanted: str) -> bool:
    recorded = record.name.lower()
    return recorded == wanted or recorded.endswith(f" {wanted}") and " " in wanted


def load_org_map(path: Path = REGISTRY_PATH) -> OrgMap:
    """Read the crew from the pinned staff registry."""
    registry = json.loads(Path(path).read_text(encoding="utf-8"))
    return OrgMap(
        crew=tuple(
            CrewRecord(row["canon_entity_id"], row["name"], row["role"], row["division"])
            for row in registry["human_staff"]
        )
    )
