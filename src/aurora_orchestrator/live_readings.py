"""Real readings for Aurora's awareness loop, grouped by simulation layer.

Every value here is measured from the running process or a checked-in state
file. A source that is absent or fails is reported as ``None`` and named in
``unavailable``. Nothing is estimated, defaulted to healthy, or simulated.

Collecting is read-only: it never creates a subsystem that is not running.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional

from src.aurora_orchestrator.repo_watch import find_repository_attention, read_repositories
from src.core.time_utils import utc_iso, utc_now

logger = logging.getLogger(__name__)

Reading = Optional[Dict[str, Any]]

STATION_STATE_STALE_DAYS = 30
ERROR_RATE_LIMIT = 0.05
P95_LATENCY_LIMIT_MS = 1000.0
MEMORY_FILL_LIMIT = 0.9


def _age_days(timestamp: Any) -> Optional[int]:
    """Return whole days since an ISO timestamp, or None if it is unreadable."""
    if not isinstance(timestamp, str):
        return None
    try:
        then = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return (utc_now() - then).days


def read_station() -> Reading:
    """L1: the recorded station state and how old that record is."""
    from src.api.l1_station_api import _load_state

    state, file_status = _load_state()
    if not isinstance(state, dict):
        return {"state_file": file_status, "state_age_days": None, "station_status": None}
    station = state.get("station_infrastructure")
    meta = state.get("metadata")
    recorded = state.get("last_updated")
    if recorded is None and isinstance(meta, dict):
        recorded = meta.get("last_updated")
    return {
        "state_file": file_status,
        "state_age_days": _age_days(recorded),
        "station_status": station.get("operational_status") if isinstance(station, dict) else None,
    }


def read_requests() -> Reading:
    """L2: request traffic over the rolling window, or None with no traffic."""
    from src.monitoring.metrics_pusher import get_pusher

    return get_pusher().get_metrics() or None


def read_memory() -> Reading:
    """L2: how full the hierarchical memory's active tier is."""
    from modules.aumemmanager.api_integration import memory_manager

    metrics = memory_manager.get_metrics()
    active, limit = metrics["active_memories"], memory_manager.max_active_memories
    return {
        "active": active,
        "compressed": metrics["compressed_memories"],
        "archived": metrics["archived_memories"],
        "active_fill": active / limit if limit else None,
    }


def read_drift() -> Reading:
    """L3: drift alerts raised in the last day, by severity."""
    from src.monitoring.dashboard_api import peek_monitoring_system
    from src.monitoring.metrics_pusher import get_pusher

    since = utc_now() - timedelta(days=1)
    detectors = [get_pusher().detector]
    monitoring = peek_monitoring_system()
    if monitoring is not None:
        detectors.append(monitoring.drift_detector)
    detectors = [detector for detector in detectors if detector is not None]
    if not detectors:
        return None
    alerts = [alert for detector in detectors for alert in detector.get_alerts(since=since)]
    return {
        "alerts_24h": len(alerts),
        "critical_24h": sum(alert.level.value == "critical" for alert in alerts),
    }


def read_ethics() -> Reading:
    """L3: ethics violations recorded in the last day."""
    from src.monitoring.dashboard_api import peek_monitoring_system

    monitoring = peek_monitoring_system()
    if monitoring is None:
        return None
    violations = monitoring.ethics_engine.get_violations(since=utc_now() - timedelta(days=1))
    return {
        "violations_24h": len(violations),
        "blocked_24h": sum(bool(violation.blocked) for violation in violations),
    }


SOURCES: Dict[str, Dict[str, Callable[[], Reading]]] = {
    "L1": {"station": read_station},
    "L2": {"requests": read_requests, "memory": read_memory},
    "L3": {"drift": read_drift, "ethics": read_ethics},
}


def _safe_read(name: str, source: Callable[[], Reading]) -> Reading:
    """Read one source, treating any failure as an absent reading."""
    try:
        return source()
    except Exception as exc:  # noqa: BLE001 - one broken sensor must not blind the rest
        logger.warning("Aurora reading '%s' unavailable: %s", name, type(exc).__name__)
        return None


def collect_readings() -> Dict[str, Any]:
    """Read every source once and name the ones that gave nothing."""
    layers = {
        layer: {name: _safe_read(name, source) for name, source in sources.items()}
        for layer, sources in SOURCES.items()
    }
    unavailable = [
        f"{layer}.{name}" for layer, values in layers.items() for name, value in values.items() if value is None
    ]
    readings = {"timestamp": utc_iso(), "layers": layers, "unavailable": unavailable}
    repositories = read_repositories()
    if repositories is not None:  # only present while Aurora watches the repositories
        readings["repositories"] = repositories
    return readings


def _above(reading: Reading, key: str, limit: float) -> Optional[bool]:
    """Compare a value with its limit, or return None when it was not measured."""
    value = (reading or {}).get(key)
    return None if value is None else value > limit


def find_attention(readings: Dict[str, Any], previous: Iterable[str] = ()) -> List[str]:
    """Name what needs attention.

    Only a measured value can raise or clear something. An earlier concern
    whose source cannot be read now stays open.
    """
    layers = readings["layers"]
    station, requests = layers["L1"]["station"], layers["L2"]["requests"]
    checks = {
        "L1.station_state_unreadable": None if station is None else station["state_file"] != "loaded",
        "L1.station_state_stale": _above(station, "state_age_days", STATION_STATE_STALE_DAYS),
        "L2.request_errors": _above(requests, "error_rate", ERROR_RATE_LIMIT),
        "L2.slow_requests": _above(requests, "p95_latency_ms", P95_LATENCY_LIMIT_MS),
        "L2.memory_nearly_full": _above(layers["L2"]["memory"], "active_fill", MEMORY_FILL_LIMIT),
        "L3.critical_drift": _above(layers["L3"]["drift"], "critical_24h", 0),
        "L3.ethics_blocks": _above(layers["L3"]["ethics"], "blocked_24h", 0),
    }
    open_before = set(previous)
    own = [name for name, raised in checks.items() if raised or (raised is None and name in open_before)]
    return own + find_repository_attention(readings.get("repositories"), sorted(open_before))
