#!/usr/bin/env python3
"""Warn before a model the code uses is shut down, or before its checks go stale.

validate_model_catalog.py covers only UnifiedAIInterface.CAPABILITIES. This
covers the model ids written anywhere else in code and config, which is where
gpt-4.1-mini sat in 43 mesh manifests as its shutdown date approached. It is
offline: shutdown dates come from config/model_lifecycle.json, which a person
re-checks against the provider's deprecation page.

Exit codes: 0 - nothing needs attention; 1 - at least one warning.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Dict, Iterator, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LIFECYCLE_FILE = "config/model_lifecycle.json"
# Warn this long before a published shutdown.
SHUTDOWN_NOTICE_DAYS = 60
# tests/test_model_catalog_freshness.py fails CI at 90 days, so warn a month before.
STALE_CHECK_DAYS = 60

SCAN_GLOBS = ("config/**/*.json", "config/**/*.yaml", "config/**/*.example", ".env.example", "*.yaml",
              "src/**/*.py", "modules/**/*.py")
MODEL_ID = re.compile(r"""(?:["']|[:=]\s*)((?:gpt-\d|claude-(?:opus|sonnet|haiku|fable|\d))[\w.\-]*)(?=["'\s]|$)""")

# Ids here are never sent as written: gated entries, and a table of aliases.
EXEMPT = {
    LIFECYCLE_FILE: None,
    "modules/ai_core/unified_ai_interface.py": None,
    "modules/symbolic_core/model_validation.py": None,
    "modules/ai_core/gpt5_integration_hub.py": {"gpt-5", "gpt-5-codex"},
}


def _files(root: Path) -> Iterator[Path]:
    """Yield each scanned file once."""
    seen = {path for pattern in SCAN_GLOBS for path in root.glob(pattern) if path.is_file()}
    yield from sorted(seen)


def used_models(root: Path = ROOT) -> Dict[str, List[str]]:
    """Map each model id in scanned files to the files that name it."""
    found: Dict[str, List[str]] = {}
    for path in _files(root):
        name = path.relative_to(root).as_posix()
        exempt = EXEMPT.get(name, set())
        if exempt is None:
            continue
        for model in sorted(set(MODEL_ID.findall(path.read_text(encoding="utf-8"))) - exempt):
            found.setdefault(model, []).append(name)
    return found


def load_lifecycle(root: Path = ROOT) -> Dict[str, Dict[str, str]]:
    """Read the recorded shutdown and check dates."""
    return json.loads((root / LIFECYCLE_FILE).read_text(encoding="utf-8"))["models"]


def unrecorded(used: Dict[str, List[str]], lifecycle: Dict[str, Dict[str, str]]) -> List[str]:
    """List used model ids that have no lifecycle record."""
    return [f"{model}: not in {LIFECYCLE_FILE}; used in {files[0]} ({len(files)} file(s))"
            for model, files in sorted(used.items()) if model not in lifecycle]


def date_warnings(lifecycle: Dict[str, Dict[str, str]], today: date) -> List[str]:
    """List records whose shutdown is near or whose check is old."""
    warnings = []
    for model, record in sorted(lifecycle.items()):
        shutdown = record.get("shutdown")
        if shutdown and (date.fromisoformat(shutdown) - today).days <= SHUTDOWN_NOTICE_DAYS:
            warnings.append(f"{model}: provider shutdown on {shutdown}")
        age = (today - date.fromisoformat(record["checked_on"])).days
        if age > STALE_CHECK_DAYS:
            warnings.append(f"{model}: lifecycle last checked {age} days ago")
    return warnings


def catalog_warnings(today: date) -> List[str]:
    """List catalog claims that are nearing the age at which CI fails."""
    from modules.ai_core.unified_ai_interface import UnifiedAIInterface

    warnings = []
    for capability in UnifiedAIInterface.CAPABILITIES.values():
        if not capability.available:
            continue
        age = (today - date.fromisoformat(capability.verified_on)).days
        if age > STALE_CHECK_DAYS:
            warnings.append(f"{capability.model.value}: catalog claim is {age} days old; CI blocks after 90")
    return warnings


def main() -> int:
    """Print every warning and report whether there were any."""
    lifecycle = load_lifecycle()
    today = date.today()
    warnings = unrecorded(used_models(), lifecycle) + date_warnings(lifecycle, today) + catalog_warnings(today)
    for warning in warnings:
        print(f"WARNING {warning}", file=sys.stderr)
    if not warnings:
        print(f"{len(lifecycle)} model(s) recorded; none needs attention.")
    return 1 if warnings else 0


if __name__ == "__main__":
    raise SystemExit(main())
