"""The canon index builder reads one pinned CanonRec commit."""

from __future__ import annotations

import subprocess

import pytest

from scripts import build_canon_l1_index as builder

pytestmark = pytest.mark.unit
RECORD = """---
entity_id: "ORION.ENTITY.9001"
name: "Test Person"
display_name: "Test Person"
role: "Tester"
division: "Testing"
certainty: "CANON"
{status}---
"""


def _commit(repo, status):
    folder = repo / "canon" / "L1" / "characters"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "ORION.ENTITY.9001__test-person.md").write_text(RECORD.format(status=status), encoding="utf-8")
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", *identity, "commit", "-qm", "x"], cwd=repo, check=True)


INDEX = {"authority": {"source_dir": "canon/L1/characters", "revision": "old"}, "count": 0, "characters": []}


def test_index_reads_the_commit_and_not_the_working_tree(tmp_path):
    _commit(tmp_path, 'status: "CONFIRMED"\n')
    for path in (tmp_path / "canon" / "L1" / "characters").iterdir():
        path.write_text("edited later", encoding="utf-8")
    index = builder.build(INDEX, tmp_path, "HEAD")
    assert index["count"] == 1
    assert index["characters"][0]["record_status"] == "CONFIRMED"
    assert len(index["authority"]["revision"]) == 40


def test_a_record_without_a_status_is_refused(tmp_path):
    _commit(tmp_path, "")
    with pytest.raises(ValueError, match="lacks status"):
        builder.build(INDEX, tmp_path, "HEAD")
