"""The public home page's Orion Station counts must match the staff registry.

`index.html` is the Vercel home page. Its simulation section said 36 human
staff, 6 L2 relays and 49 entities long after the registry moved on, so the
numbers it shows are now checked against
`ORION_STATION_CANONICAL_STAFF_REGISTRY.json`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
HOME = (PROJECT_ROOT / "index.html").read_text(encoding="utf-8")
COUNTS = json.loads((PROJECT_ROOT / "ORION_STATION_CANONICAL_STAFF_REGISTRY.json").read_text(encoding="utf-8"))[
    "declared_counts"
]["materialized_in_this_registry"]


def _stat(label: str) -> int:
    match = re.search(r'stat-value">(\d+)</div>\s*<div class="(?:sim-)?stat-label">' + re.escape(label) + "<", HOME)
    assert match, f"home page has no stat labelled {label!r}"
    return int(match.group(1))


def test_home_page_human_staff_matches_registry() -> None:
    assert _stat("Human Staff") == COUNTS["humans"]


def test_home_page_relays_match_registry() -> None:
    assert _stat("L1 Relays") == COUNTS["l1_relays"]


def test_home_page_frameworks_match_registry() -> None:
    assert _stat("L3 Frameworks") == COUNTS["l3_frameworks"]


def test_home_page_entity_total_matches_registry() -> None:
    assert _stat("Simulated Entities") == COUNTS["total_entities"]
    assert f"with {COUNTS['total_entities']} autonomous entities" in HOME


def test_home_page_does_not_call_relays_l2() -> None:
    assert "L2 relay agents" not in HOME
    assert "L2 Relays" not in HOME
    assert "L2 — Relay Agents" not in HOME


def test_home_page_architecture_places_relays_at_l1_managing_l2() -> None:
    """CanonRec canon/L1/station/RELAY_AGENTS.md: relays live at L1 and monitor and translate for L2."""
    section = HOME[HOME.index('id="architecture"') : HOME.index('id="modules"')]
    assert "relay agents live at L1" in section
    assert "managing L2" in section
