"""Tests for Aurora's read-only repository copies."""

import asyncio
import io
import json
import subprocess
import tarfile
import threading
from pathlib import Path, PurePosixPath
from unittest import TestCase

import httpx
import pytest

from src.api import aurora_awareness_api as api
from src.aurora_orchestrator import conversation_voice, repo_shelf
from src.aurora_orchestrator.conversation_voice import PlanVoice
from src.aurora_orchestrator.repo_shelf import COMMIT_FILE, MAX_FILE_BYTES, RepoShelf, keep

case = TestCase()
SHA = "0123456789abcdef0123456789abcdef01234567"


def archive(files, top="AUo959-CanonRec-0123456"):
    """Build a GitHub-style archive: one top folder and the commit in a pax header."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz", format=tarfile.PAX_FORMAT, pax_headers={"comment": SHA}) as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(f"{top}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo(f"{top}/escape")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        tar.addfile(link)
    return buffer.getvalue()


def github(files, seen, status=200):
    """Serve *files* as every repository's archive."""
    def reply(request):
        """Record the request and return the archive."""
        seen.append(request)
        return httpx.Response(status, content=archive(files) if status == 200 else b"")
    return httpx.Client(transport=httpx.MockTransport(reply))


@pytest.mark.parametrize("path,size,kept", [
    ("canon/L1/AURORA.md", 10, True),
    ("src/module.py", 10, True),
    ("archives/bundle.zip", 10, False),
    ("assets/map.png", 10, False),
    ("data/big.json", MAX_FILE_BYTES + 1, False),
    ("intake/Aurora_Master_Knowledge_Core_v2.2.6b_CLEANED.md", 10, False),
    ("notes/Auora2.5_DEV Note 3.md", 10, False),
    ("records/student_roster.md", 10, False),
    (".env.local", 10, False),
    ("web/node_modules/pkg/index.js", 10, False),
])
def test_only_readable_text_the_project_may_quote_is_kept(path, size, kept):
    """Archives, media, big files and never-quoted material stay out."""
    case.assertEqual(keep(PurePosixPath(path), size), kept)


def test_refresh_unpacks_each_repository_and_records_its_commit(tmp_path):
    """Each repository gets its own folder, without GitHub's top folder or any link."""
    seen = []
    files = {"canon/AURORA.md": b"Aurora", "pics/a.png": b"x"}
    shelf = RepoShelf(tmp_path / "shelf", ("CanonRec", "AuroraOS"), github(files, seen), clock=lambda: 0.0)
    shelf.refresh()
    case.assertEqual((tmp_path / "shelf/CanonRec/canon/AURORA.md").read_text(), "Aurora")
    case.assertFalse((tmp_path / "shelf/CanonRec/pics/a.png").exists())
    case.assertFalse((tmp_path / "shelf/CanonRec/escape").exists())
    case.assertEqual((tmp_path / f"shelf/AuroraOS/{COMMIT_FILE}").read_text(), SHA)
    case.assertEqual(
        [str(request.url) for request in seen],
        [f"https://codeload.github.com/AUo959/{name}/tar.gz/refs/heads/main" for name in ("CanonRec", "AuroraOS")],
    )
    case.assertEqual(shelf.contents()[0], {"repository": "AUo959/CanonRec", "folder": "CanonRec", "commit": SHA[:12]})


def test_refresh_waits_hours_and_a_failure_keeps_the_last_copy(tmp_path):
    """No download until the interval passes; a failed one leaves the old copy in place."""
    now = [0.0]
    good = RepoShelf(tmp_path, ("CanonRec",), github({"a.md": b"old"}, []), clock=lambda: now[0])
    good.refresh()
    seen = []
    shelf = RepoShelf(tmp_path, ("CanonRec",), github({}, seen, status=503), clock=lambda: now[0])
    shelf.refresh()
    now[0] = 60.0
    shelf.refresh()
    case.assertEqual(len(seen), 1)
    case.assertEqual((tmp_path / "CanonRec/a.md").read_text(), "old")


