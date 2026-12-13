"""Tests for the off-machine copy of Aurora's journal."""

import json

import pytest

from src.aurora_orchestrator import journal_blob_copy
from src.aurora_orchestrator.awareness_journal import AwarenessJournal
from src.aurora_orchestrator.journal_blob_copy import BlobJournalBackup


class FakeStore:
    """Stands in for vercel.blob.sync."""

    class BlobNotFoundError(Exception):
        """The object does not exist."""

    def __init__(self):
        self.objects = {}
        self.writes = 0
        self.down = False

    def get_blob(self, pathname, *, access):
        assert access == "private"
        if self.down:
            raise ConnectionError("store down")
        if pathname not in self.objects:
            raise self.BlobNotFoundError
        return type("Result", (), {"body": self.objects[pathname]})()

    def put_blob(self, pathname, body, *, access, content_type, allow_overwrite):
        assert access == "private"
        assert allow_overwrite
        if self.down:
            raise ConnectionError("store down")
        self.objects[pathname] = body
        self.writes += 1


@pytest.fixture
def store():
    return FakeStore()


@pytest.fixture
def clock(monkeypatch):
    now = {"t": 1000.0}
    monkeypatch.setattr(journal_blob_copy.time, "monotonic", lambda: now["t"])
    return now


def _journal(store, path):
    return AwarenessJournal(path, backup=BlobJournalBackup("journal.json", client=store))


def test_off_unless_named(monkeypatch):
    monkeypatch.delenv("AURORA_AWARENESS_BLOB", raising=False)
    assert BlobJournalBackup.from_environment() is None


def test_memory_moves_to_a_new_machine(store, tmp_path):
    first = _journal(store, tmp_path / "a" / "journal.json")
    first.awaken()
    first.remember({"attention": []})
    first.close()

    second = _journal(store, tmp_path / "b" / "journal.json")
    second.awaken()
    assert second.summary()["awakenings"] == 2
    assert second.summary()["total"] == 1


def test_failed_restore_stops_the_start(store, tmp_path):
    store.down = True
    with pytest.raises(ConnectionError):
        _journal(store, tmp_path / "journal.json")


def test_failed_copy_keeps_the_local_journal(store, tmp_path):
    journal = _journal(store, tmp_path / "journal.json")
    store.down = True
    journal.remember({"attention": []})
    assert json.loads((tmp_path / "journal.json").read_text(encoding="utf-8"))["total"] == 1


def test_a_steady_month_fits_the_free_allowance(store, clock):
    """Hourly copies stay under 2,000 a month at one observation a minute."""
    backup = BlobJournalBackup("journal.json", client=store)
    for _ in range(31 * 24 * 60):
        if backup.is_due(changed=False):
            backup.save({})
        clock["t"] += 60
    assert store.writes <= 31 * 24


def test_a_changed_concern_is_copied_sooner(store, clock):
    backup = BlobJournalBackup("journal.json", client=store)
    backup.save({})
    clock["t"] += journal_blob_copy.MIN_GAP_SECONDS
    assert not backup.is_due(changed=False)
    assert backup.is_due(changed=True)


def test_a_changed_concern_waits_for_its_copy(store, clock):
    """A change inside the gap is copied when the gap ends, even if the first try fails."""
    backup = BlobJournalBackup("journal.json", client=store)
    backup.save({})
    clock["t"] += 60
    assert not backup.is_due(changed=True)
    clock["t"] += journal_blob_copy.MIN_GAP_SECONDS
    assert backup.is_due(changed=False)
    store.down = True
    assert not backup.save({})
    clock["t"] += journal_blob_copy.MIN_GAP_SECONDS
    assert backup.is_due(changed=False)
    store.down = False
    assert backup.save({})
    clock["t"] += journal_blob_copy.MIN_GAP_SECONDS
    assert not backup.is_due(changed=False)
