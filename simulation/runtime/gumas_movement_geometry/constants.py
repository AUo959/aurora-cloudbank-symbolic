"""Versioned integer constants for GUMAS movement/geometry v1.0."""
from __future__ import annotations

MOVEMENT_CONTRACT_ID = "GUMAS_MOVEMENT_GEOMETRY_v1_0"
MOVEMENT_VERSION = "1.2.0"
CANONICAL_JSON_PROFILE = "aurora-canonical-json-v1"

Q12 = 1_000_000_000_000
CORDIC_XY_Q = 1 << 60
CORDIC_ANGLE_Q = 1 << 62
CORDIC_K_INV_Q60 = 700_114_967_507_363_238
CORDIC_ATAN_TURN_Q62 = (
    576460752303423488,
    340304653033718298,
    179807632645220259,
    91273161881380487,
    45813697873323707,
    22929182573009054,
    11467389120678282,
    5734044481687724,
    2867065987018958,
    1433538461969102,
    716769914547871,
    358385042719534,
    179192532040472,
    89596267355325,
    44798133844548,
    22399066943135,
    11199533474175,
    5599766737413,
    2799883368747,
    1399941684379,
    699970842190,
    349985421095,
    174992710548,
    87496355274,
    43748177637,
    21874088818,
    10937044409,
    5468522205,
    2734261102,
    1367130551,
    683565276,
    341782638,
    170891319,
    85445659,
    42722830,
    21361415,
    10680707,
    5340354,
    2670177,
    1335088,
    667544,
    333772,
    166886,
    83443,
    41722,
    20861,
    10430,
    5215,
)

P17_AXES_UM = (190_000_000_000, 135_000_000_000, 90_000_000_000)
P17_MU_UM3_S2 = 2_000_718_121_058_566_600_000_000_000
P17_ROTATION_PERIOD_MS = 28_080_000
P17_PHASE_T0_Q12 = 0
P17_WITHDRAWAL_RADIUS_UM = 20_000_000_000_000
MACROSTEP_MS = 10_000
SUBSTEP_MS = 100
SUBSTEPS_PER_MACROSTEP = MACROSTEP_MS // SUBSTEP_MS
MAX_RUN_DURATION_MS = 21_600_000
NEWTONIAN_SPEED_CEILING_UM_S = 5_995_849_160_000

STRATEGIC_THROTTLE_CAP_Q1000 = {
    "HOLD": 400,
    "PRESS": 1000,
    "POSITIONAL_MANEUVER": 800,
    "DISENGAGE": 900,
    "CEASEFIRE_PROBE": 300,
}
NAVIGATION_THROTTLE_DEMAND_Q1000 = {
    "HOLD_VECTOR": 0,
    "POSITION_FOR_ADVANTAGE": 800,
    "EVASIVE_VECTOR": 850,
    "WITHDRAW_VECTOR": 900,
}
# Range-seeking guidance for POSITION_FOR_ADVANTAGE with a contact reference
# (amendment 2026-11-28). The commanded closing speed is the standoff error
# divided by the time constant, capped in magnitude.
ADVANTAGE_GUIDANCE_TIME_CONSTANT_S = 200
ADVANTAGE_APPROACH_SPEED_CAP_UM_S = 4_000_000_000

# Bounded guidance for EVASIVE_VECTOR and for POSITION_FOR_ADVANTAGE without a
# contact reference (amendment 2026-11-28b). The guidance direction becomes a
# desired velocity of this magnitude in the P17 frame, instead of an unbounded
# full-throttle burn. Equal to the advantage approach cap by design.
TACTICAL_MANEUVER_SPEED_CAP_UM_S = ADVANTAGE_APPROACH_SPEED_CAP_UM_S

# Dispositions whose commanded thrust is suppressed (amendment 2026-11-28).
UNPOWERED_DISPOSITIONS = frozenset({"destroyed", "disabled"})

ENGINEERING_PROPULSION_CAP_Q1000 = {
    "BALANCED_POWER": 800,
    "REINFORCE_DEFENSE": 650,
    "PRIORITIZE_PROPULSION": 1000,
    "DAMAGE_CONTROL_SURGE": 500,
}

# Amendment 2026-12-21d (Phase-5 v1.2.0): optional delta-v budget. A vessel
# whose physical block carries DELTA_V_BUDGET_FIELD spends delta-v as it
# thrusts and coasts once the budget is gone. Vessels without it are
# unchanged.
DELTA_V_BUDGET_FIELD = "delta_v_budget_um_s"
DELTA_V_SPENT_FIELD = "delta_v_spent_um_s"
