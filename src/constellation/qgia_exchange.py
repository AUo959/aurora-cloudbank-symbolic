"""QGIA inter-node exchange adapter for the constellation contract surface (issue #1897).

``docs/architecture/QGIA_L1_NODE_REGISTRATION.md`` defines ``INTER_NODE_EXCHANGE_v1.0``
between the two L1 peer nodes, ``L1_ORION_STATION`` and ``L1_QGIA``. This module
enforces that flow on an exchange envelope (schema
``constellation-contracts/schemas/inter-node-exchange.schema.json``):

1. Axiomera ethics: ``charter`` is ``Picard_Delta_3``; ``purpose``,
   ``ethics_justification`` and ``consent_ref`` are present (XCH-E1xx).
2. Caelion provenance: ``caelion_anchor`` is present and equals the digest of the
   exchange content (XCH-E2xx).
3. Velatrix transparency: ``classification`` is explicit and the payload is plain
   JSON, not an encoded or encrypted blob (XCH-E3xx).
4. RIVERTHREAD_808 delivery: the exchange type is a permitted type, in a permitted
   direction (XCH-E4xx).
5. HALO synchronization: the timestamp is timezone-aware and inside the skew window
   (XCH-E5xx).
6. DLP audit: every exchange, allowed or refused, is written to the append-only
   audit log before a decision is returned; if the write fails the exchange is
   refused (XCH-E601).

Two registration constraints are enforced as well. Symmetric sovereignty: an
exchange is a request; no field may compel the other node, and only the target node
may accept or decline it (XCH-E7xx). L1 mediation (``QGIA_SIM_BRIDGE.md``): both
ends are L1 nodes and nothing is labelled as L2 simulation data or GUMAS tasking
(XCH-E8xx).

The adapter decides and records; it transmits nothing. Error codes name the step
that failed. Payloads are never stored: the audit log keeps their SHA-256 digest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

PROTOCOL = "INTER_NODE_EXCHANGE_v1.0"
CHARTER = "Picard_Delta_3"
ORION_NODE = "L1_ORION_STATION"
QGIA_NODE = "L1_QGIA"
L1_NODES = (ORION_NODE, QGIA_NODE)
DEFAULT_SKEW_SECONDS = 300

# Permitted exchange types and their directions (registration doc, "Permitted Exchange Types").
PERMITTED_EXCHANGES: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "intelligence_product_sharing": ((QGIA_NODE, ORION_NODE),),
    "symbolic_resonance_query": ((ORION_NODE, QGIA_NODE),),
    "personnel_profile_query": ((ORION_NODE, QGIA_NODE), (QGIA_NODE, ORION_NODE)),
    "analytical_resource_tasking": ((ORION_NODE, QGIA_NODE), (QGIA_NODE, ORION_NODE)),
    "crisis_alert_broadcast": ((QGIA_NODE, ORION_NODE),),
    "drift_correction_data": ((ORION_NODE, QGIA_NODE),),
}

_REQUIRED_TEXT = (
    "exchange_id",
    "protocol",
    "source_node",
    "target_node",
    "exchange_type",
    "purpose",
    "ethics_justification",
    "consent_ref",
    "charter",
    "classification",
    "timestamp",
    "caelion_anchor",
)
_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_ANCHOR_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
_COMPEL_FIELDS = ("compel", "mandatory", "override", "compulsory")
_L2_MARKERS = ("gumas_tasking", "l2_tasking", "simulation_tasking", "sim_parameters")
_INSERT_AUDIT = """INSERT INTO exchange_audit
    (exchange_id, kind, source_node, target_node, exchange_type, outcome, body, recorded_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)"""
_INSERT_EXCHANGE_ID = "INSERT INTO exchange_ids (exchange_id, audit_id) VALUES (?, ?)"
_INSERT_RESPONSE = "INSERT INTO exchange_responses (exchange_id, audit_id) VALUES (?, ?)"
_SELECT_ALL = "SELECT audit_id, kind, outcome, body, recorded_at FROM exchange_audit ORDER BY audit_id"
_SELECT_ONE = """SELECT audit_id, kind, outcome, body, recorded_at FROM exchange_audit
    WHERE exchange_id = ? ORDER BY audit_id"""
_ANCHORED_FIELDS = ("exchange_id", "source_node", "target_node", "exchange_type", "classification", "payload")


@dataclass(frozen=True)
class ExchangeFinding:
    """One reason an exchange was refused, with the protocol step it belongs to."""

    code: str
    step: str
    message: str

    def to_dict(self) -> Dict[str, str]:
        """Return the finding as a plain dict."""
        return {"code": self.code, "step": self.step, "message": self.message}


@dataclass(frozen=True)
class ExchangeDecision:
    """The adapter's decision on one exchange envelope."""

    exchange_id: Optional[str]
    allowed: bool
    findings: Tuple[ExchangeFinding, ...] = field(default_factory=tuple)
    audit_id: Optional[int] = None

    @property
    def codes(self) -> List[str]:
        """Return the finding codes in protocol order."""
        return [finding.code for finding in self.findings]

    def to_dict(self) -> Dict[str, Any]:
        """Return the decision as a JSON-ready dict."""
        return {
            "exchange_id": self.exchange_id,
            "allowed": self.allowed,
            "findings": [finding.to_dict() for finding in self.findings],
            "audit_id": self.audit_id,
            "protocol": PROTOCOL,
        }


