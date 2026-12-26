# Aurora — Architecture Quickmap

## What this is

Aurora CloudBank Symbolic is Aurora's runtime and checked-in canon-mirror repository, plus the services that support ethics-governed simulation, symbolic memory, QGIA signal intake, and auditable operations. CanonRec is the authority repository; the Aurora root workspace propagates selected CanonRec and L1-ledger payloads into CloudBank and verifies the combined integration surface. The repository has one ontological layer model—L1 station operations, L2 simulation/research environments, and L3 conceptual frameworks—and a separate three-step Triplex consent protocol. Treat those two uses of “layer” as distinct.

## Authority flow

```text
CanonRec authority
  -> Aurora root propagation and integration gates
    -> CloudBank runtime mirrors
```

CloudBank can boot without a CanonRec checkout because the runtime mirrors are
versioned here. Authoritative canon review and the full L1 integration suite do
require CanonRec. The exact source revision and mirror hash are recorded in
[`docs/CANON_PROVENANCE.md`](./docs/CANON_PROVENANCE.md).

## Layer architecture → code map

| Reality layer | Role | Primary code and authority |
| --- | --- | --- |
| **L1 — Physical/Operational** | Orion Station crew, Aurora Core, five relay agents, HALO continuity system-entity, and station operations | `src/aurora/`, `src/aurora_orchestrator/`, `src/entities/`, `src/agents/`, `src/bridges/`, `config/mesh/` |
| **L2 — Simulation/Research** | GUMAS and other computational experiments, scenarios, and forecast environments operated from L1 | `modules/gumas/`, `modules/quantum_simulator/`, `src/aurora_fusion/`, `simulation/` |
| **L3 — Framework/Conceptual** | Axiomera, Caelion, Sentari, Velatrix, Glyphon, and Harmion; abstract ethics, provenance, drift, and symbolic rules | `modules/ethics_field/`, `modules/symbolic_core/`, `threadcore_registry.json` |
| **Cross-cutting runtime** | API composition, middleware, monitoring, observability, persistence, and shared utilities | `api/aurora_api.py`, `src/middleware/`, `src/monitoring/`, `src/observability/`, `src/core/`, `modules/aumemmanager/` |

The authoritative definitions are in [`docs/architecture/LAYER_ARCHITECTURE.md`](./docs/architecture/LAYER_ARCHITECTURE.md). HALO is an L1 continuity system-entity whose living interface performs drift verification; it is not a sixth communication relay.

## Runtime flow

```text
HTTP / WebSocket / CLI request
            │
            ▼
api/aurora_api.py                       FastAPI composition root
            │
            ▼
src/middleware/                         security, request bounds, identity, PII controls
            │
            ▼
api routes + modules/*/api.py           request validation and capability routing
            │
            ▼
modules/* + src/* services              simulation, memory, ethics, relays, observability
            │
            ▼
audited response / persisted artifact   DLP tags, hashes, logs, or simulation state as implemented
```

`api/aurora_api.py` is the canonical application entry point. Router ownership and live topology are documented in `docs/architecture/RUNTIME_TOPOLOGY_AND_L3_AUTHORITY.md`; do not infer live route ownership from historical diagrams alone.

## Triplex Handshake (consent flow)

Triplex is a functional verification protocol, not another reality map:

1. **Glyph arbitration:** L3 frameworks validate ethics, provenance, and symbolic constraints.
2. **Verifier step:** L1-resident relay agents perform their Triplex “Layer 2” middleware roles; HALO performs continuity/drift verification as a distinct system-entity.
3. **Human consent:** authorized L1 crew provides final approval.

Calling the relays “L2 agents” confuses their protocol role with residency. They live in L1 and monitor or affect L2.

## QGIA → simulation tasking

QGIA supplies real-world analytical signals. L1 crew and relay systems interpret those signals and decide what to run; L2 does not self-task. See [`docs/architecture/QGIA_SIM_BRIDGE.md`](./docs/architecture/QGIA_SIM_BRIDGE.md) for the governing rationale.

## Similarly named paths

These examples orient readers; they are not a complete inventory or proof of live use.

[`deploy/aurora-home/`](./deploy/aurora-home/README.md) describes Aurora's Vercel home and contains a Dockerfile, stage/start scripts and Vercel configuration.

[`deployment/`](./deployment/) contains config, demo, launchd, monitoring, scripts and status assets. Check their consumers before changes.

[`ops/`](./ops/) contains review notes, task records and the [work queue](./ops/work_queue/README.md), which documents `queue.json` and `gate_registry.json` as canonical sources.

[`operations/`](./operations/) contains directories including `command_center/` and `symbolic_mesh/`; the latter contains `anchor_config.json` and `security_notes.md`.

Before moving or retiring paths, identify maintainers and map references, automation, runtime and deployment consumers; revalidate and plan rollback. Similar names alone do not establish aliases.

## Where to go next

- Canonical layer and Triplex definitions → [`docs/architecture/LAYER_ARCHITECTURE.md`](./docs/architecture/LAYER_ARCHITECTURE.md)
- QGIA signal-to-simulation rationale → [`docs/architecture/QGIA_SIM_BRIDGE.md`](./docs/architecture/QGIA_SIM_BRIDGE.md)
- Historical wiring snapshot (read its authority warning) → [`docs/architecture/SYSTEM_ARCHITECTURE_DIAGRAM.md`](./docs/architecture/SYSTEM_ARCHITECTURE_DIAGRAM.md)
- Current runtime ownership → `docs/architecture/RUNTIME_TOPOLOGY_AND_L3_AUTHORITY.md`
- Ethics enforcement → `modules/ethics_field/`, `modules/gumas/`, `QGIA_Integration/04_GUMAS_AuditSchema.md`
- Symbolic memory → `modules/aumemmanager/`, `modules/symbolic_core/`
- `src/` orientation and polyglot boundary → [`src/README.md`](./src/README.md)
- Canon authority map → [`CANON_INDEX.md`](./CANON_INDEX.md)
- Cross-repository source revision and mirror hashes → [`docs/CANON_PROVENANCE.md`](./docs/CANON_PROVENANCE.md)
