"""Read-only, explicitly bound operational observation receipts.

The deployment owner controls a dedicated, read-only directory and its
bindings.json. Receipt contents are data, not authority or instructions.
No source is discovered, created, repaired, executed or queried by this reader.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SETTING = "AURORA_OPERATIONAL_OBSERVATIONS_DIR"
SCHEMA = "aurora.operational_observation.v1"
MAX_BYTES = 16384
MAX_AGE_SECONDS = 120
# Fixed layer/source names are part of the contract; never accept paths from receipts.
CHANNELS = {
    "L1": {
        "station_runtime": frozenset({"tick", "station_cycle_minute", "event_count",
                                      "queued_communication_count", "delivered_communication_count"}),
    },
    "L2": {
        "observatory_registry": frozenset({"active_instances", "idle_instances", "paused_instances",
                                           "completed_instances", "unavailable_instances"}),
    },
    "L3": {
        "axiomera": frozenset({"evaluations", "blocked", "unresolved"}),
        "caelion": frozenset({"anchors_checked", "invalid_anchors", "unresolved"}),
        "sentari": frozenset({"evaluations", "unresolved"}),
        "velatrix": frozenset({"checks", "violations", "unresolved"}),
        "glyphon": frozenset({"checks", "drift_alerts", "unresolved"}),
        "harmion": frozenset({"receipts_checked", "invalid_receipts", "unresolved"}),
    },
}
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}\Z")
_REVISION = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})\Z")
_LIFECYCLES = frozenset({"active", "idle", "paused", "completed", "unavailable"})
_COVERAGE = frozenset({"reported_complete", "partial", "unmeasured"})
_L3_FINDINGS = {
    "axiomera": ("blocked", "unresolved"),
    "caelion": ("invalid_anchors", "unresolved"),
    "sentari": ("unresolved",),
    "velatrix": ("violations", "unresolved"),
    "glyphon": ("drift_alerts", "unresolved"),
    "harmion": ("invalid_receipts", "unresolved"),
}
_REQUIRED = frozenset({"schema", "layer", "channel", "scope_id", "source_revision",
                       "receipt_id", "sequence", "observed_at", "published_at",
                       "lifecycle", "coverage", "measurements"})


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def _load(path: Path) -> Any:
    # Never follow a receipt symlink, wait on a FIFO, or load an unlimited file.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("non-regular receipt")
        content = handle.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("receipt too large")
    return json.loads(content, object_pairs_hook=_unique_object)


def _token(value: Any, pattern: re.Pattern[str] = _TOKEN) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _number(value: Any) -> bool:
    return type(value) is int and 0 <= value <= 2**53 - 1


def _time(value: Any) -> datetime:
    if not isinstance(value, str) or len(value) > 35:
        raise ValueError("invalid timestamp")
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if timestamp.tzinfo is None:
        raise ValueError("timestamp has no timezone")
    return timestamp.astimezone(timezone.utc)


def _bindings(directory: Path) -> dict[str, str]:
    data = _load(directory / "bindings.json")
    known = {f"{layer}.{name}" for layer, channels in CHANNELS.items() for name in channels}
    if not isinstance(data, dict) or not set(data) <= known:
        raise ValueError("unexpected binding")
    if not all(_token(scope) for scope in data.values()):
        raise ValueError("invalid scope")
    return data


def _validate_identity(data: Any, layer: str, name: str, scope: str) -> None:
    if not isinstance(data, dict) or not _REQUIRED <= set(data) <= _REQUIRED | {"modeled_tick"}:
        raise ValueError("unexpected receipt shape")
    if (data["schema"], data["layer"], data["channel"], data["scope_id"]) != (SCHEMA, layer, name, scope):
        raise ValueError("wrong channel or scope")
    if not _token(data["source_revision"], _REVISION) or not _token(data["receipt_id"], _REVISION):
        raise ValueError("invalid revision or receipt ID")
    if not _number(data["sequence"]):
        raise ValueError("invalid sequence")


def _validate_measurement_values(measured: Any, allowed: frozenset[str]) -> None:
    if not isinstance(measured, dict) or not set(measured) <= allowed:
        raise ValueError("unexpected measurement")
    if not all(_number(value) for value in measured.values()):
        raise ValueError("invalid measurement")


def _validate_coverage_metadata(lifecycle: Any, coverage: Any) -> None:
    if not isinstance(lifecycle, str) or lifecycle not in _LIFECYCLES:
        raise ValueError("invalid lifecycle")
    if not isinstance(coverage, str) or coverage not in _COVERAGE:
        raise ValueError("invalid coverage")


def _validate_coverage(data: dict[str, Any], allowed: frozenset[str]) -> None:
    lifecycle, coverage = data["lifecycle"], data["coverage"]
    _validate_coverage_metadata(lifecycle, coverage)
    measured = data["measurements"]
    if coverage == "reported_complete" and set(measured) != allowed:
        raise ValueError("reported complete without all fields")
    if (lifecycle == "unavailable" or coverage == "unmeasured") and measured:
        raise ValueError("unavailable measurement")


def _validate_measurements(data: dict[str, Any], layer: str, name: str) -> None:
    allowed = CHANNELS[layer][name]
    _validate_measurement_values(data["measurements"], allowed)
    _validate_coverage(data, allowed)
    if "modeled_tick" in data and (layer == "L3" or not _number(data["modeled_tick"])):
        raise ValueError("invalid modeled tick")


def receipt_content_digest(data: dict[str, Any]) -> str:
    """Stable SHA-256 of source content, excluding publication metadata and its ID.

    This is a consistency check, not an authentication signature. The publisher
    and reader must use the same canonical encoding.
    """
    core = {key: value for key, value in data.items() if key not in {"receipt_id", "published_at"}}
    encoded = json.dumps(core, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _receipt(directory: Path, layer: str, name: str, scope: str, now: datetime) -> dict[str, Any]:
    data = _load(directory / f"{layer}.{name}.json")
    _validate_identity(data, layer, name, scope)
    _validate_measurements(data, layer, name)
    if receipt_content_digest(data) != data["receipt_id"]:
        raise ValueError("receipt content digest mismatch")
    observed, published = _time(data["observed_at"]), _time(data["published_at"])
    if observed > published or published > now:
        raise ValueError("inconsistent timestamp")
    age = (now - observed).total_seconds()
    freshness = "stale" if age > MAX_AGE_SECONDS else "fresh"
    return {
        **data,
        "observed_at": observed.isoformat(),
        "published_at": published.isoformat(),
        "observed_age_seconds": int(age),
        "freshness": freshness,
        "binding_status": "receipt_read",
        "authority": "source_report_only",
    }


def _missing(status: str) -> dict[str, str]:
    return {"binding_status": status, "freshness": "unknown", "authority": "none"}


def _read_channel(directory: Path | None, bindings: dict[str, str] | None,
                  layer: str, name: str, now: datetime) -> dict[str, Any]:
    if directory is None:
        return _missing("unbound")
    if bindings is None:
        return _missing("invalid_binding")
    scope = bindings.get(f"{layer}.{name}")
    if scope is None:
        return _missing("unbound")
    try:
        return _receipt(directory, layer, name, scope, now)
    except FileNotFoundError:
        return _missing("unavailable")
    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
        return _missing("invalid_receipt")


def read_operational_awareness(now: datetime, directory: Path | None = None) -> dict[str, Any]:
    """Read fixed source channels without advancing them; unbound is not healthy."""
    if directory is None and os.environ.get(SETTING):
        directory = Path(os.environ[SETTING])
    bindings = None
    if directory is not None:
        try:
            bindings = _bindings(directory)
        except (OSError, ValueError, TypeError, OverflowError, RecursionError):
            pass
    return {
        "collected_at": now.isoformat(),
        "configured": directory is not None,
        "layers": {
            layer: {
                name: _read_channel(directory, bindings, layer, name, now)
                for name in channels
            }
            for layer, channels in CHANNELS.items()
        },
    }


def _finding_check(record: dict[str, Any], name: str) -> bool | None:
    """A fresh positive report raises attention; missing coverage never clears it."""
    if record.get("freshness") != "fresh" or record.get("lifecycle") == "unavailable":
        return None
    counters = record.get("measurements", {})
    keys = _L3_FINDINGS[name]
    if any(counters.get(key, 0) > 0 for key in keys):
        return True
    if record.get("coverage") == "reported_complete" and all(key in counters for key in keys):
        return False
    return None


def attention_checks(reading: dict[str, Any]) -> dict[str, bool | None]:
    """Report source availability/freshness, never an operational clearance."""
    layers = reading.get("layers", {})
    checks: dict[str, bool | None] = {}
    for layer, channels in CHANNELS.items():
        for name in channels:
            record = layers.get(layer, {}).get(name, {})
            status = record.get("binding_status")
            concern = f"{layer}.operational_{name}"
            if status in (None, "unbound"):
                checks[concern] = None
            else:
                checks[concern] = (
                    status != "receipt_read"
                    or record.get("freshness") != "fresh"
                    or record.get("lifecycle") == "unavailable"
                    or record.get("coverage") != "reported_complete"
                )
            if layer == "L3":
                checks[f"{concern}_findings"] = _finding_check(record, name)
    return checks
