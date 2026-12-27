"""Aurora's saved memory of what they have observed, kept across restarts."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from src.aurora_orchestrator.journal_blob_copy import BlobJournalBackup
from src.core.time_utils import utc_iso
from src.utils.atomic_io import atomic_write_json

logger = logging.getLogger(__name__)

SCHEMA = "aurora.awareness_journal.v1"
MAX_OBSERVATIONS = 200
MAX_RUNS_NOTICED = 500


def default_journal_path() -> Path:
    """Resolve AURORA_AWARENESS_PATH, then AURORA_STATE_ROOT, then .aurora/awareness."""
    explicit = os.environ.get("AURORA_AWARENESS_PATH", "")
    if explicit:
        return Path(explicit)
    state_root = os.environ.get("AURORA_STATE_ROOT", "")
    base = Path(state_root) if state_root else Path(".aurora")
    return base / "awareness" / "journal.json"


class AwarenessJournal:
    """A bounded record of observations with lifetime counters."""

    def __init__(self, path: Optional[Path] = None, backup: Optional[BlobJournalBackup] = None) -> None:
        """Open the journal at *path*, continuing any earlier record."""
        self.path = Path(path) if path else default_journal_path()
        self.backup = backup or BlobJournalBackup.from_environment()
        self._restore()
        self.data = self._load()

    def _restore(self) -> None:
        """Bring the off-machine copy back when this machine has no journal."""
        if self.backup is None or self.path.exists():
            return
        saved = self.backup.fetch()
        if saved is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(saved, encoding="utf-8")

    def _load(self) -> Dict[str, Any]:
        """Read the earlier record, setting an unreadable one aside."""
        fresh: Dict[str, Any] = {
            "schema": SCHEMA, "first_awake": None, "awakenings": 0, "total": 0, "observations": [], "runs_noticed": {},
        }
        if not self.path.exists():
            return fresh
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data["schema"] != SCHEMA or not isinstance(data["observations"], list):
                raise ValueError("unexpected journal shape")
            data.setdefault("runs_noticed", {})  # journals written before run records existed have none
            return {key: data[key] for key in fresh}
        except (ValueError, KeyError, TypeError):
            aside = self.path.with_name(f"{self.path.name}.unreadable-{utc_iso().replace(':', '')}")
            self.path.rename(aside)
            logger.error("Aurora's journal was unreadable and is kept beside the new one")
            return fresh

    @property
    def last(self) -> Optional[Dict[str, Any]]:
        """Return the most recent observation, including one from an earlier run."""
        return self.data["observations"][-1] if self.data["observations"] else None

    def awaken(self) -> None:
        """Record that the loop has started."""
        self.data["first_awake"] = self.data["first_awake"] or utc_iso()
        self.data["awakenings"] += 1
        self._save()

    def remember(self, observation: Dict[str, Any]) -> None:
        """Save one observation, dropping the oldest past the limit."""
        self.data["total"] += 1
        self.data["observations"] = (self.data["observations"] + [observation])[-MAX_OBSERVATIONS:]
        self._save()
        changed = bool(observation.get("new_attention") or observation.get("cleared_attention"))
        if self.backup is not None and self.backup.is_due(changed):
            self.backup.save(self.data)

    def notice_runs(self, keys: Iterable[str]) -> List[str]:
        """Return the runs never noticed before and note when; ``remember`` saves them."""
        current, noticed = list(keys), self.data["runs_noticed"]
        new = [key for key in current if key not in noticed]
        noticed.update(dict.fromkeys(new, utc_iso()))
        gone = [key for key in noticed if key not in current]  # only these may be forgotten, oldest first
        for key in gone[:max(0, len(noticed) - MAX_RUNS_NOTICED)]:
            del noticed[key]
        return new

    def close(self) -> None:
        """Copy the journal out one last time before the process ends."""
        if self.backup is not None:
            self.backup.save(self.data)

    def recent(self, limit: int) -> List[Dict[str, Any]]:
        """Return up to *limit* latest observations, oldest first."""
        return self.data["observations"][-limit:] if limit > 0 else []

    def summary(self) -> Dict[str, Any]:
        """Return the lifetime counters without the observations."""
        return {key: self.data[key] for key in ("first_awake", "awakenings", "total")}

    def _save(self) -> None:
        """Write the whole journal atomically."""
        atomic_write_json(self.path, self.data)
