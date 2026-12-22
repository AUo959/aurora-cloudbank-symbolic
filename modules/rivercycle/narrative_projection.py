"""Versioned projection of a RiverCycle state for the Narrative River Adapter.

Narrative River consumes this projection; it does not recompute RiverCycle.
The projection fills only the frame fields that RiverCycle can support from
run evidence. Scene objective, viewpoint, actor interpretation and prose stay
with the author and the adapter. Every item keeps its run-ledger provenance,
marked ``draft`` authority because run state is not canon.
"""

from __future__ import annotations

from typing import Any

from .state_types import Evidence, RiverCycleState

PROJECTION_ID = "aurora.rivercycle.narrative_projection/v1"
PROJECTION_VERSION = "1.0.0"


def _provenance(
    evidence: tuple[Evidence, ...] | list[Evidence],
) -> list[dict[str, Any]]:
    return [
        {
            "source_type": "l1_run_ledger",
            "source_id": e.ledger_id or e.ref,
            "authority_status": "draft",
            "confidence": 1.0,
        }
        for e in evidence
    ]


def _flows(state: RiverCycleState) -> list[dict[str, Any]]:
    return [
        {
            "flow_id": f.flow_id,
            "flow_type": f.flow_type,
            "source_id": f.source_id,
            "target_id": f.target_id,
            "carrier": f.carrier,
            "strength": 1.0,
            "provenance": _provenance(f.evidence),
            "confidence": 1.0,
        }
        for f in state.flows
    ]


def _sediment(state: RiverCycleState) -> list[dict[str, Any]]:
    return [
        {
            "sediment_id": s.sediment_id,
            "source_event_id": s.origin.ledger_id or s.origin.ref,
            "description": s.description,
            "affected_actor_ids": [],
            "current_effect": "",
            "resolution_status": s.status,
        }
        for s in state.sediment
    ]


def _reservoirs(state: RiverCycleState) -> list[dict[str, Any]]:
    return [
        {
            "reservoir_id": r.reservoir_id,
            "reservoir_type": r.reservoir_type,
            # Fraction of what flowed in that has been released; 1.0 when nothing is held.
            "capacity": r.released / r.inflow if r.inflow else 1.0,
            "absorbs": [
                p.pressure_id
                for p in state.pressures
                if p.pressure_type == "delivery_backlog"
            ],
            "failure_condition": "",
        }
        for r in state.reservoirs
    ]


def _channels(state: RiverCycleState) -> list[dict[str, Any]]:
    return [
        {
            "channel_id": c.channel_id,
            "channel_type": "run_ledger",
            "state": c.state,
            "turbulence": 0.0,
            "notes": c.reason or "",
        }
        for c in state.channel_conditions
    ]


def _evidence_claims(state: RiverCycleState) -> list[dict[str, Any]]:
    return [
        {
            "claim_id": p.pressure_id,
            "claim": f"{p.pressure_type} measured at {p.magnitude:.4f} ({p.unit}) by {p.formula_id}.",
            "status": "instrument_output",
            "support": [e.ref for e in p.evidence],
            "contradictions": [],
            "provenance": _provenance(p.evidence),
            "confidence": 1.0,
        }
        for p in state.pressures
    ]


def project_for_narrative(state: RiverCycleState) -> dict[str, Any]:
    """Return the Narrative River fields RiverCycle can supply for this state."""
    return {
        "projection_id": PROJECTION_ID,
        "projection_version": PROJECTION_VERSION,
        "source_state_id": state.state_id,
        "source_state_hash": state.source_state_hash,
        "tick": state.tick,
        "authority_status": "draft",
        "incoming_flows": _flows(state),
        "active_pressures": {p.pressure_id: p.magnitude for p in state.pressures},
        "sediment": _sediment(state),
        "reservoirs": _reservoirs(state),
        "channel_conditions": _channels(state),
        "evidence_state": _evidence_claims(state),
        "actor_interpretations": [],
        "unresolved_questions": list(state.unresolved_questions),
    }
