"""Regression: OpenAI clients must build on openai 3.x, whose HTTP layer is httpx2."""

import importlib.util

import pytest

openai = pytest.importorskip("openai")


@pytest.mark.unit
@pytest.mark.ai
def test_mesh_client_builds_with_sdk_timeout(monkeypatch):
    """Build the shared mesh client; an old-httpx Timeout made it None."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-used")
    import src.mesh.live_agents as live_agents

    # Load a private copy. Reloading the shared module replaces its exception class for every later test.
    spec = importlib.util.spec_from_file_location("src.mesh.live_agents_probe", live_agents.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module._MESH_CLIENT is not None


@pytest.mark.unit
@pytest.mark.ai
def test_unified_interface_initializes_openai_client():
    """Initialize the OpenAI client instead of logging a swallowed TypeError."""
    from modules.ai_core.unified_ai_interface import UnifiedAIInterface

    interface = UnifiedAIInterface({"openai_api_key": "sk-test-not-used"})
    assert getattr(interface, "openai_client", None) is not None
