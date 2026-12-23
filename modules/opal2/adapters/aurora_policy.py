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


def _scan(detector: Any, value: Any, path: str, min_confidence: float) -> Iterator[tuple[str, str]]:
    """Yield (pii_type, json_path) for personal data in any string, keys included, at any depth.

    A mapping key that itself carries personal data is written as ``<key#n>`` (its position) in every path, so
    no reason repeats a detected value.
    """
    if isinstance(value, str):
        yield from ((m.get("type", "unknown"), path) for m in detector.detect(value, min_confidence))
    elif isinstance(value, Mapping):
        yield from _scan_mapping(detector, value, path, min_confidence)
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            yield from _scan(detector, item, f"{path}[{index}]", min_confidence)


def _scan_mapping(detector: Any, value: Mapping[str, Any], path: str, min_confidence: float):
    """Scan a mapping's keys and values; a key carrying personal data is named by position only."""
    for position, (key, item) in enumerate(value.items()):
        key_hits = detector.detect(str(key), min_confidence)
        segment = f"{path}.<key#{position}>" if key_hits else f"{path}.{key}"
        yield from ((m.get("type", "unknown"), segment) for m in key_hits)
        yield from _scan(detector, item, segment, min_confidence)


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
        found = set(_scan(PIIDetector(), payload, "$", self.min_confidence))
        reasons: List[str] = [f"AUR-P001 {kind} at {path}" for kind, path in sorted(found)]
        return self._decision(reasons)

    def _decision(self, reasons: List[str]) -> PolicyDecision:
        """Build a decision: allowed only when there are no reasons."""
        return PolicyDecision(
            profile=self.profile, adapter=self.name, allowed=not reasons, reasons=tuple(reasons), checks=_CHECKS
        )
