# Continuity identity and asset registry

Issue #1368, phases 0 to 2. Built over the existing capsule and Insight Ledger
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

## Not yet built (phase 3)

- Additive capsule fields (`object_id`, `alias_ref`, `unresolved_asset_refs`, `unresolved_asset_counts`).
- Authenticated, rate-limited `/v1/continuity/*` routes.
- Duplicate-detection and alias-title-drift warnings.
