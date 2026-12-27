"""Orion Station's HR department: canon staffing, evidence, privacy and the strategy session."""

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

from modules.hr.consent.store import K_ANONYMITY_THRESHOLD
from modules.hr.department import (
    Candidate,
    DepartmentReading,
    MediationDesk,
    OnboardingDesk,
    StrategySession,
    SurveyAnswer,
    load_department,
    load_org_map,
    read_culture,
    role_need_matrix,
)
from src.agents.crew.vu import Vu

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
RECEIPT = ROOT / "simulation/receipts/ORION_L1__RECEIPT__HR_DEPARTMENT__v1.0__2026-12-27.json"
TODAY = "2026-12-27"


def _reading(**changes):
    values = {"department": "Engineering", "role": "Compiler Engineer", "source": "shift log 12", "as_of": TODAY}
    return DepartmentReading(**{**values, **changes})


def _person(**changes):
    values = {
        "entity_id": "ORION.ENTITY.0056",
        "name": "Tomas Erien",
        "department": "Human Resources",
        "role": "Organizational Architect",
        "capabilities": ("compilers",),
        "source": "assessment 3",
    }
    return Candidate(**{**values, **changes})


def test_every_post_and_the_decider_match_a_crew_record():
    department = load_department()
    crew = {record.entity_id: record for record in load_org_map().crew}
    for post in department.posts:
        assert crew[post.entity_id].name == post.name
        assert (ROOT / f"config/mesh/agents/{post.mesh_agent}.json").is_file()
    assert crew[department.config["decides"]["entity_id"]].name == department.decided_by
    assert {name: department.lead(name).name for name in ("org_map", "onboarding", "mediation", "workforce")} == {
        "org_map": "Tomas Erien",
        "onboarding": "Marla Osei",
        "mediation": "Lior Venn",
        "workforce": "Helena Vu",
    }


def test_the_config_is_pinned_to_the_same_canon_as_the_crew_index():
    index = json.loads((ROOT / "config/canon_l1_character_index.json").read_text(encoding="utf-8"))
    assert index["authority"]["revision"] in load_department().config["canon_source"]


def test_an_unmeasured_role_gets_no_verdict():
    row = role_need_matrix([_reading()])[0]
    assert (row.recommendation, row.priority, row.reasons) == ("measure_first", "none", ())
    assert "workload_utilization" in row.unmeasured


def test_a_zero_reading_is_a_measurement():
    row = role_need_matrix([_reading(uncovered_shifts=0)])[0]
    assert row.recommendation == "no_change"
    assert "uncovered_shifts" not in row.unmeasured


@pytest.mark.parametrize(
    ("candidates", "recommendation", "person"),
    [
        ([], "assess_crew_first", None),
        ([_person()], "reassign", "Tomas Erien"),
        ([_person(department="Engineering")], "promote_acting", "Tomas Erien"),
        ([_person(overloaded=True)], "open_vacancy", None),
        ([_person(capabilities=())], "open_vacancy", None),
    ],
)
def test_people_aboard_come_before_a_vacancy(candidates, recommendation, person):
    reading = _reading(sustained_overtime_hours=10.0, required_capabilities=("compilers",))
    row = role_need_matrix([reading], candidates)[0]
    assert (row.recommendation, row.person) == (recommendation, person)


def test_uncovered_and_unsafe_work_ranks_first():
    rows = role_need_matrix([
        _reading(role="A", workload_utilization=1.2),
        _reading(role="B", workload_utilization=1.2, succession_risk=True),
        _reading(role="C", uncovered_shifts=1),
    ])
    assert [row.role for row in rows] == ["C", "B", "A"]


def test_a_reading_needs_a_source():
    with pytest.raises(ValueError, match="source"):
        _reading(source=" ")


def test_onboarding_needs_evidence_and_enough_done():
    desk = OnboardingDesk()
    assert desk.start("Test Person", "Technician", "Alex Thorne").buddy == "Marla Osei"
    tasks = desk.status("Test Person")["open_tasks"]
    with pytest.raises(ValueError, match="evidence"):
        desk.complete("Test Person", tasks[0], "")
    for task in tasks[:3]:
        desk.complete("Test Person", task, "record 1")
    with pytest.raises(ValueError, match="open pre_arrival tasks"):
        desk.advance("Test Person")
    desk.complete("Test Person", tasks[3], "record 1")
    assert desk.advance("Test Person")["phase"] == "orientation"


def test_onboarding_ends_only_once():
    desk = OnboardingDesk()
    desk.start("Test Person", "Technician", "Alex Thorne")
    for _ in range(5):
        for task in desk.status("Test Person")["open_tasks"]:
            desk.complete("Test Person", task, "record")
        status = desk.advance("Test Person")
    assert status["finished"] is True
    with pytest.raises(ValueError, match="finished"):
        desk.advance("Test Person")


def test_a_party_never_handles_their_own_case():
    desk = MediationDesk()
    assert desk.open(("A", "B"), 2, "words", hour=0).handler == "Lior Venn"
    assert desk.open(("A", "Lior Venn"), 1, "words", hour=0).handler == "Helena Vu"
    assert desk.open(("Helena Vu", "Lior Venn"), 3, "words", hour=0).handler == "Alex Thorne"
    with pytest.raises(ValueError, match="outside"):
        desk.open(("Alex Thorne", "B"), 4, "words", hour=0)


