# GUMAS Deterministic Sensing, EW, Targeting, and Weapons Specification v1.0

**Date:** 2026-08-13  
**Layer:** L2 tactical simulation  
**Status:** normative Phase-6 contract; no damage/termination/reporting authority  
**Task:** `TASK-20260812-gumas-deterministic-battle-runtime`  
**PR:** `#1506`

## Purpose

Define the deterministic bridge from accepted Phase-5 physical state plus accepted command-policy orders into observation, electronic-warfare, target-selection, and weapon-effect descriptors.

Phase 6 must make ship-class and polity substitutions matter through resolved/calibrated numeric capabilities. It may not branch on class names, polity names, prose, or model judgment.

Phase 6 does **not** apply shield, armor, hull, subsystem, morale, cohesion, surrender, ceasefire, or termination changes. Those remain later phases.

## Controlling inputs

A valid Phase-6 step requires:

1. accepted restored GUMAS runtime `2.0.1-restored.2`;
2. pinned CanonRec commit `dc629a566b2f42fa1c652140b9eef72a4fb0d58a`;
3. accepted CanonRec control manifest SHA-256 `cd8a22b8d8721106ab94f5f881685cbd8f58c95beeb8f2d86853e09fd61bdfdc`;
4. accepted T0 SHA-256 `47d31a29d882e565d15ba074e84c999952a689f06242362e14210e8777a548ec`;
5. accepted command-policy bundle SHA-256 `8c9ba9d413945404e7648c8f427b660576b0e85887c7639a0944f56b38585b3f`;
6. accepted movement bundle SHA-256 `565ef76f94cef320a4e4e8a0cbf75a301270eeef4326975b4cf41681d46bab57`;
7. accepted physical movement-state input;
8. accepted command receipt for each active fleet;
9. frozen run seed material and deterministic child-random contract when a weapon draw is required.

Any identity change changes run identity.

## Canon/provenance boundary

Current CanonRec contains richer weapon prose for some classes, but the accepted tactical resolver does not yet expose a normalized cross-class weapon-family schema for every valid substitute class.

Therefore Phase 6 v1.0 uses one **effective-salvo abstraction** driven only by already accepted class-agnostic numeric fields:

- `firepower_milliunits`;
- `effective_weapon_range_m`;
- `sensor_range_m`;
- `capability_q1000.sensors`;
- `capability_q1000.electronic_warfare`;
- `capability_q1000.stealth`;
- `capability_q1000.mobility`;
- readiness/resource state.

This does not claim that all canonical vessels literally use the same weapon. It is a scenario-local numerical combat abstraction until CanonRec provides a normalized weapon-family contract across substitute rosters.

Future canonical weapon-family data may extend the resolver without changing the fundamental Phase-6 interface.

## Authoritative numeric representation

Authoritative Phase-6 arithmetic is integer/fixed-point.

- positions: integer micrometres from Phase 5;
- velocities: integer micrometres/second from Phase 5;
- ranges: integer micrometres;
- capability/readiness/quality/probability values: integer q1000;
- weapon effect: integer milliunits;
- deterministic random draw: integer q1000 derived from SHA-256 child material;
- canonical serialization: `aurora-canonical-json-v1`.

Python `hash()`, ambient randomness, wall-clock values, non-finite numbers, and platform-dependent floating branches are forbidden.

## Step ordering

For each Phase-6 macrostep:

1. validate input identities and stable vessel order;
2. build physical truth geometry from Phase-5 state;
3. generate raw sensor contacts;
4. resolve EW attack/protection/deception effects;
5. commit the observation/contact state;
6. evaluate target eligibility from committed contacts plus ROE;
7. select targets deterministically;
8. create weapon attempts for authorized shooters;
9. resolve deterministic shot/intercept exposure;
10. apply shooter resource expenditure only;
11. emit immutable Phase-7 effect descriptors;
12. hash observation state, fire-control state, and Phase-6 receipt.

Damage is not applied during this sequence.

## Sensor-contact model

A contact candidate exists only when:

- source and target are different vessels;
- source and target are not on the same side for Run 0;
- target is within source `sensor_range_m`;
- the Phase-5 P17 occultation function reports clear line of sight.

The simulation may know truth-side identity internally, but the targeting layer may act only on the committed contact classification.

### Range quality

Let:

`range_fraction_q1000 = clamp(round_half_even(distance_um * 1000 / sensor_range_um), 0, 1000)`

`range_quality_q1000 = 250 + round_half_even(750 * (1000 - range_fraction_q1000) / 1000)`

This gives a nonzero track-quality floor at the calibrated sensor boundary while still rewarding proximity.

### Raw contact quality

`raw_contact_q1000 = clamp(round_half_even(
    4 * sensors_q1000
  + 3 * range_quality_q1000
  + 3 * sensor_readiness_q1000
  - 5 * target_stealth_q1000
) / 10, 0, 1000)`

A contact with quality below `150` is not committed as an actionable track.

### Identity quality

Initial-combatant rosters are known before the flash-rebellion engagement, but same-polity identification can still be degraded by EW.

