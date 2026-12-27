"""The record a finished GUMAS run leaves, and the committed records Aurora reads."""

import copy
import json
from pathlib import Path

import pytest

from simulation.runtime import gumas_battle_record as battle
from simulation.runtime import gumas_run_record as contract

RUN0 = contract.ROOT / "simulation/runs/gumas/GUMAS__EVIDENCE__RUN0_AND_CONTROLS__v1.0__2026-11-28.json"
RUN0_RECORD = contract.RECORDS_DIR / "GUMAS.RUN0_AND_CONTROLS.json"
COMMIT = "a" * 40


def _outcome(mode="rout", victor="loyalist", routed=("rebel",)):
    return {"termination_mode": mode, "victor_side_id": victor, "routed_side_ids": list(routed)}


def _battle(outcome):
    """Build a run's metadata and final Phase-8 state as the runner hands them over."""
    side = {"vessels": 19, "disposition": {"destroyed": 12, "disabled": 3, "combat_capable": 4}}
    rebel = {"vessels": 19, "disposition": {"destroyed": 15, "disabled": 2, "combat_capable": 2}}
    meta = {
        "scenario_id": "SIM-L2-TEST-001", "evidence_grade": True, "mode": "exploratory",
        "identities": {"run_identity_sha256": "b" * 64},
        "outcome": {
            "terminal_outcome": outcome, "macrosteps": 288, "final_elapsed_ms": 2_880_000, "weapon_attempts": 783,
            "sides": {"loyalist": side, "rebel": rebel}, "final_state_sha256": "c" * 64,
            "ledger_chain_sha256": "d" * 64,
        },
    }
    rout = {
        "loyalist": {"break_pressure_q1000": 500, "rout_threshold_q1000": 700, "margin_over_opponent_q1000": -290,
                     "breaking_since_elapsed_ms": None},
        "rebel": {"break_pressure_q1000": 790, "rout_threshold_q1000": 700, "margin_over_opponent_q1000": 290,
                  "breaking_since_elapsed_ms": 2_760_000},
    }
    run = {
        "final_resolution": {"elapsed_ms": 2_880_000, "rout_by_side": rout},
        "flagship_lost_at_ms": {"loyalist": None, "rebel": 2_580_000},
    }
    return meta, run


def _record(outcome=None):
    meta, run = _battle(outcome or _outcome())
    return battle.asymmetric_battle_record(
        meta, run, finished_on="2026-12-27", title="Test battle", command="python -m battle",
        inputs={"seed_u64": "7"}, code=(COMMIT, True),
    )


@pytest.mark.unit
def test_a_battle_record_says_what_happened_what_decided_it_and_how_to_replay():
    record = _record()
    assert record["what_happened"]["summary"] == (
        "The loyalist side won by rout after 48.0 min of battle time; "
        "loyalist lost 15 of 19 ships; rebel lost 17 of 19 ships."
    )
    decided = record["what_decided_it"]
    assert decided["basis"] == "engine_rule"
    assert "790 against a limit of 700" in decided["summary"]
    assert "stayed over for 120 seconds" in decided["summary"]
    assert "The rebel flagship left action at 43.0 min." in decided["summary"]
    assert "The loyalist flagship never left action." in decided["summary"]
    assert record["replay"]["commit"] == COMMIT
    assert record["replay"]["expect"]["final_state_sha256"] == "c" * 64
    assert record["grade"] == "exploratory"
    assert record["limits"] == [battle.ONE_BATTLE]


@pytest.mark.unit
def test_a_battle_nobody_won_names_no_victor():
    record = _record(_outcome("standoff_stalemate", None, ()))
    assert record["what_happened"]["summary"].startswith("No side won; the battle ended in standoff stalemate")
    assert record["what_decided_it"]["summary"].startswith("The engine's standoff stalemate rule ended it.")


@pytest.mark.unit
@pytest.mark.parametrize("change, problem", [
    ({"canon_promotion": True}, "canon_promotion"),
    ({"canon_status": "canon"}, "canon_status"),
    ({"layer": "L1"}, "layer"),
    ({"schema": "aurora.gumas_run_record.v2"}, "schema"),
    ({"run_id": "../escape"}, "run_id"),
    ({"finished_on": "yesterday"}, "finished_on"),
    ({"title": "x" * 601}, "title"),
    ({"checks_passed": "yes"}, "checks_passed"),
    ({"evidence": [{"repository": "r", "path": "p", "sha256": "short"}]}, "evidence.sha256"),
    ({"extra": 1}, "fields"),
])
def test_a_record_outside_the_contract_is_refused(change, problem):
    with pytest.raises(contract.RunRecordError, match=problem):
        contract.validate({**_record(), **change})


@pytest.mark.unit
@pytest.mark.parametrize("part, value, problem", [
    ("what_decided_it", {"basis": "felt_right"}, "basis"),
    ("what_happened", {"measured": {"a": {"nested": 1}}}, "nested"),
    ("replay", {"commit": "main"}, "commit"),
])
def test_a_broken_part_is_refused(part, value, problem):
    record = copy.deepcopy(_record())
    record[part].update(value)
    with pytest.raises(contract.RunRecordError, match=problem):
        contract.validate(record)


@pytest.mark.unit
def test_published_records_read_back_the_same(tmp_path):
    record = _record()
    assert contract.load(contract.publish(record, tmp_path / "records")) == record


@pytest.mark.unit
@pytest.mark.parametrize("content", ["not json", "[]", " " * (contract.MAX_BYTES + 1)])
def test_unusable_files_are_refused(tmp_path, content):
    path = tmp_path / "bad.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(contract.RunRecordError):
        contract.load(path)


@pytest.mark.unit
def test_run0_record_matches_its_committed_evidence():
    """When this fails, run: controls_cli.py record <the evidence file>."""
    assert contract.load(RUN0_RECORD) == battle.load_controls_record(RUN0)


@pytest.mark.unit
def test_run0_record_names_a_failed_control():
    evidence = json.loads(RUN0.read_text(encoding="utf-8"))
    evidence["controls"]["B"]["passed"] = False
    evidence["all_controls_passed"] = False
    record = battle.controls_record(evidence, RUN0)
    assert record["checks_passed"] is False
    assert record["what_happened"]["summary"].endswith("2 of 3 controls passed; failed: B.")


@pytest.mark.unit
@pytest.mark.parametrize("path", sorted(contract.RECORDS_DIR.glob("*.json")), ids=lambda path: path.stem)
def test_committed_records_are_valid_and_in_stable_form(path: Path):
    record = contract.load(path)
    assert path.stem == record["run_id"]
    assert path.read_text(encoding="utf-8") == contract.dumps(record)


@pytest.mark.unit
def test_flagship_losses_keep_the_first_time():
    from simulation.runtime.gumas_asymmetric.run import _note_flagship_losses

    lost_at = {}
    for elapsed, rebel_lost in ((10, False), (20, True), (30, False), (40, True)):
        shocks = {"loyalist": {"command_node_lost": False}, "rebel": {"command_node_lost": rebel_lost}}
        _note_flagship_losses(lost_at, {"elapsed_ms": elapsed, "shock_by_side": shocks})
    assert lost_at == {"loyalist": None, "rebel": 20}
