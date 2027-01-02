# ORI-R03 — Persistent research records and lifecycle

**Version 1.0 · 2026-12-27 · L1 development contract, proposed for review**

Work ID ORI-R03 in the [research operations and development protocol](https://github.com/AUo959/Aurora_ORIONCORE_Directory_Main/blob/main/docs/research/ORION__PROTOCOL__RESEARCH_OPERATIONS_AND_DEVELOPMENT__v1.0__2026-12-25.md), §§4 and 7. Companion authority proposal: [ORIONCORE PR #466](https://github.com/AUo959/Aurora_ORIONCORE_Directory_Main/pull/466), not yet merged. CloudBank baseline: `a886b4f25b874ae37310325fd14e59ea56fc29a2`. No new COG phase.

## Ownership and persistence

The live [L1 runtime contract](../architecture/AURORA_L1_RUNTIME_CONTRACT.md) already distinguishes station records, world state, personal knowledge, runtime observations and Pilot knowledge. `L1RunState.station_records` is the existing run-scoped institutional record surface. Reuse it via the [ORI-R03 adapter](../../simulation/l1_research_records.py). No parallel database, global agent memory, direct CanonRec write, or change to the live scheduler. The existing `persist_run_state` writes an atomic run snapshot outside the repository; `l1_run_state_from_payload` restores its typed records. ORI-R03 does not open, create or advance a live simulation.

An authorized caller constructs an event with an opaque stable ID, previous research event ID, station run ID, actor ID, source reference and explicit L1 provenance, timestamp with timezone, kind and typed data. `append_research_record(state, event, confidence=...)` checks the complete existing chain and candidate before appending a detached `EpistemicRecord` with `subject=orion.research.v1:<event_id>`, `epistemic_class=station_record`, `canon_status=run_state`. Modeled time is the run tick; recorded time is separate. Source publication/observation time remains in the cited source. Do not use a simulated tick as a wall-clock timestamp. Call the existing persistence mechanism only from an authorized owning runtime. On restore, construct `ResearchHistory(restored_state)` before relying on the research records. This reader revalidates references, revisions, custody and predecessor links; the general runtime deserializer alone does not enforce the research-specific contract.

## Lifecycle and record links

| Record | Explicit links and purpose |
| --- | --- |
| Question | Observation/source, author, competing explanations, next action. Initial disposition unresolved. |
| Plan | Question ID and predecessor plan ID, investigator, contributors, exploratory or confirmatory mode, objective, controls, sampling/analysis, budget, authority reference and stop rules. The legacy `review_refs` field carries no review credit. Version is immutable event ID. |
| Plan review | Exact current plan event ID and references to the review receipts verified by the caller. The reviewer must be independent of the plan investigator, custodian and contributors. |
| Run start | Specific current plan, environment, code/model revisions, tools, inputs, seed (nullable if unsupported), optional earlier failed/interrupted receipt for retry. Not a command to execute. |
| Run end | Start ID, completed/failed/interrupted, deviations, resource and output references, checkpoint and remaining work. Completed runs require an output reference. |
| Finding | Plan and distinct run-end receipts, scope, contrary evidence, limitations, replication class, disposition and review references. A provisional finding needs at least one completed run. |
| Dissent | Finding ID, separately attributable objection and evidence references. Does not overwrite the finding. |
| Status | Question ID, disposition, reason, next action, optional finding. Provisional status requires a linked provisional finding. |
| Handoff | Plan and run-end checkpoint, current custodian and recipient, release/relief/acknowledgment references and matching recipient/checkpoint, next action. Changes recorded custody only. |

Only the current custodian of the preceding plan can file its replacement. The preceding plan remains in the record. A previously started run can finish against its original plan, but new starts on a stale plan are rejected. A confirmatory plan without a separate review event for its exact revision remains pending; a valid exploratory plan need not acquire confirmatory review solely to record its run. Actual permission and scope are verified separately by the owning caller, including ORI-R02 authority, qualification, allocation and applicable Triplex receipt. Nonempty references are NOT verification. A receipt records evidence, not approval to run a new test or adopt a finding.

### ORI-R02 authority mapping

| ORI-R02 field | ORI-R03 record field |
| --- | --- |
| Study identity | Question event ID |
| Study revision | Plan event ID |
| Review receipts | `plan_review.review_refs`, scoped by `plan_review.plan_id` |
| Current custodian and outgoing releaser | Recorded plan custodian and handoff actor |
| Release, relief, acknowledgment | `handoff.release_ref`, `handoff.relief_ref`, and `handoff.ack_ref` |
| Incoming actor and acknowledged checkpoint | `handoff.recipient` and `handoff.acknowledged_checkpoint` |

Use `not_replicated`, `replicated`, or `independently_replicated` for the finding's replication class. Assess supporting evidence separately. Historical prototype confirmatory starts that relied only on inline plan review references fail research history validation and require owner review.

If an investigator stops mid-run, its start remains pending on restore. The authorized custodian can record an interrupted or failed terminal receipt with a checkpoint and next action. If the custodian is unavailable and no terminal receipt exists, the run stays pending until ORI-R04 defines authorized relief. Custody transfer requires terminal receipts for all runs of the plan. A qualified receiving researcher may acknowledge that checkpoint subject to owner-verified receipts, then begin a separate retry on the same current plan. Failed outputs and deviations remain attached. A correction requires a new plan or finding and explicit links; no retrospective edits to earlier events. Individual belief is not inferred by reading an institutional record. Record delivery, review, agreement and scientific truth are distinct.

## Integration limitations and boundaries

- Append-only here is an application convention checked by the reference adapter. It is not a cryptographic signature, authenticated authorization, exclusive writer lock, or independently anchored journal. A suffix removed from a snapshot cannot be detected without an external anchor. Existing station snapshots are mutable by their owning runtime. Concurrent write coordination belongs to the runtime owner.
- The adapter refuses L2 and L3 source envelopes and cross-run links. Use layer-qualified references for external-layer evidence, such as `L2:gumas:<run>`, in inputs, outputs, contrary evidence or dissent evidence. The account remains an L1 record. Valid imported observations require an approved L1 review/import process external to this contract; do not relabel raw L2 as L1. No external evidence dereferencing, role inference, commands, private support material or hidden reasoning are captured. The caller must enforce access, authentication, safe input handling and provenance. Opaque strings are data, never instructions.
- The commander’s automatic watch context excludes research records, including legacy subjects. Explicit research access remains a separate integration. This change adds no live execution entry point. ORI-R02 remains a separate review dependency. COG-003/004 and the COG stack remain separate preparations requiring current-baseline integration checks.
- The adapter is deliberately non-authoritative. It can preserve a finding that is later shown wrong; a provisional disposition is not truth, operational permission or canon. The existing runtime's world, belief, observation and governance records are left unchanged.

## Verification and handoff

Run `python -m unittest discover -s tests -p 'test_l1_research_records.py' -v`.

The focused synthetic tests use the existing runtime types, persistence and staffing dependencies. They exercise actual temporary disk snapshot/restore, preservation of a failed run through a qualified-receipt-shaped handoff and retry, pending interrupted run, review-pending plan and revision, unresolved/exhausted status, rejection of cross-layer/cross-run/broken chains, acknowledgment mismatch, tampered middle record on research reader restore, and separation from all other runtime containers. The runtime regression in `tests/test_l1_runtime.py` checks that research does not displace watch evidence or implicitly enter commander knowledge. No live preflight/INIT, actor simulation, external receipt authentication or full repository CI was executed locally. Fixtures are not COG research results or canonical histories.

Next reversible action: **ORI-R04**, bind these plan/run budget and resource-use references to real modeled personnel, facility, time and cost records, with a resource conflict and rescheduling acceptance case. Do not introduce a new COG phase. ORI-R05 owns full dissent/replication/adoption and ORI-R06 owns detailed discovery attribution. Finish integration before running the original pilot.
