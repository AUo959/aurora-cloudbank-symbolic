# Continuity package compatibility and gap report

Issue #1374, phase 1 deliverable. Measured on `main` at `f55dbc05` (2026-12-13). Policy reference: ORIONCORE
`docs/AURORA_CONTINUITY_PACKAGE_POLICY_v1.md` (proposed; CloudBank implementation issue #1380).

This phase is read-only. It adds a versioned manifest schema, a validator, a validation receipt and a
validation-only CLI. Nothing here restores, merges or mutates state.

## What phase 1 adds

| Item | Location |
| --- | --- |
| Manifest schema `aurora.continuity_package/0.1` | `schemas/continuity/continuity_package_manifest.v0.1.schema.json` |
| Validator, receipts, format mappings | `src/collab/continuity/package.py` |
| Read-only CLI (exit 0 pass, 1 findings, 2 unreadable) | `bin/validate_continuity_package.py` |
| Tests | `tests/test_continuity_package.py` |

Finding codes: `PKG-S*` schema, `PKG-I*` identifiers and duplicates, `PKG-C*` checksums and files,
`PKG-V*` provenance, `PKG-R*` references and restore order, `PKG-P*` policy (classification, status
evidence, digest-as-signature, executable content, plaintext secrets).

## Existing formats and how they map

| Format | Producer | Integrity today | Maps to manifest as |
| --- | --- | --- | --- |
| `MultiRepoCapsule` v1.0 / v2.0 | `src/collab/capsule_schema.py` | `signature` = unkeyed SHA-256 over `capsule_id`, `anchor_seed`, `ethics_protocol`, `created_at` only | artifact role `capsule`; `artifact_from_capsule()` records the canonical-JSON SHA-256 |
| `MultiRepoCapsule` v2.1 | same, with the optional `continuity` block (#1368, PR #1802) | as above; block carries refs and counts only | same; `object_id` in the block matches the manifest `object_id` |
| Capsule export payload | `bin/export_capsule.py`, `POST /collab/context/export` | DLP manifest id, `signed: true` flag | artifact role `capsule` (the wrapper is hashed whole) |
| Sealed snapshot v0.1 | `tools/snapshot/snapshot.py` | `state_hash` and `manifest.checksum` (canonical-JSON SHA-256) | artifact role `snapshot` via `artifact_from_snapshot()` |
| Universal Thread Beacon 0.1.0 | `schemas/continuity/universal_thread_beacon.schema.json` | refs only (`integrity_ref`, `policy_ref`) | entry point *over* a package: its refs can name this manifest |
| Continuity asset events | `InsightLedger` source `continuity_asset_registry` (#1368) | HMAC-signed hash chain | artifact role `asset_ledger_extract` (export not built yet) |

## Gaps found

| # | Gap | Evidence | Status |
| --- | --- | --- | --- |
| G1 | Snapshot sealing crashed: `datetime.now(datetime.UTC)` on the `datetime` class raises `AttributeError` | 8 of 11 tests in `tools/snapshot/tests` failed; that folder is outside `pytest` `testpaths`, so CI never ran them | Fixed in this PR (`timezone.utc`); a mapping test in `tests/` now seals a snapshot |
| G2 | Capsule "signature" is a digest, and covers 4 fields | `MultiRepoCapsule.compute_signature()`; export responses set `signed=True` | Open. The manifest treats it as a digest (`PKG-P007` rejects digest-as-signature). A keyed signature needs a key-management decision |
| G3 | Capsule import continues when the signature check fails | `src/collab/api_routes.py` import route records `signature_check` but does not reject | Open; belongs to the staged-restore phase |
| G4 | Collab routes depended on `require_auth`, a placeholder decorator factory that authenticated nothing | `src/collab/api_routes.py` | Fixed: the routes use the same JWT dependency as the continuity routes (#1802), and the placeholder is removed |
| G5 | No inclusion state, restore order, dependency, or provenance fields in any existing format | formats above | Addressed by the manifest |
| G6 | Snapshot CLI log lines are not f-strings (`"Snapshot not found: {snapshot_path}"`) | `tools/snapshot/cli.py` | Open, cosmetic |
| G7 | No read-consistent checkpoint, staged restore, reconciliation report, approval gate, manifest diff, rollback, or failure atomicity | none of the producers implement them | Later phases |

## Remaining phases

1. Checkpoint creation that returns a stable checkpoint ID and an evidence receipt (read-consistent; no claim that it freezes model memory).
2. Staged restore into an isolated area with a reconciliation report (additions, conflicts, superseded records, unresolved references) before any mutation.
3. Mutating restore or merge behind explicit approval, emitting an audit receipt and a manifest diff; failed restores leave prior state intact.
4. Rollback available until an explicitly accepted baseline supersedes it.
5. Authenticated API over the above, following the continuity router's JWT, CSRF, rate-limit and tenant rules.
