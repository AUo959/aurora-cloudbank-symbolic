/**
 * PQN query cache: TTL cache with optional pluggable persistence.
 *
 * Persistence goes through an injected `storage` object with `read()` (returns a
 * JSON string or null) and `write(text)`, so this module never builds file paths.
 * The stored shape matches the original pqn_query_cache.json breadcrumb file:
 * { queries: [...], results: { key: { storedAt, value } }, lastSynced }.
 */

const DEFAULT_TTL_MS = 15 * 60 * 1000;

function cacheKey(query, sources) {
  return `${query.trim().toLowerCase()}::${[...sources].sort((a, b) => a.localeCompare(b)).join(',')}`;
}

function readStore(storage) {
  const text = storage ? storage.read() : null;
  if (!text) return { queries: [], results: {}, lastSynced: null };
  const parsed = JSON.parse(text);
  return { queries: parsed.queries || [], results: parsed.results || {}, lastSynced: parsed.lastSynced || null };
}

/** In-memory storage adapter (useful for tests and short-lived processes). */
function memoryStorage(initial = null) {
  let text = initial;
  return { read: () => text, write: (next) => { text = next; } };
}

function createQueryCache({ ttlMs = DEFAULT_TTL_MS, storage = null, now = () => Date.now() } = {}) {
  const store = readStore(storage);

  function get(key) {
    const entry = store.results[key];
    if (!entry) return null;
    if (now() - entry.storedAt > ttlMs) {
      delete store.results[key];
      return null;
    }
    return entry.value;
  }

  function persist() {
    if (!storage) return;
    store.lastSynced = new Date(now()).toISOString();
    storage.write(`${JSON.stringify(store, null, 2)}\n`);
  }

  function set(key, value) {
    store.results[key] = { storedAt: now(), value };
    if (!store.queries.includes(key)) store.queries.push(key);
    persist();
  }

  return { get, set, size: () => Object.keys(store.results).length };
}

module.exports = { createQueryCache, cacheKey, memoryStorage };