`identity_quality_q1000` begins at `raw_contact_q1000` and is modified separately by deceptive emissions.

Classification thresholds:

- `< 300`: `unknown`;
- `300..599`: `suspected_hostile`;
- `>= 600`: `hostile_confirmed`.

Weapon targeting requires `hostile_confirmed` unless a later versioned ROE explicitly allows otherwise.

**Amendment 2026-11-28d (hostile-ID track memory, Phase-6 v1.1.0).** A confirmation now persists while the track is unbroken:

- The Phase-6 state carries a sorted top-level `hostile_track_memory` field. Each entry is an `observer_ship_id|target_ship_id` pair whose contact was `hostile_confirmed` on the step that produced the state.
- On the next step, a contact for a remembered pair is classified `hostile_confirmed` even if its identity quality has fallen below 600. Its `classification_basis` is then `unbroken_track_memory`; otherwise it is `identity_quality`.
- A pair drops out of memory the first step it has no contact: out of sensor range, occulted, or the observer destroyed. After that it must be re-confirmed from identity quality.
- Memory is per observer. One ship's confirmation does not confirm the target for another ship.
- A malformed memory field fails closed.

## Electronic warfare

EW actions come only from accepted `ew_sensors` specialist intents:

- `PASSIVE_TRACK`;
- `PROTECT_NETWORK`;
- `ACTIVE_JAM`;
- `DECEPTIVE_EMISSIONS`.

Each vessel's EW strength is:

`ew_strength_q1000 = round_half_even(electronic_warfare_q1000 * ew_readiness_q1000 / 1000)`

EW range is scenario-local and equals the vessel's calibrated sensor range in Phase 6 v1.0.

### ACTIVE_JAM

For each visible enemy contact within EW range:

`jam_pressure = round_half_even(attacker_ew_strength * ew_range_quality / 1000)`

Defender protection:

- base: defender EW strength;
- `PROTECT_NETWORK`: protection multiplier `1250/1000`;
- otherwise multiplier `1000/1000`.

`net_jam = max(0, jam_pressure - protected_defender_ew)`

Track quality loses:

`round_half_even(net_jam * 500 / 1000)`.

### DECEPTIVE_EMISSIONS

Uses the same net-EW calculation, but applies primarily to identity:

- identity-quality loss multiplier: `650/1000`;
- track-quality loss multiplier: `150/1000`.

Phase 6 v1.0 does not create phantom vessels. Deception degrades classification of real tracks only.

### PASSIVE_TRACK

Adds no offensive EW pressure. It grants a deterministic self track-quality bonus of `+75 q1000` after EW resolution, capped at 1000.

### PROTECT_NETWORK

Adds no offensive EW pressure and only increases defensive EW protection as defined above.

All simultaneous EW contributions are accumulated by stable attacker `ship_id` order and summed before clamping so dictionary insertion order cannot affect results.

## Target eligibility

A target is eligible only when all are true:

1. target is an initial combatant on the opposing side;
2. target disposition is not `surrendered`, `disabled`, `destroyed`, or another later protected/noncombatant state;
3. committed contact classification is eligible for the tactical intent (see the ROE amendment below);
4. committed contact quality meets the tactical fire threshold;
5. target is within the shooter's `effective_weapon_range_m`;
6. P17 does not occult shooter-to-target line of sight at the authoritative phase;
7. shooter readiness/resources permit a firing attempt.

Fire thresholds by tactical intent:

- `HOLD_FIRE`: no target may be selected;
- `CONTROLLED_FIRE`: contact quality >= `650`;
- `MAX_EFFECT_FIRE`: contact quality >= `500`.

ROE remains: military targets only; disabled or surrendered vessels are not valid targets.

**Amendment 2026-11-28e (versioned ROE, Phase-6 v1.1.0).** The classifications each tactical intent may engage are:

- `HOLD_FIRE`: none;
- `CONTROLLED_FIRE`: `hostile_confirmed` only;
- `MAX_EFFECT_FIRE`: `hostile_confirmed` or `suspected_hostile`.

`unknown` contacts are never engaged. The reason comes from the canon check recorded in `GUMAS__FINDING__STEALTH_VS_FIRE_CONTROL_CANON_CHECK__v1.0__2026-11-28.md`. Stealth-saturated classes (Sentinel, Obsidian; stealth 1000) top out at an identity quality of about 492 against each other, so under the v1.0 rule they could never be engaged. The concluded canon Dark Star Incident records Union forces fighting an unidentified cloaked fleet. In Run 0, the battle then resolves at macrostep 263 as `combat_incapacity` (rebels victor) instead of ending in a standoff. The owner selected this option on 2026-11-28.

## Target selection

Target selection is numeric and class-agnostic.

For each eligible target:

`proximity_q1000 = clamp(1000 - round_half_even(distance_um * 1000 / weapon_range_um), 0, 1000)`

`threat_q1000 = clamp(round_half_even(target_firepower_milliunits * 1000 / 20000), 0, 1000)`

`target_score = 5 * contact_quality_q1000 + 3 * threat_q1000 + 2 * proximity_q1000`

