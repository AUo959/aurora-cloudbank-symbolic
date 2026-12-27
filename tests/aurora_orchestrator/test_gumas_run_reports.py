"""Aurora notices finished GUMAS runs from the records they leave."""

import json
import os

import pytest

from simulation.runtime import gumas_run_expectation as expectation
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
    monkeypatch.setattr(reports.expectation, "EXPECTATIONS_DIR", tmp_path / "expectations")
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
    assert "can't use a file" in what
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


TODAY = utc_now().date().isoformat()
MADE_BY = {"repository": "r", "commit": "a" * 40, "clean": True, "command": "c"}
BATTLE_EXPECTED = "aurora-cloudbank-symbolic/simulation/runs/gumas/expectations/battle-1.json"


def _expect(home, steps, place=f"shelf/{BATTLE_EXPECTED}", run_id="battle-1", **measured):
    """Leave a run that took *steps*, and an expectation in which others took 300 to 338."""
    happened = {"summary": "It ended.", "measured": {"victor": "loyalist", "macrosteps": steps, **measured}}
    path = _put(home, f"shelf/{BATTLE}", run_id=run_id, finished_on=TODAY, what_happened=happened)
    others = {seed: {"victor": "loyalist", "macrosteps": 299 + seed} for seed in range(1, 40)}
    expected = expectation.build(
        json.loads(path.read_text(encoding="utf-8")) if not measured else
        {"run_id": run_id, "what_happened": {"measured": {"victor": "loyalist", "macrosteps": steps}}},
        77, others, made_on=TODAY, made_by=MADE_BY,
    )
    target = home / place
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(expectation.dumps(expected), encoding="utf-8")


def test_a_surprising_result_is_raised_with_its_evidence(home):
    _expect(home, 900)
    reading = reports.read_run_records()
    assert reading["compared_with_expectation"] == 1
    readings = _readings(reading)
    concern = "L2.gumas_surprise:battle-1"
    assert live_readings.find_attention(readings) == [concern]
    title, body = noticing.write_notice([concern], [{**readings, "timestamp": "now", "attention": [concern]}])
    assert title == "I noticed a surprising GUMAS result"
    assert "macrosteps was 900, where the middle 90% of the others lay between 301 and 337" in body
    assert "1 of 40 runs are at least this unusual" in body
    assert EXAMPLE["what_decided_it"]["summary"] in body
    assert "It may be luck" in body
    assert noticing.concerns_in(noticing.marks_for([concern])) == [concern]


def test_an_expected_result_is_not_raised_and_an_unmeasured_one_is_not_called_expected(home):
    _expect(home, 320)
    assert live_readings.find_attention(_readings(reports.read_run_records())) == []
    assert reports.for_conversation({})[0]["compared_with_other_seeds"]["surprising"] is False
    (home / f"shelf/{BATTLE_EXPECTED}").unlink()
    assert reports.read_run_records()["compared_with_expectation"] == 0
    assert reports.for_conversation({})[0]["compared_with_other_seeds"] == "not measured"


def test_an_expectation_for_an_earlier_result_is_not_used(home):
    _expect(home, 900, rebel_ships_out=3)  # the record was corrected after the expectation was made
    reading = reports.read_run_records()
    assert reading["surprising"] == {}
    assert reading["unreadable"] == ["battle-1: the expectation was made for an earlier result"]


def test_a_surprise_stays_open_only_while_it_cannot_be_read():
    concern = "L2.gumas_surprise:battle-1"
    assert live_readings.find_attention(_readings(None), [concern]) == [concern]
    assert live_readings.find_attention(_readings({"surprising": {}}), [concern]) == []


def test_a_study_is_compared_with_the_expectation_in_its_folder(home):
    _expect(home, 900, place="shelf/Aurora_ORIONCORE_Directory_Main/reports/analysis/gumas_x/run_expectation.json")
    assert list(reports.read_run_records()["surprising"]) == ["battle-1"]
