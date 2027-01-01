/* research_brain: the weekly memory on screen (app/weeks.py, app/weeks_api.py). An option, off until you turn it on.
 *
 * In the Memory view (static/memory.js paints section() first): "This week", with arrows to earlier weeks. A week
 *   shows your own lines first ("In your words": add, edit, delete, and a lock that keeps a line on this computer),
 *   then what the app recorded: what you wrote, read, asked and made, by kind or by region. A line opens the note
 *   or chat it names; the pencil rewrites it, the x takes it out ("Removed" at the foot puts lines back).
 *   "Make status slides" opens the library chat with Make on Slides, a question typed and the week as a chip above
 *   it; "Copy as Markdown" puts the week on the clipboard.
 * In the chat: the chip ("Week of 7 Dec", x takes it off) goes with the next question as `weeks` (static/app.js
 *   sendChat asks take()). The first time a week would go to an AI that is not on this computer, a dialog shows
 *   exactly what is sent (GET /api/weeks/preview); "Send, and don't ask again" saves that choice. Under the answer,
 *   footer(m) says which week was used and how many private lines stayed here. "add to this week: ..." is stored
 *   by the app with no AI call; its answer carries Undo.
 * Ways in: Memory (the chat header), "This week" in the Settings menu, the palette ("Open this week", "Add to this
 *   week", "Put this week on your next question").
 * Nothing here sends anything by itself, and a private line never leaves: the server decides what a week gives an AI.
 * Depends on window.__rb (static/app.js); loads before static/memory.js.
 */
