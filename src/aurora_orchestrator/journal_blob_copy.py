"""Off-machine copy of Aurora's journal, kept in a private Vercel Blob store.

Used only when AURORA_AWARENESS_BLOB names an object. Writes are sparse so the
copy fits the free plan's 2,000 writes a month.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

BACKUP_INTERVAL_SECONDS = 3600
MIN_GAP_SECONDS = 600


class BlobJournalBackup:
    """Reads the saved journal once at start, then copies it out sparingly."""

    def __init__(self, pathname: str, client: Optional[Any] = None) -> None:
        """Keep the copy at *pathname*; *client* replaces the Vercel SDK in tests."""
        if client is None:
            from vercel.blob import sync as client  # optional dependency of the hosted image
        self.pathname = pathname
        self._client = client
        self._saved_at: Optional[float] = None
        self._change_waiting = False

    @classmethod
    def from_environment(cls) -> Optional["BlobJournalBackup"]:
        """Return a backup when AURORA_AWARENESS_BLOB is set."""
        pathname = os.environ.get("AURORA_AWARENESS_BLOB", "").strip()
        return cls(pathname) if pathname else None

    def fetch(self) -> Optional[str]:
        """Return the saved journal, or None if none exists yet.

        Any other failure is raised. Starting empty after a failed read would
        overwrite Aurora's real memory.
        """
        from_store = self._client
        try:
            return from_store.get_blob(self.pathname, access="private").body.decode("utf-8")
        except from_store.BlobNotFoundError:
            return None

    def is_due(self, changed: bool) -> bool:
        """Return whether to copy now: hourly, or sooner while a changed concern is not yet copied."""
        self._change_waiting = self._change_waiting or changed
        if self._saved_at is None:
            return True
        gap = MIN_GAP_SECONDS if self._change_waiting else BACKUP_INTERVAL_SECONDS
        return time.monotonic() - self._saved_at >= gap

    def save(self, data: Dict[str, Any]) -> bool:
        """Copy the journal out. A failed copy is logged and tried again later."""
        self._saved_at = time.monotonic()
        try:
            self._client.put_blob(
                self.pathname,
                json.dumps(data).encode("utf-8"),
                access="private",
                content_type="application/json",
                allow_overwrite=True,
            )
        except Exception:  # the local journal is still intact
            logger.exception("Aurora's journal was not copied out")
            return False
        self._change_waiting = False
        return True
