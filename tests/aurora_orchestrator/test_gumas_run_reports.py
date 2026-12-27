"""Aurora notices finished GUMAS runs from the records they leave."""

import json
import os

import pytest

from simulation.runtime.gumas_run_record import RECORDS_DIR
from src.aurora_orchestrator import gumas_run_reports as reports
from src.aurora_orchestrator import live_readings, noticing
from src.aurora_orchestrator.autonomous_orchestrator import AuroraOrchestrator
from src.aurora_orchestrator.awareness_journal import AwarenessJournal
from src.core.time_utils import utc_now

EXAMPLE = json.loads((RECORDS_DIR / "GUMAS.RUN0_AND_CONTROLS.json").read_text(encoding="utf-8"))
STUDY = "Aurora_ORIONCORE_Directory_Main/reports/analysis/gumas_study_20261227/run_record.json"
BATTLE = "aurora-cloudbank-symbolic/simulation/runs/gumas/records/battle.json"


@pytest.fixture(name="home")
def home_fixture(tmp_path, monkeypatch):
    """Give Aurora an empty built-in folder and an empty shelf."""
    monkeypatch.setattr(reports, "RECORDS_DIR", tmp_path / "built_in")
    monkeypatch.setenv(reports.SHELF_SETTING, str(tmp_path / "shelf"))
    return tmp_path


def _put(home, place, **changes):
    path = home / place
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**EXAMPLE, **changes}), encoding="utf-8")
    os.utime(path, ns=(len(str(changes)), path.stat().st_mtime_ns))
    return path


def test_runs_come_from_the_shelf_without_a_redeploy(home):
    assert reports.read_run_records() is None
    _put(home, f"shelf/{BATTLE}", run_id="battle-1", finished_on="2026-12-20")
    _put(home, f"shelf/{STUDY}", run_id="study-1", finished_on="2026-12-27")
    reading = reports.read_run_records()
    assert reading["recorded"] == 2
    assert reading["newest"]["run_id"] == "study-1"
    assert reading["newest"]["what_happened"] == EXAMPLE["what_happened"]["summary"]
    assert reading["newest"]["what_decided_it"] == EXAMPLE["what_decided_it"]["summary"]


def test_the_shelf_copy_replaces_the_built_in_one(home):
    _put(home, "built_in/battle.json", run_id="battle-1", title="Old")
    _put(home, f"shelf/{BATTLE}", run_id="battle-1", title="New")
    runs, problems = reports.read_runs()
    assert [run.record["title"] for run in runs] == ["New"]
    assert problems == {}


def test_a_broken_record_is_named_and_raised(home):
    _put(home, "built_in/battle.json", run_id="battle-1")
    _put(home, f"shelf/{STUDY}", run_id="study-1", canon_promotion=True)
    reading = reports.read_run_records()
    assert reading["recorded"] == 1
    assert reading["unreadable"] == [f"{STUDY}: canon_promotion is not false"]
    readings = _readings(reading)
    assert live_readings.find_attention(readings) == ["L2.gumas_record_unreadable"]
    what, evidence, _ = noticing.describe("L2.gumas_record_unreadable", readings)
    assert "can't read the record" in what
    assert STUDY in evidence


def test_failed_checks_are_raised_only_while_the_run_is_recent(home):
    _put(home, "built_in/old.json", run_id="old-run", finished_on="2026-01-01", checks_passed=False)
    assert live_readings.find_attention(_readings(reports.read_run_records())) == []
    _put(home, "built_in/new.json", run_id="new-run", finished_on=utc_now().date().isoformat(), checks_passed=False)
    reading = reports.read_run_records()
    assert reading["checks_failed"] == ["new-run"]
    assert live_readings.find_attention(_readings(reading)) == ["L2.gumas_record_checks_failed"]


def _readings(records):
    return {
        "layers": {
            "L1": {"station": None},
            "L2": {"gumas_runs": None, "gumas_run_records": records},
            "L3": {"drift": None, "ethics": None},
        },
        "platform": {},
    }


def test_the_loop_notices_each_run_once_even_across_a_restart(home):
    path = home / "journal.json"
    _put(home, f"shelf/{BATTLE}", run_id="battle-1")
    first = AuroraOrchestrator(journal=AwarenessJournal(path))
    seen = first._awareness_cycle()["new_gumas_runs"]
    assert [run["run_id"] for run in seen] == ["battle-1"]
    assert seen[0]["what_decided_it"] == EXAMPLE["what_decided_it"]["summary"]
    assert first._awareness_cycle()["new_gumas_runs"] == []

    (home / f"shelf/{BATTLE}").unlink()  # a fresh machine starts with an empty shelf
    second = AuroraOrchestrator(journal=AwarenessJournal(path))
    assert second._awareness_cycle()["new_gumas_runs"] == []
    _put(home, f"shelf/{BATTLE}", run_id="battle-1")
    _put(home, f"shelf/{STUDY}", run_id="study-1")
    assert [run["run_id"] for run in second._awareness_cycle()["new_gumas_runs"]] == ["study-1"]


def test_a_revised_record_is_noticed_again(home):
    loop = AuroraOrchestrator(journal=AwarenessJournal(home / "journal.json"))
    _put(home, f"shelf/{BATTLE}", run_id="battle-1")
    loop._awareness_cycle()
    _put(home, f"shelf/{BATTLE}", run_id="battle-1", title="Corrected after review")
    assert [run["run_id"] for run in loop._awareness_cycle()["new_gumas_runs"]] == ["battle-1"]


def test_a_journal_from_before_run_records_is_kept(tmp_path):
    path = tmp_path / "journal.json"
    old = {"schema": "aurora.awareness_journal.v1", "first_awake": "then", "awakenings": 4, "total": 9,
           "observations": [{"attention": []}]}
    path.write_text(json.dumps(old), encoding="utf-8")
    journal = AwarenessJournal(path)
    assert journal.summary() == {"first_awake": "then", "awakenings": 4, "total": 9}
    assert journal.notice_runs(["a"]) == ["a"]


def test_a_long_memory_never_forgets_runs_still_on_record(tmp_path, monkeypatch):
    monkeypatch.setattr("src.aurora_orchestrator.awareness_journal.MAX_RUNS_NOTICED", 2)
    journal = AwarenessJournal(tmp_path / "journal.json")
    journal.notice_runs(["gone-1", "gone-2"])
    assert journal.notice_runs(["a", "b", "c"]) == ["a", "b", "c"]
    assert journal.notice_runs(["a", "b", "c"]) == []
    assert list(journal.data["runs_noticed"]) == ["a", "b", "c"]


def test_conversation_gets_whole_records_with_their_place(home):
    _put(home, f"shelf/{BATTLE}", run_id="battle-1")
    key = reports.read_runs()[0][0].key
    [run] = reports.for_conversation({key: "2026-12-27T10:00:00+00:00"})
    assert run["source"] == BATTLE
    assert run["first_noticed"] == "2026-12-27T10:00:00+00:00"
    assert run["replay"] == EXAMPLE["replay"]
