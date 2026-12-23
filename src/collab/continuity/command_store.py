"""Append-only store for continuity command receipts and checkpoint requests (issue #1373, phase 4).

Every receipt the commands route returns is kept, so a request ID can be looked up
later by the tenant that made it. ``LOCKMEM`` records a checkpoint request here: a
read-consistent list of an object's assets (ID, revision, disposition) at one ledger
position, with its digest. Nothing is frozen and no checkpoint is captured; the
request is evidence of what existed when it was made. ``EXPORTTHREAD`` records an
export request naming the checkpoint, its manifest digest and the policy decision
that allowed it. Packaging a request (phase 6) stores the package receipt, at most
one per request. Capturing a checkpoint request (phase 7) stores the captured
checkpoint, at most one per request. Every manual offline relay plan (#1379, phase 2) is stored with
its custody events, refused or not. Rows are never edited.
"""

from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
import threading
from typing import Any, Dict, List, Mapping, Optional

from .ids import new_object_id, utc_now

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS command_receipts ("
    " request_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, actor TEXT NOT NULL,"
    " command_id TEXT, status TEXT NOT NULL, body TEXT NOT NULL, recorded_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS checkpoint_requests ("
    " checkpoint_request_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, actor TEXT NOT NULL,"
    " object_id TEXT NOT NULL, snapshot_digest TEXT NOT NULL, body TEXT NOT NULL, recorded_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS export_requests ("
    " export_request_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, actor TEXT NOT NULL,"
    " checkpoint_id TEXT NOT NULL, body TEXT NOT NULL, recorded_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS export_packages ("
    " export_request_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, body TEXT NOT NULL, recorded_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS checkpoint_captures ("
    " checkpoint_request_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, checkpoint_id TEXT NOT NULL,"
    " body TEXT NOT NULL, recorded_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS relay_plans ("
    " plan_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, actor TEXT NOT NULL, relay_id TEXT,"
    " status TEXT NOT NULL, body TEXT NOT NULL, recorded_at TEXT NOT NULL)",
)


class CommandStoreError(ValueError):
    """A receipt is malformed or was already stored."""


def _encode_contents(receipt: Mapping[str, Any], manifest: Mapping[str, Any], files: Mapping[str, bytes]) -> str:
    """Serialize a receipt, manifest and artifact bytes (base64) for one stored row."""
    body = {
        "receipt": dict(receipt),
        "manifest": dict(manifest),
        "files": {name: base64.b64encode(blob).decode("ascii") for name, blob in files.items()},
    }
    return json.dumps(body, sort_keys=True)


def _decode_contents(text: str) -> Dict[str, Any]:
    """Return a stored row's receipt, manifest and artifact bytes."""
    body = json.loads(text)
    body["files"] = {name: base64.b64decode(blob) for name, blob in body["files"].items()}
    return body


def snapshot_digest(snapshot: Mapping[str, Any]) -> str:
    """Return the SHA-256 of a snapshot's canonical JSON."""
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode("utf-8")).hexdigest()


