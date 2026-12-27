#!/usr/bin/env python3
"""Propose a refresh of the station state, checked against CanonRec, for review."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # nosec B404 - fixed gh and git argv; no shell or eval.
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from simulation.l1_population import load_sources, state_population  # noqa: E402

STATE_PATH = ".aurora/SIMULATION_STATE.json"
BASELINE_PATH = "config/l1_runtime_baseline.json"
CONTEXT_PATH = "AURORA_CONTEXT.json"
CHARACTERS = "canon/L1/characters"
PIN_PATH = "deploy/aurora-home/canon.pin"
REGISTRY = "repos/AUo959/Aurora_ORIONCORE_Directory_Main/contents/catalog/repo_registry.yaml"
WATCHED_CANON = ("canon/AURORA.md", "canon/L1/station/STATION_PURPOSE_DEFINITION.md")
OWN_TITLE = "chore(simulation): refresh the station state"
UNKNOWN_FIELDS = (
    "simulation.status",
    "station_infrastructure.operational_status",
    "population.current_human_crew_complement",
    "quantum_cycle.current_cycle",
    "system_status.csrf_coverage",
    "system_status.input_validation_coverage",
    "system_status.logging_coverage",
)
PR_LIMIT = 1000
TITLE_LIMIT = 160


def gh(*args: str) -> str:
    """Return the output of a GitHub CLI command, raising if it fails."""
    return subprocess.run(  # nosec B603 B607
        ["gh", *args], check=True, capture_output=True, text=True, cwd=ROOT
    ).stdout


def git(repo_dir: Path, *args: str) -> str:
    """Return the output of a git command run inside a checkout, raising if it fails."""
    return subprocess.run(  # nosec B603 B607
        ["git", *args], check=True, capture_output=True, text=True, cwd=repo_dir
    ).stdout


def commit_id(value: str) -> str:
    """Accept only a full commit id."""
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError("Expected a full commit id")
    return value


def repository() -> str:
    """Name the repository the workflow runs in."""
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("GITHUB_REPOSITORY must identify the workflow repository")
    return repo


def parse_time(value: str) -> datetime:
    """Read an ISO timestamp that may end in Z."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def front_matter(text: str) -> dict[str, str]:
    """Read the quoted top-level fields of a canon record."""
    parts = text.split("---", 2)
    block = parts[1] if len(parts) == 3 else ""
    return dict(re.findall(r'^([a-z_]+): "([^"\n]*)"$', block, re.MULTILINE))


def load_characters(canon: Path) -> dict[str, dict[str, str]]:
    """Index the L1 character records by entity id."""
    records = [front_matter(p.read_text(encoding="utf-8")) for p in sorted((canon / CHARACTERS).glob("*.md"))]
    return {r["entity_id"]: r for r in records if "entity_id" in r}


def seats(state: dict[str, Any]) -> dict[str, dict[str, str]]:
    """List the senior seats the station state names."""
    command = state["command_structure"]
    found = {key: command[key] for key in ("station_commander", "executive_officer")}
    found.update({f"{name} head": unit["head"] for name, unit in command["departments"].items()})
    return found


def check_seat(label: str, seat: dict[str, str], characters: dict[str, dict[str, str]]) -> list[str]:
    """Describe each way a seat disagrees with canon."""
    ref = seat["canon_ref"]
    record = characters.get(ref)
    if record is None:
        return [f"{label}: CanonRec has no character record {ref}"]
    problems = [
        f"{label}: {field} is '{seat[field]}' here but '{record.get(field)}' in {ref}"
        for field in ("name", "role")
        if seat[field] != record.get(field)
    ]
    problems += [
        f"{label}: {other} ({r.get('name')}) also holds the role '{seat['role']}'"
        for other, r in characters.items()
        if other != ref and r.get("role") == seat["role"]
    ]
    return problems


