"""
L1 Station API
Aurora CloudBank Symbolic

FastAPI router exposing the read-only L1 (Station / Simulation) layer surface
described in ``config/l1_endpoints.yaml``. This is the first implemented slice
of that contract; it exposes the historical project snapshot in
``.aurora/SIMULATION_STATE.json``.

API Routes:
- GET /api/aurora/health/l1        - L1 Station layer health status
- GET /api/aurora/simulation/state - Historical project snapshot

Read-only by design: these endpoints observe the simulation state and never
mutate it. Mutating operations (crew activate/deactivate, dispatch) are
intentionally out of scope for this slice.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from src.core.time_utils import utc_iso
from src.security.oauth2 import get_current_active_user

router = APIRouter(prefix="/api/aurora", tags=["L1 Station"])

# Repo root: src/api/l1_station_api.py -> parents[2] == repository root
_STATE_FILE = Path(__file__).resolve().parents[2] / ".aurora" / "SIMULATION_STATE.json"


def _load_state() -> tuple[Optional[Dict[str, Any]], str]:
    """Load the historical project snapshot.

    Returns a ``(state, status)`` tuple where ``status`` is one of
    ``"loaded"``, ``"missing"`` or ``"invalid"``. The endpoints degrade
    gracefully rather than raising so the health surface stays observable
    even when the state file is absent or corrupt.
    """
    if not _STATE_FILE.exists():
        return None, "missing"
    try:
        with _STATE_FILE.open("r", encoding="utf-8") as fh:
            snapshot = json.load(fh)
        return (snapshot, "loaded") if isinstance(snapshot, dict) else (None, "invalid")
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        # UnicodeDecodeError (a ValueError, not an OSError) covers a
        # non-UTF8/corrupt file, so the endpoint degrades to "invalid"
        # instead of surfacing a 5xx.
        return None, "invalid"


class HistoricalStateMetadata(BaseModel):
    """Source and runtime authority of the compatibility endpoints."""

    source: str = ".aurora/SIMULATION_STATE.json"
    source_authority: str = "historical_project_state"
    genesis_authority: bool = False
    runtime_availability: str = "unbound"


class L1HealthResponse(HistoricalStateMetadata):
    """Availability of the historical station snapshot."""

    model_config = ConfigDict(use_enum_values=True)

    layer: str = "L1"
    status: str = Field(
        description="historical when the snapshot loads, else degraded"
    )
    state_file: str = Field(description="loaded | missing | invalid")
    simulation_status: Optional[str] = None
    station_name: Optional[str] = None
    station_operational_status: Optional[str] = None
    population: Optional[Dict[str, Any]] = Field(
        default=None, description="Historical snapshot counts, with terms defined in config/l1_population_model.json"
    )
    current_crew: Optional[int] = Field(
        default=None, deprecated=True, description="Use the historical population.current_human_crew_complement field"
    )
    warnings: List[str] = Field(default_factory=list)
    crew_capacity: Optional[int] = None
    quantum_cycle: Optional[Any] = None
    timestamp: str


class SimulationStateResponse(HistoricalStateMetadata):
    """Wrapper around the historical project snapshot."""

    status: str
    state_file: str
    state: Optional[Dict[str, Any]] = None


@router.get("/health/l1", response_model=L1HealthResponse)
async def get_l1_health() -> L1HealthResponse:
    """Report historical snapshot availability and the unbound runtime."""
    state, file_status = _load_state()
    now = utc_iso()

    if state is None:
        return L1HealthResponse(
            status="degraded",
            state_file=file_status,
            timestamp=now,
        )

    simulation = state.get("simulation", {}) or {}
    station = state.get("station_infrastructure", {}) or {}
    population = state.get("population") or {}

    return L1HealthResponse(
        status="historical",
        state_file=file_status,
        simulation_status=simulation.get("status"),
        station_name=station.get("name"),
        station_operational_status=station.get("operational_status"),
        population=population or None,
        current_crew=population.get("current_human_crew_complement"),
        warnings=[
            f"{old} is deprecated; use population.{new}"
            for old, new in population.get("deprecated_fields", {}).items()
        ],
        crew_capacity=population.get("crew_capacity", station.get("crew_capacity")),
        quantum_cycle=state.get("quantum_cycle", {}).get("current_cycle")
        if isinstance(state.get("quantum_cycle"), dict)
        else state.get("quantum_cycle"),
        timestamp=now,
    )


@router.get(
    "/simulation/state", response_model=SimulationStateResponse,
    dependencies=[Depends(get_current_active_user)],
)
async def get_simulation_state() -> SimulationStateResponse:
    """Return the historical project snapshot (read-only)."""
    state, file_status = _load_state()
    return SimulationStateResponse(
        status="success" if state is not None else "unavailable",
        state_file=file_status,
        state=state,
    )
