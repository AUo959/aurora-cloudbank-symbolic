/**
 * Probabilistic Query Nexus (PQN) router.
 *
 * Pipeline: ethics gate -> keyword parse -> parallel source harvest ->
 * symbolic index mapping -> entropy-weighted prioritization -> anchored summary.
 * Restores PR #97's router on top of the surviving mapper and prioritizer.
 */

const { createHarvester } = require('./research_harvester.cjs');
const { createQueryCache, cacheKey } = require('./query_cache.cjs');
const { mapToIndex } = require('./symbolic_index_mapper.cjs');
const { rank } = require('./signal_prioritizer.cjs');

const ANCHOR = 'EOS_SEED_ORION';
const ETHICS_PROTOCOL = 'Picard_Delta_3';
const MAX_QUERY_LENGTH = 500;
const ALL_SOURCES = ['arxiv', 'pubmed', 'news', 'perplexity'];
const STOPWORDS = new Set(['a', 'an', 'and', 'the', 'of', 'in', 'on', 'for', 'to', 'with', 'is', 'are', 'what', 'how']);
const PII_PATTERNS = [
  { reason: 'query contains an e-mail address', pattern: /\b[\w.%+-]+@[\w.-]+\.[a-z]{2,}\b/i },
  { reason: 'query contains a phone number', pattern: /\+?\d[\d\s().-]{8,}\d/ },
  { reason: 'query contains a government ID pattern', pattern: /\b\d{3}-\d{2}-\d{4}\b/ }
];

class PqnEthicsError extends Error {
  constructor(verdict) {
    super(`PQN query blocked by ${verdict.protocol}: ${verdict.reasons.join('; ')}`);
    this.name = 'PqnEthicsError';
    this.verdict = verdict;
  }
}

/** Default ethics gate: blocks empty, oversized, or personal-data queries before any external call. */
function defaultEthicsGate(query) {
  const reasons = [];
  if (!query || !query.trim()) reasons.push('query is empty');
  if (query && query.length > MAX_QUERY_LENGTH) reasons.push(`query exceeds ${MAX_QUERY_LENGTH} characters`);
  for (const { reason, pattern } of PII_PATTERNS) {
    if (pattern.test(query || '')) reasons.push(reason);
  }
  return { allowed: reasons.length === 0, protocol: ETHICS_PROTOCOL, reasons };
}

function parseKeywords(query) {
  const words = query.toLowerCase().split(/[^a-z0-9+-]+/).filter(Boolean);
  return Array.from(new Set(words.filter(word => !STOPWORDS.has(word))));
}

function adapterTable(harvester) {
  return {
    arxiv: (keywords) => harvester.fetchArxiv(keywords.join(' ')),
    pubmed: (keywords) => harvester.fetchPubMed(keywords.join(' ')),
    news: (keywords) => harvester.fetchNews(keywords.join(' ')),
    perplexity: (_keywords, query) => harvester.fetchPerplexity(query)
  };
}

async function harvest(sources, harvester, keywords, query) {
  const table = adapterTable(harvester);
  const outcomes = await Promise.all(sources.map(name => table[name](keywords, query)));
  return {
    items: outcomes.flatMap(o => o.items),
    report: outcomes.map(o => ({ source: o.source, status: o.status, count: o.items.length, reason: o.reason }))
  };
}

function resolveSources(requested) {
  const sources = requested && requested.length ? requested : ALL_SOURCES;
  const unknown = sources.filter(name => !ALL_SOURCES.includes(name));
  if (unknown.length) throw new Error(`unknown PQN sources: ${unknown.join(', ')}`);
  return sources;
}

function createRouter({ harvester = createHarvester(), cache = createQueryCache(), ethicsGate = defaultEthicsGate, clock = () => new Date() } = {}) {
  async function handleQuery(query, opts = {}) {
    const verdict = ethicsGate(query);
    if (!verdict.allowed) throw new PqnEthicsError(verdict);
    const sources = resolveSources(opts.sources);
    const key = cacheKey(`${query}|q=${Boolean(opts.quantum_heuristic_flag)}`, sources);
    const cached = cache.get(key);
    if (cached) return { ...cached, cache: 'hit' };
    const keywords = parseKeywords(query);
    const { items, report } = await harvest(sources, harvester, keywords, query);
    const summary = {
      query,
      keywords,
      timestamp: clock().toISOString(),
      anchor: ANCHOR,
      ethics: verdict,
      sources: report,
      results: rank(mapToIndex(items), Boolean(opts.quantum_heuristic_flag))
    };
    cache.set(key, summary);
    return { ...summary, cache: 'miss' };
  }
  return { handleQuery };
}

/** Convenience wrapper using default harvester, in-memory cache and ethics gate. */
async function handleQuery(query, opts = {}) {
  return createRouter(opts.router || {}).handleQuery(query, opts);
}

module.exports = { createRouter, handleQuery, defaultEthicsGate, parseKeywords, PqnEthicsError, ANCHOR, ALL_SOURCES };

async function runCli(argv) {
  const quantum = argv.includes('--quantum');
  const query = argv.filter(arg => arg !== '--quantum').join(' ');
  const out = await handleQuery(query, { quantum_heuristic_flag: quantum });
  process.stdout.write(`${JSON.stringify(out, null, 2)}\n`);
}

if (require.main === module) {
  runCli(process.argv.slice(2)).catch(error => {
    process.stderr.write(`error: ${error.message}\n`);
    process.exitCode = 2;
  });
}
