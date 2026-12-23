"""Neutral policy-adapter boundary for OPAL2 tool runs (#1304, Phase 2 remainder).

A tool manifest names the policy profiles it supports (``policy_profiles``); a run names one
(``ToolExecutionContext.policy_profile``). The registry looks up an adapter for that profile and asks it for a
``PolicyDecision`` before the tool runs. The neutral core defines only this interface: it imports no platform
code, and no tool needs platform-specific fields. Platform adapters (for example ``adapters.aurora_policy``) live
outside the core and are passed to ``ToolRegistry`` by the host that wants them.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, Tuple

from .tool_contract import JsonObject, ToolExecutionContext, ToolManifest


@dataclass(frozen=True)
class PolicyDecision:
    """The outcome of one policy evaluation; reasons carry codes and locations, never payload values."""

    profile: str
    adapter: str
    allowed: bool
    reasons: Tuple[str, ...] = ()
    checks: Tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> JsonObject:
        """Return a JSON-ready record of the decision, with its own SHA-256 digest."""
        record: JsonObject = {
            "profile": self.profile,
            "adapter": self.adapter,
            "allowed": self.allowed,
            "reasons": list(self.reasons),
            "checks": list(self.checks),
        }
        canonical = json.dumps(record, sort_keys=True, separators=(",", ":")).encode("utf-8")
        record["decision_sha256"] = hashlib.sha256(canonical).hexdigest()
        return record


class PolicyAdapter(Protocol):
    """A platform policy that gates tool runs for one profile."""

    profile: str
    name: str

    def evaluate(
        self, manifest: ToolManifest, payload: Mapping[str, Any], context: ToolExecutionContext
    ) -> PolicyDecision:
        """Decide whether this run may proceed."""
        ...  # pragma: no cover
