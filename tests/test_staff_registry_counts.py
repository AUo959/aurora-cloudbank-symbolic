"""Declared staff counts must match the typed records they describe (issue #1454).

The registry once declared 36 humans and carried an UNRESOLVED_HUMAN_001 slot to
cover the gap. The 36 was a Phase-1 off-by-one inherited through later phase
metadata (docs/canon/AURORA__CANON_ERRATA__ORION_NAMED_HUMAN_COUNT__v1.0__2026-08-08.md),
not a missing person. These checks count the typed records so a declared total
can no longer drift from what the registry actually holds.
"""

from __future__ import annotations

import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REGISTRY = json.loads((PROJECT_ROOT / "ORION_STATION_CANONICAL_STAFF_REGISTRY.json").read_text())
BASELINE = json.loads((PROJECT_ROOT / "config" / "l1_runtime_baseline.json").read_text())

COUNT_GROUPS = {
    "humans": "human_staff",
    "ai_core": "ai_core",
    "l1_relays": "l1_relay_agents",
    "halo_system_entities": "halo_system_entities",
    "l3_frameworks": "l3_framework_systems",
}


def test_materialized_counts_match_typed_records() -> None:
    declared = REGISTRY["declared_counts"]["materialized_in_this_registry"]
    for count_key, group in COUNT_GROUPS.items():
        assert declared[count_key] == len(REGISTRY[group]), count_key
    assert declared["total_entities"] == sum(len(REGISTRY[group]) for group in COUNT_GROUPS.values())


def test_no_false_missing_human_slot() -> None:
    assert REGISTRY["unresolved_entries"] == []
    assert REGISTRY["declared_counts"]["unresolved_gap"] == 0
    assert "UNRESOLVED_HUMAN_001" not in json.dumps(REGISTRY["human_staff"])


def test_historical_phase6_declaration_is_marked_superseded() -> None:
    historical = REGISTRY["declared_counts"]["declared_by_phase6_cumulative_progress"]
    assert historical["status"].startswith("historical_superseded")


def test_relay_group_uses_l1_key() -> None:
    assert "l1_relay_agents" in REGISTRY
    assert "l2_relay_agents" not in REGISTRY


def test_runtime_baseline_named_humans_match_registry() -> None:
    population = BASELINE["population"]
    assert population["identified_human_records"] == len(REGISTRY["human_staff"])
    assert population["missing_named_human_claim"] is False
    assert population["system_entities"]["l1_relay_agents"] == len(REGISTRY["l1_relay_agents"])


def test_human_rows_have_unique_names_and_canon_ids() -> None:
    humans = REGISTRY["human_staff"]
    names = [row["name"] for row in humans]
    canon_ids = [row["canon_entity_id"] for row in humans]
    assert len(set(names)) == len(names)
    assert len(set(canon_ids)) == len(canon_ids)
    assert all(canon_ids)
