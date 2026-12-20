# Entity and anchor reconciliation report (issue #1370, phase 1)

Snapshot of `bin/reconcile_continuity_entities.py`, re-run 2026-12-20 after the classification items below were
resolved from canon. Full machine-readable output: `entity_reconciliation_report__2026-12-20.json` in this folder.
The run was read-only: every source file had the same SHA-256 before and after (`sources_unchanged: true`).

This report is a mapping, not canon. It promotes nothing, mints no `entity_id`, and changes no registry.
CanonRec stays the identity authority for L1 characters; the CloudBank overlays it reads say so themselves.

## Surfaces read

| Surface | Path | Records |
| --- | --- | --- |
| `orion_staff_registry` | `ORION_STATION_CANONICAL_STAFF_REGISTRY.json` | 49 (48 entries + 1 unresolved slot) |
| `l1_character_identity` | `config/l1_character_identity_registry.json` | 2 (+1 quarantined reference) |
| `l1_terminal_registry` | `config/mesh/terminals/l1_terminal_registry.v1.json` | 54 (+1 terminal with no entity) |
| `legacy_staff_registry` | `staff_registry.json` | 3 |
| `nexus_anchor_registry` | `.nexus/anchors/registry.json` | 0 (2 anchors with no entity) |

Not read in phase 1, with the reason recorded in the JSON (`skipped_surfaces`): the QGIA agent snapshot
(10 of 551 runtime-generated records), the L1 embodiment registry (facilities, not entities), the prose roster,
and `CANON_INDEX.md` (an index of authorities).

## Totals

108 records in 104 clusters. Records join only on a CanonRec entity key or a shared staff identifier, so only
Tobias Qin (ENG_010 to SIM_002 history) and Elena Sorensen (ETH_003) join across three surfaces today.
45 more pairs share a display name across the staff and terminal registries; those are **candidate links**
for review, not joins, because a name cannot establish identity.

## Findings

| Code | Count | What it is |
| --- | --- | --- |
| `missing_identifier` | 6 | Staff entries with no ID or CanonRec key: Varya Lin, Dr. Amira Sato, Julian Markov, Leena Porter, Jiro Tanaka, Dr. Ren Feldman (all `LEGACY_SEED`). The terminal registry carries CanonRec keys for all six, pending link confirmation. |
| `missing_provenance` | 3 | The three `staff_registry.json` entries (GitHub Copilot, Aurora System Coordinator, Dev Team Lead) cite no source. |
| `orphaned_anchor` | 3 | `l1_unresolved_human_slot_terminal`, and the Nexus anchors `NEXUS-BOOTSTRAP-2025` and `T1-NEXUS-INIT-20250925`. |
| `unresolved_slot` | 1 | `UNRESOLVED_HUMAN_001` (36 declared, 35 reconstructed). Issue #1454 tracks this as a likely off-by-one. |
| `quarantined_reference` | 1 | "Prof. Karl Sorensen": must not be instantiated; possible referent ORION.ENTITY.0010. |

No duplicate IDs, no conflicting CanonRec keys and no conflicting aliases were found.

## Proposed migration actions (not applied)

| Action | Clusters | Meaning |
| --- | --- | --- |
| `mint_entity_id_and_link_sources` | 54 | Has a CanonRec key and no conflict: a later reviewed migration may mint a #1368 object and link these sources. |
| `confirm_name_link` | 45 | No CanonRec key; a display name matches a keyed cluster. A reviewer confirms or rejects the link. |
| `resolve_canonical_ref` | 4 | No key and no name match. |
| `resolve_slot_against_canonrec` | 1 | The unresolved human slot. |

## Classification items resolved from canon (2026-12-20)

These were listed as owner rulings in the first snapshot. Each has a source that settles it, so none needs one.

| Item | Resolution | Source |
| --- | --- | --- |
| Nature of L1 crew | `human`. `entity_nature` records what the source states, and the sources state human. Whether a record is in-world is carried by its layer (L1 is Orion Station reality), not by its nature. `fictional` is for records a source itself labels fictional. | Staff and identity registries; `docs/architecture/LAYER_ARCHITECTURE.md` |
| Nature of L3 frameworks | `software`. The source register describes each one as an engine or system (Axiomera: "Moral reasoning engine and ethical arbitration system"). | `simulation/CODEX_PHASE6_TECHNICAL_REGISTER.json` |
| Layer of Aurora | `all_layers`. The terminal row now states `canon_layer: ALL` with `l1_station_layer: L1` (the L1 seat). The old L2 came from the 2026-02 entity registry row that canon supersedes. | CanonRec `canon/AURORA.md` (ORION.ENTITY.0048, `layer: ALL`) |
| Layer of HALO | `L1`. The staff mirror's `L2_HALO` ID and LAYER_2 role are legacy naming. The `layer_signals_conflict` finding is cleared for HALO by the canon statement, which the record cites as evidence. | CanonRec `canon/AURORA.md` ("Relay agents and HALO live at L1") |
| Unresolved human slot | Remains unresolved by design: canon records 35 reconstructable humans and one declared slot. A tool cannot fill it without inventing a person. | CanonRec `canon/L1/station/staging_2026-04/ORION__CANON__L1_ENTITY_REGISTRY__v2.0__2026-04-08.md` |
