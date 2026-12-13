"""Read-only command line for continuity package validation (issue #1374).

The entry point script is ``bin/validate_continuity_package.py``.
"""

import argparse
import json
import sys
from pathlib import Path

from .package import summarize, validate_manifest, validation_receipt


def main(argv=None) -> int:
    """Run validation and print the receipt."""
    parser = argparse.ArgumentParser(description="Validate a continuity package manifest (read-only).")
    parser.add_argument("manifest", type=Path, help="manifest JSON file")
    parser.add_argument("--root", type=Path, default=None, help="package directory; verifies artifact checksums")
    parser.add_argument("--receipt", type=Path, default=None, help="write the validation receipt here")
    args = parser.parse_args(argv)
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"cannot read manifest: {type(exc).__name__}", file=sys.stderr)
        return 2
    report = validate_manifest(manifest, root=args.root)
    receipt = validation_receipt(manifest, report)
    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.receipt is not None:
        args.receipt.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"result={receipt['result']} counts={summarize(report)}", file=sys.stderr)
    return 0 if report.passed else 1