class CommandStore:
    """SQLite-backed, append-only command receipts and checkpoint requests (database path or ``:memory:``)."""

    def __init__(self, database: str = ":memory:") -> None:
        """Open the database and create tables."""
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(database, check_same_thread=False, isolation_level=None)
        for statement in _SCHEMA:
            self._conn.execute(statement)

    def record_receipt(self, receipt: Mapping[str, Any]) -> None:
        """Store one receipt under its request ID and tenant; a request ID is stored once."""
        request_id, tenant = receipt.get("request_id"), receipt.get("tenant")
        if not request_id or not tenant:
            raise CommandStoreError("receipt needs request_id and tenant")
        row = (
            request_id,
            tenant,
            str(receipt.get("actor") or ""),
            receipt.get("command_id"),
            str(receipt.get("status") or ""),
            json.dumps(receipt, sort_keys=True, default=str),
            utc_now().isoformat(),
        )
        with self._lock:
            try:
                self._conn.execute("INSERT INTO command_receipts VALUES (?, ?, ?, ?, ?, ?, ?)", row)
            except sqlite3.IntegrityError as exc:
                raise CommandStoreError("receipt already stored") from exc

    def receipt(self, tenant: str, request_id: str) -> Optional[Dict[str, Any]]:
        """Return a tenant's stored receipt, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT body FROM command_receipts WHERE request_id = ? AND tenant = ?", (request_id, tenant)
            ).fetchone()
        return None if row is None else json.loads(row[0])

    def record_checkpoint_request(
        self, tenant: str, actor: str, object_id: str, snapshot: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Append a checkpoint request for an object's snapshot and return it."""
        request = {
            "checkpoint_request_id": new_object_id(),
            "object_id": object_id,
            "snapshot": dict(snapshot),
            "snapshot_digest": snapshot_digest(snapshot),
            "requested_by": actor,
            "requested_at": utc_now().isoformat(),
            "status": "recorded",
        }
        row = (
            request["checkpoint_request_id"],
            tenant,
            actor,
            object_id,
            request["snapshot_digest"],
            json.dumps(request, sort_keys=True),
            request["requested_at"],
        )
        with self._lock:
            self._conn.execute("INSERT INTO checkpoint_requests VALUES (?, ?, ?, ?, ?, ?, ?)", row)
        return request

    def checkpoint_request(self, tenant: str, checkpoint_request_id: str) -> Optional[Dict[str, Any]]:
        """Return one of a tenant's checkpoint requests, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT body FROM checkpoint_requests WHERE tenant = ? AND checkpoint_request_id = ?",
                (tenant, checkpoint_request_id),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def checkpoint_requests(self, tenant: str, object_id: str) -> List[Dict[str, Any]]:
        """Return a tenant's checkpoint requests for one object, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT body FROM checkpoint_requests WHERE tenant = ? AND object_id = ? ORDER BY recorded_at, rowid",
                (tenant, object_id),
            ).fetchall()
        return [json.loads(body) for (body,) in rows]

    def record_export_request(self, tenant: str, actor: str, fields: Mapping[str, Any]) -> Dict[str, Any]:
        """Append an export request (object, checkpoint, manifest digest, decision, scope) and return it."""
        request = {
            **dict(fields),
            "export_request_id": new_object_id(),
            "requested_by": actor,
            "requested_at": utc_now().isoformat(),
            "status": "recorded",
        }
        row = (
            request["export_request_id"],
            tenant,
            actor,
            str(request.get("checkpoint_id", "")),
            json.dumps(request, sort_keys=True),
            request["requested_at"],
        )
        with self._lock:
            self._conn.execute("INSERT INTO export_requests VALUES (?, ?, ?, ?, ?, ?)", row)
        return request

    def export_requests(self, tenant: str, checkpoint_id: str) -> List[Dict[str, Any]]:
        """Return a tenant's export requests for one checkpoint, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT body FROM export_requests WHERE tenant = ? AND checkpoint_id = ? ORDER BY recorded_at, rowid",
                (tenant, checkpoint_id),
            ).fetchall()
        return [json.loads(body) for (body,) in rows]

    def export_request(self, tenant: str, export_request_id: str) -> Optional[Dict[str, Any]]:
        """Return one of a tenant's export requests, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT body FROM export_requests WHERE tenant = ? AND export_request_id = ?",
                (tenant, export_request_id),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def record_export_package(
        self, tenant: str, receipt: Mapping[str, Any], manifest: Mapping[str, Any], files: Mapping[str, bytes]
    ) -> None:
        """Store a packaged export request with its full contents; a request can be packaged once.

        The manifest and artifact bytes are kept with the receipt, so the files on disk can always be rebuilt from
        this row if publishing them is interrupted.
        """
        body = _encode_contents(receipt, manifest, files)
        row = (str(receipt["export_request_id"]), tenant, body, utc_now().isoformat())
        try:
            with self._lock:
                self._conn.execute("INSERT INTO export_packages VALUES (?, ?, ?, ?)", row)
        except sqlite3.IntegrityError as exc:
            raise CommandStoreError("export request already packaged") from exc

    def export_package_contents(self, tenant: str, export_request_id: str) -> Optional[Dict[str, Any]]:
        """Return the stored receipt, manifest and artifact bytes of a packaged request, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT body FROM export_packages WHERE tenant = ? AND export_request_id = ?",
                (tenant, export_request_id),
            ).fetchone()
        return _decode_contents(row[0]) if row else None

    def export_package(self, tenant: str, export_request_id: str) -> Optional[Dict[str, Any]]:
        """Return the package receipt for one of a tenant's export requests, or None."""
        contents = self.export_package_contents(tenant, export_request_id)
        return contents["receipt"] if contents else None

    def record_checkpoint_capture(
        self, tenant: str, receipt: Mapping[str, Any], manifest: Mapping[str, Any], files: Mapping[str, bytes]
    ) -> None:
        """Store the checkpoint captured for a request with its full contents; a request can be captured once.

        As for export packages, the stored row is the record of truth: the files on disk can be rebuilt from it.
        """
        body = _encode_contents(receipt, manifest, files)
        row = (
            str(receipt["checkpoint_request_id"]),
            tenant,
            str(receipt["checkpoint_id"]),
            body,
            utc_now().isoformat(),
        )
        try:
            with self._lock:
                self._conn.execute("INSERT INTO checkpoint_captures VALUES (?, ?, ?, ?, ?)", row)
        except sqlite3.IntegrityError as exc:
            raise CommandStoreError("checkpoint request already captured") from exc

    def checkpoint_capture_contents(self, tenant: str, checkpoint_request_id: str) -> Optional[Dict[str, Any]]:
        """Return the stored receipt, manifest and artifact bytes of a captured request, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT body FROM checkpoint_captures WHERE tenant = ? AND checkpoint_request_id = ?",
                (tenant, checkpoint_request_id),
            ).fetchone()
        return _decode_contents(row[0]) if row else None

    def checkpoint_capture(self, tenant: str, checkpoint_request_id: str) -> Optional[Dict[str, Any]]:
        """Return the capture receipt for one of a tenant's checkpoint requests, or None."""
        contents = self.checkpoint_capture_contents(tenant, checkpoint_request_id)
        return contents["receipt"] if contents else None

    def record_relay_plan(self, tenant: str, actor: str, plan: Mapping[str, Any]) -> None:
        """Append one offline relay plan (receipt, custody events and policy decision); plans are never edited."""
        row = (
            str(plan["plan_id"]),
            tenant,
            actor,
            plan.get("relay_id"),
            str(plan["status"]),
            json.dumps(plan, sort_keys=True),
            utc_now().isoformat(),
        )
        with self._lock:
            self._conn.execute("INSERT INTO relay_plans VALUES (?, ?, ?, ?, ?, ?, ?)", row)

    def relay_plan(self, tenant: str, plan_id: str) -> Optional[Dict[str, Any]]:
        """Return one of a tenant's relay plans, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT body FROM relay_plans WHERE tenant = ? AND plan_id = ?", (tenant, plan_id)
            ).fetchone()
        return json.loads(row[0]) if row else None
