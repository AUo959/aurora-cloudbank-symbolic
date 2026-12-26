"""Tests for the model lifecycle check; none depends on today's date."""

from __future__ import annotations

import asyncio
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_model_lifecycle as lifecycle  # noqa: E402

from src.mesh import live_agents  # noqa: E402

pytestmark = [pytest.mark.unit, pytest.mark.ai]


def test_every_used_model_has_a_lifecycle_record():
    """A model id added to code or config must be recorded and dated."""
    used = lifecycle.used_models()
    assert "gpt-6-luna" in used, "the scan no longer reaches the mesh manifests"
    assert lifecycle.unrecorded(used, lifecycle.load_lifecycle()) == []


def test_scan_finds_ids_in_python_json_yaml_and_env(tmp_path):
    """Each file type that has carried a retired id is scanned."""
    files = {
        "src/a.py": 'model = "gpt-4-turbo"',
        "config/mesh/b.json": '{"model": "gpt-4.1-mini"}',
        "settings.yaml": "  fallback_model: gpt-4o\n",
        ".env.example": "MESH_OPENAI_MODEL=gpt-4o-mini\n",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert set(lifecycle.used_models(tmp_path)) == {"gpt-4-turbo", "gpt-4.1-mini"} | {"gpt-4o", "gpt-4o-mini"}


def test_shutdown_and_stale_checks_warn_early():
    """Warn 60 days before a shutdown and 60 days after a check."""
    record = {"m": {"checked_on": "2026-12-01", "shutdown": "2027-01-14"}}
    assert lifecycle.date_warnings(record, date(2026, 12, 10)) == ["m: provider shutdown on 2027-01-14"]
    assert lifecycle.date_warnings({"m": {**record["m"], "shutdown": None}}, date(2026, 12, 10)) == []
    assert len(lifecycle.date_warnings(record, date(2027, 2, 15))) == 2


def test_catalog_warning_comes_before_the_ci_failure():
    """The catalog warning fires while the 90-day CI test still passes."""
    claims = [c.verified_on for c in lifecycle_catalog() if c.available]
    oldest = date.fromisoformat(min(claims))
    assert lifecycle.catalog_warnings(oldest) == []
    assert lifecycle.catalog_warnings(date.fromordinal(oldest.toordinal() + 61))


def lifecycle_catalog():
    """Return the catalog entries the weekly check reads."""
    from modules.ai_core.unified_ai_interface import UnifiedAIInterface

    return UnifiedAIInterface.CAPABILITIES.values()


@pytest.mark.parametrize("profile,expected", [({"reasoning_effort": "none"}, {"effort": "none"}), ({}, None)])
def test_mesh_sends_reasoning_effort_only_when_the_manifest_sets_it(monkeypatch, profile, expected):
    """Short reply budgets need reasoning off; other models may reject the field."""
    sent = {}

    def create(**kwargs):
        sent.update(kwargs)
        return SimpleNamespace(output_text="ok")

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-used")
    monkeypatch.setattr(live_agents, "_MESH_CLIENT", SimpleNamespace(responses=SimpleNamespace(create=create)))
    manifest = SimpleNamespace(display_name="Test", execution_mode="live_llm", model_profile=profile)
    reply = asyncio.run(live_agents.OpenAILiveAdapter().generate_reply(manifest, "hello", "", []))
    assert reply == "ok"
    assert sent.get("reasoning") == expected
