"""A crew member's live answer can draw on the simulated station hours they worked."""

import asyncio
import json
import subprocess
import unittest
from pathlib import Path

import pytest

from scripts import refresh_crew_experience as refresher
from src.mesh.experience import EXPERIENCE_FILE, WATCHES_REMEMBERED, describe, load_experience, pack
from src.mesh.live_agents import OpenAILiveAdapter
from src.mesh.manifests import load_manifests
from src.mesh.runtime import MeshRuntime
from tests.test_mesh_runtime_api_surface import copy_mesh_project

CHECK = unittest.TestCase()
ROOT = Path(__file__).resolve().parents[1]
pytestmark = [pytest.mark.unit, pytest.mark.aurora]
THORNE, SHEPARD, ZHAO = "Commander Alex Thorne", "Lt. Commander Maya Shepard", "Dr. Kieran Zhao"


def add_run(orioncore, name, work, events=(), parent="zsh"):
    """Save one simulated run the way ORIONCORE does."""
    folder = orioncore / "reports" / "simulation" / name
    folder.mkdir(parents=True)
    records = [
        {"tick": tick, "agent": agent, "task": task, "note": "✓ COMPLETE" if done else "0.5h left"}
        for tick, agent, task, done in work
    ]
    record = {
        "summary": {"ticks": 4}, "work_records": records, "events": list(events), "task_names": {"H1": "Bay turnover"},
    }
    (folder / "sim_raw.json").write_text(json.dumps(record), encoding="utf-8")
    (folder / "run_meta.json").write_text(json.dumps({"process": {"parent_command": parent}}), encoding="utf-8")


@pytest.fixture(name="orioncore")
def _orioncore(tmp_path):
    """Return a checkout holding one watch, its replay, a test's hour, and a later watch."""
    checkout = tmp_path / "orioncore"
    first = [(0, THORNE, "H1", False), (0, SHEPARD, "H1", False), (1, THORNE, "H1", True), (0, "A Visitor", "H2", True)]
    pairing = {"kind": "swarm_sync", "affected": [THORNE, ZHAO]}
    add_run(checkout, "watch__2026-06-13", first, [pairing])
    add_run(checkout, "watch__2026-06-20", first, [pairing])
    add_run(checkout, "hour__2026-06-24", [(0, ZHAO, "H9", True)], parent="python -m pytest tests/ -q")
    add_run(checkout, "hour__2026-07-04", [(0, ZHAO, "H1", False)])
    subprocess.run(["git", "init", "-q"], cwd=checkout, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x"],
        cwd=checkout, check=True,
    )
    return checkout


def test_each_person_remembers_their_own_part(orioncore):
    """A replay counts once, a test's hour never, and nobody gets another person's work."""
    crew, strangers = refresher.build(orioncore, ROOT)
    CHECK.assertEqual(crew["alex_thorne"], [{
        "date": "2026-06-13", "hours": 4, "finished": ["Bay turnover"], "worked_on": [], "alongside": [ZHAO, SHEPARD],
    }])
    CHECK.assertEqual((crew["maya_shepard"][0]["finished"], crew["maya_shepard"][0]["alongside"]), ([], [THORNE]))
    CHECK.assertEqual([watch["date"] for watch in crew["kieran_zhao"]], ["2026-07-04"])
    CHECK.assertEqual(strangers, {"A Visitor"})


def test_the_file_changes_only_when_somebody_has_new_hours(orioncore, tmp_path):
    """A weekly run with nothing new proposes nothing, and an empty checkout never wipes the file."""
    project = copy_mesh_project(tmp_path / "project")
    CHECK.assertIn("A Visitor", refresher.refresh(orioncore, project))
    CHECK.assertEqual(refresher.refresh(orioncore, project), "")
    with pytest.raises(ValueError):
        refresher.refresh(tmp_path / "empty", project)
    CHECK.assertEqual(load_experience(project), refresher.build(orioncore, ROOT)[0])
    CHECK.assertEqual((project / EXPERIENCE_FILE).read_text(encoding="utf-8").count("Bay turnover"), 1)


def test_a_live_answer_is_given_the_persons_hours(tmp_path, monkeypatch):
    """The model sees that person's watches, marked as simulated, and is told not to make up others."""
    project = copy_mesh_project(tmp_path)
    watch = {"date": "2026-06-13", "hours": 1, "finished": [], "worked_on": ["Bay turnover"], "alongside": [ZHAO]}
    (project / EXPERIENCE_FILE).write_text(json.dumps(pack({"alex_thorne": [watch]})), encoding="utf-8")
    runtime = MeshRuntime(project)
    prompts = []

    class Client:
        """Record the prompt."""

        @property
        def responses(self):
            """Stand in for the client's responses."""
            return self

        def create(self, **request):
            """Answer after noting what was asked."""
            prompts.append(request["input"][0]["content"][0]["text"])
            return type("Response", (), {"output_text": "Yes."})()

    adapter = OpenAILiveAdapter()
    adapter.api_key = "test"
    monkeypatch.setattr(adapter, "_connect", Client)
    runtime.live_adapter = adapter
    for agent in ("alex_thorne", "maya_shepard"):
        asyncio.run(runtime.live_reply(runtime.manifests[agent], "Who did you work with?", []))
    thorne, shepard = prompts
    CHECK.assertIn("a watch of 1 hour: Worked on Bay turnover. Alongside Dr. Kieran Zhao.", thorne)
    CHECK.assertIn("not settled canon", thorne)
    CHECK.assertIn("say you have no record", shepard)
    CHECK.assertNotIn("Bay turnover", shepard)


def test_the_committed_hours_fit_the_mesh():
    """Every person in the file has a terminal agent, and long service stays short to tell."""
    crew = load_experience(ROOT)
    CHECK.assertLessEqual(set(crew), set(load_manifests(ROOT / "config" / "mesh" / "agents")))
    CHECK.assertTrue(crew)
    for watches in crew.values():
        CHECK.assertEqual(len(describe(watches).splitlines()), 1 + min(len(watches), WATCHES_REMEMBERED))
    CHECK.assertEqual(describe([]), "")
