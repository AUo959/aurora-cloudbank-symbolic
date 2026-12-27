"""Regression tests for the real defects found while sorting SonarCloud's backlog."""

import asyncio
import re
from pathlib import Path

import pytest

import src.handlers as handlers
from src.aurora.core.capabilities import CapabilityManager
from src.core.event_system import Event
from src.entities.relay_agents import ARCHYEntity
from src.observability import drift_metrics_api

ROOT = Path(__file__).resolve().parents[1]


def _risk_warnings(event: Event) -> list:
    """Return ARCHY's missing-risk-assessment findings for one event."""
    found = asyncio.run(ARCHYEntity().verify_architecture(event))
    return [v for v in found if v.violation_type == "risk_assessment_missing"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("payload_chars", "risk_score", "warnings"),
    [(600, 0.0, 1), (600, 0.4, 0), (600, 0.9, 0), (10, 0.0, 0)],
)
def test_archy_flags_complex_events_without_a_risk_score(payload_chars, risk_score, warnings):
    """Only a complex event whose risk score was never set gets the warning."""
    event = Event(context_tag="t", payload={"text": "x" * payload_chars}, risk_score=risk_score)
    assert len(_risk_warnings(event)) == warnings


@pytest.mark.unit
def test_broadcast_loop_task_is_kept_and_started_once(monkeypatch):
    """The module holds the running task, and a second start reuses it."""
    monkeypatch.setattr(drift_metrics_api, "_ws_broadcast_task", None)

    async def start_twice():
        monkeypatch.setattr(drift_metrics_api, "_ws_event_queue", asyncio.Queue())
        await drift_metrics_api.start_ws_broadcast_loop()
        first = drift_metrics_api._ws_broadcast_task
        await drift_metrics_api.start_ws_broadcast_loop()
        assert first is not None
        assert drift_metrics_api._ws_broadcast_task is first
        first.cancel()

    asyncio.run(start_twice())


@pytest.mark.unit
def test_capability_probes_do_not_block_the_event_loop():
    """Other work gets to run while the probes wait."""

    async def run():
        probe = asyncio.create_task(CapabilityManager().probe_all())
        ticks = 0
        while not probe.done():
            await asyncio.sleep(0.01)
            ticks += 1
        return ticks

    assert asyncio.run(run()) >= 5


@pytest.mark.unit
def test_every_exported_handler_exists():
    """Each name in __all__ can really be imported."""
    assert all(hasattr(handlers, name) for name in handlers.__all__)


@pytest.mark.unit
@pytest.mark.parametrize(
    "page",
    [
        "src/dashboard/monitoring_dashboard.html",
        "src/interface/holographic_command_interface.html",
        "src/interfaces/aurora_collaboration_chamber.html",
    ],
)
def test_page_controls_work_without_a_mouse_or_screen(page):
    """The message, command and filter fields are named, and no div acts as a button."""
    html = (ROOT / page).read_text(encoding="utf-8")
    labelled = set(re.findall(r'<label for="([^"]+)"', html))
    ids = re.findall(r'id="((?:alert|violation)-\w+-filter|messageInput|commandInput)"', html)
    named = [i for i in ids if i in labelled or re.search(rf'id="{i}" aria-label="', html)]
    assert ids and named == ids
    assert not re.search(r"<div[^>]*\sonclick=", html)