Select highest score. Exact ties resolve to lexicographically smallest complete `ship_id`.

No role-name, class-name, polity-name, narrative, or hidden priority branch is allowed.

## Effective salvo

Phase 6 v1.0 authorizes at most one effective salvo per combat-capable vessel per macrostep.

Tactical intensity:

- `HOLD_FIRE`: 0;
- `CONTROLLED_FIRE`: 650 q1000;
- `MAX_EFFECT_FIRE`: 1000 q1000.

Logistics expenditure multiplier:

- `CONSERVE`: 600;
- `BALANCED_EXPENDITURE`: 800;
- `SURGE_EXPENDITURE`: 1000.

`salvo_intensity = round_half_even(tactical_intensity * logistics_multiplier / 1000)`

Shooter weapon readiness multiplies salvo intensity before effect calculation.

## Hit probability and deterministic child draw

Weapon uncertainty is permitted only through an order-independent labeled child draw.

Child material:

`AURORA::GUMAS::PHASE6::SHOT::{seed_u64_hex}::{macrostep_index}::{shooter_id}::{target_id}::{shot_ordinal}::{phase6_source_sha256}`

Compute SHA-256 over UTF-8 bytes. Interpret the first 8 bytes as unsigned big-endian integer.

`draw_q1000 = floor(u64 * 1000 / 2^64)`

No mutable RNG stream is consumed. Adding an unrelated shot cannot perturb another shot's draw.

### Hit chance

`range_margin_q1000 = proximity_q1000`

`weapon_readiness_q1000 = shooter.readiness_q1000.weapons`

`target_evasion_q1000 = target.capability_q1000.mobility`

If the target fleet's navigation intent is `EVASIVE_VECTOR`, add `150` to target evasion, capped at 1000.

`hit_chance_q1000 = clamp(
    50
  + round_half_even(500 * contact_quality_q1000 / 1000)
  + round_half_even(200 * range_margin_q1000 / 1000)
  + round_half_even(200 * weapon_readiness_q1000 / 1000)
  - round_half_even(250 * target_evasion_q1000 / 1000),
  25,
  975
)`

`hit = draw_q1000 < hit_chance_q1000`

The hit chance must be exposed in the receipt. The draw must be exposed so replay is auditable.

## Effect descriptor

A miss emits an attempt with `delivered_effect_milliunits = 0`.

For a hit:

`base_effect = round_half_even(
    shooter.firepower_milliunits
  * salvo_intensity_q1000
  * weapon_readiness_q1000
  / 1_000_000
)`

`impact_quality_q1000 = clamp(500 + round_half_even((hit_chance_q1000 - draw_q1000) / 2), 250, 1000)`

`delivered_effect_milliunits = round_half_even(base_effect * impact_quality_q1000 / 1000)`

Phase 6 emits this value only. Phase 7 decides how shields, armor, hull, and systems absorb or suffer it.

## Shooter resource expenditure

A firing attempt consumes self resources whether it hits or misses.

For `salvo_intensity_q1000 > 0`:

`ammo_cost_q1000 = max(1, round_half_even(12 * salvo_intensity_q1000 / 1000))`

`energy_cost_q1000 = max(1, round_half_even(8 * salvo_intensity_q1000 / 1000))`

If required resources are unavailable, the attempt is rejected fail-closed with reason `insufficient_resources`.

Resource decrements are part of the authoritative Phase-6 state and are included in its hash.

These costs are `SCENARIO_LOCAL` control calibration, not canon.

## Boarding (amendment 2026-11-29b, Phase-6 v1.2.0)

Both canon fleet battles were decided by boarding the enemy command node. At Kaelor's Rift, Sentinels boarded about 45 minutes in and destroyed the station command hub about 70 minutes later; the AI fleet lost coordination and withdrew (`events/event_battle_of_kaelors_rift.json`). In the Dark Star Incident, four 12-person Sentinel detachments boarded Crown Dark by vacuum insertion, its distributed command collapsed, and the Shadow Fleet withdrew (`events/event_dark_star_incident_4718_224.json`). Marshal doctrine is to "disable ships through infiltration rather than outright destruction" (`Ship-to-Ship_Combat_Dynamics.csv`).

The T0 constructor already computes `boarding_q1000` for every vessel. Until this amendment no phase read it.

A 2026-11-29 probe of the Run-0 geometry found that the fleets never close inside about 3,500 km, at about 4 km/s relative speed. Boarding therefore cannot wait for ships to come alongside. It is modelled as an insertion team launched from standoff.

**Who launches.** Only a vessel whose `boarding_q1000` is at least `BOARDING_MIN_CAPABILITY_Q1000 = 800`. In Run 0, that is the two Sentinel-class special-operations ships per side (990). Line ships' boarding values (120 to 620) represent their own security troops, which defend their decks. Each such vessel launches at most one team per battle, because canon treats losing operatives as costly and suit repairs take weeks. Vessels that have launched are listed in the top-level state field `boarding_committed_ship_ids`.

**Target.** The enemy side's command node, its one `flagship_command` vessel. A side with no command node is never boarded.

**Launch conditions**, all of them, evaluated on the Phase-6 input state:

