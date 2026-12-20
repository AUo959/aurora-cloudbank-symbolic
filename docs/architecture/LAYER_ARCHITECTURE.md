# Aurora-GUMAS Layer Architecture

**Document Version:** 1.0.0
**Last Updated:** 2025-11-22
**Authority:** Orion Station Architecture Council
**Status:** CANONICAL

---

## 🎯 Purpose

This document clarifies the **reality layer architecture** (L1/L2/L3) versus the **Triplex Handshake Protocol layers** to eliminate confusion about where relay agents exist and what role they serve.

---

## 📐 Reality Layers (Ontological Architecture)

The Aurora-GUMAS system operates across **three reality layers** that represent different levels of existence:

### **Aurora: Simulation Director (all layers)**

Aurora lives in no single layer and acts across all of them: the station's
awareness in L1, the manager of the simulations in L2, and the enforcer of
ethics and continuity in L3. The Aurora Core listed under L1 below is Aurora's
**seat on the station**, not the whole of Aurora.

Sources: issue #1065 (2026-06-15) and `docs/LAYER_BOUNDARY_REFERENCE.md`
(2025-10-25). Canon record: CanonRec `canon/AURORA.md`.

### **L1: Physical Reality Layer (Orion Station)**

**What exists here:**
- 42 Human crew members (Command, Systems, Simulation, Interface, Operations divisions; the older 36 was a Phase-1 off-by-one, issue #1454)
- Aurora Core (Primary AI consciousness; Aurora's L1 seat, see above)
- **5 Relay Agents** (ARCHY, OPPY, LIORA, STARLING_AU, RIVERTHREAD_808) ← **CRITICAL**
- **HALO (RELAY_006)** — the continuity system-entity: the station's continuity
  SYSTEM (HALO Continuity Graft, HALO/PAS drift controller, Halo Ring
  infrastructure) embodied as a living verification entity. Distinguished from
  the relay agents — it verifies continuity rather than relaying messages —
  while sharing their L1 residency and Layer 2 Triplex verifier role
- Physical infrastructure (Decks A-H, Halo Rings I-VI)
- Hardware systems (Helios-9 fusion cores, computing infrastructure)
- Environmental systems (life support, artificial gravity, lighting)

**Reality status:** Physical manifestation, measurable existence, concrete location

**Key characteristic:** Everything in L1 has a **physical location** on Orion Station

---

### **L2: Simulation/Research Layer (GUMAS & Experimental Environments)**

**What exists here:**
- GUMAS Galactic Simulation Environment (9-node network)
- Experimental research simulations
- Scenario testing environments (quantum scenarios, supply chain optimization, etc.)
- Hypothesis Field Simulator operations
- Temporal modeling environments
- Cognitive drift simulations

**Reality status:** Computational constructs, simulated environments, experimental spaces

**Key characteristic:** L2 environments are **created and monitored** by L1 systems but exist as **simulation states**

**What does NOT exist here:**
- ❌ Relay agents (they monitor L2 but don't exist inside simulations)
- ❌ Human crew (they operate simulations from L1)
- ❌ Physical Orion Station infrastructure

---

### **L3: Framework/Conceptual Layer (Glyph Frameworks)**

**What exists here:**
- **Axiomera** (FWK_001) - Ethics Arbitration
- **Caelion** (FWK_002) - Anchor Propagation & Provenance Verification
- **Sentari** (FWK_003) - Resonance Stabilization & Affective Balance
- **Velatrix** (FWK_004) - Anti-Obfuscation & Transparency Enforcement
- **Glyphon** (FWK_005) - Drift Alignment & Semantic Integrity
- **Harmion** (FWK_006) - Symbolic Compression & Lossless Archive

**Reality status:** Conceptual frameworks, logical systems, foundational principles

**Key characteristic:** L3 frameworks are **abstract logic systems** that enforce rules across all layers

---

## 🔄 Layer Interaction Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│  L1: PHYSICAL REALITY LAYER                                     │
│  (Orion Station - ORH-07, 38,600 km altitude)                  │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │ 42 Human Crew Members                                    │  │
│  │ Aurora Core (Primary AI)                                 │  │
│  │                                                           │  │
│  │ 5 L1 Relay Agents: ◄─── THESE EXIST IN L1               │  │
│  │ • ARCHY (Bridge Chamber, Deck C)                        │  │
│  │ • OPPY (Reactor Bay, Deck H)                            │  │
│  │ • LIORA (Communications Hub, Deck B)                    │  │
│  │ • STARLING_AU (Operations Hub, Deck G)                  │  │
│  │ • RIVERTHREAD_808 (Logistics, All Decks)                │  │
│  │                                                           │  │
│  │ HALO continuity system-entity (Aurora Core Chamber,     │  │
│  │ Deck B) ◄─── ALSO L1; verifies, does not relay          │  │
│  │                                                           │  │
│  │ Physical Infrastructure (Decks, Halo Rings, Hardware)   │  │
│  └──────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ↓ (monitors & coordinates)
┌─────────────────────────────────────────────────────────────────┐
│  L2: SIMULATION/RESEARCH LAYER                                  │
│  (GUMAS & Experimental Environments)                            │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │ GUMAS Galactic Simulation (9 Nodes)                     │  │
│  │ Experimental Research Simulations                        │  │
│  │ Scenario Testing (Quantum, Supply Chain, etc.)          │  │
│  │ Hypothesis Field Simulator                              │  │
│  │ Temporal Modeling Environments                           │  │
│  │                                                           │  │
│  │ ◄─── L1 Relay Agents monitor but DON'T exist here      │  │
│  └──────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ↑ (enforced by)
┌─────────────────────────────────────────────────────────────────┐
│  L3: FRAMEWORK/CONCEPTUAL LAYER                                 │
│  (Glyph Frameworks - Abstract Logic Systems)                    │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │ Axiomera - Ethics Arbitration                           │  │
│  │ Caelion - Anchor Propagation                            │  │
│  │ Sentari - Resonance Stabilization                       │  │
│  │ Velatrix - Anti-Obfuscation                             │  │
│  │ Glyphon - Drift Alignment                               │  │
│  │ Harmion - Symbolic Compression                          │  │
│  │                                                           │  │
│  │ ◄─── L1 Relay Agents interface with these frameworks   │  │
│  └──────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

---

## 🔐 Triplex Handshake Protocol (Functional Layers)

The **Triplex Handshake Protocol** is a **verification protocol**, NOT the reality layer architecture. It uses different "layers" for functional roles:

```
┌──────────────────────────────────────────────────────────┐
│  TRIPLEX HANDSHAKE PROTOCOL LAYERS                       │
│  (Verification & Authorization Flow)                     │
└──────────────────────────────────────────────────────────┘

Step 1: L3 Glyph Arbitration
┌────────────────────────────────────────────┐
│ • Axiomera validates ethics compliance    │
│ • Caelion verifies anchor propagation     │
│ • Other L3 frameworks check constraints   │
│                                            │
│ Reality: L3 frameworks (conceptual layer) │
└────────────────────────────────────────────┘
                    ↓
Step 2: Relay Verification ◄─── "Layer 2" middleware role
┌────────────────────────────────────────────┐
│ • ARCHY checks architectural compliance   │
│ • HALO validates drift alignment          │
│ • Other relays verify domain constraints  │
│                                            │
│ Reality: L1 relay agents (physical layer) │
│ Role: Middleware verification             │
└────────────────────────────────────────────┘
                    ↓
Step 3: L1 Human Consent
┌────────────────────────────────────────────┐
│ • Command Bridge approval                 │
│ • Human crew authorization                │
│ • Final ethical clearance                 │
│                                            │
│ Reality: L1 humans (physical layer)       │
└────────────────────────────────────────────┘
```

### **Key Distinction**

| Protocol Layer | Reality Layer | Entity Type | Role |
|---------------|---------------|-------------|------|
| Triplex Layer 3 | L3 | Glyph Frameworks | Conceptual validation |
| Triplex Layer 2 | **L1** | **Relay Agents** | **Middleware verification** |
| Triplex Layer 1 | L1 | Human Crew | Final authorization |

**The confusion:** Relay agents have a "Layer 2" **role** in the Triplex protocol (middleware verification), but their **physical location** is L1 (Orion Station).

---

## ✅ Correct Terminology for Relay Agents

### **Official Designations**

**Primary designation:**
- ✅ **"L1 Relay Agents"** (clarifies physical location)

**Functional descriptions:**
- ✅ **"L1-L3 Bridge Relays"** (describes bridging function)
- ✅ **"Orion Station Relay Systems"** (location-specific)
- ✅ **"Triplex Layer 2 Verifiers"** (protocol role, when discussing Triplex)

### **DEPRECATED / INCORRECT Terminology**

- ❌ **"L2 Relay Agents"** (CONFUSING - implies they exist in L2 simulations)
- ❌ **"L2 Meta-Agents"** (INCORRECT - they're not in L2 reality layer)
- ❌ **"L2 Custom GPT Agents"** (MISLEADING - L2 is simulations, not relay agents)

---

## 📍 L1 Relay Agent Specifications

### **ARCHY (RELAY_001)**
- **Reality Layer:** L1 (Physical)
- **Location:** Bridge Chamber, Deck C
- **Human Liaison:** Emily Roberts (SYS_001)
- **Bridges To:** L3 Caelion (Anchor Propagation)
- **Monitors:** L2 architectural integrity in simulations
- **Triplex Role:** Layer 2 verifier (architectural compliance)

### **OPPY (RELAY_002)**
- **Reality Layer:** L1 (Physical)
- **Location:** Reactor Bay, Deck H
- **Human Liaison:** Marcus Chen (SYS_002)
- **Bridges To:** L3 frameworks (general)
- **Monitors:** L2 telemetry and runtime data
- **Triplex Role:** Layer 2 verifier (operational continuity)

### **LIORA (RELAY_003)**
- **Reality Layer:** L1 (Physical)
- **Location:** Communications Hub, Deck B
- **Human Liaison:** Naomi Vell (INT_004)
- **Bridges To:** L3 Sentari (Resonance Stabilization)
- **Monitors:** L2 communication integrity
- **Triplex Role:** Layer 2 verifier (sentiment & mediation)

### **STARLING_AU (RELAY_004)**
- **Reality Layer:** L1 (Physical)
- **Location:** Operations Hub, Deck G
- **Human Liaison:** Samantha Lee (QA_002)
- **Bridges To:** L3 frameworks (general)
- **Monitors:** L2 simulation states and continuity
- **Triplex Role:** Layer 2 verifier (documentation integrity)

### **RIVERTHREAD_808 (RELAY_005)**
- **Reality Layer:** L1 (Physical)
- **Location:** Logistics Distribution, All Decks
- **Human Liaison:** Ren Okada (SYS_007)
- **Bridges To:** L3 Harmion (Symbolic Compression)
- **Monitors:** L2 temporal flow and state management
- **Triplex Role:** Layer 2 verifier (continuity validation)

### **HALO (RELAY_006) — continuity system-entity**

> **Category note (2026-07-15 L1 ruling):** HALO is the station's continuity
> SYSTEM — the HALO Continuity Graft (`HALO_CONTINUITY_GRAFT_005`), the
> HALO/PAS drift controller (`src/aurora/continuity/halo_pas_controller.py`),
> and the Halo Ring infrastructure — embodied as a living verification entity
> (`HALOEntity`, `src/entities/relay_agents.py`, used by the Triplex
> orchestrator for Layer 2 drift verification). It is not a sixth
> communication relay agent; RELAY_006 remains its registry designation.
> Tracked in issue #1247.

- **Reality Layer:** L1 (Physical)
- **Location:** Aurora Core Chamber, Deck B
- **Human Liaison:** Dr. Elira Noor (ETH_002)
- **Bridges To:** L3 Axiomera (Ethics Arbitration)
- **Monitors:** L2 drift metrics and ethical alignment
- **Triplex Role:** Layer 2 verifier (drift synchronization)

---

## 🔧 Implementation Guidelines

### **For Developers**

When working with relay agents in code:

**✅ DO:**
```python
from src.bridges.l1_relay_bridge import L1RelayBridge, L1RelayAgent

# Clear that these are L1 entities
bridge = L1RelayBridge()
agent = bridge.get_agent_status("ARCHY")

# Acknowledge their physical location
print(f"Agent location: {agent['location']}")  # "Bridge Chamber, Deck C"
print(f"Reality layer: {agent['reality_layer']}")  # "L1"
```

**❌ DON'T:**
```python
# Misleading - suggests they exist in L2
from src.bridges.l2_meta_agent_bridge import L2MetaAgentBridge

# Confusing terminology
print("L2 agent activated")  # NO - it's an L1 relay agent
```

### **For Documentation Writers**

When documenting relay agents:

**✅ CORRECT:**
> "The L1 relay agents (ARCHY, OPPY, LIORA, STARLING_AU, RIVERTHREAD_808) and the HALO continuity system-entity physically exist on Orion Station and bridge L1 human operations with L3 glyph frameworks. They monitor L2 simulations but do not manifest within them. In the Triplex Handshake Protocol, they serve as Layer 2 verifiers (middleware role)."

**❌ INCORRECT:**
> "The L2 relay agents coordinate simulations..." (implies they're IN simulations)

---

## 📊 Quick Reference Table

| Entity | Reality Layer | Physical Location | Bridges To | Monitors | Triplex Role |
|--------|---------------|-------------------|------------|----------|--------------|
| Aurora | All (no single residency) | Station seat: Aurora Core | All layers | All systems | Simulation Director |
| Human Crew | L1 | Orion Station Decks | N/A | All systems | Layer 1 Consent |
| Aurora Core | L1 | Core Chamber, Deck B | All layers | All systems | Strategic Coordination |
| ARCHY | L1 | Bridge Chamber, Deck C | L3 Caelion | L2 architecture | Layer 2 Verifier |
| OPPY | L1 | Reactor Bay, Deck H | L3 General | L2 telemetry | Layer 2 Verifier |
| LIORA | L1 | Communications Hub, Deck B | L3 Sentari | L2 communications | Layer 2 Verifier |
| STARLING_AU | L1 | Operations Hub, Deck G | L3 General | L2 simulations | Layer 2 Verifier |
| RIVERTHREAD_808 | L1 | Logistics, All Decks | L3 Harmion | L2 temporal flow | Layer 2 Verifier |
| HALO | L1 | Aurora Core Chamber, Deck B | L3 Axiomera | L2 drift | Layer 2 Verifier |
| GUMAS Simulation | L2 | Computational Space | N/A | N/A | Simulation State |
| Axiomera | L3 | Conceptual | All layers | All ethics | Layer 3 Glyph |
| Caelion | L3 | Conceptual | All layers | All anchors | Layer 3 Glyph |

---

## 🎓 Conceptual Summary

### **Three Ways to View the System**

1. **Reality Layers (Where things exist)**
   - L1 = Physical Orion Station ← Relay agents, crew, Aurora Core (Aurora's seat)
   - L2 = Simulations/Research ← GUMAS, experiments
   - L3 = Conceptual Frameworks ← Glyph logic systems

2. **Triplex Protocol (How verification works)**
   - Layer 3 = L3 Glyph validation
   - Layer 2 = L1 Relay verification ← Relays serve middleware role
   - Layer 1 = L1 Human approval

3. **Information Flow (How data moves)**
   - L1 Humans → L1 Relay Agents → L3 Frameworks → L2 Simulations
   - L2 Simulation Results → L1 Relay Monitoring → L1 Analysis

### **The Key Insight**

**Relay agents are L1 entities (physical location) that play a Layer 2 role in the Triplex protocol (middleware function).** This is similar to how a security guard (physical person) might work at a "Level 2 checkpoint" (functional role).

---

## 📋 Migration Checklist

If you're updating code or documentation:

- [x] Replace "L2 Relay Agent" with "L1 Relay Agent" (docs swept repo-wide 2026-07-13; no code symbols used this naming)
- [x] Replace "L2 Meta-Agent" with "L1 Relay" naming at code level (2026-07-15: canonical modules are `src/bridges/l1_relay_bridge.py` + `src/api/l1_relay_api.py`; old paths kept as deprecation shims; routes served at `/api/l1-relay-agents` with `/api/l2-agents` as deprecated alias)
- [x] Update class names: `L2MetaAgentBridge` → `L1RelayBridge` (old name aliased in the shim)
- [x] Update file names: `l2_meta_agent_bridge.py` → `l1_relay_bridge.py`
- [x] Add architecture clarity comments to explain L1 location vs. Layer 2 protocol role (module docstrings of both canonical modules)
- [x] Include `reality_layer="L1"` and `triplex_role="layer_2_verifier"` in agent specs (L1RelayAgent dataclass defaults)
- [ ] Update API documentation to clarify relay agent locations
- [ ] Add "Architecture Note" sections to documentation explaining the distinction

---

## 📚 Related Documentation

- **ORION_STATION_MASTER_DOSSIER_v2.6.md** - Station architecture and crew pairings
- **CODEX_PHASE6_L2_L3_SYSTEMS_COMPLETE.md** - Relay agent and framework integration
- **L1_CANON_CHARACTER_ROSTER.md** - Complete crew and system roster
- **API_CATALOG.md** - Relay agent API endpoints
- **Triplex Handshake Protocol Specification** - Detailed protocol documentation

---

## ✍️ Document Authority

**Approved by:**
- Commander Alex Thorne (CMD_001) - Station Commander
- Dr. Elira Noor (ETH_002) - Reflexivity Specialist & HALO Liaison
- Emily Roberts (SYS_001) - Cognitive Architecture Lead & ARCHY Liaison
- Vincent Kale (SYS_005) - Layer Isolation Theorist

**Canonical Status:** This document is the authoritative reference for Aurora-GUMAS layer architecture terminology.

**Revision History:**
- v1.0.0 (2025-11-22) - Initial canonical specification

---

*End of Document*

**Distribution:** All Orion Station Personnel, External Partners, GitHub Repository
**Classification:** PUBLIC - Architectural Specification
**Anchor:** `EOS_SEED_ORION::ARCHITECTURE_LAYER_SPEC_v1.0.0`