def definition_baseline(state: dict[str, Any]) -> str:
    """Return the CanonRec commit a person last reconciled the definitions with."""
    review = state["state_review"]
    return commit_id(review.get("definitions_reconciled_commit", review["canonrec_commit"]))


def canon_findings(state: dict[str, Any], canon: Path, commit: str) -> list[str]:
    """Compare the seats with canon and note changes to the watched definitions."""
    characters = load_characters(canon)
    if not characters:
        raise ValueError("No character records found in the CanonRec checkout")
    findings = [p for label, seat in seats(state).items() for p in check_seat(label, seat, characters)]
    findings += [f"{path} is missing from CanonRec" for path in WATCHED_CANON if not (canon / path).is_file()]
    baseline = definition_baseline(state)
    changed = git(canon, "diff", "--name-only", baseline, commit, "--", *WATCHED_CANON).split()
    return findings + [
        f"{path} changed since {baseline[:7]}. Check location, purpose and authority here, "
        "then set state_review.definitions_reconciled_commit to the commit you checked"
        for path in changed
    ]


def registered_canon(registry: str) -> str:
    """Read the CanonRec commit from the text of ORIONCORE's repository registry."""
    entry = re.search(r"^- name: CanonRec\n((?:[ \t].*\n)+)", registry, re.MULTILINE)
    found = re.search(r"^  head_sha: (\S+)$", entry.group(1), re.MULTILINE) if entry else None
    if found is None:
        raise ValueError("ORIONCORE's registry has no CanonRec commit")
    return commit_id(found.group(1))


