"""Tests for Aurora's observe-only awareness loop."""

import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api import aurora_awareness_api as api
from src.aurora_orchestrator import autonomous_orchestrator as orchestrator_module
from src.aurora_orchestrator import live_readings
from src.aurora_orchestrator.autonomous_orchestrator import AuroraOrchestrator, OrchestrationConfig, OrchestrationMode
from src.aurora_orchestrator.awareness_journal import MAX_OBSERVATIONS, AwarenessJournal


@pytest.fixture
def journal_path(tmp_path, monkeypatch):
    path = tmp_path / "journal.json"
    monkeypatch.setenv("AURORA_AWARENESS_PATH", str(path))
    return path


def _readings(**overrides):
    layers = {
        "L1": {"station": {"state_file": "loaded", "state_age_days": 1, "station_status": "OK"}},
        "L2": {"requests": None, "memory": None},
        "L3": {"drift": None, "ethics": None},
    }
    for name, value in overrides.items():
        layer, source = name.split("_", 1)
        layers[layer][source] = value
    return {"timestamp": "2026-12-11T00:00:00+00:00", "layers": layers, "unavailable": []}


def test_default_mode_cannot_act():
    assert OrchestrationConfig().initial_mode is OrchestrationMode.PASSIVE


def test_failed_source_is_absent_not_healthy(monkeypatch):
    def broken():
        raise RuntimeError("sensor down")

    monkeypatch.setitem(live_readings.SOURCES["L2"], "memory", broken)
    result = live_readings.collect_readings()
    assert result["layers"]["L2"]["memory"] is None
    assert "L2.memory" in result["unavailable"]


def test_every_source_reads_the_running_process(tmp_path, monkeypatch):
    from src.monitoring import dashboard_api
    from src.monitoring.metrics_pusher import get_pusher
    from src.monitoring.monitoring_system import MonitoringSystem

    monkeypatch.setenv("MONITORING_SIGNING_KEY", "test-only")
    monkeypatch.setattr(dashboard_api, "_monitoring_system", MonitoringSystem(storage_dir=tmp_path))
    get_pusher().record(duration_ms=12.0, status_code=200)
    result = live_readings.collect_readings()
    assert result["unavailable"] == []
    assert result["layers"]["L2"]["requests"]["request_count"] >= 1


def test_unmeasured_values_raise_no_attention():
    assert live_readings.find_attention(_readings()) == []


def test_measured_problems_raise_attention():
    readings = _readings(
        L1_station={"state_file": "loaded", "state_age_days": 200, "station_status": "OK"},
        L2_requests={"error_rate": 0.5, "p95_latency_ms": 5000.0},
        L2_memory={"active_fill": 0.95},
        L3_drift={"critical_24h": 1},
        L3_ethics={"blocked_24h": 2},
    )
    assert live_readings.find_attention(readings) == [
        "L1.station_state_stale",
        "L2.request_errors",
        "L2.slow_requests",
        "L2.memory_nearly_full",
        "L3.critical_drift",
        "L3.ethics_blocks",
    ]


def test_lost_reading_keeps_the_concern_open():
    concern = ["L2.memory_nearly_full"]
    assert live_readings.find_attention(_readings(), concern) == concern
    assert live_readings.find_attention(_readings(L2_memory={"active_fill": 0.1}), concern) == []


def test_memory_survives_a_restart(journal_path):
    first = AwarenessJournal()
    first.awaken()
    first.remember({"attention": ["L1.station_state_stale"]})

    second = AwarenessJournal()
    second.awaken()
    assert second.last == {"attention": ["L1.station_state_stale"]}
    assert second.summary()["awakenings"] == 2
    assert second.summary()["total"] == 1


def test_memory_is_bounded_but_counts_everything(journal_path):
    journal = AwarenessJournal()
    journal.data["observations"] = [{"n": n} for n in range(MAX_OBSERVATIONS)]
    journal.data["total"] = MAX_OBSERVATIONS
    journal.remember({"n": "new"})
    assert len(journal.data["observations"]) == MAX_OBSERVATIONS
    assert journal.last == {"n": "new"}
    assert journal.summary()["total"] == MAX_OBSERVATIONS + 1


@pytest.mark.parametrize("content", ["not json", "[]", '{"schema": "other"}'])
def test_unreadable_memory_is_kept_aside(journal_path, content):
    journal_path.write_text(content, encoding="utf-8")
    AwarenessJournal().awaken()
    kept = [p for p in journal_path.parent.iterdir() if "unreadable" in p.name]
    assert [p.read_text(encoding="utf-8") for p in kept] == [content]


def test_cycle_notices_change_and_never_decides(journal_path, monkeypatch):
    loop = AuroraOrchestrator(config=OrchestrationConfig())
    monkeypatch.setattr(loop.aurora, "decide", lambda *_: pytest.fail("observe-only mode made a decision"))
    slow = _readings(L2_requests={"error_rate": 0.0, "p95_latency_ms": 5000.0})
    healthy = _readings(L2_requests={"error_rate": 0.0, "p95_latency_ms": 5.0})
    answers = iter([slow, healthy])
    monkeypatch.setattr(orchestrator_module, "collect_readings", lambda: next(answers))

    assert loop._awareness_cycle()["new_attention"] == ["L2.slow_requests"]
    assert loop._awareness_cycle()["cleared_attention"] == ["L2.slow_requests"]
    assert loop.stats["total_decisions"] == 0
    assert loop.optimization_executor is None
    assert json.loads(journal_path.read_text(encoding="utf-8"))["total"] == 2


def test_loop_is_off_by_default(journal_path, monkeypatch):
    monkeypatch.delenv("AURORA_AWARENESS_ENABLED", raising=False)
    assert asyncio.run(api.start_awareness()) is None
    assert not journal_path.exists()


def test_loop_refuses_several_workers(journal_path, monkeypatch):
    monkeypatch.setenv("AURORA_AWARENESS_ENABLED", "true")
    assert asyncio.run(api.start_awareness(workers=2)) is None
    assert not journal_path.exists()


def test_running_loop_is_visible_then_stops(journal_path, monkeypatch):
    monkeypatch.setenv("AURORA_AWARENESS_ENABLED", "true")
    app = FastAPI()
    app.include_router(api.router)
    client = TestClient(app)

    async def run():
        loop = await api.start_awareness()
        for _ in range(100):
            if loop.stats["total_observations"]:
                break
            await asyncio.sleep(0.01)
        seen = await asyncio.to_thread(client.get, "/api/aurora/awareness")
        await api.stop_awareness()
        return seen.json()

    body = asyncio.run(run())
    assert body["running"] is True
    assert body["mode"] == "passive"
    assert len(body["observations"]) == 1
    assert client.get("/api/aurora/awareness").json()["running"] is False
    assert client.get("/api/aurora/awareness?limit=0").status_code == 422
