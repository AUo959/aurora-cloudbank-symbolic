"""What a finished GUMAS run was expected to give, and when its result counts as surprising."""

import json
import random
from pathlib import Path
from types import SimpleNamespace

import pytest

from simulation.runtime import gumas_run_expectation as expectation
from simulation.runtime.gumas_asymmetric import other_seeds
from simulation.runtime.gumas_run_record import RECORDS_DIR, RunRecordError, load

MADE_BY = {"repository": "r", "commit": "a" * 40, "clean": True, "command": "c"}


def _run(**measured):
    return {"run_id": "battle-1", "what_happened": {"summary": "It ended.", "measured": measured}}


def _expected(record, others):
    return expectation.build(
        record, 1_000_000, dict(enumerate(others)), made_on="2026-12-27", made_by=MADE_BY
    )


def _compare(record, others):
    return expectation.compare(record, _expected(record, others))


@pytest.mark.unit
def test_a_rare_winner_is_surprising():
    record = _run(victor="rebel", steps=300)
    result = _compare(record, [{"victor": "loyalist", "steps": 290 + index % 20} for index in range(39)])
    assert result["surprising"] is True
    assert (result["runs_at_least_this_unusual"], result["runs_compared"]) == (1, 40)
    assert result["stands_out"] == [{"measure": "victor", "value": "rebel", "others_with_this_value": 0}]


@pytest.mark.unit
def test_an_even_contest_has_no_surprising_winner():
    others = [{"victor": "rebel" if index % 2 else "loyalist"} for index in range(39)]
    result = _compare(_run(victor="rebel"), others)
    assert (result["surprising"], result["stands_out"]) == (False, [])


@pytest.mark.unit
def test_measures_that_never_vary_decide_nothing():
    result = _compare(_run(turns=40, ended_by=None), [{"turns": 40, "ended_by": None}] * 39)
    assert result["surprising"] is False
    assert result["runs_at_least_this_unusual"] == 40


@pytest.mark.unit
def test_many_measures_do_not_raise_the_false_alarm_rate():
    """Draw the recorded run from the same source as the others: at most 1 in 20 may be called surprising."""
    draw = random.Random(20261227)
    alarms = 0
    for _ in range(1000):
        runs = [{f"m{index}": draw.expovariate(1) for index in range(12)} for _ in range(40)]
        alarms += _compare(_run(**runs[0]), runs[1:])["surprising"]
    assert 25 <= alarms <= 72  # 5% of 1000, give or take about three standard errors


@pytest.mark.unit
def test_an_expectation_reads_back_the_same(tmp_path):
    expected = _expected(_run(victor="rebel", share=0.5), [{"victor": None, "share": 0.25}] * 19)
    assert expectation.load(expectation.publish(expected, tmp_path / "expectations")) == expected


@pytest.mark.unit
@pytest.mark.parametrize("change, problem", [
    ({"schema": "aurora.gumas_run_record.v1"}, "schema"),
    ({"layer": "L1"}, "layer"),
    ({"canon_status": "canon"}, "canon_status"),
    ({"basis": "felt_right"}, "basis"),
    ({"seeds": ["1"]}, "enough runs"),
    ({"seeds": ["1"] * 19}, "twice"),
    ({"results": {"steps": [1] * 18}}, "one value for each seed"),
    ({"results": {"steps": [[1]] * 19}}, "nested"),
    ({"results": {"steps": [float("nan")] * 19}}, "out of range"),
    ({"made_by": {**MADE_BY, "commit": "main"}}, "commit"),
    ({"extra": 1}, "fields"),
])
def test_an_expectation_outside_the_contract_is_refused(change, problem):
    good = _expected(_run(steps=1), [{"steps": 1}] * 19)
    with pytest.raises(RunRecordError, match=problem):
        expectation.validate({**good, **change})


@pytest.mark.unit
def test_an_expectation_is_only_used_for_its_own_result():
    record = _run(steps=1)
    expected = _expected(record, [{"steps": 1}] * 19)
    with pytest.raises(RunRecordError, match="another run"):
        expectation.compare({**record, "run_id": "battle-2"}, expected)
    with pytest.raises(RunRecordError, match="earlier result"):
        expectation.compare(_run(steps=2), expected)


@pytest.mark.unit
def test_the_recorded_run_is_kept_out_of_its_own_expectation():
    with pytest.raises(RunRecordError, match="its own"):
        expectation.build(_run(steps=1), 3, {3: {"steps": 1}}, made_on="2026-12-27", made_by=MADE_BY)


@pytest.mark.unit
def test_seeds_follow_from_the_name_of_the_run():
    seeds = other_seeds.seeds_for("battle-1", 39)
    assert seeds == other_seeds.seeds_for("battle-1", 39)
    assert len(set(seeds)) == 39
    assert set(seeds).isdisjoint(other_seeds.seeds_for("battle-2", 39))


@pytest.mark.unit
def test_the_other_battles_use_the_recorded_setup(monkeypatch):
    fought = []

    class Pool:
        """Fight in this process, so no battle has to be real."""

        def __init__(self, _workers):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_problem):
            pass

        def map(self, _measure, tasks, chunksize):
            fought.extend(tasks)
            return [{"steps": 300 + index} for index in range(len(tasks))]

    monkeypatch.setattr(other_seeds.multiprocessing, "get_context", lambda _way: SimpleNamespace(Pool=Pool))
    replay = {"repository": "r", "commit": "a" * 40, "clean": True, "command": "fight", "inputs": {"seed_u64": "7"}}
    setup = ("canon", {"scenario_id": "s"}, "exploratory", {"rebel": "derived"})
    expected = other_seeds.battle_expectation({**_run(steps=310), "replay": replay}, setup, 19)
    assert [task[0] for task in fought] == [setup] * 19
    assert expected["seeds"] == [str(task[1]) for task in fought]
    assert expected["results"] == {"steps": [300 + index for index in range(19)]}
    assert expected["made_by"]["command"] == "fight --expect 19"


@pytest.mark.unit
@pytest.mark.parametrize(
    "path", sorted(expectation.EXPECTATIONS_DIR.glob("*.json")), ids=lambda path: path.stem
)
def test_committed_expectations_fit_their_records(path: Path):
    expected = expectation.load(path)
    assert path.stem == expected["run_id"]
    assert path.read_text(encoding="utf-8") == expectation.dumps(expected)
    assert expectation.compare(load(RECORDS_DIR / path.name), expected)["runs_compared"] == len(expected["seeds"]) + 1
    assert json.loads(path.read_text(encoding="utf-8"))["made_by"]["clean"] is True
