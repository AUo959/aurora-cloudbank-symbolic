# Orion Named-Human Count Erratum

**Document ID:** `AURORA__CANON_ERRATA__ORION_NAMED_HUMAN_COUNT`  
**Version:** v1.0  
**Date:** 2026-08-08  
**Status:** Current-facing canon/data erratum  
**Related issues:** #1449, #1452, #1454, #1455

## Ruling

The current evidence-supported named-human roster contains **35 identified human
records**.

The inherited **36-human** declaration is a bookkeeping error propagated from
Phase 1. It is **not evidence of a missing named person** and must not be used to
create, infer, or reserve an `UNRESOLVED_HUMAN_001` identity.

This erratum does not determine Orion Station's total current human crew
complement. Aggregate complement is a separate institutional population concept
and remains governed by the typed population work in #1452/#1455.

## Forensic arithmetic

The provenance review recorded the following sequence:

- roster v1.1 baseline: 11 humans plus Aurora Core AI;
- Phase 1 added three humans: Elira Noor, Elena Sorensen, Helena Vu;
- Alex Thorne and Maya Shepard were updates to existing humans;
- Aurora was an AI update;
- correct Phase-1 human total: `11 + 3 = 14`;
- Phase-1 milestone prose recorded 15 while the loader parsed 14;
- subsequent phase milestone totals inherited the +1 offset;
- Phase 5 therefore reached 35 actual named humans while metadata said 36;
- Phase 6 propagated that incorrect cumulative value into the later entity
  declaration.

The discrepancy is therefore explained by lineage. No additional person is
required to make the arithmetic coherent.

## Runtime rule

For live L1 initialization:

```text
identified_human_records = 35
missing_named_human_claim = false
```

Do not:

- fabricate a 36th named person;
- interpret 35 named records as proof that Orion has only 35 humans aboard;
- interpret the historical `81` aggregate as 81 fully authored personas;
- collapse humans, Aurora Core, relays, HALO, or L3 frameworks into one census.

## Historical preservation

Historical phase documents may retain their original milestone prose for
provenance. Current-facing loaders and runtime contracts must treat the 36-human
value as superseded count metadata rather than silently rewriting historical
artifacts.

The machine-readable current-facing rule is
`config/l1_runtime_baseline.json`.

## Follow-up boundary

Issue #1454 may remain open for mechanical regeneration/cleanup of every legacy
manifest surface if desired. That cleanup is not required to make the live
runtime safe, because the INIT path now rejects the false missing-human claim
and routes current-facing population semantics through the typed baseline.

## Addendum — 2026-12-20 (#1454 closed)

The cleanup this erratum left to #1454 is done:

- `ORION_STATION_CANONICAL_STAFF_REGISTRY.json` no longer carries
  `UNRESOLVED_HUMAN_001`; `unresolved_entries` is empty and `unresolved_gap` is 0.
  The phase-6 declaration stays in `declared_counts` for provenance, marked
  `historical_superseded`.
- The matching unresolved human terminal (`l1.unresolved.term`) is gone from
  `config/mesh/terminals/l1_terminal_registry.v1.json`.
- `.aurora/ORION_STATION_CREW_MANIFEST.md` was regenerated from the corrected
  registry.
- `tests/test_staff_registry_counts.py` counts the typed records and fails when a
  declared count, or the runtime baseline, diverges from them.

The named-human count is now **42**, not 35. The 35 evidence-supported records
named above were joined on 2026-12-19 by the seven CanonRec L1 characters the
registry had omitted in error (ORION.ENTITY.0004, 0007, 0015, 0028, 0034, 0036,
0055; CloudBank PR #1830). No new person was created to fill the retired slot:
all 42 rows carry a CanonRec `canon_entity_id`. The runtime rule now reads:

```text
identified_human_records = 42
missing_named_human_claim = false
```

Update, 2026-12-27: the count is now **46**. CanonRec PR #46 added ORION.ENTITY.0056 to 0059 (three Human Resources staff
and Lt. Commander Elian Marr, who was in pre-arrival when last recorded).

The rest of this erratum stands: 36 remains a retired Phase-1 off-by-one, and the
named-record count still says nothing about the station's total crew complement.