class ExchangeAuditError(RuntimeError):
    """The audit log could not record an exchange."""


class ExchangeStateError(ValueError):
    """A response does not fit the recorded exchange."""


def _utc_now() -> datetime:
    """Return the current UTC time."""
    return datetime.now(timezone.utc)


def _canonical(value: Any) -> bytes:
    """Serialize a JSON value canonically."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def caelion_anchor_for(envelope: Mapping[str, Any]) -> str:
    """Return the Caelion anchor of an envelope: the SHA-256 of its anchored fields."""
    content = {key: envelope.get(key) for key in _ANCHORED_FIELDS}
    return "sha256:" + hashlib.sha256(_canonical(content)).hexdigest()


def payload_digest(envelope: Mapping[str, Any]) -> str:
    """Return the SHA-256 of the envelope's payload, which is what the audit log keeps."""
    return hashlib.sha256(_canonical(envelope.get("payload"))).hexdigest()


def _text_or_none(value: Any) -> Optional[str]:
    """Return ``value`` when it is a string, else None."""
    return value if isinstance(value, str) else None


class ExchangeAuditLog:
    """Append-only SQLite record of every exchange decision and response."""

    _SCHEMA = (
        "CREATE TABLE IF NOT EXISTS exchange_audit ("
        " audit_id INTEGER PRIMARY KEY AUTOINCREMENT, exchange_id TEXT, kind TEXT NOT NULL,"
        " source_node TEXT, target_node TEXT, exchange_type TEXT, outcome TEXT NOT NULL,"
        " body TEXT NOT NULL, recorded_at TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS exchange_responses (exchange_id TEXT PRIMARY KEY, audit_id INTEGER NOT NULL)",
        "CREATE TABLE IF NOT EXISTS exchange_ids (exchange_id TEXT PRIMARY KEY, audit_id INTEGER NOT NULL)",
    )

    def __init__(self, path: str = ":memory:") -> None:
        """Open (or create) the audit log at ``path``."""
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        with self._lock, self._conn:
            for statement in self._SCHEMA:
                self._conn.execute(statement)

    @staticmethod
    @staticmethod
    def _row(kind: str, outcome: str, body: Mapping[str, Any], when: datetime) -> Tuple[Any, ...]:
        """Return the audit row for one record; indexed columns hold text only, the body holds everything."""
        text = {
            key: _text_or_none(body.get(key)) for key in ("exchange_id", "source_node", "target_node", "exchange_type")
        }
        return (
            text["exchange_id"],
            kind,
            text["source_node"],
            text["target_node"],
            text["exchange_type"],
            outcome,
            json.dumps(body, sort_keys=True),
            when.isoformat(),
        )

    def append(self, kind: str, outcome: str, body: Mapping[str, Any], when: datetime) -> int:
        """Append one record and return its audit id."""
        try:
            with self._lock, self._conn:
                cursor = self._conn.execute(_INSERT_AUDIT, self._row(kind, outcome, body, when))
        except sqlite3.Error as exc:
            raise ExchangeAuditError(str(exc)) from exc
        return int(cursor.lastrowid)

    def append_allowed(self, body: Mapping[str, Any], when: datetime) -> int:
        """Record an allowed evaluation and claim its exchange id, atomically; raise if the id is taken."""
        try:
            with self._lock, self._conn:
                cursor = self._conn.execute(_INSERT_AUDIT, self._row("evaluation", "allowed", body, when))
                self._conn.execute(_INSERT_EXCHANGE_ID, (body["exchange_id"], cursor.lastrowid))
        except sqlite3.IntegrityError as exc:
            raise ExchangeStateError("exchange_id is already used by an allowed exchange") from exc
        except sqlite3.Error as exc:
            raise ExchangeAuditError(str(exc)) from exc
        return int(cursor.lastrowid)

    def append_response(self, outcome: str, body: Mapping[str, Any], when: datetime) -> int:
        """Record the one response an exchange may have, atomically; raise if it already has one."""
        try:
            with self._lock, self._conn:
                cursor = self._conn.execute(_INSERT_AUDIT, self._row("response", outcome, body, when))
                self._conn.execute(_INSERT_RESPONSE, (body["exchange_id"], cursor.lastrowid))
        except sqlite3.IntegrityError as exc:
            raise ExchangeStateError("this exchange already has a response") from exc
        except sqlite3.Error as exc:
            raise ExchangeAuditError(str(exc)) from exc
        return int(cursor.lastrowid)

    def records(self, exchange_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return audit records in order, optionally for one exchange."""
        with self._lock:
            if exchange_id is None:
                rows = self._conn.execute(_SELECT_ALL).fetchall()
            else:
                rows = self._conn.execute(_SELECT_ONE, (exchange_id,)).fetchall()
        return [
            {"audit_id": r[0], "kind": r[1], "outcome": r[2], "body": json.loads(r[3]), "recorded_at": r[4]}
            for r in rows
        ]


def _finding(code: str, step: str, message: str) -> ExchangeFinding:
    """Build a finding."""
    return ExchangeFinding(code=code, step=step, message=message)


def _blank(envelope: Mapping[str, Any], key: str) -> bool:
    """Return True when ``key`` is missing, not a string, or blank."""
    value = envelope.get(key)
    return not isinstance(value, str) or not value.strip()


def _shape(envelope: Mapping[str, Any]) -> List[ExchangeFinding]:
    """Check the envelope's fields before the protocol steps run."""
    findings = [
        _finding("XCH-S001", "envelope", f"{key} must be a non-empty string")
        for key in ("exchange_id", "protocol", "source_node", "target_node", "exchange_type", "timestamp")
        if _blank(envelope, key)
    ]
    if not _blank(envelope, "exchange_id") and not _ID_PATTERN.match(envelope["exchange_id"]):
        findings.append(_finding("XCH-S002", "envelope", "exchange_id must match [A-Za-z0-9._:-]{1,128}"))
    if not _blank(envelope, "protocol") and envelope["protocol"] != PROTOCOL:
        findings.append(_finding("XCH-S003", "envelope", f"protocol must be {PROTOCOL}"))
    if not isinstance(envelope.get("payload"), Mapping):
        findings.append(_finding("XCH-S004", "envelope", "payload must be a JSON object"))
    return findings


def _ethics(envelope: Mapping[str, Any]) -> List[ExchangeFinding]:
    """Step 1, Axiomera: charter, explainable purpose, justification and consent."""
    step = "1_axiomera_ethics"
    findings = []
    if envelope.get("charter") != CHARTER:
        findings.append(_finding("XCH-E101", step, f"charter must be {CHARTER}"))
    if _blank(envelope, "purpose"):
        findings.append(_finding("XCH-E102", step, "exchange purpose must be stated"))
    if _blank(envelope, "ethics_justification"):
        findings.append(_finding("XCH-E103", step, "an Axiomera ethical justification is required"))
    if _blank(envelope, "consent_ref"):
        findings.append(_finding("XCH-E104", step, "a consent reference is required"))
    return findings


def _provenance(envelope: Mapping[str, Any]) -> List[ExchangeFinding]:
    """Step 2, Caelion: the anchor is present and matches the exchange content."""
    step = "2_caelion_provenance"
    anchor = envelope.get("caelion_anchor")
    if not isinstance(anchor, str) or not anchor.strip():
        return [_finding("XCH-E201", step, "a Caelion provenance anchor is required")]
    if not _ANCHOR_PATTERN.match(anchor):
        return [_finding("XCH-E202", step, "caelion_anchor must be sha256:<64 hex>")]
    if anchor != caelion_anchor_for(envelope):
        return [_finding("XCH-E203", step, "caelion_anchor does not match the exchange content")]
    return []


def _transparency(envelope: Mapping[str, Any]) -> List[ExchangeFinding]:
    """Step 3, Velatrix: explicit classification and a plain JSON payload."""
    step = "3_velatrix_transparency"
    findings = []
    if _blank(envelope, "classification"):
        findings.append(_finding("XCH-E301", step, "classification must be explicit"))
    encoding = envelope.get("content_encoding", "identity")
    if encoding != "identity":
        findings.append(_finding("XCH-E302", step, "payload must be plain JSON (content_encoding identity)"))
    return findings


def _delivery(envelope: Mapping[str, Any]) -> List[ExchangeFinding]:
    """Step 4, RIVERTHREAD_808: a permitted exchange type in a permitted direction."""
    step = "4_riverthread_delivery"
    exchange_type = envelope.get("exchange_type")
    directions = PERMITTED_EXCHANGES.get(exchange_type) if isinstance(exchange_type, str) else None
    if directions is None:
        return [_finding("XCH-E401", step, "exchange_type is not a permitted exchange type")]
    if (envelope.get("source_node"), envelope.get("target_node")) not in directions:
        return [_finding("XCH-E402", step, "this exchange type is not permitted in this direction")]
    return []


def _parse_timestamp(value: Any) -> Optional[datetime]:
    """Parse an ISO 8601 timestamp; return None unless it is timezone-aware."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _halo(envelope: Mapping[str, Any], now: datetime, skew: timedelta) -> List[ExchangeFinding]:
    """Step 5, HALO: a timezone-aware timestamp inside the skew window."""
    step = "5_halo_synchronization"
    stamp = _parse_timestamp(envelope.get("timestamp"))
    if stamp is None:
        return [_finding("XCH-E501", step, "timestamp must be ISO 8601 with a timezone")]
    if abs(now - stamp) > skew:
        return [_finding("XCH-E502", step, f"timestamp is outside the {int(skew.total_seconds())}s window")]
    return []


def _sovereignty(envelope: Mapping[str, Any]) -> List[ExchangeFinding]:
    """Symmetric sovereignty: no field compels the other node; the two ends differ."""
    step = "sovereignty"
    findings = [
        _finding("XCH-E701", step, f"{key} is not allowed: exchanges are requests the other node may decline")
        for key in _COMPEL_FIELDS
        if key in envelope
    ]
    if envelope.get("source_node") == envelope.get("target_node"):
        findings.append(_finding("XCH-E702", step, "source_node and target_node must be different nodes"))
    return findings


def _contains_l2_marker(value: Any) -> bool:
    """Return True when any object key, at any depth, labels L2 tasking."""
    if isinstance(value, Mapping):
        return any(str(key).lower() in _L2_MARKERS or _contains_l2_marker(item) for key, item in value.items())
    if isinstance(value, list):
        return any(_contains_l2_marker(item) for item in value)
    return False


def _l1_mediation(envelope: Mapping[str, Any]) -> List[ExchangeFinding]:
    """L1 mediation: both ends are L1 nodes and nothing is L2 simulation data or tasking."""
    step = "l1_mediation"
    findings = []
    for key in ("source_node", "target_node"):
        if envelope.get(key) not in L1_NODES:
            findings.append(_finding("XCH-E801", step, f"{key} must be one of {', '.join(L1_NODES)}"))
    if envelope.get("layer", "L1") != "L1" or _contains_l2_marker(envelope.get("payload")):
        findings.append(_finding("XCH-E802", step, "QGIA output cannot be routed as L2 simulation data or tasking"))
    return findings


def _audit_body(envelope: Mapping[str, Any], findings: Sequence[ExchangeFinding]) -> Dict[str, Any]:
    """Return what the audit log keeps for one evaluation (never the payload itself)."""
    return {
        "exchange_id": envelope.get("exchange_id"),
        "source_node": envelope.get("source_node"),
        "target_node": envelope.get("target_node"),
        "exchange_type": envelope.get("exchange_type"),
        "classification": envelope.get("classification"),
        "consent_ref": envelope.get("consent_ref"),
        "caelion_anchor": envelope.get("caelion_anchor"),
        "payload_sha256": payload_digest(envelope),
        "codes": [finding.code for finding in findings],
    }


class ExchangeAdapter:
    """Evaluate inter-node exchange envelopes and record every decision and response."""

    def __init__(
        self,
        audit: Optional[ExchangeAuditLog] = None,
        clock: Optional[Callable[[], datetime]] = None,
        skew_seconds: int = DEFAULT_SKEW_SECONDS,
    ) -> None:
        """Create an adapter writing to ``audit`` (in-memory when omitted)."""
        self.audit = audit if audit is not None else ExchangeAuditLog()
        self._clock = clock or _utc_now
        self._skew = timedelta(seconds=skew_seconds)

    def _findings(self, envelope: Mapping[str, Any], now: datetime) -> List[ExchangeFinding]:
        """Run the envelope checks and the protocol steps in order."""
        findings = _shape(envelope)
        findings += _ethics(envelope)
        findings += _provenance(envelope)
        findings += _transparency(envelope)
        findings += _delivery(envelope)
        findings += _halo(envelope, now, self._skew)
        findings += _sovereignty(envelope)
        findings += _l1_mediation(envelope)
        return findings

    def evaluate(self, envelope: Mapping[str, Any]) -> ExchangeDecision:
        """Decide one exchange; step 6 records it, and an unrecordable exchange is refused."""
        if not isinstance(envelope, Mapping):
            envelope = {}
        now = self._clock()
        findings = self._findings(envelope, now)
        try:
            if not findings:
                return self._record_allowed(envelope, now)
            audit_id = self.audit.append("evaluation", "refused", _audit_body(envelope, findings), now)
        except ExchangeAuditError as exc:
            failure = _finding("XCH-E601", "6_dlp_audit", f"the exchange could not be recorded: {exc}")
            return ExchangeDecision(envelope.get("exchange_id"), False, tuple(findings) + (failure,))
        return ExchangeDecision(envelope.get("exchange_id"), False, tuple(findings), audit_id)

    def _record_allowed(self, envelope: Mapping[str, Any], now: datetime) -> ExchangeDecision:
        """Record a passing exchange; a reused exchange id is refused (XCH-S005) and recorded as refused."""
        exchange_id = envelope.get("exchange_id")
        try:
            audit_id = self.audit.append_allowed(_audit_body(envelope, ()), now)
        except ExchangeStateError:
            reuse = (_finding("XCH-S005", "envelope", "exchange_id is already used by an allowed exchange"),)
            audit_id = self.audit.append("evaluation", "refused", _audit_body(envelope, reuse), now)
            return ExchangeDecision(exchange_id, False, reuse, audit_id)
        return ExchangeDecision(exchange_id, True, (), audit_id)

    def respond(self, exchange_id: str, responder_node: str, accept: bool, reason: str) -> Dict[str, Any]:
        """Record the target node's acceptance or decline of an allowed exchange."""
        allowed = self._allowed_evaluation(exchange_id)
        if responder_node != allowed["target_node"]:
            raise ExchangeStateError("only the target node may accept or decline an exchange")
        if not isinstance(reason, str) or not reason.strip():
            raise ExchangeStateError("a response must state its reason")
        outcome = "accepted" if accept else "declined"
        body = {key: allowed[key] for key in ("exchange_id", "source_node", "target_node", "exchange_type")}
        body.update({"responder_node": responder_node, "reason": reason})
        audit_id = self.audit.append_response(outcome, body, self._clock())
        return {"exchange_id": exchange_id, "outcome": outcome, "audit_id": audit_id}

    def _allowed_evaluation(self, exchange_id: str) -> Dict[str, Any]:
        """Return the allowed evaluation record of an exchange, or raise."""
        for record in reversed(self.audit.records(exchange_id)):
            if record["kind"] == "evaluation" and record["outcome"] == "allowed":
                return record["body"]
        raise ExchangeStateError("no allowed exchange with this id")


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Evaluate an exchange envelope file and print the decision; exit 1 when refused."""
    parser = argparse.ArgumentParser(description="Evaluate a QGIA inter-node exchange envelope.")
    parser.add_argument("envelope", help="path to the exchange envelope JSON")
    parser.add_argument("--audit-db", default=":memory:", help="SQLite audit log path")
    args = parser.parse_args(argv)
    with open(args.envelope, encoding="utf-8") as handle:
        envelope = json.load(handle)
    decision = ExchangeAdapter(ExchangeAuditLog(args.audit_db)).evaluate(envelope)
    sys.stdout.write(json.dumps(decision.to_dict(), indent=2) + "\n")
    return 0 if decision.allowed else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
