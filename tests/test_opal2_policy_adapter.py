"""Tests for the OPAL2 policy-adapter boundary and the Aurora adapter (#1304, Phase 2 remainder)."""

import ast
import asyncio
import importlib
import sys
from pathlib import Path

import pytest

from modules.opal2.adapters.aurora_policy import AuroraPolicyAdapter
from modules.opal2.tool_contract import ToolExecutionContext
from modules.opal2.tool_policy import PolicyDecision
from modules.opal2.tool_registry import ToolPolicyError, ToolRegistry, ToolRegistryError
from modules.opal2.tools.regex_workshop import RegexWorkshopTool

pytestmark = [pytest.mark.unit, pytest.mark.opal2]

CLEAN = {
    "template": "exact",
    "value": "station[808]",
    "samples": [{"text": "station[808]", "expected_match": True}],
}
PERSONAL = {
    "template": "exact",
    "value": "station",
    "samples": [{"text": "write to x.y@example.com", "expected_match": False}],
}
AURORA = ToolExecutionContext(policy_profile="aurora")
NEUTRAL_CORE = ("tool_contract.py", "tool_registry.py", "tool_policy.py", "tool_package.py", "tool_conformance.py")


def _run(registry, payload, context=AURORA):
    """Run the regex workshop synchronously."""
    return asyncio.run(registry.run("opal2.regex.workshop", payload, context))


def _registry():
    """Return a registry with the regex workshop gated by the Aurora adapter."""
    return ToolRegistry((RegexWorkshopTool(),), policy_adapters=(AuroraPolicyAdapter(),))


def test_an_allowed_run_records_the_decision_in_provenance():
    """A clean aurora-profile run proceeds and its provenance carries the decision and its digest."""
    decision = _run(_registry(), CLEAN).provenance["policy_decision"]
    assert decision["allowed"] is True and decision["adapter"] == "aurora.data_guardian.v1"
    assert decision["reasons"] == [] and len(decision["decision_sha256"]) == 64


def test_personal_data_is_refused_before_the_tool_runs():
    """Personal data in the payload is refused; the reason names the type and path, never the value."""
    with pytest.raises(ToolPolicyError) as refused:
        _run(_registry(), PERSONAL)
    assert refused.value.decision.reasons == ("AUR-P001 email at $.samples[0].text",)
    assert "example.com" not in str(refused.value)


def test_strings_are_found_at_any_depth():
    """Strings inside nested arrays and mapping keys are scanned too."""
    decision = AuroraPolicyAdapter().evaluate(
        RegexWorkshopTool().manifest, {"glyph_data": {"labels": [["x.y@example.com"]], "a.b@example.org": 1}}, AURORA
    )
    assert decision.reasons == (
        "AUR-P001 email at $.glyph_data.<key#1>",
        "AUR-P001 email at $.glyph_data.labels[0][0]",
    )
    assert "example" not in " ".join(decision.reasons)


def test_runs_without_the_profile_are_not_gated():
    """The neutral path is unchanged: no profile means no adapter and no decision."""
    assert _run(_registry(), PERSONAL, ToolExecutionContext()).provenance["policy_decision"] is None


def test_the_adapter_fails_closed_without_data_guardian(monkeypatch):
    """If the detector cannot be imported, every aurora-profile run is refused."""
    monkeypatch.setitem(sys.modules, "modules.data_guardian.detection_rules", None)
    with pytest.raises(ToolPolicyError) as refused:
        _run(_registry(), CLEAN)
    assert refused.value.decision.reasons[0].startswith("AUR-P000")


def test_one_adapter_per_profile():
    """A second adapter for the same profile is refused."""
    with pytest.raises(ToolRegistryError):
        ToolRegistry(policy_adapters=(AuroraPolicyAdapter(), AuroraPolicyAdapter()))


def test_decision_digest_is_stable():
    """The same decision always hashes the same way."""
    first = PolicyDecision("aurora", "a", False, ("r",), ("c",)).to_dict()
    assert first == PolicyDecision("aurora", "a", False, ("r",), ("c",)).to_dict()


def test_the_neutral_core_imports_no_platform_code():
    """No neutral core module imports the adapters package or Aurora runtime modules."""
    root = Path(importlib.import_module("modules.opal2").__file__).parent
    for name in NEUTRAL_CORE:
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        modules = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        modules |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        assert not {m for m in modules if "adapters" in m or m.startswith(("src", "modules.data_guardian"))}, name


@pytest.mark.api
def test_the_api_answers_403_with_the_decision():
    """The standalone API gates the aurora profile and returns the decision record on refusal."""
    from fastapi.testclient import TestClient

    from src.middleware.fastapi_security import generate_csrf_token

    client = TestClient(importlib.import_module("modules.opal2.api.opal2_api").app)
    headers = {"Authorization": f"Bearer {generate_csrf_token('opal2-test')}"}
    url = "/tools/opal2.regex.workshop/run"
    refused = client.post(url, headers=headers, json={"payload": PERSONAL, "policy_profile": "aurora"})
    assert refused.status_code == 403 and refused.json()["detail"]["allowed"] is False
    allowed = client.post(url, headers=headers, json={"payload": CLEAN, "policy_profile": "aurora"})
    assert allowed.status_code == 200 and allowed.json()["provenance"]["policy_decision"]["allowed"] is True
