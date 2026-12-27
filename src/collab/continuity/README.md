# Continuity identity and asset registry

Issue #1368, phases 0 to 3. Built over the existing capsule and Insight Ledger
foundations, not as a parallel identity, ledger or canon system.

## Phase 0 decisions

| Question | Decision | Why |
| --- | --- | --- |
| UUIDv7 or ULID | UUIDv7 (RFC 9562), generated in `ids.py` | Standard UUID text form; no new dependency |
| Identity and alias store | SQLite (`ContinuityIdentityRegistry`), `:memory:` or a file | Transactional `UNIQUE` constraints hold under concurrent writers |
| Asset history store | The existing `InsightLedger` (source `continuity_asset_registry`) | It is already the append-only, HMAC-signed, hash-chained store |
| Asset current state | A projection rebuilt from the ledger on start | History stays authoritative; the projection is disposable |
| Canon status | The ORIONCORE State Classification Model v2.0 values (`classification.py`) | Issue #1368 forbids a second canon-status vocabulary |
| Concurrency on assets | Optimistic: every change names `expected_revision` | Stale writers fail instead of overwriting |
| Tenancy | Every call names a namespace; other namespaces read as not found | No cross-tenant resolution |

## Rules enforced

- Object IDs are software-generated and never derive from a title or alias. An alias that parses as a UUIDv7 is refused.
- One holder per alias per namespace. Retired aliases stay reserved and keep resolving to their object.
- One active alias per object; changing it is a rename, which keeps history.
- Template names get a collision-safe instance alias derived from the new object ID.
- Legacy `capsule_id` values are adopted unchanged and map to exactly one object.
- `implemented` needs implementation evidence with repository, revision, tests, environment and time.
- `validated` needs acceptance evidence with a revision and time. A statement or reference is not enough.
- `superseded` needs a replacement in the same namespace and refuses self-reference and cycles.
- Timestamps must carry a timezone and are stored in UTC.

## Phase 3: capsules and HTTP

- `capsule_link.py`: `continuity_block()` builds `object_id`, `alias_ref`, `unresolved_asset_refs` and
  `unresolved_asset_counts`; `attach_continuity()` puts it on a `MultiRepoCapsule` and sets version 2.1.
  Capsules without the block serialize exactly as before. `check_capsule_refs()` warns about references
  the namespace cannot see.
- `api.py`: `/v1/continuity/*` routes, mounted in `api/aurora_api.py`. Every route needs a JWT; writes
  also need `X-CSRF-Token` and a role above observer, and are rate limited (30/min writes, 120/min reads).
  The caller's namespace is stored under a prefix derived from their username, so tenants never see each
  other. Errors return generic messages; logs carry event kinds only.
- Identity storage is `AURORA_CONTINUITY_DB` (default in memory); asset events go to the
  `continuity_assets` Insight Ledger under the usual ledger root.

## Not yet built

- Duplicate-detection and alias-title-drift warnings.

## Checkpoints (issue #1374, phase 2)

`checkpoint.create_checkpoint(identity, assets, namespace, object_id, actor)` reads one
object, its full alias history and its asset records while both registry locks are held,
so no write lands between the reads. It returns a UUIDv7 checkpoint ID, a continuity
package manifest (v0.1, validated before return) with JSON artifacts in restore order
`object`, `aliases`, `assets`, and a receipt with the manifest digest, a state digest,
per-artifact SHA-256, counts and the ledger position. Creating a checkpoint mutates
nothing. `write_checkpoint` writes into a new or empty directory; `read_checkpoint`
re-verifies every checksum on disk. A checkpoint does not freeze model memory.

## Restore and rollback (issue #1374, phases 3 to 5)

`restore.stage_restore` validates a checkpoint package (schema, checksums, namespace,
reader version) and reconciles it against current state: additions, conflicts,
superseded (current state is newer and is kept), unchanged, unresolved references, plus
a plan digest. Staging writes nothing.

`restore.apply_restore` needs a `RestoreApproval` naming the stage ID and plan digest,
refuses plans with conflicts or unresolved references, and refuses when state changed
after staging. It only adds missing records, never overwrites. Identity rows go in one
SQLite transaction; assets come back as `asset.restored` ledger events. A failure part
way undoes the earlier steps, leaving the prior state intact. The receipt carries a
manifest diff and before/after state digests.

