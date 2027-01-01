/* research_brain — Library settings: profile, profiles, open-access PDFs, export/import of the whole
 * library, and keeping UI state in the library (vault/state/ui.json) instead of only in this browser.
 *
 * Loaded after app.js. Registers commands (General / Library groups); adds "Library settings" to the
 * View menu and a small profile label next to the brand when the profile isn't "default".
 * Endpoints: /api/library, /api/profiles(/switch), /api/settings, /api/ui-state, /api/vault/export(/plan),
 * /api/vault/passphrase, /api/vault/import, /api/library/move-legacy, /api/agents, /api/agents/active (see API.md).
 */
(() => {
  'use strict';
  const rb = () => window.__rb || null;

  const CSS = `
  .ls-card { width: min(820px, 100%); height: min(680px, calc(100vh - 48px)); max-height: calc(100vh - 48px); display: flex; flex-direction: column; overflow: hidden; padding: 0; }
  .ls-top { flex: none; background: var(--sheet); padding: 16px 22px 12px; border-bottom: 1px solid var(--rule); }
  .ls-titlebar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .ls-titlebar .modal-title { flex: 1; margin: 0; }
  .ls-search { width: min(220px, 100%); height: 30px; padding: 0 10px; font: 13px var(--sans); }
  .ls-body { display: flex; flex: 1; min-height: 0; overflow: hidden; }
  .ls-tabs { display: flex; flex-direction: column; gap: 2px; width: 172px; flex: none; padding: 12px 10px; border-right: 1px solid var(--rule); overflow-y: auto; }
  .ls-tab { all: unset; box-sizing: border-box; cursor: pointer; font: 13px/1.35 var(--sans); color: var(--ink-2); padding: 7px 10px; border-radius: 5px; text-align: left; white-space: nowrap; }
  .ls-tab:hover { color: var(--ink); background: color-mix(in srgb, var(--ink) 5%, transparent); }
  .ls-tab:focus-visible { outline: 2px solid color-mix(in srgb, var(--ink) 35%, transparent); outline-offset: -2px; }
  .ls-tab.on { color: var(--ink); font-weight: 500; background: color-mix(in srgb, var(--ink) 8%, transparent); box-shadow: inset 2px 0 0 var(--red); }
  .ls-tabs.searching .ls-tab { color: var(--ink-3); }
  .ls-tabs.searching .ls-tab.has-hits { color: var(--ink); }
  .ls-main { flex: 1; min-width: 0; overflow-y: auto; padding: 14px 22px 18px; }
  .ls-panel { padding-top: 0; }
  .ls-panel > .ls-sec:not([hidden]) ~ .ls-sec:not([hidden]) { border-top: 1px solid var(--rule); margin-top: 16px; padding-top: 14px; }
  .ls-panel > .ls-sec { border-top: 0; margin-top: 0; padding-top: 0; }
  .ls-empty { color: var(--ink-2); font-size: 13px; margin: 18px 0; }
  @media (max-width: 640px) {
    .ls-card { height: auto; }
    .ls-search { width: 100%; }
    .ls-body { flex-direction: column; }
    .ls-tabs { flex-direction: row; width: auto; border-right: 0; border-bottom: 1px solid var(--rule); overflow-x: auto; overflow-y: hidden; padding: 8px 14px; gap: 4px; }
    .ls-tab.on { box-shadow: inset 0 -2px 0 var(--red); }
  }
  .ls-card .modal-title { font-family: var(--display, var(--serif)); }
  .ls-sec { border-top: 1px solid var(--rule); margin-top: 16px; padding-top: 14px; }
  .ls-sec:first-of-type { border-top: 0; margin-top: 8px; padding-top: 0; }
  .ls-h { font: 600 12px/1.4 var(--sans); color: var(--ink); letter-spacing: .01em; margin-bottom: 6px; }
  .ls-p { font: 12.5px/1.55 var(--sans); color: var(--ink-2); margin: 4px 0 8px; }
  .ls-p.ls-warn { color: var(--red); }
  .vx-card { width: min(480px, 100%); }
  .vx-card .modal-text { margin: 0 0 8px; }
  .vx-field { display: block; margin-top: 10px; font: 12.5px/1.4 var(--sans); color: var(--ink-2); }
  .vx-field input { display: block; box-sizing: border-box; width: 100%; height: 32px; margin-top: 4px; padding: 0 10px;
    font: 13px/1.45 var(--sans); color: var(--ink); background: var(--sheet); border: 1px solid var(--rule); border-radius: var(--r); }
  .vx-field input:focus { outline: none; border-color: var(--ink-2); box-shadow: 0 0 0 3px color-mix(in srgb, var(--ink) 7%, transparent); }
  .vx-note { font: 12.5px/1.5 var(--sans); color: var(--ink-2); margin: 10px 0 0; }
  .vx-err { font: 12.5px/1.5 var(--sans); color: var(--red); margin: 8px 0 0; min-height: 1.5em; }
  .ls-linked-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; padding: 8px 0; border-top: 1px solid var(--rule); flex-wrap: wrap; }
  #ls-linked { margin-top: 16px; }
  .ls-p.ls-hint { color: var(--ink-3); margin-top: -4px; }
  .ls-row + .ls-p.ls-hint { margin-top: 8px; }
  .ls-path { font: 11.5px/1.5 var(--mono); color: var(--ink); background: var(--ground); padding: 6px 9px;
    border-radius: 3px; overflow-wrap: anywhere; user-select: all; }
  .ls-row { display: flex; gap: 8px; align-items: center; margin-top: 8px; flex-wrap: wrap; }
  .ls-row input[type=text], .ls-row input[type=email] { flex: 1; min-width: 160px; height: 30px; padding: 0 9px;
    border: 1px solid var(--rule); border-radius: 3px; background: var(--sheet); color: var(--ink); font: 13px var(--sans); }
  .ls-row input:focus-visible { outline: 2px solid color-mix(in srgb, var(--ink) 35%, transparent); outline-offset: 1px; }
  .ls-check { display: flex; gap: 8px; align-items: flex-start; font: 13px/1.45 var(--sans); color: var(--ink); cursor: pointer; margin-top: 6px; }
  .ls-check input[type=radio] { flex: none; }
  .ls-check input { accent-color: var(--ink); margin: 2px 0 0; }
  .ls-profiles { list-style: none; margin: 4px 0 0; padding: 0; }
  .ls-profiles li { display: flex; align-items: center; gap: 10px; padding: 6px 0; border-bottom: 1px solid var(--rule); font: 13px var(--sans); }
  .ls-profiles li:last-child { border-bottom: 0; }
  .ls-profiles .nm { color: var(--ink); font-weight: 500; }
  .ls-profiles .n { color: var(--ink-3); font-size: 12px; }
  .ls-profiles .cur { color: var(--red); font-size: 11.5px; }
  .ls-profiles .grow { flex: 1; }
  /* what just happened, above the Done button and outside what scrolls: in view wherever you are in Settings */
  .ls-msg { flex: none; max-height: 40vh; overflow-y: auto; padding: 8px 22px; border-top: 1px solid var(--rule); font: 12.5px/1.5 var(--sans); color: var(--ink-2); }
  .ls-msg:empty { display: none; }
  .ls-usage { display: grid; grid-template-columns: repeat(7, 1fr); gap: 6px; align-items: end; height: 76px; margin: 10px 0 4px; }
  .ls-usage .b { display: flex; flex-direction: column; justify-content: flex-end; align-items: stretch; height: 100%; gap: 3px; }
  .ls-usage .stack { display: flex; flex-direction: column; min-height: 1px; border-radius: 1px 1px 0 0; overflow: hidden; }
  .ls-usage .stack.zero { background: var(--rule); }
  .ls-usage .bar { background: var(--ink); min-height: 1px; }
  .ls-usage .bar.rcv { background: var(--machine); }
  .ls-usage-key { font: 11.5px/1.4 var(--sans); color: var(--ink-2); margin: 2px 0 4px; }
  .ls-usage-key .k { display: inline-block; width: 9px; height: 9px; border-radius: 2px; background: var(--ink); vertical-align: -1px; margin-left: 6px; }
  .ls-usage-key .k:first-child { margin-left: 0; }
  .ls-usage-key .k.rcv { background: var(--machine); }
  .ls-usage .d { font: 10.5px/1 var(--sans); color: var(--ink-3); text-align: center; font-variant-numeric: tabular-nums; }
  .ls-usage-sum { font: 12.5px/1.5 var(--sans); color: var(--ink); font-variant-numeric: tabular-nums; }
  .ls-usage-sum .m { color: var(--ink-2); }
  .ls-msg.err { color: var(--red); }
  .ls-msg .dup-box { color: var(--ink); }
  .rb-profile-tag { margin-left: 8px; font: 500 11.5px/1 var(--sans); color: var(--ink-2); border: 1px solid var(--rule);
    border-radius: 3px; padding: 3px 6px; cursor: pointer; background: transparent; }
  .rb-profile-tag:hover { color: var(--ink); }
  .ls-code { font: 12.5px/1.4 ui-monospace, Menlo, Consolas, monospace; background: var(--sheet, rgba(0,0,0,.04)); padding: 4px 8px; border-radius: 3px; }
  .ls-notes pre { white-space: pre-wrap; font: 12.5px/1.5 var(--sans); color: var(--ink-2); margin: 6px 0 0; max-height: 160px; overflow: auto; }
  .ls-h2 { font: 600 12.5px var(--sans); color: var(--ink); margin: 14px 0 2px; }
  .ls-adv > summary { font: 12.5px var(--sans); color: var(--ink-2); cursor: pointer; }
  .ls-adv[open] > summary { margin-bottom: 4px; }
  .ls-scan-list { list-style: none; margin: 4px 0 6px; padding: 0; max-height: 200px; overflow: auto; font: 12.5px/1.6 var(--sans); }
  .ls-scan-list .m { color: var(--ink-3); }
  .ls-check { display: flex; gap: 6px; align-items: center; }
  .ls-check:has(> input[type=radio]) { padding: 5px 8px; margin-left: -9px; margin-right: -9px; border: 1px solid transparent; border-radius: 3px; color: var(--ink-2); }
  .ls-check:has(> input[type=radio]):hover { color: var(--ink); background: color-mix(in srgb, var(--ink) 4%, transparent); }
  .ls-check:has(> input[type=radio]:checked) { color: var(--ink); font-weight: 500; border-color: var(--ink); background: color-mix(in srgb, var(--ink) 6%, transparent); }
  .ls-check:has(> input[type=radio]) + .ls-check:has(> input[type=radio]) { margin-top: 2px; }
  .ls-notes summary { font: 12.5px var(--sans); color: var(--ink-2); cursor: pointer; }
  .ls-agents { list-style: none; margin: 6px 0 0; padding: 0; }
  .ls-agents li { padding: 8px 0; border-bottom: 1px solid var(--rule); font: 13px/1.45 var(--sans); }
  .ls-agents li:last-child { border-bottom: 0; }
  .ls-agents .top { display: flex; align-items: center; gap: 8px; }
  .ls-agents input[type=radio] { accent-color: var(--ink); margin: 0; }
  .ls-agents .nm { color: var(--ink); font-weight: 500; }
  .ls-agents li:has(input[type=radio]:checked) { box-shadow: inset 2px 0 0 var(--ink); padding-left: 10px; background: color-mix(in srgb, var(--ink) 5%, transparent); }
  .ls-agents li:has(input[type=radio]:checked) .nm { font-weight: 600; }
  .ls-agents li:has(input[type=radio]:checked) .nm::after { content: "In use"; margin-left: 8px; font: 500 11.5px var(--sans); color: var(--ink); border: 1px solid var(--ink); border-radius: 3px; padding: 1px 5px; }
  .ls-agents .st { font-size: 11.5px; }
  .ls-agents .st.ok { color: var(--moss); }
  .ls-agents .st.warn { color: var(--ochre); }
  .ls-agents .ag-setup summary { cursor: pointer; color: var(--ink); }
  .ls-agents .ag-setup ol, .ls-agents .ag-setup ul { margin: 6px 0 2px; padding-left: 20px; }
  .ls-agents .ag-setup ul { list-style: disc; }
  .ls-agents .ag-setup ol li, .ls-agents .ag-setup ul li { padding: 3px 0; border: 0; box-shadow: none; background: none; font: inherit; }
  .ls-agents .ag-setup code { font: 12px/1.4 var(--mono); background: color-mix(in srgb, var(--ink) 7%, transparent); padding: 1px 4px; border-radius: 3px; user-select: all; -webkit-user-select: all; overflow-wrap: anywhere; }
  .ls-agents .ag-test { align-items: center; }
  .ls-checks .row, .ls-checks .ag-cap { margin-left: 0; }
  .ls-checks .ck-use { font: 500 11.5px var(--sans); color: var(--ink); border: 1px solid var(--ink); border-radius: 3px; padding: 0 5px; }
  .ls-agents .ag-test-out { font-size: 12.5px; color: var(--ink-2); overflow-wrap: anywhere; }
  .ls-agents .ag-test-out.ok { color: var(--moss); }
  .ls-agents .ag-test-out.bad { color: var(--ochre); }
  .ls-agents .st.no { color: var(--ink-3); }
  .ls-agents .sub { color: var(--ink-2); font-size: 12px; margin: 2px 0 0 22px; }
  .ls-agents .sub a { color: var(--machine); }
  .ls-agents .row { margin: 6px 0 0 22px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .ls-agents select, .ls-agents input[type=text] { height: 28px; padding: 0 8px; border: 1px solid var(--rule); border-radius: 3px;
    background: var(--sheet); color: var(--ink); font: 12.5px var(--sans); min-width: 140px; }
  .ls-agents li.off .nm { color: var(--ink-2); }
  `;
  const style = document.createElement('style');
  style.textContent = CSS;
  document.head.appendChild(style);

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
  function toast(msg, kind = 'info', opts) {
    const t = rb() && rb().toast;
    if (t) return t(msg, kind, opts);
    const box = document.getElementById('toasts');
    if (box) { const n = el('div', { class: `toast ${kind}` }, el('span', { class: 't-msg', text: msg })); box.appendChild(n); setTimeout(() => n.remove(), 5000); }
  }
  async function api(path, opts = {}) {
    const r = await fetch(path, opts);
    let data = null; try { data = await r.json(); } catch { /* not JSON */ }
    if (!r.ok) { const R = rb() || {}; const e = new Error(R.errText ? R.errText(data, r.status) : ((data && data.detail) || `HTTP ${r.status}`)); e.status = r.status; throw e; }
    return data;
  }
  const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

  let LIB = null;

  // ---------------------------------------------------------------- profile label
  function renderTag() {
    const brand = document.querySelector('#topbar .brand');
    if (!brand || !LIB) return;
    let tag = document.getElementById('rb-profile-tag');
    const show = LIB.profile && LIB.profile !== 'default';
    if (!show) { if (tag) tag.remove(); document.title = 'research_brain'; return; }
    if (!tag) {
      tag = el('button', { id: 'rb-profile-tag', class: 'rb-profile-tag', type: 'button', title: 'Library profile. Click to switch.', onclick: () => openSettings() });
      brand.after(tag);
    }
    tag.textContent = LIB.profile;
    document.title = `research_brain · ${LIB.profile}`;
  }

  // ---------------------------------------------------------------- restart after a switch
  async function waitForRestart(msgEl) {
    const t0 = Date.now();
    await new Promise((r) => setTimeout(r, 1200));
    while (Date.now() - t0 < 60000) {
      try { const r = await fetch('/api/library', { cache: 'no-store' }); if (r.ok) { location.reload(); return; } } catch { /* restarting */ }
      await new Promise((r) => setTimeout(r, 500));
    }
    if (msgEl) { msgEl.textContent = 'research_brain didn’t come back. Start it again from the terminal.'; msgEl.classList.add('err'); }
  }

  // ---------------------------------------------------------------- dialog
  let open = null;
  function close() { if (open) { open.remove(); open = null; } }

  async function openSettings(focus) {
    close();
    let lib, prof, set;
    try {
      [lib, prof, set] = await Promise.all([api('/api/library'), api('/api/profiles'), api('/api/settings')]);
    } catch (e) { toast(`Couldn’t load settings. ${e.message}`, 'error'); return; }
    LIB = lib; renderTag();
    const msg = el('div', { class: 'ls-msg', role: 'status' });
    const say = (t, err, notice) => {  // `notice`: something to look at and not only to know, in a box of its own
      msg.replaceChildren(t, ...(notice ? [el('div', { class: 'dup-box', text: notice })] : []));
      msg.classList.toggle('err', !!err);
    };

    // Library
    const libSec = el('section', { class: 'ls-sec' },
      el('div', { class: 'ls-h2', text: lib.pinned ? 'App data folder (fixed)' : `App data folder (profile “${lib.profile}”)` }),
      el('div', { class: 'ls-path', text: lib.vault }),
      el('p', { class: 'ls-p', text: `research brain’s own bookkeeping: the search index, extracted text, settings and trash (library format ${lib.schema ?? '?'}). You never need to open it. Your computer account is your login: anyone who can use this account can open this library.` }));
    if (lib.legacy) {
      const mv = el('button', { class: 'btn', type: 'button', text: lib.move_legacy_pending ? 'Move scheduled' : 'Move it on next start' });
      mv.disabled = !!lib.move_legacy_pending;
      mv.addEventListener('click', async () => {
        try {
          const r = await api('/api/library/move-legacy', { method: 'POST' });
          mv.disabled = true;
          if (r.restarting) { say('Moving your library and restarting…'); waitForRestart(msg); }
          else say(`Scheduled. Restart research_brain to move it, or stop it and run: ${r.command}`);
        } catch (e) { say(e.message, true); }
      });
      libSec.append(el('p', { class: 'ls-p', text: 'This library is inside the app folder, where an update or a re-download could lose it. Move it to your data folder (it is copied and checked first; the old folder is kept, renamed).' }), el('div', { class: 'ls-row' }, mv));
    }

    // Profiles
    const list = el('ul', { class: 'ls-profiles' });
    for (const p of prof.profiles) {
      const btn = el('button', { class: 'btn', type: 'button', text: p.current ? 'Open' : 'Switch' });
      btn.disabled = p.current || prof.pinned;
      btn.addEventListener('click', () => switchTo(p.name));
      list.append(el('li', null,
        el('span', { class: 'nm', text: p.name }),
        el('span', { class: 'n', text: `${p.notes} ${p.notes === 1 ? 'note' : 'notes'}` }),
        p.current ? el('span', { class: 'cur', text: 'open now' }) : null,
        el('span', { class: 'grow' }), p.current ? null : btn));
    }
    const newName = el('input', { type: 'text', placeholder: 'new profile name, e.g. thesis', spellcheck: 'false', 'aria-label': 'New profile name' });
    const create = el('button', { class: 'btn', type: 'button', text: 'Create' });
    create.addEventListener('click', async () => {
      const name = newName.value.trim().toLowerCase();
      if (!name) { newName.focus(); return; }
      try { await api('/api/profiles', json('POST', { name })); say(`Created “${name}”.`); openSettings('profiles'); }
      catch (e) { say(e.message, true); }
    });
    async function switchTo(name) {
      try {
        const r = await api('/api/profiles/switch', json('POST', { name }));
        if (r.restarting) { say(`Opening “${name}”…`); waitForRestart(msg); }
        else if (r.restart_required) say(`“${name}” opens the next time research_brain starts. Restart it now to switch.`);
      } catch (e) { say(e.message, true); }
    }
    const profSec = el('section', { class: 'ls-sec', id: 'ls-profiles' },
      el('div', { class: 'ls-h', text: 'Profiles' }),
      el('p', { class: 'ls-p', text: prof.pinned
        ? 'This server was started with a fixed library folder, so profiles can’t be switched here.'
        : 'Separate libraries on this computer, for example one per project or per person on a shared machine.' }),
      prof.pinned ? null : list, prof.pinned ? null : el('div', { class: 'ls-row' }, newName, create));

    // Open-access PDFs
    const auto = el('input', { type: 'checkbox' }); auto.checked = !!set.auto_open_access;
    auto.addEventListener('change', async () => {
      try { await api('/api/settings', json('PUT', { auto_open_access: auto.checked })); say(auto.checked ? 'Free PDFs will be downloaded when you add papers.' : 'Free PDFs won’t be downloaded automatically.'); }
      catch (e) { say(e.message, true); }
    });
    const email = el('input', { type: 'email', value: set.unpaywall_email || '', placeholder: 'you@university.edu', spellcheck: 'false', 'aria-label': 'Contact email for Unpaywall' });
    const saveOA = el('button', { class: 'btn', type: 'button', text: 'Save' });
    saveOA.addEventListener('click', async () => {
      try { await api('/api/settings', json('PUT', { unpaywall_email: email.value.trim() })); say(email.value.trim() ? 'Saved. Unpaywall will be searched by DOI.' : 'Saved. Unpaywall won’t be searched.'); }
      catch (e) { say(e.message, true); }
    });
    const oaSec = el('section', { class: 'ls-sec' },
      el('div', { class: 'ls-h', text: 'Open-access PDFs' }),
      el('label', { class: 'ls-check' }, auto, el('span', { text: 'When I add a paper by DOI, arXiv id or title, download a free legal copy if one exists (arXiv, Semantic Scholar, Unpaywall).' })),
      el('p', { class: 'ls-p', text: 'Unpaywall asks for a contact email with each lookup. It is sent only to Unpaywall. For paywalled papers, use “Save PDF to research_brain” in the browser extension while signed in to the publisher.' }),
      el('div', { class: 'ls-row' }, email, saveOA));

    // Your library: its sign-in link, for "Through your library" on a paywalled paper (app/libraryget.py)
    const proxy = el('input', { type: 'url', value: set.library_proxy || '', placeholder: 'https://yourlibrary.idm.oclc.org/login?url=', spellcheck: 'false', 'aria-label': 'Your library’s sign-in link' });
    const saveProxy = el('button', { class: 'btn', type: 'button', text: 'Save' });
    saveProxy.addEventListener('click', async () => {
      try {
        const r = await api('/api/settings', json('PUT', { library_proxy: proxy.value.trim() }));
        window.dispatchEvent(new CustomEvent('rb:settings-changed', { detail: r }));
        say(proxy.value.trim() ? 'Saved. Papers without a PDF have “Through your library”.' : 'Saved. No library link.');
      } catch (e) { say(e.message, true); }
    });
    const libSecAccess = el('section', { class: 'ls-sec', id: 'ls-library-access' },
      el('div', { class: 'ls-h', text: 'Your library' }),
      el('p', { class: 'ls-p', text: 'Your university library’s sign-in link (its proxy prefix: on the library’s website, often under “off-campus access”; for example https://oregonstate.idm.oclc.org/login?url= at Oregon State). A paper without a PDF then has “Through your library”: it opens the paper with your library account, and when you download its PDF there, research brain finds it in your Downloads folder and attaches it.' }),
      el('div', { class: 'ls-row' }, proxy, saveProxy));

    // Paper lookup: optional free keys for Semantic Scholar and OpenAlex (app/apikeys.py)
    const keySec = el('section', { class: 'ls-sec', id: 'ls-lookup' },
      el('div', { class: 'ls-h', text: 'Paper lookup' }),
      el('p', { class: 'ls-p', text: 'Related papers, citations and metadata come from Semantic Scholar, with OpenAlex as a backup when it is busy. Both are free. Without a key, Semantic Scholar shares one allowance among everyone, so it sometimes says “rate limited”; a free personal key fixes that. Keys stay on this computer and are sent only to their own service.' }));
    renderKeys(keySec, say);

    // Folders, in two steps: 1) where your papers are (read in place), 2) where research brain saves what you
    // add and write. The rest (the app's own data folder, checking a folder for duplicates) is under Advanced.
    const papSec = el('section', { class: 'ls-sec', id: 'ls-papers' }, el('div', { class: 'ls-h', text: '1. Where your papers are' }));
    renderSources(papSec, say);
    const docSec = el('section', { class: 'ls-sec', id: 'ls-documents' }, el('div', { class: 'ls-h', text: '2. Where research brain saves' }));
    renderSaveTo(docSec, say);
    const advBody = el('div', null, ...libSec.childNodes);
    const adv = el('details', { class: 'ls-adv' }, el('summary', { text: 'Advanced: app data folder, check a folder for duplicates' }), advBody);
    if (lib.legacy) adv.open = true;  // the "move it out of the app folder" warning must be seen
    renderScan(advBody, say);
    const advSec = el('section', { class: 'ls-sec', id: 'ls-advanced' }, adv);

    // (No updates section: to update, people run a newer installer. `research-brain update` stays for admins.)

    // Saving from publisher pages (the browser extension's primary button)
    const modeSec = el('section', { class: 'ls-sec', id: 'ls-save-mode' },
      el('div', { class: 'ls-h', text: 'When saving from a publisher page' }));
    for (const [val, label] of [['link', 'Link + text (default). Keeps the article’s link, full text and metadata. Search, citations and the AI features all work; you can get the PDF later with one click.'],
      ['pdf', 'Link + text + PDF. Also saves the PDF file, downloaded in your browser with your own access.']]) {
      const r = el('input', { type: 'radio', name: 'ls-save-mode', value: val });
      r.checked = (set.save_mode || 'link') === val;
      r.addEventListener('change', async () => {
        if (!r.checked) return;
        try { await api('/api/settings', json('PUT', { save_mode: val })); say(val === 'pdf' ? 'The extension will save the PDF too.' : 'The extension will save the link and text, not the PDF.'); }
        catch (e) { say(e.message, true); }
      });
      modeSec.append(el('label', { class: 'ls-check' }, r, el('span', { text: label })));
    }
    modeSec.append(el('p', { class: 'ls-p', text: 'The research_brain browser extension reads the page you are looking at, in your own browser session, one paper per click. research_brain never uses your logins.' }));

    // Browser extension setup + one-time connect code, and the browsers connected with one
    // the folder the app keeps the extension in (app/extension_sync.py): shown, and opened in Finder or Explorer
    const extPath = el('code', { id: 'ls-ext-folder', style: 'overflow-wrap:anywhere;user-select:text;-webkit-user-select:text', text: '…' });
    const extShow = el('button', { type: 'button', class: 'btn btn-text btn-sm', id: 'ls-ext-show', text: 'Show folder' });
    extShow.addEventListener('click', async () => { try { await api('/api/extension/reveal', { method: 'POST' }); } catch (e) { say(e.message, true); } });
    api('/api/status').then((s) => { if (s && s.extension) extPath.textContent = s.extension.folder; }).catch(() => {});
    const extSec = el('section', { class: 'ls-sec', id: 'ls-extension' },
      el('div', { class: 'ls-h', text: 'Connect the Chrome extension' }),
      el('ol', { class: 'ls-p', style: 'margin:4px 0 10px;padding-left:18px;display:flex;flex-direction:column;gap:4px' },
        el('li', { text: 'Open chrome://extensions in Chrome and turn on Developer mode (top right).' }),
        el('li', null, 'Click Load unpacked and choose this folder, which research brain keeps up to date: ', extPath, ' ', extShow),
        el('li', { text: 'Click Get connect code below, then click the Research Brain icon in Chrome\'s toolbar and paste the code.' })),
      el('p', { class: 'ls-p', text: 'After research brain updates, reload the extension in chrome://extensions (its popup says when a newer one is ready). An extension loaded from another folder, such as one unzipped from the installer, never changes: remove it and load this folder.' }));
    const extCodeBox = el('div', { class: 'ls-row', hidden: true, style: 'margin-top:8px;flex-wrap:wrap;align-items:center' });
    const extBtn = el('button', { type: 'button', class: 'btn btn-sm', text: 'Get connect code' });
    extBtn.addEventListener('click', async () => {
      extBtn.disabled = true;
      try {
        const d = await api('/api/extension/code', { method: 'POST' });
        const codeEl = el('code', { class: 'ls-path', text: d.code, style: 'font-weight:600;letter-spacing:.08em;padding:4px 10px' });
        extCodeBox.hidden = false;
        extCodeBox.replaceChildren(
          codeEl,
          el('button', { type: 'button', class: 'btn btn-sm', text: 'Copy code', onclick: async () => {
            try { await navigator.clipboard.writeText(d.code); say('Code copied. Paste it into the Chrome extension popup.'); }
            catch { say('Select the code and copy it.', true); }
          } }),
          el('span', { class: 'ls-p', style: 'margin:0', text: 'Works once, valid for 10 minutes.' }),
        );
      } catch (e) { say(e.message || 'Could not make a connect code.', true); }
      finally { extBtn.disabled = false; }
    });
    const extList = el('ul', { class: 'ls-profiles', id: 'ls-ext-keys' });
    const loadExt = async () => {
      let d;
      try { d = await api('/api/extension/keys'); } catch (e) { extList.replaceChildren(el('li', { class: 'n', text: e.message })); return; }
      extList.replaceChildren(...d.keys.map((x) => el('li', {},
        el('span', { class: 'nm', text: x.name }), el('span', { class: 'n', text: x.last_seen ? `last used ${window.__rb.ago(x.last_seen)}` : '' }), el('span', { class: 'grow' }),
        el('button', { type: 'button', class: 'btn btn-danger btn-sm', text: 'Revoke', onclick: async () => {
          if (!await window.__rb.confirmDialog('Revoke this browser?', 'Its extension stops reaching your library at once. You can connect it again with a new code.', 'Revoke')) return;
          try { await api(`/api/extension/keys/${encodeURIComponent(x.id)}`, { method: 'DELETE' }); say('That browser can no longer reach your library.'); loadExt(); }
          catch (e) { say(e.message, true); }
        } }))));
    };
    loadExt();
    // while a code is up, the list is read again so the browser shows when it connects
    const extPoll = setInterval(() => { if (!extSec.isConnected) clearInterval(extPoll); else if (!extCodeBox.hidden) loadExt(); }, 4000);
    extSec.append(el('div', { class: 'ls-row' }, extBtn), extCodeBox, extList);

    // Export / import
    const withPdfs = el('input', { type: 'checkbox' }); withPdfs.checked = true;
    const exp = el('button', { class: 'btn', type: 'button', text: 'Export library…' });
    exp.addEventListener('click', () => exportZip(withPdfs.checked));
    const imp = el('button', { class: 'btn', type: 'button', text: 'Import a library file…' });
    imp.addEventListener('click', () => importZip(say));
    const ioSec = el('section', { class: 'ls-sec' },
      el('div', { class: 'ls-h', text: 'Export and moving computers' }),
      el('p', { class: 'ls-p', text: 'The export is one file with your notes, PDFs, review history, chats, memory and regions. Import it on another computer; it becomes a new profile, so nothing is overwritten. It holds the whole library, so private notes are in it too. Before it is made you are told what is in it, and you can set a passphrase to encrypt it. For a copy that is kept up to date by itself, see Backup above.' }),
      el('label', { class: 'ls-check' }, withPdfs, el('span', { text: 'Include PDFs' })),
      el('div', { class: 'ls-row' }, exp, imp));

    // AI agent
    const agentSec = el('section', { class: 'ls-sec', id: 'ls-agent' },
      el('div', { class: 'ls-h', text: 'AI agent' }),
      el('p', { class: 'ls-p', text: 'research brain uses the AI tool you already have on this computer. It never needs an API key.' }));
    const agentList = el('ul', { class: 'ls-agents' });
    agentSec.append(agentList, el('p', { class: 'ls-p', text: 'Whatever you pick can’t run commands or open your files. It reads the text research_brain sends it and writes an answer. Anything more is yours to switch on, in Permissions.' }));
    // Checks (the owner, 2026-12-15: Settings "is getting really convoluted", "Checks should be in a Checks tab"):
    // every test and check of the app's set-up lives in one tab, and the AI tab is only for choosing. Here: testing
    // an AI and checking what it can do; with them, the version and update check and the setup check (below).
    const agentChecks = el('ul', { class: 'ls-agents ls-checks' });
    const aiCheckSec = el('section', { class: 'ls-sec', id: 'ls-ai-checks' },
      el('div', { class: 'ls-h', text: 'Your AI' }),
      el('p', { class: 'ls-p', text: 'Test that an AI answers, and check what it can do here. Choose which AI to use in the AI tab.' }),
      agentChecks);
    renderAgents(agentList, say, false, agentChecks);
    // what the AI may do: a preset or your own mix (static/aimode.js)
    const permSec = window.__rbAiMode ? window.__rbAiMode.settingsSection(say) : null;
    const usageSec = el('section', { class: 'ls-sec', id: 'ls-usage' });
    renderUsage(usageSec, say);

    // Citations (static/cite.js): default style, copy format, your .csl styles, auto-updating .bib files
    const citeSec = window.__rbCite ? window.__rbCite.settingsSection(say) : null;
    // Privacy (static/privacy.js): private-by-default types, local-AI exception, what was sent to AI
    const privSec = window.__rbPrivacy ? window.__rbPrivacy.settingsSection(say) : null;
    // Offline (static/notesafe.js): one switch for every request the app itself sends out (app/netgate.py)
    const offSec = window.__rbSafety ? window.__rbSafety.settingsSection(say) : null;
    // Backup (static/backupui.js): the folder, the last and next backup, Back up now, Restore
    const bkSec = window.__rbBackup ? window.__rbBackup.settingsSection(say) : null;
    // Scanned PDFs (static/ocr.js): recognise their text on this computer
    const ocrSec = window.__rbOcr ? window.__rbOcr.settingsSection(say) : null;
    // Open questions (static/questions.js): matching threshold and the daily cap
    const qSec = window.__rbQuestions ? window.__rbQuestions.settingsSection(say) : null;
    // Version and updates (static/updates.js): the version, Check now, Update now
    const aboutSec = window.__rbUpdates ? window.__rbUpdates.settingsSection(say) : null;
    // Setup check (static/setupcheck.js): every program the app starts, where it was found, Check again, Locate
    const setupSec = window.__rbSetup ? window.__rbSetup.settingsSection(say) : null;

    // Tutorials (static/shortcuts.js): the two tours and the guide, whenever you want them again
    const T = window.__rb && window.__rb.tour;
    const tourBtn = (text, run, primary) => el('button', { class: primary ? 'btn btn-primary' : 'btn', type: 'button', text, onclick: () => { close(); run(); } });
    const tutSec = T ? el('section', { class: 'ls-sec', id: 'ls-tutorials' },
      el('div', { class: 'ls-h', text: 'Tutorials' }),
      el('p', { class: 'ls-p', text: 'Both set up your own library, step by step, and each step is done when you’ve actually done it. Get me started: connect your AI, import your papers, sort them into regions, read one and write your summary, ask a question. Get me up to speed: the same start, then naming your regions, subsections, highlights, finding more papers, open questions, review and citing. Skip any step.' }),
      el('div', { class: 'ls-row' }, tourBtn('Get me started', () => T.start(0, 'quick')), tourBtn('Get me up to speed', () => T.start(0, 'deep'), true),
        window.__rb.openGuide ? tourBtn('Open the guide', () => window.__rb.openGuide()) : null)) : null;

    // Creations (static/looks.js): the style of charts, diagrams, pages, slides and plots
    const crSec = window.RBLooks ? window.RBLooks.settingsSection(say) : null;
    // your PowerPoint templates for decks (static/slides.js)
    const tplSec = window.RBSlides && window.RBSlides.templatesSection ? window.RBSlides.templatesSection(say) : null;
    // copying answers: equations as readable text or LaTeX (static/copytext.js)
    const cpSec = window.RBCopyText ? window.RBCopyText.settingsSection() : null;

    const done = el('button', { class: 'btn btn-primary', type: 'button', text: 'Done', onclick: close });
    // Tabs keep each kind of setting together; the search box looks through all of them at once.
    const TABS = [
      { id: 'library', name: 'Library', secs: [papSec, docSec, bkSec, profSec, qSec, ioSec, advSec] },
      { id: 'papers', name: 'Adding papers', secs: [extSec, keySec, modeSec, oaSec, libSecAccess, ocrSec] },
      { id: 'ai', name: 'AI', secs: [agentSec] },
      { id: 'usage', name: 'AI usage', secs: [usageSec] },
      { id: 'privacy', name: 'Permissions', secs: [permSec, privSec, offSec] },
      { id: 'citations', name: 'Citations', secs: [citeSec] },
      { id: 'creations', name: 'Creations', secs: [crSec, tplSec, cpSec] },
      { id: 'help', name: 'Tutorials', secs: [tutSec] },
      { id: 'checks', name: 'Checks', secs: [aiCheckSec, setupSec] },
      { id: 'about', name: 'About', secs: [aboutSec] },
    ].map((t) => ({ ...t, secs: t.secs.filter(Boolean) })).filter((t) => t.secs.length);
    const FOCUS_TAB = { backup: 'library', creations: 'creations', style: 'creations', tutorials: 'help', extension: 'papers', about: 'about', setup: 'checks', checks: 'checks', profiles: 'library', papers: 'library', agent: 'ai', usage: 'usage', permissions: 'privacy', privacy: 'privacy', offline: 'privacy', questions: 'library', lookup: 'papers', library: 'papers', scans: 'papers', citations: 'citations' };
    const FOCUS_SEC = { backup: bkSec, tutorials: tutSec, extension: extSec, about: aboutSec, setup: setupSec, profiles: profSec, papers: papSec, agent: agentSec, usage: usageSec, permissions: permSec, questions: qSec, privacy: privSec, offline: offSec, lookup: keySec, library: libSecAccess, scans: ocrSec, citations: citeSec };
    let cur = FOCUS_TAB[focus] || (() => { try { return localStorage.getItem('rb.settings-tab'); } catch { return null; } })();
    if (!TABS.some((t) => t.id === cur)) cur = TABS[0].id;
    const tabBtns = TABS.map((t) => el('button', { type: 'button', class: 'ls-tab', role: 'tab', 'data-tab': t.id,
      id: 'ls-tab-' + t.id, 'aria-controls': 'ls-panel', text: t.name, onclick: () => { search.value = ''; show(t.id); } }));
    const search = el('input', { type: 'search', class: 'ls-search', placeholder: 'Search settings', 'aria-label': 'Search settings', spellcheck: false });
    const empty = el('p', { class: 'ls-empty', hidden: true });
    const panel = el('div', { class: 'ls-panel', id: 'ls-panel', role: 'tabpanel' }, ...TABS.flatMap((t) => t.secs), empty);
    const tabsRow = el('div', { class: 'ls-tabs', role: 'tablist', 'aria-label': 'Settings sections', 'aria-orientation': 'vertical' }, ...tabBtns);
    const main = el('div', { class: 'ls-main' }, panel);
    function show(id) {
      cur = id;
      try { localStorage.setItem('rb.settings-tab', id); } catch { /* fine */ }
      for (const b of tabBtns) { const on = b.dataset.tab === id; b.classList.toggle('on', on); b.setAttribute('aria-selected', String(on)); }
      const at = tabBtns.find((b) => b.dataset.tab === id);
      tabsRow.scrollLeft = at.offsetLeft - tabsRow.offsetLeft - (tabsRow.clientWidth - at.offsetWidth) / 2;  // on a phone it is a row that scrolls
      panel.setAttribute('aria-labelledby', 'ls-tab-' + id);
      for (const t of TABS) for (const sec of t.secs) { sec.hidden = t.id !== id; sec.classList.remove('ls-hit'); }
      empty.hidden = true;
      tabsRow.classList.remove('searching');
      main.scrollTop = 0;
    }
    function filter() {
      const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
      if (!words.length) { show(cur); return; }
      tabsRow.classList.add('searching');
      let n = 0;
      for (const t of TABS) {
        let hits = 0;
        for (const sec of t.secs) {
          // what a section says, plus its controls' labels, placeholders and current choices
          const extra = [...sec.querySelectorAll('input, select, button, option')].map((x) => [x.placeholder, x.title, x.getAttribute('aria-label'), x.textContent].filter(Boolean).join(' ')).join(' ');
          const text = (sec.textContent + ' ' + extra + ' ' + t.name).toLowerCase();
          const hit = words.every((w) => text.includes(w));
          sec.hidden = !hit; sec.classList.toggle('ls-hit', hit);
          if (hit) hits++;
        }
        n += hits;
        const b = tabBtns.find((x) => x.dataset.tab === t.id);
        b.classList.toggle('on', false);
        b.classList.toggle('has-hits', hits > 0);
      }
      empty.textContent = `Nothing in settings mentions “${search.value.trim()}”.`;
      empty.hidden = n > 0;
    }
    search.addEventListener('input', filter);
    search.addEventListener('keydown', (e) => { if (e.key === 'Escape' && search.value) { e.preventDefault(); e.stopPropagation(); search.value = ''; filter(); } });
    const card = el('div', { class: 'modal-card ls-card', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'ls-title' },
      el('div', { class: 'ls-top' },
        el('div', { class: 'ls-titlebar' }, el('div', { class: 'modal-title', id: 'ls-title', text: 'Library settings' }), search)),
      el('div', { class: 'ls-body' }, tabsRow, main),
      msg,
      el('div', { class: 'modal-actions' }, done));
    const wrap = el('div', { class: 'modal', id: 'library-settings' }, card);
    wrap.addEventListener('mousedown', (e) => { if (e.target === wrap) close(); });
    document.body.appendChild(wrap);
    open = wrap;
    show(cur);
    setTimeout(() => {
      const target = FOCUS_SEC[focus];
      if (target) target.scrollIntoView({ block: 'start' });
      (focus === 'profiles' && !prof.pinned ? newName : focus ? done : search).focus({ preventScroll: true });
    }, 0);
    return say;
  }

  // ---------------------------------------------------------------- 1. where your papers are (app/linked.py)
  // Folders you already keep PDFs in, followed where they are: never moved, renamed, copied or deleted.
  async function renderSources(sec, say) {
    const box = el('div', { id: 'ls-linked' });
    sec.append(
      el('p', { class: 'ls-p', text: 'The folders you already keep PDFs in: Downloads, OneDrive, a lab drive. research brain reads them where they are. It never moves, renames or deletes a file there, and it adds new PDFs you put in them later. Each subfolder becomes a region.' }),
      box);
    async function draw() {
      let r;
      try { r = await api('/api/linked-folders'); } catch { return; }
      const rows = r.folders.map((x) => {
        const check = el('button', { class: 'btn btn-sm', type: 'button', text: 'Check now', title: 'Add new PDFs, follow moved ones' });
        check.addEventListener('click', async () => {
          check.disabled = true;
          try { await api(`/api/linked-folders/${x.id}/check`, json('POST', {})); say(`Checking ${x.name} for new and moved PDFs.`); setTimeout(draw, 2500); }
          catch (e) { say(e.message, true); } finally { check.disabled = false; }
        });
        const drop = el('button', { class: 'btn btn-sm btn-text', type: 'button', text: 'Stop following' });
        drop.addEventListener('click', async () => {
          const R = rb() || {};
          const ok = R.confirmDialog ? await R.confirmDialog(`Stop following “${x.name}”?`, `Its ${x.papers} paper${x.papers === 1 ? '' : 's'} stay in your library with your notes and highlights, but without their PDFs. Nothing in the folder is touched.`, 'Stop following') : true;
          if (!ok) return;
          try { await api(`/api/linked-folders/${x.id}`, json('DELETE')); say(`Stopped following ${x.name}.`); draw(); if (R.refreshGraph) R.refreshGraph(); }
          catch (e) { say(e.message, true); }
        });
        const job = x.job && x.job.state === 'running' ? ` · adding ${x.job.done} of ${x.job.total || '…'}` : '';
        return el('div', { class: 'ls-linked-row' },
          el('div', null, el('div', { class: 'ls-path', text: x.path }),
            el('div', { class: 'ls-p', text: `${x.papers} paper${x.papers === 1 ? '' : 's'}${x.cloud ? ` · in ${x.cloud}` : ''}${x.there ? '' : ' · not connected right now'}${job}` })),
          el('div', { class: 'ls-row' }, check, drop));
      });
      const add = el('button', { class: r.folders.length ? 'btn' : 'btn btn-primary', type: 'button', id: 'ls-linked-add',
        text: r.folders.length ? 'Add another folder…' : 'Choose a folder…', onclick: () => window.__rbBulk && window.__rbBulk.pickLinkFolder() });
      box.replaceChildren(...(rows.length ? rows : [el('p', { class: 'ls-p ls-hint', text: 'None yet. You don’t need one: PDFs you drag onto the window are kept in the folder in step 2.' })]),
        el('div', { class: 'ls-row' }, add));
    }
    redrawSources = draw;
    draw();
  }
  // a folder is added in bulk.js's dialog, over this one: list it here as soon as it is
  let redrawSources = null;
  document.addEventListener('rb:linked-changed', () => { if (redrawSources) redrawSources(); });

  // ---------------------------------------------------------------- 2. where research brain saves (app/layout.py, app/papers.py)
  const fmtMB = (b) => (b / 1e6 < 10 ? (b / 1e6).toFixed(1) : Math.round(b / 1e6)) + ' MB';
  const segs = (p) => String(p || '').split(/[\\/]+/).filter(Boolean).map((x) => x.toLowerCase());
  /** The PDFs folder is the default one inside the documents folder (then one place to show, not two). */
  const pdfsInside = (pdfs, docs) => { const a = segs(pdfs), b = segs(docs); return a.length === b.length + 1 && a[a.length - 1] === 'pdfs' && b.every((x, i) => x === a[i]); };

  async function renderSaveTo(sec, say) {
    let d, f;
    try { [d, f] = await Promise.all([api('/api/documents-folder'), api('/api/papers-folder')]); } catch { return; }
    const n = (k, one, many) => `${d[k]} ${d[k] === 1 ? one : many}`;
    const openDocs = el('button', { class: 'btn', type: 'button', id: 'ls-documents-open', text: 'Open folder',
      onclick: () => api('/api/documents-folder/reveal', json('POST', {})).catch((e) => say(e.message, true)) });
    const pdfWhere = el('div');
    const change = el('button', { class: 'btn', type: 'button', id: 'ls-papers-change', text: 'Save PDFs somewhere else…' });
    const cloudBox = el('div', { id: 'ls-papers-cloud' });
    function drawPdfs() {
      const inside = pdfsInside(f.folder, d.folder);
      const count = `${f.pdfs} PDF${f.pdfs === 1 ? '' : 's'}${f.removed ? ` (and ${f.removed} in “Removed from library”)` : ''}`;
      pdfWhere.replaceChildren(
        el('div', { class: 'ls-h2', text: 'PDFs you drag in or add by DOI' }),
        inside
          ? el('p', { class: 'ls-p', text: `Copied into the PDFs folder inside the folder above: ${count}. One file per paper, named after it; the same file is never stored twice.` })
          : el('div', null, el('div', { class: 'ls-path', id: 'ls-papers-path', text: f.folder }),
            el('p', { class: 'ls-p', text: `${count}, one file per paper, named after it; the same file is never stored twice.` })),
        el('div', { class: 'ls-row' }, inside ? null : el('button', { class: 'btn', type: 'button', text: 'Open folder',
          onclick: () => api('/api/papers-folder/reveal', json('POST', {})).catch((e) => say(e.message, true)) }), change),
        el('p', { class: 'ls-p ls-hint', text: 'PDFs in the folders from step 1 are not copied: they stay where they are.' }));
      change.textContent = inside ? 'Save PDFs somewhere else…' : 'Change…';
      cloudBox.replaceChildren(...cloudParts(f));
    }
    change.addEventListener('click', async () => {
      change.disabled = true;
      try {
        let to = null;
        try {
          const r = await api('/api/pick-folder', json('POST', { prompt: 'Choose where research brain should save PDFs' }));
          to = r && r.path;
        } catch { to = await rb().promptDialog('Paste the folder where research brain should save PDFs:', { value: f.folder, okLabel: 'Use this folder' }); }
        to = (to || '').trim();
        if (!to) return;
        // first say what will happen, then do it only on your say-so (app/papers.py plan_move)
        const p = await api('/api/papers-folder/plan', json('POST', { folder: to }));
        if (p.same) { say('PDFs are already saved there.'); return; }
        if (p.clash.length) { say(`${p.to} already has different files named like yours (e.g. ${p.clash[0]}). Pick an empty folder.`, true); return; }
        if (!p.room) { say(`Not enough room on that disk for the ${p.moves} PDFs (${fmtMB(p.bytes)}). Free some space, or pick a folder on this disk.`, true); return; }
        if (p.moves) {
          const lines = [
            `Moves the library’s ${p.moves} PDF${p.moves === 1 ? '' : 's'} (${fmtMB(p.bytes)}${p.removed ? `, plus ${p.removed} in “Removed from library”` : ''}) from\n${p.from}\nto\n${p.to}`,
            p.other_disk ? 'That’s another disk, so each is copied there first, then removed here.' : 'They’re moved, not copied: no extra space is used.',
            p.stay_behind_count ? `${p.stay_behind_count} other PDF${p.stay_behind_count === 1 ? '' : 's'} in the current folder aren’t the library’s (e.g. ${p.stay_behind[0]}), and stay where they are.` : '',
            p.already_there_count ? `${p.already_there_count} PDF${p.already_there_count === 1 ? '' : 's'} already in the new folder are left alone.` : '',
            p.cloud ? `The new folder is in ${p.cloud}: the PDFs sync there.` : '',
            'Your notes, highlights and links don’t change. New PDFs you add go to the new folder.',
          ].filter(Boolean);
          const R = rb() || {};
          const ok = R.confirmDialog ? await R.confirmDialog('Save PDFs in a new folder?', lines.join('\n\n'), `Move ${p.moves} PDF${p.moves === 1 ? '' : 's'}`) : false;
          if (ok !== true) return;
        }
        const r = await api('/api/papers-folder', json('PUT', { folder: to }));
        f = r; drawPdfs();
        say(r.moved ? `Moved ${r.moved} PDF${r.moved === 1 ? '' : 's'} to ${r.folder}. New PDFs go there too.` : `New PDFs will be saved in ${r.folder}.`);
      } catch (e) { say(e.message, true); } finally { change.disabled = false; }
    });
    // a PDFs folder in OneDrive (iCloud Drive, Dropbox...): new PDFs can stay online only (app/diskspace.py)
    function cloudParts(x) {
      const dk = x.disk || {};
      const space = el('p', { class: 'ls-p' + (dk.low ? ' ls-warn' : ''), id: 'ls-papers-space',
        text: dk.free == null ? '' : dk.low
          ? `Only ${dk.free_text} free on this disk. research brain stops adding PDFs before the disk is full.`
          : `${dk.free_text} free on this disk.` });
      if (!x.cloud) return dk.low ? [space, el('p', { class: 'ls-p', text: 'Short on space? Save PDFs in a OneDrive (or iCloud Drive, Dropbox) folder and keep them online only: they download when you open one.' })] : [];
      if (!x.can_free) {  // macOS: no command for it; the system and Finder do it
        return [el('p', { class: 'ls-p', id: 'ls-online-hint', text: `This folder is in ${x.cloud}. To keep its PDFs online only, right-click it in Finder › Free up space. research brain never downloads an online-only PDF unless you open it.` })];
      }
      const box = el('input', { type: 'checkbox', id: 'ls-online-only' });
      box.checked = !!x.online_only;
      box.addEventListener('change', async () => {
        box.disabled = true;
        try {
          const r = await api('/api/papers-folder/online-only', json('PUT', { on: box.checked }));
          f = r;
          say(r.online_only ? `New PDFs stay online only: ${x.cloud} frees each one once it has uploaded it.` : 'New PDFs are kept on this computer.');
        } catch (e) { box.checked = !box.checked; say(e.message, true); } finally { box.disabled = false; }
      });
      return [space,
        el('label', { class: 'ls-p ls-check', for: 'ls-online-only' }, box, ` Keep new PDFs online only (in ${x.cloud}, not on this computer)`)];
    }
    sec.append(
      el('div', { class: 'ls-h2', text: 'Your notes, highlights and questions' }),
      el('div', { class: 'ls-path', id: 'ls-documents-path', text: d.folder }),
      el('p', { class: 'ls-p', text: `Plain files you can open in any app: ${n('papers', 'paper', 'papers')}, ${n('notes', 'note', 'notes')}, ${n('questions', 'question', 'questions')} and ${n('highlights', 'highlight', 'highlights')}, each named after its title.` }),
      el('div', { class: 'ls-row' }, openDocs),
      pdfWhere, cloudBox);
    drawPdfs();
  }

  // ---------------------------------------------------------------- advanced: check a folder for papers you already have
  async function renderScan(box, say) {
    let f;
    try { f = await api('/api/papers-folder'); } catch { return; }
    const scanIn = el('input', { type: 'text', id: 'ls-scan-folder', spellcheck: 'false', value: f.downloads, 'aria-label': 'Folder to check' });
    const scanPick = chooseFolderButton(scanIn, 'Choose a folder to check for papers', say);
    const deep = el('input', { type: 'checkbox', id: 'ls-scan-deep' });
    const scanBtn = el('button', { class: 'btn', type: 'button', text: 'Check' });
    const out = el('div', { class: 'ls-scan-out', id: 'ls-scan-out' });
    scanBtn.addEventListener('click', async () => {
      scanBtn.disabled = true; out.replaceChildren(el('p', { class: 'ls-p', text: 'Reading the PDFs in that folder…' }));
      try { drawScan(out, await api('/api/papers/scan', json('POST', { folder: scanIn.value.trim(), recursive: deep.checked })), say); }
      catch (e) { out.replaceChildren(); say(e.message, true); } finally { scanBtn.disabled = false; }
    });
    box.append(el('div', { class: 'ls-h2', text: 'Check a folder for papers you already have' }),
      el('p', { class: 'ls-p', text: 'A one-time check, only of the folder you pick: which PDFs are already in your library (the same file) and which aren’t yet. Nothing is added or followed.' }),
      el('div', { class: 'ls-row' }, scanIn, scanPick, scanBtn),
      el('label', { class: 'ls-p ls-check', for: 'ls-scan-deep' }, deep, ' Include folders inside it'), out);
  }
  /** Sending files to the computer's Trash is never a side effect: it's its own step, after a dialog that says
   *  which files and that the library keeps its own copy. Files in a folder of papers you follow are never offered
   *  (the server refuses them too: app/papers.py followed_folder). */
  async function offerTrash(paths, say, button) {
    if (!paths.length) return;
    const R = rb() || {};
    const names = paths.slice(0, 6).map((p) => '· ' + p.split(/[\\/]/).pop()).join('\n') + (paths.length > 6 ? `\n· and ${paths.length - 6} more` : '');
    const ok = R.confirmDialog ? await R.confirmDialog(`Move ${paths.length} original${paths.length === 1 ? '' : 's'} to the Trash?`,
      `Your library keeps its own copy of each, so nothing in research brain changes. These files go to the computer's Trash, where you can still get them back:\n${names}`,
      'Move to Trash') : false;
    if (ok !== true) return;
    if (button) button.disabled = true;
    try {
      const t = await api('/api/papers/trash-copies', json('POST', { paths }));
      say(`Moved ${t.trashed.length} to the Trash${t.refused.length ? `; left ${t.refused.length} that no longer match the library's copy` : ''}.`);
      if (button) button.textContent = 'Done';
    } catch (e) { if (button) button.disabled = false; say(e.message, true); }
  }
  function drawScan(out, r, say) {
    const kids = [];
    if (r.in_library.length) {
      const trash = el('button', { class: 'btn btn-text', type: 'button', text: `Move these ${r.in_library.length} to the Trash…` });
      trash.addEventListener('click', () => offerTrash(r.in_library.map((x) => x.path), say, trash));
      kids.push(el('div', { class: 'ls-p' }, el('b', { text: `${r.in_library.length} already in your library` }), ' (the same file; your library has its own copy):'),
        el('ul', { class: 'ls-scan-list' }, r.in_library.slice(0, 50).map((x) => el('li', { title: x.path }, el('span', { text: x.name }), el('span', { class: 'm', text: ` → ${x.title}` })))),
        el('p', { class: 'ls-hint', text: 'They’re left where they are. Only if you want them gone:' }),
        el('div', { class: 'ls-row' }, trash));
    }
    if (r.followed && r.followed.length) {
      kids.push(el('p', { class: 'ls-p' }, el('b', { text: `${r.followed.length} in a folder of papers you follow` }),
        ': those are the library’s own copies, kept where you keep them. research brain never moves or deletes them.'));
    }
    if (r.online && r.online.length) {
      kids.push(el('p', { class: 'ls-p' }, el('b', { text: `${r.online.length} online only` }),
        ' (in the cloud, not on this computer): not checked, since reading them would download them. Add the folder under Folders of papers to bring them in without keeping the PDFs here.'));
    }
    if (r.new.length) {
      const boxes = r.new.map((x) => el('input', { type: 'checkbox', checked: true, 'data-path': x.path, 'aria-label': x.name }));
      const add = el('button', { class: 'btn', type: 'button', text: 'Add selected' });
      const after = el('div');
      add.addEventListener('click', async () => {
        const paths = boxes.filter((b) => b.checked).map((b) => b.dataset.path);
        if (!paths.length) return;
        add.disabled = true; add.textContent = `Adding ${paths.length}…`;
        try {
          const a = await api('/api/papers/import-files', json('POST', { paths, mode: 'copy' }));
          say(`Added ${a.added.length}${a.duplicates.length ? `, ${a.duplicates.length} were already in your library` : ''}${a.failed.length ? `, ${a.failed.length} couldn’t be read` : ''}.`);
          add.textContent = 'Done';
          if (window.__rb && window.__rb.refreshGraph) window.__rb.refreshGraph();
          // tidying up is a separate choice: the originals stay unless you ask
          if (a.originals && a.originals.length) {
            const tidy = el('button', { class: 'btn btn-text', type: 'button', text: `Move the ${a.originals.length} original${a.originals.length === 1 ? '' : 's'} to the Trash…` });
            tidy.addEventListener('click', () => offerTrash(a.originals, say, tidy));
            after.replaceChildren(el('p', { class: 'ls-hint', text: 'The originals are still where they were. Your library has its own copy of each, so you can keep both, or tidy them away:' }),
              el('div', { class: 'ls-row' }, tidy));
          }
        } catch (e) { add.disabled = false; add.textContent = 'Add selected'; say(e.message, true); }
      });
      kids.push(el('div', { class: 'ls-p' }, el('b', { text: `${r.new.length} not in your library` }), ':'),
        el('ul', { class: 'ls-scan-list' }, r.new.slice(0, 200).map((x, i) => el('li', null, el('label', { title: x.path }, boxes[i], ` ${x.name} `, el('span', { class: 'm', text: fmtMB(x.size) }))))),
        el('p', { class: 'ls-hint', text: 'The library takes its own copy; the originals stay where they are.' }),
        el('div', { class: 'ls-row' }, add), after);
    }
    if (!kids.length) kids.push(el('p', { class: 'ls-p', text: `No PDFs in ${r.folder}.` }));
    out.replaceChildren(...kids);
  }

  // ---------------------------------------------------------------- choosing a folder
  /** "Choose folder…": this computer's own folder chooser (Finder, File Explorer; app/server.py
   *  /api/pick-folder), since a web page can't learn a folder's real path. Fills `input`, then onPicked(path). */
  function chooseFolderButton(input, prompt, say, onPicked) {
    const b = el('button', { class: 'btn', type: 'button', text: 'Choose folder…', title: 'Pick the folder in Finder or File Explorer' });
    b.addEventListener('click', async () => {
      b.disabled = true; const label = b.textContent; b.textContent = 'Choosing…';
      try {
        const r = await api('/api/pick-folder', json('POST', { prompt }));
        if (r && r.path) { input.value = r.path; if (onPicked) await onPicked(r.path); }
      } catch (e) { say(e.message, true); }
      finally { b.disabled = false; b.textContent = label; }
    });
    return b;
  }

  // ---------------------------------------------------------------- paper lookup keys (app/apikeys.py)
  const KEY_HELP = {
    s2: 'Request one on Semantic Scholar’s API page. The form asks how you’ll use it (50+ words) and which endpoints: the README (Free keys for looking papers up) has text to paste into each field. They review requests by hand; the key arrives by email, usually after a few days.',
    openalex: 'Recommended: without a key, OpenAlex shares one small daily allowance with everyone on your network, and runs out. A free key (sign up at openalex.org, then Settings → API) gives this app its own.',
  };
  async function renderKeys(sec, say) {
    let st;
    try { st = await api('/api/lookup-keys'); } catch { return; }
    for (const [sid, k] of Object.entries(st)) {
      const inp = el('input', { type: 'password', autocomplete: 'off', spellcheck: 'false', id: `ls-key-${sid}`,
        placeholder: k.set ? `Saved (ends ${k.hint.replace('…', '')})` : `${k.name} API key`, 'aria-label': `${k.name} API key` });
      const save = el('button', { class: 'btn', type: 'button', text: 'Save' });
      const forget = el('button', { class: 'btn btn-text', type: 'button', text: 'Remove', hidden: !k.set || k.from_env });
      save.addEventListener('click', async () => {
        try {
          const out = await api('/api/lookup-keys', json('PUT', { service: sid, key: inp.value.trim() }));
          inp.value = ''; inp.placeholder = out[sid].set ? `Saved (ends ${out[sid].hint.replace('…', '')})` : `${k.name} API key`;
          forget.hidden = !out[sid].set;
          say(out[sid].set ? `${k.name} key saved.` : `${k.name} key removed.`);
        } catch (e) { say(e.message, true); }
      });
      forget.addEventListener('click', async () => {
        try { await api('/api/lookup-keys', json('PUT', { service: sid, key: '' })); inp.placeholder = `${k.name} API key`; forget.hidden = true; say(`${k.name} key removed.`); }
        catch (e) { say(e.message, true); }
      });
      sec.append(el('div', { class: 'ls-key' },
        el('label', { class: 'ls-p', for: `ls-key-${sid}` }, el('b', { text: k.name + ' ' }), KEY_HELP[sid] || '', ' ',
          el('a', { href: k.get_url, target: '_blank', rel: 'noopener noreferrer', text: 'Get a free key' }),
          k.from_env ? el('span', { text: ` (set by the ${k.env} environment variable)` }) : null),
        el('div', { class: 'ls-row' }, inp, save, forget)));
    }
  }

  // ---------------------------------------------------------------- AI usage (app/budget.py)
  // How much each request may send, so research brain doesn't eat your plan's limits. Nothing runs the AI
  // by itself: every request starts from something you did, or a feature you turned on (automatic figure polish,
  // a question's weekly agent search); left open and idle, research brain sends nothing.
  const USAGE_LEVELS = [
    ['light', 'Light', 'The smallest requests. Answers lean on the best passages, chat remembers less.'],
    ['balanced', 'Balanced', 'Recommended. A paper is sent whole only when it is short.'],
    ['thorough', 'Thorough', 'The most context. Uses your plan’s limits fastest.'],
  ];
  const fmtTok = (n) => (n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n));
  const PURPOSE = { chat: 'Chat', critique: 'Critiques', research: 'Research', 'research tool': 'Research lookups',
    explain: 'Link explanations', 'review check': 'Review checks', 'card-extraction': 'Idea cards', 'question summary': 'Question summaries' };
  function renderUsage(sec, say) {
    const box = el('div', {});
    const head = el('div', { class: 'ls-h', id: 'ls-ai-usage', text: 'AI usage' });
    const planBox = el('div', { class: 'ls-plan' });
    sec.append(head,
      el('p', { class: 'ls-p', text: 'Every request uses your AI plan’s limits. Choose how much research brain may send each time. The AI only runs for something you do, or a feature you turned on; left open and idle, research brain sends nothing.' }), box, planBox);
    if (window.__rbCompact) sec.append(window.__rbCompact.settingsRow(say));  // long conversations (static/compact.js)
    // ---- your plan (app/planlimits.py): when to ask before the last of it, which plan, your own limits
    const WIN = [['five_hour', '5-hour session'], ['day', 'Day'], ['seven_day', 'Week'], ['month', 'Month']];
    async function planSave(patch, msg) {
      try { paintPlan(await api('/api/plan-usage/settings', json('PUT', patch))); if (msg) say(msg); if (window.__rbUsage) window.__rbUsage.refresh(); }
      catch (e) { say(e.message, true); }
    }
    function paintPlan(d) {
      planBox.replaceChildren();
      const s = d.settings || {};
      const a = (d.agents || []).find((x) => x.provider === d.active) || null;
      planBox.append(el('div', { class: 'ls-h', text: 'Your plan', style: 'margin-top:14px' }));
      // the buffer: 0 (off) to 50% of a window, the same setting as in the AI usage popover (static/usage.js)
      const pct = Math.round((s.buffer ?? 0.1) * 100);
      const inp = el('input', { type: 'number', id: 'ls-plan-buffer', class: 'ls-plan-buffer-in', min: '0', max: '50', step: '1', inputmode: 'numeric',
        title: '0 turns it off; up to 50' });
      inp.value = String(pct);
      inp.addEventListener('change', () => {
        const t = inp.value.trim(), n = Number(t);
        if (t === '' || !Number.isFinite(n) || n < 0 || n > 50) { say('Ask before the last 0% (off) to 50% of a window.', true); inp.value = String(pct); return; }
        const v = Math.round(n);
        planSave({ buffer: v / 100 }, v ? `Research brain asks before using the last ${v}% of a window.` : 'It won’t ask before the last of your plan.');
      });
      planBox.append(el('label', { class: 'ls-row', for: 'ls-plan-buffer' }, el('span', { class: 'ls-p', text: 'Ask before using the last ' }), inp,
        el('span', { class: 'ls-p', text: '% of a window (0 turns it off)' })));
      if (!a) { planBox.append(el('p', { class: 'ls-p', text: 'No AI agent is connected.' })); return; }
      if (a.local) { planBox.append(el('p', { class: 'ls-p', text: `${a.name}: ${a.note || 'no limit.'}` })); return; }
      const reported = (a.windows || []).some((w) => w.kind === 'reported');
      planBox.append(el('p', { class: 'ls-p', text: reported
        ? `${a.name} reports how much of your plan is used with each request: the meter in the top bar shows it.`
        : `${a.name} doesn’t report how much of your plan is left. Pick your plan for an estimate from what research brain sends; use of the same plan elsewhere isn’t counted.` }));
      const ps = el('select', { id: 'ls-plan-pick' }, el('option', { value: '', text: 'Not set' }), ...(a.plans || []).map((p) => el('option', { value: p.id, text: p.name })));
      ps.value = a.plan || '';
      ps.addEventListener('change', () => planSave({ provider: a.provider, plan: ps.value }, 'Plan saved.'));
      planBox.append(el('label', { class: 'ls-row', for: 'ls-plan-pick' }, el('span', { class: 'ls-p', text: `${a.name} plan: ` }), ps));
      // your own limits, for an estimate (blank: the plan's published one, if it has one)
      const own = (s.limits || {})[a.provider] || {};
      const unit = el('select', { id: 'ls-plan-unit' }, el('option', { value: 'tokens', text: 'tokens' }), el('option', { value: 'requests', text: 'requests' }));
      unit.value = own.unit || 'tokens';
      const inputs = WIN.map(([w, t]) => {
        const i = el('input', { type: 'number', min: '1', step: '1', id: `ls-plan-${w}`, placeholder: t, 'aria-label': `${t} limit` });
        if (own[w]) i.value = String(own[w]);
        return [w, i];
      });
      const saveLim = el('button', { class: 'btn btn-sm', type: 'button', text: 'Save limits', onclick: () => {
        const lim = { unit: unit.value };
        for (const [w, i] of inputs) if (i.value.trim()) lim[w] = Number(i.value);
        planSave({ provider: a.provider, limits: lim }, 'Limits saved.');
      } });
      planBox.append(el('details', { class: 'ls-plan-own' }, el('summary', { text: 'Your own limits (for an estimate)' }),
        el('p', { class: 'ls-p', text: 'If you know your plan’s limit, enter it; leave a window empty to skip it.' }),
        el('div', { class: 'ls-row' }, el('span', { class: 'ls-p', text: 'Counted in ' }), unit),
        el('div', { class: 'ls-row ls-plan-lims' }, ...inputs.map(([, i]) => i)), el('div', { class: 'ls-row' }, saveLim)));
    }
    api('/api/plan-usage').then(paintPlan).catch(() => {});
    let cur = null;
    // one save after another: two sent at once (Deep, then Fast at once) reach the server on two threads in either
    // order, and the earlier choice could be the one kept, and painted
    let saving = Promise.resolve();
    function save(patch, msg) {
      saving = saving.then(async () => {
        // the controls already show what was chosen: they are drawn again only when it could not be saved. Drawn
        // again after every save, they were replaced under a second click made straight after the first, and that
        // click chose nothing (a release test once, and anyone quick with the mouse).
        try { cur = await api('/api/ai-usage', json('PUT', patch)); say(msg); }
        catch (e) { paint(); say(e.message, true); }
      });
      return saving;
    }
    function paint() {
      box.replaceChildren();
      for (const [id, name, desc] of USAGE_LEVELS) {
        const r = el('input', { type: 'radio', name: 'ls-ai-usage', value: id, id: `ls-ai-usage-${id}` });
        r.checked = cur.level === id;
        r.addEventListener('change', () => { if (r.checked) save({ level: id }, `AI usage: ${name}.`); });
        box.append(el('label', { class: 'ls-check', for: `ls-ai-usage-${id}` }, r,
          el('span', {}, el('b', { text: name }), document.createTextNode(` · ${desc}`))));
      }
      const lm = el('input', { type: 'checkbox', id: 'ls-light-model' });
      lm.checked = !!cur.light_model_small_jobs;
      lm.addEventListener('change', () => save({ light_model_small_jobs: lm.checked },
        lm.checked ? 'Small jobs use the lighter model.' : 'Small jobs use your chosen model.'));
      box.append(el('label', { class: 'ls-check', for: 'ls-light-model' }, lm,
        el('span', { text: 'Use a lighter model for small jobs: explaining a link, checking a review answer, suggesting idea cards (Claude: Haiku).' })));
      // app/budget.py DEPTHS: how long the AI thinks before a chat answer (Claude Code's --effort), and how much it reads
      box.append(el('div', { class: 'ls-h', text: 'Answer depth', style: 'margin-top:12px' }));
      for (const [id, name, desc] of [['fast', 'Fast', 'quickest, with the least thinking: answers at once unless the question needs more'],
        ['standard', 'Standard', 'thinks a little before answering'],
        ['deep', 'Deep', 'reads more of your library first: more passages for each answer, and an interactive page gets more thought, so it takes longer']]) {
        const r = el('input', { type: 'radio', name: 'ls-answer-depth', value: id, id: `ls-answer-depth-${id}` });
        r.checked = (cur.answer_depth || 'standard') === id;
        r.addEventListener('change', () => { if (r.checked) save({ answer_depth: id }, `Answer depth: ${name}.`); });
        box.append(el('label', { class: 'ls-check', for: `ls-answer-depth-${id}` }, r,
          el('span', {}, el('b', { text: name }), document.createTextNode(` · ${desc}`))));
      }
      // static/harness.js: the AI looks at a picture of each figure it made and improves it (POST /api/blocks/polish)
      const pol = el('input', { type: 'checkbox', id: 'ls-auto-polish', disabled: true });
      const polNote = el('span', { text: 'Polish figures automatically: after an answer, your AI looks at a picture of each chart or diagram it made and improves it. One extra request per figure.' });
      box.append(el('label', { class: 'ls-check', for: 'ls-auto-polish' }, pol, polNote));
      api('/api/blocks/polish').then((p) => {
        pol.checked = !!(p.saved != null ? p.saved : p.auto); pol.disabled = false;
        if (!p.available) polNote.textContent += ` (${p.agent || 'Your current AI'} doesn't accept image input in locked mode; this will run automatically whenever you use Claude Code or a local vision model.)`;
        pol.addEventListener('change', () => api('/api/blocks/polish', json('PUT', { auto: pol.checked }))
          .then(() => { say(pol.checked ? 'New figures will be polished automatically when your AI supports images.' : 'Figures are polished only when you press Polish.'); if (window.RBHarness) window.RBHarness.loadSetting(); })
          .catch((e) => say(e.message, true)));
      }).catch(() => {});
      const u = cur.usage || {};
      const days = u.by_day || [];
      // Output: what the AI wrote (the main number); Input: what you typed (app/budget.py usage, as in static/usage.js)
      // input: what you typed; output: everything else research brain used your plan for (static/usage.js)
      const typedOf = (x) => (x && (x.input != null ? x.input : x.typed)) || 0;
      const outOf = (x) => (x && (x.output != null ? x.output : Math.max(0, (x.total || 0) - (x.typed || 0)))) || 0;
      const max = Math.max(1, ...days.map((d) => typedOf(d) + outOf(d)));
      const bars = el('div', { class: 'ls-usage', role: 'img', 'aria-label': `About ${fmtTok(outOf(u))} output and ${fmtTok(typedOf(u))} input you typed in the last 7 days` });
      for (const d of days) {
        const typed = typedOf(d), got = outOf(d), all = typed + got;
        const pct = Math.max(4, Math.round((all / max) * 100));
        const wd = new Date(d.day + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'short' });
        const stack = el('div', { class: 'stack' + (all ? '' : ' zero'), style: `height:${all ? `calc((100% - 16px) * ${pct / 100})` : '1px'}` },
          got ? el('div', { class: 'bar rcv', style: `flex:${got}` }) : null,
          typed ? el('div', { class: 'bar', style: `flex:${typed}` }) : null);
        bars.append(el('div', { class: 'b', title: `${d.day}: about ${fmtTok(got)} output, ${fmtTok(typed)} input` }, stack, el('div', { class: 'd', text: wd })));
      }
      const top = (u.by_purpose || []).slice().sort((a, b) => outOf(b) - outOf(a)).slice(0, 3).map((p) => `${(window.__rbUsage && window.__rbUsage.purposeName) ? window.__rbUsage.purposeName(p.purpose) : (PURPOSE[p.purpose] || p.purpose)} ${fmtTok(outOf(p))} output`).join(' · ');
      const key = el('div', { class: 'ls-usage-key' }, el('span', { class: 'k rcv' }), document.createTextNode(' Output (everything else research brain used your plan for) '),
        el('span', { class: 'k' }), document.createTextNode(' Input (what you typed)'));
      box.append(el('div', { class: 'ls-h', text: 'Last 7 days', style: 'margin-top:12px' }), bars, key,
        el('div', { class: 'ls-usage-sum' }, document.createTextNode(`About ${fmtTok(outOf(u))} output and ${fmtTok(typedOf(u))} input in ${u.requests || 0} request${u.requests === 1 ? '' : 's'}`),
          top ? el('span', { class: 'm', text: ` · ${top}` }) : null),
        el('p', { class: 'ls-p', text: (u.reported ? 'Counted in tokens as your agent reports them: the count your plan goes by.' : 'An estimate in tokens (characters ÷ 4): your agent reported no token counts.') + ' Input is what you typed (your questions, follow-ups and text you pasted in). Output is everything else research brain used your plan for: the papers, notes and conversation it sent along, and what the AI wrote back.' + (u.untyped ? ' Older requests didn’t record what you typed, so they show no input.' : '') }));
    }
    api('/api/ai-usage').then((d) => { cur = d; paint(); }).catch((e) => box.replaceChildren(el('p', { class: 'ls-p', text: `Couldn’t load AI usage: ${e.message}` })));
    return head;
  }

  // ---------------------------------------------------------------- AI agent choice
  function agentStatus(a) {
    const d = a.detection || {};
    if (!d.available) return ['no', a.kind === 'local-server' ? 'not running' : 'not found'];
    if (d.signed_in === false) return ['warn', 'installed, no sign-in seen'];
    if (d.signed_in === true) return ['ok', a.kind === 'local-server' ? 'running' : 'installed, signed in'];
    return ['ok', 'installed'];
  }

  let showAllAgents = false;   // tools that are not set up stay folded away once one AI works, until you ask for them
  /** The AIs on this computer: `list` is for choosing one (the AI tab), `checks` for testing them (the Checks tab). */
  async function renderAgents(list, say, fresh, checks) {
    list.replaceChildren(el('li', { class: 'sub', text: 'Checking which AI tools are on this computer…' }));
    if (checks) checks.replaceChildren(el('li', { class: 'sub', text: 'Checking which AI tools are on this computer…' }));
    let data;
    try { data = await (window.__rbAgents ? window.__rbAgents(fresh ? 'probe' : true) : api('/api/agents' + (fresh ? '?fresh=true' : ''))); }
    catch (e) { for (const l of [list, checks]) if (l) l.replaceChildren(el('li', { class: 'sub', text: `Couldn’t check. ${e.message}` })); return; }
    list.replaceChildren();
    if (checks) checks.replaceChildren();
    const anyReady = data.agents.some((x) => (x.detection || {}).available);
    const folded = [];
    for (const a of data.agents) {
      const d = a.detection || {};
      const [cls, label] = agentStatus(a);
      const radio = el('input', { type: 'radio', name: 'rb-agent', value: a.id, 'aria-label': a.name });
      radio.checked = a.id === data.active;
      const choose = async (extra = {}) => {
        try {
          const r = await api('/api/agents/active', json('PUT', Object.assign({ id: a.id }, extra)));
          const ok = r.agent && r.agent.detection && r.agent.detection.available;
          say(ok ? `research_brain now uses ${a.name}.` : `Saved: ${a.name}. It isn’t ready yet. ${(r.agent.detection || {}).note || ''}`, !ok);
          const app = rb(); if (app && app.loadStatus) app.loadStatus();
          if (ok && window.__rbCapability) await window.__rbCapability.chosen(a.id);  // a model new here is checked once (static/capability.js)
          renderAgents(list, say, false, checks);
        } catch (e) { say(e.message, true); renderAgents(list, say, false, checks); }
      };
      radio.addEventListener('change', () => { if (radio.checked) choose(); });
      const li = el('li', { class: d.available ? '' : 'off' },
        el('label', { class: 'top' }, radio, el('span', { class: 'nm', text: a.name }),
          el('span', { class: `st ${cls}`, text: label + (d.version ? ` · ${d.version}` : '') })),
        el('div', { class: 'sub', text: a.cost_note || '' }));
      if (d.note) li.append(el('div', { class: 'sub', text: d.note }));
      if (!d.available && a.home) {
        li.append(el('div', { class: 'sub' }, el('a', { href: a.home, target: '_blank', rel: 'noopener noreferrer', text: a.kind === 'local-server' ? 'How to get it' : 'How to install' })));
      }
      if ((a.setup || []).length) {
        // from nothing to working, step by step; open while it isn't ready. `text in backticks` is something to type
        const code = (t) => t.split('`').map((part, i) => (i % 2 ? el('code', { text: part }) : document.createTextNode(part)));
        li.append(el('details', Object.assign({ class: 'sub ag-setup' }, (d.available && d.signed_in === true) ? {} : { open: '' }),
          el('summary', { text: 'Set it up, step by step' }),
          el('ol', null, ...a.setup.map((t) => el('li', null, ...code(t))))));
        if ((a.trouble || []).length) {  // what each message means and what to do about it
          li.append(el('details', { class: 'sub ag-setup ag-trouble' },
            el('summary', { text: 'If it does not work' }),
            el('ul', null, ...a.trouble.map(([see, fix]) => el('li', null, el('b', null, ...code(see)), document.createTextNode(': '), ...code(fix))))));
        }
      }
      if (d.available) {
        const out = el('span', { class: 'ag-test-out', role: 'status' });
        const test = el('button', { class: 'btn', type: 'button', text: 'Test', 'aria-label': `Test ${a.name}` });
        test.addEventListener('click', async () => {
          test.disabled = true;
          out.className = 'ag-test-out';
          out.textContent = `Asking ${a.name} one small question…`;
          try {
            const r = await api('/api/agents/test', json('POST', { id: a.id }));
            out.classList.add(r.ok ? 'ok' : 'bad');
            out.textContent = r.ok ? `It works: answered “${r.answer}” in ${r.seconds} s.` : r.error;
          } catch (e) { out.classList.add('bad'); out.textContent = e.message; }
          test.disabled = false;
        });
        // (in the Checks tab, one entry for each AI that is ready)
        const ck = el('li', { 'data-agent': a.id },
          el('div', { class: 'top' }, el('span', { class: 'nm', text: a.name }), a.id === data.active ? el('span', { class: 'ck-use', text: 'In use' }) : null,
            el('span', { class: `st ${cls}`, text: label + (d.version ? ` · ${d.version}` : '') })),
          el('div', { class: 'row ag-test' }, test, out));
        if (d.signed_in !== false && window.__rbCapability) ck.append(window.__rbCapability.block(a));  // what this model can do here
        if (checks) checks.append(ck);
      }
      if (a.kind === 'local-server' && a.context && a.context.window) {
        // the chosen model's context window (what the model is good for here: static/capability.js, above)
        const k = (n) => (n >= 1000 ? `${Math.round(n / 1000)}k` : String(n));
        const c = a.context;
        li.append(el('div', { class: 'sub', text: `${c.model}: reads up to ${k(c.window)} tokens at once`
          + (c.model_limit > c.window ? `; the model itself allows ${k(c.model_limit)}, a larger window needs more memory.` : '.') }));
        li.append(el('div', { class: 'sub', text: 'The first answer after a pause takes longer (the model loads).' }));
      }
      if (a.kind === 'local-server') {
        const row = el('div', { class: 'row' });
        if ((a.models || []).length) {
          const sel = el('select', { 'aria-label': `${a.name} model` }, el('option', { value: '', text: `Default (${a.models[0]})` }),
            ...a.models.map((m) => el('option', { value: m, text: m })));
          sel.value = a.models.includes(a.model) ? a.model : '';
          sel.addEventListener('change', () => choose({ model: sel.value }));
          row.append(sel);
        }
        const url = el('input', { type: 'text', value: a.url || '', spellcheck: 'false', 'aria-label': `${a.name} address`, placeholder: 'http://127.0.0.1:…' });
        const save = el('button', { class: 'btn', type: 'button', text: 'Use this address' });
        save.addEventListener('click', () => choose({ url: url.value.trim() }));
        row.append(url, save);
        li.append(row);
      }
      if (anyReady && !d.available && a.id !== data.active) { li.hidden = !showAllAgents; folded.push(li); }
      list.append(li);
    }
    const again = el('button', { class: 'btn', type: 'button', text: 'Check again', title: 'Look again for the AI tools on this computer' });
    again.addEventListener('click', () => renderAgents(list, say, true, checks));
    const more = el('button', { class: 'btn', type: 'button', id: 'ls-agents-more', hidden: !folded.length });
    const label = () => { more.textContent = showAllAgents ? 'Hide the ones that are not set up' : `Show ${folded.length} more that ${folded.length === 1 ? 'is' : 'are'} not set up`; more.setAttribute('aria-expanded', String(showAllAgents)); };
    more.addEventListener('click', () => { showAllAgents = !showAllAgents; for (const li of folded) li.hidden = !showAllAgents; label(); });
    label();
    // (looking again is how setting an AI up ends, so it stays under the list it is set up in, and is in Checks too)
    list.append(el('li', null, el('div', { class: 'ls-row' }, again, more)));
    if (checks) {
      if (!checks.childElementCount) checks.append(el('li', { class: 'sub', text: 'No AI is set up yet. The AI tab says how to set one up.' }));
      const again2 = el('button', { class: 'btn', type: 'button', text: 'Check again', title: again.title });
      again2.addEventListener('click', () => renderAgents(list, say, true, checks));
      checks.append(el('li', null, el('div', { class: 'ls-row' }, again2)));
    }
  }

  /** A small dialog above everything else, built like the app's own confirm dialog (same card, same buttons).
   *  `body`: nodes under the title. `onOk()` returns the value to resolve with, or undefined to stay open (it
   *  shows why itself). Enter confirms, Esc and a click outside cancel (null). */
  function askDialog({ title, body, okLabel, onOk, focus }) {
    return new Promise((resolve) => {
      const ok = el('button', { class: 'btn btn-primary', type: 'button', text: okLabel });
      const cancel = el('button', { class: 'btn', type: 'button', text: 'Cancel' });
      const card = el('div', { class: 'modal-card vx-card', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'vx-title' },
        el('div', { class: 'modal-title', id: 'vx-title', text: title }), ...body, el('div', { class: 'modal-actions' }, cancel, ok));
      const wrap = el('div', { class: 'modal', id: 'vault-dialog' }, card);
      const prev = document.activeElement;
      const done = (v) => {
        document.removeEventListener('keydown', key, true);
        wrap.remove();
        if (prev && prev.focus && prev.isConnected) prev.focus();
        resolve(v);
      };
      const confirm = () => { const v = onOk(); if (v !== undefined) done(v); };
      // capture: this dialog is on top, so Esc closes it alone (not Library settings underneath)
      function key(e) {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(null); }
        else if (e.key === 'Enter' && !e.isComposing && e.target !== cancel) { e.preventDefault(); e.stopPropagation(); confirm(); }
      }
      document.addEventListener('keydown', key, true);
      ok.addEventListener('click', confirm);
      cancel.addEventListener('click', () => done(null));
      wrap.addEventListener('mousedown', (e) => { if (e.target === wrap) done(null); });
      document.body.appendChild(wrap);
      setTimeout(() => (focus || cancel).focus(), 0);
    });
  }
  const passField = (label, auto) => {
    const input = el('input', { type: 'password', autocomplete: auto, spellcheck: 'false', autocapitalize: 'off' });
    return { input, row: el('label', { class: 'vx-field' }, el('span', { text: label }), input) };
  };

  /** What the file will hold and who can read it (the server's words: GET /api/vault/export/plan "warning"),
   *  and an optional passphrase, typed twice. Resolves { passphrase } ('' = no encryption) or null (cancelled). */
  function exportDialog(w) {
    const one = passField('Passphrase (optional)', 'new-password');
    const two = passField('Type it again', 'new-password');
    const note = el('p', { class: 'vx-note', id: 'vx-note' });
    const err = el('p', { class: 'vx-err', id: 'vx-err', role: 'alert' });
    const fresh = () => { note.textContent = one.input.value ? w.passphrase : w.no_passphrase; err.textContent = ''; };
    one.input.addEventListener('input', fresh);
    two.input.addEventListener('input', () => { err.textContent = ''; });
    fresh();
    const text = [w.contains, w.pdfs, w.not_included, w.beside, w.readable].filter(Boolean)
      .map((t) => el('p', { class: 'modal-text', text: t }));
    return askDialog({
      title: w.title, okLabel: 'Export', focus: one.input, body: [...text, one.row, two.row, note, err],
      onOk() {
        if (one.input.value !== two.input.value) {
          err.textContent = one.input.value ? 'The two passphrases are different. Type the same one twice.' : 'Type the passphrase in the first box too, or empty both.';
          (one.input.value ? two.input : one.input).focus();
          return undefined;
        }
        return { passphrase: one.input.value };
      },
    });
  }

  /** The passphrase never goes in an address: it is sent once as JSON, the server holds it in memory for two
   *  minutes under an id that works once, and the download or the import names that id. */
  const holdPassphrase = async (passphrase) => (await api('/api/vault/passphrase', json('POST', { passphrase }))).id;

  /** Export: first what the file holds and an optional passphrase, then how big it will be and whether there's
   *  room (sizes only, so nothing in OneDrive downloads), and a choice about PDFs that are online only, then the
   *  download. */
  async function exportZip(pdfs) {
    const mb = (b) => (b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB' : Math.max(1, Math.round(b / 1e6)) + ' MB');
    let online = false, passphrase = '';
    try {
      let p = await api(`/api/vault/export/plan?pdfs=${pdfs}&online=false`);
      const choice = await exportDialog(p.warning);
      if (!choice) return;
      passphrase = choice.passphrase;
      const R = rb() || {};
      if (p.online && R.confirmDialog) {
        const c = await R.confirmDialog(`${p.online} PDF${p.online === 1 ? ' is' : 's are'} online only`,
          `They’re in the cloud, not on this computer. Leaving them out keeps the zip small and downloads nothing; they stay safe where they are.\n\nPutting them in downloads them first (${mb(p.online_bytes)}), and they stay on this computer afterwards.`,
          'Leave them out', `Download and include (${mb(p.online_bytes)})`);
        if (c === false) return;
        if (c === 'alt') { online = true; p = await api(`/api/vault/export/plan?pdfs=${pdfs}&online=true`); }
      }
      if (!p.room) {
        toast(`Not enough space for the library zip: it needs about ${p.need_text} (the zip, then your downloaded copy), and ${p.free_text} is free.${pdfs ? ' Try exporting without the PDFs.' : ''}`, 'error', { ms: 12000 });
        return;
      }
      let href = `/api/vault/export?pdfs=${pdfs ? 'true' : 'false'}&online=${online}`;
      if (passphrase) href += `&pass_id=${encodeURIComponent(await holdPassphrase(passphrase))}`;
      const a = el('a', { href, download: '' });
      document.body.appendChild(a); a.click(); a.remove();
    } catch (e) { toast(e.message, 'error'); return; }
    toast(passphrase ? 'Preparing your encrypted library file. Your browser will download it in a moment.'
      : 'Preparing your library zip. Your browser will download it in a moment.');
  }

  const ENC_MAGIC = [0x52, 0x42, 0x56, 0x41, 0x55, 0x4c, 0x54, 0x00];  // "RBVAULT\0": an encrypted export (app/vaultcrypt.py)
  async function isEncrypted(file) {
    try {
      const head = new Uint8Array(await file.slice(0, ENC_MAGIC.length).arrayBuffer());
      return head.length === ENC_MAGIC.length && ENC_MAGIC.every((b, i) => head[i] === b);
    } catch { return false; }
  }

  /** Asks for the passphrase of an encrypted export; `why` is what went wrong with the last try. */
  function importPassDialog(fileName, why) {
    const one = passField('Passphrase', 'off');
    const err = el('p', { class: 'vx-err', id: 'vx-err', role: 'alert', text: why || '' });
    one.input.addEventListener('input', () => { err.textContent = ''; });
    return askDialog({
      title: 'This export is protected', okLabel: 'Import', focus: one.input,
      body: [el('p', { class: 'modal-text', text: `“${fileName}” was encrypted with a passphrase when it was exported. Type that passphrase to import it.` }), one.row, err],
      onOk() {
        if (!one.input.value) { err.textContent = 'Type the passphrase.'; one.input.focus(); return undefined; }
        return one.input.value;
      },
    });
  }

  function importZip(say = (t, err) => toast(t, err ? 'error' : 'info')) {
    const input = el('input', { type: 'file', accept: '.zip,.rbvault,application/zip' });
    input.addEventListener('change', async () => {
      const f = input.files && input.files[0];
      if (!f) return;
      const suggested = (f.name.replace(/\.(zip|rbvault)$/i, '').toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40)) || 'imported';
      const name = ((await rb().promptDialog('Name for the imported library (a new profile):', { value: suggested, okLabel: 'Import' })) || '').trim().toLowerCase();
      if (!name) return;
      const encrypted = await isEncrypted(f);
      let why = '';
      for (;;) {  // an encrypted export: ask again after a wrong passphrase, until it opens or you cancel
        let url = `/api/vault/import?profile=${encodeURIComponent(name)}`;
        try {
          if (encrypted) {
            const passphrase = await importPassDialog(f.name, why);
            if (passphrase == null) { say('Import cancelled. Nothing was imported.'); return; }
            url += `&pass_id=${encodeURIComponent(await holdPassphrase(passphrase))}`;
          }
          say(`Importing ${f.name}…`);
          const r = await api(url, { method: 'POST', headers: { 'Content-Type': 'application/zip' }, body: f });
          // (Settings opened again, with the new profile in the list: said there, the old line is gone with the old window)
          const allows = (r.allows || []).length ? `Settings that came with it: ${r.allows.join('; ')}. Change them in Library settings, Permissions, after switching to it.` : '';
          const remembers = r.remembers ? `Memory that came with it: ${r.remembers}. Read and delete it in Memory, above the chat, after switching to it.` : '';
          const notice = [allows, remembers].filter(Boolean).join(' ');
          const tell = ((open || notice) && await openSettings('profiles')) || say;
          tell(`Imported ${r.notes} ${r.notes === 1 ? 'note' : 'notes'} into profile “${name}”. Switch to it under Profiles.${r.skipped_count ? ` ${r.skipped_count} ${r.skipped_count === 1 ? 'file was' : 'files were'} left out: ${r.skipped.slice(0, 5).join(', ')}${r.skipped_count > 5 ? ' and more' : ''}.` : ''}`, false, notice);
          return;
        } catch (e) {
          say(`Import failed. ${e.message}`, true);
          if (!encrypted || !/passphrase/i.test(e.message)) return;
          why = `${e.message}. Nothing was imported.`;
        }
      }
    });
    input.click();
  }

  // ---------------------------------------------------------------- UI state kept in the library
  // These localStorage keys (the "rb." prefix is the app's) are mirrored to vault/state/ui.json, so a new
  // browser or a cleared cache gets them back. Restoring needs one reload, because app.js reads them at boot.
  const SYNC = /^(panelW|theme|figTarget|projStyle|showSim|showCites|lines|ambient|threshold\..*|graphFilter|graphViews|chatMode|researchFast|tour\.done|cmd\.recent)$/;
  // (the filter and the saved views of the map name things of one library: kept with it, static/drafts.js at)
  const OF_LIBRARY = ['graphFilter', 'graphViews'];
  const kept = (k) => { try { return JSON.parse(localStorage.getItem(window.RBDrafts.at(k)) || 'null'); } catch { return null; } };
  const snapshot = () => {
    const out = {};
    for (const k of OF_LIBRARY) if (kept(k) !== null) out[k] = kept(k);
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (!k || !k.startsWith('rb.') || !SYNC.test(k.slice(3)) || OF_LIBRARY.includes(k.slice(3))) continue;
        // (null is "not set", which the server doesn't keep: sent, it looked unsaved and was sent again every 3 seconds)
        try { const v = JSON.parse(localStorage.getItem(k)); if (v !== null) out[k.slice(3)] = v; } catch { /* not ours */ }
      }
    } catch { /* storage blocked */ }
    const S = rb() && rb().S;
    if (S && S.selected) out.lastNote = S.selected;
    return out;
  };
  let pushed = null;
  // A key another script saves by itself (the project style, static/looks.js) says what the library now holds, so
  // the value is not sent a second time from here later, over what another window saved in between. Said before
  // the library's state was read at the start: kept, and laid over it.
  const known = {};
  window.addEventListener('rb:ui-state-known', (e) => {
    const d = e.detail || {};
    if (typeof d.key !== 'string' || !SYNC.test(d.key)) return;
    const v = d.value === undefined ? null : JSON.parse(JSON.stringify(d.value));
    known[d.key] = v;
    if (pushed === null) return;
    if (v === null) delete pushed[d.key]; else pushed[d.key] = v;
  });
  async function push() {
    const now = snapshot();
    if (pushed === null) return;
    const diff = {};
    for (const [k, v] of Object.entries(now)) if (JSON.stringify(v) !== JSON.stringify(pushed[k])) diff[k] = v;
    for (const k of Object.keys(pushed)) if (!(k in now) && k !== 'lastNote') diff[k] = null;
    if (!Object.keys(diff).length) return;
    try { await api('/api/ui-state', json('PUT', { state: diff })); pushed = Object.assign({}, pushed, diff); for (const k in diff) if (diff[k] === null) delete pushed[k]; }
    catch { /* offline: try again next tick */ }
  }
  async function restore() {
    let srv;
    try { srv = await api('/api/ui-state'); } catch { /* not there: what this browser has is used */ }
    const state = (srv && srv.state) || {};
    await window.RBDrafts.ready;
    try {
      // what an earlier version kept without its library is in the library's own copy
      for (const k of OF_LIBRARY) { if (kept(k) === null && state[k] != null) localStorage.setItem(window.RBDrafts.at(k), JSON.stringify(state[k])); localStorage.removeItem('rb.' + k); }
    } catch { /* storage blocked */ }
    window.dispatchEvent(new CustomEvent('rb:graph-kept'));
    if (!srv) return;
    pushed = Object.assign({}, state);
    for (const [k, v] of Object.entries(known)) { if (v === null) delete pushed[k]; else pushed[k] = v; }
    if (srv.restore === false) return;
    let hasLocal = false;
    try { for (let i = 0; i < localStorage.length; i++) if ((localStorage.key(i) || '').startsWith('rb.')) { hasLocal = true; break; } } catch { return; }
    const keys = Object.keys(state).filter((k) => SYNC.test(k) && !OF_LIBRARY.includes(k));
    let once = false; try { once = sessionStorage.getItem('rb.ui-restored') === '1'; } catch { /* ignore */ }
    if (!hasLocal && keys.length && !once) {  // a fresh browser for this library: bring its settings back
      try {
        for (const k of keys) localStorage.setItem('rb.' + k, JSON.stringify(state[k]));
        sessionStorage.setItem('rb.ui-restored', '1');
        if (state.lastNote && !/note=/.test(location.hash)) sessionStorage.setItem('rb.ui-reopen', String(state.lastNote));
      } catch { return; }
      location.reload();
      return;
    }
    let reopen = null; try { reopen = sessionStorage.getItem('rb.ui-reopen'); sessionStorage.removeItem('rb.ui-reopen'); } catch { /* ignore */ }
    if (reopen && rb() && rb().openNote) setTimeout(() => { try { rb().openNote(reopen, { center: true }); } catch { /* gone */ } }, 600);
  }
  restore();
  setInterval(push, 3000);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') push(); });

  // ---------------------------------------------------------------- menu item, label, notices
  const exportBtn = document.getElementById('btn-export');
  if (exportBtn && !document.getElementById('btn-library-settings')) {
    const item = el('button', { id: 'btn-library-settings', class: 'menu-item', type: 'button' }, 'Library settings',
      el('span', { class: 'menu-hint', text: 'AI agent, profiles, citations, open-access PDFs, backup' }));
    item.addEventListener('click', (e) => {
      e.stopPropagation();
      const m = document.getElementById('view-menu'); if (m) { m.hidden = true; const b = document.getElementById('btn-view-menu'); if (b) b.setAttribute('aria-expanded', 'false'); }
      openSettings();
    });
    const slot = document.getElementById('settings-slot');
    if (slot) slot.replaceWith(item); else exportBtn.before(item);  // first in the Settings menu
  }
  api('/api/library').then((lib) => {
    LIB = lib; renderTag();
    let seen = false; try { seen = sessionStorage.getItem('rb.legacy-notice') === '1'; sessionStorage.setItem('rb.legacy-notice', '1'); } catch { /* ignore */ }
    if (lib.legacy && !seen) toast('Your library is in the app folder. Open Settings › Library settings to move it somewhere safe from updates.');
  }).catch(() => { /* offline; status shows it */ });

  // ---------------------------------------------------------------- commands
  const C = window.RB && window.RB.commands;
  if (C) {
    C.register({ id: 'library.settings', title: 'Library settings', group: 'General',
      description: 'Profile, where your library is saved, open-access PDFs, export and import.',
      aliases: ['settings', 'preferences', 'profile', 'unpaywall', 'email', 'storage', 'data folder', 'vault'], run: () => openSettings() });
    C.register({ id: 'agent.choose', title: 'Choose AI agent', group: 'General',
      description: 'Pick which AI tool on this computer research_brain uses: Claude Code, Codex, Antigravity, Copilot, Ollama and more. No API key.',
      aliases: ['ai', 'agent', 'model', 'claude', 'codex', 'antigravity', 'agy', 'gemini', 'copilot', 'ollama', 'lm studio', 'llm', 'backend'], run: () => openSettings('agent') });
    C.register({ id: 'library.switchProfile', title: 'Switch profile', group: 'Library',
      description: 'Open another library on this computer, or create one.',
      aliases: ['profile', 'library', 'account', 'user'], run: () => openSettings('profiles') });
    C.register({ id: 'library.exportZip', title: 'Export library as a file', group: 'Library',
      description: 'Download your whole library (notes, PDFs, review history) to back it up or move computers.',
      aliases: ['backup', 'download', 'move', 'archive', 'zip', 'encrypt', 'passphrase'], run: () => exportZip(true) });
    C.register({ id: 'library.importZip', title: 'Import a library zip', group: 'Library',
      description: 'Unpack an exported library into a new profile.',
      aliases: ['restore', 'upload', 'move', 'archive'], run: () => importZip() });
    if (C.layer) C.layer({ id: 'library-settings', order: 100, isOpen: () => !!open, close });
  }

  window.__rbSettings = { open: openSettings, exportZip, importZip, push, snapshot, waitForRestart };
})();
