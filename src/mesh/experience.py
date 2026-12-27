"""What each crew member has done on the station's simulated hours, as they would remember it."""

import json
from pathlib import Path
from typing import Any, Dict, List

EXPERIENCE_FILE = Path("config") / "mesh" / "crew_experience.json"
WATCHES_REMEMBERED = 8
TASK_KEYS = ("finished", "worked_on")
HEADING = "Your recorded time on watch (simulated station hours: they happened to you, but are not settled canon):"


def load_experience(project_root: Path) -> Dict[str, List[Dict[str, Any]]]:
    """Return each agent's watches, oldest first, or nothing when none have been recorded."""
    path = project_root / EXPERIENCE_FILE
    if not path.exists():
        return {}
    saved = json.loads(path.read_text(encoding="utf-8"))
    return {
        person: [{**watch, **{key: [saved["tasks"][number] for number in watch[key]] for key in TASK_KEYS}}
                 for watch in watches]
        for person, watches in saved["crew"].items()
    }


def pack(crew: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Return the watches as the file keeps them: each task named once, and pointed to by its place in the list."""
    tasks: Dict[str, int] = {}
    packed = {
        person: [{**watch, **{key: [tasks.setdefault(task, len(tasks)) for task in watch[key]] for key in TASK_KEYS}}
                 for watch in watches]
        for person, watches in crew.items()
    }
    return {"tasks": list(tasks), "crew": packed}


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
