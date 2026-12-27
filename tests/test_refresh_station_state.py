"""Station state refresh checks; GitHub and git commands are mocked."""

import json
import unittest
from datetime import datetime, timezone

import pytest

from scripts import publish_queue_pr as publisher
from scripts import refresh_station_state as refresher

case = unittest.TestCase()
COMMIT = "b" * 40
NOW = "2026-12-21T12:00:00Z"
SINCE = datetime(2026, 12, 12, 3, 46, 59, tzinfo=timezone.utc)


def live_state():
    """Load the committed station state."""
    return json.loads((refresher.ROOT / refresher.STATE_PATH).read_text(encoding="utf-8"))


def write_record(canon, ref, name, role):
    """Write a minimal canon character record."""
    folder = canon / refresher.CHARACTERS
    folder.mkdir(parents=True, exist_ok=True)
    text = f'---\nentity_id: "{ref}"\nname: "{name}"\nrole: "{role}"\n---\n\n# {name}\n'
    (folder / f"{ref}__{len(list(folder.iterdir()))}.md").write_text(text, encoding="utf-8")


@pytest.fixture(name="canon")
def canon_fixture(tmp_path, monkeypatch):
    """Build a CanonRec checkout that agrees with the station state."""
    for seat in refresher.seats(live_state()).values():
        write_record(tmp_path, seat["canon_ref"], seat["name"], seat["role"])
    for path in refresher.WATCHED_CANON:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("x", encoding="utf-8")
    monkeypatch.setattr(refresher, "git", lambda *argv: "")
    return tmp_path


def pull(number, title, merged, login="AUo959"):
    """Build a merged pull request as gh reports it."""
    return {"number": number, "title": title, "mergedAt": merged, "author": {"login": login}}


def test_matching_canon_has_no_findings(canon):
    """Agreeing seats raise nothing."""
    case.assertEqual(refresher.canon_findings(live_state(), canon, COMMIT), [])


def test_disagreement_is_reported_and_never_applied(canon):
    """A changed officer is a finding; the seat keeps its name."""
    state = live_state()
    seat = state["command_structure"]["executive_officer"]
    before = json.dumps(state["command_structure"])
    for path in (canon / refresher.CHARACTERS).glob(f"{seat['canon_ref']}__*"):
        path.unlink()
    write_record(canon, seat["canon_ref"], "Someone Else", seat["role"])
    findings = refresher.canon_findings(state, canon, COMMIT)
    case.assertEqual(len(findings), 1)
    case.assertIn("Someone Else", findings[0])
    refresher.refresh(state, COMMIT, findings, refresher.merged_work([], SINCE), NOW)
    case.assertEqual(json.dumps(state["command_structure"]), before)
    case.assertIn("Needs a decision", refresher.pr_body(state, "o/r"))


def test_missing_record_and_shared_role_are_reported(canon):
    """A vanished record and a second holder of a role both surface."""
    state = live_state()
    role = state["command_structure"]["executive_officer"]["role"]
    write_record(canon, "ORION.ENTITY.9999", "Second Holder", role)
    state["command_structure"]["station_commander"]["canon_ref"] = "ORION.ENTITY.8888"
    text = " ".join(refresher.canon_findings(state, canon, COMMIT))
    case.assertIn("ORION.ENTITY.9999", text)
    case.assertIn("no character record ORION.ENTITY.8888", text)


def test_changed_definition_is_reported_until_reconciled(canon, monkeypatch):
    """Refreshes keep reporting a definition change until a person moves the baseline."""
    def diff(_canon, *args):
        """Report a change unless the baseline is the inspected commit."""
        return "" if args[2] == args[3] else "canon/AURORA.md\n"

    monkeypatch.setattr(refresher, "git", diff)
    state = live_state()
    for _ in range(2):
        findings = refresher.canon_findings(state, canon, COMMIT)
        case.assertIn("canon/AURORA.md changed", findings[0])
        refresher.refresh(state, COMMIT, findings, refresher.merged_work([], SINCE), NOW)
    state["state_review"]["definitions_reconciled_commit"] = COMMIT
    case.assertEqual(refresher.canon_findings(state, canon, COMMIT), [])


