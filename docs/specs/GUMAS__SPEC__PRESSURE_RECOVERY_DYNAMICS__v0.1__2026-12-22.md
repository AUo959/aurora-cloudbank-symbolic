# GUMAS Pressure and Recovery Dynamics: Canon-Grounded Refinement

| Field | Value |
| --- | --- |
| Issue | #1469 (research) |
| Version | 0.1 |
| Date | 2026-12-22 |
| Canon read | CanonRec `c597209` |
| Root read | Aurora_ORIONCORE_Directory_Main `25649ea` |
| Fixtures | `tests/fixtures/gumas_pressure_recovery/scenarios.v0.1.json` |
| Tests | `tests/test_gumas_pressure_recovery_fixtures.py` |
| Runtime change | None |

## 1. Finding: the dynamics already exist at root

This issue asks for pressure, consequence, adaptation and recovery to come from explicit rules. The root repository already implements that as a governed mechanic suite in `tools/mech_gov_001.py` (`25649ea`). The suite is wired through the root harness and measured in the 240-cycle observatory (`reports/simulation/observatory_240_cycle__2026-06-14/`). The CloudBank work is therefore to:

- trace each mechanic to its source and authority,
- name the outcome-forcing risks in it,
- fix agency and determinism invariants as tests,
- define passive RiverCycle measurement for it,
- supply deterministic scenario fixtures, and
- split later runtime work into scoped PRs.

It is not to build a second engine. CloudBank adds no runtime behavior in this issue.

## 2. Source and authority matrix

Kinds: **canon** (CanonRec), **design** (a recorded design source, not canon), **hypothesis** (a modeling choice to be tested).

| Element | Source | Kind | Notes |
| --- | --- | --- | --- |
| GUMAS state variables (`population_stability`, `economic_strength`, `trust_scores`, `reputation`, `public_legitimacy`, `institutional_control`, `war_pressure`, `economic_shock`, `internal_pressure`, `mediation_available`, `deescalation_probability`, treaty fields) | CanonRec `canon/L1/station/operational_library_v2_2/L2_GUMAS_ENGINE__API_REFERENCE__v1.1__NAMING_INTEGRATED__2026-02-09.md` | canon | The state model each mechanic reads and writes. Every field carries a `certainty` tag. |
| Event types (`economic_shock`, `humanitarian_crisis`, `mediation_offer`, `internal_coup`, `infrastructure_investment` and others) | Same file, `EventType` | canon | Fixtures use only these. |
| Tick order: events, leader bias, conflicts, treaties, diplomacy, emergent events | Same file, tick lifecycle | canon | Mechanics must fit this order, not add phases. |
| DSI = (P+E+S)/(C+M) non-war progression gate (MECH-SOC-003) | CanonRec `DRIFT_LOG.md` (recovered canon design), root `tools/mech_gov_001.py` | design | `DEN_FLOOR = 0.25` keeps it finite: hypothesis. |
| War-weariness exit edge (MECH-SOC-002), insurgency resolution reusing the engine's de-escalation formula (MECH-REB-004) | Root `mech_gov_001.py`, `GUMAS_SIM_2.5/SIM_ENGINE_OUTPUTS/formulas.py` | design | Makes resolution reachable, not guaranteed. |
| Population grievance memory (MECH-SOC-001), half-life 30 turns | Root `mech_gov_001.py` | design, constant hypothesis | Institutional memory with an explicit decay rule. |
| Faction decision retrieval and trust decay (MECH-GOV-001, MECH-DIP-001), memory half-life 12 turns | Root `mech_gov_001.py` | design, constants hypothesis | Decisions come from each faction's own memory. |
| Post-war reconstruction (MECH-SOC-005): mean reversion toward `POP_TARGET 0.72`, `LEGIT_TARGET 0.65` and driver targets | Root `mech_gov_001.py` ("Phase 4.5 peacetime recovery" lineage) | design, targets hypothesis | Outcome-forcing risk R2 (section 4). |
| Complacency cycle (MECH-SOC-006): `BUILD_RATE 0.012`, `PEAK 0.55`, `GRACE_TURNS 8`, `LEGIT_EROSION 0.04` | Root `mech_gov_001.py`, report `living_galaxy_complacency_cycle__2026-06-13.md` | design, constants hypothesis | Outcome-forcing risk R1. |
| Galactic homeostat (MECH-SOC-007), mediation (MECH-DIP-002), treaty enforcement (MECH-DIP-003), culture (MECH-GOV-002), succession (MECH-GOV-003), power (MECH-POW-001), territory (MECH-TER-001), war economy (MECH-ECO-001), assimilation (MECH-CUL-002) | Root `mech_gov_001.py`, `dynamic_galaxy_action_plan__2026-06-14.md` | design | Reuse-first, per the R1 revision of the action plan. |
| Fixture factions, leaders, initial values and event schedules | This spec's fixtures | hypothesis | Named `FIXTURE_*`. Not canon factions. |
| `current_crew_81` aggregate, exact Orion Lagrange point | L1 manifest `active_quarantines` | quarantined | Never a causal parameter (INV-Q-1). |

## 3. Model specification

### State variables (canon)

Units are the engine's own: unit-interval floats unless noted. Unknown or quarantined values are carried as unknown and never defaulted.

### Pressure (derived, for measurement only)

