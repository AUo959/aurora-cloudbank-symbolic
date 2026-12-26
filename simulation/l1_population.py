#!/usr/bin/env python3
"""Typed Orion population counts, derived from the staff registry and the canon index.

Terms, evidence and decisions live in ``config/l1_population_model.json``.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = PROJECT_ROOT / "config" / "l1_population_model.json"
REGISTRY_GROUPS = {
    "aurora_core": "ai_core",
    "l1_relay_agents": "l1_relay_agents",
    "halo_continuity_entity": "halo_system_entities",
    "l3_frameworks": "l3_framework_systems",
}
DERIVED_FIELDS = (
    "identified_human_records",
    "persona_resolved_humans",
    "partially_resolved_humans",
    "system_entities",
)


@dataclass(frozen=True)
class CoverageReport:
    """How a staffing requirement is met, in head counts only."""

    required: Dict[str, int]
    filled_by_identified: Dict[str, int]
    filled_by_background: Dict[str, int]
    uncovered: Dict[str, int]
    background_crew: Optional[int]
    background_known: bool

    def as_dict(self) -> Dict[str, Any]:
        """Return the report as plain data."""
        return asdict(self)


def _read(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_sources(root: Path = PROJECT_ROOT) -> Dict[str, Dict[str, Any]]:
    """Load the population model with the registry and canon index it names."""
    model = _read(root / MODEL_PATH.relative_to(PROJECT_ROOT))
    rules = model["persona_resolution"]
    return {
        "model": model,
        "registry": _read(root / rules["registry_path"]),
        "index": _read(root / rules["status_source_path"]),
    }


def persona_resolution(sources: Mapping[str, Dict[str, Any]]) -> List[Dict[str, str]]:
    """State how fully each identified human is recorded, and which record says so."""
    levels = sources["model"]["persona_resolution"]["by_record_status"]
    revision = sources["index"]["authority"]["revision"]
    records = {row["entity_id"]: row for row in sources["index"]["characters"]}
    resolved = []
    for human in sources["registry"]["human_staff"]:
        entity_id = human["canon_entity_id"]
        record = records.get(entity_id)
        if record is None:
            raise ValueError(f"{entity_id} has no record in the canon index")
        level = levels.get(record["record_status"])
        if level is None:
            raise ValueError(f"{entity_id} has an unclassified record status: {record['record_status']}")
        resolved.append(
            {
                "canon_entity_id": entity_id,
                "resolution": level,
                "record_status": record["record_status"],
                "provenance": f"CanonRec@{revision}:{record['canonrec_path']}",
            }
        )
    return resolved


def derive_counts(sources: Mapping[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Count people and systems from their typed records."""
    people = persona_resolution(sources)
    levels = Counter(person["resolution"] for person in people)
    return {
        "identified_human_records": len(people),
        "persona_resolved_humans": levels["persona_resolved"],
        "partially_resolved_humans": levels["partially_resolved"],
        "system_entities": {name: len(sources["registry"][group]) for name, group in REGISTRY_GROUPS.items()},
    }


def baseline_disagreements(population: Mapping[str, Any], counts: Mapping[str, Any]) -> List[str]:
    """Name each baseline count that its source records do not support."""
    return [
        f"population.{name} is {population.get(name)!r} but the source records give {counts[name]!r}"
        for name in DERIVED_FIELDS
        if population.get(name) != counts[name]
    ]


def background_crew(complement: Optional[int], identified: int) -> Optional[int]:
    """Return how many of the complement are unnamed, or None when the complement is unknown."""
    return None if complement is None else complement - identified


def state_population(baseline: Mapping[str, Any], sources: Mapping[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Build the typed population block that the station state publishes."""
    population = baseline["population"]
    counts = derive_counts(sources)
    complement = population["current_human_crew_complement"]
    rules = sources["model"]["persona_resolution"]
    return {
        "crew_capacity": population["crew_capacity"],
        "current_human_crew_complement": complement,
        **counts,
        "unresolved_or_background_crew": background_crew(complement, counts["identified_human_records"]),
        "current_visitors": population["current_visitors"],
        "staffing_plan_seats": population["staffing_plan_seats"],
        "definitions": str(MODEL_PATH.relative_to(PROJECT_ROOT)),
        "sources": {
            "registry": rules["registry_path"],
            "record_status": rules["status_source_path"],
            "canonrec_commit": sources["index"]["authority"]["revision"],
        },
        "deprecated_fields": dict(sources["model"]["deprecated_fields"]),
    }


def cover_requirement(
    required: Mapping[str, int],
    identified: Mapping[str, int],
    background: Optional[int],
) -> CoverageReport:
    """Fill each department from identified crew, then from unnamed crew, as counts."""
    _require_counts(required, "required staffing")
    _require_counts(identified, "identified staffing")
    if background is not None:
        _require_counts({"background": background}, "background crew")
    named = {name: min(need, identified.get(name, 0)) for name, need in required.items()}
    remaining = background or 0
    unnamed: Dict[str, int] = {}
    for name in sorted(required):
        unnamed[name] = min(required[name] - named[name], remaining)
        remaining -= unnamed[name]
    return CoverageReport(
        required=dict(required),
        filled_by_identified=named,
        filled_by_background=unnamed,
        uncovered={name: required[name] - named[name] - unnamed[name] for name in required},
        background_crew=background,
        background_known=background is not None,
    )


def _require_counts(values: Mapping[str, Any], name: str) -> None:
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in values.values()):
        raise ValueError(f"{name} must use non-negative integers")
