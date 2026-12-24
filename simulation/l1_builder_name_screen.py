#!/usr/bin/env python3
r"""Screen every possible name for the builder against CanonRec with NameService.

Usage: PYTHONPATH=. python simulation/l1_builder_name_screen.py --registry NAMES.json --canon CANONREC/canon \
    --revision COMMIT

NAMES.json holds the reserved names: CanonRec's export_name_registry.py output, passed through ACE's
build_name_reservation_projection so that linked records of one entity do not count as collisions.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from l1_builder_charter import choose_name, screen_name

from modules.gumas.naming import NameRegistry

RECEIPTS = Path(__file__).resolve().parent / "receipts"
BUILD_RECEIPT = RECEIPTS / "ORION_L1__RECEIPT__BUILDER_INSTITUTION__v1.0__2026-12-24.json"


def screen_receipt(build: Dict[str, Any], registry: NameRegistry, canon: Path, revision: str) -> Dict[str, Any]:
    """Screen a name for every kind of body the evidence did not rule out."""
    body = build["body"]
    kept = [row["form"] for row in body["forms"] if row["verdict"] != "ruled_out"]
    screens = [screen_name(f"{body['name_root']} {form}", registry, canon) for form in kept]
    return {
        "receipt_id": "ORION_L1__RECEIPT__BUILDER_NAME_SCREEN__v1.0__2026-12-24",
        "layer": "L1",
        "canon_status": "run_state",
        "canonrec_revision": revision,
        "registry_digest": registry.digest,
        "registry_names": len(registry.entries),
        "screens": screens,
        "derived_name": choose_name(body["forms"], screens),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Write the screening receipt to standard output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--canon", type=Path, required=True)
    parser.add_argument("--revision", required=True, help="CanonRec commit the registry and canon came from")
    arguments = parser.parse_args(argv)
    registry = NameRegistry.from_dict(json.loads(arguments.registry.read_text(encoding="utf-8")))
    build = json.loads(BUILD_RECEIPT.read_text(encoding="utf-8"))
    receipt = screen_receipt(build, registry, arguments.canon, arguments.revision)
    sys.stdout.write(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
