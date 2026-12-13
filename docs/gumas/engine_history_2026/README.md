# GUMAS engine history (February–May 2026)

**Status:** historical reference. These documents describe the GUMAS SIM 2.5 engine as it was in early 2026, before it landed in this repository. They do not describe the current runtime under `simulation/runtime/`, and nothing imports `crisis_escalation.py`.

Before this commit the files existed only in the owner's local workspace, under `Aurora_ORIONCORE_Directory_Main/GUMAS_SIM_2.5/SIM_ENGINE_OUTPUTS/`. They were found during the 2026-11-28 local-only sweep. The promotion receipts from the same folder went to CanonRec (`reports/l2_full_promotion_pass__2026-03-19/`), and the run outputs went to ORIONCORE (`archives/historical_simulation_outputs/run_seed42_turn201_20260320/`).

| File | Date | What it is |
|---|---|---|
| `COMPREHENSIVE_ENGINE_AUDIT.md` | 2026-02-16 | Audit of the 2.5 engine |
| `GUMAS_ENGINE_ARCHITECTURE_SUMMARY.md` | 2026-02-16 | Architecture summary |
| `DETERMINISTIC_EVENT_RECONSTRUCTION_SPEC.md` | 2026-03-08 | Spec for rebuilding state from the event ledger |
| `SEED_COMPARISON_REPORT.md` | 2026-03-17 | Seed 42 vs seed 99 at turn 153 |
| `crisis_escalation.py` | 2026-03-20 | Standalone crisis-escalation module of that period |
| `LESSONS_LEARNED__SIM_RUN_SEED42_T001_T122__2026-05-21.md` | 2026-05-21 | Lessons from the seed-42 run, turns 1–122 |

Files are byte-identical to the originals. Hashes are in [MANIFEST_SHA256.txt](MANIFEST_SHA256.txt). `.gitattributes` turns off line-ending normalization, and `.codacy.yml` excludes this directory so lint fixes don't break the hashes. A regex secrets/PII scan found 0 hits.
