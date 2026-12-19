# Entity and anchor reconciliation report (issue #1370, phase 1)

Snapshot of `bin/reconcile_continuity_entities.py` run on `main` at `27d3b51`, 2026-12-19.
Full machine-readable output: `entity_reconciliation_report__2026-12-19.json` in this folder.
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
| `layer_signals_conflict` | 1 | HALO in the staff registry: ID `L2_HALO` and `triplex_role` LAYER_2, but `entity_type` L1_CONTINUITY_SYSTEM_ENTITY. Its layer stays `unknown` here; the terminal registry states L1. |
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

## Classification choices that need an owner ruling

- **Nature of L1 crew.** Sources say `human`; the record keeps that as the in-world nature. Whether in-world crew
  should instead read `fictional` (the issue keeps both values) is a canon call, not a tool default.
- **Nature of L3 frameworks.** Sources call them frameworks, not software or people; they stay `unknown`.
- **Layer of Aurora.** The terminal registry states L2 for Aurora's terminal; Aurora spans all layers. The tool
  records the source's statement and does not decide.
