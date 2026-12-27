"""The short record each finished GUMAS run leaves behind.

A record says what happened, what decided it and how to replay it. Aurora's
awareness loop reads records and never runs GUMAS, so a run without one stays
unknown to them. Records are L2 results: never canon, and never L1 facts.

``what_decided_it.basis`` keeps claims honest. ``engine_rule`` names the rule
that ended one battle, which is not a cause that a changed battle would test.
``paired_comparison`` is a study that changed one thing over shared seeds.
``not_established`` says the run does not show what decided it.

Standard library only: Aurora's home copies this one file from the simulation.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any, Mapping

SCHEMA = "aurora.gumas_run_record.v1"
ROOT = Path(__file__).resolve().parents[2]
RECORDS_DIR = ROOT / "simulation" / "runs" / "gumas" / "records"
HUB = "AUo959/aurora-cloudbank-symbolic"
CANON_STATUS = "non_canon_simulation_instance"
# For a run whose evidence is regenerated in place: replay it at the commit that holds the record.
SAME_COMMIT = "SAME_AS_RECORD"

KINDS = ("battle", "study")
GRADES = ("evidence", "exploratory")
BASES = ("engine_rule", "paired_comparison", "not_established")
MAX_BYTES = 16_384
MAX_TEXT = 600
MAX_ITEMS = 24

_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,119}\Z")
_COMMIT = re.compile(r"[0-9a-f]{40}\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_FIELDS = {
    "schema", "run_id", "kind", "layer", "canon_status", "canon_promotion", "finished_on", "title", "grade",
    "what_happened", "what_decided_it", "replay", "evidence", "checks_passed", "limits",
}


class RunRecordError(ValueError):
    """The record does not follow the contract; the message names the field and holds no record text."""


def _require(condition: bool, problem: str) -> None:
    if not condition:
        raise RunRecordError(problem)


def _text(value: Any, name: str) -> None:
    _require(isinstance(value, str) and 0 < len(value.strip()) and len(value) <= MAX_TEXT, f"{name} is not short text")


def _exact(value: Any, fields: set[str], name: str) -> None:
    _require(isinstance(value, dict) and set(value) == fields, f"{name} has missing or unexpected fields")


def _flat(value: Any, name: str) -> None:
    """Require a small mapping of plain values, so a reader never meets nested data."""
    _require(isinstance(value, dict) and len(value) <= MAX_ITEMS, f"{name} is not a small mapping")
    for key, item in value.items():
        _text(key, name)
        _require(item is None or isinstance(item, (str, int, float, bool)), f"{name} holds a nested value")
        _require(not isinstance(item, str) or len(item) <= MAX_TEXT, f"{name} holds long text")


def _is_date(value: Any) -> bool:
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _check_identity(record: Mapping[str, Any]) -> None:
    _require(record["schema"] == SCHEMA, "schema is not the supported version")
    _require(isinstance(record["run_id"], str) and bool(_RUN_ID.match(record["run_id"])), "run_id is not a plain name")
    _require(record["kind"] in KINDS, "kind is unknown")
    _require(record["grade"] in GRADES, "grade is unknown")
    _require(record["layer"] == "L2", "layer is not L2")
    _require(record["canon_status"] == CANON_STATUS, "canon_status claims more than a simulation instance")
    _require(record["canon_promotion"] is False, "canon_promotion is not false")
    _require(_is_date(record["finished_on"]), "finished_on is not a date")
    _text(record["title"], "title")


def _check_findings(record: Mapping[str, Any]) -> None:
    _exact(record["what_happened"], {"summary", "measured"}, "what_happened")
    _exact(record["what_decided_it"], {"basis", "summary", "measured"}, "what_decided_it")
    _require(record["what_decided_it"]["basis"] in BASES, "what_decided_it.basis is unknown")
    for name in ("what_happened", "what_decided_it"):
        _text(record[name]["summary"], f"{name}.summary")
        _flat(record[name]["measured"], f"{name}.measured")
    _require(record["checks_passed"] in (True, False, None), "checks_passed is not true, false or null")
    _require(isinstance(record["limits"], list) and len(record["limits"]) <= MAX_ITEMS, "limits is not a short list")
    for limit in record["limits"]:
        _text(limit, "limits")


def _check_replay(replay: Any) -> None:
    _exact(replay, {"repository", "commit", "clean", "command", "inputs", "expect"}, "replay")
    _text(replay["repository"], "replay.repository")
    commit = replay["commit"]
    _require(commit == SAME_COMMIT or (isinstance(commit, str) and bool(_COMMIT.match(commit))), "replay.commit")
    _require(replay["clean"] in (True, False), "replay.clean is not true or false")
    _text(replay["command"], "replay.command")
    _flat(replay["inputs"], "replay.inputs")
    _flat(replay["expect"], "replay.expect")


def _check_evidence(evidence: Any) -> None:
    _require(isinstance(evidence, list) and len(evidence) <= MAX_ITEMS, "evidence is not a short list")
    for item in evidence:
        _exact(item, {"repository", "path", "sha256"}, "evidence")
        _text(item["repository"], "evidence.repository")
        _text(item["path"], "evidence.path")
        _require(isinstance(item["sha256"], str) and bool(_SHA256.match(item["sha256"])), "evidence.sha256")


def validate(record: Any) -> dict[str, Any]:
    """Return the record unchanged, or raise naming the first field that breaks the contract."""
    _exact(record, _FIELDS, "record")
    _check_identity(record)
    _check_findings(record)
    _check_replay(record["replay"])
    _check_evidence(record["evidence"])
    return record


def dumps(record: Mapping[str, Any]) -> str:
    """Write a valid record in its one stable form."""
    text = json.dumps(validate(record), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    _require(len(text.encode("utf-8")) <= MAX_BYTES, "record is too large")
    return text


def load(path: Path) -> dict[str, Any]:
    """Read one record file, refusing anything oversized or outside the contract."""
    with Path(path).open("rb") as handle:
        content = handle.read(MAX_BYTES + 1)
    _require(len(content) <= MAX_BYTES, "record is too large")
    try:
        data = json.loads(content)
    except (ValueError, RecursionError) as exc:
        raise RunRecordError("record is not readable JSON") from exc
    return validate(data)


def publish(record: Mapping[str, Any], folder: Path = RECORDS_DIR) -> Path:
    """Put a record where Aurora looks; it reaches them once it is on main."""
    text = dumps(record)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{record['run_id']}.json"
    target.write_text(text, encoding="utf-8")
    return target