1. the launcher is not in a protected disposition, and its fleet's tactical intent is not `HOLD_FIRE`;
2. the target is not in a protected disposition;
3. the target's shield fraction is at most `BOARDING_LAUNCH_MAX_SHIELD_Q1000 = 500`, so its defences are visibly failing;
4. the launcher holds a contact on the target whose classification and quality are fire-eligible for its tactical intent, as for weapons;
5. the target is within the launcher's own effective weapon range.

**Transit.** A team closes at `BOARDING_CLOSING_SPEED_UM_S = 8 km/s` relative to its target, steering with it. Its remaining distance falls by 80 km each 10-second macrostep, so a launch at 3,500 km arrives after 44 macrosteps (about 7 minutes). Teams in flight are carried in the top-level state field `boarding_operations`. Canon gives no insertion-craft speed, so this value is scenario-local. It is about twice the fleets' bounded guidance speed.

**Arrival.** In the macrostep its remaining distance reaches zero, a team resolves against the target as it stands at the start of that Phase-6 step:

- target in a protected disposition: `target_out_of_action`;
- target shield current above zero: `repelled_by_shields`, since insertion needs a collapsed shield;
- otherwise the team assaults. Its success chance is:

`chance = clamp(100 + 600 * party_strength / 1000 + 300 * (1000 - target_overall_readiness) / 1000 - 400 * target_boarding_q1000 / 1000, 50, 950)`

`party_strength` is the launcher's `boarding_q1000` at launch. The deterministic draw is the first 8 bytes of SHA-256 over `AURORA::GUMAS::PHASE6::BOARDING_ASSAULT::<seed hex>::<operation_id>::<phase6 source sha>`, scaled to `[0,1000)`. The outcome is `command_seized` when `draw < chance`, else `assault_failed`.

A Sentinel team (990) against an undamaged Judicator (security 440, full readiness) succeeds about 52% of the time, and about 67% against one at half readiness.

**Outputs.** The Phase-6 receipt gains:

- `boarding`, with `launches`, `resolutions`, `in_flight` and `committed_ship_ids`;
- `boarding_effect_descriptors`, one per `command_seized`, with `boarding_effect_id`, `kind = command_seized`, `source_ship_id`, `target_ship_id` and `source_state_sha256`.

Phase 6 still applies no damage. Phase 7 applies seizures (Phase-7 amendment 2026-11-29b), and Phase 8 turns the loss of the command node into a side-wide shock (Phase-8 amendment 2026-11-29a).

Not modelled yet:

- interception of teams in transit by point defence or fighters;
- team casualties when an assault fails;
- launches against ships other than the command node;
- carrier-launched teams from Judicator boarding cutters.

**Finding (2026-11-29, three exploratory battles, not evidence).** In every battle, each side's Sentinel-class ships launched at about step 190, as soon as the enemy flagship's shields fell below half. They launched about 5,300 km out, for a transit of about 11 minutes. Every team arrived as `target_out_of_action`: both flagships were disabled or destroyed within about a minute of losing their shields. The mechanism behaves as specified. The gap is tempo. Canon's Kaelor's Rift ran about 100 minutes, while these battles are decided about 8 minutes after the first shot. The owner chose to ship boarding as specified and to study engagement tempo next, rather than tune boarding to fire.

## Sustained fire (amendment 2026-11-29c, Phase-6 v1.3.0)

Weapons are limited by heat as well as by magazines. The 2026-11-29 tempo study found every ship firing a full salvo every 10 s macrostep until its ammunition ran out, so capital ships were out of action a median 70 s after their first hit, against canon fleet actions of about 100 minutes.

- State field `fire_heat_q1000_by_ship` maps `ship_id` to carried heat. A missing field or a missing ship means cold (0). Ships at 0 after dissipation are omitted.
- A salvo adds `max(1, round_half_even(600 * salvo_intensity_q1000 / 1000))` heat. A ship whose carried heat plus that amount exceeds capacity 1000 does not fire. Its attempt is rejected with `rejection_reason = "thermal_limit"` and spends no ammunition or energy.
- Resources are checked first. A ship short of ammunition or energy is rejected as `insufficient_resources` whatever its heat.
- After all shots, each ship's heat becomes `carried + added - 300`, floored at 0.
- The sustained rate is set by dissipation. MAX_EFFECT with BALANCED logistics (salvo 800, heat 480) fires about 62% of steps. CONTROLLED (salvo 520, heat 312) fires about 96%. Long-run delivered intensity is about 500 for both, and MAX_EFFECT gains only an opening burst from a cold start.

All values are scenario-local calibration from the tempo study, not canon.

## Point defence and target profile (amendment 2026-12-20, Phase-6 v1.4.0)

Fidelity packet P3. Both mechanisms read optional fields in a ship's `physical` block. Only an opt-in asymmetric scenario with a `point_defense` calibration writes them (`gumas_asymmetric/point_defense.py`, `gumas-point-defense-v0.1`). A ship without them behaves exactly as under v1.3.0.

