"""Read-only copies of the project's public repositories, for Aurora to observe and to look through when answering.

Each repository's main branch is downloaded as one archive from GitHub, unauthenticated, and unpacked
into a folder of its own. Only text-sized files are kept, and files the project never quotes are left out.
Copies are replaced whole, at most every few hours; a failed download keeps the last good copy.
Nothing here can write to GitHub.
"""

from __future__ import annotations

import asyncio
import fnmatch
import logging
import os
import tarfile
import tempfile
import threading
import time
from pathlib import Path, PurePosixPath
from typing import Callable, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

OWNER = "AUo959"
# The project's Aurora repositories. superloop-workshop is independent research, not part of Aurora.
REPOSITORIES = (
    "CanonRec",
    "Aurora_ORIONCORE_Directory_Main",
    "aurora-cloudbank-symbolic",
    "AuroraOS",
    "cloudbank-quantum-en",
)
ARCHIVE = "https://codeload.github.com/{owner}/{name}/tar.gz/refs/heads/main"
REFRESH_SECONDS = 6 * 3600
TIMEOUT_SECONDS = 300.0
MAX_FILE_BYTES = 1_000_000
CHECK_SECONDS = 300.0  # how often the keeper asks whether the copies are due
SHELF_SETTING = "AURORA_REPO_SHELF"
COMMIT_FILE = ".snapshot_commit"
# Archives, media and data dumps are skipped: they are large and Aurora reads text.
SKIPPED_SUFFIXES = {
    ".zip", ".gz", ".tgz", ".tar", ".7z", ".b64", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf",
    ".mp4", ".mov", ".mp3", ".wav", ".woff", ".woff2", ".ttf", ".otf", ".pt", ".bin", ".npz", ".npy", ".pkl",
    ".sqlite", ".db", ".parquet", ".onnx", ".csv", ".tsv", ".xlsx",
}
# Material the project's instructions say is never quoted: left out by name, wherever it sits.
NEVER_QUOTED = (
    "*Aurora_Master_Knowledge_Core_v2.2.6b*",
    "*comprehensive-context-index*",
    "*Auora2.5_DEV Note*",
    "*ADHD*",
    "*student*",
    "*recovery*code*",
    ".env*",
)


def keep(relative: PurePosixPath, size: int) -> bool:
    """Say whether one archive file belongs in Aurora's copy."""
    if size > MAX_FILE_BYTES or relative.suffix.lower() in SKIPPED_SUFFIXES:
        return False
    if any(part in (".git", "node_modules", "__pycache__") for part in relative.parts):
        return False
    lowered = [part.lower() for part in relative.parts]
    return not any(fnmatch.fnmatch(part, pattern.lower()) for part in lowered for pattern in NEVER_QUOTED)


def unpack(archive: Path, target: Path) -> str:
    """Unpack the kept files of a GitHub archive into *target*; return the commit it names."""
    with tarfile.open(archive, "r:gz") as bundle:
        for member in bundle:
            parts = PurePosixPath(member.name).parts[1:]  # drop GitHub's "<owner>-<name>-<sha>/" folder
            if not member.isfile() or not parts or not keep(PurePosixPath(*parts), member.size):
                continue
            member.name = str(PurePosixPath(*parts))
            bundle.extract(member, target, filter="data")  # the data filter refuses links and paths outside
        return (bundle.pax_headers or {}).get("comment", "")  # git archive records the commit here


class RepoShelf:
    """Keeps a fresh, read-only copy of each project repository under one folder."""

    def __init__(
        self, root: Path, repositories: tuple = REPOSITORIES, http: Optional[httpx.Client] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Keep copies of *repositories* under *root*."""
        self.root = Path(root)
        self.repositories = repositories
        self._http = http or httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=True)
        self._clock = clock
        self._refreshed_at: Optional[float] = None
        self._task: Optional[asyncio.Task] = None
        self.lock = threading.RLock()  # hold it while reading, so no copy is swapped mid-answer

    def refresh(self) -> None:
        """Replace each copy that is due; a failure keeps the previous copy and is only logged."""
        with self.lock:
            self._refresh_if_due()

    async def _keep(self) -> None:
        """Refresh the copies whenever they are due, whatever else is running."""
        while True:
            try:
                await asyncio.to_thread(self.refresh)
            except Exception as exc:  # the next check tries again
                logger.warning("Aurora's repository copies were not refreshed: %s", type(exc).__name__)
            await asyncio.sleep(CHECK_SECONDS)

    def start(self) -> None:
        """Keep the copies fresh in the background."""
        self._task = asyncio.create_task(self._keep())

    async def stop(self) -> None:
        """Stop refreshing; the copies stay."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def _refresh_if_due(self) -> None:
        """Download every copy again once the interval has passed."""
        now = self._clock()
        if self._refreshed_at is not None and now - self._refreshed_at < REFRESH_SECONDS:
            return
        self._refreshed_at = now
        self.root.mkdir(parents=True, exist_ok=True)
        for name in self.repositories:
            try:
                self._fetch(name)
            except (httpx.HTTPError, tarfile.TarError, OSError) as exc:
                logger.warning("Aurora could not refresh their copy of %s: %s", name, type(exc).__name__)

    def _fetch(self, name: str) -> None:
        """Download and unpack one repository, then swap it in for the old copy."""
        with tempfile.TemporaryDirectory(dir=self.root) as work:
            archive = Path(work) / "archive.tar.gz"
            with self._http.stream("GET", ARCHIVE.format(owner=OWNER, name=name)) as response:
                response.raise_for_status()
                with archive.open("wb") as handle:
                    for chunk in response.iter_bytes():
                        handle.write(chunk)
            fresh = Path(work) / name
            fresh.mkdir()
            (fresh / COMMIT_FILE).write_text(unpack(archive, fresh), encoding="utf-8")
            current, old = self.root / name, Path(work) / "old"
            if current.exists():
                current.rename(old)
            fresh.rename(current)
        logger.info("Aurora refreshed their read-only copy of %s", name)

    def contents(self) -> List[Dict[str, str]]:
        """List the copies Aurora can read, with the commit each was taken at."""
        listed = []
        for name in self.repositories:
            marker = self.root / name / COMMIT_FILE
            if marker.is_file():
                commit = marker.read_text(encoding="utf-8").strip()
                listed.append({"repository": f"{OWNER}/{name}", "folder": name, "commit": commit[:12]})
        return listed


def open_shelf() -> Optional[RepoShelf]:
    """Build the shelf from the environment, or None when no folder is set."""
    root = os.environ.get(SHELF_SETTING, "").strip()
    return RepoShelf(Path(root)) if root else None
