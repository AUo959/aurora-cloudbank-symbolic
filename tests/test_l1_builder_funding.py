from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIMULATION_PATH = str(ROOT / "simulation")
if SIMULATION_PATH not in sys.path:
    sys.path.insert(0, SIMULATION_PATH)

import l1_builder_funding as funding  # noqa: E402
from l1_builder import BuilderSimulation  # noqa: E402
from l1_builder_model import load_builder_model  # noqa: E402

pytestmark = [pytest.mark.unit, pytest.mark.simulation]
RECEIPT = ROOT / "simulation/receipts/ORION_L1__RECEIPT__BUILDER_FUNDING__v1.0__2026-12-26.json"
HOUR, LAUNCH = 272, 90_000_000


@pytest.fixture(scope="module")
def recorded():
    return json.loads(RECEIPT.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def model():
    return load_builder_model()


def funded(model, sponsors, withdrawals=0.0):
    build = funding.FundedBuild(
        model, funding.scenario(model, 1), HOUR, LAUNCH, sponsors=sponsors, withdrawals=withdrawals
    )
    build.run()
    return build


def test_the_recorded_result_replays_exactly(recorded):
    assert json.loads(json.dumps(funding.build_receipt())) == recorded


def test_keeping_accounts_does_not_change_the_build(model):
    plan = funding.scenario(model, 1)
    priced = funding.PricedBuild(model, plan, HOUR, LAUNCH).run()
    assert priced == BuilderSimulation(model, plan).run()


def test_every_launch_is_paid_for(model):
    build = funding.PricedBuild(model, funding.scenario(model, 1), HOUR, LAUNCH)
    build.run()
    assert build.spent["launches"] == build.launches * LAUNCH
    assert sum(build.monthly_spending) == pytest.approx(build.total_spent())


def test_more_money_never_makes_the_build_slower(model):
    lengths = [funded(model, [income]).month for income in (5e9, 10e9, 40e9)]
    assert lengths == sorted(lengths, reverse=True)
    assert lengths[0] > lengths[-1]


def test_the_institution_spends_only_what_it_receives(model):
    build = funded(model, [5e9])
    assert "commissioned" in build.milestones
    assert build.balance() >= 0


@pytest.mark.parametrize(
    "case",
    [
        ("one_agency_and_three_others", 1, "contract"),
        ("four_agencies", 10, "contract"),
        ("twenty_laboratory_members", 1, "today"),
    ],
)
def test_the_account_is_never_overdrawn_in_any_month(model, case):
    name, labor, price = case
    prices = funding.load_funding()
    members = [
        prices["sponsors"][kind]["value"] for kind, count in prices["consortia"][name].items() for _ in range(count)
    ]
    build = funding.FundedBuild(
        model,
        funding.scenario(model, labor),
        HOUR,
        prices["prices"]["dollars_per_launch"]["value"][price],
        sponsors=members,
        withdrawals=funding.WITHDRAWALS,
    )
    balances = []
    assemble = build._assemble

    def watched_assemble():
        balances.append(build.balance())
        assemble()

    build._assemble = watched_assemble
    build.run()
    assert build.launches > 0
    assert min(balances) >= -1


def test_the_institution_closes_when_its_sponsors_stay_away(model):
    build = funded(model, [40e9])
    build = funding.FundedBuild(model, build.scenario, HOUR, LAUNCH, sponsors=[40e9])
    build.gaps = [[(12.0, 1e9)]]
    build.run()
    assert "commissioned" not in build.milestones
    assert build.month < 60


def test_launches_cost_more_than_ground_work_unless_labor_is_spacecraft_grade(recorded):
    for row in recorded["costs"]:
        if row["labor_multiple"] == 1:
            assert row["billions"]["launches"] > row["billions"]["ground"]


def test_only_a_group_with_agencies_finishes_by_the_dossier_date_at_contract_prices(recorded):
    passed = {
        row["consortium"]
        for row in recorded["consortia"]
        if row["launch_price"] == "contract" and row["labor_multiple"] == 10 and row["whole_by_the_dossier_date"]
    }
    assert passed == {"four_agencies", "eight_agencies_and_eight_others"}


def test_the_simulation_does_not_name_a_funder(recorded):
    assert recorded["funder"] == recorded["budget"] == "UNKNOWN"
