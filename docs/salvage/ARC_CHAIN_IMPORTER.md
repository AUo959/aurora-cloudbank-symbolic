# ARC chain importer

**Module:** `tools/salvage/arc_chain.py` · **Tests:** `tests/test_salvage_arc_chain.py` · **Status:** implemented
(restored 2026-12-12)

ARC (Aurora Recall Chain) exports (`ARC_CHAIN_EXPORT_SCHEMA_v1.0`) are thread-continuity records from the 2025
Aurora sessions. Each holds:

- an ordered `arc_chain` of events (`INIT_ARC`, `UPLOAD_ARC`, `ETHICS_ARC`, ...), each with an `anchor_pair`,
  `propagate_to` targets and a `driftlog_delta`
- a `closure` seal (`CLOSURE_ARC`)
- a `signature`
- a `validation` block with checksums

## What it does

| Function | Behavior |
| --- | --- |
| `load_arc_export` / `parse_arc_export` | Validates the schema, `thread_id`, `validation_passed` (can be relaxed) and the required event fields. Keeps every event in order. |
| Checksum | Recomputes SHA-256 over canonical JSON of `arc_chain`. A full digest that differs is rejected; a truncated or absent digest is reported as `unverifiable`. |
| Redaction | Masks e-mail addresses, home-folder paths and key-like tokens in event and closure text. |
| `summarize` | Event-type counts, participants, propagation targets, timeline, drift (net, max, attention at abs ≥ 1.0), anchor continuity breaks and anomaly codes. |
| `to_archaeology_input` | Emits a corpus archaeology input envelope (schema 0.1.0), so ARC history feeds `tools/salvage/corpus_archaeology.py`. |

```bash
python -m tools.salvage.arc_chain analyze export.json --json
python -m tools.salvage.arc_chain to-archaeology exports/*.json --corpus-id arc-2025 --out corpus.json
python tools/salvage/corpus_archaeology.py corpus.json --output report.json
```

## History

There were eight unmerged 2025 Codex attempts, best-of-4 variants of two tasks:

- Enhancer: PRs #153–#156
- Importer: PRs #160–#163

Nobody picked a variant, and all eight were closed in the 2025-09-24 bulk closure. The variants also disagreed on
location (`src/core`, `src/coordination`, `src/aurora/core`, `src/aurora/utils`, `tools/symbolic`).

The importer variants returned a dict keyed by arc type, which silently dropped repeated types. This module fixes
that and merges the best parts of the variants:

- schema checks (#162)
- PII redaction and metadata carry-over (#161)
- drift and timeline analytics (#153, #155)

The lost-intent inventory (ORIONCORE `reports/analysis/lost_intent_full_inventory__2026-12-12.md`, cluster C12)
tracks it.

No real ARC export is committed. The test fixture is synthetic, with placeholder actors. A disk search on
2026-12-12 found the format mentioned only in passing in 2025 chat history, with no export files.
