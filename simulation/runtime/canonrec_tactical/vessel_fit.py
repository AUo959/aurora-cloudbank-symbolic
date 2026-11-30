"""Deterministic named-vessel fits over a CanonRec ship-class resolution.

A vessel fit is opt-in: a scenario names one roster instance and one CanonRec
vessel record. The class resolution stays the baseline. The fit reads only
declared vessel fields, each under its own certainty, and records provenance
for every value it carries. Parent-record certainty is never flattened onto
nested blocks: a nested block is read only when it states its own CANON
certainty, and ``specifications`` only under ``specifications_certainty``.

Version ``canonrec-vessel-fit-v1.0`` carries identity, governing crew, hull
type and kit anchors. Only CANON kit text can change capability, and only
through a FEATURE_RULES entry that the class text did not already fire. Crew
complement is recorded, never converted into size, durability or embarked
personnel. Embarked Sentinel strength stays UNKNOWN unless a CANON vessel
field states it.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from .resolver import clamp, term_matches

VESSEL_FIT_VERSION = "canonrec-vessel-fit-v1.0"
VESSEL_IDENTITY_PROVENANCE = "CANON_DIRECT_VESSEL"
VESSEL_CAPABILITY_PROVENANCE = "DERIVED_FROM_CANON_VESSEL"
UNKNOWN = "UNKNOWN"

# Top-level identity scalars that carry the record's own certainty.
IDENTITY_FIELDS: Tuple[str, ...] = ("name", "class_entity_id", "allegiance", "class_hull_type")
# A governing crew figure needs its own certainty, and only these govern.
CREW_CERTAINTIES = frozenset({"CANON", "APPROX"})
# Nested blocks a CANON-certified fit reads as kit anchors, with the list key.
ANCHOR_BLOCKS: Tuple[Tuple[str, str], ...] = (("selected_architecture_promotions", "fields"),)
SPECIFICATION_FIELD = "specifications"
SPECIFICATION_CERTAINTY_FIELD = "specifications_certainty"
# Never read, whatever their certainty: superseded class extrapolations and
# recovered profiles whose crew and attribution claims are disputed.
PROTECTED_FIELDS = frozenset({"derived_capabilities", "recovered_profile"})

NUMBER_WORDS: Mapping[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}
SENTINEL_TERMS: Tuple[str, ...] = ("sentinel",)


class VesselFitError(RuntimeError):
    """Raised when a vessel fit fails closed."""


def record_certainty(record: Mapping[str, Any]) -> str:
    return str(record.get("certainty") or "").strip().upper()


def _leading_count(text: str) -> int | None:
    match = re.match(r"\s*([A-Za-z]+|\d+)\b", text)
    if match is None:
        return None
    token = match.group(1).casefold()
    if token.isdigit():
        return int(token)
    return NUMBER_WORDS.get(token)


def _anchor(text: str, source_field: str) -> Dict[str, Any]:
    return {
        "text": text,
        "stated_count": _leading_count(text),
        "source_field": source_field,
        "certainty": "CANON",
    }


def _specification_anchors(record: Mapping[str, Any]) -> List[Dict[str, Any]]:
    if str(record.get(SPECIFICATION_CERTAINTY_FIELD) or "").upper() != "CANON":
        return []
    anchors: List[Dict[str, Any]] = []
    specs = record.get(SPECIFICATION_FIELD) or {}
    for slot in sorted(specs):
        items = specs[slot]
        for item in [items] if isinstance(items, str) else list(items):
            anchors.append(_anchor(str(item), f"{SPECIFICATION_FIELD}.{slot}"))
    return anchors


def _block_anchors(record: Mapping[str, Any]) -> List[Dict[str, Any]]:
    anchors: List[Dict[str, Any]] = []
    for block_key, list_key in ANCHOR_BLOCKS:
        block = record.get(block_key)
        if not isinstance(block, Mapping) or str(block.get("certainty") or "").upper() != "CANON":
            continue
        anchors.extend(_anchor(str(item), f"{block_key}.{list_key}") for item in block.get(list_key, []))
    return anchors


def kit_anchors(record: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Return the CANON kit anchors of a vessel record, in a fixed order."""
    return _specification_anchors(record) + _block_anchors(record)


