"""Side doctrine records: explicit, hash-pinned doctrine with per-value provenance.

A doctrine record replaces keyword-derived doctrine for one side. Every axis
carries an integer Q1000 value and a provenance tag; the standing-guidance
block carries integer Q1000 or closed-enum fields only, so Phase 4 (and the
later commander model) can read it deterministically.

Provenance tags:
  CANON_CITED          value follows directly from cited CanonRec text
  INFERRED_FROM_CANON  value is a reasoned reading of cited canon
  DRAFT                proposal with no canon basis; exploratory runs only
  GAP                  canon is silent; the neutral default (500) is used
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping

from simulation.runtime.gumas_command_policy.coefficients import DOCTRINE_KEYS, DOCTRINE_NEUTRAL_Q1000
from simulation.runtime.gumas_command_policy.policy import normalize_doctrine

ROOT = Path(__file__).resolve().parents[3]
DOCTRINE_RECORD_SCHEMA = "aurora://simulation/gumas/side_doctrine_record/v0.1"

PROVENANCE_TAGS = ("CANON_CITED", "INFERRED_FROM_CANON", "DRAFT", "GAP")
NON_EVIDENCE_TAGS = frozenset({"DRAFT"})

# Standing guidance: every field is an integer Q1000 or a closed enum.
GUIDANCE_ENUMS: Dict[str, tuple[str, ...]] = {
    "cohesion_basis": ("unspecified", "honour_lineage", "institutional", "ideological", "transactional"),
    "command_structure": (
        "unspecified",
        "centralized_fleet_command",
        "hierarchical_house_fleets",
        "decentralized_warbands",
    ),
    "rout_trigger_flagship_loss": ("baseline", "elevated", "reduced"),
    "roe_posture": (
        "unspecified",
        "weapons_free",
        "weapons_tight",
        "return_fire_only",
    ),
}
GUIDANCE_Q1000 = (
    "rout_resistance_attrition_q1000",
    "withdrawal_hull_preservation_q1000",
)
GUIDANCE_KEYS = tuple(sorted((*GUIDANCE_ENUMS, *GUIDANCE_Q1000)))


class DoctrineRecordError(ValueError):
    """Raised when a side doctrine record is malformed or misused."""


def _tag(entry: Mapping[str, Any], where: str) -> str:
    tag = str(entry.get("provenance") or "")
    if tag not in PROVENANCE_TAGS:
        raise DoctrineRecordError(f"{where}: provenance must be one of {PROVENANCE_TAGS}; got {tag!r}")
    if not str(entry.get("basis") or "").strip():
        raise DoctrineRecordError(f"{where}: basis is required")
    return tag


def validate_doctrine_record(record: Mapping[str, Any]) -> None:
    """Fail closed unless the record matches the v0.1 side-doctrine schema."""
    if record.get("schema") != DOCTRINE_RECORD_SCHEMA:
        raise DoctrineRecordError("unsupported side doctrine record schema")
    for field in ("record_id", "authority_id", "certainty"):
        if not str(record.get(field) or "").strip():
            raise DoctrineRecordError(f"doctrine record missing {field}")
    axes = record.get("axes")
    if not isinstance(axes, Mapping) or set(axes) != set(DOCTRINE_KEYS):
        raise DoctrineRecordError(f"doctrine axes must be exactly {sorted(DOCTRINE_KEYS)}")
    for axis in DOCTRINE_KEYS:
        entry = axes[axis]
        tag = _tag(entry, f"axis {axis}")
        value = entry.get("value_q1000")
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 1000:
            raise DoctrineRecordError(f"axis {axis}: value_q1000 must be an integer in [0,1000]")
        if tag == "GAP" and value != DOCTRINE_NEUTRAL_Q1000:
            raise DoctrineRecordError(f"axis {axis}: a GAP axis must hold the neutral {DOCTRINE_NEUTRAL_Q1000}")
    guidance = record.get("standing_guidance")
    if not isinstance(guidance, Mapping) or set(guidance) != set(GUIDANCE_KEYS):
        raise DoctrineRecordError(f"standing_guidance must be exactly {list(GUIDANCE_KEYS)}")
    for key in GUIDANCE_KEYS:
        entry = guidance[key]
        _tag(entry, f"guidance {key}")
        value = entry.get("value")
        if key in GUIDANCE_ENUMS:
            if value not in GUIDANCE_ENUMS[key]:
                raise DoctrineRecordError(f"guidance {key}: value must be one of {GUIDANCE_ENUMS[key]}")
        elif isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 1000:
            raise DoctrineRecordError(f"guidance {key}: value must be an integer in [0,1000]")


def load_doctrine_record(path: str | Path) -> Dict[str, Any]:
    """Load and validate a doctrine record; returns the record plus its source identity."""
    path = Path(path)
    path = path if path.is_absolute() else ROOT / path
    raw = path.read_bytes()
    record = json.loads(raw.decode("utf-8"))
    validate_doctrine_record(record)
    try:
        rel = str(path.resolve().relative_to(ROOT))
    except ValueError:
        rel = path.name
    return {"record": record, "source": {"path": rel, "sha256": hashlib.sha256(raw).hexdigest()}}


def doctrine_vector(record: Mapping[str, Any]) -> Dict[str, int]:
    return normalize_doctrine({axis: record["axes"][axis]["value_q1000"] for axis in DOCTRINE_KEYS})


def standing_guidance_values(record: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: record["standing_guidance"][key]["value"] for key in GUIDANCE_KEYS}


def non_evidence_reasons(record: Mapping[str, Any]) -> List[str]:
    """Why a run using this record cannot count as evidence (empty list = evidence-grade)."""
    reasons: List[str] = []
    if str(record.get("certainty", "")).upper() != "CANON":
        reasons.append(f"doctrine record {record['record_id']} certainty is {record.get('certainty')}")
    for axis in DOCTRINE_KEYS:
        if record["axes"][axis]["provenance"] in NON_EVIDENCE_TAGS:
            reasons.append(f"doctrine axis {axis} is DRAFT")
    for key in GUIDANCE_KEYS:
        if record["standing_guidance"][key]["provenance"] in NON_EVIDENCE_TAGS:
            reasons.append(f"standing guidance {key} is DRAFT")
    return reasons


def record_doctrine_binding(record: Mapping[str, Any], manifest: Mapping[str, Any]) -> Dict[str, Any]:
    """Phase-9 doctrine binding for a side whose doctrine comes from a record."""
    authority = manifest.get("authority") or {}
    if str(authority.get("authority_id")) != str(record["authority_id"]):
        raise DoctrineRecordError(
            f"doctrine record authority {record['authority_id']} != manifest authority {authority.get('authority_id')}"
        )
    return {
        "authority_id": str(authority["authority_id"]),
        "authority_resolution_sha256": str(authority["resolution_sha256"]),
        "manifest_sha256": str(manifest["manifest_sha256"]),
        "doctrine_q1000": doctrine_vector(record),
    }