(() => {
  'use strict';
  const rb = window.__rb;
  if (!rb) return;
  const { h, api, toast, toastErr } = rb;
  const $ = (sel, root = document) => root.querySelector(sel);
  const ai = () => (window.RB && window.RB.aiName ? window.RB.aiName() : 'the AI');
  const many = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

  const CSS = `
  .wk { margin-top: 32px; padding-bottom: 28px; border-bottom: 1px solid var(--rule); }
  .wk-head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; }
  .mm-sec.wk .wk-head h2 { font: 400 22px/1.2 var(--serif); letter-spacing: -.01em; margin: 0; }
  .wk-now { font-size: 11.5px; color: var(--ink-2); border: 1px solid var(--rule); border-radius: 3px; padding: 1px 6px; }
  .wk-nav { display: inline-flex; align-items: center; gap: 2px; margin-left: 4px; }
  .wk-nav .wk-arrow { all: unset; box-sizing: border-box; width: 28px; height: 28px; display: inline-flex; align-items: center; justify-content: center;
    cursor: pointer; color: var(--ink-2); border: 1px solid var(--rule); border-radius: 3px; }
  .wk-nav .wk-arrow:hover { color: var(--ink); border-color: var(--ink-3); }
  .wk-nav .wk-arrow:focus-visible, .wk-x:focus-visible, .wk-open:focus-visible, .wk-lock:focus-visible { outline: 2px solid color-mix(in srgb, var(--ink) 35%, transparent); outline-offset: 2px; }
  .wk-nav .wk-arrow[disabled] { opacity: .35; cursor: default; border-color: var(--rule); color: var(--ink-2); }
  .wk-head .spacer { flex: 1; }
  .wk-sw { font-size: 12.5px; color: var(--ink-2); display: inline-flex; gap: 6px; align-items: center; cursor: pointer; }
  .mm-sec.wk .sub { color: var(--ink-2); font-size: 12.5px; margin: 8px 0 0; max-width: 78ch; line-height: 1.5; }
  .wk-off { color: var(--ink-2); max-width: 72ch; line-height: 1.55; margin: 14px 0 0; }
  .wk-turn { margin-top: 14px; }
  .wk-cols { display: grid; grid-template-columns: minmax(0, 5fr) minmax(0, 7fr); gap: 48px; margin-top: 24px; align-items: start; }
  /* beside a long week, your words and the box stay in view (and scroll by themselves when they are taller than the window) */
  .wk-own { position: sticky; top: 16px; max-height: calc(100vh - var(--topbar-h, 52px) - 32px); overflow-y: auto; overscroll-behavior: contain; }
  @media (max-width: 900px) { .wk-cols { grid-template-columns: 1fr; gap: 28px; } .wk-own { position: static; max-height: none; overflow: visible; } }
  .wk-part-head { display: flex; align-items: center; gap: 10px; min-height: 26px; margin-bottom: 8px; }
  .wk h3 { font: 600 13px var(--sans); margin: 0; }
  .wk-part-head .spacer { flex: 1; }
  .wk-seg { display: inline-flex; border: 1px solid var(--rule); border-radius: 3px; overflow: hidden; }
  .wk-seg button { all: unset; cursor: pointer; font: 12px var(--sans); color: var(--ink-2); padding: 3px 9px; }
  .wk-seg button + button { border-left: 1px solid var(--rule); }
  .wk-seg button[aria-pressed="true"] { background: var(--ground); color: var(--ink); font-weight: 500; }
  .wk-seg button:focus-visible { outline: 2px solid color-mix(in srgb, var(--ink) 35%, transparent); outline-offset: -2px; }
  .wk-list { list-style: none; margin: 0; padding: 0; }
  .wk-g { margin-top: 14px; }
  .wk-g:first-child { margin-top: 0; }
  .wk-g h4 { font: 500 12px var(--sans); color: var(--ink-2); margin: 0 0 2px; letter-spacing: .01em; }
  .wk-line, .wk-entry { display: flex; align-items: flex-start; gap: 8px; padding: 6px 0; border-top: 1px solid var(--rule); min-width: 0; }
  .wk-list > :first-child { border-top: 0; }
  .wk-line .wk-main, .wk-entry .wk-main { flex: 1; min-width: 0; }
  .wk-open { all: unset; cursor: pointer; font: 14.5px/1.45 var(--serif); color: var(--ink); overflow-wrap: anywhere; }
  .wk-open:hover { text-decoration: underline; text-decoration-color: var(--ink-3); text-underline-offset: 3px; }
  .wk-plain { font: 14.5px/1.45 var(--serif); color: var(--ink); overflow-wrap: anywhere; }
  .wk-meta { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; margin-left: 8px; font: 11.5px var(--sans); color: var(--ink-2); vertical-align: 1px; }
  .wk-tag { border: 1px solid var(--rule); border-radius: 3px; padding: 0 5px; max-width: 24ch; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .wk-priv { display: inline-flex; align-items: center; gap: 3px; color: var(--ochre, #A9761F); }
  .wk-day { color: var(--ink-3); font-variant-numeric: tabular-nums; flex: none; font: 11.5px/21px var(--sans); width: 2.4em; }
  .wk-x { all: unset; box-sizing: border-box; flex: none; width: 22px; height: 22px; display: inline-flex; align-items: center; justify-content: center;
    cursor: pointer; color: var(--ink-3); border-radius: 3px; }
  .wk-x:hover { color: var(--ink); background: var(--ground); }
  .wk-line:not(:hover):not(:focus-within) .wk-x { opacity: .55; }
  .wk-you { flex: none; font: 600 11px var(--sans); color: var(--machine); border: 1px solid color-mix(in srgb, var(--machine) 45%, transparent); border-radius: 3px; padding: 1px 5px; margin-top: 2px; }
  .wk-entry .wk-text { font: 14.5px/1.5 var(--serif); white-space: pre-wrap; overflow-wrap: anywhere; }
  .wk-entry .wk-link { all: unset; cursor: pointer; border-bottom: 1px solid var(--machine); }
  .wk-lock { all: unset; box-sizing: border-box; flex: none; width: 22px; height: 22px; display: inline-flex; align-items: center; justify-content: center; cursor: pointer; color: var(--ink-3); border-radius: 3px; }
  .wk-lock:hover { color: var(--ink); background: var(--ground); }
  .wk-lock[aria-pressed="true"] { color: var(--ochre, #A9761F); }
  .wk-kept { font: 11.5px var(--sans); color: var(--ochre, #A9761F); margin-top: 2px; }
  .wk-in { width: 100%; box-sizing: border-box; min-height: 32px; padding: 5px 9px; border: 1px solid var(--rule); border-radius: var(--r, 3px); background: var(--sheet); color: var(--ink); font: 14px/1.45 var(--sans); }
  textarea.wk-in { min-height: 64px; resize: vertical; display: block; }
  .wk-in:focus { outline: none; border-color: var(--ink-2); }
  .wk-add { margin-top: 12px; }
  .wk-add-row, .wk-edit-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; margin-top: 6px; }
  .wk-add-row .spacer, .wk-edit-row .spacer { flex: 1; }
  .wk-keep { font-size: 12.5px; color: var(--ink-2); display: inline-flex; gap: 6px; align-items: center; cursor: pointer; }
  .wk-count { font-size: 12px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
  .wk-more { margin: 4px 0 0 -8px; }
  .wk-none { color: var(--ink-2); line-height: 1.55; padding: 4px 0 2px; max-width: 60ch; }
  .wk-removed { margin-top: 14px; font-size: 12.5px; color: var(--ink-2); }
  .wk-removed .wk-line .wk-plain { font: 13px/1.45 var(--sans); color: var(--ink-2); }
  .wk-foot { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 24px; }
  .wk-foot .wk-note { font-size: 12.5px; color: var(--ink-2); margin-left: 4px; }
  .composer .cmp-week { display: flex; flex-wrap: wrap; gap: 6px; padding: 2px 0 8px; }
  .cmp-week .cmp-week-chip { display: inline-flex; align-items: center; max-width: 100%; border: 1px solid var(--rule); border-radius: 8px; background: var(--ground); }
  .cmp-week .cmp-week-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding: 5px 4px 5px 10px; border: 0; background: none;
    font: 12.5px var(--sans); color: var(--ink); cursor: pointer; border-radius: 8px 0 0 8px; }
  .cmp-week .cmp-week-x { width: 26px; height: 26px; padding: 0; border: 0; background: none; color: var(--ink-2); font: 15px/1 var(--sans); cursor: pointer; border-radius: 0 8px 8px 0; }
  .cmp-week .cmp-week-x:hover, .cmp-week .cmp-week-name:hover { color: var(--ink); background: color-mix(in srgb, var(--ink) 7%, transparent); }
  .cmp-week .cmp-week-name:focus-visible, .cmp-week .cmp-week-x:focus-visible { outline: 2px solid var(--ink-2); outline-offset: 1px; }
  .wk-send { margin: 12px 0 0; padding: 10px 12px; max-height: min(42vh, 360px); overflow: auto; border: 1px solid var(--rule); background: var(--ground);
    color: var(--ink); font: 12px/1.5 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; white-space: pre-wrap; overflow-wrap: anywhere; }
  .modal-card.wk-wide { width: min(620px, 100%); }
  .msg-week .btn { text-decoration: underline; text-decoration-color: var(--rule); }
  `;
  const style = document.createElement('style');
  style.textContent = CSS;
  document.head.appendChild(style);

  const SVG = {
    lock: '<svg width="11" height="12" viewBox="0 0 11 12" aria-hidden="true"><rect x="1.5" y="5.5" width="8" height="6" rx="1" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M3.3 5.5V3.8a2.2 2.2 0 0 1 4.4 0v1.7" fill="none" stroke="currentColor" stroke-width="1.2"/></svg>',
    open: '<svg width="11" height="12" viewBox="0 0 11 12" aria-hidden="true"><rect x="1.5" y="5.5" width="8" height="6" rx="1" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M3.3 5.5V3.8a2.2 2.2 0 0 1 4.3-.6" fill="none" stroke="currentColor" stroke-width="1.2"/></svg>',
    pencil: '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M2 10l.5-2.4 5.9-5.9 1.9 1.9-5.9 5.9z M7.4 2.7l1.9 1.9" fill="none" stroke="currentColor" stroke-width="1.1" stroke-linejoin="round"/></svg>',
    x: '<svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 2l6 6M8 2l-6 6" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
    prev: '<svg width="8" height="12" viewBox="0 0 8 12" aria-hidden="true"><path d="M6 1.5L1.8 6 6 10.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    next: '<svg width="8" height="12" viewBox="0 0 8 12" aria-hidden="true"><path d="M2 1.5L6.2 6 2 10.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  };
  const icon = (name) => h('span', { class: 'wk-ic', html: SVG[name], style: { display: 'inline-flex' } });

  // ---------------------------------------------------------------- state
  let st = null;          // {on, hosted_ok, current, hosted, agent}: the option
  let wk = null;          // the week on screen (GET /api/weeks/{key})
  let failed = '';        // the week could not be read: why
  // "<week> <line id>" -> its row with the box you are writing in: the same one each time the list is drawn again, so that
  // nothing else you do, here or in another window, takes away what is typed
  const edits = new Map();
  let showRemoved = false, adding = null, focusAdd = false;  // adding: the box for a line of your own, the same one each time too
  const FOLD = 8;         // a group longer than this shows its first lines and "Show all"
  let unfolded = new Set();
  let by = 'kind';
  try { if (localStorage.getItem('rb.weeks.by') === 'region') by = 'region'; } catch { /* storage unavailable */ }
  const sec = h('section', { class: 'mm-sec wk', 'aria-label': 'Weekly memory' });

  const KIND_NAMES = { Notes: 'Written', Papers: 'Papers read and added', Chats: 'Asked', Made: 'Made', Research: 'Research runs', Questions: 'Questions', Review: 'Review' };
  const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  function dayOf(at) {
    const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(String(at || ''));
    return m ? DAYS[new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])).getDay()] : '';
  }
  /** The region a note is drawn in on the map ('' when it is in none, or the map has not loaded). */
  function regionOf(ref) {
    const S = rb.S, n = ref && S && S.nodes && S.nodes.get ? S.nodes.get(ref) : null;
    if (!n) return '';
    const c = (S.clusters || []).find((x) => x.id === n.cluster);
    return c && c.label ? String(c.label) : '';
  }
  /** The chat a recorded line is about, as the page's key (library, general, paper-<id>, topics-a+b), or ''. */
  function chatOf(ln) {
    if (ln.chat) return String(ln.chat);
    return ln.kind === 'chat' ? String(ln.id).slice(5) : '';
  }
  function closeMemory() { if (window.__rbMemory && window.__rbMemory.isOpen()) window.__rbMemory.close(); }
  function openChatKey(key) {
    const base = String(key).split('~')[0];
    const S = rb.S;
    if (base === 'general') { closeMemory(); rb.chatGeneral(); return; }
    if (base.startsWith('paper-') && S.nodes.get(base.slice(6))) { closeMemory(); if (rb.setChatScope(base.slice(6)) !== false) rb.openChat(); return; }
    if (S.nodes.get(base)) { closeMemory(); if (rb.setChatScope(base) !== false) rb.openChat(); return; }
    if (base.startsWith('topics-')) {
      const topics = base.slice(7).split('+').filter(Boolean).map((slug) => {
        const c = (S.clusters || []).find((x) => x.topic && x.topic.slug === slug);
        return { slug, name: c ? c.label : slug };
      });
      closeMemory(); rb.chatAboutTopics(topics); return;
    }
    closeMemory();
    if (rb.setChatScope(null) !== false) rb.openChat();
  }
  function openLine(ln) {
    const ck = chatOf(ln);
    if (ck && (ln.kind === 'chat' || ln.kind === 'made')) { openChatKey(ck); return; }
    if (ln.ref && !ln.missing) { closeMemory(); rb.openNote(ln.ref, { center: true }); }
  }
  const opens = (ln) => !!((ln.ref && !ln.missing) || ((ln.kind === 'chat' || ln.kind === 'made') && chatOf(ln)));

  // ---------------------------------------------------------------- loading and saving
  let asked = 0;  // the newest load wins: an answer for a week you have already left is dropped
  async function load(key) {
    const mine = ++asked;
    let s = st, w = wk, why = '';
    try {
      if (!key || !s) {
        s = await api('GET', '/api/weeks');
        if (s.on && (!key || key === s.current)) w = s.week || null;
        else if (s.on) w = await api('GET', `/api/weeks/${encodeURIComponent(key)}`);
        else w = null;
      } else if (s.on) w = await api('GET', `/api/weeks/${encodeURIComponent(key)}`);
    } catch (e) { why = (e && e.message) || 'Your weekly memory could not be read.'; }
    await window.RB.pressEnd();
    if (mine !== asked || window.RB.later(sec, () => { if (mine === asked) load(key); })) return;  // (you are writing in it; another week asked for since goes first)
    st = s; wk = w; failed = why;
    if (why) toast(why, 'error');
    paint();
  }
  const reload = () => load(wk ? wk.week : '');
  async function go(key) { showRemoved = false; unfolded = new Set(); await load(key); }
  async function act(fn, errMsg, changed) {
    const own = window.RB.typingIn(sec);  // the box you did it in, which may be drawn again at once
    try {
      const r = await fn();
      if (r && r.week && typeof r.week === 'object') wk = r.week; else if (r && r.week && r.lines) wk = r;
      if (window.RB.typingIn(sec) === own || !window.RB.later(sec, paint)) paint();
      return true;
    } catch (e) {
      const now = changed && rb.changedElsewhere(e, changed.put);
      if (now) changed.was(now.now); else toastErr(e, errMsg || "Couldn't save that");
      return false;
    }
  }
  async function setOn(on) {
    try {
      st = await api('PUT', '/api/weeks/settings', { on });
      wk = st.on ? st.week || null : null;
      if (!st.on) clearChips();
      toast(st.on ? 'The weekly memory is on. It records from now.' : 'The weekly memory is off. Nothing is recorded, and what was kept stays in your library.', 'ok');
    } catch (e) { toastErr(e, "Couldn't change that"); }
    paint();
  }

  // ---------------------------------------------------------------- the view
  function entryText(text) {
    // [[a note's id or title]] opens that note; the rest is your words as typed
    const out = [], S = rb.S;
    let last = 0;
    const re = /\[\[([^\[\]\n]{1,200})\]\]/g;
    for (let m; (m = re.exec(text));) {
      const name = m[1].trim();
      let id = S.nodes && S.nodes.get(name) ? name : '';
      if (!id && S.nodes) for (const n of S.nodes.values()) if (String(n.title || '').toLowerCase() === name.toLowerCase()) { id = n.id; break; }
      out.push(text.slice(last, m.index));
      if (id) out.push(h('button', { type: 'button', class: 'wk-link', text: String(S.nodes.get(id).title || name), onclick: () => { closeMemory(); rb.openNote(id, { center: true }); } }));
      else out.push(m[0]);
      last = m.index + m[0].length;
    }
    out.push(text.slice(last));
    return out;
  }
  const editKey = (x) => `${wk.week} ${x.id}`;
  function edit(x, make) {
    const key = editKey(x);
    edits.set(key, make(x, wk.week, () => { edits.delete(key); paint(); }));
    paint();
  }
  /** The rows being written in whose line another window deleted: they stay, so the words can be copied. */
  const orphans = (cls, rows) => [...edits].filter(([k, el]) => k.startsWith(`${wk.week} `) && el.classList.contains(cls) && !rows.some((x) => editKey(x) === k)).map(([, el]) => el);
  /** The box of a line that is being changed: what is typed in it is kept in the browser until it is over. */
  const kept = (x, week, box, over, about, back) => { const done = rb.Drafts.typing(`week.${week}:${x.id}`, { text: box }, about, back); return () => { done(); over(); }; };
  function entryEdit(e, week, end) {
    const ta = h('textarea', { class: 'wk-in', 'aria-label': 'Your line', maxlength: 2000 });
    ta.value = e.text;
    let was = e.text;
    const over = kept(e, week, ta, end, () => ({ was }), (d) => { was = d.was; });
    const save = async () => {
      if (!ta.value.trim()) { toast('Write something, or delete the line.', 'info'); return; }
      if (await act(() => api('PUT', `/api/weeks/${week}/entries/${encodeURIComponent(e.id)}`, { text: ta.value, was }), '', { put: (line) => ta.after(line), was: (now) => { was = now; } })) over();
    };
    ta.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' && (ev.metaKey || ev.ctrlKey)) { ev.preventDefault(); save(); }
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); over(); }
    });
    rb.cursorTo(ta);
    return h('li', { class: 'wk-entry', 'data-id': e.id }, h('div', { class: 'wk-main' }, ta, h('div', { class: 'wk-edit-row' },
      h('button', { type: 'button', class: 'btn btn-primary btn-sm', text: 'Save', onclick: save }),
      h('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Cancel', onclick: over }))));
  }
  function entryRow(e) {
    if (edits.has(editKey(e))) return edits.get(editKey(e));
    const lock = h('button', { type: 'button', class: 'wk-lock', 'aria-pressed': e.locked ? 'true' : 'false', html: e.locked ? SVG.lock : SVG.open,
      'aria-label': e.locked ? 'Kept on this computer. Click to let it go along with the week' : 'Goes along with the week. Click to keep it on this computer',
      title: e.locked ? 'Kept on this computer: no AI is given this line. Click to let it go along with the week.' : 'Goes along when you put this week on a question. Click to keep it on this computer.',
      onclick: () => act(() => api('PUT', `/api/weeks/${wk.week}/entries/${encodeURIComponent(e.id)}`, { locked: !e.locked })) });
    return h('li', { class: 'wk-entry', 'data-id': e.id }, h('span', { class: 'wk-you', text: 'You' }),
      h('div', { class: 'wk-main' }, h('div', { class: 'wk-text' }, entryText(String(e.text || ''))),
        e.locked ? h('div', { class: 'wk-kept', text: 'Kept on this computer' }) : null),
      lock,
      h('button', { type: 'button', class: 'wk-x wk-edit', html: SVG.pencil, title: 'Edit this line', 'aria-label': 'Edit this line', onclick: () => edit(e, entryEdit) }),
      h('button', { type: 'button', class: 'wk-x wk-del', html: SVG.x, title: 'Delete this line', 'aria-label': 'Delete this line',
        onclick: async () => {
          const ok = await rb.confirmDialog('Delete this line?', 'It is your own line in this week. Deleting removes it for good.', 'Delete');
          if (ok) act(() => api('DELETE', `/api/weeks/${wk.week}/entries/${encodeURIComponent(e.id)}`), "Couldn't delete");
        } }));
  }
  function addBox() {
    if (!adding) adding = makeAddBox();
    if (focusAdd) { focusAdd = false; setTimeout(() => { const ta = $('textarea', adding); ta.focus({ preventScroll: true }); ta.scrollIntoView({ block: 'nearest' }); }, 0); }
    return adding;
  }
  function makeAddBox() {
    const ta = h('textarea', { class: 'wk-in wk-add-in', maxlength: 2000, 'aria-label': 'Add what else you did or what happened',
      placeholder: 'Add what else you did or what happened, e.g. “Ran the probe sweep on Tuesday; the trace was clean.”' });
    const count = h('span', { class: 'wk-count' });
    const keep = h('input', { type: 'checkbox' });
    const done = rb.Drafts.typing('week', { text: ta, keep });
    const btn = h('button', { type: 'button', class: 'btn btn-sm wk-add-btn', text: 'Add' });
    const upd = () => { count.textContent = ta.value.length > 1500 ? `${ta.value.length} / 2000` : ''; btn.disabled = !ta.value.trim(); };
    const add = async () => {
      if (!ta.value.trim()) return;
      const text = ta.value, locked = keep.checked;
      if (await act(() => api('POST', `/api/weeks/${wk.week}/entries`, { text, locked }), "Couldn't add it")) {
        if (ta.value === text) { ta.value = ''; keep.checked = false; done(); }  // (else you typed on meanwhile)
        upd();
        if ([ta, null].includes(window.RB.typingIn(sec))) { focusAdd = true; paint(); }  // (else you went on somewhere else here)
      }
    };
    ta.addEventListener('input', upd);
    ta.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' && (ev.metaKey || ev.ctrlKey)) { ev.preventDefault(); add(); }
      if (ev.key === 'Escape' && ta.value) { ev.stopPropagation(); }  // Esc with words typed does not close Memory under them
    });
    btn.onclick = add;
    upd();
    return h('div', { class: 'wk-add' }, ta, h('div', { class: 'wk-add-row' },
      h('label', { class: 'wk-keep', title: 'A line kept on this computer is never given to an AI, not even with the week.' }, keep, ' Keep on this computer'),
      h('span', { class: 'spacer' }), count, btn));
  }
  function lineEdit(ln, week, end) {
    const inp = h('input', { type: 'text', class: 'wk-in', maxlength: 500, 'aria-label': 'This line, in your words' });
    inp.value = ln.text;
    let was = ln.text;
    const over = kept(ln, week, inp, end, () => ({ was }), (d) => { was = d.was; });
    const save = (text) => act(() => api('PUT', `/api/weeks/${week}/lines`, { id: ln.id, text, was }), '', { put: (line) => inp.after(line), was: (now) => { was = now; } }).then((ok) => { if (ok) over(); });
    inp.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') { ev.preventDefault(); save(inp.value); }
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); over(); }
    });
    inp.addEventListener('focus', () => inp.select(), { once: true });
    rb.cursorTo(inp);
    return h('li', { class: 'wk-line editing', 'data-id': ln.id }, h('div', { class: 'wk-main' }, inp, h('div', { class: 'wk-edit-row' },
      h('button', { type: 'button', class: 'btn btn-primary btn-sm', text: 'Save', onclick: () => save(inp.value) }),
      h('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Cancel', onclick: over }),
      ln.edited ? h('button', { type: 'button', class: 'btn btn-text btn-sm wk-orig', text: 'Back to what was recorded', onclick: () => save('') }) : null)));
  }
  function lineRow(ln) {
    if (edits.has(editKey(ln))) return edits.get(editKey(ln));
    const region = by === 'region' ? '' : regionOf(ln.ref);
    const main = opens(ln)
      ? h('button', { type: 'button', class: 'wk-open', text: ln.text, onclick: () => openLine(ln) })
      : h('span', { class: 'wk-plain', text: ln.text });
    const meta = h('span', { class: 'wk-meta' },
      ln.private ? h('span', { class: 'wk-priv', title: `Private: this line stays on this computer and is never given to ${ai()} or another AI that is not on this computer.` }, icon('lock'), 'Private') : null,
      region ? h('span', { class: 'wk-tag', title: `In the region “${region}”`, text: region }) : null,
      ln.edited ? h('span', { class: 'wk-ed', title: `The app recorded: ${ln.was || ''}`, text: 'edited by you' }) : null,
      ln.missing ? h('span', { text: 'no longer in the library' }) : null);
    return h('li', { class: 'wk-line', 'data-id': ln.id, 'data-kind': ln.kind },
      h('span', { class: 'wk-day', text: dayOf(ln.at) }),
      h('div', { class: 'wk-main' }, main, meta.childNodes.length ? meta : null),
      h('button', { type: 'button', class: 'wk-x wk-edit', html: SVG.pencil, title: 'Rewrite this line in your words', 'aria-label': 'Rewrite this line', onclick: () => edit(ln, lineEdit) }),
      h('button', { type: 'button', class: 'wk-x wk-rm', html: SVG.x, title: 'Take this line out of the week', 'aria-label': 'Take this line out of the week',
        onclick: () => act(() => api('POST', `/api/weeks/${wk.week}/lines/remove`, { id: ln.id })) }));
  }
  function groups(lines) {
    const out = new Map();
    if (by === 'region') {
      const rest = 'Not in a region';
      for (const ln of lines) { const r = regionOf(ln.ref) || rest; if (!out.has(r)) out.set(r, []); out.get(r).push(ln); }
      const names = [...out.keys()].filter((k) => k !== rest).sort((a, b) => a.localeCompare(b));
      return [...names, ...(out.has(rest) ? [rest] : [])].map((k) => [k, out.get(k)]);
    }
    for (const g of wk.groups || []) { const rows = lines.filter((ln) => ln.group === g); if (rows.length) out.set(KIND_NAMES[g] || g, rows); }
    const known = new Set(wk.groups || []);
    const other = lines.filter((ln) => !known.has(ln.group));
    if (other.length) out.set('Other', other);
    return [...out.entries()];
  }
  function groupPart([name, rows]) {
    const folded = rows.length > FOLD + 2 && !unfolded.has(name);
    const shown = folded ? rows.filter((ln, i) => i < FOLD || edits.has(editKey(ln))) : rows;
    return h('div', { class: 'wk-g', 'data-group': name }, h('h4', { text: rows.length > FOLD + 2 ? `${name} (${rows.length})` : name }),
      h('ul', { class: 'wk-list' }, shown.map(lineRow)),
      rows.length > FOLD + 2 ? h('button', { type: 'button', class: 'btn btn-text btn-sm wk-more', 'aria-expanded': String(!folded),
        text: folded ? `Show all ${rows.length}` : 'Show fewer',
        onclick: () => { if (folded) unfolded.add(name); else unfolded.delete(name); paint(); } }) : null);
  }
  function removedPart() {
    const gone = wk.removed || [];
    if (!gone.length) return null;
    const btn = h('button', { type: 'button', class: 'btn btn-text btn-sm wk-removed-btn', 'aria-expanded': String(showRemoved), text: `Removed (${gone.length})`,
      title: 'Lines you took out of this week. They stay out until you put them back.', onclick: () => { showRemoved = !showRemoved; paint(); } });
    return h('div', { class: 'wk-removed' }, btn,
      showRemoved ? h('ul', { class: 'wk-list' }, gone.map((ln) => h('li', { class: 'wk-line', 'data-id': ln.id }, h('div', { class: 'wk-main' }, h('span', { class: 'wk-plain', text: ln.text })),
        h('button', { type: 'button', class: 'btn btn-text btn-sm wk-back', text: 'Put back', onclick: () => act(() => api('POST', `/api/weeks/${wk.week}/restore`, { id: ln.id })) })))) : null,
      showRemoved && gone.length > 1 ? h('button', { type: 'button', class: 'btn btn-text btn-sm wk-back-all', text: 'Put all back', onclick: () => act(() => api('POST', `/api/weeks/${wk.week}/restore`, {})) }) : null);
  }

  function paint() {
    const sw = h('input', { type: 'checkbox', class: 'wk-on', 'aria-label': 'Keep a weekly memory' });
    sw.checked = !!(st && st.on);
    sw.onchange = () => setOn(sw.checked);
    const swLabel = h('label', { class: 'wk-sw', title: 'While on, the app keeps a short log of what you do here each week. It stays in your library.' }, sw, ' Keep a weekly memory');
    if (!st) {
      sec.replaceChildren(h('div', { class: 'wk-head' }, h('h2', { text: 'This week' })), h('p', { class: 'wk-off', text: failed || 'Loading…' }));
      return;
    }
    if (!st.on) {
      sec.dataset.state = 'off';
      delete sec.dataset.week;
      sec.replaceChildren(
        h('div', { class: 'wk-head' }, h('h2', { text: 'This week' })),
        h('p', { class: 'wk-off', text: 'The weekly memory is off. Turn it on and the app keeps a short log of each week in this library: the notes you write and edit, the papers you add, read and highlight, the first words of each question you ask, what you make (slides, charts, diagrams, pages), research runs and reviews. You can add lines of your own, rewrite or take out any line, and make status slides from a week. The log stays in your library on this computer; a week goes to an AI only when you put it on a question, and private notes never go along. Nothing is recorded while it is off.' }),
        h('button', { type: 'button', class: 'btn btn-primary btn-sm wk-turn', text: 'Keep a weekly memory', onclick: () => setOn(true) }));
      return;
    }
    if (!wk) {
      sec.replaceChildren(h('div', { class: 'wk-head' }, h('h2', { text: 'This week' }), h('span', { class: 'spacer' }), swLabel),
        h('p', { class: 'wk-off', text: failed || 'Loading…' }));
      return;
    }
    sec.dataset.state = 'on';
    sec.dataset.week = wk.week;
    const head = h('div', { class: 'wk-head' },
      h('h2', { class: 'wk-title', text: wk.label }),
      wk.current ? h('span', { class: 'wk-now', text: 'This week' }) : null,
      h('span', { class: 'wk-nav' },
        h('button', { type: 'button', class: 'wk-arrow wk-prev', html: SVG.prev, title: 'The week before', 'aria-label': 'The week before', onclick: () => go(wk.prev) }),
        h('button', { type: 'button', class: 'wk-arrow wk-next', html: SVG.next, title: wk.current ? 'This is the current week' : 'The week after', 'aria-label': 'The week after', disabled: !!wk.current, onclick: () => go(wk.next) }),
        wk.current ? null : h('button', { type: 'button', class: 'btn btn-text btn-sm wk-today', text: 'Back to this week', onclick: () => go(st.current) })),
      h('span', { class: 'spacer' }), swLabel);
    const sub = h('p', { class: 'sub', text: `${wk.span}, Monday to Sunday. What you wrote, read, asked and made, kept in your library on this computer. A week goes to an AI only when you put it on a question, and private lines never go along.` });
    const entries = wk.entries || [], lines = wk.lines || [];
    const mine = [...entries.map(entryRow), ...orphans('wk-entry', entries)];
    const own = h('div', { class: 'wk-own' },
      h('div', { class: 'wk-part-head' }, h('h3', { text: `In your words${entries.length ? ` (${entries.length})` : ''}` })),
      mine.length ? h('ul', { class: 'wk-list wk-entries' }, mine)
        : h('div', { class: 'wk-none', text: 'Nothing of your own yet. What you add here is kept word for word and comes first when slides are made from the week.' }),
      addBox());
    const seg = h('span', { class: 'wk-seg', role: 'group', 'aria-label': 'Group the lines' },
      ...[['kind', 'By kind'], ['region', 'By region']].map(([id, label]) => h('button', { type: 'button', 'aria-pressed': String(by === id), 'data-by': id, text: label,
        onclick: () => { by = id; try { localStorage.setItem('rb.weeks.by', id); } catch { /* storage unavailable */ } paint(); } })));
    const nothing = wk.current
      ? 'Nothing recorded yet this week. Lines appear here as you write notes, read and highlight papers, ask questions and make things.'
      : 'Nothing was recorded this week.';
    const rec = h('div', { class: 'wk-rec' },
      h('div', { class: 'wk-part-head' }, h('h3', { text: `Recorded by the app${lines.length ? ` (${lines.length})` : ''}` }), h('span', { class: 'spacer' }), lines.length ? seg : null),
      lines.length ? groups(lines).map(groupPart)
        : h('div', { class: 'wk-none wk-empty', text: nothing }),
      h('ul', { class: 'wk-list' }, orphans('wk-line', lines)),
      removedPart());
    const empty = !entries.length && !lines.length;
    const foot = h('div', { class: 'wk-foot' },
      h('button', { type: 'button', class: 'btn btn-primary btn-sm wk-slides', text: 'Make status slides', disabled: empty,
        title: empty ? 'There is nothing in this week to make slides from yet' : 'Opens the chat with Slides picked and this week on the question. You see what is sent before it goes.', onclick: statusSlides }),
      h('button', { type: 'button', class: 'btn btn-sm wk-copy', text: 'Copy as Markdown', disabled: empty, title: 'The whole week, private lines too, on the clipboard. No file is written.', onclick: copyMarkdown }),
      wk.frozen && !wk.current ? h('span', { class: 'wk-note', text: 'This week is closed: its lines stay as they are.' }) : null);
    const at = document.activeElement;
    sec.replaceChildren(head, sub, h('div', { class: 'wk-cols' }, own, rec), foot);
    if (at && at !== document.activeElement && sec.contains(at)) at.focus({ preventScroll: true });
  }

  async function copyMarkdown() {
    try {
      const d = await api('GET', `/api/weeks/${wk.week}/markdown`);
      let ok = false;
      try { await navigator.clipboard.writeText(d.markdown || ''); ok = true; } catch {
        const ta = h('textarea', { style: { position: 'fixed', opacity: '0' } });
        ta.value = d.markdown || ''; document.body.appendChild(ta); ta.select();
        try { ok = document.execCommand('copy'); } catch { ok = false; }
        ta.remove();
      }
      toast(ok ? `${wk.label} copied as Markdown.` : 'Could not copy. Try again from the browser.', ok ? 'ok' : 'error');
    } catch (e) { toastErr(e, "Couldn't copy the week"); }
  }

  // ---------------------------------------------------------------- the chip in the chat box
  const form = $('#chat-form'), ta = $('#chat-input');
  const box = form ? $('.composer', form) || form : null;
  let chips = [];  // [{week, label}]: weeks that go with the next question
  const row = h('div', { class: 'cmp-week', hidden: true });
  if (box) box.insertBefore(row, box.firstChild);
  function paintChips() {
    row.hidden = !chips.length;
    if (box) box.classList.toggle('has-week', !!chips.length);
    row.replaceChildren(...chips.map((c) => h('span', { class: 'cmp-week-chip', 'data-week': c.week },
      h('button', { type: 'button', class: 'cmp-week-name', text: c.label, title: 'Your weekly memory of this week goes with the next question. Click to see the week.',
        onmousedown: (e) => e.preventDefault(), onclick: () => openWeek(c.week) }),
      h('button', { type: 'button', class: 'cmp-week-x', text: '×', title: 'Do not send this week', 'aria-label': `Do not send ${c.label}`,
        onmousedown: (e) => e.preventDefault(), onclick: () => { chips = chips.filter((x) => x.week !== c.week); paintChips(); if (ta) ta.focus(); } }))));
  }
  function clearChips() { chips = []; paintChips(); }
  // a new conversation starts with nothing attached (as the deck to mimic and the images do: static/app.js)
  const fresh = $('#btn-chat-clear');
  if (fresh) fresh.addEventListener('click', () => { if (!rb.chatBusy()) clearChips(); });
  function addChip(week, label) {
    if (!chips.some((c) => c.week === week)) chips = [...chips, { week, label }].slice(-8);
    paintChips();
  }

  /** "Make status slides": the library chat, Slides picked, a question typed, the week on it. You press Enter. */
  function statusSlides() {
    if (!wk) return;
    const week = wk.week, label = wk.label, current = !!wk.current, span = wk.span;
    if (rb.setChatScope(null) === false) return;  // an answer is being written: it says so
    closeMemory();
    rb.openChat();
    rb.renderChat();
    if (window.__rbMake && window.__rbMake.set) window.__rbMake.set('slides');
    addChip(week, label);
    if (ta) {
      if (!ta.value.trim()) {  // words you had already typed stay as they are
        ta.value = current ? 'Make my status slides for this week' : `Make my status slides for the week of ${span}`;
        ta.dispatchEvent(new Event('input', { bubbles: true }));
      }
      setTimeout(() => { ta.focus({ preventScroll: true }); ta.setSelectionRange(ta.value.length, ta.value.length); }, 0);
    }
  }

  /** What would be sent, shown before a week first goes to an AI that is not on this computer. -> true | 'alt' | false */
  async function sendDialog(p) {
    const who = p.agent || ai();
    const used = p.used || [];
    const labels = used.map((u) => u.label.replace(/^Week/, 'week')).join(', ');
    const kept = p.private ? ` ${many(p.private, 'private line')} ${p.private === 1 ? 'stays' : 'stay'} on this computer.` : '';
    const wait = rb.confirmDialog(`Send your weekly memory to ${who}?`,
      `This is exactly what is added to your question${labels ? ` (${labels})` : ''}. Lines about private notes, lines you locked and anything that quotes them are left out.${kept}`,
      'Send', 'Send, and don’t ask again', { danger: false });
    const card = $('#modal .modal-card'), text = $('#modal-text');
    const pre = h('pre', { class: 'wk-send', tabindex: '0', 'aria-label': 'What is sent', text: p.text || 'Nothing from this week can be shared.' });
    if (text) text.appendChild(pre);
    if (card) card.classList.add('wk-wide');
    try { return await wait; } finally { if (card) card.classList.remove('wk-wide'); pre.remove(); }
  }

  /** Asked by sendChat (static/app.js) for each question you send: the weeks on it. null: none. {cancel: true}: you
   *  chose not to send (the question is back in the box). {keys, ok}: they go as `weeks` and `weeks_ok`. */
  async function take(question) {
    if (!chips.length) return null;
    const keys = chips.map((c) => c.week);
    const back = () => { if (ta && !ta.value) { ta.value = question; ta.dispatchEvent(new Event('input', { bubbles: true })); ta.focus(); } };
    let p;
    try { p = await api('GET', `/api/weeks/preview?weeks=${encodeURIComponent(keys.join(','))}`); }
    catch (e) {
      if (e && /weekly memory is off/i.test(String(e.message))) { clearChips(); toast('The weekly memory is off, so no week was added to your question.', 'info'); return null; }
      toastErr(e, "Couldn't read your weekly memory"); back(); return { cancel: true };
    }
    if (p.needs_ok) {
      const r = await sendDialog(p);
      if (!r) { back(); return { cancel: true }; }
      if (r === 'alt') {
        try { const s = await api('PUT', '/api/weeks/settings', { hosted_ok: true }); if (st) st.hosted_ok = !!s.hosted_ok; } catch (e) { toastErr(e, "Couldn't save that choice"); }
      }
    }
    clearChips();
    return { keys, ok: true };
  }

  // ---------------------------------------------------------------- under an answer
  function footer(m) {
    const w = m && m.week;
    if (!w || typeof w !== 'object') return null;
    const line = (...kids) => h('div', { class: 'msg-remembered msg-week' }, h('span', { class: 'lbl', text: 'Weekly memory' }), ' ', ...kids);
    const see = (week) => h('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Open the week', onclick: () => openWeek(week) });
    if (w.added) {
      if (w.added.undone) return line('Taken out again.');
      return line(`Added to ${String(w.added.label || 'the week').replace(/^Week/, 'week')}.`, ' ',
        h('button', { class: 'btn btn-text btn-sm wk-undo', type: 'button', text: 'Undo', onclick: async () => {
          try { await api('DELETE', `/api/weeks/${w.added.week}/entries/${encodeURIComponent(w.added.id)}`); }
          catch (e) { toastErr(e, "Couldn't undo that"); return; }
          w.added.undone = true;
          if (wk && wk.week === w.added.week) reload();
          rb.renderChat(); rb.persistChat();
        } }), see(w.added.week));
    }
    if (w.needs_ok) return line(`Your week was not sent: ${ai()} is not on this computer, and you have not yet agreed to send it. Put the week on the question again to see what would go.`);
    const used = Array.isArray(w.used) ? w.used : [];
    if (!used.length) return null;
    const what = used.map((u) => `${String(u.label || u.week).replace(/^Week/, 'week')}, ${many(Number(u.lines) || 0, 'line')}`).join('; ');
    const priv = Number(w.private) || 0;
    return line(`Used: ${what}${priv ? `; ${many(priv, 'private line')} not sent` : ''}.`, ' ', see(used[0].week));
  }

  // ---------------------------------------------------------------- ways in
  function openWeek(key, opts = {}) {
    if (opts.add) focusAdd = true;
    if (window.__rbMemory) {
      if (!window.__rbMemory.isOpen()) window.__rbMemory.open();
      else if (!key) reload();
      setTimeout(() => { const v = $('.mm'); if (v) v.scrollTop = 0; }, 0);
    }
    if (key) go(key);
  }
  /** The Memory view asks for the section each time it paints; opened fresh, it shows this week again. */
  function section(fresh) {
    if (fresh) { showRemoved = false; unfolded = new Set(); load(''); }
    else if (!st) load('');
    return sec;
  }
  const C = window.RB && window.RB.commands;
  if (C && C.register) {
    try {
      C.register({ id: 'weeks.open', title: 'Open this week', group: 'Research',
        description: 'Your weekly memory: what you wrote, read, asked and made this week and in earlier weeks, with your own lines.',
        aliases: ['weekly memory', 'week', 'status', 'what did I do', 'log', 'meeting'], run: () => openWeek('') });
      C.register({ id: 'weeks.add', title: 'Add to this week', group: 'Research',
        description: 'Write a line of your own into this week of your weekly memory: what else you did or what happened.',
        aliases: ['weekly memory', 'i also worked on', 'note for the meeting'], run: () => openWeek('', { add: true }) });
      C.register({ id: 'weeks.attach', title: 'Put this week on your next question', group: 'Research',
        description: 'The week goes with the next question you ask in the chat, as a chip above it. You see what is sent first.',
        aliases: ['weekly memory', 'attach week', 'status slides'],
        run: async () => {
          try { st = await api('GET', '/api/weeks'); } catch (e) { toastErr(e, "Couldn't read your weekly memory"); return; }
          if (!st.on) { toast('The weekly memory is off. Turn it on in Memory first.', 'info', { action: { label: 'Open', fn: () => openWeek('') } }); return; }
          closeMemory(); rb.openChat(); addChip(st.current, (st.week && st.week.label) || 'This week');
        } });
    } catch (e) { console.error(e); }
  }
  const menuBtn = $('#btn-week');
  if (menuBtn) menuBtn.addEventListener('click', () => { if (rb.closeMenus) rb.closeMenus(); openWeek(''); });

  if (window.RB && window.RB.commands && window.RB.commands.register) {
    window.RB.commands.register({
      id: 'weeks.statusDeck', title: 'Make weekly status deck', group: 'Research',
      aliases: ['status slides', 'weekly deck', 'group meeting', 'wrg slides', 'progress slides'],
      description: 'Opens chat with this week attached and Slides selected to build a status deck in your template.',
      run: () => {
        const goDeck = () => { if (wk && (wk.entries || []).length + (wk.lines || []).length) statusSlides(); else openWeek(); };
        if (wk) goDeck(); else load().then(goDeck);
      },
    });
  }
  window.__rbWeeks = { section, take, footer, open: openWeek, reload, chips: () => chips.map((c) => c.week), attach: addChip, clear: clearChips };
})();
