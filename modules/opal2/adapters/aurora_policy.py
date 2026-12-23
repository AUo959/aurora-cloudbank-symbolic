"""Aurora policy adapter for OPAL2 tool runs (#1304, Phase 2 remainder).

Gates runs that name the ``aurora`` policy profile. Aurora's rule here is data protection: a payload that carries
personal data (as detected by ``modules.data_guardian``) is refused before the tool sees it. The adapter imports
Aurora code lazily, so the neutral OPAL2 core and tools never import Aurora runtime modules, and it fails closed:
if the detector cannot be loaded, every run under the profile is refused.

Reasons name the finding type and JSON path only (``AUR-P001 email at $.notes``), never the matched value.
"""

from __future__ import annotations

from typing import Any, Iterator, List, Mapping

from ..tool_contract import ToolExecutionContext, ToolManifest
from ..tool_policy import PolicyDecision

AURORA_PROFILE = "aurora"
PII_MIN_CONFIDENCE = 0.8
_CHECKS = ("data_guardian.pii_scan",)


def _findings(results: Mapping[str, Any], path: str) -> Iterator[tuple[str, str]]:
    """Yield (pii_type, json_path) pairs from a ``PIIDetector.scan_dict`` result."""
    for key, value in results.items():
        yield from _value_findings(value, f"{path}.{key}")


def _value_findings(value: Any, path: str) -> Iterator[tuple[str, str]]:
    """Walk one scan_dict value: a match list, a nested mapping, or a list of indexed entries."""
    if isinstance(value, Mapping):
        yield from _findings(value, path)
        return
    for entry in value:
        if "index" in entry:
            yield from _value_findings(entry["matches"], f"{path}[{entry['index']}]")
        else:
            yield str(entry.get("type", "unknown")), path


class AuroraPolicyAdapter:
    """Refuse ``aurora``-profile runs whose payload carries personal data."""

    profile = AURORA_PROFILE
    name = "aurora.data_guardian.v1"

    def __init__(self, min_confidence: float = PII_MIN_CONFIDENCE) -> None:
        self.min_confidence = min_confidence

    def evaluate(
        self, manifest: ToolManifest, payload: Mapping[str, Any], context: ToolExecutionContext
    ) -> PolicyDecision:
        """Scan the payload and return the decision."""
        try:
            from modules.data_guardian.detection_rules import PIIDetector
        except ImportError:
            return self._decision(["AUR-P000 data_guardian unavailable; aurora profile fails closed"])
        results = PIIDetector().scan_dict(dict(payload), self.min_confidence)
        reasons: List[str] = [f"AUR-P001 {kind} at {path}" for kind, path in sorted(set(_findings(results, "$")))]
        return self._decision(reasons)

    def _decision(self, reasons: List[str]) -> PolicyDecision:
        """Build a decision: allowed only when there are no reasons."""
        return PolicyDecision(
            profile=self.profile, adapter=self.name, allowed=not reasons, reasons=tuple(reasons), checks=_CHECKS
        )