`restore.rollback_restore` withdraws exactly what one restore added (assets via
`asset.restore_reverted` events, so the ledger stays append-only) until
`restore.accept_baseline` accepts the restored state; rollback is refused after that.
The restore journal is in-process; persisting it belongs with the HTTP API phase.

## HTTP (issue #1374, phase 6)

`restore_api.py` adds routes to the same `/v1/continuity` router, with the same guards
(JWT, CSRF token, non-observer role, tenant-scoped namespaces):

| Route | Effect |
| --- | --- |
| `POST /checkpoints` | Create a checkpoint; stored server-side under `AURORA_CONTINUITY_CHECKPOINT_DIR`, addressed by ID only |
| `POST /restores/stage` | Validate and reconcile a stored checkpoint; returns `stage_id`, `plan_sha256`, report |
| `POST /restores/apply` | Apply a staged plan; the caller must repeat `stage_id` and `plan_sha256` (the approval) and name a `decision_id` that still allows a `copy` of that checkpoint when re-evaluated (#1380 phase 3) |
| `POST /restores/{id}/rollback` | Withdraw that restore's additions |
| `POST /restores/{id}/accept` | Accept the restored state as the baseline; rollback refused afterwards |

The restore journal persists to `AURORA_CONTINUITY_RESTORE_JOURNAL` (JSON, atomic
rename) when set. Staged plans are held in memory (newest 100) and must be re-staged
after a restart.

## Canonical entity and anchor records (issue #1370, phase 1)

`entities.py` defines `EntityRecord` (schema `schemas/continuity/continuity_entity_record.v0.1.schema.json`):
entity nature, lifecycle, verification, layer and canon status are separate fields and none is inferred from
another. `entity_id` reuses the #1368 UUIDv7 identity and stays empty until a reviewed migration mints it.
Records default to `unverified` and `unknown` layer; source confidence is kept verbatim and is not verification.
A verified record needs evidence.

`entity_sources.py` maps five current surfaces (staff registry, L1 character identity overlay, L1 terminal
registry, legacy `staff_registry.json`, Nexus anchors) without writing to them. `entity_reconcile.py` joins records
only on a CanonRec key or a shared staff ID; a shared display name is a candidate link, never a join. It reports
duplicate IDs, conflicting CanonRec keys, conflicting aliases, orphaned anchors, missing identifiers and provenance,
layer disagreements, unresolved slots and quarantined names, and proposes one action per cluster with every source
reference and record digest kept. It digests each source before and after and reports `sources_unchanged`.

Run: `python bin/reconcile_continuity_entities.py [--root REPO] [--out REPORT.json]`. Latest snapshot:
`docs/continuity/ENTITY_RECONCILIATION_REPORT.md`.

## Trust, consent and lifecycle policy (issue #1380, phase 1)

Maps ORIONCORE `docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md` (governance issue #46), which is normative; nothing
here defines competing semantics. Schema: `schemas/continuity/continuity_policy_records.v0.1.schema.json`.

- `policy.py`: the six independent dimensions (integrity, signature, organizational trust, authorization, consent,
  lifecycle) with the most restrictive defaults, the policy's permitted transitions, the evidence each target needs,
  and `apply_transitions`, which stops at the first refusal and keeps the prior state. A content digest presented as a
  signature is refused (`POL-S001`). `capsule_policy_view` maps today's unkeyed capsule "signature" to an integrity
  digest and ignores `signed=True` (compatibility gap G2).
- `policy_decision.py`: `evaluate()` decides one operation and lists every reason for a denial. It needs verified
  integrity, an active real grant naming the actor, operation, tenant and resource, scoped unexpired real consent for
  consent-requiring content, and a matching confirmation for high-impact actions. Simulated, fictional-role and
  symbolic authority grants nothing real. A purpose the consent prohibits is denied (`POL-D026`), and a confirmation
  counts only for the resource its scope names (`POL-D033`). Signature status and organizational trust are
  never read. Execution is always denied in this phase.
- `policy_records.py`: plaintext-secret detection that reports paths only, secret-reference checks (never resolved),
  executable-content declarations that cannot switch execution on, and destroy/purge evidence covering primary
  stores, replicas, backups, registries, projections, indexes, caches and external copies. A purge with anything
  unresolved is refused.

### Phase 2: persisted records and authenticated decisions

- `policy_store.py`: SQLite (`AURORA_CONTINUITY_POLICY_DB`, default in memory), append-only. Consents, grants and
  confirmations are never edited; a revocation is its own row with the revoking party, time and evidence, and
  reads apply it. Every decision is stored as a receipt whatever the outcome.
- `policy_api.py` under `/v1/continuity/policy` (JWT; writes also need CSRF and a non-observer role):
  - `POST /consents`: the caller is always the consenting party; authority is always real.
  - `POST /grants`, `POST /confirmations`: admin only. A confirmation must come from someone other than the actor.
  - `POST /{consent|grant|confirmation}/{id}/revoke`: consents by their consenting party, the rest by an admin.
  - `POST /decisions`: the server reads the checkpoint, re-hashes its files to set integrity (verified or failed),
    reads the lifecycle the manifest declares
    (an unreadable one is treated as withdrawn), uses the manifest digest as the revision, takes the
    actor from the token, evaluates, and returns the receipt.
    `GET /decisions/{id}?namespace=` reads it back. All records are tenant-scoped like the rest of the router.

### Phase 3: decisions gate the operations that exist

`POST /restores/apply` now needs a `decision_id`. A restore writes package content back into live records, so the
policy treats it as a `copy`. `policy_api.require_allowed` loads the stored decision for the same tenant, operation
and checkpoint, re-evaluates it now from its recorded grant, consent, confirmation, purpose and content classes
(the policy's "revalidate when the action runs"), records the re-evaluation, and refuses with 403 and the problem
codes unless it still allows. A revoked grant or consent, an expired confirmation, or a checkpoint whose files changed
therefore stops a restore that was allowed earlier.

Relay plans (#1379 phase 2, below) call `require_allowed` with the `relay` operation. Publication has no live route
yet, so there is nothing to gate; it must call `require_allowed` when it is built. Cross-tenant consent is denied by
construction.

### Phase 4: policy history in the Insight Ledger

Every consent, grant, confirmation, revocation and decision receipt that `PolicyStore` appends is also written as an
`AUDIT` entry in the Insight Ledger (`policy_ledger.py`, source `continuity_policy_store`, ledger directory
`continuity_policy`). Each event is committed to an outbox table in the same SQLite transaction as its record, then
published to the ledger in order. A ledger failure never undoes a stored record: the event stays pending and is retried
on the next append or by `PolicyStore.publish_pending()`. Delivery is at least once (a ledger can fail after writing),
so each event carries an `event_id` and `policy_events` returns it once. Entries carry the event, tenant, actor, time and IDs, plus a decision's
operation, checkpoint, revision, outcome and problem codes. Free text (purpose, revocation evidence) stays in the
store and is not copied into the ledger. `policy_events(ledger)` lists them oldest first.

Ledger paging fix: `InsightLedger.query_history` counts `offset` in ledger lines but `limit` in matches, so a
source-filtered page could skip or repeat entries once a ledger held more than one page. Asset replay and
`policy_events` now read unfiltered pages and filter by source themselves.

## Sourced interpretive memory (issue #1371, phase 1)

`interpretive.py` defines `InterpretiveRecord` (schema `schemas/continuity/continuity_interpretive_record.v0.1.schema.json`):
raw reference, summary, perspective or hypothesis, each with sources, creator, timezone-aware time, confidence and
verification state. Validation checks provenance, source lineage, that a summary names what it condenses, that
omitted material never claims retention without a location, that redacted and purge-requested records drop their
text, and that drift and canonical conflicts carry evidence and cannot be closed without a reference. `open_reviews`
surfaces them; nothing reconciles them automatically. `interpretive_adapters.py` maps `MemoryStore` entries,
`OrchestrationMemory` and learned `Pattern` records already in memory, without opening a store or copying text.
A pattern with no recorded source memories is reported as missing provenance.

## Memory disputes and arbitration (issue #1527, phase 1)

`memory_dispute.py` adds `MemoryDispute` and `ArbitrationDecision` on top of interpretive records; the
interpretations in a dispute are `InterpretiveRecord` entries, so there is no second memory model. A dispute
names a raw-reference memory and the interpretations in conflict (at least two for divergent readings), with
evidence, policy and consent references; manipulation disputes must carry evidence and identity-boundary
disputes must cite consent. Decisions are an append-only log: a later decision names the one it follows and needs
an earlier one that allowed appeal. `preserve_parallel` and `unresolved` are valid outcomes, and preferring or
superseding a reading keeps the other listed. A score cited only as a score is not a verdict. No decision may
request deletion, rewriting, reconstruction, investigation, containment, canon promotion or L1 authority, and L2
doctrine (such as the Thermax precedent) reaches L1 review only through a cited policy. Mapping
`ThermaxContinuityEvaluator` and Nexus `divergent_truths` into disputes is the next step.
The arbitration-panel lane carries no recovered-protocol identity; linking it to a recovered protocol goes through
the register in `docs/ethics/recovered_protocols/` (#1361).

## Replay and selective inheritance (issue #1378, phase 1)

`replay.py` validates declarations only (schema
`schemas/continuity/continuity_replay_inheritance.v0.1.schema.json`); it imports, restores, replays, transfers
and runs nothing, and `validation_result` always reports `replay_performed: false`. Replay kind, determinism,
source layer, execution mode and evidence authority are separate fields. Replay keeps the source layer and
execution mode: GUMAS and scenario-world simulation stay L2, L1 institutional rehearsal stays L1. Deterministic
claims need inputs digest, versions, equivalence contract, reproduced-output digest and (for simulation) a seed.
Full-runtime replay is always refused in this phase. Documentary and contextual replay cannot have side effects,
external calls must come with declared effects, irreversible effects need a confirmation gate, and the entry point
names a #1374 checkpoint ID and manifest digest. Inheritance names a #1368 parent object, included and excluded
scopes, conflict and revocation behavior; non-transferable classes, revoked or expired references, cross-tenant
targets, layer changes and copied content fail closed, and sensitive scopes need live consent and authorization
references (#1380). A parent relationship is provenance, not permission.

## Relay and offline transfer (issue #1379, phase 1)

`relay.py` validates relay declarations (schema `schemas/continuity/continuity_relay.v0.1.schema.json`). Direction
(`push`, `pull`, `bidirectional`), transport (`direct`, `store_and_forward`, `offline_transfer`), activation
(`manual`, `scheduled`, `event_requested`) and `enabled` are separate fields, and writing an activation or
transport value as a direction is its own finding. Phase 1 accepts only manual activation over offline or
store-and-forward transport with `enabled: false`; scheduled and event-requested modes, direct transport,
bidirectional synchronization, `move` semantics and any declared workflow, webhook, endpoint, peer or schedule
trigger are refused. Authentication, encryption, trust and authorization are references (#1380, ORIONCORE
`docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md`) and none can rest on a linked repo, shared anchor, alias, digest
or signature. Cross-tenant and cross-user transfer, revoked relays, label changes (layer, execution mode,
evidence authority, data treatment), GUMAS state outside L2 and canon promotion fail closed.
`relay_from_linked_repository` maps a capsule `LinkedRepository` to a disabled draft and lists what it lacks.

`relay_transfer.plan_offline_transfer` writes nothing. It refuses a nonconforming declaration, then verifies the
package's object ID, manifest digest, classification labels (`TRF-I004`) and on-disk checksums before staging
anything. `integrity_verified` is true only when every held file was hashed, which needs the package folder.
Artifacts the package only mentions (unavailable, omitted, external) are excluded. Out-of-scope, excluded,
non-transferable, revoked, expired, consent-restricted and secret-bearing artifacts are listed with a reason,
destination conflicts are held for review (or rejected), an interruption discards the partial plan, and the
receipt records custody events with `transfer_performed: false`. `discovery_projection` keeps only minimum
discovery metadata; `validate_registry_entry` refuses extra fields, secrets and permission claims, because
discovery never grants access.

### Phase 2: offline relay plans over stored checkpoints

`relay_api.py` adds `POST /v1/continuity/relays/offline-plans` (`namespace`, `checkpoint_id`, `decision_id`, the
relay declaration, optional `destination_checksums`) and `GET /v1/continuity/relays/offline-plans/{plan_id}?namespace=`.
Writes need JWT, CSRF and a non-observer role. The caller must be both relay parties: a declaration whose source or
destination tenant is not the caller's namespace, or whose source or destination user is not the caller, is refused
with 403 (`RLY-A004`, `RLY-A006`) before anything is read. The caller's stored `relay` decision for the checkpoint is
re-evaluated with `require_allowed` (relay always needs a second admin's confirmation). The planner then runs against
the stored checkpoint, reading each artifact's role as its scope. Every plan that reaches the planner is stored in
the command store (`relay_plans`, append-only) with its custody events and policy decision, whatever its outcome;
a plan that is not `staged_for_review` is answered with 409 and its problem codes. Nothing is transferred:
`transfer_performed` stays false and no network, workflow, webhook, peer or schedule is touched. Still not built:
carrying a staged plan to a destination (the receiving side applies it as a restore under its own decision).

## Commands that run (issue #1373, phases 2-5)

Phase 1 (`src/aurora/core/command_grammar/contracts.py`) gave every supported catalog command a contract and a
registry that runs nothing it has no handler for. `commands.py` registers the first handler (importable without the
HTTP layer) and `commands_api.py` adds an admin-only route,
`POST /v1/continuity/commands` (`namespace`, `head`, string `inputs`, optional `dry_run`), that returns the
registry's receipt unchanged.

- `DIAGNOW` with scope `continuity` verifies the hash chains of the asset ledger and the policy ledger and counts
  policy audit events committed but not yet published. The receipt lists exactly those checks with what each
  measured; any other scope runs nothing and is reported as `no_evidence`, not success.
- `TAGTRACE` with scope `anchors` reads the five registry surfaces the #1370 reconciler reads and lists every anchor
  each states (symbolic tag, anchor code, terminal ID) with its source pointer and either the entity it is attached
  to or the reason it is orphaned. Each surface is a check carrying its file digest; an unreadable surface fails its
  check instead of looking empty. Listings stop at 500 paths and say so (`truncated`, with the full `total`).
- `LOCKMEM` with an `object_id` (phase 4) records a checkpoint request: the object's assets (ID, revision,
  disposition) read under the projection lock at one ledger position, with the snapshot's SHA-256. It needs
  `continuity:checkpoint`, does not default to a dry run, and does not freeze model memory or capture a checkpoint.
  An invalid, unknown or other-tenant object fails the `object_exists` check and records nothing.
- `EXPORTTHREAD` with `object_id`, `scope`, `checkpoint_id` and `decision_id` (phase 5) records an export request
  for one stored checkpoint of that object. The policy names no separate export operation; an export copies a
  package revision, so the caller's stored `copy` decision for that checkpoint is re-evaluated at run time (and the
  re-evaluation recorded) exactly as restore apply does, and the request names the checkpoint, its manifest digest
  and the new decision. Nothing is packaged or sent. A missing or denied decision, another object's checkpoint or a
  malformed checkpoint ID fails its check (`policy_decision` carries the POL codes) and records nothing.
  Confirmations still have to come from a second admin. `T1` ("export a symbolic thread capsule") shares the export
  contract and runs the same handler.
- `POST /v1/continuity/commands/exports/{export_request_id}/package?namespace=` (phase 6) packages one of the
  caller's recorded export requests. The copy decision is re-evaluated again at packaging time (403 with POL codes
  if it no longer allows the copy), the stored checkpoint must still hash to the request's manifest digest and every
  artifact checksum must verify (409 otherwise), and the artifacts are copied unchanged into a new package whose
  export ID is the request ID (`export_package.py`), written under `AURORA_CONTINUITY_EXPORT_DIR` in a
  digest-named directory. The manifest names its `source_checkpoint_id` and reports integrity `verified`; it stays
  `unsigned`, and the receipt records `sent: false`: nothing leaves the server. The package (manifest, receipt and artifact bytes) is stored
  once per request in the command store, which is the record of truth; the files on disk are written from it through
  a staging directory. If writing them fails (503), the next `POST` rebuilds them from the store; once they verify,
  a repeat is 409. `GET` on the same path returns the stored package receipt. Other tenants get 404.
- `POST /v1/continuity/commands/checkpoint-requests/{checkpoint_request_id}/capture?namespace=` (phase 7) captures
  the checkpoint one of the caller's `LOCKMEM` requests asked for (`checkpoint_capture.py`). It takes a
  read-consistent checkpoint of the object now and accepts it only if the object's assets (ID, revision,
  disposition) are exactly the ones the request listed; if any asset was added or changed since, the request
  describes a state that no longer exists and the call is 409 with nothing written (record a new `LOCKMEM` request
  instead). The ledger position may move because of other objects' events, so the receipt records both positions.
  The checkpoint lands in the ordinary checkpoint directory, so it can be staged, restored or exported like any
  other. As with packaging, the capture (receipt, manifest and artifact bytes) is stored once per request and is the
  record of truth: a failed write (503) or damaged files are rebuilt from it on the next `POST`, and once the files
  verify a repeat is 409. `GET` on the same path returns the stored capture receipt. Other tenants get 404.
- Every receipt the route returns is stored (`command_store.py`, append-only SQLite at
  `AURORA_CONTINUITY_COMMAND_DB`, default in memory). `GET /v1/continuity/commands/receipts/{request_id}?namespace=`
  returns it unchanged to the admin and namespace that made the request; anyone else gets 404.
- `RESTOREMAP` (phase 8, `restoremap.py`) is the first gated (mutating) command. Gated commands run only through a
  `GatedHandler` in the contract registry: `plan` on a dry run (read-only views, no effects allowed, `CON-G004`
  otherwise) and `apply` only when the request is not a dry run and carries `approval_ref`; any failed check from
  either half refuses the receipt with `CMD-E007`. For `RESTOREMAP`, `target` is a stored checkpoint ID. A dry run
  (the default) stages it and returns `plan_sha256` and the report counts. A real run repeats that digest as
  `change_set` and names the caller's stored `copy` decision as `approval_ref`; it stages again and refuses if the
  plan changed, re-evaluates the decision now (403 problem codes are reported as a failed `policy_decision`
  check), requires the decision to be for the checkpoint's current manifest, and only then applies the plan
  (additions only, journalled). The result names the `restore_id`; rollback is
  `POST /v1/continuity/restores/{restore_id}/rollback` until the baseline is accepted.
- Every other head answers honestly through its contract: `CMD-E001` unsupported, `CMD-E003` missing or
  wrongly typed input,
  `CMD-E002` missing permission, `CMD-E004` a gated command run for real without `approval_ref`, or `CMD-E005`
  when a contract has no handler. `RESTOREMAP` is the only gated command with a handler; `TAGPATCH`,
  `THREADSYNC`, `SYNCANCHORS`, `RESETCORE` and `BUP` still run nothing.
- Only admins may call it, because ledger checks report counts across tenants.

Still to do: signing and delivering export packages, and handlers for the other gated commands once their effects\nare defined.

## Symbolic presentation profile (issue #1372, phase 1)

`presentation.py` validates presentation objects (schema
`schemas/continuity/continuity_presentation_profile.v0.1.schema.json`): persona display, glyphs, seals, workflow
roles and ritual command aliases. Each object references a canonical or interpretive record and never carries
authority (`grants`, `permissions`, `overrides` are refused). Named roles declare one of `human`, `software`,
`fictional`, `simulated_role`, `presentation_only` or `unknown`, and non-human kinds cannot be promoted into L1
registries. A seal that claims verification needs signature evidence with a real signature algorithm, since a
digest is not a signature. A glyph cannot claim measurement. Execution, persistence, measurement and authority
claims need an evidence reference. Symbolic state words (aligned, sealed, restored, awake, synchronized,
resonance, vector, threadbinding) must map to a machine state with evidence or be marked `narrative_only`.
Ritual aliases name a real command catalog head (#1373 contracts decide what it may do). `strip_presentation`
removes the layer and keeps every other field.
