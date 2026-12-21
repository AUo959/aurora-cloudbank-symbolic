"""Opt-in delta-v budgets for asymmetric scenarios (queue item gumas-propellant-model).

CanonRec leaves the fuel model open: the Judicator Prime propulsion spec says
"Exact thrust technology, acceleration, inertial management, and fuel model
remain open", and no class record gives a delta-v budget. So a budget is a
``SCENARIO_ASSUMPTION`` with a required basis and there is no default. A
scenario states one budget for every ship, and may state a different one for
a CanonRec class. Each ship then carries ``physical.delta_v_budget_um_s`` and
Phase 5 (v1.2.0) spends it as the ship thrusts. Scenarios without
``propellant`` are untouched.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Mapping

from simulation.runtime.canonrec_tactical.resolver import canonical_json_bytes
from simulation.runtime.gumas_movement_geometry.constants import DELTA_V_BUDGET_FIELD

from .scenario_errors import AsymmetricScenarioError

PROPELLANT_VERSION = "gumas-propellant-v0.1"
ASSUMPTION_PROVENANCE = "SCENARIO_ASSUMPTION"
STATED_KEYS = frozenset({"delta_v_budget_m_s", "by_canonrec_class_id", "basis"})
CANON_GAP = (
    "CanonRec leaves the fuel model open (Judicator Prime propulsion spec): no source gives a delta-v budget"
)


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def propellant_assumptions(spec: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate a scenario's stated delta-v budgets; every budget needs a basis."""
    unknown = sorted(set(spec) - STATED_KEYS)
    if unknown:
        raise AsymmetricScenarioError(f"propellant may set only {sorted(STATED_KEYS)}: {unknown}")
    if not str(spec.get("basis") or "").strip():
        raise AsymmetricScenarioError("propellant budgets need a stated basis")
    default = spec.get("delta_v_budget_m_s")
    by_class = dict(spec.get("by_canonrec_class_id") or {})
    if not _positive_int(default):
        raise AsymmetricScenarioError("propellant delta_v_budget_m_s must be a positive int")
    if not all(_positive_int(value) for value in by_class.values()):
        raise AsymmetricScenarioError("propellant class budgets must be positive ints")
    return {
        "delta_v_budget_m_s": default,
        "by_canonrec_class_id": dict(sorted(by_class.items())),
        "basis": str(spec["basis"]),
    }


def apply_propellant(t0: Mapping[str, Any], spec: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a re-hashed copy of a spliced T0 with a delta-v budget on every ship."""
    assumptions = propellant_assumptions(spec)
    out = json.loads(canonical_json_bytes({k: v for k, v in t0.items() if k != "t0_sha256"}))
    budgets: List[Dict[str, Any]] = []
    for vessel in out["vessels"]:
        class_id = str(vessel["canonrec_class_id"])
        budget_m_s = assumptions["by_canonrec_class_id"].get(class_id, assumptions["delta_v_budget_m_s"])
        vessel["physical"] = dict(sorted({**vessel["physical"], DELTA_V_BUDGET_FIELD: budget_m_s * 1_000_000}.items()))
        vessel["provenance"][DELTA_V_BUDGET_FIELD] = ASSUMPTION_PROVENANCE
        budgets.append({"ship_id": vessel["ship_id"], "delta_v_budget_m_s": budget_m_s})
    out["run_identity"]["propellant"] = {
        "version": PROPELLANT_VERSION,
        "assumptions": assumptions,
        "provenance": ASSUMPTION_PROVENANCE,
        "canon_gap": CANON_GAP,
        "ships": budgets,
    }
    out["t0_sha256"] = hashlib.sha256(canonical_json_bytes(out)).hexdigest()
    return out