| Field | Meaning | Source |
| --- | --- | --- |
| `target_profile_adjust_q1000` | Signed term added to hit chance, from the target's P2 size tier: light -50, escort 0, capital +50, super-capital +75, UNKNOWN 0. Bounded to +/-150; a value outside the bound fails closed. | SCENARIO_LOCAL_CALIBRATION |
| `point_defense_q1000` | Point defence present (1000). Written only where CANON text states point defence: a bound vessel's CANON kit anchors, else the class record's CANON `key_features`, `canonical_capabilities` or `primary_weapons`. Other ships carry status UNKNOWN and no field. | DERIVED_FROM_CANON_TEXT |
| `point_defense_suit_attrition_permille` | Suit-leg party-strength cut on arrival: 21. Anchor: Dark Star, where one of 48 Sentinel suits in vacuum insertion was disabled by point-defence contact (1/48 = 20.8). | INFERRED_FROM_CANON |
| `point_defense_craft_intercept_q1000_per_step` | Per-macrostep interception chance against a boarding party in flight. No source gives one, so it is written only when the scenario states `craft_leg_assumption` with a basis. | SCENARIO_ASSUMPTION, else UNKNOWN |

Hit chance becomes:

```text
hit_chance_q1000 = clamp(
  50
  + 500 * contact_quality_q1000 / 1000
  + 200 * proximity_q1000 / 1000
  + 200 * weapons_readiness_q1000 / 1000
  - 250 * target_evasion_q1000 / 1000
  + target_profile_adjust_q1000,
  25,
  975
)
```

A weapon attempt records `target_profile_adjust_q1000` when it is non-zero.

Boarding against a target with `point_defense_q1000 > 0`:

1. **Craft leg.** Each macrostep a party is in flight, before it advances, one draw from `SHA256("AURORA::GUMAS::PHASE6::BOARDING_POINT_DEFENSE::" + seed_hex + "::" + operation_id + "::" + macrostep_index + "::" + phase6_source_sha256)` (first 8 bytes, scaled to q1000). A draw below the stated rate resolves the operation as `intercepted_by_point_defense`. With no stated rate there is no draw.
2. **Suit leg.** On arrival through a collapsed shield, party strength is cut by `attrition * point_defense / 1000` per mille (ROUND_HALF_EVEN) before the assault chance is computed. The resolution records the strength before the cut and the cut applied.

Point defence does not intercept ship salvos in this version. Canon scopes it to missiles and fighter craft (Marshals `Defensive_Capabilities`); the classes that state point defence carry plasma lances or plasma cannon as main armament; and the salvo has no weapon-kind split. Per-mount weapon kinds are P4.

Sources: CanonRec `vessel_gu_001` specifications (CANON), `cls_vigilant` and `cls_sustainer` `canonical_capabilities` (CANON), Dark Star retcon v1.0 §2 and §3.2 (CANON), Marshals `Defensive_Capabilities.csv`. Every number other than presence is calibration, not canon.

Acceptance tests added:

19. a ship without `target_profile_adjust_q1000` gets the v1.3.0 hit chance, and a profile outside +/-150 fails closed;
20. a target without `point_defense_q1000` never attrits a boarding party, and a point-defended target without a stated craft rate makes no craft-leg draw;
21. the suit-leg cut is applied on arrival and recorded.

## Multiple weapon mounts (amendment 2026-12-21, Phase-6 v1.5.0)

Fidelity packet P4. A ship whose `physical` block carries `weapon_mounts` fires one attempt per mount instead of one blended salvo. Only an opt-in asymmetric scenario with a `weapon_mounts` calibration writes the block (`gumas_asymmetric/weapon_mounts.py`, `gumas-weapon-mounts-v0.1`). A ship without it fires exactly as under v1.4.0: one attempt, shot ordinal 0, no mount fields.

```json
"weapon_mounts": {
  "fire_mode": "massed | split",
  "mounts": [
    {"ordinal": 1, "mount_id": "<ship_id>.M01", "weapon_kind": "directed_energy | kinetic | guided | UNKNOWN", "firepower_share_permille": 167}
  ]
}
```

Mounts are 1 to 12, ordinals run 1..N in order, shares are positive integers summing to 1000. Anything else fails closed.

| Input | Source |
| --- | --- |
| Weapon kind | CANON text: a bound vessel's CANON kit anchors, else the class record's CANON `primary_weapons`, `key_features` or `canonical_capabilities`. Defensive text (anti-missile cells, point defence, countermeasures) names no weapon. No weapon text gives kind `UNKNOWN`. |
| Mount count | A count stated before the weapon term in the same CANON text (Judicator Prime: "Six primary plasma-lance installations"). Otherwise the scenario calibration by P2 size tier: light 1, escort 2, capital 4, super-capital 6, UNKNOWN 1, at least one per stated kind. |
| Firepower share | Equal shares (SCENARIO_LOCAL_CALIBRATION). Judicator Prime's axial/arc output split is in a MIXED block and is not read. |
| `point_defense_missile_intercept_q1000` | Interception chance of a guided mount's shot by a point-defended target. Written only when the scenario states `missile_intercept_assumption` with a basis (SCENARIO_ASSUMPTION), else UNKNOWN and no draw. |

