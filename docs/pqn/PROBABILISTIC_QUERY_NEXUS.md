# Probabilistic Query Nexus (PQN)

**Status:** implemented (restored 2026-12-12). Live source calls are untested from CI, which has no network; the
pipeline is covered by mocked-fetch tests.

PQN is the research-ingest node of the ORION mesh. It takes a query, asks several research sources in parallel,
tags each result with symbolic keywords, ranks the results by tag count and entropy, and returns one anchored JSON
summary.

## History

- First built in PR #97 (2025, Codex) as JavaScript under `src/pqn/`, with design notes
  `docs/Probabilistic_Query_Nexus.md` and `docs/Perplexity_Quantum_News_Expansion_Plan.md`.
- PR #142 repeated #97 but committed `node_modules`. Both were closed unmerged in the 2025-09-24 bulk closure.
- Only `symbolic_index_mapper` and `signal_prioritizer` survived on main (as `.cjs`). The router, the harvester, the
  query cache and the docs were lost.
- The 2026-12-12 lost-intent inventory (ORIONCORE `reports/analysis/lost_intent_full_inventory__2026-12-12.md`,
  cluster C12) restored them.

## Pipeline

| Step | Module | Behavior |
| --- | --- | --- |
| Ethics gate | `src/pqn/pqn_router.cjs` `defaultEthicsGate` | Picard_Delta_3 pre-check. Blocks empty, oversized (over 500 chars) or personal-data queries (e-mail, phone, ID patterns) before any external call. Injectable. |
| Keyword parse | `parseKeywords` | Lowercase, de-duplicated, stopwords removed. |
| Harvest | `src/pqn/research_harvester.cjs` | arXiv (Atom), PubMed (esearch + esummary), NewsAPI, Perplexity. Every adapter returns `{source, status, items, reason}` and never throws. |
| Symbolic mapping | `src/pqn/symbolic_index_mapper.cjs` | Keyword tags from title + summary (original module). |
| Prioritization | `src/pqn/signal_prioritizer.cjs` | Tag count, optionally weighted by per-item Shannon entropy (`quantum_heuristic_flag`). Original module, entropy fix from issue #144. |
| Cache | `src/pqn/query_cache.cjs` | TTL cache (default 15 min) with pluggable persistence (`storage.read`/`write`) in the original `pqn_query_cache.json` shape. |
| Summary | router | `{query, keywords, timestamp, anchor: "EOS_SEED_ORION", ethics, sources[], results[], cache}` |

Source status values: `ok`, `offline` (`PQN_OFFLINE` set; returns stubs), `skipped` (its key is not set, so no
request is sent) and `error` (network or HTTP failure, with the reason recorded).

## Configuration

| Variable | Needed for | Notes |
| --- | --- | --- |
| `NEWS_API_KEY` | NewsAPI | Without it, News is `skipped` |
| `PERPLEXITY_API_KEY` | Perplexity | Without it, Perplexity is `skipped`. Model: `PQN_PERPLEXITY_MODEL`, default `sonar` |
| `NCBI_API_KEY` | PubMed | Optional; raises the rate limit |
| `PQN_OFFLINE` | tests and demos | Any value enables stub results |

Keys come from the environment only. Never commit them.

## Usage

```bash
PQN_OFFLINE=1 node src/pqn/pqn_router.cjs quantum annealing --quantum
node --test tests/node/pqn.test.js
```

```js
const { createRouter } = require('./src/pqn/pqn_router.cjs');
const router = createRouter();
const summary = await router.handleQuery('surface code decoders', { sources: ['arxiv', 'pubmed'] });
```

## Not yet built (from the 2025 expansion plan)

The 2025 "Perplexity Quantum News" plan described a larger observatory. These parts remain open and are tracked as
follow-ups, not claimed here:

- Multi-agent analyst simulation and synthesis merge
- Narrative drift tracking over archived results
- Plugin framework (for example a "Quantum Signal Extractor")
- Mesh handshakes with STARLING_AU, LIORA, ARCHY and RIVERTHREAD_808 via a ZIPWIZ beacon
- Binding to the full `src/core/ethics_layer.js` EthicsEngine (ESM). The router takes an `ethicsGate` hook for it.
