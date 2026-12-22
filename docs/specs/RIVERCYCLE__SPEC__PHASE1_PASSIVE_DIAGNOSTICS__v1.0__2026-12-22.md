# RiverCycle Phase 1: Passive Diagnostics

| Field | Value |
| --- | --- |
| Issue | #1467 |
| Depends on | #1466 (Phase 0 baseline: CloudBank a436a5dd, seed 1337) |
| Version | 1.0 |
| Schema | `aurora.rivercycle.telemetry/v1`, version 1.0.0 |
| Code | `modules/rivercycle/` |
| Schema file | `schemas/rivercycle/rivercycle_telemetry.v1.schema.json` |
| Tests | `tests/test_rivercycle_phase1.py` |

## Phase 1 is diagnostic-only

RiverCycle Phase 1 is an instrument. It reads an L1 run export and returns a run-scoped telemetry frame. It does not:

- call the runtime, advance it, send communications or call `observe()` (which appends records);
- draw from the runtime's replay generator (`DeterministicReplayRNG`);
- alter outcomes, probabilities, schedules, agent choices or faction behavior;
- inject events, interventions, rewards, penalties or recovery behavior;
- write memory, files, station records or canon, or promote anything to CanonRec;
- add a learner, training loop, optimizer or self-modification path.

A reading is an instrument value, not a canon fact, a governance decision or an ethical ruling. A coherence score of 1.0 means the ledger links resolve; it does not mean the run is right or good.

