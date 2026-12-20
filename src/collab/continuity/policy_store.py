"""Append-only store for consent records, grants, confirmations and decision receipts (issue #1380, phase 2).

Records are never edited. A revocation is a separate row that names the record, the
revoking party, the time and the evidence, so earlier decisions stay auditable
(ORIONCORE ``docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md``, "Transitions and validation").
Reading a record applies its revocation time, which ``policy_decision.evaluate`` then
treats as revoked from that moment on.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from dataclasses import asdict, replace
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, Mapping, Optional, Tuple, Union

from .ids import new_object_id, parse_timestamp, require_aware, utc_now
from .policy_decision import AuthorityMode, AuthorizationGrant, Confirmation, ConsentRecord, ContentClass, Operation

logger = logging.getLogger(__name__)

PolicyRecord = Union[ConsentRecord, AuthorizationGrant, Confirmation]
AuditSink = Callable[[Dict[str, Any]], None]

RECORD_ADDED_EVENT = "policy.record_added"
RECORD_REVOKED_EVENT = "policy.record_revoked"
DECISION_RECORDED_EVENT = "policy.decision_recorded"


class RecordKind(str, Enum):
    """The record kinds the store holds."""

    CONSENT = "consent"
    GRANT = "grant"
    CONFIRMATION = "confirmation"


RECORD_TYPES = {
    RecordKind.CONSENT: ConsentRecord,
    RecordKind.GRANT: AuthorizationGrant,
    RecordKind.CONFIRMATION: Confirmation,
}
ID_FIELDS = {RecordKind.CONSENT: "consent_id", RecordKind.GRANT: "grant_id", RecordKind.CONFIRMATION: None}
TIME_FIELDS = frozenset({"issued_at", "expires_at", "valid_from", "valid_until", "revoked_at"})
OPERATION_SET_FIELDS = frozenset({"permitted_operations", "operations"})
CLASS_SET_FIELDS = frozenset({"covered_classes", "excluded_classes"})

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS policy_records ("
    " record_id TEXT PRIMARY KEY, kind TEXT NOT NULL, tenant TEXT NOT NULL,"
    " issued_by TEXT NOT NULL, body TEXT NOT NULL, recorded_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS policy_revocations ("
    " record_id TEXT PRIMARY KEY REFERENCES policy_records(record_id), revoked_by TEXT NOT NULL,"
    " revoked_at TEXT NOT NULL, evidence TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS policy_decisions ("
    " decision_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, actor TEXT NOT NULL,"
    " body TEXT NOT NULL, recorded_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS policy_audit_outbox ("
    " seq INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT NOT NULL, published_at TEXT)",
)


class PolicyStoreError(ValueError):
    """A record is unknown, already revoked, or malformed."""


def _encode_value(name: str, value: Any) -> Any:
    """Return a JSON-safe form of one record field."""
    if name in TIME_FIELDS:
        return None if value is None else require_aware(value, name).isoformat()
    if isinstance(value, frozenset):
        return sorted(v.value for v in value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return list(value)
    return value


FIELD_DECODERS = {
    "authority_mode": AuthorityMode,
    "operation": Operation,
    "prohibited_uses": tuple,
    **{name: lambda v: frozenset(Operation(x) for x in v) for name in OPERATION_SET_FIELDS},
    **{name: lambda v: frozenset(ContentClass(x) for x in v) for name in CLASS_SET_FIELDS},
}


def _decode_value(name: str, value: Any) -> Any:
    """Rebuild one record field from its JSON form."""
    if name in TIME_FIELDS:
        return None if value is None else parse_timestamp(value, name)
    decoder = FIELD_DECODERS.get(name)
    return value if decoder is None else decoder(value)


def encode_record(record: PolicyRecord) -> Dict[str, Any]:
    """Serialize a consent record, grant or confirmation."""
    return {name: _encode_value(name, value) for name, value in asdict(record).items()}


def decode_record(kind: RecordKind, data: Mapping[str, Any]) -> PolicyRecord:
    """Parse a stored record of the given kind."""
    return RECORD_TYPES[kind](**{name: _decode_value(name, value) for name, value in data.items()})


def _event(name: str, tenant: str, actor: str, at: str, **fields: Any) -> Dict[str, Any]:
    """Return an audit event; free text (purpose, evidence) stays in the store, not the event."""
    return {"event": name, "tenant": tenant, "actor": actor, "at": at, **fields}


def decision_summary(body: Mapping[str, Any]) -> Dict[str, Any]:
    """Return the audit fields of a decision receipt: what was decided, on what, and why it was denied."""
    return {
        "operation": body.get("operation"),
        "checkpoint_id": body.get("checkpoint_id"),
        "revision": body.get("revision"),
        "allowed": bool(body.get("allowed")),
        "problem_codes": sorted({p["code"] for p in body.get("problems", [])}),
        "reevaluates": body.get("reevaluates"),
    }


class PolicyStore:
    """SQLite-backed, append-only policy records (database path or ``:memory:``)."""

    def __init__(self, database: str = ":memory:", audit: Optional[AuditSink] = None) -> None:
        """Open the database and create tables; ``audit`` receives each append's event, at least once, in order."""
        self._lock = threading.Lock()
        self._audit = audit
        self._conn = sqlite3.connect(database, check_same_thread=False, isolation_level=None)
        for statement in _SCHEMA:
            self._conn.execute(statement)

    def _append(self, statement: str, params: Tuple[Any, ...], event: Dict[str, Any]) -> None:
        """Insert one row and its audit event in one transaction, then publish pending events.

        The outbox row commits with the record, so an audit event is never lost and never describes a row that
        was rolled back. Publishing happens after commit; a sink failure leaves the event pending for the next
        append or ``publish_pending``. A sink that failed after writing may receive the event again, so events
        carry an ``event_id`` for readers to de-duplicate.
        """
        self._conn.execute("BEGIN")
        try:
            self._conn.execute(statement, params)
            if self._audit is not None:
                outbox_event = {**event, "event_id": new_object_id()}
                self._conn.execute(
                    "INSERT INTO policy_audit_outbox (event) VALUES (?)", (json.dumps(outbox_event, sort_keys=True),)
                )
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")
        self._publish_pending()

    def _publish_pending(self) -> int:
        """Send unpublished outbox events to the sink in order; stop at the first failure. Return how many remain."""
        if self._audit is None:
            return 0
        rows = self._conn.execute(
            "SELECT seq, event FROM policy_audit_outbox WHERE published_at IS NULL ORDER BY seq"
        ).fetchall()
        for index, (seq, event) in enumerate(rows):
            try:
                self._audit(json.loads(event))
            except Exception:  # noqa: BLE001 - the record is committed; the event stays pending
                logger.warning("continuity policy audit publish failed; %d event(s) pending", len(rows) - index)
                return len(rows) - index
            self._conn.execute(
                "UPDATE policy_audit_outbox SET published_at = ? WHERE seq = ?", (utc_now().isoformat(), seq)
            )
        return 0

    def pending_audit_count(self) -> int:
        """Return how many audit events are committed but not yet published (read-only)."""
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) FROM policy_audit_outbox WHERE published_at IS NULL").fetchone()
        return int(row[0])

    def publish_pending(self) -> int:
        """Retry publishing pending audit events; return how many are still pending."""
        with self._lock:
            return self._publish_pending()

    def add(self, kind: RecordKind, tenant: str, issued_by: str, record: PolicyRecord) -> str:
        """Store a record and return its ID (the record's own ID when it has one)."""
        id_field = ID_FIELDS[kind]
        record_id = getattr(record, id_field) if id_field else new_object_id()
        body = json.dumps(encode_record(record), sort_keys=True)
        at = utc_now().isoformat()
        event = _event(RECORD_ADDED_EVENT, tenant, issued_by, at, kind=kind.value, record_id=record_id)
        with self._lock:
            try:
                self._append(
                    "INSERT INTO policy_records VALUES (?, ?, ?, ?, ?, ?)",
                    (record_id, kind.value, tenant, issued_by, body, at),
                    event,
                )
            except sqlite3.IntegrityError as exc:
                raise PolicyStoreError("record ID already used") from exc
        return record_id

    def _row(self, kind: RecordKind, tenant: str, record_id: str) -> Optional[Tuple[str, str]]:
        """Return (issued_by, body) for a tenant's record of this kind, or None."""
        cur = self._conn.execute(
            "SELECT issued_by, body FROM policy_records WHERE record_id = ? AND kind = ? AND tenant = ?",
            (record_id, kind.value, tenant),
        )
        return cur.fetchone()

    def get(self, kind: RecordKind, tenant: str, record_id: str) -> Optional[Tuple[str, PolicyRecord]]:
        """Return (issued_by, record) with any revocation applied, or None for an unknown record."""
        with self._lock:
            row = self._row(kind, tenant, record_id)
            revoked = self._conn.execute(
                "SELECT revoked_at FROM policy_revocations WHERE record_id = ?", (record_id,)
            ).fetchone()
        if row is None:
            return None
        record = decode_record(kind, json.loads(row[1]))
        if revoked and kind is not RecordKind.CONFIRMATION:
            record = replace(record, revoked_at=parse_timestamp(revoked[0], "revoked_at"))
        if revoked and kind is RecordKind.CONFIRMATION:
            record = replace(record, expires_at=min(record.expires_at, parse_timestamp(revoked[0], "revoked_at")))
        return row[0], record

    def revoke(self, kind: RecordKind, tenant: str, record_id: str, revoked_by: str, evidence: str) -> datetime:
        """Append a revocation; the original record is kept."""
        at = utc_now()
        with self._lock:
            if self._row(kind, tenant, record_id) is None:
                raise PolicyStoreError("unknown record")
            event = _event(
                RECORD_REVOKED_EVENT, tenant, revoked_by, at.isoformat(), kind=kind.value, record_id=record_id
            )
            try:
                self._append(
                    "INSERT INTO policy_revocations VALUES (?, ?, ?, ?)",
                    (record_id, revoked_by, at.isoformat(), evidence),
                    event,
                )
            except sqlite3.IntegrityError as exc:
                raise PolicyStoreError("record already revoked") from exc
        return at

    def record_decision(self, tenant: str, actor: str, body: Mapping[str, Any]) -> str:
        """Append a decision receipt and return its ID."""
        decision_id = new_object_id()
        at = utc_now().isoformat()
        event = _event(DECISION_RECORDED_EVENT, tenant, actor, at, decision_id=decision_id, **decision_summary(body))
        with self._lock:
            self._append(
                "INSERT INTO policy_decisions VALUES (?, ?, ?, ?, ?)",
                (decision_id, tenant, actor, json.dumps(body, sort_keys=True), at),
                event,
            )
        return decision_id

    def decision(self, tenant: str, decision_id: str) -> Optional[Dict[str, Any]]:
        """Return a tenant's stored decision receipt, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT body FROM policy_decisions WHERE decision_id = ? AND tenant = ?", (decision_id, tenant)
            ).fetchone()
        return None if row is None else json.loads(row[0])