Firing:

1. The ship's eligibility, target score, salvo, ammunition, energy, heat and fire block are computed once, exactly as before. A blocked ship records one rejected attempt and spends nothing.
2. Targets: `massed` gives every mount the best eligible contact; `split` gives mount *i* the (*i* mod *N*)-th ranked eligible contact. The selection records the primary target and, for a mounted ship, `mount_target_ship_ids`.
3. Each mount draws with `shot_ordinal = ordinal`, so mounts never share a draw and an unmounted ship keeps ordinal 0.
4. Base effect per mount is `firepower * salvo * readiness * share / 10^9` (ROUND_HALF_EVEN), so the mounts' base effects sum to the unmounted base effect up to rounding.
5. Ammunition and energy are split by share with largest-remainder rounding, so per-attempt costs sum exactly to the ship's cost.
6. A guided mount against a target with `point_defense_q1000` and `point_defense_missile_intercept_q1000` first draws from `SHA256("AURORA::GUMAS::PHASE6::INTERCEPT::" + seed_hex + "::" + macrostep + "::" + shooter + "::" + target + "::" + ordinal + "::" + phase6_source_sha256)`. A draw below `rate * presence / 1000` intercepts the shot: `hit` is false and nothing is delivered. Directed-energy, kinetic and UNKNOWN mounts are never intercepted.

A mounted attempt records `mount_id`, `weapon_kind` and `firepower_share_permille`, plus `intercept_chance_q1000`, `intercept_draw_q1000`, `intercept_material` and `intercepted` when an interception draw was made. Weapon attempts sort by shooter, target, then mount id.

In the pinned CanonRec no ship's CANON text names a guided weapon, so the interception path is inert in every current scenario. It is exercised by unit tests only.

Acceptance tests added:

22. a ship without `weapon_mounts` produces the v1.4.0 attempts, selections and effects (verified over 120 macrosteps of the P3 control scenario with the source hash held fixed);
23. mounted attempts' costs sum exactly to the ship's cost and their base effects to the unmounted base effect;
24. `split` spreads mounts over the ranked targets and `massed` concentrates them;
25. only guided mounts against a point-defended target with a stated rate make an interception draw.

## Boarding missions (amendment 2026-12-21b, Phase-6 v1.6.0)

Fidelity packet P5, after the coordinated-boarding design in the 2026-11-30 class/kit audit (deliverable 4). Only an opt-in asymmetric scenario with a `boarding_missions` calibration writes the inputs (`gumas_asymmetric/boarding_missions.py`, `gumas-boarding-missions-v0.1`). When no ship carries `embarked_detachments`, boarding runs exactly as under v1.5.0 (amendment 2026-11-29b launches). When any ship does, the missions below replace those launches for the whole run.

Inputs on a carrying ship's `physical` block:

