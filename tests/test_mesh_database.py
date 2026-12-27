"""The mesh keeps its record in a local file or a hosted database, and behaves the same."""

import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from src.mesh.database import SqliteDatabase, hosted_url, open_database, postgres_sql
from src.servers.mesh_server import create_app
from tests._mesh_login import pilot_headers
from tests.test_mesh_runtime_api_surface import copy_mesh_project

CHECK = unittest.TestCase()
pytestmark = [pytest.mark.unit, pytest.mark.aurora]
needs_postgres = pytest.mark.skipif(
    not os.environ.get("MESH_TEST_DATABASE_URL"), reason="MESH_TEST_DATABASE_URL names no Postgres server"
)
SCHEMA = "CREATE TABLE IF NOT EXISTS notes (note_id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL UNIQUE)"


@pytest.fixture(name="database")
def _database(tmp_path):
    database = open_database(tmp_path / "nested" / "notes.db")
    database.create(SCHEMA)
    yield database
    database.close()


def add(database, body):
    """Save one note and return its number."""
    with database.write() as transaction:
        rows = transaction.execute("INSERT INTO notes (body) VALUES (?) RETURNING note_id", (body,)).fetchall()
    return rows[0]["note_id"]


def test_placeholders_become_postgres_placeholders():
    """Both placeholder styles are rewritten and nothing else changes."""
    CHECK.assertEqual(postgres_sql("SELECT a FROM b WHERE c = ? AND d = ''"), "SELECT a FROM b WHERE c = %s AND d = ''")
    CHECK.assertEqual(postgres_sql("SET a = :one,\n b IN (:two, :one)"), "SET a = %(one)s,\n b IN (%(two)s, %(one)s)")


def test_a_failed_transaction_saves_nothing(database):
    """Work before an error is undone, and the database stays usable."""
    with pytest.raises(LookupError):
        with database.write() as transaction:
            transaction.execute("INSERT INTO notes (body) VALUES (?)", ("lost",))
            raise LookupError
    add(database, "50% of it: kept?")
    CHECK.assertEqual([row["body"] for row in database.read("SELECT * FROM notes")], ["50% of it: kept?"])


def test_numbers_rise_in_the_order_readers_see_them(database):
    """Writers take turns, so a reader that remembers the last number never misses a note."""
    seen, stop = [], threading.Event()

    def follow():
        while not stop.is_set():
            after = seen[-1] if seen else 0
            rows = database.read("SELECT note_id FROM notes WHERE note_id > ? ORDER BY note_id", (after,))
            seen.extend(row["note_id"] for row in rows)

    reader = threading.Thread(target=follow)
    reader.start()
    with ThreadPoolExecutor(max_workers=4) as pool:
        numbers = list(pool.map(lambda index: add(database, f"note {index}"), range(60)))
    stop.set()
    reader.join()
    after = seen[-1] if seen else 0
    seen.extend(row["note_id"] for row in database.read("SELECT note_id FROM notes WHERE note_id > ?", (after,)))
    CHECK.assertEqual(sorted(seen), sorted(numbers))


def test_the_setting_chooses_the_database(tmp_path, monkeypatch):
    """Without a hosted URL the mesh keeps a local file."""
    monkeypatch.delenv("MESH_DATABASE_URL", raising=False)
    CHECK.assertEqual(hosted_url({"MESH_DATABASE_URL": " postgres://x "}), "postgres://x")
    local = open_database(tmp_path / "mesh.db")
    CHECK.assertIsInstance(local, SqliteDatabase)
    local.close()


@needs_postgres
def test_a_hosted_server_forgets_nothing_and_keeps_no_files(tmp_path):
    """A second server sees the first one's messages, already answered, and neither writes to disk."""
    root = copy_mesh_project(tmp_path)
    first = TestClient(create_app(root), headers=pilot_headers())
    sent = first.post("/api/mesh/messages", json={"to": "archy", "content": "Status?"}).json()
    first.post("/api/pat/messages", json={"text": "{{@agent.Archy ::: Kept?}}"})

    second = TestClient(create_app(root), headers=pilot_headers())
    history = second.get(f"/api/mesh/channels/{sent['channel_id']}/history").json()["events"]
    CHECK.assertIn("agent_reply", [event["event_type"] for event in history])
    outbox = second.get("/api/pat/outbox").json()["items"]
    CHECK.assertEqual([item["content"] for item in outbox], ["Kept?"])
    CHECK.assertEqual(outbox[0]["deliveries"][0]["state"], "acknowledged")
    CHECK.assertFalse(second.get("/api/mesh/status").json()["live_socket"])
    CHECK.assertFalse((root / "runtime").exists())
