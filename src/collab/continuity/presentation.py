"""Replaceable symbolic presentation profile (issue #1372, phase 1).

Presentation objects (persona display, glyphs, seals, workflow roles and ritual
command aliases) point at canonical or interpretive records; they are never an
authority layer. Every named role declares one of six kinds. A seal is branding
unless it carries cryptographic verification evidence. A glyph is navigation,
not telemetry. Symbolic state words (aligned, sealed, restored, awake,
synchronized, resonance, vector, threadbinding) must map to a concrete machine
state with evidence or be labeled narrative-only. Claims of execution,
persistence, measurement or authority need evidence. ``strip_presentation``
removes the layer without touching the underlying records.
"""

from __future__ import annotations

import re
from typing import Any, Dict, FrozenSet, Iterable, List, Mapping, Optional

from .policy import Problem, signature_algorithm_problems
from .replay import enum_problem, missing_fields

PROFILE_VERSION = "aurora.presentation_profile/0.1"
OBJECT_TYPES = frozenset({"persona", "glyph", "seal", "workflow_role", "ritual_alias"})
ROLE_KINDS = frozenset({"human", "software", "fictional", "simulated_role", "presentation_only", "unknown"})
ROLE_TYPES = frozenset({"persona", "workflow_role"})
REFERENCE_KINDS = frozenset({"canonical", "interpretive"})
SYMBOLIC_TERMS: FrozenSet[str] = frozenset(
    {"aligned", "sealed", "restored", "awake", "synchronized", "resonance", "vector", "threadbinding"}
)
CLAIMS = ("executes", "persists", "measures", "authorizes")
AUTHORITY_KEYS = frozenset({"grants", "permissions", "overrides", "auth_token", "clearance_override"})
NON_L1_KINDS = frozenset({"fictional", "simulated_role", "presentation_only"})
OBJECT_FIELDS = ("object_id", "object_type", "profile_version", "label", "references", "disclosure")
SIGNATURE_EVIDENCE = ("algorithm", "key_id", "verified_at")
_WORD = re.compile(r"[a-z]+")


def _one_reference_problem(ref: Any, known_ids: Optional[FrozenSet[str]]) -> Optional[Problem]:
    """Return the problem with one reference, or None."""
    if not isinstance(ref, Mapping) or ref.get("kind") not in REFERENCE_KINDS or not ref.get("ref"):
        return Problem("PRS-I002", "references must be {kind: canonical|interpretive, ref}")
    if known_ids is not None and ref["ref"] not in known_ids:
        return Problem("PRS-I003", f"reference {ref['ref']!r} does not resolve")
    return None


def _reference_problems(obj: Mapping[str, Any], known_ids: Optional[FrozenSet[str]]) -> List[Problem]:
    """References name a canonical or interpretive record; known_ids, when given, must contain them."""
    refs = obj.get("references") or []
    problems = []
    if obj.get("object_type") != "glyph" and not refs:
        problems.append(Problem("PRS-I001", "presentation object must reference an underlying record"))
    found = (_one_reference_problem(ref, known_ids) for ref in refs)
    return problems + [p for p in found if p is not None]


def _role_problems(obj: Mapping[str, Any]) -> List[Problem]:
    """Named roles declare their kind; non-human kinds never enter the L1 registry."""
    if obj.get("object_type") not in ROLE_TYPES:
        return []
    problems = enum_problem("PRS-R001", "role_kind", obj.get("role_kind"), ROLE_KINDS)
    if obj.get("role_kind") in NON_L1_KINDS and obj.get("l1_registry"):
        problems.append(Problem("PRS-R002", f"a {obj.get('role_kind')} role cannot be promoted into L1 registries"))
    return problems