def crew_complement(record: Mapping[str, Any]) -> Dict[str, Any]:
    certainty = str(record.get("crew_approx_certainty") or "").strip().upper()
    value = record.get("crew_approx")
    if certainty not in CREW_CERTAINTIES or isinstance(value, bool) or not isinstance(value, int):
        return {"value": None, "certainty": UNKNOWN, "provenance": None}
    return {"value": int(value), "certainty": certainty, "provenance": VESSEL_IDENTITY_PROVENANCE}


def excluded_fields(record: Mapping[str, Any]) -> List[Dict[str, str]]:
    """List structured fields the fit did not read, with the reason."""
    read = {SPECIFICATION_FIELD, *(key for key, _ in ANCHOR_BLOCKS)}
    out: List[Dict[str, str]] = []
    for key in sorted(record):
        value = record[key]
        if not isinstance(value, Mapping):
            continue
        if key in PROTECTED_FIELDS:
            reason = "protected: superseded or disputed claims"
        elif key in read:
            continue
        else:
            certainty = str(value.get("certainty") or "").upper() or "UNSTATED"
            reason = f"not consumed by {VESSEL_FIT_VERSION} (certainty {certainty})"
        out.append({"field": key, "reason": reason})
    return out


def embarked_forces(anchors: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    sentinel = [a["text"] for a in anchors if any(term_matches(a["text"], t) for t in SENTINEL_TERMS)]
    return {
        "sentinel_presence_anchors": sentinel,
        "sentinel_strength": UNKNOWN,
        "sentinel_strength_basis": "no CANON vessel field states a strength; facility counts are not personnel",
    }


def _new_rule_match(class_text: str, kit_text: str, needles: Sequence[str]) -> List[str]:
    """Needles of a rule matched by kit text, or none if the class text already fired it."""
    if any(term_matches(class_text, needle) for needle in needles):
        return []
    return sorted({needle for needle in needles if term_matches(kit_text, needle)})


def vessel_capability(
    class_values: Mapping[str, int],
    class_text: str,
    anchors: Sequence[Mapping[str, Any]],
    rules: Sequence[Tuple[Tuple[str, ...], Mapping[str, int]]],
) -> Tuple[Dict[str, int], List[Dict[str, Any]]]:
    """Apply FEATURE_RULES fired by CANON kit text and not already fired by the class."""
    kit_text = " ".join(str(anchor["text"]) for anchor in anchors)
    values = dict(class_values)
    overrides: List[Dict[str, Any]] = []
    for index, (needles, deltas) in enumerate(rules):
        matched = _new_rule_match(class_text, kit_text, needles)
        if not matched:
            continue
        applied = {key: int(delta) for key, delta in sorted(deltas.items()) if key in values}
        for key, delta in applied.items():
            values[key] = clamp(values[key] + delta)
        overrides.append({"feature_rule_index": index, "matched": matched, "deltas": applied})
    return values, overrides


def inherited_keys(values: Mapping[str, int], class_values: Mapping[str, int]) -> List[str]:
    """Capability keys the fit leaves at the class baseline."""
    return sorted(key for key in values if values[key] == class_values[key])


def check_vessel_record(record: Mapping[str, Any], vessel_id: str, class_id: str) -> None:
    status = record_certainty(record)
    if status != "CANON":
        raise VesselFitError(f"Vessel {vessel_id} is not CANON: {status or 'UNSTATED'}")
    bound = str(record.get("class_entity_id") or "")
    if bound != class_id:
        raise VesselFitError(f"Vessel {vessel_id} belongs to class {bound or 'UNSTATED'}, not {class_id}")


def identity_fields(record: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: record.get(key) for key in IDENTITY_FIELDS}
