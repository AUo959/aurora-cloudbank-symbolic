"""Classify the legacy GameMode, EduSim and MLTM configs against current subsystems (#1531 Phase 0)."""

# The three JSON files under config/examples/ are lineage evidence, not runtime proof.
# This tool reads them, never executes or imports anything they name, and reports for
# every declared feature and dependency which current subsystem (if any) carries it.
# A feature the map does not know is reported as requires_review, never as preserved,
# and a missing loader is reported as orphaned and is not recreated.

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIGS = (
    "config/examples/Aurora_GameMode_Module_v1.0.json",
    "config/examples/Aurora_GameEngine_EduSim_v1.0.json",
    "config/examples/Aurora_MLTM_Module_v1.1.json",
)
CLASSES = ("preserved", "partial_successor", "orphaned", "obsolete", "requires_review")

# feature key -> (classification, current successor path or None, reason)
CAPABILITY_MAP: dict[str, tuple[str, str | None, str]] = {
    "level_2_simulation": (
        "partial_successor", "simulation/runtime/gumas_unified/kernel.py",
        "GUMAS owns L2 causality today; no educational session layer sits on it.",
    ),
    "cascading_startup_questions": (
        "orphaned", None, "No current intake flow asks setup questions before a session.",
    ),
    "mltm_toggle_available": (
        "orphaned", None, "The MLTM runtime is absent; no current translation boundary exists.",
    ),
    "adaptive_game_mode_selection": (
        "orphaned", None, "No experience profile selection exists.",
    ),
    "target_audience": (
        "requires_review", None,
        "An audience label, not a capability; becomes an experience-profile field once one exists.",
    ),
    "game_modes": (
        "requires_review", None,
        "Formats to scope one at a time; Phase 1 needs only one deterministic profile.",
    ),
    "supports_full_class_mode": (
        "partial_successor", "simulation/runtime/gumas_unified/distributed_scenario.py",
        "Distributed scenarios model several participants with roles, but not a classroom session.",
    ),
    "supports_individual_mode": (
        "orphaned", None, "No single-participant experience session exists.",
    ),
    "adaptive_clue_system": (
        "orphaned", None, "No clue or hint mechanism exists; a hint must never alter GUMAS state.",
    ),
    "dynamic_role_assignment": (
        "partial_successor", "simulation/runtime/gumas_unified/distributed_scenario.py",
        "Organizational roles exist for simulated actors; participant-to-role assignment does not.",
    ),
    "branching_narratives": (
        "partial_successor", "modules/narrative_river/adapter.py",
        "Narrative River persists scene frames and deltas; branches must stay state-driven.",
    ),
    "era_navigation": (
        "orphaned", None, "No era or timeline navigation over simulation state exists.",
    ),
    "mltm_aware": (
        "orphaned", None, "Depends on the absent MLTM runtime.",
    ),
    "translation_toggle": (
        "orphaned", None, "No translation boundary that preserves provenance exists.",
    ),
    "age_calibration": (
        "requires_review", None,
        "Presentation-only calibration; needs a contract that forbids changing underlying state.",
    ),
    "dual_language_output": (
        "orphaned", None, "Depends on the absent MLTM runtime.",
    ),
    "spoken_delivery_optimized": (
        "partial_successor", "services/nemo_service/server.py",
        "The NeMo service offers TTS inference; no experience session drives it.",
    ),
    "english_echo_filter": (
        "requires_review", None,
        "A filter on the old MLTM output; no current output of that shape was found.",
    ),
}


def _tracked_files(root: Path) -> set[str]:
    """Return tracked-looking file names under the repo, without reading their contents."""
    names = set()
    for path in root.rglob("*.py"):
        if ".git" in path.parts or "node_modules" in path.parts:
            continue
        names.add(path.name)
    return names


def _feature_row(key: str, value: object, root: Path) -> dict:
    classification, successor, reason = CAPABILITY_MAP.get(
        key, ("requires_review", None, "Not in the capability map; review before classifying.")
    )
    if successor is not None and not (root / successor).is_file():
        classification, reason = "requires_review", f"Mapped successor {successor} is missing."
        successor = None
    return {"feature": key, "declared": value, "classification": classification,
            "successor": successor, "reason": reason}


def _dependency_row(name: str, present: set[str]) -> dict:
    found = name in present
    return {"file": name, "present": found,
            "classification": "requires_review" if found else "orphaned",
            "reason": "Present; check it is the same component." if found
            else "Not in the repository; not recreated (#1531 non-goal)."}


def analyze(rel_path: str, root: Path = REPO_ROOT, present: set[str] | None = None) -> dict:
    """Return the compatibility report for one legacy config."""
    raw = (root / rel_path).read_bytes()
    config = json.loads(raw)
    present = _tracked_files(root) if present is None else present
    loaders = [config.get("entry_point")] + list(config.get("dependencies", []))
    features = [_feature_row(k, v, root) for k, v in sorted(config.get("features", {}).items())]
    return {
        "source": rel_path,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "module_name": config.get("module_name"),
        "version": config.get("version"),
        "status": "lineage_input",
        "runtime_proof": False,
        "features": features,
        "dependencies": [_dependency_row(n, present) for n in loaders if n],
        "counts": {c: sum(1 for f in features if f["classification"] == c) for c in CLASSES},
    }


def build_report(root: Path = REPO_ROOT) -> dict:
    """Analyze every legacy config and add the decision the report supports."""
    present = _tracked_files(root)
    reports = [analyze(p, root, present) for p in CONFIGS]
    return {
        "version": "1.0",
        "issue": "aurora-cloudbank-symbolic#1531",
        "phase": "0",
        "configs": reports,
        "conclusion": (
            "No legacy loader exists and none is recreated. GUMAS, distributed scenarios and "
            "Narrative River are partial successors; session, clue, translation and era features "
            "are orphaned. A Phase 1 experience adapter sits downstream of GUMAS."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write JSON here instead of stdout (new file only)")
    args = parser.parse_args(argv)
    text = json.dumps(build_report(), indent=2, sort_keys=True) + "\n"
    if args.output is None:
        sys.stdout.write(text)
        return 0
    with open(args.output, "x", encoding="utf-8") as handle:
        handle.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
