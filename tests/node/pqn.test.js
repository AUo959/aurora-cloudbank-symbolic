import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { createRouter, defaultEthicsGate, parseKeywords, PqnEthicsError, ANCHOR } = require('../../src/pqn/pqn_router.cjs');
const { createHarvester, parseArxivAtom, parsePubmedSummary } = require('../../src/pqn/research_harvester.cjs');
const { createQueryCache, cacheKey } = require('../../src/pqn/query_cache.cjs');

const ATOM = `<?xml version="1.0"?><feed>
<entry><id>http://arxiv.org/abs/1</id><published>2025-01-01T00:00:00Z</published>
<title>Quantum error &amp; correction</title><summary> Surface codes for qubits </summary></entry>
<entry><id>http://arxiv.org/abs/2</id><title>Qubit routing</title><summary>Routing on lattices</summary></entry>
</feed>`;

function jsonResponse(body) {
  return { ok: true, status: 200, json: async () => body, text: async () => JSON.stringify(body) };
}

function mockFetch(calls) {
  return async (url, init = {}) => {
    calls.push({ url, init });
    if (url.includes('arxiv.org')) return { ok: true, status: 200, text: async () => ATOM };
    if (url.includes('esearch')) return jsonResponse({ esearchresult: { idlist: ['42'] } });
    if (url.includes('esummary')) return jsonResponse({ result: { uids: ['42'], 42: { title: 'Qubit biology', fulljournalname: 'J', pubdate: '2024' } } });
    if (url.includes('newsapi')) return jsonResponse({ articles: [{ title: 'Quantum news', description: 'qubits today', url: 'https://n/1' }] });
    if (url.includes('perplexity')) return jsonResponse({ choices: [{ message: { content: 'Qubits are quantum bits.' } }] });
    return { ok: false, status: 404 };
  };
}

test('parseArxivAtom extracts entries and decodes entities', () => {
  const items = parseArxivAtom(ATOM);
  assert.equal(items.length, 2);
  assert.equal(items[0].title, 'Quantum error & correction');
  assert.equal(items[0].summary, 'Surface codes for qubits');
  assert.equal(items[0].url, 'http://arxiv.org/abs/1');
});

test('parsePubmedSummary maps uids to items', () => {
  const items = parsePubmedSummary({ result: { uids: ['7'], 7: { title: 'T', pubdate: '2020' } } });
  assert.equal(items[0].url, 'https://pubmed.ncbi.nlm.nih.gov/7/');
});

test('key-gated sources are skipped without keys and never called', async () => {
  const calls = [];
  const harvester = createHarvester({ fetchImpl: mockFetch(calls), env: {} });
  const news = await harvester.fetchNews('qubits');
  const ppx = await harvester.fetchPerplexity('qubits');
  assert.equal(news.status, 'skipped');
  assert.equal(ppx.status, 'skipped');
  assert.equal(calls.length, 0);
});

test('router runs the full pipeline with all sources and ranks results', async () => {
  const calls = [];
  const env = { NEWS_API_KEY: 'test-news', PERPLEXITY_API_KEY: 'test-ppx' };
  const router = createRouter({ harvester: createHarvester({ fetchImpl: mockFetch(calls), env }), clock: () => new Date('2026-12-12T00:00:00Z') });
  const out = await router.handleQuery('What is the state of qubits?', { quantum_heuristic_flag: true });
  assert.equal(out.anchor, ANCHOR);
  assert.equal(out.cache, 'miss');
  assert.equal(out.timestamp, '2026-12-12T00:00:00.000Z');
  assert.deepEqual(out.keywords, ['state', 'qubits']);
  assert.deepEqual(out.sources.map(s => s.status), ['ok', 'ok', 'ok', 'ok']);
  assert.equal(out.results.length, 5);
  for (let i = 1; i < out.results.length; i += 1) assert.ok(out.results[i - 1].priority >= out.results[i].priority);
  assert.ok(out.results.every(r => Array.isArray(r.tags)));
});

test('router reports adapter errors without failing the query', async () => {
  const failing = async () => { throw new Error('network down'); };
  const router = createRouter({ harvester: createHarvester({ fetchImpl: failing, env: {} }) });
  const out = await router.handleQuery('qubits', { sources: ['arxiv', 'news'] });
  assert.deepEqual(out.sources.map(s => [s.source, s.status]), [['arXiv', 'error'], ['News', 'skipped']]);
  assert.match(out.sources[0].reason, /network down/);
  assert.equal(out.results.length, 0);
});

test('ethics gate blocks personal data before any external call', async () => {
  const calls = [];
  const router = createRouter({ harvester: createHarvester({ fetchImpl: mockFetch(calls), env: {} }) });
  await assert.rejects(router.handleQuery('papers by someone@example.com'), PqnEthicsError);
  await assert.rejects(router.handleQuery('   '), PqnEthicsError);
  assert.equal(calls.length, 0);
  assert.equal(defaultEthicsGate('quantum annealing').allowed, true);
});

test('unknown sources are rejected', async () => {
  const router = createRouter({ harvester: createHarvester({ env: { PQN_OFFLINE: '1' } }) });
  await assert.rejects(router.handleQuery('qubits', { sources: ['twitter'] }), /unknown PQN sources/);
});

test('cache returns hits within TTL, expires after, and persists to disk', async () => {
  let now = 1000;
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'pqn-')), 'cache.json');
  const cache = createQueryCache({ ttlMs: 100, filePath: file, now: () => now });
  const router = createRouter({ harvester: createHarvester({ env: { PQN_OFFLINE: '1' } }), cache });
  assert.equal((await router.handleQuery('qubits')).cache, 'miss');
  assert.equal((await router.handleQuery('qubits')).cache, 'hit');
  const stored = JSON.parse(fs.readFileSync(file, 'utf8'));
  assert.equal(stored.queries.length, 1);
  assert.ok(stored.lastSynced);
  now += 500;
  assert.equal((await router.handleQuery('qubits')).cache, 'miss');
  assert.equal(createQueryCache({ filePath: file, now: () => now }).size(), 1);
});

test('offline mode returns stubs for every source', async () => {
  const router = createRouter({ harvester: createHarvester({ env: { PQN_OFFLINE: '1' } }) });
  const out = await router.handleQuery('qubits');
  assert.deepEqual(out.sources.map(s => s.status), ['offline', 'offline', 'offline', 'offline']);
});

test('helpers', () => {
  assert.deepEqual(parseKeywords('The Quantum of the qubits'), ['quantum', 'qubits']);
  assert.equal(cacheKey(' Q ', ['b', 'a']), 'q::a,b');
});
