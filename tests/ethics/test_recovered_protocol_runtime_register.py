"""Regression gate for recovered-protocol names in runtime directories (#1361).

Gate-001 counts any match of a recovered protocol name in ``src/``,
``modules/``, ``api/`` or ``config/`` as a HIGH finding unless it is reviewed.
The register in ``docs/ethics/recovered_protocols/runtime_identifier_register.json``
records every reviewed match, with its classification and the record it relies
on. This gate fails when a match appears, disappears or changes count without a
register update, so no new surface can pick up a protocol name unreviewed.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
REGISTER_PATH = (
    REPO_ROOT / "docs" / "ethics" / "recovered_protocols" / "runtime_identifier_register.json"
)
ALLOWED_CLASSES = {"independent_identifier", "open_finding", "inert_reference"}
# Step 2 of the verification procedure: ethics enforcement surfaces stay clean.
ENFORCEMENT_ROOTS = (
    "src/monitoring",
    "src/subroutines",
    "modules/ethics_field",
    "modules/cask",
    "api",
)
SKIP_PARTS = {"__pycache__", "node_modules", ".git"}


def _register() -> dict:
    return json.loads(REGISTER_PATH.read_text(encoding="utf-8"))


def _candidate_files(roots, extensions) -> list[str]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "--", *roots],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        out = [
            str(path.relative_to(REPO_ROOT))
            for root in roots
            for path in (REPO_ROOT / root).rglob("*")
            if path.is_file()
        ]
    return sorted(
        rel
        for rel in out
        if rel.endswith(tuple(extensions)) and not SKIP_PARTS.intersection(Path(rel).parts)
    )


def _matching_lines(roots, extensions, pattern: str) -> dict[str, int]:
    regex = re.compile(pattern, re.IGNORECASE)
    counts: dict[str, int] = {}
    for rel in _candidate_files(roots, extensions):
        path = REPO_ROOT / rel
        if not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8", errors="replace")
        hits = sum(1 for line in text.splitlines() if regex.search(line))
        if hits:
            counts[rel] = hits
    return counts


@pytest.mark.unit
def test_every_runtime_match_is_registered_with_exact_count() -> None:
    register = _register()
    scan = register["scan"]
    observed = _matching_lines(scan["roots"], scan["extensions"], scan["pattern"])
    expected = {entry["path"]: entry["matching_lines"] for entry in register["entries"]}

    unregistered = sorted(set(observed) - set(expected))
    stale = sorted(set(expected) - set(observed))
    changed = sorted(p for p in set(observed) & set(expected) if observed[p] != expected[p])
    assert not unregistered, f"unreviewed recovered-protocol names in runtime files: {unregistered}"
    assert not stale, f"register lists files with no matches: {stale}"
    assert not changed, {p: (expected[p], observed[p]) for p in changed}


@pytest.mark.unit
def test_register_approves_no_runtime_wiring() -> None:
    register = _register()
    for entry in register["entries"]:
        assert entry["classification"] in ALLOWED_CLASSES, entry["path"]
        assert entry["provenance"], entry["path"]
        if entry["classification"] != "inert_reference":
            assert entry.get("enforcement_tests"), entry["path"]
        if entry["classification"] == "independent_identifier":
            record, _, anchor = entry["lineage_record"].partition("#")
            text = (REPO_ROOT / record).read_text(encoding="utf-8")
            assert anchor and "## Lineage evidence" in text, entry["path"]


@pytest.mark.unit
def test_enforcement_tests_named_in_register_exist() -> None:
    for entry in _register()["entries"]:
        for ref in entry.get("enforcement_tests", []):
            rel, _, name = ref.partition("::")
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            assert re.search(rf"^def {re.escape(name)}\(", source, re.MULTILINE), ref


@pytest.mark.unit
def test_ethics_enforcement_surfaces_have_no_protocol_names() -> None:
    scan = _register()["scan"]
    assert _matching_lines(ENFORCEMENT_ROOTS, (".py",), scan["pattern"]) == {}


@pytest.mark.unit
def test_opal2_sherlock_watson_stays_off_ethics_surfaces() -> None:
    api_source = (REPO_ROOT / "modules" / "opal2" / "api" / "opal2_api.py").read_text(encoding="utf-8")
    assert not re.search(r"sherlock|watson", api_source, re.IGNORECASE)
    importer = re.compile(r"opal2\.tools(\.sherlock_watson)?\s+import|sherlock_watson", re.IGNORECASE)
    for rel in _candidate_files(ENFORCEMENT_ROOTS, (".py",)):
        source = (REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
        assert not importer.search(source), rel


@pytest.mark.unit
def test_custody_bundle_is_never_marked_safe_to_remove() -> None:
    script = (REPO_ROOT / "utilities" / "large_binary_analysis.py").read_text(encoding="utf-8")
    assert "safe_to_remove.append(\"./SRB_SHADOWFAX_Stillness_v1.0.zip\")" not in script
    assert "mv \"./SRB_SHADOWFAX_Stillness_v1.0.zip\"" not in script
