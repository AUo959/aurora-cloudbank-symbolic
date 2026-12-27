/* Login and authenticated requests shared by the chamber and the Personal Access Terminal. */
'use strict';

class MeshLogin {
    token = sessionStorage.getItem('mesh-token') || '';
    csrf = '';
    csrfExpires = 0;
    waiting = [];

    constructor(form) {
        this.form = form;
        this.error = form.querySelector('[data-error]');
        form.addEventListener('submit', (event) => {
            event.preventDefault();
            this.submit().catch((error) => { this.error.textContent = `Login did not go through: ${error.message}`; });
        });
    }

    async submit() {
        this.error.textContent = '';
        const response = await fetch('/api/auth/token', { method: 'POST', body: new URLSearchParams(new FormData(this.form)) });
        if (!response.ok) {
            this.error.textContent = response.status === 401
                ? 'That username and password were not accepted.'
                : `Login is not available (${response.status}). Check that the server has users configured.`;
            return;
        }
        this.token = (await response.json()).access_token;
        sessionStorage.setItem('mesh-token', this.token);
        this.form.reset();
        this.form.closest('dialog').close();
        this.waiting.splice(0).forEach((resolve) => resolve());
    }

    ask() {
        const dialog = this.form.closest('dialog');
        if (!dialog.open) {
            dialog.showModal();
        }
        return new Promise((resolve) => this.waiting.push(resolve));
    }

    signOut() {
        this.token = '';
        sessionStorage.removeItem('mesh-token');
        location.reload();
    }

    async csrfToken() {
        if (Date.now() > this.csrfExpires) {
            const issued = await (await fetch('/api/csrf-token')).json();
            this.csrf = issued.csrf_token;
            this.csrfExpires = Date.now() + (issued.expires_in_seconds - 30) * 1000;
        }
        return this.csrf;
    }

    /* Send a request as the logged-in user, asking for a login first when there is none. */
    async request(path, method = 'GET', body = undefined) {
        if (!this.token) {
            await this.ask();
        }
        const response = await this.send({ path, method, body });
        if (response.status === 401) {
            this.token = '';
            await this.ask();
            return this.request(path, method, body);
        }
        const answer = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(this.explain(answer.detail) || `The server answered ${response.status}.`);
        }
        return answer;
    }

    explain(detail) {
        return Array.isArray(detail) ? detail.map((item) => item.msg).join('; ') : detail;
    }

    /* Send the login only to this server's own API, whatever path was asked for. */
    async send({ path, method, body }) {
        const address = new URL(path, location.origin);
        if (address.origin !== location.origin || !address.pathname.startsWith('/api/')) {
            throw new Error('That address is not part of this server.');
        }
        const headers = { Authorization: `Bearer ${this.token}` };
        if (method !== 'GET') {
            headers['X-CSRF-Token'] = await this.csrfToken();
            headers['Content-Type'] = 'application/json';
        }
        return fetch(address, { method, headers, body: body && JSON.stringify(body) });
    }
}

/* Build an element. Text always goes in as text, so a message can never become markup. */
function el(tag, attributes = {}, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attributes)) {
        if (name.startsWith('on')) {
            node.addEventListener(name.slice(2), value);
        } else if (value !== false && value !== null && value !== undefined) {
            node.setAttribute(name, value === true ? '' : value);
        }
    }
    node.append(...children.filter((child) => child !== null && child !== undefined));
    return node;
}
