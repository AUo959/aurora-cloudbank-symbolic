"""Tests for the read-only L1 Station API (src/api/l1_station_api.py).

Covers the first implemented slice of the config/l1_endpoints.yaml contract:
- GET /api/aurora/health/l1
- GET /api/aurora/simulation/state

The router is mounted on a dedicated app instance here so the unit tests do
not depend on the full aurora_api app assembly. Both endpoints are GET
(CSRF-exempt) and back onto .aurora/SIMULATION_STATE.json.
"""

import unittest

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.l1_station_api import router
from tests._login import login_headers

app = FastAPI()
app.include_router(router)
client = TestClient(app)
case = unittest.TestCase()


@pytest.mark.unit
@pytest.mark.api
def test_l1_health_endpoint():
    resp = client.get("/api/aurora/health/l1")
    case.assertEqual(resp.status_code, 200)
    data = resp.json()
    case.assertEqual(data["layer"], "L1")
    case.assertIn("timestamp", data)
    case.assertEqual(data["state_file"], "loaded")
    case.assertEqual(data["status"], "historical")
    case.assertEqual(data["runtime_availability"], "unbound")
    case.assertEqual(data["source_authority"], "historical_project_state")
    case.assertFalse(data["genesis_authority"])
    case.assertIsNotNone(data["simulation_status"])
    case.assertIsNotNone(data["station_name"])


@pytest.mark.unit
@pytest.mark.api
def test_l1_simulation_state_endpoint():
    resp = client.get("/api/aurora/simulation/state", headers=login_headers())
    case.assertEqual(resp.status_code, 200)
    data = resp.json()
    case.assertEqual(data["state_file"], "loaded")
    case.assertEqual(data["status"], "success")
    case.assertEqual(data["runtime_availability"], "unbound")
    case.assertEqual(data["source_authority"], "historical_project_state")
    case.assertFalse(data["genesis_authority"])
    case.assertIsInstance(data["state"], dict)
    case.assertIn("simulation", data["state"])


@pytest.mark.unit
@pytest.mark.api
def test_l1_state_is_read_only():
    """Two reads return the same state — the endpoint never mutates it."""
    first = client.get("/api/aurora/simulation/state", headers=login_headers()).json()
    second = client.get("/api/aurora/simulation/state", headers=login_headers()).json()
    case.assertEqual(first, second)


@pytest.mark.unit
@pytest.mark.api
@pytest.mark.parametrize("content, status", [(b"\xff not UTF-8", "invalid"), (b"[]", "invalid"), (None, "missing")])
def test_l1_health_degrades_on_unavailable_snapshot(tmp_path, monkeypatch, content, status):
    """An absent or invalid snapshot leaves the runtime unbound."""
    bad = tmp_path / "SIMULATION_STATE.json"
    if content is not None:
        bad.write_bytes(content)
    monkeypatch.setattr("src.api.l1_station_api._STATE_FILE", bad)

    resp = client.get("/api/aurora/health/l1")
    case.assertEqual(resp.status_code, 200)
    data = resp.json()
    case.assertEqual(data["state_file"], status)
    case.assertEqual(data["runtime_availability"], "unbound")
    case.assertEqual(data["status"], "degraded")


@pytest.mark.unit
@pytest.mark.api
def test_l1_health_types_its_crew_counts():
    """The old counter follows the typed field and says what replaces it."""
    data = client.get("/api/aurora/health/l1").json()
    case.assertEqual(data["population"]["identified_human_records"], 46)
    case.assertEqual(data["current_crew"], data["population"]["current_human_crew_complement"])
    case.assertTrue(any("population.current_human_crew_complement" in w for w in data["warnings"]))
