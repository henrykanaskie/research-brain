/* research_brain — the Memory view (vault/memory/).
 * Two things Research mode reads before it searches:
 *   Library map (core.md): written by the app from your library (regions, key notes, recent notes,
 *     reading queue, where the PDFs are). Read-only here, because the app regenerates it.
 *   Findings (findings.md): short notes Claude saved during Research, each labelled "Added via AI"
 *     with its sources. You can edit or delete any of them; Claude can only add.
 * Opens from "Memory" in the chat header or the command palette ("Open memory").
 *   A finding the AI proposes waits at the top ("Waiting for your approval") with the paper it came from: Keep
 *     moves it into findings, Discard throws it away (GET /api/memory/pending, POST .../{id}/accept, DELETE).
 * Endpoints: GET /api/memory, PUT /api/memory/findings/{id}, DELETE /api/memory/findings/{id}.
 * Depends on window.__rb from app.js.
 */
(() => {
  'use strict';
  const rb = window.__rb;
  if (!rb) return;
  const { h, api, toast, toastErr, renderMD, ago } = rb;
  const $ = (sel, root = document) => root.querySelector(sel);

  const CSS = `
  .mm { position: fixed; inset: var(--topbar-h) 0 0 0; z-index: 45; background: var(--sheet); overflow-y: auto; animation: mmIn .15s ease-out; }
  @keyframes mmIn { from { opacity: 0; } }
  @media (prefers-reduced-motion: reduce) { .mm { animation: none; } }
  .mm-col { width: min(1080px, 100%); margin: 0 auto; padding: 32px 32px 96px; }
  .mm-head { display: flex; align-items: center; gap: 12px; min-height: 32px; }
  .mm-head h1 { font: 400 28px/1.15 var(--serif); letter-spacing: -.015em; margin: 0; }
  .mm-head .spacer { flex: 1; }
  .mm-lede { color: var(--ink-2); max-width: 70ch; margin: 10px 0 0; line-height: 1.55; }
  .mm-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 48px; margin-top: 40px; }
  @media (max-width: 900px) { .mm-grid { grid-template-columns: 1fr; } }
  .mm-sec h2 { font: 600 13px var(--sans); margin: 0 0 4px; }
  .mm-sec .sub { color: var(--ink-2); font-size: 12.5px; margin: 0 0 16px; }
  .mm-map { font-size: 14.5px; }
  .mm-map h1 { display: none; }
  .mm-map h2 { font: 600 13px var(--sans); margin: 22px 0 6px; color: var(--ink); }
  .mm-map h3 { font: 500 13px var(--sans); color: var(--ink-2); margin: 14px 0 4px; }
  .mm-map ul { margin: 0; padding-left: 16px; }
  .mm-map li { margin: 2px 0; }
  .mm-empty { color: var(--ink-2); padding: 24px 0; line-height: 1.55; }
  .mm-waiting { margin-top: 28px; padding: 16px 18px 4px; border: 1px solid var(--rule); }
  .mm-waiting .src-line { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px; margin-top: 8px; }
  .mm-waiting .sub { max-width: 70ch; }
  .mm-waiting .src-lab { font-size: 12px; color: var(--ink-2); }
  .mm-waiting .src-line .chips { margin-top: 0; }
  .mm-f { padding: 14px 0 16px; border-top: 1px solid var(--rule); }
  .mm-f:first-of-type { border-top: 0; padding-top: 0; }
  .mm-f .meta { display: flex; flex-wrap: wrap; align-items: baseline; column-gap: 12px; font-size: 12px; color: var(--ink-2); }
  .mm-f .ai { color: var(--machine); font-weight: 500; }
  .mm-f .txt { font: 15.5px/1.55 var(--serif); margin: 6px 0 8px; border-left: 2px solid var(--machine); padding-left: 12px; }
  .mm-f .chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .mm-chip { all: unset; cursor: pointer; font-size: 12px; color: var(--ink); border: 1px solid var(--rule); border-radius: 3px; padding: 2px 8px; max-width: 32ch; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .mm-chip:hover { background: var(--ground); }
  .mm-chip.gone { color: var(--ink-2); text-decoration: line-through; cursor: default; }
  .mm-chip .pg { color: var(--ink-2); margin-left: 4px; font-variant-numeric: tabular-nums; }
  .mm-f .acts { display: flex; gap: 4px; margin-top: 8px; }
  .mm-f textarea { width: 100%; min-height: 84px; font: 15px/1.5 var(--serif); padding: 8px 10px; margin: 6px 0 4px; }
  .mm-f .count { font-size: 12px; color: var(--ink-2); font-variant-numeric: tabular-nums; }
  .mm-f .count.over { color: var(--red); }
  .mm-summary { margin-top: 24px; color: var(--ink-2); font-size: 13px; }
  .mm-summary li { margin: 3px 0; }
  .btn-danger-text { color: var(--red); }
  .mm-about { margin-top: 32px; max-width: 760px; }
  .mm-ab-full { font: 13px/1.45 var(--sans); color: var(--ochre, #A9761F); margin: 6px 0; }
  .mm-ab-local { display: flex; gap: 8px; align-items: center; margin-top: 12px; font: 13px var(--sans); color: var(--ink-2); }
  .mm-ab-head { display: flex; align-items: baseline; gap: 16px; }
  .mm-ab-sw { font-size: 12.5px; color: var(--ink-2); display: inline-flex; gap: 6px; align-items: center; }
  .mm-ab-list { list-style: none; margin: 0 0 10px; padding: 0; }
  .mm-ab { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px; padding: 6px 0; border-top: 1px solid var(--rule); }
  .mm-ab:first-child { border-top: 0; }
  .mm-ab .t { flex: 1; min-width: 0; font: 15px/1.45 var(--serif); }
  .mm-ab .d { font-size: 12px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
  .mm-ab-in { flex: 1; width: 100%; min-width: 120px; box-sizing: border-box; height: 32px; padding: 0 10px; border: 1px solid var(--rule); border-radius: var(--r, 3px); background: var(--sheet); color: var(--ink); font: 14px var(--sans); }
  `;
  const style = document.createElement('style');
  style.textContent = CSS;
  document.head.appendChild(style);

  let view = null, data = null;
  // id -> the row with the box you are writing in: the same one each time the view is drawn again (as in static/weeks.js)
  const edits = new Map();
  const edit = (x, make) => { edits.set(x.id, make(x, () => { edits.delete(x.id); paint(); })); paint(); };
  const orphans = (cls, rows) => [...edits].filter(([id, el]) => el.classList.contains(cls) && !rows.some((x) => x.id === id)).map(([, el]) => el);

  let about = { on: true, items: [] }, aboutAdd = null;
  /** After something you did, or as the view opens. `own`: the box you did it in, which may be drawn again at once. */
  async function load(own = null) {
    try { data = await api('GET', '/api/memory'); }
    catch (e) { data = { core: '', findings: [], summary: [], ...data, error: e.message }; }  // said where the findings are
    try { about = await api('GET', '/api/memory/about'); } catch (e) { about = { ...about, error: e.message }; }
    try { waiting = (await api('GET', '/api/memory/pending')).pending || []; } catch { /* keep what we have */ }
    await RB.pressEnd();
    if (RB.typingIn(view) === own || !RB.later(view, paint)) paint();
    badge();
  }

  // ---- Findings waiting for your approval: what the AI proposed during Research is kept only once you accept it
  let waiting = [];
  function badge() {
    const b = $('#btn-memory');
    if (!b) return;
    // the count is an attribute, never the button's content: in the chat header the button is an icon
    // (static/chatui.js), and writing text into it replaced the icon with a word that ran over its neighbour
    if (waiting.length) b.dataset.n = String(waiting.length); else delete b.dataset.n;
    if (b.classList.contains('ch-icon')) b.setAttribute('aria-label', waiting.length ? `Memory, ${waiting.length} waiting for your approval` : 'Memory');
    else b.textContent = waiting.length ? `Memory (${waiting.length})` : 'Memory';
    b.title = waiting.length ? `${waiting.length} finding${waiting.length === 1 ? '' : 's'} from Research waiting for your approval` : 'What the AI remembers about you, the library map and Research findings';
  }
  async function refreshWaiting() {
    try { waiting = (await api('GET', '/api/memory/pending')).pending || []; badge(); if (view && !RB.later(view, paint)) paint(); } catch { /* the next look will show it */ }
  }
  function pendingSection() {
    if (!waiting.length) return null;
    const row = (f) => {
      const act = async (fn, msg) => { try { await fn(); toast(msg, 'info'); load(); } catch (e) { toastErr(e, "Couldn't do that"); } };
      return h('article', { class: 'mm-f mm-pend', 'data-id': f.id },
        h('div', { class: 'meta' }, h('span', { class: 'ai', text: 'Proposed by AI' }), h('span', { class: 'tnum', text: f.date })),
        h('div', { class: 'txt md', html: renderMD(f.text) }),
        h('div', { class: 'src-line' }, h('span', { class: 'src-lab', text: 'From' }), h('span', { class: 'chips' }, f.sources.map(chip))),
        h('div', { class: 'acts' },
          h('button', { type: 'button', class: 'btn btn-primary btn-sm mm-accept', text: 'Keep', title: 'Keep this finding in memory', onclick: () => act(() => api('POST', `/api/memory/pending/${encodeURIComponent(f.id)}/accept`, {}), 'Finding kept') }),
          h('button', { type: 'button', class: 'btn btn-text btn-sm mm-discard', text: 'Discard', title: 'Throw this finding away', onclick: () => act(() => api('DELETE', `/api/memory/pending/${encodeURIComponent(f.id)}`), 'Finding discarded') })));
    };
    return h('section', { class: 'mm-sec mm-waiting' },
      h('h2', { text: `Waiting for your approval (${waiting.length})` }),
      h('p', { class: 'sub', text: `${RB.AIName()} proposed ${waiting.length === 1 ? 'this finding' : 'these findings'} during Research. Nothing here is in memory, and none of it is used in later answers, until you keep it. Open the source to check it first.` }),
      waiting.map(row));
  }

  // ---- About you: what the AI remembers across chats (app/memory.py about.md)
  /** Said in place of "nothing yet": what is remembered could not be read, which is not that there is none. */
  const unread = (d) => (d.error ? h('p', { class: 'mm-ab-full', role: 'alert', text: d.error }) : null);

  /** What is typed in the box of a line is kept in the browser until it was saved (done) or given up (over). */
  const kept = (x, box, end, about, back) => { const done = rb.Drafts.typing(`memory.${x.id}`, { text: box }, about, back); return { done, over: () => { done(); end(); } }; };
  function aboutSection() {
    const items = about.items || [];
    const sw = h('input', { type: 'checkbox', 'aria-label': 'Use what it remembers in chats' });
    sw.checked = !!about.on;
    sw.onchange = async () => { try { about = await api('PUT', '/api/memory/about-on', { on: sw.checked }); paint(); } catch (e) { toastErr(e, "Couldn't change that"); } };
    const lineEdit = (it, end) => {
      const inp = h('input', { type: 'text', class: 'mm-ab-in', maxlength: 200 }); inp.value = it.text;
      let was = it.text;
      const { over, done } = kept(it, inp, end, () => ({ was }), (d) => { was = d.was; });
      const save = async () => {
        try { await api('PUT', `/api/memory/about/${encodeURIComponent(it.id)}`, { text: inp.value, was }); done(); edits.delete(it.id); load(inp); } catch (e) {
          const now = rb.changedElsewhere(e, (line) => inp.closest('li').append(line));
          if (now) was = now.now; else toastErr(e, "Couldn't save");
        }
      };
      inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); save(); } if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); over(); } });
      setTimeout(() => inp.focus(), 0);
      return h('li', { class: 'mm-ab' }, inp, h('button', { type: 'button', class: 'btn btn-primary btn-sm', text: 'Save', onclick: save }),
        h('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Cancel', onclick: over }));
    };
    const row = (it) => {
      if (edits.has(it.id)) return edits.get(it.id);
      return h('li', { class: 'mm-ab' }, h('span', { class: 't', text: it.text }), h('span', { class: 'd', text: it.date }),
        h('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Edit', onclick: () => edit(it, lineEdit) }),
        h('button', { type: 'button', class: 'btn btn-text btn-sm btn-danger-text', text: 'Delete', onclick: async () => {
          try { await api('DELETE', `/api/memory/about/${encodeURIComponent(it.id)}`); load(); } catch (e) { toastErr(e, "Couldn't delete"); } } }));
    };
    const add = aboutAdd || h('input', { type: 'text', class: 'mm-ab-in', maxlength: 200, placeholder: 'Add something for it to remember, e.g. “I study iodine Hall thrusters”' });
    const added = aboutAdd ? null : rb.Drafts.typing('memory', { text: add });
    if (!aboutAdd) (aboutAdd = add).addEventListener('keydown', async (e) => {
      if (e.key !== 'Enter' || !add.value.trim()) return;
      e.preventDefault();
      try { await api('POST', '/api/memory/about', { text: add.value }); add.value = ''; added(); load(add); } catch (err) { toastErr(err, "Couldn't add it"); }
    });
    // models on this computer (small) add to memory only when you allow it: one filled it with lines about papers
    const loc = h('input', { type: 'checkbox', 'aria-label': 'Let AI models on this computer add to memory' });
    loc.checked = !!about.local_models;
    loc.onchange = async () => { try { about = await api('PUT', '/api/memory/about-local', { on: loc.checked }); paint(); } catch (e) { toastErr(e, "Couldn't change that"); } };
    const max = about.max || 20;
    const full = about.full ? h('p', { class: 'mm-ab-full', text: `Memory is full (${max} lines), so chats can't add more. Delete a line you no longer need; the oldest are at the bottom.` }) : null;
    return h('section', { class: 'mm-sec mm-about' },
      h('div', { class: 'mm-ab-head' }, h('h2', { text: `About you${items.length ? ` (${items.length})` : ''}` }),
        h('label', { class: 'mm-ab-sw' }, sw, ' Use in chats')),
      h('p', { class: 'sub', text: `What ${RB.aiName()} remembers about you and your research across conversations. It adds a short line when you tell it something lasting about yourself (at most one per conversation; never facts about papers, private notes or personal details); every chat gets this list, kept to ${max} short lines. Edit, delete or add your own.` }),
      full, unread(about),
      items.length || about.error || orphans('mm-ab', items).length ? h('ul', { class: 'mm-ab-list' }, orphans('mm-ab', items), items.slice().reverse().map(row)) : h('div', { class: 'mm-empty', text: 'Nothing yet.' }),
      add,
      h('label', { class: 'mm-ab-local' }, loc, ' Let AI models running on this computer (Ollama, LM Studio) add to memory too'));
  }

  function open() {
    if (view) { load(); return; }
    view = h('section', { class: 'mm', 'aria-label': 'Memory', tabindex: '-1' });
    document.body.appendChild(view);
    view.focus();
    fresh = true;
    paint();
    load();
  }
  function close() { if (view) { view.remove(); view = null; } }
  const isOpen = () => !!view;
  const writing = () => [...edits.values()].some((el) => el.contains(document.activeElement));  // Esc is that box's own then

  function chip(s) {
    if (!s.exists) return h('span', { class: 'mm-chip gone', title: `${s.id} is no longer in the library`, text: s.id });
    const pdfPage = s.page ? s.page : null;
    return h('button', { type: 'button', class: 'mm-chip', title: `${s.title}${pdfPage ? `, page ${pdfPage}` : ''}`,
      onclick: () => { close(); rb.openNote(s.id, { center: true }); } },
      s.title || s.id, pdfPage ? h('span', { class: 'pg', text: `p. ${pdfPage}` }) : null);
  }

  const findingBox = (f) => h('article', { class: 'mm-f', 'data-id': f.id }, h('div', { class: 'meta' }, h('span', { class: 'ai', text: data.label || 'Added via AI' }),
    h('span', { class: 'tnum', text: f.date }), f.edited ? h('span', { text: `edited ${f.edited}` }) : null));
  function findingEdit(f, end) {
    const box = findingBox(f);
    const ta = h('textarea', { 'aria-label': 'Finding text', maxlength: 400 });
    ta.value = f.text;
    const count = h('span', { class: 'count' });
    const upd = () => { count.textContent = `${ta.value.length} / 400`; count.classList.toggle('over', ta.value.length > 400); };
    ta.addEventListener('input', upd); upd();
    let was = f.text;
    const { over, done } = kept(f, ta, end, () => ({ was }), (d) => { was = d.was; });
    const save = async () => {
      try {
        await api('PUT', `/api/memory/findings/${encodeURIComponent(f.id)}`, { text: ta.value, was });
        done(); edits.delete(f.id); toast('Finding saved', 'info'); load(ta);
      } catch (e) {
        const now = rb.changedElsewhere(e, (line) => ta.after(line));
        if (now) was = now.now; else toastErr(e, "Couldn't save");
      }
    };
    ta.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(); }
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); over(); }
    });
    box.append(ta, h('div', { class: 'acts' },
      h('button', { type: 'button', class: 'btn btn-primary btn-sm', text: 'Save', onclick: save }),
      h('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Cancel', onclick: over }), count),
      h('div', { class: 'chips' }, f.sources.map(chip)));
    setTimeout(() => ta.focus(), 0);
    return box;
  }
  function finding(f) {
    if (edits.has(f.id)) return edits.get(f.id);
    const box = findingBox(f);
    box.append(h('div', { class: 'txt md', html: renderMD(f.text) }), h('div', { class: 'chips' }, f.sources.map(chip)),
      h('div', { class: 'acts' },
        h('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Edit', onclick: () => edit(f, findingEdit) }),
        h('button', { type: 'button', class: 'btn btn-text btn-sm btn-danger-text', text: 'Delete', onclick: () => del(f) })));
    return box;
  }

  async function del(f) {
    const ok = await rb.confirmDialog('Delete this finding?', `${RB.AIName()} saved it during Research. Deleting removes it from memory for good.`, 'Delete');
    if (!ok) return;
    try { await api('DELETE', `/api/memory/findings/${encodeURIComponent(f.id)}`); toast('Finding deleted', 'info'); load(); }
    catch (e) { toastErr(e, "Couldn't delete"); }
  }

  /** core.md lists `[[id]] Title (year, PDF)` for Claude; the chip already shows the title, so drop the repeat. */
  function mapForView(md) {
    return String(md).replace(/^(- \[\[[a-z0-9][a-z0-9-]*\]\]) [^\n]*?( \([^()\n]*\))?$/gm, '$1$2');
  }
  let fresh = false;  // the view was just opened: the week section (static/weeks.js) starts at this week again
  function paint() {
    if (!view) return;
    const d = data;
    const head = h('div', { class: 'mm-head' }, h('h1', { text: 'Memory' }), h('div', { class: 'spacer' }),
      h('button', { type: 'button', class: 'btn btn-sm', text: 'Close', title: 'Close (Esc)', onclick: close }));
    const lede = h('p', { class: 'mm-lede', text: `What ${RB.aiName()} remembers. About you goes with every chat. Research mode also reads the library map (written by the app from your library) and the findings ${RB.aiName()} saved while researching. You can edit or delete any of it; it all lives in vault/memory/.` });
    if (!d) { view.replaceChildren(h('div', { class: 'mm-col' }, head, lede, h('div', { class: 'mm-empty', text: 'Loading…' }))); return; }
    const when = d.updated ? (ago ? ago(new Date(d.updated * 1000).toISOString()) : '') : '';
    const mapSec = h('section', { class: 'mm-sec' }, h('h2', { text: 'Library map' }),
      h('p', { class: 'sub', text: `Generated from your library${when ? `, updated ${when}` : ''}. Read-only.` }),
      d.core ? h('div', { class: 'mm-map md', html: renderMD(mapForView(d.core)) }) : h('div', { class: 'mm-empty', text: 'The map appears once your library has notes.' }));
    const fs = d.findings || [];
    const findSec = h('section', { class: 'mm-sec' }, h('h2', { text: `Findings${fs.length ? ` (${fs.length})` : ''}` }),
      h('p', { class: 'sub', text: 'Added via AI during Research, and kept because you approved them. Each lists the notes it came from.' }),
      unread(d), orphans('mm-f', fs), fs.length || d.error ? fs.map(finding) : h('div', { class: 'mm-empty', text: `No findings yet. When ${RB.aiName()} finds something worth keeping during Research, it proposes one short, sourced sentence, and it is kept here once you approve it.` }),
      (d.summary || []).length ? h('div', { class: 'mm-summary' }, h('h2', { text: 'Earlier findings, summarised' }),
        h('ul', {}, d.summary.map((s) => h('li', { html: renderMD(s, { inline: true }) })))) : null);
    const top = view.scrollTop, at = document.activeElement;
    view.replaceChildren(h('div', { class: 'mm-col' }, head, lede, window.__rbWeeks ? window.__rbWeeks.section(fresh) : null, pendingSection(), aboutSection(), h('div', { class: 'mm-grid' }, mapSec, findSec)));
    view.scrollTop = top;
    if (at && at !== document.activeElement && view.contains(at)) at.focus({ preventScroll: true });
    fresh = false;
  }

  // entry points: a "Memory" button in the chat header, Esc to close, and commands
  const chatHead = $('#chat .chat-head');
  if (chatHead) {
    const b = h('button', { id: 'btn-memory', type: 'button', class: 'btn btn-text btn-sm', text: 'Memory', title: 'What the AI remembers about you, the library map and Research findings', onclick: open });
    const clear = $('#btn-chat-clear');
    chatHead.insertBefore(b, clear || null);
  }
  const C = window.RB && window.RB.commands;
  if (C && C.layer) { try { C.layer({ id: 'memory', order: 80, isOpen: () => isOpen() && !writing(), close }); } catch (e) { console.error(e); } }
  else document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && isOpen() && !writing()) { e.preventDefault(); close(); } });
  if (C && C.register) {
    try {
      C.register({ id: 'memory.open', title: 'Open memory', group: 'Research', keys: 'G then M',
        description: 'The library map and the findings {AI} saved during Research. Edit or delete findings here.',
        aliases: ['findings', 'library map', 'core', 'remember'], run: () => (isOpen() ? close() : open()) });
    } catch (e) { console.error(e); }
  }

  // a Research answer may have proposed a finding: show the count on the Memory button
  refreshWaiting();
  window.addEventListener('rb:ai-done', refreshWaiting);  // after each chat answer (static/app.js)
  window.__rbMemory = { open, close, isOpen, reload: () => load(), refreshWaiting };
})();