| Field | Meaning | Source |
| --- | --- | --- |
| `embarked_detachments` | 12-person Sentinel detachments aboard. Required, no default; a side with no stated strength commits nothing, and the run identity lists it. | SCENARIO_ASSUMPTION with a basis |
| `boarding_mission` | Mission parameters: detachments per mission, reserve floor, party strength by detachments, suppress limit, survival window, shield regeneration, recovery steps (with and without a lattice), loss rates, insertion speed. | SCENARIO_LOCAL_CALIBRATION; insertion speed may be a SCENARIO_ASSUMPTION |
| `recovery_lattice` | 1 where CANON text states a recovery lattice (Judicator Prime's kit). | DERIVED_FROM_CANON_TEXT |

Lifecycle, at most one transition per mission per macrostep, after fire:

1. **Commit (HELD to PREPARE).** A carrier that is in action, not holding fire and not already on a mission commits when it holds a weapons-quality contact on the enemy command node within its weapon reach, no mission of its side is already on that objective, the insertion estimate (`distance / insertion speed`) fits `survival_window_steps`, and `min(detachments_per_mission, carrier's uncommitted, side's uncommitted - reserve_floor)` is at least 1. Otherwise a refusal is recorded (`reserve_floor` or `insertion_exceeds_survival_window`).
2. **PREPARE** lasts one step.
3. **SUPPRESS** until the objective's shield fraction is at or below the launch threshold (500) and the insertion fits the shields' regeneration window (`(500 - shield) / regen` steps). Abort after `suppress_limit_steps`, or if the objective is out of action.
4. **INSERT.** The craft close at the insertion speed. Each step, in order: abort if the objective is out of action; abort (`shields_recovered`, not a repel) if its shields are above the threshold; point defence may intercept the craft (P3 craft leg, all detachments lost). On contact the P3 suit leg cuts party strength, then one draw from `SHA256("AURORA::GUMAS::PHASE6::MISSION_ASSAULT::" + seed_hex + "::" + mission_id + "::" + phase6_source_sha256)` against the v1.2.0 success chance: SECURE (`command_seized`, handed to Phase 7 as a boarding effect) or ABORT (`assault_failed`).
5. **SECURE / ABORT** move to **RECOVER** for `recover_steps`, or `recover_steps_with_lattice` when the carrier has a lattice.
6. When RECOVER ends, survivors (detachments minus the loss rate for the outcome, ROUND_HALF_EVEN) rejoin the carrier's reserve and can be committed again. If the carrier is out of action they are lost with it.

Fire restriction (revised by amendment 2026-12-26: only while the mission holds fire): while a mission is in INSERT, its side's ships skip the objective in target selection. A ship that the objective made its primary target in the previous step (state field `phase6_primary_targets`) may still fire on it; the attempt records `self_defence: true`. The design's split between hull fire and weapons fire is not modelled, because Phase 7 has no system targeting, so self-defence fire is ordinary fire.

State fields in mission mode: `boarding_missions` (active missions with their state history), `embarked_detachments_available`, `phase6_primary_targets`. The receipt's `boarding.missions` lists commits, completed missions (with outcome, survivors, rejoined and lost detachments), refusals, the reserve, and whether a mission draw was made; `boarding.mission_states` gives each active mission's state.

With the default insertion speed (8 km/s, amendment 2026-11-29b) and regeneration (15/1000 per step), a crossing longer than about 2,640 km is refused. In the Judicator Prime scenario the fleets fight at about 3,100 km, so every commit is refused. That is a finding about the calibration, not a defect: a scenario can state a faster insertion as an assumption.

Acceptance tests added:

26. no ship with `embarked_detachments` produces the v1.5.0 attempts, selections, effects and boarding (verified over 100 macrosteps with the source hash held fixed);
27. a commit that would breach the reserve floor, or whose insertion exceeds the survival window, is refused and recorded;
28. missions pass through PREPARE, SUPPRESS, INSERT, SECURE or ABORT, RECOVER in order, and survivors rejoin;
29. shields recovering before contact abort the mission rather than repel it;
30. a recovery lattice shortens RECOVER;
31. the objective is skipped in target selection during INSERT (since amendment 2026-12-26, while the mission holds fire) except by a ship it fired on;
32. the same inputs give byte-identical mission records.

## Resupply and air screen (amendment 2026-12-21c, Phase-6 v1.7.0)

Fidelity packet P6. Both read optional `physical` fields that only an opt-in asymmetric scenario with a `logistics` calibration writes (`gumas_asymmetric/logistics.py`, `gumas-logistics-v0.1`), and only where CANON text states the function: a bound vessel's CANON kit anchors, else the class record's CANON `role`, `key_features` or `canonical_capabilities`. Ships without the fields behave exactly as under v1.6.0, and a step with no resupply adds no receipt field.

| Field | Written where canon states | Effect | Calibration |
| --- | --- | --- | --- |
| `air_screen` | "fighters" or "tactical interceptors" (Palisade's role, Judicator Prime's support craft) | A target with a friendly screening ship in action within `range_m`, itself included, adds `hit_chance_adjust_q1000` to the hit chance. Screens don't stack; the strongest applies. The attempt records `air_screen_adjust_q1000` when non-zero. | -40, 1,000 km; -150 to 0 (amendment 2026-12-26) |
| `resupply` | "resupply" or "replenishment" (Reliant's and Sustainer's roles) | After fire, each supplier in action gives up to `rate_q1000_per_step` in total, neediest friendly ship first (lowest of ammunition and energy, then ship id), to friendly ships in action within `range_m`, never itself. Ammunition is refilled before energy, neither above 1000, and each unit costs the supplier one unit of `supply`. The receipt lists `resupply_transfers`. | 50 per step, 2,000 km |

The hit chance becomes the v1.4.0 formula plus `air_screen_adjust_q1000`, clamped to 25..975 as before.

Acceptance tests added:

33. a target with no friendly screen in range, or whose screening ship is out of action, gets the v1.6.0 hit chance;
34. resupply goes neediest first, never exceeds 1000 or the supplier's supply, and spends supply one for one.

## Boarding fire hold and review corrections (amendment 2026-12-26, Phase-6 v1.8.0)

The 48-seed measurement of 2026-12-26 (ORIONCORE `reports/analysis/gumas_p3_p6_multiseed_20261226/`) found that at 25 km/s insertion the v1.6.0 restriction cut the boarding side's wins from 36 to 25 of 48. The side stopped firing on the enemy command ship for the whole crossing, although its guns would usually have finished that ship first. This amendment makes the hold conditional and corrects findings from the Codex reviews of packets P4 to P6. Runs without embarked detachments, weapon mounts or logistics change only through the Phase-6 source hash.

**Fire hold.** From the commit, the mission records the objective's shield, armor and hull total each step (`objective_integrity_milliunits`). On entering INSERT, and on each INSERT step until the hold starts, it writes `hold_estimate`:

- `insertion_steps` (I): steps the craft still need;
- `gun_steps` (G): the current total divided by the largest loss over any `gun_rate_window_steps` since the commit (fewer when fewer are recorded), or null when there was no loss. The best window is used because ships cool between salvos, so a lull is not silence;
- `seizure_chance_q1000` (p): the assault success chance against the objective as it is now, after the suit leg, times the chance that the craft pass point defence for I steps.

Waiting for the craft takes I steps and, if the assault fails, G more: `I + (1 - p) * G`. The side holds fire (`hold_fire`) when that is sooner than the guns alone, `I < p * G`, or when G is null. A hold that has started lasts until the mission leaves INSERT, because the guns then no longer show their rate. Until it starts, target selection is unrestricted. Self-defence fire is unchanged.

In this model fire on the objective never endangers the craft, so continuing to fire is never slower than holding. The hold represents the boarding doctrine of the design, and the rule applies it only where it is expected to cost little. `gun_rate_window_steps` (6) is SCENARIO_LOCAL_CALIBRATION, not canon.

**Lost carrier.** A mission in PREPARE or SUPPRESS whose carrier is out of action aborts (`carrier_out_of_action`), and its detachments are lost with the carrier. Craft already in INSERT continue, as before.

**Interception draws.** A step in which point defence draws against the craft sets the mission `draw_used` flag, or `boarding.intercept_draw_used` for a v1.5.0 launch, whether or not the draw hits. `deterministic_child_draw_used` includes both.

**Weapon text.** A canon text gives every weapon kind it names, in the order stated. Where terms overlap ("plasma lances" and "lances") the longest counts once. A stated count applies to the first weapon term after it.

**Air screen.** The adjustment must be between -150 and 0. A positive value was accepted before and then ignored.

Acceptance tests added:

35. guns about to finish the objective are not held, slow or silent guns are, and the hold starts exactly when `I < p * G`;
36. a mission whose carrier is out of action before INSERT launches nothing, and craft in flight continue;
37. a missed interception draw is recorded as a draw, for missions and for plain launches;
38. one text naming several weapon kinds gives each kind with its own count;
39. an air-screen adjustment above 0 or below -150 is rejected.

## Contact and weapon schemas

Each committed contact contains at minimum:

- observer `ship_id`;
- target truth `ship_id` for audit;
- distance;
- P17 line-of-sight status;
- raw contact quality;
- EW deltas by source;
- final track quality;
- final identity quality;
- classification;
- source physical-state SHA-256.

Each weapon attempt contains at minimum:

- deterministic attempt ID;
- shooter and selected target IDs;
- command decision SHA-256;
- contact receipt SHA-256;
- fire mode and salvo intensity;
- range/proximity;
- hit chance;
- child-draw material SHA-256 and `draw_q1000`;
- hit boolean;
- delivered effect milliunits;
- ammo/energy cost;
- rejection reason if not fired.

## State and receipts

Phase 6 emits:

1. `observation_state` hash;
2. `fire_control_state` hash;
3. updated shooter-resource state hash;
4. ordered weapon-attempt list;
5. ordered Phase-7 effect-descriptor list;
6. complete Phase-6 receipt hash;
7. source-bundle identity binding all executable modules and coefficient tables.

Wall-clock timestamps are excluded from authoritative hashes.

## Fail-closed conditions

Phase 6 stops before accepted output when:

- source state or required source identity is missing/mismatched;
- vessel IDs duplicate;
- required physical/capability/readiness/resource fields are missing/out of range;
- an EW or targeting mode is unknown;
- P17 occultation authority is unavailable;
- a reference uses an uncommitted contact;
- a protected target becomes eligible;
- class/polity-name special-casing is detected;
- child-draw material is incomplete;
- non-integer authoritative values enter the branch logic;
- replay or insertion-order tests diverge.

## Acceptance tests

Phase 6 is not accepted until all of the following pass:

1. same complete inputs -> identical contact, targeting, shot, resource, effect and receipt hashes;
2. vessel/order/map insertion order changes do not alter normalized output;
3. P17 occultation removes contacts and prevents weapon eligibility;
4. reducing target stealth cannot reduce observer contact quality;
5. increasing observer sensor capability/readiness cannot reduce contact quality;
6. increasing hostile EW cannot improve target contact quality;
7. `PROTECT_NETWORK` cannot worsen defensive contact quality under otherwise equal conditions;
8. weapon range gating is exact at and just outside the boundary;
9. `HOLD_FIRE` produces no weapon attempt;
10. protected/disabled/surrendered targets are never eligible;
11. target-score ties use complete `ship_id`;
12. higher calibrated firepower cannot reduce base effect under identical conditions;
13. higher target mobility cannot increase hit probability under identical conditions;
14. the labeled child draw is stable and independent of unrelated attempt insertion;
15. alternate CanonRec class substitution changes Phase-6 behavior only through resolved/calibrated numeric inputs;
16. no damage state changes occur in Phase 6;
17. real 38-vessel pinned-source smoke replays exactly;
18. a ship whose heat plus salvo heat exceeds capacity is rejected as `thermal_limit` and spends nothing, and a ship short of resources is rejected as `insufficient_resources` first.

## Phase boundary

Passing Phase 6 proves deterministic sensing, EW, target selection, firing attempts, self-resource expenditure, and attack-effect descriptors.

It does **not** authorize damage application, morale/disposition transitions, withdrawal/surrender/ceasefire resolution, battle termination, reporting, or Run 0.
