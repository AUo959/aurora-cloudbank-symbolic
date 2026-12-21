"""Scenario-local constants for deterministic Phase-7 damage resolution."""

PHASE7_CONTRACT_ID = "GUMAS_DAMAGE_DISPOSITION_v1_0"
PHASE7_VERSION = "1.3.0"
CANONICAL_JSON_PROFILE = "aurora-canonical-json-v1"

ARMOR_ABSORPTION_EFFICIENCY_Q1000 = 850
DAMAGE_CONTROL_MAX_MITIGATION_Q1000 = 250

READINESS_SHOCK_WEIGHTS_Q1000 = {
    "propulsion": 900,
    "weapons": 900,
    "sensors": 700,
    "ew": 700,
    "damage_control": 800,
    "overall": 600,
}

READINESS_FIELDS = (
    "overall",
    "sensors",
    "ew",
    "propulsion",
    "weapons",
    "damage_control",
)

PROTECTED_PRIOR_DISPOSITIONS = {"destroyed"}

# Amendment 2026-11-29b (boarding): a seized command ship loses command and
# control. Its overall readiness drops to this value, which classifies it as
# disabled; its hull, shields and armour are unchanged.
BOARDING_SEIZED_OVERALL_READINESS_Q1000 = 0

# Amendment 2026-11-29d (shield regeneration). A ship that takes no hit in a
# macrostep regains this fraction of its maximum shield, paid from energy, so a
# shields-down window closes unless the attacker keeps up fire. 15 per 1000 per
# 10 s step recharges an empty shield in about 11 minutes. Scenario-local
# calibration from the 2026-11-29 tempo study, not canon.
SHIELD_REGEN_PER_STEP_Q1000 = 15
SHIELD_REGEN_ENERGY_COST_Q1000 = 1
SHIELD_REGEN_EXCLUDED_DISPOSITIONS = frozenset(
    {"destroyed", "disabled", "surrendered", "noncombatant", "protected"}
)

# Amendment 2026-12-21c (fidelity packet P6): armor repair by ships whose
# physical block carries repair_drones (written only where CANON text states
# repair drones). Rate and range are scenario calibration on the repairer.
REPAIR_DRONES_FIELD = "repair_drones"