def _seal_problems(obj: Mapping[str, Any]) -> List[Problem]:
    """A seal claiming verification needs real signature evidence; a digest is not a signature."""
    if obj.get("object_type") != "seal" or not obj.get("claims_verified"):
        return []
    evidence = obj.get("signature_evidence") or {}
    absent = [k for k in SIGNATURE_EVIDENCE if not evidence.get(k)]
    if absent:
        return [Problem("PRS-S001", f"seal claims verification without signature evidence: {absent}")]
    return [Problem("PRS-S002", p.message) for p in signature_algorithm_problems(str(evidence["algorithm"]))]


def _unsupported_claims(claims: Mapping[str, Any]) -> List[str]:
    """Return claims made without an evidence reference."""
    return [c for c in CLAIMS if claims.get(c) and not claims.get(f"{c}_evidence_ref")]


def _claim_problems(obj: Mapping[str, Any]) -> List[Problem]:
    """Execution, persistence, measurement or authority claims need an evidence reference."""
    claims = obj.get("claims") or {}
    unsupported = _unsupported_claims(claims)
    problems = [Problem("PRS-C001", f"claims without evidence: {unsupported}")] if unsupported else []
    if obj.get("object_type") == "glyph" and claims.get("measures"):
        problems.append(Problem("PRS-C002", "a glyph is navigation or categorization, not telemetry"))
    authority = sorted(AUTHORITY_KEYS & set(obj))
    if authority:
        problems.append(Problem("PRS-A002", f"presentation cannot carry or override authority: {authority}"))
    return problems


def _terms_used(obj: Mapping[str, Any]) -> FrozenSet[str]:
    """Return the symbolic state words used in the label and description."""
    text = f"{obj.get('label', '')} {obj.get('description', '')}".lower()
    return frozenset(_WORD.findall(text)) & SYMBOLIC_TERMS


def _term_problems(obj: Mapping[str, Any]) -> List[Problem]:
    """Each symbolic word maps to a machine state with evidence or is marked narrative-only."""
    mapping = obj.get("term_mappings") or {}
    problems = []
    for term in sorted(_terms_used(obj)):
        entry = mapping.get(term) or {}
        if entry.get("narrative_only"):
            continue
        if not (entry.get("machine_state") and entry.get("evidence_ref")):
            problems.append(Problem("PRS-T001", f"{term!r} needs a machine_state and evidence_ref or narrative_only"))
    return problems


def _alias_problems(obj: Mapping[str, Any], known_commands: Optional[FrozenSet[str]]) -> List[Problem]:
    """A ritual alias names a real command definition and adds no permission."""
    if obj.get("object_type") != "ritual_alias":
        return []
    command = obj.get("command_id")
    if not command:
        return [Problem("PRS-A001", "ritual alias must name a command_id")]
    if known_commands is not None and command not in known_commands:
        return [Problem("PRS-A001", f"ritual alias points at unknown command {command!r}")]
    return []


def validate_presentation_object(
    obj: Mapping[str, Any],
    known_ids: Optional[Iterable[str]] = None,
    known_commands: Optional[Iterable[str]] = None,
) -> List[Problem]:
    """Validate one presentation object; nothing it says changes permissions, canon or layers."""
    ids = frozenset(known_ids) if known_ids is not None else None
    commands = frozenset(known_commands) if known_commands is not None else None
    problems = missing_fields(obj, OBJECT_FIELDS, "PRS-F001")
    problems += enum_problem("PRS-D001", "object_type", obj.get("object_type"), OBJECT_TYPES)
    if obj.get("profile_version") != PROFILE_VERSION:
        problems.append(Problem("PRS-D002", f"profile_version must be {PROFILE_VERSION}"))
    problems += _reference_problems(obj, ids) + _alias_problems(obj, commands)
    for check in (_role_problems, _seal_problems, _claim_problems, _term_problems):
        problems += check(obj)
    return problems


def strip_presentation(records: Iterable[Mapping[str, Any]], key: str = "presentation") -> List[Dict[str, Any]]:
    """Return the records with the presentation layer removed and every other field kept."""
    return [{k: v for k, v in record.items() if k != key} for record in records]
