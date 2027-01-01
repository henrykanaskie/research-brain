/* research_brain: data safety in the page (app/safety_api.py).
 * 1. Offline: window.__rbSafety.settingsSection(say) for Settings > Permissions (static/settings.js): one switch
 *    that stops every request research brain itself sends to the internet (app/netgate.py), with what it covers
 *    and what it does not (the AI you chose is separate). GET/PUT /api/offline.
 * 2. Stale saves: window.__rbSafety.staleChoice(note, info, mine) is called by app.js when a save is answered 409
 *    "stale_note" (the note changed somewhere else since it was opened). It shows both texts and resolves 'mine'
 *    (save mine; theirs is kept as a version by the server), 'theirs' (mine is kept as a version first, then
 *    theirs is shown) or null (decide later: nothing is saved, nothing is lost).
 * 3. Versions: a "Versions" button beside "Edited ..." at the foot of a note, and the command "Note versions":
 *    the note's earlier versions (GET /api/notes/{id}/versions), each with Restore.
 * Loaded after app.js and before settings.js.
 */
(() => {
  'use strict';
  const rb = () => window.__rb || null;

  const CSS = `
  .ns-back { position: fixed; inset: 0; z-index: 90; background: color-mix(in srgb, var(--ground) 70%, transparent); display: flex; align-items: center; justify-content: center; padding: 16px; }
  .ns-card { width: min(720px, 100%); max-height: calc(100vh - 32px); display: flex; flex-direction: column; background: var(--sheet); border: 1px solid color-mix(in srgb, var(--rule) 85%, transparent); border-radius: var(--r-lg); box-shadow: var(--elev-shadow); padding: 20px 22px 16px; box-sizing: border-box; }
  .ns-title { font: 600 18px/1.3 var(--serif); margin: 0 0 8px; }
  .ns-title:focus { outline: none; }
  .ns-text { color: var(--ink-2); line-height: 1.55; margin: 0 0 12px; }
  .ns-two { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; min-height: 0; overflow: auto; }
  @media (max-width: 640px) { .ns-two { grid-template-columns: 1fr; } }
  .ns-side { border: 1px solid var(--rule); border-radius: var(--r-md, 8px); padding: 10px 12px; min-width: 0; }
  .ns-side h3 { font: 600 12px var(--sans); margin: 0 0 6px; color: var(--ink); }
  .ns-side .f { font: 500 11.5px var(--sans); color: var(--ink-3); margin: 8px 0 2px; }
  .ns-side pre { margin: 0; font: 13px/1.5 var(--serif); color: var(--ink); white-space: pre-wrap; overflow-wrap: anywhere; max-height: 38vh; overflow: auto; }
  .ns-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; margin-top: 16px; }
  .ns-list { list-style: none; margin: 0; padding: 0; overflow: auto; min-height: 0; }
  .ns-v { display: flex; align-items: baseline; gap: 12px; padding: 10px 0; border-top: 1px solid var(--rule); }
  .ns-v:first-child { border-top: 0; }
  .ns-v .w { flex: none; width: 150px; font: 12.5px/1.4 var(--sans); color: var(--ink); font-variant-numeric: tabular-nums; }
  .ns-v .w small { display: block; color: var(--ink-3); font-size: 11.5px; }
  .ns-v .p { flex: 1; min-width: 0; font: 13.5px/1.45 var(--serif); color: var(--ink-2); overflow-wrap: anywhere; }
  .ns-v .p pre { margin: 6px 0 0; font: 13px/1.5 var(--serif); color: var(--ink); white-space: pre-wrap; max-height: 30vh; overflow: auto; border: 1px solid var(--rule); padding: 8px 10px; }
  .ns-v .a { flex: none; display: flex; gap: 6px; }
  .ns-empty { color: var(--ink-2); padding: 16px 0; line-height: 1.55; }
  .ns-versions-btn { margin-left: 8px; }
  .ns-off-list { margin: 4px 0 8px; padding-left: 18px; color: var(--ink-2); font-size: 12.5px; line-height: 1.55; }
  .ns-off-state { font-weight: 600; }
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
    for (const c of kids.flat(Infinity)) if (c != null) e.append(c);
    return e;
  }
  async function call(method, path, body) {
    const r = rb();
    if (r && r.api) return r.api(method, path, body);
    const res = await fetch(path, { method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined });
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new Error((data && data.detail) || `Request failed (HTTP ${res.status})`);
    return data;
  }

  /** A dialog of our own (the app's confirm box has two answers; these need three, and room for text).
   *  build(done) returns the card's children; done(value) closes it. Esc and a click outside answer `esc`.
   *  data-first has the focus: the title, in one that opens by itself, so that what you are typing just then answers nothing. */
  function dialog(label, build, esc = null) {
    return new Promise((resolve) => {
      const back = el('div', { class: 'ns-back' });
      const prev = document.activeElement;
      const done = (v) => { back.remove(); document.removeEventListener('keydown', onKey, true); if (prev && prev.focus) prev.focus(); resolve(v); };
      const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(esc); } };
      const card = el('div', { class: 'ns-card', role: 'dialog', 'aria-modal': 'true', 'aria-label': label });
      card.append(...build(done).filter(Boolean));
      back.append(card);
      back.addEventListener('mousedown', (e) => { if (e.target === back) done(esc); });
      document.addEventListener('keydown', onKey, true);
      document.body.append(back);
      const first = card.querySelector('[data-first]') || card.querySelector('button');
      if (first) setTimeout(() => first.focus(), 0);
    });
  }

  // ---------------------------------------------------------------- stale saves
  const FIELD = { body: 'Text', title: 'Title', summary: 'Summary', abstract: 'Abstract', answer: 'Answer', quote: 'Quote',
    saved_because: 'Saved because', authors: 'Authors', year: 'Year', venue: 'Venue', url: 'URL', locator: 'Where in the paper', page: 'Page' };
  const words = (v) => (Array.isArray(v) ? v.join('; ') : String(v ?? ''));
  async function staleChoice(note, info, mine) {
    const fields = (info.fields || []).filter((k) => k in mine);
    const side = (head, vals) => el('div', { class: 'ns-side' }, el('h3', { text: head }),
      fields.map((k) => [fields.length > 1 || k !== 'body' ? el('div', { class: 'f', text: FIELD[k] || k }) : null,
        el('pre', { text: words(vals[k]) || '(empty)' })]));
    const pick = await dialog('This note was changed somewhere else', (done) => [
      el('h2', { class: 'ns-title', 'data-first': true, tabindex: -1, text: 'This note was changed somewhere else' }),
      el('p', { class: 'ns-text', text: 'Since you opened it, it was saved from another window, another device or another program. Your text has not been saved over it, and it is still here. Choose which to keep; the other one is kept under Versions, so nothing is lost.' }),
      el('div', { class: 'ns-two' }, side('Yours (not saved yet)', mine), side('Theirs (saved on disk)', info.theirs || {})),
      el('div', { class: 'ns-actions' },
        el('button', { type: 'button', class: 'btn', id: 'ns-later', text: 'Decide later', onclick: () => done(null) }),
        el('button', { type: 'button', class: 'btn', id: 'ns-theirs', text: 'Take theirs', onclick: () => done('theirs') }),
        el('button', { type: 'button', class: 'btn btn-primary', id: 'ns-mine', text: 'Keep mine', onclick: () => done('mine') })),
    ]);
    if (pick !== 'mine') {  // my text, as a version: giving it up must be undoable, and put off, the window may be closed before it is saved
      const keep = {}; for (const k of fields) keep[k] = mine[k];
      try { await call('POST', `/api/notes/${encodeURIComponent(note.id)}/versions`, { fields: keep, library: rb() && rb().Drafts && rb().Drafts.lib }); }
      catch (e) {
        const r = rb(); if (pick && r && r.toast) r.toast(`Your text couldn’t be kept as a version (${e.message}), so it stays here unsaved.`, 'error', { ms: 10000 });
        return null;
      }
    }
    return pick;
  }

  // ---------------------------------------------------------------- versions
  const when = (iso) => { const d = new Date(iso); return isNaN(d) ? iso : d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }); };
  async function openVersions(id) {
    const r = rb();
    if (!id) return;
    if (r && r.flushSave) await r.flushSave();
    let data;
    try { data = await call('GET', `/api/notes/${encodeURIComponent(id)}/versions`); }
    catch (e) { if (r) r.toastErr(e, 'Couldn’t load the versions'); return; }
    const restored = await dialog('Versions of this note', (done) => {
      const row = (v) => {
        const p = el('div', { class: 'p', text: v.preview || '(empty)' });
        const show = el('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Show', onclick: async () => {
          if (p.querySelector('pre')) { p.querySelector('pre').remove(); show.textContent = 'Show'; return; }
          try { const full = await call('GET', `/api/notes/${encodeURIComponent(id)}/versions/${encodeURIComponent(v.id)}`); p.append(el('pre', { text: [...Object.entries(full.other).map(([k, t]) => `${FIELD[k] || k}: ${words(t) || '(empty)'}`), full.body].filter(Boolean).join('\n\n') || '(empty)' })); show.textContent = 'Hide'; }
          catch (e) { if (r) r.toastErr(e, 'Couldn’t open that version'); }
        } });
        const restore = el('button', { type: 'button', class: 'btn btn-sm ns-restore', text: 'Restore', onclick: async () => {
          restore.disabled = true;
          try { await call('POST', `/api/notes/${encodeURIComponent(id)}/versions/${encodeURIComponent(v.id)}/restore`); done(v); }
          catch (e) { restore.disabled = false; if (r) r.toastErr(e, 'Couldn’t restore it'); }
        } });
        return el('li', { class: 'ns-v', 'data-id': v.id },
          el('div', { class: 'w' }, when(v.at), el('small', { text: `${v.why} · ${v.words} word${v.words === 1 ? '' : 's'}` })), p, el('div', { class: 'a' }, show, restore));
      };
      return [
        el('h2', { class: 'ns-title', text: 'Versions of this note' }),
        el('p', { class: 'ns-text', text: `The last ${data.keep} versions of this note’s text are kept on this computer: one before each round of edits, and one whenever text is replaced. Restoring one keeps what is there now as a version too.` }),
        data.versions.length ? el('ul', { class: 'ns-list' }, data.versions.map(row))
          : el('div', { class: 'ns-empty', text: 'No earlier versions yet. One is kept the next time this note’s text changes.' }),
        el('div', { class: 'ns-actions' }, el('button', { type: 'button', class: 'btn', 'data-first': true, text: 'Close', onclick: () => done(null) })),
      ];
    });
    if (restored && r) {
      if (r.reloadCur) await r.reloadCur({ now: true });
      r.toast(`Restored the version from ${when(restored.at)}.`, 'ok');
    }
  }

  const r0 = rb();
  if (r0 && r0.onPanelRender) {
    r0.onPanelRender((note, pbody) => {
      const stamp = pbody.querySelector('#upd-stamp');
      if (!stamp || pbody.querySelector('.ns-versions-btn')) return;
      stamp.after(el('button', { type: 'button', class: 'btn btn-text btn-sm ns-versions-btn', title: 'Earlier versions of this note’s text, to look at or restore',
        text: 'Versions', onclick: () => openVersions(note.id) }));
    });
  }
  const C = window.RB && window.RB.commands;
  if (C && C.register) {
    try {
      C.register({ id: 'note.versions', title: 'Note versions', group: 'Notes',
        description: 'Earlier versions of the open note’s text: look at one or restore it.',
        aliases: ['history', 'restore', 'undo', 'previous version'],
        run: () => { const b = document.querySelector('.ns-versions-btn'); if (b) b.click(); else if (r0) r0.toast('Open a note first.', 'info'); } });
    } catch (e) { console.error(e); }
  }

  // ---------------------------------------------------------------- Offline (Settings)
  function settingsSection(say) {
    const sw = el('input', { type: 'checkbox', id: 'ns-offline' });
    const state = el('span', { class: 'ns-off-state' });
    const covers = el('ul', { class: 'ns-off-list' });
    const not = el('p', { class: 'ls-p' });
    const sec = el('section', { class: 'ls-sec', id: 'ls-offline' },
      el('div', { class: 'ls-h', text: 'Offline' }),
      el('p', { class: 'ls-p', text: 'One switch for everything research brain itself sends to the internet. With Offline on, none of the requests below are made; your library, search, notes and exports work as before.' }),
      el('label', { class: 'ls-check' }, sw, el('span', {}, 'Offline: research brain sends nothing to the internet. ', state)),
      el('div', { class: 'ls-p', text: 'What it turns off:' }), covers, not);
    function paint(s) {
      sw.checked = !!s.offline;
      sw.disabled = !!s.env;
      state.textContent = s.env ? 'On (set with RB_OFFLINE, so it can’t be changed here).' : s.offline ? 'On.' : 'Off.';
      covers.replaceChildren(...(s.covers || []).map((t) => el('li', { text: t })));
      not.replaceChildren(el('b', { text: 'Not covered: ' }), `${String(s.not_covered || '').replace(/^The AI/, 'the AI')} To send nothing at all, also choose a model that runs on this computer (Settings, AI), or ask the AI nothing.`);
    }
    sw.addEventListener('change', async () => {
      try {
        paint(await call('PUT', '/api/offline', { on: sw.checked }));
        say(sw.checked ? 'Offline is on: research brain sends nothing to the internet. The AI you chose is separate.' : 'Offline is off.');
      } catch (e) { sw.checked = !sw.checked; say(e.message, true); }
    });
    call('GET', '/api/offline').then(paint).catch(() => { /* an older server: leave the switch as it is */ });
    return sec;
  }

  window.__rbSafety = { settingsSection, staleChoice, openVersions };
})();