def test_malformed_commit_and_repository_are_refused(monkeypatch):
    """Only full commit ids and owner/name repositories are used."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "--web")
    with pytest.raises(ValueError, match="commit id"):
        refresher.commit_id("--output=x")
    with pytest.raises(ValueError, match="GITHUB_REPOSITORY"):
        refresher.repository()


def test_empty_canon_checkout_fails(tmp_path):
    """No records means a broken checkout, not agreement."""
    state = live_state()
    with pytest.raises(ValueError, match="No character records"):
        refresher.canon_findings(state, tmp_path, COMMIT)


def test_merged_work_starts_after_the_last_review():
    """Older work, refreshes and dependency updates are not listed as work."""
    work = refresher.merged_work([
        pull(1, "feat: before", "2026-12-12T01:00:00Z"),
        pull(2, "feat: after", "2026-12-13T01:00:00Z"),
        pull(3, refresher.OWN_TITLE, "2026-12-14T01:00:00Z"),
        pull(4, "deps: bump", "2026-12-14T01:00:00Z", "app/dependabot"),
    ], SINCE)
    case.assertEqual([p["number"] for p in work["pull_requests"]], [2])
    case.assertEqual(work["dependency_updates"], 1)


def test_truncated_listing_fails(monkeypatch):
    """An incomplete list is never presented as complete."""
    monkeypatch.setattr(refresher, "PR_LIMIT", 1)
    prs = [pull(1, "feat: x", NOW)]
    with pytest.raises(ValueError, match="Too many"):
        refresher.merged_work(prs, SINCE)


def test_refresh_touches_only_dates_and_the_review():
    """Station claims are carried forward untouched."""
    state, before = live_state(), live_state()
    refresher.refresh(state, COMMIT, [], refresher.merged_work([], SINCE), NOW)
    changed = {key for key in state if state[key] != before[key]}
    case.assertLessEqual(changed, {"last_updated", "state_review", "command_structure"})
    case.assertEqual(state["command_structure"]["departments"], before["command_structure"]["departments"])


def test_unknowns_stay_visible_and_titles_stay_inert():
    """The description lists unknowns and keeps titles inside code spans."""
    state = live_state()
    work = refresher.merged_work([pull(7, "x` @someone", NOW)], SINCE)
    refresher.refresh(state, COMMIT, [], work, NOW)
    body = refresher.pr_body(state, "o/r")
    case.assertIn("`station_infrastructure.operational_status`", body)
    case.assertIn("`x @someone`", body)


def test_context_date_is_updated_once():
    """The onboarding file follows the state's date."""
    text = (refresher.ROOT / refresher.CONTEXT_PATH).read_text(encoding="utf-8")
    case.assertIn('"state_last_updated": "2026-12-21"', refresher.update_context(text, NOW))
    with pytest.raises(ValueError, match="exactly one"):
        refresher.update_context("{}", NOW)


def test_recent_review_proposes_nothing(tmp_path, monkeypatch):
    """A fresh review leaves the files alone."""
    monkeypatch.setattr(refresher, "ROOT", tmp_path)
    (tmp_path / ".aurora").mkdir()
    (tmp_path / "AURORA_CONTEXT.json").write_text("{}", encoding="utf-8")
    today = datetime.now(timezone.utc).isoformat()
    (tmp_path / refresher.STATE_PATH).write_text(json.dumps({"state_review": {"reviewed_at": today}}), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["x", "--canon", "c", "--body", str(tmp_path / "b")])
    refresher.main()
    case.assertFalse((tmp_path / "b").exists())


REGISTRY = """repos:
- name: aurora-cloudbank-symbolic-main
  head_sha: {other}
- name: CanonRec
  path: GUMAS_SIM_2.5/CanonRec
  head_sha: {commit}
  notes: head_sha moves with each repin
- name: DuelSim_v2.0
  head_sha: {other}
"""


def test_canon_pin_follows_the_registry():
    """Only the CanonRec entry decides the pin, and the ORIONCORE line is kept."""
    registry = REGISTRY.format(commit=COMMIT, other="c" * 40)
    case.assertEqual(refresher.registered_canon(registry), COMMIT)
    pin = f"# note\nCANONREC={'a' * 40}\nORIONCORE={'d' * 40}\n"
    moved = refresher.move_pin(pin, COMMIT)
    case.assertEqual(moved, f"# note\nCANONREC={COMMIT}\nORIONCORE={'d' * 40}\n")
    case.assertIn("redeploy", refresher.pin_note(pin, moved))
    case.assertIn("already matches", refresher.pin_note(moved, moved))


def test_unreadable_registry_or_pin_is_refused():
    """A missing entry, a placeholder commit or a malformed pin stops the refresh."""
    with pytest.raises(ValueError, match="no CanonRec"):
        refresher.registered_canon("repos:\n- name: Other\n  head_sha: x\n")
    with pytest.raises(ValueError, match="full commit"):
        refresher.registered_canon(REGISTRY.format(commit="~pending~", other="c" * 40))
    with pytest.raises(ValueError, match="exactly one"):
        refresher.move_pin("ORIONCORE=x\n", COMMIT)


def test_committed_pin_can_be_moved():
    """The real canon.pin has the shape the refresh expects."""
    pin = (refresher.ROOT / refresher.PIN_PATH).read_text(encoding="utf-8")
    case.assertIn(f"CANONREC={COMMIT}\n", refresher.move_pin(pin, COMMIT))


def test_proposal_scope_is_limited_to_the_expected_files():
    """The publisher rejects a station state proposal that touches anything else."""
    names = (refresher.STATE_PATH, refresher.CONTEXT_PATH, refresher.PIN_PATH)
    files = [{"filename": name, "status": "modified"} for name in names]
    publisher.validate_files(files, "station-state")
    with pytest.raises(ValueError, match="scope"):
        publisher.validate_files(files + [{"filename": "src/x.py", "status": "modified"}], "station-state")
