"""L1 terminal registry reconciliation checks."""

from __future__ import annotations

import shutil
import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.mesh.runtime import MeshRuntime  # noqa: E402


def copy_mesh_project(tmp_path: Path) -> Path:
    source = PROJECT_ROOT / "config" / "mesh"
    target = tmp_path / "config" / "mesh"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target, dirs_exist_ok=True)
    return tmp_path


def test_l1_terminal_registry_human_terminals_are_routable(tmp_path: Path) -> None:
    checks = unittest.TestCase()
    runtime = MeshRuntime(copy_mesh_project(tmp_path))
    terminals = runtime.list_terminals()

    human_terminals = [terminal for terminal in terminals if terminal["owner_class"] == "human_l1"]
    checks.assertEqual(len(human_terminals), 42)
    checks.assertTrue(all(terminal["routable"] for terminal in human_terminals))
    checks.assertTrue(all(terminal["mesh_route"]["channel_id"] for terminal in human_terminals))


def test_l1_terminal_registry_ai_core_terminal(tmp_path: Path) -> None:
    checks = unittest.TestCase()
    runtime = MeshRuntime(copy_mesh_project(tmp_path))

    aurora = runtime.get_terminal("aurora.core.term")
    checks.assertEqual(aurora["owner_agent_id"], "aurora")
    checks.assertEqual(aurora["owner_class"], "ai_core")
    checks.assertEqual(aurora["terminal_type"], "aurora")


def test_l1_terminal_registry_l1_relay_terminals(tmp_path: Path) -> None:
    """Relay agents live at L1 (CanonRec canon/L1/station/RELAY_AGENTS.md)."""
    checks = unittest.TestCase()
    runtime = MeshRuntime(copy_mesh_project(tmp_path))
    terminals = runtime.list_terminals()

    l1_relays = [terminal for terminal in terminals if terminal["owner_class"] == "l1_relay"]
    checks.assertTrue(all(terminal["canon_layer"] == "L1" for terminal in l1_relays))
    checks.assertTrue(all(terminal["l1_station_layer"] == "L1" for terminal in l1_relays))
    checks.assertFalse([terminal for terminal in terminals if terminal["owner_class"] == "l2_relay"])
    checks.assertEqual(
        {terminal["owner_display_name"] for terminal in l1_relays},
        {
            "ARCHY",
            "LIORA",
            "OPPY",
            "RIVERTHREAD_808",
            "STARLING_AU",
        },
    )
    checks.assertNotIn("HALO", {terminal["owner_display_name"] for terminal in l1_relays})


def test_l1_terminal_registry_halo_continuity_system(tmp_path: Path) -> None:
    checks = unittest.TestCase()
    runtime = MeshRuntime(copy_mesh_project(tmp_path))

    halo = runtime.get_terminal("halo.continuity.term")
    legacy_alias = runtime.get_terminal("l2.halo.term")

    checks.assertEqual(halo["owner_class"], "continuity_system")
    checks.assertEqual(halo["canon_type"], "Continuity System-Entity")
    checks.assertEqual(halo["canon_layer"], "L1")
    checks.assertEqual(halo["l1_station_layer"], "L1")
    checks.assertFalse(halo["routable"])
    checks.assertIsNone(halo["owner_agent_id"])
    checks.assertEqual(legacy_alias["terminal_id"], halo["terminal_id"])


def test_l1_terminal_registry_l3_frameworks_are_not_routable(tmp_path: Path) -> None:
    checks = unittest.TestCase()
    runtime = MeshRuntime(copy_mesh_project(tmp_path))
    terminals = runtime.list_terminals()

    l3_frameworks = [terminal for terminal in terminals if terminal["owner_class"] == "l3_framework"]
    checks.assertEqual(len(l3_frameworks), 6)
    checks.assertFalse(any(terminal["routable"] for terminal in l3_frameworks))


def test_l1_terminal_registry_has_no_false_human_slot(tmp_path: Path) -> None:
    """Issue #1454: the 36th human slot was a Phase-1 off-by-one, not a missing person."""
    checks = unittest.TestCase()
    runtime = MeshRuntime(copy_mesh_project(tmp_path))

    with checks.assertRaises(ValueError):
        runtime.get_terminal("l1.unresolved.term")
    unresolved_humans = [
        terminal
        for terminal in runtime.list_terminals()
        if terminal["owner_class"] == "unresolved" and terminal["canon_type"] == "Human"
    ]
    checks.assertEqual(unresolved_humans, [])


def test_l1_terminal_registry_reads_deprecated_l2_relay_owner_class() -> None:
    from src.mesh.terminals import PersonalTerminalProfile

    profile = PersonalTerminalProfile.from_dict(
        {"terminal_id": "legacy_relay", "owner_class": "l2_relay", "terminal_namespace": "legacy.relay.term"}
    )
    assert profile.owner_class == "l1_relay"