| Measure | Definition | Range | Source |
| --- | --- | --- | --- |
| `pressure.index` | mean of available `war_pressure`, `economic_shock` and max over `internal_pressure` for a faction | 0 to 1 | canon fields, aggregation is hypothesis |
| `dsi` | (political_unity + economic + cohesion) / (corruption + militarization + 0.25) | 0 to unbounded | design |
| `grievance.residual` | remembered grievance after half-life decay | 0 to 1 | design |

Pressure narrows the options a faction's decision model sees. It is never an input that selects an action.

### Recovery and relapse (measured, never targeted)

| Measure | Definition |
| --- | --- |
| `recovery.turns_to_pre_shock_band` | turns until `population_stability` returns within ±0.05 of its pre-shock value. Unknown if never. |
| `recovery.fraction_of_gap_closed` | (value at end − value at trough) / (pre-shock value − value at trough) |
| `relapse.count` | returns to serious conflict after a resolution |
| `conflict.phase_path` | the ordered conflict phases a run passed through |
| `decision.mix` | share of each decision kind per faction |
| `coalition.realignments`, `treaty.breach_count` | counts |

### Attractor diagnostics (model behavior, not destinations)

| Measure | Reads as |
| --- | --- |
| `attractor.era_variance` | Variance of mean stability across six equal eras. Near zero across seeds means a fixed point. |
| `attractor.autocorrelation` | Lag autocorrelation of conflict count. Periodic structure suggests a limit cycle. |
| Seed spread | Standard deviation of end state across seeds. Collapse toward zero is a sign of outcome forcing (section 4). |

## 4. Agency preservation and outcome-forcing risks

| Id | Risk | Evidence | Containment |
| --- | --- | --- | --- |
| R1 | Complacency constants were calibrated "for a limit cycle, not a ratchet". That is tuning toward a behavior shape. | `living_galaxy_complacency_cycle__2026-06-13.md` | Constants stay labeled hypothesis. Any change reports seed spread and era variance across at least three seeds, and is never chosen to hit a target count. |
| R2 | Reconstruction pulls population and legitimacy toward fixed targets (0.72, 0.65). That is a recovery target. | `PostWarRecoveryModel` | Treat as hypothesis. The follow-up derives targets from each faction's own pre-war state, or records why not. Failure fixtures must still be able to fail. |
| R3 | Scenario events are injected through `inject_event`. | canon `GUMASEngine.inject_event` | Allowed only as declared fixture inputs at fixed turns, with source labels. Never by an observer, learner or RiverCycle. |
| R4 | Observers or learners feeding back into the run. | #1467, ASM-INV-009 | RiverCycle stays passive. On/off equivalence is required (INV-AG-2). |
| R5 | Quarantined inputs becoming parameters. | L1 `active_quarantines` | INV-Q-1. |

### Invariants

| Id | Invariant | Checked by |
| --- | --- | --- |
| INV-SRC-1 | Every fixture value, event and mechanic names a source of a declared kind. | fixture test |
| INV-AG-1 | Faction and leader decisions come only from their own decision models (MECH-GOV-001, MECH-GOV-002). No fixture field sets a decision. | fixture test (no decision fields); runtime test in follow-up |
| INV-AG-2 | Running with RiverCycle or a learner observing gives the same trajectory as running without. | RiverCycle harness pattern (#1875); GUMAS adapter test in follow-up |
| INV-AG-3 | No fixture declares an expected outcome, target state or score. | fixture test |
| INV-DET-1 | Same fixture and seed give the same trajectory. | follow-up runtime test |
| INV-Q-1 | Quarantined or unknown inputs have `causal_use: false` and never appear as initial conditions. | fixture test |
| INV-REC-1 | Recovery is reachable but not guaranteed: success and failure fixtures share mechanics. | fixture test (shared mechanic present) |

## 5. Scenario fixtures

`scenarios.v0.1.json` declares six deterministic scenarios: crisis adaptation, successful recovery, partial recovery, failure, relapse, and conflicting stakeholder strategies. Each has a seed, a turn count, initial conditions on canon state fields, scheduled canon event types, the mechanics in play, the measures to record and the invariants that apply. They declare inputs and measures only. They state no expected outcome, because the outcome is what the run is for.

## 6. RiverCycle observation plan

RiverCycle Phase 1 observes the L1 station runtime. Observing GUMAS needs a GUMAS adapter with the same contract: read the exported `GUMASState` and `TickResult` history, deep-copy, compute the section 3 measures as labelled readings, and change nothing. Readings are evaluation telemetry (ASM-INV-009/012) and never a reward or target.

## 7. Scoped follow-up PRs

| Order | PR | Repository | Contents | Rollback |
| --- | --- | --- | --- | --- |
| 1 | GUMAS RiverCycle adapter | root (owns GUMAS) | passive readings over `GUMASState`, on/off equivalence test | delete the module, no state touched |
| 2 | Fixture runner | root | runs the six fixtures with pinned seeds and records measures, INV-DET-1 test | delete the runner |
| 3 | R2 reconstruction targets | root | derive targets from pre-war state or record why fixed, before and after seed-spread report | revert one model |
| 4 | R1 calibration report | root | sensitivity of complacency constants across seeds, no retuning toward targets | doc only |
| 5 | Canon proposals | CanonRec | any mechanic proposed for canon goes through CanonRec review | CanonRec process |

Each runtime PR needs deterministic tests and a rollback path, and runs only through the owner's normal gates. Running simulations is not part of this issue.

*Built for consistency, clarity, and care.*
