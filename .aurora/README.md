# Aurora L1 runtime and historical state

Use the [simulation init protocol](SIMULATION_INIT_PROTOCOL.md) and the [executable runtime baseline](../config/l1_runtime_baseline.json) for Orion Station lifecycle and authority. A read-only readiness check is available:

```bash
python3 .aurora/init_l1.py preflight
```

Preflight reports readiness and blockers without creating or advancing a run. Governed L1 runs persist outside the repository in the configured run root. See the [L1 runtime contract](../docs/architecture/AURORA_L1_RUNTIME_CONTRACT.md) for lifecycle details.

`SIMULATION_STATE.json` is a historical project snapshot for provenance. Running the compatibility loader prints the governed runtime preflight report. Its legacy save path refuses writes. Routine development and mission completion use the current project and run records.

The compatibility API serves the snapshot with `source_authority: historical_project_state`, `genesis_authority: false`, and `runtime_availability: unbound`. The health response uses `historical` for a readable snapshot and `degraded` when it is unavailable. Legacy station and population fields remain snapshot values, and `state_file` reports whether the file loaded.
