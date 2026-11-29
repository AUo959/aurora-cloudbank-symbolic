"""Scenario-local constants for deterministic GUMAS Phase-8 resolution."""

PHASE8_CONTRACT_ID = "GUMAS_MORALE_RESOLUTION_TERMINATION_v1_0"
PHASE8_VERSION = "1.4.0"
CANONICAL_JSON_PROFILE = "aurora-canonical-json-v1"

WITHDRAWAL_BOUNDARY_UM = 20_000_000_000_000
HARD_LIMIT_MS = 21_600_000
CEASEFIRE_OFFER_TTL_MACROSTEPS = 3
MUTUAL_DISENGAGE_REQUIRED_STREAK = 2
WITHDRAWAL_SUCCESS_FRACTION_Q1000 = 700
# Broken contact: no combat-effective pair within weapon reach, no fresh weapon
# effect, and separation not closing, held continuously for this long.
CONTACT_LAPSE_WINDOW_MS = 1_800_000
# Standoff: after the first weapon effect, no further effect for this long
# while both sides keep combat-effective ships, whatever the range.
STANDOFF_WINDOW_MS = 3_600_000
# Rout (amendment 2026-11-28f): a side whose morale, cohesion, and combat
# strength have broken, clearly worse than its opponent's, for this long loses
# the field whatever its commander ordered. The break threshold scales with
# commander resolve, so the same losses rout one fleet and not another.
ROUT_BREAK_WEIGHTS_Q1000 = {
    "morale_deficit": 400,
    "cohesion_deficit": 300,
    "combat_deficit": 300,
}
ROUT_THRESHOLD_BASE_Q1000 = 250
ROUT_THRESHOLD_RESOLVE_SPAN_Q1000 = 300
ROUT_MIN_MARGIN_Q1000 = 120
ROUT_WINDOW_MS = 120_000

# Command-node loss (amendment 2026-11-29a): when a side's flagship leaves the
# fight (disabled, destroyed, or later boarded), every surviving ship of that
# side takes a one-time shock. Canon: the Sentinel demolition of the command hub
# broke the AI fleet's coordination at Kaelor's Rift, and boarding Crown Dark
# collapsed the Shadow Fleet's distributed command in the Dark Star Incident.
COMMAND_NODE_ROLE = "flagship_command"
COMMAND_NODE_LOSS_COHESION_Q1000 = 250
COMMAND_NODE_LOSS_MORALE_Q1000 = 120

BATTLE_SHOCK_WEIGHTS_Q1000 = {
    "fleet_hull_loss": 700,
    "new_incapacity": 300,
}
MORALE_LOSS_WEIGHTS_Q1000 = {
    "local_hull_loss": 500,
    "fleet_hull_loss": 300,
    "new_incapacity": 200,
}
COHESION_LOSS_WEIGHTS_Q1000 = {
    "fleet_hull_loss": 400,
    "new_incapacity": 300,
    "shock_coupled_dissent": 300,
}
SURRENDER_PRESSURE_WEIGHTS_Q1000 = {
    "combat_deficit": 300,
    "hull_deficit": 250,
    "morale_deficit": 200,
    "cohesion_deficit": 100,
    "withdrawal_failure": 150,
}
SURRENDER_THRESHOLD_BASE_Q1000 = 500
SURRENDER_THRESHOLD_RESOLVE_SPAN_Q1000 = 250
SURRENDER_MAX_COMBAT_EFFECTIVE_FRACTION_Q1000 = 500
SURRENDER_MAX_FLEET_MORALE_Q1000 = 450

ACTIVE_PHYSICAL_DISPOSITIONS = {"combat_capable", "degraded"}
SURVIVING_PHYSICAL_DISPOSITIONS = {"combat_capable", "degraded", "disabled"}
KNOWN_STRATEGIC_POSTURES = {
    "PRESS",
    "POSITIONAL_MANEUVER",
    "HOLD",
    "DISENGAGE",
    "CEASEFIRE_PROBE",
}
