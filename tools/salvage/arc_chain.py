"""Import, verify, and analyze ARC chain exports (ARC_CHAIN_EXPORT_SCHEMA_v1.0).

ARC (Aurora Recall Chain) exports are thread-continuity records from the 2025
Aurora sessions: an ordered list of arc events (INIT_ARC, UPLOAD_ARC,
ETHICS_ARC, ...), each linking two anchors, plus a closure seal, a signature,
and a validation block.

This module consolidates the eight unmerged 2025 attempts (PRs #153-#156 and
#160-#163) into one importer. Unlike those attempts it keeps every event in
order (repeated arc types are not collapsed), checks anchor continuity, verifies
full SHA-256 checksums when present, redacts e-mail addresses, home-folder paths,
and key-like tokens, and can emit a corpus archaeology input envelope so ARC
history feeds the salvage pipeline (``tools/salvage/corpus_archaeology.py``).

Usage::

    python -m tools.salvage.arc_chain analyze export.json [--json]
    python -m tools.salvage.arc_chain to-archaeology a.json b.json --corpus-id arc-2025 --out corpus.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

SUPPORTED_SCHEMA = "ARC_CHAIN_EXPORT_SCHEMA_v1.0"
REQUIRED_EVENT_FIELDS = ("type", "timestamp", "by", "summary", "anchor_pair")
DRIFT_ATTENTION_THRESHOLD = 1.0
ARCHAEOLOGY_SCHEMA_VERSION = "0.1.0"

_EMAIL = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
_HOME_PATH = re.compile(r"(/Users/|/home/|C:\\Users\\)[^/\\\s]+")
_KEY_TOKEN = re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,})\b")
_FULL_SHA256 = re.compile(r"^(?:SHA256:)?([a-f0-9]{64})$", re.IGNORECASE)


class ArcImportError(ValueError):
    """Raised when an ARC export cannot be imported safely."""


def redact(value: Any) -> Any:
    """Return ``value`` with e-mails, home-folder paths, and key-like tokens masked."""
    if not isinstance(value, str):
        return value
    value = _EMAIL.sub("[REDACTED_EMAIL]", value)
    value = _HOME_PATH.sub(r"\1[REDACTED]", value)
    return _KEY_TOKEN.sub("[REDACTED_KEY]", value)


def parse_timestamp(value: Optional[str]) -> Optional[datetime]:
    """Parse an ISO 8601 timestamp (``Z`` allowed) into an aware UTC datetime."""
    if not value:
        return None
    text = f"{value[:-1]}+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_drift(value: Any) -> Optional[float]:
    """Convert drift deltas such as ``'-0.3%'`` or ``'Δ0.000'`` into floats."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    cleaned = str(value).strip().replace("Δ", "").replace("%", "").replace("+", "")
    try:
        return float(cleaned) if cleaned else None
    except ValueError:
        return None


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat().replace("+00:00", "Z") if value else None


def _anchor_pair(raw: Any) -> tuple[Optional[str], Optional[str]]:
    values = list(raw)[:2] if isinstance(raw, (list, tuple)) else []
    values += [None] * (2 - len(values))
    return values[0], values[1]


