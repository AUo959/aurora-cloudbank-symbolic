# GUMAS Commander Decision Model v0.1

**Contract ID (proposed):** `GUMAS_COMMAND_POLICY_v2_0`
**Layer:** L2
**Phase:** 4, with interface changes to Phases 5, 8 and 9
**Status:** design specification, pre-implementation. No runtime code changes with this document.
**Date:** 2026-11-29
**Supersedes on implementation:** `GUMAS__SPEC__DETERMINISTIC_COMMAND_TEAM_POLICY__v1.0__2026-08-13.md` sections 3, 6 and 10 (v1 remains the frozen control contract until v2 is accepted)
**Runtime state read:** CloudBank `main` at `3924438` (Phase-4 policy v1.1.0, Phase-6 v1.2.0, Phase-7 v1.1.0, Phase-8 v1.4.0)
**Canon state read:** CanonRec `eecd868`
**Historical canon status of every simulation output:** `non_canon_simulation_instance`

## 1. Purpose

Phase 4 turns a command team into orders. In v1 it does that with one linear weighted sum per step over eight commander attributes and a 16-field observation. This spec replaces that with a commander model in which every order comes from a practical reason that an individual officer holds, given their experience, ability and motivation, inside a doctrine that both sides may share or that may differ by side, and inside physical limits that nobody can bend.

The owner's design guidance (2026-11-28) is the governing statement:

> There is fleet doctrine, and in this example, due to this scenario being a simulated rebellion, there will be common fleet doctrine. This, however, does not flatten the conflict as each individual uniquely interacts with that doctrine, but in such ways that will cluster around certain archetypes, so that each individual making a command will need to have a practical reason for doing so that rises out of their experience, ability, and motivation. Constraints are mostly physical. The capabilities and limitations of the various systems are the playing field of those with the same training and operational doctrine.

And, on the same day: the model must extend to battles where each side has a separate doctrine, with the Velar remnant forces as the first case.

## 2. What the runtime does today, and why it is not enough

### 2.1 What exists

| Element | Where | State |
| --- | --- | --- |
| Shared doctrine | `run_context.authority_doctrine_by_side` → `apply_doctrine()` in `gumas_command_policy/policy.py` | 8 doctrine axes shift 7 commander attributes by fixed weights |
| Per-side doctrine records | `gumas_asymmetric/doctrine.py`, `simulation/drafts/velar_remnant/` | Axes plus a `standing_guidance` block (6 fields). Standing guidance is validated but **no phase reads it** |
| Named commanders | baseline `sides[].command_team` | One fleet commander and six specialists per side, numeric attributes only |
| Physical limits | Phases 5 to 7 | Thrust, sensing, weapons, damage, boarding transit |
| Per-ship morale and cohesion | Phase 8 | Updated per ship each step; rout and surrender read fleet means against **commander** resolve |
| Rout, command-node loss, boarding | Phase 8 v1.3.0 and v1.4.0, Phase 6 v1.2.0 / Phase 7 v1.1.0 | Merged as #1747, #1748, #1749 |

### 2.2 Gaps