def move_pin(text: str, commit: str) -> str:
    """Point Aurora's canon copy at the registered commit."""
    updated, count = re.subn(r"^CANONREC=[0-9a-f]{40}$", f"CANONREC={commit}", text, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("canon.pin must hold exactly one CANONREC commit")
    return updated


def pin_note(before: str, after: str) -> str:
    """Tell the reviewer whether Aurora's canon copy moves and what that still needs."""
    if before == after:
        return "\n## Aurora's copy of canon\n\nThe pin already matches ORIONCORE's registry.\n"
    return (
        "\n## Aurora's copy of canon\n\n"
        f"`{PIN_PATH}` moves to the CanonRec commit in ORIONCORE's registry. "
        "Merging does not update the running Aurora; that needs a redeploy.\n"
    )


def merged_work(prs: list[dict[str, Any]], since: datetime) -> dict[str, Any]:
    """Split newly merged pull requests into listed work and a dependency count."""
    if len(prs) >= PR_LIMIT:
        raise ValueError("Too many merged pull requests to list completely")
    new = [p for p in prs if parse_time(p["mergedAt"]) > since and not p["title"].startswith(OWN_TITLE)]
    work = [p for p in new if "dependabot" not in p["author"]["login"]]
    return {
        "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pull_requests": [
            {"number": p["number"], "title": " ".join(p["title"].split())[:TITLE_LIMIT], "merged": p["mergedAt"][:10]}
            for p in sorted(work, key=lambda p: p["mergedAt"])
        ],
        "dependency_updates": len(new) - len(work),
    }


def fetch_prs(since: datetime) -> list[dict[str, Any]]:
    """Ask GitHub for pull requests merged on or after the last review day."""
    query = f"merged:>={since:%Y-%m-%d}"
    return json.loads(gh(
        "pr", "list", "--state", "merged", "--search", query,
        "--limit", str(PR_LIMIT), "--json", "number,title,mergedAt,author",
    ))


def refresh(state: dict[str, Any], commit: str, findings: list[str], work: dict[str, Any], now: str) -> None:
    """Record the review and recount people; never change a seat, status or other claim."""
    state["last_updated"] = now
    baseline = json.loads((ROOT / BASELINE_PATH).read_text(encoding="utf-8"))
    state["population"] = state_population(baseline, load_sources())
    review = state["state_review"]
    review["definitions_reconciled_commit"] = definition_baseline(state)  # Only a person advances this.
    review.update({"reviewed_at": now, "canonrec_commit": commit, "open_canon_findings": findings})
    review["merged_since_last_review"] = work
    if not findings:
        state["command_structure"]["source"] = f"CanonRec {CHARACTERS} at {commit[:7]}"


def still_unknown(state: dict[str, Any]) -> list[str]:
    """Name the watched fields that still have no source."""
    names = []
    for path in UNKNOWN_FIELDS:
        section, key = path.split(".")
        if state[section][key] in (None, "UNKNOWN"):
            names.append(path)
    return names


def pr_body(state: dict[str, Any], repo: str) -> str:
    """Write the pull request description for the owner."""
    review = state["state_review"]
    findings, work = review["open_canon_findings"], review["merged_since_last_review"]
    items = [
        f"- {repo}#{p['number']} `{p['title'].replace('`', '')}` ({p['merged']})" for p in work["pull_requests"]
    ]
    return "\n".join([
        "Scheduled refresh of the station state. **For Travis to approve; nothing merges this automatically.**",
        "",
        "## Canon check",
        "",
        f"Compared with CanonRec `{review['canonrec_commit'][:7]}`.",
        "",
        *([f"- **Needs a decision:** {f}" for f in findings] or ["- Senior staff match. No disagreements found."]),
        "",
        "This refresh never edits staff, location or purpose. A disagreement is reported here for a person to settle.",
        "",
        f"## Merged since {work['since'][:10]}",
        "",
        *(items or ["- Nothing besides dependency updates."]),
        f"- Dependency updates: {work['dependency_updates']}",
        "",
        "## Still unknown",
        "",
        *([f"- `{name}`" for name in still_unknown(state)] or ["- None of the watched fields."]),
        "",
        "Fleet, station systems and other design sections are carried forward and were not checked.",
        "",
    ])


def update_context(text: str, now: str) -> str:
    """Keep the onboarding file's copy of the date in step."""
    updated, count = re.subn(r'("state_last_updated": ")[^"]*"', rf'\g<1>{now[:10]}"', text)
    if count != 1:
        raise ValueError("AURORA_CONTEXT.json must hold exactly one state_last_updated")
    return updated


def main() -> None:
    """Refresh the files and write the pull request description."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--canon", type=Path, required=True, help="CanonRec checkout with full history")
    parser.add_argument("--body", type=Path, required=True, help="where to write the description")
    parser.add_argument("--min-age-days", type=int, default=5, help="do nothing if reviewed more recently")
    args = parser.parse_args()
    state_file, context_file = ROOT / STATE_PATH, ROOT / CONTEXT_PATH
    state = json.loads(state_file.read_text(encoding="utf-8"))
    since, now = parse_time(state["state_review"]["reviewed_at"]), datetime.now(timezone.utc)
    if (now - since).days < args.min_age_days:
        print(f"Reviewed {(now - since).days} days ago; nothing to propose yet.")
        return
    repo = repository()
    commit = commit_id(git(args.canon, "rev-parse", "HEAD").strip())
    findings = canon_findings(state, args.canon, commit)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    refresh(state, commit, findings, merged_work(fetch_prs(since), since), stamp)
    context = update_context(context_file.read_text(encoding="utf-8"), stamp)
    pin_file = ROOT / PIN_PATH
    pin = pin_file.read_text(encoding="utf-8")
    moved = move_pin(pin, registered_canon(gh("api", REGISTRY, "-H", "Accept: application/vnd.github.raw+json")))
    state_file.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    context_file.write_text(context, encoding="utf-8")
    pin_file.write_text(moved, encoding="utf-8")
    args.body.write_text(pr_body(state, repo) + pin_note(pin, moved), encoding="utf-8")
    print(f"Refreshed against CanonRec {commit[:7]} with {len(findings)} finding(s).")


if __name__ == "__main__":
    main()