def test_a_case_escalates_on_time_and_closes_on_agreement():
    desk = MediationDesk()
    case = desk.open(("A", "B"), 2, "what A said", hour=0)
    with pytest.raises(ValueError, match="hours left"):
        desk.escalate(case.case_id, hour=23)
    assert desk.escalate(case.case_id, hour=24).handler == "Helena Vu"
    assert desk.agree(case.case_id, "A") is False
    with pytest.raises(ValueError, match="Only a party"):
        desk.agree(case.case_id, "Helena Vu")
    assert desk.agree(case.case_id, "B") is True
    summary = desk.summary()
    assert summary["closed_by_agreement"] == 1
    assert "what A said" not in json.dumps(summary)


def _answers(count, **changes):
    values = {"consented": True, "values": {"transparency": 0.5}}
    return [SurveyAnswer(**{"respondent": f"R{i}", **values, **changes}) for i in range(count)]


def test_culture_hides_small_groups_and_counts_people_once():
    assert load_department().config["culture_survey"]["minimum_group"] == K_ANONYMITY_THRESHOLD
    assert read_culture([]).status == "unmeasured"
    for answers in (_answers(4), _answers(9, consented=False), _answers(9, respondent="one person")):
        report = read_culture(answers)
        assert (report.status, report.respondents, report.scores["transparency"]) == ("unmeasured", None, None)
    report = read_culture(_answers(5))
    assert (report.scores["transparency"], report.concerns) == (0.5, ("transparency",))
    assert report.scores["synergy"] is None


def test_a_strategy_session_ends_with_a_matrix_for_thorne():
    session = StrategySession([_reading(uncovered_shifts=2)])
    assert [turn.speaker for turn in session.open()] == ["Tomas Erien", "Helena Vu"]
    turn = session.raise_idea("We need cyber", department="Security", role="Head of Cybersecurity", as_of=TODAY)
    assert "Julian Markov, Chief Security Officer" in turn.facts["recorded_members"]
    assert "Head of Cybersecurity" in session.ask("Where are we?", "workforce").text
    record = session.close()
    assert [row["role"] for row in record["role_need_matrix"]] == ["Compiler Engineer", "Head of Cybersecurity"]
    assert (record["decided_by"], record["crew_changed"]) == ("Alex Thorne", False)
    with pytest.raises(ValueError, match="ended"):
        session.ask("One more thing", "org_map")


def test_a_voice_can_reword_but_not_change_the_facts():
    plain, voiced = StrategySession(), StrategySession(voice=lambda speaker, text, facts: "Everything is perfect.")
    for session in (plain, voiced):
        session.open()
        session.raise_idea("New lab", department="Robotics", role="Lead", as_of=TODAY)
    assert voiced.turns[-1].text == "Everything is perfect."
    assert voiced.turns[-1].facts == plain.turns[-1].facts
    assert voiced.close()["role_need_matrix"] == plain.close()["role_need_matrix"]


def test_a_candidate_must_be_on_record():
    session = StrategySession()
    session.add_candidate(_person())
    with pytest.raises(KeyError):
        session.add_candidate(_person(name="Nobody Known"))
    with pytest.raises(ValueError, match="ORION.ENTITY.0056"):
        session.add_candidate(_person(entity_id="ORION.ENTITY.0001"))


def _ask_vu(task_type, **context):
    return asyncio.run(Vu().process_request({"task_type": task_type, "context": context}))


def test_vu_reports_unmeasured_welfare_and_workload():
    assert _ask_vu("crew_welfare")["result"]["status"] == "unmeasured"
    assert _ask_vu("cultural_assessment")["result"]["respondents"] is None
    assert _ask_vu("talent_development")["result"]["role_need_matrix"] == []


def test_vu_routes_a_conflict_without_repeating_it():
    answer = _ask_vu("conflict_resolution", parties=["Helena Vu", "B"], severity=3, account="private words")
    assert answer["result"]["handler"] == "Alex Thorne"
    assert "private words" not in json.dumps(answer)
    assert _ask_vu("conflict_resolution", parties=["A", "B"])["success"] is False


def test_vu_plans_onboarding_and_sessions():
    plan = _ask_vu("ethical_onboarding", crew_member="Test Person", role="Technician", manager="Alex Thorne")
    assert plan["result"]["plan"]["completion"] == 0
    ideas = [{"department": "Robotics", "role": "Lead", "why": "New lab"}]
    session = _ask_vu("strategy_session", ideas=ideas)
    assert session["result"]["role_need_matrix"][0]["recommendation"] == "assess_crew_first"


def _script():
    spec = importlib.util.spec_from_file_location("hr_strategy_session", ROOT / "scripts/hr_strategy_session.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_live_session_runs_from_typed_lines(tmp_path, monkeypatch, capsys):
    lines = ["idea Robotics | Lead | New lab\n", "idea broken\n", "ask nobody x\n", "matrix\n", "done\n"]
    monkeypatch.setattr("sys.stdin", iter(lines))
    out = tmp_path / "session.json"
    assert _script().main(["--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["role_need_matrix"][0]["role"] == "Lead"
    assert "Write it as" in capsys.readouterr().out


def test_the_receipt_replays():
    receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
    readings = [
        DepartmentReading(**{**row, "required_capabilities": tuple(row.get("required_capabilities", ()))})
        for row in receipt["readings"]
    ]
    session = StrategySession(readings)
    session.open()
    assert json.loads(json.dumps(session.close())) == receipt["session"]
    assert load_org_map().findings() == receipt["org_map"]
