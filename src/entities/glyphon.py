"""Glyphon (FWK_005) Phase 1: read-only semantic drift check (#1532)."""

# Glyphon compares explicitly supplied prior and current semantic records and reports
# where a term's meaning changed. A supplied rename mapping explains a changed term; a
# term that disappears with no mapping cannot be shown equivalent to anything, so it is
# reported as insufficient evidence rather than guessed at. Both versions are kept in
# every finding and nothing is rewritten. Meaning is compared as normalized text only:
# this phase claims no open-ended semantic understanding.
#
# input_state = {
#     "prior":   [{"term": str, "meaning": str, "source_ref": str}, ...],
#     "current": [{"term": str, "meaning": str, "source_ref": str}, ...],
#     "mappings": [{"from": str, "to": str, "ref": str}, ...],   # optional, known renames
# }

from __future__ import annotations

from typing import Any

from src.entities.framework_evaluation import (
    Finding,
    FrameworkEvaluation,
    FrameworkRequest,
    content_id,
    seal,
)

FRAMEWORK_ID = "glyphon"
VERSION = "1.0.0-phase1"
SEMANTIC_OPERATIONS = frozenset({"semantic_comparison", "terminology_review", "canon_text_revision"})


class GlyphonInputError(ValueError):
    """The request does not carry the records Glyphon compares."""


def _normalize(text: str) -> str:
    return " ".join(text.split()).casefold()


def _index(records: list[dict[str, Any]], side: str) -> dict[str, dict[str, Any]]:
    by_term: dict[str, dict[str, Any]] = {}
    for index, record in enumerate(records):
        missing = [k for k in ("term", "meaning", "source_ref") if not isinstance(record.get(k), str)]
        if missing:
            raise GlyphonInputError(f"/input_state/{side}/{index}: missing {', '.join(missing)}")
        key = _normalize(record["term"])
        if key in by_term:
            raise GlyphonInputError(f"/input_state/{side}/{index}: duplicate term {record['term']}")
        by_term[key] = record
    return by_term


def _finding(kind: str, severity: str, message: str, evidence: tuple[str, ...], **details: Any) -> Finding:
    return Finding(
        finding_id=content_id("gly", {"kind": kind, "evidence": evidence, "details": details}),
        kind=kind, severity=severity, message=message, evidence=evidence, details=details,
    )


def _compare(before: dict[str, Any], after: dict[str, Any], field_path: str, renamed_from: str = "") -> Finding:
    evidence = (before["source_ref"], after["source_ref"], field_path)
    if _normalize(before["meaning"]) == _normalize(after["meaning"]):
        if renamed_from:
            return _finding("known_rename", "info", f"{renamed_from} was renamed {after['term']}; meaning unchanged.",
                            evidence, prior=before, current=after)
        return _finding("unchanged", "info", f"{after['term']} is unchanged.", evidence, term=after["term"])
    kind = "rename_with_meaning_change" if renamed_from else "meaning_changed"
    return _finding(kind, "caution", f"The meaning of {after['term']} changed without an explanation.",
                    evidence, prior=before, current=after)


def _mapping_index(mappings: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {_normalize(m["from"]): m for m in mappings if isinstance(m.get("from"), str) and isinstance(m.get("to"), str)}


def _findings(prior: dict[str, dict], current: dict[str, dict], mappings: dict[str, dict]) -> list[Finding]:
    out: list[Finding] = []
    claimed = set()
    for key, before in sorted(prior.items()):
        if key in current:
            out.append(_compare(before, current[key], f"/input_state/current/{current[key]['term']}"))
            claimed.add(key)
        elif key in mappings and _normalize(mappings[key]["to"]) in current:
            target = _normalize(mappings[key]["to"])
            out.append(_compare(before, current[target], f"/input_state/mappings/{before['term']}", before["term"]))
            claimed.add(target)
        else:
            out.append(_finding("unexplained_removal", "caution",
                                f"{before['term']} is gone and no mapping says what replaced it.",
                                (before["source_ref"], f"/input_state/prior/{before['term']}"), prior=before))
    for key, after in sorted(current.items()):
        if key not in claimed:
            out.append(_finding("new_term", "info", f"{after['term']} is new.",
                                (after["source_ref"], f"/input_state/current/{after['term']}"), current=after))
    return out


def _status(findings: list[Finding]) -> str:
    kinds = {f.kind for f in findings}
    if "unexplained_removal" in kinds:
        return "insufficient_evidence"
    return "caution" if any(f.severity == "caution" for f in findings) else "pass"


def evaluate(request: FrameworkRequest) -> FrameworkEvaluation:
    """Compare the supplied semantic records. Never changes the request or any state."""
    if request.framework_id != FRAMEWORK_ID:
        raise GlyphonInputError(f"/framework_id: expected glyphon, got {request.framework_id}")
    if request.operation_type not in SEMANTIC_OPERATIONS:
        return seal(FRAMEWORK_ID, VERSION, request, "not_applicable", [], [])
    state = request.input_state
    if not state.get("prior") or not state.get("current"):
        return seal(FRAMEWORK_ID, VERSION, request, "insufficient_evidence", [],
                    ["Supply both prior and current semantic records."])
    findings = _findings(_index(state["prior"], "prior"), _index(state["current"], "current"),
                         _mapping_index(state.get("mappings", [])))
    status = _status(findings)
    advice = [] if status == "pass" else ["Review each caution finding; Glyphon does not rewrite either version."]
    return seal(FRAMEWORK_ID, VERSION, request, status, findings, advice)


def get_glyphon():
    """Return the Phase 1 evaluator, beside get_axiomera and get_caelion. Not wired into Triplex."""
    return evaluate
