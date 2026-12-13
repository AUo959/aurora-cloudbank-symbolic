# Deterministic Event Reconstruction Spec

## Purpose

Define how GUMAS can reconstruct a deterministic narrative chain from any randomly sampled event while supporting memory compression and runtime optimization.

This spec treats "dark matter" as compressed latent context that is not human-readable by itself but is sufficient (with anchors) to deterministically recover event narrative structure.

## Non-Negotiable Guarantees

- Same run inputs (`seed`, scenario, code version, turn window) must yield the same event ledger.
- Sampling the same event reference must yield the same upstream/downstream causal chain.
- Narrative output from the same sampled event and rendering profile must be deterministic.
- Compression must be loss-bounded and verifiable via hashes.

## Canonical Run Anchor

Every run must define a stable `run_anchor`:

```json
{
  "schema_version": "event-ledger-v1",
  "engine_version": "gumas-advanced-v4",
  "seed": 42,
  "scenario_id": "canonical_default",
  "start_turn": 0,
  "end_turn": 25,
  "code_hash": "sha256:...",
  "state_anchor_hash": "sha256:..."
}
```

`run_id = sha256(schema_version|engine_version|seed|scenario_id|start_turn|end_turn|code_hash|state_anchor_hash)`

## Event Ledger Model

Persist a normalized ledger (NDJSON or JSON array) with these record types.

### 1) Event Atom

Minimal immutable event unit.

```json
{
  "type": "event_atom",
  "run_id": "sha256:...",
  "event_id": "EVT_<turn>_<phase>_<ordinal>_<hash8>",
  "turn": 25,
  "phase": "technology",
  "ordinal": 12,
  "event_kind": "technology_breakthrough",
  "faction_ids": ["prime_construct"],
  "severity": 0.71,
  "probability": 0.38,
  "state_delta_ref": "DELTA_sha256:...",
  "payload_hash": "sha256:..."
}
```

### 2) Causal Edge

Directed relation between events.

```json
{
  "type": "causal_edge",
  "run_id": "sha256:...",
  "edge_id": "EDGE_<hash8>",
  "src_event_id": "EVT_...",
  "dst_event_id": "EVT_...",
  "relation": "enables",
  "weight": 0.64
}
```

### 3) State Delta

Deterministic patch reference for exact state transitions.

```json
{
  "type": "state_delta",
  "delta_id": "DELTA_sha256:...",
  "turn": 25,
  "before_hash": "sha256:...",
  "after_hash": "sha256:...",
  "patch_codec": "jsonpatch+zstd",
  "patch_bytes_ref": "blobs/delta_....zst"
}
```

### 4) Waveform Record

Quantum-inspired branch distribution before "collapse."

```json
{
  "type": "waveform",
  "run_id": "sha256:...",
  "event_id": "EVT_...",
  "branch_candidates": [
    {"branch_id": "B0", "p": 0.52, "narrative_ref": "NAR_sha256:..."},
    {"branch_id": "B1", "p": 0.31, "narrative_ref": "NAR_sha256:..."},
    {"branch_id": "B2", "p": 0.17, "narrative_ref": "NAR_sha256:..."}
  ],
  "distribution_hash": "sha256:..."
}
```

### 5) Collapse Record

Stores deterministic branch selection for reproducibility.

```json
{
  "type": "collapse",
  "run_id": "sha256:...",
  "event_id": "EVT_...",
  "collapse_policy": "deterministic-weighted-v1",
  "collapse_key": "sha256:...",
  "selected_branch_id": "B0",
  "selected_narrative_ref": "NAR_sha256:..."
}
```

## Deterministic Waveform Collapse

For event `E` with candidate probabilities `p_i`:

1. Build key material:
   `K = run_id | event_id | renderer_profile | policy_version`
2. Derive deterministic scalar:
   `u = uint64(sha256(K)[0:8]) / 2^64` (uniform in [0,1)).
3. Select branch by cumulative weighted threshold over sorted candidates.
4. Persist `collapse` record so repeated queries never recompute differently.

This preserves the "randomly viewed event" experience while guaranteeing reproducibility for the same run and profile.

## Dark Matter Memory Compression

Use three layers:

- `L0` Hot ledger: full event/edge records for recent turns.
- `L1` Chain summaries: compact chain segments with Merkle roots.
- `L2` Dark matter latent store: compressed context vectors + dictionary blobs for low-frequency detail.

Required metadata for every compressed segment:

```json
{
  "segment_id": "SEG_<hash8>",
  "turn_start": 1,
  "turn_end": 50,
  "event_count": 1843,
  "root_hash": "sha256:...",
  "codec": "zstd-dict-v1",
  "reconstruction_manifest_ref": "MAN_sha256:..."
}
```

### Compression Rules

- Never compress away `event_id`, causal edges, or delta hashes.
- Compression dictionaries must be versioned and immutable once used.
- Every segment must support full deterministic inflate via manifest + hashes.

## Reconstruction Query Contract

Input:

```json
{
  "run_id": "sha256:...",
  "sampled_event_id": "EVT_...",
  "direction": "both",
  "depth": 6,
  "renderer_profile": "narrative-v1"
}
```

Output:

```json
{
  "chain_event_ids": ["EVT_A", "EVT_B", "EVT_C"],
  "chain_root_hash": "sha256:...",
  "collapse_records_used": ["EVT_B"],
  "narrative_text": "...",
  "narrative_hash": "sha256:..."
}
```

## Hourly Pipeline Integration

Current hourly job only emits aggregate metrics. Extend pipeline as follows:

1. Engine step emits `event_atom`, `causal_edge`, and `state_delta` records.
2. Post-step compactor writes `L1/L2` segments and manifests.
3. `hourly_retrospective.py` appends:
   - `run_id`
   - `ledger_checkpoint_hash`
   - `new_event_count`
   - `compressed_bytes_delta`
4. A reconstruction validator samples at least one random event per hour and verifies deterministic replay hash.

## Learning Signals We Should Track

- Event-chain motifs preceding risk spikes.
- Branch-collapse frequencies by faction/phase.
- Compression ratio vs reconstruction latency.
- Narrative drift incidents (hash mismatch) per 100 reconstructions.

## Implementation Phases

1. `P1`: Event ledger emission + stable IDs.
2. `P2`: Causal graph + state-delta hashing.
3. `P3`: Deterministic waveform/collapse records.
4. `P4`: L1/L2 compression + manifests.
5. `P5`: Reconstruction API + hourly validator.

## Done Definition

- Any sampled event can be reconstructed into the same chain and narrative on repeated runs.
- Hash checks pass for ledger, deltas, compressed segments, and rendered narrative.
- Hourly retrospective includes ledger checkpoint and reconstruction validation status.
