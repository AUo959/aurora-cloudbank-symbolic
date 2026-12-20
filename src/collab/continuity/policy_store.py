"""Append-only store for consent records, grants, confirmations and decision receipts (issue #1380, phase 2).

Records are never edited. A revocation is a separate row that names the record, the
revoking party, the time and the evidence, so earlier decisions stay auditable
(ORIONCORE ``docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md``, "Transitions and validation").
Reading a record applies its revocation time, which ``policy_decision.evaluate`` then
treats as revoked from that moment on.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import asdict, replace
from datetime import datetime
from enum import Enum
from typing import Any, Dict, Mapping, Optional, Tuple, Union

from .ids import new_object_id, parse_timestamp, require_aware, utc_now
from .policy_decision import AuthorityMode, AuthorizationGrant, Confirmation, ConsentRecord, ContentClass, Operation

PolicyRecord = Union[ConsentRecord, AuthorizationGrant, Confirmation]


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


class PolicyStore:
    """SQLite-backed, append-only policy records (database path or ``:memory:``)."""

    def __init__(self, database: str = ":memory:") -> None:
        """Open the database and create tables."""
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(database, check_same_thread=False, isolation_level=None)
        for statement in _SCHEMA:
            self._conn.execute(statement)

    def add(self, kind: RecordKind, tenant: str, issued_by: str, record: PolicyRecord) -> str:
        """Store a record and return its ID (the record's own ID when it has one)."""
        id_field = ID_FIELDS[kind]
        record_id = getattr(record, id_field) if id_field else new_object_id()
        body = json.dumps(encode_record(record), sort_keys=True)
        with self._lock:
            try:
                self._conn.execute(
                    "INSERT INTO policy_records VALUES (?, ?, ?, ?, ?, ?)",
                    (record_id, kind.value, tenant, issued_by, body, utc_now().isoformat()),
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
            try:
                self._conn.execute(
                    "INSERT INTO policy_revocations VALUES (?, ?, ?, ?)",
                    (record_id, revoked_by, at.isoformat(), evidence),
                )
            except sqlite3.IntegrityError as exc:
                raise PolicyStoreError("record already revoked") from exc
        return at

    def record_decision(self, tenant: str, actor: str, body: Mapping[str, Any]) -> str:
        """Append a decision receipt and return its ID."""
        decision_id = new_object_id()
        with self._lock:
            self._conn.execute(
                "INSERT INTO policy_decisions VALUES (?, ?, ?, ?, ?)",
                (decision_id, tenant, actor, json.dumps(body, sort_keys=True), utc_now().isoformat()),
            )
        return decision_id

    def decision(self, tenant: str, decision_id: str) -> Optional[Dict[str, Any]]:
        """Return a tenant's stored decision receipt, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT body FROM policy_decisions WHERE decision_id = ? AND tenant = ?", (decision_id, tenant)
            ).fetchone()
        return None if row is None else json.loads(row[0])
