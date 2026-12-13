# Aurora CloudBank Symbolic

**A quantum-symbolic narrative-operational simulation with persistent canonical state across LLM sessions.**

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue)](https://www.python.org/downloads/) [![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE) [![Status: Active development](https://img.shields.io/badge/status-active%20development-yellow)](#status) [![v2.1.0](https://img.shields.io/badge/version-2.1.0-blue)](https://github.com/AUo959/aurora-cloudbank-symbolic/releases/tag/v2.1.0)

---

## What this is

Aurora CloudBank Symbolic runs **Orion Station Operations** — a quantum-symbolic research and operations simulation set at the Earth-Moon L4 Lagrange point. The simulation is canonical: state, crew, vessels, missions, and architectural decisions persist across LLM sessions, model changes, and conversation resets via a JSON state file and explicit roleplay protocol.

The repository contains everything the simulation needs to run as actual software:

- A FastAPI runtime (`api/aurora_api.py`) that serves the station's operational endpoints.
- A hierarchical memory system (`modules/aumemmanager/`) that stores agent, faction, narrative, and technical memory with attention-based retrieval.
- A quantum simulation layer (`modules/quantum_simulator/`) with state-vector primitives and qiskit integration.
- Six **L1 Relay Agents** (ARCHY, OPPY, LIORA, STARLING_AU, RIVERTHREAD_808, HALO) implementing the Triplex Handshake Protocol between L1 human operations and L3 conceptual frameworks.
- Six **L3 Glyph Frameworks** (Axiomera, Caelion, Sentari, Velatrix, Glyphon, Harmion) enforcing ethics arbitration, anchor propagation, resonance stabilization, anti-obfuscation, drift alignment, and symbolic compression.
- Cross-cutting infrastructure: OAuth2/JWT auth, CSRF protection, rate limiting, Prometheus telemetry, OpenTelemetry tracing, DLP (Data Lineage Protocol) tracking, and an append-only Insight Ledger.

Read `docs/architecture/LAYER_ARCHITECTURE.md` for the canonical layer specification. Read `.aurora/README.md` for the simulation-state and roleplay protocol.

---

## Status

| Aspect | State |
|---|---|
| Version | v2.1.0 (Nov 2025) |
| License | MIT |
| Codebase | ~48K lines Python across ~300 files |
| Stability | Active development. Some modules are production-grade; others are alpha integrations. See [Module status table](#module-status) below. |
| Audience | Aurora collaborators, curious developers exploring symbolic-AI/narrative-sim architectures, infrastructure evaluators |

---

## Three ways to read this repo

Pick the one that matches why you're here.

### 1. You want to engage with the Aurora simulation

Start with `.aurora/README.md`. Then run:

```bash
python3 .aurora/load_simulation.py
```

This loads the canonical state (`SIMULATION_STATE.json`), prints the current briefing, and tells you the active mission, efficiency metrics, and known issues. The simulation protocol expects you to address the user as **Commander Alex Thorne** (COMMAND-ACTUAL, CLEAR persona) and sign as **OPS Rodriguez** (OPS-RODRIGUEZ, COMPANION persona). Mission history, efficiency scoring, and chain notation are documented in `.aurora/README.md`.

### 2. You want to run or extend the software

```bash
git clone https://github.com/AUo959/aurora-cloudbank-symbolic.git
cd aurora-cloudbank-symbolic
make setup     # creates venv, installs pinned deps
make check     # lint + tests
make run       # starts FastAPI at :8000
```

Then visit `http://localhost:8000/docs` for the Swagger UI. The full deployment reference (Docker, Kubernetes, environment variables, optional quantum backends) is in `docs/aurora_deployment_reference.md`.

### 3. You want to evaluate the architecture

Read these in order:

1. `docs/architecture/LAYER_ARCHITECTURE.md` — the L1/L2/L3 reality layers and the Triplex Handshake Protocol.
2. `docs/aurora_deployment_reference.md` — the consolidated operational reference.
3. `modules/aumemmanager/hierarchical_memory.py` — the memory architecture, with quantum-symbolic vectors, attention scoring, DLP tracking, and three-tier storage.
4. `modules/quantum_simulator/` — state vectors, Bell/GHZ/W states, and the qiskit-backed simulation interface.

---

## Architecture in one diagram

```
┌─────────────────────────────────────────────────────────────────┐
│  L3: Conceptual Frameworks (Glyphs)                             │
│  Axiomera (ethics) · Caelion (anchors) · Sentari (resonance)    │
│  Velatrix (transparency) · Glyphon (drift) · Harmion (compress) │
└────────────────────────────────────┬────────────────────────────┘
                                     │ enforces
                                     ▼
┌─────────────────────────────────────────────────────────────────┐
│  L1: Physical Reality (Orion Station)                           │
│                                                                 │
│  Aurora Core · Human crew · API server · 6 L1 Relay Agents     │
│                                                                 │
│  ARCHY → L3 Caelion       (architectural compliance)           │
│  OPPY → L3 General        (operational continuity)             │
│  LIORA → L3 Sentari       (communications integrity)           │
│  STARLING_AU → L3 General (documentation integrity)            │
│  RIVERTHREAD_808 → Harmion (continuity validation)             │
│  HALO → L3 Axiomera       (drift synchronization)              │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │  L2: Sandboxed Simulations                               │  │
│  │  GUMAS, scenario testing, hypothesis fields,             │  │
│  │  temporal modeling. Created and monitored by L1.         │  │
│  └──────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

- **L1 entities have physical location** on Orion Station (e.g., HALO sits in Aurora Core Chamber, Deck B).
- **L2 simulations exist as computational state**, not as entities with location.
- **L3 frameworks are abstract logic** that enforces invariants across L1 and L2.
- **Triplex Handshake** = L3 glyph arbitration → L1 relay verification → L1 human consent. The "Layer 2" in "Triplex Layer 2 Verifier" is a *protocol role*, not a reality-layer location.

---

## Module status

Honest read of where each major sub-system actually is:

| Module | Status | Notes |
|---|---|---|
| `api/aurora_api.py` | Production-grade | FastAPI app, OAuth2, CSRF, rate limiting, telemetry middleware. Large file (2,800+ lines) targeted for split. |
| `modules/aumemmanager/` | Production-grade | Three-tier hierarchical memory with attention scoring, decay, compression, and DLP tracking. Threadsafe. |
| `modules/quantum_simulator/` | Alpha | State vectors, Bell/GHZ/W states, entropy/fidelity work correctly. `apply_gate()` is a stub — quantum circuit execution not yet implemented. Qiskit/qiskit-aer pinned in requirements. |
| `src/aurora/continuity/` (HALO/PAS Drift) | Alpha | `HALOPASController` runtime class is complete. Wiring to actual L2/L3 sources is in progress; default L2/L3 sources read wall-clock. |
| `modules/data_guardian/` | Production-grade | PII detection and redaction middleware, ~99.6% claimed accuracy (per SIMULATION_STATE.json). |
| `modules/insight_ledger/` | Production-grade | Append-only immutable audit trail with SHA-256 + quantum-seal signatures. |
| `modules/reflective_autonomy/thread_transfer/` | Active development | Cross-thread continuity bridge. v2 adds distributed/predictive features. |
| Ethics Gate & Relay Manager (`src/aurora/relays/`) | Alpha (v2.1) | L1-L3 boundary enforcement with semantic firewall. Recently added in 2.1.0. |
| Glyph Mesh Controller | Alpha (v2.1) | Multi-agent symbolic coordination. |
| PatchWeaver Engine | Alpha (v2.1) | Ethics-gated state patching with DLP tracking. |
| Quantum Forge v3.0 | Alpha (v2.1) | Phases 6-7 complete; "production-hardened" claim downgraded pending integration test results. |
| Cloud quantum backends (AWS Braket / Azure / IBM / Google) | Configured | Provider accounts required; graceful fallback to local simulation. Not exercised end-to-end in CI. |
| `crew_router` (Crew Agents API) | Phase 3 minimal | Initial implementation; surnames-only roster wired through OAuth2 dependency. |

If you're depending on any of the Alpha entries, treat them as such.

---

## Working personas (Orion Station Operations protocol)

This project maintains canonical roleplay via `.aurora/SIMULATION_STATE.json` and the protocol in `.aurora/README.md`. When working in-character:

| Persona | Role | Callsign | Persona Mode | Quantum Forge Slot |
|---|---|---|---|---|
| **Commander Alex Thorne** | Strategic oversight, mission authorization | COMMAND-ACTUAL | CLEAR | 1 |
| **OPS Rodriguez** | Tactical execution, technical implementation | OPS-RODRIGUEZ | COMPANION | 2 |

Persona modes are documented as `CLEAR` (direct/military precision), `COMPANION` (collaborative/team-focused), `MYTHIC` (archetypal/narrative), and `REFLECTIVE` (analytical/introspective).

CHANGELOG entries may credit these personas alongside engineering contributors. This is consistent with the Orion Station Operations roleplay and the `.aurora/` simulation state — not a mistake.

---

## Key concepts (one-line glossary)

| Term | Meaning |
|---|---|
| **L1 / L2 / L3** | Reality layers — physical (station), simulation (GUMAS/research), conceptual (glyph frameworks). |
| **Triplex Handshake** | 3-step verification: L3 glyph arbitration → L1 relay verification → L1 human consent. |
| **T1 anchor** | Monotonically increasing temporal state counter. |
| **SRB anchor** | Symbolic Reference Block — boundary resolution tracking with hash-based integrity. |
| **DLP** | Data Lineage Protocol — provenance tracking on every operation. |
| **EOS_SEED_ORION** | Canonical anchor for Orion Station-scoped operations. |
| **GUMAS** | Galactic-scale simulation environment running in L2. |
| **CASK** | Cultural awareness scoring applied to memory items. |
| **Dark Matter Memory** | Observer-dependent activation: systems exist dormant until interaction triggers quantum-symbolic illumination. Reduces always-active memory footprint by ~97%. |
| **Quantum cycle** | The 10-second probabilistic state-advancement tick. Cycle 18,472 at time of writing. |
| **Glyphs** | The six L3 frameworks (Axiomera, Caelion, Sentari, Velatrix, Glyphon, Harmion). |

For complete definitions, see `docs/architecture/LAYER_ARCHITECTURE.md` and `.aurora/README.md`.

---

## Contributing

Read `CONTRIBUTING.md` for the development workflow. Aurora-specific contribution conventions:

- Commits include DLP `context_tag` and symbolic hash where applicable.
- Field dynamics: prefer organic self-organization over centralized coordination (don't force connections; let nodes broadcast needs and discover capabilities).
- Ethical validation: synapse formations and gated state changes route through L3 glyph arbitration where applicable.
- Thread continuity: `T1→T8→T9→INFINITE` thread structure is preserved across cross-session work.

Conventional commits (`feat:`, `fix:`, `docs:`, `refactor:`, `chore:`, etc.). Pytest markers for selective execution (`unit`, `integration`, `aurora`, `quantum`, `security`, etc.). Line length 120. Python 3.11+, 3.12 recommended.

---

## License

MIT. See [LICENSE](LICENSE).

---

## Acknowledgments and conventions

This project is developed with significant LLM assistance (Claude, GPT) under the Orion Station Operations protocol. Contributor lists in CHANGELOG entries include both engineering contributors and in-universe operational roles — see `.aurora/README.md` for the protocol that governs this convention.

Some early CHANGELOG language ("world's first," "enterprise platform") reflects positioning experiments from prior LLM generations and does not match the project's current self-understanding. The project's actual character is closer to **"a constellation of related quantum-symbolic infrastructure sub-projects under a single Aurora narrative umbrella"** — see the architecture documents linked above.

---

**Repository:** https://github.com/AUo959/aurora-cloudbank-symbolic  
**Wiki:** https://github.com/AUo959/aurora-cloudbank-symbolic/wiki  
**Live demo:** https://auo959.github.io/aurora-cloudbank-symbolic  
**Issues / Discussions:** GitHub Issues and Discussions tabs on this repo.

*Anchor: `EOS_SEED_ORION::README_v2`*
