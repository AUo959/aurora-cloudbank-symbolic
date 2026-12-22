# RiverThread and RiverCycle Lineage and Compatibility Report

| Field | Value |
| --- | --- |
| Issue | #1528, Phase 0 (read-only) |
| Date | 2026-12-22 |
| Baseline | CloudBank main after #1875 (RiverCycle Phase 1 passive diagnostics) |
| Scope | Classification only. No legacy surface is changed or deleted by this report. |

## Ownership boundaries

| Surface | Owns | Does not own |
| --- | --- | --- |
| GUMAS / L1 runtime (`simulation/l1_runtime.py`) | Simulation causality and every world-state transition | RiverCycle readings or state |
| RiverCycle diagnostics (`modules/rivercycle/observer.py`, #1467) | Instrument readings over a run export | Any decision or state change |
| RiverCycle state (`modules/rivercycle/state_engine.py`, #1528) | Derived flow, pressure, sediment, reservoir and feedback records, with ledger provenance | Outcomes, actor responses, canon, narrative frames |
| RIVERTHREAD_808 (canon ORION.ENTITY.0046, L1 Logistics & Memory Relay) | Its L1 relay identity and role, per `docs/architecture/LAYER_ARCHITECTURE.md` | RiverCycle computation. `Riverthread808Frame` is an observe-only view named for its domain. |
| Narrative River (`modules/narrative_river/`) | Scene frames, prose constraints and advisory validation | RiverCycle calculation. It consumes the versioned projection. |
| CanonRec | Canon | Run telemetry and run state |

## Classification

Classes: preserve, adapt, deprecate-with-lineage, unresolved.

### `src/nodes/riverthread_processor.js` (691 lines)

Live imports: `src/system/agent_synchronizer.js` instantiates it, and `src/bridge/api_bridge_server.js` builds an `AgentSynchronizer` by default. `config/deployment_config.yaml`, `src/config/orion_core_config.js` and several scripts name the bridge server. `tests/node/test_integration.js` and `scripts/test_aurora_integration.py` also load it.

| Behavior | Finding | Class |
| --- | --- | --- |
| Agent id `RIVERTHREAD_808_L1`, continuity and narrative-flow role | Matches the L1 relay identity. | preserve |
| `connectedAgents.l2` lists `RIVERTHREAD_808`, `STARLING_AU`, `LIORA` | Conflicts with layer authority: relay agents reside at L1. Their Triplex "layer 2" is a middleware role, not a residence. | adapt (terminology) |
| Stream ids `stream_${Date.now()}_${Math.random()}` | Not replay-stable. RiverCycle ids are content-derived instead. | deprecate-with-lineage |
| `validateTemporalConsistency` then `correctTemporalInconsistencies` / `applyTemporalCorrection` | Automatic correction path. This conflicts with the observe, classify, route direction, and RiverCycle must not reuse it. | deprecate-with-lineage |
| `calculateContinuityIndex` (multiplicative 1.0/0.8/0.7/0.6 factors, clamped to 0.1 to 1.0) and `calculateCoherenceScore` (0.8 base plus bonuses) | Scalar heuristics with no units or provenance. RiverCycle uses versioned formulas instead. | deprecate-with-lineage |
| `getDriftStatus`: drift = min(0.5, ms since sync / 60000) against threshold 0.02 | Reads `DRIFT_DETECTED` unless a sync happened in the last 1.2 seconds, so the threshold result depends on wall-clock timing. The 0.02 value is one of the three stratified thresholds and is left unchanged. | unresolved |
| `getStatus().deployed: true` | A hard-coded claim, not a measurement. | adapt (report measured state) |
| `validateMemorySovereignty`, `lockMemoryThread` / `unlockMemoryThread` (Thermax Doctrine) | Memory governance belongs to the #1527 contract. RiverCycle writes no memory, so there is no overlap to wire. | unresolved (pending #1527 reconciliation) |
| `emergencyNarrativeStabilization` | An active intervention. Out of scope for any passive RiverCycle phase. | unresolved |
| ZIPWIZ handshake, beacon, Orion anchor sync, ethics audit | Relay-mesh handshake behavior, separate from RiverCycle. | preserve |

Decision: RiverCycle is not wired to this processor. It stays live for its current consumers, and nothing in it is deleted.

### `config/mesh/agents/riverthread_808.json`

Deterministic execution, continuity response style, signature `RIVERTHREAD_808`. Consistent with the relay identity. Class: preserve.

### `.aurora/relays/RIVERTHREAD_808_LIVE_RELAY_v1.json`

A capsule marked `status: ready`, `last_synced 2025-07-05`, role `stream_processor`, with activation manifest `riverthread_processor.js` and `riverthread_config.json`. `riverthread_config.json` is not present in the repository. Class: preserve as a lineage record. The missing config file is unresolved.

### Layer and residency docs

`docs/architecture/LAYER_ARCHITECTURE.md` places the five relay agents, RIVERTHREAD_808 included, at L1, with logistics across all decks. RiverCycle keeps that: the L1 relay is a named domain for observation frames, never an actor that RiverCycle speaks or acts for. Class: preserve.

### `modules/narrative_river/`

The downstream narrative adapter. RiverCycle does not duplicate its models. The new projection (`modules/rivercycle/narrative_projection.py`) emits items that validate as Narrative River `IncomingFlow`, `NarrativeSediment`, `NarrativeReservoir`, `ChannelCondition` and `EvidenceClaim`. Class: preserve.

### GUMAS and L1 inputs

| Input | Use |
| --- | --- |
| `communications` | Flows, delivery-backlog pressure, delivery-window reservoir, undelivered-message sediment, delivery feedback candidates |
| `station_records` (`communication:<id>` subjects) | Resolution evidence and feedback evidence |
| `fleet.entities`, `fleet.transitions` | Fleet-unavailability pressure, transition flows |
| `manifest.active_quarantines` | Quarantined-fact sediment |
| `station_records`, `governed_records`, `pilot_knowledge` | Nutrient counts |

### Recovered artifacts not in main

`Aurora RiverCycle + RiverThread808 + GUMAS Social Pressure Regulator v0.5.0-alpha`, named in the Narrative River spec, was not found in this repository. The issue's own searches found no `SocialPressureState` either. Class: unresolved. It belongs to the recovery programs in wave 8 (#1526).

## What #1528 Phase 1 adds

- A typed, deterministic state contract (`aurora.rivercycle.state/v1`) independent of prose.
- Pressure records that say what a condition narrows. No field names a response, outcome or choice.
- Reservoirs that conserve flow: inflow always equals released plus held.
- Sediment that stays active across states until ledger evidence resolves it.
- Feedback returns split into observed, candidate and approved. Approved needs a governance reference, and Phase 1 state refuses it.
- A versioned projection for Narrative River.

*Built for consistency, clarity, and care.*