1. **No practical reason is required.** A posture wins because its weighted sum is largest. Temperament terms are added to observation terms, so a high `aggression` value raises the `PRESS` score whether or not anything in the situation supports pressing.
2. **No experience.** Every officer reads the same committed observation with the same accuracy. A veteran and a novice see the same battle.
3. **No motivation.** `mission_pressure` is a single side-level observation. Nothing records what an officer is fighting for or what loss they will accept for it.
4. **Doctrine conditions temperament, not decisions.** Doctrine shifts attributes by a few tens of points. The asymmetric-doctrine thread (#1746) found that Union-vs-Velar outcomes are identical under record doctrine and keyword doctrine: Phase-4 doctrine leverage is close to nil. Standing guidance (withdrawal criteria, ROE, rout triggers) is never consulted.
5. **No memory.** Each step is scored from scratch. There is no trend, no commitment, no surprise. In the 2026-11-28 trace the loyalist commander never chose `DISENGAGE`, even after about 90% losses, because each step's level-based score never crossed over.
6. **No archetypes.** There are two hand-authored commanders. Nothing groups officers into families with shared tendencies and individual variation.
7. **No ship captains.** One fleet order drives every ship. A ship cannot comply late, improvise locally, or break individually. Per-ship morale exists but only its fleet mean is used.
8. **No succession.** When the flagship is lost (Phase 8 v1.4.0), the side takes a cohesion shock but the dead commander's profile keeps issuing orders.

### 2.3 Evidence that this decides battles

Battery runs on 2026-11-28 (`gumas-battery/battery_rout_2026-11-28.csv`, 9 runs over 3 variants × 3 seeds, Phase-4 v1.1.0 + rout) ended:

| Termination | Runs | Victor |
| --- | ---: | --- |
| `rout` | 3 | rebel ×3 |
| `combat_incapacity` | 5 | rebel ×5 |
| `standoff_stalemate` | 1 | none |

Every decisive battle went to the rebels. The two fleets are equal by construction (P17 equal-fleets baseline), the physical inputs are the same under the control variant, and the doctrine is shared. The difference is the commander: Tarinin Deya (`aggression` 888, `initiative` 820, `discipline` 779) against Aria Quenin (`aggression` 639, `initiative` 468). One very aggressive commander with high initiative wins every time because aggression adds score to `PRESS` directly, and nothing in v1 makes aggression costly when the situation does not support it, or lets the opponent read and exploit a predictable aggressor.

The aim of v2 is not to make aggression weaker. It is to make aggression one disposition among several that each pay off or fail depending on the physical situation, so that outcomes come from the interaction of individuals with the battle, not from the largest single coefficient.

## 3. Principles

These are normative.

1. **Reason before disposition.** Every order must cite at least one practical reason drawn from the officer's appraisal of the situation, the side's standing guidance, or the officer's motivation. Temperament scales how strongly a reason is acted on. Temperament alone cannot create an order.
2. **Same doctrine, different people.** Doctrine is a side record. Officers on both sides of a shared-doctrine battle read the same guidance. They differ in how they appraise, what they are fighting for, and how far they will bend guidance.
3. **Archetypes cluster; individuals vary.** Each officer belongs to an archetype family. The family sets central values and the relationship to doctrine. The individual's values are offset from the centre, within declared bounds.
4. **Physical limits are not negotiable.** No officer trait can change what a ship can do. Phases 5 to 7 remain the only authority on motion, sensing, fire and damage, and may reject any order.
5. **Determinism is preserved.** No RNG inside Phase 4. Individual variation is generated once, offline, at scenario construction from the scenario seed, and frozen into the baseline. All runtime arithmetic stays integer Q1000 with half-even rounding.
6. **Prose stays inert.** Canon prose is the source from which archetype values are derived, but the derivation happens offline into versioned numeric records with per-value provenance. The runtime never reads prose. The v1 prose-inertness test carries forward.
7. **Side neutrality stays.** Identical numeric profiles, doctrine and observations produce identical orders regardless of side label.

## 4. Model overview

Each command decision epoch, for each side:

```
committed state ─▶ observation (Phase 9, side-local, unchanged)
                        │
                        ▼
              ┌──── appraisal ────┐   per officer: experience sets accuracy and lag;
              │  perceived obs    │   archetype sets direction of bias
              │  trends (memory)  │
              └────────┬──────────┘
                       ▼
              ┌──── reasons ──────┐   situation reasons, guidance triggers,
              │  reason strengths │   motivation reasons; each tied to postures
              └────────┬──────────┘
                       ▼
              ┌──── disposition ──┐   temperament gains multiply reasons;
              │  posture scores   │   doctrine adherence decides follow/bend/break
              └────────┬──────────┘
                       ▼
              ┌──── commitment ───┐   switching cost from memory; guidance triggers
              │  chosen posture   │   and surprise can override inertia
              └────────┬──────────┘
                       ▼
       specialists (v1 vocabulary, v2 reasons)  ─▶  fleet orders
                       ▼
       ship captains: comply / delay / local variant / break off / strike
                       ▼
               per-ship orders ─▶ Phases 5–8 (physical authority)
```

The strategic posture vocabulary (`HOLD`, `PRESS`, `POSITIONAL_MANEUVER`, `DISENGAGE`, `CEASEFIRE_PROBE`) and the six specialist vocabularies are unchanged. Phases 5 to 8 keep receiving the same order shapes; the only new order shape is the per-ship captain decision (section 10).

## 5. Officer profile

`OfficerProfileV2` replaces the v1 commander and specialist attribute blocks. Every numeric field is integer Q1000 and carries a provenance tag (`CANON_CITED`, `INFERRED_FROM_CANON`, `DERIVED_FROM_ARCHETYPE`, `DRAFT`, `GAP`), matching the doctrine-record tags in `gumas_asymmetric/doctrine.py`.

### 5.1 Ability

What the officer can do well. These keep their v1 names so v1 baselines convert directly.

| Field | Meaning |
| --- | --- |
| `command_skill` | Quality of synthesis under load; scales how well reasons are weighed against each other |
| `adaptability` | Speed of revising an appraisal when trends change; shortens the trend window |
| `deception` | Skill with misdirection, EW and concealment; strengthens positional and EW reasons |
| `discipline` | Exactness of execution and of guidance compliance |
| `initiative` | Willingness to act without explicit authority; lowers the reason floor for acting early |

### 5.2 Temperament

How the officer leans when reasons compete. These scale reasons; they never add score on their own (section 7).

| Field | Meaning |
| --- | --- |
| `aggression` | Gain on reasons that favour closing and fire |
| `casualty_aversion` | Gain on reasons that favour preserving ships and crews |
| `negotiation_openness` | Gain on reasons that favour de-escalation |

### 5.3 Experience (new)

What the officer has seen. Experience controls appraisal accuracy, not preference.

| Field | Meaning |
| --- | --- |
| `fleet_actions_q1000` | Breadth of fleet-scale combat experience |
| `exposure_q1000.line_engagement` | Ship-to-ship gunnery actions |
| `exposure_q1000.escort_defense` | Protecting a formation or asset |
| `exposure_q1000.deception_ew` | Misdirection and electronic warfare |
| `exposure_q1000.strike_craft` | Fighter and small-craft operations |
| `exposure_q1000.boarding_ops` | Sentinel or insertion-team operations |
| `exposure_q1000.logistics` | Endurance, supply, damage-control planning |
| `exposure_q1000.withdrawal_under_fire` | Breaking contact while engaged |
| `opponent_familiarity_q1000` | How well the officer knows how the opponent was trained. Set per battle, not per officer (section 6.3) |

### 5.4 Motivation (new)

What the officer is fighting for, and therefore what loss they will accept for it.

| Field | Meaning |
| --- | --- |
| `cause_commitment_q1000` | Commitment to the side's cause; raises loss tolerance when the cause is at stake |
| `crew_loyalty_q1000` | Weight on the lives of the officer's own crews |
| `objective_commitment_q1000` | Weight on completing the assigned objective once it is within reach |
| `asset_preservation_q1000` | Weight on preserving irreplaceable hulls (distinct from crew lives) |
| `reputation_stake_q1000` | Weight on how the outcome reflects on the officer; raises reluctance to be seen withdrawing |

### 5.5 Relationship to doctrine (new)

| Field | Meaning |
| --- | --- |
| `doctrine_adherence_q1000` | Resistance to departing from standing guidance |
| `guidance_tolerance_q1000` | How far and how long the officer will bend a guidance trigger before complying or breaking |
| `commander_alignment` | (v1 specialist field, now also on captains) Readiness to execute a superior's posture without dissent |

### 5.6 Side record: stakes (new)

Stakes are side-level, not per officer. They are frozen in the baseline beside the doctrine binding.

| Field | Type | Meaning |
| --- | --- | --- |
| `defeat_consequence` | enum `career`, `imprisonment`, `cause_extinction`, `house_extinction` | What losing means to the side |
| `reinforcement_expectation_q1000` | Q1000 | Belief that holding buys reinforcement; raises the value of `HOLD` |
| `field_value_q1000` | Q1000 | Value of holding this battlespace versus preserving the force |

For the flash-rebellion scenario this is where the asymmetry between loyalist and rebel lives, rather than in their doctrine. A rebellion that loses is likely ended (`cause_extinction`), while a loyalist force that withdraws is a career consequence (`career`). These are scenario-authoring values, not canon claims.

## 6. Appraisal

### 6.1 Perceived observation

Each officer appraises the committed side-local observation before scoring. For each observation field `f`:

```
calibration   = clamp(  450*fleet_actions + 350*exposure[domain(f)] + 200*opponent_familiarity  )   # weighted terms /1000
appraisal_err = archetype.bias[f] * (1000 - calibration) / 1000
perceived[f]  = clamp( observed[f] + appraisal_err, 0, 1000 )
```

- `domain(f)` maps each observation field to an exposure domain, for example `geometry_opportunity → deception_ew`, `carrier_opportunity → strike_craft`, `withdrawal_viability → withdrawal_under_fire`, `logistics_strain → logistics`.
- `archetype.bias[f]` is a signed Q1000 constant per archetype and field (section 9). An aggressive archetype over-reads `relative_advantage`; a guardian over-reads `enemy_closing_pressure`; a steward over-reads `logistics_strain`.
- A fully calibrated officer (`calibration = 1000`) sees the committed observation exactly. A novice sees it through the archetype's bias.
- The receipt records `observed`, `perceived` and `appraisal_err` for every field.

The error is deterministic and directional. It is not noise. Two novices of the same archetype make the same mistake; two novices of different archetypes make opposite mistakes.

### 6.2 Trends and memory

The commander keeps a bounded decision memory in the Phase-8 resolution state, hash-bound like every other state field:

| Field | Meaning |
| --- | --- |
| `posture_history` | Last `N_MAX = 12` chosen postures with epochs |
| `committed_posture` | Current commitment and the epoch it started |
| `trend_q1000.own_loss_rate` | Change in own surviving hull fraction over the trend window |
| `trend_q1000.enemy_loss_rate` | Change in the enemy damage estimate over the window |
| `trend_q1000.advantage_slope` | Change in perceived `relative_advantage` over the window |
| `surprise_q1000` | Absolute gap between the advantage the officer expected at commitment and what they now perceive |

Trend window length in macrosteps:

```
window = W_MIN + (1000 - adaptability) * (W_MAX - W_MIN) / 1000      # W_MIN = 3, W_MAX = 12
```

A highly adaptable officer reacts to the last few steps; a rigid one reacts to a longer, smoother history. Both see the same committed numbers.

### 6.3 Opponent familiarity

When both sides were trained under the same doctrine (the flash rebellion), every officer's `opponent_familiarity` is set from their `fleet_actions` (they know the playbook because it is their own). Against a separately trained force (Union against Velar), it starts from the side record's contact history (default 200 for the Velar remnant; no recorded fleet engagement between them in canon) and does not rise within a battle in v2.0.

Familiarity enters calibration (6.1) and also discounts the effect of opponent deception: perceived `geometry_opportunity` and `ew_opportunity` for the opponent's deception postures are reduced by `familiarity * opponent_deception / 1000 / 2`. In a shared-doctrine battle this is what lets a veteran read a predictable aggressor.

## 7. Reasons and disposition

### 7.1 Reason catalogue

A reason is a named, non-negative Q1000 strength computed from perceived observations, trends, guidance and motivation. Each reason supports one or more postures. The v2.0 catalogue:

| Reason code | Strength from | Supports |
| --- | --- | --- |
| `R_ADVANTAGE` | perceived `relative_advantage` above 500, scaled | `PRESS` |
| `R_ENEMY_FAILING` | `trend.enemy_loss_rate` with `enemy_damage_estimate` | `PRESS` |
| `R_OBJECTIVE_IN_REACH` | `objective_proximity` × `objective_commitment` | `PRESS`, `HOLD` |
| `R_GEOMETRY_OPENING` | `geometry_opportunity` × `mobility_margin` | `POSITIONAL_MANEUVER` |
| `R_DECEPTION_WINDOW` | `ew_opportunity` × officer `deception` | `POSITIONAL_MANEUVER` |
| `R_UNCERTAIN_PICTURE` | `uncertainty` with low `contact_quality` | `HOLD`, `POSITIONAL_MANEUVER` |
| `R_HOLDING_BUYS_TIME` | side `reinforcement_expectation` × `field_value` | `HOLD` |
| `R_PROTECTED_ASSET` | protected-asset exposure (section 10.4) | `HOLD`, `POSITIONAL_MANEUVER` |
| `R_LOSS_TREND` | `trend.own_loss_rate` | `DISENGAGE`, `CEASEFIRE_PROBE` |
| `R_LOGISTICS_LIMIT` | `logistics_strain` | `DISENGAGE`, `HOLD` |
| `R_PRESERVE_HULLS` | `asset_preservation` × own damage | `DISENGAGE` |
| `R_PRESERVE_CREWS` | `crew_loyalty` × own damage | `DISENGAGE`, `CEASEFIRE_PROBE` |
| `R_ESCAPE_CLOSING` | `withdrawal_viability` falling while `enemy_closing_pressure` rises | `DISENGAGE` |
| `R_OPPONENT_TALKING` | `negotiation_signal` | `CEASEFIRE_PROBE` |
| `R_GUIDANCE` | a standing-guidance trigger has fired (section 8) | the posture the guidance names |

`objective_proximity` is a new Phase-9 observation field: how close the side's frozen objective is to completion. For a boarding objective it rises when insertion teams are committed (`boarding_operations` in state) and again on arrival. Until a scenario defines an objective it is `0`.

### 7.2 Posture score

For each posture `p`:

```
score[p] = Σ_r  supports(r, p) * strength[r] * (1000 + gain(p, r)) / 1000
```

where `gain(p, r)` is the officer's temperament gain for that reason-posture pair:

| Posture | Gain |
| --- | --- |
| `PRESS` | `+ (aggression - 500)` |
| `DISENGAGE` | `+ (casualty_aversion - 500)` |
| `CEASEFIRE_PROBE` | `+ (negotiation_openness - 500)` |
| `POSITIONAL_MANEUVER` | `+ (deception + adaptability)/2 - 500` |
| `HOLD` | `+ discipline - 500` |

The gain is bounded to `[-500, +500]`, so temperament can halve or multiply by 1.5 a reason's weight, but cannot create one. A posture with no supporting reason has score zero.

`command_skill` sets how many reasons the officer weighs. A low-skill officer considers only their top `k` reasons by strength, where `k = 2 + command_skill * 4 / 1000` (2 to 6). A skilled commander weighs a fuller picture; a weaker one fixates.

### 7.3 Reason floor

A posture is eligible only if its score is at least `REASON_FLOOR`:

```
REASON_FLOOR = 150 - initiative * 100 / 1000        # 50 to 150
```

`HOLD` is always eligible as the default when nothing clears the floor. High initiative lets an officer act on weaker reasons; low initiative waits for a clear one.

This is what removes the single-trait decision. In v1, Deya's `aggression` 888 added about 213 to `PRESS` every step. In v2 it multiplies by 1.388 whatever reason exists for pressing. When the situation offers none, there is no press.

## 8. Doctrine: follow, bend, break

Doctrine has two parts, both already in the side-doctrine record schema:

- **Axes** (8 × Q1000). v2 stops using these to shift officer attributes. They become the doctrine's own defaults: the centre of each archetype's values is offset by the side's axes when profiles are generated (section 11), so doctrine shapes who the officers are, not how a fixed officer scores.
- **Standing guidance.** v2 reads it. Each guidance field defines a trigger and the posture or constraint it prescribes.

### 8.1 Guidance triggers (v2.0)

| Field | Trigger | Prescribes |
| --- | --- | --- |
| `withdrawal_hull_preservation_q1000` | side surviving hull fraction falls below `1000 - value` | `DISENGAGE` |
| `rout_resistance_attrition_q1000` | (Phase 8) raises the rout threshold by `(value - 500) * 300 / 1000` | — |
| `rout_trigger_flagship_loss` | (Phase 8) scales the command-node loss shock: `reduced` ×0.5, `baseline` ×1.0, `elevated` ×1.5 | — |
| `roe_posture` | `weapons_tight`: `MAX_EFFECT_FIRE` requires confirmed hostile; `return_fire_only`: no fire until fired upon; `weapons_free` or `unspecified`: v1.1 behaviour | Tactical intent constraint |
| `command_structure` | sets succession delay and captain latitude (section 10) | — |
| `cohesion_basis` | selects which loss drives cohesion hardest (section 10.3) | — |

The record must gain a run-context home. Proposal: `run_context.side_doctrine_by_side[side] = {record_id, record_sha256, axes_q1000, standing_guidance}`, replacing `authority_doctrine_by_side` when a doctrine record is supplied and validated by the existing `gumas_asymmetric/doctrine.py` rules. Without a record, guidance takes neutral values and no trigger fires.

### 8.2 Officer response to a trigger

When a guidance trigger fires, the officer chooses one of three responses, recorded in the receipt:

```
counter = strongest reason supporting a posture other than the prescribed one
bend_capacity = guidance_tolerance * (1000 - doctrine_adherence) / 1000

FOLLOW  if counter.strength <= bend_capacity
BEND    if counter.strength >  bend_capacity, for at most
           bend_steps = 1 + guidance_tolerance * 6 / 1000 macrosteps (1 to 7),
        then FOLLOW unless the BREAK condition holds
BREAK   if counter.strength > doctrine_adherence and counter.code is one of
           R_OBJECTIVE_IN_REACH, R_PRESERVE_CREWS, R_PROTECTED_ASSET
```

Under `FOLLOW`, `R_GUIDANCE` enters scoring at strength 1000 for the prescribed posture. Under `BEND`, it enters at `500` and decays to `0` over the bend window. Under `BREAK`, it is dropped and the receipt records `guidance_broken: {field, counter_reason, counter_strength}`.

Only three reasons can justify breaking guidance. Each one corresponds to a recorded canon act:

- **`R_OBJECTIVE_IN_REACH`.** At Kaelor's Rift, at 0420, with the fleet on the verge of collapse, Vice Admiral Rho awaited an order to retreat, and Captain Tann gave none. At 0425 Vale's Sentinels detonated the charges they had already placed in the reactor core. The reason not to retreat was that the objective was minutes from completion and Tann knew it.
- **`R_PRESERVE_CREWS`.** Corin Hale "accepts personal and professional risk more readily than he accepts preventable danger to subordinate crews".
- **`R_PROTECTED_ASSET`.** Mara Venn "will challenge a task-group plan when she believes it exposes the protected asset, the Sustainer, or civilian traffic without sufficient purpose".

Physical limits sit below all of this. An officer who breaks withdrawal guidance to hold still cannot hold a ship whose drive is disabled; Phase 5 decides that.

## 9. Archetype families

An archetype record holds: central values for every profile field, bounds on individual variation, the appraisal bias vector, and canon exemplars with provenance. v2.0 ships nine families. The values below are proposals derived from the cited canon records; each value's provenance is `INFERRED_FROM_CANON` unless marked otherwise. They are inputs for calibration (section 13), not canon claims.

### 9.1 Union archetypes

**A1 `calculated_line_commander`** — exemplar: Captain Alric Tann (`char_alric_tann`, capsule `alric_tann`, CANON).
Canon: "Calculated in War, Loyal to the Crew, Seeks Strategic Superiority"; traits "Tactical Genius, Charismatic Leader, War Philosopher"; capsule values "crew survival, strategic superiority, galactic law"; voice avoids "impulsive escalation" and "crew endangerment". Held at Kaelor's Rift when retreat was expected.

| command_skill | aggression | casualty_aversion | adaptability | deception | discipline | negotiation | initiative |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 900 | 550 | 600 | 700 | 650 | 800 | 400 | 650 |

Motivation: `crew_loyalty` 850, `objective_commitment` 900, `cause_commitment` 700, `asset_preservation` 500. Doctrine: `adherence` 600, `tolerance` 700. Experience: high `fleet_actions`, `line_engagement`, `boarding_ops` (directed Sentinel operations). Bias: near zero; `relative_advantage` −30 (the closing log questions whether the cost made it a victory).

The tension between high `crew_loyalty` and high `objective_commitment` is the character. Section 8.2 resolves it: he breaks withdrawal guidance only for an objective in reach.

**A2 `operational_deceiver`** — exemplar: Vice Admiral Rho (`char_vice_admiral_rho`, CANON; `char_selene_rho` carries the given name).
Canon: devised the Kaelor's Rift plan, "dividing the enemy fleet using misdirection and electronic warfare to isolate key elements"; mobilised the fleet in coordination with Marshal Intelligence; at the crisis "awaited an order to retreat".

| command_skill | aggression | casualty_aversion | adaptability | deception | discipline | negotiation | initiative |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 850 | 450 | 600 | 750 | 900 | 800 | 450 | 500 |

Motivation: `objective_commitment` 750, `crew_loyalty` 650. Doctrine: `adherence` 800, `tolerance` 400 (awaits the order rather than breaking). Experience: very high `deception_ew`. Bias: `geometry_opportunity` +60 (sees openings the plan can use).

The baseline's sim commander Aria Quenin ("deceptive positionalist ... slow to initiate") already sits in this family.

**A3 `strike_leader`** — exemplar: Commander Aria Lenix (`char_aria_lenix`, CANON).
Canon: "launched fighter wings in tight attack formations"; "missile-swarm and cyberwarfare countermeasure tactics"; at Kaelor's Rift "leads her remaining fighter squadrons in a high-speed bombing run" the moment the command hub went down.

| command_skill | aggression | casualty_aversion | adaptability | deception | discipline | negotiation | initiative |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 750 | 800 | 400 | 700 | 550 | 700 | 300 | 850 |

Motivation: `objective_commitment` 700, `reputation_stake` 600. Doctrine: `adherence` 550, `tolerance` 600. Experience: very high `strike_craft`. Bias: `carrier_opportunity` +80, `relative_advantage` +40. Primarily a carrier-ops specialist or strike-group captain, rarely a fleet commander.

**A4 `guardian_escort`** — exemplar: Captain Mara Venn (`char_mara_venn`, CANON, G.U.S. Watchfire, Vigilant class).
Canon: "Deliberate, geometry-driven, and conservative with irreversible commitments; once committed, she acts rapidly and expects exact execution"; "maintains formation integrity until Captain Tann or immediate survival requires separation"; "prefers layered interception, controlled geometry, and preserved options over dramatic pursuit".

| command_skill | aggression | casualty_aversion | adaptability | deception | discipline | negotiation | initiative |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 800 | 400 | 650 | 550 | 500 | 900 | 450 | 450 |

Motivation: `crew_loyalty` 750, `objective_commitment` 600 (the protected asset is the objective). Doctrine: `adherence` 800, `tolerance` 300. Commitment: high switching cost (section 9.4). Bias: `enemy_closing_pressure` +60. `commander_alignment` as a captain: 850.

**A5 `interceptor_disruptor`** — exemplar: Captain Corin Hale (`char_corin_hale`, CANON, G.U.S. Shieldwake, Vigilant class).
Canon: "Fast, opportunistic, and pressure-oriented; he prefers to disrupt a threat's plan early and then exploit the resulting disorder"; "seeks initiative through aggressive interception, deception, and independent maneuver"; "does not abandon a protected vessel ... without explicit authority or immediate necessity".

| command_skill | aggression | casualty_aversion | adaptability | deception | discipline | negotiation | initiative |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 800 | 750 | 550 | 750 | 700 | 600 | 350 | 850 |

Motivation: `crew_loyalty` 800 (risk to self over risk to crews), `reputation_stake` 300. Doctrine: `adherence` 500, `tolerance` 700. Commitment: low switching cost. Bias: `relative_advantage` +50, `uncertainty` −40. `commander_alignment` as a captain: 600 (independent manoeuvre, accounted for afterwards).

The baseline's sim commander Tarinin Deya ("high-tempo disciplinarian; very aggressive and decisive, uses deception readily") is closest to this family, with discipline above its centre.

**A6 `steward`** — exemplar: Captain Sera Thalen (`char_sera_thalen`, CANON, G.U.S. Continuance, Sustainer class).
Canon: "Long-horizon, capacity-driven, and blunt about constraints"; "will refuse or delay an unsafe replenishment evolution even under operational pressure"; "plans for the campaign after the current emergency and preserves reserves".

| command_skill | aggression | casualty_aversion | adaptability | deception | discipline | negotiation | initiative |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 800 | 300 | 700 | 650 | 350 | 850 | 550 | 500 |

Motivation: `asset_preservation` 800, `crew_loyalty` 800. Doctrine: `adherence` 750, `tolerance` 400. Experience: very high `logistics`. Bias: `logistics_strain` +70. Primarily logistics specialist or support-ship captain.

Note: Thalen Rynn (`char_thalen_rynn`) is the Republican Reformist political voice, not a naval officer. He is not an exemplar. Canon records Reformist forces as planetary defence only.

### 9.2 Velar archetypes

Velar canon has commanders but no naval doctrine, hull classes or order of battle; the Velar fleet in `simulation/drafts/velar_remnant/` is DRAFT. Archetype values below are derived from canon character records; when they are used with DRAFT hulls, the runs are exploratory.

**V1 `restorationist_calculator`** — exemplar: Sira Velkonn (`char_sira_velkonn`, CANON, Imperial Loyalist).
Canon: "Carefully calculated; balances restorationist goals with realpolitik survivalism"; traits "Strategic Visionary, Conflicted Idealist, Trained Diplomat, Battle-Tested Commander"; directive "Avoid full confrontation with the Galactic Union — for now"; "reactivated ancient Velar fleets in the Nyros Expanse".

| command_skill | aggression | casualty_aversion | adaptability | deception | discipline | negotiation | initiative |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 800 | 450 | 650 | 650 | 650 | 750 | 650 | 600 |

Motivation: `cause_commitment` 900 (the throne), `asset_preservation` 850 (reactivated ancient hulls cannot be replaced), `crew_loyalty` 600. Doctrine: `adherence` 600, `tolerance` 650. Bias: `withdrawal_viability` −40 (assumes the worst about getting the old hulls out). Against the Union she breaks off before a decision that would cost the fleet; against Tyren she has less reason to.

**V2 `zero_sum_hardliner`** — exemplar: Lord Marshal Virex Tal'Varen (`char_virex_talvaren`, CANON, Supreme Military Commander).
Canon: "Zero-Sum Power Calculus, Uses Factional Rivalry to Maintain Dominance"; traits "Ruthless Strategist, Divide-and-Rule Architect, Deeply Suspicious"; "deception is not a tool but a worldview"; capsule `dominant_bias: zero_sum_thinking`.

| command_skill | aggression | casualty_aversion | adaptability | deception | discipline | negotiation | initiative |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 850 | 700 | 300 | 550 | 900 | 800 | 150 | 650 |

Motivation: `reputation_stake` 850, `cause_commitment` 750, `crew_loyalty` 300. Doctrine: `adherence` 400 (he sets doctrine), `tolerance` 800. Bias: `negotiation_signal` −200 (reads an offer as a trick), `relative_advantage` +40. Subordinate effect: his captains' `commander_alignment` is drawn high but their mutual coordination is low, matching the doctrine record's `coordination` 380.

**V3 `warlord_improviser`** — exemplar: Warlord Jaxx Tyren (`char_jaxx_tyren`, CANON, Outer Colonies).
Canon: "Chaotic and brutal"; "beloved by Outer Colony militarists who reject imperial rule"; support "ideological, not just territorial". Unpromoted archive line for the Outer Colony faction: "tactical improvisation over formal doctrine" (promotion candidate; used here as `DRAFT` provenance until reconciled).

| command_skill | aggression | casualty_aversion | adaptability | deception | discipline | negotiation | initiative |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 650 | 900 | 250 | 750 | 600 | 300 | 200 | 900 |

Motivation: `cause_commitment` 850, `reputation_stake` 800, `asset_preservation` 250. Doctrine: `adherence` 200, `tolerance` 900. Bias: `relative_advantage` +100, `enemy_closing_pressure` −60. Captains under him: wide variation bounds, low `commander_alignment` centre (500), `command_structure` `decentralized_warbands`.

**V4 `internal_enforcer`** — candidate exemplar: High Warden Kryss Varnai (STAGING only; recorded in CanonRec L1 `ORION__L2_GUMAS_ORIGIN_THREAD_SYNTHESIS__v0.5.1.md` as "internal security / enforcement architecture"; no CanonRec character record).
Shape only, until reconciliation lands: very high `discipline`, low `adaptability`, low `negotiation_openness`, high `commander_alignment` demanded of subordinates. The values are not set here; the Velar reconciliation thread is running Varnai through the canon reconciler, and V4 is filled from its result.

### 9.3 Individual variation

At scenario construction, each officer's profile is drawn from their archetype:

```
value = clamp( centre + doctrine_offset(field) + variation, 0, 1000 )
variation = hashed_draw(scenario_seed, officer_id, field) mapped to [-bound, +bound]
```

- `bound` is per archetype and field (default 80; `warlord_improviser` 150; `guardian_escort` discipline 40).
- `doctrine_offset` applies the side doctrine's axes at the v1 `DOCTRINE_COMMANDER_BIAS` weights, so doctrine shapes the population once, at construction.
- The draw uses the same SHA-256 hashed-draw construction as Phase-6/7 assault draws. It runs once, offline; the result is frozen into the baseline with provenance `DERIVED_FROM_ARCHETYPE` and a record of `{archetype_id, seed, draw_hash}`.
- A named canon officer uses the archetype centre with zero variation unless a record supplies the value.

### 9.4 Commitment

Switching from the committed posture `c` to a different posture `p` requires:

```
score[p] - score[c] >= switch_cost
switch_cost = archetype.inertia * (1000 - adaptability) / 1000      # inertia 100 to 300
```

`switch_cost` is waived when a guidance trigger fires under `FOLLOW`, or when `surprise_q1000 >= SURPRISE_RELEASE` (400). A guardian commits slowly and stays committed; an interceptor switches readily. Surprise is the reason a committed officer re-thinks.

## 10. Ship captains

### 10.1 Captain profile

Each ship gets a captain with an `OfficerProfileV2` restricted to: `discipline`, `initiative`, `casualty_aversion`, `aggression`, `commander_alignment`, `crew_loyalty`, `doctrine_adherence`, `fleet_actions`, and the exposure domain of the ship's role. Captains are generated from archetypes like any officer (section 9.3). Named canon captains bind to their canon ships when those ships are in the roster (Venn → Watchfire, Hale → Shieldwake, Thalen → Continuance, Tann → Judicator Prime).

### 10.2 Captain decision

Each macrostep, after the fleet orders are set, each surviving captain chooses one response:

| Response | Condition (first match wins) | Effect |
| --- | --- | --- |
| `STRIKE` | ship morale below `strike_threshold` and ship cannot withdraw (Phase-5 withdrawal viability for that ship below 300) | Ship surrenders; Phase 8 counts it out of the fight |
| `BREAK_OFF` | ship morale below `break_threshold` | Ship takes `WITHDRAW_VECTOR` on its own; leaves the fleet order |
| `LOCAL_VARIANT` | a ship-local reason (own hull loss, own track loss, protected asset at risk) exceeds the fleet order's reason by more than `commander_alignment` | Navigation or tactical intent replaced for this ship only, from the same vocabulary |
| `DELAY` | order changed this step and `discipline` < 500 | Previous order kept for `1 + (500 - discipline) / 125` steps |
| `COMPLY` | otherwise | Fleet order applies |

```
break_threshold  = 200 + casualty_aversion * 200 / 1000 - cause_commitment_of_side * 150 / 1000 + (500 - commander_alignment) * 100 / 1000
strike_threshold = break_threshold - 100
```

Captain decisions use the ship's own morale and cohesion, which Phase 8 already computes per ship. The receipt lists every non-`COMPLY` response with its reason.

### 10.3 Fleet rout from individual breaks

v1.3.0 rout compares fleet-mean break pressure against a threshold scaled by commander resolve. v2 adds the individual path: the count of ships that have `BREAK_OFF` or `STRIKE` enters break pressure as a fourth term. Proposed weights, still totalling 1000: `morale_deficit` 300, `cohesion_deficit` 250, `combat_deficit` 200, `broken_fraction` 250 (v1.3.0: 400 / 300 / 300). A fleet now can come apart ship by ship before the mean crosses the line, and a fleet with resolute captains can hold past it.

`cohesion_basis` selects which shocks hit cohesion hardest:

| `cohesion_basis` | Hardest-hitting shock |
| --- | --- |
| `institutional` | Command-node loss (×1.0) and broken-ship fraction |
| `honour_lineage` | Command-node loss ×1.5 (house flagship) |
| `ideological` | Command-node loss ×0.75; cause-commitment raises break thresholds |
| `transactional` | Broken-ship fraction ×1.5; command-node loss ×0.75 |

### 10.4 Protected assets

A scenario may mark ships as protected (a Sustainer, a transport, a Sentinel carrier with teams embarked). Escorts assigned to a protected asset compute `R_PROTECTED_ASSET` from the asset's exposure (hostiles within weapon reach of it, its shield state). This is the reason Venn-type captains hold formation when the fleet order says otherwise.

### 10.5 Succession

When the command node is lost (Phase 8 v1.4.0 event), command passes to the most senior surviving captain by `succession_order` in the baseline (default: highest `command_skill`, ties by ship ID). The successor's profile drives Phase 4 from the next epoch. Their decision memory starts empty except for `posture_history`, which they inherit.

Succession delay by `command_structure`:

| `command_structure` | Delay (macrosteps) | Captain latitude meanwhile |
| --- | ---: | --- |
| `centralized_fleet_command` | 2 | captains hold last order |
| `hierarchical_house_fleets` | 4 | each house flagship's captain commands their own house's ships |
| `decentralized_warbands` | 0 | no shock beyond the Phase-8 value ×0.5; captains already independent |
| `unspecified` | 2 | — |

This gives the Kaelor's Rift pattern in both directions. The AI fleet "momentarily loses coordination as its central command hub goes offline": centralised command with a delay. A Tyren warband loses less when its warlord falls because it never depended on him for coordination.

### 10.6 Boarding launch

Boarding launch (Phase 6 v1.2.0) is currently a physical trigger: enemy flagship shields ≤ 500 and inside weapon reach. v2 adds a decision: the special-operations captain proposes launch when the trigger holds, and the fleet commander approves it if `R_OBJECTIVE_IN_REACH` for a boarding objective, or `boarding_ops` exposure ≥ 600, or the doctrine axis `boarding_preference` ≥ 600. A commander with no boarding experience and no doctrine for it does not use the Sentinels until the objective makes it obvious. Physical launch conditions are unchanged.

## 11. Data and identity

### 11.1 Baseline additions

```jsonc
"sides": {
  "<side>": {
    "fleet_id": "...",
    "stakes": { "defeat_consequence": "cause_extinction", "reinforcement_expectation_q1000": 300, "field_value_q1000": 600 },
    "objective": { "kind": "destroy_command_node | hold_battlespace | protect_asset | none", "target_ref": "..." },
    "command_team": [ /* OfficerProfileV2, assignment commander + 6 specialists */ ],
    "captains": { "<ship_id>": /* OfficerProfileV2 (captain subset) */ },
    "succession_order": ["<ship_id>", "..."],
    "protected_ship_ids": ["..."]
  }
}
```

Each `OfficerProfileV2` carries `archetype_id`, `canon_entity_id` (or `null`), per-field provenance, and the variation draw record.

### 11.2 Run context

- `side_doctrine_by_side` (section 8.1).
- `archetype_catalogue_sha256`: hash of the frozen archetype records used to build the baseline.
- `accepted_source_identities.phase4_command_policy` moves to the v2 source digest.

### 11.3 Receipt

`CommandDecisionReceiptV2` adds to the v1 receipt:

- `perceived_observation`, `appraisal_err_q1000` and `calibration_q1000` per field;
- `memory_sha256` and the trend values used;
- `reasons`: list of `{code, strength_q1000, supports, inputs}`;
- `posture_scores` with per-reason contribution and gain;
- `reason_floor_q1000`, eligible postures, `switch_cost_q1000`, `committed_posture`;
- `guidance`: per trigger `{fired, response, counter_reason, bend_steps_remaining}`;
- `captain_responses`: per ship, non-`COMPLY` only, with reason;
- `succession`: `{active_commander_id, since_epoch, delay_remaining}`;
- `prose_inputs_used: false`, `rng_used: false` (unchanged).

## 12. Interfaces with other phases

| Phase | Change needed | Owner |
| --- | --- | --- |
| 4 | New policy module (v2.0.0); v1 kept for frozen controls | battle-runtime thread |
| 5 | Accept per-ship navigation and engineering overrides from captain responses; `BREAK_OFF` uses existing `WITHDRAW_VECTOR` geometry per ship | battle-runtime thread |
| 6 | Accept per-ship tactical overrides; ROE constraint from `roe_posture`; boarding launch gated by the approval in 10.6 | battle-runtime thread |
| 8 | Hold decision memory and succession state; `STRIKE` disposition; `broken_fraction` in break pressure; guidance-scaled rout threshold and command-node shock; `cohesion_basis` multipliers | battle-runtime thread |
| 9 | Emit `objective_proximity`; carry `side_doctrine_by_side`; bind archetype catalogue hash | battle-runtime thread |
| Baseline tooling | Archetype records, profile generator, Velar side profiles | battle-runtime thread or a scenario-authoring thread |

None of these depend on the heat-duty-cycle or shield-regen work now landing. Calibration (section 13) should run after those land, because tempo changes how long reasons have to develop.

## 13. Calibration and acceptance

### 13.1 Unit-level acceptance tests

1. **Replay.** Same profiles, doctrine, memory and observation → byte-identical receipt.
2. **Side neutrality.** Swapping side labels with identical numeric inputs swaps nothing else.
3. **Reason requirement.** With every reason at strength 0, the chosen posture is `HOLD` for every temperament.
4. **Temperament cannot create.** Raising `aggression` from 0 to 1000 with `R_ADVANTAGE`, `R_ENEMY_FAILING` and `R_OBJECTIVE_IN_REACH` all 0 leaves `score[PRESS] = 0`.
5. **Temperament monotonicity.** Raising `aggression` cannot lower `score[PRESS]` or raise `score[DISENGAGE]`; the v1 sensitivity tests 4 to 7 carry over with "raw score" read as v2 score.
6. **Experience accuracy.** At `calibration = 1000`, perceived equals observed for every field and archetype.
7. **Bias direction.** At `calibration = 0`, perceived differs from observed by exactly the archetype bias, signed.
8. **Trend window.** Raising `adaptability` cannot lengthen the trend window.
9. **Guidance follow.** With no counter-reason, a fired trigger always yields its prescribed posture.
10. **Guidance break is reasoned.** `guidance_broken` never appears without one of the three permitted counter-reasons, and always records it.
11. **Kaelor's Rift case.** A1 commander, own surviving hull 0.35, withdrawal guidance fired, `objective_proximity` 900 → `BREAK`, posture `HOLD` or `PRESS`. Same case with `objective_proximity` 0 → `FOLLOW`, `DISENGAGE`.
12. **Commitment.** With unchanged inputs across epochs, the committed posture does not change.
13. **Captain locality.** Changing one captain's profile changes only that ship's response.
14. **Succession.** After command-node loss, receipts from epoch `loss + delay + 1` onward name the successor and use the successor's profile.
15. **Prose inertness** and **no hidden randomness** (v1 tests 10 and 11) carry over.

### 13.2 Battery targets

Run on the P17 equal-fleets baseline with shared doctrine, then on P17 Union vs Velar Loyalist with per-side doctrine. Seeds × variants × commander assignments.

| Target | Measure | Pass |
| --- | --- | --- |
| No single-trait determinism | Swap the two commanders between sides | Victor follows the commanders in fewer than 80% of decisive runs: the situation, captains and seed also matter |
| Archetype matters | Each archetype commanding the same side against the same opponent | At least three distinct outcome profiles (victor, termination mode, duration quartile) across the nine families |
| Doctrine leverage | Velar Loyalist record doctrine vs keyword doctrine | Outcome distribution differs (fixes the #1746 nil-leverage finding) |
| Withdrawal is reachable | Any side with `withdrawal_hull_preservation` ≥ 500 and an A4 or V1 commander | `DISENGAGE` chosen before own surviving hull falls below `1000 - value - 150` in every run without a counter-reason |
| Rout spectrum | Termination modes across the battery | Rout, withdrawal, incapacity and standoff each occur; no mode above 70% |
| Canon shape | Kaelor's Rift-like scenario (objective via boarding, A1 commander, A2 second) | Holding through a crisis until objective completion occurs and is followed by enemy coordination loss |

These targets are acceptance criteria for v2.0, not tuning goals to hit by adjusting coefficients against a single seed.

## 14. Implementation sequence

Each step is one PR with its own evidence, owned by the battle-runtime thread.

1. **Schema and conversion.** `OfficerProfileV2`, archetype record schema, the nine archetype records (V4 shape-only), the v1→v2 profile converter (v1 attributes map to ability and temperament; experience and motivation take neutral 500; adherence 500). No behaviour change: v2 policy run on converted profiles must reproduce v1.1.0 receipts' chosen postures on the Run-0 control. This is the bridge test.
2. **Reasons, floor and gains.** Section 7. First behaviour change; regenerate Run-0 evidence.
3. **Memory, trends, commitment.** Sections 6.2, 9.4.
4. **Standing guidance.** Section 8, plus `side_doctrine_by_side` in Phase 9.
5. **Appraisal and experience.** Sections 6.1, 6.3.
6. **Captains and succession.** Section 10, with the Phase 5, 6 and 8 interface changes.
7. **Profiles for P17 and Velar.** Generate captains for both P17 fleets; Velar Loyalist side under V1 (Velkonn) and an alternative under V2 (Tal'Varen); a Warlord side under V3 once the Outer Colonies line is reconciled.
8. **Calibration battery.** Section 13.2.

## 15. Canon routing

Per ORIONCORE `AGENTS.md` and `CanonRec/canon/L2/RESOLUTION_ROUTING__2026-07-21.md`, nothing here is held for owner adjudication. Items are routed:

| Item | Route |
| --- | --- |
| Kryss Varnai record and V4 values | Canon reconciler (Velar reconciliation thread, running now) |
| Outer Colony "tactical improvisation over formal doctrine" | Canon reconciler, same thread; V3 adherence provenance moves from `DRAFT` to the reconciled tag |
| Archetype values derived from canon prose | Recorded here with `INFERRED_FROM_CANON`; they are simulation inputs and are not promoted to canon |
| Sim officers (Quenin, Deya, P17 specialists) | Non-canon simulation personas; unchanged |
| Simulation outputs | `non_canon_simulation_instance`, as for all GUMAS runs |

## 16. Non-goals

- No changes to physical models, weapon or damage values.
- No language-model or prose-driven decisions at runtime.
- No within-battle learning of opponent behaviour beyond the trend memory (v2.0 keeps `opponent_familiarity` fixed per battle).
- No multi-system or planetary-environment command reasoning yet. The observation schema is abstract enough that `withdrawal_viability` and `objective_proximity` can later be fed by a battlespace graph (FTL exits, environment modifiers) without changing the decision model.

## 17. Sources

**Runtime (CloudBank `3924438`):** `simulation/runtime/gumas_command_policy/{policy,coefficients}.py`; `simulation/runtime/gumas_battle_orchestrator/{orchestrator,live_observation}.py`; `simulation/runtime/gumas_morale_resolution/{kernel,constants}.py`; `simulation/runtime/gumas_movement_geometry/kernel.py`; `simulation/runtime/gumas_asymmetric/doctrine.py`; `simulation/drafts/velar_remnant/DRAFT__DOCTRINE__VELAR_IMPERIAL_LOYALIST__v0.1__2026-11-28.json`; `simulation/baselines/gumas/GUMAS__BASELINE__FLASH_REBELLION_PLANETOID_EQUAL_FLEETS__v1.2__2026-08-11.json`; `simulation/specs/GUMAS__SPEC__DETERMINISTIC_COMMAND_TEAM_POLICY__v1.0__2026-08-13.md`.

**Canon (CanonRec `eecd868`):** `canon/L2/entities/characters/` records `char_alric_tann`, `char_vice_admiral_rho`, `char_selene_rho`, `char_aria_lenix`, `char_mara_venn`, `char_corin_hale`, `char_sera_thalen`, `char_thalen_rynn`, `char_sira_velkonn`, `char_virex_talvaren`, `char_jaxx_tyren`; capsules `canon/L2/entities/alric_tann/capsule/traits.json` and `canon/L2/entities/virex_talvaren/capsule/traits.json`; `canon/L2/events/event_battle_of_kaelors_rift.json`; `canon/L1/station/operational_library_v2_2/ORION__L2_GUMAS_ORIGIN_THREAD_SYNTHESIS__v0.5.1.md` (Varnai, STAGING).

**Evidence:** battle battery 2026-11-28 (project files `gumas-battery/battery_rout_2026-11-28.csv`); asymmetric-doctrine finding in CloudBank #1746; tempo study 2026-11-29.
