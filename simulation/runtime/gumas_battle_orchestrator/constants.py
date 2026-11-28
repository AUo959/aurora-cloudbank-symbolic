"""Versioned constants for the deterministic GUMAS Phase-9 orchestrator."""

PHASE9_CONTRACT_ID = "GUMAS_LIVE_OBSERVATION_ORCHESTRATOR_LEDGER_v1_0"
PHASE9_VERSION = "1.0.0"
CANONICAL_JSON_PROFILE = "aurora-canonical-json-v1"
GENESIS_MARKER = "GENESIS"
MISSION_PRESSURE_FLOOR_Q1000 = 500
# POSITION_FOR_ADVANTAGE standoff: this fraction of the shortest effective
# weapon range among the fleet's active vessels (amendment 2026-11-28).
ADVANTAGE_STANDOFF_FRACTION_Q1000 = 800
# A side assesses an enemy hull as out of action (no longer a threat to
# steer on or count in the tactical picture) once its own attributable
# hull-loss estimate reaches this value. It mirrors the Phase-7 disabled
# rule (hull fraction <= 150) using only side-local evidence, per the
# section 4.2 negative information-flow rule (amendment 2026-11-28b).
ASSESSED_OUT_OF_ACTION_HULL_LOSS_Q1000 = 850

RUN_CONTEXT_SCHEMA = "aurora://simulation/gumas/phase9_run_context/v1.0"
OBSERVATION_RECEIPT_SCHEMA = "aurora://simulation/gumas/live_command_observation_receipt/v1.0"
LEDGER_ENTRY_SCHEMA = "aurora://simulation/gumas/phase9_ledger_entry/v1.0"
