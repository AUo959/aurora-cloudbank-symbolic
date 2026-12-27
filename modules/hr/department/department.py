"""Who works in Orion's HR department, what each of them leads, and who decides."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEPARTMENT_PATH = PROJECT_ROOT / "config" / "hr" / "orion_hr_department.json"


@dataclass(frozen=True)
class Post:
    """One staffed HR post, tied to its canon character record."""

    entity_id: str
    name: str
    title: str
    mesh_agent: str


@dataclass(frozen=True)
class HRDepartment:
    """The department as canon records it."""

    posts: Tuple[Post, ...]
    functions: Mapping[str, Mapping[str, str]]
    decided_by: str
    config: Mapping[str, Any]

    def post(self, entity_id: str) -> Post:
        """Return the post held by a canon entity."""
        for post in self.posts:
            if post.entity_id == entity_id:
                return post
        raise KeyError(f"No HR post for {entity_id}")

    def lead(self, function: str) -> Post:
        """Return who leads one of the department's functions."""
        if function not in self.functions:
            raise KeyError(f"HR has no function named {function}; it has {', '.join(sorted(self.functions))}")
        return self.post(self.functions[function]["lead"])

    @property
    def director(self) -> Post:
        """Return the director, who holds the first post on record."""
        return self.posts[0]

    def describe(self) -> Dict[str, Any]:
        """Summarize the department for a reader or an API response."""
        return {
            "department_id": self.config["department_id"],
            "layer": self.config["layer"],
            "address": self.config["address"],
            "mission": self.config["mission"],
            "posts": [{"name": post.name, "title": post.title, "entity_id": post.entity_id} for post in self.posts],
            "functions": {
                name: {"lead": self.lead(name).name, "does": spec["does"]} for name, spec in self.functions.items()
            },
            "decided_by": self.decided_by,
            "limits": list(self.config["limits"]),
            "unknown": list(self.config["unknown"]),
            "canon_source": self.config["canon_source"],
        }


def load_department(path: Path = DEPARTMENT_PATH) -> HRDepartment:
    """Load the department and refuse a config whose functions name nobody on staff."""
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    if config["layer"] != "L1":
        raise ValueError("Orion's HR department belongs to L1")
    department = HRDepartment(
        posts=tuple(Post(**post) for post in config["posts"]),
        functions=config["functions"],
        decided_by=config["decides"]["name"],
        config=config,
    )
    for function in department.functions:
        department.lead(function)
    return department
