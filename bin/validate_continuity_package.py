#!/usr/bin/env python3
"""Validate a continuity package manifest without restoring or changing anything (issue #1374).

Usage:
    python bin/validate_continuity_package.py MANIFEST.json [--root PACKAGE_DIR] [--receipt OUT.json]

Exit codes: 0 pass, 1 validation errors, 2 unreadable input.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.collab.continuity.package_cli import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main())
