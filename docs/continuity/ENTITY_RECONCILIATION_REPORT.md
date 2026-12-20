# Entity and anchor reconciliation report (issue #1370, phase 1)

Snapshot of `bin/reconcile_continuity_entities.py`, re-run 2026-12-20 after the classification items below were
resolved from canon and after CloudBank #1830 (CanonRec keys on staff rows) and #1835 (relay retag, retired slot). Full machine-readable output: `entity_reconciliation_report__2026-12-20.json` in this folder.
The run was read-only: every source file had the same SHA-256 before and after (`sources_unchanged: true`).

This report is a mapping, not canon. It promotes nothing, mints no `entity_id`, and changes no registry.
CanonRec stays the identity authority for L1 characters; the CloudBank overlays it reads say so themselves.

## Surfaces read

| Surface | Path | Records |
| --- | --- | --- |
| `orion_staff_registry` | `ORION_STATION_CANONICAL_STAFF_REGISTRY.json` | 55 |
| `l1_character_identity` | `config/l1_character_identity_registry.json` | 2 (+1 quarantined reference) |
| `l1_terminal_registry` | `config/mesh/terminals/l1_terminal_registry.v1.json` | 55 |
| `legacy_staff_registry` | `staff_registry.json` | 3 |
| `nexus_anchor_registry` | `.nexus/anchors/registry.json` | 0 (2 anchors with no entity) |

Not read in phase 1, with the reason recorded in the JSON (`skipped_surfaces`): the QGIA agent snapshot
(10 of 551 runtime-generated records), the L1 embodiment registry (facilities, not entities), the prose roster,
and `CANON_INDEX.md` (an index of authorities).

## Totals

115 records in 70 clusters. Records join only on a CanonRec entity key or a shared staff identifier. Since staff
rows now carry `canon_entity_id`, 41 clusters join the staff and terminal registries on a key, and Tobias Qin
(ORION.ENTITY.0039) and Elena Sorensen (ORION.ENTITY.0010) join across three surfaces. 12 more pairs share only a
display name; those are **candidate links** for review, not joins, because a name cannot establish identity.

## Findings

| Code | Count | What it is |
| --- | --- | --- |
| `missing_provenance` | 3 | The three `staff_registry.json` entries (GitHub Copilot, Aurora System Coordinator, Dev Team Lead) cite no source. |
| `orphaned_anchor` | 2 | The Nexus anchors `NEXUS-BOOTSTRAP-2025` and `T1-NEXUS-INIT-20250925`. |
| `quarantined_reference` | 1 | "Prof. Karl Sorensen": must not be instantiated; possible referent ORION.ENTITY.0010. |

No duplicate IDs, no conflicting CanonRec keys, no conflicting aliases and no layer-signal conflicts were found.
The earlier `missing_identifier` (6) and `unresolved_slot` (1) findings were cleared by #1830 and #1835.

## Proposed migration actions (not applied)

| Action | Clusters | Meaning |
| --- | --- | --- |
| `mint_entity_id_and_link_sources` | 55 | Has a CanonRec key and no conflict: a later reviewed migration may mint a #1368 object and link these sources. |
| `confirm_name_link` | 12 | No CanonRec key; a display name matches a keyed cluster. A reviewer confirms or rejects the link. |
| `resolve_canonical_ref` | 3 | No key and no name match (the three `staff_registry.json` placeholders). |

## Classification items resolved from canon (2026-12-20)

These were listed as owner rulings in the first snapshot. Each has a source that settles it, so none needs one.

| Item | Resolution | Source |
| --- | --- | --- |
| Nature of L1 crew | `human`. `entity_nature` records what the source states, and the sources state human. Whether a record is in-world is carried by its layer (L1 is Orion Station reality), not by its nature. `fictional` is for records a source itself labels fictional. | Staff and identity registries; `docs/architecture/LAYER_ARCHITECTURE.md` |
| Nature of L3 frameworks | `software`. The source register describes each one as an engine or system (Axiomera: "Moral reasoning engine and ethical arbitration system"). | `simulation/CODEX_PHASE6_TECHNICAL_REGISTER.json` |
| Layer of Aurora | `all_layers`. The terminal row now states `canon_layer: ALL` with `l1_station_layer: L1` (the L1 seat). The old L2 came from the 2026-02 entity registry row that canon supersedes. | CanonRec `canon/AURORA.md` (ORION.ENTITY.0048, `layer: ALL`) |
| Layer of HALO | `L1`. The staff mirror's `L2_HALO` ID and LAYER_2 role are legacy naming. The `layer_signals_conflict` finding is cleared by the canon statement, which the record cites as evidence. | CanonRec `canon/AURORA.md` ("Relay agents and HALO live at L1") |
| Layer of the five relay agents | `L1`. Their `L2_` IDs are kept because code reads them (#1835); the canon statement settles the layer and is cited on each record. | CanonRec `canon/L1/station/RELAY_AGENTS.md` |
| Unresolved human slot | Retired: the 36th slot was a false declaration (#1454, closed by #1835). | CloudBank #1835 |
