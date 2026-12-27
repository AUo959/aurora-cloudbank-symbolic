# Legacy GameMode, EduSim and MLTM compatibility report (#1531, Phase 0)

- Issue: #1531 (participatory L2 experience adapter)
- Tool: `tools/salvage/legacy_experience_compat.py`
- Tests: `tests/test_legacy_experience_compat.py`

## What this is

The three JSON files in `config/examples/` are lineage inputs, not proof of a runtime. This report reads them and maps every declared feature and dependency to the current subsystem that carries it, if any. It never runs or imports anything a config names. A feature the map does not know reads `requires_review`. A loader that does not exist reads `orphaned` and is not recreated, as #1531's non-goals ask.

```bash
python tools/salvage/legacy_experience_compat.py            # JSON to stdout
python tools/salvage/legacy_experience_compat.py --output r.json   # new file only
```

## Result

### Aurora_GameMode_Module v1.0

Source `config/examples/Aurora_GameMode_Module_v1.0.json` (sha256 `27333b038751…`).

| Feature | Class | Current successor | Why |
| --- | --- | --- | --- |
| `adaptive_game_mode_selection` | orphaned | none | No experience profile selection exists. |
| `cascading_startup_questions` | orphaned | none | No current intake flow asks setup questions before a session. |
| `game_modes` | requires_review | none | Formats to scope one at a time; Phase 1 needs only one deterministic profile. |
| `level_2_simulation` | partial_successor | `simulation/runtime/gumas_unified/kernel.py` | GUMAS owns L2 causality today; no educational session layer sits on it. |
| `mltm_toggle_available` | orphaned | none | The MLTM runtime is absent; no current translation boundary exists. |
| `target_audience` | requires_review | none | An audience label, not a capability; becomes an experience-profile field once one exists. |

Dependencies: `aurora_gamemode_loader.py` (orphaned), `aurora_output_formatter.py` (orphaned), `aurora_mltm_runtime.py` (orphaned).

### Aurora_GameEngine_EduSim_v1.0 v1.0

Source `config/examples/Aurora_GameEngine_EduSim_v1.0.json` (sha256 `621c6b3bf7d1…`).

| Feature | Class | Current successor | Why |
| --- | --- | --- | --- |
| `adaptive_clue_system` | orphaned | none | No clue or hint mechanism exists; a hint must never alter GUMAS state. |
| `age_calibration` | requires_review | none | Presentation-only calibration; needs a contract that forbids changing underlying state. |
| `branching_narratives` | partial_successor | `modules/narrative_river/adapter.py` | Narrative River persists scene frames and deltas; branches must stay state-driven. |
| `dynamic_role_assignment` | partial_successor | `simulation/runtime/gumas_unified/distributed_scenario.py` | Organizational roles exist for simulated actors; participant-to-role assignment does not. |
| `era_navigation` | orphaned | none | No era or timeline navigation over simulation state exists. |
| `game_modes` | requires_review | none | Formats to scope one at a time; Phase 1 needs only one deterministic profile. |
| `mltm_aware` | orphaned | none | Depends on the absent MLTM runtime. |
| `supports_full_class_mode` | partial_successor | `simulation/runtime/gumas_unified/distributed_scenario.py` | Distributed scenarios model several participants with roles, but not a classroom session. |
| `supports_individual_mode` | orphaned | none | No single-participant experience session exists. |
| `translation_toggle` | orphaned | none | No translation boundary that preserves provenance exists. |

Dependencies: `aurora_game_engine_loader.py` (orphaned), `aurora_output_formatter.py` (orphaned), `aurora_gamemode_loader.py` (orphaned), `aurora_mltm_runtime.py` (orphaned).

### Aurora_MLTM_Module v1.1

Source `config/examples/Aurora_MLTM_Module_v1.1.json` (sha256 `fcd85af406f9…`).

| Feature | Class | Current successor | Why |
| --- | --- | --- | --- |
| `dual_language_output` | orphaned | none | Depends on the absent MLTM runtime. |
| `english_echo_filter` | requires_review | none | A filter on the old MLTM output; no current output of that shape was found. |
| `spoken_delivery_optimized` | partial_successor | `services/nemo_service/server.py` | The NeMo service offers TTS inference; no experience session drives it. |

Dependencies: `aurora_mltm_runtime.py` (orphaned), `aurora_output_formatter.py` (orphaned).

## What follows

No legacy loader exists. The partial successors are GUMAS (L2 causality), distributed scenarios (participants with roles) and Narrative River (state-driven scene branches), plus the NeMo TTS service for spoken output. Sessions, clues, era navigation and translation have no successor.

Phase 1 is one deterministic experience profile that sits downstream of GUMAS, as #1531 describes:

- a session;
- two roles with bounded information;
- one choice that persists into a second turn;
- a session receipt;
- no L1 or canon change.

Translation waits for a boundary that keeps provenance.

