"""What Aurora knows of finished GUMAS (L2) runs, read from the records those runs leave.

Records come from the copy built into this home and, once downloaded, from the
repository shelf, which the awareness loop's home refreshes every few hours. So a run finished after
the last deploy still reaches Aurora. Nothing here runs GUMAS or writes a record.

Some runs also leave an expectation: what the same setup gave on other seeds. Comparing the two is how
Aurora tells a surprising result from an ordinary one; without one, they say nothing about surprise.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from simulation.runtime import gumas_run_expectation as expectation
from simulation.runtime.gumas_run_record import RECORDS_DIR, RunRecordError, load
from src.aurora_orchestrator.repo_shelf import SHELF_SETTING
from src.core.time_utils import utc_now

logger = logging.getLogger(__name__)

# Where each repository keeps its records: battles beside the engine, studies beside their analysis.
SHELF_PLACES = (
    ("aurora-cloudbank-symbolic", "simulation/runs/gumas/records/*.json"),
    ("Aurora_ORIONCORE_Directory_Main", "reports/analysis/gumas_*/run_record.json"),
)
EXPECTATION_PLACES = (
    ("aurora-cloudbank-symbolic", "simulation/runs/gumas/expectations/*.json"),
    ("Aurora_ORIONCORE_Directory_Main", "reports/analysis/gumas_*/run_expectation.json"),
)
IN_CONVERSATION = 5
NEWS_DAYS = 7  # a failed check or a surprising result is news for this long, then it is history


class RunReport(NamedTuple):
    """One valid record, the file it came from, and a key that changes when the record is revised."""

    record: Dict[str, Any]
    source: str
    key: str


@lru_cache(maxsize=512)
def _read(
    path: Path, _mtime_ns: int, _size: int, reader: Callable[[Path], Dict[str, Any]] = load
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Read one unchanged file once; return its content and digest, or None and the problem."""
    try:
        record = reader(path)
    except RunRecordError as exc:
        logger.warning("Aurora could not read a GUMAS run file: %s", exc)
        return None, str(exc)
    return record, hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def _files(built_in: Path, places: Tuple[Tuple[str, str], ...]) -> List[Tuple[str, Path]]:
    """List the files of one kind with a name to show for each; later ones replace earlier ones."""
    found = [(f"aurora-cloudbank-symbolic/simulation/runs/gumas/{built_in.name}/{path.name}", path)
             for path in sorted(built_in.glob("*.json"))]
    shelf = os.environ.get(SHELF_SETTING, "").strip()
    for repository, pattern in places if shelf else ():
        root = Path(shelf) / repository
        found += [(f"{repository}/{path.relative_to(root).as_posix()}", path) for path in sorted(root.glob(pattern))]
    return found


def read_runs() -> Tuple[List[RunReport], Dict[str, str]]:
    """Return every known run, newest first, and the problem with each record that can't be used."""
    runs: Dict[str, RunReport] = {}
    problems: Dict[str, str] = {}
    for source, path in _files(RECORDS_DIR, SHELF_PLACES):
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


def _read_expectations() -> Tuple[Dict[str, Dict[str, Any]], Dict[str, str]]:
    """Return each readable expectation by the run it is for, and the problem with each other one."""
    expected: Dict[str, Dict[str, Any]] = {}
    problems: Dict[str, str] = {}
    for source, path in _files(expectation.EXPECTATIONS_DIR, EXPECTATION_PLACES):
        try:
            state = path.stat()
            found, detail = _read(path, state.st_mtime_ns, state.st_size, expectation.load)
        except OSError:  # as for records
            continue
        problems.pop(source, None)
        if found is None:
            problems[source] = detail
        else:
            expected[found["run_id"]] = found
    return expected, problems


def _comparisons(
    runs: List[RunReport], expected: Dict[str, Dict[str, Any]]
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, str]]:
    """Compare each run that has an expectation with it; name the pairs that don't fit together."""
    compared: Dict[str, Dict[str, Any]] = {}
    problems: Dict[str, str] = {}
    for run in runs:
        run_id = run.record["run_id"]
        if run_id in expected:
            try:
                compared[run_id] = expectation.compare(run.record, expected[run_id])
            except RunRecordError as exc:
                problems[run_id] = str(exc)
    return compared, problems


def _newest(record: Dict[str, Any]) -> Dict[str, Any]:
    """Shorten one record to what the loop keeps in memory every minute."""
    return {
        "run_id": record["run_id"],
        "finished_on": record["finished_on"],
        "what_happened": record["what_happened"]["summary"],
        "what_decided_it": record["what_decided_it"]["summary"],
        "basis": record["what_decided_it"]["basis"],
    }


def _lately(runs: List[RunReport]) -> List[Dict[str, Any]]:
    """Return the records of runs that finished in the past week."""
    since = (utc_now() - timedelta(days=NEWS_DAYS)).date().isoformat()
    return [run.record for run in runs if run.record["finished_on"] >= since]


def _departure(found: Dict[str, Any], others: int) -> str:
    """Say how one measure departed from the other runs, in the measured values only."""
    name = found["measure"].replace("_", " ")
    if "usual_from" in found:
        return (f"{name} was {found['value']}, where the middle 90% of the others lay between {found['usual_from']} "
                f"and {found['usual_to']}")
    return f"{name} was {found['value']}, as in {found['others_with_this_value']} of the {others} others"


def _surprise(record: Dict[str, Any], compared: Dict[str, Any]) -> str:
    """Tell one surprising result: what departed, how rare that is, and what the record says decided the run."""
    total = compared["runs_compared"]
    departures = "; ".join(_departure(found, total - 1) for found in compared["stands_out"])
    return (
        f"{record['title']} (`{record['run_id']}`). Compared with {total - 1} runs of the same setup on other seeds, "
        f"{departures}. Counting this one, {compared['runs_at_least_this_unusual']} of {total} runs are at least this "
        f"unusual. What the record says decided it: {record['what_decided_it']['summary']}"
    )


def read_run_records() -> Optional[Dict[str, Any]]:
    """L2: how many runs are recorded, and what the newest one found."""
    runs, problems = read_runs()
    if not runs and not problems:
        return None
    expected, unreadable = _read_expectations()
    lately = _lately(runs)
    compared, mismatched = _comparisons(runs, expected)
    problems = {**problems, **unreadable, **mismatched}
    return {
        "recorded": len(runs),
        "newest": _newest(runs[0].record) if runs else None,
        "unreadable": [f"{source}: {problem}" for source, problem in sorted(problems.items())],
        "checks_failed": [record["run_id"] for record in lately if record["checks_passed"] is False],
        "compared_with_expectation": len(compared),
        "surprising": {
            record["run_id"]: _surprise(record, compared[record["run_id"]])
            for record in lately
            if compared.get(record["run_id"], {}).get("surprising")
        },
    }


def for_conversation(first_noticed: Dict[str, str]) -> List[Dict[str, Any]]:
    """Return the newest records in full: where each is kept, when Aurora first noticed it, and how expected it was."""
    runs = read_runs()[0][:IN_CONVERSATION]
    compared, _ = _comparisons(runs, _read_expectations()[0])
    return [
        {
            **run.record, "source": run.source, "first_noticed": first_noticed.get(run.key),
            "compared_with_other_seeds": compared.get(run.record["run_id"], "not measured"),
        }
        for run in runs
    ]