@dataclass(frozen=True)
class ArcEvent:
    """One event in an ARC chain, in export order."""

    index: int
    arc_type: str
    timestamp: Optional[datetime]
    by: str
    summary: str
    anchor_pair: tuple[Optional[str], Optional[str]]
    propagate_to: tuple[str, ...]
    driftlog_delta: Any
    drift: Optional[float]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the event back to export-compatible JSON."""
        return {
            "index": self.index,
            "type": self.arc_type,
            "timestamp": _iso(self.timestamp),
            "by": self.by,
            "summary": self.summary,
            "anchor_pair": list(self.anchor_pair),
            "propagate_to": list(self.propagate_to),
            "driftlog_delta": self.driftlog_delta,
            "drift": self.drift,
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class ArcChain:
    """A parsed ARC chain export."""

    schema: str
    thread_id: str
    linked_threads: tuple[str, ...]
    exported_at: Optional[datetime]
    events: tuple[ArcEvent, ...]
    closure: Optional[dict[str, Any]]
    signature: Optional[str]
    checksum_status: str
    source_sha256: str


_METADATA_FIELDS = ("metadata", "t1_markers", "anchor_seeds", "symbolic_tags", "anchor_traits")


def _check_event_shape(index: int, raw: Any) -> None:
    if not isinstance(raw, dict):
        raise ArcImportError(f"arc_chain[{index}] is not an object")
    missing = [name for name in REQUIRED_EVENT_FIELDS if raw.get(name) in (None, "")]
    if missing:
        raise ArcImportError(f"arc_chain[{index}] missing required fields: {', '.join(missing)}")
    if parse_timestamp(raw["timestamp"]) is None:
        raise ArcImportError(f"arc_chain[{index}] has an unparseable timestamp")


def _build_event(index: int, raw: dict[str, Any], do_redact: bool) -> ArcEvent:
    clean = redact if do_redact else (lambda value: value)
    return ArcEvent(
        index=index,
        arc_type=str(raw["type"]),
        timestamp=parse_timestamp(raw["timestamp"]),
        by=clean(str(raw["by"])),
        summary=clean(str(raw["summary"])),
        anchor_pair=_anchor_pair(raw.get("anchor_pair")),
        propagate_to=tuple(str(item) for item in raw.get("propagate_to") or ()),
        driftlog_delta=raw.get("driftlog_delta"),
        drift=parse_drift(raw.get("driftlog_delta")),
        metadata={name: raw[name] for name in _METADATA_FIELDS if raw.get(name) is not None},
    )


def canonical_chain_digest(arc_chain: Sequence[Any]) -> str:
    """Return the SHA-256 of the arc_chain list in canonical JSON form."""
    encoded = json.dumps(list(arc_chain), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def checksum_status(payload: dict[str, Any]) -> str:
    """Return ``verified``, ``mismatch``, ``unverifiable`` (truncated/absent) for the arc_chain checksum."""
    checksums = (payload.get("validation") or {}).get("checksums") or {}
    match = _FULL_SHA256.match(str(checksums.get("arc_chain", "")).strip())
    if not match:
        return "unverifiable"
    expected = match.group(1).lower()
    return "verified" if expected == canonical_chain_digest(payload["arc_chain"]) else "mismatch"


def _validate_envelope(payload: Any, require_validation_flag: bool) -> None:
    if not isinstance(payload, dict):
        raise ArcImportError("ARC export must be a JSON object")
    if payload.get("schema") != SUPPORTED_SCHEMA:
        raise ArcImportError(f"unsupported ARC schema: {payload.get('schema')!r}")
    if not isinstance(payload.get("arc_chain"), list):
        raise ArcImportError("arc_chain is missing or not a list")
    if not payload.get("thread_id"):
        raise ArcImportError("thread_id is required")
    if require_validation_flag and not (payload.get("validation") or {}).get("validation_passed"):
        raise ArcImportError("export is not marked validation_passed")


def _clean_closure(closure: Any, do_redact: bool) -> Optional[dict[str, Any]]:
    if not isinstance(closure, dict):
        return None
    return {key: redact(value) for key, value in closure.items()} if do_redact else dict(closure)


def parse_arc_export(
    payload: Any,
    *,
    do_redact: bool = True,
    require_validation_flag: bool = True,
    source_sha256: str = "",
) -> ArcChain:
    """Validate and parse an ARC export payload, keeping every event in order."""
    _validate_envelope(payload, require_validation_flag)
    for index, raw in enumerate(payload["arc_chain"]):
        _check_event_shape(index, raw)
    status = checksum_status(payload)
    if status == "mismatch":
        raise ArcImportError("arc_chain checksum does not match the export's validation block")
    return ArcChain(
        schema=payload["schema"],
        thread_id=str(payload["thread_id"]),
        linked_threads=tuple(str(item) for item in payload.get("linked_threads") or ()),
        exported_at=parse_timestamp(payload.get("exported_at")),
        events=tuple(_build_event(i, raw, do_redact) for i, raw in enumerate(payload["arc_chain"])),
        closure=_clean_closure(payload.get("closure"), do_redact),
        signature=payload.get("signature"),
        checksum_status=status,
        source_sha256=source_sha256,
    )


def load_arc_export(path: str | Path, **kwargs: Any) -> ArcChain:
    """Load and parse an ARC export file."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"ARC export not found: {file_path}")
    raw_bytes = file_path.read_bytes()
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ArcImportError(f"{file_path.name} is not valid UTF-8 JSON: {exc}") from exc
    return parse_arc_export(payload, source_sha256=hashlib.sha256(raw_bytes).hexdigest(), **kwargs)


