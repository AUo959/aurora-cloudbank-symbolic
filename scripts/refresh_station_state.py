#!/usr/bin/env python3
"""Propose a refresh of the station state, checked against CanonRec, for review."""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404 - fixed gh and git argv; no shell or eval.
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = ".aurora/SIMULATION_STATE.json"
CONTEXT_PATH = "AURORA_CONTEXT.json"
CHARACTERS = "canon/L1/characters"
WATCHED_CANON = ("canon/AURORA.md", "canon/L1/station/STATION_PURPOSE_DEFINITION.md")
OWN_TITLE = "chore(simulation): refresh the station state"
UNKNOWN_FIELDS = (
    "simulation.status",
    "station_infrastructure.operational_status",
    "station_infrastructure.current_crew",
    "quantum_cycle.current_cycle",
    "system_status.csrf_coverage",
    "system_status.input_validation_coverage",
    "system_status.logging_coverage",
)
PR_LIMIT = 1000
TITLE_LIMIT = 160


def run(*argv: str) -> str:
    """Return the output of a fixed command, raising if it fails."""
    return subprocess.run(argv, check=True, capture_output=True, text=True).stdout  # nosec B603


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


def canon_findings(state: dict[str, Any], canon: Path, commit: str) -> list[str]:
    """Compare the seats with canon and note changes to the watched definitions."""
    characters = load_characters(canon)
    if not characters:
        raise ValueError("No character records found in the CanonRec checkout")
    findings = [p for label, seat in seats(state).items() for p in check_seat(label, seat, characters)]
    findings += [f"{path} is missing from CanonRec" for path in WATCHED_CANON if not (canon / path).is_file()]
    previous = state["state_review"]["canonrec_commit"]
    changed = run("git", "-C", str(canon), "diff", "--name-only", previous, commit, "--", *WATCHED_CANON)
    findings += [f"{path} changed since the last review; check location, purpose and authority" for path in changed.split()]
    return findings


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


def fetch_prs(repo: str, since: datetime) -> list[dict[str, Any]]:
    """Ask GitHub for pull requests merged on or after the last review day."""
    query = f"merged:>={since:%Y-%m-%d}"
    return json.loads(run(
        "gh", "pr", "list", "--repo", repo, "--state", "merged", "--search", query,
        "--limit", str(PR_LIMIT), "--json", "number,title,mergedAt,author",
    ))


def refresh(state: dict[str, Any], commit: str, findings: list[str], work: dict[str, Any], now: str) -> None:
    """Record the review; never change a seat, status or other claim."""
    state["last_updated"] = now
    review = state["state_review"]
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


def main() -> int:
    """Refresh the files and write the pull request description."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--canon", type=Path, required=True, help="CanonRec checkout with full history")
    parser.add_argument("--repo", required=True, help="owner/name to list merged pull requests from")
    parser.add_argument("--body", type=Path, required=True, help="where to write the description")
    parser.add_argument("--min-age-days", type=int, default=5, help="do nothing if reviewed more recently")
    args = parser.parse_args()
    state_file, context_file = ROOT / STATE_PATH, ROOT / CONTEXT_PATH
    state = json.loads(state_file.read_text(encoding="utf-8"))
    since, now = parse_time(state["state_review"]["reviewed_at"]), datetime.now(timezone.utc)
    if (now - since).days < args.min_age_days:
        print(f"Reviewed {(now - since).days} days ago; nothing to propose yet.")
        return 0
    commit = run("git", "-C", str(args.canon), "rev-parse", "HEAD").strip()
    findings = canon_findings(state, args.canon, commit)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    refresh(state, commit, findings, merged_work(fetch_prs(args.repo, since), since), stamp)
    context = update_context(context_file.read_text(encoding="utf-8"), stamp)
    state_file.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    context_file.write_text(context, encoding="utf-8")
    args.body.write_text(pr_body(state, args.repo), encoding="utf-8")
    print(f"Refreshed against CanonRec {commit[:7]} with {len(findings)} finding(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
