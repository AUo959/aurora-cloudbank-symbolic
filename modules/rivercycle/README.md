# RiverCycle (Phase 1, passive)

Read-only diagnostics over an L1 run export (issue #1467). Phase 1 is diagnostic-only.

```python
from modules.rivercycle import observe_run_export

frame = observe_run_export(runtime.export_state(), window_ticks=4)
frame.to_dict()   # validates against schemas/rivercycle/rivercycle_telemetry.v1.schema.json
```

`modules/rivercycle/harness.py` compares seeded runs with RiverCycle on and off.

Spec: `docs/specs/RIVERCYCLE__SPEC__PHASE1_PASSIVE_DIAGNOSTICS__v1.0__2026-12-22.md`.
