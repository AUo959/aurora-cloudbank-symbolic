"""Read-only command line for entity reconciliation (issue #1370, phase 1).

The entry point script is ``bin/reconcile_continuity_entities.py``.
"""

import argparse
import json
import sys
from pathlib import Path

from .entity_reconcile import reconcile_repository
from .entity_sources import SourceLoadError


def main(argv=None) -> int:
    """Run reconciliation over a repository checkout and print or write the report."""
    parser = argparse.ArgumentParser(description="Reconcile entity registry surfaces (read-only).")
    parser.add_argument("--root", type=Path, default=Path("."), help="repository checkout to read")
    parser.add_argument("--out", type=Path, default=None, help="write the JSON report here")
    args = parser.parse_args(argv)
    try:
        report = reconcile_repository(str(args.root))
    except SourceLoadError as exc:
        print(f"cannot load sources: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    print(f"counts={json.dumps(report['counts'], sort_keys=True)}", file=sys.stderr)
    return 0 if report["sources_unchanged"] else 1
