"""Continuity object identity and namespace-scoped alias registry (issue #1368, phase 1).

Identity is a software-generated UUIDv7 that never depends on a title or alias.
Aliases are optional, namespace-scoped labels with preserved rename history.
An alias carries no canon status, persistence guarantee, authentication,
integrity, permission, or authority.

Uniqueness is enforced by SQLite constraints inside transactions, so it holds
under concurrent registration attempts. Retired aliases stay reserved in their
namespace, which keeps old-alias resolution unambiguous.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Iterable, List, Optional, Tuple

from .ids import (
    IdentifierError,
    is_object_id,
    new_object_id,
    normalize_alias,
    require_aware,
    require_namespace,
    require_object_id,
    utc_now,
)


class ObjectKind(str, Enum):
    """Kinds of continuity object."""

    THREAD = "thread"
    CAPSULE = "capsule"
    RELAY_CAPSULE = "relay_capsule"
    WORKSPACE = "workspace"
    SESSION = "session"
    WORKSTREAM = "workstream"
    ASSET = "asset"


class AliasGeneration(str, Enum):
    """How an alias was produced."""

    PURPOSE_DERIVED = "purpose-derived"
    MANUAL = "manual"
    SYMBOLIC = "symbolic"
    TEMPLATE_INSTANCE = "template-instance"
    MIGRATED = "migrated"


class RegistryError(ValueError):
    """Base error for registry validation failures."""


class AliasConflictError(RegistryError):
    """Raised when an alias is already registered or reserved in a namespace."""


class NotFoundError(RegistryError):
    """Raised when an object or alias is not visible in the given namespace."""


@dataclass(frozen=True)
class ContinuityObject:
    """An immutable continuity object identity."""

    object_id: str
    object_kind: ObjectKind
    namespace: str
    title: str
    created_at: datetime
    parent_id: Optional[str] = None
    related_ids: Tuple[str, ...] = ()
    legacy_capsule_id: Optional[str] = None

    def to_dict(self) -> dict:
        """Serialize to a JSON-ready mapping."""
        return {
            "object_id": self.object_id,
            "object_kind": self.object_kind.value,
            "namespace": self.namespace,
            "title": self.title,
            "created_at": self.created_at.isoformat(),
            "parent_id": self.parent_id,
            "related_ids": list(self.related_ids),
            "legacy_capsule_id": self.legacy_capsule_id,
        }


@dataclass(frozen=True)
class AliasRecord:
    """One alias assignment; retired records remain as history."""

    alias_id: str
    object_id: str
    namespace: str
    alias: str
    display_alias: str
    title: str
    generation_method: AliasGeneration
    created_at: datetime
    active: bool
    retired_at: Optional[datetime] = None
    previous_aliases: Tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        """Serialize to a JSON-ready mapping."""
        return {
            "alias_id": self.alias_id,
            "object_id": self.object_id,
            "namespace": self.namespace,
            "alias": self.alias,
            "display_alias": self.display_alias,
            "title": self.title,
            "generation_method": self.generation_method.value,
            "created_at": self.created_at.isoformat(),
            "active": self.active,
            "retired_at": self.retired_at.isoformat() if self.retired_at else None,
            "previous_aliases": list(self.previous_aliases),
        }


@dataclass(frozen=True)
class AliasResolution:
    """Result of resolving an alias: which object, and whether via a retired alias."""

    object_id: str
    record: AliasRecord
    current: AliasRecord
    via_previous_alias: bool


_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS continuity_objects ("
    " object_id TEXT PRIMARY KEY, namespace TEXT NOT NULL, object_kind TEXT NOT NULL,"
    " title TEXT NOT NULL, created_at TEXT NOT NULL, parent_id TEXT, related_ids TEXT NOT NULL,"
    " legacy_capsule_id TEXT, UNIQUE (namespace, legacy_capsule_id))",
    "CREATE TABLE IF NOT EXISTS continuity_aliases ("
    " alias_id TEXT PRIMARY KEY, object_id TEXT NOT NULL REFERENCES continuity_objects(object_id),"
    " namespace TEXT NOT NULL, alias TEXT NOT NULL, display_alias TEXT NOT NULL, title TEXT NOT NULL,"
    " generation_method TEXT NOT NULL, created_at TEXT NOT NULL, active INTEGER NOT NULL,"
    " retired_at TEXT, previous_aliases TEXT NOT NULL, UNIQUE (namespace, alias))",
    "CREATE UNIQUE INDEX IF NOT EXISTS continuity_one_active_alias"
    " ON continuity_aliases (object_id) WHERE active = 1",
)


def _row_to_object(row: tuple) -> ContinuityObject:
    """Build a ContinuityObject from a database row."""
    return ContinuityObject(
        object_id=row[0],
        namespace=row[1],
        object_kind=ObjectKind(row[2]),
        title=row[3],
        created_at=datetime.fromisoformat(row[4]),
        parent_id=row[5],
        related_ids=tuple(json.loads(row[6])),
        legacy_capsule_id=row[7],
    )


def _row_to_alias(row: tuple) -> AliasRecord:
    """Build an AliasRecord from a database row."""
    return AliasRecord(
        alias_id=row[0],
        object_id=row[1],
        namespace=row[2],
        alias=row[3],
        display_alias=row[4],
        title=row[5],
        generation_method=AliasGeneration(row[6]),
        created_at=datetime.fromisoformat(row[7]),
        active=bool(row[8]),
        retired_at=datetime.fromisoformat(row[9]) if row[9] else None,
        previous_aliases=tuple(json.loads(row[10])),
    )


class ContinuityIdentityRegistry:
    """Transactional registry of continuity objects and their aliases.

    Every lookup is scoped to a namespace; an object or alias in another
    namespace is reported as not found, never resolved.
    """

    def __init__(self, database: str = ":memory:") -> None:
        """Open (or create) the registry database; ':memory:' keeps it in process."""
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(database, check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA foreign_keys = ON")
        for statement in _SCHEMA:
            self._conn.execute(statement)

    def close(self) -> None:
        """Close the database connection."""
        with self._lock:
            self._conn.close()

    def read_lock(self) -> threading.RLock:
        """Return the registry lock, for read-consistent checkpoints spanning several queries."""
        return self._lock

    def _transaction(self):
        """Return a context manager that runs one IMMEDIATE transaction under the lock."""
        return _Transaction(self._conn, self._lock)

    # -- objects -----------------------------------------------------------------

    def create_object(
        self,
        namespace: str,
        object_kind: ObjectKind,
        title: str,
        parent_id: Optional[str] = None,
        related_ids: Iterable[str] = (),
        legacy_capsule_id: Optional[str] = None,
        created_at: Optional[datetime] = None,
    ) -> ContinuityObject:
        """Create a continuity object with a fresh UUIDv7 identity."""
        require_namespace(namespace)
        kind = ObjectKind(object_kind)
        if not isinstance(title, str) or not title.strip():
            raise RegistryError("title is required")
        related = tuple(require_object_id(r, "related_id") for r in related_ids)
        stamp = require_aware(created_at or utc_now(), "created_at")
        obj = ContinuityObject(
            object_id=new_object_id(),
            object_kind=kind,
            namespace=namespace,
            title=title.strip(),
            created_at=stamp,
            parent_id=parent_id,
            related_ids=related,
            legacy_capsule_id=legacy_capsule_id,
        )
        with self._transaction() as cur:
            self._check_parent(cur, namespace, parent_id)
            self._insert_object(cur, obj)
        return obj

    def _check_parent(self, cur: sqlite3.Cursor, namespace: str, parent_id: Optional[str]) -> None:
        """Reject a parent that is malformed or not in the namespace."""
        if parent_id is None:
            return
        require_object_id(parent_id, "parent_id")
        row = cur.execute(
            "SELECT 1 FROM continuity_objects WHERE object_id = ? AND namespace = ?", (parent_id, namespace)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"parent {parent_id} not found in namespace {namespace}")

    @staticmethod
    def _insert_object(cur: sqlite3.Cursor, obj: ContinuityObject) -> None:
        """Insert an object row, mapping a duplicate legacy capsule ID to RegistryError."""
        try:
            cur.execute(
                "INSERT INTO continuity_objects VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    obj.object_id,
                    obj.namespace,
                    obj.object_kind.value,
                    obj.title,
                    obj.created_at.isoformat(),
                    obj.parent_id,
                    json.dumps(list(obj.related_ids)),
                    obj.legacy_capsule_id,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise RegistryError(f"legacy capsule id already mapped: {obj.legacy_capsule_id}") from exc

    def get_object(self, namespace: str, object_id: str) -> ContinuityObject:
        """Return an object visible in the namespace."""
        require_namespace(namespace)
        require_object_id(object_id)
        with self._lock:
            row = self._conn.execute(
                "SELECT object_id, namespace, object_kind, title, created_at, parent_id, related_ids, legacy_capsule_id"
                " FROM continuity_objects"
                " WHERE object_id = ? AND namespace = ?",
                (object_id, namespace),
            ).fetchone()
        if row is None:
            raise NotFoundError(f"object {object_id} not found in namespace {namespace}")
        return _row_to_object(row)

    def object_for_capsule(self, namespace: str, capsule_id: str) -> ContinuityObject:
        """Return the object that adopted a legacy capsule ID."""
        require_namespace(namespace)
        with self._lock:
            row = self._conn.execute(
                "SELECT object_id, namespace, object_kind, title, created_at, parent_id, related_ids, legacy_capsule_id"
                " FROM continuity_objects"
                " WHERE namespace = ? AND legacy_capsule_id = ?",
                (namespace, capsule_id),
            ).fetchone()
        if row is None:
            raise NotFoundError(f"capsule {capsule_id} has no continuity object in {namespace}")
        return _row_to_object(row)

    def adopt_capsule(self, namespace: str, capsule_id: str, title: str) -> ContinuityObject:
        """Return the object for a legacy capsule ID, creating one if needed; capsule_id is kept as-is."""
        try:
            return self.object_for_capsule(namespace, capsule_id)
        except NotFoundError:
            return self.create_object(namespace, ObjectKind.CAPSULE, title, legacy_capsule_id=capsule_id)

    def ancestors(self, namespace: str, object_id: str) -> List[str]:
        """Return parent IDs from nearest to root."""
        chain: List[str] = []
        current = self.get_object(namespace, object_id).parent_id
        while current is not None:
            if current in chain or current == object_id:
                raise RegistryError(f"cyclic parent chain at {current}")
            chain.append(current)
            current = self.get_object(namespace, current).parent_id
        return chain

    # -- aliases -----------------------------------------------------------------

    def register_alias(
        self,
        namespace: str,
        object_id: str,
        display_alias: str,
        title: str,
        generation_method: AliasGeneration = AliasGeneration.MANUAL,
    ) -> AliasRecord:
        """Assign the object's first active alias; fails if the alias is taken or reserved."""
        self.get_object(namespace, object_id)
        record = self._new_alias(namespace, object_id, display_alias, title, AliasGeneration(generation_method), ())
        with self._transaction() as cur:
            self._insert_alias(cur, record)
        return record

    def rename_alias(
        self, namespace: str, alias: str, new_display_alias: str, title: Optional[str] = None
    ) -> AliasRecord:
        """Retire the active alias and register a new one; the old alias keeps resolving."""
        with self._transaction() as cur:
            old = self._active_alias_row(cur, namespace, normalize_alias(alias))
            history = old.previous_aliases + (old.alias,)
            record = self._new_alias(
                namespace, old.object_id, new_display_alias, title or old.title, old.generation_method, history
            )
            cur.execute(
                "UPDATE continuity_aliases SET active = 0, retired_at = ? WHERE alias_id = ? AND active = 1",
                (record.created_at.isoformat(), old.alias_id),
            )
            self._insert_alias(cur, record)
        return record

    def resolve(self, namespace: str, alias: str) -> AliasResolution:
        """Resolve an alias (current or retired) to its object's identity within the namespace."""
        require_namespace(namespace)
        key = normalize_alias(alias)
        with self._lock:
            row = self._conn.execute(
                "SELECT alias_id, object_id, namespace, alias, display_alias, title, generation_method, created_at,"
                " active, retired_at, previous_aliases FROM continuity_aliases"
                " WHERE namespace = ? AND alias = ?",
                (namespace, key),
            ).fetchone()
            if row is None:
                raise NotFoundError(f"alias {key} not found in namespace {namespace}")
            record = _row_to_alias(row)
            current_row = self._conn.execute(
                "SELECT alias_id, object_id, namespace, alias, display_alias, title, generation_method, created_at,"
                " active, retired_at, previous_aliases FROM continuity_aliases"
                " WHERE object_id = ? AND active = 1",
                (record.object_id,),
            ).fetchone()
        current = _row_to_alias(current_row) if current_row else record
        return AliasResolution(record.object_id, record, current, via_previous_alias=not record.active)

    def alias_history(self, namespace: str, object_id: str) -> List[AliasRecord]:
        """Return every alias the object has held, oldest first."""
        self.get_object(namespace, object_id)
        with self._lock:
            rows = self._conn.execute(
                "SELECT alias_id, object_id, namespace, alias, display_alias, title, generation_method, created_at,"
                " active, retired_at, previous_aliases FROM continuity_aliases"
                " WHERE namespace = ? AND object_id = ? ORDER BY created_at, rowid",
                (namespace, object_id),
            ).fetchall()
        return [_row_to_alias(r) for r in rows]

    def instantiate_from_template(
        self,
        namespace: str,
        template_alias: str,
        object_kind: ObjectKind,
        title: str,
        parent_id: Optional[str] = None,
    ) -> Tuple[ContinuityObject, AliasRecord]:
        """Create an object from a template name with a collision-safe alias derived from its new ID."""
        base = normalize_alias(template_alias)
        obj = self.create_object(namespace, object_kind, title, parent_id=parent_id)
        suffix = obj.object_id.replace("-", "")[-8:]
        instance_alias = f"{base[: 64 - len(suffix) - 1]}-{suffix}"
        record = self.register_alias(namespace, obj.object_id, instance_alias, title, AliasGeneration.TEMPLATE_INSTANCE)
        return obj, record

    def _new_alias(
        self,
        namespace: str,
        object_id: str,
        display_alias: str,
        title: str,
        method: AliasGeneration,
        history: Tuple[str, ...],
    ) -> AliasRecord:
        """Build (without storing) a validated alias record."""
        require_namespace(namespace)
        if is_object_id(normalize_alias(display_alias)):
            raise IdentifierError("an alias may not look like a machine identifier")
        return AliasRecord(
            alias_id=new_object_id(),
            object_id=object_id,
            namespace=namespace,
            alias=normalize_alias(display_alias),
            display_alias=display_alias.strip(),
            title=title.strip() if isinstance(title, str) else "",
            generation_method=method,
            created_at=utc_now(),
            active=True,
            previous_aliases=history,
        )

    def _active_alias_row(self, cur: sqlite3.Cursor, namespace: str, alias: str) -> AliasRecord:
        """Return the active record for alias in namespace, or raise NotFoundError."""
        require_namespace(namespace)
        row = cur.execute(
            "SELECT alias_id, object_id, namespace, alias, display_alias, title, generation_method, created_at,"
            " active, retired_at, previous_aliases FROM continuity_aliases"
            " WHERE namespace = ? AND alias = ? AND active = 1",
            (namespace, alias),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"no active alias {alias} in namespace {namespace}")
        return _row_to_alias(row)

    # -- checkpoint restore ------------------------------------------------------

    def alias_holder(self, namespace: str, alias: str) -> Optional[str]:
        """Return the alias_id holding an alias label (active or retired) in the namespace, if any."""
        require_namespace(namespace)
        with self._lock:
            row = self._conn.execute(
                "SELECT alias_id FROM continuity_aliases WHERE namespace = ? AND alias = ?", (namespace, alias)
            ).fetchone()
        return row[0] if row else None

    def import_records(self, objects: List[ContinuityObject], aliases: List[AliasRecord]) -> None:
        """Insert restored objects and aliases in one transaction; any failure leaves nothing behind."""
        with self._transaction() as cur:
            for obj in objects:
                self._insert_object(cur, obj)
            for record in sorted(aliases, key=lambda a: a.active):
                self._insert_alias_row(cur, record)

    def remove_records(self, object_ids: List[str], alias_ids: List[str]) -> None:
        """Delete rows that a restore added, in one transaction (rollback of that restore only)."""
        with self._transaction() as cur:
            for alias_id in alias_ids:
                cur.execute("DELETE FROM continuity_aliases WHERE alias_id = ?", (alias_id,))
            for object_id in object_ids:
                cur.execute("DELETE FROM continuity_objects WHERE object_id = ?", (object_id,))

    @staticmethod
    def _insert_alias_row(cur: sqlite3.Cursor, record: AliasRecord) -> None:
        """Insert an alias row exactly as recorded, including retired state."""
        try:
            cur.execute(
                "INSERT INTO continuity_aliases VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.alias_id,
                    record.object_id,
                    record.namespace,
                    record.alias,
                    record.display_alias,
                    record.title,
                    record.generation_method.value,
                    record.created_at.isoformat(),
                    1 if record.active else 0,
                    record.retired_at.isoformat() if record.retired_at else None,
                    json.dumps(list(record.previous_aliases)),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise AliasConflictError(f"alias {record.alias} conflicts in {record.namespace}") from exc

    @staticmethod
    def _insert_alias(cur: sqlite3.Cursor, record: AliasRecord) -> None:
        """Insert an alias row, mapping constraint failures to AliasConflictError."""
        try:
            cur.execute(
                "INSERT INTO continuity_aliases VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, NULL, ?)",
                (
                    record.alias_id,
                    record.object_id,
                    record.namespace,
                    record.alias,
                    record.display_alias,
                    record.title,
                    record.generation_method.value,
                    record.created_at.isoformat(),
                    json.dumps(list(record.previous_aliases)),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise AliasConflictError(
                f"alias {record.alias} is taken in {record.namespace}, or the object already has an active alias"
            ) from exc


def object_from_dict(data: dict) -> ContinuityObject:
    """Parse a ContinuityObject.to_dict() mapping (used by checkpoint restore)."""
    return _row_to_object(
        (
            require_object_id(data["object_id"]),
            require_namespace(data["namespace"]),
            data["object_kind"],
            data["title"],
            data["created_at"],
            data.get("parent_id"),
            json.dumps(list(data.get("related_ids") or ())),
            data.get("legacy_capsule_id"),
        )
    )


def alias_from_dict(data: dict) -> AliasRecord:
    """Parse an AliasRecord.to_dict() mapping (used by checkpoint restore)."""
    return _row_to_alias(
        (
            require_object_id(data["alias_id"], "alias_id"),
            require_object_id(data["object_id"]),
            require_namespace(data["namespace"]),
            data["alias"],
            data["display_alias"],
            data["title"],
            data["generation_method"],
            data["created_at"],
            1 if data["active"] else 0,
            data.get("retired_at"),
            json.dumps(list(data.get("previous_aliases") or ())),
        )
    )


class _Transaction:
    """Serialize a write: take the lock, BEGIN IMMEDIATE, commit or roll back."""

    def __init__(self, conn: sqlite3.Connection, lock: threading.RLock) -> None:
        """Hold the connection and lock for one transaction."""
        self._conn = conn
        self._lock = lock

    def __enter__(self) -> sqlite3.Cursor:
        """Begin the transaction."""
        self._lock.acquire()
        try:
            self._conn.execute("BEGIN IMMEDIATE")
        except Exception:
            self._lock.release()
            raise
        return self._conn.cursor()

    def __exit__(self, exc_type, exc, tb) -> None:
        """Commit on success, roll back on error, then release the lock."""
        try:
            self._conn.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self._lock.release()
