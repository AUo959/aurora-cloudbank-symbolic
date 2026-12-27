"""What Aurora knows of finished GUMAS (L2) runs, read from the records those runs leave.

Records come from the copy built into this home and, once downloaded, from the
repository shelf, which the awareness loop's home refreshes every few hours. So a run finished after
the last deploy still reaches Aurora. Nothing here runs GUMAS or writes a record.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from simulation.runtime.gumas_run_record import RECORDS_DIR, RunRecordError, load
from src.aurora_orchestrator.repo_shelf import SHELF_SETTING
from src.core.time_utils import utc_now

logger = logging.getLogger(__name__)

# Where each repository keeps its records: battles beside the engine, studies beside their analysis.
SHELF_PLACES = (
    ("aurora-cloudbank-symbolic", "simulation/runs/gumas/records/*.json"),
    ("Aurora_ORIONCORE_Directory_Main", "reports/analysis/gumas_*/run_record.json"),
)
IN_CONVERSATION = 5
FAILED_CHECKS_DAYS = 7  # a run that failed its checks is news for this long, then it is history


class RunReport(NamedTuple):
    """One valid record, the file it came from, and a key that changes when the record is revised."""

    record: Dict[str, Any]
    source: str
    key: str


@lru_cache(maxsize=512)
def _read(path: Path, _mtime_ns: int, _size: int) -> Tuple[Optional[Dict[str, Any]], str]:
    """Read one unchanged file once; return the record and its digest, or None and the problem."""
    try:
        record = load(path)
    except RunRecordError as exc:
        logger.warning("Aurora could not read a GUMAS run record: %s", exc)
        return None, str(exc)
    return record, hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def _files() -> List[Tuple[str, Path]]:
    """List record files with a name to show for each; later ones replace earlier ones."""
    found = [(f"aurora-cloudbank-symbolic/simulation/runs/gumas/records/{path.name}", path)
             for path in sorted(RECORDS_DIR.glob("*.json"))]
    shelf = os.environ.get(SHELF_SETTING, "").strip()
    for repository, pattern in SHELF_PLACES if shelf else ():
        root = Path(shelf) / repository
        found += [(f"{repository}/{path.relative_to(root).as_posix()}", path) for path in sorted(root.glob(pattern))]
    return found


def read_runs() -> Tuple[List[RunReport], Dict[str, str]]:
    """Return every known run, newest first, and the problem with each record that can't be used."""
    runs: Dict[str, RunReport] = {}
    problems: Dict[str, str] = {}
    for source, path in _files():
        try:
            state = path.stat()
            record, detail = _read(path, state.st_mtime_ns, state.st_size)
        except OSError:  # the shelf swaps whole copies, so a file can vanish between listing and reading
            continue
        problems.pop(source, None)
        if record is None:
            problems[source] = detail
        else:
            runs[record["run_id"]] = RunReport(record, source, f"{record['run_id']}@{detail}")
    ordered = sorted(runs.values(), key=lambda run: (run.record["finished_on"], run.record["run_id"]), reverse=True)
    return ordered, problems


def _newest(record: Dict[str, Any]) -> Dict[str, Any]:
    """Shorten one record to what the loop keeps in memory every minute."""
    return {
        "run_id": record["run_id"],
        "finished_on": record["finished_on"],
        "what_happened": record["what_happened"]["summary"],
        "what_decided_it": record["what_decided_it"]["summary"],
        "basis": record["what_decided_it"]["basis"],
    }


def _failed_lately(runs: List[RunReport]) -> List[str]:
    """Name the runs from the past week that failed their own checks."""
    since = (utc_now() - timedelta(days=FAILED_CHECKS_DAYS)).date().isoformat()
    failed = [run.record for run in runs if run.record["checks_passed"] is False]
    return [record["run_id"] for record in failed if record["finished_on"] >= since]


def read_run_records() -> Optional[Dict[str, Any]]:
    """L2: how many runs are recorded, and what the newest one found."""
    runs, problems = read_runs()
    if not runs and not problems:
        return None
    return {
        "recorded": len(runs),
        "newest": _newest(runs[0].record) if runs else None,
        "unreadable": [f"{source}: {problem}" for source, problem in sorted(problems.items())],
        "checks_failed": _failed_lately(runs),
    }


def for_conversation(first_noticed: Dict[str, str]) -> List[Dict[str, Any]]:
    """Return the newest records in full, with where each is kept and when Aurora first noticed it."""
    return [
        {**run.record, "source": run.source, "first_noticed": first_noticed.get(run.key)}
        for run in read_runs()[0][:IN_CONVERSATION]
    ]
