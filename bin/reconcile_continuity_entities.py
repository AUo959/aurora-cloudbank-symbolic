#!/usr/bin/env python3
"""Reconcile entity and anchor registry surfaces without changing them (issue #1370).

Usage:
    python bin/reconcile_continuity_entities.py [--root REPO] [--out REPORT.json]

Exit codes: 0 report built and no source changed, 1 a source changed during the run, 2 unreadable source.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.collab.continuity.entity_cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
