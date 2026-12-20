"""Collected checks for the recovered Responses attribution fixture.

The replay itself needs the archived harness (see the fixture README), so it
stays a CLI. These two checks need no archive and run under normal pytest.
"""

import importlib.util
import json
import pathlib
import sys

_FIXTURE_DIR = pathlib.Path(__file__).parent / "fixtures" / "responses_attribution_recovery"
_SPEC = importlib.util.spec_from_file_location(
    "responses_attribution_verify_replay", _FIXTURE_DIR / "verify_replay.py"
)
verify_replay = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(verify_replay)
main = verify_replay.main


def test_fixture_has_the_expected_replay_vectors():
    """Check the recovered contract without needing the archival Git object."""
    fixture_path = _FIXTURE_DIR / "responses_attribution.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert fixture["schema_version"] == 1
    assert fixture["source"]["revision"] == "53cc3a88b9f104f5eb6aab938cb6de88420e89aa"
    cases = fixture["cases"]
    expected = {
        "child_read_preserves_attribution": ("completed_candidate", "/root/worker", None),
        "legacy_root_attribution_and_coordination": ("completed_candidate", "/root", None),
        "undeclared_tool_fails_closed": ("failed", None, "tool_not_allowed"),
        "unknown_snapshot_section_fails_closed": ("failed", None, "section_not_allowed"),
        "duplicate_call_fails_closed": ("failed", None, "tool_budget_or_duplicate"),
    }
    assert len(cases) == len(expected)
    assert {
        case["id"]: (
            case["expect"]["status"],
            case["expect"].get("tool_agent"),
            case["expect"].get("error"),
        )
        for case in cases
    } == expected
    assert all(case["frames"] and all(case["frames"]) for case in cases)


def test_cli_rejects_nonmatching_archive_before_execution(tmp_path, monkeypatch, capsys):
    """Exercise the digest boundary without obtaining or executing the archive."""
    import pytest

    archive = tmp_path / "untrusted.py"
    archive.write_text('raise RuntimeError("unexpected archive execution")\n', encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [__file__, str(archive)])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert "archive does not match the pinned source digest" in capsys.readouterr().err