def anchor_breaks(events: Sequence[ArcEvent]) -> list[dict[str, Any]]:
    """List places where an event's first anchor does not continue the previous event's second anchor."""
    breaks = []
    for previous, current in zip(events, events[1:]):
        if previous.anchor_pair[1] != current.anchor_pair[0]:
            breaks.append(
                {
                    "after_index": previous.index,
                    "expected": previous.anchor_pair[1],
                    "found": current.anchor_pair[0],
                }
            )
    return breaks


def _structural_anomalies(events: Sequence[ArcEvent]) -> list[str]:
    anomalies = []
    stamps = [event.timestamp for event in events]
    if stamps != sorted(stamps):
        anomalies.append("timeline_out_of_order")
    anomalies += [f"anchor_break_after::{item['after_index']}" for item in anchor_breaks(events)]
    anomalies += [f"missing_anchor::{e.index}" for e in events if None in e.anchor_pair]
    return anomalies


def detect_anomalies(chain: ArcChain) -> list[str]:
    """Return anomaly codes for the chain (empty list when clean)."""
    if not chain.events:
        return ["no_events_present"]
    anomalies = _structural_anomalies(chain.events)
    if chain.closure is None:
        anomalies.append("chain_not_sealed")
    if chain.checksum_status != "verified":
        anomalies.append(f"checksum_{chain.checksum_status}")
    return anomalies


def _drift_summary(events: Sequence[ArcEvent]) -> dict[str, Any]:
    values = [event.drift for event in events if event.drift is not None]
    return {
        "net": round(sum(values), 6),
        "max_abs": max((abs(v) for v in values), default=0.0),
        "requires_attention": any(abs(v) >= DRIFT_ATTENTION_THRESHOLD for v in values),
        "events_with_drift": len(values),
    }


