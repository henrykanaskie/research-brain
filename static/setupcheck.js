/* research brain: Setup check (Settings, Checks). Every program the app starts, where it was found and where it
 * was looked for (GET /api/programs, app/programs.py: the one finder).
 *
 * A row says only what was seen: "Found: <file> (on your PATH)" or "Not found", never a guess such as "not
 * installed". Two ways to put it right are always there:
 *   Check again   asks your shell for its PATH anew and looks again (POST /api/programs/refresh): for something
 *                 you installed while the app was open
 *   Locate…       you point at the file yourself (this computer's file chooser, or a pasted path); the app uses
 *                 it from then on (PUT /api/programs/<id>), and "Stop using this file" goes back to looking
 * A program that is there and can't start (the sandbox, on a computer that stops it) says so, and why.
 * A version newer than the one research brain was checked with is said, because that is when an AI's own
 * program may have changed under the app.
 * window.__rbSetup = { settingsSection(say), locate(id, say) }: other panels that report a missing program
 * (Agent Video Studio) offer the same Locate.
 */
(() => {
  'use strict';
  const rb = () => window.__rb || null;
  const css = document.createElement('style');
  css.textContent = `
  .su-list { list-style: none; margin: 8px 0 0; padding: 0; border-top: 1px solid var(--rule); }
  .su-list > li { padding: 8px 0; border-bottom: 1px solid var(--rule); display: grid; grid-template-columns: 1fr auto; gap: 2px 12px; align-items: start; }
  .su-name { font: 600 13px/1.4 var(--sans); color: var(--ink); }
  .su-st { font: 12px/1.4 var(--sans); margin-left: 8px; font-weight: 400; }
  .su-st.ok { color: var(--moss); }
  .su-st.no { color: var(--ink-3); }
  .su-sub { grid-column: 1; font: 12.5px/1.5 var(--sans); color: var(--ink-2); overflow-wrap: anywhere; }
  .su-sub code, .su-where code { font: 11.5px/1.5 var(--mono); background: color-mix(in srgb, var(--ink) 5%, transparent); padding: 0 4px; border-radius: 3px; }
  .su-warn { color: var(--ochre); }
  .su-acts { grid-column: 2; grid-row: 1 / span 4; display: flex; flex-direction: column; gap: 4px; align-items: stretch; }
  .su-paste { grid-column: 1 / -1; display: flex; gap: 6px; margin-top: 4px; }
  .su-paste input { flex: 1; min-width: 0; }
  .su-where { margin-top: 10px; font: 12.5px/1.5 var(--sans); color: var(--ink-2); }
  .su-where summary { cursor: pointer; }
  .su-where ul { margin: 6px 0 0; padding-left: 18px; columns: 2; column-gap: 24px; }
  .su-where li { break-inside: avoid; overflow-wrap: anywhere; }
  `;
  document.head.appendChild(css);

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === 'text') e.textContent = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (v === true) e.setAttribute(k, '');
      else if (v !== false && v != null) e.setAttribute(k, v);
    }
    for (const c of kids) if (c != null) e.append(c);
    return e;
  }
  async function call(method, path, body) {
    const app = rb();
    if (app && app.api) return app.api(method, path, body);
    const res = await fetch(path, body ? { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { method });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) { const e = new Error(data.detail || `The request failed (${res.status})`); e.status = res.status; throw e; }
    return data;
  }
  const changed = (data) => window.dispatchEvent(new CustomEvent('rb:programs', { detail: data }));

  /** Point at the file for program `id` yourself. Resolves with the new listing, or null when cancelled or when
   *  this computer has no file chooser (the Settings row then offers a box to paste the path into). */
  async function locate(id, say) {
    const tell = typeof say === 'function' ? say : () => {};
    let picked;
    try { picked = await call('POST', '/api/programs/pick-file'); }
    catch (e) { if (e.status !== 501) tell(e.message, true); return e.status === 501 ? undefined : null; }
    if (!picked || !picked.path) return null;
    return use(id, picked.path, tell);
  }
  async function use(id, path, tell) {
    try {
      const data = await call('PUT', `/api/programs/${encodeURIComponent(id)}`, { path });
      const row = (data.programs || []).find((p) => p.id === id);
      tell(path ? `Using ${path}${row && row.name ? ` for ${row.name}` : ''}.` : 'Looking for it again.');
      changed(data);
      return data;
    } catch (e) { tell(e.message, true); return null; }
  }

  function settingsSection(say) {
    const tell = typeof say === 'function' ? say : () => {};
    const sec = el('section', { class: 'ls-sec', id: 'ls-setup' },
      el('div', { class: 'ls-h', text: 'Setup check' }),
      el('p', { class: 'ls-p', text: 'The programs research brain starts, and where it found each one. It looks where your Terminal looks. If something you installed shows as not found, press Check again, or point at the file yourself with Locate.' }));
    const again = el('button', { class: 'btn', type: 'button', id: 'su-again', text: 'Check again' });
    const list = el('ul', { class: 'su-list', id: 'su-list' });
    const where = el('details', { class: 'su-where', id: 'su-where' });
    sec.append(el('div', { class: 'ls-row' }, again), list, where);
    const pasting = new Set();   // rows whose paste box is open (no file chooser here, or you asked for it)

    function paint(data) {
      list.replaceChildren();
      for (const p of data.programs || []) {
        const li = el('li', { 'data-id': p.id });
        li.append(el('div', { class: 'su-name' }, document.createTextNode(p.name),
          el('span', { class: `su-st ${!p.path ? 'no' : p.problem ? 'su-warn' : 'ok'}`, text: !p.path ? 'not found' : p.problem ? 'found, but it can’t start' : 'found' })));
        if (p.path) {
          li.append(el('div', { class: 'su-sub' }, el('code', { text: p.path }), document.createTextNode(p.how ? ` (${p.how})` : '')));
          if (p.problem) li.append(el('div', { class: 'su-sub su-warn', text: p.problem }));
          if (p.version) {
            li.append(el('div', { class: 'su-sub' + (p.newer ? ' su-warn' : ''), text: p.newer
              ? `Version ${p.version}: newer than ${p.verified}, the version research brain was checked with. If this AI stops working here while it works in Terminal, the fault is research brain’s: update it.`
              : `Version ${p.version}` }));
          }
        } else {
          li.append(el('div', { class: 'su-sub', text: p.what }));
          if (p.get) li.append(el('div', { class: 'su-sub' }, document.createTextNode('To get it: '), el('code', { text: p.get })));
        }
        for (const r of p.refused || []) {
          li.append(el('div', { class: 'su-sub', text: `${r} has the same name but is another program, so it is not used.` }));
        }
        const acts = el('div', { class: 'su-acts' });
        const loc = el('button', { class: 'btn', type: 'button', text: 'Locate…', 'aria-label': `Locate ${p.name}` });
        loc.addEventListener('click', async () => {
          loc.disabled = true;
          const got = await locate(p.id, tell);
          loc.disabled = false;
          if (got === undefined) { pasting.add(p.id); paint(data); }   // no chooser on this computer: paste the path
          else if (got) paint(got);
        });
        acts.append(loc);
        if (p.chosen) {
          acts.append(el('button', { class: 'btn', type: 'button', text: 'Stop using this file', 'aria-label': `Stop using the chosen file for ${p.name}`,
            onclick: async () => { const got = await use(p.id, '', tell); if (got) paint(got); } }));
        }
        li.append(acts);
        if (pasting.has(p.id)) {
          const inp = el('input', { type: 'text', spellcheck: 'false', placeholder: 'The full path of the program', 'aria-label': `Path of ${p.name}` });
          const ok = el('button', { class: 'btn', type: 'button', text: 'Use this file' });
          const go = async () => { if (!inp.value.trim()) return; const got = await use(p.id, inp.value.trim(), tell); if (got) { pasting.delete(p.id); paint(got); } };
          ok.addEventListener('click', go);
          inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); go(); } });
          li.append(el('div', { class: 'su-paste' }, inp, ok));
        }
        list.append(li);
      }
      const open = where.open;
      where.replaceChildren(el('summary', { text: 'Where research brain looks' }),
        el('p', { class: 'ls-p', text: data.shell_note
          ? `Your shell’s own list of folders could not be read (${data.shell_note}), so only the usual install folders are used. A program somewhere else needs Locate.`
          : data.shell ? `The folders your shell (${data.shell}) lists, as Terminal has them, then the usual install folders:` : 'The folders on your account’s PATH, then the usual install folders:' }),
        el('ul', null, ...(data.searched || []).map((d) => el('li', null, el('code', { text: d })))));
      where.open = open;
    }
    async function load(refresh) {
      again.disabled = true;
      try {
        const data = await call(refresh ? 'POST' : 'GET', refresh ? '/api/programs/refresh' : '/api/programs');
        if (!window.RB.later(list, () => load(false))) paint(data);  // (not under a path you are typing)
        if (refresh) tell('Looked again.');
      }
      catch (e) { if (window.RB.typingIn(list)) tell(`Couldn’t check. ${e.message}`, true); else list.replaceChildren(el('li', null, el('div', { class: 'su-sub', text: `Couldn’t check. ${e.message}` }))); }
      again.disabled = false;
    }
    again.addEventListener('click', async () => { await load(true); changed(null); });
    load(false);
    return sec;
  }

  window.__rbSetup = { settingsSection, locate };
})();
