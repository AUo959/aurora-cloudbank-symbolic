from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIMULATION_PATH = str(ROOT / "simulation")
if SIMULATION_PATH not in sys.path:
    sys.path.insert(0, SIMULATION_PATH)

import l1_prototype_secrecy as secrecy  # noqa: E402

pytestmark = [pytest.mark.unit, pytest.mark.simulation]
RECEIPT = ROOT / "simulation/receipts/ORION_L1__RECEIPT__PROTOTYPE_SECRECY__v1.0__2026-12-24.json"


@pytest.fixture(scope="module")
def recorded():
    return json.loads(RECEIPT.read_text(encoding="utf-8"))


def test_the_recorded_result_replays_exactly(recorded):
    assert json.loads(json.dumps(secrecy.build_receipt())) == recorded


@pytest.mark.parametrize("years, published", [(10, 1257), (25, 502), (50, 251), (100, 125)])
def test_the_leak_model_reproduces_the_published_table(years, published):
    assert secrecy.largest_circle(0.95, years, 4.09e-6) == pytest.approx(published, abs=1)


def test_fewer_people_who_know_always_keep_the_secret_better(recorded):
    for row in recorded["ordinary_builds"]:
        for odds in row["odds_kept_secret"].values():
            assert odds["1.0"] <= odds["0.1"] <= odds["0.01"]


def test_spacecraft_grade_labor_cannot_stay_secret_if_everyone_knows(recorded):
    heavy = [row for row in recorded["ordinary_builds"] if row["labor_multiple"] == 100]
    assert max(row["odds_kept_secret"]["lowest_published"]["1.0"] for row in heavy) < 0.05


def test_every_ordinary_build_needs_a_visible_share_of_all_launches(recorded):
    assert recorded["launches"]["share_of_all_launches_on_record"][0] > 0.4


def test_the_simulation_does_not_name_a_builder(recorded):
    assert recorded["builder"] == "UNKNOWN"
