"""Versioned constants for GUMAS Phase-6 sensing/EW/targeting/weapons v1.0."""
from __future__ import annotations

PHASE6_CONTRACT_ID = "GUMAS_SENSING_EW_TARGETING_WEAPONS_v1_0"
PHASE6_VERSION = "1.1.0"
CANONICAL_JSON_PROFILE = "aurora-canonical-json-v1"

CONTACT_MIN_Q1000 = 150
CLASSIFY_SUSPECT_Q1000 = 300
CLASSIFY_HOSTILE_Q1000 = 600
# Amendment 2026-11-28d: top-level state field carrying observer|target pairs
# confirmed hostile on the previous step, kept while the contact is unbroken.
HOSTILE_TRACK_MEMORY_FIELD = "hostile_track_memory"
PASSIVE_TRACK_BONUS_Q1000 = 75
PROTECT_NETWORK_MULTIPLIER_Q1000 = 1250
ACTIVE_JAM_TRACK_MULTIPLIER_Q1000 = 500
DECEPTION_TRACK_MULTIPLIER_Q1000 = 150
DECEPTION_IDENTITY_MULTIPLIER_Q1000 = 650

FIRE_CONTACT_THRESHOLD_Q1000 = {
    "HOLD_FIRE": 1001,
    "CONTROLLED_FIRE": 650,
    "MAX_EFFECT_FIRE": 500,
}
# Amendment 2026-11-28e (rules of engagement): the classifications each fire
# intent may engage. MAX_EFFECT_FIRE is weapons-free on suspected hostiles, as
# in the canon Dark Star Incident (an unidentified cloaked fleet was fought);
# CONTROLLED_FIRE still requires a confirmed hostile.
FIRE_ELIGIBLE_CLASSIFICATIONS = {
    "HOLD_FIRE": frozenset(),
    "CONTROLLED_FIRE": frozenset({"hostile_confirmed"}),
    "MAX_EFFECT_FIRE": frozenset({"hostile_confirmed", "suspected_hostile"}),
}
TACTICAL_INTENSITY_Q1000 = {
    "HOLD_FIRE": 0,
    "CONTROLLED_FIRE": 650,
    "MAX_EFFECT_FIRE": 1000,
}
LOGISTICS_EXPENDITURE_Q1000 = {
    "CONSERVE": 600,
    "BALANCED_EXPENDITURE": 800,
    "SURGE_EXPENDITURE": 1000,
}
EW_MODES = {
    "PASSIVE_TRACK",
    "PROTECT_NETWORK",
    "ACTIVE_JAM",
    "DECEPTIVE_EMISSIONS",
}
PROTECTED_DISPOSITIONS = {
    "surrendered",
    "disabled",
    "destroyed",
    "noncombatant",
    "protected",
}
