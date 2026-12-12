/**
 * PQN research harvester: source adapters for arXiv, PubMed, NewsAPI and Perplexity.
 *
 * Every adapter returns { source, status, items, reason } where status is
 * 'ok' | 'offline' | 'skipped' | 'error'. Adapters never throw, never send a
 * key-bearing request without the key being configured, and accept an injected
 * fetch so tests run without network.
 */

const DEFAULT_TIMEOUT_MS = 8000;
const MAX_RESULTS = 5;

function decodeXml(text) {
  return text
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, '$1')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&amp;/g, '&')
    .replace(/\s+/g, ' ')
    .trim();
}

const XML_FIELDS = {
  id: /<id[^>]*>([\s\S]*?)<\/id>/,
  title: /<title[^>]*>([\s\S]*?)<\/title>/,
  summary: /<summary[^>]*>([\s\S]*?)<\/summary>/,
  published: /<published[^>]*>([\s\S]*?)<\/published>/
};

function xmlField(block, tag) {
  const match = block.match(XML_FIELDS[tag]);
  return match ? decodeXml(match[1]) : '';
}

/** Parse an arXiv Atom feed into PQN items. */
function parseArxivAtom(xml) {
  const entries = xml.match(/<entry>[\s\S]*?<\/entry>/g) || [];
  return entries.map(entry => ({
    source: 'arXiv',
    title: xmlField(entry, 'title'),
    summary: xmlField(entry, 'summary'),
    url: xmlField(entry, 'id'),
    published: xmlField(entry, 'published') || null
  }));
}

/** Parse a PubMed esummary JSON payload into PQN items. */
function parsePubmedSummary(json) {
  const result = (json && json.result) || {};
  const ids = result.uids || [];
  return ids.map(id => ({
    source: 'PubMed',
    title: (result[id] && result[id].title) || '',
    summary: (result[id] && result[id].fulljournalname) || '',
    url: `https://pubmed.ncbi.nlm.nih.gov/${id}/`,
    published: (result[id] && result[id].pubdate) || null
  }));
}

function offlineItems(source, query) {
  return [{ source, title: `${source} offline result for ${query}`, summary: 'offline stub', url: null, published: null }];
}

function outcome(source, status, items = [], reason = null) {
  return { source, status, items, reason };
}

function createHarvester({ fetchImpl = globalThis.fetch, env = process.env, timeoutMs = DEFAULT_TIMEOUT_MS } = {}) {
  const offline = Boolean(env.PQN_OFFLINE);

  async function request(url, init = {}) {
    if (typeof fetchImpl !== 'function') throw new Error('fetch is not available');
    const res = await fetchImpl(url, { ...init, signal: AbortSignal.timeout(timeoutMs) });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res;
  }

  async function guarded(source, run) {
    try {
      return outcome(source, 'ok', await run());
    } catch (error) {
      return outcome(source, 'error', [], String(error && error.message ? error.message : error));
    }
  }

  async function fetchArxiv(query) {
    if (offline) return outcome('arXiv', 'offline', offlineItems('arXiv', query));
    const url = `https://export.arxiv.org/api/query?search_query=all:${encodeURIComponent(query)}&start=0&max_results=${MAX_RESULTS}`;
    return guarded('arXiv', async () => parseArxivAtom(await (await request(url)).text()));
  }

  async function fetchPubMed(query) {
    if (offline) return outcome('PubMed', 'offline', offlineItems('PubMed', query));
    const key = env.NCBI_API_KEY ? `&api_key=${encodeURIComponent(env.NCBI_API_KEY)}` : '';
    const base = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils';
    return guarded('PubMed', async () => {
      const search = await (await request(`${base}/esearch.fcgi?db=pubmed&retmode=json&retmax=${MAX_RESULTS}&term=${encodeURIComponent(query)}${key}`)).json();
      const ids = (search.esearchresult && search.esearchresult.idlist) || [];
      if (!ids.length) return [];
      return parsePubmedSummary(await (await request(`${base}/esummary.fcgi?db=pubmed&retmode=json&id=${ids.join(',')}${key}`)).json());
    });
  }

  async function fetchNews(query) {
    if (offline) return outcome('News', 'offline', offlineItems('News', query));
    if (!env.NEWS_API_KEY) return outcome('News', 'skipped', [], 'NEWS_API_KEY not set');
    const url = `https://newsapi.org/v2/everything?pageSize=${MAX_RESULTS}&q=${encodeURIComponent(query)}`;
    return guarded('News', async () => {
      const json = await (await request(url, { headers: { 'X-Api-Key': env.NEWS_API_KEY } })).json();
      return (json.articles || []).map(a => ({ source: 'News', title: a.title || '', summary: a.description || '', url: a.url || null, published: a.publishedAt || null }));
    });
  }

  async function fetchPerplexity(question) {
    if (offline) return outcome('Perplexity', 'offline', offlineItems('Perplexity', question));
    if (!env.PERPLEXITY_API_KEY) return outcome('Perplexity', 'skipped', [], 'PERPLEXITY_API_KEY not set');
    const init = {
      method: 'POST',
      headers: { Authorization: `Bearer ${env.PERPLEXITY_API_KEY}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ model: env.PQN_PERPLEXITY_MODEL || 'sonar', messages: [{ role: 'user', content: question }] })
    };
    return guarded('Perplexity', async () => {
      const json = await (await request('https://api.perplexity.ai/chat/completions', init)).json();
      const content = (json.choices && json.choices[0] && json.choices[0].message && json.choices[0].message.content) || '';
      return content ? [{ source: 'Perplexity', title: question, summary: content, url: null, published: null }] : [];
    });
  }

  return { fetchArxiv, fetchPubMed, fetchNews, fetchPerplexity };
}

module.exports = { createHarvester, parseArxivAtom, parsePubmedSummary };
