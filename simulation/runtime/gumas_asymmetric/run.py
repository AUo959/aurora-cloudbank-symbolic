"""Run an asymmetric battle to its Phase-8 terminal outcome and summarize it.

The loop only sequences the accepted Phase-9 ``execute_macrostep``; Phase 8
alone ends the run. Results are non-canon simulation instances and, while any
input is DRAFT, exploratory rather than evidence.
"""

from __future__ import annotations

import collections
import hashlib
from typing import Any, Mapping

from simulation.runtime.gumas_battle_controls.constants import MAX_MACROSTEPS
from simulation.runtime.gumas_battle_orchestrator import accepted_source_identities, execute_macrostep

from .scenario import ASYMMETRIC_VERSION, AsymmetricInputs, AsymmetricScenarioError

RUN_META_SCHEMA = "aurora://simulation/gumas/asymmetric_run_meta/v0.1"


def run_to_termination(inputs: AsymmetricInputs, *, max_macrosteps: int = MAX_MACROSTEPS) -> dict[str, Any]:
    state: Mapping[str, Any] = inputs.initial_state
    checkpoint: Mapping[str, Any] | None = None
    ledger: list[str] = []
    final: Mapping[str, Any] | None = None
    weapon_events = 0
    flagship_lost_at: dict[str, int | None] = {}
    while True:
        if len(ledger) >= max_macrosteps:
            raise AsymmetricScenarioError(f"run exceeded {max_macrosteps} macrosteps without a terminal outcome")
        result = execute_macrostep(state, inputs.baseline, inputs.run_context, checkpoint)
        ledger.append(str(result["ledger_entry"]["ledger_entry_sha256"]))
        weapon_events += len((result.get("phase6_receipt") or {}).get("weapon_attempts") or [])
        state, checkpoint, final = result["committed_state"], result["checkpoint"], result
        _note_flagship_losses(flagship_lost_at, result["phase8_resolution_state"])
        if not result["can_continue"]:
            break
    if final is None:
        raise AsymmetricScenarioError("run produced no macrostep")
    return {
        "final_state": final["committed_state"],
        "terminal_outcome": final["phase8_resolution_state"]["terminal_outcome"],
        "macrosteps": len(ledger),
        "ledger_head_sha256": ledger[-1],
        "ledger_chain_sha256": hashlib.sha256("\n".join(ledger).encode("ascii")).hexdigest(),
        "weapon_attempts": weapon_events,
        "final_resolution": final["phase8_resolution_state"],
        "flagship_lost_at_ms": dict(sorted(flagship_lost_at.items())),
    }


def _note_flagship_losses(lost_at: dict[str, int | None], resolution: Mapping[str, Any]) -> None:
    """Keep the battle time at which each side's flagship first left action, or None while it has not."""
    for side, shock in resolution["shock_by_side"].items():
        if lost_at.get(side) is None:
            lost_at[side] = int(resolution["elapsed_ms"]) if shock["command_node_lost"] else None


def side_summary(final_state: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for vessel in final_state.get("vessels", []):
        side = out.setdefault(
            str(vessel["side_id"]),
            {"vessels": 0, "damage_state": collections.Counter(), "disposition": collections.Counter()},
        )
        side["vessels"] += 1
        side["damage_state"][str(vessel.get("damage_state"))] += 1
        side["disposition"][str(vessel.get("disposition"))] += 1
    return {
        side_id: {
            "vessels": data["vessels"],
            "damage_state": dict(sorted(data["damage_state"].items())),
            "disposition": dict(sorted(data["disposition"].items())),
        }
        for side_id, data in sorted(out.items())
    }


def run_meta(inputs: AsymmetricInputs, run: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema": RUN_META_SCHEMA,
        "asymmetric_version": ASYMMETRIC_VERSION,
        "scenario_id": inputs.scenario["scenario_id"],
        "mode": inputs.mode,
        "evidence_grade": inputs.evidence_grade,
        "non_evidence_reasons": list(inputs.non_evidence_reasons),
        "historical_canon_status": "non_canon_simulation_instance",
        "canon_promotion": False,
        "identities": {
            "t0_sha256": inputs.t0["t0_sha256"],
            "run_identity_sha256": inputs.run_context["run_identity_sha256"],
            "manifest_sha256_by_side": {
                side: manifest["manifest_sha256"] for side, manifest in sorted(inputs.manifests_by_side.items())
            },
            "authority_by_side": {
                side: manifest["authority"]["authority_id"]
                for side, manifest in sorted(inputs.manifests_by_side.items())
            },
            "accepted_source_identities": accepted_source_identities(),
        },
        "doctrine_by_side": inputs.doctrine_by_side,
        "outcome": {
            "terminal_outcome": run["terminal_outcome"],
            "macrosteps": run["macrosteps"],
            "final_elapsed_ms": int(run["final_state"]["elapsed_ms"]),
            "weapon_attempts": run["weapon_attempts"],
            "sides": side_summary(run["final_state"]),
            "ledger_head_sha256": run["ledger_head_sha256"],
            "ledger_chain_sha256": run["ledger_chain_sha256"],
            "final_state_sha256": run["final_state"]["state_sha256"],
        },
    }