Any active regulation needs a separate proposal, safety review and explicit authorization (#1528 is that proposal track).

## Integration contract

| Rule | How Phase 1 meets it |
| --- | --- |
| Downstream of authoritative state | The only input is `OrionL1Runtime.export_state()`. |
| No shared random stream use | The package never imports `random` or touches the replay generator. The on/off harness checks the generator counter. |
| Event order and outputs preserved | The harness compares a deterministic projection of runs with RiverCycle on and off. |
| Fails observably | No manifest tick raises `RiverCycleInputError`. Missing fields give `unavailable` readings with a reason. |
| Observed, derived and inferred kept apart | Every reading carries one of five statuses (below). |
| Run-scoped, no silent writes | Frames carry `canon_status: run_scoped_telemetry`. The type rejects any other value. The package contains no file or network writes (checked by a source scan test). `to_json()` returns text, and writing it anywhere is the caller's choice. |

Only these export fields are read, each deep-copied first: `manifest`, `events`, `communications`, `fleet`, `staffing`, `character_actions`, `station_records`, `governed_records`, `pilot_knowledge`, `character_knowledge`. Governance receipts carry no tick, so they cannot be placed in a window and are not a Phase 1 channel.

## Data types

| Type | Meaning |
| --- | --- |
| `RiverMediumFrame` | The whole telemetry record for one observation of one run tick. |
| `RiverPacket` | One unit of flow: an event, message, fleet transition or action in a ledger. |
| `RiverChannel` | A ledger path that packets move along, with window and total counts. |
| `RiverNutrient` | Knowledge accrual: new epistemic records of one class in the window. |
| `RiverDecisionLog` | What the instrument did for this frame (which formula, which status, why). It decides nothing in the run. |
| `Riverthread808Frame` | Observation frame for the logistics and memory channels, named for the domain of RIVERTHREAD_808 (ORION.ENTITY.0046, L1 Logistics & Memory Relay). It is fixed to `observe_only`, `regulation_enabled: false`, `relay_action: false`, and the type refuses any other setting. It is not a statement or action by the relay. |
| `Reading` | One value with status, unit, range and formula, or the reason there is no value. |

### Value statuses

| Status | Meaning | Value |
| --- | --- | --- |
| `observed` | Copied from the run export. | number |
| `derived` | Computed from observed values by a versioned formula. | number |
| `inferred` | Adds an assumption. Phase 1 emits none. | number |
| `unavailable` | An input is absent or quarantined. | null, with reason |
| `not_applicable` | Inputs exist but the formula has nothing to measure (for example, no messages delivered in the window). | null, with reason |

## Window

A frame covers the ticks `tick - window_ticks < t <= tick` (default `window_ticks = 4`, one simulated hour at 15 minutes a tick). `window_minutes` is the sum of `elapsed_minutes` over events in the window.

## Formulas

| Formula id | Reading | Definition | Unit | Range | Edge cases |
| --- | --- | --- | --- | --- | --- |
| `rc.flow.v1` | `flow.<channel>` | packets in window / (window minutes / 60) | packets/hour | 0 to unbounded | Channel field absent: unavailable. No elapsed time: not_applicable. |
| `rc.pressure.backlog.v1` | `pressure.communications_backlog` | inbound messages with status `queued` at the frame tick | messages | 0 to unbounded | Communications absent: unavailable. |
| `rc.pressure.backlog_ratio.v1` | `pressure.communications_backlog_ratio` | queued inbound / inbound sent at or before the tick | fraction | 0 to 1 | None sent yet: not_applicable. |
| `rc.pressure.fleet_operating.v1` | `pressure.fleet_operating_fraction` | fleet entities with status `operating` / fleet entities | fraction | 0 to 1 | Fleet absent: unavailable. No entities: not_applicable. |
| `rc.social.per_crew_load.v1` | `social.per_crew_message_load` | inbound messages in window / current human crew complement | messages/person | 0 to unbounded | Complement null: unavailable, with the reason "quarantined" when `current_crew_81` is an active quarantine. The aggregate is never filled in. |
| `rc.social.character_action_rate.v1` | `social.character_action_rate` | character actions in window / (window minutes / 60) | actions/hour | 0 to unbounded | As `rc.flow.v1`. |
| `rc.entropy.event_kind.v1` | `entropy.event_kind` | Shannon entropy of event kinds in window / log2(max(known kinds, observed kinds)) | normalized bits | 0 to 1 | Fewer than two events: not_applicable. Known kinds come from `event_for_roll`; unknown kinds still count. |
| `rc.coherence.ledger_linkage.v1` | `coherence.ledger_linkage` | window events with an `event:<id>` station record and resolvable fleet transitions / window events | fraction | 0 to 1 | Station records or fleet absent: unavailable. No events: not_applicable. |
| `rc.recovery.delivery_latency.v1` | `recovery.message_delivery_latency` | mean ticks from send to the `communication:<id>` station record, for messages delivered in window | ticks | 0 to unbounded | None delivered in window: not_applicable. |

Every frame copies this table's definitions into `provenance.formulas`, with the runtime contract version and the CloudBank and CanonRec revisions from the manifest. A change to any definition takes a new formula id (`.v2`), never an edit in place.

## Determinism and on/off comparison

`modules/rivercycle/harness.py` runs one seeded schedule twice, once with RiverCycle observing after every tick and once without. It compares a projection of everything the world process decides (event tick, kind, summary, elapsed minutes, cause and fleet transition ids; fleet transitions and entity status; message tick, direction, status and delivery tick; character and staffing action ids) and the replay generator counter. Event and message ids are uuid4 values and are left out.

Results on 2026-12-22 (CloudBank revision string a436a5dd, Python 3.13):

| Seed | Ticks | Projections match | Generator counter off / on |
| --- | --- | --- | --- |
| 1337 | 12 | yes | 12 / 12 |
| 1337 | 96 | yes | 96 / 96 |
| 1337 | 288 | yes | 288 / 288 |
| 42 | 10 | yes (test) | 10 / 10 |

The fixture `tests/fixtures/rivercycle/l1_seed1337_tick8_export.json` is a seed 1337, 8-tick export with uuid values renamed by first appearance, and `l1_seed1337_tick8_frame.json` is its golden frame.

## Measured overhead

Median of three runs, seed 1337, observing after every tick, including the `export_state()` call that observing needs:

| Run length | Observer cost per tick | Runtime cost per tick without RiverCycle |
| --- | --- | --- |
| 12 ticks | 1.3 ms | 0.5 ms |
| 96 ticks | 4.1 ms | 0.2 ms |
| 288 ticks | 12.8 ms | 0.2 ms |

At 96 ticks one frame splits into about 2.7 ms for `export_state()` and 7.2 ms for the observer when timed alone. The cost grows with run length because each frame scans and copies the full history. That is acceptable for a diagnostic that runs beside the simulation, and RiverCycle can be switched off at no cost to the run. An incremental window index is the obvious fix if a later phase needs per-tick frames on long runs.

## Not in Phase 1

- No active regulation or feedback (#1528).
- No learner or evaluation loop (#1468).
- No GUMAS pressure and recovery dynamics in the world process (#1469).
- RiverCycle vocabulary stays internal. The Narrative River Adapter keeps it out of prose.

*Built for consistency, clarity, and care.*
