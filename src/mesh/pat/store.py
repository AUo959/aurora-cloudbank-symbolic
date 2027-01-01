"""The record of terminal state, messages, deliveries, comms controls and audit."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from ..database import Database, Transaction, open_database
from .models import ALLOWED_FROM, ControlKind, DeliveryState, Message

SCHEMA = """
CREATE TABLE IF NOT EXISTS terminal_state (
    terminal_id TEXT PRIMARY KEY,
    availability TEXT,
    active_line TEXT,
    preferences_json TEXT
);
CREATE TABLE IF NOT EXISTS pat_private_groups (
    channel TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    creator_terminal TEXT NOT NULL,
    UNIQUE (creator_terminal, name)
);
CREATE TABLE IF NOT EXISTS pat_private_group_members (
    channel TEXT NOT NULL REFERENCES pat_private_groups(channel),
    terminal_id TEXT NOT NULL,
    PRIMARY KEY (channel, terminal_id)
);
CREATE INDEX IF NOT EXISTS idx_pat_private_groups_terminal
    ON pat_private_group_members(terminal_id, channel);
CREATE TABLE IF NOT EXISTS pat_messages (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT NOT NULL UNIQUE,
    request_id TEXT NOT NULL,
    sender_terminal TEXT NOT NULL,
    channel TEXT NOT NULL,
    body_json TEXT NOT NULL,
    UNIQUE (sender_terminal, request_id)
);
CREATE INDEX IF NOT EXISTS idx_pat_messages_channel ON pat_messages(channel, seq);
CREATE TABLE IF NOT EXISTS pat_deliveries (
    message_id TEXT NOT NULL,
    recipient_terminal TEXT NOT NULL,
    state TEXT NOT NULL,
    reason TEXT NOT NULL,
    ping TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    queued_at TEXT NOT NULL,
    delivered_at TEXT,
    acknowledged_at TEXT,
    deferred_at TEXT,
    responded_at TEXT,
    expired_at TEXT,
    failed_at TEXT,
    reply_id TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (message_id, recipient_terminal)
);
CREATE INDEX IF NOT EXISTS idx_pat_deliveries_recipient ON pat_deliveries(recipient_terminal, state);
CREATE VIEW IF NOT EXISTS pat_traffic AS
    SELECT d.*, m.seq, m.body_json FROM pat_deliveries d JOIN pat_messages m ON m.message_id = d.message_id;
CREATE TABLE IF NOT EXISTS pat_controls (
    control_id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    opened_by TEXT NOT NULL,
    reason TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    closed_by TEXT,
    resolution TEXT,
    closed_at TEXT
);
CREATE TABLE IF NOT EXISTS pat_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    object_id TEXT NOT NULL,
    detail_json TEXT NOT NULL
);
"""

ADVANCE = """
UPDATE pat_deliveries SET
    state = :state,
    reason = :reason,
    reply_id = CASE WHEN :reply_id = '' THEN reply_id ELSE :reply_id END,
    delivered_at = CASE WHEN :state = 'delivered' THEN :at ELSE delivered_at END,
    acknowledged_at = CASE WHEN :state = 'acknowledged' THEN :at ELSE acknowledged_at END,
    deferred_at = CASE WHEN :state = 'deferred' THEN :at ELSE deferred_at END,
    responded_at = CASE WHEN :state = 'responded' THEN :at ELSE responded_at END,
    failed_at = CASE WHEN :state = 'failed' THEN :at ELSE failed_at END
