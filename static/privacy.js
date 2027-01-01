/* research_brain — privacy of your own ideas (app/privacy.py).
 *
 * 1. A small lock in the note panel's header: closed = private (never sent to an AI agent, left out of
 *    exports), open = shareable. Click to switch; POST /api/notes/{id}/privacy.
 * 2. window.__rbPrivacy.settingsSection(say) for Library settings (static/settings.js): which types are
 *    private by default, the local-AI exception, and "What was sent to AI" (GET /api/privacy/log).
 * Loaded after app.js and before settings.js. Graph drawing is app.js's; nodes carry `private: true`.
 */
(() => {
  'use strict';
  const rb = () => window.__rb || null;

  const CSS = `
  .pv-lock { display: inline-flex; align-items: center; gap: 5px; height: 24px; padding: 0 7px; border: 1px solid transparent;
    border-radius: 3px; background: transparent; color: var(--ink-3); font: 500 11.5px/1 var(--sans); cursor: pointer; }
  .pv-lock:hover { color: var(--ink); border-color: var(--rule); }
  .pv-lock.on { color: var(--red); }
  .pv-lock:focus-visible { outline: 2px solid color-mix(in srgb, var(--ink) 35%, transparent); outline-offset: 1px; }
  .pv-lock svg { flex: none; }
  .pv-log { width: 100%; border-collapse: collapse; margin-top: 6px; font: 12px/1.45 var(--sans); color: var(--ink-2); }
  .pv-log th { text-align: left; font-weight: 600; color: var(--ink); border-bottom: 1px solid var(--rule); padding: 4px 6px 4px 0; }
  .pv-log td { border-bottom: 1px solid var(--rule); padding: 4px 6px 4px 0; vertical-align: top; }
  .pv-log a { color: var(--ink); text-decoration: underline; text-decoration-color: var(--rule); cursor: pointer; }
  .pv-log .p { color: var(--red); }
  .pv-log .pv-liblist summary { cursor: pointer; color: var(--ink-2); }
  .pv-log .pv-liblist ul { margin: 4px 0 0; padding-left: 16px; max-height: 220px; overflow: auto; }
  .pv-log-wrap { max-height: 240px; overflow: auto; }
  .pv-kinds { display: flex; flex-wrap: wrap; gap: 4px 14px; }
  .msg-withheld .btn { text-decoration: underline; text-decoration-color: var(--rule); }
  `;
  const style = document.createElement('style');
  style.textContent = CSS;
  document.head.appendChild(style);

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === 'text') e.textContent = v;
      else if (k === 'html') e.innerHTML = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (v === true) e.setAttribute(k, '');
      else if (v !== false && v != null) e.setAttribute(k, v);
    }
    for (const c of kids) if (c != null) e.append(c);
    return e;
  }
  async function call(method, path, body) {
    const opt = { method, headers: {} };
    if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    const r = await fetch(path, opt);
    let data = null; try { data = await r.json(); } catch { /* not JSON */ }
    if (!r.ok) throw new Error((data && data.detail) || `HTTP ${r.status}`);
    return data;
  }
  const toast = (m, k) => { const t = rb() && rb().toast; if (t) t(m, k); };

  const LOCKED = '<svg width="11" height="12" viewBox="0 0 11 12" aria-hidden="true"><rect x="1.5" y="5.5" width="8" height="6" rx="1" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M3.3 5.5V3.8a2.2 2.2 0 0 1 4.4 0v1.7" fill="none" stroke="currentColor" stroke-width="1.2"/></svg>';
  const OPEN = '<svg width="11" height="12" viewBox="0 0 11 12" aria-hidden="true"><rect x="1.5" y="5.5" width="8" height="6" rx="1" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M3.3 5.5V3.8a2.2 2.2 0 0 1 4.3-.6" fill="none" stroke="currentColor" stroke-width="1.2"/></svg>';

  // ---------------------------------------------------------------- the lock in the panel header
  function renderLock(n) {
    const head = document.querySelector('#panel .panel-head');
    if (!head || !n) return;
    let b = document.getElementById('pv-lock');
    if (!b) {
      b = el('button', { id: 'pv-lock', class: 'pv-lock', type: 'button' });
      const type = document.getElementById('panel-type');
      (type || head.firstChild).after(b);
      b.addEventListener('click', toggle);
    }
    const on = !!n.private;
    const inherited = on && n.private_explicit !== true;
    b.classList.toggle('on', on);
    b.innerHTML = (on ? LOCKED : OPEN) + `<span>${on ? 'Private' : 'Shareable'}</span>`;
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
    b.title = on
      ? `Private${inherited ? (n.type === 'fragment' || n.parent ? ' (its parent is private)' : ' by default for this type') : ''}: never sent to an AI agent and left out of exports. Click to make it shareable.`
      : `Shareable: the AI features can read it${n.type === 'paper' ? ', with your summary and notes on it,' : ''} and exports include it. Click to make it private.`;
  }

  async function toggle() {
    const r = rb(); const n = r && r.S && r.S.cur;
    if (!n) return;
    try {
      if (r.flushSave) await r.flushSave();
      const out = await call('POST', `/api/notes/${encodeURIComponent(n.id)}/privacy`, { private: !n.private });
      if (out.private === n.private && !out.private) toast('Still private: its parent note is private.', 'info');
      else toast(out.private ? 'Private. It stays on this computer: no AI agent sees it and exports leave it out.' : 'Shareable. The AI features can read it now.');
      if (r.reloadCur) await r.reloadCur();
      if (r.refreshGraph) r.refreshGraph();
    } catch (e) { toast(`Couldn’t change privacy. ${e.message}`, 'error'); }
  }

  function hook() {
    const r = rb();
    if (r && r.onPanelRender) r.onPanelRender((n) => renderLock(n));
    else setTimeout(hook, 50);
  }
  hook();

  // ---------------------------------------------------------------- Library settings section
  const KIND_LABEL = { note: 'Notes', question: 'Open questions', paper: 'Papers', fragment: 'Highlights' };

  /** How big a send was: its text, and the pictures that went with it (writing out a scan always sends its pages). */
  function sendSize(e) {
    const text = `${Math.round((e.chars || 0) / 100) / 10}k chars`;
    if (e.pictures) return `${text}, ${e.pictures} picture${e.pictures === 1 ? '' : 's'}`;
    return e.purpose === 'transcribe' ? `${text}, and pictures of the pages` : text;
  }

  function settingsSection(say) {
    const sec = el('section', { class: 'ls-sec', id: 'ls-privacy' },
      el('div', { class: 'ls-h', text: 'Privacy' }),
      el('p', { class: 'ls-p', text: 'Private items never go to an AI agent (chat, critique, Research, review checks) and are left out of exports. Search, similarity and the graph keep working: they run on this computer. Use the lock in a note’s header to change one item.' }));
    const kindsBox = el('div', { class: 'pv-kinds' });
    const local = el('input', { type: 'checkbox' });
    const counts = el('p', { class: 'ls-p' });
    const lost = el('div', { id: 'pv-lost' });
    const logBox = el('div', { class: 'pv-log-wrap' });
    sec.append(el('div', { class: 'ls-p', text: 'Private by default (an item can still be marked either way):' }), kindsBox,
      el('p', { class: 'ls-p', id: 'pv-paper-notes', text: 'Your summary and notes in a paper’s own panel belong to the paper. They go to the AI with it, unless the paper is private. A remark you add to a paper without a quote counts as a note and as a highlight: it is shareable by default only when both are.' }),
      el('label', { class: 'ls-check' }, local, el('span', { text: 'Let a local model server (Ollama, LM Studio, … on this computer) read private items. Cloud agents never do.' })),
      counts, lost, el('div', { class: 'ls-h', text: 'What was sent to AI' }),
      el('p', { class: 'ls-p', text: 'Every request to an AI agent, newest first: when, which agent and model, what for, which items, and how big. The log holds ids only, never content (state/ai_log.jsonl in your library).' }),
      logBox);
    let cur = null;
    async function save(patch, msg) {
      try { cur = await call('PUT', '/api/privacy/settings', patch); paint(); say(msg); window.dispatchEvent(new CustomEvent('rb:privacy-settings', { detail: cur.settings })); const r = rb(); if (r && r.refreshGraph) r.refreshGraph(); if (r && r.reloadCur) r.reloadCur(); }
      catch (e) { say(e.message, true); }
    }
    function paint() {
      kindsBox.replaceChildren();
      const on = new Set(cur.settings.private_by_default);
      for (const k of cur.kinds) {
        const c = el('input', { type: 'checkbox' }); c.checked = on.has(k);
        c.addEventListener('change', () => {
          const next = new Set(cur.settings.private_by_default); if (c.checked) next.add(k); else next.delete(k);
          save({ private_by_default: [...next] }, `${KIND_LABEL[k] || k} ${c.checked ? 'are private by default now' : 'are shareable by default now'}.`);
        });
        kindsBox.append(el('label', { class: 'ls-check' }, c, el('span', { text: KIND_LABEL[k] || k })));
      }
      local.checked = !!cur.settings.private_ok_for_local_ai;
      counts.textContent = cur.on_hold || `${cur.counts.private} of ${cur.counts.total} items are private.`;
      paintLost();
    }
    /** Private items whose files went away outside the app: only you know whether you deleted them. */
    function paintLost() {
      const gone = cur.lost || [];
      const letGo = async (ids) => {
        try { cur = await call('POST', '/api/privacy/let-go', { ids }); paint(); say(ids[0] === '?' ? 'You go on without the list.' : 'Their words are no longer kept out.'); } catch (e) { say(e.message, true); }
      };
      const unknown = !cur.lost_unknown ? [] : [
        el('div', { class: 'ls-h', text: 'The list of private items whose files are gone' }),
        el('p', { class: 'ls-p', text: 'This list (private_lost.json, in the folder state of your library) was lost or damaged, so the words of some of those items may no longer be kept out of what goes to an AI. Put the file back from a backup or your cloud service, or go on without it. What is private in your library now stays private.' }),
        el('button', { class: 'btn btn-sm', type: 'button', text: 'Go on without the list', onclick: () => letGo(['?']) })];
      lost.replaceChildren(...unknown, ...(!gone.length ? [] : [
        el('div', { class: 'ls-h', text: 'Private items whose files are gone' }),
        el('p', { class: 'ls-p', text: 'Deleted or moved outside the app, or lost: research brain can’t tell. Their words are still kept out of what goes to an AI, until the file is back. Where it says “a part of it”, the file is there, but not all that it said: an older or shorter copy may have taken its place. If you deleted one yourself, say so: then its words count as private no longer, as with an item you delete in the app. Only its title still does.' }),
        ...gone.map((x) => el('p', { class: 'ls-p' }, `“${x.title}”${x.part ? ' (a part of it)' : ''} `, el('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'I deleted it', onclick: () => letGo([x.id]) }))),
        gone.length > 1 ? el('button', { class: 'btn btn-sm', type: 'button', text: `I deleted all ${gone.length}`, onclick: () => letGo(gone.map((x) => x.id)) }) : null].filter(Boolean)));
    }
    local.addEventListener('change', () => save({ private_ok_for_local_ai: local.checked },
      local.checked ? 'Local model servers may read private items.' : 'No AI agent reads private items.'));
    async function loadLog() {
      let data;
      try { data = await call('GET', '/api/privacy/log?limit=100'); } catch (e) { logBox.textContent = e.message; return; }
      if (!data.entries.length) { logBox.replaceChildren(el('p', { class: 'ls-p', text: 'Nothing has been sent yet.' })); return; }
      const rows = data.entries.map((e) => {
        const items = el('td');
        (e.items || []).slice(0, 8).forEach((id, i) => {
          if (i) items.append(', ');
          const a = el('a', { text: data.titles[id] || id, title: id, onclick: () => { const r = rb(); if (r && r.openNote) r.openNote(id, { center: true }); } });
          if ((e.private_items || []).includes(id)) a.classList.add('p');
          items.append(a);
        });
        if ((e.items || []).length > 8) items.append(` and ${e.items.length - 8} more`);
        // the library list (titles only, app/libctx.py): one line you can open, not every paper as an item
        if ((e.library_list || []).length) {
          const list = el('details', { class: 'pv-liblist' }, el('summary', { text: `Library list (${e.library_list.length} paper${e.library_list.length === 1 ? '' : 's'}, titles only)` }));
          const ul = el('ul');
          e.library_list.forEach((id) => {
            const a = el('a', { text: data.titles[id] || id, title: id, onclick: () => { const r = rb(); if (r && r.openNote) r.openNote(id, { center: true }); } });
            if ((e.private_items || []).includes(id)) a.classList.add('p');
            ul.append(el('li', null, a));
          });
          list.append(ul);
          if ((e.items || []).length) items.append(el('br'));
          items.append(list);
        }
        const when = new Date(e.at);
        return el('tr', null, el('td', { text: isNaN(when) ? e.at : when.toLocaleString() }),
          el('td', { text: (e.agent_name || e.agent) + (e.model ? ` (${e.model})` : '') }), el('td', { text: e.purpose }), items,
          el('td', { text: sendSize(e) }));
      });
      logBox.replaceChildren(el('table', { class: 'pv-log' },
        el('thead', null, el('tr', null, ...['When', 'Agent', 'For', 'Items', 'Size'].map((t) => el('th', { text: t })))),
        el('tbody', null, ...rows)));
    }
    call('GET', '/api/privacy').then((d) => { cur = d; paint(); }).catch((e) => { counts.textContent = e.message; });
    loadLog();
    return sec;
  }

  /** Under an answer written without private notes that matched the question (app/private_notice.py; the
   *  message's `withheld`: {n, ids}): how many, which (they open the note), and how to share one. The titles come
   *  from this page's own library; they are never sent anywhere. */
  function withheldLine(m) {
    const R = rb(), who = window.RB && window.RB.aiName ? window.RB.aiName() : 'the AI';
    const w = m && m.withheld && typeof m.withheld === 'object' ? m.withheld : null;
    const nodes = R && R.S && R.S.nodes;
    const seen = new Set();
    const sent = m && m.sent && typeof m.sent === 'object' ? m.sent : {};
    const noted = new Set(Array.isArray(sent.notes) ? sent.notes : []);  // papers your own notes went along with
    let papers = 0, fragments = 0, notes = 0;
    for (const s of [...(m && m.sources || []), ...(m && m.passages || []), ...[...noted].map((id) => ({ id }))]) {
      const id = s && s.id;
      if (!id || seen.has(id)) continue;
      seen.add(id);
      const t = noted.has(id) ? 'paper' : (nodes && nodes.get(id) && nodes.get(id).type) || '';
      if (t === 'paper') papers++;
      else if (t === 'fragment') fragments++;
      else notes++;
    }
    const sentParts = [];
    const them = `with your notes on ${noted.size === 1 ? 'it' : 'them'}`;
    if (papers) sentParts.push(`${papers} ${papers === 1 ? 'paper' : 'papers'}${!noted.size ? '' : noted.size === papers ? ` ${them}` : ` (${noted.size} ${them})`}`);
    if (fragments) sentParts.push(`${fragments} ${fragments === 1 ? 'fragment' : 'fragments'}`);
    if (notes) sentParts.push(`${notes} ${notes === 1 ? 'note' : 'notes'}`);
    const sentSummary = sentParts.length ? `Sent: ${sentParts.join(', ')}` : (R && R.S && R.S.chatGeneral ? 'Library not sent' : '');

    if (w) {
      const n = Number(w.n) || 0;
      const all = Array.isArray(w.ids) ? w.ids : [];
      const ids = all.filter((id) => nodes && nodes.get(id));
      const said = n === 0 ? `Your notes are private, so none were sent to ${who}.`
        : n === 1 ? `1 private note that matches this question was not sent to ${who}.`
          : `${n} private notes that match this question were not sent to ${who}.`;
      return el('div', { class: 'msg-remembered msg-withheld', 'data-missing': ids.length < all.length },
        sentSummary ? el('span', { class: 'priv-sent', text: sentSummary + ' · ' }) : null,
        el('span', { class: 'lbl', text: 'Not shared' }), ' ', said, ' ',
        ...ids.map((id) => el('button', { class: 'btn btn-text btn-sm', type: 'button', title: 'Open this note',
          text: String((nodes.get(id) || {}).title || 'A note').slice(0, 60), onclick: () => R.openNote(id, { center: true }) })),
        ' To share one, open it and click the lock in its header.');
    }
    if (!sentSummary) return null;
    const lockIco = '<svg width="11" height="11" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" aria-hidden="true"><rect x="3" y="6.2" width="8" height="5.8" rx="1.5"/><path d="M5 6.2V4.5a2 2 0 0 1 4 0v1.7"/></svg>';
    // said only where it is true and tells you something: you have private items, the AI may not read them, and nothing
    // you wrote on a paper went along
    const kept = papers + fragments + notes > 0 && !noted.size && !sent.private && nodes && [...nodes.values()].some((n) => n.private);
    return el('div', { class: 'msg-privacy', title: `What was sent to ${who} for this answer. Your summary and notes on a paper go along with it, unless the paper is private.` },
      kept ? el('span', { class: 'priv-ic', html: lockIco }) : null,
      el('span', { text: `${sentSummary}${kept ? ' · Private notes not sent' : ''}` }));
  }

  /** Under an answer the AI wrote without some of the earlier ones (app/chats.py left_out; the message's `left_out`). */
  function leftOutLine(m) {
    const n = Number(m && m.left_out) || 0, who = window.RB && window.RB.aiName ? window.RB.aiName() : 'the AI';
    if (!n) return null;
    return el('div', { class: 'msg-remembered msg-left-out' }, el('span', { class: 'lbl', text: 'Not shared' }), ' ',
      n === 1 ? `1 earlier answer was left out of what ${who} was sent: it drew on something that is private now.`
        : `${n} earlier answers were left out of what ${who} was sent: they drew on something that is private now.`);
  }

  window.__rbPrivacy = { settingsSection, renderLock, withheldLine, leftOutLine };
})();