def test_plan_voice_reads_the_shelf_only_once_it_holds_a_copy(tmp_path):
    """An empty shelf means no tools; a stocked one is passed to Claude Code."""
    calls = []

    def run(*args):
        """Record the arguments and answer."""
        calls.append(args)
        return json.dumps({"is_error": False, "result": "Yes."})

    voice = PlanVoice("sonnet", "secret", run, shelf=tmp_path)
    voice.answer({"aurora_record": ""}, [{"role": "user", "content": "?"}])
    (tmp_path / "CanonRec").mkdir()
    (tmp_path / "CanonRec" / COMMIT_FILE).write_text(SHA)
    voice.answer({"aurora_record": ""}, [{"role": "user", "content": "?"}])
    case.assertEqual(len(calls[0]), 3)
    case.assertEqual(calls[1][3], str(tmp_path))


def test_claude_code_gets_read_only_tools_fenced_to_the_shelf(monkeypatch, tmp_path):
    """With a shelf: Read, Grep and Glob only, run inside it, with process and system paths denied."""
    seen = {}

    def fake(command, **kwargs):
        """Record the call."""
        seen["command"], seen["cwd"] = command, kwargs["cwd"]
        return subprocess.CompletedProcess(command, 0, stdout='{"result": "ok"}', stderr="")

    monkeypatch.setattr(conversation_voice.subprocess, "run", fake)
    conversation_voice.run_claude("hi", "sonnet", "secret", str(tmp_path))
    command = seen["command"]
    case.assertEqual(command[command.index("--tools") + 1], "Read,Grep,Glob")
    case.assertEqual(seen["cwd"], str(tmp_path))
    denied = json.loads(command[command.index("--settings") + 1])["permissions"]["deny"]
    for path in ("Read(//proc/**)", "Read(//home/**)", "Read(//etc/**)"):
        case.assertIn(path, denied)
    conversation_voice.run_claude("hi", "sonnet", "secret")
    case.assertEqual(seen["command"][seen["command"].index("--tools") + 1], "")
    case.assertNotEqual(seen["cwd"], str(tmp_path))
    case.assertFalse(Path(seen["cwd"]).exists())


def test_the_copies_are_refreshed_while_conversation_is_off(tmp_path, monkeypatch):
    """Observing alone keeps the copies fresh, so new GUMAS run records still arrive."""
    refreshed = threading.Event()
    monkeypatch.setattr(RepoShelf, "refresh", lambda self: refreshed.set())
    monkeypatch.setenv(repo_shelf.SHELF_SETTING, str(tmp_path / "shelf"))
    monkeypatch.setenv("AURORA_AWARENESS_PATH", str(tmp_path / "journal.json"))
    monkeypatch.setenv("AURORA_AWARENESS_ENABLED", "true")
    monkeypatch.delenv("AURORA_CONVERSATION_ENABLED", raising=False)

    async def run():
        """Start Aurora, wait for a refresh, and stop."""
        await api.start_awareness()
        try:
            return await asyncio.to_thread(refreshed.wait, 10)
        finally:
            await api.stop_awareness()

    case.assertTrue(asyncio.run(run()))


def test_the_keeper_survives_a_failed_refresh(tmp_path, monkeypatch):
    """One bad pass does not end refreshing."""
    again = threading.Event()
    tries = []

    def refresh(_self):
        """Fail once, then work."""
        tries.append(1)
        if len(tries) == 1:
            raise OSError("disk")
        again.set()

    monkeypatch.setattr(RepoShelf, "refresh", refresh)
    monkeypatch.setattr(repo_shelf, "CHECK_SECONDS", 0)

    async def run():
        """Keep the copies until the second try."""
        shelf = RepoShelf(tmp_path)
        shelf.start()
        try:
            return await asyncio.to_thread(again.wait, 10)
        finally:
            await shelf.stop()

    case.assertTrue(asyncio.run(run()))


def test_no_copy_is_swapped_while_one_is_being_read(tmp_path):
    """A refresh waits for whoever holds the lock."""
    seen = []
    shelf = RepoShelf(tmp_path, ("CanonRec",), github({"a.md": b"new"}, seen), clock=lambda: 0.0)
    refreshing = threading.Thread(target=shelf.refresh)
    with shelf.lock:
        refreshing.start()
        refreshing.join(0.2)
        case.assertEqual(seen, [])
    refreshing.join(10)
    case.assertEqual(len(seen), 1)
