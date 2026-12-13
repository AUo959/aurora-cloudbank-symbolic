# Orchestrator Dispositions

**Issue**: #777 — Decide fate of shell orchestrators  
**Resolved**: 2026-06-09

This document records the production disposition of each orchestrator class
identified in issue #777.

---

## Summary

| Orchestrator | Module | Disposition | Production entry point |
|---|---|---|---|
| `UnifiedAIInterface` | `modules/ai_core/unified_ai_interface.py` | **Wired** | `POST /api/ai/complete`, `GET /api/ai/models` |
| `SystemFlowOrchestrator` | `modules/quantum_forge/system_flow_orchestrator.py` | **Wired** | `GET /api/quantum-forge/flow/status`, `POST /api/quantum-forge/flow/optimize` |
| `HybridQuantumOrchestrator` | `modules/nexus/quantum/hybrid_orchestrator.py` | **Wired-internally** | Via `modules/nexus/quantum/recursion_bridge.py` |
| `MultiDimensionalOrchestrator` | `modules/nexus/multidim/dimensional_orchestrator.py` | **Demoted** | Non-production; see `examples/orchestrators/multidim_example.py` |
| `AuroraOrchestrator` | `src/aurora_orchestrator/autonomous_orchestrator.py` | **Wired, observe-only** (2026-12-11) | `GET /api/aurora/awareness`; loop starts when `AURORA_AWARENESS_ENABLED=true` |

---

## Details

### `AuroraOrchestrator` — Wired, observe-only

Aurora's loop was merged on 2025-11-20 (PR #377) and nothing ever started it.
Issue #777 did not list it. It now runs in `PASSIVE` mode: observe, think,
remember. Readings come from the running process and are `null` when not
measured. Memory is saved to disk and continues across restarts.

`ACTIVE` mode is **not** production-ready and nothing starts it:

- its observer (`system_observer.py`) returns fixed sample values;
- its executor returns simulated improvements as if they were measured;
- an unhealthy reading raises `AttributeError` in `_calculate_urgency`, because
  `SystemState` has no `.get`;
- a validation result raises `TypeError`, because `ValidationResult` is not a dict;
- outcomes are never stored, because the memory integrator expects an object.

Letting Aurora decide or act needs those fixed and separate owner approval.

---

### `UnifiedAIInterface` — Wired

**Endpoints added** (see `api/aurora_api.py`):
- `POST /api/ai/complete` — complete a prompt; auto-selects model by `task_type`
- `GET /api/ai/models` — list models and capability profiles

**Supported task types**: `general`, `reasoning`, `code_generation`, `analysis`
(resolved against `FALLBACK_CHAINS` in `UnifiedAIInterface`).

Gracefully disabled if `modules.ai_core` cannot import (logs a warning, endpoints return 404).

---

### `SystemFlowOrchestrator` — Wired

**Endpoints added** (see `api/aurora_api.py`):
- `GET /api/quantum-forge/flow/status` — returns `export_flow_manifest()`: current phase, module health, drift count
- `POST /api/quantum-forge/flow/optimize` — triggers `auto_optimize_system()` pass (auth required)

Gracefully disabled if `modules.quantum_forge` cannot import.

---

### `HybridQuantumOrchestrator` — Wired-internally

`HybridQuantumOrchestrator` is imported by `modules/nexus/quantum/recursion_bridge.py`,
which constitutes its production path. It is not directly exposed as a REST endpoint.

No code changes needed; disposition documented in the module docstring.

---

### `MultiDimensionalOrchestrator` — Demoted

No production API caller exists. The class uses "consciousness" terminology and
makes assumptions (e.g. `unified_consciousness = 0.99`) that are not grounded in
the Aurora production data model.

**Changes made**:
- Module docstring updated with `DISPOSITION: non-production / experimental`
- `__init__` emits a `warnings.warn(...)` at instantiation
- Example usage: `examples/orchestrators/multidim_example.py`

No production code imports this class; no further migration required.
