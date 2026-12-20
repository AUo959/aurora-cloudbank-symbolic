"""Every CanonRec L1 character must be in the staff registry and the mesh.

On 2026-06-10 CanonRec promoted the L1 crew and #982 gave them mesh agents, but
the staff registry was never updated, so seven canon characters were missing
from it until 2026-12-19. The existing canon gate only checks the eleven
command seats, so nothing caught it.

`config/canon_l1_character_index.json` pins the CanonRec revision and the L1
character records it holds. This test fails when any of them lacks a registry
row (matched on `canon_entity_id`) or a mesh agent (matched on display name).
When CanonRec admits a new L1 character, rebuild the index at the new revision;
this test then names what still needs a row and an agent.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
INDEX_PATH = PROJECT_ROOT / "config" / "canon_l1_character_index.json"
REGISTRY_PATH = PROJECT_ROOT / "ORION_STATION_CANONICAL_STAFF_REGISTRY.json"
AGENTS_DIR = PROJECT_ROOT / "config" / "mesh" / "agents"


def _index() -> dict:
    return json.loads(INDEX_PATH.read_text())


def _registry_humans() -> list:
    return json.loads(REGISTRY_PATH.read_text())["human_staff"]


@pytest.mark.critical
def test_index_is_pinned_to_a_canonrec_revision() -> None:
    index = _index()
    assert index["authority"]["repository"] == "AUo959/CanonRec"
    assert re.fullmatch(r"[0-9a-f]{40}", index["authority"]["revision"])
    assert index["count"] == len(index["characters"])
    ids = [c["entity_id"] for c in index["characters"]]
    assert len(ids) == len(set(ids)), "duplicate entity IDs in the index"


@pytest.mark.critical
def test_every_canon_l1_character_has_a_registry_row() -> None:
    rows = {h.get("canon_entity_id") for h in _registry_humans()}
    missing = [f"{c['entity_id']} {c['display_name']}" for c in _index()["characters"] if c["entity_id"] not in rows]
    assert not missing, f"CanonRec L1 characters missing from the staff registry: {missing}"


@pytest.mark.critical
def test_every_registry_human_maps_to_one_canon_character() -> None:
    canon_ids = {c["entity_id"] for c in _index()["characters"]}
    seen: dict = {}
    for row in _registry_humans():
        cid = row.get("canon_entity_id")
        assert cid in canon_ids, f"registry row {row.get('name')!r} has no CanonRec L1 entity ID"
        assert cid not in seen, f"{cid} appears twice: {seen.get(cid)!r} and {row.get('name')!r}"
        seen[cid] = row.get("name")


@pytest.mark.critical
def test_every_canon_l1_character_has_a_mesh_agent() -> None:
    names = {json.loads(p.read_text())["display_name"].lower() for p in AGENTS_DIR.glob("*.json")}
    missing = [
        f"{c['entity_id']} {c['display_name']}"
        for c in _index()["characters"]
        if c["display_name"].lower() not in names
    ]
    assert not missing, f"CanonRec L1 characters without a mesh agent: {missing}"
