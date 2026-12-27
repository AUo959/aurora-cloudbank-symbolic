# Aurora operational awareness intake

AWARE-002 companion to [ORIONCORE #416](https://github.com/AUo959/Aurora_ORIONCORE_Directory_Main/pull/416).
This is an observe-only intake, not a new runtime authority, source publisher,
canon library, or deployment. The journal and conversational context receive the
same three-layer operational awareness projection alongside existing historical
readings and platform measurements.

## Binding and transport

Default: all eight operational channels are explicitly **unbound**. Only an
authorized operator can configure `AURORA_OPERATIONAL_OBSERVATIONS_DIR` to a
dedicated, access-controlled, read-only mount of approved publisher projections.
No model-selectable paths or network fetching. A publisher is responsible for
atomic publication, authenticated provenance, correct source revision, scoped
access, and stable receipt IDs and sequences. The local reader validates shape,
scope, source timestamps, allowed numeric fields and the content digest;
it does not authenticate a producer merely because the digest matches, make trusted
decisions, or enforce monotonicity across restarts. Do not configure an
untrusted/shared writable directory or bind it to arbitrary runtime output.

The operator-owned `bindings.json` maps the fixed channel names to permitted
scope IDs. For example (illustrative only; no current run or framework claimed):

```json
{
  "L1.station_runtime": "selected-run",
  "L2.observatory_registry": "selected-registry",
  "L3.axiomera": "selected-policy-scope"
}
```

Each bound source has exactly one file, e.g. `L3.axiomera.json`. Expected schema:
`schema` (aurora.operational_observation.v1), `layer`, `channel`, `scope_id`
(must match configured binding), `source_revision` (40 or 64 lowercase hex),
`receipt_id` (64 lowercase hex SHA-256), `sequence` (nonnegative integer),
`observed_at` and `published_at` (timezone-aware ISO timestamps), `lifecycle`
(active/idle/paused/completed/unavailable), `coverage`
(reported_complete/partial/unmeasured) and `measurements` (channel-specific
allowlisted nonnegative integer fields). L1/L2 may also supply `modeled_tick`.
The receipt ID is SHA-256 of UTF-8 JSON with sorted keys, compact separators,
and default ASCII escaping, excluding only `receipt_id` and `published_at`.
The observed timestamp, source revision, scope, sequence, lifecycle, coverage,
measurements and optional modeled tick are bound. Publication time is checked
separately; it is not source freshness. Integrity mismatches are invalid receipts,
not zero readings, and cannot clear prior L3 findings. Existing data outside this shape is not copied. Source scope ID is a short
identifier, not a path or free-text instruction.

All six L3 frameworks have individual channels:
Axiomera, Caelion, Sentari, Velatrix, Glyphon, Harmion. See the
`CHANNELS` table in the reader for the actual allowed fields.
Reported-complete requires all fields for that channel; this refers only to
the declared projection, never complete ethical coverage or authorization.
An unmeasured or unavailable source may not supply counters. Missing, stale,
invalid, partial and unavailable readings are explicit. Freshness budget is
120 seconds, subject to review before a live installation. A recent receipt
read or publication does not rejuvenate its source observation. Paused or
idle sources may report a fresh heartbeat without advancing; L2's experiment
evidence age is not a registry heartbeat. Positive L3 findings raise scoped
attention; loss or partial coverage cannot clear a prior finding. Zero counts
cannot establish ethical clearance. All notices are evidence, never actions.

The reader restricts input to bounded regular files, rejects symlink files,
duplicate keys, extra fields, wrong layer/scope and future timestamps. It
does not alter any receipt, launch a publisher, advance a clock, perform an
ethics check, or interact with a real crew member. Legacy L1 data is labeled
historical and no longer reported as a current station status by the awareness
reader; L2 bundled evidence is historical; existing local drift/ethics counts
are labeled local process only, not L3-wide verification.

## Producer work remaining

AWARE-003 binds `simulation/l1_instrumentation.py` to a specifically
authorized pre-existing run through its owner. AWARE-004 obtains a current
instance/evidence registry through the existing approved receipt-registration
path, not by re-running an experiment.

AWARE-005 must verify framework providers and build independent scoped
projections. Source inventory at CloudBank 1b5ecc4:

- `src/entities/framework_agents.py` has Axiomera and Caelion evaluation methods
  and state summaries; the singleton getters construct entities when absent.
  Do **not** call getters to manufacture availability. Existing summaries are
  cumulative, some fields are absent (e.g. unresolved scope), and framework
  IDs conflict with other historical records. Preserve names and report partial
  coverage until their real receipt source is bound, under the correct owner.
- `src/core/command_node/threadcore.js` lists all six glyphs but a configured
  glyph name or adapter initialized flag does not certify an independent
  evaluation or a current framework receipt.
- `modules/agents/README.md` explicitly describes the glyph mesh controller as
  not yet wired to production. Inventory candidate publisher functions and
  their actual call sites; no fabricated counters or activation from this PR.
- `docs/GEOMETRIC_ETHICS_ARCHITECTURE.md` defines the foundation, not evidence
  that every runtime connection is evaluated. Existing recovered containment
  protocols remain review-only; source receipts do not override refusals.

AWARE-006 is a separately approved binding/deployment verification against
actual daemon revision, source receipt ages, access boundaries, restart
recovery and cost. Until then, a deployed copy of this reader would correctly
say **unbound** for omitted sources. Do not use this PR as evidence that
operational awareness is complete.
