"""What Aurora can see of the project's public repositories.

Reads are public and read-only. ``refresh`` runs on the conversation's own
thread; the awareness loop only reads the last result, and treats one older
than an hour as not measured.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from functools import partial
from typing import Any, Callable, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

OWNER = "AUo959"
HUB = f"{OWNER}/aurora-cloudbank-symbolic"
CANON = f"{OWNER}/CanonRec"
WATCHED = (HUB, CANON, f"{OWNER}/Aurora_ORIONCORE_Directory_Main")
REFRESH_BRANCH = "station-state/refresh-"
REFRESH_SECONDS = 900
EXPIRY_SECONDS = 3600
WAITING_DAYS = 1
MAX_PAGES = 10
FAILED = ("failure", "timed_out", "startup_failure")

_latest: Optional[Dict[str, Any]] = None
_latest_at = 0.0


def _measured(look: Callable[[], Any]) -> Any:
    """Return one look's result, or None when it failed."""
    try:
        return look()
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        logger.warning("Aurora could not measure part of the repositories: %s", type(exc).__name__)
        return None


class RepoWatch:
    """Looks at the repositories every fifteen minutes."""

    def __init__(self, canon_commit: str, http: Optional[httpx.Client] = None) -> None:
        """Compare canon with *canon_commit*, the copy Aurora answers from."""
        self._canon_commit = canon_commit
        self._http = http or httpx.Client(base_url="https://api.github.com", timeout=20.0)
        self._due = 0.0

    def _get(self, path: str, **params: Any) -> Any:
        """Read one public GitHub resource, signed out: the room's token stays in the room."""
        headers = {"Accept": "application/vnd.github+json"}
        response = self._http.get(f"/repos/{path}", params=params, headers=headers)
        response.raise_for_status()
        return response.json()

    def _check_runs(self, repo: str) -> List[Dict[str, Any]]:
        """Return every latest check run on main; an incomplete list is an error."""
        runs: List[Dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            data = self._get(f"{repo}/commits/main/check-runs", per_page=100, filter="latest", page=page)
            runs += data["check_runs"]
            if len(runs) >= data["total_count"] or not data["check_runs"]:
                return runs
        raise ValueError("Too many check runs to read completely")

    def _failing(self, repo: str) -> Optional[List[str]]:
        """Name main's failing checks, or None while any check is still running."""
        runs = self._check_runs(repo)
        if not runs or any(run["status"] != "completed" for run in runs):
            return None
        return sorted({run["name"] for run in runs if run["conclusion"] in FAILED})

    def _canon_files_changed(self) -> List[str]:
        """List canon files that changed after the copy Aurora answers from."""
        files = self._get(f"{CANON}/compare/{self._canon_commit}...main").get("files", [])
        return [item["filename"] for item in files if item["filename"].startswith(("canon/", "DRIFT_LOG.md"))][:20]

    def _refresh_waiting(self) -> str:
        """Return the address of a station state refresh that has waited over a day, or an empty string."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=WAITING_DAYS)
        for pull in self._get(f"{HUB}/pulls", state="open", per_page=100):
            opened = datetime.fromisoformat(pull["created_at"].replace("Z", "+00:00"))
            if pull["head"]["ref"].startswith(REFRESH_BRANCH) and opened < cutoff:
                return pull["html_url"]
        return ""

    def refresh(self) -> None:
        """Look again when the last look is old enough; a part that fails is not measured."""
        global _latest, _latest_at
        if time.monotonic() < self._due:
            return
        self._due = time.monotonic() + REFRESH_SECONDS
        _latest = {
            "failing_checks": {repo: _measured(partial(self._failing, repo)) for repo in WATCHED},
            "canon_files_changed": _measured(self._canon_files_changed),
            "refresh_waiting": _measured(self._refresh_waiting),
        }
        _latest_at = time.monotonic()


def read_repositories() -> Optional[Dict[str, Any]]:
    """Return the last look, or None when there is none from the past hour."""
    return _latest if _latest is not None and time.monotonic() - _latest_at < EXPIRY_SECONDS else None


def _current(prefix: str, found: Optional[List[str]], previous: List[str]) -> List[str]:
    """Return what was found, or the earlier concerns when nothing was measured."""
    return [name for name in previous if name.startswith(prefix)] if found is None else [prefix + n for n in found]


def _flag(value: Any) -> Optional[List[str]]:
    """Turn a measurement into one nameless concern, none, or not measured."""
    if value is None:
        return None
    return [""] if value else []


def find_repository_attention(reading: Optional[Dict[str, Any]], previous: List[str]) -> List[str]:
    """Name repository concerns; an unmeasured source keeps its earlier ones open."""
    if reading is None:
        return _current("REPO.", None, previous)
    concerns = _current("REPO.canon_moved_on", _flag(reading["canon_files_changed"]), previous)
    concerns += _current("REPO.refresh_waiting", _flag(reading["refresh_waiting"]), previous)
    for repo, failing in reading["failing_checks"].items():
        concerns += _current(f"REPO.check_failing:{repo}:", failing, previous)
    return sorted(concerns)
