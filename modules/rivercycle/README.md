# RiverCycle (Phase 1, passive)

Read-only diagnostics over an L1 run export (issue #1467). Phase 1 is diagnostic-only.

```python
from modules.rivercycle import observe_run_export

frame = observe_run_export(runtime.export_state(), window_ticks=4)
frame.to_dict()  # validates against schemas/rivercycle/rivercycle_telemetry.v1.schema.json
```

`modules/rivercycle/harness.py` compares seeded runs with RiverCycle on and off.

Spec: `docs/specs/RIVERCYCLE__SPEC__PHASE1_PASSIVE_DIAGNOSTICS__v1.0__2026-12-22.md`.

## State and narrative projection (issue #1528)

```python
from modules.rivercycle import derive_state, project_for_narrative

state = derive_state(runtime.export_state(), previous_state)  # pure, changes nothing
projection = project_for_narrative(state)                     # Narrative River input
```

- Every flow, pressure, reservoir, sediment and feedback record cites the run-ledger entries it came from.
- Pressure says what a condition narrows. It never names a response or outcome.
- Reservoirs conserve flow: inflow equals released plus held.
- Sediment stays active until the export shows resolving evidence.
- Feedback returns are `observed` or `candidate`. `approved` needs a governance reference, and the Phase 1 state refuses it.
- `equivalence_view()` defines replay equivalence: it drops the run id and per-run uuid ledger ids.

Lineage report: `docs/architecture/RIVERCYCLE__REPORT__RIVERTHREAD_LINEAGE_RECONCILIATION__v1.0__2026-12-22.md`.