WHERE message_id = :message_id AND recipient_terminal = :terminal_id AND state IN (:from_1, :from_2, :from_3)
"""


def utcnow() -> str:
    """Return an ISO-8601 UTC timestamp."""
    return datetime.now(timezone.utc).isoformat()


def _delivery(row: Dict[str, Any]) -> Dict[str, Any]:
    record = dict(row)
    body = json.loads(record.pop("body_json"))
    return {"message": body, "delivery": record}


def _rows_in(transaction: Transaction) -> Callable[..., List[Dict[str, Any]]]:
    return lambda sql, args: [dict(row) for row in transaction.execute(sql, args).fetchall()]


def _open_controls(source: Callable[..., List[Dict[str, Any]]], kind: Optional[ControlKind]) -> List[Dict[str, Any]]:
    wanted = kind.value if kind else ""
    return source(
        "SELECT * FROM pat_controls WHERE closed_at IS NULL AND (? = '' OR kind = ?) ORDER BY control_id",
        (wanted, wanted),
    )


class PatStore:
    """Every write is one transaction, so a failed send leaves nothing half recorded."""

    def __init__(self, db_path: Path) -> None:
        """Open the database, creating its tables on first use."""
        self._db: Database = open_database(db_path)
        self._db.create(SCHEMA)

    def close(self) -> None:
        """Close the database connection."""
        self._db.close()

    def _all(self, sql: str, args: Iterable[Any] = ()) -> List[Dict[str, Any]]:
        return self._db.read(sql, tuple(args))

    # Terminal state

    def terminal_state(self, terminal_id: str) -> Dict[str, Any]:
        """Return the saved state, or an empty dict for an untouched terminal."""
        rows = self._all("SELECT * FROM terminal_state WHERE terminal_id = ?", (terminal_id,))
        return rows[0] if rows else {}

    def availabilities(self) -> Dict[str, str]:
        """Return every availability an owner has set."""
        rows = self._all("SELECT terminal_id, availability FROM terminal_state WHERE availability IS NOT NULL")
        return {row["terminal_id"]: row["availability"] for row in rows}

    def preferences(self) -> Dict[str, Dict[str, Any]]:
        """Return every saved preference set by terminal."""
        rows = self._all("SELECT terminal_id, preferences_json FROM terminal_state WHERE preferences_json IS NOT NULL")
        return {row["terminal_id"]: json.loads(row["preferences_json"]) for row in rows}

    def set_availability(self, terminal_id: str, availability: str) -> None:
        """Save the owner's availability."""
        self._upsert_state(
            "INSERT INTO terminal_state (terminal_id, availability) VALUES (?, ?) "
            "ON CONFLICT(terminal_id) DO UPDATE SET availability = excluded.availability",
            (terminal_id, availability),
        )

    def set_active_line(self, terminal_id: str, target: str) -> None:
        """Remember who unaddressed text goes to."""
        self._upsert_state(
            "INSERT INTO terminal_state (terminal_id, active_line) VALUES (?, ?) "
            "ON CONFLICT(terminal_id) DO UPDATE SET active_line = excluded.active_line",
            (terminal_id, target),
        )

    def set_preferences(self, terminal_id: str, preferences: Dict[str, Any]) -> None:
        """Save the owner's terminal design."""
        self._upsert_state(
            "INSERT INTO terminal_state (terminal_id, preferences_json) VALUES (?, ?) "
            "ON CONFLICT(terminal_id) DO UPDATE SET preferences_json = excluded.preferences_json",
            (terminal_id, json.dumps(preferences, sort_keys=True)),
        )

    def _upsert_state(self, sql: str, args: tuple) -> None:
        with self._db.write() as transaction:
            transaction.execute(sql, args)

    # Private groups

    def create_private_group(
        self, channel: str, name: str, creator: str, members: List[str]
    ) -> Dict[str, Any]:
        """Create a fixed roster atomically, or return the creator's existing group with that name."""
        with self._db.write() as transaction:
            created = transaction.execute(
                "INSERT INTO pat_private_groups (channel, name, creator_terminal) VALUES (?, ?, ?) "
                "ON CONFLICT (creator_terminal, name) DO NOTHING",
                (channel, name, creator),
            ).rowcount
            if created:
                for terminal_id in members:
                    transaction.execute(
                        "INSERT INTO pat_private_group_members (channel, terminal_id) VALUES (?, ?)",
                        (channel, terminal_id),
                    )
            rows = _rows_in(transaction)
            [group] = rows(
                "SELECT channel, name FROM pat_private_groups WHERE creator_terminal = ? AND name = ?",
                (creator, name),
            )
            roster = rows(
                "SELECT terminal_id FROM pat_private_group_members WHERE channel = ? ORDER BY terminal_id",
                (group["channel"],),
            )
        return {**group, "members": [item["terminal_id"] for item in roster]}

    def private_groups_for(self, terminal_id: str) -> List[Dict[str, Any]]:
        """List private groups only for a member, with their rosters."""
        rows = self._all(
            "SELECT g.channel, g.name, roster.terminal_id FROM pat_private_group_members own "
            "JOIN pat_private_groups g ON g.channel = own.channel "
            "JOIN pat_private_group_members roster ON roster.channel = g.channel "
            "WHERE own.terminal_id = ? ORDER BY g.name, g.channel, roster.terminal_id",
            (terminal_id,),
        )
        groups: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            channel = row["channel"]
            group = groups.setdefault(channel, {"channel": channel, "name": row["name"], "members": []})
            group["members"].append(row["terminal_id"])
        return list(groups.values())

    def private_group_members(self, channel: str, terminal_id: str) -> List[str]:
        """Return the fixed roster only to a member of this channel."""
        rows = self._all(
            "SELECT roster.terminal_id FROM pat_private_group_members own "
            "JOIN pat_private_group_members roster ON roster.channel = own.channel "
            "WHERE own.channel = ? AND own.terminal_id = ? ORDER BY roster.terminal_id",
            (channel, terminal_id),
        )
        return [row["terminal_id"] for row in rows]

    # Messages and deliveries

    def add_message(self, message: Message, deliveries: Iterable[Dict[str, str]]) -> bool:
        """Store a message and its deliveries. Return false when the request id was already used."""
        with self._db.write() as transaction:
            cursor = transaction.execute(
                "INSERT INTO pat_messages (message_id, request_id, sender_terminal, channel, body_json) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                (
                    message.message_id,
                    message.request_id,
                    message.sender_terminal,
                    message.channel,
                    json.dumps(message.to_dict(), sort_keys=True),
                ),
            )
            if cursor.rowcount == 0:
                return False
            for item in deliveries:
                transaction.execute(
                    "INSERT INTO pat_deliveries (message_id, recipient_terminal, state, reason, ping, expires_at, "
                    "queued_at) VALUES (?, ?, 'queued', ?, ?, ?, ?)",
                    (message.message_id, item["terminal_id"], item["reason"], item["ping"], message.expires_at,
                     message.created_at),
                )
        return True

    def message(self, message_id: str) -> Optional[Dict[str, Any]]:
        """Return a message by id."""
        rows = self._all("SELECT body_json FROM pat_messages WHERE message_id = ?", (message_id,))
        return json.loads(rows[0]["body_json"]) if rows else None

    def message_for_request(self, terminal_id: str, request_id: str) -> Optional[Dict[str, Any]]:
        """Return the message a terminal already sent under this request id."""
        rows = self._all(
            "SELECT body_json FROM pat_messages WHERE sender_terminal = ? AND request_id = ?",
            (terminal_id, request_id),
        )
        return json.loads(rows[0]["body_json"]) if rows else None

    def deliveries_of(self, message_id: str) -> List[Dict[str, Any]]:
        """Return each recipient's delivery record for a message."""
        rows = self._all(
            "SELECT * FROM pat_deliveries WHERE message_id = ? ORDER BY recipient_terminal", (message_id,)
        )
        return rows

    def advance(
        self, message_id: str, terminal_id: str, state: DeliveryState, reason: str = "", reply_id: str = ""
    ) -> bool:
        """Move one delivery to `state` when its current state allows it."""
        first, second, third = ([item.value for item in ALLOWED_FROM[state]] + ["", ""])[:3]
        values = {
            "state": state.value,
            "reason": reason,
            "reply_id": reply_id,
            "at": utcnow(),
            "message_id": message_id,
            "terminal_id": terminal_id,
            "from_1": first,
            "from_2": second,
            "from_3": third,
        }
        with self._db.write() as transaction:
            return transaction.execute(ADVANCE, values).rowcount == 1

    def set_hold_reason(self, message_id: str, terminal_id: str, reason: str) -> None:
        """Update why a queued delivery is still waiting."""
        with self._db.write() as transaction:
            transaction.execute(
                "UPDATE pat_deliveries SET reason = ? WHERE message_id = ? AND recipient_terminal = ? "
                "AND state = 'queued'",
                (reason, message_id, terminal_id),
            )

    def queued(self) -> List[Dict[str, Any]]:
        """Return every delivery still waiting, oldest first."""
        return [_delivery(row) for row in self._all("SELECT * FROM pat_traffic WHERE state = 'queued' ORDER BY seq")]

    def expire_due(self, now: str) -> int:
        """Expire deliveries whose time ran out before anyone acknowledged them."""
        with self._db.write() as transaction:
            cursor = transaction.execute(
                "UPDATE pat_deliveries SET state = 'expired', expired_at = ?, reason = 'no answer before expiry' "
                "WHERE expires_at != '' AND expires_at <= ? AND state IN ('queued', 'delivered')",
                (now, now),
            )
            return cursor.rowcount

    def inbox(self, terminal_id: str, after: int = 0, limit: int = 100) -> List[Dict[str, Any]]:
        """Return traffic that reached the terminal, newest first. Held messages are not shown."""
        rows = self._all(
            "SELECT * FROM pat_traffic WHERE recipient_terminal = ? AND delivered_at IS NOT NULL AND seq > ? "
            "ORDER BY seq DESC LIMIT ?",
            (terminal_id, after, limit),
        )
        return [_delivery(row) for row in rows]

    def unanswered(self, terminal_id: str, limit: int) -> List[Dict[str, Any]]:
        """Return delivered or deferred traffic the owner has not dealt with, newest first."""
        rows = self._all(
            "SELECT * FROM pat_traffic WHERE recipient_terminal = ? AND state IN ('delivered', 'deferred') "
            "ORDER BY seq DESC LIMIT ?",
            (terminal_id, limit),
        )
        return [_delivery(row) for row in rows]

    def outbox(self, terminal_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Return the messages the terminal sent, newest first."""
        rows = self._all(
            "SELECT body_json FROM pat_messages WHERE sender_terminal = ? ORDER BY seq DESC LIMIT ?",
            (terminal_id, limit),
        )
        return [json.loads(row["body_json"]) for row in rows]

    def channel_messages(self, channel: str, reader: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Return a group channel's messages that reached the reader or that they sent, oldest first."""
        rows = self._all(
            "SELECT body_json FROM (SELECT m.seq, m.body_json FROM pat_messages m WHERE m.channel = ? "
            "AND (m.sender_terminal = ? OR EXISTS (SELECT 1 FROM pat_deliveries d WHERE d.message_id = m.message_id "
            "AND d.recipient_terminal = ? AND d.delivered_at IS NOT NULL)) ORDER BY m.seq DESC LIMIT ?) AS latest "
            "ORDER BY seq",
            (channel, reader, reader, limit),
        )
        return [json.loads(row["body_json"]) for row in rows]

    def conversation(self, first: str, second: str, limit: int = 12) -> List[Dict[str, Any]]:
        """Return the direct messages between two terminals, oldest first. Undelivered ones are left out."""
        rows = self._all(
            "SELECT body_json FROM (SELECT m.seq, m.body_json FROM pat_messages m "
            "JOIN pat_deliveries d ON d.message_id = m.message_id WHERE m.channel = '' "
            "AND d.delivered_at IS NOT NULL "
            "AND ((m.sender_terminal = ? AND d.recipient_terminal = ?) "
            "OR (m.sender_terminal = ? AND d.recipient_terminal = ?)) ORDER BY m.seq DESC LIMIT ?) AS latest "
            "ORDER BY seq",
            (first, second, second, first, limit),
        )
        return [json.loads(row["body_json"]) for row in rows]

    def counterparts(self, terminal_id: str) -> List[str]:
        """Return who the terminal has a direct line with, most recent first."""
        rows = self._all(
            "SELECT other, MAX(seq) AS latest FROM ("
            "SELECT d.recipient_terminal AS other, m.seq FROM pat_messages m JOIN pat_deliveries d "
            "ON d.message_id = m.message_id WHERE m.channel = '' AND m.sender_terminal = ? "
            "UNION ALL SELECT m.sender_terminal, m.seq FROM pat_messages m JOIN pat_deliveries d "
            "ON d.message_id = m.message_id WHERE m.channel = '' AND d.recipient_terminal = ? "
            "AND d.delivered_at IS NOT NULL) AS lines GROUP BY other ORDER BY latest DESC",
            (terminal_id, terminal_id),
        )
        return [row["other"] for row in rows]

    def state_counts(self, sender: str = "", recipient: str = "", *, include_private: bool = True) -> Dict[str, int]:
        """Count deliveries by state, for one sender, one recipient, or the whole mesh."""
        rows = self._all(
            "SELECT d.state, COUNT(*) AS total FROM pat_deliveries d JOIN pat_messages m "
            "ON m.message_id = d.message_id WHERE (? = '' OR m.sender_terminal = ?) "
            "AND (? = '' OR d.recipient_terminal = ?) "
            "AND (? OR NOT EXISTS (SELECT 1 FROM pat_private_groups g WHERE g.channel = m.channel)) GROUP BY d.state",
            (sender, sender, recipient, recipient, include_private),
        )
        return {row["state"]: row["total"] for row in rows}

    # Controls and audit

    def open_control(self, kind: ControlKind, actor: str, reason: str) -> Dict[str, Any]:
        """Open a cutoff or an arbitration. A cutoff that is already open is returned unchanged."""
        with self._db.write() as transaction:
            if kind is ControlKind.CUTOFF:
                active = _open_controls(_rows_in(transaction), kind)
                if active:
                    return active[0]
            rows = transaction.execute(
                "INSERT INTO pat_controls (kind, opened_by, reason, opened_at) VALUES (?, ?, ?, ?) RETURNING *",
                (kind.value, actor, reason, utcnow()),
            ).fetchall()
            return dict(rows[0])

    def close_control(self, control_id: int, actor: str, resolution: str) -> bool:
        """Close an open control. Return false when it was not open."""
        with self._db.write() as transaction:
            cursor = transaction.execute(
                "UPDATE pat_controls SET closed_by = ?, resolution = ?, closed_at = ? "
                "WHERE control_id = ? AND closed_at IS NULL",
                (actor, resolution, utcnow(), control_id),
            )
            return cursor.rowcount == 1

    def active_controls(self, kind: Optional[ControlKind] = None) -> List[Dict[str, Any]]:
        """Return open controls, oldest first."""
        return _open_controls(self._all, kind)

    def audit(self, actor: str, action: str, object_id: str, **detail: Any) -> None:
        """Append an audit record. Message text never goes in here."""
        with self._db.write() as transaction:
            transaction.execute(
                "INSERT INTO pat_audit (at, actor, action, object_id, detail_json) VALUES (?, ?, ?, ?, ?)",
                (utcnow(), actor, action, object_id, json.dumps(detail, sort_keys=True)),
            )

    def audit_records(self, limit: int = 100, *, terminal_id: str = "") -> List[Dict[str, Any]]:
        """Return the newest audit records first."""
        rows = self._all(
            "SELECT a.* FROM pat_audit a WHERE NOT EXISTS ("
            "SELECT 1 FROM pat_messages m JOIN pat_private_groups g ON g.channel = m.channel "
            "WHERE m.message_id = a.object_id AND NOT EXISTS ("
            "SELECT 1 FROM pat_private_group_members own WHERE own.channel = g.channel AND own.terminal_id = ?"
            ")) ORDER BY a.audit_id DESC LIMIT ?",
            (terminal_id, limit),
        )
        return [{**row, "detail": json.loads(row["detail_json"])} for row in rows]