def _type_counts(events: Sequence[ArcEvent]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for event in events:
        counts[event.arc_type] = counts.get(event.arc_type, 0) + 1
    return counts


def _timeline(events: Sequence[ArcEvent]) -> dict[str, Any]:
    stamps = [event.timestamp for event in events if event.timestamp]
    if not stamps:
        return {"start": None, "end": None, "duration_seconds": None}
    first, last = min(stamps), max(stamps)
    return {"start": _iso(first), "end": _iso(last), "duration_seconds": (last - first).total_seconds()}


def _people_and_targets(events: Sequence[ArcEvent]) -> dict[str, list[str]]:
    targets = {target for event in events for target in event.propagate_to}
    return {"participants": sorted({event.by for event in events}), "propagation_targets": sorted(targets)}


def summarize(chain: ArcChain) -> dict[str, Any]:
    """Build a deterministic analysis summary of an ARC chain."""
    return {
        "schema": chain.schema,
        "thread_id": chain.thread_id,
        "linked_threads": list(chain.linked_threads),
        "total_events": len(chain.events),
        "event_types": _type_counts(chain.events),
        **_people_and_targets(chain.events),
        "timeline": _timeline(chain.events),
        "drift": _drift_summary(chain.events),
        "anchor_breaks": anchor_breaks(chain.events),
        "sealed": chain.closure is not None,
        "archive_ready": bool((chain.closure or {}).get("archive_ready")),
        "checksum_status": chain.checksum_status,
        "signature": chain.signature,
        "anomalies": detect_anomalies(chain),
    }


def render_text(chain: ArcChain) -> str:
    """Render the chain as plain text for corpus archaeology content."""
    lines = [f"ARC chain {chain.thread_id} ({chain.schema})"]
    for event in chain.events:
        anchors = f"{event.anchor_pair[0]} -> {event.anchor_pair[1]}"
        lines.append(f"[{_iso(event.timestamp)}] {event.arc_type} by {event.by} ({anchors}): {event.summary}")
    if chain.closure:
        lines.append(f"CLOSURE: {chain.closure.get('summary', '')} (sealed_by {chain.closure.get('sealed_by')})")
    return "\n".join(lines)


def to_archaeology_source(chain: ArcChain) -> dict[str, Any]:
    """Convert one chain into a corpus archaeology ``source`` record (schema 0.1.0)."""
    content = render_text(chain)
    return {
        "source_ref": f"arc:{chain.thread_id}",
        "title": f"ARC chain export {chain.thread_id}",
        "source_type": "chat",
        "platform": "arc_chain_export",
        "creator_type": "mixed",
        "authority_status": "historical",
        "content_access": "released",
        "content": content,
        "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
    }


def to_archaeology_input(chains: Sequence[ArcChain], corpus_id: str) -> dict[str, Any]:
    """Build a corpus archaeology input envelope from parsed chains."""
    if not chains:
        raise ArcImportError("at least one ARC chain is required")
    return {
        "schema_version": ARCHAEOLOGY_SCHEMA_VERSION,
        "corpus_id": corpus_id,
        "sources": [to_archaeology_source(chain) for chain in chains],
    }


def _print_summary(summary: dict[str, Any]) -> None:
    print(f"ARC chain: {summary['thread_id']}  events={summary['total_events']}  checksum={summary['checksum_status']}")
    print(f"  types: {summary['event_types']}")
    print(f"  timeline: {summary['timeline']['start']} -> {summary['timeline']['end']}")
    print(f"  drift: {summary['drift']}")
    print(f"  sealed={summary['sealed']} archive_ready={summary['archive_ready']}")
    print(f"  anomalies: {', '.join(summary['anomalies']) or 'none'}")


def _cmd_analyze(args: argparse.Namespace) -> int:
    summary = summarize(load_arc_export(args.file, require_validation_flag=not args.allow_unvalidated))
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        _print_summary(summary)
    return 0


def _cmd_to_archaeology(args: argparse.Namespace) -> int:
    chains = [load_arc_export(path, require_validation_flag=not args.allow_unvalidated) for path in args.files]
    envelope = json.dumps(to_archaeology_input(chains, args.corpus_id), indent=2, sort_keys=True)
    if args.out:
        Path(args.out).write_text(envelope + "\n", encoding="utf-8")
    else:
        print(envelope)
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(description="ARC chain export importer and analyzer")
    sub = parser.add_subparsers(dest="command", required=True)
    analyze = sub.add_parser("analyze", help="Validate and summarize one ARC export")
    analyze.add_argument("file")
    analyze.add_argument("--json", action="store_true")
    analyze.set_defaults(handler=_cmd_analyze)
    convert = sub.add_parser("to-archaeology", help="Emit a corpus archaeology input envelope")
    convert.add_argument("files", nargs="+")
    convert.add_argument("--corpus-id", required=True)
    convert.add_argument("--out")
    convert.set_defaults(handler=_cmd_to_archaeology)
    for command in (analyze, convert):
        command.add_argument(
            "--allow-unvalidated", action="store_true", help="Accept exports without validation_passed"
        )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the CLI; return a process exit code."""
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except (ArcImportError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
