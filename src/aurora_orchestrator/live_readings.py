"""Real readings for Aurora's awareness loop, kept strictly apart by layer.

Each reality layer has its own group: L1 is Orion Station, L2 is the GUMAS
simulation layer, L3 is ethics and continuity. The process Aurora runs in
(request traffic, memory capacity) is not a reality layer, so its readings are
kept in a separate ``platform`` group and never filed under L1, L2 or L3.

Every value here is measured from the running process or a checked-in state
file. A source that is absent or fails is reported as ``None`` and named in
``unavailable``. Nothing is estimated, defaulted to healthy, or simulated.

Collecting is read-only: it never creates a subsystem that is not running.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from src.aurora_orchestrator.operational_awareness import attention_checks, read_operational_awareness
from src.aurora_orchestrator.repo_watch import find_repository_attention, read_repositories
from src.core.time_utils import utc_iso, utc_now

logger = logging.getLogger(__name__)

Reading = Optional[Dict[str, Any]]

STATION_STATE_STALE_DAYS = 30
ERROR_RATE_LIMIT = 0.05
P95_LATENCY_LIMIT_MS = 1000.0
MEMORY_FILL_LIMIT = 0.9
GUMAS_RUNS_DIR = Path(__file__).resolve().parents[2] / "simulation" / "runs" / "gumas"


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
    """L1: historical project record, never evidence of a live run."""
    from src.api.l1_station_api import _load_state

    state, file_status = _load_state()
    if not isinstance(state, dict):
        return {"state_file": file_status, "state_age_days": None, "station_status": None,
                "source_kind": "historical_project_state"}
    station = state.get("station_infrastructure")
    meta = state.get("metadata")
    recorded = state.get("last_updated")
    if recorded is None and isinstance(meta, dict):
        recorded = meta.get("last_updated")
    return {
        "state_file": file_status,
        "state_age_days": _age_days(recorded),
        "station_status": None,
        "historical_station_status": station.get("operational_status") if isinstance(station, dict) else None,
        "source_kind": "historical_project_state",
        "source_as_of": recorded,
    }


def read_gumas_runs() -> Reading:
    """L2: bundled historical GUMAS evidence, not an instance registry."""
    files = sorted(GUMAS_RUNS_DIR.glob("GUMAS__EVIDENCE__*.json"))
    if not files:
        return None
    evidence = json.loads(files[-1].read_text(encoding="utf-8"))
    controls = evidence.get("controls")
    controls = {
        name: control
        for name, control in (controls.items() if isinstance(controls, dict) else ())
        if isinstance(control, dict) and "passed" in control
    }
    return {
        "source_kind": "bundled_historical_evidence",
        "evidence_file": files[-1].name,
        "as_of": evidence.get("as_of"),
        "age_days": _age_days(evidence.get("as_of")),
        "run_executed": evidence.get("run0_executed"),
        "controls_passed": evidence.get("all_controls_passed"),
        "controls_total": len(controls),
        "controls_failed": sorted(name for name, control in controls.items() if control["passed"] is not True),
        "canon_promotion": evidence.get("canon_promotion"),
        "canon_status": evidence.get("historical_canon_status"),
    }


def read_gumas_run_records() -> Reading:
    """L2: how many finished GUMAS runs left a record, and what the newest one found."""
    from src.aurora_orchestrator.gumas_run_reports import read_run_records

    return read_run_records()


def read_requests() -> Reading:
    """Platform: request traffic over the rolling window, or None with no traffic."""
    from src.monitoring.metrics_pusher import get_pusher

    return get_pusher().get_metrics() or None


def read_memory() -> Reading:
    """Platform: how full the hierarchical memory's active tier is."""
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
        "source_scope": "local_process_only",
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
        "source_scope": "local_process_only",
        "violations_24h": len(violations),
        "blocked_24h": sum(bool(violation.blocked) for violation in violations),
    }


SOURCES: Dict[str, Dict[str, Callable[[], Reading]]] = {
    "L1": {"station": read_station},
    "L2": {"gumas_runs": read_gumas_runs, "gumas_run_records": read_gumas_run_records},
    "L3": {"drift": read_drift, "ethics": read_ethics},
}
PLATFORM_SOURCES: Dict[str, Callable[[], Reading]] = {"requests": read_requests, "memory": read_memory}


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
    platform = {name: _safe_read(name, source) for name, source in PLATFORM_SOURCES.items()}
    groups = {**layers, "platform": platform}
    unavailable = [
        f"{group}.{name}" for group, values in groups.items() for name, value in values.items() if value is None
    ]
    readings = {"timestamp": utc_iso(), "layers": layers, "platform": platform, "unavailable": unavailable,
                "operational_awareness": read_operational_awareness(utc_now())}
    repositories = read_repositories()
    if repositories is not None:  # only present while Aurora watches the repositories
        readings["repositories"] = repositories
    return readings


def _is(reading: Reading, key: str, value: Any) -> Optional[bool]:
    """Say whether a reading's value equals ``value``, or None when it was not measured."""
    measured = (reading or {}).get(key)
    return None if measured is None else measured == value


def _any(reading: Reading, key: str) -> Optional[bool]:
    """Say whether a reading lists anything under ``key``, or None when it was not measured."""
    measured = (reading or {}).get(key)
    return None if measured is None else bool(measured)


def _above(reading: Reading, key: str, limit: float) -> Optional[bool]:
    """Compare a value with its limit, or return None when it was not measured."""
    value = (reading or {}).get(key)
    return None if value is None else value > limit


def find_attention(readings: Dict[str, Any], previous: Iterable[str] = ()) -> List[str]:
    """Name what needs attention.

    Only a measured value can raise or clear something. An earlier concern
    whose source cannot be read now stays open.
    """
    layers, platform = readings["layers"], readings.get("platform", {})
    station, gumas, requests = layers["L1"]["station"], layers["L2"]["gumas_runs"], platform.get("requests")
    records = layers["L2"].get("gumas_run_records")
    checks = {
        "L1.station_state_unreadable": None if station is None else station["state_file"] != "loaded",
        "L1.station_state_stale": _above(station, "state_age_days", STATION_STATE_STALE_DAYS),
        "L2.gumas_controls_failed": _is(gumas, "controls_passed", False),
        "L2.gumas_run_promoted_to_canon": _is(gumas, "canon_promotion", True),
        "L2.gumas_record_unreadable": _any(records, "unreadable"),
        "L2.gumas_record_checks_failed": _any(records, "checks_failed"),
        "L3.critical_drift": _above(layers["L3"]["drift"], "critical_24h", 0),
        "L3.ethics_blocks": _above(layers["L3"]["ethics"], "blocked_24h", 0),
        "platform.request_errors": _above(requests, "error_rate", ERROR_RATE_LIMIT),
        "platform.slow_requests": _above(requests, "p95_latency_ms", P95_LATENCY_LIMIT_MS),
        "platform.memory_nearly_full": _above(platform.get("memory"), "active_fill", MEMORY_FILL_LIMIT),
    }
    checks.update(attention_checks(readings.get("operational_awareness", {})))
    open_before = set(previous)
    own = [name for name, raised in checks.items() if raised or (raised is None and name in open_before)]
    return own + find_repository_attention(readings.get("repositories"), sorted(open_before))
