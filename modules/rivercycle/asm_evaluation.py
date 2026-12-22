"""Read-only RiverCycle interface for Aurora State Model evaluation (issue #1468).

The native learner foundation is the Aurora State Model (ASM), owned by the
root repository (catalog/contracts/aurora_state_model_contract_v0_2.json).
Its invariants ASM-INV-009 and ASM-INV-012 make telemetry its own data class,
used for observation and evaluation only and never as a training signal or
reward for the run it measures.

``asm_evaluation_record`` wraps one RiverCycle frame in exactly that shape.
It returns data and does nothing else: no file, ledger, memory or run is
touched, and there is no way to set the record's training role.
"""

from __future__ import annotations

from typing import Any

from .types import RiverMediumFrame

ASM_CONTRACT = {
    "contract_id_path": "catalog/contracts/aurora_state_model_contract_v0_2.json",
    "repository": "Aurora_ORIONCORE_Directory_Main",
    "contract_version": "0.2",
    "invariants": ("ASM-INV-001", "ASM-INV-009", "ASM-INV-011", "ASM-INV-012"),
}
RECORD_TYPE = "rivercycle_asm_evaluation_record"
RECORD_VERSION = "1.0.0"


def asm_evaluation_record(frame: RiverMediumFrame) -> dict[str, Any]:
    """One RiverCycle frame labelled as ASM evaluation telemetry."""
    if not isinstance(frame, RiverMediumFrame):
        raise TypeError("asm_evaluation_record takes a RiverMediumFrame")
    return {
        "record_type": RECORD_TYPE,
        "record_version": RECORD_VERSION,
        # ASM-INV-001: every learning record declares these four fields.
        "authority": "evaluation",
        "classification": "telemetry",
        "provenance": {
            "frame_id": frame.frame_id,
            "run_id": frame.run_id,
            "seed": frame.seed,
            "tick": frame.tick,
            "schema_id": frame.schema_id,
            "schema_version": frame.schema_version,
            "cloudbank_revision": frame.provenance.get("cloudbank_revision"),
            "canonrec_revision": frame.provenance.get("canonrec_revision"),
        },
        "promotion_eligibility": "ineligible",
        # ASM-INV-009 / ASM-INV-012.
        "telemetry_role": "observation_only",
        "training_signal": False,
        "reward_for_measured_run": False,
        "asm_contract": dict(ASM_CONTRACT, invariants=list(ASM_CONTRACT["invariants"])),
        "readings": [r.to_dict() for r in frame.readings],
    }
