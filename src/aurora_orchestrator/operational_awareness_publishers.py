"""AWARE-003–005: source-owned observation projections and atomic handoff.

No source discovery, calls that instantiate framework agents, world advancement,
registry writes, deployment, or authorization. Callers provide already captured
source evidence and an operator-bound, dedicated publisher directory.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .operational_awareness import (
    CHANNELS, MAX_BYTES, SCHEMA, _number, _time, _token, _REVISION, _unique_object,
    _validate_identity, _validate_measurements,
)

FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
L1_LIFECYCLE = {"INITIALIZED": "idle", "ACTIVE": "active", "PAUSED": "paused",
                "COMPLETED": "completed", "UNAVAILABLE": "unavailable"}


@dataclass(frozen=True)
class SourceStamp:
    """Source owner's explicitly selected scope, revision and observation time."""

    layer: str
    channel: str
    scope_id: str
    source_revision: str
    sequence: int
    observed_at: datetime


def _iso(timestamp: datetime) -> str:
    if not isinstance(timestamp, datetime) or timestamp.utcoffset() is None:
        raise ValueError("Source timestamp must be timezone aware")
    return timestamp.astimezone(timezone.utc).isoformat()


def _canonical(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def _digest(data: Any) -> str:
    return hashlib.sha256(_canonical(data)).hexdigest()


def receipt(stamp: SourceStamp, measurements: dict[str, int], *, lifecycle: str,
            coverage: str, published_at: datetime) -> dict:
    """Make a stable, scoped receipt without granting authority."""
    data = {
        "schema": SCHEMA, "layer": stamp.layer, "channel": stamp.channel,
        "scope_id": stamp.scope_id, "source_revision": stamp.source_revision,
        "sequence": stamp.sequence, "observed_at": _iso(stamp.observed_at),
        "lifecycle": lifecycle, "coverage": coverage, "measurements": dict(measurements),
    }
    data["receipt_id"] = _digest(data)
    data["published_at"] = _iso(published_at)
    _validate(data)
    return data


def _validate_source(data: dict) -> None:
    """Require the declared fixed source and scope before measuring it."""
    layer, channel, scope = data["layer"], data["channel"], data["scope_id"]
    if layer not in CHANNELS or channel not in CHANNELS[layer]:
        raise ValueError("Unknown source channel")
    if not _token(scope):
        raise ValueError("Invalid scope identity")
    _validate_identity(data, layer, channel, scope)
    _validate_measurements(data, layer, channel)


def _validate(data: dict) -> None:
    _validate_source(data)
    observed, published = _time(data["observed_at"]), _time(data["published_at"])
    if observed > published:
        raise ValueError("Publication precedes source observation")
    core = {key: value for key, value in data.items() if key not in {"receipt_id", "published_at"}}
    if _digest(core) != data["receipt_id"]:
        raise ValueError("Receipt digest does not bind the source envelope")
    if len(_canonical(data)) > MAX_BYTES:
        raise ValueError("Receipt too large")


def _require(stamp: SourceStamp, layer: str, channel: str) -> None:
    if (stamp.layer, stamp.channel) != (layer, channel):
        raise ValueError("Projection does not match selected channel")


def unavailable(stamp: SourceStamp, published_at: datetime) -> dict:
    """Explicitly record an unavailable source; never synthesize zero counters."""
    return receipt(stamp, {}, lifecycle="unavailable", coverage="unmeasured",
                   published_at=published_at)


def _integer_count(value: Any) -> int:
    """Sensor values are floats; accept only exact nonnegative integral counts."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if not _number(value):
        raise ValueError("Invalid source counter")
    return value


def _selected_l1_reading(stamp: SourceStamp, snapshot: dict) -> dict:
    """Validate the owner-selected ledger and its actual sensor observation."""
    if snapshot.get("source") != "persisted_run_ledger" or snapshot.get("run_id") != stamp.scope_id:
        raise ValueError("Not the selected L1 run ledger")
    if snapshot.get("physical_hardware_feed") is not False:
        raise ValueError("Not a simulation-ledger projection")
    reading = snapshot["reading"]
    if reading.get("sensor_id") != "internal.l1_runtime" or reading.get("layer") != "L1":
        raise ValueError("Unexpected sensor identity")
    if _time(reading["timestamp"]) < stamp.observed_at:
        raise ValueError("Stamp cannot rejuvenate an earlier observation")
    return reading


def project_l1_snapshot(stamp: SourceStamp, snapshot: dict, manifest_status: str,
                        published_at: datetime) -> dict:
    """Project selected build_sensor_snapshot output; omit default-filled metrics."""
    _require(stamp, "L1", "station_runtime")
    reading = _selected_l1_reading(stamp, snapshot)
    lifecycle = L1_LIFECYCLE.get(manifest_status)
    if lifecycle is None:
        raise ValueError("Unrecognized selected run lifecycle")
    if reading.get("provider_bound") is not True or lifecycle == "unavailable":
        return unavailable(stamp, published_at)
    measurements = _l1_measured(reading)
    coverage = "reported_complete" if set(measurements) == CHANNELS["L1"]["station_runtime"] else "partial"
    return receipt(stamp, measurements, lifecycle=lifecycle, coverage=coverage,
                   published_at=published_at)


def _l1_measured(reading: dict) -> dict[str, int]:
    reported = reading.get("reported_metrics", [])
    defaulted = reading.get("defaulted_metrics", [])
    values = reading.get("values", {})
    return {
        name: _integer_count(values[name])
        for name in CHANNELS["L1"]["station_runtime"]
        if name in reported and name not in defaulted and name in values
    }


def _run_registration(row: dict) -> bool:
    return (row.get("kind"), row.get("layer"), row.get("status")) == ("run", "L2", "ACCEPTED")


def _registration_source(row: dict) -> tuple[str, tuple[str, datetime]]:
    """Validate native registration locators and source digests."""
    source = row["source"]
    path = Path(source["path"])
    if len(path.parts) != 3 or path.parts[0] != "runs" or path.name != "receipt.json":
        raise ValueError("Unexpected run-receipt locator")
    source_hash = source["sha256"]
    if not _token(source_hash, _REVISION) or len(source_hash) != 64:
        raise ValueError("Missing run receipt digest")
    return path.parts[1], (source_hash, _time(row["timestamp"]))


def _completion_sources(records: list[dict]) -> dict[str, tuple[str, datetime]]:
    """Read accepted Canon Operations run projections, not a lifecycle heartbeat."""
    runs: dict[str, tuple[str, datetime]] = {}
    for row in records:
        if not _run_registration(row):
            continue
        run_id, current = _registration_source(row)
        previous = runs.get(run_id)
        if previous is not None and previous[0] != current[0]:
            raise ValueError("Conflicting receipt for the same run")
        runs[run_id] = max(previous, current) if previous else current
    return runs


def project_l2_registrations(stamp: SourceStamp, snapshot: dict, published_at: datetime) -> dict:
    """Only accepted registered completions, not active/idle/paused counts."""
    _require(stamp, "L2", "observatory_registry")
    if snapshot.get("synthetic") is not False:
        return unavailable(stamp, published_at)
    records = snapshot.get("records")
    if not isinstance(records, list):
        return unavailable(stamp, published_at)
    runs = _completion_sources(records)
    if not runs:
        return unavailable(stamp, published_at)
    latest = max(value[1] for value in runs.values())
    if latest > stamp.observed_at:
        raise ValueError("Registration postdates the source stamp")
    historical = replace(stamp, observed_at=latest)
    return receipt(historical, {"completed_instances": len(runs)}, lifecycle="completed",
                   coverage="partial", published_at=published_at)


def project_axiomera(stamp: SourceStamp, summary: dict | None, published_at: datetime,
                     *, lifecycle: str) -> dict:
    """Already captured Axiomera state summary; no singleton getter."""
    _require(stamp, "L3", "axiomera")
    if summary is None or lifecycle == "unavailable":
        return unavailable(stamp, published_at)
    if summary.get("entity_id", "").split(" (")[0].lower() != "axiomera":
        raise ValueError("Wrong framework summary")
    status = summary["ethics_status"]
    values = {"evaluations": _integer_count(status["evaluations_performed"]),
              "blocked": _integer_count(status["operations_blocked"])}
    return receipt(stamp, values, lifecycle=lifecycle, coverage="partial", published_at=published_at)


def project_caelion(stamp: SourceStamp, summary: dict | None, published_at: datetime,
                    *, lifecycle: str) -> dict:
    """Validations counted; continuity breaks are not a verified invalid-anchor count."""
    _require(stamp, "L3", "caelion")
    if summary is None:
        return unavailable(stamp, published_at)
    if summary.get("entity_id", "").split(" (")[0].lower() != "caelion":
        raise ValueError("Wrong framework summary")
    count = _integer_count(summary["anchor_status"]["validations_performed"])
    return receipt(stamp, {"anchors_checked": count}, lifecycle=lifecycle,
                   coverage="partial", published_at=published_at)


def _exchange_evaluations(rows: list[dict]) -> list[dict]:
    evaluations = [row for row in rows if row.get("kind") == "evaluation"]
    ids = [row["audit_id"] for row in evaluations]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate audit evaluations")
    return evaluations


def _exchange_violations(evaluations: list[dict]) -> int:
    return sum(any(code in {"XCH-E301", "XCH-E302"} for code in row["body"]["codes"])
               for row in evaluations)


def project_velatrix_exchange(stamp: SourceStamp, rows: list[dict],
                              published_at: datetime) -> dict:
    """Scoped QGIA exchange transparency checks; not global framework clearance."""
    _require(stamp, "L3", "velatrix")
    evaluations = _exchange_evaluations(rows)
    if not evaluations:
        return unavailable(stamp, published_at)
    latest = max(_time(row["recorded_at"]) for row in evaluations)
    if latest > stamp.observed_at:
        raise ValueError("Exchange audit postdates source stamp")
    historical = replace(stamp, observed_at=latest)
    return receipt(historical, {"checks": len(evaluations), "violations": _exchange_violations(evaluations)},
                   lifecycle="completed", coverage="partial", published_at=published_at)


def _read_at(directory_fd: int, filename: str) -> dict:
    with os.fdopen(os.open(filename, FLAGS, dir_fd=directory_fd), "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("Not a regular publisher file")
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Publisher file too large")
    return json.loads(raw, object_pairs_hook=_unique_object)


def _check_previous(directory_fd: int, filename: str, data: dict) -> bool:
    """Reject rollback/conflicting retry; accept the exact stable retry."""
    try:
        previous = _read_at(directory_fd, filename)
    except FileNotFoundError:
        return False
    _validate(previous)
    if any(previous[key] != data[key] for key in ("layer", "channel", "scope_id")):
        raise ValueError("Existing receipt has different scope; explicit rebind required")
    if previous["receipt_id"] == data["receipt_id"]:
        return True
    if previous["sequence"] >= data["sequence"]:
        raise ValueError("Nonmonotonic source sequence")
    if _time(previous["observed_at"]) > _time(data["observed_at"]):
        raise ValueError("Source observation rollback")
    return False


def _atomic_write(directory_fd: int, filename: str, data: dict) -> None:
    temp = f".receipt-{uuid.uuid4().hex}.tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                 0o640, dir_fd=directory_fd)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(_canonical(data))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, filename, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        os.fsync(directory_fd)
    finally:
        try:
            os.unlink(temp, dir_fd=directory_fd)
        except FileNotFoundError:
            pass


def publish(directory: Path, data: dict, *, now: datetime) -> str:
    """Atomic latest receipt only on an existing owner-selected publisher mount.

    The source ledger, not the projection file, retains original evidence. This
    writer validates scope and ordering, not producer authentication. Directory
    access control and source ownership must be independently established.
    """
    _validate(data)
    if _time(data["published_at"]) > now:
        raise ValueError("Future publication")
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        return _publish_bound(directory_fd, data)
    finally:
        os.close(directory_fd)


def _publish_bound(directory_fd: int, data: dict) -> str:
    channel = f"{data['layer']}.{data['channel']}"
    # Dedicated directory owner defines bindings separately; never create one.
    bindings = _read_at(directory_fd, "bindings.json")
    if not isinstance(bindings, dict) or bindings.get(channel) != data["scope_id"]:
        raise ValueError("Publisher source not explicitly bound")
    lock = os.open(".publisher.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
                   0o600, dir_fd=directory_fd)
    try:
        if not stat.S_ISREG(os.fstat(lock).st_mode):
            raise ValueError("Incorrect publisher lock")
        fcntl.flock(lock, fcntl.LOCK_EX)
        # Recheck current binding under the publication lock.
        if _read_at(directory_fd, "bindings.json").get(channel) != data["scope_id"]:
            raise ValueError("Binding changed before publication")
        filename = channel + ".json"
        if _check_previous(directory_fd, filename, data):
            return "unchanged"
        _atomic_write(directory_fd, filename, data)
        return "published"
    finally:
        os.close(lock)
