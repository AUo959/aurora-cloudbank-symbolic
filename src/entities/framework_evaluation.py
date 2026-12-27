"""Shared typed request and evaluation contract for L3 framework checks (#1532)."""

# L3 frameworks are advisory logic, not actors. An evaluation reports findings with the
# exact input field behind each one, never changes state (mutation_performed is always
# False) and never stands in for L1 human authorization. The receipt is content-derived,
# so a fixed request, policy and framework version give the same evaluation every time.

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

FrameworkId = Literal["axiomera", "caelion", "sentari", "velatrix", "glyphon", "harmion"]
Status = Literal["pass", "caution", "fail", "not_applicable", "insufficient_evidence"]
LayerContext = Literal["L1", "L2", "L3", "mixed"]
STATUSES: tuple[str, ...] = ("pass", "caution", "fail", "not_applicable", "insufficient_evidence")


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_id(prefix: str, value: Any) -> str:
    """Return a stable id derived from the value, never from time or randomness."""
    return f"{prefix}-{hashlib.sha256(canonical_json(value).encode('utf-8')).hexdigest()[:16]}"


@dataclass(frozen=True)
class FrameworkRequest:
    framework_id: FrameworkId
    request_id: str
    operation_type: str
    input_state: dict[str, Any]
    layer_context: LayerContext
    source_refs: tuple[str, ...] = ()
    policy_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Finding:
    finding_id: str
    kind: str
    severity: Literal["info", "caution", "fail"]
    message: str
    evidence: tuple[str, ...]
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FrameworkEvaluation:
    framework_id: str
    framework_version: str
    request_id: str
    status: Status
    findings: tuple[Finding, ...]
    evidence_refs: tuple[str, ...]
    recommendations: tuple[str, ...]
    confidence: float | None
    deterministic_receipt: str
    mutation_performed: Literal[False] = False
    authorizes_l1_action: Literal[False] = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def seal(framework_id: str, version: str, request: FrameworkRequest, status: Status,
         findings: list[Finding], recommendations: list[str]) -> FrameworkEvaluation:
    """Build an evaluation whose receipt hashes everything else in it."""
    if status not in STATUSES:
        raise ValueError(f"unknown status {status}")
    ordered = tuple(sorted(findings, key=lambda f: (f.kind, f.finding_id)))
    evidence = tuple(sorted({ref for f in ordered for ref in f.evidence} | set(request.source_refs)))
    body = {
        "framework_id": framework_id, "framework_version": version, "request_id": request.request_id,
        "request": asdict(request), "status": status,
        "findings": [asdict(f) for f in ordered], "recommendations": list(recommendations),
    }
    return FrameworkEvaluation(
        framework_id=framework_id, framework_version=version, request_id=request.request_id,
        status=status, findings=ordered, evidence_refs=evidence,
        recommendations=tuple(recommendations), confidence=None,
        deterministic_receipt=content_id("l3r", body),
    )
