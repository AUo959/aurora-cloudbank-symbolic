"""What each crew member has done on the station's simulated hours, as they would remember it."""

import json
from pathlib import Path
from typing import Any, Dict, List

EXPERIENCE_FILE = Path("config") / "mesh" / "crew_experience.json"
WATCHES_REMEMBERED = 8
HEADING = "Your recorded time on watch (simulated station hours: they happened to you, but are not settled canon):"


def load_experience(project_root: Path) -> Dict[str, List[Dict[str, Any]]]:
    """Return each agent's watches, oldest first, or nothing when none have been recorded."""
    path = project_root / EXPERIENCE_FILE
    return json.loads(path.read_text(encoding="utf-8"))["crew"] if path.exists() else {}


def describe(watches: List[Dict[str, Any]]) -> str:
    """Tell a crew member's latest watches in plain lines, or return an empty string."""
    return "\n".join([HEADING, *map(_line, watches[-WATCHES_REMEMBERED:])]) if watches else ""


def _line(watch: Dict[str, Any]) -> str:
    parts = [
        f"{label} {'; '.join(watch[key])}"
        for label, key in (("Finished", "finished"), ("Worked on", "worked_on"), ("Alongside", "alongside"))
        if watch[key]
    ]
    hours = f"{watch['hours']} hour{'' if watch['hours'] == 1 else 's'}"
    return f"- {watch['date']}, a watch of {hours}: {'. '.join(parts)}."
