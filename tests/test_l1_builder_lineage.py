from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIMULATION_PATH = str(ROOT / "simulation")
if SIMULATION_PATH not in sys.path:
    sys.path.insert(0, SIMULATION_PATH)

import l1_builder_lineage as lineage  # noqa: E402
from l1_builder_founding import load_cases  # noqa: E402
from l1_builder_model import Draws, load_builder_model  # noqa: E402

pytestmark = [pytest.mark.unit, pytest.mark.simulation]


@pytest.fixture(scope="module")
def recorded():
    path = lineage.RECEIPTS / "ORION_L1__RECEIPT__BUILDER_LINEAGE__v1.0__2026-12-24.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_recorded_lineage_replays_exactly(recorded):
    assert json.loads(json.dumps(lineage.build_receipt())) == recorded


def test_the_two_clocks_are_never_merged(recorded):
    dossier, fleet = recorded["clocks"]
    assert dossier["reflex_can_precede_the_build"]
    assert min(dossier["spare_years"].values()) > 0
    assert not fleet["reflex_can_precede_the_build"]
    assert max(fleet["spare_years"].values()) < 0
    assert recorded["date_conflict"].startswith("OPEN")


def test_no_history_settles_the_name(recorded):
    assert recorded["settles_on_a_name"] is False
    assert not any(row["settled"] for row in recorded["outcomes"])
    assert load_builder_model()["unknown"]["name"].startswith("UNKNOWN")


def test_a_body_cannot_take_orions_name_before_orion_is_begun():
    cases = load_cases()
    lives = [lineage.live_through(Draws(seed), cases, ("Reflex", "none"), 100, 0) for seed in range(300)]
    assert {root for root, _ in lives} == {"Reflex"}
