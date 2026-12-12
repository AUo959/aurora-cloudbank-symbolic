/**
 * PQN query cache: TTL cache with optional JSON persistence.
 *
 * The on-disk shape matches the original pqn_query_cache.json breadcrumb file:
 * { queries: [...], results: { key: { storedAt, value } }, lastSynced }.
 */

const fs = require('node:fs');

const DEFAULT_TTL_MS = 15 * 60 * 1000;

function cacheKey(query, sources) {
  return `${query.trim().toLowerCase()}::${[...sources].sort().join(',')}`;
}

function readStore(filePath) {
  if (!filePath || !fs.existsSync(filePath)) return { queries: [], results: {}, lastSynced: null };
  const parsed = JSON.parse(fs.readFileSync(filePath, 'utf8'));
  return { queries: parsed.queries || [], results: parsed.results || {}, lastSynced: parsed.lastSynced || null };
}

function createQueryCache({ ttlMs = DEFAULT_TTL_MS, filePath = null, now = () => Date.now() } = {}) {
  const store = readStore(filePath);

  function get(key) {
    const entry = store.results[key];
    if (!entry) return null;
    if (now() - entry.storedAt > ttlMs) {
      delete store.results[key];
      return null;
    }
    return entry.value;
  }

  function set(key, value) {
    store.results[key] = { storedAt: now(), value };
    if (!store.queries.includes(key)) store.queries.push(key);
    persist();
  }

  function persist() {
    if (!filePath) return;
    store.lastSynced = new Date(now()).toISOString();
    fs.writeFileSync(filePath, `${JSON.stringify(store, null, 2)}\n`);
  }

  return { get, set, size: () => Object.keys(store.results).length };
}

module.exports = { createQueryCache, cacheKey };
