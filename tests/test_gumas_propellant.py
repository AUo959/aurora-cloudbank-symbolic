"""Tests for opt-in delta-v budgets (Phase-5 v1.2.0, gumas-propellant-v0.1).

Unit tests use small records. The test that resolves canon runs only when
GUMAS_CANONREC_ROOT names a clean CanonRec checkout at the pinned commit.
"""

from __future__ import annotations

import os
from unittest import TestCase

import pytest

from simulation.runtime.gumas_asymmetric import resolve_asymmetric_inputs
from simulation.runtime.gumas_asymmetric.propellant import apply_propellant, propellant_assumptions
from simulation.runtime.gumas_asymmetric.scenario import load_scenario
from simulation.runtime.gumas_asymmetric.scenario_errors import AsymmetricScenarioError
from simulation.runtime.gumas_movement_geometry.constants import DELTA_V_BUDGET_FIELD, DELTA_V_SPENT_FIELD
from simulation.runtime.gumas_movement_geometry.kernel import _advance_vessel, thrust_acceleration_um_s2

CHECK = TestCase()
CANONREC_ROOT = os.environ.get("GUMAS_CANONREC_ROOT")
needs_canonrec = pytest.mark.skipif(not CANONREC_ROOT, reason="GUMAS_CANONREC_ROOT not set")
SCENARIO = "simulation/scenarios/gumas/SCENARIO__P17_JUDICATOR_PRIME_PROPELLANT__v0.1__2026-12-21.json"
KM = 1_000_000_000
ORDER = {
    "strategic_posture": "DISENGAGE",
    "navigation_intent": "WITHDRAW_VECTOR",
    "engineering_intent": "PRIORITIZE_PROPULSION",
}


def _vessel(budget_um_s=None, spent_um_s=None):
    physical = {"max_accel_mm_s2": 50_000}
    if budget_um_s is not None:
        physical[DELTA_V_BUDGET_FIELD] = budget_um_s
    vessel = {
        "ship_id": "S",
        "position_um": [5_000 * KM, 0, 0],
        "velocity_um_s": [0, 0, 0],
        "physical": physical,
        "readiness_q1000": {"propulsion": 1000},
        "motion_status": "nominal",
    }
    if spent_um_s is not None:
        vessel[DELTA_V_SPENT_FIELD] = spent_um_s
    return vessel


@pytest.mark.unit
def test_no_budget_means_no_limit_and_no_new_fields():
    free, _ = thrust_acceleration_um_s2(_vessel(), ORDER, None)
    CHECK.assertGreater(abs(free[0]), 0)
    advanced, summary = _advance_vessel(_vessel(), ORDER, None, 0)
    CHECK.assertNotIn(DELTA_V_SPENT_FIELD, advanced)
    CHECK.assertNotIn(DELTA_V_SPENT_FIELD, summary)


@pytest.mark.unit
def test_an_empty_budget_coasts():
    thrust, _ = thrust_acceleration_um_s2(_vessel(1_000_000, 1_000_000), ORDER, None)
    CHECK.assertEqual(thrust, (0, 0, 0))


@pytest.mark.unit
def test_a_large_budget_changes_nothing_but_the_ledger():
    free, free_summary = _advance_vessel(_vessel(), ORDER, None, 0)
    budgeted, summary = _advance_vessel(_vessel(10**12), ORDER, None, 0)
    CHECK.assertEqual(budgeted["velocity_um_s"], free["velocity_um_s"])
    CHECK.assertEqual(budgeted["position_um"], free["position_um"])
    CHECK.assertGreater(summary[DELTA_V_SPENT_FIELD], 0)
    CHECK.assertEqual(summary[DELTA_V_SPENT_FIELD] + summary["delta_v_remaining_um_s"], 10**12)


@pytest.mark.unit
def test_a_small_budget_is_spent_to_zero_and_never_beyond():
    budget = 30_000_000  # 30 m/s, less than one macrostep of thrust
    free, _ = _advance_vessel(_vessel(), ORDER, None, 0)
    advanced, summary = _advance_vessel(_vessel(budget), ORDER, None, 0)
    CHECK.assertEqual(summary[DELTA_V_SPENT_FIELD], budget)
    CHECK.assertEqual(summary["delta_v_remaining_um_s"], 0)
    gained = abs(advanced["velocity_um_s"][0])
    CHECK.assertLess(gained, abs(free["velocity_um_s"][0]))
    CHECK.assertLessEqual(gained, budget + 50_000)  # plus gravity over one macrostep


@pytest.mark.unit
def test_assumptions_need_a_basis_and_positive_ints():
    with CHECK.assertRaises(AsymmetricScenarioError):
        propellant_assumptions({"delta_v_budget_m_s": 5000})
    with CHECK.assertRaises(AsymmetricScenarioError):
        propellant_assumptions({"delta_v_budget_m_s": 0, "basis": "x"})
    with CHECK.assertRaises(AsymmetricScenarioError):
        propellant_assumptions({"delta_v_budget_m_s": 5000, "basis": "x", "fuel": 1})
    with CHECK.assertRaises(AsymmetricScenarioError):
        propellant_assumptions({"delta_v_budget_m_s": 5000, "basis": "x", "by_canonrec_class_id": {"c": -1}})


@pytest.mark.unit
def test_apply_propellant_sets_every_ship_and_records_the_assumption():
    t0 = {
        "t0_sha256": "old",
        "run_identity": {},
        "vessels": [
            {"ship_id": "A", "canonrec_class_id": "cls_a", "physical": {}, "provenance": {}},
            {"ship_id": "B", "canonrec_class_id": "cls_b", "physical": {}, "provenance": {}},
        ],
    }
    spec = {"delta_v_budget_m_s": 5000, "by_canonrec_class_id": {"cls_b": 7000}, "basis": "test"}
    out = apply_propellant(t0, spec)
    CHECK.assertEqual([v["physical"][DELTA_V_BUDGET_FIELD] for v in out["vessels"]], [5_000_000_000, 7_000_000_000])
    CHECK.assertEqual(out["vessels"][0]["provenance"][DELTA_V_BUDGET_FIELD], "SCENARIO_ASSUMPTION")
    CHECK.assertEqual(out["run_identity"]["propellant"]["assumptions"]["basis"], "test")
    CHECK.assertNotEqual(out["t0_sha256"], "old")
    CHECK.assertNotIn(DELTA_V_BUDGET_FIELD, t0["vessels"][0]["physical"])


@needs_canonrec
def test_scenario_budgets_every_resolved_ship():
    inputs = resolve_asymmetric_inputs(CANONREC_ROOT, load_scenario(SCENARIO))
    vessels = inputs.initial_state["vessels"]
    CHECK.assertTrue(vessels)
    CHECK.assertTrue(all(DELTA_V_BUDGET_FIELD in v["physical"] for v in vessels))
    CHECK.assertIn("canon_gap", inputs.t0["run_identity"]["propellant"])
