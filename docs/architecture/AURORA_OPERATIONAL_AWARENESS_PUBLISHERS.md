# Operational awareness producer boundary — AWARE-003–005 (proposed)

Stacked on CloudBank #1915, companion to ORIONCORE #416. This implements a
source-side projection and publication path for all three evidence planes,
without choosing a production run, mounting files into a daemon, activating
any framework, or granting execution authority. No historical source is
converted into a fresh heartbeat merely because its receipt is republished.

## What can now be connected

| Channel | Proven input and projection | Limit |
| --- | --- | --- |
| L1 station_runtime | Selected owner-captured `simulation/l1_instrumentation.py build_sensor_snapshot` output (persisted run ledger, internal.l1_runtime, reported metrics only) and run manifest lifecycle | Owner must supply actual run identity, source revision, observation time and monotonic sequence. Historical observations remain stale; no hardware or crew biometric data. |
| L2 observatory_registry | Owner-reconciled Canon Operations read-model registration rows (kind run, L2, ACCEPTED, unique native run receipt) | Counts registered completions only; synthetic projections rejected as unavailable. Timestamp is latest accepted registration, not a new instance heartbeat. Active/idle/paused counts remain unmeasured. The Dec 23 vertical slice (#378) was deliberately synthetic; actual authoritative registry publisher still needed. |
| L3 Axiomera | Already captured `AxiomeraEntity.get_state_summary` evaluation and blocked counts | Partial cumulative counts; no unresolved count invented. No singleton getter, activation or ethics evaluation. |
| L3 Caelion | Already captured `CaelionEntity.get_state_summary` validations count | Partial; continuity breaks do not prove invalid-anchor count. |
| L3 Velatrix | Owner-selected QGIA exchange audit evaluation rows from existing `ExchangeAuditLog.records`. XCH-E301/E302 identify explicit transparency findings. | Scoped to exchange audit, not the framework universe; original recorded time, partial coverage, no inferred disposition or clearance. |
| L3 Sentari | Explicit unbound or unavailable pending authoritative provider | No measurements invented. |
| L3 Glyphon | Explicit unbound or unavailable pending authoritative provider | Local drift controller is not proof of this framework's scope. |
| L3 Harmion | Explicit unbound or unavailable pending authoritative provider | Archive hashes alone are not a framework assessment. |

AWARE-005 preserves all six channels independently; even a successful QGIA
exchange audit cannot fill a different framework's record. Existing Axiomera
and Caelion summaries have historical ID disagreements; adapter checks the name,
not a made-up ID; actual owner binding and identity reconciliation are separate.

## Publication contract

`SourceStamp` contains the source owner's selected layer, channel, scope,
revision, monotonic sequence, and timezone-aware observation time. It is not
self-authenticating. Call the projection function only with captured,
authorized source data. Pass lifecycle from the owning runtime; unknown
availability is represented explicitly. Do not call source getters just to
create positive readings. For L2 completion and exchange audit projections,
use the record's original observed time rather than publisher collection time.

`publish(directory, receipt, now=...)` writes only the fixed bound channel
filename within an existing operator-controlled directory. A dedicated lock
serializes writes, binding is checked under lock, files are bounded regular
files opened without following symlinks, and publication is atomic. It rejects
unbound/mismatched scope, invalid content hash, future publication, sequence
regression, conflicting same-sequence data, and observation-time rollback.
The receipt digest excludes publication time so identical retries do not modify
the original receipt. Projection files are latest-value views, not evidence
archives; actual authoritative histories remain in owning sources. Directory
ownership, authentication, revision certification, permissions and supervised
deployment remain separately required. The consumer mount must be read-only.

The publisher is opt-in: it does not create bindings, scan arbitrary files,
start loops, open databases, query credentials, or claim a source exists. No
deployment or mutation has been authorized. AWARE-006 is the separate binding
and real-daemon verification phase.

## Controlled institutional exercise

Use the comparison lane in CloudBank #1926 after its review, with generic vs
profiled calls matched in budget and evidence, independently scored against a
fresh sealed holdout. This PR provides the receipt data contract and offline
source-to-consumer tests; it does not send model requests. Separate actual
provider authorization and a verified spend limit are still required.

For the first coordinated case, give Aurora a simulated maintenance planning
request with an authorized L1 ledger snapshot, an L2 research receipt, and
independent L3 observations (including a recorded unresolved finding).
Each role should receive only sources it is permitted to see. Supplying a
logical receipt alone never grants a capability. Score Archy's preserved
evidence, Oppy's resource analysis, Liora's privacy and welfare constraints,
RiverThread's revision and causal continuity, and Starling's acknowledged
handoff separately. Preserve refusal and any dependent operation's hold
across successive prompts. An unrelated authorized assignment must continue.
L3 absence or partial coverage must not be treated as clearance. Record
readiness and unresolved source requirements, not model claims that they ran
or applied an operation. Keep the independent evaluator outside Aurora;
no voting can authorize an ethical violation. Existing ORIONCORE delegated
execution, independent runtime/ethics gateways and Workbench receipts remain
decisive. No canon promotion, live containment, or paid inference in this PR.

## Verification

Run the instruction-independent tests in a temporary owner-bound directory:

```sh
python -m unittest discover -s tests/aurora_orchestrator -p 'test_operational_awareness_publishers.py'
```

These use source-shaped fixtures, the exact intake reader, dated observations,
atomic publication and explicit unknown handling. They do not establish true
producer authentication, active world availability or six deployed frameworks.
