"""Versioned constants for GUMAS Phase-6 sensing/EW/targeting/weapons v1.0."""
from __future__ import annotations

PHASE6_CONTRACT_ID = "GUMAS_SENSING_EW_TARGETING_WEAPONS_v1_0"
PHASE6_VERSION = "1.8.0"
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

# Amendment 2026-11-29b (boarding). Dedicated boarding ships launch insertion
# teams at the enemy command node; the teams cross the gap at a fixed closing
# speed relative to the target and fight aboard on arrival. Canon: Sentinel
# insertion decided Kaelor's Rift (board ~+45 min, hub blown ~+115 min) and the
# Dark Star Incident (four 12-person detachments by vacuum insertion).
BOARDING_OPERATIONS_FIELD = "boarding_operations"
BOARDING_COMMITTED_FIELD = "boarding_committed_ship_ids"
BOARDING_TARGET_ROLE = "flagship_command"
# Only ships built around boarding launch teams (Sentinel-class special
# operations, 990). Line ships' marines (240-620) defend their own decks.
BOARDING_MIN_CAPABILITY_Q1000 = 800
# Teams launch only while the target's shields are failing, and arrive only
# through a collapsed shield.
BOARDING_LAUNCH_MAX_SHIELD_Q1000 = 500
# Scenario-local: canon gives no insertion-craft speed. 8 km/s closing relative
# to the target, about twice the fleets' bounded guidance speed.
BOARDING_CLOSING_SPEED_UM_S = 8_000_000_000
BOARDING_SUCCESS_BASE_Q1000 = 100
BOARDING_SUCCESS_PARTY_WEIGHT_Q1000 = 600
BOARDING_SUCCESS_DISRUPTION_WEIGHT_Q1000 = 300
BOARDING_SUCCESS_DEFENSE_WEIGHT_Q1000 = 400
BOARDING_SUCCESS_BOUNDS_Q1000 = (50, 950)

# Amendment 2026-11-29c (sustained fire). Weapons are limited by heat, not only
# by magazines: a salvo adds heat in proportion to its intensity, a fixed amount
# dissipates every macrostep, and a ship holds fire while one more salvo would
# exceed capacity. The sustained rate is set by dissipation, so MAX_EFFECT
# (salvo 800, ~62% duty) and CONTROLLED (salvo 520, ~96% duty) deliver the same
# long-run effect; MAX_EFFECT buys a short opening burst from a cold start.
# Scenario-local calibration from the 2026-11-29 tempo study, not canon.
FIRE_HEAT_FIELD = "fire_heat_q1000_by_ship"
FIRE_HEAT_CAPACITY_Q1000 = 1000
FIRE_HEAT_PER_FULL_SALVO_Q1000 = 600
FIRE_HEAT_DISSIPATION_Q1000 = 300

# Amendment 2026-12-20 (fidelity packet P3: point defence and target profile).
# Optional physical fields written by an opt-in asymmetric scenario. A ship
# without them behaves exactly as before. Hit chance gains a signed size-tier
# term; a point-defended target attrits boarding parties (suit leg always, at a
# rate anchored on Dark Star; craft leg only at a scenario-stated rate). Point
# defence never intercepts ship salvos here: canon scopes it to missiles and
# fighter craft, and the salvo has no weapon-kind split (deferred to P4).
TARGET_PROFILE_FIELD = "target_profile_adjust_q1000"
TARGET_PROFILE_BOUND_Q1000 = 150
POINT_DEFENSE_FIELD = "point_defense_q1000"
POINT_DEFENSE_SUIT_ATTRITION_FIELD = "point_defense_suit_attrition_permille"
POINT_DEFENSE_CRAFT_INTERCEPT_FIELD = "point_defense_craft_intercept_q1000_per_step"

# Amendment 2026-12-21 (fidelity packet P4: multiple mounts). A ship whose T0
# record names weapon mounts fires one attempt per mount, each with its share
# of the salvo and of its cost; heat and the salvo itself are unchanged. Fire
# mode "split" spreads mounts down the ranked eligible targets, "massed" puts
# them all on the best one. Only guided mounts can be intercepted, and only by a
# point-defended target carrying a scenario-stated missile interception rate.
WEAPON_MOUNTS_FIELD = "weapon_mounts"
WEAPON_MOUNTS_MAX = 12
WEAPON_MOUNT_FIRE_MODES = frozenset({"massed", "split"})
WEAPON_KINDS = frozenset({"directed_energy", "kinetic", "guided", "UNKNOWN"})
POINT_DEFENSE_MISSILE_INTERCEPT_FIELD = "point_defense_missile_intercept_q1000"

# Amendment 2026-12-21b (fidelity packet P5: boarding missions). A ship whose
# physical block carries embarked Sentinel detachments commits them as a
# mission instead of the single opportunistic launch: PREPARE, SUPPRESS,
# INSERT (craft leg, then suit leg), then SECURE or ABORT, then RECOVER, after
# which survivors rejoin the reserve. Mission parameters come from the
# scenario calibration on each carrying ship; nothing here is canon.
EMBARKED_DETACHMENTS_FIELD = "embarked_detachments"
BOARDING_MISSION_PARAMETERS_FIELD = "boarding_mission"
RECOVERY_LATTICE_FIELD = "recovery_lattice"
BOARDING_MISSIONS_FIELD = "boarding_missions"
DETACHMENTS_AVAILABLE_FIELD = "embarked_detachments_available"
PRIMARY_TARGETS_FIELD = "phase6_primary_targets"
MISSION_RESTRICTED_STATES = frozenset({"INSERT"})
# Amendment 2026-12-26: states before the craft leave the carrier. A mission in
# one of these ends if its carrier is out of action.
MISSION_ABOARD_STATES = frozenset({"PREPARE", "SUPPRESS"})

# Amendment 2026-12-21c (fidelity packet P6: resupply and air screen). Optional
# physical fields written by an opt-in scenario where CANON text states the
# function; rates, ranges and the screen effect are scenario calibration.
RESUPPLY_FIELD = "resupply"
AIR_SCREEN_FIELD = "air_screen"
AIR_SCREEN_FIELD_RECORD = "air_screen_adjust_q1000"
