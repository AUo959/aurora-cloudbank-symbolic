import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

const script = readFileSync(new URL('../../src/interfaces/pat.js', import.meta.url), 'utf8');
const privateLine = { kind: 'channel', id: '#pat-private-watch', name: 'Night watch' };
const publicLine = { kind: 'channel', id: '#mesh', name: 'Whole mesh' };

function terminal() {
    const values = new Map();
    const document = {
        getElementById(id) {
            if (!values.has(id)) {
                values.set(id, {
                    value: '', textContent: '', addEventListener() {}, focus() {},
                });
            }
            return values.get(id);
        },
        querySelectorAll: () => [],
    };
    const Terminal = runInNewContext(script.replace(/^void new Terminal\(\).*$/m, '') + '\nTerminal', {
        document, MeshLogin: class {}, crypto: { randomUUID: () => 'test-request' },
    });
    const pat = new Terminal();
    pat.me = { private_groups: [{ channel: privateLine.id, name: privateLine.name }] };
    pat.line = privateLine;
    pat.drawLines = () => {};
    pat.show = () => {};
    return { pat, composer: document.getElementById('text') };
}

test('switching from a private group renders the new line and leaves the old draft behind', () => {
    const { pat, composer } = terminal();
    const drawnLines = [];
    pat.drawFeed = (messages) => drawnLines.push([pat.line.id, messages.length]);
    pat.refresh = () => {};
    composer.value = 'Private unfinished note';

    pat.select(publicLine);
    assert.equal(pat.line.id, publicLine.id);
    assert.equal(composer.value, '');
    assert.equal(drawnLines[0][0], publicLine.id);
    assert.equal(drawnLines[0][1], 0);

    composer.value = 'Public draft';
    pat.select(privateLine);
    assert.equal(composer.value, 'Private unfinished note');
    pat.select(publicLine);
    assert.equal(composer.value, 'Public draft');
});

test('an unaddressed brace block carries the selected private channel as its fallback', async () => {
    const { pat } = terminal();
    pat.login.request = async (path, method, body) => {
        assert.equal(path, '/api/pat/messages');
        assert.equal(method, 'POST');
        assert.equal(body.text, '{{Private note}}');
        assert.equal(body.channel, privateLine.id);
        return { messages: [{ channel: privateLine.id }] };
    };

    const line = await pat.send('{{Private note}}');
    assert.equal(line.id, privateLine.id);
    assert.equal(line.name, privateLine.name);
});

test('a late private feed never draws on the public line', async () => {
    const { pat } = terminal();
    const feeds = [];
    let finishPrivate;
    const oldFeed = new Promise((resolve) => { finishPrivate = resolve; });
    pat.login.request = (path) => {
        if (path.includes(encodeURIComponent(privateLine.id))) { return oldFeed; }
        if (path.startsWith('/api/pat/channel')) { return { messages: ['public'] }; }
        return { items: [], terminals: [] };
    };
    pat.drawFeed = (messages) => feeds.push([...messages]);
    pat.drawHeader = pat.drawDigest = pat.drawThreads = pat.drawHealth = () => {};

    const previous = pat.refresh();
    pat.line = publicLine;
    await pat.refresh();
    finishPrivate({ messages: ['private'] });
    await previous;

    assert.deepEqual(feeds, [['public']]);
});

test('opening a different private reply preserves and submits the restored original draft', async () => {
    const { pat, composer } = terminal();
    pat.drawFeed = pat.refresh = () => {};
    const reply = { message_id: 'original-message' };
    const requests = [];
    pat.login.request = async (path, method, body) => { requests.push([path, method, body.text]); };
    let submission;
    pat.attempt = (work) => { submission = work(); };
    pat.pending = reply;
    composer.value = 'Private answer';

    pat.select(publicLine);
    assert.equal(pat.pending, null);
    const notices = [];
    pat.notify = (message) => notices.push(message);
    pat.open({
        message_id: 'different-message', channel: privateLine.id, sender_label: 'Archy', content: 'Next watch',
    });
    assert.match(notices.at(-1), /send or clear the existing draft/i);
    assert.equal(pat.pending, reply);
    assert.equal(composer.value, 'Private answer');
    pat.submit();
    await submission;

    assert.deepEqual(requests, [['/api/pat/messages/original-message/reply', 'POST', 'Private answer']]);
    assert.equal(composer.value, '');
    assert.equal(pat.pending, null);
    pat.select(publicLine);
    pat.select(privateLine);
    assert.equal(composer.value, '');
    assert.equal(pat.pending, null);
});
