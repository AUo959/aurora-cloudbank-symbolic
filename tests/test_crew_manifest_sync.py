"""The crew manifest must stay in step with the staff registry (#1083).

`.aurora/ORION_STATION_CREW_MANIFEST.md` is generated from
`ORION_STATION_CANONICAL_STAFF_REGISTRY.json`. Before this test it drifted
silently (the HALO reconciliation in #1258 never reached it), so staleness is
now a test failure.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "generate_crew_manifest.py"


def test_crew_manifest_is_not_stale() -> None:
    """Regenerating must be a no-op.

    If this fails: run `python scripts/generate_crew_manifest.py`.
    """
    result = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
