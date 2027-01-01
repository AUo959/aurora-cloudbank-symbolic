/* Personal Access Terminal page. It shows recorded delivery states and never guesses a reply. */
'use strict';

const $ = (id) => document.getElementById(id);
const PRESENCE = { '/available': 'Available', '/dnd': 'DND', '/invisible': 'Invisible' };
const HELP = '/switch name, /mesh message, /aurora message, /arbitrate reason, /hail name, /available, /dnd, /invisible, /status';
const REFRESH_MS = 3000;

const channelName = (name) => (name === '#mesh' ? 'Whole mesh' : name);

class Terminal {
    me = null;
    people = [];
    line = null;
    drawn = {};
    hailed = new Set();
    pending = null;
    drafts = new Map();
    sending = false;
    refreshCount = 0;
    appliedRefresh = 0;

    constructor() {
        this.login = new MeshLogin($('loginForm'));
        $('feed').tabIndex = 0; // The feed scrolls, so it must be reachable by keyboard.
        this.bind();
    }

    bind() {
        $('composer').addEventListener('submit', (event) => { event.preventDefault(); this.submit(); });
        $('text').addEventListener('keydown', (event) => {
            if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) { this.submit(); }
        });
        $('filter').addEventListener('input', () => this.drawLines());
        $('hail').addEventListener('click', () => this.attempt(() => this.hail()));
        $('signOut').addEventListener('click', () => this.login.signOut());
        $('openGroup').addEventListener('click', () => this.openGroup());
        $('closeGroup').addEventListener('click', () => $('privateGroup').close());
        $('groupForm').addEventListener('submit', (event) => { event.preventDefault(); void this.createGroup(); });
        $('openDesign').addEventListener('click', () => this.openDesign());
        $('closeDesign').addEventListener('click', () => $('design').close());
        $('designForm').addEventListener('submit', (event) => { event.preventDefault(); void this.saveDesign(); });
        $('closeReason').addEventListener('click', () => $('reason').close());
        $('reasonForm').addEventListener('submit', (event) => { event.preventDefault(); void this.confirmControl(); });
        $('presence').addEventListener('change', (event) => this.attempt(() => this.setPresence(event.target.value)));
        document.querySelectorAll('.tabs button').forEach((tab) => {
            tab.addEventListener('click', () => this.show(tab.dataset.tab));
        });
    }

    async start() {
        try {
            this.me = await this.login.request('/api/pat/me');
        } catch (error) {
            $('ownerMeta').textContent = error.message;
            return;
        }
        this.line = { kind: 'person', id: this.me.active_line.terminal_id, name: this.me.active_line.display_name };
        this.applyDesign(this.me.preferences);
        await this.refresh();
        setInterval(() => { if (!document.hidden) { void this.refresh(); } }, REFRESH_MS);
    }

    async attempt(work) {
        try {
            this.notify('');
            await work();
            await this.refresh();
        } catch (error) {
            this.notify(error.message);
        }
    }

    notify(text) { $('notice').textContent = text; }

    show(panel) {
        document.querySelector('.deck').dataset.show = panel;
        document.querySelectorAll('.tabs button').forEach((tab) => {
            tab.toggleAttribute('aria-current', false);
            if (tab.dataset.tab === panel) { tab.setAttribute('aria-current', 'true'); }
        });
    }

    /* Redraw only when the data changed, so focus and scrolling survive a refresh. */
    changed(name, value) {
        const next = JSON.stringify(value);
        const isNew = this.drawn[name] !== next;
        this.drawn[name] = next;
        return isNew;
    }

    async refresh() {
        const line = this.line;
        const refresh = ++this.refreshCount;
        const talk = line.kind === 'channel'
            ? `/api/pat/channel?name=${encodeURIComponent(line.id)}`
            : `/api/pat/conversation?other=${encodeURIComponent(line.id)}`;
        try {
            const [me, directory, digest, health, preview, sent, feed] = await Promise.all([
                '/api/pat/me', '/api/pat/directory', '/api/pat/digest', '/api/pat/health',
                '/api/pat/memory-preview', '/api/pat/outbox', talk,
            ].map((path) => this.login.request(path)));
            if (line !== this.line || refresh < this.appliedRefresh) { return; }
            this.appliedRefresh = refresh;
            this.me = me;
            this.people = directory.terminals;
            this.drawHeader();
            this.drawLines();
            this.drawFeed(feed.messages, sent.items);
            this.drawDigest(digest);
            this.drawThreads(preview);
            this.drawHealth(health, digest);
        } catch (error) {
            if (line === this.line && refresh >= this.appliedRefresh) {
                this.notify(`Not refreshed: ${error.message}`);
            }
        }
    }

    drawHeader() {
        const { me } = this;
        $('owner').textContent = me.display_name;
        const place = me.segment === 'ground' ? 'Ground terminal, 5 light-seconds out' : 'Station terminal';
        $('ownerMeta').textContent = [place, me.preferences.signature].filter(Boolean).join(' · ');
        const chosen = document.querySelector(`#presence input[value="${me.availability}"]`);
        if (chosen) { chosen.checked = true; }
        const { cutoff, arbitrations } = me.controls;
        $('alarm').hidden = !cutoff && !arbitrations.length;
        $('alarm').textContent = cutoff
            ? `Emergency cutoff engaged: ${cutoff.reason}. No messages are being sent or delivered.`
            : arbitrations.map((item) => `Arbitration open: ${item.reason}. Only P1 traffic and lines to Aurora are moving.`).join(' ');
    }

    lineKey(line) { return `${line.kind}:${line.id}`; }

    select(line) {
        const before = this.lineKey(this.line);
        const after = this.lineKey(line);
        if (before !== after) {
            const composer = $('text');
            if (composer.value || this.pending) {
                this.drafts.set(before, { text: composer.value, pending: this.pending });
            } else {
                this.drafts.delete(before);
            }
            const saved = this.drafts.get(after);
            composer.value = saved?.text || '';
            this.pending = saved?.pending || null;
            this.drafts.delete(after);
        }
        this.line = line;
        this.drawFeed([], []);
        this.drawLines();
        this.notify('');
        this.show('talk');
        void this.refresh();
        $('text').focus();
    }

    drawLines() {
        if (!this.me || !this.line) { return; }
        const wanted = $('filter').value.trim().toLowerCase();
        const people = this.people.filter((item) => item.terminal_id !== this.me.terminal_id
            && `${item.display_name} ${item.role}`.toLowerCase().includes(wanted));
        const { channels, private_groups: groups } = this.me;
        if (!this.changed('lines', [this.line, people, channels, groups])) { return; }
        $('channels').replaceChildren(
            ...channels.map((name) => this.lineButton(this.channelLine(name), '')),
            ...groups.map((group) => this.lineButton(this.channelLine(group.channel), 'Private group')),
        );
        $('people').replaceChildren(...people.map((item) => this.lineButton(
            { kind: 'person', id: item.terminal_id, name: item.display_name }, item.availability,
        )));
        if (!people.length) { $('people').append(el('p', { class: 'empty' }, 'Nobody matches that name.')); }
    }

    channelLine(channel) {
        const group = this.me.private_groups.find((item) => item.channel === channel);
        return { kind: 'channel', id: channel, name: group?.name || channelName(channel) };
    }

    openGroup() {
        if (!this.me) { return; }
        const form = $('groupForm');
        form.reset();
        form.querySelector('[data-error]').textContent = '';
        form.elements.members.replaceChildren(...this.people
            .filter((item) => item.terminal_id !== this.me.terminal_id)
            .map((item) => el('option', { value: item.terminal_id }, item.display_name)));
        $('privateGroup').showModal();
    }

    async createGroup() {
        const form = $('groupForm');
        const error = form.querySelector('[data-error]');
        const members = Array.from(form.elements.members.selectedOptions, (option) => option.value);
        const submit = form.querySelector('button[type="submit"]');
        error.textContent = '';
        submit.disabled = true;
        try {
            const group = await this.login.request('/api/pat/private-groups', 'POST', {
                name: form.elements.groupName.value, members,
            });
            $('privateGroup').close();
            if (!this.me.private_groups.some((item) => item.channel === group.channel)) {
                this.me.private_groups.push(group);
            }
            this.select(this.channelLine(group.channel));
        } catch (failure) {
            error.textContent = failure.message;
        } finally {
            submit.disabled = false;
        }
    }

    lineButton(line, note) {
        const current = line.kind === this.line.kind && line.id === this.line.id;
        return el('button', {
            type: 'button', class: 'line', 'aria-current': current ? 'true' : false, onclick: () => this.select(line),
        }, line.name, el('small', {}, note === 'Available' ? '' : note));
    }

    drawFeed(messages, sent) {
        const { line } = this;
        $('lineName').textContent = line.name;
        const person = this.people.find((item) => item.terminal_id === line.id);
        const group = this.me.private_groups.find((item) => item.channel === line.id);
        const roster = group?.members.map((id) => this.people.find((item) => item.terminal_id === id)?.display_name || id);
        $('lineMeta').textContent = group ? `Private group · ${roster.join(', ')}`
            : line.kind === 'channel' ? 'Group channel. People are pinged when you name them.'
            : [person?.role?.startsWith('ORION.') ? '' : person?.role, person?.availability].filter(Boolean).join(' · ');
        $('hail').hidden = line.kind === 'channel';
        const mine = sent.filter((item) => (line.kind === 'channel'
            ? item.channel === line.id
            : !item.channel && item.deliveries.some((delivery) => delivery.recipient_terminal === line.id)));
        const all = new Map([...messages, ...mine].map((item) => [item.message_id, item]));
        const ordered = [...all.values()].sort((a, b) => a.created_at.localeCompare(b.created_at)).slice(-100);
        if (!this.changed('feed', [line, ordered])) { return; }
        const feed = $('feed');
        const following = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 60;
        feed.replaceChildren(...ordered.map((item) => this.entry(item)));
        if (!ordered.length) {
            feed.append(el('li', { class: 'empty' }, `No messages with ${line.name} yet. What you send stays marked queued until it reaches them.`));
        }
        if (following || ordered.at(-1)?.sender_terminal === this.me.terminal_id) { feed.scrollTop = feed.scrollHeight; }
    }

    entry(item) {
        const mine = item.sender_terminal === this.me.terminal_id;
        const time = new Date(item.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        return el('li', { class: mine ? 'entry mine' : 'entry' },
            el('header', {},
                el('strong', {}, mine ? 'You' : item.sender_label),
                item.priority === 'P1' ? el('span', { class: 'urgent' }, 'P1 emergency') : null,
                item.kind === 'hail' ? el('span', {}, 'Hail') : null,
                item.relayed_by ? el('span', { class: 'soft' }, `relayed by ${item.relayed_by}`) : null,
                el('time', { class: 'soft', datetime: item.created_at }, time)),
            el('div', { class: 'body' }, item.content),
            mine && item.deliveries ? this.receipt(item.deliveries) : null);
    }

    receipt(deliveries) {
        if (deliveries.length === 1) {
            const [{ state, reason }] = deliveries;
            const why = ['accepted', 'answered', ''].includes(reason) ? '' : `: ${reason}`;
            return el('p', { class: state === 'queued' ? 'receipt hold' : 'receipt' }, `${state}${why}`);
        }
        const counts = {};
        deliveries.forEach(({ state }) => { counts[state] = (counts[state] || 0) + 1; });
        return el('p', { class: 'receipt' }, Object.entries(counts).map(([state, total]) => `${total} ${state}`).join(', '));
    }

    drawDigest(digest) {
        const count = digest.now.length + digest.needs_reply.length;
        $('tabCount').textContent = count ? ` (${count})` : '';
        this.ring(digest.now);
        if (!this.changed('digest', digest)) { return; }
        this.fillCards('now', digest.now, 'Nothing urgent.');
        this.fillCards('needsReply', digest.needs_reply, 'Nothing is waiting on you.');
        this.fillCards('ambient', digest.ambient.slice(0, 20), 'No unread group traffic.');
        if (digest.held) {
            $('now').prepend(el('p', { class: 'hold' }, `${digest.held} held until you are available.`));
        }
    }

    fillCards(id, records, emptyText) {
        $(id).replaceChildren(...records.map(({ message, delivery }) => el('article', { class: 'card' },
            el('strong', {}, message.sender_label),
            message.priority === 'P1' ? el('span', { class: 'urgent' }, ' P1 emergency') : null,
            el('span', { class: 'soft' }, ` ${(message.channel ? this.channelLine(message.channel).name : (message.kind === 'hail' ? 'hail' : 'direct'))}${delivery.state === 'deferred' ? ', deferred' : ''}`),
            el('p', {}, message.content),
            el('div', { class: 'actions' },
                el('button', { type: 'button', class: 'quiet', onclick: () => this.open(message) }, 'Reply'),
                el('button', { type: 'button', class: 'quiet', onclick: () => this.act(message, 'acknowledge') }, 'Seen'),
                delivery.state === 'deferred' ? null
                    : el('button', { type: 'button', class: 'quiet', onclick: () => this.act(message, 'defer') }, 'Later')))));
        if (!records.length) { $(id).append(el('p', { class: 'empty' }, emptyText)); }
    }

    open(message) {
        this.select(message.channel
            ? this.channelLine(message.channel)
            : { kind: 'person', id: message.sender_terminal, name: message.sender_label });
        if ($('text').value && this.pending?.message_id !== message.message_id) {
            this.notify('Send or clear the existing draft before replying to a different message.');
            return;
        }
        this.pending = message;
        this.notify(`Replying to ${message.sender_label}: ${message.content.slice(0, 80)}`);
    }

    act(message, action) {
        const body = action === 'defer' ? { reason: 'will answer later' } : undefined;
        return this.attempt(() => this.login.request(`/api/pat/messages/${message.message_id}/${action}`, 'POST', body));
    }

    drawThreads(preview) {
        if (!this.changed('threads', preview)) { return; }
        $('threads').replaceChildren(...preview.threads.map((item) => el('button', {
            type: 'button', class: 'line thread',
            onclick: () => this.select({ kind: 'person', id: item.terminal_id, name: item.with }),
        }, item.with, el('small', {}, `${item.last_from}: ${item.excerpt}`))));
        if (!preview.threads.length) { $('threads').append(el('p', { class: 'empty' }, 'Your threads will be listed here.')); }
    }

    drawHealth(health, digest) {
        const states = health.deliveries_by_state;
        const rows = {
            'Terminals reachable': health.terminals_reachable,
            'Live replies': health.live_replies_available ? 'on' : 'off',
            'Queued on the mesh': states.queued || 0,
            'Answered on the mesh': states.responded || 0,
            'Yours still queued': digest.awaiting_others.queued || 0,
        };
        $('health').replaceChildren(...Object.entries(rows).flatMap(([name, value]) => [el('dt', {}, name), el('dd', {}, String(value))]));
        this.drawControls(health);
    }

    drawControls(health) {
        if (!this.me.can_control || !this.changed('controls', health.arbitrations.concat(health.cutoff || []))) { return; }
        $('controls').replaceChildren(
            health.cutoff
                ? el('button', { type: 'button', onclick: () => this.control('cutoff/release', 'What was resolved?') }, 'Release cutoff')
                : el('button', { type: 'button', class: 'quiet', onclick: () => this.control('cutoff', 'Why stop all mesh traffic?') }, 'Emergency cutoff'),
            ...health.arbitrations.map((item) => el('button', {
                type: 'button', class: 'quiet',
                onclick: () => this.control(`arbitration/${item.control_id}/resolve`, `How was "${item.reason}" resolved?`),
            }, `Resolve: ${item.reason.slice(0, 40)}`)),
        );
    }

    control(path, question) {
        $('reasonTitle').textContent = question;
        $('reasonForm').reset();
        this.controlPath = path;
        $('reason').showModal();
    }

    async confirmControl() {
        const reason = $('reasonForm').elements.reason.value.trim();
        $('reason').close();
        await this.attempt(() => this.login.request(`/api/pat/control/${this.controlPath}`, 'POST', { reason }));
    }

    async setPresence(availability) {
        await this.login.request('/api/pat/me/availability', 'PUT', { availability });
    }

    submit() {
        const composer = $('text');
        const draft = composer.value;
        const text = draft.trim();
        if (!text || !this.line || this.sending) { return; }
        const line = this.line;
        const key = this.lineKey(line);
        const pending = this.pending;
        this.sending = true;
        void this.attempt(async () => {
            try {
                let selected;
                if (text.startsWith('/')) {
                    selected = await this.command(text);
                } else if (pending && !text.startsWith('{{')) {
                    await this.login.request(`/api/pat/messages/${pending.message_id}/reply`, 'POST', { text });
                } else {
                    selected = await this.send(text);
                }
                if (this.lineKey(this.line) === key && composer.value === draft && this.pending === pending) {
                    composer.value = '';
                    this.pending = null;
                }
                const saved = this.drafts.get(key);
                if (saved?.text === draft && saved.pending === pending) { this.drafts.delete(key); }
                if (selected && line === this.line && !composer.value) { this.select(selected); }
            } finally {
                this.sending = false;
            }
        });
    }

    async send(text, extra = {}) {
        const addressed = text.startsWith('{{');
        const privateGroup = this.me.private_groups.some((item) => item.channel === this.line.id);
        const line = addressed && !privateGroup ? {} : this.lineTarget();
        const sent = await this.login.request('/api/pat/messages', 'POST', {
            text, ...line, priority: $('priority').value, request_class: $('requestClass').value,
            via_aurora: $('viaAurora').checked, request_id: crypto.randomUUID?.() || `${Date.now()}`, ...extra,
        });
        return addressed ? this.lineOf(sent.messages.at(-1)) : undefined;
    }

    lineTarget() {
        return this.line.kind === 'channel' ? { channel: this.line.id } : { to: this.line.id };
    }

    lineOf(message) {
        if (message.channel) { return this.channelLine(message.channel); }
        if (message.deliveries.length !== 1) { return this.line; }
        const [only] = message.deliveries;
        return { kind: 'person', id: only.recipient_terminal, name: only.recipient_name };
    }

    hail(name = this.line.id) {
        return this.send('Hailing you.', { to: name, channel: null, kind: 'hail' });
    }

    async command(text) {
        const [name, ...rest] = text.split(/\s+/);
        const words = rest.join(' ');
        if (PRESENCE[name]) { return this.setPresence(PRESENCE[name]); }
        if (name === '/status') { return this.show('attention'); }
        const withWords = new Map([
            ['/mesh', () => this.send(`{{@mesh ::: ${words}}}`)],
            ['/aurora', () => this.send(`{{@agent.Aurora ::: ${words}}}`)],
            ['/arbitrate', () => this.send(`{{@mesh ::: Arbitration required: ${words}}}`)],
            ['/hail', () => this.hail(words)],
            ['/switch', () => this.switchTo(words)],
        ]);
        if (!words || !withWords.has(name)) { throw new Error(`Commands: ${HELP}`); }
        return withWords.get(name)();
    }

    switchTo(words) {
        const found = this.people.find((item) => item.display_name.toLowerCase().includes(words.toLowerCase()));
        if (!found) { throw new Error(`Nobody is listed as "${words}".`); }
        this.select({ kind: 'person', id: found.terminal_id, name: found.display_name });
    }

    /* A tone for hails and P1 traffic that arrived since the last refresh. */
    ring(records) {
        const fresh = records.filter(({ message }) => !this.hailed.has(message.message_id));
        fresh.forEach(({ message }) => this.hailed.add(message.message_id));
        const tone = this.me.preferences.hail_tone;
        if (!fresh.length || tone === 'silent' || !window.AudioContext) { return; }
        this.audio ||= new AudioContext();
        const [oscillator, gain, at] = [this.audio.createOscillator(), this.audio.createGain(), this.audio.currentTime];
        oscillator.frequency.setValueAtTime(tone === 'low' ? 330 : 880, at);
        oscillator.frequency.linearRampToValueAtTime(tone === 'low' ? 262 : 1320, at + 0.18);
        gain.gain.setValueAtTime(0.12, at);
        gain.gain.exponentialRampToValueAtTime(0.001, at + 0.35);
        oscillator.connect(gain).connect(this.audio.destination);
        oscillator.start(at);
        oscillator.stop(at + 0.36);
    }

    applyDesign(design) {
        document.body.dataset.theme = design.theme;
        document.body.dataset.layout = design.layout;
        document.body.dataset.contrast = design.high_contrast ? 'high' : 'normal';
        document.body.dataset.motion = design.reduced_motion ? 'reduced' : 'full';
        document.documentElement.style.setProperty('--scale', design.text_scale);
    }

    openDesign() {
        if (!this.me) { return; }
        const fields = $('designForm').elements;
        for (const [name, value] of Object.entries(this.me.preferences)) {
            if (typeof value === 'boolean') { fields[name].checked = value; } else { fields[name].value = Array.isArray(value) ? value.join(', ') : value; }
        }
        $('design').showModal();
    }

    async saveDesign() {
        const fields = $('designForm').elements;
        const design = {
            theme: fields.theme.value, layout: fields.layout.value, text_scale: Number(fields.text_scale.value),
            hail_tone: fields.hail_tone.value, high_contrast: fields.high_contrast.checked,
            reduced_motion: fields.reduced_motion.checked, signature: fields.signature.value.trim(),
            focus_terms: fields.focus_terms.value.split(',').map((term) => term.trim()).filter(Boolean),
        };
        try {
            this.applyDesign(await this.login.request('/api/pat/me/preferences', 'PUT', design));
            $('design').close();
            await this.refresh();
        } catch (error) {
            $('designForm').querySelector('[data-error]').textContent = error.message;
        }
    }
}

void new Terminal().start(); // start() reports its own failures on the page.
