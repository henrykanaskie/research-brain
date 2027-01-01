/* research_brain — frontend (vanilla JS, no build step)
 * Libraries (CDN globals): ForceGraph, marked, katex.
 * Talks to the FastAPI backend described in API.md.
 */
(() => {
  'use strict';

  // ======================================================================
  // Constants & state
  // ======================================================================
  // colours come from the DESIGN.md tokens in style.css (re-read on theme change)
  /** short name of the active AI agent for UI copy ("Claude", "Codex", "Your local model") */
  const ai = () => RB.aiName();
  // a title as it reads, its LaTeX math as Unicode (static/textitle.js), for the map and other plain text; th() typesets it
  const tt = (t) => (window.RBTitle ? window.RBTitle.text(t) : String(t ?? ''));
  const th = (t) => (window.RBTitle ? window.RBTitle.html(t) : esc(String(t ?? '')));
  const AI = () => RB.AIName();  // to start a sentence with
  const C = { ground: '#EEEFEB', sheet: '#F7F7F4', ink: '#15181B', ink2: '#61676C', ink3: '#9A9EA0', rule: '#D5D7D1', red: '#BD3A2C', machine: '#4A6487', dot: 'rgba(21,24,27,.16)' };
  function readTokens() {
    const cs = getComputedStyle(document.documentElement);
    const g = (n, d) => (cs.getPropertyValue(n) || '').trim() || d;
    C.ground = g('--ground', C.ground); C.sheet = g('--sheet', C.sheet); C.ink = g('--ink', C.ink);
    C.ink2 = g('--ink-2', C.ink2); C.rule = g('--rule', C.rule); C.red = g('--red', C.red); C.machine = g('--machine', C.machine);
    C.ink3 = g('--ink-3', C.ink3); C.dot = g('--dot', C.dot);
    C.violet = g('--violet', '#6B5A93'); C.ochre = g('--ochre', '#A9761F');
    // a paper you've read is a white dot (in the dark theme, the lightest surface there is)
    const m = /^#(..)(..)(..)$/.exec(C.ground);
    C.dark = !!m && (parseInt(m[1], 16) + parseInt(m[2], 16) + parseInt(m[3], 16)) < 3 * 110;
    C.read = '#FFFFFF';
    // unread: a warm yellow glow (deeper amber on the dark map, where every paper is light)
    C.unread = C.dark ? 'rgba(214,150,24,1)' : 'rgba(255,214,102,1)';
    C.unreadFade = C.dark ? 'rgba(214,150,24,0)' : 'rgba(255,214,102,0)';
  }
  function rgba(col, a) {
    const m = /^#([0-9a-f]{6})$/i.exec(col);
    if (m) { const v = parseInt(m[1], 16); return `rgba(${(v >> 16) & 255},${(v >> 8) & 255},${v & 255},${a})`; }
    const r = /rgba?\(([^)]+)\)/.exec(col);
    if (r) { const p = r[1].split(',').map((x) => x.trim()); return `rgba(${p[0]},${p[1]},${p[2]},${a})`; }
    return col;
  }
  // asked for every dot in every frame: the query is made once (it still follows the setting when it changes)
  const motionQuery = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  const reducedMotion = () => !!(motionQuery && motionQuery.matches);
  const T = (ms) => (reducedMotion() ? 0 : ms);
  const SAVE_DEBOUNCE = 800;
  const LS = {
    get(k, d) { try { const v = localStorage.getItem('rb.' + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem('rb.' + k, JSON.stringify(v)); } catch { /* ignore */ } },
  };
  const Drafts = window.RBDrafts;  // what is being typed and is nowhere else yet (static/drafts.js)

  const S = {
    status: null,           // last /api/status
    online: false,
    claudeOK: false,
    claudeWhy: 'Checking for an AI agent…',
    embedder: '',
    threshold: 0.45,
    showSim: LS.get('showSim', true),
    showCites: LS.get('showCites', true),
    lines: LS.get('lines', 'few'),
    nodes: new Map(),       // id -> node object (persisted across refreshes to keep positions)
    links: [],              // current link objects in the graph
    simLinks: [],
    search: '',
    matches: new Set(),
    hover: null,
    hoverLink: null,
    selected: null,         // id of note open in panel
    cur: null,              // full note open in panel
    patch: {},              // pending unsaved fields for cur
    saveTimer: null,
    saving: null,           // promise of in-flight save
    saveErr: null,
    bodyMode: {},           // id -> 'edit'|'preview'
    ops: new Map(),         // key -> {start} pending long ops (Claude / S2)
    discover: new Map(),    // note id -> {data, tab}
    explain: null,          // {a, b}
    explainCache: new Map(),
    chat: [],               // [{role, content, sources?, error?}] — the conversation for the current scope
    chatPaper: null,        // {id, title} when talking about one paper; null = the whole library
    chatRelated: false,     // with chatPaper: also draw on the most similar papers
    chatThreads: {},        // scope key ('' = library, else paper id) -> conversation, so each paper keeps its own
    chatBusy: false,
    chatQueue: [],  // what you typed while the AI was answering: sent in turn, once it finishes (chatDone)
    quoteIdx: new Map(),    // fragment id -> quote (for search)
    crawled: new Set(),     // parent ids whose fragments we've indexed
    noteMeta: new Map(),    // id -> {has_pdf, type, title} cache for parents
    firstGraph: true,
  };
  /** App events other scripts follow (the tours in static/shortcuts.js): window 'rb:<name>' with a detail.
   *  status (the AI agent's state was read), graph (the map's data was loaded), panel (a note opened or the panel
   *  closed), saved (a note's fields were saved), region-focus, region-renamed, subsections-open, asked (a question
   *  went to the chat, in any mode). */
  const emit = (name, detail = {}) => { try { window.dispatchEvent(new CustomEvent('rb:' + name, { detail })); } catch (e) { console.error(e); } };

  // ======================================================================
  // Small DOM helpers
  // ======================================================================
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === undefined || v === null || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'html') el.innerHTML = v;
        else if (k === 'text') el.textContent = v;
        else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else if (k === 'dataset') Object.assign(el.dataset, v);
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (k in el && typeof v !== 'string' && k !== 'list') el[k] = v;
        else el.setAttribute(k, v === true ? '' : v);
      }
    }
    appendKids(el, children);
    return el;
  }
  function appendKids(el, kids) {
    for (const c of kids.flat(Infinity)) {
      if (c === null || c === undefined || c === false) continue;
      el.appendChild(c instanceof Node ? c : document.createTextNode(String(c)));
    }
  }
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function fmtAuthors(a, n = 3) {
    if (!Array.isArray(a) || !a.length) return '';
    if (a.length <= n) return a.join(', ');
    return a.slice(0, n).join(', ') + ' et al.';
  }
  function fmtDate(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (isNaN(d)) return '';
    return d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }) + ' ' +
      d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
  }
  function truncate(s, n) { s = String(s || '').replace(/\s+/g, ' ').trim(); return s.length > n ? s.slice(0, n - 1) + '…' : s; }

  // ======================================================================
  // API
  // ======================================================================
  const NOT_THERE = 'research brain is not answering: it was closed, or it stopped. Open it again; anything you typed stays in this window';
  // what can make one thing after another fail, as it is said: it has one notice, however much fails (causeToast)
  const causes = new Set([NOT_THERE]);
  function errText(data, status) {
    // (the disk is full or gone, a folder can't be opened)
    if (data && (status === 503 || status === 507) && typeof data.detail === 'string' && data.detail.length > 40) causes.add(data.detail);
    if (data && data.detail !== undefined) {
      const d = data.detail;
      if (typeof d === 'string') return d;
      if (Array.isArray(d)) return d.map((x) => (x && x.msg ? `${(x.loc || []).slice(1).join('.') || 'request'}: ${x.msg}` : JSON.stringify(x))).join('\n');
      return JSON.stringify(d);
    }
    return `Request failed (HTTP ${status})`;
  }
  async function api(method, path, body, more = {}) {
    const opt = { ...more, method, headers: {} };
    if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    let res;
    try { res = await fetch(path, opt); }
    catch (e) {
      if (e.name === 'AbortError') throw e;  // you pressed Stop (static/slow.js)
      if (S.online && path !== '/api/status') loadStatus();  // the dot says so at once
      throw new Error(NOT_THERE);
    }
    let data = null;
    const txt = await res.text();
    if (txt) { try { data = JSON.parse(txt); } catch { data = { detail: txt.slice(0, 400) }; } }
    if (!res.ok) { const err = new Error(errText(data, res.status)); err.status = res.status; err.data = data; throw err; }
    return data;
  }
  /**
   * The list of AIs (GET /api/agents), asked for once and shared: the server starts each AI's program to see
   * whether it is there and signed in, which takes seconds, and the browser has six connections to the app.
   * Three parts of the page wanted the list as it opened and each held a connection until it came, so in the
   * Mac window the first clicks after a start waited in a queue behind them. With no argument a request
   * already under way is shared; `true` asks anew (after a change); 'probe' has the server look again.
   */
  let agentsAsk = null;
  function agentsInfo(again) {
    if (agentsAsk && !again) return agentsAsk;
    const p = api('GET', '/api/agents' + (again === 'probe' ? '?fresh=true' : ''));
    const done = () => { if (agentsAsk === p) agentsAsk = null; };
    p.then(done, done);
    agentsAsk = p;
    return p;
  }
  window.__rbAgents = agentsInfo;   // here, not on window.__rb: that appears only once the library is drawn
  /**
   * POST to a text/event-stream endpoint (the /stream twins of critique and chat) and read it with
   * fetch + ReadableStream. Calls onDelta(fullTextSoFar) as text arrives; resolves with the `done`
   * JSON (same shape as the plain endpoint). Errors carry .claude = true when Claude itself failed
   * (an `error` event or an HTTP 4xx): those must not be retried. Anything else (the stream API
   * missing, the connection dropping before `done`) is a transport failure, and the caller falls back
   * to the plain endpoint.
   */
  /** A request the chat's Stop can end (app/cancel.py): it is named (X-RB-Stream), and when `signal` aborts, the
   *  server is told to stop it (the agent process killed, a live session interrupted, no later rounds), not only
   *  the page's reading of it. The dropped connection tells the server too; this is the sure way. */
  function stoppable(opt, signal) {
    const id = (crypto && crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2)).slice(0, 64);
    opt.headers = { ...(opt.headers || {}), 'X-RB-Stream': id };
    const stop = () => {
      fetch('/api/stream/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }), keepalive: true })
        .catch(() => { /* the server is gone: nothing left to stop */ });
    };
    if (signal.aborted) stop(); else signal.addEventListener('abort', stop, { once: true });
    return id;
  }
  async function apiStream(path, body, onDelta, signal) {
    if (!window.ReadableStream || !window.TextDecoder) throw new Error('streaming not supported');
    const opt = { method: 'POST', headers: { Accept: 'text/event-stream' }, ...(signal ? { signal } : {}) };
    if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    if (signal) stoppable(opt, signal);  // Stop ends the answer on the server too (app/cancel.py)
    const res = await fetch(path, opt);
    if (!res.ok) {
      let data = null;
      const txt = await res.text().catch(() => '');
      try { data = JSON.parse(txt); } catch { data = { detail: txt.slice(0, 400) }; }
      const err = new Error(errText(data, res.status));
      err.status = res.status;
      err.data = data;
      // a real 4xx answer (e.g. "write your summary first") is final; 404/405 with no detail means an
      // older server without the /stream route, so the caller falls back to the plain endpoint
      if (res.status >= 400 && res.status < 500 && !((res.status === 404 || res.status === 405) && /^(Not Found|Method Not Allowed)$/.test(err.message))) err.claude = true;
      throw err;
    }
    if (!res.body || !/event-stream/.test(res.headers.get('content-type') || '')) throw new Error('not a stream');
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = '', text = '', done = null;
    const handle = (frame) => {
      let ev = 'message';
      const data = [];
      for (const line of frame.split('\n')) {
        if (line.startsWith('event:')) ev = line.slice(6).trim();
        else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''));
      }
      if (!data.length) return;
      let d;
      try { d = JSON.parse(data.join('\n')); } catch { return; }
      if (ev === 'delta' && d.text) { text += d.text; onDelta(text); }
      else if (ev === 'meta') window.dispatchEvent(new CustomEvent('rb:stream-meta', { detail: d }));  // app/chat_session.py
      else if (ev === 'conversation') window.dispatchEvent(new CustomEvent('rb:conversation', { detail: d }));  // app/compaction.py
      else if (ev === 'status') window.dispatchEvent(new CustomEvent('rb:stream-status', { detail: d }));  // a local model loading or reading
      else if (ev === 'level' || ev === 'step') window.dispatchEvent(new CustomEvent(`rb:stream-${ev}`, { detail: d }));  // how much a make read (static/makelevel.js)
      else if (ev === 'done') done = d;
      else if (ev === 'error') { const e = new Error(d.detail || `${AI()} failed`); e.claude = true; throw e; }
    };
    for (;;) {
      const { value, done: end } = await reader.read();
      if (value) buf += dec.decode(value, { stream: true });
      buf = buf.replace(/\r\n?/g, '\n');
      let i;
      while ((i = buf.indexOf('\n\n')) !== -1) { const frame = buf.slice(0, i); buf = buf.slice(i + 2); handle(frame); }
      if (end) break;
    }
    if (buf.trim()) handle(buf);
    if (!done) throw new Error('The stream ended early');
    wroteHere(done);
    return done;
  }
  /** An answer has just been written here: its blocks may be fixed by the AI without a click (static/blocks.js). */
  const wroteHere = (r) => { if (window.RBBlocks) window.RBBlocks.wrote((r && (r.answer || r.text)) || ''); };
  // ---------- citations that point at the sentence ----------
  /** A citation like "[[paper]] p. 6" in a finished answer gets the sentence on that page that best supports
   *  the claim it ends (POST /api/locate: local text matching, no AI). Clicking it opens the PDF at that
   *  sentence and highlights it for a moment. If the best match is clearly on the next or previous page, the
   *  citation is corrected to that page. Watches the page, so every answer, explanation and critique gets it. */
  const pinCache = new Map();
  let pinQueue = [], pinTimer = 0;
  function claimFor(a) {
    const block = a.closest('p, li, td, blockquote, .msg-body, .md') || a.parentNode;
    const r = document.createRange();
    r.setStart(block, 0); r.setEndBefore(a);
    const before = r.toString().replace(/\s+/g, ' ');
    let claim = before.split(/(?<=[.!?])\s+(?=[A-Z0-9(])/).pop().trim();
    if (claim.length < 30) { // the citation opens its sentence: use what follows instead
      const r2 = document.createRange(); r2.setStartAfter(a); r2.setEnd(block, block.childNodes.length);
      claim = (claim + ' ' + r2.toString().replace(/\s+/g, ' ').split(/(?<=[.!?])\s/)[0]).trim();
    }
    return claim.slice(-600);
  }
  function applyPin(a, res) {
    a.dataset.pinned = '1';
    if (!res || !res.quote) return;
    const m = /^\/viewer\/([^#]+)#page=(\d+)/.exec(a.getAttribute('href') || '');
    if (!m) return;
    const rough = res.precision === 'rough';
    a.setAttribute('href', `/viewer/${encodeURIComponent(res.pdf)}#page=${res.page}&hl=${encodeURIComponent(res.quote)}${rough ? '&near=1' : ''}`);
    if (rough) a.classList.add('cite-rough');
    const pg = a.querySelector('.cite-page');
    if (res.moved && pg) {
      pg.textContent = `p. ${res.page}`;
      a.classList.add('cite-moved');
    }
    const head = (a.getAttribute('title') || '').split('\n')[0].replace(/, page \d+/, `, page ${res.page}`);
    a.setAttribute('title', rough
      ? `${head}\n\nRoughly from the part of the page beginning “${truncate(res.quote, 120)}”\n\nNo single sentence says it, so clicking marks that stretch of the page.`
      : `${head}\n\n“${truncate(res.quote, 220)}”${res.moved ? `\n\nThe answer said p. ${m[2]}; this passage is on p. ${res.page}.` : ''}\n\nClick to open the PDF with this passage highlighted.`);
  }
  function pinCitations(root) {
    const els = (root || document).querySelectorAll('.md a.cite[href^="/viewer/"]:not([data-pinned])');
    for (const a of els) {
      if (a.closest('.chat-live, .rs-live, .crit-live')) continue; // still streaming
      const m = /^\/viewer\/([^#]+)#page=(\d+)$/.exec(a.getAttribute('href') || '');
      if (!m) { a.dataset.pinned = '1'; continue; }
      const item = { id: decodeURIComponent(m[1]), page: +m[2], claim: claimFor(a) };
      const key = `${item.id}|${item.page}|${item.claim}`;
      a.dataset.pinned = 'wait';
      if (pinCache.has(key)) { const v = pinCache.get(key); if (v instanceof Promise) v.then((r) => applyPin(a, r)); else applyPin(a, v); continue; }
      pinQueue.push({ a, item, key });
    }
    if (pinQueue.length && !pinTimer) pinTimer = setTimeout(flushPins, 60);
  }
  async function flushPins() {
    pinTimer = 0;
    const batch = pinQueue.splice(0, 60);
    const keys = [...new Map(batch.map((b) => [b.key, b.item])).entries()];
    let done;
    const p = new Promise((res) => { done = res; });
    keys.forEach(([k]) => pinCache.set(k, p.then((m) => m.get(k))));
    let byKey = new Map();
    try {
      const r = await api('POST', '/api/locate', { items: keys.map(([, it]) => it) });
      keys.forEach(([k], i) => byKey.set(k, (r.items || [])[i] || null));
    } catch { /* offline or old server: the citations still open the page */ }
    done(byKey);
    for (const [k] of keys) pinCache.set(k, byKey.get(k) || null);
    for (const b of batch) applyPin(b.a, byKey.get(b.key));
    if (pinQueue.length) pinTimer = setTimeout(flushPins, 0);
  }
  let scanTimer = 0;
  new MutationObserver(() => { if (!scanTimer) scanTimer = setTimeout(() => { scanTimer = 0; pinCitations(); }, 120); })
    .observe(document.body, { childList: true, subtree: true });

  /** An answer without its <remember>…</remember> tag (the server saves it to Memory and strips it; this hides
   *  it while the answer is still being written). */
  const noMemoryTag = (t) => String(t || '').replace(/\s*<remember>[\s\S]*?<\/remember>\s*/gi, '\n\n')
    .replace(/\s*<remember>[\s\S]*$/i, '').replace(/\s*<(r(e(m(e(m(b(e(r)?)?)?)?)?)?)?)?$/i, '');
  // a ```rb-regions block (region changes the chat proposes) is shown as a card with Apply (static/regionedit.js), not
  // as text; while it's still being written, nothing of it shows
  const noRegionBlock = (t) => String(t || '').replace(/\s*```rb-regions[^\n]*\n[\s\S]*?```\s*/gi, '\n\n').replace(/\s*```rb-regions[\s\S]*$/i, '');

  // ---------- diagrams and figures in answers ----------
  // ```mermaid and ```svg blocks in finished answers and AI summaries are drawn by static/visuals.js (shared
  // with the PDF viewer); while an answer is still being written they show as a placeholder (drawLater).
  const VISUAL_IN = '.msg-body:not(.chat-live), .ai-sum-body';
  /** Make comparison tables in chat sortable by column (scientific-number aware) and add a quiet Copy CSV button. */
  function enhanceTables(root) {
    if (!root) return;
    const numOf = (s) => {
      const m = String(s || '').trim().match(/^[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?/);
      return m ? parseFloat(m[0]) : NaN;
    };
    const csvCell = (s) => {
      const t = String(s || '').replace(/\s+/g, ' ').trim();
      return /[",\n]/.test(t) ? '"' + t.replace(/"/g, '""') + '"' : t;
    };
    for (const wrap of root.querySelectorAll('.md-table')) {
      if (wrap.dataset.enhanced || wrap.closest('.md-visual')) continue;
      const table = wrap.querySelector('table');
      const tbody = table && table.tBodies && table.tBodies[0];
      const ths = table ? Array.from(table.querySelectorAll('thead th')) : [];
      if (!tbody || tbody.rows.length < 2 || !ths.length) continue;
      wrap.dataset.enhanced = '1';
      ths.forEach((th, col) => {
        th.classList.add('tbl-sort');
        th.setAttribute('tabindex', '0');
        th.setAttribute('aria-sort', 'none');
        th.title = 'Click to sort by this column';
        const doSort = () => {
          const asc = th.getAttribute('aria-sort') !== 'ascending';
          ths.forEach((x) => x.setAttribute('aria-sort', x === th ? (asc ? 'ascending' : 'descending') : 'none'));
          const rows = Array.from(tbody.rows);
          rows.sort((a, b) => {
            const ta = (a.cells[col] && a.cells[col].innerText || '').trim();
            const tb = (b.cells[col] && b.cells[col].innerText || '').trim();
            const na = numOf(ta), nb = numOf(tb);
            const d = (!Number.isNaN(na) && !Number.isNaN(nb)) ? (na - nb) : ta.localeCompare(tb, undefined, { numeric: true, sensitivity: 'base' });
            return asc ? d : -d;
          });
          tbody.append(...rows);
        };
        th.addEventListener('click', doSort);
        th.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); doSort(); } });
      });
      const csvBtn = h('button', { type: 'button', class: 'tbl-csv', text: 'CSV', title: 'Copy this table as CSV',
        onclick: () => {
          const all = Array.from(table.querySelectorAll('tr')).map((r) => Array.from(r.cells).map((c) => csvCell(c.innerText)).join(',')).join('\n');
          copyText(all).then((ok) => {
            csvBtn.textContent = ok ? 'Copied' : 'CSV';
            if (ok) setTimeout(() => { csvBtn.textContent = 'CSV'; }, 1500);
          });
        } });
      wrap.append(csvBtn);
    }
  }
  /** A citation in an answer is a small raised number right at the end of what it cites (1, 2, 3... by source), and
   *  nothing else: the space the answer wrote before it is not shown, and two in a row are told apart by a comma.
   *  The title, page and quote stay in the tooltip and the DOM (static/citecheck.js reads them). */
  function numberCitations(root, msg) {
    const body = root && root.querySelector('.msg-body');
    if (!body) return;
    const map = new Map();
    let next = 1;
    for (const s of (msg && msg.sources) || []) {
      if (s && s.id && !map.has(s.id)) map.set(s.id, next++);
    }
    const idOf = (c) => {
      if (c.dataset.open) return c.dataset.open;
      if (c.dataset.cid) return c.dataset.cid;
      const href = c.getAttribute('href') || '';
      const m = href.match(/^\/viewer\/([^#?]+)/);
      if (m) return decodeURIComponent(m[1]);
      return (c.getAttribute('title') || c.textContent || '').trim();
    };
    const isCite = (n) => !!n && n.nodeType === 1 && n.classList.contains('cite');
    for (const c of body.querySelectorAll('.cite')) {
      const k = idOf(c);
      if (!map.has(k)) map.set(k, next++);
      c.dataset.fn = String(map.get(k));
      // a citation with no page carries its paper's title as bare text: kept, inside an element, so it is not shown
      for (const w of Array.from(c.childNodes)) if (w.nodeType === 3) { const sp = h('span', { class: 'cite-t' }); w.replaceWith(sp); sp.append(w); }
      // the space before it is hidden, not removed: the answer's text stays as written (read aloud, found, copied)
      // its brackets and further pages (.cite-wrap, not shown) are looked past: what counts is the text before them
      const back = (n) => { while (n && n.nodeType === 1 && n.classList.contains('cite-wrap')) n = n.previousSibling; return n; };
      const prev = back(c.previousSibling);
      if (prev && prev.nodeType === 1 && prev.classList.contains('cite-gap')) continue;
      let t = prev;
      while (t && t.nodeType === 1 && t.classList.contains('rb-new') && !isCite(t)) t = t.lastChild;  // a live answer's new words
      if (t && t.nodeType !== 3) t = null;
      const between = !!t && /^[\s,;]*$/.test(t.data) && isCite(back(prev.previousSibling));
      if (isCite(prev) || between) c.classList.add('cite-next');
      const at = !t || !t.data ? -1 : between ? 0 : t.data.search(/\s+$/);
      if (at < 0) continue;
      const tail = at ? t.splitText(at) : t, gap = h('span', { class: 'cite-gap' });
      tail.replaceWith(gap);
      gap.append(tail);
    }
    for (const b of root.querySelectorAll('.sources .src[data-sid]')) {
      const n = map.get(b.dataset.sid);
      if (n && !b.querySelector('.src-num')) b.prepend(h('span', { class: 'src-num', text: String(n) }));
    }
  }
  function drawVisuals(root) { if (window.RBVisuals) window.RBVisuals.draw(root, VISUAL_IN); enhanceTables(root); }
  function drawLater(root) { if (window.RBVisuals) window.RBVisuals.pending(root); }

  // ---------- wide equations and tables fit the chat's width ----------
  // A display equation or table wider than the chat is scaled down to fit (equations to 55%, tables to 75% of
  // their size) and only scrolls past that, so nothing looks cut off at the edge (macOS hides the scrollbar).
  // Measured again whenever the chat is resized.
  // Each one's natural width is measured once (at full size) and kept, and all the widths are read before any
  // size is set: resetting and measuring each in turn laid the whole log out once per equation and table, on
  // every frame of a window or chat resize (seconds of work with a long chat).
  function fitWide(root) {
    const items = [];
    for (const el of root.querySelectorAll('.msg-body .katex-display, .msg-body .md-table')) {
      const isTable = el.classList.contains('md-table');
      const inner = isTable ? el.querySelector('table') : el.querySelector('.katex');
      if (inner) items.push({ el, inner, min: isTable ? 0.75 : 0.55 });
    }
    // natural widths not known yet: back to full size, then measured together (one layout)
    const fresh = items.filter((it) => it.inner.__natW === undefined);
    for (const it of fresh) if (it.inner.style.fontSize) it.inner.style.fontSize = '';
    for (const it of fresh) it.inner.__natW = it.inner.scrollWidth;
    const avail = items.map((it) => it.el.clientWidth);
    items.forEach((it, i) => {
      const a = avail[i], need = it.inner.__natW;
      if (!(a > 0)) return;
      const fs = need > a + 1 ? `${Math.max(it.min, (a - 2) / need) * 100}%` : '';
      if (it.inner.style.fontSize !== fs) it.inner.style.fontSize = fs;
    });
  }
  // the fonts arriving change natural widths: measured again
  if (document.fonts && document.fonts.addEventListener) {
    document.fonts.addEventListener('loadingdone', () => {
      const log = document.getElementById('chat-log');
      if (!log) return;
      for (const x of log.querySelectorAll('.katex-display .katex, .md-table table')) delete x.__natW;
      fitWide(log);
    });
  }

  // ---------- papers named in an answer open in the library ----------
  // An answer that names one of your papers in plain text (its title, or "Bray 2002", "Bray et al. (2002)") gets
  // that mention linked to the paper, like a citation. Only exact titles, and author + year where exactly one
  // paper of yours matches, so a mention is never linked to the wrong paper.
  let mentionIdx = null, mentionSig = '';
  const normT = (t) => String(t || '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  function mentionIndex() {
    const papers = [...S.nodes.values()].filter((n) => n.type === 'paper' && n.title);
    const sig = papers.length + ':' + (papers[0] ? papers[0].id : '');
    if (mentionIdx && sig === mentionSig) return mentionIdx;
    const titles = [], ay = new Map();
    for (const n of papers) {
      const t = normT(n.title);
      if (t.length >= 18 && t.split(' ').length >= 3) titles.push([t, n]);
      const first = (n.authors || [])[0];
      if (first && n.year) {
        const sur = normT(String(first).split(/[ ,]+/).filter(Boolean).pop() || '');
        if (sur.length >= 2) { const k = sur + ' ' + n.year; ay.set(k, ay.has(k) ? null : n); }
      }
    }
    titles.sort((a, b) => b[0].length - a[0].length);
    mentionIdx = { titles, ay }; mentionSig = sig;
    return mentionIdx;
  }
  function linkMentions(root) {
    const idx = mentionIndex();
    if (!idx.titles.length && !idx.ay.size) return;
    const AY = /\b([A-Z][\p{L}'’-]+)(?:\s+et\s+al\.?|\s+(?:and|&)\s+[A-Z][\p{L}'’-]+)?,?\s*\(?((?:19|20)\d{2})\)?/gu;
    for (const body of root.querySelectorAll('.msg.assistant .msg-body:not(.chat-live)')) {
      if (body.dataset.mentions) continue;
      body.dataset.mentions = '1';
      const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT, { acceptNode: (t) =>
        t.parentElement.closest('a, code, pre, .cite, .katex, .md-visual, button, .paper-mention') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
      const texts = []; while (walker.nextNode()) texts.push(walker.currentNode);
      for (const tn of texts) {
        const s = tn.nodeValue;
        if (!s || s.length < 6) continue;
        const hits = [];  // [start, end, node]
        const low = s.toLowerCase();
        for (const [t, n] of idx.titles) {
          // a title: matched on its words, so punctuation and case don't matter
          const re = new RegExp(t.split(' ').map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('[^\\p{L}\\p{N}]+'), 'iu');
          const m = re.exec(s);
          if (m && !hits.some((x) => m.index < x[1] && m.index + m[0].length > x[0])) hits.push([m.index, m.index + m[0].length, n]);
          if (low.length < t.length) continue;
        }
        AY.lastIndex = 0;
        let m;
        while ((m = AY.exec(s))) {
          const n = idx.ay.get(normT(m[1]) + ' ' + m[2]);
          if (n && !hits.some((x) => m.index < x[1] && m.index + m[0].length > x[0])) hits.push([m.index, m.index + m[0].length, n]);
        }
        if (!hits.length) continue;
        hits.sort((a, b) => a[0] - b[0]);
        const frag = document.createDocumentFragment();
        let at = 0;
        for (const [a, b, n] of hits) {
          if (a > at) frag.appendChild(document.createTextNode(s.slice(at, a)));
          frag.appendChild(h('span', { class: 'paper-mention', role: 'button', tabindex: '0', 'data-open': n.id, title: `${n.title}${n.year ? ` (${n.year})` : ''}: open it in your library`, text: s.slice(a, b) }));
          at = b;
        }
        if (at < s.length) frag.appendChild(document.createTextNode(s.slice(at)));
        tn.replaceWith(frag);
      }
    }
  }

  /** Markdown for a half-written answer: hold back an unclosed trailing $…$, $$…$$, \(…\) or \[…\] so
   *  KaTeX only ever sees balanced math (the open segment shows as plain text until it closes). */
  function partialMD(src) { return renderMD(heldMD(src)); }
  /** The Markdown partialMD draws: the answer so far without its unfinished end (also what is kept of an answer
   *  you stopped: what was on screen, not a table's bare header line or half an equation as raw text). */
  function heldMD(src) {
    const s = String(src || '');
    let i = 0, open = -1, openLen = 0;
    while (i < s.length) {
      const ch = s[i];
      if (ch === '\\') {
        const nx = s[i + 1];
        if (open === -1 && (nx === '(' || nx === '[')) { open = i; openLen = nx === '(' ? -1 : -2; }
        else if ((openLen === -1 && nx === ')') || (openLen === -2 && nx === ']')) open = -1;
        i += 2; continue;
      }
      if (openLen < 0 && open !== -1) { i++; continue; } // $ inside \(…\) / \[…\] is TeX, not a delimiter
      if (ch === '`') { // skip code spans/fences: $ inside code isn't math
        const m = /^`+/.exec(s.slice(i))[0];
        const close = s.indexOf(m, i + m.length);
        if (close === -1) break;
        i = close + m.length; continue;
      }
      if (ch === '$') {
        const dbl = s[i + 1] === '$';
        if (open === -1) { open = i; openLen = dbl ? 2 : 1; i += openLen; continue; }
        if (openLen === 2) { if (dbl) { open = -1; i += 2; } else i += 1; continue; } // lone $ inside $$…$$
        open = -1; i += 1; continue; // closes inline $…$
      }
      if (ch === '\n' && open !== -1 && openLen === 1 && s[i + 1] === '\n') open = -1; // inline math can't span paragraphs
      i++;
    }
    // unfinished math is held back until it closes (shown as raw TeX it wrapped over lines, then collapsed into
    // the typeset equation: the answer jumped), and so is the rest of the markdown that changes shape once
    // complete (holdTail)
    return holdTail(open === -1 ? s : s.slice(0, open));
  }
  /** The end of a streaming answer without what would draw differently a moment later: a last line that is
   *  only a marker ("-", "1.", "#", "---" turns the paragraph above into a heading for a moment), a table
   *  before its |---| line and its unfinished last row, and an unpaired ** or ` (shown as stars, then bold). */
  function holdTail(s) {
    const lines = s.split('\n');
    // inside an unclosed code fence everything is code already: nothing changes shape
    if ((s.match(/^\s*(```|~~~)/gm) || []).length % 2) return s;
    const last = lines[lines.length - 1];
    // a last line that is only a marker, or a list item with nothing but emphasis marks yet ("1. **" drew a list
    // item holding a nested bullet, then no list at all): held back whole. The line before it is then finished.
    let popped = false;
    if (/^\s*([-=*_+]+|\d+[.)]?|#{1,6}|>|\|)\s*$/.test(last) || /^\s*(?:[-*+]|\d+[.)])\s+[*_`~]*\s*$/.test(last)) { lines.pop(); popped = true; }
    // a table at the end: shown once its header and a finished |---| line are there, then whole rows only (a row
    // is finished when its line is: "| a | b |" may still become "| a | b | c |"). After a held-back line (the next
    // row's first "|"), the table's last line is finished: counted as unfinished, the table vanished for a moment.
    const open = !popped && lines[lines.length - 1] !== '';  // the last line is still being written
    let end = open || popped ? lines.length : lines.length - 1, start = end;  // not open: the last line is the blank one
    while (start > 0 && /^\s*\|/.test(lines[start - 1])) start--;
    if (start < end) {
      const done = end - start - (open ? 1 : 0);  // finished table lines
      if (done < 2 || !/^\s*\|?\s*:?-{2,}/.test(lines[start + 1])) lines.length = start;
      // the row being written fills in cell by cell (the cells it has not reached yet are empty): held back whole,
      // a table of long rows stood still for seconds and then grew by a row at once
      else if (open && !/^\s*\|[^|]*[^|\s]/.test(lines[lines.length - 1])) lines.pop();
    }
    let out = lines.join('\n');
    // a [[link]] still being written: its name is not shown as text first (a citation's long id ran across the
    // line, then shrank into the paper's title)
    const lk = out.lastIndexOf('[[');
    if (lk >= 0 && out.indexOf(']]', lk) < 0 && out.indexOf('\n', lk) < 0) out = out.slice(0, lk).replace(/[ \t]+$/, '');
    else if (out.endsWith('[') && !out.endsWith('[[')) out = out.slice(0, -1);
    const para = out.slice(out.lastIndexOf('\n\n') + 1);
    const cut = (mark) => { const i = out.lastIndexOf(mark); if (i >= 0) out = out.slice(0, i) + out.slice(i + mark.length); };
    if ((para.match(/\*\*/g) || []).length % 2) cut('**');
    if ((para.replace(/``+/g, '').match(/`/g) || []).length % 2) cut('`');
    return out;
  }
  /** Re-render a streaming answer at most every ~80 ms. Returns {push(text), flush(), drain(), cancel()}.
   *  With {reveal: true} the text is shown at a steady pace, a few characters a frame, speeding up when it falls
   *  behind (agents send text in uneven bursts: shown as they came, the answer lurched a few lines at a time);
   *  drain() lets it finish revealing (quickly) and resolves when everything is shown. */
  function streamRenderer(paint, opts = {}) {
    let last = 0, t = null, latest = '';
    if (!opts.reveal || !window.requestAnimationFrame) {
      const run = () => { t = null; last = performance.now(); paint(latest); };
      return {
        push(text) {
          latest = text;
          if (t) return;
          const wait = Math.max(0, 80 - (performance.now() - last));
          t = setTimeout(run, wait);
        },
        flush() { if (t) { clearTimeout(t); run(); } },
        drain() { this.flush(); return Promise.resolve(); },
        cancel() { if (t) clearTimeout(t); t = null; },
      };
    }
    let shown = 0, raf = 0, prev = 0, hurry = false, done = null, painted = -1;
    const frame = (now) => {
      raf = 0;
      if (prev) liveFrame(now - prev);
      const dt = Math.min(64, prev ? now - prev : 16); prev = now;
      const behind = latest.length - shown;
      if (behind > 0) {
        // about 45 characters a second at least, and the backlog gone within ~0.4 s (0.12 s when finishing)
        const rate = Math.max(0.045 * dt, behind * dt / (hurry ? 120 : 400));
        shown = Math.min(latest.length, shown + Math.max(1, Math.round(rate)));
        // never stop inside a word: words appear whole
        const sp = latest.slice(shown).search(/[\s]/);
        if (shown < latest.length && sp > 0 && sp < 24) shown += sp;
        // a [[link]] that has arrived whole is shown at once: while its name is being revealed nothing new is on
        // screen (holdTail), which read as a pause before every citation
        const lk = latest.lastIndexOf('[[', shown - 1), end = lk < 0 ? -1 : latest.indexOf(']]', lk);
        if (end >= shown - 1 && end - lk < 200) shown = Math.min(latest.length, end + 2);
      }
      if (shown !== painted && now - last >= 30) { last = now; painted = shown; paint(latest.slice(0, shown)); }
      if (shown < latest.length || painted !== shown) raf = requestAnimationFrame(frame);
      else if (done) { const d = done; done = null; d(); }
    };
    const kick = () => { if (!raf) { prev = 0; raf = requestAnimationFrame(frame); } };
    return {
      push(text) { if (text.length < shown) shown = 0; latest = text; kick(); },
      flush() { if (raf) cancelAnimationFrame(raf); raf = 0; shown = painted = latest.length; paint(latest); if (done) { const d = done; done = null; d(); } },
      drain() {
        if (shown >= latest.length && painted === shown) return Promise.resolve();
        hurry = true;
        // a backstop if frames stop (a hidden window): shows the rest at once, but only while this answer is
        // still being revealed (left running, it once painted a finished answer into the next one's bubble)
        return new Promise((r) => {
          const backstop = setTimeout(() => { if (done) this.flush(); }, 1500);
          done = () => { clearTimeout(backstop); r(); };
          kick();
        });
      },
      cancel() { if (raf) cancelAnimationFrame(raf); raf = 0; shown = painted = 0; latest = ''; if (done) { const d = done; done = null; d(); } },
    };
  }
  /** multipart upload with progress (XHR) */
  function upload(path, file, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', path);
      for (const [k, v] of Object.entries(Drafts.says('POST', path))) xhr.setRequestHeader(k, v);
      xhr.upload.onprogress = (e) => { if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total); };
      xhr.upload.onload = () => onProgress && onProgress(1);
      xhr.onload = () => {
        let data = null;
        try { data = JSON.parse(xhr.responseText); } catch { data = { detail: (xhr.responseText || '').slice(0, 400) }; }
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else reject(new Error(errText(data, xhr.status)));
      };
      xhr.onerror = () => reject(new Error(NOT_THERE));
      const fd = new FormData();
      fd.append('file', file, file.name);
      xhr.send(fd);
    });
  }

  // ======================================================================
  // Toasts, tasks, modal
  // ======================================================================
  function toast(msg, kind = 'info', opts = {}) {
    // research brain is stopping to update (static/updates.js covers the page): what fails meanwhile isn't news
    if (kind === 'error' && window.__rbUpdating) return null;
    const cause = kind === 'error' && !opts.cause ? [...causes].find((c) => String(msg).includes(c)) : '';
    if (cause) return causeToast(cause, String(msg).replace(cause, ''), opts.ms);
    const box = $('#toasts');
    const el = h('div', { class: `toast ${kind}`, role: kind === 'error' ? 'alert' : 'status' },
      h('span', { class: 't-msg', text: msg }),
      opts.action ? h('button', { class: 'btn btn-sm', text: opts.action.label, onclick: (e) => { e.stopPropagation(); if (!opts.action.stays) kill(); opts.action.fn(e.currentTarget); } }) : null,
      opts.also ? h('button', { class: 'btn btn-text btn-sm', text: opts.also.label, onclick: (e) => { e.stopPropagation(); opts.also.fn(); kill(); } }) : null);
    const kill = () => { if (shownCauses.get(opts.cause) === el) shownCauses.delete(opts.cause); el.style.opacity = '0'; el.style.transition = 'opacity .2s'; setTimeout(() => el.remove(), 200); };
    el.addEventListener('click', kill);
    box.appendChild(el);
    for (const old of $$('.toast:not(.notice)', box).slice(0, -5)) old.remove();
    // long enough to read: a floor per kind, more for a longer message (about 15 characters a second), and the clock
    // stops while the pointer rests on it or the window is in the background
    const life = Math.min(30000, Math.max(opts.ms || (kind === 'error' ? 10000 : 6000), 3000 + 70 * String(msg || '').length));
    let timer = 0;
    const arm = () => { clearTimeout(timer); timer = setTimeout(() => (document.hidden ? arm() : kill()), life); };
    el.addEventListener('mouseenter', () => clearTimeout(timer));
    el.addEventListener('mouseleave', arm);
    arm();
    el.__gone = kill; el.__arm = arm;
    return el;
  }
  const shownCauses = new Map();  // cause -> its notice
  /** One notice for each cause of errors: what fails meanwhile is added to it, and Try again is on it. */
  function causeToast(cause, what, ms) {
    const was = shownCauses.get(cause), on = was && was.isConnected ? was : null;
    what = what.trim().replace(/[\s.]+$/, '');
    const failed = [...(on ? on.__failed.filter((x) => x !== what) : []), ...(what ? [what] : [])].slice(-3);
    const text = [...failed, cause].join('. ');
    // what the button saves again: the note and the conversation. When more failed it says so
    const note = S.saveErr === cause && !S.gone, chat = chatLeft && chatSaveErr === cause;
    const again = cause === NOT_THERE ? askAgainThere : note || chat ? saveAgain : null;
    const all = cause === NOT_THERE || failed.every((x) => (note && x === NOTE_UNSAVED) || (chat && x === CHAT_UNSAVED));
    const label = 'Try again' + (all ? '' : ` to save ${[note && 'the note', chat && 'the conversation'].filter(Boolean).join(' and ')}`);
    const btn = on && $('button', on);
    if (on && !again === !btn) { on.__failed = failed; $('.t-msg', on).textContent = text; if (btn && !btn.disabled) btn.textContent = label; on.__arm(); return on; }
    if (on) on.remove();
    const el = toast(text, 'error', { ms, cause, action: again && { label, stays: true, fn: again } });
    el.__failed = failed;
    shownCauses.set(cause, el);
    return el;
  }
  const NOTE_UNSAVED = 'Save failed', CHAT_UNSAVED = 'This conversation could not be saved. It stays here until you close the window';
  /** It is saved by now, or given up: it is named no longer, and a notice that named nothing else goes. */
  function unsay(...what) {
    for (const [cause, el] of [...shownCauses]) {
      const left = (el.__failed || []).filter((x) => !what.includes(x));
      if (!el.isConnected || left.length === (el.__failed || []).length) continue;
      if (!left.length) { el.__gone(); continue; }
      el.__failed = left;
      causeToast(cause, '');
    }
  }
  /** Try again when research brain was gone: once it is there, loadStatus loads and saves what it could not. */
  async function askAgainThere(btn) {
    btn.disabled = true; btn.textContent = 'Trying';
    await loadStatus();
    if (S.online) { toast('research brain is there again.', 'ok'); return; }
    btn.disabled = false; btn.textContent = 'Try again';
    const el = shownCauses.get(NOT_THERE);
    if (el) el.__arm();
  }
  /** Try again when something could not be saved: the note that is open, and the conversation. */
  function saveAgain(btn) {
    btn.closest('.toast').remove();  // (it is said again if it fails again)
    if (S.saveErr && !S.gone) doSave();
    chatSaveErr = '';
    if (chatLeft) chatLeft();
  }
  /** What you have to know of your library (loadStatus): one card with one message at a time, which stays until you close
   *  it, the newest first. It counts as told once it is the one that shows. */
  const notices = [];
  function addNotice(n) {
    if (notices.some((x) => x.id === n.id || x.text === n.text)) return;
    notices.unshift(n);
  }
  function showNotice() {
    const n = notices[0], left = notices.length;
    let el = $('#notice');
    if (!n) { if (el) el.remove(); return; }
    if (!el) { el = h('div', { class: 'toast notice', id: 'notice', role: 'status' }); $('#toasts').appendChild(el); }
    const more = left > 1 ? `, ${left - 1} more after this` : '';
    if (el.dataset.id === n.id) { $('.n-more', el).textContent = more; $('.n-next', el).textContent = more ? 'Next' : 'Close'; return; }
    el.dataset.id = n.id;
    LS.set('told', [...LS.get('told', []).filter((id) => id !== n.id), n.id].slice(-100));
    const next = () => { notices.shift(); showNotice(); };
    const text = h('div', { class: 't-msg', text: n.text });
    const all = h('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Show all of it', onclick: () => { el.classList.add('open'); all.hidden = true; } });
    el.classList.remove('open');
    el.replaceChildren(h('div', { class: 'n-head' }, 'About your library', h('span', { class: 'n-more', text: more })), text,
      h('div', { class: 'n-acts' }, all, h('div', { class: 'spacer' }),
        n.note ? h('button', { class: 'btn btn-sm', type: 'button', text: 'Open the note', onclick: () => { next(); openNote(n.note, { center: true }); } }) : null,
        h('button', { class: 'btn btn-sm n-next', type: 'button', text: more ? 'Next' : 'Close', onclick: next })));
    all.hidden = text.scrollHeight <= text.clientHeight + 1;
  }
  /** An AI request research brain held back because your plan is nearly used (you chose Stop, static/usagegate.js,
   *  or the limit is reached): not an error, the request simply wasn't sent. */
  const usageHeld = (e) => !!(e && e.status === 409 && e.data && e.data.code === 'usage_buffer');
  function usageNote(e) {
    const d = (e && e.data) || {};
    const at = d.resets_at ? new Date(d.resets_at * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : '';
    return d.reached ? `Not sent: your ${d.name || 'AI'} ${String(d.label || 'plan').toLowerCase()} limit is reached${at ? `. It resets at ${at}` : ''}.`
      : `Not sent, so the rest of your ${d.name || 'AI'} ${String(d.label || 'plan').toLowerCase()} is kept${at ? ` (it resets at ${at})` : ''}. Send again to go ahead.`;
  }
  const toastErr = (e, prefix) => (usageHeld(e) ? toast(usageNote(e), 'info', { ms: 8000 }) : e && e.name === 'AbortError' ? toast('Stopped.')
    : toast((prefix ? prefix + '. ' : '') + (e && e.message ? e.message : String(e)), 'error'));

  function task(name) {
    const prog = h('i', { style: { width: '0%' } });
    const state = h('span', { class: 't-state', text: 'Uploading' });
    const el = h('div', { class: 'task' }, h('span', { class: 'spin' }), h('span', { class: 't-name', text: name }), h('span', { class: 'prog' }, prog), state);
    $('#tasks').appendChild(el);
    return {
      progress(p) { prog.style.width = Math.round(p * 100) + '%'; state.textContent = p >= 1 ? 'Processing' : Math.round(p * 100) + '%'; },
      label(t) { state.textContent = t; },
      done() { el.remove(); },
    };
  }

  /** Resolves true (OK), false (Cancel) or 'alt' when altLabel gives a third choice. */
  function confirmDialog(title, text, okLabel = 'Delete', altLabel = '', opts = {}) {  // opts.danger false: a plain "yes" button; 'alt': the third choice is the one that loses something
    return new Promise((resolve) => {
      const m = $('#modal');
      $('#modal-title').textContent = title;
      $('#modal-text').textContent = text;
      const ok = $('#modal-ok'), cancel = $('#modal-cancel'), alt = $('#modal-alt');
      ok.textContent = okLabel; ok.className = opts.danger === false || opts.danger === 'alt' ? 'btn btn-primary' : 'btn btn-danger';
      alt.className = opts.danger === 'alt' ? 'btn btn-danger' : 'btn';
      alt.hidden = !altLabel; alt.textContent = altLabel || '';
      m.hidden = false;
      const prevFocus = document.activeElement;
      setTimeout(() => cancel.focus(), 0);
      const done = (v) => {
        m.hidden = true; ok.onclick = cancel.onclick = alt.onclick = m.onclick = null; m.onkeydown = null;
        alt.hidden = true;
        S.modalClose = null;
        if (prevFocus && prevFocus.focus) prevFocus.focus();
        resolve(v);
      };
      alt.onclick = () => done('alt');
      ok.onclick = () => done(true);
      cancel.onclick = () => done(false);
      m.onclick = (e) => { if (e.target === m) done(false); };
      S.modalClose = () => done(false);
    });
  }

  // elapsed-seconds ticker for long operations
  setInterval(() => {
    const now = Date.now();
    for (const el of $$('.elapsed[data-start]')) el.textContent = Math.floor((now - Number(el.dataset.start)) / 1000) + 's';
  }, 500);
  /** The chat's living ferrofluid hub mark while any AI reads, thinks or writes: spring-physics beads connected by
   *  tapered liquid threads, rotating continuously while arms breathe, sway, and transition arm-by-arm across 14 hub
   *  poses. State is persisted per variant so chat redraws during streaming never jump or reset the motion. */
  const THINK_HUBS = {"seed":{"nodes":[[12,12,2.5],[12.0,10.1,1.25],[13.65,11.05,1.25],[13.65,12.95,1.25],[12.0,13.9,1.25],[10.35,12.95,1.25],[10.35,11.05,1.25]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5],[0,6]]},"hub":{"nodes":[[12.8,12.2,2.75],[4.0,12.4,1.8],[8.6,7.8,1.7],[12.2,4.2,1.85],[18.4,7.4,1.7],[18.0,17.4,1.8],[10.6,18.8,1.75]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5],[0,6]]},"hub_turn":{"nodes":[[11.6,11.8,2.75],[6.67,4.76,1.8],[13.45,6.73,1.65],[19.52,9.68,1.85],[15.56,15.76,1.7],[10.14,20.07,1.8],[6.0,13.3,1.7]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5],[0,6]]},"hub_burst":{"nodes":[[12.0,12.0,2.7],[12.0,3.2,1.85],[16.68,9.3,1.6],[19.62,16.4,1.85],[12.0,17.4,1.6],[4.38,16.4,1.85],[7.32,9.3,1.6]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5],[0,6]]},"hub_five":{"nodes":[[12.4,12.0,2.8],[10.94,3.73,1.85],[17.84,9.46,1.7],[18.62,18.22,1.85],[9.5,17.02,1.7],[4.43,11.3,1.8],[12.4,12.0,1.0]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5]]},"hub_tri":{"nodes":[[12.0,12.0,2.75],[12.0,3.0,1.9],[16.16,9.6,1.55],[19.79,16.5,1.9],[12.0,16.8,1.55],[4.21,16.5,1.9],[7.84,9.6,1.55]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5],[0,6]]},"hub_reach":{"nodes":[[10.8,13.0,2.8],[17.23,5.34,1.9],[7.8,7.8,1.7],[5.42,13.47,1.65],[7.7,18.37,1.7],[13.6,17.85,1.65],[17.77,13.61,1.75]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5],[0,6]]},"hub_cross":{"nodes":[[12.0,12.0,2.75],[12.0,3.0,1.85],[21.0,12.0,1.85],[12.0,21.0,1.85],[3.0,12.0,1.85],[15.54,8.46,1.55],[8.46,15.54,1.55]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5],[0,6]]},"hub_mirror":{"nodes":[[11.2,12.2,2.75],[20.0,12.4,1.8],[15.4,7.8,1.7],[11.8,4.2,1.85],[5.6,7.4,1.7],[6.0,17.4,1.8],[13.4,18.8,1.75]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5],[0,6]]},"hub_asterisk":{"nodes":[[12,12,2.6],[12.0,4.0,2.05],[18.93,8.0,2.05],[18.93,16.0,2.05],[12.0,20.0,2.05],[5.07,16.0,2.05],[5.07,8.0,2.05]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5],[0,6]]},"hub_four":{"nodes":[[12,12,2.8],[5.92,5.92,1.9],[16.9,7.89,1.75],[18.22,18.22,1.9],[7.25,15.99,1.75],[12,12,1.0],[12,12,1.0]],"edges":[[0,1],[0,2],[0,3],[0,4]]},"hub_y":{"nodes":[[12,12.8,2.9],[12.0,3.4,1.95],[19.79,17.3,1.95],[4.21,17.3,1.95],[12,12.8,1.0],[12,12.8,1.0],[12,12.8,1.0]],"edges":[[0,1],[0,2],[0,3]]},"hub_bar":{"nodes":[[12,12,2.75],[21.02,8.72,1.9],[2.98,15.28,1.9],[12.0,7.4,1.55],[14.96,15.52,1.5],[12.0,16.6,1.55],[9.04,8.48,1.5]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5],[0,6]]},"hub_spiral":{"nodes":[[12,12,2.7],[12.0,7.8,1.45],[16.55,9.38,1.54],[17.46,15.15,1.63],[12.0,19.35,1.72],[4.73,16.2,1.81],[3.82,7.27,1.9]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5],[0,6]]},"hub_stubby":{"nodes":[[12,12,3.4],[14.6,7.5,1.75],[17.2,12.0,1.75],[14.6,16.5,1.75],[9.4,16.5,1.75],[6.8,12.0,1.75],[9.4,7.5,1.75]],"edges":[[0,1],[0,2],[0,3],[0,4],[0,5],[0,6]]}};
  const THINK_SEQS = {
    default:     ['hub', 'hub_asterisk', 'hub_five', 'hub_spiral', 'hub_burst', 'hub_reach'],
    claude:      ['hub', 'hub_asterisk', 'hub_five', 'hub_spiral', 'hub_burst', 'hub_reach'],
    antigravity: ['hub_turn', 'hub_y', 'hub', 'hub_bar', 'hub_tri', 'hub_cross'],
    codex:       ['hub_cross', 'hub', 'hub_stubby', 'hub_tri', 'hub_y', 'hub_turn'],
    code:        ['hub_cross', 'hub', 'hub_stubby', 'hub_tri', 'hub_y', 'hub_turn'],
    research:    ['hub_reach', 'hub_four', 'hub_turn', 'hub_asterisk', 'hub_mirror', 'hub'],
    deep:        ['hub_spiral', 'hub_tri', 'hub', 'hub_bar', 'hub_five', 'hub_burst'],
    novelty:     ['hub_mirror', 'hub_y', 'hub_cross', 'hub_stubby', 'hub_reach', 'hub'],
    make:        ['hub_five', 'hub_bar', 'hub', 'hub_four', 'hub_turn', 'hub_stubby'],
  };
  const THINK_EDGES = Object.fromEntries(Object.keys(THINK_HUBS).map((k) => {
    const s = new Set();
    for (const [a, b] of THINK_HUBS[k].edges) if (a !== b) s.add(a < b ? `${a}-${b}` : `${b}-${a}`);
    return [k, s];
  }));
  function _ferroThread(x1, y1, r1, x2, y2, r2, w, bend = 0) {
    const dx = x2 - x1, dy = y2 - y1, d = Math.hypot(dx, dy);
    if (d < 0.01 || w < 0.03) return '';
    const ux = dx / d, uy = dy / d, nx = -uy, ny = ux;
    const e1 = Math.min(r1 * 0.82, w * 2.4), e2 = Math.min(r2 * 0.82, w * 2.4);
    const s1 = Math.sqrt(Math.max(r1 * r1 - e1 * e1, 0)), s2 = Math.sqrt(Math.max(r2 * r2 - e2 * e2, 0));
    const ax = x1 + ux * s1, ay = y1 + uy * s1, bx = x2 - ux * s2, by = y2 - uy * s2;
    const L = Math.max(Math.hypot(bx - ax, by - ay), 0.01), h = L * 0.42, bx1 = nx * bend, by1 = ny * bend;
    const f = (n) => n.toFixed(2);
    return `M${f(ax + nx * e1)},${f(ay + ny * e1)}C${f(ax + ux * h + nx * w + bx1)},${f(ay + uy * h + ny * w + by1)} ${f(bx - ux * h + nx * w + bx1)},${f(by - uy * h + ny * w + by1)} ${f(bx + nx * e2)},${f(by + ny * e2)}L${f(bx - nx * e2)},${f(by - ny * e2)}C${f(bx - ux * h - nx * w + bx1)},${f(by - uy * h - ny * w + by1)} ${f(ax + ux * h - nx * w + bx1)},${f(ay + uy * h - ny * w + by1)} ${f(ax - nx * e1)},${f(ay - ny * e1)}Z`;
  }
  const _thinkStates = new Map();
  const _thinkLive = new Set();
  let _thinkRaf = 0, _thinkLast = 0;
  function _getThinkState(v) {
    let st = _thinkStates.get(v);
    if (st) return st;
    const seq = THINK_SEQS[v] || THINK_SEQS.default;
    const s0 = THINK_HUBS[seq[0]].nodes;
    const str = {};
    for (const key of THINK_EDGES[seq[0]]) str[key] = { v: 1, vel: 0 };
    st = {
      v, seq, i: 0, prev: seq[0], cur: seq[0], off: Math.random() * 6.28,
      ra: [], ea: [], coreAt: 0, nextSwitch: null, nextTwitch: 0, twArm: 0, twAt: -9, twSign: 1,
      n: s0.map(([x, y, r], k) => ({ x, y, r, vx: 0, vy: 0, vr: 0, k: 54 + k * 3.2, seed: Math.random() * 6.28 })),
      str, d: '',
    };
    _thinkStates.set(v, st);
    return st;
  }
  function _stepThinkState(st, dt, now) {
    if (st.nextSwitch == null) { st.nextSwitch = now + 1.4 + Math.random() * 0.8; }
    if (now > st.nextSwitch) {
      st.prev = st.cur; st.i = (st.i + 1) % st.seq.length; st.cur = st.seq[st.i];
      for (let k = 1; k < 7; k++) { st.ra[k] = now + Math.random() * 0.75; st.ea[k] = st.ra[k] + 0.12 + Math.random() * 0.32; }
      st.coreAt = now + 0.4; st.nextSwitch = now + 2.0 + Math.random() * 0.8;
    }
    if (now > st.nextTwitch) {
      st.twArm = 1 + Math.floor(Math.random() * 6); st.twAt = now; st.twSign = Math.random() < 0.4 ? -1.6 : 1;
      st.nextTwitch = now + 0.5 + Math.random() * 0.9;
    }
    const shapeOf = (k) => (k === 0 ? (now < st.coreAt ? st.prev : st.cur) : (now < (st.ra[k] ?? -1) ? st.prev : st.cur));
    const pulled = (k) => k > 0 && now >= (st.ra[k] ?? -1) && now < (st.ea[k] ?? -1);
    const core = THINK_HUBS[shapeOf(0)].nodes[0], [cx, cy] = core;
    const rot = now * 0.78 + st.off; // continuous gentle rotation
    const tgt = [0, 1, 2, 3, 4, 5, 6].map((k) => {
      const [x, y, r] = THINK_HUBS[shapeOf(k)].nodes[k];
      if (k === 0) return [x, y, r * (1 + 0.07 * Math.sin(now * 2.2 + st.off))];
      const sx = THINK_HUBS[shapeOf(k)].nodes[0][0], sy = THINK_HUBS[shapeOf(k)].nodes[0][1], L0 = Math.hypot(x - sx, y - sy);
      if (L0 < 0.5) return [cx, cy, 1.0];
      const tw = k === st.twArm ? 0.30 * st.twSign * Math.exp(-(now - st.twAt) * 5.5) : 0;
      let L = L0 * (1 + 0.14 * Math.sin(now * 1.6 + k * 2.1 + st.off) + tw), R = r * (1 + 0.10 * Math.sin(now * 2.0 + k * 1.3));
      if (pulled(k)) { L = L0 * 0.32; R = r * 0.8; }
      const ang = Math.atan2(y - sy, x - sx) + rot + 0.17 * Math.sin(now * 1.1 + k * 1.7 + st.off);
      return [cx + L * Math.cos(ang), cy + L * Math.sin(ang), R];
    });
    const live = new Set();
    for (let k = 1; k < 7; k++) if (THINK_EDGES[shapeOf(k)].has('0-' + k)) live.add('0-' + k);
    st.n.forEach((p, k) => {
      const [tx, ty, tr] = tgt[k];
      const wob = 0.16 * Math.sin(now * 1.9 + p.seed), wob2 = 0.16 * Math.cos(now * 1.6 + p.seed * 1.3);
      const c = 2 * 0.42 * Math.sqrt(p.k);
      p.vx += ((tx + wob - p.x) * p.k - p.vx * c) * dt;
      p.vy += ((ty + wob2 - p.y) * p.k - p.vy * c) * dt;
      p.vr += ((tr * (1 + 0.05 * Math.sin(now * 2.3 + p.seed)) - p.r) * 70 - p.vr * 9) * dt;
      p.x += p.vx * dt; p.y += p.vy * dt; p.r = Math.max(0.4, p.r + p.vr * dt);
    });
    for (const key of live) if (!st.str[key]) st.str[key] = { v: 0, vel: 0 };
    let d = '';
    for (const key in st.str) {
      const s = st.str[key], want = live.has(key) ? 1 : 0;
      s.vel += ((want - s.v) * (want ? 38 : 60) - s.vel * (want ? 8 : 13)) * dt;
      s.v = Math.min(1.08, Math.max(0, s.v + s.vel * dt));
      if (!want && s.v < 0.02) { delete st.str[key]; continue; }
      const [a, b] = key.split('-').map(Number), A = st.n[a], B = st.n[b];
      const [ax, ay] = tgt[a], [bx, by] = tgt[b], rest = Math.max(Math.hypot(bx - ax, by - ay), 1);
      const len = Math.hypot(B.x - A.x, B.y - A.y), stretch = Math.min(1.25, Math.sqrt(rest / Math.max(len, 0.5)));
      const ux = (B.x - A.x) / Math.max(len, 0.01), uy = (B.y - A.y) / Math.max(len, 0.01);
      const side = (B.vx - A.vx) * -uy + (B.vy - A.vy) * ux, bend = Math.max(-1.4, Math.min(1.4, -side * 0.06));
      d += _ferroThread(A.x, A.y, A.r, B.x, B.y, B.r, 0.36 * Math.min(s.v, 1) * stretch, bend);
    }
    st.d = d;
  }
  function _paintThinkEl(el, st) {
    if (!el._thPath) return;
    el._thPath.setAttribute('d', st.d);
    st.n.forEach((p, k) => {
      const sp = Math.hypot(p.vx, p.vy), stretch = Math.min(sp * 0.013, 0.26), ang = Math.atan2(p.vy, p.vx) * 57.2958;
      const e = el._thBeads[k];
      e.setAttribute('rx', (p.r * (1 + stretch)).toFixed(2));
      e.setAttribute('ry', (p.r / (1 + stretch * 0.8)).toFixed(2));
      e.setAttribute('transform', `translate(${p.x.toFixed(2)} ${p.y.toFixed(2)}) rotate(${ang.toFixed(1)})`);
    });
  }
  function _thinkFrame(t) {
    _thinkRaf = 0;
    const dt = _thinkLast ? Math.min((t - _thinkLast) / 1000, 1 / 30) : 1 / 60;
    _thinkLast = t;
    const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const stepped = new Set();
    for (const el of Array.from(_thinkLive)) {
      if (!el.isConnected) { _thinkLive.delete(el); continue; }
      const st = _getThinkState(el.dataset.think || 'default');
      if (!stepped.has(st)) { _stepThinkState(st, reduce ? 0 : dt, t / 1000); stepped.add(st); }
      _paintThinkEl(el, st);
    }
    if (_thinkLive.size) _thinkRaf = requestAnimationFrame(_thinkFrame);
    else _thinkLast = 0;
  }
  function thinkVariant(opts = {}) {
    const mode = String(opts.mode || '').toLowerCase();
    if (mode && THINK_SEQS[mode]) return mode;
    const aid = String(opts.agent || S.agentId || '').toLowerCase();
    if (THINK_SEQS[aid]) return aid;
    if (/^(copilot|opencode|cursor|qwen)$/.test(aid)) return 'code';
    return 'default';
  }
  function thinkMark(opts = {}) {
    const v = thinkVariant(opts);
    const st = _getThinkState(v);
    if (!st.d) _stepThinkState(st, 0, performance.now() / 1000);
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('width', '20'); svg.setAttribute('height', '20'); svg.setAttribute('viewBox', '-1 -1 26 26');
    const path = document.createElementNS(NS, 'path');
    path.setAttribute('fill', 'currentColor');
    svg.appendChild(path);
    const beads = st.n.map(() => {
      const e = document.createElementNS(NS, 'ellipse');
      e.setAttribute('fill', 'currentColor');
      svg.appendChild(e);
      return e;
    });
    const el = h('span', { class: `think think-${v}`, 'data-think': v, 'aria-hidden': 'true' }, svg);
    el._thPath = path; el._thBeads = beads;
    _paintThinkEl(el, st);
    _thinkLive.add(el);
    if (!_thinkRaf) _thinkRaf = requestAnimationFrame(_thinkFrame);
    return el;
  }
  function working(label, start = Date.now(), opts = {}) {
    return h('div', { class: 'working' + (opts.think ? ' thinking' : '') }, opts.think ? thinkMark(opts) : h('span', { class: 'spin' }), h('span', { class: opts.think ? 'think-lbl' : null, text: label }),
      h('span', { class: 'elapsed', dataset: { start: String(start) }, text: Math.floor((Date.now() - start) / 1000) + 's' }));
  }

  // ======================================================================
  // Markdown + math rendering
  // ======================================================================
  // static/latex-editor.js renders everything (Markdown, math, [[links]]); it loads before this file

  /** [[target]] -> note: an id, else what the open note's server-side `mentions` say, else an exact
   *  (case-insensitive) title in S.nodes, preferring non-fragments, like the server does. */
  const wkey = (s) => String(s || '').trim().replace(/\s+/g, ' ').toLowerCase();
  function resolveWiki(target) {
    const t = String(target || '').trim(), k = wkey(t);
    if (S.nodes.has(t)) return S.nodes.get(t);
    const m = S.cur && Array.isArray(S.cur.mentions) && S.cur.mentions.find((x) => x.id === t || wkey(x.title) === k);
    if (m) return S.nodes.get(m.id) || m;
    let best = null;
    for (const x of S.nodes.values()) if (wkey(x.title) === k && (!best || (best.type === 'fragment' && x.type !== 'fragment'))) best = x;
    return best;
  }
  /** Chip for [[id]], [[Title]] or [[target|alias]]. With `put`, returns placeholder tokens; an alias
   *  holding math placeholders ($…$) stays outside them so the renderer can restore the math. */
  /** A range of pages ("[[id]] pp. 14-20") is one citation, to its first page: the "-20" is not left in the text.
   *  [[id]], optionally followed by a page: "[[id]] p. 9", "[[id]], p. 9" or "[[id]] (p. 9)", or by a section of a
   *  linked article (link + text, no PDF): "[[id]] §3.2", "[[id]] (§3.2)", "[[id]] §"Results"". */
  const SEC_PAT = String.raw`(\d{1,3}(?:\.\d{1,3})*|[A-Z](?:\.\d{1,3})*(?![\w])|[IVX]{1,6}(?![\w])|"[^"\n]{1,60}"|“[^”\n]{1,60}”)`;
  const CITE_RE = new RegExp(String.raw`\[\[([^\[\]\n|]+?)(?:\|([^\[\]\n]*))?\]\](?:,?[  ](?:pp?\.[  ]?(\d{1,4})(?:[-–—]\d{1,4}|[  ][–—][  ]\d{1,4})?|\(pp?\.[  ]?(\d{1,4})(?:[-–—]\d{1,4}|[  ][–—][  ]\d{1,4})?\)|§[  ]?` + SEC_PAT + String.raw`|\(§[  ]?` + SEC_PAT + String.raw`\)))?`, 'g');
  const citeOne = (id, alias, put, p1, p2, s1, s2) => citeHtml(id.trim(), alias, put, p1 || p2, (s1 || s2 || '').replace(/^["“]|["”]$/g, ''));
  /** What an answer writes around a citation only to say where in the paper: the brackets of "([[id]] p. 5)", and
   *  the further pages and figures of "[[id]] p. 5, p. 7" or "([[id]] p. 5, Fig. 2)". It stays in the text, inside
   *  .cite-wrap, which a chat answer does not show (style.css): there the citation is its number and nothing else. */
  const MORE_PAGES = String.raw`((?:(?:,|;|,?[  ]and|[  ]&)[  ]?(?:pp?\.[  ]?)?\d{1,4}(?:[-–—]\d{1,4})?)+)(?=[  ]?[).,;:]|[  ]?$|\n)`;
  const CITE_MORE_RE = new RegExp(CITE_RE.source + `(?:${MORE_PAGES})?`, 'g');
  const CITE_GROUP_RE = /\((\[\[[^\[\]\n]+\]\][^()\[\]\n]{0,60}(?:\[\[[^\[\]\n]+\]\][^()\[\]\n]{0,60})*)\)/g;
  const LOC_PIECE = /^(?:[\s ,;.&–—-]|and\b|(?:pp?\.|pages?|figs?\.?|figures?|tables?|eqs?\.?|equations?|secs?\.?|sections?|§|abstract|appendix|chapters?|ch\.|lines?|footnotes?)(?![a-z])|[A-Z]?\d+[a-z]?\b)*$/i;   // (3.2 is a 3, a dot and a 2)
  const citeWrap = (t, put) => put(`<span class="cite-wrap">${esc(t)}</span>`);
  function citeSub(s, put) {
    if (!put) return s.replace(CITE_RE, (m, ...a) => citeOne(a[0], a[1], put, a[2], a[3], a[4], a[5]));
    s = s.replace(CITE_GROUP_RE, (m, inner) => {
      const parts = [];
      let at = 0;
      for (const c of inner.matchAll(CITE_RE)) {
        const gap = inner.slice(at, c.index);
        if (!LOC_PIECE.test(gap)) return m;
        if (gap) parts.push(citeWrap(gap, put));
        parts.push(citeOne(c[1], c[2], put, c[3], c[4], c[5], c[6]));
        at = c.index + c[0].length;
      }
      const tail = inner.slice(at);
      if (!LOC_PIECE.test(tail)) return m;
      return citeWrap('(', put) + parts.join('') + citeWrap(tail + ')', put);
    });
    return s.replace(CITE_MORE_RE, (m, id, alias, p1, p2, s1, s2, more) => {
      const c = citeOne(id, alias, put, p1, p2, s1, s2);
      return !more ? c : (p1 || p2) ? c + citeWrap(more, put) : c + more;  // ", 2019" after a bare citation is the answer's own
    });
  }
  /** linked articles (link + text, no PDF file): a small link glyph, and citations that open the article */
  const LINK_SVG = '<svg class="ico-link" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M6.6 9.4a2.6 2.6 0 0 0 3.7 0l2.4-2.4a2.6 2.6 0 0 0-3.7-3.7l-.9.9M9.4 6.6a2.6 2.6 0 0 0-3.7 0L3.3 9a2.6 2.6 0 0 0 3.7 3.7l.9-.9" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>';
  const httpUrl = (u) => (/^https?:\/\//i.test(String(u || '')) ? String(u) : '');
  /** passages chat/research read carry the exact article link of their section (server: passage_links) */
  function rememberSections(ps) {
    S.secHints = S.secHints || new Map();
    for (const p of ps || []) if (p && p.section && p.linked && httpUrl(p.url) && !S.secHints.has(`${p.id}§${p.section}`)) S.secHints.set(`${p.id}§${p.section}`, p.url);
  }
  function linkedHref(root, page, sec) {
    const base = httpUrl(root.url).split('#')[0];
    if (!base) return '';
    if (page) return `${base}#page=${encodeURIComponent(page)}`;
    const hint = S.secHints && S.secHints.get(`${root.id}§${sec}`);
    if (hint) return hint;
    if (sec && !/^[A-Z0-9.]+$/.test(sec)) return `${base}#:~:text=${encodeURIComponent(sec).replace(/-/g, '%2D')}`;
    return base;
  }
  function citeHtml(id, alias, put, page, sec) {
    const n = resolveWiki(id);
    alias = String(alias || '').trim();
    // a page or section citation into a linked article (no PDF file) opens the article on its own site
    const root = n && (page || sec) && (n.type === 'fragment' ? S.nodes.get(n.parent) : n);
    if (root && !root.has_pdf && root.source === 'linked' && httpUrl(root.url)) {
      const where = page ? `p.&nbsp;${esc(page)}` : `§${esc(truncate(sec, 18))}`;
      const lbl = `<span class="cite-t">${esc(truncate(alias || n.title, 18))}</span><span class="cite-page">${where}</span>`;
      const a = `<a class="cite linked" data-cid="${esc(root.id)}" data-cpage="${esc(page || '')}" href="${esc(linkedHref(root, page, sec))}" target="_blank" rel="noopener noreferrer" title="${esc(`${root.title}, ${page ? 'page ' + page : '§' + sec} (opens the article)`)}">`;
      if (put && /(LEPH|KXPH)\d+X[LK]/.test(alias)) return put(a) + alias + put(`<span class="cite-page">${where}</span></a>`);
      return put ? put(a + lbl + '</a>') : a + lbl + '</a>';
    }
    if (n && sec && !page) alias = `${alias || n.title}, §${sec}`;
    // a page citation into a paper with a PDF opens the viewer at that page (fragments: their parent's PDF)
    const pdfNode = n && page && (n.type === 'fragment' ? S.nodes.get(n.parent) : n);
    if (pdfNode && pdfNode.has_pdf) {
      const lbl = `<span class="cite-t">${esc(truncate(alias || n.title, 18))}</span><span class="cite-page">p.&nbsp;${esc(page)}</span>`;
      const a = `<a class="cite" href="/viewer/${encodeURIComponent(pdfNode.id)}#page=${esc(page)}" target="_blank" rel="noopener" title="${esc(`${pdfNode.title}, page ${page} (opens the PDF)`)}">`;
      if (put && /(LEPH|KXPH)\d+X[LK]/.test(alias)) return put(a) + alias + put(`<span class="cite-page">p.&nbsp;${esc(page)}</span></a>`);
      return put ? put(a + lbl + '</a>') : a + lbl + '</a>';
    }
    if (n && page) alias = `${alias || n.title}, p. ${page}`;
    const label = alias || (n ? n.title : id);
    // a span, not a button: WebKit won't start a text selection on a button, so you couldn't select (and copy)
    // a sentence that begins at a citation. Clicks are handled for the whole page (below), Enter and Space too
    const open = n ? `<span role="button" tabindex="0" class="cite" data-open="${esc(n.id)}" data-cpage="${esc(page || '')}" title="${esc(n.title)}">`
      : `<span role="button" tabindex="0" class="cite unresolved" data-create="${esc(id)}" title="${esc(`No note called “${id}” yet. Click to create it.`)}">`;
    if (put && /(LEPH|KXPH)\d+X[LK]/.test(label)) return put(open) + label + put('</span>');
    const html = open + esc(truncate(label, 16)) + '</span>';
    return put ? put(html) : html;
  }

  /**
   * Markdown + KaTeX. Code is shielded from math extraction; math and [[note-id]] citations
   * are swapped for inert placeholders before marked runs, then restored afterwards.
   */
  function renderMD(src, { inline = false } = {}) {
    // a table sits in its own box that scrolls sideways, so it keeps its natural width in a narrow panel
    if (window.LatexEditor) return window.LatexEditor.render(src, { inline, transform: citeSub })
      .replace(/<table>/g, '<div class="md-table"><table>').replace(/<\/table>/g, '</table></div>');
    // only if latex-editor.js failed to load: the text itself, escaped, so nothing is lost or unsafe
    const out = esc(String(src ?? '')).replace(/\n\n+/g, '</p><p>').replace(/\n/g, '<br>');
    return inline ? out : `<p>${out}</p>`;
  }
  function mdEl(src, cls = 'md', opts) { return h('div', { class: cls, html: renderMD(src, opts) }); }
  // ---- notes: outliner keys, formatting bar, pasted formatting, figures (static/notes-editor.js)
  const NOTE_IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'image/gif'];
  /** a photo the server stores as it is (JPEG, PNG, WebP, GIF), else (HEIC from an iPhone, BMP, TIFF, or a
   *  huge photo) drawn again as a JPEG no more than 2400 px on its long side */
  async function toJpegIfNeeded(file) {
    if (NOTE_IMAGE_TYPES.includes(file.type) && file.size < 12 << 20) return file;
    if (!window.createImageBitmap) return file;
    let bmp;
    try { bmp = await createImageBitmap(file); } catch (e) { return file; }
    const k = Math.min(1, 2400 / Math.max(bmp.width, bmp.height));
    const c = document.createElement('canvas');
    c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
    const g = c.getContext('2d');
    g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height);
    g.drawImage(bmp, 0, 0, c.width, c.height);
    const blob = await new Promise((res) => c.toBlob(res, 'image/jpeg', 0.88));
    return blob ? new File([blob], (file.name || 'image').replace(/\.[^.]+$/, '') + '.jpg', { type: 'image/jpeg' }) : file;
  }
  async function uploadNoteImage(file) {
    const f = await toJpegIfNeeded(file);
    let res;
    try {
      res = await fetch('/api/notes/image?name=' + encodeURIComponent(f.name || 'figure'),
        { method: 'POST', headers: { 'Content-Type': f.type || 'application/octet-stream' }, body: f });
    } catch (e) { toast(NOT_THERE, 'error'); throw e; }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) { toast(errText(data, res.status), 'error'); throw new Error('upload failed'); }
    return data.markdown;
  }
  async function pastedHtmlToMarkdown(html) {
    try { return (await api('POST', '/api/notes/convert-html', { html })).markdown; } catch (e) { return null; }
  }
  /** outliner keys (+ a formatting bar in `bar`, if given) on a Markdown field you write notes in */
  function noteKeys(ta, bar) {
    if (!window.NotesEditor) return null;
    try { return window.NotesEditor.attach(ta, { toolbar: bar || false, paste: pastedHtmlToMarkdown, image: uploadNoteImage }); }
    catch (e) { console.warn('NotesEditor.attach failed', e); return null; }
  }

  /** Attach the shared LaTeX helper (autocomplete, Cmd/Ctrl+M, symbols, live preview) if loaded. Markdown
   *  fields also get the outliner keys (Tab nests a bullet...), all but the chat box, where Enter sends. */
  function latex(ta, preview, mode = 'markdown', { bar = null } = {}) {
    if (mode === 'markdown' && ta.id !== 'chat-input') noteKeys(ta, bar);
    try { if (window.Wikilinks) window.Wikilinks.attach(ta, { nodes: () => S.nodes.values(), self: () => (S.cur && ta.closest('#panel') ? S.cur.id : null) }); } catch (e) { console.warn('Wikilinks.attach failed', e); }
    if (!window.LatexEditor) return null;
    // the preview shows only while what you type has math in it: plain writing reads fine as it is
    const hasMath = (src) => mode === 'math' ? !!String(src || '').trim() : /\$|\\\(|\\\[|\\begin\{/.test(String(src || ''));
    try { return window.LatexEditor.attach(ta, { preview, mode, render: (src) => (hasMath(src) ? renderMD(src) : '') }); }
    catch (e) { console.warn('LatexEditor.attach failed', e); return null; }
  }

  // ======================================================================
  // Status / Claude availability
  // ======================================================================
  // Official full-color 16x16 brand logos for the top-bar status indicator (Settings / agent picker keep full names).
  const AGENT_LOGOS = {
    claude: "<svg height=\"1em\" style=\"flex:none;line-height:1\" viewBox=\"0 0 24 24\" width=\"1em\" xmlns=\"http://www.w3.org/2000/svg\"><path d=\"M4.709 15.955l4.72-2.647.08-.23-.08-.128H9.2l-.79-.048-2.698-.073-2.339-.097-2.266-.122-.571-.121L0 11.784l.055-.352.48-.321.686.06 1.52.103 2.278.158 1.652.097 2.449.255h.389l.055-.157-.134-.098-.103-.097-2.358-1.596-2.552-1.688-1.336-.972-.724-.491-.364-.462-.158-1.008.656-.722.881.06.225.061.893.686 1.908 1.476 2.491 1.833.365.304.145-.103.019-.073-.164-.274-1.355-2.446-1.446-2.49-.644-1.032-.17-.619a2.97 2.97 0 01-.104-.729L6.283.134 6.696 0l.996.134.42.364.62 1.414 1.002 2.229 1.555 3.03.456.898.243.832.091.255h.158V9.01l.128-1.706.237-2.095.23-2.695.08-.76.376-.91.747-.492.584.28.48.685-.067.444-.286 1.851-.559 2.903-.364 1.942h.212l.243-.242.985-1.306 1.652-2.064.73-.82.85-.904.547-.431h1.033l.76 1.129-.34 1.166-1.064 1.347-.881 1.142-1.264 1.7-.79 1.36.073.11.188-.02 2.856-.606 1.543-.28 1.841-.315.833.388.091.395-.328.807-1.969.486-2.309.462-3.439.813-.042.03.049.061 1.549.146.662.036h1.622l3.02.225.79.522.474.638-.079.485-1.215.62-1.64-.389-3.829-.91-1.312-.329h-.182v.11l1.093 1.068 2.006 1.81 2.509 2.33.127.578-.322.455-.34-.049-2.205-1.657-.851-.747-1.926-1.62h-.128v.17l.444.649 2.345 3.521.122 1.08-.17.353-.608.213-.668-.122-1.374-1.925-1.415-2.167-1.143-1.943-.14.08-.674 7.254-.316.37-.729.28-.607-.461-.322-.747.322-1.476.389-1.924.315-1.53.286-1.9.17-.632-.012-.042-.14.018-1.434 1.967-2.18 2.945-1.726 1.845-.414.164-.717-.37.067-.662.401-.589 2.388-3.036 1.44-1.882.93-1.086-.006-.158h-.055L4.132 18.56l-1.13.146-.487-.456.061-.746.231-.243 1.908-1.312-.006.006z\" fill=\"#D97757\" fill-rule=\"nonzero\"></path></svg>",
    codex: "<svg fill=\"currentColor\" fill-rule=\"evenodd\" height=\"1em\" style=\"flex:none;line-height:1\" viewBox=\"0 0 24 24\" width=\"1em\" xmlns=\"http://www.w3.org/2000/svg\"><path d=\"M9.205 8.658v-2.26c0-.19.072-.333.238-.428l4.543-2.616c.619-.357 1.356-.523 2.117-.523 2.854 0 4.662 2.212 4.662 4.566 0 .167 0 .357-.024.547l-4.71-2.759a.797.797 0 00-.856 0l-5.97 3.473zm10.609 8.8V12.06c0-.333-.143-.57-.429-.737l-5.97-3.473 1.95-1.118a.433.433 0 01.476 0l4.543 2.617c1.309.76 2.189 2.378 2.189 3.948 0 1.808-1.07 3.473-2.76 4.163zM7.802 12.703l-1.95-1.142c-.167-.095-.239-.238-.239-.428V5.899c0-2.545 1.95-4.472 4.591-4.472 1 0 1.927.333 2.712.928L8.23 5.067c-.285.166-.428.404-.428.737v6.898zM12 15.128l-2.795-1.57v-3.33L12 8.658l2.795 1.57v3.33L12 15.128zm1.796 7.23c-1 0-1.927-.332-2.712-.927l4.686-2.712c.285-.166.428-.404.428-.737v-6.898l1.974 1.142c.167.095.238.238.238.428v5.233c0 2.545-1.974 4.472-4.614 4.472zm-5.637-5.303l-4.544-2.617c-1.308-.761-2.188-2.378-2.188-3.948A4.482 4.482 0 014.21 6.327v5.423c0 .333.143.571.428.738l5.947 3.449-1.95 1.118a.432.432 0 01-.476 0zm-.262 3.9c-2.688 0-4.662-2.021-4.662-4.519 0-.19.024-.38.047-.57l4.686 2.71c.286.167.571.167.856 0l5.97-3.448v2.26c0 .19-.07.333-.237.428l-4.543 2.616c-.619.357-1.356.523-2.117.523zm5.899 2.83a5.947 5.947 0 005.827-4.756C22.287 18.339 24 15.84 24 13.296c0-1.665-.713-3.282-1.998-4.448.119-.5.19-.999.19-1.498 0-3.401-2.759-5.947-5.946-5.947-.642 0-1.26.095-1.88.31A5.962 5.962 0 0010.205 0a5.947 5.947 0 00-5.827 4.757C1.713 5.447 0 7.945 0 10.49c0 1.666.713 3.283 1.998 4.448-.119.5-.19 1-.19 1.499 0 3.401 2.759 5.946 5.946 5.946.642 0 1.26-.095 1.88-.309a5.96 5.96 0 004.162 1.713z\"></path></svg>",
    copilot: "<svg fill=\"currentColor\" fill-rule=\"evenodd\" height=\"1em\" style=\"flex:none;line-height:1\" viewBox=\"0 0 24 24\" width=\"1em\" xmlns=\"http://www.w3.org/2000/svg\"><path d=\"M19.245 5.364c1.322 1.36 1.877 3.216 2.11 5.817.622 0 1.2.135 1.592.654l.73.964c.21.278.323.61.323.955v2.62c0 .339-.173.669-.453.868C20.239 19.602 16.157 21.5 12 21.5c-4.6 0-9.205-2.583-11.547-4.258-.28-.2-.452-.53-.453-.868v-2.62c0-.345.113-.679.321-.956l.73-.963c.392-.517.974-.654 1.593-.654l.029-.297c.25-2.446.81-4.213 2.082-5.52 2.461-2.54 5.71-2.851 7.146-2.864h.198c1.436.013 4.685.323 7.146 2.864zm-7.244 4.328c-.284 0-.613.016-.962.05-.123.447-.305.85-.57 1.108-1.05 1.023-2.316 1.18-2.994 1.18-.638 0-1.306-.13-1.851-.464-.516.165-1.012.403-1.044.996a65.882 65.882 0 00-.063 2.884l-.002.48c-.002.563-.005 1.126-.013 1.69.002.326.204.63.51.765 2.482 1.102 4.83 1.657 6.99 1.657 2.156 0 4.504-.555 6.985-1.657a.854.854 0 00.51-.766c.03-1.682.006-3.372-.076-5.053-.031-.596-.528-.83-1.046-.996-.546.333-1.212.464-1.85.464-.677 0-1.942-.157-2.993-1.18-.266-.258-.447-.661-.57-1.108-.32-.032-.64-.049-.96-.05zm-2.525 4.013c.539 0 .976.426.976.95v1.753c0 .525-.437.95-.976.95a.964.964 0 01-.976-.95v-1.752c0-.525.437-.951.976-.951zm5 0c.539 0 .976.426.976.95v1.753c0 .525-.437.95-.976.95a.964.964 0 01-.976-.95v-1.752c0-.525.437-.951.976-.951zM7.635 5.087c-1.05.102-1.935.438-2.385.906-.975 1.037-.765 3.668-.21 4.224.405.394 1.17.657 1.995.657h.09c.649-.013 1.785-.176 2.73-1.11.435-.41.705-1.433.675-2.47-.03-.834-.27-1.52-.63-1.813-.39-.336-1.275-.482-2.265-.394zm6.465.394c-.36.292-.6.98-.63 1.813-.03 1.037.24 2.06.675 2.47.968.957 2.136 1.104 2.776 1.11h.044c.825 0 1.59-.263 1.995-.657.555-.556.765-3.187-.21-4.224-.45-.468-1.335-.804-2.385-.906-.99-.088-1.875.058-2.265.394zM12 7.615c-.24 0-.525.015-.84.044.03.16.045.336.06.526l-.001.159a2.94 2.94 0 01-.014.25c.225-.022.425-.027.612-.028h.366c.187 0 .387.006.612.028-.015-.146-.015-.277-.015-.409.015-.19.03-.365.06-.526a9.29 9.29 0 00-.84-.044z\"></path></svg>",
    cursor: "<svg fill=\"currentColor\" fill-rule=\"evenodd\" height=\"1em\" style=\"flex:none;line-height:1\" viewBox=\"0 0 24 24\" width=\"1em\" xmlns=\"http://www.w3.org/2000/svg\"><path d=\"M22.106 5.68L12.5.135a.998.998 0 00-.998 0L1.893 5.68a.84.84 0 00-.419.726v11.186c0 .3.16.577.42.727l9.607 5.547a.999.999 0 00.998 0l9.608-5.547a.84.84 0 00.42-.727V6.407a.84.84 0 00-.42-.726zm-.603 1.176L12.228 22.92c-.063.108-.228.064-.228-.061V12.34a.59.59 0 00-.295-.51l-9.11-5.26c-.107-.062-.063-.228.062-.228h18.55c.264 0 .428.286.296.514z\"></path></svg>",
    ollama: "<svg fill=\"currentColor\" fill-rule=\"evenodd\" height=\"1em\" style=\"flex:none;line-height:1\" viewBox=\"0 0 24 24\" width=\"1em\" xmlns=\"http://www.w3.org/2000/svg\"><path d=\"M7.905 1.09c.216.085.411.225.588.41.295.306.544.744.734 1.263.191.522.315 1.1.362 1.68a5.054 5.054 0 012.049-.636l.051-.004c.87-.07 1.73.087 2.48.474.101.053.2.11.297.17.05-.569.172-1.134.36-1.644.19-.52.439-.957.733-1.264a1.67 1.67 0 01.589-.41c.257-.1.53-.118.796-.042.401.114.745.368 1.016.737.248.337.434.769.561 1.287.23.934.27 2.163.115 3.645l.053.04.026.019c.757.576 1.284 1.397 1.563 2.35.435 1.487.216 3.155-.534 4.088l-.018.021.002.003c.417.762.67 1.567.724 2.4l.002.03c.064 1.065-.2 2.137-.814 3.19l-.007.01.01.024c.472 1.157.62 2.322.438 3.486l-.006.039a.651.651 0 01-.747.536.648.648 0 01-.54-.742c.167-1.033.01-2.069-.48-3.123a.643.643 0 01.04-.617l.004-.006c.604-.924.854-1.83.8-2.72-.046-.779-.325-1.544-.8-2.273a.644.644 0 01.18-.886l.009-.006c.243-.159.467-.565.58-1.12a4.229 4.229 0 00-.095-1.974c-.205-.7-.58-1.284-1.105-1.683-.595-.454-1.383-.673-2.38-.61a.653.653 0 01-.632-.371c-.314-.665-.772-1.141-1.343-1.436a3.288 3.288 0 00-1.772-.332c-1.245.099-2.343.801-2.67 1.686a.652.652 0 01-.61.425c-1.067.002-1.893.252-2.497.703-.522.39-.878.935-1.066 1.588a4.07 4.07 0 00-.068 1.886c.112.558.331 1.02.582 1.269l.008.007c.212.207.257.53.109.785-.36.622-.629 1.549-.673 2.44-.05 1.018.186 1.902.719 2.536l.016.019a.643.643 0 01.095.69c-.576 1.236-.753 2.252-.562 3.052a.652.652 0 01-1.269.298c-.243-1.018-.078-2.184.473-3.498l.014-.035-.008-.012a4.339 4.339 0 01-.598-1.309l-.005-.019a5.764 5.764 0 01-.177-1.785c.044-.91.278-1.842.622-2.59l.012-.026-.002-.002c-.293-.418-.51-.953-.63-1.545l-.005-.024a5.352 5.352 0 01.093-2.49c.262-.915.777-1.701 1.536-2.269.06-.045.123-.09.186-.132-.159-1.493-.119-2.73.112-3.67.127-.518.314-.95.562-1.287.27-.368.614-.622 1.015-.737.266-.076.54-.059.797.042zm4.116 9.09c.936 0 1.8.313 2.446.855.63.527 1.005 1.235 1.005 1.94 0 .888-.406 1.58-1.133 2.022-.62.375-1.451.557-2.403.557-1.009 0-1.871-.259-2.493-.734-.617-.47-.963-1.13-.963-1.845 0-.707.398-1.417 1.056-1.946.668-.537 1.55-.849 2.485-.849zm0 .896a3.07 3.07 0 00-1.916.65c-.461.37-.722.835-.722 1.25 0 .428.21.829.61 1.134.455.347 1.124.548 1.943.548.799 0 1.473-.147 1.932-.426.463-.28.7-.686.7-1.257 0-.423-.246-.89-.683-1.256-.484-.405-1.14-.643-1.864-.643zm.662 1.21l.004.004c.12.151.095.37-.056.49l-.292.23v.446a.375.375 0 01-.376.373.375.375 0 01-.376-.373v-.46l-.271-.218a.347.347 0 01-.052-.49.353.353 0 01.494-.051l.215.172.22-.174a.353.353 0 01.49.051zm-5.04-1.919c.478 0 .867.39.867.871a.87.87 0 01-.868.871.87.87 0 01-.867-.87.87.87 0 01.867-.872zm8.706 0c.48 0 .868.39.868.871a.87.87 0 01-.868.871.87.87 0 01-.867-.87.87.87 0 01.867-.872zM7.44 2.3l-.003.002a.659.659 0 00-.285.238l-.005.006c-.138.189-.258.467-.348.832-.17.692-.216 1.631-.124 2.782.43-.128.899-.208 1.404-.237l.01-.001.019-.034c.046-.082.095-.161.148-.239.123-.771.022-1.692-.253-2.444-.134-.364-.297-.65-.453-.813a.628.628 0 00-.107-.09L7.44 2.3zm9.174.04l-.002.001a.628.628 0 00-.107.09c-.156.163-.32.45-.453.814-.29.794-.387 1.776-.23 2.572l.058.097.008.014h.03a5.184 5.184 0 011.466.212c.086-1.124.038-2.043-.128-2.722-.09-.365-.21-.643-.349-.832l-.004-.006a.659.659 0 00-.285-.239h-.004z\"></path></svg>",
    qwen: "<svg height=\"1em\" style=\"flex:none;line-height:1\" viewBox=\"0 0 24 24\" width=\"1em\" xmlns=\"http://www.w3.org/2000/svg\"><path d=\"M19.713 2.825h-5.907c0-.251-.066-.503-.196-.728L12.819.728A1.46 1.46 0 0 0 11.559 0h-1.58c-.52 0-1 .275-1.26.728l-2.42 4.19a1.45 1.45 0 0 0 0 1.453l.791 1.37c.26.448.74.727 1.26.727h11.36c.52 0 1-.275 1.26-.728l.79-1.37a1.45 1.45 0 0 0 0-1.451l-.79-1.37a1.46 1.46 0 0 0-1.26-.728zM.195 9.905l2.951 5.115a1.46 1.46 0 0 0-.531.531l-.791 1.37a1.45 1.45 0 0 0 0 1.452l.79 1.37c.26.448.74.727 1.26.727h4.84c.52 0 1-.275 1.26-.728l.79-1.37a1.45 1.45 0 0 0 0-1.451L5.086 7.083a1.46 1.46 0 0 0-1.26-.728h-1.58c-.52 0-1 .276-1.26.728l-.79 1.37a1.45 1.45 0 0 0 0 1.452m15.888 13.367 2.951-5.115c.217.125.469.196.728.196h1.582c.52 0 1-.275 1.26-.728l.79-1.37a1.45 1.45 0 0 0 0-1.451l-2.42-4.191a1.46 1.46 0 0 0-1.259-.728h-1.582c-.52 0-1 .276-1.259.728l-5.678 9.838a1.45 1.45 0 0 0 0 1.452l.79 1.37c.26.448.74.727 1.26.727h1.582c.52 0 1-.275 1.26-.728z\" fill=\"#082dff\"></path></svg>",
    antigravity: "<svg width=\"22\" height=\"22\" viewBox=\"0 0 16 15\" fill=\"none\" xmlns=\"http://www.w3.org/2000/svg\"><defs><linearGradient id=\"rb-logo-ag\" x1=\"0\" y1=\"14\" x2=\"15\" y2=\"1\" gradientUnits=\"userSpaceOnUse\"><stop offset=\"0%\" stop-color=\"#34A853\"/><stop offset=\"35%\" stop-color=\"#4285F4\"/><stop offset=\"70%\" stop-color=\"#FBBC05\"/><stop offset=\"100%\" stop-color=\"#EA4335\"/></linearGradient></defs><path d=\"M14.0777 13.984C14.945 14.6345 16.2458 14.2008 15.0533 13.0084C11.476 9.53949 12.2349 0 7.79033 0C3.34579 0 4.10461 9.53949 0.527295 13.0084C-0.773543 14.3092 0.635692 14.6345 1.50293 13.984C4.86344 11.7076 4.64663 7.69664 7.79033 7.69664C10.934 7.69664 10.7172 11.7076 14.0777 13.984Z\" fill=\"url(#rb-logo-ag)\"/></svg>",
    opencode: "<svg width=\"22\" height=\"22\" viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.9\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><rect x=\"3\" y=\"4\" width=\"18\" height=\"22\" rx=\"3\"/><path d=\"m8 9.5 3 2.5-3 2.5M13 14.5h3.5\"/></svg>",
    'openai-local': "<svg width=\"22\" height=\"22\" viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.8\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><rect x=\"3.5\" y=\"4.5\" width=\"17\" height=\"15\" rx=\"3\"/><path d=\"M7.5 12h9M12 8.5v7\"/></svg>",
  };

  // Whether an AI is there is not known until the first status has come (S.claudeOK starts false). A question sent
  // in that moment was refused as "no AI" and left in the box: it waits for the status and is sent then.
  let statusKnown = false, statusSeen = () => {};
  const firstStatus = new Promise((r) => { statusSeen = () => { statusKnown = true; r(); }; });
  let statusAsked = 0, statusTold = 0;
  async function loadStatus() {
    const el = $('#status');
    const mine = ++statusAsked;  // two asked at once can be answered the other way round: the later question counts
    const old = () => { if (mine < statusTold) return true; statusTold = mine; return false; };
    try {
      const st = await api('GET', '/api/status');
      if (old()) return;
      if (S.unloaded === 'failed') refreshGraph();
      const back = !S.online || S.notThere;  // (also when it was away too shortly to be missed)
      S.status = st; S.online = true;
      if (shownCauses.has(NOT_THERE)) shownCauses.get(NOT_THERE).__gone();
      // changed in another window, and this one did not hear that research brain stopped for it
      if (Drafts.lib && st.vault && st.vault !== Drafts.lib && window.__rbOther) window.__rbOther(st.vault);
      if (!Drafts.lib && st.vault) {
        Drafts.open(st.vault);
        const old = LS.get('draft.chat', '');  // the question an earlier version kept
        if (old && typeof old === 'string') Drafts.set('chat', { text: old });
        try { localStorage.removeItem('rb.draft.chat'); } catch { /* storage off */ }
      }
      // it was not there for a while: what could not be saved meanwhile is saved now (into the library it was typed in)
      if (back && S.saveErr && !S.gone && st.vault === Drafts.lib) doSave();
      if (st.vault === Drafts.lib) {
        emit('there');  // (static/questions.js: notes on evidence)
        if (chatLeft) chatLeft();
      }
      // low on disk space: say so once (and again only if it gets lower), before adding a PDF fails (app/diskspace.py)
      const dk = st.disk || {};
      if (dk.low && dk.free != null && (S.spaceWarned == null || dk.free < S.spaceWarned * 0.5)) {
        S.spaceWarned = dk.free;
        toast(`Only ${dk.free_text} free on this computer. research brain stops adding PDFs before the disk is full. Short on space? Keep your PDFs in OneDrive.`, 'info',
          { ms: 15000, action: { label: 'Papers folder', fn: () => window.__rbSettings && window.__rbSettings.open('papers') } });
      }
      // each once in this browser: a copy of a note made by a sync program, work that a crash interrupted
      const told = LS.get('told', []);
      notices.splice(0, Infinity, ...notices.filter((x) => !x.now || (st.told || []).some((n) => n.id === x.id)));  // no longer so
      for (const n of st.told || []) if (!told.includes(n.id)) addNotice(n);
      showNotice();
      const c = st.claude || {};
      S.claudeOK = !!c.available;
      const noAI = !st.agent || !!st.agent.none;  // nothing chosen and nothing installed: don't name an AI they don't have
      const agentName = noAI ? 'No AI set up' : (st.agent.name || 'No AI set up');
      S.agentName = agentName;
      S.agentId = noAI ? '' : (st.agent.id || '');
      const SHORT = { claude: 'Claude', codex: 'Codex', antigravity: 'Antigravity', copilot: 'Copilot', opencode: 'OpenCode', cursor: 'Cursor', qwen: 'Qwen', ollama: 'Your local model', 'openai-local': 'Your local model' };
      window.RB_AI = noAI ? 'your AI' : (SHORT[st.agent.id] || st.agent.name || 'your AI');
      const rn = document.querySelector('.rs-notice');
      if (rn && window.__rbResearch) rn.textContent = window.__rbResearch.NOTICE;
      S.claudeWhy = c.available ? '' : (c.detail || 'No AI agent found on this computer.');
      const logoSvg = !noAI ? (AGENT_LOGOS[S.agentId] || '') : '';
      el.className = 'status ' + (S.claudeOK ? 'ok' : 'bad') + (logoSvg ? ' has-logo' : '');
      let logoEl = $('.status-logo', el);
      if (logoSvg) {
        if (!logoEl) { logoEl = h('span', { class: 'status-logo', 'aria-hidden': 'true' }); el.insertBefore(logoEl, $('.status-text', el)); }
        logoEl.innerHTML = logoSvg;
      } else if (logoEl) {
        logoEl.remove();
      }
      // just the agent (and model) with a green or red dot; the dot carries ready/unavailable
      const stText = $('.status-text', el);
      stText.textContent = noAI ? 'No AI set up' : window.RB_AI === 'Your local model' ? agentName : window.RB_AI;
      const mdl = !noAI && st.agent && st.agent.model;
      if (mdl) stText.append(h('span', { class: 'st-model', text: mdl }));
      el.setAttribute('aria-label', `${agentName}${mdl ? ' ' + mdl : ''}, ${S.claudeOK ? 'ready' : 'unavailable'}. Click to switch agent or model.`);
      const emb = st.embedder || '';
      el.title = [
        S.claudeOK ? `${agentName}${mdl ? ' · ' + mdl : ''} available${c.path ? ' — ' + c.path : ''}${c.detail ? '\n' + c.detail : ''}` : noAI ? S.claudeWhy : `${agentName} unavailable — ${S.claudeWhy}`,
        `Embedder: ${emb || 'unknown'}`,
        `Notes: ${st.notes ?? '?'}`,
        st.vault ? `Vault: ${st.vault}` : '',
      ].filter(Boolean).join('\n');
      if (emb !== S.embedder) {
        S.embedder = emb;
        const def = emb.startsWith('sentence-transformers') ? 0.45 : 0.15;
        const saved = LS.get('threshold.' + (emb.split(':')[0] || 'x'), null);
        setThreshold(typeof saved === 'number' ? saved : def, false);
      }
    } catch (e) {
      if (old()) return;
      S.online = false; S.claudeOK = false; S.claudeWhy = NOT_THERE;
      el.className = 'status down';
      const logoEl = $('.status-logo', el);
      if (logoEl) logoEl.remove();
      $('.status-text', el).textContent = 'Not running';
      el.title = e.message;
    }
    statusSeen();
    applyClaude();
    emit('status', { ai: S.claudeOK, agent: S.online && S.status && S.status.agent ? `${S.status.agent.id}|${S.status.agent.model || ''}` : '' });
  }

  /** Disable/enable every Claude-dependent control, keeping a hover tooltip explaining why. */
  function applyClaude(root = document) {
    for (const el of $$('.with-ai', root)) el.hidden = !S.claudeOK;
    for (const b of $$('.needs-claude', root)) {
      const extraOff = b.dataset.off === '1'; // a local reason (e.g. empty summary)
      const off = !S.claudeOK || extraOff || b.classList.contains('busy');
      b.classList.toggle('is-disabled', off);
      b.setAttribute('aria-disabled', off ? 'true' : 'false');
      if (!b.dataset.title0) b.dataset.title0 = b.getAttribute('title') || '';
      let t = RB.aiText(b.dataset.title0);  // {AI}: the AI tool you chose
      if (!S.claudeOK) t = unavailableText();
      else if (extraOff && b.dataset.offWhy) t = b.dataset.offWhy;
      b.title = t;
    }
  }
  /** Why an AI button doesn't work: no AI set up yet (the reason says what to do), or the chosen one isn't available. */
  function unavailableText() {
    const st = S.status || {};
    if (!st.agent || st.agent.none) return S.claudeWhy;
    return `${AI()} isn't available. ${S.claudeWhy}`;
  }
  function claudeBlocked(btn) {
    if (!S.claudeOK) { toast(unavailableText(), 'error'); return true; }
    if (btn && (btn.classList.contains('busy') || btn.dataset.off === '1')) {
      if (btn.dataset.offWhy && btn.dataset.off === '1') toast(btn.dataset.offWhy, 'info');
      return true;
    }
    return false;
  }

  // ======================================================================
  // Graph
  // ======================================================================
  const graphEl = $('#graph');
  // The map's size, kept by a ResizeObserver: read on every map frame, and reading the element's size there
  // laid the page out each frame while anything else changed size (the chat being resized: seconds a drag).
  const gSize = { w: 0, h: 0, ok: false };
  if (window.ResizeObserver) new ResizeObserver(() => { gSize.w = graphEl.clientWidth; gSize.h = graphEl.clientHeight; gSize.ok = true; }).observe(graphEl);
  const graphW = () => (gSize.ok ? gSize.w : graphEl.clientWidth);
  const graphH = () => (gSize.ok ? gSize.h : graphEl.clientHeight);
  let fg = null;

  const linkKey = (a, b) => (a < b ? a + '\u0001' + b : b + '\u0001' + a);
  const lid = (x) => (x && typeof x === 'object' ? x.id : x);

  /** Size hints at how much this note matters to you: words you've written about it (summary, notes, fragment
   *  notes) and, only slightly, how connected it is and how often you've opened it. Kept subtle: the largest dot
   *  is about 1.6 times as wide as one you filed and never touched. */
  function nodeRadius(n) {
    if (n.type === 'fragment') return 1.1;
    const words = Number(n.mass) || 0, opens = Number(n.opens) || 0, d = Number(n.degree) || 0;
    const parts = Number(n.parts) || 0; // notes and highlights folded into this document
    const weight = Math.log2(1 + words / 40) + 0.2 * Math.log2(1 + opens) + 0.25 * Math.sqrt(d) + 0.3 * Math.sqrt(parts);
    return Math.min(3.2, 2 + 0.28 * weight);
  }

  // ---------- focus / fade ----------
  /** neighbours of the selected node (manual, part, and visible similar links) */
  function focusSet() {
    const id = activeId();
    if (!id) return null;
    const fc = S.focusCache;
    if (fc && fc.id === id && fc.links === S.links && fc.thr === S.threshold && fc.sim === S.showSim) return fc.set;
    const set = new Set([id]);
    for (const l of S.links) {
      if (!linkShown(l)) continue;
      const a = lid(l.source), b = lid(l.target);
      if (a === id) set.add(b); else if (b === id) set.add(a);
    }
    S.focusCache = { id, links: S.links, thr: S.threshold, sim: S.showSim, set };
    return set;
  }
  /** the selected dot and what it's joined to, worked out once a frame (only while a lit dot lets go) */
  function selectedSet() {
    if (S.selSet && S.selSet.frame === S.frame && S.selSet.id === S.selected) return S.selSet.set;
    const set = new Set([S.selected]);
    for (const l of S.links) { if (!linkShown(l)) continue; const a = lid(l.source), b = lid(l.target); if (a === S.selected) set.add(b); else if (b === S.selected) set.add(a); }
    S.selSet = { frame: S.frame, id: S.selected, set };
    return set;
  }
  const DIM = 0.2;
  function targetAlpha(n) {
    if (S.nodeFilter && !S.nodeFilter(n)) return DIM; // graph view filter (static/views.js)
    if (S.search) return S.matches.has(n.id) ? 1 : DIM;
    if (!inFocus(n) && S.selected !== n.id) return DIM;
    { // a subsection pointed at or picked (in a focused region): its papers lead, the region's others step back
      const sub = S.hoverSub ?? S.focusSub;
      if (sub != null && S.focusCluster != null && n.sub !== sub && S.selected !== n.id) return DIM;
    }
    const f = focusSet();
    if (!f || f.has(n.id)) return 1;
    if (!S.lit || !hold.fade) return DIM;
    const back = S.selected && S.nodes.has(S.selected) ? selectedSet() : null;  // how it is once the lit dot has let go
    const rest = back && !back.has(n.id) ? DIM : 1;
    return rest + (DIM - rest) * litLevel();
  }
  const GROW_MS = 260;  // a dot's lines reach their far ends in about a quarter of a second
  /** eased per-node alpha (150 ms), advanced once per frame in onRenderFramePre */
  let lastFrame = 0;
  function stepAlphas() {
    const now = performance.now();
    const dt = lastFrame ? Math.min(100, now - lastFrame) : 16;
    lastFrame = now;
    const rm = reducedMotion();
    const kf = rm ? 1 : 1 - Math.exp(-dt / 50); // ~95% in 150 ms
    let moving = false;
    for (const n of S.nodes.values()) {
      const t = targetAlpha(n);
      if (n.__a === undefined) n.__a = t;
      const d = t - n.__a;
      if (Math.abs(d) > 0.004) { n.__a += d * kf; moving = true; } else n.__a = t;
    }
    // lines fade in and out with their dots
    const level = litLevel();
    if (level < 1) moving = true;
    const onlyLit = (l) => !linkResting(l) && l !== S.hoverLink && !explained(l) && !(S.selected && (lid(l.source) === S.selected || lid(l.target) === S.selected));
    const from = activeId(), letting = holding() && hold.fade;
    // a region's name pointed at: its lines travel out the same way, from where its title is
    const cid = S.litRegion ?? (S.lit ? null : S.hoverRegion);
    const tag = cid == null ? null : (S.regionLabels || []).find((r) => r.cid === cid && r.box);
    const tx = tag ? (tag.box[0] + tag.box[2]) / 2 : 0, ty = tag ? (tag.box[1] + tag.box[3]) / 2 : 0;
    for (const l of S.links || []) {
      const t = !linkDrawn(l) ? 0 : level < 1 && onlyLit(l) ? level : 1;
      if (l.__v === undefined) l.__v = t;
      const d = t - l.__v;
      if (Math.abs(d) > 0.004) { l.__v += d * kf; moving = true; } else l.__v = t;
      // the dot's lines travel out from it to each connection, and back into it when you let go (growLines)
      const out = from != null && (lid(l.source) === from || lid(l.target) === from);
      // a resting line is there already: only the ones the region brings out travel
      const reg = cid != null && !out && inHotSection(l) && !linkResting(l);
      const want = ((out || reg) && !letting) || l === S.hoverLink || explained(l) ? 1 : 0;
      if (out && want) { l.__from = from; l.__fromR = null; }
      else if (reg && want && l.__fromR !== cid) {  // picked once, so the dots' float can't swap ends mid-way
        const a = l.source, b = l.target, ina = a.cluster === cid, inb = b.cluster === cid;
        // leaving the region: from its end inside; within it: from the end nearer the title
        const nearA = ina && inb && tag ? Math.hypot(a.x - tx, a.y - ty) <= Math.hypot(b.x - tx, b.y - ty) : ina;
        l.__from = nearA ? lid(a) : lid(b); l.__fromR = cid;
      }
      if (!want && l.__g <= 0) l.__fromR = null;
      if (l.__g === undefined) l.__g = want;
      if (l.__g !== want) {
        // the first frame after the map was still comes late: that step is capped so the line still starts at the
        // dot; later steps use the real frame time (capping every step made the lines crawl when frames are slow)
        const gdt = l.__gGoing ? Math.min(dt, 60) : Math.min(dt, 34);
        l.__gGoing = true;
        l.__g = rm ? want : want > l.__g ? Math.min(1, l.__g + gdt / GROW_MS) : Math.max(0, l.__g - gdt / FADE_MS);
        moving = true;
      } else l.__gGoing = false;
    }
    return moving;
  }
  // S.hidden: ids hidden outright by a neighbourhood focus (static/views.js); their links go too
  const nodeHidden = (id) => !!(S.hidden && S.hidden.has(id));
  /** The dot whose connections light up: the one under the pointer, else the one you clicked (selected). */
  function activeId() {
    // S.lit: the dot you last pointed at, kept while the pointer stays on or near it. The hit test alone
    // (S.hover) can drop for a frame with the pointer still (the dots' slow float, a hover card opening),
    // and the highlight would then flicker off under a pointer that hasn't moved.
    const hov = S.lit || (S.overMap !== false && S.hover);
    if (hov && !S.dragging && S.nodes.has(hov) && !nodeHidden(hov)) {
      const n = S.nodes.get(hov);
      if (n.type !== 'fragment') return hov;
    }
    return S.selected && S.nodes.has(S.selected) ? S.selected : null;
  }
  /** How lit the lit dot (or section) is: 1, or on its way down to 0 since the pointer left it. */
  const litLevel = () => (holding() && hold.fade ? 1 - Math.pow(Math.min(1, (performance.now() - hold.fade) / FADE_MS), 1.4) : 1);
  const touchesActive = (l) => { const id = activeId(); return !!id && (lid(l.source) === id || lid(l.target) === id); };
  const linkShown = (l) => !(S.hidden && (nodeHidden(lid(l.source)) || nodeHidden(lid(l.target))))
    && (l.kind !== 'similar' || (S.showSim && (l.top || touchesActive(l)) && (l.tree || l.score >= S.threshold)))
    && (l.kind !== 'cites' || S.showCites);
  // ---------- which lines are drawn while nothing is pointed at ----------
  // A library has several lines for the same two papers (you linked them, one cites the other, the AI joined them)
  // and many that run across the map from section to section. Drawn all at once they hide what the map shows, so
  // with View › Lines on "few" the resting map draws, inside each section only: your own links, then just enough of
  // the others (the strongest first) to join its papers, never two for one pair. Pointing at a dot, clicking it, or
  // pointing at a section's name fades in all of its lines.
  const LINE_RANK = { manual: 0, conflict: 1, question: 2, mention: 3, cites: 4, ai: 5, similar: 6 };
  const OWN_LINE = new Set(['manual', 'conflict', 'question', 'mention']);
  let restCache = null;
  function restingLines() {
    const c = restCache;
    if (c && c.links === S.links && c.n === S.links.length && c.nodes === S.nodes && c.clusters === S.clusters && c.thr === S.threshold
      && c.sim === S.showSim && c.cites === S.showCites && c.hidden === S.hidden) return c.set;
    const set = new Set(), up = new Map(), pairs = new Set();
    const root = (x) => { let r = x; while (up.has(r)) r = up.get(r); while (up.has(x)) { const nx = up.get(x); up.set(x, r); x = nx; } return r; };
    const list = [];
    for (const l of S.links) {
      if (!linkShown(l)) continue;
      if (l.kind === 'part') { set.add(l); continue; }
      const a = S.nodes.get(lid(l.source)), b = S.nodes.get(lid(l.target));
      if (!a || !b || (a.cluster >= 0 && b.cluster >= 0 && a.cluster !== b.cluster)) continue;  // from section to section
      if (l.kind === 'similar' && !l.top) continue;
      list.push(l);
    }
    const score = (l) => (Number.isFinite(l.score) ? l.score : 0);
    list.sort((p, q) => (LINE_RANK[p.kind] ?? 9) - (LINE_RANK[q.kind] ?? 9) || score(q) - score(p));
    for (const l of list) {
      const a = lid(l.source), b = lid(l.target), key = linkKey(a, b);
      if (pairs.has(key)) continue;
      const ra = root(a), rb = root(b);
      if (ra === rb && !OWN_LINE.has(l.kind)) continue;  // its ends are already joined
      pairs.add(key); set.add(l);
      if (ra !== rb) up.set(ra, rb);
    }
    restCache = { links: S.links, n: S.links.length, nodes: S.nodes, clusters: S.clusters, thr: S.threshold, sim: S.showSim, cites: S.showCites, hidden: S.hidden, set };
    return set;
  }
  const linkResting = (l) => linkShown(l) && (S.lines === 'all' || restingLines().has(l));
  const inHotSection = (l) => {
    const cid = S.litRegion ?? (S.lit ? null : S.hoverRegion);
    if (cid == null) return false;
    const a = S.nodes.get(lid(l.source)), b = S.nodes.get(lid(l.target));
    return !!(a && b && (a.cluster === cid || b.cluster === cid));
  };
  /** drawn now: a resting line, or one of the dot (or section) you're pointing at, clicked or dragging */
  const explained = (l) => !!S.explain && S.explain.key === linkKey(lid(l.source), lid(l.target));  // its explanation is open
  const linkDrawn = (l) => linkShown(l) && (linkResting(l) || touchesActive(l) || inHotSection(l) || explained(l) || S.hoverLink === l
    || !!(S.dragNode && (lid(l.source) === S.dragNode.id || lid(l.target) === S.dragNode.id)));
  /** drawn now, or still fading out */
  const linkOnMap = (l) => linkShown(l) && (linkDrawn(l) || l.__v > 0.01);
  function setLines(v) {
    S.lines = v === 'all' ? 'all' : 'few';
    LS.set('lines', S.lines);
    const el = $('#lines-mode'); if (el) el.value = S.lines;
    const b = $('#btn-lines'); if (b) b.setAttribute('aria-pressed', String(S.lines === 'all'));
    kick(400);
  }

  // ---------- redraw control: only animate while something is moving ----------
  let animUntil = 0;
  let frameMoving = false;  // something was still on its way when this frame started (onRenderFramePre)
  // ---------- motion: the layout is worked out out of sight, then shown as one smooth glide ----------
  // The live physics engine never runs (cooldownTicks 0). Whatever changes (the first load, a new paper, a dot you
  // drop, a setting), solveLayout() runs the forces to rest without drawing, and every dot glides from where it is
  // to where it ended up in one eased move. At rest a dot only floats: a slow, small drift around its spot, drawn
  // (like a hover card's nudge) without moving the dot itself, so it never wanders, jitters or builds up.
  const motion = { tween: null, raf: 0, lastKick: 0, restAt: 0 };
  // after a glide the float lasts a few seconds, then eases away to nothing and everything is still
  const FLOAT_HOLD = 5000, FLOAT_FADE = 4000;
  /** how strong the float is now: grows in with the glide, holds, then fades to 0 (and stays 0) */
  function floatLevel(now = performance.now()) {
    const tw = motion.tween;
    if (tw && !tw.quiet) return easeInOut(Math.min(1, (now - tw.t0) / tw.ms));
    if (!motion.restAt) return 0;
    const t = (now - motion.restAt - FLOAT_HOLD) / FLOAT_FADE;
    return t <= 0 ? 1 : t >= 1 ? 0 : 1 - easeInOut(t);
  }
  const easeInOut = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  /** Run the layout to rest without drawing it: the same forces, ticked here. */
  function solveLayout(startAlpha = 1) {
    const nodes = fg.graphData().nodes;
    const forces = ['link', 'charge', 'regions', 'collide'].map((k) => fg.d3Force(k)).filter(Boolean);
    const decay = 1 - Math.pow(0.001, 1 / 300), keep = 0.6, t0 = performance.now();
    let alpha = startAlpha;
    for (let i = 0; i < 500 && alpha > 0.002; i++) {
      alpha += (0 - alpha) * decay;
      for (const f of forces) f(alpha);
      for (const n of nodes) {
        if (n.fx != null) { n.x = n.fx; n.vx = 0; } else { n.vx *= keep; n.x += n.vx; }
        if (n.fy != null) { n.y = n.fy; n.vy = 0; } else { n.vy *= keep; n.y += n.vy; }
      }
      // a very large library on a slow computer: show what we have. Only a large one: a small map stopped early on a
      // busy computer came out half solved (a paper left outside its region), and that layout was kept
      if (nodes.length > 300 && performance.now() - t0 > 700) break;
    }
    const rf = fg.d3Force('regions');
    if (rf && rf.contain) rf.contain();  // every dot inside its own section's cloud, and out of the others
    const ec = fg.d3Force('edgeClear');
    if (ec && ec.settle) ec.settle();  // no dot left on a line that isn't its own (out of sight, so no jump)
    if (rf && rf.contain) rf.contain();
    // last: every section's papers evenly spaced over it, compact and in order; then any dot the even spacing
    // left on top of a line it isn't part of steps the shortest way off it (a dot on a line reads as connected)
    if (rf && rf.arrange) rf.arrange();
    if (ec && ec.settle) ec.settle();
    if (rf && rf.apart) rf.apart();  // and never one dot on another
    for (const n of nodes) { n.vx = 0; n.vy = 0; }
  }
  /** Hand the forces new dots and links now. The library passes new data on to them only a moment later, so a
   *  layout solved right after graphData() ran on the old dots (none, on the first load): the first map came out
   *  cramped, the view was framed around that, and the real layout then spread past the window's edges. */
  function syncForces(nodes, links) {
    nodes.forEach((n, i) => { n.index = i; if (!Number.isFinite(n.vx)) n.vx = 0; if (!Number.isFinite(n.vy)) n.vy = 0; });
    const lf = fg.d3Force('link');
    if (lf) lf.links([]);
    for (const k of ['hoverLift', 'link', 'charge', 'regions', 'collide', 'edgeClear']) {
      const f = fg.d3Force(k);
      if (f && f.initialize) f.initialize(nodes);
    }
    if (lf) lf.id((n) => n.id).links(links);
  }
  /** Work out the new layout from where the dots are resting now, and glide every dot there. */
  function relayout({ alpha = 0.4, ms = 1400, fit = false, hold = null } = {}) {
    if (!fg) return;
    const nodes = fg.graphData().nodes;
    // a new layout while the view is still being framed around the last one: frame this one instead
    if (motion.tween && motion.tween.fit && fitAnim) fit = true;
    const from = new Map();
    for (const n of nodes) {
      if (!Number.isFinite(n.x) || !Number.isFinite(n.y)) continue;
      from.set(n, [n.x, n.y]);
    }
    const rf = fg.d3Force('regions');
    if (rf && rf.relayout) rf.relayout();
    // hold: dot -> its spot as an offset from its region's middle. Those dots stay on that spot (a dot you placed,
    // on the spot you gave it) and the layout works around them: only the others move
    const held = [];
    if (rf && rf.regionAt) dropBadSpots(nodes, hold, rf);
    if (hold && hold.size && rf && rf.regionAnchorOf) {
      for (const [n, rel] of hold) {
        if (n.fx !== undefined) continue;
        const a = rf.regionAnchorOf(n), p = n.__home || [a.x + rel[0], a.y + rel[1]];
        if (!Number.isFinite(p[0]) || !Number.isFinite(p[1])) continue;
        n.fx = p[0]; n.fy = p[1]; n.vx = 0; n.vy = 0; held.push(n);
      }
    }
    solveLayout(alpha);
    for (const n of held) { n.x = n.fx; n.y = n.fy; n.fx = undefined; n.fy = undefined; }
    plan.gen++; planLabels();  // names take their places for where the dots are going, once
    const to = new Map();
    for (const n of nodes) if (Number.isFinite(n.x) && Number.isFinite(n.y)) to.set(n, [n.x, n.y]);
    for (const [n, p] of from) { n.x = p[0]; n.y = p[1]; }
    for (const [n, p] of to) if (!from.has(n)) { n.x = p[0]; n.y = p[1]; }
    rememberLayout(to);
    motion.tween = { from, to, t0: performance.now(), ms: Math.max(1, T(ms)), fit };
    if (fit) smoothFit(T(ms), 90, null, (n) => to.get(n));
    runMotion();
  }
  /** Spots kept from before that can't be right are let go, so the layout places those dots afresh. A kept spot
   *  far outside its dot's region, or on top of another dot's, was never left there by you or by a sound layout: Clean
   *  up used to pile the papers of a region lying in another one's disc onto that one's rim, and the pile was then
   *  kept (and, for dots you had placed, written over your pins) and came back on every load. A dot you placed keeps
   *  its place unless it sits on another placed dot or a subsection's paper (a drop never lands on a dot). */
  function dropBadSpots(nodes, hold, rf) {
    const spots = [];
    for (const n of nodes) {
      if (n.type === 'fragment' || n.fx !== undefined) continue;
      let p = null, kind = '';
      if (n.__home) { p = n.__home; kind = 'pin'; }
      else if (n.__slot) { p = rf.slotAt(n); kind = 'slot'; }
      else if (hold && hold.has(n)) {
        const a = rf.regionAnchorOf(n), own = n.cluster >= 0 ? rf.regionAt(n.cluster) : null, rel = hold.get(n);
        p = [a.x + rel[0], a.y + rel[1]]; kind = 'hold';
        // (well outside: a dot that stepped off a line may rest a little past its region's edge, and stays there)
        if (own && Math.hypot(rel[0], rel[1]) > own.r + 16) { hold.delete(n); continue; }
      }
      if (p && Number.isFinite(p[0]) && Number.isFinite(p[1])) spots.push({ n, x: p[0], y: p[1], r: nodeRadius(n), kind });
    }
    spots.sort((p, q) => p.x - q.x);
    const bad = new Set();
    for (let i = 0; i < spots.length; i++) {
      const a = spots[i];
      for (let j = i + 1; j < spots.length && spots[j].x - a.x < 8; j++) {
        const b = spots[j];
        if (Math.hypot(b.x - a.x, b.y - a.y) >= a.r + b.r + 0.5) continue;
        for (const [s, t] of [[a, b], [b, a]]) {
          if (s.kind === 'hold' || (s.kind === 'pin' && t.kind !== 'hold')) bad.add(s);
        }
      }
    }
    let unpinned = false;
    for (const s of bad) {
      if (s.kind === 'hold') { hold.delete(s.n); continue; }
      delete pins[s.n.id]; s.n.__userPin = false; delete s.n.__home; delete s.n.__pinRel; unpinned = true;
      if (hold) hold.delete(s.n);
    }
    if (unpinned) savePins();
  }
  function runMotion() { if (!motion.raf) motion.raf = requestAnimationFrame(motionFrame); }
  const floating = () => S.ambient && !reducedMotion() && document.visibilityState === 'visible' && floatLevel() > 0;
  function motionFrame(now) {
    motion.raf = 0;
    if (!fg) return;
    const tw = motion.tween;
    if (tw) {
      const t = Math.min(1, (now - tw.t0) / tw.ms), e = easeInOut(t);
      for (const [n, b] of tw.to) {
        if (n === S.dragNode) continue;
        const a = tw.from.get(n) || b;
        n.x = a[0] + (b[0] - a[0]) * e; n.y = a[1] + (b[1] - a[1]) * e;
      }
      if (t >= 1) {
        motion.tween = null;
        if (!tw.quiet) { motion.restAt = now; S.settledOnce = true; S.stops = (S.stops || 0) + 1; shapeHidden(); }
      }
      kick(60);
    } else if (floating() && now - motion.lastKick > 33) {
      motion.lastKick = now; kick(20);  // the float is slow: about 30 frames a second is plenty
    }
    if (motion.tween || floating() || S.dragging) runMotion();
    else kick(40);  // one last frame with the float at exactly 0, so every dot rests on its own spot
  }
  /** The float: where each dot is drawn, a fraction of a dot's width around its spot, on two slow waves with their
   *  own timing per dot (a fragment floats with its paper). Applied only while a frame draws. */
  let floatOn = false;
  const floatShifted = [];
  function applyFloat() {
    if (floatOn || !floating() || !fg) return;
    const t = performance.now() / 1000, ramp = floatLevel();
    floatShifted.length = 0;
    for (const n of S.nodes.values()) {
      if (n === S.dragNode || !Number.isFinite(n.x)) continue;
      const h = strHash(n.type === 'fragment' && n.parent ? n.parent : n.id);
      const p1 = 9 + (h % 5), p2 = 13 + ((h >> 3) % 6), ph = (h % 628) / 100, A = Math.min(0.32, 0.8 / (S.k || 1)) * ramp;  // under a pixel at any zoom
      const dx = A * (0.7 * Math.sin((2 * Math.PI * t) / p1 + ph) + 0.3 * Math.sin((2 * Math.PI * t) / p2 + 2 * ph));
      const dy = A * (0.7 * Math.cos((2 * Math.PI * t) / p2 + ph) + 0.3 * Math.sin((2 * Math.PI * t) / p1 + 3 * ph));
      n.x += dx; n.y += dy; n.__flx = dx; n.__fly = dy; floatShifted.push(n);
    }
    floatOn = true;
  }
  function removeFloat() {
    if (!floatOn) return;
    for (const n of floatShifted) { n.x -= n.__flx; n.y -= n.__fly; }
    floatShifted.length = 0; floatOn = false;
  }

  function kick(ms = 400) {
    animUntil = Math.max(animUntil, performance.now() + ms);
    if (fg) fg.autoPauseRedraw(false);
  }

  // ---------- signal pulses ("action potential") ----------
  const pulses = [];
  function firePulse(id) {
    if (!fg || reducedMotion() || !S.nodes.has(id)) return;
    pulses.length = 0;
    const now = performance.now();
    const first = new Set([id]);
    const hop1 = [];
    for (const l of S.links) {
      if (!linkShown(l) || l.kind === 'part') continue;
      const a = lid(l.source), b = lid(l.target);
      if (a !== id && b !== id) continue;
      const to = a === id ? b : a;
      hop1.push(to); first.add(to);
      pulses.push({ l, rev: a !== id, t0: now, dur: 700, alpha: 1 });
    }
    // one more hop, quieter
    let n2 = 0;
    for (const l of S.links) {
      if (n2 > 60) break;
      if (!linkDrawn(l) || l.kind === 'part') continue;
      const a = lid(l.source), b = lid(l.target);
      const fromA = hop1.includes(a) && !first.has(b), fromB = hop1.includes(b) && !first.has(a);
      if (!fromA && !fromB) continue;
      pulses.push({ l, rev: !fromA, t0: now + 560, dur: 700, alpha: 0.45 }); n2++;
    }
    if (pulses.length) kick(1400);
  }

  // ---------- ambient activity: occasional quiet signals along random fibres ----------
  S.ambient = LS.get('ambient', true);
  setInterval(() => {
    if (!fg || !S.ambient || reducedMotion() || document.visibilityState !== 'visible') return;
    // only while the map is coming to life after a change (the float's lifetime): then it is completely still
    if (typeof floatLevel === 'function' && floatLevel() < 0.5) return;
    if (pulses.length > 6) return;
    const pool = S.links.filter((l) => l.kind !== 'part' && linkDrawn(l));
    if (pool.length < 3) return;
    const burst = 1 + (Math.random() < 0.35 ? 1 : 0);
    const now = performance.now();
    for (let i = 0; i < burst; i++) {
      const l = pool[Math.floor(Math.random() * pool.length)];
      pulses.push({ l, rev: Math.random() < 0.5, t0: now + i * 220, dur: 1500 + Math.random() * 700, alpha: 0.38 });
    }
    kick(2600);
  }, 1300);

  // ---------- geometry ----------
  /** quadratic Bézier point; control point comes from force-graph's own curvature calc */
  /** Fibre-tract geometry: links inside a region bow toward the region's centre, links between
   *  regions sweep through the middle of the brain, so connections bundle like white-matter tracts. */
  function linkGeom(l, route = true) {
    // Circuit traces: every link is routed octilinearly (straight runs joined by one 45-degree
    // diagonal), like a trace on a circuit board. One bend: the diagonal is at one end or the other,
    // which end varies per link so parallel traces separate instead of sitting on top of each other.
    const s = l.source, t = l.target;
    if (!s || !t || s.x === undefined || t.x === undefined) return null;
    const k = S.k || 1;
    const sd = l.sPart ? partDot(s, l.sPart, k) : null, td = l.tPart ? partDot(t, l.tPart, k) : null;
    // a link that belongs to an attached note leaves from that note's red dot: first a short stub
    // pointing away from the paper (snapped to the nearest 45 degrees), then the usual trace, so it
    // never runs back across the paper's dot
    const stub = (d, host) => {
      if (!d) return null;
      const ang = Math.round(Math.atan2(d.y - host.y, d.x - host.x) / (Math.PI / 4)) * (Math.PI / 4), L = 7 / k;
      return { x: d.x + Math.cos(ang) * L, y: d.y + Math.sin(ang) * L };
    };
    const ss = stub(sd, s), ts = stub(td, t);
    const x0 = ss ? ss.x : s.x, y0 = ss ? ss.y : s.y, x1 = ts ? ts.x : t.x, y1 = ts ? ts.y : t.y;
    const dx = x1 - x0, dy = y1 - y0, ax = Math.abs(dx), ay = Math.abs(dy);
    const sx = Math.sign(dx) || 1, sy = Math.sign(dy) || 1;
    if (l.__split === undefined) l.__split = strHash(l.kind + linkKey(lid(s), lid(t))) % 2;
    const f = l.__split;
    let pts;
    if (ax >= ay) {
      const run = ax - ay, a = x0 + sx * run * f;
      pts = [x0, y0, a, y0, a + sx * ay, y1, x1, y1];
    } else {
      const run = ay - ax, a = y0 + sy * run * f;
      pts = [x0, y0, x0, a, x1, a + sy * ax, x1, y1];
    }
    if (route && l.kind !== 'part' && !S.noRoute && l.__shape) {
      // a shape picked when you dropped a dot on this trace (rerouteFor): the same simple shape, from wherever
      // its ends are now. Nothing changes a trace's shape on its own, so traces never jump
      const sh = traceShapes(x0, y0, x1, y1, f)[l.__shape];
      if (sh) pts = sh;
    }
    if (sd) pts.unshift(sd.x, sd.y);
    if (td) pts.push(td.x, td.y);
    const seg = [];
    let total = 0;
    for (let i = 0; i + 3 < pts.length; i += 2) { const d = Math.hypot(pts[i + 2] - pts[i], pts[i + 3] - pts[i + 1]); seg.push(d); total += d; }
    return { x0: pts[0], y0: pts[1], x1: pts[pts.length - 2], y1: pts[pts.length - 1], pts, seg, total: total || 1, sd, td };
  }
  /** The dots on the map this frame, in a coarse grid, so a trace can find the dots near it quickly. */
  const traceGrid = { frame: -1, cell: 40, map: new Map() };
  function dotsNear(x0, y0, x1, y1) {
    const G = traceGrid;
    if (G.frame !== S.frame) {
      G.frame = S.frame; G.map.clear();
      for (const n of S.nodes.values()) {
        if (n.type === 'fragment' || !Number.isFinite(n.x) || !Number.isFinite(n.y) || nodeHidden(n.id)) continue;
        const key = Math.floor(n.x / G.cell) + ',' + Math.floor(n.y / G.cell);
        (G.map.get(key) || G.map.set(key, []).get(key)).push(n);
      }
    }
    const out = [], pad = 12;
    for (let cx = Math.floor((x0 - pad) / G.cell); cx <= Math.floor((x1 + pad) / G.cell); cx++)
      for (let cy = Math.floor((y0 - pad) / G.cell); cy <= Math.floor((y1 + pad) / G.cell); cy++) {
        const b = G.map.get(cx + ',' + cy); if (b) out.push(...b);
      }
    return out;
  }
  const segDist2 = (P, x, y) => {
    let best = Infinity;
    for (let i = 0; i + 3 < P.length; i += 2) {
      const ax = P[i], ay = P[i + 1], vx = P[i + 2] - ax, vy = P[i + 3] - ay, L2 = vx * vx + vy * vy;
      let t = L2 ? ((x - ax) * vx + (y - ay) * vy) / L2 : 0;
      t = t < 0 ? 0 : t > 1 ? 1 : t;
      const dx = x - ax - vx * t, dy = y - ay - vy * t, d2 = dx * dx + dy * dy;
      if (d2 < best) best = d2;
    }
    return best;
  };
  /** The trace's other octilinear shapes between the same two ends: the diagonal earlier or later along it, or
   *  split in two around a straight middle. */
  function traceShapes(x0, y0, x1, y1, f) {
    const dx = x1 - x0, dy = y1 - y0, ax = Math.abs(dx), ay = Math.abs(dy), sx = Math.sign(dx) || 1, sy = Math.sign(dy) || 1;
    const out = [];
    // the nearest alternatives to its own shape first, so a trace that has to move changes as little as it can
    const splits = [f, ...[0, 0.15, 0.3, 0.5, 0.7, 0.85, 1].sort((a, b) => Math.abs(a - f) - Math.abs(b - f))];
    if (ax >= ay) {
      const run = ax - ay;
      for (const q of splits) { const a = x0 + sx * run * q; out.push([x0, y0, a, y0, a + sx * ay, y1, x1, y1]); }
      for (const q of [0.5, 0.25, 0.75]) { const d = ay * q; out.push([x0, y0, x0 + sx * d, y0 + sy * d, x0 + sx * (d + run), y0 + sy * d, x1, y1]); }
    } else {
      const run = ay - ax;
      for (const q of splits) { const a = y0 + sy * run * q; out.push([x0, y0, x0, a, x1, a + sy * ax, x1, y1]); }
      for (const q of [0.5, 0.25, 0.75]) { const d = ax * q; out.push([x0, y0, x0 + sx * d, y0 + sy * d, x0 + sx * d, y0 + sy * (d + run), x1, y1]); }
    }
    return out;
  }
  /** The shape a trace should take: its own (0) when that misses every dot that isn't one of its ends, else the
   *  nearest of its other simple shapes that does (always three straight runs, the same length), else its own. */
  function pickShape(l) {
    const g = linkGeom(l, false);
    if (!g) return 0;
    const P0 = g.sd ? g.pts.slice(2) : g.pts.slice(), P = g.td ? P0.slice(0, -2) : P0;
    const x0 = P[0], y0 = P[1], x1 = P[P.length - 2], y1 = P[P.length - 1];
    const near = dotsNear(Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1))
      .filter((d) => d !== l.source && d !== l.target);
    if (!near.length) return 0;
    const clear = (Q, slack) => near.every((d) => segDist2(Q, d.x, d.y) >= (nodeRadius(d) + slack) ** 2);
    if (clear(P, 1.2)) return 0;
    const shapes = traceShapes(x0, y0, x1, y1, l.__split);
    for (let i = 1; i < shapes.length; i++) if (clear(shapes[i], 2.2)) return i;
    return 0;
  }
  /** You dropped dot n: the traces that now run under it, and its own, take a shape that misses the dots (once,
   *  right as you drop it). Every other trace keeps its shape. */
  function rerouteFor(n) {
    if (S.noRoute || !n) return;
    traceGrid.frame = -1;  // where the dots are now
    const r = nodeRadius(n) + 1.2;
    for (const l of S.links || []) {
      if (l.kind === 'part' || !linkShown(l) || typeof l.source !== 'object') continue;
      const own = l.source === n || l.target === n;
      if (!own) {
        const g = linkGeom(l);
        if (!g || segDist2(g.pts, n.x, n.y) >= r * r) continue;  // doesn't run under it
      }
      l.__shape = pickShape(l);
    }
    traceGrid.frame = -1;
  }
  /** The layout has come to rest: lines that aren't drawn (so nothing is seen to jump) take a shape that misses the
   *  dots, for when they appear. */
  function shapeHidden() {
    if (S.noRoute) return;
    traceGrid.frame = -1;
    const until = performance.now() + 60;
    for (const l of S.links || []) {
      if (l.kind === 'part' || l.__shape || typeof l.source !== 'object' || !linkShown(l) || linkDrawn(l)) continue;
      l.__shape = pickShape(l);
      if (performance.now() > until) break;
    }
    traceGrid.frame = -1;
  }
  function updateCentroids() {
    const sums = new Map(); let ax = 0, ay = 0, an = 0;
    for (const n of S.nodes.values()) {
      if (n.x === undefined || n.type === 'fragment') continue;
      ax += n.x; ay += n.y; an++;
      if (n.cluster === undefined || n.cluster < 0) continue;
      const v = sums.get(n.cluster) || { x: 0, y: 0, n: 0 };
      v.x += n.x; v.y += n.y; v.n++; sums.set(n.cluster, v);
    }
    const cen = new Map();
    for (const [cid, v] of sums) cen.set(cid, { x: v.x / v.n, y: v.y / v.n });
    cen.all = an ? { x: ax / an, y: ay / an } : null;
    S.centroids = cen;
  }
  /** point and direction at fraction t along a trace */
  const bz = (g, t) => {
    let want = Math.max(0, Math.min(1, t)) * g.total;
    for (let i = 0; i < g.seg.length; i++) {
      const L = g.seg[i];
      if (want <= L || i === g.seg.length - 1) {
        const u = L ? Math.min(1, want / L) : 0, p = g.pts;
        return { x: p[2 * i] + (p[2 * i + 2] - p[2 * i]) * u, y: p[2 * i + 1] + (p[2 * i + 3] - p[2 * i + 1]) * u };
      }
      want -= L;
    }
    return { x: g.x1, y: g.y1 };
  };
  const bzD = (g, t) => {
    let want = Math.max(0, Math.min(1, t)) * g.total;
    for (let i = 0; i < g.seg.length; i++) {
      if (want <= g.seg[i] || i === g.seg.length - 1) { const p = g.pts; return { x: p[2 * i + 2] - p[2 * i], y: p[2 * i + 3] - p[2 * i + 1] }; }
      want -= g.seg[i];
    }
    return { x: g.x1 - g.x0, y: g.y1 - g.y0 };
  };
  /** trace path, trimmed by r0/r1 at the ends so it meets the soma's edge */
  /** part: {f, fromEnd} draws only the first fraction f of the trace's length, starting at its end if fromEnd (a line
   *  on its way out from a dot, or back into it). */
  function tracePath(ctx, g, r0, r1, part = null) {
    let p = g.pts.slice();
    const trim = (ia, ib, r) => {
      const dx = p[ib] - p[ia], dy = p[ib + 1] - p[ia + 1], d = Math.hypot(dx, dy);
      if (d > r) { p[ia] += (dx / d) * r; p[ia + 1] += (dy / d) * r; }
    };
    trim(0, 2, r0); trim(p.length - 2, p.length - 4, r1);
    if (part) {
      if (part.fromEnd) { const q = []; for (let i = p.length - 2; i >= 0; i -= 2) q.push(p[i], p[i + 1]); p = q; }
      let total = 0;
      for (let i = 2; i < p.length; i += 2) total += Math.hypot(p[i] - p[i - 2], p[i + 1] - p[i - 1]);
      let left = total * Math.max(0, Math.min(1, part.f));
      const q = [p[0], p[1]];
      for (let i = 2; i < p.length && left > 0; i += 2) {
        const d = Math.hypot(p[i] - p[i - 2], p[i + 1] - p[i - 1]);
        if (d <= left) { q.push(p[i], p[i + 1]); left -= d; continue; }
        const u = left / d;
        q.push(p[i - 2] + (p[i] - p[i - 2]) * u, p[i - 1] + (p[i + 1] - p[i - 1]) * u);
        left = 0;
      }
      p = q;
    }
    ctx.moveTo(p[0], p[1]);
    for (let i = 2; i < p.length; i += 2) ctx.lineTo(p[i], p[i + 1]);
  }

  function strHash(s) { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; }

  function linkStyle(l, resting = false) {
    const a = l.source, b = l.target;
    const fa = a.__a ?? 1, fb = b.__a ?? 1;
    const lit = !resting && touchesActive(l);  // a connection of the dot under the pointer (or the one you clicked)
    const level = lit ? (S.lit != null ? litLevel() : 1) : 0, both = Math.min(fa, fb);
    let dim = both + (1 - both) * level;
    if (S.search) dim = both;
    const focus = S.hoverLink || (S.explain && !$('#explain').hidden ? 'explained' : null);
    const mine = focus && (S.hoverLink ? S.hoverLink === l : explained(l));
    if (lit && focus && !mine) dim *= 1 - 0.7 * level;  // one of them is pointed at (or explained): the others step back
    if (mine) dim = 1;
    const h = mine ? 1 : level, mix = (x, y) => y + (x - y) * h;  // pointed at, and not
    if (l.__v !== undefined) dim *= l.__v;
    // long fibres recede a little, like depth in tissue
    const len = Math.hypot(b.x - a.x, b.y - a.y) || 0;
    const depth = Math.max(0.45, Math.min(1, 1.25 - len / 320));
    if (l.kind === 'part') return { col: C.ink, a: 0.45 * dim, w: 0.5 };
    if (l.kind === 'manual') return { col: C.red, a: mix(1, 0.8) * dim, w: mix(1.1, 0.8) };
    if (l.kind === 'mention') return { col: C.red, a: mix(0.9, 0.45) * dim * depth, w: mix(0.9, 0.6) };
    if (l.kind === 'cites') return { col: C.ink, a: mix(0.9, 0.4) * dim * depth, w: mix(0.8, 0.5) };
    if (l.kind === 'question') return { col: C.violet, a: mix(1, l.verdict === 'related' ? 0.4 : 0.7) * dim, w: mix(1, 0.7) };
    if (l.kind === 'conflict') return { col: C.ochre, a: mix(1, 0.85) * dim, w: mix(1.1, 0.8), dash: true };
    // a connection your AI found (not one you drew): quiet and dashed, so the red lines stay yours
    if (l.kind === 'ai') return { col: C.machine, a: mix(0.95, 0.5) * dim * depth, w: mix(0.8, 0.55), dash: true };
    const span = Math.max(1e-3, 1 - S.threshold);
    const sa = 0.22 + 0.4 * Math.min(1, Math.max(0, (l.score - S.threshold) / span));
    return { col: C.machine, a: mix(0.95, sa) * dim * depth, w: mix(0.8, 0.5) };
  }

  /** Hairline fibres: a single fine stroke along the curve. Width is fixed in screen pixels so
   *  zooming in reveals structure instead of thickening lines. */
  function drawLink(l, ctx, k) {
    const s0 = l.source, t0 = l.target, V = S.cull;
    if (V && s0 && t0 && ((s0.x < V[0] && t0.x < V[0]) || (s0.x > V[2] && t0.x > V[2]) || (s0.y < V[1] && t0.y < V[1]) || (s0.y > V[3] && t0.y > V[3]))) return;  // off screen
    const g = linkGeom(l);
    if (!g) return;
    const far = farLevel(k);
    if (S.probeLink) S.probeLink(l, g);  // tests: what each trace looks like as it's drawn
    const st = linkStyle(l);
    if (far < 1) st.a *= far;
    if (st.a <= 0.01) return;
    // traces end exactly on the edge of the drawn dot (same radius drawNode uses at this zoom), so
    // they meet it flush and on its centre line; the red note-dots are drawn on top of them
    const r0 = g.sd ? g.sd.r : drawnRadius(l.source, k), r1 = g.td ? g.td.r : drawnRadius(l.target, k);
    if (Math.hypot(g.x1 - g.x0, g.y1 - g.y0) <= r0 + r1) return;
    const grow = l.__g ?? 1, growing = grow < 0.999 && l.__from != null && !reducedMotion();
    if (growing && linkResting(l) && l.kind !== 'part') {  // a line that's always there: its resting look underneath
      const rs = linkStyle(l, true);
      if (far < 1) rs.a *= far;
      if (rs.a > 0.01) {
        ctx.beginPath(); tracePath(ctx, g, r0, r1); ctx.lineJoin = 'miter';
        ctx.strokeStyle = rgba(rs.col, rs.a); ctx.lineWidth = rs.w / k;
        if (rs.dash) ctx.setLineDash([3 / k, 2.5 / k]);
        ctx.stroke();
        if (rs.dash) ctx.setLineDash([]);
      }
    } else if (growing && grow <= 0.001) return;
    ctx.beginPath();
    tracePath(ctx, g, r0, r1, growing ? { f: 1 - (1 - grow) ** 3, fromEnd: lid(l.target) === l.__from } : null);
    ctx.lineJoin = 'miter';
    ctx.strokeStyle = rgba(st.col, st.a);
    ctx.lineWidth = st.w / k;
    // disagreements between papers are dashed, so they read as a warning rather than a connection
    if (st.dash) ctx.setLineDash([3 / k, 2.5 / k]);
    ctx.stroke();
    if (st.dash) ctx.setLineDash([]);
    // tiny vias where the trace bends
    if (growing) return;  // the vias and the arrow once it's all there
    if (k > 5 && l.kind !== 'part') {
      const vr = 0.7 / k;
      ctx.fillStyle = rgba(st.col, Math.min(1, st.a * 1.3));
      for (let i = 2; i < g.pts.length - 2; i += 2) ctx.fillRect(g.pts[i] - vr, g.pts[i + 1] - vr, 2 * vr, 2 * vr);
    }
    if (l.kind === 'cites') drawCiteArrow(l, g, ctx, k, st);
  }
  /** citations are directed: a small arrowhead just outside the cited paper's soma */
  function drawCiteArrow(l, g, ctx, k, st) {
    const chord = g.total;
    const r = drawnRadius(l.target, k) + 1.5 / k;
    if (chord < r * 3) return;
    const t = Math.max(0.5, 1 - r / chord);
    const p = bz(g, t), d = bzD(g, t), dl = Math.hypot(d.x, d.y) || 1;
    const ux = d.x / dl, uy = d.y / dl, size = 3.6 / k, half = 1.5 / k;
    ctx.beginPath();
    ctx.moveTo(p.x, p.y);
    ctx.lineTo(p.x - ux * size - uy * half, p.y - uy * size + ux * half);
    ctx.lineTo(p.x - ux * size + uy * half, p.y - uy * size - ux * half);
    ctx.closePath();
    ctx.fillStyle = rgba(st.col, Math.min(1, st.a * 1.4));
    ctx.fill();
  }

  // ---------- regions ----------
  // No outlines or fills: the layout's grouping shows the structure. Each section's name sits right above its own
  // papers, measured from where they rest (not their float), so it reads as theirs and holds still.
  function drawRegions(ctx, k) {
    S.regionLabels = [];
    if (!S.clusters || !S.clusters.length) return;
    const rf = fg && fg.d3Force('regions');
    const groups = new Map();
    for (const n of S.nodes.values()) {
      if (n.cluster === undefined || n.cluster < 0 || n.x === undefined || n.type === 'fragment' || nodeHidden(n.id)) continue;
      if (!groups.has(n.cluster)) groups.set(n.cluster, []);
      groups.get(n.cluster).push(n);
    }
    for (const [cid, mem] of groups) {
      const info = S.clusters.find((c) => c.id === cid);
      if (!info || !info.label) continue;
      if (mem.length < 2 && !info.topic) continue;  // a region you made is named even with one paper drawn
      const b = sectionSpan(mem, rf && rf.regionAt ? rf.regionAt(cid) : null);
      // count: the papers drawn in this region (app/regions.py apply), not its notes or a shared paper drawn elsewhere
      S.regionLabels.push({ cid, ...b, label: info.label, size: mem.length, count: info.count != null ? info.count : mem.length });
    }
    S.regionLabels.sort((a, b) => b.size - a.size);
  }
  /** The box its papers fill, from where they rest. A dot dragged well out of its section doesn't take the name along. */
  function atRest(n) {  // without its float, or the step aside it takes for a hover card
    const dx = (floatOn ? n.__flx || 0 : 0) + (shiftOn ? n.__dx || 0 : 0), dy = (floatOn ? n.__fly || 0 : 0) + (shiftOn ? n.__dy || 0 : 0);
    return [n.x - dx, n.y - dy];
  }
  function sectionSpan(mem, a, posOf = null) {
    const at = (n) => (posOf && posOf(n)) || atRest(n);
    let use = a && Number.isFinite(a.x) ? mem.filter((n) => { const p = at(n); return Math.hypot(p[0] - a.x, p[1] - a.y) <= a.r * 1.5; }) : mem;
    if (!use.length) use = mem;
    let x0 = Infinity, x1 = -Infinity, top = Infinity, bottom = -Infinity;
    for (const n of use) {
      const [x, y] = at(n);  // their centres: a dot's drawn size changes with the zoom, and the name would creep
      x0 = Math.min(x0, x); x1 = Math.max(x1, x); top = Math.min(top, y); bottom = Math.max(bottom, y);
    }
    return { x: (x0 + x1) / 2, x0, x1, top, bottom };
  }
  function regionName(label) { return label ? label.charAt(0).toUpperCase() + label.slice(1) : ''; }
  /** Words into at most `max` lines no wider than `w` (the last one cut with an ellipsis if it must be, unless `cut`
   *  is false: then a word longer than the width stays whole). */
  function wrapWords(ctx, text, w, max, cut = true) {
    const words = String(text).split(/\s+/).filter(Boolean), lines = [];
    let cur = '';
    for (let i = 0; i < words.length; i++) {
      const t = cur ? cur + ' ' + words[i] : words[i];
      if (!cur || ctx.measureText(t).width <= w) { cur = t; continue; }
      lines.push(cur); cur = words[i];
      if (lines.length === max - 1) { cur = words.slice(i).join(' '); break; }
    }
    if (cur) lines.push(cur);
    // never a joining word ("&", "and", "of") alone on a line: it goes with the line before (a hair wider) or after
    if (!cut) for (let i = lines.length - 1; i >= 0 && lines.length > 1; i--) {
      if (!/^(&|and|or|of|for|in|on|to|the|a|an|with|via|by|at)$/i.test(lines[i])) continue;
      if (i > 0) { lines[i - 1] += ' ' + lines[i]; lines.splice(i, 1); } else { lines[1] = lines[0] + ' ' + lines[1]; lines.shift(); }
    }
    // two lines of about the same length, never one word left over
    if (max === 2 && lines.length === 2) {
      const width = (t) => ctx.measureText(t).width;
      let best = Math.max(width(lines[0]), width(lines[1]));
      for (let i = 1; i < words.length; i++) {
        const a = words.slice(0, i).join(' '), b = words.slice(i).join(' '), m = Math.max(width(a), width(b));
        if (m < best) { best = m; lines[0] = a; lines[1] = b; }
      }
    }
    const last = lines.length - 1;
    if (cut && last >= 0 && ctx.measureText(lines[last]).width > w) {
      let t = lines[last];
      while (t.length > 1 && ctx.measureText(t + '…').width > w) t = t.slice(0, -1);
      lines[last] = t.trimEnd() + '…';
    }
    return lines;
  }
  // Screen pixels. A section's name is set in two sizes: the words that lead up to it small and upright, and what it's
  // about large in the display italic ("Ab Initio" / "Collision Theory"). Under it runs a trace from the logo: along
  // the name, a 45-degree bend, and a ring over the section's papers.
  const LEAD_PX = 13.5, HEAD_PX = 23, LEAD_LINE = 16, HEAD_LINE = 25, TITLE_MAX_W = 230;
  const TITLE_GAP = 31;  // from the top dot's centre up to the bottom of the words: the trace's room
  const LEAD_FONT = `400 ${LEAD_PX}px "Newsreader", Georgia, serif`, HEAD_FONT = `italic 500 ${HEAD_PX}px "Newsreader", Georgia, serif`;
  const NUM_FONT = '600 10px "Archivo", -apple-system, "Segoe UI", sans-serif', NUM_GAP = 5;
  const RING_R = 2.6, RING_AT = 15;  // the ring at the trace's end, and how far above the top dot's centre it sits
  const measureCtx = document.createElement('canvas').getContext('2d');
  // How a name is set. A region's: as above (two lead lines at most, the head on one). A subsection's: the same two
  // faces a step smaller, and never cut off: the lead may take three lines and the head two, a long word stays whole.
  const REGION_TITLE = { lead: LEAD_FONT, head: HEAD_FONT, leadLine: LEAD_LINE, headLine: HEAD_LINE, headPx: HEAD_PX, maxW: TITLE_MAX_W, leadMax: 2, headMax: 1, cut: true };
  const SUB_LEAD_PX = 11.5, SUB_HEAD_PX = 16.5;
  const SUB_TITLE = { lead: `400 ${SUB_LEAD_PX}px "Newsreader", Georgia, serif`, head: `italic 500 ${SUB_HEAD_PX}px "Newsreader", Georgia, serif`,
    leadLine: 13.5, headLine: 19, headPx: SUB_HEAD_PX, maxW: 170, leadMax: 3, headMax: 2, cut: false };
  /** A section's name broken into lines and measured, in screen pixels: the same at every zoom. `spec`: how it's
   *  set (REGION_TITLE, or SUB_TITLE for a subsection's name; maxW may be narrowed for the room it has). */
  function titleText(label, size, spec = REGION_TITLE) {
    // a folder's "(final versions after review)" is a detail the map leaves to the Regions list: its title was "…after Review)"
    const bare = String(label || '').replace(/\s*\([^()]*\)\s*$/, '').trim() || String(label || '');
    const c = measureCtx, words = regionName(bare).split(/\s+/).filter(Boolean);
    if ('fontStretch' in c) c.fontStretch = 'normal';
    // what it's about: the last word, with the one before it when the last is short ("Collision Theory"), but never
    // starting on a joining word ("ML Surrogates for" / "CRMs")
    const n = words.length, small = /^(a|an|and|&|as|at|by|for|from|in|of|on|or|the|to|using|via|with)$/i;
    let cut = Math.max(0, n - 1);
    if (n > 1 && words[n - 1].length <= 6 && !small.test(words[n - 2]) && words[n - 2].length <= 10) cut = n - 2;
    const lines = [];
    c.font = spec.lead;
    if (cut > 0) for (const t of wrapWords(c, words.slice(0, cut).join(' '), spec.maxW, spec.leadMax, spec.cut)) lines.push({ t, w: c.measureText(t).width, head: false });
    c.font = spec.head;
    const heads = wrapWords(c, regionName(words.slice(cut).join(' ')), spec.maxW, spec.headMax, spec.cut);
    for (const t of heads.length ? heads : ['']) lines.push({ t, w: c.measureText(t).width, head: true });
    lines[lines.length - 1].num = true;  // the paper count, small, after the last line
    c.font = NUM_FONT;
    const num = String(size), wNum = c.measureText(num).width;
    const w = Math.max(...lines.map((x) => (x.num ? x.w + NUM_GAP + wNum : x.w)));
    const h = lines.reduce((t, x) => t + (x.head ? spec.headLine : spec.leadLine), 0);
    return { key: label + '|' + size, lines, num, wNum, w, h, spec };
  }
  /** One line of a name set by titleText, its top at y: the map's colour round the letters (so no line or name under
   *  it shows through) at `solid`, the words at `a`, and the red paper count after the last line. Returns the next
   *  line's top. Region names and subsection names are drawn by the same code. */
  function titleLine(ctx, t, line, x0, y, solid, a, ink) {
    const sp = t.spec, lh = line.head ? sp.headLine : sp.leadLine, base = y + lh * 0.78;
    ctx.font = line.head ? sp.head : sp.lead;
    if ('fontStretch' in ctx) ctx.fontStretch = 'normal';
    ctx.globalAlpha = solid;
    ctx.lineWidth = 4; ctx.strokeStyle = rgba(C.ground, 0.95);
    ctx.strokeText(line.t, x0, base);
    ctx.globalAlpha = a;
    ctx.fillStyle = ink; ctx.fillText(line.t, x0, base);
    if (line.num) {
      ctx.font = NUM_FONT;
      ctx.fillStyle = C.red; ctx.fillText(t.num, x0 + line.w + NUM_GAP, base - sp.headPx * 0.38);
    }
    return y + lh;
  }
  /** Draw in screen pixels: type keeps one size and crisp, even spacing whatever the zoom (text scaled along with
   *  the map is re-spaced at every zoom step, and shimmers). draw() gets (x, y) on the map -> [x, y] on screen. */
  function onScreenPx(ctx, draw) {
    const tf = ctx.getTransform(), d = window.devicePixelRatio || 1;
    ctx.save();
    ctx.setTransform(d, 0, 0, d, 0, 0);
    try { draw((x, y) => [(tf.a * x + tf.e) / d, (tf.d * y + tf.f) / d]); } finally { ctx.restore(); }
  }
  // How big the section names are. Full size from plan.titleK up; below that they shrink with the map, so zoomed out
  // the whole picture keeps the arrangement it has at the whole-map view; never smaller than TITLE_MIN, under which
  // a name that would cover another, or another section's papers, steps out instead. With many sections the names
  // start smaller (titleFit), and the layout keeps room for them at that size (compactRegions).
  const TITLE_MIN = 0.62;
  const titleFit = (sections) => Math.max(0.68, Math.min(1, 1 - (sections - 8) * 0.027));
  /** Zoomed so far out that names reach over other sections' papers, the papers step back and the names lead, as on
   *  an atlas: 1 up close, down to 0.28. */
  const farLevel = (k) => (plan.crowdK > 0 ? Math.max(0.28, Math.min(1, 0.28 + 0.72 * (k / plan.crowdK - 0.6) / 0.4)) : 1);
  const titleScale = (k) => Math.max(TITLE_MIN, Math.min(1, k / (plan.titleK || 1e-6)));
  let labelDt = 0, labelClock = 0;  // time since the last frame, for names fading in and out
  const easeTo = (v, t) => (reducedMotion() || Math.abs(t - v) < 0.01 ? t : v + (t - v) * (1 - Math.exp(-labelDt / 70)));
  /** Section names: the display face, centred right above the section's papers, two even lines at most, with the
   *  paper count small after it. A name is fixed to its section: one size, one place and the same line breaks at
   *  every zoom and wherever you pan. Where two would overlap (zoomed far out) the smaller section's fades out. The
   *  map's own colour sits behind the words, so no line runs through them. Pointing at it (or at a dot in the
   *  section) draws a red rule under it; click to focus the section. */
  function drawRegionLabels(ctx, k) {
    if (!S.regionLabels) return;
    const focused = S.focusCluster;
    const hoverNode = (S.lit && S.nodes.get(S.lit)) || (S.hover && S.nodes.get(S.hover));
    const hot = S.dropRegion != null ? S.dropRegion : S.litRegion != null ? S.litRegion : hoverNode ? hoverNode.cluster : S.hoverRegion != null ? S.hoverRegion : null;
    const sc = titleScale(k), W = graphW() / sc, H = graphH() / sc, px = sc / k;
    S.titlePx = HEAD_PX * sc;  // a region name's size on screen now (for the tests: a subsection's is smaller)
    onScreenPx(ctx, (at0) => {
      const at = (x, y) => { const q = at0(x, y); return [q[0] / sc, q[1] / sc]; };
      ctx.scale(sc, sc);  // everything below is in the names' own pixels
      for (const r of S.regionLabels) {
        r.box = null;
        const key = r.label + '|' + r.count;  // the papers drawn in this region (app/regions.py apply)
        let t = plan.titles.get(r.cid);
        if (!t || t.key !== key) plan.titles.set(r.cid, t = { ...titleText(r.label, r.count), minK: t ? t.minK : 0, a: t ? t.a : 1 });
        t.shown = k >= t.minK * (t.shown ? 0.97 : 1);
        // focused on one section, the others' names stay, quieter: a click on one goes straight to it
        const isHot = r.cid === hot || r.cid === focused, stepBack = isHot ? 0 : S.selected || S.search || focused != null ? 1 : hot != null || S.lit ? litLevel() : 0;
        const want = !t.shown ? 0 : 1 - 0.6 * stepBack, solid = easeTo(t.solid ?? (t.shown ? 1 : 0), t.shown ? 1 : 0);
        t.a = easeTo(t.a ?? want, want); t.solid = solid;
        if (t.a !== want || t.solid !== (t.shown ? 1 : 0)) kick(60);
        if (t.a < 0.02) continue;
        // focused with its subsections' names showing: it rises over them, so the top row's names stay over their papers
        const lift = r.cid === focused ? Math.max(subTopLift(r.cid, k), subNeed.get(r.cid) || 0) / sc * subLift(r.cid) : 0;
        const [cx, top0] = at(r.x, r.top), top = top0 - lift, y0 = top - TITLE_GAP - t.h, x0 = cx - t.w / 2;
        if (x0 > W || x0 + t.w < 0 || y0 > H || top < 0) continue;  // off screen
        const rTop = r.top - lift * px;
        r.box = [r.x - (t.w / 2 + 4) * px, rTop - (TITLE_GAP + t.h + 2) * px, r.x + (t.w / 2 + 4) * px, rTop - (RING_AT - RING_R - 2) * px];
        const hotTo = r.cid === focused ? 1 : isHot ? litLevel() : 0;
        t.hot = easeTo(t.hot || 0, hotTo);
        if (t.hot !== hotTo) kick(60);
        ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic'; ctx.lineJoin = 'round'; ctx.lineCap = 'butt';
        // the words, left-aligned over the section's middle
        let y = y0;
        for (const line of t.lines) {
          ctx.globalAlpha = t.solid;  // the backing stays solid when the name dims, so a lit line never strikes it out
          if (farLevel(k) === 1) {  // (over receded papers, only a halo)
            ctx.font = line.head ? t.spec.head : t.spec.lead;
            glowText(ctx, line.t, x0, y + (line.head ? t.spec.headLine : t.spec.leadLine) * 0.78, 6);
          }
          y = titleLine(ctx, t, line, x0, y, t.solid, t.a, line.head ? C.ink : C.ink2);
        }
        // the trace: along the name, one 45-degree bend, and the ring over the papers
        const ry = top - RING_AT, ly = y + 4, drop = Math.max(4, ry - ly);
        const ex = Math.max(x0 + drop + 14, cx), bx = ex - drop, P = [x0, ly, bx, ly, ex - RING_R * 0.7, ry - RING_R * 0.7];
        const L1 = bx - x0, L2 = Math.hypot(P[4] - P[2], P[5] - P[3]);
        const run = (f) => {  // the first f of it
          const d = f * (L1 + L2);
          ctx.beginPath(); ctx.moveTo(P[0], P[1]);
          if (d <= L1) ctx.lineTo(x0 + d, ly);
          else { const u = (d - L1) / L2; ctx.lineTo(bx, ly); ctx.lineTo(bx + (P[4] - bx) * u, ly + (P[5] - ly) * u); }
          ctx.stroke();
        };
        ctx.globalAlpha = t.a;
        ctx.lineWidth = 1; ctx.strokeStyle = rgba(C.ink, 0.55); run(1);
        ctx.beginPath(); ctx.arc(ex, ry, RING_R, 0, 2 * Math.PI);
        ctx.fillStyle = C.ground; ctx.fill(); ctx.strokeStyle = rgba(C.ink, 0.7); ctx.stroke();
        // pointed at: a signal runs along it in red and fills the ring
        if (t.hot > 0.01) {
          ctx.strokeStyle = C.red; ctx.lineWidth = 1.4; run(t.hot);
          ctx.globalAlpha = t.a * Math.max(0, (t.hot - 0.7) / 0.3);
          ctx.beginPath(); ctx.arc(ex, ry, RING_R, 0, 2 * Math.PI); ctx.fillStyle = C.red; ctx.fill(); ctx.stroke();
        }
      }
    });
  }

  // ---------- subsections (app/subsections.py) ----------
  // Named groups of papers inside a region. Their papers sit together in the region all the time (as the automatic
  // sub-groups do), but their names show only while that region is focused: the whole-map view looks as it always did.
  // from a subsection's top paper up to its name (room for that paper's own name above its dot); how far the
  // region's name rises at least
  const SUB_GAP = 24, SUB_LIFT = 34;
  // The zoom (screen px per map unit) the subsections' layout leaves room for their names at; zoomed out further,
  // the names shrink with the map (as region names do, never below TITLE_MIN), so that room always holds them.
  const SUB_PX = 2.6;
  const subScale = (k) => Math.max(TITLE_MIN, Math.min(1, k / SUB_PX));
  const subFade = new Map();
  /** How far a region's subsection names have faded in (0 to 1): its own name rises over them by as much. */
  const subLift = (cid) => Math.max(0, ...subEntries().filter((x) => x.region === cid).map((x) => subFade.get(x.sub) || 0));
  /** The named subsections, and for each region that has some, its papers in none of them ("Not in a subsection"). */
  function subEntries() {
    const subs = S.subsections || [];
    if (!subs.length) return subs;
    const regions = new Set(subs.map((x) => x.region)), rest = new Set();
    for (const n of S.nodes.values()) if (n.sub >= 0 && n.sub % 1000 === 499 && regions.has(n.cluster)) rest.add(n.cluster);
    return subs.concat([...rest].map((cid) => ({ sub: cid * 1000 + 499, region: cid, name: 'Not in a subsection', rest: true })));
  }
  /** A subsection's name set by titleText (SUB_TITLE), no wider than the room it has; measured once per size. */
  const subTitles = new Map();
  function subTitle(name, n, maxW) {
    const w = Math.max(80, Math.min(SUB_TITLE.maxW, Math.floor(maxW / 10) * 10)), key = name + '|' + n + '|' + w;
    let t = subTitles.get(key);
    if (!t) {
      if (subTitles.size > 500) subTitles.clear();
      subTitles.set(key, t = titleText(name, n, { ...SUB_TITLE, maxW: w }));
    }
    return t;
  }
  const subNeed = new Map();  // region -> how far its name rises over its subsections' names (px), from the last frame
  /** How far a focused region's name rises so its ring stays over its subsections' names: from their tallest name
   *  as set at full width (the same before anything is drawn, so framing the region allows for it). */
  function subTopLift(cid, k) {
    let h = 0;
    for (const x of S.subsections || []) if (x.region === cid) h = Math.max(h, subTitle(regionName(x.name), 0, SUB_TITLE.maxW).h);
    // the name's box ends just under its ring: clear of the top row's names (in screen px)
    return h ? Math.max(SUB_LIFT, SUB_GAP + (h + 4) * subScale(k)) : SUB_LIFT;
  }
  /** Subsection names: set like a region's name (the same two faces, a step smaller, the paper count in red after
   *  it), centred over the subsection's papers and wrapped to the room between it and its neighbours, so a name is
   *  never cut off or covered by the next one. Placed biggest first, over its papers or else under them; one that
   *  can't be clear of the region's name and the names already placed fades out, as a smaller region's name does. */
  function drawSubLabels(ctx, k) {
    const subs = subEntries();
    S.subShown = [];  // the names drawn this frame (for the tests)
    S.subBoxes = [];  // where they are, in screen pixels over the map: pointed at and clicked
    S.subDrawn = [];  // what was drawn: name, lines, box (for the tests)
    if (!subs.length) return;
    const named = new Map(subs.map((x) => [x.sub, x])), mem = new Map();
    for (const n of S.nodes.values()) {
      if (!named.has(n.sub) || n.x === undefined || n.type === 'fragment' || nodeHidden(n.id)) continue;
      if (!mem.has(n.sub)) mem.set(n.sub, []);
      mem.get(n.sub).push(n);
    }
    const sc = subScale(k);
    onScreenPx(ctx, (at0) => {
      const at = (x, y) => { const q = at0(x, y); return [q[0] / sc, q[1] / sc]; };
      ctx.scale(sc, sc);  // everything below is in the names' own pixels (the gap over the papers stays in screen px)
      const gap = SUB_GAP / sc;
      const items = [];
      for (const [sid, x] of named) {
        const want = x.region === S.focusCluster && mem.has(sid) ? 1 : 0;
        if (!mem.has(sid) || (!want && (subFade.get(sid) ?? 0) < 0.02)) { subFade.set(sid, 0); continue; }
        const b = sectionSpan(mem.get(sid), null), [cx, top] = at(b.x, b.top), [, bottom] = at(b.x, b.bottom);
        items.push({ sid, x, want, cx, top, bottom, n: mem.get(sid).length, i: items.length });
      }
      // the room each has: half the way to the nearest name beside it, on either side
      for (const it of items) {
        let room = SUB_TITLE.maxW;
        for (const o of items) if (o !== it && o.x.region === it.x.region && Math.abs(o.top - it.top) < 40) room = Math.min(room, Math.abs(o.cx - it.cx) - 14);
        it.t = subTitle(regionName(it.x.name), it.n, room);
      }
      const regBox = new Map();
      for (const r of S.regionLabels || []) {
        if (!r.box) continue;
        const [x0, y0] = at(r.box[0], r.box[1]), [x1, y1] = at(r.box[2], r.box[3]);
        regBox.set(r.cid, [x0, y0, x1, y1]);
      }
      const hits = (p, q) => p[0] < q[2] && q[0] < p[2] && p[1] < q[3] && q[1] < p[3];
      items.sort((p, q) => q.n - p.n || p.sid - q.sid);
      const placed = [], need = new Map();
      for (const it of items) {
        const t = it.t, x0 = it.cx - t.w / 2, rb = regBox.get(it.x.region);
        let spot = null;
        for (const y0 of [it.top - gap - t.h, it.bottom + 16 / sc]) {
          const box = [x0 - 4, y0 - 2, x0 + t.w + 4, y0 + t.h + 2];
          if ((rb && hits(box, rb)) || placed.some((p) => hits(box, p))) continue;
          spot = { y0, box };
          break;
        }
        const want = spot ? it.want : 0;
        const a = easeTo(subFade.get(it.sid) ?? 0, want);
        subFade.set(it.sid, a);
        if (a !== want) kick(60);
        if (!spot || a < 0.02) continue;
        placed.push(spot.box);
        // the region's own name rises over the names on its top row
        if (spot.y0 < it.top) need.set(it.x.region, Math.max(need.get(it.x.region) || 0, SUB_GAP + (t.h + 4) * sc));
        const on = (S.hoverSub ?? S.focusSub) === it.sid, off = (S.hoverSub ?? S.focusSub) != null && !on;
        ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic'; ctx.lineJoin = 'round'; ctx.lineCap = 'butt';
        let y = spot.y0;
        for (const line of t.lines) y = titleLine(ctx, t, line, x0, y, a, a * (off ? 0.45 : 1), it.x.rest || !line.head ? C.ink2 : C.ink);
        const last = t.lines[t.lines.length - 1];
        if (on) { ctx.globalAlpha = a; ctx.fillStyle = C.red; ctx.fillRect(x0, y - t.spec.headLine * 0.22 + 3, last.w, 1.2); }  // the region name's red rule, at its size
        ctx.globalAlpha = 1;
        if (a > 0.5) {
          const box = spot.box.map((v) => v * sc);  // in screen px
          S.subBoxes.push({ sub: it.sid, box, i: it.i });
          S.subDrawn.push({ name: it.x.name, lines: t.lines.map((l) => l.t), box, px: t.spec.headPx * sc, rest: !!it.x.rest, i: it.i });
        }
      }
      // published in the subsections' own order (placed biggest first, but that's only how room is shared out)
      S.subBoxes.sort((p, q) => p.i - q.i); S.subDrawn.sort((p, q) => p.i - q.i);
      S.subShown = S.subDrawn.filter((d) => !d.rest).map((d) => d.name);
      for (const cid of new Set([...subNeed.keys(), ...need.keys()])) {
        const v = need.get(cid) || 0;
        if (Math.abs((subNeed.get(cid) || 0) - v) > 0.5) { subNeed.set(cid, v); kick(60); }
      }
    });
  }
  /** The focused region's subsections, in a sheet: rename or delete each, or ask your AI to organize the region. */
  function regionSubsections(cid = S.focusCluster) {
    const info = (S.clusters || []).find((c) => c.id === cid);
    if (!info) return;
    if (S.regionChooserClose) S.regionChooserClose();
    const mine = (S.subsections || []).filter((x) => x.region === cid);
    const name = regionName(info.label);
    const rows = mine.map((x) => {
      const nm = h('button', { type: 'button', class: 'rf-item-name rf-sub-pick', text: regionName(x.name), 'aria-pressed': String(S.focusSub === x.sub),
        title: 'Show its papers (the region’s others step back); again to show all', onclick: () => { pickSub(x.sub); closeSheet(); } });
      const ren = h('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Rename' });
      const del = h('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Delete', title: 'Take this subsection away (its papers stay in the region)' });
      const pap = h('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Papers', title: 'Choose which of the region’s papers are in it',
        onclick: () => { closeSheet(); editSubsection(cid, x); } });
      const row = h('div', { class: 'rf-item rf-sub' }, nm, h('span', { class: 'rf-item-n', text: String(x.size) }), pap, ren, del);
      ren.onclick = () => {
        const input = h('input', { type: 'text', class: 'rf-input', value: regionName(x.name), maxlength: 80, 'aria-label': 'Subsection name' });
        nm.replaceWith(input); ren.hidden = true; del.hidden = true; pap.hidden = true; input.focus(); input.select();
        let over = false, told = false;
        const done = async (save) => {
          if (over) return;
          over = true;
          const v = input.value.trim();
          if (save && v && v !== regionName(x.name)) {
            try { await api('PATCH', `/api/subsections/${encodeURIComponent(x.id)}`, { name: v, was: x.name }); await refreshGraph(); }
            catch (e) {
              const now = changedElsewhere(e, (line) => row.after(line), 'Press Enter to put yours in its place, or Esc to keep that.');
              if (now) { x.name = now.now; over = false; told = true; input.focus(); return; }
              toastErr(e, 'Could not rename the subsection');
            }
          }
          closeSheet(); regionSubsections(cid);
        };
        input.addEventListener('keydown', (e) => {
          if (e.key === 'Enter') { e.preventDefault(); done(true); }
          else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(false); }
        });
        input.addEventListener('blur', () => { if (!told) done(true); });
      };
      del.onclick = async () => {
        try { await api('DELETE', `/api/subsections/${encodeURIComponent(x.id)}`); await refreshGraph(); }
        catch (e) { toastErr(e, 'Could not delete the subsection'); }
        closeSheet(); regionSubsections(cid);
      };
      return row;
    });
    const ask = h('button', { type: 'button', class: 'btn btn-primary btn-sm', text: mine.length ? 'Reorganize with AI' : 'Organize with AI',
      title: 'Your AI proposes subsections for this region from its papers; nothing changes until you click Apply' });
    ask.onclick = () => {
      closeSheet();
      // the library chat (it gets your regions and their papers, and its proposal comes as a card with Apply), and a
      // quick answer whatever mode the chat is in. The General chat once took this and had nothing to sort.
      if (setChatScope(null) === false) return;
      openChat(); renderChat();
      sendChat(mine.length ? `Restructure the subsections of the region “${name}”.` : `Organize the region “${name}” into subsections.`, { mode: 'quick' });
    };
    const sheet = h('div', { class: 'rf-chooser' }, h('div', { class: 'rf-head', text: `Subsections of ${name}` }),
      rows.length ? h('div', { class: 'rf-list' }, rows)
        : h('div', { class: 'rf-empty', text: 'None yet. Make one and choose its papers, or let your AI split the region.' }),
      h('div', { class: 'rf-acts' }, h('button', { type: 'button', class: 'btn btn-sm', text: 'New subsection',
        onclick: () => { closeSheet(); editSubsection(cid, null); } }), ask));
    const off = (e) => { if (!sheet.contains(e.target)) closeSheet(); };
    const closeSheet = () => {
      sheet.remove(); document.removeEventListener('pointerdown', off);
      if (S.regionChooserClose === closeSheet) S.regionChooserClose = null;
    };
    S.regionChooserClose = closeSheet;
    document.body.append(sheet);
    setTimeout(() => { if (sheet.isConnected) document.addEventListener('pointerdown', off); }, 0);
    emit('subsections-open', { region: cid });
  }

  /** Make a subsection (x null) or change one by hand: its name and which of the region's papers are in it, ticked.
   *  `tick`: papers ticked to start with (a new subsection from a paper's right-click menu). */
  async function editSubsection(cid, x, tick = []) {
    const info = (S.clusters || []).find((c) => c.id === cid);
    if (!info) return;
    if (S.regionChooserClose) S.regionChooserClose();
    let members = new Set(tick);
    if (x) {
      try { const all = await api('GET', '/api/subsections'); const me = (all || []).find((y) => y.id === x.id); members = new Set(me ? me.members : []); }
      catch (e) { toastErr(e, 'Could not load the subsection'); return; }
    }
    // the region's papers: one of yours lists all of its papers (a paper it shares with another region is drawn
    // there, but it is still in this one); a suggestion, the papers drawn in it
    let ids = null;
    if (info.topic && info.topic.slug) {
      try { const t = await api('GET', `/api/topics/${encodeURIComponent(info.topic.slug)}`); ids = new Set(t.members || []); }
      catch { ids = null; }
    }
    const papers = [...S.nodes.values()].filter((n) => n.type !== 'fragment' && (ids ? ids.has(n.id) : n.cluster === cid))
      .map((n) => ({ id: n.id, title: tt(n.title) || n.id, year: n.year || '' }))
      .sort((a, b) => (members.has(b.id) - members.has(a.id)) || a.title.localeCompare(b.title));
    const input = h('input', { type: 'text', class: 'rf-input rf-sub-name', maxlength: 80, value: x ? regionName(x.name) : '',
      placeholder: 'Subsection name', 'aria-label': 'Subsection name' });
    const boxes = new Map();
    const rows = papers.map((p) => {
      const cb = h('input', { type: 'checkbox' });
      cb.checked = members.has(p.id);
      boxes.set(p.id, cb);
      return h('label', { class: 'rf-pick', title: p.title }, cb, h('span', { class: 'rf-pick-t', text: p.title }),
        p.year ? h('span', { class: 'rf-item-n', text: String(p.year) }) : null);
    });
    const filter = papers.length > 6 ? h('input', { type: 'search', class: 'rf-filter', placeholder: 'Find a paper', 'aria-label': 'Find a paper' }) : null;
    if (filter) filter.addEventListener('input', () => {
      const q = filter.value.trim().toLowerCase();
      rows.forEach((r, i) => { r.hidden = !!q && !papers[i].title.toLowerCase().includes(q); });
    });
    const count = h('span', { class: 'rf-pick-n' });
    const recount = () => { const k = [...boxes.values()].filter((b) => b.checked).length; count.textContent = `${k} paper${k === 1 ? '' : 's'}`; };
    for (const b of boxes.values()) b.addEventListener('change', recount);
    recount();
    const save = h('button', { type: 'button', class: 'btn btn-primary btn-sm', text: x ? 'Save' : 'Make subsection' });
    const cancel = h('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Cancel', onclick: () => { closeSheet(); regionSubsections(cid); } });
    save.onclick = async () => {
      const name = input.value.trim();
      const chosen = papers.filter((p) => boxes.get(p.id).checked).map((p) => p.id);
      if (!name) { input.focus(); toast('Give the subsection a name.', 'info'); return; }
      if (!chosen.length) { toast('Tick the papers that are in it.', 'info'); return; }
      save.disabled = true;
      try {
        if (!x) await api('POST', '/api/subsections', { name, ids: chosen });
        else {
          const sid = encodeURIComponent(x.id), now = new Set(chosen);
          if (name !== regionName(x.name)) await api('PATCH', `/api/subsections/${sid}`, { name, was: x.name });
          const add = chosen.filter((i) => !members.has(i)), drop = [...members].filter((i) => !now.has(i) && boxes.has(i));
          if (add.length) await api('POST', `/api/subsections/${sid}/notes`, { ids: add });
          if (drop.length) await api('POST', `/api/subsections/${sid}/remove`, { ids: drop });
        }
        await refreshGraph();
        closeSheet();
        if (S.focusCluster !== cid) focusRegion(cid);
        regionSubsections(cid);
      } catch (e) {
        save.disabled = false;
        const now = changedElsewhere(e, (line) => save.parentElement.before(line));
        if (now) x.name = now.now; else toastErr(e, 'Could not save the subsection');
      }
    };
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); save.onclick(); } });
    const sheet = h('div', { class: 'rf-chooser rf-editor' },
      h('div', { class: 'rf-head', text: x ? `Subsection of ${regionName(info.label)}` : `New subsection of ${regionName(info.label)}` }),
      h('div', { class: 'rf-edit-top' }, input), filter ? h('div', { class: 'rf-edit-top' }, filter) : null,
      h('div', { class: 'rf-list rf-picks' }, rows),
      h('div', { class: 'rf-acts' }, count, cancel, save));
    const off = (e) => { if (!sheet.contains(e.target)) closeSheet(); };
    const closeSheet = () => {
      sheet.remove(); document.removeEventListener('pointerdown', off);
      if (S.regionChooserClose === closeSheet) S.regionChooserClose = null;
    };
    S.regionChooserClose = closeSheet;
    document.body.append(sheet);
    setTimeout(() => { if (sheet.isConnected) document.addEventListener('pointerdown', off); }, 0);
    input.focus();
  }

  // ---------- where every name goes, decided once per layout ----------
  // Names used to find a free spot again on every frame, so they slid, changed sides, rewrapped and blinked while you
  // panned and zoomed. Now each one gets its place once, when the layout (or what's on the map) changes: a section's
  // name above its papers, a paper's on the side of its dot that's clearest at the whole-map view. Panning changes
  // nothing. Zooming only lets a name in or out, at one fixed zoom of its own: the one from which it no longer
  // overlaps a more important name or a dot.
  const plan = { titles: new Map(), key: null, gen: 0, titleK: 1, crowdK: 0 };
  const planKey = () => [S.links, S.nodes, S.clusters, S.labelMode, S.hidden, S.lines, S.threshold, S.showSim, S.showCites, plan.gen];
  const planStale = () => { const a = plan.key, b = planKey(); return !a || a.some((v, i) => v !== b[i]); };
  /** the names need placing again (a dot or a section was dropped somewhere else, the fonts loaded) */
  function replanLabels() { plan.gen++; kick(60); }
  if (document.fonts) {
    const again = () => replanLabels();
    if (document.fonts.addEventListener) document.fonts.addEventListener('loadingdone', again);
    document.fonts.ready.then(again);
  }
  const LABEL_PX = 10.5, LABEL_FONT = `500 ${LABEL_PX}px "Archivo", -apple-system, "Segoe UI", sans-serif`;
  function labelWidth(text) {
    measureCtx.font = LABEL_FONT;
    if ('fontStretch' in measureCtx) measureCtx.fontStretch = 'semi-condensed';
    return measureCtx.measureText(text).width;
  }
  /** a dot's edge in screen pixels at zoom k, with its ring of notes */
  const outerPx = (n, k) => drawnRadius(n, k) * k + (markCount(n) ? 4.6 : 0);
  /** The four places for a name of width w around a dot of radius o (px): under, right, left, above.
   *  Each is [left, top] from the dot's centre. */
  /** The places for a name of width w around a dot of radius o (px), each [left, top] from the dot's centre, and
   *  true when it sits out from the dot on a hairline (a leader): under, right, left, above (the first four, the
   *  only ones in a very large library), then beside it a little up or down (a column of dots takes them in turn),
   *  then a step further out with a leader, for a crowded cluster. */
  const LEAD = 16;
  const labelSpots = (w, o) => {
    const mid = -LABEL_PX / 2, step = LABEL_PX * 0.62;
    return [[-w / 2, o + 4], [o + 4, mid], [-o - 4 - w, mid], [-w / 2, -o - 4 - LABEL_PX],
      [o + 4, mid - step], [o + 4, mid + step], [-o - 4 - w, mid - step], [-o - 4 - w, mid + step],
      [o + 4 + LEAD, mid, true], [-o - 4 - LEAD - w, mid, true],
      [o + 4 + LEAD, mid - 2 * step, true], [o + 4 + LEAD, mid + 2 * step, true],
      [-o - 4 - LEAD - w, mid - 2 * step, true], [-o - 4 - LEAD - w, mid + 2 * step, true]];
  };
  /** what to show of a name when the whole of it has no room: "Khakoo 96", then "Khakoo"; a title, shorter */
  function shortLabels(n, full) {
    const out = [];
    const m = /^(.*\S), (\d{4})$/.exec(full);
    if (m && (S.labelMode || 'author') === 'author') { out.push(`${m[1]} ’${m[2].slice(2)}`, m[1]); }
    else if (full.length > 18) out.push(truncate(full, 18));
    return out.filter((t) => t && t !== full);
  }
  /** The largest zoom at which two boxes overlap (Infinity: always), each [x0, y0, x1, y1] px around its own point. */
  function overlapUntil(ax, ay, a, bx, by, b) {
    let lo = 0, hi = Infinity;
    // they overlap along x while m < dx * k < M, and the same along y (written out: this runs for every pair of names)
    const dx = bx - ax, m = a[0] - b[2], M = a[2] - b[0];
    if (dx > 1e-9) { lo = m / dx; hi = M / dx; } else if (dx < -1e-9) { lo = M / dx; hi = m / dx; } else if (m >= 0 || M <= 0) return 0;
    if (lo < 0) lo = 0;
    if (lo >= hi) return 0;
    const dy = by - ay, p = a[1] - b[3], q = a[3] - b[1];
    if (dy > 1e-9) { lo = Math.max(lo, p / dy); hi = Math.min(hi, q / dy); } else if (dy < -1e-9) { lo = Math.max(lo, q / dy); hi = Math.min(hi, p / dy); } else if (p >= 0 || q <= 0) return 0;
    if (lo >= hi) return 0;
    return hi;
  }
  function planLabels() {
    plan.key = planKey();
    const rf = fg && fg.d3Force('regions');
    const dots = [];
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const n of S.nodes.values()) {
      if (n.type === 'fragment' || !Number.isFinite(n.x) || nodeHidden(n.id)) continue;
      const [x, y] = atRest(n);
      dots.push({ n, x, y });
      x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
    }
    if (!dots.length) return;
    // the zoom that shows the whole map
    const W = graphW() || 1200, H = graphH() || 800;
    const k = Math.max(0.12, Math.min(8, (W - 180) / Math.max(x1 - x0, 1e-6), (H - 180) / Math.max(y1 - y0, 1e-6)));
    for (const d of dots) { d.o = outerPx(d.n, k); d.box = [-d.o, -d.o, d.o, d.o]; d.sx = d.x * k; d.sy = d.y * k; }
    // section names first, the biggest sections before the rest
    const placed = [];  // {x, y (map), box (px around it), minK}
    const groups = [...cloudMembers()].map(([cid, mem]) => ({ cid, mem, info: (S.clusters || []).find((c) => c.id === cid) }))
      .filter((g) => g.info && g.info.label && g.mem.length > 1).sort((a, b) => b.mem.length - a.mem.length || a.cid - b.cid);
    const old = plan.titles;
    plan.titles = new Map();
    plan.titleK = k / titleFit(groups.length); plan.crowdK = 0;
    const kMin = plan.titleK * TITLE_MIN;  // below this zoom the names stay at their smallest size
    for (const g of groups) {
      const t = titleText(g.info.label, g.mem.length), b = sectionSpan(g.mem, rf && rf.regionAt ? rf.regionAt(g.cid) : null), was = old.get(g.cid);
      const box = [-t.w / 2 - 4, -TITLE_GAP - t.h - 2, t.w / 2 + 4, -RING_AT + RING_R + 2];
      const small = box.map((v) => v * TITLE_MIN);
      let minK = 0;
      for (const q of placed) {
        const u = overlapUntil(b.x, b.top, box, q.x, q.y, q.box);
        if (u > plan.titleK) { if (u > q.minK) minK = Math.max(minK, u); continue; }  // two sections dragged close together
        const v = Math.min(kMin, overlapUntil(b.x, b.top, small, q.x, q.y, q.small));  // between the two they shrink with the map, together
        if (v > q.minK) minK = Math.max(minK, v);
      }
      // zoomed far out the names reach over neighbouring sections' papers: from here down the papers recede (farLevel)
      for (const m of dots) if (m.n.cluster !== g.cid) plan.crowdK = Math.max(plan.crowdK, Math.min(kMin, overlapUntil(b.x, b.top, small, m.x, m.y, [-2.4, -2.4, 2.4, 2.4])));
      placed.push({ x: b.x, y: b.top, box, small, minK });
      plan.titles.set(g.cid, { ...t, minK, a: was && was.a, solid: was && was.solid, shown: was && was.shown });
    }
    // the resting lines, in pixels at that zoom, for the sides that keep off them
    const traces = [];
    for (const l of S.links || []) {
      if (l.kind === 'part' || typeof l.source !== 'object' || !linkResting(l)) continue;
      const g = linkGeom(l);
      if (!g) continue;
      const P = g.pts.map((v) => v * k);
      let a = Infinity, b = Infinity, c = -Infinity, d = -Infinity;
      for (let i = 0; i < P.length; i += 2) { a = Math.min(a, P[i]); c = Math.max(c, P[i]); b = Math.min(b, P[i + 1]); d = Math.max(d, P[i + 1]); }
      traces.push({ P, box: [a, b, c, d] });
    }
    // then the papers' and notes' names, the best connected first
    const items = dots.slice().sort((a, b) => ((Number(b.n.degree) || 0) - (Number(a.n.degree) || 0)) || (a.n.id < b.n.id ? -1 : 1));
    const atK = (q) => [q.x * k + q.box[0], q.y * k + q.box[1], q.x * k + q.box[2], q.y * k + q.box[3]];
    const taken = placed.filter((q) => k >= q.minK).map(atK);
    const PAD = 2;  // clear space around a name
    // Each name takes the place (and, when the whole of it has no room, the shorter form) from which it shows
    // soonest as the map zooms in (its minK): a column of dots then names them on alternate sides. Placing by a cost
    // at one zoom left most of a crowded column nameless until zoomed in three or four times. In a very large
    // library only the four plain places and the whole name are tried, so planning stays quick.
    const many = items.length > 250;
    const nSpots = 14;
    // the dots from left to right: a name's place is held against those it could reach, not all of them
    const across = many ? dots.slice().sort((a, b) => a.sx - b.sx) : [], oMax = Math.max(...across.map((d) => d.o));
    const firstAt = (x) => { let a = 0, b = across.length; while (a < b) { const c = (a + b) >> 1; if (across[c].sx < x) a = c + 1; else b = c; } return a; };
    // the zoom from which this box clears the names placed so far and every other dot; past `cap` it can't win, so
    // the count stops there
    // In a very large library it goes outwards from the dot, over the dots and the names they have so far, and stops where
    // the boxes are too narrow to matter (every pair took more than a second at 5,000 papers). The answer is the same.
    let widest = 0;
    const reach = (b) => Math.max(Math.abs(b[0]), Math.abs(b[2]));
    if (many) across.forEach((m, i) => { m.at = i; widest = Math.max(widest, m.o); });
    const nearest = (d, box) => {
      let minK = 0;
      const meet = (x, y, b, from) => { const u = overlapUntil(d.x, d.y, box, x, y, b); if (u > from && u > minK) minK = u; };
      for (const q of placed) meet(q.x, q.y, q.box, q.minK);  // the regions' names
      const far = reach(box) + widest;
      for (const step of [-1, 1]) {
        for (let i = d.at + step; i >= 0 && i < across.length; i += step) {
          const m = across[i];
          if (far < minK * Math.abs(m.x - d.x)) break;
          meet(m.x, m.y, m.box, 0);
          if (m.name) meet(m.x, m.y, m.name.box, m.name.minK);
        }
      }
      return minK;
    };
    const near = (d, box, cap = Infinity) => {
      let minK = 0;
      for (const q of placed) { const u = overlapUntil(d.x, d.y, box, q.x, q.y, q.box); if (u > q.minK && u > minK) { minK = u; if (minK > cap) return minK; } }
      for (const m of dots) { if (m === d) continue; const u = overlapUntil(d.x, d.y, box, m.x, m.y, m.box); if (u > minK) { minK = u; if (minK > cap) return minK; } }
      return minK;
    };
    for (const d of items) {
      const n = d.n, full = mapLabel(n), was = n.__lab;
      if (many) {  // a very large library: the four plain places by a cost at this zoom, as before (quick)
        const w = labelWidth(full);
        let best = null;
        labelSpots(w, d.o).slice(0, 4).forEach(([lx, ly], side) => {
          const box = [lx - 4 - PAD, ly - 2 - PAD, lx + w + 4 + PAD, ly + LABEL_PX + 2 + PAD];
          const b = [d.sx + box[0], d.sy + box[1], d.sx + box[2], d.sy + box[3]];
          let cost = side * 0.1 - (was && was.side === side ? 0.6 : 0);
          for (const t of taken) if (boxesMeet(b, t)) cost += 10;
          for (let i = firstAt(b[0] - oMax); i < across.length && across[i].sx <= b[2] + oMax; i++) {
            const m = across[i];
            if (m === d || m.sx < b[0] - m.o || m.sx > b[2] + m.o || m.sy < b[1] - m.o || m.sy > b[3] + m.o) continue;
            cost += 10;
          }
          for (const t of traces) if (boxesMeet(b, t.box) && traceThrough(t.P, b)) cost += 1;
          if (!best || cost < best.cost) best = { side, box, cost, b };
        });
        let minK = nearest(d, best.box);
        if (d.n.cluster >= 0 && minK === 0) minK = Math.min(k, plan.titleK * 0.55);
        n.__lab = { text: full, full, w, side: best.side, minK, shown: was && was.shown, a: was && was.a };
        d.name = { box: best.box, minK };
        widest = Math.max(widest, reach(best.box));
        if (k >= minK) taken.push(best.b);
        continue;
      }
      const texts = [full, ...shortLabels(n, full)];
      let best = null;
      texts.forEach((text, ti) => {
        if (best && ti > 0 && best.minK <= k) return;  // the whole name shows at this zoom: no need to shorten it
        const w = labelWidth(text);
        const spots = labelSpots(w, d.o);
        for (let side = 0; side < nSpots; side++) {
          const [lx, ly, lead] = spots[side];
          const box = [lx - 4 - PAD - (lead ? (lx > 0 ? LEAD : 0) : 0), ly - 2 - PAD, lx + w + 4 + PAD + (lead && lx < 0 ? LEAD : 0), ly + LABEL_PX + 2 + PAD];
          // beside the dot, its clear space doesn't reach back over the dot's own column: in a column of close dots
          // that padding met the dots above and below, and every name in the column waited for a deep zoom
          if (lx > 0) box[0] = Math.max(box[0], d.o + 1); else if (lx + w < 0) box[2] = Math.min(box[2], -d.o - 1);
          const b = [d.sx + box[0], d.sy + box[1], d.sx + box[2], d.sy + box[3]];
          // a little preference: the plain places, the whole name, the side it had (it doesn't hop about), off the lines
          let cost = (side < 4 ? side * 0.1 : side < 8 ? 0.5 : 1.2) + ti * 0.8 - (was && was.side === side && was.text === text ? 0.6 : 0);
          for (const t of traces) if (boxesMeet(b, t.box) && traceThrough(t.P, b)) cost += 1;
          const minK = near(d, box, best ? best.minK * 1.07 + 1e-6 : Infinity);
          // sooner wins by a clear margin; otherwise the cheaper
          const better = !best || minK < best.minK * 0.93 - 1e-6 || (minK <= best.minK * 1.07 + 1e-6 && cost < best.cost);
          if (better) best = { side, box, cost, b, minK, text, w, ti };
        }
      });
      let minK = best.minK;
      if (d.n.cluster >= 0 && minK === 0) minK = Math.min(k, plan.titleK * 0.55);  // zoomed far out, the sections' names speak
      n.__lab = { text: best.text, full, w: best.w, side: best.side, minK, shown: was && was.shown, a: was && was.a };
      placed.push({ x: d.x, y: d.y, box: best.box, minK });
      if (k >= minK) taken.push(best.b);
    }
  }
  /** the subsection name under the pointer (only while its region is focused) */
  function subHit(e) {
    if (!e || S.focusCluster == null || !(S.subBoxes || []).length) return null;
    const rect = graphEl.getBoundingClientRect(), x = e.clientX - rect.left, y = e.clientY - rect.top;
    return S.subBoxes.find((b) => x >= b.box[0] && x <= b.box[2] && y >= b.box[1] && y <= b.box[3]) || null;
  }
  /** pick a subsection (its papers lead) or, picked already, let it go */
  function pickSub(sub) { S.focusSub = S.focusSub === sub ? null : sub; kick(400); }
  function regionTagClick(e) {
    const sh = subHit(e);
    if (sh) { pickSub(sh.sub); return true; }
    const r = labelHit(e);
    if (!r) return false;
    if (S.focusCluster === r.cid) { unfocusRegion(); return true; }
    // from anywhere: whatever was focused before lets go (an open note stays open, its dot just isn't the focus now)
    S.selected = null; S.focusCache = null; dropLit();
    focusRegion(r.cid);
    return true;
  }
  function labelHit(e) {
    if (!fg || !e) return null;
    const rect = graphEl.getBoundingClientRect();
    const p = fg.screen2GraphCoords(e.clientX - rect.left, e.clientY - rect.top);
    return regionAt(p.x, p.y);
  }
  function regionAt(gx, gy) {
    for (const r of S.regionLabels || []) {
      const b = r.box;
      if (b && gx >= b[0] && gx <= b[2] && gy >= b[1] && gy <= b[3]) return r;
    }
    return null;
  }

  /** Focus one region: zoom to it and dim everything else, until "Show all" or Esc. */
  /** In the focused region: drawn there, or one of its papers drawn in another region it shares (a paper is drawn
   *  once, so focusing a region used to show only the papers drawn in it: 1 of 4, say). */
  function inFocus(n) {
    return S.focusCluster == null || n.cluster === S.focusCluster || !!(S.focusMembers && S.focusMembers.has(n.id));
  }
  function focusRegion(cid, fit = true) {
    if (!fg) return;
    const info = (S.clusters || []).find((c) => c.id === cid);
    if (!info) return;
    unfocusRegion(false);  // straight from another section
    S.focusCluster = cid;
    S.focusMembers = new Set(info.members || []);
    const bar = $('#region-focus');
    if (bar) {
      $('.rf-name', bar).textContent = regionName(info.label); bar.hidden = false;
      // one of your regions, or one the map only suggests (then: Keep as region, under the same name)
      const sugg = $('#rf-sugg', bar), keep = $('#rf-keep', bar);
      if (sugg) sugg.hidden = !!info.topic;
      if (keep) keep.hidden = !!info.topic;
    }
    emit('region-focus', { region: cid });
    const to = regroup(cid);  // its subsections, if it has some, open out into columns under their names
    if (fit) smoothFit(T(700), window.innerWidth < 700 ? 40 : 90, inFocus, to && ((n) => to.get(n) || restingAt(n)));
    kick(800);
  }
  /** A region with subsections changes arrangement as it's focused or left (columns, or round clusters): its papers
   *  (and their highlights) glide to their new spots. Nothing else moves. Returns where they go, or null. */
  function regroup(cid, ms = 900) {
    const rf = fg && fg.d3Force('regions');
    if (!rf || !rf.slotAt || cid == null) return null;
    const nodes = fg.graphData().nodes, from = new Map(), to = new Map();
    for (const n of nodes) {
      if (n.cluster !== cid || n.type === 'fragment' || n === S.dragNode || !Number.isFinite(n.x)) continue;
      const p = rf.slotAt(n);
      if (p) { from.set(n, [n.x, n.y]); to.set(n, p); }
    }
    if (!to.size) return null;
    const byId = new Map([...to.keys()].map((n) => [n.id, n]));
    for (const f of nodes) {
      const p = f.type === 'fragment' && byId.get(f.parent);
      if (!p || !Number.isFinite(f.x)) continue;
      const a = from.get(p), b = to.get(p);
      from.set(f, [f.x, f.y]); to.set(f, [f.x + b[0] - a[0], f.y + b[1] - a[1]]);
    }
    for (const [n, p] of to) { n.x = p[0]; n.y = p[1]; }
    plan.gen++; planLabels();  // the papers' names take their places for where the dots are going
    for (const [n, p] of from) { n.x = p[0]; n.y = p[1]; }
    motion.tween = { from, to, t0: performance.now(), ms: Math.max(1, T(ms)) };
    runMotion();
    return to;
  }
  /** Keep the region the map suggested as one of your regions, under the name it shows. */
  async function keepRegion(cid = S.focusCluster) {
    const info = (S.clusters || []).find((c) => c.id === cid);
    if (!info || info.topic) return;
    try {
      const r = await api('POST', '/api/regions/name', { region: cid, name: regionName(info.label) });
      await refreshGraph();
      window.dispatchEvent(new CustomEvent('rb:topics-changed'));
      const now = (S.clusters || []).find((c) => c.topic && c.topic.slug === r.slug);
      if (now) focusRegion(now.id, false);
      toast(`Kept “${r.name}” as one of your regions.`, 'ok');
    } catch (e) { toastErr(e, 'Could not keep the region'); }
  }
  { const k = $('#rf-keep'); if (k) k.addEventListener('click', () => keepRegion()); }
  /** Rename the focused region, in place in its bar. It's the same name in the Regions
   *  drawer (a topic file, in the data): there is only one. */
  function renameRegion(cid = S.focusCluster) {
    const info = (S.clusters || []).find((c) => c.id === cid);
    const bar = $('#region-focus');
    if (!info || !bar || $('.rf-edit', bar)) return;
    const nameEl = $('.rf-name', bar);
    const input = h('input', { type: 'text', class: 'rf-input', value: regionName(info.label), maxlength: 80, 'aria-label': 'Region name', spellcheck: true });
    const topic = info.topic;
    const save = h('button', { type: 'button', class: 'btn', text: 'Save' });
    const cancel = h('button', { type: 'button', class: 'btn btn-text', text: 'Cancel' });
    const reset = info.name_source === 'custom' && !topic
      ? h('button', { type: 'button', class: 'btn btn-text', text: 'Use automatic name', title: `Back to “${regionName(info.auto_label)}”` })
      : null;
    const edit = h('span', { class: 'rf-edit' }, input,
      save, reset, cancel);
    const others = [...bar.querySelectorAll(':scope > .btn')].filter((b) => !b.hidden);  // only these come back: "Keep as region" stays hidden on a saved region
    nameEl.hidden = true; others.forEach((b) => { b.hidden = true; });
    nameEl.after(edit);
    input.focus(); input.select();
    const close = () => { edit.remove(); nameEl.hidden = false; others.forEach((b) => { b.hidden = false; }); };
    const send = async (body) => {
      save.disabled = true;
      try {
        const r = await api('POST', '/api/regions/name', { region: cid, was: info.label, ...body });
        await refreshGraph();
        const now = (S.clusters || []).find((c) => c.id === cid);
        nameEl.textContent = regionName(now ? now.label : (body.name || ''));
        close();
        // naming a suggested group makes it one of your regions: "suggested" and "Keep as region" go
        if (now && now.topic) for (const id of ['#rf-sugg', '#rf-keep']) { const b = $(id, bar); if (b) b.hidden = true; }
        window.dispatchEvent(new CustomEvent('rb:topics-changed'));
        emit('region-renamed', { region: cid });
      } catch (e) {
        save.disabled = false;
        const now = changedElsewhere(e, (line) => edit.append(line));
        if (now) info.label = now.now; else toastErr(e, 'Could not rename the region');
      }
    };
    save.onclick = () => {
      const name = input.value.trim();
      if (!name) { input.focus(); return; }
      if (name === regionName(info.label)) { close(); return; }
      send({ name });
    };
    if (reset) reset.onclick = () => send({ reset: true });
    cancel.onclick = close;
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); save.onclick(); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
    });
  }
  function unfocusRegion(refit = true) {
    if (S.focusCluster == null) return;
    const was = S.focusCluster;
    S.focusCluster = null; S.focusMembers = null;
    S.focusSub = null; S.hoverSub = null;
    const bar = $('#region-focus');
    if (bar) { const ed = $('.rf-edit', bar); if (ed) ed.remove(); $('.rf-name', bar).hidden = false; bar.querySelectorAll(':scope > .btn').forEach((b) => { b.hidden = false; }); bar.hidden = true; }
    const to = regroup(was);  // its subsections close back into round clusters
    if (refit && fg) smoothFit(T(700), 70, null, to && ((n) => to.get(n) || restingAt(n)));
    kick(800);
    emit('region-focus', { region: null });
  }
  function chooseRegion() {
    const regs = (S.regionLabels || []).filter((r) => r.label);
    if (!regs.length) { toast('No regions yet. They appear once a few papers are related.', 'info'); return; }
    const list = h('div', { class: 'rf-list', role: 'listbox', 'aria-label': 'Regions' },
      regs.map((r) => h('button', { type: 'button', class: 'rf-item', role: 'option',
        onclick: () => { closeChooser(); focusRegion(r.cid); } },
        h('span', { class: 'rf-item-name', text: regionName(r.label) }), h('span', { class: 'rf-item-n', text: String(r.count != null ? r.count : r.size) }))));
    const sheet = h('div', { class: 'rf-chooser' }, h('div', { class: 'rf-head', text: 'Focus a region' }), list);
    const closeChooser = () => { sheet.remove(); S.regionChooserClose = null; };
    S.regionChooserClose = closeChooser;
    document.body.append(sheet);
    const first = $('.rf-item', sheet); if (first) first.focus();
    setTimeout(() => document.addEventListener('pointerdown', function off(e) {
      if (!sheet.contains(e.target)) { closeChooser(); document.removeEventListener('pointerdown', off); }
    }), 0);
  }

  // ---------- forces ----------
  /** How much push the layout still has, 1 when it starts and 0 as it comes to rest, eased so the end is a
   *  slow glide. Every pull that isn't d3's own (placed dots, region rims, lines, the speed limit) is scaled by
   *  it, so all motion fades out together and the layout stops on its own instead of on a clock with dots still
   *  moving (which made them freeze and then jump). */
  const ALPHA_REST = 0.004;
  const energy = (alpha) => { const t = Math.min(1, Math.max(0, (alpha - ALPHA_REST) / 0.12)); return t * t * (3 - 2 * t); };

  /** pull each region toward its own anchor so regions form lobes; mild centering for the rest */
  // ---------- sections as clouds ----------
  // Each section has a cloud around its papers: their outline (convex hull) grown by a margin. It isn't drawn
  // (SHOW_CLOUDS): it's the area you can press to drag the section, and sections are spaced so these never overlap.
  const CLOUD_PAD = 9;  // graph units of cloud around the outermost papers
  const SHOW_CLOUDS = false;  // the clouds are for layout and dragging only: you asked for no visible cloud
  const cloudLayer = document.createElement('canvas');
  function cloudMembers() {
    const groups = new Map();
    for (const n of S.nodes.values()) {
      if (n.type === 'fragment' || n.cluster == null || n.cluster < 0 || !Number.isFinite(n.x) || nodeHidden(n.id)) continue;
      (groups.get(n.cluster) || groups.set(n.cluster, []).get(n.cluster)).push(n);
    }
    return groups;
  }
  function hull(pts) {
    const p = pts.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    if (p.length < 3) return p;
    const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
    const lo = [], up = [];
    for (const q of p) { while (lo.length >= 2 && cross(lo[lo.length - 2], lo[lo.length - 1], q) <= 0) lo.pop(); lo.push(q); }
    for (let i = p.length - 1; i >= 0; i--) { const q = p[i]; while (up.length >= 2 && cross(up[up.length - 2], up[up.length - 1], q) <= 0) up.pop(); up.push(q); }
    up.pop(); lo.pop();
    return lo.concat(up);
  }
  /** a section's cloud: the hull of its papers (each paper's dot as a ring of points), and the margin around it */
  const cloudCache = new Map();
  function cloudShape(mem) {
    // the same shape while its papers stay put (to within a unit: the float moves them less): working out the hull
    // of every section in every frame was a sixth of a frame with a large library
    let sx = 0, sy = 0, x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (const n of mem) { sx += n.x; sy += n.y; x0 = Math.min(x0, n.x); x1 = Math.max(x1, n.x); y0 = Math.min(y0, n.y); y1 = Math.max(y1, n.y); }
    const key = [mem.length, sx, sy, x0, x1, y0, y1].map((v) => Math.round(v)).join(',') + '|' + mem[0].id;
    const hit = cloudCache.get(key);
    if (hit) return hit;
    const pts = [];
    for (const n of mem) { const r = nodeRadius(n); for (let i = 0; i < 8; i++) { const a = (i / 8) * Math.PI * 2; pts.push([n.x + Math.cos(a) * r, n.y + Math.sin(a) * r]); } }
    const out = { hull: hull(pts), pad: CLOUD_PAD };
    if (cloudCache.size > 200) cloudCache.clear();
    cloudCache.set(key, out);
    return out;
  }
  function cloudTint(cid) {
    const pal = [C.machine, C.violet || C.machine, C.ochre || C.machine, C.red, '#4F7A55'];
    return pal[strHash(regionKey(cid)) % pal.length];
  }
  const cloudShapes = new Map();  // cid -> shape, as drawn this frame (for clicks and drags)
  function traceCloud(c, sh, grow = 0) {
    const H = sh.hull;
    c.beginPath();
    if (H.length === 1) { c.arc(H[0][0], H[0][1], sh.pad + grow, 0, Math.PI * 2); return; }
    H.forEach((q, i) => (i ? c.lineTo(q[0], q[1]) : c.moveTo(q[0], q[1])));
    c.closePath();
  }
  function drawClouds(ctx, k) {
    cloudShapes.clear();
    const groups = cloudMembers();
    if (!groups.size) return;
    const dark = document.documentElement.dataset.theme === 'dark' || (document.documentElement.dataset.theme !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches);
    const cv = ctx.canvas;
    if (cloudLayer.width !== cv.width || cloudLayer.height !== cv.height) { cloudLayer.width = cv.width; cloudLayer.height = cv.height; }
    const lc = cloudLayer.getContext('2d');
    const tf = ctx.getTransform();
    for (const [cid, mem] of groups) {
      if (!(S.clusters || []).some((c) => c.id === cid)) continue;
      const sh = cloudShape(mem);
      cloudShapes.set(cid, sh);
      if (!SHOW_CLOUDS) continue;  // sections organise the map; their area isn't drawn (it still takes a drag)
      const dim = S.focusCluster != null && S.focusCluster !== cid ? 0.35 : 1;
      const hot = S.dragRegion === cid || S.hoverRegion === cid;
      const tint = cloudTint(cid);
      // the shape, solid, on its own layer: the hull with a rounded margin (a fat round-jointed outline + fill)
      lc.setTransform(1, 0, 0, 1, 0, 0); lc.clearRect(0, 0, cloudLayer.width, cloudLayer.height);
      lc.setTransform(tf);
      lc.lineJoin = 'round'; lc.lineCap = 'round';
      // its edge: the same shape a hair larger, in the stronger tint
      traceCloud(lc, sh, 0.9 / k);
      lc.lineWidth = 2 * sh.pad + 2.4 / k; lc.strokeStyle = tint; lc.fillStyle = tint;
      lc.stroke(); lc.fill();
      // its inside, a paler tint of the same colour
      ctx.save();
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.globalAlpha = (dark ? 0.34 : 0.3) * dim * (hot ? 1.4 : 1);
      ctx.drawImage(cloudLayer, 0, 0);
      ctx.restore();
      lc.setTransform(1, 0, 0, 1, 0, 0); lc.clearRect(0, 0, cloudLayer.width, cloudLayer.height);
      lc.setTransform(tf);
      traceCloud(lc, sh);
      lc.lineWidth = 2 * sh.pad; lc.strokeStyle = C.sheet; lc.fillStyle = C.sheet;
      lc.stroke(); lc.fill();
      lc.globalCompositeOperation = 'source-atop';
      lc.setTransform(1, 0, 0, 1, 0, 0);
      lc.fillStyle = rgba(tint, dark ? 0.14 : 0.1);
      lc.fillRect(0, 0, cloudLayer.width, cloudLayer.height);
      lc.globalCompositeOperation = 'source-over';
      ctx.save();
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.globalAlpha = dim;
      ctx.drawImage(cloudLayer, 0, 0);
      ctx.restore();
    }
  }
  /** The section whose cloud is at (gx, gy), or null. */
  function cloudAt(gx, gy) {
    for (const [cid, sh] of cloudShapes) {
      const H = sh.hull;
      let inside = H.length > 2;
      if (inside) {
        let c = false;
        for (let i = 0, j = H.length - 1; i < H.length; j = i++) {
          if ((H[i][1] > gy) !== (H[j][1] > gy) && gx < ((H[j][0] - H[i][0]) * (gy - H[i][1])) / (H[j][1] - H[i][1]) + H[i][0]) c = !c;
        }
        inside = c;
      }
      if (inside) return cid;
      const P = H.length === 1 ? [H[0][0], H[0][1], H[0][0], H[0][1]] : H.flatMap((q, i) => [q[0], q[1], H[(i + 1) % H.length][0], H[(i + 1) % H.length][1]]);
      for (let i = 0; i + 3 < P.length; i += 4) {
        const ax = P[i], ay = P[i + 1], vx = P[i + 2] - ax, vy = P[i + 3] - ay, L2 = vx * vx + vy * vy;
        let t = L2 ? ((gx - ax) * vx + (gy - ay) * vy) / L2 : 0; t = Math.max(0, Math.min(1, t));
        if (Math.hypot(gx - ax - vx * t, gy - ay - vy * t) <= sh.pad) return cid;
      }
    }
    return null;
  }

  // where you dragged each section, kept by its topic (or its name), since a section's number changes as the
  // library changes
  let regionPos = LS.get('regionPos', {}) || {};
  // where each region was last laid out (by regionKey): a change that keeps the same regions (a paper dropped into
  // another one, a subsection made) leaves every region where it was instead of reshuffling the map (kept on this
  // computer with the dots, so a reload shows the same map).
  let lastRegionLayout = null;
  function regionKey(cid) {
    const c = (S.clusters || []).find((x) => x.id === cid);
    if (!c) return 'cid:' + cid;
    return c.topic && c.topic.slug ? 't:' + c.topic.slug : 'l:' + String(c.label || '').toLowerCase();
  }
  /** a subsection's sub-group, or the rest of a region that has subsections (app/server.py _subclusters) */
  const namedSub = (sub) => sub >= 0 && sub % 1000 >= 499;
  function regionForce() {
    // Two-level hierarchy, same rule at both scales: regions are laid out around the centre,
    // sub-groups are laid out around their region's anchor, and nodes settle around their sub-group.
    let nodes = [];
    let anchors = new Map(), subAnchors = new Map(), slots = new Map();
    function force(alpha) {
      for (const n of nodes) {
        // safety net: a position that went bad (NaN, Infinity) is put back near its region instead of
        // spreading through every force and blanking the graph
        if (!Number.isFinite(n.x) || !Number.isFinite(n.y) || !Number.isFinite(n.vx) || !Number.isFinite(n.vy)) {
          const a0 = n.__home ? { x: n.__home[0], y: n.__home[1] } : anchors.get(n.cluster);
          n.x = (a0 ? a0.x : 0) + (Math.random() - 0.5) * 20; n.y = (a0 ? a0.y : 0) + (Math.random() - 0.5) * 20;
          n.vx = 0; n.vy = 0;
          if (n.fx !== undefined && !Number.isFinite(n.fx)) { n.fx = undefined; n.fy = undefined; }
        }
        if (n.type === 'fragment' || n.fx !== undefined) continue;
        if (n.__slot) {
          // a paper of a region with subsections: on its own spot in its subsection's block, worked out from who is
          // in it (never from where the dots happen to be), so the same subsections always look the same
          // (in columns while the region is focused, where the names show; a small round cluster otherwise, so the
          // whole map keeps its look)
          const sl = slots.get(n.id), a = sl && anchors.get(sl.cid);
          if (a) { const q = S.focusCluster === sl.cid ? sl.col : sl.blob; n.x = a.x + q[0]; n.y = a.y + q[1]; n.vx = 0; n.vy = 0; continue; }
        }
        if (n.__home) {
          // a dot you placed: a firm spring to where you left it (not scaled down as the layout cools, so it
          // always comes back), and extra damping so it sways a little instead of bouncing around
          const hx = n.__home[0] - n.x, hy = n.__home[1] - n.y, k = 0.065 * energy(alpha);
          n.vx = n.vx * 0.7 + hx * k; n.vy = n.vy * 0.7 + hy * k;
          continue;
        }
        let sat = satellites.get(n.id);
        let hub = sat && nodeById.get(sat.hub);
        if (hub && namedSub(n.sub) && hub.sub !== n.sub) { sat = null; hub = null; }  // its subsection holds it, not a link
        // a dot linked to a paper in another region moves over to that paper's region (and fans out around
        // it); its old region's rim no longer holds it back on the near side
        const ra = anchors.get(hub && hub.cluster >= 0 ? hub.cluster : n.cluster);
        if (hub && Number.isFinite(hub.x)) {
          // a dot linked to a busier one takes its own slot around it, evenly spaced, so the links fan out
          // all the way round instead of piling up on one side
          const tx = hub.x + Math.cos(sat.angle) * sat.dist, ty = hub.y + Math.sin(sat.angle) * sat.dist;
          // only a faint lean toward its slot (so links fan out instead of piling up on one side); the spacing
          // itself comes from the dots pushing apart and the links pulling, so the shape is loose, not a ring
          const s = (S.dragging ? 0.001 : 0.004) * Math.max(alpha, 0.15);
          n.vx += (tx - n.x) * s; n.vy += (ty - n.y) * s;
        } else {
          const sa = n.sub >= 0 ? subAnchors.get(n.sub) : null;
          const a = sa || ra || looseAnchor(n);
          const s = (sa ? 0.075 : ra ? 0.06 : 0.04) * alpha;
          n.vx += (a.x - n.x) * s; n.vy += (a.y - n.y) * s;
        }
        if (!S.dragging) {
          // (not while you drag a dot: its linked dots follow it, wherever you take it)
          // a paper is IN its section: past its section's rim, a firm pull back inside; and it stays out of every
          // other section's cloud (a paper of no section stays out of all of them)
          const own = anchors.get(n.cluster), nr = nodeRadius(n);
          if (own) {
            const dx = n.x - own.x, dy = n.y - own.y, d = Math.hypot(dx, dy), lim = own.r - nr;
            if (d > lim && d > 0) { const over = (Math.min(2.5, (d - lim) * 0.12) * energy(alpha)) / d; n.vx -= dx * over; n.vy -= dy * over; }
          }
          for (const [cid, b] of anchors) {
            if (cid === n.cluster) continue;
            const dx = n.x - b.x, dy = n.y - b.y, lim = b.r + nr + 2 * CLOUD_PAD + 4;
            if (Math.abs(dx) >= lim || Math.abs(dy) >= lim) continue;
            const d = Math.hypot(dx, dy) || 0.01;
            if (d < lim && !clash(own, b)) { const push = (Math.min(2.5, (lim - d) * 0.15) * energy(alpha)) / d; n.vx += dx * push; n.vy += dy * push; }
          }
        }
      }
    }
    // Two regions whose discs overlap (regions you dragged together; a region with subsections that grew over its
    // neighbours): "inside its own region" and "out of the other" can't both hold for their papers. Its own region
    // wins: pushed out of the other one, every paper of the smaller region landed on the same short stretch of the
    // bigger one's rim, on top of each other in a row.
    const clash = (own, b) => !!own && Math.hypot(own.x - b.x, own.y - b.y) < own.r + b.r + 2;
    // papers in no region wait around the outside of the map, not in the middle of the regions
    function looseAnchor(n) {
      const ang = ((strHash(n.id) % 360) / 360) * Math.PI * 2;
      return { x: Math.cos(ang) * outerR, y: Math.sin(ang) * outerR };
    }
    let outerR = 60;
    let satellites = new Map(), nodeById = new Map();
    /** Your links: each dot linked to one with more links than itself is that dot's satellite, with its own
     *  angle around it (evenly spaced, starting from a direction fixed by the hub's id, so it's stable). */
    function layoutSatellites() {
      nodeById = new Map(nodes.map((n) => [n.id, n]));
      const deg = new Map(), pairs = [];
      for (const l of S.links || []) {
        if (l.kind !== 'manual' && l.kind !== 'mention') continue;
        const a = lid(l.source), b = lid(l.target);
        if (a === b) continue;
        pairs.push([a, b]);
        deg.set(a, (deg.get(a) || 0) + 1); deg.set(b, (deg.get(b) || 0) + 1);
      }
      const around = new Map();
      for (const [a, b] of pairs) {
        const da = deg.get(a), db = deg.get(b);
        const [hub, sat] = da > db || (da === db && a < b) ? [a, b] : [b, a];
        if (deg.get(sat) > 2) continue;  // a dot with several links of its own finds its place by them
        if (!around.has(hub)) around.set(hub, new Set());
        around.get(hub).add(sat);
      }
      satellites = new Map();
      for (const [hub, set] of around) {
        const sats = [...set].sort();
        const base = ((strHash(hub) % 360) / 360) * Math.PI * 2;
        sats.forEach((id, i) => {
          if (satellites.has(id)) return;
          satellites.set(id, { hub, angle: base + (i * 2 * Math.PI) / sats.length, dist: 13 + Math.min(10, sats.length * 1.2) });
        });
      }
    }
    force.initialize = (ns) => { nodes = ns; layoutAnchors(); };
    const golden = (ids, R, cx, cy, rot) => {
      const out = new Map();
      ids.forEach((id, i) => {
        const ang = rot + i * 2.39996;
        const rr = ids.length === 1 ? 0 : R * (0.45 + 0.55 * Math.sqrt((i + 0.5) / ids.length));
        out.set(id, { x: cx + Math.cos(ang) * rr, y: cy + Math.sin(ang) * rr });
      });
      return out;
    };
    function layoutAnchors() {
      const top = nodes.filter((n) => n.type !== 'fragment');
      const sizes = new Map(), subSizes = new Map(), subOf = new Map();
      for (const n of top) {
        if (n.cluster >= 0) sizes.set(n.cluster, (sizes.get(n.cluster) || 0) + 1);
        if (n.sub >= 0) { subSizes.set(n.sub, (subSizes.get(n.sub) || 0) + 1); subOf.set(n.sub, n.cluster); }
      }
      const blocks = subsectionBlocks(top);
      for (const [cid, b] of blocks) {  // room for the blocks: a region with subsections is as big as they need
        const r = Math.hypot(b.w / 2, b.h / 2) + 12;
        sizes.set(cid, Math.max(sizes.get(cid) || 1, ((r - 8) / 7.6) ** 2));
      }
      const ids = [...sizes.keys()].sort((a, b) => sizes.get(b) - sizes.get(a));
      // Where regions sit comes from the region layout alone (sizes and how related they are), never from where
      // dots happen to be: it gives the same balanced arrangement around the middle every time, so a dot you
      // placed, or a layout that went lopsided once, can't drag the map into a chain that then sticks.
      const keys = ids.map(regionKey).sort().join('|');
      const prev = lastRegionLayout;
      const keep = prev && prev.keys === keys;
      if (keep) {
        anchors = new Map(ids.map((id) => {
          const p = lastRegionLayout.at.get(regionKey(id));
          return [id, { x: p[0], y: p[1], r: 7.6 * Math.sqrt(sizes.get(id)) + 8, was: true }];
        }));
      } else anchors = packRegions(ids, sizes, affinityLayout(ids, sizes));
      if (anchors.size && !keep) {
        // the map's centre of mass (each region weighted by its papers) sits at the middle, however many regions
        let cx = 0, cy = 0, w = 0;
        for (const [id, a] of anchors) { const k = sizes.get(id) || 1; cx += a.x * k; cy += a.y * k; w += k; }
        cx /= w; cy /= w;
        for (const a of anchors.values()) { a.x -= cx; a.y -= cy; }
      }
      // a region was added or went (a paper in a new region, a region renamed): the regions that were already on
      // the map stay where they were and only the new ones find room, instead of the whole map being arranged
      // afresh (every region, with its papers, jumped somewhere else).
      const kept = [];
      if (prev && !keep) {
        for (const [id, a] of anchors) {
          const p = prev.at.get(regionKey(id));
          if (p && !regionPos[regionKey(id)]) { a.x = p[0]; a.y = p[1]; a.was = true; kept.push(a); }
        }
      }
      // sections you dragged keep the spot you gave them; any other section that would overlap one moves
      // aside to the nearest free spot
      const fixed = [];
      for (const [id, a] of anchors) {
        const pos = regionPos[regionKey(id)];
        if (pos) { a.x = pos[0]; a.y = pos[1]; a.mine = true; fixed.push(a); }
      }
      if (kept.length) {
        // the new regions make room among the kept ones (which hold still), then any kept regions that grew into
        // each other step apart
        for (const a of kept) a.mine = true;
        compactRegions(anchors, true);
        for (const a of kept) delete a.mine;
      }
      compactRegions(anchors, keep || kept.length > 0);
      if (fixed.length) {
        const placed = [...fixed];
        for (const id of ids) {
          const a = anchors.get(id);
          if (a.mine) continue;
          const free = (x, y) => { const B = sectionBox({ ...a, x, y }); return placed.every((p) => !boxesHit(B, sectionBox(p)) && Math.hypot(p.x - x, p.y - y) >= p.r + a.r + 10); };
          if (!free(a.x, a.y)) {
            for (let t = 1; t < 3000; t++) {
              const ang = t * 0.35, rad = t * 0.9, x = a.x + Math.cos(ang) * rad, y = a.y + Math.sin(ang) * rad * 0.8;
              if (free(x, y)) { a.x = x; a.y = y; break; }
            }
          }
          placed.push(a);
        }
      }
      lastRegionLayout = { keys, at: new Map(ids.map((id) => [regionKey(id), [anchors.get(id).x, anchors.get(id).y]])) };
      // a dot you placed keeps its spot within its region, wherever the region now sits
      for (const n of nodes) if (n.__pinRel) { const a = anchors.get(n.cluster) || looseAnchor(n); n.__home = [a.x + n.__pinRel[0], a.y + n.__pinRel[1]]; }
      layoutSatellites();
      outerR = 30;
      for (const a of anchors.values()) outerR = Math.max(outerR, Math.hypot(a.x, a.y) + a.r + 18);
      subAnchors = new Map();
      slots = new Map();
      for (const n of nodes) delete n.__slot;
      for (const cid of ids) {
        const c = anchors.get(cid), b = blocks.get(cid);
        if (b) {  // subsections: each paper on its spot in its block, the block's middle its sub-group's anchor
          for (const [id, p] of b.at) slots.set(id, { cid, col: p, blob: b.blob.get(id) });
          for (const [k, m] of b.mid) subAnchors.set(k, { x: c.x + m[0], y: c.y + m[1] });
          continue;
        }
        const subs = [...subSizes.keys()].filter((s) => subOf.get(s) === cid).sort((a, b) => subSizes.get(b) - subSizes.get(a));
        if (subs.length < 2) continue;
        // the automatic sub-groups stay close round the middle
        const inner = golden(subs, 1.8 * Math.sqrt(sizes.get(cid)) + 2, c.x, c.y, cid * 1.3);
        for (const [k, v] of inner) subAnchors.set(k, v);
      }
      for (const n of nodes) if (slots.has(n.id) && n.type !== 'fragment') n.__slot = true;
    }
    /** Regions with subsections (app/subsections.py), laid out to be read: each subsection a block of short columns
     *  under its name, its papers oldest first (down a column, then the next), the blocks in the order the
     *  subsections were made and then the papers in none, packed in rows round the region's middle. Only who is in
     *  what decides it, so it comes out the same every time and never drifts. cid -> {w, h, at: id -> [dx, dy] from
     *  the region's middle, mid: sub -> [dx, dy]}. */
    function subsectionBlocks(top) {
      const ROW = 6.5, COLW = 27, MAXR = 7, GAPX = 14, TITLE = 11;
      // each block's name gets room of its own: its width and height as set (subTitle), in map units at about the
      // zoom a focused region is shown at (PX per unit); drawn, it wraps to whatever room it then has
      const PX = SUB_PX;
      const nameOf = (k) => { const x = (S.subsections || []).find((q) => q.sub === k); return x ? x.name : k % 1000 === 499 ? 'Not in a subsection' : ''; };
      const regions = new Set(top.filter((n) => n.cluster >= 0 && namedSub(n.sub)).map((n) => n.cluster));
      const out = new Map();
      for (const cid of regions) {
        const made = (S.subsections || []).filter((x) => x.region === cid).map((x) => x.sub);
        const groups = new Map();
        for (const n of top) if (n.cluster === cid) (groups.get(n.sub) || groups.set(n.sub, []).get(n.sub)).push(n);
        const rank = (k) => (made.includes(k) ? made.indexOf(k) : 1e5 + (k % 1000 === 499 ? 1e4 : k));
        const year = (n) => Number(n.year) || 9999;
        const blocks = [...groups.keys()].sort((a, b) => rank(a) - rank(b)).map((k) => {
          const ms = groups.get(k).sort((p, q) => year(p) - year(q) || String(tt(p.title) || p.id).localeCompare(String(tt(q.title) || q.id)));
          const cols = Math.ceil(ms.length / MAXR), rows = Math.ceil(ms.length / cols);
          const nm = nameOf(k), t = nm ? subTitle(regionName(nm), ms.length, SUB_TITLE.maxW) : null, w = (cols - 1) * COLW;
          return { k, ms, cols, rows, w, h: (rows - 1) * ROW, slot: Math.max(w + COLW, t ? t.w / PX + 4 : 0),
            title: Math.max(TITLE, t ? (t.h + 4) / PX + SUB_GAP / (PX * TITLE_MIN) : 0) };
        });
        // rows of blocks about as wide as they are tall altogether (with room for each block's name above it and
        // its papers' names beside it)
        const area = blocks.reduce((t, b) => t + (b.slot + GAPX) * (b.h + b.title + ROW), 0);
        const width = Math.max(...blocks.map((b) => b.slot), Math.sqrt(area) * 1.15);
        const shelves = [];
        for (const b of blocks) {
          let sh = shelves[shelves.length - 1];
          if (!sh || (sh.items.length && sh.w + b.slot > width)) { sh = { items: [], w: 0, h: 0, title: TITLE }; shelves.push(sh); }
          b.x = sh.w; sh.items.push(b); sh.w += b.slot + GAPX; sh.h = Math.max(sh.h, b.h); sh.title = Math.max(sh.title, b.title);
        }
        // under each row, room for the names over the next row
        let y = 0;
        shelves.forEach((sh, i) => { sh.y = y; y += sh.h + (shelves[i + 1] ? shelves[i + 1].title : TITLE) + ROW; sh.w -= GAPX; });
        const H = y - TITLE - ROW, W = Math.max(...shelves.map((sh) => sh.w));
        const at = new Map(), mid = new Map(), blob = new Map();
        for (const sh of shelves) {
          const x0 = -sh.w / 2;  // each row centred
          for (const b of sh.items) {
            // the papers in the middle of the block's room (its name may be wider than they are), a little left of
            // it: their names reach to the right of the dots
            const bx = x0 + b.x + (b.slot - b.w) / 2 - COLW / 4, by = sh.y - H / 2 + TITLE / 3, m = [bx + b.w / 2, by + b.h / 2];
            b.ms.forEach((n, i) => {
              at.set(n.id, [bx + Math.floor(i / b.rows) * COLW, by + (i % b.rows) * ROW]);
              const t = i * 2.39996 + b.k * 0.9, rr = b.ms.length === 1 ? 0 : 5.5 * Math.sqrt(i + 0.5);
              blob.set(n.id, [m[0] + Math.cos(t) * rr, m[1] + Math.sin(t) * rr * 0.92]);
            });
            mid.set(b.k, m);
          }
        }
        out.set(cid, { w: W, h: H + shelves[0].title + ROW, at, mid, blob });
      }
      return out;
    }
    force.relayout = layoutAnchors;
    /** Drag a whole section: its middle, its sub-groups and every dot in it (placed ones keep their place in it). */
    force.moveRegion = (cid, dx, dy) => {
      const a = anchors.get(cid);
      if (!a) return;
      a.x += dx; a.y += dy;
      for (const [sid, sa] of subAnchors) { const m = nodes.find((n) => n.sub === sid); if (m && m.cluster === cid) { sa.x += dx; sa.y += dy; } }
      for (const n of nodes) {
        if (n.cluster !== cid) continue;
        n.x += dx; n.y += dy;
        if (n.__home) n.__home = [n.__home[0] + dx, n.__home[1] + dy];
        if (n.fx !== undefined && Number.isFinite(n.fx)) { n.fx += dx; n.fy += dy; }
      }
    };
    force.regionAt = (cid) => anchors.get(cid) || null;
    /** The region whose disc holds (x, y), the nearest one's if several (null over open map). */
    force.regionAtPoint = (x, y) => {
      let best = null, bd = Infinity;
      for (const [cid, a] of anchors) {
        const d = Math.hypot(x - a.x, y - a.y);
        if (d <= a.r + 4 && d - a.r < bd) { bd = d - a.r; best = cid; }
      }
      return best;
    };
    /** The subsection (its sub id; cid*1000+499 for "Not in a subsection") of region cid whose papers are nearest
     *  (x, y), when one is close enough to mean it; null otherwise or when the region has no subsections. */
    force.subAtPoint = (cid, x, y, skip = null) => {
      let best = null, bd = 16;
      for (const n of nodes) {
        if (n === skip || n.cluster !== cid || n.type === 'fragment' || !slots.has(n.id)) continue;
        const p = force.slotAt(n), d = p ? Math.hypot(x - p[0], y - p[1]) : Infinity;
        if (d < bd) { bd = d; best = n.sub; }
      }
      return best;
    };
    /** Where a paper of a region with subsections sits now: its column spot while that region is focused, its spot
     *  in its subsection's cluster otherwise (null for any other dot). */
    force.slotAt = (n) => {
      const sl = slots.get(n.id), a = sl && anchors.get(sl.cid);
      if (!a) return null;
      const q = S.focusCluster === sl.cid ? sl.col : sl.blob;
      return [a.x + q[0], a.y + q[1]];
    };
    /** After a layout: each section's papers spread over their whole section, from a sunflower of evenly spaced
     *  spots that fills the section's disc (a section grows only as it gets more papers), loosened so it doesn't
     *  read as a grid: each paper leans toward where the layout put it and is offset a little on its own. Which paper takes
     *  which spot follows where the layout put it, so papers that belong together stay side by side. Dots you
     *  placed keep their place, and no spot is given out on top of one. */
    force.arrange = () => {
      const was = new Map(nodes.filter((n) => n.type !== 'fragment' && Number.isFinite(n.x)).map((n) => [n, [n.x, n.y]]));
      const by = new Map();
      for (const n of nodes) {
        if (n.type === 'fragment' || n.cluster == null || n.cluster < 0 || !Number.isFinite(n.x)) continue;
        if (!anchors.has(n.cluster)) continue;
        (by.get(n.cluster) || by.set(n.cluster, { free: [], held: [] }).get(n.cluster))[n.__home || n.__slot || n.fx !== undefined ? 'held' : 'free'].push(n);
      }
      for (const [cid, { free, held }] of by) {
        if (!free.length) continue;
        const a = anchors.get(cid);
        const inside = held.filter((m) => Math.hypot(m.x - a.x, m.y - a.y) < a.r);
        const count = free.length + inside.length;
        let rMax = 0;
        for (const n of free) rMax = Math.max(rMax, nodeRadius(n));
        // spots fill the disc evenly: spot i at radius c * sqrt(i + 0.5), turning by the golden angle
        const c = Math.max(rMax * 2 + 1.5, Math.min(9, (a.r - rMax - 1.5) / Math.sqrt(count)));
        const rot = (strHash(regionKey(cid)) % 360) * (Math.PI / 180);
        let spots = [];
        for (let i = 0; i < count; i++) {
          const rr = count === 1 ? 0 : c * Math.sqrt(i + 0.5), t = rot + i * 2.39996;
          spots.push([a.x + Math.cos(t) * rr, a.y + Math.sin(t) * rr * 0.92]);
        }
        for (const m of inside) {  // the spot nearest a dot you placed is its own
          let bi = -1, bd = Infinity;
          spots.forEach((p, i) => { const d = (p[0] - m.x) ** 2 + (p[1] - m.y) ** 2; if (d < bd) { bd = d; bi = i; } });
          if (bi >= 0) spots.splice(bi, 1);
        }
        // where the layout put each paper, scaled to the spots' spread, decides which spot it takes
        let mx = 0, my = 0;
        for (const n of free) { mx += n.x; my += n.y; }
        mx /= free.length; my /= free.length;
        const rms = (pts) => Math.sqrt(pts.reduce((s, [x, y]) => s + x * x + y * y, 0) / Math.max(1, pts.length)) || 1;
        const sx = rms(spots.map(([x, y]) => [x - a.x, y - a.y])) / rms(free.map((n) => [n.x - mx, n.y - my]));
        const want = free.map((n) => [n, a.x + (n.x - mx) * sx, a.y + (n.y - my) * sx]);
        // the outermost papers choose first (each its nearest spot still open), so the edge stays the edge
        want.sort((p, q) => ((q[1] - a.x) ** 2 + (q[2] - a.y) ** 2) - ((p[1] - a.x) ** 2 + (p[2] - a.y) ** 2) || (p[0].id < q[0].id ? -1 : 1));
        const taken = new Uint8Array(spots.length);
        for (const [n, wx, wy] of want) {
          let bi = -1, bd = Infinity;
          for (let i = 0; i < spots.length; i++) {
            if (taken[i]) continue;
            const d = (spots[i][0] - wx) ** 2 + (spots[i][1] - wy) ** 2;
            if (d < bd) { bd = d; bi = i; }
          }
          if (bi < 0) continue;
          taken[bi] = 1;
          // not a grid: each paper leans a quarter of the way toward where the layout wanted it (so close
          // papers sit a little closer), plus a small offset of its own, fixed by its id so it never jitters
          const h = strHash(n.id), ja = ((h % 360) / 180) * Math.PI, jr = c * (0.12 + 0.22 * (((h >> 9) % 100) / 100));
          let x = spots[bi][0] + (wx - spots[bi][0]) * 0.25 + Math.cos(ja) * jr;
          let y = spots[bi][1] + (wy - spots[bi][1]) * 0.25 + Math.sin(ja) * jr;
          const dx = x - a.x, dy = y - a.y, d = Math.hypot(dx, dy), lim = a.r - nodeRadius(n) - 1;
          if (d > lim && d > 0) { x = a.x + (dx / d) * lim; y = a.y + (dy / d) * lim; }
          n.x = x; n.y = y; n.vx = 0; n.vy = 0;
        }
        // and no two papers closer than a clear gap (the loose placement can bring a pair too close)
        const mem = free.concat(inside);
        for (let pass = 0; pass < 6; pass++) {
          let moved = false;
          for (let i = 0; i < free.length; i++) {
            const p = free[i];
            for (const q of mem) {
              if (q === p) continue;
              const min = nodeRadius(p) + nodeRadius(q) + Math.max(3, c * 0.9);
              let dx = p.x - q.x, dy = p.y - q.y, d = Math.hypot(dx, dy);
              if (d >= min) continue;
              if (d < 1e-6) { dx = 1; dy = 0; d = 1; }
              const push = (min - d) * (free.includes(q) ? 0.5 : 1);
              p.x += (dx / d) * push; p.y += (dy / d) * push;
              if (free.includes(q)) { q.x -= (dx / d) * push; q.y -= (dy / d) * push; }
              moved = true;
            }
          }
          if (!moved) break;
        }
      }
      // papers in no section: evenly spaced round the outside of the map, in the order they sit there now
      const loose = nodes.filter((n) => n.type !== 'fragment' && (n.cluster == null || n.cluster < 0 || !anchors.has(n.cluster))
        && !n.__home && n.fx === undefined && Number.isFinite(n.x) && !nodeHidden(n.id));
      if (loose.length) {
        loose.sort((p, q) => Math.atan2(p.y, p.x) - Math.atan2(q.y, q.x) || (p.id < q.id ? -1 : 1));
        const R = Math.max(outerR, (loose.length * 9) / (2 * Math.PI));
        const t0 = Math.atan2(loose[0].y, loose[0].x);
        loose.forEach((n, i) => { const t = t0 + (i / loose.length) * Math.PI * 2; n.x = Math.cos(t) * R; n.y = Math.sin(t) * R * 0.92; n.vx = 0; n.vy = 0; });
      }
      // a paper's highlights move with it, by the same amount
      for (const n of nodes) {
        if (n.type !== 'fragment' || !n.parent || !Number.isFinite(n.x)) continue;
        const p = nodeById.get(n.parent), w = was.get(p);
        if (p && w) { n.x += p.x - w[0]; n.y += p.y - w[1]; }
      }
    };
    /** After a layout: every dot inside its own section and out of the others (dots you placed stay put). */
    force.contain = () => {
      const free = (n) => n.type !== 'fragment' && !n.__home && !n.__slot && n.fx === undefined && Number.isFinite(n.x);
      const dots = nodes.filter((n) => n.type !== 'fragment' && Number.isFinite(n.x));
      const size = dots.map(nodeRadius);  // (once: every pair is looked at, millions of them in a big library)
      for (let it = 0; it < 8; it++) {
        let moved = false;
        // dots in the same space never sit on each other: push overlapping pairs apart (a dot you placed stays)
        for (let i = 0; i < dots.length; i++) {
          const a = dots[i];
          for (let j = i + 1; j < dots.length; j++) {
            const b = dots[j], min = size[i] + size[j] + 1.5;
            let dx = b.x - a.x, dy = b.y - a.y;
            if (Math.abs(dx) >= min || Math.abs(dy) >= min) continue;
            let d = Math.hypot(dx, dy);
            if (d >= min) continue;
            if (d < 1e-6) { dx = 1; dy = 0; d = 1; }
            const fa = free(a), fb = free(b);
            if (!fa && !fb) continue;
            const push = (min - d) / d, wa = fa && fb ? 0.5 : fa ? 1 : 0;
            moved = true;
            a.x -= dx * push * wa; a.y -= dy * push * wa;
            b.x += dx * push * (1 - wa); b.y += dy * push * (1 - wa);
          }
        }
        for (const n of nodes) {
          if (n.type === 'fragment' || n.__home || n.__slot || n.fx !== undefined || !Number.isFinite(n.x)) continue;
          const own = anchors.get(n.cluster), r = nodeRadius(n);
          if (own) {
            const dx = n.x - own.x, dy = n.y - own.y, d = Math.hypot(dx, dy), lim = Math.max(1, own.r - r - 1);
            if (d > lim) { n.x = own.x + (dx / d) * lim; n.y = own.y + (dy / d) * lim; moved = true; }
          }
          for (const [cid, b] of anchors) {
            if (cid === n.cluster) continue;
            const dx = n.x - b.x, dy = n.y - b.y, lim = b.r + r + 2 * CLOUD_PAD + 4;
            if (Math.abs(dx) >= lim || Math.abs(dy) >= lim) continue;
            const d = Math.hypot(dx, dy) || 0.01;
            if (d < lim && !clash(own, b)) { n.x = b.x + (dx / d) * lim; n.y = b.y + (dy / d) * lim; moved = true; }
          }
        }
        if (!moved) break;
      }
    };
    force.clash = (a, b) => clash(anchors.get(a), anchors.get(b) || { x: 0, y: 0, r: -Infinity });
    /** How far the spot (x, y) breaks what contain() keeps for this dot: past the edge of its own region, or into
     *  another region it doesn't overlap. 0 for a spot contain() would leave alone. */
    force.outside = (n, x, y) => {
      const own = anchors.get(n.cluster), r = nodeRadius(n);
      let out = 0;
      if (own) out += Math.max(0, Math.hypot(x - own.x, y - own.y) - Math.max(1, own.r - r - 1));
      for (const [cid, b] of anchors) {
        if (cid === n.cluster || clash(own, b)) continue;
        out += Math.max(0, b.r + r + 2 * CLOUD_PAD + 4 - Math.hypot(x - b.x, y - b.y));
      }
      return out;
    };
    /** Last of all, whatever the steps before did: no two dots on top of each other, anywhere on the map (two regions
     *  side by side each spread their own papers and know nothing of the other's). An overlapping pair steps apart
     *  the short way; a dot you placed, a subsection's paper and a dot kept on its spot stay, the other one moves.
     *  Only overlapping dots move, so a map that is fine is left exactly as it is. Returns whether any moved. */
    force.apart = () => {
      const dots = nodes.filter((n) => n.type !== 'fragment' && Number.isFinite(n.x) && Number.isFinite(n.y));
      const fixed = (n) => !!n.__home || !!n.__slot || n.fx !== undefined;
      // the clear space between two dots' edges: enough to see also zoomed out to fit a big library, where a small
      // dot is drawn larger than its size in the map (MIN_DOT_PX)
      const APART = 2.5, CELL = 9, key = (cx, cy) => cx * 73856093 ^ cy * 19349663;
      let any = false;
      for (let pass = 0; pass < 24; pass++) {
        const grid = new Map();
        dots.forEach((n, i) => { const k = key(Math.floor(n.x / CELL), Math.floor(n.y / CELL)); (grid.get(k) || grid.set(k, []).get(k)).push(i); });
        let moved = false;
        for (let i = 0; i < dots.length; i++) {
          const a = dots[i], cx = Math.floor(a.x / CELL), cy = Math.floor(a.y / CELL);
          for (let gx = cx - 1; gx <= cx + 1; gx++) for (let gy = cy - 1; gy <= cy + 1; gy++) {
            for (const j of grid.get(key(gx, gy)) || []) {
              if (j <= i) continue;
              const b = dots[j], min = nodeRadius(a) + nodeRadius(b) + APART;
              let dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy);
              if (d >= min) continue;
              const fa = fixed(a), fb = fixed(b);
              if (fa && fb) continue;
              if (d < 1e-6) { const t = (strHash(a.id + b.id) % 360) * (Math.PI / 180); dx = Math.cos(t); dy = Math.sin(t); d = 1; }
              const push = min + 0.05 - Math.hypot(b.x - a.x, b.y - a.y), wa = fa ? 0 : fb ? 1 : 0.5;
              a.x -= (dx / d) * push * wa; a.y -= (dy / d) * push * wa;
              b.x += (dx / d) * push * (1 - wa); b.y += (dy / d) * push * (1 - wa);
              moved = any = true;
            }
          }
        }
        if (!moved) break;
      }
      return any;
    };
    /** where a dot is pulled to: its sub-group, region, or spot around the outside */
    force.anchorOf = (n) => (n.sub >= 0 && subAnchors.get(n.sub)) || anchors.get(n.cluster) || looseAnchor(n);
    force.regionAnchorOf = (n) => anchors.get(n.cluster) || looseAnchor(n);
    return force;
  }
  /** Regions as discs sized by how many papers they hold (area grows with the count), packed around the
   *  centre without overlapping and with a clear gap between them, biggest first: each new disc takes the
   *  free spot nearest the centre along an outward spiral. Returns id -> {x, y, r}. */
  /** Where regions would sit if distance followed relatedness: closely related regions (similar papers,
   *  your links, shared topics and questions; the server's `near`) side by side, unrelated ones further
   *  out. A small spring layout on the regions alone; packRegions then spaces them so none overlap. */
  function affinityLayout(ids, sizes) {
    const GAP = 14, n = ids.length, at = new Map(ids.map((id, i) => [id, i]));
    const rad = Float64Array.from(ids, (id) => 6.2 * Math.sqrt(sizes.get(id)) + 7);
    const X = new Float64Array(n), Y = new Float64Array(n);
    for (let i = 0; i < n; i++) {  // start on a golden spiral so the result doesn't depend on chance
      const a = i * 2.39996, r = i ? 30 * Math.sqrt(i) : 0;
      X[i] = Math.cos(a) * r; Y[i] = Math.sin(a) * r * 0.8;
    }
    const result = () => new Map(ids.map((id, i) => [id, { x: X[i], y: Y[i] }]));
    if (n < 3) return result();
    const near = ids.map(() => []);  // each region's related ones: [its place in ids, how much]
    for (const c of S.clusters || []) {
      if (at.has(c.id)) for (const [o, w] of c.near || []) if (at.has(o)) near[at.get(c.id)].push([at.get(o), Number(w) || 0]);
    }
    const W = new Float64Array(n);  // the region at hand's: 0 for the many it has nothing to do with
    for (let it = 0; it < 300; it++) {
      const step = 0.12 * (1 - it / 300) + 0.02;
      for (let i = 0; i < n; i++) {
        const ax = X[i], ay = Y[i], ar = rad[i];
        let fx = 0, fy = 0;
        for (const [j, w] of near[i]) W[j] = w;
        for (let j = 0; j < n; j++) {
          if (i === j) continue;
          // related: rest just apart; unrelated: only a little further, and only pushed apart (never pulled
          // out to a set distance), so three regions make a triangle around the middle rather than a chain
          const w = W[j], want = (ar + rad[j] + GAP) * (1 + 0.5 * (1 - Math.min(1, w * 1.6)));
          const dx = ax - X[j], dy = ay - Y[j];
          // far apart and unrelated, as nearly every pair of hundreds is: seen without the slower exact distance
          if (w <= 0 && dx * dx + dy * dy > want * want * 1.000001) continue;
          const d = Math.hypot(dx, dy) || 0.01;
          if (w <= 0 && d >= want) continue;
          const pull = (d - want) / d * (w > 0 ? 0.5 + w : 0.3);
          fx -= dx * pull; fy -= dy * pull;
        }
        for (const [j] of near[i]) W[j] = 0;
        // and every region is drawn toward the middle, bigger ones more, so the map stays round and centred
        const g = 0.06 * Math.sqrt(sizes.get(ids[i]));
        fx -= ax * g; fy -= ay * g;
        X[i] += fx * step / n; Y[i] += fy * step / n;
      }
    }
    // centre it, so the map stays around the middle
    let cx = 0, cy = 0;
    for (let i = 0; i < n; i++) { cx += X[i]; cy += Y[i]; }
    cx /= n; cy /= n;
    for (let i = 0; i < n; i++) { X[i] -= cx; Y[i] -= cy; }
    return result();
  }
  /** Pull the sections in toward the middle until each one sits a set gap from its neighbours, never further:
   *  the related-regions layout says which sections sit side by side, and this keeps that arrangement but
   *  closes the empty space it leaves between unrelated ones (which made the map spread out). Each section is
   *  a box, not a circle: its papers' disc, room either side for their titles, and a band on top for its name,
   *  so neither titles nor names run into the next section. Sections you dragged stay where you put them; the
   *  others pack around them. */
  const REGION_GAP = 2 * 9 + 16;  // two cloud margins (CLOUD_PAD) and clear space between them: clouds never touch
  const SECTION_SIDE = 22;        // graph units each side of a section's disc for its papers' titles
  const SECTION_HEAD = 22;        // graph units above it for its name
  const GAP_X = 10, GAP_Y = 10;   // clear space between two sections' boxes
  /** a section's box: centre and half sizes: its papers, room either side for their names, and its own name on top */
  const sectionBox = (a) => {
    const head = a.head || SECTION_HEAD, hh = (a.r * 1.82 + head) / 2;
    return { cx: a.x, cy: a.y + a.r * 0.91 - hh, hw: Math.max(a.r + SECTION_SIDE, a.half || 0), hh };
  };
  const boxesHit = (A, B) => Math.abs(A.cx - B.cx) < A.hw + B.hw && Math.abs(A.cy - B.cy) < A.hh + B.hh;
  /** Pack, with room for each section's name at the size it has when the whole map is in view. How much that is in map
   *  units depends on that zoom, and the zoom on the packing: so pack, measure, and pack again. A few starting shapes
   *  are tried and the one that shows the most at once is kept. (For a screen of one fixed size, so the map doesn't
   *  rearrange with the window.) */
  function compactRegions(anchors, keep = false) {
    const all = [...anchors.entries()];
    const start = new Map(all.map(([id, a]) => [id, [a.x, a.y]]));
    const text = new Map();
    for (const [id] of all) {
      const info = (S.clusters || []).find((c) => c.id === id);
      if (info && info.label) text.set(id, titleText(info.label, info.size || 0));
    }
    const f = titleFit(all.length), W = 1240, H = 700;
    const fitK = () => {
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const [, a] of all) { const b = sectionBox(a); x0 = Math.min(x0, b.cx - b.hw); x1 = Math.max(x1, b.cx + b.hw); y0 = Math.min(y0, b.cy - b.hh); y1 = Math.max(y1, b.cy + b.hh); }
      return Math.min(6, W / Math.max(1, x1 - x0), H / Math.max(1, y1 - y0));
    };
    let best = null;
    // keep: the regions are where they were last time; only make room where one grew
    for (const shape of keep ? [null] : all.length > 40 ? [[1.35, 0.8]] : [[1.35, 0.8], [1, 1], [1.8, 0.6], [2.4, 0.45]]) {
      let k = 2;
      for (let it = 0; it < 4; it++) {
        for (const [id, a] of all) {
          const t = text.get(id), p = start.get(id);
          a.x = p[0]; a.y = p[1];
          a.head = t ? Math.max(SECTION_HEAD * 0.6, ((TITLE_GAP + t.h) * f + 10) / k) : SECTION_HEAD;
          a.half = t ? (t.w * f) / 2 / k + 5 / k : 0;
        }
        packBoxes(anchors, shape);
        const now = fitK();
        if (Math.abs(now - k) < 0.02 * k) { k = now; break; }
        k = it ? (k + now) / 2 : now;
      }
      k = fitK();
      if (!best || k > best.k * 1.03) best = { k, at: all.map(([, a]) => [a.x, a.y, a.head, a.half]) };
    }
    if (best) all.forEach(([, a], i) => { [a.x, a.y, a.head, a.half] = best.at[i]; });
  }
  /** push overlapping section boxes apart (a section you dragged stays put) */
  function clearBoxes(all, passes) {
    // the boxes as sectionBox gives them, in plain rows of numbers: hundreds of sections are billions of comparisons
    const n = all.length, X = Float64Array.from(all, (a) => a.x), Y = Float64Array.from(all, (a) => a.y);
    const box = all.map(sectionBox), HW = Float64Array.from(box, (b) => b.hw), HH = Float64Array.from(box, (b) => b.hh);
    const DOWN = Float64Array.from(all, (a) => a.r * 0.91), CY = Y.map((y, i) => y + DOWN[i] - HH[i]);  // the boxes' middles
    let moved = true;
    for (let p = 0; p < passes && moved; p++) {
      moved = false;
      for (let i = 0; i < n; i++) {
        const a = all[i], ahw = HW[i], ahh = HH[i];
        let ax = X[i], ay = CY[i];
        for (let j = i + 1; j < n; j++) {
          const dx = X[j] - ax, w = ahw + HW[j], dy = CY[j] - ay, h = ahh + HH[j];
          // (one & for both: nearly every pair is apart, and two tests in turn cost half as much again)
          if (!((Math.abs(dx) < w + GAP_X) & (Math.abs(dy) < h + GAP_Y))) continue;
          const b = all[j];
          if (a.mine && b.mine) continue;
          // two sections that were already on the map hold still until one grows into half the usual gap: a
          // paper added to one doesn't nudge its neighbours (and all their papers) by a fraction of a pixel
          const k = a.was && b.was ? 0.5 : 1;
          const ox = w + GAP_X * k - Math.abs(dx), oy = h + GAP_Y * k - Math.abs(dy);
          if (ox <= 0.01 || oy <= 0.01) continue;
          // apart along the axis that needs the shorter move for the boxes' shape (a wide box would otherwise
          // always be pushed up or down, and the sections would stack into one tall column)
          const wa = a.mine ? 0 : b.mine ? 1 : 0.5;
          let mx = 0, my = 0;
          if (ox / w < oy / h) mx = (dx === 0 ? 1 : Math.sign(dx)) * ox; else my = (dy === 0 ? 1 : Math.sign(dy)) * oy;
          X[i] -= mx * wa; Y[i] -= my * wa;
          X[j] += mx * (1 - wa); Y[j] += my * (1 - wa);
          ax = X[i]; ay = CY[i] = Y[i] + DOWN[i] - ahh; CY[j] = Y[j] + DOWN[j] - HH[j];
          moved = true;
        }
      }
    }
    all.forEach((a, i) => { a.x = X[i]; a.y = Y[i]; });
  }
  function packBoxes(anchors, shape) {
    const all = [...anchors.values()];
    if (all.length < 2) return;
    const free = all.filter((a) => !a.mine);
    if (!free.length) return;
    if (!shape) { clearBoxes(all, 80); return; }
    const clear = (passes) => clearBoxes(all, passes);
    // the shape of a screen: spread the arrangement sideways and flatten it before packing
    for (const a of free) { a.x *= shape[0]; a.y *= shape[1]; }
    clear(80);  // first make room, from where the related-regions layout put them
    // the middle the free sections gather round: the papers' centre of mass, as packRegions left it
    let cx = 0, cy = 0, w = 0;
    for (const a of free) { const k = a.r * a.r; cx += a.x * k; cy += a.y * k; w += k; }
    cx /= w; cy /= w;
    for (let it = 0; it < 160; it++) {
      const pull = 0.12 * (1 - it / 200);
      for (const a of free) {
        const dx = cx - a.x, dy = cy - a.y, d = Math.hypot(dx, dy);
        if (d < 1e-6) continue;
        const step = Math.min(d, d * pull + 1.5);
        // pulled in harder from above and below: the map spreads out sideways, the shape of a screen
        a.x += (dx / d) * step; a.y += (dy / d) * step * 1.2;
      }
      clear(6);
    }
    clear(80);
  }
  function packRegions(ids, sizes, now = new Map()) {
    const GAP = 2 * 9 + 16;  // two cloud margins (CLOUD_PAD) and clear space between them: clouds never touch
    const out = new Map(), placed = [];
    const settled = now.size >= Math.max(1, ids.length * 0.6);  // a layout to keep (or the related-regions one)
    for (const id of ids) {
      const r = 7.6 * Math.sqrt(sizes.get(id)) + 8;  // room for its papers without crowding
      const o = settled && now.get(id) ? now.get(id) : { x: 0, y: 0 };
      let spot = null;
      if (!placed.length) spot = settled && now.get(id) ? { x: o.x, y: o.y } : { x: 0, y: 0 };
      for (let t = 0; !spot && t < 4000; t++) {
        const ang = t * 0.35 + id * 0.7, rad = t ? 2 + t * 0.9 : 0;
        const x = o.x + Math.cos(ang) * rad, y = o.y + Math.sin(ang) * rad * 0.8;  // a little wider than tall, like a screen
        if (placed.every((p) => {  // (well clear, as most are, is seen without the slower exact distance)
          const dx = p.x - x, dy = p.y - y, lim = p.r + r + GAP;
          return dx * dx + dy * dy > lim * lim * 1.000001 || Math.hypot(dx, dy) >= lim;
        })) spot = { x, y };
      }
      spot = spot || { x: placed.length * 50, y: 0 };
      const d = { x: spot.x, y: spot.y, r };
      placed.push(d); out.set(id, d);
    }
    return out;
  }
  /** Every dot in its own space: a line passing over a dot it doesn't connect to pushes that dot sideways, off the
   *  line (the lines are the traces linkGeom draws, so the clearance is measured against what you see). A dot you
   *  placed stays where it is: the line's own ends move a little instead. Not while you drag.
   *  force.settle() finishes the job when the layout stops. The layout stops on a clock (cooldownTime), so a slow
   *  computer gets fewer steps and can stop with a dot still on a line; and a dot can be caught between lines that
   *  push it opposite ways (inside a group of similar papers, every pair joined). settle moves each such dot to
   *  the nearest spot that is clear of every line, of the other dots, and whose own lines then cross no other
   *  dot. Returns whether anything moved. */
  function edgeClearForce() {
    let nodes = [];
    const MARGIN = 2.2;  // clear space between a dot's edge and a line, in graph units
    const shownLines = () => {
      const geoms = [];
      for (const l of S.links || []) {
        if (l.kind === 'part' || !linkResting(l)) continue;
        const g = linkGeom(l, false);
        if (!g) continue;
        const P = g.pts;
        let minx = Infinity, maxx = -Infinity, miny = Infinity, maxy = -Infinity;
        for (let i = 0; i < P.length; i += 2) {
          if (P[i] < minx) minx = P[i]; if (P[i] > maxx) maxx = P[i];
          if (P[i + 1] < miny) miny = P[i + 1]; if (P[i + 1] > maxy) maxy = P[i + 1];
        }
        geoms.push({ l, P, a: lid(l.source), b: lid(l.target), minx, maxx, miny, maxy });
      }
      return geoms;
    };
    // the nearest point of a trace to (x, y): [distance squared, x, y, segment dx, segment dy]
    const nearest = (P, x, y) => {
      let best = Infinity, bx = 0, by = 0, sdx = 1, sdy = 0;
      for (let i = 0; i + 3 < P.length; i += 2) {
        const px = P[i], py = P[i + 1], vx = P[i + 2] - px, vy = P[i + 3] - py, len2 = vx * vx + vy * vy;
        let t = len2 ? ((x - px) * vx + (y - py) * vy) / len2 : 0;
        t = t < 0 ? 0 : t > 1 ? 1 : t;
        const cx = px + vx * t, cy = py + vy * t, d2 = (x - cx) * (x - cx) + (y - cy) * (y - cy);
        if (d2 < best) { best = d2; bx = cx; by = cy; sdx = vx; sdy = vy; }
      }
      return [best, bx, by, sdx, sdy];
    };
    const near = (g, x, y, c) => !(x < g.minx - c || x > g.maxx + c || y < g.miny - c || y > g.maxy + c)
      && nearest(g.P, x, y)[0] < c * c;
    const placed = (n) => !!n.__home || !!n.__slot || n.fx !== undefined;

    // Near the end of each layout, plan once where every dot still sitting on a line should go (settle, below),
    // then ease each one there over the last seconds (an exponential glide, so it slows as it arrives).
    let planned = 0;  // how many of the two planning passes have run in this layout
    const glide = () => {
      for (const n of nodes) {
        if (!n.__clearTo) continue;
        const dx = n.__clearTo[0] - n.x, dy = n.__clearTo[1] - n.y;
        if (Math.hypot(dx, dy) < 0.02 || n.__home || n.__slot || n.fx !== undefined) { delete n.__clearTo; continue; }
        // blended into the dot's own motion, so it curves smoothly toward the spot instead of changing course at once
        n.vx = n.vx * 0.75 + dx * 0.03; n.vy = n.vy * 0.75 + dy * 0.03;
      }
    };
    function force(alpha) {
      if (S.dragging || !nodes.length) return;
      // two passes while the layout is still cooling, so every slide happens inside its ease-out: one as it
      // slows, and one for anything a line has drifted onto since
      if (alpha > 0.15) { if (planned) { planned = 0; for (const n of nodes) delete n.__clearTo; } }
      else if (planned === 0 && alpha < 0.1) { planned = 1; force.plan(); }
      else if (planned === 1 && alpha < 0.035) { planned = 2; force.plan(); }
      glide();
    }
    /** settle() run as a plan: find each stuck dot's clear spot, put every dot back, and let glide() take it there */
    force.plan = () => {
      const was = new Map(nodes.map((n) => [n, [n.x, n.y, n.vx, n.vy]]));
      force.settle();
      for (const [n, [x, y, vx, vy]] of was) {
        if (n.x !== x || n.y !== y) n.__clearTo = [n.x, n.y];
        n.x = x; n.y = y; n.vx = vx; n.vy = vy;
      }
    };

    force.settle = () => {
      if (S.dragging || !nodes.length) return false;
      const dots = nodes.filter((n) => n.type !== 'fragment' && Number.isFinite(n.x) && Number.isFinite(n.y));
      const own = new Map();  // a dot's own lines, which move with it
      for (const l of S.links || []) {
        if (l.kind === 'part' || !linkResting(l)) continue;
        for (const e of [l.source, l.target]) if (e && typeof e === 'object') (own.get(e.id) || own.set(e.id, []).get(e.id)).push(l);
      }
      let any = false;
      // a dot steps off a line only to a spot no further outside its region than where it is: it used to step out of
      // its region (by as much as the search reaches), and the region rule matters more than the line
      const rf = fg && fg.d3Force('regions'), outside = rf && rf.outside ? rf.outside : () => 0;
      const until = performance.now() + 80;  // a big library on a slow computer: never hold the window up long
      for (let round = 0; round < 8 && performance.now() < until; round++) {
        const geoms = shownLines();
        const onLine = (n, x, y) => {
          const c = nodeRadius(n) + MARGIN;
          return geoms.some((g) => g.a !== n.id && g.b !== n.id && near(g, x, y, c));
        };
        const stuck = dots.filter((n) => !placed(n) && onLine(n, n.x, n.y));
        if (!stuck.length) break;
        let moved = false;
        for (const n of stuck) {
          if (performance.now() > until) break;
          const x0 = n.x, y0 = n.y, r = nodeRadius(n);
          // how many other dots its own lines touch, drawn from (x, y)
          const crossed = (x, y) => {
            n.x = x; n.y = y;
            let k = 0;
            for (const l of own.get(n.id) || []) {
              const g = linkGeom(l, false);
              if (!g) continue;
              const a = lid(l.source), b = lid(l.target);
              for (const m of dots) if (m.id !== a && m.id !== b && nearest(g.pts, m.x, m.y)[0] < (nodeRadius(m) + 0.5) ** 2) k++;
            }
            n.x = x0; n.y = y0;
            return k;
          };
          const already = crossed(x0, y0), out0 = outside(n, x0, y0) + 1e-9;
          const fits = (x, y) => {
            if (onLine(n, x, y) || outside(n, x, y) > out0) return false;
            for (const m of dots) if (m !== n && Math.hypot(m.x - x, m.y - y) < r + nodeRadius(m) + 0.9) return false;
            return crossed(x, y) <= already;  // moving it doesn't put its own lines over more dots
          };
          // rings out from where it is, nearest first; the first spot that fits wins
          const turn = (strHash(n.id) % 360) * (Math.PI / 180);
          let to = null;
          for (let ring = 1; ring <= 40 && !to; ring++) {
            const rad = ring * 0.8, steps = Math.max(8, Math.round(rad * 3));
            for (let i = 0; i < steps && !to; i++) {
              const t = turn + (i / steps) * Math.PI * 2, x = x0 + Math.cos(t) * rad, y = y0 + Math.sin(t) * rad;
              if (fits(x, y)) to = [x, y];
            }
          }
          if (to) { n.x = to[0]; n.y = to[1]; n.vx = 0; n.vy = 0; moved = any = true; }
        }
        if (!moved) break;
      }
      return any;
    };
    force.initialize = (ns) => { nodes = ns; };
    return force;
  }
  /** simple collision (avoids loading d3-force just for forceCollide) */
  function collideForce() {
    let nodes = [];
    function force() {
      const n = nodes.length, size = nodes.map((m) => nodeRadius(m) + (m.type === 'fragment' ? 0.4 : 0.9));
      for (let i = 0; i < n; i++) {
        const a = nodes[i], ra = size[i];  // dots may sit close; they just don't overlap
        for (let j = i + 1; j < n; j++) {
          const b = nodes[j];
          const rb = size[j];
          let dx = b.x - a.x, dy = b.y - a.y;
          const min = ra + rb;
          if (dx > min || dx < -min || dy > min || dy < -min) continue;
          let d2 = dx * dx + dy * dy;
          if (d2 >= min * min) continue;
          if (d2 === 0) { dx = Math.random() - 0.5; dy = Math.random() - 0.5; d2 = dx * dx + dy * dy; }
          const d = Math.sqrt(d2), push = ((min - d) / d) * 0.5;
          dx *= push; dy *= push;
          b.vx += dx; b.vy += dy; a.vx -= dx; a.vy -= dy;
        }
      }
    }
    force.initialize = (ns) => { nodes = ns; };
    return force;
  }

  function initGraph() {
    if (typeof window.ForceGraph !== 'function') {
      graphEl.appendChild(h('div', { class: 'empty-state' }, h('div', { class: 'empty-card' },
        h('h1', { text: 'The graph could not load' }),
        h('p', { text: 'The force-graph library did not load from static/vendor/. Check that folder exists, then reload. Notes, search and chat still work.' }))));
      return;
    }
    fg = window.ForceGraph()(graphEl)
      .backgroundColor('rgba(0,0,0,0)')
      .nodeId('id')
      .nodeRelSize(1)
      .nodeVal((n) => { const r = nodeRadius(n); return r * r; })
      // no tooltip that follows the mouse: hovering a dot shows its title and details at the dot (drawNode)
      .nodeLabel(() => '')
      .nodeCanvasObject(drawNode)
      .nodePointerAreaPaint((n, color, ctx, k) => {
        // what you can click: the dot as drawn (with its ring of notes) plus about 6 screen pixels, at any zoom.
        // A fixed size in map units grew with the zoom and, zoomed far in, covered empty map around the dot.
        k = k || 1;
        const r = Math.max(n.__outer || drawnRadius(n, k), 3 / k) + 6 / k;
        const x = n.x + (shiftOn ? 0 : n.__dx || 0), y = n.y + (shiftOn ? 0 : n.__dy || 0);
        ctx.fillStyle = color; ctx.beginPath(); ctx.arc(x, y, r, 0, 2 * Math.PI); ctx.fill();
        // (the open card isn't painted here: this map is redrawn only every 0.8 s, and a card left on it
        // would keep a closed card's dot hovered and reopen it.)
      })
      .nodeVisibility((n) => !nodeHidden(n.id))
      .linkVisibility(linkOnMap)
      .linkCurvature(0)
      .linkPointerAreaPaint((l, color, ctx, k) => {
        const g = linkGeom(l); if (!g) return;
        ctx.strokeStyle = color; ctx.lineWidth = 7 / (k || 1);
        ctx.beginPath(); tracePath(ctx, g, 0, 0); ctx.stroke();
      })
      .linkCanvasObjectMode(() => 'replace')
      .linkCanvasObject(drawLink)
      .linkWidth(() => 1)
      .linkHoverPrecision(6)
      // no tooltip on a trace: hovering highlights it and shows the pointer; a click explains the link
      .linkLabel(() => '')
      .onNodeHover((n) => { S.hoverRaw = n || null; hoverNow(); })  // its connections light up (and fade back) over ~150 ms
      .onLinkHover((l) => { const at = pointerAt && lineAt(pointerAt[0], pointerAt[1]); setHoverLink(S.hover ? null : at || l || null); })
      .onNodeClick((n, e) => { if (regionTagClick(e)) return; { const c = (S.shifted || []).length && S.hover && S.nodes.get(S.hover); if (onItsPlace(c)) n = c; } nodeClicked(n, e); })
      .onNodeRightClick((n, e) => nodeMenu(n, e))
      // drop a dot where you want it and it stays there (and next time); drag it again any time
      .onNodeDrag((n) => { if (S.dragNode !== n) dragBefore = beforeDrag(n); S.dragging = true; S.dragNode = n; motion.tween = null; dragNeighbours(n); dropHint(n); runMotion(); })
      .onNodeDragEnd((n) => { S.dragging = false; S.dragNode = null; dragLast = null; if (n && Number.isFinite(n.x) && Number.isFinite(n.y)) dropNode(n); })
      .onLinkRightClick((l, e) => linkMenu((e && lineAt(e.clientX, e.clientY)) || l, e))
      .onBackgroundClick((e) => {
        if (S.swallowClick && performance.now() - S.swallowClick < 400) return;  // the end of a section drag
        if (regionTagClick(e)) return;
        { const t = e && textNodeAt(e.clientX, e.clientY); if (t) { nodeClicked(t, e); return; } }  // its name, or its card
        { const l = e && lineAt(e.clientX, e.clientY); if (l) { onLinkClick(l); return; } }  // a line that just appeared: the graph's own hit test lags
        dropLit();
        if (S.backgroundClickHook && S.backgroundClickHook(e)) return;  // static/mobile.js handled it
        // a click in free space means you're done with the open note: it closes (the reopen tab brings it
        // back) and lets go of its dot. Panning the map isn't a click, so dragging with the note open keeps it.
        // With no note open, it lets go of the focused dot, then of a focused region.
        if (!panel.hidden) { S.focusCache = null; closePanel(); }
        else if (S.selected) { S.selected = null; S.focusCache = null; kick(300); }
        else if (S.focusCluster != null) unfocusRegion();
        // and it clears the search, so the whole map shows again: the search there when you pressed (the map handles
        // the click a frame later, and just after it opens that can be late: never what you typed after clicking)
        if (S.search && S.search.trim() && S.search === S.searchAtPress) { const i = $('#search-input'); i.value = ''; S.search = ''; updateSearch(); }
      })
      .onBackgroundRightClick((e) => {
        const t = e && textNodeAt(e.clientX, e.clientY);
        if (t) { nodeMenu(t, e); return; }
        const sh = subHit(e), sub = sh && (S.subsections || []).find((x) => x.sub === sh.sub);  // a subsection's name
        if (sub) { subMenu(sub, e); return; }
        const r = sh ? null : labelHit(e);  // a region's name
        if (r) regionMenu(r, e); else backgroundMenu(e);
      })
      // region tags are drawn over the traces, so a click on a tag is the tag's, even with a trace beneath it
      .onLinkClick((l, e) => { if (!regionTagClick(e)) onLinkClick((e && lineAt(e.clientX, e.clientY)) || l, e); })
      .onRenderFramePre((ctx, k) => {
        S.k = k; S.partLayout = new Map(); S.frame = (S.frame || 0) + 1;
        { // what's on screen (map units, with a margin): dots and lines outside it aren't drawn
          const a = fg.screen2GraphCoords(0, 0), b = fg.screen2GraphCoords(graphW(), graphH()), m = 60 / k;
          S.cull = [Math.min(a.x, b.x) - m, Math.min(a.y, b.y) - m, Math.max(a.x, b.x) + m, Math.max(a.y, b.y) + m];
        }
        S.labelJobs = []; S.labelNext = [];  // where each dot's name is drawn: it's pointed at and clicked like its dot
        { const now = performance.now(); labelDt = Math.min(100, now - labelClock); labelClock = now; }
        // names get new places only when the map has changed and is at rest (a layout in motion planned them already)
        if (!motion.tween && !S.dragging && S.dragRegion == null && planStale()) planLabels();
        const moving = stepAlphas();
        frameMoving = stepCards(ctx, k) || moving;
        if (frameMoving) kick(60);
        applyFloat();
        updateCentroids();
        drawDots(ctx, k);
        drawClouds(ctx, k);
        drawRegions(ctx, k);
      })
      .onRenderFramePost((ctx, k) => {
        try {
          drawRegionLabels(ctx, k);
          drawLabels(ctx, k);
          drawSubLabels(ctx, k);
          drawPulses(ctx, k);
          drawCards(ctx, k);
          drawLinkTag(ctx);
          S.labelHits = S.labelNext;  // (the last whole frame's: what's under the pointer is asked mid-frame too)
        } finally {
          removeFloat();
          removeShift(); shiftLifted = false;  // dots moved aside for a card are back where they really are
        }
        // a frame that took longer to draw than the 60 ms kicked at its start (a slow computer: Linux WebKit drawing in
        // software on a busy CI runner) must not stop the map while something is still on its way: the lines of a dot
        // stopped at 82% of their travel, until the pointer moved again
        if (frameMoving) kick(60);
        if (performance.now() > animUntil && !pulses.length) fg.autoPauseRedraw(true);
      })
      .onEngineTick(restoreShiftAfterTick)
      // the live engine never runs: layouts are solved out of sight and shown as one glide (see relayout)
      .cooldownTicks(0)
      .minZoom(0.12).maxZoom(1e4)  // zoom in as far as you like, as long as there's something on screen:
      .onZoom(zoomGuard);          // zoomGuard stops a zoom-in that would leave no dot in view

    fg.d3Force('charge').strength((n) => (n.type === 'fragment' ? -1 : -2.5)).distanceMax(45); // compact: related papers sit close
    fg.d3Force('center', null);
    // dots moved aside for a hover card are put back before the forces run (the first force), so the layout
    // never feels the card; the link and charge forces are re-added after it to keep that order
    {
      const lf0 = fg.d3Force('link'), ch0 = fg.d3Force('charge');
      fg.d3Force('link', null); fg.d3Force('charge', null);
      fg.d3Force('hoverLift', liftShiftForce);
      fg.d3Force('link', lf0); fg.d3Force('charge', ch0);
    }
    // a scroll or drag on the map means you're looking somewhere on purpose: the rest-fit leaves it alone
    for (const ev of ['wheel', 'pointerdown']) graphEl.addEventListener(ev, () => { S.userMovedView = true; }, { passive: true });
    fg.d3Force('regions', regionForce());
    fg.d3Force('collide', collideForce());
    fg.d3Force('edgeClear', edgeClearForce());  // no dot sits on a line that isn't its own
    configureLinkForce();
    // Resizing the window (maximise, full screen, dragging an edge): keep the same spot of the map in the
    // middle while it changes, then refit once it stops, to the whole map or the region you're focused on.
    // Smoothly: resizing a canvas wipes it, and the graph only redraws on its next frame, so each step of a
    // resize flashed a blank map. The picture is copied before and painted straight back (scaled with the
    // window, which also scales the map so the same part stays in view); the next frame redraws it for real.
    let lastW = graphW(), lastH = graphH(), refitT = null;
    // one resize (a window drag, a maximise) is measured from where it started, so shrinking and growing back
    // returns to the same zoom: step-by-step factors ratcheted the map smaller until it almost vanished
    let start = null;
    const snap = document.createElement('canvas');
    const ro = new ResizeObserver(() => {
      const w = graphEl.clientWidth, h = graphEl.clientHeight;
      if (!w || !h || (w === lastW && h === lastH)) return;
      const c = graphEl.querySelector('canvas');
      if (!start) start = { w: lastW, h: lastH, k: fg.zoom() };
      const scaleAt = (W, H) => Math.min(W / start.w, H / start.h);
      const ratio = start.w && start.h ? scaleAt(w, h) / scaleAt(lastW, lastH) : 1;  // this step, for the picture
      let had = false;
      if (c && c.width && c.height) {
        snap.width = c.width; snap.height = c.height;
        snap.getContext('2d').drawImage(c, 0, 0);
        had = true;
      }
      lastW = w; lastH = h;
      fg.width(w).height(h);  // keeps the view centred
      const k = start.k * scaleAt(w, h);  // the zoom for this size, from the start of the resize
      if (Number.isFinite(k) && k > 0) fg.zoom(k);
      if (had && c) {
        const ctx = c.getContext('2d');
        ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
        const sw = snap.width * ratio, sh = snap.height * ratio;
        ctx.drawImage(snap, (c.width - sw) / 2, (c.height - sh) / 2, sw, sh);
        ctx.restore();
      }
      kick(300);
      clearTimeout(refitT);
      refitT = setTimeout(() => { start = null; if (fitAnim || !allInView()) refitView(); }, 300);  // only if something ended up off screen, or a fit was still framing the old size
    });
    ro.observe(graphEl);
    // Moving the window to a screen with a different pixel density (Retina and not) doesn't change its size,
    // but the canvas was sized for the old density: it drew blurry or at the wrong scale, and what's under
    // the pointer was looked up in the wrong place. Rebuild the canvas when the density changes.
    // Checked three ways, as the change event isn't sent everywhere: the media query, any resize, and a cheap
    // once-a-second look at the number.
    let lastDpr = window.devicePixelRatio || 1;
    const checkDensity = () => {
      const dpr = window.devicePixelRatio || 1;
      if (dpr === lastDpr) return;
      lastDpr = dpr;
      const w = graphEl.clientWidth, h = graphEl.clientHeight;
      // the size setter re-reads the density; the library batches changes, so step away and back a frame apart
      if (w && h) { fg.width(w - 1).height(h - 1); requestAnimationFrame(() => { fg.width(w).height(h); kick(300); }); }
      clearTimeout(refitT);
      refitT = setTimeout(refitView, 250);
      watchDensity();
    };
    const watchDensity = () => {
      const mq = window.matchMedia && window.matchMedia(`(resolution: ${lastDpr}dppx)`);
      if (mq && mq.addEventListener) mq.addEventListener('change', checkDensity, { once: true });
    };
    watchDensity();
    window.addEventListener('resize', checkDensity);
    setInterval(checkDensity, 1000);
  }

  function drawPulses(ctx, k) {
    if (!pulses.length) return;
    const now = performance.now();
    ctx.save();
    for (let i = pulses.length - 1; i >= 0; i--) {
      const p = pulses[i];
      const t = (now - p.t0) / p.dur;
      if (t < 0) continue;
      if (t >= 1 || !linkOnMap(p.l)) { pulses.splice(i, 1); continue; }
      const g = linkGeom(p.l);
      if (!g) continue;
      const e = 1 - Math.pow(1 - t, 2.2); // ease-out, like a signal losing speed
      const col = p.l.kind === 'manual' || p.l.kind === 'mention' ? C.red : C.machine;
      const fadeOut = t > 0.8 ? (1 - t) / 0.2 : 1;
      ctx.strokeStyle = col; ctx.lineCap = 'round';
      for (let j = 0; j < 6; j++) {
        const t1 = Math.max(0, e - j * 0.018), t0 = Math.max(0, e - (j + 1) * 0.018);
        const a = bz(g, p.rev ? 1 - t0 : t0), b2 = bz(g, p.rev ? 1 - t1 : t1);
        ctx.globalAlpha = p.alpha * fadeOut * (1 - j / 6);
        ctx.lineWidth = (1.3 - j * 0.15) / k;
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b2.x, b2.y); ctx.stroke();
      }
      const head = bz(g, p.rev ? 1 - e : e);
      ctx.globalAlpha = p.alpha * fadeOut; ctx.fillStyle = col;
      ctx.beginPath(); ctx.arc(head.x, head.y, 1.1 / k, 0, 2 * Math.PI); ctx.fill();
    }
    ctx.restore();
  }

  /** The field is left clear. Fine measuring ticks run along the top and left edges and move
   *  with pan and zoom, so the plate keeps a sense of scale without any pattern behind the graph. */
  function drawDots(ctx, k) {
    const W = graphW(), H = graphH();
    const tl = fg.screen2GraphCoords(0, 0), br = fg.screen2GraphCoords(W, H);
    let step = 10;
    while (step * k < 7) step *= 2;
    while (step * k > 16) step /= 2;
    const px = 1 / k;
    ctx.save();
    ctx.strokeStyle = rgba(C.ink3, 0.55);
    ctx.lineWidth = 0.5 * px;
    ctx.beginPath();
    const x0 = Math.ceil(tl.x / step), x1 = Math.floor(br.x / step);
    for (let i = x0; i <= x1; i++) {
      const L = (i % 10 === 0 ? 9 : i % 5 === 0 ? 5 : 2.5) * px, x = i * step;
      ctx.moveTo(x, tl.y); ctx.lineTo(x, tl.y + L);
      ctx.moveTo(x, br.y); ctx.lineTo(x, br.y - L);
    }
    const y0 = Math.ceil(tl.y / step), y1 = Math.floor(br.y / step);
    for (let i = y0; i <= y1; i++) {
      const L = (i % 10 === 0 ? 9 : i % 5 === 0 ? 5 : 2.5) * px, y = i * step;
      ctx.moveTo(tl.x, y); ctx.lineTo(tl.x + L, y);
      ctx.moveTo(br.x, y); ctx.lineTo(br.x - L, y);
    }
    ctx.stroke();
    ctx.restore();
  }

  function configureLinkForce() {
    if (!fg) return;
    S.focusCache = null;
    const lf = fg.d3Force('link');
    if (!lf) return;
    // every kind gets a finite length and pull: one NaN here (a link kind without a score, like an open
    // question's evidence) makes every dot's position NaN and the whole graph disappears
    const score = (l) => (Number.isFinite(l.score) ? l.score : 0.3);
    lf.distance((l) => (l.kind === 'part' ? 5 : l.kind === 'manual' ? 12 : l.kind === 'mention' ? 14 : l.kind === 'cites' ? 16
      : l.kind === 'ai' ? 13
      : l.kind === 'question' ? 14 : 10 + 14 * (1 - score(l))))
      .strength((l) => {
        if (l.kind === 'part') return 1;
        if (l.kind === 'manual') return 0.3;
        if (l.kind === 'mention') return 0.2;
        if (l.kind === 'question') return 0.15;
        if (l.kind === 'cites') return S.showCites ? 0.12 : 0;
        // similarity across two regions pulls only a little, so it can't drag the regions into each other
        const across = l.source && l.target && l.source.cluster >= 0 && l.target.cluster >= 0 && l.source.cluster !== l.target.cluster;
        if (l.kind === 'ai') return across ? 0.02 : 0.12;
        return linkShown(l) ? (0.03 + 0.2 * score(l)) * (across ? 0.2 : 1) : 0;
      });
    kick(200);
  }

  /** the radius a node is drawn at for zoom k: zooming in reveals structure rather than inflating dots */
  // never smaller than a readable dot on screen: zoomed out to fit a big library, a paper with little text
  // would otherwise shrink below a pixel
  const MIN_DOT_PX = 2.4, MIN_FRAG_PX = 1;
  function drawnRadius(n, k) {
    return Math.max(nodeRadius(n) * (k > 1.5 ? Math.sqrt(1.5 / k) : 1), (n.type === 'fragment' ? MIN_FRAG_PX : MIN_DOT_PX) / k);
  }

  /** Where each attached note's red dot sits on its paper's ring. A note that links somewhere faces
   *  that link (snapped to 45 degrees), so its trace leaves outward instead of crossing the paper;
   *  notes without links fill the free directions. Dots keep a minimum spacing. Cached per frame. */
  let partLinks = null;
  function partAngles(host) {
    if (S.partLayout && S.partLayout.has(host.id)) return S.partLayout.get(host.id);
    const ids = (S.partsOf && S.partsOf.get(host.id)) || [];
    const shown = ids.slice(0, 12);
    const want = new Map();
    // only the lines that leave from this paper's note dots (indexed once per set of lines): going through every line
    // for every dot, every frame, was most of the time a frame took with a large library
    if (!partLinks || partLinks.links !== S.links || partLinks.n !== S.links.length) {
      const by = new Map();
      for (const l of S.links) for (const [part, end] of [[l.sPart, l.source], [l.tPart, l.target]]) {
        if (!part) continue;
        const h = lid(end);
        if (!by.has(h)) by.set(h, []);
        by.get(h).push(l);
      }
      partLinks = { links: S.links, n: S.links.length, by };
    }
    for (const l of (shown.length && partLinks.by.get(host.id)) || []) {
      const mine = (l.sPart && lid(l.source) === host.id) ? l.sPart : (l.tPart && lid(l.target) === host.id) ? l.tPart : null;
      if (!mine || want.has(mine)) continue;
      const other = l.sPart === mine ? l.target : l.source;
      if (!other || other.x === undefined) continue;
      want.set(mine, Math.round(Math.atan2(other.y - host.y, other.x - host.x) / (Math.PI / 4)) * (Math.PI / 4));
    }
    const a0 = ((strHash(host.id) % 360) / 360) * Math.PI * 2;
    const items = shown.map((id, i) => ({ id, a: want.has(id) ? want.get(id) : a0 + i * 2.39996 }));
    // keep dots apart: walk around the circle pushing any dot that is too close to the previous one
    const sep = (Math.PI * 2) / Math.max(10, shown.length + 2);
    items.sort((x, y) => x.a - y.a);
    for (let pass = 0; pass < 2; pass++) for (let i = 1; i < items.length; i++) if (items[i].a - items[i - 1].a < sep) items[i].a = items[i - 1].a + sep;
    const out = new Map(items.map((x) => [x.id, x.a]));
    if (S.partLayout) S.partLayout.set(host.id, out);
    return out;
  }
  function dotRadius(r, px) { return Math.max(0.85 * px, Math.min(1.25 * px, r * 0.22)); }
  function partDot(hostNode, partId, k) {
    const a = partAngles(hostNode).get(partId);
    if (a === undefined) return null;
    const px = 1 / k, r = drawnRadius(hostNode, k), ringR = r + 2.6 * px;
    return { x: hostNode.x + Math.cos(a) * ringR, y: hostNode.y + Math.sin(a) * ringR, r: dotRadius(r, px) };
  }

  /** how many red note-dots sit around a document: attached notes/highlights, or 1 for a summary alone */
  function markCount(n) {
    if (!n || n.type === 'fragment' || n.type === 'question') return 0;
    return Math.max(Number(n.parts) || 0, (Number(n.mass) || 0) > 0 ? 1 : 0);
  }

  const UNREAD = new Set(['to-read', 'reading', 'later', '']);
  function drawNode(n, ctx, k) {
    // zooming in should reveal structure, not inflate the dots: grow slower than the zoom
    const r = drawnRadius(n, k);
    const V = S.cull;
    if (V && (n.x < V[0] || n.x > V[2] || n.y < V[1] || n.y > V[3]) && S.selected !== n.id && S.hover !== n.id) { n.__outer = n.__outer || r; return; }  // off screen
    const sel = S.selected === n.id;
    const hov = S.hover === n.id;
    const alpha = (n.__a ?? 1) * (hov || sel ? 1 : farLevel(k));
    const px = 1 / k;
    ctx.save();
    ctx.globalAlpha = alpha;
    if (n.type === 'fragment') {
      ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, 2 * Math.PI);
      ctx.fillStyle = C.red; ctx.fill();
    } else {
      if (n.type === 'paper' && n.status === 'read') {
        // read: a white dot with an ink rim (fuller and firmer than a note's hollow ring)
        ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, 2 * Math.PI);
        ctx.fillStyle = C.read; ctx.fill();
        if (C.dark) {
          // on the dark map every paper is light: a read one is pure white with a thin dark ring inside its edge
          ctx.beginPath(); ctx.arc(n.x, n.y, Math.max(r * 0.55, r - 1.3 * px), 0, 2 * Math.PI);
          ctx.strokeStyle = C.ground; ctx.lineWidth = 0.8 * px; ctx.stroke();
        } else {
          ctx.strokeStyle = C.ink; ctx.lineWidth = Math.min(1.2, 1.1 * px); ctx.stroke();
        }
      } else if (n.type === 'paper') {
        ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, 2 * Math.PI);
        ctx.fillStyle = C.ink; ctx.fill();
        // not read yet (to read, reading, later): a small warm yellow glow at the centre, quiet at a distance
        if (UNREAD.has(n.status || '') && r * k > 3 && Number.isFinite(n.x) && Number.isFinite(n.y) && Number.isFinite(r) && Number.isFinite(px)) {
          const core = Math.max(0.5 * px, r * 0.14), glow = Math.min(r * 0.5, core * 2.8);
          const g = ctx.createRadialGradient(n.x, n.y, 0, n.x, n.y, glow);
          g.addColorStop(0, C.unread);
          g.addColorStop(core / glow, C.unread);
          g.addColorStop(1, C.unreadFade);
          ctx.beginPath(); ctx.arc(n.x, n.y, glow, 0, 2 * Math.PI);
          ctx.fillStyle = g; ctx.fill();
        }
      } else if (n.type === 'question') {
        const d = r * 1.25;
        ctx.beginPath(); ctx.moveTo(n.x, n.y - d); ctx.lineTo(n.x + d, n.y); ctx.lineTo(n.x, n.y + d); ctx.lineTo(n.x - d, n.y); ctx.closePath();
        ctx.fillStyle = C.ground; ctx.fill();
        ctx.strokeStyle = C.violet; ctx.lineWidth = Math.min(1.1, 1 * px); ctx.stroke();
        if ((Number(n.new_evidence) || 0) > 0) {
          ctx.beginPath(); ctx.arc(n.x, n.y, Math.max(0.9 * px, d * 0.28), 0, 2 * Math.PI);
          ctx.fillStyle = C.red; ctx.fill();
        }
      } else {
        ctx.beginPath(); ctx.arc(n.x, n.y, r * 0.92, 0, 2 * Math.PI);
        ctx.fillStyle = C.ground; ctx.fill();
        ctx.strokeStyle = C.ink; ctx.lineWidth = Math.min(0.9, 0.85 * px); ctx.stroke();
      }
    }
    // your notes on this document: one small red dot per attached note or highlight, on a ring just
    // outside the dot (a written summary with nothing attached shows as one dot). Drawn in every state,
    // hover and selection included, so they never disappear.
    const nMarks = markCount(n);
    const ringR = r + 2.6 * px;
    if (nMarks) {
      ctx.fillStyle = C.red;
      const angles = [...partAngles(n).values()];
      if (!angles.length) angles.push(((strHash(n.id) % 360) / 360) * Math.PI * 2); // a summary alone: one dot
      const dr = dotRadius(r, px);
      for (const a of angles) {
        ctx.beginPath(); ctx.arc(n.x + Math.cos(a) * ringR, n.y + Math.sin(a) * ringR, dr, 0, 2 * Math.PI); ctx.fill();
      }
    }
    const outer = nMarks ? ringR + 2 * px : r;
    if (sel) {
      // reticle: a hairline circle with four ticks
      ctx.globalAlpha = 1;
      const R = outer + 6 * px;
      ctx.strokeStyle = C.ink; ctx.lineWidth = 0.75 * px;
      ctx.beginPath(); ctx.arc(n.x, n.y, R, 0, 2 * Math.PI); ctx.stroke();
      ctx.beginPath();
      for (const [ux, uy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        ctx.moveTo(n.x + ux * (R - 3 * px), n.y + uy * (R - 3 * px));
        ctx.lineTo(n.x + ux * (R + 6 * px), n.y + uy * (R + 6 * px));
      }
      ctx.stroke();
    } else if (hov) {
      ctx.beginPath(); ctx.arc(n.x, n.y, outer + 3 * px, 0, 2 * Math.PI);
      ctx.strokeStyle = C.ink2; ctx.lineWidth = 0.6 * px; ctx.stroke();
    }

    n.__outer = outer;
    const match = S.search && S.matches.has(n.id);
    const must = hov || sel || match;
    // every paper and note offers its name; drawLabels shows the ones with room at this zoom (planLabels)
    const show = n.type === 'fragment' ? (hov || sel) : true;
    // titles are drawn after every dot (drawLabels), so no dot is painted over one and none sits on a dot
    if (show && alpha > 0.3 && S.labelJobs) S.labelJobs.push({ n, alpha, outer, sel, hov, must });
    ctx.restore();
  }

  const boxesMeet = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
  /** A soft glow of the ground colour behind text (no box edges): covers the lines passing between words. */
  function glowText(ctx, text, x, y, blur) {
    // a backing in exactly the map's own colour, feathered at its edges: invisible on the map (no box to
    // see), it only hides the traces that run behind the words
    const m = ctx.measureText(text);
    const l = x - (m.actualBoundingBoxLeft || 0), r = x + (m.actualBoundingBoxRight || m.width);
    const t = y - (m.actualBoundingBoxAscent || 0), b = y + (m.actualBoundingBoxDescent || 0);
    const k = ctx.getTransform().a || 1, pad = 3 / k;
    ctx.save();
    ctx.shadowColor = C.ground; ctx.shadowBlur = blur; ctx.fillStyle = C.ground;
    ctx.fillRect(l - pad, t - pad, r - l + 2 * pad, b - t + 2 * pad);
    ctx.restore();
  }

  // ---------- what a dot is labelled with (Settings menu › View › Labels) ----------
  // Papers: first author and year by default ("Boeuf, 2018"), or with the title, or the title alone. Notes and
  // questions have no authors: their title. A selected dot shows its full title; a hovered one, its card.
  const PARTICLES = new Set(['van', 'von', 'der', 'den', 'de', 'del', 'della', 'di', 'da', 'du', 'dos', 'das', 'le', 'la', 'ter', 'ten', 'st.']);
  function surname(a) {
    a = String(a || '').trim();
    if (!a) return '';
    if (a.includes(',')) return a.split(',')[0].trim();            // "Boeuf, J.-P."
    const parts = a.split(/\s+/);
    let i = parts.length - 1;
    while (i > 0 && PARTICLES.has(parts[i - 1].toLowerCase())) i--;  // "Johannes van der Waals" -> "van der Waals"
    return parts.slice(i).join(' ').replace(/[.,;]+$/, '');
  }
  function mapLabel(n) {
    const mode = S.labelMode || 'author';
    const first = n.type === 'paper' && Array.isArray(n.authors) && n.authors.length ? surname(n.authors[0]) : '';
    if (mode === 'title' || !first) return truncate(tt(n.title) || n.id, 34);
    const ay = `${first}${n.year ? ', ' + n.year : ''}`;  // "Boeuf, 2018"
    return mode === 'authorTitle' ? truncate(`${ay} · ${tt(n.title)}`, 46) : ay;
  }

  /** Whether a trace runs through a box [x0, y0, x1, y1]. */
  function traceThrough(P, b) {
    for (let i = 0; i + 3 < P.length; i += 2) {
      // the part of the segment inside the box (Liang and Barsky)
      const x = P[i], y = P[i + 1], dx = P[i + 2] - x, dy = P[i + 3] - y;
      let t0 = 0, t1 = 1, hit = true;
      for (const [p, q] of [[-dx, x - b[0]], [dx, b[2] - x], [-dy, y - b[1]], [dy, b[3] - y]]) {
        if (p === 0) { if (q < 0) { hit = false; break; } continue; }
        const t = q / p;
        if (p < 0) t0 = Math.max(t0, t); else t1 = Math.min(t1, t);
        if (t0 > t1) { hit = false; break; }
      }
      if (hit) return true;
    }
    return false;
  }

  /** Names beside their dots, after every dot is drawn: each in the place planLabels gave it, fading in from its own
   *  zoom. The hovered and search-matched ones show at any zoom, in their place; the selected one's full title
   *  always, under its dot. A name stays put while its dot floats, and moves only with a dot that steps aside. */
  function drawLabels(ctx, k) {
    const jobs = S.labelJobs || [];
    if (!jobs.length) return;
    jobs.sort((a, b) => a.must - b.must);
    const W = graphW(), H = graphH();
    onScreenPx(ctx, (at) => {
      for (const { n, alpha, outer, sel, hov, must } of jobs) {
        const full = mapLabel(n);
        // planLabels may have chosen a shorter form ("Khakoo ’96"); a name whose wording changed since is shown whole
        if (!n.__lab || (n.__lab.full || n.__lab.text) !== full) n.__lab = { side: 0, minK: 0, ...n.__lab, text: full, full, w: labelWidth(full) };
        const L = n.__lab;
        // pointed at (or found by a search): the whole name, even where only a shorter form or none has room
        const text = (hov || must) && L.text !== full ? full : L.text;
        const tw = text === L.text ? L.w : labelWidth(text);
        L.shown = k >= L.minK * (L.shown ? 0.97 : 1);
        const want = L.shown || must ? 1 : 0;
        L.a = easeTo(L.a ?? want, want);
        if (L.a !== want) kick(60);
        const a = alpha * L.a * (1 - cardP(n.id));
        const [x, y] = at(n.x - (floatOn ? n.__flx || 0 : 0), n.y - (floatOn ? n.__fly || 0 : 0));
        const o = outer * k;
        if (a < 0.02) {  // hidden by its own card: still its dot's, so pointing at it keeps the card open
          if (!sel && alpha * L.a > 0.3) { const [lx, ly] = labelSpots(L.w, o)[L.side] || labelSpots(L.w, o)[0]; S.labelNext.push([n, x + lx - 2, y + ly - 2, x + lx + L.w + 2, y + ly + LABEL_PX + 3]); }
          continue;
        }
        ctx.globalAlpha = a;
        ctx.textBaseline = 'top'; ctx.lineJoin = 'round'; ctx.strokeStyle = rgba(C.ground, 0.92);
        if (sel) {
          ctx.font = 'italic 500 14px "Newsreader", Georgia, serif';
          if ('fontStretch' in ctx) ctx.fontStretch = 'normal';
          ctx.textAlign = 'center'; ctx.lineWidth = 5;
          const title = truncate(tt(n.title) || n.id, 72), ty = y + o + 15;
          glowText(ctx, title, x, ty, 14);
          ctx.strokeText(title, x, ty);
          ctx.fillStyle = C.ink; ctx.fillText(title, x, ty);
          if (a > 0.3) { const tw = ctx.measureText(title).width; S.labelNext.push([n, x - tw / 2 - 2, ty - 2, x + tw / 2 + 2, ty + 18]); }
          continue;
        }
        const spot = labelSpots(tw, o)[L.side] || labelSpots(tw, o)[0];
        const [lx, ly, lead] = spot, tx = x + lx, ty = y + ly;
        if (tx > W || tx + tw < 0 || ty > H || ty + LABEL_PX < 0) continue;
        if (lead) {  // set out from a crowded column: a hairline from the dot to its name
          const right = lx > 0, ex = right ? tx - 2 : tx + tw + 2, ey = ty + LABEL_PX * 0.55;
          ctx.save();
          ctx.strokeStyle = rgba(C.ink3 || C.ink2, 0.55); ctx.lineWidth = 0.7;
          ctx.beginPath(); ctx.moveTo(x + (right ? o + 1 : -o - 1), y); ctx.lineTo(ex, ey); ctx.stroke();
          ctx.restore();
          ctx.strokeStyle = rgba(C.ground, 0.92);
        }
        ctx.font = LABEL_FONT;
        if ('fontStretch' in ctx) ctx.fontStretch = 'semi-condensed';
        ctx.textAlign = 'left'; ctx.lineWidth = 3.5;
        // the map's own colour right behind the words: a line that has to pass there doesn't strike them out
        ctx.fillStyle = C.ground;
        ctx.fillRect(tx - 1, ty - 1, tw + 2, LABEL_PX + 3);
        // on a whole device pixel: WebKit shaves the tails off letters (g, y) drawn between two
        const dpr = window.devicePixelRatio || 1, by = Math.round((ty + LABEL_PX * 0.83) * dpr) / dpr;
        ctx.textBaseline = 'alphabetic';
        ctx.strokeText(text, tx, by);
        ctx.fillStyle = C.ink2; ctx.fillText(text, tx, by);
        if (a > 0.3) S.labelNext.push([n, tx - 2, ty - 2, tx + tw + 2, ty + LABEL_PX + 3]);
      }
    });
  }

  // ---------- what a line is, beside where you point at it ----------
  function linkSays(l) {
    const nm = (id) => { const n = S.nodes.get(id); return n ? mapLabel(n) : id; };
    const a = nm(lid(l.source)), b = nm(lid(l.target));
    const kind = l.kind === 'cites' ? `${a} cites ${b}` : `${a} and ${b}`;
    const why = l.kind === 'manual' ? 'Your link' : l.kind === 'mention' ? 'You mention one in the other' : l.kind === 'cites' ? 'Citation'
      : l.kind === 'conflict' ? 'They report measurements that disagree' : l.kind === 'question' ? 'Evidence for your question'
      : l.kind === 'ai' ? (l.why ? regionName(String(l.why).replace(/\.$/, '')) : 'A connection your AI found')
      : `Similar text${Number.isFinite(l.score) ? ', ' + l.score.toFixed(2) : ''}`;
    return { kind, why };
  }
  function drawLinkTag(ctx) {
    const l = S.hoverLink;
    if (!l || l.kind === 'part' || !S.hoverLinkAt || S.hover || S.dragging || !linkOnMap(l) || !S.links.includes(l)) return;
    const shown = Math.min(1, (performance.now() - S.hoverLinkT - 230) / 120);  // not while you only sweep across it
    if (shown <= 0) return;
    onScreenPx(ctx, (at) => {
      const { kind, why } = linkSays(l), W = graphW(), H = graphH(), pad = 10;
      const F1 = '500 12px "Archivo", -apple-system, "Segoe UI", sans-serif', F2 = 'italic 500 14.5px "Newsreader", Georgia, serif', F3 = '500 10.5px "Archivo", -apple-system, "Segoe UI", sans-serif';
      ctx.font = F2; const lines = wrapWords(ctx, why, 270, 3); let w = Math.max(...lines.map((t) => ctx.measureText(t).width));
      ctx.font = F1; const [head] = wrapWords(ctx, kind, 290, 1); w = Math.max(w, ctx.measureText(head).width);
      const hint = 'Click for the full explanation'; ctx.font = F3; w = Math.max(w, ctx.measureText(hint).width);
      const bw = w + 2 * pad, bh = pad * 2 + 16 + lines.length * 18 + 16;
      const [px, py] = at(S.hoverLinkAt.x, S.hoverLinkAt.y);
      const x = Math.max(8, Math.min(px + 14, W - bw - 8)), y = py - bh - 14 > 8 ? py - bh - 14 : Math.min(py + 18, H - bh - 8);
      ctx.globalAlpha = reducedMotion() ? 1 : shown; ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
      ctx.fillStyle = C.sheet; ctx.strokeStyle = C.rule || rgba(C.ink, 0.18); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.rect(x, y, bw, bh); ctx.fill(); ctx.stroke();
      ctx.fillStyle = linkStyle(l).col; ctx.fillRect(x, y, 2, bh);  // in the line's own colour
      let ty = y + pad + 11;
      ctx.font = F1; ctx.fillStyle = C.ink2; ctx.fillText(head, x + pad, ty); ty += 18;
      ctx.font = F2; ctx.fillStyle = C.ink; for (const t of lines) { ctx.fillText(t, x + pad, ty); ty += 18; }
      ctx.font = F3; ctx.fillStyle = C.ink3; ctx.fillText(hint, x + pad, ty + 1);
    });
  }

  // ---------- the hover card: a small sheet that pops out of a dot with its title and authors ----------
  // Resting the pointer on a dot lifts a card out of it (it closes as soon as the pointer leaves the dot): the kind and year, the full title (up to eight lines)
  // and the authors, each on its own line. Dots under the card glide aside while it's open and drift back when
  // it closes. They only move on screen: the layout and your placed dots aren't changed (see applyShift).
  const CARD_DWELL = 180;  // ms of hover before a card opens, so sweeping the pointer across dots (or resting on one only a moment) moves nothing
  const cards = [];        // { id, p (0..1 eased), since, L (layout, graph units) }
  let cardFrame = 0;
  // p runs linearly in time; what you see follows an ease-out curve: it settles gently into place when
  // opening and, running the same curve backwards, leaves gently and then speeds away when closing
  const ease3 = (t) => (t <= 0 ? 0 : t >= 1 ? 1 : 1 - (1 - t) ** 3);
  const CARD_IN = 220, CARD_OUT = 180;  // ms
  const cardsOpen = () => cards.some((c) => c.p > 0) || !!(S.shifted && S.shifted.length);
  function cardP(id) { const c = cards.find((x) => x.id === id); return c ? ease3(c.p) : 0; }
  function viewBounds(k) {
    // the visible map: not under the note panel or the chat on the right
    const open = (el) => (el && !el.hidden ? el.offsetWidth : 0);
    const panelW = open($('#panel')) + open($('#chat'));
    // and not under the legend along the bottom
    const lg = $('#legend'), gr = graphEl.getBoundingClientRect();
    let bottom = graphH();
    if (lg && lg.offsetParent && lg.offsetHeight) bottom = Math.max(80, Math.min(bottom, lg.getBoundingClientRect().top - gr.top));
    const a = fg.screen2GraphCoords(0, 0), b = fg.screen2GraphCoords(Math.max(40, graphW() - panelW), bottom);
    return { x0: a.x, y0: a.y, x1: b.x, y1: b.y, k };
  }
  function wrapLines(ctx, text, maxW, maxLines) {
    const words = String(text || '').replace(/\s+/g, ' ').trim().split(' ');
    const lines = [];
    let cur = '';
    for (let i = 0; i < words.length; i++) {
      const t = cur ? cur + ' ' + words[i] : words[i];
      if (ctx.measureText(t).width <= maxW || !cur) { cur = t; continue; }
      lines.push(cur); cur = words[i];
      if (lines.length === maxLines) { cur = ''; break; }
    }
    if (cur) lines.push(cur);
    const cutShort = lines.length > maxLines || lines.join(' ').length < words.join(' ').length;
    lines.length = Math.min(lines.length, maxLines);
    if (cutShort && lines.length) {
      let last = lines[lines.length - 1];
      while (last && ctx.measureText(last + '…').width > maxW) last = last.slice(0, -1);
      lines[lines.length - 1] = last.replace(/[\s,.;:]+$/, '') + '…';
    }
    return lines;
  }
  function fitLine(ctx, text, maxW) {
    let t = String(text || '');
    if (ctx.measureText(t).width <= maxW) return t;
    while (t && ctx.measureText(t + '…').width > maxW) t = t.slice(0, -1);
    return t.replace(/[\s,]+$/, '') + '…';
  }
  const CARD_FONT = {
    kick: '600 9.5px "Archivo", -apple-system, "Segoe UI", sans-serif',
    title: 'italic 500 15px "Newsreader", Georgia, serif',
    by: '500 11.5px "Archivo", -apple-system, "Segoe UI", sans-serif',
  };
  /** The card's text, measured in screen pixels (cached: it only changes with the dot's details). */
  function cardText(ctx, n) {
    // measured again once the card's fonts have loaded: sized for a fallback font, the real (wider) text spilled
    // over the card's edge
    const fontsIn = !document.fonts || (document.fonts.check(CARD_FONT.title) && document.fonts.check(CARD_FONT.by));
    const key = [n.title, n.year, n.type, (n.authors || []).join('|'), markCount(n), fontsIn].join('\u0001');
    if (n.__card && n.__card.key === key) return n.__card;
    ctx.save();
    const kind = n.type === 'paper' ? 'Paper' : n.type === 'fragment' ? 'Fragment' : n.type === 'question' ? 'Question' : 'Note';
    const marks = markCount(n);
    const kick = [kind, n.year, marks ? `${marks} note${marks === 1 ? '' : 's'}` : ''].filter(Boolean).join('  ·  ').toUpperCase();
    ctx.font = CARD_FONT.title;
    const lines = wrapLines(ctx, tt(n.title) || n.id, 264, 8);  // the whole title: three lines cut most real titles short
    const tw = Math.max(...lines.map((l) => ctx.measureText(l).width));
    ctx.font = CARD_FONT.by;
    const by = Array.isArray(n.authors) && n.authors.length ? fitLine(ctx, fmtAuthors(n.authors, 3), 264) : '';
    const bw = by ? ctx.measureText(by).width : 0;
    ctx.font = CARD_FONT.kick;
    if ('letterSpacing' in ctx) ctx.letterSpacing = '0.8px';
    const kw = ctx.measureText(kick).width;
    ctx.restore();
    const pad = 12, w = Math.max(150, Math.ceil(Math.max(tw, bw, kw + 4))) + 2 * pad;
    const h = pad + 10 + 7 + lines.length * 18.5 + (by ? 7 + 13 : 0) + pad - 2;
    return (n.__card = { key, kick, lines, by, w, h, pad });
  }
  /** Where the card sits (graph units): under the dot, or above it near the bottom edge, kept on screen. */
  function cardLayout(ctx, n, k, V) {
    const T = cardText(ctx, n), px = 1 / k;
    const w = T.w * px, h = T.h * px, gap = 9 * px, edge = 10 * px;
    const outer = (n.__outer || drawnRadius(n, k)) + (S.selected === n.id ? 12 * px : 0);
    let below = n.y + outer + gap + h <= V.y1 - edge || n.y - outer - gap - h < V.y0 + edge;
    let y0 = below ? n.y + outer + gap : n.y - outer - gap - h;
    y0 = Math.max(V.y0 + edge, Math.min(y0, V.y1 - edge - h));  // never past the top or bottom of the map
    let x0 = n.x - w / 2;
    x0 = Math.max(V.x0 + edge, Math.min(x0, V.x1 - edge - w));
    // the notch points at the dot, as long as the dot is over the card
    const nx = Math.max(x0 + 10 * px, Math.min(n.x, x0 + w - 10 * px));
    return { T, x0, y0, w, h, below, nx, ay: below ? y0 : y0 + h, px };
  }
  /** How far (graph units) dot m has to move to clear card L: nothing if it's already clear. */
  function cardPush(m, L, k) {
    const c = (m.__outer || drawnRadius(m, k)) + 7 / k;
    const x0 = L.x0, x1 = L.x0 + L.w, y0 = L.y0 - (L.below ? 6 / k : 0), y1 = L.y0 + L.h + (L.below ? 0 : 6 / k);
    const qx = Math.max(x0, Math.min(m.x, x1)), qy = Math.max(y0, Math.min(m.y, y1));
    const dx = m.x - qx, dy = m.y - qy, d = Math.hypot(dx, dy);
    if (d > 0) { if (d >= c) return null; const a = (c - d) / d; return [dx * a, dy * a]; }
    const l = m.x - x0, r = x1 - m.x, t = m.y - y0, b = y1 - m.y, mn = Math.min(l, r, t, b);
    if (mn === l) return [-(l + c), 0];
    if (mn === r) return [r + c, 0];
    if (mn === t) return [0, -(t + c)];
    return [0, b + c];
  }
  /** Where the open cards send the dots under them (offsets, graph units): out past the card's edge, and then
   *  apart from each other, so a dot moved aside never lands on another dot (a dot it would land on makes room
   *  too). Dots the cards don't touch keep their place. */
  function cardTargets(open, owners, k) {
    const out = new Map(), pushed = [];
    for (const m of S.nodes.values()) {
      if (!Number.isFinite(m.x) || !Number.isFinite(m.y) || owners.has(m.id) || nodeHidden(m.id)) continue;
      let tx = 0, ty = 0;
      for (const c of open) {
        const d = cardPush(m, c.L, k);
        if (d) { const e = ease3(c.p); tx += d[0] * e; ty += d[1] * e; }
      }
      if (tx || ty) { out.set(m, [tx, ty]); if (m.type !== 'fragment') pushed.push(m); }
    }
    if (!pushed.length) return out;
    // the dots near the pushed ones (a pushed dot can only land among these)
    let reach = 0;
    for (const m of pushed) { const t = out.get(m); reach = Math.max(reach, Math.hypot(t[0], t[1])); }
    reach += 30 / k;
    const near = [];
    for (const m of S.nodes.values()) {
      if (m.type === 'fragment' || owners.has(m.id) || nodeHidden(m.id) || !Number.isFinite(m.x) || !Number.isFinite(m.y)) continue;
      if (pushed.some((p) => Math.abs(p.x - m.x) < reach && Math.abs(p.y - m.y) < reach)) near.push(m);
    }
    const ownerDots = [...owners].map((id) => S.nodes.get(id)).filter(Boolean);
    const gap = 3 / k, rad = (m) => (m.__outer || drawnRadius(m, k));
    const pos = (m) => { const t = out.get(m); return t ? [m.x + t[0], m.y + t[1]] : [m.x, m.y]; };
    const nudge = (m, dx, dy) => { const t = out.get(m) || [0, 0]; out.set(m, [t[0] + dx, t[1] + dy]); };
    for (let it = 0; it < 8; it++) {
      let any = false;
      for (let i = 0; i < near.length; i++) {
        const a = near[i];
        for (let j = i + 1; j < near.length; j++) {
          const b = near[j];
          if (!out.has(a) && !out.has(b)) continue;  // neither moved: the layout already keeps them apart
          const [ax, ay] = pos(a), [bx, by] = pos(b), min = rad(a) + rad(b) + gap;
          let dx = bx - ax, dy = by - ay;
          if (Math.abs(dx) >= min || Math.abs(dy) >= min) continue;
          let d = Math.hypot(dx, dy);
          if (d >= min) continue;
          if (d < 1e-6) { dx = 1; dy = 0; d = 1; }
          const push = (min - d) / d;
          // the dot that was pushed gives way less than the one it landed on, which makes room
          const wa = out.has(a) && out.has(b) ? 0.5 : out.has(a) ? 0.35 : 0.65;
          nudge(a, -dx * push * wa, -dy * push * wa);
          nudge(b, dx * push * (1 - wa), dy * push * (1 - wa));
          any = true;
        }
        // and nobody goes back under a card, or onto the hovered dot itself
        const [px, py] = pos(a);
        for (const c of open) {
          const at = Object.create(a); at.x = px; at.y = py;  // the dot, where it's headed
          const d = cardPush(at, c.L, k);
          if (d) { nudge(a, d[0], d[1]); any = true; }
        }
        for (const o of ownerDots) {
          const [qx, qy] = pos(a), dx = qx - o.x, dy = qy - o.y, d = Math.hypot(dx, dy) || 1, min = rad(a) + rad(o) + gap;
          if (d < min) { nudge(a, dx / d * (min - d), dy / d * (min - d)); any = true; }
        }
      }
      if (!any) break;
    }
    // a highlight dot moves with its paper
    for (const m of S.nodes.values()) {
      if (m.type !== 'fragment' || !m.parent) continue;
      const p = S.nodes.get(m.parent), t = p && out.get(p);
      if (t) out.set(m, t);
    }
    return out;
  }
  /** Once per frame (onRenderFramePre): open and close cards, and ease the dots under them aside. */
  function stepCards(ctx, k) {
    const now = performance.now();
    // a frame after the map sat idle can come late: never let one frame cover much of a transition
    const gap = cardFrame ? now - cardFrame : 16, dt = gap > 120 ? 16 : Math.min(50, gap);
    cardFrame = now;
    const rm = reducedMotion();
    const want = S.hover && !S.dragging && S.nodes.has(S.hover) && !nodeHidden(S.hover) ? S.hover : null;
    if (want && !cards.some((c) => c.id === want)) cards.push({ id: want, p: 0, since: now });
    let moving = false;
    for (let i = cards.length - 1; i >= 0; i--) {
      const c = cards[i], n = S.nodes.get(c.id);
      const target = n && c.id === want && now - c.since >= CARD_DWELL ? 1 : 0;
      if (c.id === want && target === 0 && c.p === 0) { moving = true; continue; }  // waiting out the dwell
      if (c.id !== want) c.since = Infinity;  // leaving: a return later waits out the dwell again
      if (rm) c.p = target;
      else if (target > c.p) c.p = Math.min(1, c.p + dt / CARD_IN);
      else if (target < c.p) c.p = Math.max(0, c.p - dt / CARD_OUT);
      if (c.p !== target) moving = true;
      if (!n || (target === 0 && c.p === 0)) { cards.splice(i, 1); continue; }
    }
    const open = cards.filter((c) => c.p > 0);
    if (open.length) {
      const V = viewBounds(k);
      for (const c of open) c.L = cardLayout(ctx, S.nodes.get(c.id), k, V);
    }
    const owners = new Set(open.map((c) => c.id));
    const kn = rm ? 1 : 1 - Math.exp(-dt / 45);  // the dots follow the card's own curve, a touch behind
    const shifted = [];
    // Where each card sends the dots, worked out once for the card fully open (again only if it moves, the map is
    // zoomed or the layout changes) and scaled by how open it is: working it out every frame, and going through every
    // dot, was half of a frame with a large library, and the map stuttered whenever a card opened.
    let tgt = null;
    if (open.length) {
      tgt = new Map();
      for (const c of open) {
        const L = c.L, key = [Math.round(L.x0 * k), Math.round(L.y0 * k), Math.round(L.w * k), Math.round(L.h * k), Math.round(k * 1000),
          S.stops || 0, motion.tween ? S.frame : 0, S.nodes.size].join(',');
        if (!c.full || c.fullKey !== key) { c.full = cardTargets([{ L, p: 1 }], new Set([c.id]), k); c.fullKey = key; }
        const e = ease3(c.p);
        for (const [m, t] of c.full) {
          if (owners.has(m.id)) continue;
          const was = tgt.get(m);
          tgt.set(m, was ? [was[0] + t[0] * e, was[1] + t[1] * e] : [t[0] * e, t[1] * e]);
        }
      }
    }
    const touched = new Set(S.shifted || []);
    if (tgt) for (const m of tgt.keys()) touched.add(m);
    for (const m of touched) {
      if (!Number.isFinite(m.x) || !Number.isFinite(m.y)) continue;
      const t = tgt && tgt.get(m), tx = t ? t[0] : 0, ty = t ? t[1] : 0;
      const ox = m.__dx || 0, oy = m.__dy || 0;
      if (!tx && !ty && !ox && !oy) continue;
      let nx = ox + (tx - ox) * kn, ny = oy + (ty - oy) * kn;
      if (Math.abs(tx - nx) * k < 0.05 && Math.abs(ty - ny) * k < 0.05) { nx = tx; ny = ty; } else moving = true;
      m.__dx = nx; m.__dy = ny;
      if (nx || ny) shifted.push(m);
    }
    S.shifted = shifted;
    if ((S.hoverRaw ? S.hoverRaw.id : null) !== (S.hover ?? null)) hoverNow();  // the dots are back in their places
    // the card is a box other titles stay out of

    applyShift();
    return moving;
  }
  // The moved-aside dots are shifted only while a frame draws: the shift goes on before drawing, comes off
  // during a layout step (the first force, see initGraph) and goes back on after it (onEngineTick), and comes
  // off when the frame is done. Forces, dragging, pins and Fit all see the dots where they really are.
  let shiftOn = false, shiftLifted = false;
  function applyShift() {
    if (shiftOn) return;
    for (const m of S.shifted || []) {
      m.x += m.__dx; m.y += m.__dy;
      if (Number.isFinite(m.fx)) m.fx += m.__dx;
      if (Number.isFinite(m.fy)) m.fy += m.__dy;
    }
    shiftOn = true;
  }
  function removeShift() {
    if (!shiftOn) return;
    for (const m of S.shifted || []) {
      m.x -= m.__dx; m.y -= m.__dy;
      if (Number.isFinite(m.fx)) m.fx -= m.__dx;
      if (Number.isFinite(m.fy)) m.fy -= m.__dy;
    }
    shiftOn = false;
  }
  function liftShiftForce() { if (shiftOn) { removeShift(); shiftLifted = true; } }
  liftShiftForce.initialize = () => {};
  function restoreShiftAfterTick() { if (shiftLifted) { shiftLifted = false; applyShift(); } }

  function cardPath(ctx, L) {
    const { x0, y0, w, h, px, below, nx } = L, x1 = x0 + w, y1 = y0 + h;
    const r = 5 * px, fold = 11 * px, nw = 6 * px, nh = 6 * px;
    ctx.beginPath();
    ctx.moveTo(x0 + r, y0);
    if (below) { ctx.lineTo(nx - nw, y0); ctx.lineTo(nx, y0 - nh); ctx.lineTo(nx + nw, y0); }
    ctx.lineTo(x1 - fold, y0);
    ctx.lineTo(x1, y0 + fold);                    // the folded corner
    ctx.lineTo(x1, y1 - r); ctx.arcTo(x1, y1, x1 - r, y1, r);
    if (!below) { ctx.lineTo(nx + nw, y1); ctx.lineTo(nx, y1 + nh); ctx.lineTo(nx - nw, y1); }
    ctx.lineTo(x0 + r, y1); ctx.arcTo(x0, y1, x0, y1 - r, r);
    ctx.lineTo(x0, y0 + r); ctx.arcTo(x0, y0, x0 + r, y0, r);
    ctx.closePath();
  }
  /** Draw the open cards, on top of everything (onRenderFramePost). */
  function drawCards(ctx, k) {
    const dpr = window.devicePixelRatio || 1;
    for (const c of cards) {
      if (!(c.p > 0) || !c.L) continue;
      const n = S.nodes.get(c.id); if (!n) continue;
      const L = c.L, T = L.T, px = L.px, e = ease3(c.p);
      ctx.save();
      // it grows out of the dot: from the notch, slightly smaller and nearer the dot
      const s = 0.9 + 0.1 * e, lift = (1 - e) * 6 * px * (L.below ? -1 : 1);
      ctx.translate(L.nx, L.ay + lift); ctx.scale(s, s); ctx.translate(-L.nx, -L.ay);
      ctx.globalAlpha = e;
      ctx.save();
      ctx.shadowColor = 'rgba(0,0,0,0.20)'; ctx.shadowBlur = 18 * dpr * e; ctx.shadowOffsetY = 4 * dpr * e;
      cardPath(ctx, L); ctx.fillStyle = C.sheet; ctx.fill();
      ctx.restore();
      cardPath(ctx, L); ctx.strokeStyle = rgba(C.ink, 0.16); ctx.lineWidth = 0.8 * px; ctx.stroke();
      // the fold
      const x1 = L.x0 + L.w, fold = 11 * px;
      ctx.beginPath(); ctx.moveTo(x1 - fold, L.y0); ctx.lineTo(x1 - fold, L.y0 + fold); ctx.lineTo(x1, L.y0 + fold); ctx.closePath();
      ctx.fillStyle = rgba(C.ink, 0.07); ctx.fill(); ctx.stroke();
      // kind · year · notes, the title, the authors. Drawn at the size they were measured at, with the canvas
      // scaled instead: Newsreader picks wider letter shapes at small font sizes, so a title set at 15px/zoom
      // ran past the card's edge
      ctx.translate(L.x0 + T.pad * px, L.y0 + T.pad * px); ctx.scale(px, px);
      let y = 0;
      ctx.textAlign = 'left'; ctx.textBaseline = 'top';
      ctx.font = CARD_FONT.kick;
      if ('letterSpacing' in ctx) ctx.letterSpacing = '0.8px';
      ctx.fillStyle = C.ink3; ctx.fillText(T.kick, 0, y);
      if ('letterSpacing' in ctx) ctx.letterSpacing = '0px';
      ctx.fillStyle = C.red; ctx.fillRect(0, y + 13, 16, 1.1);
      y += 17;
      ctx.font = CARD_FONT.title; ctx.fillStyle = C.ink;
      for (const line of T.lines) { ctx.fillText(line, 0, y); y += 18.5; }
      if (T.by) {
        y += 5;
        ctx.font = CARD_FONT.by; ctx.fillStyle = C.ink2;
        ctx.fillText(T.by, 0, y);
      }
      ctx.restore();
    }
  }
  function onLinkClick(l) {
    const a = lid(l.source), b = lid(l.target);
    if (l.kind === 'part') {
      const na = S.nodes.get(a);
      const frag = na && na.type === 'fragment' ? a : b;
      openNote(frag, { center: true });
      return;
    }
    openExplain(a, b);
  }

  /** Fetch /api/graph and merge into the live graph, preserving node positions. Resolves once a fetch made after
   *  the call is merged: one already under way read the library before whatever the caller just changed (Undo of
   *  a delete brought the note back, then found it missing from the older answer and didn't open it), so a call
   *  made during it waits for the one after it, which all such calls share. */
  let graphReq = null, graphNext = null;
  async function refreshGraph() {
    if (graphReq) {
      if (!graphNext) graphNext = graphReq.then(() => { graphNext = null; return refreshGraph(); });
      return graphNext;
    }
    S.unloaded = '';
    graphReq = (async () => {
      try {
        let g = await api('GET', '/api/graph');
        // an empty library right after a full one is almost always a moment when the files couldn't be read
        // (iCloud Drive, a folder being moved): look again before clearing the graph
        if (S.nodes.size >= 5 && !(g && Array.isArray(g.nodes) && g.nodes.length)) {
          await new Promise((r) => setTimeout(r, 2500));
          g = await api('GET', '/api/graph');
        }
        mergeGraph(g);
      } catch (e) {
        if (S.loaded) { toastErr(e, 'Could not load the graph'); return; }
        S.unloaded = e.name === 'AbortError' ? 'stopped' : 'failed';  // loaded again when you search in it, or once research brain is there (loadStatus)
        updateSearch();
        emit('graph', { added: [] });
        if (S.unloadedToast) S.unloadedToast.remove();
        S.unloadedToast = toast(`Your library is not loaded${S.unloaded === 'stopped' ? ', as you stopped it' : `. ${e.message}`}.`, 'error', { ms: 30000, action: { label: 'Load again', fn: refreshGraph } });
      } finally {
        graphReq = null;
      }
    })();
    return graphReq;
  }

  /** The graph is about documents. Anything attached to a paper or note (fragments, and notes
   *  whose parent is set) is folded into that document's dot instead of getting its own node; its
   *  links move to the host and its words already count toward the host's size. Notes you write on
   *  their own (no parent) stay separate. Folded items are kept in S.folded for titles and search. */
  function foldAttached(g) {
    const raw = Array.isArray(g.nodes) ? g.nodes : [];
    const byId = new Map(raw.filter((n) => n && n.id).map((n) => [n.id, n]));
    const into = new Map();
    const root = (id) => {
      let cur = id, hops = 0;
      while (hops++ < 8) { const n = byId.get(cur); if (!n || !n.parent || !byId.has(n.parent) || n.parent === cur) break; cur = n.parent; }
      return cur;
    };
    for (const n of byId.values()) { const r = root(n.id); if (r !== n.id) into.set(n.id, r); }
    const host = (id) => into.get(id) || id;
    const folded = new Map(), parts = new Map();
    for (const [id, r] of into) { folded.set(id, byId.get(id)); parts.set(r, (parts.get(r) || 0) + 1); }
    // each attached note gets a fixed slot on its host's ring (sorted by id, so slots are stable)
    const slots = new Map(), perHost = new Map();
    for (const id of [...into.keys()].sort()) { const r = into.get(id); const i = perHost.get(r) || 0; perHost.set(r, i + 1); slots.set(id, i); }
    S.partSlots = slots;
    S.partsOf = new Map();
    for (const id of [...into.keys()].sort()) { const r = into.get(id); if (!S.partsOf.has(r)) S.partsOf.set(r, []); S.partsOf.get(r).push(id); }
    const nodes = raw.filter((n) => n && n.id && !into.has(n.id)).map((n) => ({ ...n, parts: parts.get(n.id) || 0 }));
    const links = [];
    for (const l of g.links || []) {
      if (l.kind === 'part') continue;
      const s0 = lid(l.source), t0 = lid(l.target), s = host(s0), t = host(t0);
      if (s !== t) links.push({ ...l, source: s, target: t, sPart: s0 !== s ? s0 : null, tPart: t0 !== t ? t0 : null });
    }
    const best = new Map();
    for (const l of g.similar || []) {
      const s0 = lid(l.source), t0 = lid(l.target), s = host(s0), t = host(t0);
      if (s === t) continue;
      const k = linkKey(s, t), sc = Number(l.score) || 0;
      if (!best.has(k) || best.get(k).score < sc) best.set(k, { source: s, target: t, score: sc, sPart: s0 !== s ? s0 : null, tPart: t0 !== t ? t0 : null });
    }
    // open questions link to the papers whose evidence you kept; disagreeing measurements link papers
    for (const q of g.question_links || []) {
      const t = host(q.paper);
      if (q.q && t && q.q !== t) links.push({ source: q.q, target: t, kind: 'question', verdict: q.verdict });
    }
    const seenConflict = new Set();
    for (const c of g.card_links || []) {
      if (!c.conflict) continue;
      const a = host(c.a_paper), b = host(c.b_paper), key = linkKey(a, b);
      if (a === b || seenConflict.has(key)) continue;
      seenConflict.add(key);
      links.push({ source: a, target: b, kind: 'conflict' });
    }
    S.foldInto = into; S.folded = folded;
    return { ...g, nodes, links, similar: [...best.values()] };
  }
  const hostOf = (id) => (S.foldInto && S.foldInto.get(id)) || id;

  /** Where a deleted dot sat (id -> its region and its spot in it, as whereDotsSit gives it), set just before Undo
   *  brings its note back: mergeGraph puts the dot there again instead of finding it a new place. A dot you had
   *  placed yourself comes back to its place anyway (rb.pinsRel keeps it). */
  const cameFrom = new Map();
  function mergeGraph(g) {
    const was = whereDotsSit();  // before anything changes: each dot's region and its spot in it
    g = foldAttached(g);
    const incoming = Array.isArray(g.nodes) ? g.nodes : [];
    const next = new Map();
    let structural = false;
    const added = [];
    for (const raw of incoming) {
      if (!raw || !raw.id) continue;
      let n = S.nodes.get(raw.id);
      if (n) {
        if (n.type !== raw.type || (n.parent || '') !== (raw.parent || '') || n.cluster !== raw.cluster || n.sub !== raw.sub) structural = true;
        Object.assign(n, raw);
        // don't clobber edits that haven't reached the server yet
        if (S.cur && S.cur.id === n.id) {
          const pend = { ...(S.inflight || {}), ...S.patch };
          if ('title' in pend) n.title = S.cur.title;
          if ('tags' in pend) n.tags = S.cur.tags;
        }
      } else {
        n = { ...raw };
        structural = true;
        added.push(n);
      }
      if (n.parent === undefined) n.parent = '';
      if (raw.quote) S.quoteIdx.set(raw.id, raw.quote);
      next.set(n.id, n);
    }
    if (next.size !== S.nodes.size) structural = true;
    // seed new nodes near a neighbour (parent / link) so they don't fly in from the origin
    const neighbour = new Map();
    const manual = [], part = [], seen = new Set();
    for (const l of g.links || []) {
      const s = lid(l.source), t = lid(l.target);
      if (!next.has(s) || !next.has(t) || s === t) continue;
      const kind = ['part', 'mention', 'cites', 'question', 'conflict', 'ai'].includes(l.kind) ? l.kind : 'manual';
      const key = kind + linkKey(s + (l.sPart ? '#' + l.sPart : ''), t + (l.tPart ? '#' + l.tPart : ''));
      if (seen.has(key)) continue; seen.add(key);
      (kind === 'part' ? part : manual).push({ source: s, target: t, kind, sPart: l.sPart || null, tPart: l.tPart || null, verdict: l.verdict, why: l.why || '' });
      if (!neighbour.has(s)) neighbour.set(s, t);
      if (!neighbour.has(t)) neighbour.set(t, s);
    }
    // a fragment's parent edge may be missing from links; synthesize so fragments orbit
    for (const n of next.values()) {
      if (n.type === 'fragment' && n.parent && next.has(n.parent) && !seen.has('part' + linkKey(n.id, n.parent))) {
        seen.add('part' + linkKey(n.id, n.parent));
        part.push({ source: n.id, target: n.parent, kind: 'part' });
      }
    }
    const linkedPairs = new Set([...manual, ...part].map((l) => linkKey(l.source, l.target)));
    const sim = [];
    const simSeen = new Set();
    for (const l of g.similar || []) {
      const s = lid(l.source), t = lid(l.target);
      if (!next.has(s) || !next.has(t) || s === t) continue;
      const key = linkKey(s, t);
      if (simSeen.has(key) || linkedPairs.has(key)) continue; // manual link wins visually
      simSeen.add(key);
      sim.push({ source: s, target: t, kind: 'similar', score: Number(l.score) || 0, tree: !!l.tree, sPart: l.sPart || null, tPart: l.tPart || null });
    }
    // keep each node's 3 strongest similarities: enough to show where it belongs, not a hairball
    const byNode = new Map();
    for (const l of sim) for (const id of [l.source, l.target]) { if (!byNode.has(id)) byNode.set(id, []); byNode.get(id).push(l); }
    for (const arr of byNode.values()) { arr.sort((a, b) => b.score - a.score); arr.slice(0, 2).forEach((l) => { l.top = true; }); }
    // the lines that join each section's papers into one tree (the server's similarity tree) always show with
    // similarity on: no paper sits in a section with nothing joining it to the others
    for (const l of sim) if (l.tree) l.top = true;
    // compare link structure with current
    const sig = (arr) => arr.map((l) => l.kind + linkKey(lid(l.source), lid(l.target)) + (l.kind === 'similar' ? ':' + l.score.toFixed(3) + (l.tree ? 't' : '') : '')).sort().join('|');
    const newLinks = [...part, ...manual, ...sim];
    if (!structural && sig(newLinks) !== sig(S.links)) structural = true;

    for (const n of added) {
      const nb = (n.parent && next.get(n.parent)) || next.get(neighbour.get(n.id));
      if (nb && nb.x !== undefined) {
        n.x = nb.x + (Math.random() - 0.5) * 30; n.y = nb.y + (Math.random() - 0.5) * 30;
      }
      restoreNodePin(n);  // a dot you placed goes back where you left it
      // added from a right-click on empty map (backgroundMenu): it appears where you clicked
      if (S.placeNext && n.type !== 'fragment' && !n.parent && !n.__userPin) {
        if (Date.now() < S.placeNext.until) { const { x, y } = S.placeNext; n.x = x; n.y = y; n.vx = 0; n.vy = 0; pinNode(n, x, y); }
        S.placeNext = null;
      }
    }
    S.nodes = next;
    S.loaded = true;
    S.clusters = Array.isArray(g.clusters) ? g.clusters : [];
    S.subsections = Array.isArray(g.subsections) ? g.subsections : [];
    const degs = [...next.values()].filter((n) => n.type !== 'fragment').map((n) => Number(n.degree) || 0).sort((a, b) => b - a);
    S.degreeCut = degs.length > 12 ? degs[Math.floor(degs.length * 0.12)] : 3;
    if (!S.firstGraph && S.nodes.size === 0 && S.selected) { /* library emptied */ }
    updateEmpty();
    updateSearch(false);
    const pl = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
    const inside = S.folded ? S.folded.size : 0;
    $('#legend-count').textContent = [pl(countType('paper'), 'paper'), pl(countType('note'), 'note'), inside ? `${inside} attached` : ''].filter(Boolean).join(', ');
    if (S.fitLegend) S.fitLegend();
    crawlFragments();
    // new papers: static/placing.js puts each in its region, or asks which
    if (!S.firstGraph && added.some((n) => n.type === 'paper')) window.dispatchEvent(new CustomEvent('rb:papers-added'));
    emit('graph', { added: added.map((n) => n.id) });

    if (!fg) return;
    if (structural) {
      S.links = newLinks;
      fg.graphData({ nodes: Array.from(next.values()), links: newLinks });
      configureLinkForce();
      // the map as you left it last time: the regions where they were (when they are the same regions)
      if (S.firstGraph) {
        const r = savedLayout().regions;
        if (r && typeof r.keys === 'string' && Array.isArray(r.at)) lastRegionLayout = { keys: r.keys, at: new Map(r.at) };
      }
      syncForces(fg.graphData().nodes, newLinks);  // also places the sections, which the dots below start from
      const rf = fg.d3Force('regions');
      // a new dot with nothing to start beside starts in its section (never without a position: that spreads)
      for (const n of next.values()) {
        if (Number.isFinite(n.x) && Number.isFinite(n.y)) continue;
        const a = rf && rf.anchorOf ? rf.anchorOf(n) : { x: 0, y: 0 };
        n.x = a.x + (Math.random() - 0.5) * 20; n.y = a.y + (Math.random() - 0.5) * 20;
      }
      if (S.firstGraph && rf && rf.anchorOf) {
        // a fresh map: each dot starts close to its region (a fixed scatter from its id), not in a spiral at the
        // centre, so the layout is a short glide into place instead of every dot crossing the map
        const seen = new Map();
        for (const n of [...next.values()].sort((p, q) => (p.id < q.id ? -1 : 1))) {
          if (n.__home && n.type !== 'fragment') { n.x = n.__home[0]; n.y = n.__home[1]; n.vx = 0; n.vy = 0; continue; }
          if (n.fx !== undefined || n.type === 'fragment') continue;
          // an even sunflower spiral around its region's middle (order fixed by id), spaced wider than a dot,
          // so no two dots start on top of each other and bounce apart
          const a = rf.anchorOf(n), key = a.x.toFixed(2) + ',' + a.y.toFixed(2), i = (seen.get(key) || 0);
          seen.set(key, i + 1);
          const ang = i * 2.39996 + (strHash(key) % 360) * (Math.PI / 180), r = 7 * Math.sqrt(i + 0.5);
          n.x = a.x + Math.cos(ang) * r; n.y = a.y + Math.sin(ang) * r; n.vx = 0; n.vy = 0;
        }
        for (const n of next.values()) {
          if (n.type !== 'fragment' || n.fx !== undefined) continue;
          const p = next.get(n.parent);
          if (p && Number.isFinite(p.x)) { n.x = p.x + (Math.random() - 0.5) * 4; n.y = p.y + (Math.random() - 0.5) * 4; n.vx = 0; n.vy = 0; }
        }
      }
      // Every dot that was already on the map, in the same region, stays exactly where it was: only new dots and
      // dots that changed region find a place. A refresh happens for many reasons you didn't cause (a note changed
      // on disk, the window coming to the front, similarities worked out again), and each one used to lay the
      // whole map out again from where it was, so the dots shifted around on their own. On the first map, dots
      // go back to where they were last time (kept on this computer, as an offset from their region's middle).
      const hold = new Map();
      const saved = S.firstGraph ? savedLayout().dots : null;
      for (const n of next.values()) {
        if (n.type === 'fragment' || n.__slot || n.fx !== undefined) continue;  // a subsection's papers have set spots
        const rk = regionKey(n.cluster);
        let from = null;  // the region it was in when its spot was kept
        if (S.firstGraph) {
          const s = saved[n.id];
          if (Array.isArray(s)) from = s[0];
          if (Array.isArray(s) && s[0] === rk && Number.isFinite(s[1]) && Number.isFinite(s[2])) hold.set(n, [s[1], s[2]]);
        } else {
          const w = was.get(n.id) || cameFrom.get(n.id);  // back from a delete (Undo): where it was then
          cameFrom.delete(n.id);
          if (w) from = w.rk;
          if (w && w.rk === rk) hold.set(n, w.rel);
        }
        // a dot you placed, now in another region (one that is still there: not its region under a new name): the
        // place you gave it was in the old one (it is kept as an offset from its region's middle, which would now
        // put it somewhere you never chose), so the layout places it
        if (n.__userPin && from != null && from !== rk && (S.clusters || []).some((c) => regionKey(c.id) === from)) { delete pins[n.id]; savePins(); n.__userPin = false; delete n.__home; delete n.__pinRel; }
      }
      // the first map glides in as the view frames where it will end up; later changes (a new paper, a link) are
      // a shorter, gentler glide from where everything is now
      relayout(S.firstGraph ? { alpha: 1, ms: 2400, fit: !S.userMovedView, hold } : { alpha: 0.35, ms: 1400, hold });
    }
    if (S.firstGraph) setTimeout(convertOldAiLinks, 1500);
    S.firstGraph = false;
  }
  /** An earlier version wrote the links the AI found as your own (red) links. Once, those become AI connections
   *  (faint dashed lines) again; links you drew yourself stay as they are. Undo from the message. */
  async function convertOldAiLinks() {
    try {
      const { count } = await api('GET', '/api/links/ai-connect/legacy');
      if (!count) return;
      const r = await api('POST', '/api/links/ai-connect/legacy', {});
      if (!r.converted) return;
      refreshGraph();
      toast(`${r.converted} red line${r.converted === 1 ? '' : 's'} the AI made (not you) now show as faint dashed AI connections`, 'ok', { ms: 12000,
        action: { label: 'Undo', fn: async () => { try { await api('POST', '/api/links/ai-connect/legacy', { undo: true }); refreshGraph(); } catch (e) { toastErr(e, 'Could not undo it'); } } } });
    } catch { /* an older server, or offline: nothing to do */ }
  }
  const countType = (t) => { let c = 0; for (const n of S.nodes.values()) if (n.type === t) c++; return c; };

  function updateEmpty() {
    const empty = S.nodes.size === 0;
    $('#empty-state').hidden = !empty;
    $('#legend').hidden = empty;
    $('.graph-tools').hidden = empty;
  }

  // ---------- dots you placed yourself: pinned where you dropped them, kept on this computer ----------
  // Placed dots, as an offset from their region's middle (regions move as the library grows; a placed dot moves
  // with its region). Older versions saved map coordinates under 'pins', which pinned regions into odd shapes:
  // those are dropped.
  // ---------- where every dot sits, kept on this computer ----------
  // Dots move only when you move them (a drag, Clean up, a region you drag, the similarity setting) or when they
  // change place themselves (a new paper, a paper put in another region). Each dot's spot is kept as an offset from
  // its region's middle, with where the regions sit, so the map also comes back as you left it after a reload.
  const layoutLib = () => (S.status && S.status.vault) || '';
  let layoutMem = null, layoutSaveT = null;
  function savedLayout() {
    if (layoutMem && layoutMem.lib === layoutLib()) return layoutMem;
    const v = LS.get('layout', null);
    layoutMem = v && typeof v === 'object' && v.lib === layoutLib() && v.dots && typeof v.dots === 'object'
      ? v : { lib: layoutLib(), dots: {}, regions: null };
    return layoutMem;
  }
  /** Where each dot sits now (where it is going, while it glides), by id: its region and its offset from the
   *  region's middle. */
  function whereDotsSit() {
    const out = new Map(), rf = fg && fg.d3Force('regions');
    if (!rf || !rf.regionAnchorOf) return out;
    const tw = motion.tween;
    for (const n of S.nodes.values()) {
      if (n.type === 'fragment') continue;
      const p = (tw && tw.to.get(n)) || [n.x, n.y];
      if (!Number.isFinite(p[0]) || !Number.isFinite(p[1])) continue;
      const a = rf.regionAnchorOf(n);
      out.set(n.id, { rk: regionKey(n.cluster), rel: [p[0] - a.x, p[1] - a.y] });
    }
    return out;
  }
  /** Keep where every dot sits (at: dot -> [x, y] where it is going; any other dot where it is now). */
  function rememberLayout(at = null) {
    const rf = fg && fg.d3Force('regions');
    if (!rf || !rf.regionAnchorOf) return;
    const mem = savedLayout(), dots = {}, tw = motion.tween, r3 = (v) => Math.round(v * 1000) / 1000;
    for (const n of S.nodes.values()) {
      if (n.type === 'fragment') continue;
      const p = (at && at.get(n)) || (tw && tw.to.get(n)) || [n.x, n.y];
      if (!Number.isFinite(p[0]) || !Number.isFinite(p[1])) continue;
      const a = rf.regionAnchorOf(n);
      dots[n.id] = [regionKey(n.cluster), r3(p[0] - a.x), r3(p[1] - a.y)];
    }
    mem.lib = layoutLib(); mem.dots = dots;
    mem.regions = lastRegionLayout ? { keys: lastRegionLayout.keys, at: [...lastRegionLayout.at] } : null;
    clearTimeout(layoutSaveT);
    layoutSaveT = setTimeout(() => LS.set('layout', mem), 250);
  }
  window.addEventListener('pagehide', () => { if (layoutSaveT) { clearTimeout(layoutSaveT); layoutSaveT = null; if (layoutMem) LS.set('layout', layoutMem); } });

  let pins = LS.get('pinsRel', {}) || {};
  const savePins = () => LS.set('pinsRel', pins);
  try { localStorage.removeItem('rb.pins'); } catch { /* ignore */ }
  // A placed dot isn't frozen: it gets a home where you dropped it and a spring back to it (regionForce), so
  // it still sways with its neighbours and links when the layout moves, but settles where you put it.
  /** The nearest spot to (x, y) where dot n doesn't overlap any other dot: (x, y) itself when it's clear. */
  function clearSpot(n, x, y) {
    const r = nodeRadius(n), others = [];
    for (const m of S.nodes.values()) {
      if (m === n || m.type === 'fragment' || !Number.isFinite(m.x) || !Number.isFinite(m.y) || nodeHidden(m.id)) continue;
      others.push([m.x, m.y, r + nodeRadius(m) + 2]);
    }
    const free = (px, py) => others.every(([mx, my, d]) => (px - mx) ** 2 + (py - my) ** 2 >= d * d);
    if (free(x, y)) return [x, y];
    for (let ring = 1; ring <= 120; ring++) {
      const rad = ring * 1.5, steps = Math.max(12, Math.round(rad * 1.2));
      let best = null;
      for (let i = 0; i < steps; i++) {
        const a = (i / steps) * 2 * Math.PI, px = x + Math.cos(a) * rad, py = y + Math.sin(a) * rad;
        if (free(px, py)) { best = [px, py]; break; }
      }
      if (best) return best;
    }
    return [x, y];
  }
  function pinNode(n, x, y) {
    // dropped on another dot: it slides the short way to the nearest clear spot (a quiet glide: nothing else moves)
    const [cx, cy] = clearSpot(n, x, y);
    if (cx !== x || cy !== y) {
      const ms = T(240);
      if (ms > 1) {
        motion.tween = { from: new Map([[n, [n.x, n.y]]]), to: new Map([[n, [cx, cy]]]), t0: performance.now(), ms, quiet: true };
        runMotion();
      } else { n.x = cx; n.y = cy; }
      x = cx; y = cy;
    }
    n.__home = [x, y]; n.__userPin = true;
    { const px = n.x, py = n.y; n.x = x; n.y = y; rerouteFor(n); n.x = px; n.y = py; }  // traces under its new spot
    n.fx = undefined; n.fy = undefined; delete n.__tmpPin;  // the drag held it; now the spring does
    const rf = fg && fg.d3Force('regions'), a = rf && rf.regionAnchorOf ? rf.regionAnchorOf(n) : { x: 0, y: 0 };
    n.__pinRel = [Math.round((x - a.x) * 10) / 10, Math.round((y - a.y) * 10) / 10];
    pins[n.id] = n.__pinRel;
    savePins();
    rememberLayout(new Map([[n, [x, y]]]));
    plan.gen++;
    // nothing moves after you drop a dot: it, and the dots that trailed it, stay exactly where they are
    kick(60);
  }
  /** Where a dragged dot would go if let go here: another region (its name lights up), or in its region with
   *  subsections, another subsection (its papers light up). */
  function dropTarget(n) {
    const rf = fg && fg.d3Force('regions');
    if (!rf || !rf.regionAtPoint || n.type === 'fragment' || !Number.isFinite(n.x)) return null;
    const cid = rf.regionAtPoint(n.x, n.y);
    if (cid == null || !(S.clusters || []).some((c) => c.id === cid && c.label)) return null;
    const sub = rf.subAtPoint(cid, n.x, n.y, n);
    if (cid !== n.cluster) return { cid, sub };
    return sub != null && sub !== n.sub ? { cid, sub } : null;
  }
  function dropHint(n) {
    const t = dropTarget(n);
    const r = t && t.cid !== n.cluster ? t.cid : null, sub = t && t.sub != null && S.focusCluster === t.cid ? t.sub : null;
    if (r !== S.dropRegion || sub !== S.dropSub) { S.dropRegion = r; S.dropSub = sub; S.hoverSub = sub; kick(200); }
  }
  /** A dot let go: over another region it moves there (and into the subsection it was dropped on, if that region
   *  has some); in its own region, on another subsection, it changes subsection. Anywhere else it stays where you put
   *  it, as always. */
  async function dropNode(n) {
    const t = dropTarget(n);
    const before = dragBefore;
    dragBefore = null;
    S.dropRegion = null; S.dropSub = null; S.hoverSub = null;
    if (!t) { pinNode(n, n.x, n.y); undoableLayout(`moved “${truncate(tt(n.title) || n.id, 40)}”`, before); return; }
    n.fx = undefined; n.fy = undefined; delete n.__tmpPin;
    if (pins[n.id] || n.__userPin) { delete pins[n.id]; savePins(); n.__userPin = false; delete n.__home; delete n.__pinRel; }
    const c = S.clusters.find((x) => x.id === t.cid);
    const title = truncate(tt(n.title) || n.id, 40);
    let was = null;
    try { was = await regionState(n.id); } catch { /* no undo for this move */ }
    try {
      if (t.cid !== n.cluster) {
        const here = (S.clusters || []).find((x) => x.id === n.cluster);
        const to = await regionSlug({ name: c.label, cluster: c, slug: c.topic && c.topic.slug }, n);
        await api('POST', `/api/notes/${encodeURIComponent(n.id)}/region`, { to, out_of: here && here.topic ? [here.topic.slug] : [] });
      }
      const named = (S.subsections || []).find((x) => x.sub === t.sub);
      const old = (S.subsections || []).find((x) => x.sub === n.sub && x.region === n.cluster);
      if (t.sub != null && t.sub !== n.sub) {
        if (old) await api('POST', `/api/subsections/${encodeURIComponent(old.id)}/remove`, { ids: [n.id] });
        if (named) await api('POST', `/api/subsections/${encodeURIComponent(named.id)}/notes`, { ids: [n.id] });
      }
      const where = named ? `${named.name} in ${regionName(c.label)}` : regionName(c.label);
      toast(`Put “${title}” in ${where}.`, 'ok');
      undoableMove(n.id, `put “${title}” in ${where}`, was, before);
      afterTopicChange(n, c.topic && c.topic.slug);
    } catch (e) { toastErr(e, 'Could not move it there'); refreshGraph(); }
  }
  /** Re-place the region anchors (a region you mostly placed by hand is anchored where you put it). */
  function reanchor() {
    const rf = fg && fg.d3Force('regions');
    if (rf && rf.initialize) rf.initialize(fg.graphData().nodes);
  }
  function unpinNode(n) {
    delete pins[n.id]; savePins();
    if (!n) return;
    n.__userPin = false; delete n.__home; delete n.__pinRel;
    relayout();
  }
  // ---------- undo for the map's arrangement (the list and the keys are static/undo.js) ----------
  /** The map as it is arranged now: where every dot is (where it is going, while it glides), which dots you placed,
   *  and where the regions are. All of it lives in this browser (rb.pinsRel, rb.regionPos, rb.layout). */
  function layoutSnap() {
    const rf = fg && fg.d3Force('regions'), tw = motion.tween;
    const dots = new Map(), regs = new Map();
    for (const n of S.nodes.values()) {
      const p = (tw && tw.to.get(n)) || [n.x, n.y];
      if (Number.isFinite(p[0]) && Number.isFinite(p[1])) dots.set(n.id, { x: p[0], y: p[1], pin: !!n.__userPin });
    }
    if (rf && rf.regionAt) for (const c of S.clusters || []) { const a = rf.regionAt(c.id); if (a && Number.isFinite(a.x)) regs.set(regionKey(c.id), [a.x, a.y]); }
    return { dots, regs, pins: { ...pins }, regionPos: { ...regionPos } };
  }
  /** Put the map back as `s` (a layoutSnap) had it, with the usual glide. A dot or region that is gone is skipped. */
  function layoutRestore(s) {
    if (!fg || !s) return;
    const rf = fg.d3Force('regions');
    if (motion.tween) { for (const [n, p] of motion.tween.to) { n.x = p[0]; n.y = p[1]; } motion.tween = null; }  // a glide under way lands first
    const now = new Map();
    for (const n of S.nodes.values()) if (Number.isFinite(n.x) && Number.isFinite(n.y)) now.set(n, [n.x, n.y]);
    if (rf && rf.regionAt && rf.moveRegion) for (const c of S.clusters || []) {
      const was = s.regs.get(regionKey(c.id)), a = rf.regionAt(c.id);
      if (was && a && Math.hypot(was[0] - a.x, was[1] - a.y) > 0.01) rf.moveRegion(c.id, was[0] - a.x, was[1] - a.y);
    }
    for (const [n, p] of now) { n.x = p[0]; n.y = p[1]; }  // the glide starts where they were
    regionPos = { ...s.regionPos }; LS.set('regionPos', regionPos);
    pins = { ...s.pins };
    const to = new Map();
    for (const [n, p] of now) {
      const d = s.dots.get(n.id);
      if (!d) { if (n.__userPin && n.__pinRel) pins[n.id] = n.__pinRel; continue; }  // added since: as it is
      if (d.pin) { n.__userPin = true; n.__home = [d.x, d.y]; if (pins[n.id]) n.__pinRel = [pins[n.id][0], pins[n.id][1]]; }
      else { n.__userPin = false; delete n.__home; delete n.__pinRel; delete pins[n.id]; }
      n.fx = undefined; n.fy = undefined;
      if (Math.hypot(p[0] - d.x, p[1] - d.y) > 0.01) to.set(n, [d.x, d.y]);
    }
    savePins();
    if (to.size) placeDots(to, 500); else { rememberLayout(); plan.gen++; kick(120); }
    traceGrid.frame = -1;
  }
  /** Put something you did on the undo list (static/undo.js; null without it). */
  const undoable = (entry) => (window.RB && window.RB.undo ? window.RB.undo.push(entry) : null);
  /** An action that only rearranged the map: `before` is layoutSnap() from just before it. Undo puts that back, and
   *  keeps how the map was at that moment for Redo. */
  function undoableLayout(label, before) {
    if (!before) return null;
    const e = { label, snap: before };
    e.undo = e.redo = () => { const was = layoutSnap(); layoutRestore(e.snap); e.snap = was; };
    return undoable(e);
  }
  /** The regions a paper or note is in, its main one and its subsections: what a move changes (kept for undo). */
  async function regionState(id) {
    const r = await api('GET', `/api/notes/${encodeURIComponent(id)}/regions`);
    const subs = ((await api('GET', '/api/subsections')) || []).filter((x) => (x.members || []).includes(id)).map((x) => x.id);
    return { slugs: (r.topics || []).map((t) => t.slug), main: r.main_region || null, subs };
  }
  /** Put it back in exactly those regions and subsections (throws when the note or a region is gone). */
  async function setRegionState(id, st) {
    const e = encodeURIComponent, now = await regionState(id);
    for (const slug of st.slugs) if (!now.slugs.includes(slug)) await api('POST', `/api/topics/${e(slug)}/notes`, { ids: [id] });
    const out = now.slugs.filter((slug) => !st.slugs.includes(slug));
    if (out.length) await api('POST', `/api/notes/${e(id)}/region`, { to: '', out_of: out });
    const mid = await regionState(id);
    if ((mid.main || null) !== (st.main || null) && (!st.main || st.slugs.length > 1)) await api('PUT', `/api/notes/${e(id)}/main-region`, { slug: st.main || null });
    for (const sid of mid.subs) if (!st.subs.includes(sid)) await api('POST', `/api/subsections/${e(sid)}/remove`, { ids: [id] });
    for (const sid of st.subs) if (!mid.subs.includes(sid)) await api('POST', `/api/subsections/${e(sid)}/notes`, { ids: [id] });
  }
  /** A paper or note moved to another region or subsection goes on the undo list: `was` is regionState() from before
   *  the move, `lay` the map before it (the spot you had given the dot comes back with it). */
  function undoableMove(id, label, was, lay) {
    if (!was) return null;
    let then = null;
    const go = async (st, pin) => {
      await setRegionState(id, st);
      await refreshGraph();
      const m = S.nodes.get(id);
      if (m && pin) { pins[id] = [pin[0], pin[1]]; savePins(); restoreNodePin(m); rememberLayout(); kick(200); }
      if (m) afterTopicChange(m, st.slugs[0] || '');
    };
    return undoable({ label,
      undo: async () => { then = await regionState(id); await go(was, lay && lay.pins[id]); },
      redo: async () => { await go(then, null); } });
  }
  /** A note you just made goes on the undo list. Undo moves it to the library's .trash, as Delete does: at once
   *  while it is still as it was made (same title, nothing written, no fragments), otherwise it asks first. */
  function undoableCreate(id, title0) {
    let token = null, spot = null;
    return undoable({ label: `made the note “${truncate(title0, 40)}”`,
      undo: async () => {
        const e = encodeURIComponent(id), open = () => S.cur && S.cur.id === id;
        if (open()) await flushSave();
        const n = await api('GET', `/api/notes/${e}`);
        const written = !!String(n.body || '').trim() || (n.fragments || []).length > 0 || (n.title || '') !== title0;
        if (written && !(await confirmDialog(`Delete “${truncate(tt(n.title) || id, 60)}”?`,
          'Undo takes back making this note, and you have written in it since. It will be moved to the library\'s .trash folder, so you can still recover it from disk.'))) return false;
        if (open()) { dropText(); S.cur = null; S.selected = null; setPanelOpen(false); }
        spot = whereDotsSit().get(id) || null;
        token = ((await api('DELETE', `/api/notes/${e}`)).restore || {}).token || null;
        await refreshGraph();
        return true;
      },
      redo: async () => {
        if (!token) throw new Error('nothing to bring back');
        await api('POST', '/api/notes/restore', { token });
        if (spot) cameFrom.set(id, spot);
        await refreshGraph();
        if (S.nodes.has(id)) openNote(id);
      } });
  }
  /** A note, paper or fragment you deleted goes on the undo list when the server can bring it back (it gave a
   *  token: always, except for a paper whose PDF went to the computer's Trash). Undo restores it whole (app/server.py
   *  api_restore_note) and its dot returns to where it was; Redo deletes it again the same way (`q`: what was
   *  chosen for its PDF). Call it before the map is refreshed, while the dot is still there. */
  function undoableDelete(n, token, q) {
    const id = n.id, parent = n.type === 'fragment' ? n.parent : null;
    let tok = token, spot = whereDotsSit().get(id) || null;
    const entry = { label: `deleted “${truncate(tt(n.title) || id, 40)}”`,
      undo: async () => {
        if (entry.said && entry.said.isConnected) entry.said.remove();  // the "Moved to trash" message, with its own Undo
        if (!tok) throw new Error('no way back');
        const r = await api('POST', '/api/notes/restore', { token: tok });
        if (spot) cameFrom.set(id, spot);
        await refreshGraph();
        if (parent) { if (S.cur && S.cur.id === parent) reloadCur(); } else if (S.nodes.has(id)) openNote(id);
        if (r && (r.missing || []).includes('pdf')) toast('Its PDF is no longer where it was, so the paper is back without it.', 'info', { ms: 9000 });
      },
      redo: async () => {
        if (S.cur && S.cur.id === id) { await flushSave(); dropText(); S.cur = null; S.selected = null; setPanelOpen(false); }
        spot = whereDotsSit().get(id) || spot;
        const r = await api('DELETE', `/api/notes/${encodeURIComponent(id)}${q || ''}`);
        tok = (r.restore || {}).token || null;  // none: the next Undo says it can't be undone any more
        await refreshGraph();
        if (parent && S.cur && S.cur.id === parent) reloadCur();
      } };
    return undoable(entry);
  }
  /** The map just before dot n began to be dragged (asked at its first move, when only n has moved). */
  let dragBefore = null;
  function beforeDrag(n) {
    const s = layoutSnap(), p = n.__initialDragPos, d = s.dots.get(n.id);
    if (d && p && Number.isFinite(p.x) && Number.isFinite(p.y)) { d.x = p.x; d.y = p.y; }
    return s;
  }
  function unpinAll() {
    const before = layoutSnap();
    pins = {}; savePins();
    regionPos = {}; LS.set('regionPos', regionPos);  // sections you dragged go back to the automatic arrangement
    for (const n of S.nodes.values()) if (n.__userPin) { n.__userPin = false; delete n.__home; delete n.__pinRel; }
    relayout();
    undoableLayout('let every dot move freely', before);
    toast('Every dot moves freely again', 'ok');
  }
  /** Clean up: a tidy of the map as you arranged it, not a fresh layout. Every dot stays where it is relative to
   *  the others and to its region, and moves as little as it can: none sits on another (the same clear gap between
   *  any two), each is inside its own region and out of the others, and nearly lined-up dots line up into rows and
   *  columns on a fine grid. Regions stay where they are (also the ones you moved), except regions that overlap:
   *  those step apart first, their dots with them (regionShifts). A tidy map doesn't change, so
   *  pressing it again does nothing. The result is kept like a drag (and after a reload); Undo puts them back. The
   *  names are placed again for the new spots (planLabels: a name never overlaps another name or a dot). */
  const TIDY_GRID = 1.5, TIDY_GAP = 2.5;
  function tidySpots() {
    const rf = fg && fg.d3Force('regions');
    if (!rf || !rf.regionAt) return new Map();
    const g = TIDY_GRID, tw = motion.tween;
    const dots = [];
    for (const n of S.nodes.values()) {
      if (n.type === 'fragment') continue;
      const p = (tw && tw.to.get(n)) || [n.x, n.y];
      if (!Number.isFinite(p[0]) || !Number.isFinite(p[1])) continue;
      const own = n.cluster >= 0 ? rf.regionAt(n.cluster) : null;
      // a subsection's papers have set spots: the others make room around them
      dots.push({ n, x: p[0], y: p[1], x0: p[0], y0: p[1], r: nodeRadius(n), own, fixed: !!n.__slot });
    }
    const regions = (S.clusters || []).map((c) => [c.id, rf.regionAt(c.id)]).filter(([, a]) => a);
    const origin = (d) => d.own || { x: 0, y: 0 };
    const roomIn = (d) => d.own.r - d.r - 1;  // how far from its region's middle a dot can sit
    // 1. nearly lined-up dots of a region share their row (and column): runs of values closer than the grid
    const byRegion = new Map();
    for (const d of dots) if (!d.fixed) (byRegion.get(d.own) || byRegion.set(d.own, []).get(d.own)).push(d);
    for (const mem of byRegion.values()) {
      for (const ax of ['x', 'y']) {
        mem.sort((p, q) => p[ax] - q[ax]);
        for (let i = 0; i < mem.length;) {
          let j = i + 1;
          while (j < mem.length && mem[j][ax] - mem[j - 1][ax] < g * 0.9) j++;
          if (j - i > 1) { const m = mem.slice(i, j).reduce((t, d) => t + d[ax], 0) / (j - i); for (let k = i; k < j; k++) mem[k][ax] = m; }
          i = j;
        }
      }
    }
    const snap = (d) => {
      const o = origin(d);
      d.x = o.x + Math.round((d.x - o.x) / g) * g; d.y = o.y + Math.round((d.y - o.y) / g) * g;
    };
    const tidy = () => {
      for (let i = 0; i < dots.length; i++) {
        const a = dots[i];
        if (!a.fixed && a.own && roomIn(a) > 0 && Math.hypot(a.x - a.own.x, a.y - a.own.y) > roomIn(a) + 1e-6) return false;
        for (let j = i + 1; j < dots.length; j++) {
          const b = dots[j];
          if (a.fixed && b.fixed) continue;
          if (Math.hypot(b.x - a.x, b.y - a.y) < a.r + b.r + TIDY_GAP - 1e-6) return false;
        }
      }
      return true;
    };
    // 2. no dot on another, each in its own region and out of the others, every dot on the grid; repeated until all
    // of it holds at once (snapping can undo a push), each move the smallest that does it
    for (let round = 0; round < 40; round++) {
      for (let it = 0; it < 80; it++) {
        let moved = false;
        for (let i = 0; i < dots.length; i++) {
          const a = dots[i];
          for (let j = i + 1; j < dots.length; j++) {
            const b = dots[j];
            if (a.fixed && b.fixed) continue;
            const min = a.r + b.r + TIDY_GAP;
            let dx = b.x - a.x, dy = b.y - a.y;
            if (Math.abs(dx) >= min || Math.abs(dy) >= min) continue;
            let d = Math.hypot(dx, dy);
            if (d >= min) continue;
            if (d < 1e-6) {  // on top of each other: apart the way they came from, else a way fixed by their ids
              dx = b.x0 - a.x0; dy = b.y0 - a.y0; d = Math.hypot(dx, dy);
              if (d < 1e-6) { const t = (strHash(a.n.id + b.n.id) % 360) * (Math.PI / 180); dx = Math.cos(t); dy = Math.sin(t); d = 1; }
            }
            const push = min + g * 0.5 - Math.hypot(b.x - a.x, b.y - a.y), wa = a.fixed ? 0 : b.fixed ? 1 : 0.5;
            a.x -= (dx / d) * push * wa; a.y -= (dy / d) * push * wa;
            b.x += (dx / d) * push * (1 - wa); b.y += (dy / d) * push * (1 - wa);
            moved = true;
          }
        }
        for (const d of dots) {
          if (d.fixed) continue;
          if (d.own && roomIn(d) > 0) {
            const dx = d.x - d.own.x, dy = d.y - d.own.y, dist = Math.hypot(dx, dy);
            if (dist > roomIn(d)) { const to = Math.max(0, roomIn(d) - g * 1.5); d.x = d.own.x + (dx / dist) * to; d.y = d.own.y + (dy / dist) * to; moved = true; }
          }
          for (const [cid, b] of regions) {
            if (cid === d.n.cluster || (d.own && rf.clash && rf.clash(d.n.cluster, cid))) continue;  // its own region first
            const dx = d.x - b.x, dy = d.y - b.y, dist = Math.hypot(dx, dy) || 0.01, lim = b.r + d.r;
            if (dist < lim) { const to = lim + g * 1.5; d.x = b.x + (dx / dist) * to; d.y = b.y + (dy / dist) * to; moved = true; }
          }
        }
        if (!moved) break;
      }
      for (const d of dots) if (!d.fixed) snap(d);
      if (tidy()) break;
    }
    // never a tidy that leaves dots on each other that weren't: then nothing moves
    const piled = (kx, ky) => {
      const ds = dots.slice().sort((p, q) => p[kx] - q[kx]);
      let c = 0;
      for (let i = 0; i < ds.length; i++) for (let j = i + 1; j < ds.length && ds[j][kx] - ds[i][kx] < 8; j++) {
        if (!(ds[i].fixed && ds[j].fixed) && Math.hypot(ds[j][kx] - ds[i][kx], ds[j][ky] - ds[i][ky]) < ds[i].r + ds[j].r) c++;
      }
      return c;
    };
    if (piled('x', 'y') > piled('x0', 'y0')) return new Map();
    const out = new Map();
    for (const d of dots) if (!d.fixed && (Math.abs(d.x - d.x0) > 1e-6 || Math.abs(d.y - d.y0) > 1e-6)) out.set(d.n, [d.x, d.y]);
    return out;
  }
  /** Glide dots to the spots given (dot -> [x, y]) and keep them there: a dot you placed takes the new spot as its own. */
  function placeDots(to, ms) {
    if (!to.size) return;
    const rf = fg && fg.d3Force('regions');
    const from = new Map();
    for (const [n, p] of to) {
      from.set(n, [n.x, n.y]);
      if (n.__userPin && rf && rf.regionAnchorOf) {
        const a = rf.regionAnchorOf(n);
        n.__home = [p[0], p[1]];
        n.__pinRel = [Math.round((p[0] - a.x) * 1000) / 1000, Math.round((p[1] - a.y) * 1000) / 1000];
        pins[n.id] = n.__pinRel;
      }
    }
    savePins();
    rememberLayout(to);
    motion.tween = { from, to, t0: performance.now(), ms: Math.max(1, T(ms)), fit: false };
    plan.gen++;  // the names take their places for where the dots are going
    runMotion();
  }
  /** Regions whose discs overlap (one dragged onto another, or into it) step apart, each the same short way, until
   *  there is clear map between every two. Regions that only sit close are left alone. Region id -> [dx, dy]. */
  function regionShifts(rf) {
    const GAP = 2 * CLOUD_PAD + 6;
    const regs = (S.clusters || []).map((c) => ({ cid: c.id, a: rf.regionAt(c.id) })).filter((g) => g.a && Number.isFinite(g.a.x) && g.a.r > 0)
      .map((g) => ({ cid: g.cid, x: g.a.x, y: g.a.y, x0: g.a.x, y0: g.a.y, r: g.a.r }));
    const hit = (p, q, slack) => Math.hypot(q.x - p.x, q.y - p.y) < p.r + q.r + slack - 1e-6;
    if (!regs.some((p, i) => regs.some((q, j) => j > i && hit(p, q, 0)))) return new Map();
    const touched = new Set();
    for (let it = 0; it < 400; it++) {
      let moved = false;
      for (let i = 0; i < regs.length; i++) for (let j = i + 1; j < regs.length; j++) {
        const p = regs[i], q = regs[j];
        // a pair that overlaps, or one that a push has just brought closer than the clear gap
        if (!hit(p, q, 0) && !((touched.has(p.cid) || touched.has(q.cid)) && hit(p, q, GAP))) continue;
        let dx = q.x - p.x, dy = q.y - p.y, d = Math.hypot(dx, dy);
        if (d < 1e-6) { const t = (strHash(String(p.cid) + '|' + String(q.cid)) % 360) * (Math.PI / 180); dx = Math.cos(t); dy = Math.sin(t); d = 1; }
        const push = (p.r + q.r + GAP - Math.hypot(q.x - p.x, q.y - p.y)) / 2 + 0.05;
        p.x -= (dx / d) * push; p.y -= (dy / d) * push; q.x += (dx / d) * push; q.y += (dy / d) * push;
        touched.add(p.cid); touched.add(q.cid); moved = true;
      }
      if (!moved) break;
    }
    const out = new Map();
    for (const g of regs) if (Math.hypot(g.x - g.x0, g.y - g.y0) > 0.05) out.set(g.cid, [g.x - g.x0, g.y - g.y0]);
    return out;
  }
  function cleanUp() {
    if (!fg) return;
    const rf = fg.d3Force('regions');
    if (motion.tween) { for (const [n, p] of motion.tween.to) { n.x = p[0]; n.y = p[1]; } motion.tween = null; }  // a glide under way lands first
    const at = new Map();  // where every dot is now
    for (const n of S.nodes.values()) if (Number.isFinite(n.x) && Number.isFinite(n.y)) at.set(n, [n.x, n.y]);
    // 1. regions that overlap step apart, their dots with them (kept like a region you dragged)
    const shifts = rf && rf.regionAt && rf.moveRegion ? regionShifts(rf) : new Map();
    const posWas = new Map();
    for (const [cid, [dx, dy]] of shifts) {
      const k = regionKey(cid);
      posWas.set(k, regionPos[k]);
      rf.moveRegion(cid, dx, dy);
      const a = rf.regionAt(cid);
      regionPos[k] = [Math.round(a.x * 10) / 10, Math.round(a.y * 10) / 10];
    }
    if (shifts.size) LS.set('regionPos', regionPos);
    // 2. the dots, where the regions now are
    const to = tidySpots();
    for (const n of at.keys()) if (shifts.has(n.cluster) && !to.has(n)) to.set(n, [n.x, n.y]);
    if (!to.size) { toast('The map is already tidy', 'ok'); return; }
    const back = new Map([...to.keys()].filter((n) => at.has(n)).map((n) => [n, at.get(n)]));
    for (const [n, p] of back) { n.x = p[0]; n.y = p[1]; }  // the glide starts where they were
    placeDots(to, 700);
    traceGrid.frame = -1;
    const undo = () => {
      if (motion.tween) { for (const [n, p] of motion.tween.to) { n.x = p[0]; n.y = p[1]; } motion.tween = null; }
      const now = new Map([...back.keys()].map((n) => [n, [n.x, n.y]]));
      for (const [cid, [dx, dy]] of shifts) rf.moveRegion(cid, -dx, -dy);
      for (const [k, was] of posWas) { if (was) regionPos[k] = was; else delete regionPos[k]; }
      if (shifts.size) LS.set('regionPos', regionPos);
      for (const [n, p] of now) { n.x = p[0]; n.y = p[1]; }
      placeDots(back, 600);
      traceGrid.frame = -1;
    };
    // on the undo list too (Cmd+Z); the message's own Undo takes the same entry off it
    let after = null;
    const entry = undoable({ label: 'tidied the map', undo: () => { after = layoutSnap(); undo(); }, redo: () => layoutRestore(after) });
    toast(shifts.size ? `Tidied the map: ${shifts.size} overlapping regions moved apart` : 'Tidied the map', 'ok', { ms: 8000, action: { label: 'Undo', fn: () => (entry ? window.RB.undo.take(entry) : undo()) } });
  }
  // the lit dot stays lit until the pointer is clearly off it (or leaves the map)
  let pointerAt = null;  // where the pointer last was on the map, in screen pixels (null: not on the map)
  // ---------- reaching the lines ----------
  // Pointing at a dot (or a section's name) brings out its lines; to see why one is there you leave the dot and go to
  // it. So the map goes back to how it was over half a second, starting the moment you leave (nothing seems to hang),
  // and until they're gone the lines can be pointed at and clicked. A line you reach stays by itself for as long as you're on it (or its explanation is open). A dot merely swept over lets go at
  // once, and one crossed on the way doesn't take over until you rest on it.
  const FADE_MS = 500, EARN_MS = 220, TAKE_MS = 120, LINE_PX = 9;
  const hold = { since: 0, seen: 0, timer: 0, take: 0, fade: 0 };  // fade: when the lit one started to let go (0: it hasn't)
  const holding = () => S.lit != null || S.litRegion != null;
  function setLit(id, cid) {
    clearTimeout(hold.timer); clearTimeout(hold.take);
    if (S.lit !== id || S.litRegion !== cid) hold.since = performance.now();
    hold.seen = performance.now(); hold.fade = 0; hold.on = true;
    S.lit = id; S.litRegion = cid; S.focusCache = null; kick(260);
  }
  function dropLit() {
    clearTimeout(hold.timer); clearTimeout(hold.take);
    if (!holding()) return;
    S.lit = null; S.litRegion = null; S.focusCache = null; hold.fade = 0;
    // whatever is under the pointer now gets its turn
    if (pointerAt && S.hover && S.nodes.has(S.hover)) setLit(S.hover, null);
    kick(260);
  }
  const earned = () => hold.seen - hold.since >= EARN_MS;
  /** Take over as the lit one: at once, unless another's lines are being held; then only after resting here. */
  function takeLit(id, cid, still) {
    clearTimeout(hold.take);
    if (!holding() || (S.lit === id && S.litRegion === cid) || !earned()) { setLit(id, cid); return; }
    hold.take = setTimeout(() => { if (still()) setLit(id, cid); }, TAKE_MS);
  }
  function litHover(n) {
    if (n) { setHoverLink(null); if (n.type !== 'fragment') takeLit(n.id, null, () => S.hover === n.id); }
    else { clearTimeout(hold.take); releaseLit(); }
  }
  /** Is the pointer on a dot's own place (not where a card has moved it)? What counts as on it is what you can click. */
  function onItsPlace(n) {
    if (!n || !pointerAt || !fg || S.overMap === false || !Number.isFinite(n.x) || nodeHidden(n.id)) return false;
    const k = S.k || 1, r = graphEl.getBoundingClientRect(), p = fg.screen2GraphCoords(pointerAt[0] - r.left, pointerAt[1] - r.top);
    const x = n.x - (shiftOn ? n.__dx || 0 : 0) - (floatOn ? n.__flx || 0 : 0), y = n.y - (shiftOn ? n.__dy || 0 : 0) - (floatOn ? n.__fly || 0 : 0);
    return Math.hypot(p.x - x, p.y - y) <= Math.max(n.__outer || drawnRadius(n, k), 3 / k) + 6 / k;
  }
  /** What the pointer is on. While a card has dots moved aside, the dot it belongs to keeps it as long as the pointer is
   *  on that dot, and a moved dot can't take it: one sliding under a pointer that isn't moving opened its own card, which
   *  moved others under the pointer, and so on without end (cards hopping about by themselves, and the map redrawn for as
   *  long as the pointer lay there). */
  function nodeClicked(n, e) {
    if (S.linkFrom && finishLinkMode(n)) return;
    if (S.nodeClickHook && S.nodeClickHook(n, e)) return;
    if (!inFocus(n) && n.cluster >= 0) focusRegion(n.cluster, false);  // a shared paper of the focused region keeps it focused
    openNote(n.id, { center: true });
  }
  /** The dot whose name, or whose open card (its title and authors), is under a point on screen. A name is only
   *  clicked (its card doesn't open from it: names sit close together, and cards opened and closed as you passed). */
  function textNodeAt(cx, cy, names = true) {
    if (!fg || S.dragging) return null;
    const r = graphEl.getBoundingClientRect(), x = cx - r.left, y = cy - r.top;
    for (const c of cards) {
      if (!c.L || c.p < 0.6) continue;
      const a = fg.graph2ScreenCoords(c.L.x0, c.L.y0), b = fg.graph2ScreenCoords(c.L.x0 + c.L.w, c.L.y0 + c.L.h);
      if (x >= a.x && x <= b.x && y >= a.y && y <= b.y) return S.nodes.get(c.id) || null;
    }
    const hits = names ? S.labelHits || [] : [];
    for (let i = hits.length - 1; i >= 0; i--) {  // the last drawn is on top
      const [n, x0, y0, x1, y1] = hits[i];
      if (x >= x0 && x <= x1 && y >= y0 && y <= y1 && S.nodes.get(n.id) === n && !nodeHidden(n.id)) return n;
    }
    return null;
  }
  function hoverNow() {
    let n = S.hoverRaw || (pointerAt && S.overMap !== false ? textNodeAt(pointerAt[0], pointerAt[1], false) : null) || null;
    if ((S.shifted || []).length) {
      const cur = S.hover && S.nodes.get(S.hover);
      if (onItsPlace(cur)) n = cur;
      else if (n && (n.__dx || n.__dy)) n = null;
    }
    const id = n ? n.id : null;
    if (id === (S.hover ?? null)) return;
    S.hover = id; litHover(n); S.focusCache = null; graphEl.style.cursor = n ? 'pointer' : '';
    kick(260);  // its connections light up (and fade back) over ~150 ms
  }
  /** The lines brought out right now, with their shapes. */
  function litLines() {
    const out = [];
    for (const l of S.links || []) {
      if (l.kind === 'part' || typeof l.source !== 'object' || !linkDrawn(l)) continue;
      if (S.lit != null ? lid(l.source) === S.lit || lid(l.target) === S.lit : inHotSection(l)) out.push(l);
    }
    return out;
  }
  /** The nearest line to a point on screen that's drawn, within `px` of it: the lit ones first. */
  function lineAt(cx, cy, px = LINE_PX) {
    if (!fg || S.dragging) return null;
    const r = graphEl.getBoundingClientRect(), p = fg.screen2GraphCoords(cx - r.left, cy - r.top), k = S.k || 1;
    const nearest = (list) => {
      let best = null, bd = (px / k) ** 2;
      for (const l of list) { const g = linkGeom(l); if (!g) continue; const d = segDist2(g.pts, p.x, p.y); if (d < bd) { bd = d; best = l; } }
      return best;
    };
    const lit = holding() ? nearest(litLines()) : null;
    if (lit) return lit;
    { const l = S.hoverLink && linkOnMap(S.hoverLink) ? nearest([S.hoverLink]) : null; if (l) return l; }
    const all = (S.links || []).filter((l) => l.kind !== 'part' && typeof l.source === 'object' && linkDrawn(l));
    return (activeId() && nearest(all.filter(touchesActive))) || (all.length < 1500 ? nearest(all) : null);
  }
  function setHoverLink(l) {
    if (l === S.hoverLink) return;
    S.hoverLink = l; S.hoverLinkT = performance.now(); clearTimeout(hold.tag);
    if (l) hold.tag = setTimeout(() => kick(250), 240);
    // what it is, shown beside where you met it (drawLinkTag), so it stays still while you read it
    if (l && pointerAt) { const r = graphEl.getBoundingClientRect(); S.hoverLinkAt = fg.screen2GraphCoords(pointerAt[0] - r.left, pointerAt[1] - r.top); }
    graphEl.style.cursor = l || S.hover || S.hoverRegion != null ? 'pointer' : '';
    kick(150);
  }
  /** Is the pointer still on the lit dot or name? */
  function nearLit() {
    if (!pointerAt) return false;
    if (S.lit != null && S.hover === S.lit) return true;
    if (S.litRegion != null && S.hoverRegion === S.litRegion) return true;
    if (S.lit != null) {
      const n = S.nodes.get(S.lit), r = graphEl.getBoundingClientRect(), p = n && Number.isFinite(n.x) ? fg.graph2ScreenCoords(n.x, n.y) : null;
      if (!p) return false;
      // the hit test can drop for a frame with the pointer still (the dots' float, a card opening): the dot plus a little
      if (Math.hypot(pointerAt[0] - r.left - p.x, pointerAt[1] - r.top - p.y) <= drawnRadius(n, S.k || 1) * (S.k || 1) + 8) return true;
    }
    return false;
  }
  function lineAtLit(px) {
    const r = graphEl.getBoundingClientRect(), p = fg.screen2GraphCoords(pointerAt[0] - r.left, pointerAt[1] - r.top), d = (px / (S.k || 1)) ** 2;
    return litLines().find((l) => { const g = linkGeom(l); return g && segDist2(g.pts, p.x, p.y) < d; });
  }
  /** Asked when the pointer moves and when the hit test drops the dot (it can catch up after the last move). */
  function releaseLit() {
    if (!holding() || !fg) return;
    const now = performance.now();
    clearTimeout(hold.timer);
    if (nearLit()) { hold.seen = now; hold.on = true; if (hold.fade) { hold.fade = 0; kick(260); } return; }
    if (hold.on) { hold.seen = now; hold.on = false; }  // it was on it until now, moving or not
    if (!earned()) { dropLit(); return; }
    if (!hold.fade) { hold.fade = now; kick(FADE_MS + 300); }
    const left = hold.fade + FADE_MS - now;
    if (left <= 0) dropLit(); else hold.timer = setTimeout(releaseLit, left + 10);
  }
  graphEl.addEventListener('pointermove', (e) => {
    if (e.pointerType === 'touch') return;
    pointerAt = [e.clientX, e.clientY]; S.overMap = true;
    hoverNow();
    if (holding()) releaseLit();
    else if (S.hover && S.nodes.has(S.hover)) litHover(S.nodes.get(S.hover));
    const name = !S.hover && textNodeAt(e.clientX, e.clientY);
    if (name) { graphEl.style.cursor = 'pointer'; setHoverLink(null); return; }  // a click opens it
    if (!S.hover && S.hoverRegion == null && graphEl.style.cursor === 'pointer') graphEl.style.cursor = '';
    if (!S.hover && !S.dragging && !labelHit(e)) setHoverLink(lineAt(e.clientX, e.clientY)); else if (S.hover) setHoverLink(null);
  });
  graphEl.addEventListener('pointerleave', () => { pointerAt = null; S.overMap = false; S.focusCache = null; setHoverLink(null); releaseLit(); });
  { const b = document.getElementById('btn-cleanup'); if (b) b.addEventListener('click', () => cleanUp()); }
  /** Dragging a dot moves that dot and nothing else: its lines stretch to follow it, but no other paper is
   *  carried along (its attached highlights, drawn on its ring, go with it). */
  let dragLast = null;
  function dragNeighbours(n) {
    const x = Number.isFinite(n.fx) ? n.fx : n.x, y = Number.isFinite(n.fy) ? n.fy : n.y;
    if (!dragLast || dragLast.id !== n.id) { dragLast = { id: n.id, x, y }; return; }
    const dx = x - dragLast.x, dy = y - dragLast.y;
    dragLast.x = x; dragLast.y = y;
    if (!dx && !dy) return;
    for (const m of S.nodes.values()) {  // only the dot's own highlights (fragments) come with it
      if (m.type !== 'fragment' || m.parent !== n.id || !Number.isFinite(m.x)) continue;
      m.x += dx; m.y += dy;
    }
  }
  /** Put a dot you placed back where you left it (on load, and when it reappears). */
  function restoreNodePin(n) {
    const p = pins[n.id];
    if (!p || !Number.isFinite(p[0]) || !Number.isFinite(p[1])) return;
    // its home is set from its region's middle when the regions are laid out (regionForce)
    n.__pinRel = [p[0], p[1]]; n.__userPin = true; n.vx = 0; n.vy = 0;
    const rf = fg && fg.d3Force('regions'), a = rf && rf.regionAnchorOf ? rf.regionAnchorOf(n) : null;
    if (a) { n.__home = [a.x + p[0], a.y + p[1]]; n.x = n.__home[0]; n.y = n.__home[1]; }
  }

  // ---------- zoom limit: you can zoom in until there would be nothing left on screen ----------
  let zoomGood = null, zoomFixing = false, userZoomAt = 0;
  // only your own zooming is limited (wheel, trackpad or touch pinch), never Fit or focusing, which animate
  // through empty views on their way to the dots
  graphEl.addEventListener('wheel', () => { userZoomAt = performance.now(); }, { passive: true, capture: true });
  // the search as it was when you pressed on the map: a click in free space clears that one (onBackgroundClick)
  graphEl.addEventListener('pointerdown', () => { S.searchAtPress = S.search; }, { passive: true, capture: true });
  graphEl.addEventListener('touchmove', (e) => { if (e.touches && e.touches.length > 1) userZoomAt = performance.now(); }, { passive: true, capture: true });
  /** Any dot (shown, not filtered away) inside the view? */
  function dotInView() {
    const w = graphW(), h = graphH();
    for (const n of S.nodes.values()) {
      if (!Number.isFinite(n.x) || nodeHidden(n.id) || n.type === 'fragment') continue;
      const p = fg.graph2ScreenCoords(n.x, n.y);
      if (p.x >= 0 && p.y >= 0 && p.x <= w && p.y <= h) return true;
    }
    return false;
  }
  function zoomGuard(t) {
    if (zoomFixing || !fg || !t || !Number.isFinite(t.k)) return;
    if (!S.nodes.size) {  // an empty map: an ordinary limit
      if (t.k > 10) { zoomFixing = true; fg.zoom(10); zoomFixing = false; }
      return;
    }
    if (dotInView()) { const c = fg.centerAt(); zoomGood = { k: t.k, x: c.x, y: c.y }; return; }
    if (performance.now() - userZoomAt > 300) return;  // the app's own animation, not you
    // nothing on screen: a zoom-in goes back to the last view that had something in it; zooming out and
    // panning are never stopped
    if (zoomGood && t.k > zoomGood.k * 1.0001) {
      zoomFixing = true;
      fg.centerAt(zoomGood.x, zoomGood.y); fg.zoom(zoomGood.k);
      zoomFixing = false;
    }
  }

  /** Where a dot is, or where it's gliding to: views are framed around where the dots come to rest. */
  const restingAt = (n) => (motion.tween && motion.tween.to.get(n)) || [n.x, n.y];
  /** Every dot (shown, of the focused region if one is) inside the view? */
  function allInView() {
    if (!fg) return true;
    const w = graphW(), h = graphH();
    for (const n of S.nodes.values()) {
      if (!Number.isFinite(n.x) || nodeHidden(n.id) || n.type === 'fragment') continue;
      if (!inFocus(n)) continue;
      const [gx, gy] = restingAt(n), p = fg.graph2ScreenCoords(gx, gy);
      if (p.x < 0 || p.y < 0 || p.x > w || p.y > h) return false;
    }
    return true;
  }

  // ---------- a smooth "fit": the same feel zooming in from far out as zooming out ----------
  // The library animated zoom and pan separately and changed the zoom at a constant rate, so from far out
  // nearly all the visible change happened in the first frames. Here the zoom changes evenly by ratio
  // (log scale), eases in and out, and the centre moves so the spot it ends on slides in a straight line on
  // screen, in step with the zoom.
  let fitAnim = null;
  function stopFit() { if (fitAnim) { cancelAnimationFrame(fitAnim.raf); fitAnim = null; } }
  /** Each section's name, for framing the map: where its papers end up and the name's size on screen. */
  function sectionNames(posOf, filter = null) {
    const rf = fg.d3Force('regions'), out = [];
    for (const [cid, mem] of cloudMembers()) {
      const info = (S.clusters || []).find((x) => x.id === cid);
      if (!info || !info.label || mem.length < 2 || (filter && !mem.every(filter))) continue;
      const b = sectionSpan(mem, rf && rf.regionAt ? rf.regionAt(cid) : null, posOf), t = titleText(info.label, mem.length);
      // framing one region with subsections: its name stands higher, over its subsections' names (drawRegionLabels)
      const lift = filter && (S.subsections || []).some((x) => x.region === cid) ? (k) => subTopLift(cid, k) + 12 : null;
      out.push({ x: b.x, top: b.top, w: t.w, h: t.h, lift });
    }
    return out;
  }
  function smoothFit(ms = 600, pad = 70, filter = null, posOf = null) {
    if (!fg) return;
    const W = graphW(), H = graphH();
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const n of S.nodes.values()) {
      const p = posOf ? posOf(n) : restingAt(n);  // where the dots are going, not where they are
      if (!p || !Number.isFinite(p[0]) || !Number.isFinite(p[1]) || nodeHidden(n.id)) continue;
      if (filter && !filter(n)) continue;
      x0 = Math.min(x0, p[0]); y0 = Math.min(y0, p[1]); x1 = Math.max(x1, p[0]); y1 = Math.max(y1, p[1]);
    }
    if (!Number.isFinite(x0) || !W || !H) return;
    const names = sectionNames(posOf || restingAt, filter);
    const span = (k) => {  // the dots, and the sections' names at that zoom
      let a = x0, b = y0, c = x1, d = y1;
      for (const s of names) {
        const f = titleScale(k);
        a = Math.min(a, s.x - (s.w * f / 2 - pad + 14) / k); c = Math.max(c, s.x + (s.w * f / 2 - pad + 14) / k);
        b = Math.min(b, s.top - ((TITLE_GAP + s.h) * f + (s.lift ? s.lift(k) : 0) - pad + 14) / k);
      }
      return [a, b, c, d + 24 / k];  // and the legend's row along the bottom
    };
    // no smaller than 0.12, unless the map is too large to be seen whole at that: thousands of papers in no region
    const whole = Math.min((W - 2 * pad) / Math.max(x1 - x0, 1e-6), (H - 2 * pad) / Math.max(y1 - y0, 1e-6));
    const least = Math.max(0.01, Math.min(0.12, whole * 0.9));
    fg.minZoom(Math.min(fg.minZoom(), least));
    let kEnd = Math.max(least, Math.min(8, (W - 2 * pad) / Math.max(x1 - x0, 1e-6), (H - 2 * pad) / Math.max(y1 - y0, 1e-6)));  // one dot: a sensible zoom
    let box = span(kEnd);
    for (let i = 0; i < 12; i++) {
      box = span(kEnd);
      const k = Math.max(least, Math.min(kEnd, (W - 2 * pad) / Math.max(box[2] - box[0], 1e-6), (H - 2 * pad) / Math.max(box[3] - box[1], 1e-6)));
      if (kEnd - k < 1e-3) break;
      kEnd = k;
    }
    const cEnd = { x: (box[0] + box[2]) / 2, y: (box[1] + box[3]) / 2 };
    const kStart = fg.zoom(), cStart = fg.centerAt();
    stopFit();
    if (!ms || !Number.isFinite(kStart) || !cStart || !Number.isFinite(cStart.x)) { fg.zoom(kEnd); fg.centerAt(cEnd.x, cEnd.y); kick(300); return; }
    const l0 = Math.log(kStart), l1 = Math.log(kEnd);
    const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
    const t0 = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - t0) / ms), e = ease(t);
      const k = Math.exp(l0 + (l1 - l0) * e);
      // centre: the end spot moves in a straight line on screen (constant in 1/k), plain blend if no zoom change
      const u = Math.abs(1 / kStart - 1 / kEnd) > 1e-9 ? (1 / kStart - 1 / k) / (1 / kStart - 1 / kEnd) : e;
      fg.zoom(k);
      fg.centerAt(cStart.x + (cEnd.x - cStart.x) * u, cStart.y + (cEnd.y - cStart.y) * u);
      kick(60);
      if (t < 1) fitAnim.raf = requestAnimationFrame(step); else fitAnim = null;
    };
    fitAnim = { raf: requestAnimationFrame(step) };
  }
  // your own zooming or dragging takes over from an animation in progress
  for (const ev of ['wheel', 'pointerdown']) graphEl.addEventListener(ev, stopFit, { passive: true, capture: true });

  /** Fit the map to the window again: the focused region, or everything. */
  function refitView() {
    if (!fg || !S.nodes.size) return;
    const pad = window.innerWidth < 700 ? 40 : 80;
    if (S.focusCluster != null) smoothFit(T(500), pad, inFocus);
    else smoothFit(T(500), pad);
    kick(600);
  }

  /** The note panel or chat is open: the graph still pans, zooms and drags, but doesn't move on its own. */
  function calmView() { return !$('#panel').hidden || !$('#chat').hidden; }
  // when you last panned, zoomed or dragged the graph: an automatic re-centre never undoes that
  let userMovedAt = 0;
  for (const ev of ['pointerdown', 'wheel']) graphEl.addEventListener(ev, () => { userMovedAt = performance.now(); }, { passive: true });

  function centerOn(id, zoomIn) {
    if (!fg) return;
    const n = S.nodes.get(hostOf(id));
    if (!n || n.x === undefined) return;
    const k = Math.max(fg.zoom(), zoomIn ? 1.6 : 0);
    const panelW = $('#panel').hidden ? 0 : $('#panel').offsetWidth;
    const chatW = $('#chat').hidden ? 0 : $('#chat').offsetWidth;
    const off = (panelW + chatW) / 2 / k;
    if (zoomIn && fg.zoom() < k) fg.zoom(k, T(500));
    fg.centerAt(n.x + off, n.y, T(600));
  }

  /** Background-index fragment quotes so search can match them. */
  let crawling = false;
  async function crawlFragments() {
    if (crawling) return;
    crawling = true;
    try {
      const parents = new Set();
      for (const n of S.nodes.values()) {
        if (n.type === 'fragment' && n.parent && !S.quoteIdx.has(n.id) && !S.crawled.has(n.parent) && S.nodes.has(n.parent)) parents.add(n.parent);
      }
      const list = Array.from(parents);
      const worker = async () => {
        while (list.length) {
          const pid = list.shift();
          S.crawled.add(pid);
          try { indexNote(await api('GET', `/api/notes/${encodeURIComponent(pid)}`)); } catch { /* ignore */ }
        }
      };
      await Promise.all([worker(), worker(), worker()]);
      if (S.search) updateSearch(false);
    } finally { crawling = false; }
  }
  function indexNote(note) {
    if (!note) return;
    S.noteMeta.set(note.id, { has_pdf: !!note.has_pdf, type: note.type, title: note.title });
    if (note.type === 'fragment' && note.quote !== undefined) S.quoteIdx.set(note.id, note.quote || '');
    for (const f of note.fragments || []) S.quoteIdx.set(f.id, f.quote || '');
  }

  // ======================================================================
  // Search
  // ======================================================================
  function nodeMatches(n, q) {
    if ((n.title || '').toLowerCase().includes(q)) return 1;
    if ((n.tags || []).some((t) => String(t).toLowerCase().includes(q))) return 2;
    if (n.type === 'fragment' && (S.quoteIdx.get(n.id) || '').toLowerCase().includes(q)) return 3;
    if ((n.authors || []).some((a) => String(a).toLowerCase().includes(q))) return 4;
    return 0;
  }
  /** What an empty list is called: `none`, or that the library has not come in yet (a large one takes a while). */
  const nothing = (none) => (S.loaded ? none : S.unloaded ? 'Your library is not loaded.' : 'Your library is still loading. Try again in a moment.');
  /** The notes with these words in what is written in them (the text of a note, a summary, an abstract, Saved because), which the
   *  map doesn't have: the server's search has. They come a moment after those that match by name, and follow them. */
  let words = { q: '', ids: new Set() }, wordsT = 0, wordsAsked = '', wordsFailed = '';
  function findWords(q, wait = 150) {
    clearTimeout(wordsT);
    wordsAsked = q; wordsFailed = '';
    if (!q) return Promise.resolve();
    return new Promise((done) => {
      wordsT = setTimeout(async () => {
        try {
          const hits = await api('GET', `/api/search?q=${encodeURIComponent(q)}&limit=20000&fragments=true`);
          if (q === wordsAsked) {
            words = { q, ids: new Set(hits.map((n) => n.id)) };
            updateSearch(false, true);
            window.dispatchEvent(new Event('rb:searched'));
          }
        } catch {  // what matches by name is shown
          if (q === wordsAsked) { wordsFailed = q; window.dispatchEvent(new Event('rb:searched')); }
        }
        done();
      }, wait);
    });
  }
  /** What to say when nothing is shown for what you typed: the words in your notes may not have been looked through yet, or not at all. */
  const nothingFound = (more = '') => {
    const q = S.search.trim().toLowerCase();
    return nothing(words.q === q ? `Nothing matches that search${more}.` : wordsFailed === q ? 'No title matches. What is written in your notes could not be searched just now.' : 'Still searching…');
  };
  function updateSearch(fromInput = true, found = false) {
    const q = S.search.trim().toLowerCase();
    if (!found) findWords(q);
    S.matches = new Set();
    S.ranked = [];
    if (q) {
      const ranked = [];
      for (const n of [...S.nodes.values(), ...(S.folded ? S.folded.values() : [])]) {
        const m = nodeMatches(n, q) || (words.q === q && words.ids.has(n.id) ? 5 : 0);
        if (m) ranked.push({ n, m, pre: (n.title || '').toLowerCase().startsWith(q) ? 0 : 1, frag: n.type === 'fragment' ? 1 : 0 });
      }
      ranked.sort((a, b) => a.pre - b.pre || a.m - b.m || a.frag - b.frag || (a.n.title || '').localeCompare(b.n.title || ''));
      S.ranked = ranked.map((r) => r.n);
      for (const r of ranked) S.matches.add(hostOf(r.n.id));
    }
    $('#search-count').textContent = !q ? '' : S.loaded ? String(S.matches.size) : S.unloaded ? 'not loaded' : 'loading';
    kick(300);
    if (fromInput && fg && q && S.matches.size && S.matches.size <= 3) {
      /* gentle: don't move camera while typing */
    }
  }

  // ======================================================================
  // Threshold / semantic toggle
  // ======================================================================
  function setThreshold(v, persist = true) {
    v = Math.max(0, Math.min(1, Number(v) || 0));
    S.threshold = v;
    $('#sim-threshold').value = String(v);
    $('#sim-threshold-val').textContent = v.toFixed(2);
    if (persist) LS.set('threshold.' + (S.embedder.split(':')[0] || 'x'), v);
    configureLinkForce();
    // only your own change lays the map out again: the app setting it (a new embedder found by the status check
    // every 30 s) leaves every dot where it is
    if (fg && persist) simNudge();
  }
  let nudgeT = null;
  function simNudge() {
    // re-applying the link force is enough; a mild reheat lets the layout respond
    clearTimeout(nudgeT);
    if (S.firstGraph) return;  // starting up: the first map is laid out with these settings anyway
    nudgeT = setTimeout(() => relayout({ alpha: 0.3, ms: 900 }), 350);
  }
  function setShowSim(v) {
    S.showSim = !!v;
    LS.set('showSim', S.showSim);
    $('#sim-toggle').checked = S.showSim;
    $('.threshold').classList.toggle('off', !S.showSim);
    configureLinkForce();
    simNudge();
  }

  // ======================================================================
  // Note panel
  // ======================================================================
  const panel = $('#panel');
  const pbody = $('#panel-body');
  let reopenTab = null;
  let openSeq = 0;

  function setPanelOpen(open) {
    panel.hidden = !open;
    document.body.classList.toggle('panel-open', open);
    if (reopenTab) { reopenTab.remove(); reopenTab = null; }
  }

  // the note being opened (its own fetch can take a moment): a live reload of the note still shown (static/live.js)
  // then doesn't take over (it reopened a paper just joined into another one, and showed "No note with id")
  async function openNote(id, opts) {
    S.opening = id;
    try { return await openNoteNow(id, opts); } finally { if (S.opening === id) S.opening = null; }
  }
  async function openNoteNow(id, { center = false, focusTitle = false } = {}) {
    if (!id) return;
    if (S.onOpenNote) { try { S.onOpenNote(id); } catch (e) { console.warn(e); } } // static/shortcuts.js: back/forward history
    const seq = ++openSeq;
    if (S.cur && S.cur.id !== id) {
      if (!(await leaveNote())) return;  // a failed save: you chose to stay
      const box = typingIn();
      if (box) { box.blur(); if (unsaved() && !(await leaveNote())) return; }  // (half a tag is one as its box is left)
    }
    if (seq !== openSeq) return;
    if (S.selected !== hostOf(id) || (S.cur && S.cur.id !== id)) {
      S.selected = hostOf(id); firePulse(S.selected);
      // count a visit (fire-and-forget); grows the node a little each time you come back to it
      fetch(`/api/notes/${encodeURIComponent(id)}/opened`, { method: 'POST' }).then((r) => r.ok && r.json())
        .then((d) => { const nd = d && S.nodes.get(id); if (nd) { nd.opens = d.opens; kick(200); } }).catch(() => {});
    } else if (S.selected !== hostOf(id)) {
      S.selected = hostOf(id);
    }
    kick(300);
    setPanelOpen(true);
    if (!S.cur || S.cur.id !== id) {
      pbody.replaceChildren(working('Opening'));
      $('#panel-type').textContent = '';
      $('#save-indicator').textContent = '';
    }
    const openedAt = performance.now();
    if (center) setTimeout(() => centerOn(id), 30);
    let note;
    try {
      note = await api('GET', `/api/notes/${encodeURIComponent(id)}`);
    } catch (e) {
      if (seq !== openSeq) return;
      toastErr(e, 'Could not open the note');
      if (S.cur && S.cur.id === id && typingIn()) return;  // open already: what you type in it stays
      pbody.replaceChildren(h('div', { class: 'empty-list', text: e.message }));
      return;
    }
    if (seq !== openSeq) return;
    indexNote(note);
    // the note already open, read again (clicked in a list while it was open): what was changed while it was being
    // read is kept and saved. It was thrown away, so a status chosen in that moment silently went back.
    const fresh = !S.cur || S.cur.id !== id || S.cur._yaml_error;  // (one that can be read again: its kept text comes back)
    if (fresh || !Object.keys(S.patch).length) S.saveErr = null;  // (why the text that is still here was not saved)
    renderPanel(note);
    if (fresh) bringBack(id).catch((e) => console.error(e));
    emit('panel', { id: note.id, type: note.type || 'note' });
    if (center && userMovedAt < openedAt) centerOn(id);  // not if you've moved the graph since
    if (focusTitle) { const t = $('.title-input', pbody); if (t) { t.hidden = false; t.focus(); t.select(); } }
  }

  /** The note as just read, with what you have changed meanwhile, and what that was based on (`revs`, tagsWas): it is
   *  checked against that when it is saved, not against what was read just now. */
  function withMine(note) {
    const was = S.cur && S.cur.id === note.id ? S.cur : null;
    if (!was) { S.patch = {}; return note; }
    for (const k of Object.keys(S.patch)) if (note.revs && k in note.revs) note.revs[k] = (was.revs || {})[k];
    if (S.patch.tags) note.tagsWas = was.tagsWas;
    return Object.assign(note, S.patch);
  }

  /** A save that answers 409 "changed": the words were changed somewhere else since they were opened here (app/versions.py
   *  same). What you typed stays where it is; `put` gets a line that says what is there now, and Save again puts yours in
   *  its place. Returns the answer, or null for any other error (told as usual by whoever asked). */
  function changedElsewhere(e, put, how = 'Save again to put yours in its place, or Cancel to keep that.') {
    if (e.status !== 409 || !e.data || e.data.code !== 'changed') return null;
    const line = changedNow(e.data.now, how);
    put(line);
    for (const x of $$('.changed-now', line.parentElement)) if (x !== line) x.remove();
    return e.data;
  }
  const changedNow = (now, ...what) => h('div', { class: 'dup-box changed-now', role: 'alert' }, 'This was changed somewhere else since you opened it, so nothing was saved over it. It says now:',
    h('blockquote', { text: now || '(nothing)' }), ...what);

  /** The open note is read again and drawn. While you type in it that waits (renderPanel); now: it doesn't, as you asked for
   *  another text in it (theirs, an earlier version). */
  async function reloadCur({ keepScroll = true, now = false } = {}) {
    if (!S.cur) return;
    const id = S.cur.id, seq = openSeq;
    await flushSave();
    if (seq !== openSeq || !S.cur || S.cur.id !== id) return;
    try {
      const note = await api('GET', `/api/notes/${encodeURIComponent(id)}`);
      await window.RB.pressEnd();
      if (seq !== openSeq || !S.cur || S.cur.id !== id) return;
      indexNote(note);
      const top = pbody.scrollTop, mended = S.cur._yaml_error && !note._yaml_error;
      if (!renderPanel(note, now)) return;
      if (keepScroll) pbody.scrollTop = top;
      if (mended) await bringBack(id);
    } catch (e) { toastErr(e); }
  }

  async function closePanel() {
    if (panel.hidden) return;
    const seq = openSeq;
    if (unsaved() && (!(await leaveNote()) || seq !== openSeq || panel.hidden)) return;
    const cur = S.cur;
    setPanelOpen(false);
    S.selected = null; kick(300);
    emit('panel', { id: null });
    if (cur) {
      reopenTab = h('button', { class: 'reopen-tab', title: 'Reopen the note', text: truncate(tt(cur.title) || cur.id, 30), onclick: () => openNote(cur.id) });
      document.body.appendChild(reopenTab);
    }
  }

  // ---------- saving ----------
  function setSaveInd(state, text) {
    const el = $('#save-indicator');
    el.className = 'save-ind ' + (state || '');
    el.textContent = text || '';
    el.title = state === 'err' ? (S.saveErr || '') + '\nClick to retry' : '';
    // the Save button: there while something is unsaved (or failed), with its shortcut
    const b = $('#btn-save');
    if (b) {
      const dirty = unsaved();
      b.hidden = !dirty && state !== 'saving';
      b.disabled = !dirty;
      b.textContent = state !== 'err' ? 'Save' : torn() ? 'Put back' : 'Try again';  // (a longer one has no room on a phone)
      b.title = state === 'err' && torn() ? 'Put this text back in its file, with what you typed' : 'Save now';
    }
    tellWindow();
  }
  $('#save-indicator').addEventListener('click', () => { if (S.saveErr) { S.saveErr = null; doSave(); } });
  $('#btn-save').addEventListener('click', () => (torn() ? putBack() : saveNow()));

  /** Edits not yet safely on disk: waiting for the autosave, on their way, or a save that failed. */
  function unsaved() {
    return !!(S.cur && (S.saveTimer || Object.keys(S.patch || {}).length || S.inflight || S.saveErr));
  }
  /** Save now (the Save button, Mod+S): true once everything is on disk. */
  async function saveNow() {
    if (S.staleAsk && !$('.ns-card')) await S.staleAsk;  // answered, and your text is still being put under Versions: then ask again
    if (!S.cur) return true;
    S.saveErr = null; S.staleLater = 0;
    await flushSave();
    if (S.saving) await S.saving.catch(() => {});
    if (S.staleAsk) await S.staleAsk;  // keep mine or theirs: answered first
    if (unsaved()) return false;
    setSaveInd('', 'Saved');
    return true;
  }
  /** Whether the file of the note open here was wiped or cut short, so that saving it is refused until its text is put back. */
  const torn = () => !!S.cur && S.torn === S.cur.id;
  /** Writes the note as it was last read to its file again, and then what you typed since: true once all of it is on disk. */
  async function putBack() {
    const id = S.cur.id, more = unsaved();
    try { await api('POST', `/api/notes/${encodeURIComponent(id)}/put-back`); }
    catch (e) { toastErr(e, 'Couldn’t put it back'); return false; }
    if (!S.cur || S.cur.id !== id) return true;
    S.torn = null;
    if (S.tornToast) S.tornToast.remove();
    if (!(await saveNow())) return false;
    if (S.cur && S.cur.id === id && S.cur._yaml_error) await reloadCur();  // (and what a closed window kept: bringBack)
    if (!(await saveNow())) return false;
    toast(more ? 'The text is back in its file, with what you typed since.' : 'The text is back in its file.', 'ok');
    loadStatus();
    return true;
  }
  /** research brain's own Mac window asks before it closes while something is unsaved (app/macwindow.py):
   *  it learns that from here, over the page's message channel. */
  let toldUnsaved = null;
  /** A message to research brain's own window (Mac or Windows, through static/live.js); true if one was sent.
   *  Before live.js has loaded, the Mac window's channel directly. */
  function toWindow(msg) {
    try {
      const l = window.__rbLive;
      if (l && l.native(msg)) return true;
      const ch = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.rb;
      if (!ch) return false;
      ch.postMessage(JSON.stringify(msg));
      return true;
    } catch { return false; }  // not that window
  }
  function tellWindow() {
    const now = unsaved();
    if (now === toldUnsaved) return;
    if (toWindow({ unsaved: now })) toldUnsaved = now;
  }
  /** Asked by the app's own window when you close it with unsaved edits: the app's own dialog, then close or stay. */
  async function askBeforeClose() {
    const close = () => { toWindow({ close: true }); };
    if (!unsaved()) { close(); return; }
    const title = (S.cur && S.cur.title) || 'This note';
    const choice = await confirmDialog(`Save “${truncate(title, 50)}” before closing?`,
      S.saveErr ? `The last save didn’t go through. ${S.saveErr.replace(/[^.!?]$/, '$&.')} Your changes are still here.` : 'Some of your changes haven’t been saved yet.',
      torn() ? 'Put it back and close' : 'Save and close', 'Close without saving', { danger: 'alt' });
    if (choice === 'alt') { dropText(); close(); return; }
    if (choice !== true) return;  // keep editing
    if (await (torn() ? putBack() : saveNow())) close();
    else toast('Still not saved, so research brain stayed open. Try again, or copy your text somewhere safe.', 'error', { ms: 10000 });
  }

  /** The words of this note that are not on disk yet, kept in this browser (Drafts) with what they were based on. */
  function keepText() {
    const c = S.cur, mine = { ...(S.inflight || {}), ...S.patch };
    const patch = Object.fromEntries(Object.entries(mine).filter(([k]) => k === 'tags' || (c.revs && k in c.revs)));
    Drafts.set('note.' + c.id, Object.keys(patch).length ? { title: c.title, type: c.type, quote: c.quote, patch, revs: c.revs, tagsWas: c.tagsWas } : null);
  }
  /** What was typed in this note and is not on disk is given up, or has gone somewhere else. */
  function dropText() {
    clearTimeout(S.saveTimer); S.saveTimer = null; S.patch = {}; S.saveErr = null;
    unsay(NOTE_UNSAVED);
    if (S.cur) Drafts.set('note.' + S.cur.id, null);
  }
  /** Text of this note that a closed window kept (keepText) and nobody saved: it is there again, and saved. When the note
   *  says something newer, that is what is shown, and you are asked which to keep. One window's after the other's. */
  async function bringBack(id) {
    await Drafts.ready;  // (a note can be open before the library is known)
    const own = Drafts.own('note.' + id), kept = Drafts.get(own);  // now: what you type while the rest is looked for goes there too
    for (const [name, d] of await Drafts.left('note.' + id)) {
      if (name === own && !kept) continue;
      if (!(await bringOne(id, name, name === own ? kept : d))) return;
    }
  }
  /** True when that is settled and the next one can be looked at. */
  async function bringOne(id, name, d) {
    do {
      await boxLeft();  // it goes in the boxes: not while you type in one
      if (!S.cur || S.cur.id !== id) return false;
      await flushSave();  // the one before it, or what you typed meanwhile
    } while (typingIn());
    const note = S.cur;
    if (!note || note.id !== id || note._yaml_error || unsaved()) return false;
    const plain = (v) => (Array.isArray(v) ? v.join('; ') : String(v ?? '')).trim(), was = d.revs || {};
    const patch = Object.fromEntries(Object.entries(d.patch).filter(([k, v]) => plain(v) !== plain(note[k])));
    const newer = Object.keys(patch).filter((k) => k in was && note.revs[k] !== was[k]);
    const pick = newer.length ? await window.__rbSafety.staleChoice(note, { fields: newer, theirs: note }, patch) : 'mine';
    if (!S.cur || S.cur.id !== id) return false;  // you went on to another note: it is asked again with this one
    if (pick === 'theirs') for (const k of newer) delete patch[k];
    if (Object.keys(patch).length) {
      if (pick === 'mine') S.forceSave = !!newer.length; else S.staleLater = Date.now() + 60000;
      for (const k of Object.keys(patch)) if (k in was) S.cur.revs[k] = was[k];
      if (patch.tags) S.cur.tagsWas = d.tagsWas;
      queueSave(patch);  // (kept as this window's own from here)
      renderPanel(S.cur, true);
      if (!newer.length) toast(`What you typed in “${truncate(tt(note.title) || id, 50)}” had not been saved. It is back.`, 'info', { ms: 12000 });
    }
    if (!Object.keys(patch).length || name !== Drafts.own('note.' + id)) Drafts.drop(name);
    return pick !== null;
  }
  /** All that was typed in a form (static/cards.js, the fragment form) as the text of a note; its quote stands above it. */
  function formText(b) {
    const said = (k) => String(b[k] || '').trim(), card = 'value' in b;
    const what = [said('name'), said('symbol') && (said('name') ? `(${said('symbol')})` : said('symbol'))].filter(Boolean).join(' ');
    const amount = [said('value'), said('plus') && `± ${said('plus')}`, said('unit')].filter(Boolean).join(' ');
    const line = [[what, amount].filter(Boolean).join(' = '), said('where')].filter(Boolean).join(', ');
    return [said('text'), said('latex') && `$$${said('latex').replace(/^\$+|\$+$/g, '')}$$`, card ? line : said('where'), said('page') && `p. ${said('page').replace(/^p\.?\s*/i, '')}`].filter(Boolean).join('\n\n');
  }
  /** Text that was never saved, of something that is gone: it can become a new note, or be given up. The note is private: what
   *  the text was typed in may have been, or become it since, and that can't be asked any more. */
  function offerKept(name, d, where = `“${truncate(tt(d.title), 50)}” is not in the library any more`) {
    if (d.boxes) d = { ...d, quote: d.boxes.quote, text: formText(d.boxes) };  // (a form: Drafts.typing)
    const body = [d.text ?? d.patch.body ?? '', d.loc].filter(Boolean).join('\n\n');  // (loc: where a highlight is)
    toast(`${where}, and text you typed in it had not been saved: “${truncate(String(body || Object.values(d.patch || {})[0] || d.quote || '').trim(), 80)}”. A note made of it is private until you say otherwise.`, 'info', { ms: 30000,
      action: { label: 'Save as a new note', fn: async () => {
        try {
          // (a highlight without its paper is a note, with the words it was on)
          const made = await api('POST', '/api/notes', { ...d.patch, private: true, title: (d.patch && d.patch.title) || d.title, type: !d.type || d.type === 'fragment' ? 'note' : d.type,
            body: d.quote ? `> ${d.quote}\n\n${body}` : body, library: Drafts.lib });
          Drafts.drop(name);
          await refreshGraph();
          openNote(made.id, { center: true });
        } catch (e) { toastErr(e, 'Couldn’t save it as a new note'); }
      } },
      also: { label: 'Discard', fn: () => Drafts.drop(name) } });
  }
  /** What a line of Memory or of a week is called when it was deleted, '' when it is there or that is not known (its box has the
   *  text again then), undefined for a draft of something else. */
  async function lineGone(name) {
    const [, kind, week, id] = name.match(/^(memory|week)\.(?:([^:@]*):)?([^@]*)@/) || [];
    if (!kind) return undefined;
    try {
      const of = await Promise.all((kind === 'week' ? [`/api/weeks/${encodeURIComponent(week)}`] : ['/api/memory/about', '/api/memory']).map((p) => api('GET', p)));
      if (of.some((r) => r.error || [...(r.items || []), ...(r.findings || []), ...(r.entries || []), ...(r.lines || [])].some((x) => x.id === id))) return '';
      return kind === 'week' ? `A line of week ${week}` : 'A line of Memory';
    } catch { return ''; }
  }
  /** As the app opens: the note with text that was never saved is opened (unless a link opens another), any more are named. */
  async function keptTexts(opened) {
    const named = new Set();
    for (const [name, d] of [...await Drafts.left('note.'), ...await Drafts.left('ev.'), ...await Drafts.left('hl.'), ...await Drafts.left('frag.'), ...await Drafts.left('card.'),
      ...await Drafts.left('memory.'), ...await Drafts.left('week.'), ...await Drafts.left('write.'), ...await Drafts.left('recall.')]) {
      const id = name.split(/[.:@]/)[1], pdf = name.startsWith('hl.');  // (typed on a highlight, beside its PDF)
      const line = await lineGone(name);
      if (line) offerKept(name, { ...d, title: line }, `${line} is not there any more`);
      if (line !== undefined) continue;
      if (await api('GET', `/api/notes/${encodeURIComponent(id)}`).then(() => false, (e) => e.status === 404)) { offerKept(name, { ...d, title: d.title || id }); continue; }
      if (/^(write|recall)\./.test(name)) continue;  // back in its box when you come to it
      const form = /^(frag|card)\./.test(name) ? name.split('.')[0] : '';
      if (form) {
        const card = form === 'card' && !name.includes(':new@') ? name.split(/[:@]/)[1] : '';
        if (card && await api('GET', `/api/papers/${encodeURIComponent(id)}/cards`).then((r) => !r.unreadable && !r.cards.some((c) => c.id === card), () => false)) { offerKept(name, d, `A card of “${truncate(tt(d.title), 50)}” is gone`); continue; }
        if (named.has(form + id)) continue;
        named.add(form + id);
        toast(`What you typed in ${form === 'card' ? 'an idea card' : 'a fragment'} of “${truncate(tt(d.title) || id, 50)}” has not been saved. It is there again when you ${card ? 'edit that card' : `choose Add ${form === 'card' ? 'card' : 'fragment'}`}.`, 'info', { ms: 30000, action: { label: 'Open the paper', fn: () => openNote(id, { center: true }) } });
        continue;
      }
      if (named.has(pdf ? name.slice(0, 3) + id : id)) continue;
      if (pdf) {
        named.add('hl.' + id);
        toast(`What you typed on a highlight in “${truncate(tt(d.title) || id, 50)}” has not been saved. It is there again when you open its PDF.`, 'info', { ms: 30000, action: { label: 'Open the PDF', fn: () => window.open(`/viewer/${encodeURIComponent(id)}`, '_blank') } });
        continue;
      }
      named.add(id);
      // (open already, and being typed in: its text is not from a closed window, or came back when it was opened)
      if (S.opening === id || (S.cur && S.cur.id === id)) { opened = true; continue; }
      if (!opened) { opened = true; await openNote(id, { center: true }); }
      else toast(`What you typed in “${truncate(tt(d.title) || id, 50)}” has not been saved. It is there again when you open the note.`, 'info', { ms: 30000, action: { label: 'Open the note', fn: () => openNote(id, { center: true }) } });
    }
  }

  function queueSave(fields) {
    if (!S.cur || S.cur._yaml_error) return;  // (it can't be saved: see renderUnreadable)
    if ('tags' in fields && !S.cur.tagsWas) S.cur.tagsWas = S.cur.tags || [];
    Object.assign(S.patch, fields);
    Object.assign(S.cur, fields);
    keepText();
    // local graph update for title/tags so labels stay in sync immediately
    const n = S.nodes.get(S.cur.id);
    if (n) {
      if ('title' in fields) n.title = fields.title;
      if ('tags' in fields) n.tags = fields.tags;
    }
    if ('title' in fields && reopenTab) reopenTab.textContent = truncate(tt(fields.title), 30);
    setSaveInd('saving', 'Unsaved');
    clearTimeout(S.saveTimer);
    S.saveTimer = setTimeout(doSave, SAVE_DEBOUNCE);
  }

  async function doSave() {
    clearTimeout(S.saveTimer); S.saveTimer = null;
    if (S.saving) { await S.saving.catch(() => {}); }
    if (!S.cur || !Object.keys(S.patch).length) return;
    if (S.staleAsk && !S.forceSave) return;  // the keep-mine-or-theirs question is open: nothing is sent until it's answered
    const id = S.cur.id;
    const patch = S.patch;
    S.patch = {};
    S.inflight = patch;
    setSaveInd('saving', 'Saving');
    const p = (async () => {
      try {
        // base_revs: what this text was based on, so a note changed somewhere else is not overwritten (409, staleSave)
        // library: not into another one, opened at this address meanwhile
        const send = { ...patch, base_revs: S.cur.revs, tags_was: S.cur.tagsWas, library: Drafts.lib };
        if (S.forceSave) { send.force = true; S.forceSave = false; }
        const updated = await api('PUT', `/api/notes/${encodeURIComponent(id)}`, send);
        S.saveErr = null; S.notThere = false;
        S.gone = S.torn = null;
        unsay(NOTE_UNSAVED);
        S.inflight = null;
        if (S.cur && S.cur.id === id) {
          // what this save wrote is what the next one starts from. The rest isn't: another window's change to it isn't shown here yet
          for (const k of Object.keys(patch)) if (updated && updated.revs && k in updated.revs) S.cur.revs[k] = updated.revs[k];
          keepText();
          if (patch.tags) {
            S.cur.tagsWas = S.patch.tags ? patch.tags : null;
            const box = $('.tags-box', pbody);  // with the tags another window gave it
            if (!S.patch.tags && updated && box) { S.cur.tags = updated.tags; box.__set(updated.tags); }
          }
          // keep any newer local edits; take server-derived fields
          for (const k of ['updated', 'has_pdf', 'has_text', 'links', 'title']) if (updated && k in updated && !(k in S.patch)) S.cur[k] = updated[k];
          if (!Object.keys(S.patch).length) setSaveInd('', 'Saved');
          const upd = $('#upd-stamp', pbody); if (upd && updated) upd.textContent = 'updated ' + fmtDate(updated.updated);
        }
        emit('saved', { id, fields: patch });
        scheduleGraphRefresh();
      } catch (e) {
        // restore patch so nothing is lost; retry on next edit or click
        if (S.cur && S.cur.id === id) S.patch = { ...patch, ...S.patch };
        S.saveErr = e.message;
        S.notThere = !e.status || /^research brain has another library open/.test(e.message);  // research brain, or this library in it
        S.torn = e.data && e.data.code === 'torn_note' && !e.data.lost ? id : null;
        if (torn()) S.saveErr = `“${truncate(S.cur.title || id, 50)}” can’t be saved: ${e.data.why}. “Put this text back” writes the note to its file again, with what you typed; what the file holds now is kept in the library’s .trash folder.`;
        setSaveInd('err', 'Not saved');
        if (e.status === 409 && e.data && e.data.code === 'stale_note' && window.__rbSafety) { staleSave(id, e.data); throw e; }
        if (e.status === 404 && S.cur && S.cur.id === id) {
          S.gone = id;
          if (S.goneToast) S.goneToast.remove();  // one, however often it is tried
          S.goneToast = toast(`Save failed. “${truncate(S.cur.title || id, 50)}” is not in the library any more: its file was moved or deleted. What you wrote is still here.`, 'error',
            { ms: 20000, action: { label: 'Save as a new note', fn: () => { if (S.cur && S.cur.id === id) saveAsNew(); } } });
          throw e;
        }
        if (torn()) {
          if (S.tornToast) S.tornToast.remove();
          S.tornToast = toast(S.saveErr, 'error', { ms: 20000, action: { label: 'Put this text back', fn: () => { if (torn()) putBack(); } } });
          throw e;
        }
        toastErr(e, NOTE_UNSAVED);
        throw e;
      }
    })();
    S.saving = p;
    try { await p; } catch { /* reported */ } finally { if (S.saving === p) { S.saving = null; S.inflight = null; } }
  }
  /** A save refused because the note changed somewhere else since it was opened (app/versions.py). Your text
   *  stays in S.patch; static/notesafe.js asks which to keep. Mine: saved again with force (theirs is kept as a
   *  version). Theirs: mine is kept as a version, then the note is read again. Later: still unsaved, still here. */
  function staleSave(id, info) {
    if (S.staleAsk || Date.now() < (S.staleLater || 0)) return;  // "Decide later": not asked again by the autosave for a while
    S.staleAsk = (async () => {
      const pick = await window.__rbSafety.staleChoice(S.cur, info, { ...S.patch });
      if (!S.cur || S.cur.id !== id) return;
      if (pick === 'mine') {
        S.staleAsk = null;
        S.forceSave = true;
        if (await saveNow()) toast('Saved your version. The other one is under Versions.', 'ok');
      } else if (pick === 'theirs') {
        for (const k of info.fields) delete S.patch[k];
        S.saveErr = null; clearTimeout(S.saveTimer); S.saveTimer = null;
        keepText();
        S.staleAsk = null;
        await reloadCur({ now: true });
        if (!unsaved()) setSaveInd('', 'Saved');
        toast('Took the saved one. Your text is under Versions.', 'ok');
      } else S.staleLater = Date.now() + 60000;  // Save (or leaving the note) asks again at once
    })().catch((e) => console.error(e)).finally(() => { S.staleAsk = null; });
  }
  /** The note open here has no file any more (moved or deleted somewhere else): what is in the panel, with what
   *  you typed, becomes a new note. True once it is on disk. */
  const NOTE_FIELDS = ['type', 'title', 'body', 'summary', 'abstract', 'answer', 'quote', 'parent', 'locator', 'page', 'authors', 'year', 'venue', 'url',
    'tags', 'status', 'saved_because', 'private', 'question_status'];
  const asNew = (cur, keys = NOTE_FIELDS) => Object.fromEntries(keys.filter((k) => cur[k] != null && cur[k] !== '').map((k) => [k, cur[k]]));
  async function saveAsNew(open = true) {
    let made;
    try { made = await api('POST', '/api/notes', { ...asNew(S.cur), library: Drafts.lib }); } catch (e) { toastErr(e, 'Couldn’t save it as a new note'); return false; }
    await savedAsNew(made.id, open);
    return true;
  }
  async function savedAsNew(id, open = true) {
    dropText(); S.gone = null; S.cur = null;
    await refreshGraph();
    if (open) await openNote(id, { center: true });
    toast('Saved as a new note.', 'ok', open ? {} : { action: { label: 'Open', fn: () => openNote(id, { center: true }) } });
  }
  async function flushSave() {
    if (S.saveTimer || Object.keys(S.patch).length) await doSave();
    else if (S.saving) await S.saving.catch(() => {});
  }
  /** Before leaving a note: save it, and if that fails, ask rather than lose the edits. True: go on. One question at a
   *  time, however often it is asked: when the note was changed somewhere else, which text to keep is the question. */
  let leaving = null;
  function leaveNote() {
    leaving = leaving || leaveNow().finally(() => { leaving = null; });
    return leaving;
  }
  async function leaveNow() {
    S.staleLater = 0;
    await flushSave();
    if (S.staleAsk) await S.staleAsk;
    while (unsaved()) {
      if (S.staleLater) {  // "Decide later": then it stays where you can see it
        toast(`“${truncate((S.cur && S.cur.title) || 'This note', 50)}” stays open, as your text in it is not saved yet. Save asks again which one to keep.`, 'info', { ms: 8000 });
        return false;
      }
      const title = (S.cur && S.cur.title) || 'this note';
      const gone = S.cur && S.gone === S.cur.id;
      const choice = await confirmDialog(`“${truncate(title, 50)}” isn’t saved`,
        gone ? 'It is not in the library any more: its file was moved or deleted. What you wrote is still here.'
          : `The save didn’t go through. ${S.saveErr ? S.saveErr.replace(/[^.!?]$/, '$&.') + ' ' : ''}Your changes are still here.`, gone ? 'Save as a new note' : torn() ? 'Put this text back' : 'Try again', 'Discard changes', { danger: 'alt' });
      if (choice === 'alt') { dropText(); setSaveInd('', ''); return true; }
      if (choice !== true) return false;  // stay on it
      if (await (gone ? saveAsNew(false) : torn() ? putBack() : saveNow())) return true;
    }
    return true;
  }
  let graphRefreshT = null;
  function scheduleGraphRefresh() { clearTimeout(graphRefreshT); graphRefreshT = setTimeout(refreshGraph, 1200); }
  // closing the window (or reloading) with edits not yet on disk: send them as the page goes, and ask first.
  // In a browser or a Chrome app window (Windows, Linux) the question is the browser's own "Leave site?" box: a
  // page can't show its own dialog there. research brain's Mac window asks with the app's dialog before it gets
  // this far (askBeforeClose).
  window.addEventListener('beforeunload', (e) => {
    if (!unsaved()) return;
    // what it was based on, as every save says (doSave), and what this window is still sending: a note that was changed
    // somewhere else is not saved over, and this text is kept under Versions
    const cur = S.cur, mine = { ...(S.inflight || {}), ...S.patch };
    if (Object.keys(mine).length) {
      // else_new: with no file of it any more, it becomes a new note
      const keptAs = Drafts.sent('note.' + cur.id);
      const put = (rest) => new Blob([JSON.stringify({ ...mine, base_revs: cur.revs, tags_was: cur.tagsWas, leaving: S.inflight || {}, library: Drafts.lib, kept_as: keptAs, else_new: rest })], { type: 'application/json' });
      let body = put(asNew(cur));
      // a keepalive request outlives the page, and carries at most 64 KB: a longer one goes while the question is open
      if (body.size >= 60000 && S.gone !== cur.id) body = put(asNew(cur, NOTE_FIELDS.filter((k) => !['body', 'summary', 'abstract', 'answer'].includes(k))));
      fetch(`/api/notes/${encodeURIComponent(cur.id)}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body, keepalive: body.size < 60000 })
        .then((r) => (r.ok ? r.json() : null)).then((d) => {
          if (!d || S.cur !== cur) return;  // you stayed: what was written is what the next save starts from
          for (const k of Object.keys(mine)) if (d.revs && k in d.revs) cur.revs[k] = d.revs[k];
          if (d.new_note && Object.keys(S.patch).every((k) => S.patch[k] === mine[k])) savedAsNew(d.new_note);
        }).catch(() => {});
    }
    e.preventDefault();
    e.returnValue = '';
  });

  // ---------- render ----------
  function autosize(ta) { ta.style.height = 'auto'; ta.style.height = ta.scrollHeight + 2 + 'px'; }
  // a narrower or wider panel (resizer, window, phone rotation) re-wraps the title: measure it again
  if (window.ResizeObserver) {
    let lastW = 0;
    new ResizeObserver(() => { const w = pbody.clientWidth; if (w && w !== lastW) { lastW = w; $$('textarea.title-input', pbody).forEach(autosize); } }).observe(pbody);
  }

  /** The box of the open note you are typing in (or a button of the form it is in), null when there is none. The note is not
   *  drawn again under it (renderPanel): a box put in its place is not the one you are in, whatever is copied over to it.
   *  waiting: you have not left it for good either while a dialog is open over it, or you go on with Tab from button to button. */
  function typingIn(waiting = false) {
    const el = document.activeElement, there = (x) => x.getClientRects().length > 0;
    if (waiting && $$('[aria-modal="true"]').some(there)) return el;
    if (!el || !pbody.contains(el) || !there(el)) return null;
    return el.matches('textarea, input:not([type=button], [type=checkbox], [type=radio], [type=file])') || el.closest('form') || (waiting && el.matches(':focus-visible')) ? el : null;
  }
  /** Once you have left it. (Looked at now and then: not every browser says so when a box goes away with its part of the panel.) */
  async function boxLeft() { while (typingIn(true)) await new Promise((r) => setTimeout(r, 150)); }
  let late = false, lateWait = null;
  function drawOnceLeft() {
    late = true;
    lateWait = lateWait || boxLeft().then(() => { lateWait = null; if (late) return reloadCur(); });
  }
  /** Draws the open note, as it was just read (`note`) or as it is here. While you type in it that waits until you have left
   *  the box, and false is returned. Until then all of it stays as it was read before, with what it was based on (S.cur.revs),
   *  so that saving over what another window wrote is still asked about. */
  function renderPanel(note = S.cur, now = false) {
    if (!note) return false;
    const box = S.cur && S.cur.id === note.id ? typingIn() : null;
    if (box && !now) {
      if (note !== S.cur && !note._yaml_error) { S.cur.links = note.links; rerenderLists(); }  // (a link just made shows)
      drawOnceLeft();
      return false;
    }
    const label = box && box.getAttribute('aria-label');
    if (box) box.blur();  // what is done as it is left goes with the text it was based on
    late = false;
    if (note !== S.cur) S.cur = withMine(note);
    const n = S.cur;
    const typeEl = $('#panel-type');
    const custom = (S.renderers || {})[n.type]; // other types (static/questions.js: "question") render themselves
    typeEl.replaceChildren(h('span', { class: 'tdot ' + (n.type || 'note') }), custom ? custom.label : n.type === 'paper' ? 'Paper' : n.type === 'fragment' ? 'Fragment' : 'Note',
      ...(n.type === 'paper' && n.source === 'linked' && !n.has_pdf ? [h('span', { class: 'kind-link', title: 'Linked article: the link, full text and metadata are saved, not the PDF file', html: LINK_SVG })] : []));
    setSaveInd('', '');
    if (n._yaml_error) { pbody.replaceChildren(...renderUnreadable(n)); pbody.scrollTop = 0; return true; }
    const kids = custom ? custom.render(n) : n.type === 'fragment' ? renderFragmentView(n) : renderNoteView(n);
    pbody.replaceChildren(...kids);
    pbody.scrollTop = 0;
    $$('textarea.title-input', pbody).forEach(autosize);
    // the display face may still be loading: measure the title again once it has (else a long title is clipped)
    if (document.fonts && document.fonts.status !== 'loaded') document.fonts.ready.then(() => $$('textarea.title-input', pbody).forEach(autosize));
    applyClaude(pbody);
    for (const fn of S.panelHooks || []) { try { fn(n, pbody); } catch (e) { console.error(e); } } // static/topics.js etc.
    const again = label && $(`[aria-label="${CSS.escape(label)}"]`, pbody);
    if (again) again.focus({ preventScroll: true });  // you go on in the text you asked for
    return true;
  }

  /** The same for one whose file was wiped or cut short (app/store.py _torn): the text shown can be put back in it. */
  const tornNote = (why, file, n) => h('div', { class: 'dup-box unreadable', role: 'note' },
    `This note can’t be read: ${why}. ${n._lost ? 'Not everything it said is known here' : 'You see it as it was last read'}. It counts as private, and nothing is saved over it. ${
      n._lost ? 'An earlier text may be under Versions' : '“Put this text back” writes it to the file again; what the file holds now is kept in the library’s .trash folder'}. Or put back an earlier copy of the file, from a backup or your cloud service: `,
    h('span', { class: 'file', text: file }),
    h('div', { class: 'actions' }, n._lost ? null : h('button', { class: 'btn btn-primary put-back', type: 'button', text: 'Put this text back', onclick: async (e) => {
      const b = e.currentTarget;
      b.disabled = true;
      if (!(await putBack())) b.disabled = false;
    } }), h('button', { class: 'btn', type: 'button', text: 'Versions', onclick: () => window.__rbSafety && window.__rbSafety.openVersions(n.id) })));

  /** The line at the top of a note, paper or region whose file has properties that can't be read (app/store.py
   *  _yaml_error, app/topics.py unreadable): saving it would erase them, so it is shown and not edited here. */
  const unreadableNote = (why, file, torn, what = 'note') => torn && what === 'note' ? tornNote(why, file, torn) : torn ? h('div', { class: 'dup-box unreadable', role: 'note' },
    `This ${what} can’t be read: ${why}. Nothing is saved over it. Put back an earlier copy of the file, from a backup or your cloud service, or delete the ${what}: `, h('span', { class: 'file', text: file })) : h('div', { class: 'dup-box unreadable', role: 'note' },
    `Its properties can’t be read (${why}), so it can’t be changed here. To mend it, open its file in a text editor: `, h('span', { class: 'file', text: file }));
  function renderUnreadable(n) {
    const kept = h('div', { class: 'dup-box', role: 'note', hidden: !Object.keys(S.patch).length, text: 'What you typed in it since is not in the file. It is kept in this browser, and comes back once the note can be read again.' });
    Drafts.left('note.' + n.id).then((left) => { if (left.length) kept.hidden = false; }).catch(() => {});
    return [unreadableNote(n._yaml_error, n.file, n._torn && n), kept,
      h('div', { class: 'title-wrap' }, h('div', { class: 'title-view', text: n.title })),
      n.has_pdf ? h('div', { class: 'actions' }, h('a', { class: 'btn', href: `/viewer/${encodeURIComponent(n.id)}`, target: '_blank', rel: 'noopener' }, 'Open in viewer')) : null,
      section('Notes', null, n.body ? mdEl(n.body) : h('div', { class: 'empty-list', text: 'Nothing is written in it.' })),
      (n.fragments || []).length ? renderFragments(n) : null, renderBacklinks(n), renderDanger(n)].filter(Boolean);
  }

  function titleField(n) {
    const ta = h('textarea', { class: 'title-input', rows: 1, spellcheck: true, placeholder: 'Untitled', 'aria-label': 'Title' });
    ta.value = n.title || '';
    ta.addEventListener('input', () => { autosize(ta); queueSave({ title: ta.value }); });
    ta.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); ta.blur(); } });
    ta.addEventListener('blur', () => { if (!ta.value.trim()) { ta.value = n.title || 'Untitled'; queueSave({ title: ta.value }); autosize(ta); } });
    // a title with math in it ($\vec E \times \vec B$) reads typeset; click it to edit the LaTeX
    const view = h('div', { class: 'title-view', role: 'button', tabindex: '0', title: 'Click to edit the title' });
    const hasMath = (t) => window.RBTitle && window.RBTitle.text(t) !== String(t || '');
    const show = () => {
      const on = hasMath(ta.value) && document.activeElement !== ta;
      if (on) view.innerHTML = th(ta.value);
      view.hidden = !on; ta.hidden = on;
      if (!on) autosize(ta);
    };
    const edit = () => { view.hidden = true; ta.hidden = false; autosize(ta); ta.focus(); };
    view.addEventListener('click', edit);
    view.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); edit(); } });
    ta.addEventListener('blur', show);
    ta.addEventListener('focus', () => { view.hidden = true; ta.hidden = false; });
    show();
    return h('div', { class: 'title-wrap' }, ta, view);
  }

  function section(title, count, ...kids) {
    return h('div', { class: 'section', dataset: { sec: title } },
      h('div', { class: 'sec-head' }, h('span', { class: 'sec-title' }, title, count !== undefined && count !== null ? h('span', { class: 'n', text: String(count) }) : null), kids.flat().filter((k) => k && k.__head)),
      kids.flat().filter((k) => !(k && k.__head)));
  }
  const head = (el) => { if (el) el.__head = true; return el; };

  /** relative time like "2 min ago" */
  function ago(iso) {
    const t = new Date(iso).getTime();
    if (!t) return '';
    const s = Math.max(0, (Date.now() - t) / 1000);
    if (s < 45) return 'just now';
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    if (s < 86400) return `${Math.round(s / 3600)} h ago`;
    if (s < 86400 * 7) return `${Math.round(s / 86400)} d ago`;
    return new Date(t).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
  }

  /** The same paper twice (app/duplicates.py: title, authors in any order, year): a preprint and its journal
   *  version, say. Merge folds the other one into this one (its highlights, notes, links and regions come along;
   *  this one's PDF stays, the other's is put aside), or say they're not the same and it isn't asked again. */
  function duplicateSlot(n) {
    const slot = h('div', { class: 'dup-slot' });
    api('GET', `/api/notes/${encodeURIComponent(n.id)}/duplicates`).then((r) => {
      if (!slot.isConnected || !S.cur || S.cur.id !== n.id) return;
      const items = (r && r.items) || [];
      slot.replaceChildren(...items.map((o) => {
        const where = [o.year, o.venue || (o.arxiv ? 'arXiv' : ''), (o.authors || []).length ? fmtAuthors(o.authors, 2) : ''].filter(Boolean).join(' · ');
        const box = h('div', { class: 'dup-box' },
          h('div', { class: 'dup-msg' }, 'Looks like the same paper as ',
            h('button', { class: 'linklike', type: 'button', text: `“${truncate(tt(o.title), 90)}”`, onclick: () => openNote(o.id, { center: true }) }),
            where ? h('span', { class: 'dup-where', text: ` (${where})` }) : null),
          h('div', { class: 'dup-acts' },
            h('button', { class: 'btn btn-sm', type: 'button', text: n.private || o.private ? 'Merge (stays private)' : 'Merge into this one',
              title: (o.has_pdf && n.has_pdf ? 'One paper from the two: this one keeps its PDF, the other PDF is put aside. Highlights, notes, links and regions come along.'
                : 'One paper from the two: highlights, notes, links and regions come along.')
                + (n.private || o.private ? ' One of them is private, so the paper will be private.' : ''),
              onclick: async (e) => {
                e.currentTarget.disabled = true;
                try {
                  await flushSave();
                  const res = await api('POST', `/api/notes/${encodeURIComponent(n.id)}/merge-duplicate`, { from: o.id });
                  const aside = res.merged && res.merged.set_aside;
                  toast(`Merged. “${truncate(tt(o.title), 50)}” is part of this paper now${aside && aside.path ? '; its PDF is in Removed from library' : aside && aside.pdf === 'left' ? '; its PDF stays in your folder' : ''}.`, 'ok', { ms: 6000 });
                  await refreshGraph();
                  await reloadCur();
                } catch (err) { toastErr(err, 'Could not merge them'); e.currentTarget.disabled = false; }
              } }),
            h('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Not the same', onclick: async () => {
              try { await api('POST', `/api/notes/${encodeURIComponent(n.id)}/not-duplicate`, { other: o.id }); box.remove(); }
              catch (err) { toastErr(err, 'Could not save that'); }
            } })));
        return box;
      }));
    }).catch(() => {});
    return slot;
  }

  function renderNoteView(n) {
    const out = [];
    out.push(titleField(n));

    if (n.type === 'paper') {
      const bits = [];
      if (n.authors && n.authors.length) bits.push(h('span', { class: 'authors', title: n.authors.join(', '), text: fmtAuthors(n.authors, 6) }));
      if (n.year) bits.push(h('span', { class: 'tnum', text: String(n.year) }));
      if (n.venue) bits.push(h('span', { class: 'venue', text: n.venue }));
      if (bits.length) out.push(h('div', { class: 'meta' }, bits));
    }
    const ids = [];
    if (n.doi) ids.push(h('span', null, 'DOI ', h('a', { class: 'ident', href: 'https://doi.org/' + n.doi, target: '_blank', rel: 'noopener', text: n.doi })));
    if (n.arxiv) ids.push(h('span', null, 'arXiv ', h('a', { class: 'ident', href: 'https://arxiv.org/abs/' + n.arxiv, target: '_blank', rel: 'noopener', text: n.arxiv })));
    if (n.url && /^https?:/i.test(n.url)) ids.push(h('a', { href: n.url, target: '_blank', rel: 'noopener', title: n.url, text: 'Source page' }));
    if (n.s2_id) ids.push(h('a', { href: 'https://www.semanticscholar.org/paper/' + n.s2_id, target: '_blank', rel: 'noopener', text: 'Semantic Scholar' }));
    if (ids.length) out.push(h('div', { class: 'ids' }, ids));
    if (n.type === 'paper') out.push(duplicateSlot(n));

    const acts = [];
    if (n.has_pdf) {
      acts.push(h('a', { class: 'btn', href: `/viewer/${encodeURIComponent(n.id)}`, target: '_blank', rel: 'noopener', title: 'Read the PDF and select passages to save as fragments' }, 'Open in viewer and highlight'));
      acts.push(h('a', { class: 'btn btn-text', href: `/pdf/${encodeURIComponent(n.id)}`, target: '_blank', rel: 'noopener', title: 'Open the raw PDF in a new tab' }, 'Open PDF'));
      if ((n.fragments || []).some((f) => f.quote)) acts.push(h('a', { class: 'btn btn-text', href: `/pdf/${encodeURIComponent(n.id)}/annotated`, download: '', 'data-act': 'pdf-annotated',
        title: 'Download a copy with your highlights and notes in it as real PDF annotations (Preview, Acrobat, Zotero and browsers show them). Your library copy is unchanged.' }, 'PDF with my highlights'));
      // static/pdfmerge.js: this PDF belongs to a paper you added without one (it then joins that paper)
      if (n.type === 'paper' && window.__rbPdfMerge) acts.push(h('button', { class: 'btn btn-text', 'data-act': 'pdf-of', title: 'This PDF is a paper you already have in your library without its PDF: join them into one paper', onclick: () => window.__rbPdfMerge.pick(n) }, 'This is the PDF of…'));
    } else if (n.type === 'paper' && n.source === 'linked') {
      out.push(h('div', { class: 'linked-line' }, h('span', { class: 'kind-link', html: LINK_SVG }),
        h('span', null, h('b', { text: 'Linked article. ' }), n.has_text ? 'Its link, full text and metadata are saved; citations and the AI features use the text. The PDF file isn’t kept.' : 'Its link and metadata are saved, not the PDF file.')));
      if (httpUrl(n.url)) {
        const a = h('a', { class: 'btn', href: httpUrl(n.url), target: '_blank', rel: 'noopener noreferrer', title: 'Open the article on its site (your browser, your access)' }, 'Open article');
        const badge = h('span', { class: 'access-badge', hidden: true });
        acts.push(a, badge);
        if (n.doi || n.arxiv) showAccess(n, a, badge, false);
      }
      acts.push(h('button', { class: 'btn', title: 'Look for a free legal copy; otherwise save it with the browser extension', onclick: (e) => getPdf(n, e.currentTarget) }, 'Get the PDF'));
      const inp = h('input', { type: 'file', accept: 'application/pdf,.pdf', hidden: true });
      const btn = h('button', { class: 'btn btn-text', title: 'Attach a PDF file you already have', onclick: () => inp.click() }, 'Attach PDF');
      inp.addEventListener('change', () => { const f = inp.files[0]; inp.value = ''; if (f) attachPdf(n.id, f, btn); });
      acts.push(btn, inp);
    } else if (n.type === 'paper') {
      // no PDF here yet: read it online (arXiv's PDF, else the publisher via its DOI), or fetch a free copy
      const view = onlineView(n);
      if (view) {
        const a = h('a', { class: 'btn', href: view.href, target: '_blank', rel: 'noopener noreferrer', 'data-act': 'view-online', title: view.title }, 'View paper');
        const badge = h('span', { class: 'access-badge', hidden: true });
        acts.push(a, badge);
        showAccess(n, a, badge);
      }
      if (n.doi || n.arxiv || n.s2_id) acts.push(h('button', { class: 'btn btn-text', title: 'Look for a free legal copy and attach it, so you can highlight and ask about it here', onclick: (e) => getPdf(n, e.currentTarget) }, 'Get the PDF'));
      if (n.doi || httpUrl(n.url)) acts.push(libraryButton(n));
      const inp = h('input', { type: 'file', accept: 'application/pdf,.pdf', hidden: true });
      const btn = h('button', { class: view ? 'btn btn-text' : 'btn', title: 'Attach a PDF file to this paper', onclick: () => inp.click() }, 'Attach PDF');
      inp.addEventListener('change', () => { const f = inp.files[0]; inp.value = ''; if (f) attachPdf(n.id, f, btn); });
      acts.push(btn, inp);
      if (window.__rbPdfMerge) acts.push(h('button', { class: 'btn btn-text', 'data-act': 'pdf-from-library', title: 'Its PDF is already in your library as a separate paper: give it to this one', onclick: () => window.__rbPdfMerge.pick(n) }, 'Use a PDF already in your library…'));
    }
    if (n.s2_id || n.doi || n.arxiv) {
      const busy = S.ops.has('discover:' + n.id);
      const have = S.discover.has(n.id);
      acts.push(h('button', { class: 'btn' + (busy ? ' busy' : ''), disabled: busy, 'data-act': 'discover',
        title: have ? 'Jump to the related papers below' : 'References, citations and recommendations from Semantic Scholar',
        onclick: (e) => (have ? showDiscover(n.id) : runDiscover(n.id, e.currentTarget)) }, have ? 'Show related papers' : 'Find related papers'));
      if (window.__rbRefExplorer) {
        acts.push(h('button', { class: 'btn btn-text', 'data-act': 'ref-explorer',
          title: 'Explore references, see why this paper cited each one, and trace backward or forward',
          onclick: () => window.__rbRefExplorer.openLineage({ nid: n.id, title: n.title }) }, 'Explore references'));
      }
    }
    if (n.type === 'paper') {
      acts.unshift(h('button', { class: 'btn btn-ask-paper needs-claude', 'data-act': 'ask-paper', title: `Talk with ${ai()} about this paper: it reads the paper, with your summary and notes on it`, onclick: () => chatAboutPaper(n.id) }, 'Ask about this paper'));
    }
    if (n.type === 'paper') {
      const src = { crossref: 'Crossref', datacite: 'DataCite', arxiv: 'arXiv', pubmed: 'PubMed', openlibrary: 'Open Library', osti: 'OSTI', ntrs: 'NASA NTRS', 'translation-server': 'Zotero translation-server', s2: 'Semantic Scholar', page: 'the article page', zotero: 'Zotero' }[n.meta_source] || '';
      const when = n.meta_checked ? ` on ${String(n.meta_checked).slice(0, 10)}` : '';
      acts.push(h('button', { class: 'btn btn-text', 'data-act': 'refresh-metadata',
        title: (src ? `Metadata from ${src}${when}. ` : '') + 'Look the paper up again by its DOI, arXiv id, PMID or ISBN (Crossref, arXiv, PubMed, Open Library…) and update its details. Fields you edited are kept.',
        onclick: (e) => refreshMetadata(n.id, e.currentTarget) }, 'Refresh metadata'));
    }
    if (acts.length) out.push(h('div', { class: 'actions' }, acts));
    if (n.type === 'paper' && n.has_pdf && window.__rbOcr) out.push(window.__rbOcr.slot(n));  // a scan: recognise its text (static/ocr.js)
    if (n.type === 'paper' && n.has_pdf && window.__rbPdfItems) out.push(window.__rbPdfItems.slot(n));  // its tables and equations (static/pdfitems.js)
    out.push(renderLinked(n));

    if (n.type === 'paper') out.push(renderDetailsEditor(n));

    if (n.abstract) {
      const det = h('details', { class: 'disclose abstract section', open: !(n.summary || '').trim() },
        h('summary', null, h('span', { class: 'sec-title', text: 'Abstract' })),
        mdEl(n.abstract, 'md abstract-text'));
      out.push(det);
    }

    if (n.type === 'paper') out.push(renderAiSummary(n));
    out.push(renderSummary(n));
    if (n.type === 'note' && n.has_pdf) out.push(renderScan(n));
    out.push(renderBodyEditor(n, 'Notes', 'Your notes. Markdown, $inline$ and $$display$$ math. Type [[ to link another note.'));
    out.push(section('Tags', null, renderTags(n)));
    out.push(renderFragments(n));
    const disc = h('div', { id: 'discover-slot' });
    out.push(disc);
    fillDiscover(disc, n.id);
    out.push(renderRelated(n));
    out.push(renderBacklinks(n));
    out.push(renderDanger(n));
    return out;
  }

  function renderDetailsEditor(n) {
    const mk = (label, key, val, ph, type = 'text') => {
      const inp = h('input', { type, placeholder: ph || '', 'aria-label': label });
      inp.value = val ?? '';
      inp.addEventListener('input', () => {
        let v = inp.value;
        if (key === 'authors') v = v.split(';').map((s) => s.trim()).filter(Boolean);
        if (key === 'year') { v = v.trim() ? parseInt(v, 10) : null; if (v !== null && !Number.isFinite(v)) return; }
        queueSave({ [key]: v });
      });
      return [h('span', { text: label }), inp];
    };
    return h('details', { class: 'disclose', style: { marginTop: '12px' }, open: S.detailsOpen === n.id, ontoggle: (e) => { S.detailsOpen = e.currentTarget.open ? n.id : null; } },
      h('summary', null, h('span', { class: 'hint', text: 'Edit details' })),
      h('div', { class: 'meta-edit' },
        mk('Authors', 'authors', (n.authors || []).join('; '), 'Separate with semicolons'),
        mk('Year', 'year', n.year ?? '', '2024', 'number'),
        mk('Venue', 'venue', n.venue, 'Journal or conference'),
        mk('URL', 'url', n.url, 'https://')));
  }

  function renderSummary(n) {
    const wrap = h('div', { class: 'section', id: 'summary-sec' });
    const ta = h('textarea', {
      class: 'field', rows: 4, spellcheck: true, 'aria-label': 'Your summary',
      placeholder: 'Two or three sentences, in your own words: the problem, the method, the result, and why it matters to you.',
    });
    ta.value = n.summary || '';
    const live = h('div', { class: 'md live' });
    const key = 'critique:' + n.id;
    const btn = h('button', { class: 'btn btn-primary needs-claude', title: `${AI()} compares your summary with the paper`, onclick: () => runCritique(n.id) }, 'Critique my summary');
    const hint = h('span', { class: 'hint' });
    const critBox = h('div');
    const setBtnState = () => {
      const empty = !ta.value.trim();
      btn.dataset.off = empty ? '1' : '0';
      btn.dataset.offWhy = `Write your summary first, then ${ai()} can critique it.`;
      hint.textContent = empty ? 'Write a summary to get a critique.' : '';
      btn.classList.toggle('busy', S.ops.has(key));
      applyClaude(wrap);
      renderCritique(critBox, n, ta.value);
    };
    ta.addEventListener('input', () => { queueSave({ summary: ta.value }); setBtnState(); });
    const box = h('div', { class: 'mine summary-box' }, ta);
    wrap.append(h('div', { class: 'sec-head' }, h('span', { class: 'sec-title', text: 'Your summary' })), box, live, h('div', { class: 'actions' }, btn, hint), critBox);
    latex(ta, live);
    wrap.__refresh = setBtnState;
    setBtnState();
    return wrap;
  }

  // ---------- AI summary of a paper (app/ai_summary.py) ----------
  // A thorough explainer of the paper, written by the active AI with diagrams where it can draw them. Kept in the
  // sidebar once written (fetched when the paper opens), apart from your own summary below it, which stays yours.
  const aiSums = new Map();  // paper id -> {text, at, agent, source} (text '' = none yet)
  function renderAiSummary(n) {
    const wrap = h('details', { class: 'disclose section ai-sum', id: 'ai-sum-sec', 'data-id': n.id });
    const body = h('div', { class: 'ai-sum-slot' });
    wrap.append(h('summary', null, h('span', { class: 'sec-title', text: 'AI summary' })), body);
    wrap.__refresh = () => paintAiSummary(wrap, n);
    wrap.addEventListener('toggle', () => { if (wrap.open) paintAiSummary(wrap, n); });
    paintAiSummary(wrap, n);
    if (!aiSums.has(n.id)) {
      api('GET', `/api/notes/${encodeURIComponent(n.id)}/ai-summary`)
        .then((r) => { aiSums.set(n.id, r || { text: '' }); if (wrap.isConnected) { if (r && r.text) wrap.open = true; paintAiSummary(wrap, n); } })
        .catch(() => {});
    } else if ((aiSums.get(n.id) || {}).text) wrap.open = true;
    return wrap;
  }
  function paintAiSummary(wrap, n) {
    const slot = $('.ai-sum-slot', wrap);
    if (!slot) return;
    const op = S.ops.get('aisum:' + n.id);
    const rec = aiSums.get(n.id);
    const kids = [];
    if (op && op.live) {
      kids.push(h('div', { class: 'machine streaming', 'aria-live': 'polite' },
        h('div', { class: 'machine-head' }, h('span', { text: `${AI()}'s summary, writing…` })),
        h('div', { class: 'md ai-sum-live', html: partialMD(op.live) })));
    } else if (op) {
      kids.push(h('div', { class: 'machine' }, working(`${AI()} is reading the paper`, op.start, { think: true })));
    } else if (rec && rec.text) {
      const note = rec.source === 'abstract' ? 'from the abstract only' : rec.source === 'digest' ? 'from the main parts of a long paper' : '';
      // readable text (math as Unicode; static/copytext.js), or Markdown when Settings › Creations › Copying says LaTeX
      const copy = h('button', { class: 'btn btn-text msg-copy', type: 'button', text: 'Copy', title: 'Copy the summary',
        onclick: () => { (window.RBCopy ? window.RBCopy.copyAnswer(rec.text, md) : navigator.clipboard.writeText(rec.text).then(() => true))
          .then((ok) => toast(ok ? 'Copied' : 'Couldn’t copy', ok ? 'ok' : 'error'), () => toast('Couldn’t copy', 'error')); } });
      const md = mdEl(rec.text, 'md ai-sum-body');
      kids.push(h('div', { class: 'machine' },
        h('div', { class: 'machine-head' },
          h('span', { title: fmtDate(rec.at), text: `${rec.agent || ai()}'s summary, ${ago(rec.at)}` }),
          note ? h('span', { text: note }) : null, copy),
        md));
      drawVisuals(md);
    }
    const busy = !!op;
    const has = !!(rec && rec.text);
    const btn = h('button', { class: 'btn' + (has ? '' : ' btn-primary') + ' needs-claude' + (busy ? ' busy' : ''), type: 'button', disabled: busy,
      title: has ? `Ask ${ai()} to write it again from the paper` : `${AI()} reads the paper and writes a full summary, with diagrams where they help`,
      onclick: () => runAiSummary(n.id, has) }, has ? 'Write again' : 'Write an AI summary');
    const acts = [btn];
    if (has && !busy) acts.push(h('button', { class: 'btn btn-text', type: 'button', text: 'Remove', title: 'Delete this AI summary',
      onclick: async () => {
        try { await api('DELETE', `/api/notes/${encodeURIComponent(n.id)}/ai-summary`); aiSums.set(n.id, { text: '' }); paintAiSummary(wrap, n); }
        catch (e) { toastErr(e, 'Couldn’t remove it'); }
      } }));
    if (!has && !busy) acts.push(h('span', { class: 'hint', text: n.has_text === false && !n.abstract ? 'Attach the PDF first: there is no text to read yet.' : 'It reads the whole paper; long ones take a minute or two.' }));
    slot.replaceChildren(...kids, h('div', { class: 'actions' }, ...acts));
    applyClaude(wrap);
  }
  async function runAiSummary(id, fresh = false) {
    const key = 'aisum:' + id;
    if (S.ops.has(key)) return;
    const sec = () => { const s = $('#ai-sum-sec', pbody); return s && s.dataset.id === id ? s : null; };
    const btn = sec() && $('.needs-claude', sec());
    if (claudeBlocked(btn)) return;
    S.ops.set(key, { start: Date.now() });
    const op = S.ops.get(key);
    const refresh = () => { const s = sec(); if (s) { s.open = true; s.__refresh(); } };
    refresh();
    const live = streamRenderer((text) => { op.live = text; const box = sec() && $('.ai-sum-live', sec()); if (box) box.innerHTML = partialMD(text); });
    const path = `/api/notes/${encodeURIComponent(id)}/ai-summary`;
    try {
      let r;
      try {
        r = await apiStream(`${path}/stream${fresh ? '?refresh=true' : ''}`, undefined, (t) => {
          if (!op.live) { op.live = t; refresh(); }
          live.push(t);
        });
        live.flush();
      } catch (e) {
        live.cancel();
        if (e.claude) throw e;
        console.warn('AI summary streaming failed, retrying without streaming:', e);
        op.live = '';
        refresh();
        r = await api('POST', `${path}${fresh ? '?refresh=true' : ''}`);
        wroteHere(r);
      }
      aiSums.set(id, r);
      if (r.cached) toast("The paper hasn't changed since this summary was written, so it is shown again. Nothing was sent.", 'info',
        { action: { label: 'Write again', fn: () => runAiSummary(id, true) } });
      else if (!sec()) toast('AI summary ready', 'ok', { action: { label: 'Open', fn: () => openNote(id) } });
    } catch (e) {
      toastErr(e, 'AI summary failed');
    } finally {
      S.ops.delete(key);
      refresh();
    }
  }

  function renderCritique(box, n, liveSummary) {
    const op = S.ops.get('critique:' + n.id);
    const kids = [];
    if (op && op.live) {
      kids.push(h('div', { class: 'machine streaming', 'aria-live': 'polite' },
        h('div', { class: 'machine-head' }, h('span', { text: `${AI()}'s critique, writing…` })),
        h('div', { class: 'md crit-live', html: partialMD(op.live) })));
    } else if (op) kids.push(h('div', { class: 'machine' }, working(`${AI()} is reading your summary`, op.start, { think: true })));
    const c = op && op.live ? null : n.critique;
    if (c && c.text) {
      const stale = (liveSummary ?? n.summary ?? '') !== (c.summary_snapshot ?? '');
      kids.push(h('div', { class: 'machine' },
        h('div', { class: 'machine-head' },
          h('span', { title: fmtDate(c.at), text: `${AI()}'s critique, ${ago(c.at)}` }),
          stale ? h('span', { class: 'stale', title: 'Your summary has changed since this critique was written', text: 'Summary changed since' }) : null),
        mdEl(c.text)));
    }
    if (S.critiqueHistory) { try { kids.push(S.critiqueHistory(n, liveSummary ?? n.summary ?? '')); } catch (e) { console.warn(e); } } // static/review.js
    box.replaceChildren(...kids.filter(Boolean));
  }

  async function runCritique(id, fresh = false) {
    const sec = $('#summary-sec', pbody);
    const btn = sec && $('.needs-claude', sec);
    if (claudeBlocked(btn)) return;
    const key = 'critique:' + id;
    if (S.ops.has(key)) return;
    await flushSave();
    if (S.saveErr) { toast("Your summary hasn't saved yet. Fix the save error, then try again.", 'error'); return; }
    const snapshot = S.cur && S.cur.id === id ? S.cur.summary || '' : '';
    S.ops.set(key, { start: Date.now() });
    const refresh = () => { const s = S.cur && S.cur.id === id && $('#summary-sec', pbody); if (s && s.__refresh) s.__refresh(); };
    refresh();
    // stream the critique into the open panel as Claude writes it (falls back to the plain endpoint)
    const op = S.ops.get(key);
    const paintLive = (text) => {
      const box = S.cur && S.cur.id === id && $('#summary-sec', pbody) && $('#summary-sec .crit-live', pbody);
      if (box) box.innerHTML = partialMD(text);
    };
    const live = streamRenderer((text) => { op.live = text; paintLive(text); });
    try {
      let r;
      try {
        r = await apiStream(`/api/notes/${encodeURIComponent(id)}/critique/stream${fresh ? '?refresh=true' : ''}`, undefined, (t) => {
          if (!op.live) { op.live = t; refresh(); } // first words: swap the spinner for the live box
          live.push(t);
        });
        live.flush();
      } catch (e) {
        live.cancel();
        if (e.claude) throw e;
        console.warn('critique streaming failed, retrying without streaming:', e);
        op.live = '';
        refresh();
        r = await api('POST', `/api/notes/${encodeURIComponent(id)}/critique${fresh ? '?refresh=true' : ''}`);
      }
      if (r.cached) {
        // the summary and paper are what the last critique read: it was shown again, nothing was sent
        toast("Your summary hasn't changed since the last critique, so that one is shown. Nothing was sent.", 'info',
          { action: { label: 'Run again', fn: () => runCritique(id, true) } });
        return;
      }
      const crit = { text: r.text, at: r.at, summary_snapshot: r.summary_snapshot ?? snapshot };
      if (S.cur && S.cur.id === id) { S.cur.critique = crit; S.cur.critiques = [...(S.cur.critiques || []), crit]; }
      else toast('Critique ready', 'ok', { action: { label: 'Open', fn: () => openNote(id) } });
    } catch (e) {
      toastErr(e, 'Critique failed');
    } finally {
      S.ops.delete(key);
      refresh();
    }
  }

  function renderBodyEditor(n, title, ph) {
    const mode = S.bodyMode[n.id] || ((n.body || '').trim() ? 'preview' : 'edit');
    const ta = h('textarea', { class: 'field body-field', rows: 10, spellcheck: true, placeholder: ph, 'aria-label': title });
    ta.value = n.body || '';
    const live = h('div', { class: 'md live' });
    const bar = h('div', { class: 'ne-holder' });
    const editWrap = h('div', null, bar, ta, live);
    const prev = h('div', { class: 'preview md', title: 'Double-click to edit' });
    const bEdit = h('button', { type: 'button', text: 'Edit' });
    const bPrev = h('button', { type: 'button', text: 'Preview' });
    const autosizeBody = () => { ta.style.height = 'auto'; ta.style.height = Math.max(220, Math.min(ta.scrollHeight + 2, 900)) + 'px'; };
    const set = (m) => {
      S.bodyMode[n.id] = m;
      bEdit.classList.toggle('on', m === 'edit'); bEdit.setAttribute('aria-pressed', String(m === 'edit'));
      bPrev.classList.toggle('on', m === 'preview'); bPrev.setAttribute('aria-pressed', String(m === 'preview'));
      editWrap.hidden = m !== 'edit';
      prev.hidden = m !== 'preview';
      if (m === 'preview') {
        const html = renderMD(ta.value);
        if (html) prev.innerHTML = html; else prev.replaceChildren(h('div', { class: 'empty', text: 'Nothing written yet. Double-click to start.' }));
        // checkboxes come out disabled: here they tick (the click handler below changes the text)
        for (const cb of prev.querySelectorAll('li > input[type="checkbox"], li > p > input[type="checkbox"]')) { cb.disabled = false; cb.title = 'Tick or untick'; }
      } else autosizeBody();
    };
    bEdit.onclick = () => { set('edit'); ta.focus(); };
    bPrev.onclick = () => set('preview');
    prev.addEventListener('dblclick', (e) => { if (e.target.closest('a,button')) return; set('edit'); ta.focus(); });
    ta.addEventListener('input', () => { autosizeBody(); queueSave({ body: ta.value }); });
    ta.addEventListener('keydown', (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); set('preview'); }
    });
    latex(ta, live, 'markdown', { bar });
    // a checkbox in the reading view ticks the box in the text
    prev.addEventListener('click', (e) => {
      const cb = e.target.closest('input[type="checkbox"]');
      if (!cb || !window.NotesEditor) return;
      e.preventDefault();
      const i = Array.from(prev.querySelectorAll('li > input[type="checkbox"], li > p > input[type="checkbox"]')).indexOf(cb);
      if (i < 0) return;
      const next = window.NotesEditor.toggleTask(ta.value, i);
      if (next === ta.value) return;
      ta.value = next;
      queueSave({ body: next });
      set('preview');
    });
    // what you write in a paper's own panel goes with the paper: said where you write it, when an AI can read it
    const goes = n.type === 'paper' && !n.private ? h('p', { class: 'hint goes-along with-ai', hidden: !S.claudeOK, text: `${AI()} can read your summary and notes here along with the paper. To keep them on this computer, lock the paper or write a separate private note.` }) : null;
    const sec = section(title, null, head(h('div', { class: 'spacer' })), head(h('div', { class: 'seg', role: 'group' }, bEdit, bPrev)), goes, editWrap, prev);
    set(mode);
    setTimeout(() => { if (!editWrap.hidden) autosizeBody(); }, 0);
    return sec;
  }

  /** A note that is a scan (handwritten pages, a whiteboard photo): its pages, kept as they are, and a button
   *  that has the AI write them out as text under your notes (app/server.py: /api/notes/{id}/transcribe). */
  function renderScan(n) {
    const pages = h('div', { class: 'scan-pages' });
    const id = encodeURIComponent(n.id);
    api('GET', `/api/notes/${id}/scan`).then(({ pages: count }) => {
      const k = Math.min(count, 60);
      for (let i = 1; i <= k; i++) {
        pages.appendChild(h('a', { class: 'scan-page', href: `/viewer/${id}#page=${i}`, target: '_blank', rel: 'noopener', title: `Page ${i}: open in the viewer` },
          h('img', { src: `/api/notes/${id}/scan/${i}.png`, alt: `Page ${i}`, loading: 'lazy' })));
      }
      if (count > k) pages.appendChild(h('div', { class: 'hint', text: `${count - k} more pages in the viewer` }));
    }).catch(() => pages.replaceChildren(h('div', { class: 'empty', text: 'The scan couldn’t be shown. Open it in the viewer.' })));
    const btn = h('button', { class: 'btn btn-sm needs-claude', type: 'button', 'data-act': 'transcribe',
      title: `${AI()} reads the pages and writes them out under your notes, as Markdown with nested bullets and LaTeX. The scan stays.` }, 'Write it out as text');
    btn.onclick = async () => {
      const run = (body) => api('POST', `/api/notes/${id}/transcribe`, body);
      btn.classList.add('busy'); btn.disabled = true;
      const old = btn.textContent; btn.textContent = 'Reading your handwriting…';
      try {
        await flushSave();
        try { await run({}); }
        catch (e) {
          if (!/only if you say so/.test(e.message)) throw e;
          const yes = await confirmDialog('Send these pages to ' + ai() + '?',
            `Your notes are private, so they never go to an AI unless you say so. Writing this one out sends pictures of its pages to ${ai()}, this once (it's listed in Settings → Privacy, under What was sent to AI). Nothing else from your library goes with them.`,
            'Send and write out');
          if (!yes) return;
          await run({ send_private: true });
        }
        toast('Written out under your notes. The scan is still here.', 'ok');
        S.bodyMode[n.id] = 'preview';
        await reloadCur();
      } catch (e) { toastErr(e); }
      finally { btn.classList.remove('busy'); btn.disabled = false; btn.textContent = old; }
    };
    return section('Your pages', null, head(h('div', { class: 'spacer' })), head(btn), pages);
  }

  function renderTags(n) {
    const box = h('div', { class: 'tags-box', title: 'Comma or Enter adds a tag. Backspace removes the last one.' });
    const input = h('input', { type: 'text', placeholder: 'Add tags, separated by commas', spellcheck: false, 'aria-label': 'Add tags' });
    const tags = Array.isArray(n.tags) ? n.tags.slice() : [];
    const commit = () => queueSave({ tags: tags.slice() });
    const draw = () => {  // (the box itself stays where it is: you may be typing in it)
      for (const c of [...box.children]) if (c !== input) c.remove();
      input.before(...tags.map((t, i) => h('span', { class: 'chip' }, t,
        h('button', { type: 'button', title: 'Remove tag', 'aria-label': 'Remove tag ' + t, text: '×', onclick: (e) => { e.stopPropagation(); tags.splice(i, 1); commit(); draw(); input.focus(); } }))));
      input.placeholder = tags.length ? '' : 'Add tags, separated by commas';
    };
    const addFrom = (txt) => {
      let changed = false;
      for (const p of txt.split(',').map((x) => x.trim().replace(/^#/, '')).filter(Boolean)) {
        if (!tags.some((t) => t.toLowerCase() === p.toLowerCase())) { tags.push(p); changed = true; }
      }
      if (changed) commit();
      draw();
    };
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); if (input.value.trim()) { addFrom(input.value); input.value = ''; input.focus(); } }
      else if (e.key === 'Backspace' && !input.value && tags.length) { tags.pop(); commit(); draw(); input.focus(); }
    });
    input.addEventListener('input', () => { if (input.value.includes(',')) { const v = input.value; input.value = ''; addFrom(v); input.focus(); } });
    input.addEventListener('blur', () => { if (input.value.trim()) { addFrom(input.value); input.value = ''; } });
    box.addEventListener('click', () => input.focus());
    box.__set = (now) => {
      if (now.join('\n') === tags.join('\n')) return;
      tags.splice(0, tags.length, ...now); draw();
    };
    box.append(input);
    draw();
    return box;
  }

  // ---------- fragments ----------
  function pageFromLocator(loc) {
    const m = String(loc || '').match(/\b(?:p|pp|pg|page)\.?\s*(\d{1,5})/i);
    return m ? parseInt(m[1], 10) : null;
  }
  function fragLoc(f) { return f.locator || (f.page ? `p. ${f.page}` : ''); }

  function renderFragments(n) {
    const frags = Array.isArray(n.fragments) ? n.fragments : [];
    const list = h('div');
    if (!frags.length) list.appendChild(h('div', { class: 'empty-list', text: n.has_pdf ? 'No fragments yet. Highlight a passage in the viewer, or add one here.' : 'No fragments yet. Save a quote, equation or passage with your note on it.' }));
    for (const f of frags) {
      list.appendChild(h('button', { type: 'button', class: 'frag', onclick: () => openNote(f.id, { center: true }), title: f.title || '' },
        fragLoc(f) ? h('div', { class: 'frag-loc', text: fragLoc(f) }) : null,
        f.quote ? h('div', { class: 'frag-quote', html: renderMD(truncate(f.quote, 320), { inline: true }) }) : null,
        f.body ? h('div', { class: 'frag-note', html: renderMD(truncate(f.body, 220), { inline: true }) }) : null,
        !f.quote && !f.body && !fragLoc(f) ? h('div', { class: 'frag-note', text: f.title || 'Fragment' }) : null));
    }
    const form = h('form', { class: 'frag-form', hidden: true });
    const q = h('textarea', { rows: 3, class: 'field quote-field', placeholder: 'The passage or equation. LaTeX works: $E = mc^2$' });
    const qLive = h('div', { class: 'md live' });
    const loc = h('input', { type: 'text', placeholder: 'p. 4, Eq. 7' });
    const note = h('textarea', { rows: 2, class: 'field', placeholder: 'What it means to you (optional)' });
    const noteLive = h('div', { class: 'md live' });
    const save = h('button', { class: 'btn btn-primary', type: 'submit', text: 'Add fragment' });
    const cancel = h('button', { class: 'btn btn-text', type: 'button', text: 'Cancel' });
    form.append(
      h('label', null, 'Quote', q), qLive,
      h('label', null, 'Where in the paper', loc),
      h('label', null, 'Your note', note), noteLive,
      h('div', { class: 'frow' }, save, cancel));
    latex(q, qLive);
    latex(note, noteLive);
    const open = (on) => {
      form.hidden = !on;
      S.fragOpen = on ? n.id : null;
      if (on && !done) done = Drafts.typing('frag.' + n.id, { quote: q, where: loc, text: note }, () => ({ title: n.title }));
    };
    const toggle = h('button', { class: 'btn btn-sm', type: 'button', onclick: () => { open(form.hidden); if (!form.hidden) q.focus(); } }, 'Add fragment');
    let done = null;  // kept in the browser until it is added or cancelled
    if (S.fragOpen === n.id && Drafts.get(Drafts.own('frag.' + n.id))) open(true);  // the note was drawn again
    const clear = () => { q.value = loc.value = note.value = ''; qLive.innerHTML = noteLive.innerHTML = ''; if (done) done(); };
    cancel.onclick = () => { open(false); clear(); };
    form.addEventListener('keydown', (e) => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); form.requestSubmit(); } });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!q.value.trim() && !note.value.trim() && !loc.value.trim()) { toast('Add a quote, a location or a note first.', 'info'); q.focus(); return; }
      save.disabled = true; save.textContent = 'Adding';
      try {
        const body = { type: 'fragment', parent: n.id, quote: q.value, locator: loc.value.trim(), body: note.value };
        const pg = pageFromLocator(loc.value);
        if (pg) body.page = pg;
        const created = await api('POST', '/api/notes', body);
        S.quoteIdx.set(created.id, created.quote || q.value);
        toast('Fragment added', 'ok', { action: { label: 'Open', fn: () => openNote(created.id, { center: true }) } });
        clear();
        open(false);
        await refreshGraph();
        if (S.cur && S.cur.id === n.id) await reloadCur();
      } catch (err) {
        toastErr(err, 'Could not add the fragment');
      } finally { save.disabled = false; save.textContent = 'Add fragment'; }
    });
    return section('Fragments', frags.length || null, head(h('div', { class: 'spacer' })), head(toggle), list, form);
  }

  function renderFragmentView(n) {
    const out = [];
    const parent = S.nodes.get(n.parent);
    const pmeta = S.noteMeta.get(n.parent);
    const ptitle = (parent && parent.title) || (pmeta && pmeta.title) || n.parent || 'No parent';
    out.push(h('div', { class: 'crumb' },
      h('span', { text: 'From' }),
      n.parent ? h('button', { type: 'button', title: 'Back to ' + ptitle, text: truncate(ptitle, 70), onclick: () => openNote(n.parent, { center: true }) }) : h('span', { text: ptitle })));
    out.push(titleField(n));

    // quote
    const qView = h('div', { class: 'quote-block md', title: 'Double-click to edit' });
    const qEdit = h('textarea', { class: 'field quote-field', rows: 4, 'aria-label': 'Quote', placeholder: 'The passage or equation. LaTeX works.' });
    const qLive = h('div', { class: 'md live' });
    const qEditWrap = h('div', { class: 'mine', hidden: true }, qEdit, qLive);
    qEdit.value = n.quote || '';
    const drawQ = () => {
      const html = renderMD(qEdit.value);
      if (html) qView.innerHTML = html; else qView.replaceChildren(h('span', { class: 'empty', text: 'No quote yet. Choose Edit to add the passage.' }));
    };
    const qBtn = h('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Edit' });
    qBtn.onclick = () => {
      const editing = qEditWrap.hidden;
      qEditWrap.hidden = !editing; qView.hidden = editing;
      qBtn.textContent = editing ? 'Done' : 'Edit';
      if (editing) { qEdit.focus(); autosize(qEdit); } else drawQ();
    };
    qView.addEventListener('dblclick', (e) => { if (!e.target.closest('a,button') && qEditWrap.hidden) qBtn.click(); });
    qEdit.addEventListener('input', () => { autosize(qEdit); S.quoteIdx.set(n.id, qEdit.value); queueSave({ quote: qEdit.value }); });
    latex(qEdit, qLive);
    drawQ();

    const locIn = h('input', { type: 'text', placeholder: 'p. 4, Eq. 7, or Sec. 3.2' });
    locIn.value = n.locator || '';
    const pageIn = h('input', { type: 'number', min: 1, step: 1, placeholder: '' });
    pageIn.value = n.page ?? '';
    const viewSlot = h('span');
    const drawViewLink = () => {
      const pm = S.noteMeta.get(n.parent);
      viewSlot.replaceChildren();
      if (pm && pm.has_pdf) {
        const pg = S.cur && S.cur.id === n.id ? S.cur.page : n.page;
        viewSlot.appendChild(h('a', { class: 'btn btn-sm', href: `/viewer/${encodeURIComponent(n.parent)}${pg ? '#page=' + pg : ''}`, target: '_blank', rel: 'noopener', title: 'Open the paper in the viewer at this page' },
          pg ? `View in PDF, p. ${pg}` : 'View in PDF'));
      }
    };
    locIn.addEventListener('input', () => {
      queueSave({ locator: locIn.value });
      const pg = pageFromLocator(locIn.value);
      if (pg && !pageIn.value) { pageIn.value = pg; queueSave({ page: pg }); drawViewLink(); }
    });
    pageIn.addEventListener('input', () => {
      const v = pageIn.value.trim() ? parseInt(pageIn.value, 10) : null;
      if (v !== null && (!Number.isFinite(v) || v < 1)) return;
      queueSave({ page: v }); drawViewLink();
    });

    out.push(h('div', { class: 'section' },
      h('div', { class: 'sec-head' }, h('span', { class: 'sec-title', text: 'Quote' }), h('div', { class: 'spacer' }), viewSlot, qBtn),
      qView, qEditWrap,
      h('div', { class: 'loc-grid' }, h('label', null, 'Where in the paper', locIn), h('label', null, 'Page', pageIn))));

    if (n.parent && !S.noteMeta.has(n.parent)) {
      api('GET', `/api/notes/${encodeURIComponent(n.parent)}`).then((p) => {
        indexNote(p);
        if (S.cur && S.cur.id === n.id) { drawViewLink(); const b = $('.crumb button', pbody); if (b) b.textContent = truncate(tt(p.title), 70); }
      }).catch(() => {});
    } else drawViewLink();

    out.push(renderLinked(n));
    out.push(renderBodyEditor(n, 'Your note', 'What this passage means to you. Markdown and LaTeX.'));
    out.push(section('Tags', null, renderTags(n)));
    out.push(renderRelated(n));
    out.push(renderBacklinks(n));
    out.push(renderDanger(n));
    return out;
  }

  // ---------- related / linked ----------
  function nodeTitle(id) { const x = S.nodes.get(id) || (S.folded && S.folded.get(id)); return tt(x ? x.title : (S.noteMeta.get(id) || {}).title) || id; }  // as it reads (math as Unicode)
  function nodeType(id) { const x = S.nodes.get(id) || (S.folded && S.folded.get(id)); return x ? x.type : (S.noteMeta.get(id) || {}).type || 'note'; }
  const typeName = (t) => (t === 'paper' ? 'Paper' : t === 'fragment' ? 'Fragment' : 'Note');

  function rowSub(id, type) {
    const x = S.nodes.get(id);
    const bits = [h('span', { text: typeName(type) })];
    if (x && x.year) bits.push(h('span', { text: String(x.year) }));
    if (x && x.authors && x.authors.length) bits.push(h('span', { text: fmtAuthors(x.authors, 1) }));
    return h('div', { class: 'r-sub' }, bits);
  }

  function renderRelated(n) {
    const sim = (Array.isArray(n.similar) ? n.similar : []).filter((s) => s.id !== n.id && s.id !== n.parent);
    const linked = new Set(n.links || []);
    const rows = h('div', { class: 'rows' });
    if (!sim.length) rows.appendChild(h('div', { class: 'empty-list', text: 'Nothing similar yet. Neighbours appear as your library grows.' }));
    for (const s of sim) {
      const isLinked = linked.has(s.id);
      const pct = Math.max(0, Math.min(1, Number(s.score) || 0));
      const linkBtn = h('button', { class: 'btn btn-sm', type: 'button', disabled: isLinked, title: isLinked ? 'Already linked' : 'Link these two yourself', text: isLinked ? 'Linked' : 'Link' });
      linkBtn.onclick = () => linkNotes(n.id, s.id, linkBtn);
      rows.appendChild(h('div', { class: 'row' },
        h('span', { class: 'tdot ' + (s.type || 'note') }),
        h('div', { class: 'r-main', onclick: () => openNote(s.id, { center: true }), title: s.title },
          h('div', { class: 'r-title', text: s.title || s.id }), rowSub(s.id, s.type)),
        h('div', { class: 'score', title: 'Similarity ' + pct.toFixed(3) }, h('span', { class: 'bar' }, h('i', { style: { width: (pct * 100).toFixed(1) + '%' } })), h('span', { text: pct.toFixed(2) })),
        h('div', { class: 'r-actions' },
          h('button', { class: 'btn btn-text btn-sm needs-claude', type: 'button', title: `Ask ${ai()} why these are connected`, text: 'Why', onclick: (e) => { if (!claudeBlocked(e.currentTarget)) openExplain(n.id, s.id); } }),
          linkBtn)));
    }
    return section('Similar', sim.length || null, rows);
  }

  // ---------- [[wikilink]] backlinks ("Mentioned in") + unresolved links ----------
  function renderBacklinks(n) {
    const bl = Array.isArray(n.backlinks) ? n.backlinks : [];
    const rows = h('div', { class: 'rows' });
    if (!bl.length) rows.appendChild(h('div', { class: 'empty-list', text: `Nothing links here yet. Write [[${truncate(tt(n.title) || n.id, 40)}]] in another note to mention it.` }));
    for (const b of bl) {
      const snip = h('div', { class: 'bl-snip md', html: renderMD(b.snippet || '', { inline: true }) });
      // the chip for this note itself is just a marker here
      for (const c of $$(`.cite[data-open="${CSS.escape(n.id)}"]`, snip)) { c.classList.add('here'); c.removeAttribute('data-open'); }
      rows.appendChild(h('div', { class: 'row' },
        h('span', { class: 'tdot ' + (b.type || 'note') }),
        h('div', { class: 'r-main', onclick: (e) => { if (!e.target.closest('[data-open],[data-create]')) openNote(b.id, { center: true }); }, title: b.title },
          h('div', { class: 'r-title', text: b.title || b.id }), snip)));
    }
    const sec = section('Mentioned in', bl.length || null, rows);
    sec.classList.add('backlinks');
    const un = Array.isArray(n.unresolved) ? n.unresolved : [];
    if (un.length) {
      sec.appendChild(h('div', { class: 'unresolved-links' },
        h('div', { class: 'ul-head', text: un.length === 1 ? 'One link points to a note that doesn’t exist yet' : `${un.length} links point to notes that don’t exist yet` }),
        un.map((t) => h('div', { class: 'ul-row' },
          h('span', { class: 'ul-name', title: t, text: t }),
          h('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Create note', onclick: (e) => createFromLink(t, e.currentTarget) })))));
    }
    return sec;
  }

  /** Create a note titled `title` (from an unresolved [[title]]); the link then resolves by title. */
  async function createFromLink(title, btn) {
    title = String(title || '').trim();
    if (!title) return;
    if (btn) { btn.disabled = true; btn.textContent = 'Creating'; }
    try {
      await flushSave();
      const note = await api('POST', '/api/notes', { type: 'note', title });
      await refreshGraph();
      S.bodyMode[note.id] = 'edit';
      toast(`Created “${truncate(title, 50)}”`, 'ok');
      undoableCreate(note.id, note.title || title);
      await openNote(note.id, { center: true });
    } catch (e) {
      toastErr(e, 'Could not create the note');
      if (btn) { btn.disabled = false; btn.textContent = 'Create note'; }
    }
  }
  async function offerCreate(title) {
    const ok = await confirmDialog(`Create “${truncate(title, 60)}”?`, 'No note has this title yet. Create it now, and the link will point to it.', 'Create note');
    if (ok) createFromLink(title);
  }

  /** Links: its own section near the top of the panel. Type a title (or [[title) to link a paper,
   *  note or question; right-clicking a dot on the map does the same from there. */
  function renderLinked(n) {
    const ids = Array.isArray(n.links) ? n.links : [];
    const rows = h('div', { class: 'rows' });
    for (const id of ids) {
      const unl = h('button', { class: 'btn btn-text btn-sm', type: 'button', title: 'Remove this link', text: 'Unlink' });
      unl.onclick = () => unlinkNotes(n.id, id, unl);
      rows.appendChild(h('div', { class: 'row' },
        h('span', { class: 'tdot ' + nodeType(id) }),
        h('div', { class: 'r-main', onclick: () => openNote(id, { center: true }), title: nodeTitle(id) },
          h('div', { class: 'r-title', text: nodeTitle(id) }), rowSub(id, nodeType(id))),
        h('div', { class: 'r-actions' },
          h('button', { class: 'btn btn-text btn-sm needs-claude', type: 'button', title: `Ask ${ai()} why these are connected`, text: 'Why', onclick: (e) => { if (!claudeBlocked(e.currentTarget)) openExplain(n.id, id); } }),
          unl)));
    }
    const sec = section('Links', ids.length || null, linkPicker(n), rows);
    sec.classList.add('links-sec');
    return sec;
  }

  /** A search box that links the open note to the paper, note or question you pick. */
  function linkPicker(n) {
    const inp = h('input', { type: 'text', class: 'link-input', placeholder: 'Link to… type [[ or a title', autocomplete: 'off', spellcheck: 'false', 'aria-label': 'Link to another paper or note' });
    if (window.Wikilinks && window.Wikilinks.injectCSS) window.Wikilinks.injectCSS();  // the [[ popup's look
    const pop = h('ul', { class: 'wl-pop', role: 'listbox' });
    let items = [], on = 0;
    const close = () => { pop.remove(); items = []; };
    const draw = () => {
      pop.replaceChildren(...(items.length ? items.map((m, i) => h('li', { class: i === on ? 'on' : '', role: 'option',
        onpointerdown: (e) => { e.preventDefault(); pick(m); } },
        h('span', { class: 'tdot ' + (m.type || 'note') }), h('span', { class: 'wl-t', text: m.title || m.id }),
        h('span', { class: 'wl-s', text: [m.type === 'paper' ? 'Paper' : m.type === 'question' ? 'Question' : 'Note', m.year].filter(Boolean).join(', ') })))
        : [h('li', { class: 'wl-empty', text: 'Nothing with that title' })]));
      const r = inp.getBoundingClientRect();
      Object.assign(pop.style, { left: r.left + 'px', top: r.bottom + 4 + 'px', width: r.width + 'px' });
      if (!pop.isConnected) document.body.appendChild(pop);
    };
    const update = () => {
      const q = inp.value.replace(/^\s*\[\[/, '').replace(/\]\]\s*$/, '').trim().toLowerCase();
      if (!q && !inp.value.includes('[[')) { close(); return; }
      const linked = new Set(n.links || []);
      items = [...S.nodes.values()]
        .filter((m) => m.id !== n.id && !linked.has(m.id) && m.type !== 'fragment')
        .map((m) => ({ m, at: String(m.title || m.id).toLowerCase().indexOf(q) }))
        .filter((x) => x.at >= 0)
        .sort((a, b) => (a.at !== 0) - (b.at !== 0) || String(a.m.title || '').localeCompare(String(b.m.title || '')))  // title starts with it first
        .slice(0, 8).map((x) => x.m);
      on = 0; draw();
    };
    const pick = (m) => { close(); inp.value = ''; linkNotes(n.id, m.id); };
    inp.addEventListener('input', update);
    inp.addEventListener('focus', () => { if (inp.value) update(); });
    inp.addEventListener('blur', () => setTimeout(close, 100));
    inp.addEventListener('keydown', (e) => {
      if (!pop.isConnected || !items.length) { if (e.key === 'Escape' && inp.value) { e.preventDefault(); inp.value = ''; close(); } return; }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); on = (on + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length; draw(); }
      else if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); pick(items[on]); }
      else if (e.key === 'Escape') { e.preventDefault(); close(); }
    });
    return inp;
  }

  // ---------- right-click a dot: link it ----------
  let nodeMenuEl = null;
  function closeNodeMenu() { if (nodeMenuEl) { nodeMenuEl.remove(); nodeMenuEl = null; } }
  const menuItem = (label, hint, fn) => h('button', { class: 'menu-item', type: 'button', onclick: () => { closeNodeMenu(); fn(); } },
    h('span', { text: label }), hint ? h('span', { class: 'menu-hint', text: hint }) : null);
  /** Links you made touching dot `id` on the map: your links, and [[mentions]] in your writing, with their
   *  real ends (a highlight's link is drawn from its paper). */
  function manualLinksOf(id) {
    return (fg ? fg.graphData().links : []).filter((l) => (l.kind === 'manual' || l.kind === 'mention') && (lid(l.source) === id || lid(l.target) === id))
      .map((l) => { const a = l.sPart || lid(l.source), b = l.tPart || lid(l.target); return { kind: l.kind, ...(lid(l.source) === id ? { mine: a, other: b } : { mine: b, other: a }) }; });
  }
  /** Unlink either kind: a link you made, or [[mentions]] (the [[...]] text is removed, both ways). */
  const unlinkAny = (kind, a, b) => (kind === 'mention' ? unmentionNotes(a, b) : unlinkNotes(a, b));
  async function unmentionNotes(a, b) {
    try {
      await flushSave();  // what you're typing is saved first, then the [[...]] comes out of it
      let changed = 0;
      for (const [src, dst] of [[a, b], [b, a]]) {
        const r = await api('POST', `/api/notes/${encodeURIComponent(src)}/unmention`, { target: dst });
        changed += (r && r.unmentioned ? r.unmentioned.length : 0);
      }
      await refreshGraph();
      if (S.cur && (S.cur.id === a || S.cur.id === b)) await reloadCur();
      if (!changed) toast('Nothing to unlink', 'info');
    } catch (e) {
      toastErr(e, 'Could not unlink');
    }
  }
  /** Right-click on empty map: add things from right there. What you add next (within a minute and a half)
   *  appears at that spot, placed as if you had dragged it there. */
  function backgroundMenu(e) {
    closeNodeMenu();
    if (!fg || !e) return;
    const rect = graphEl.getBoundingClientRect();
    const p = fg.screen2GraphCoords(e.clientX - rect.left, e.clientY - rect.top);
    const here = () => { if (Number.isFinite(p.x) && Number.isFinite(p.y)) S.placeNext = { x: p.x, y: p.y, until: Date.now() + 90000 }; };
    const items = [
      menuItem('Add a paper by DOI, arXiv id or title…', null, () => { here(); openMenu('#btn-add-menu', '#add-menu'); }),
      menuItem('Import a PDF…', null, () => { here(); $('#pdf-input').click(); }),
      menuItem('Write a note here', null, () => { here(); newNote(); }),
    ];
    const q = $('#btn-new-question');
    if (q) items.push(menuItem('New question here', null, () => { here(); q.click(); }));
    items.push(h('div', { class: 'menu-sep' }),
      menuItem('Add folders of papers…', null, () => { if (window.__rbBulk) window.__rbBulk.pickLinkFolder(); }),
      menuItem('Import a folder of PDFs…', null, () => { if (window.__rbBulk) window.__rbBulk.pickFolder(); }),
      menuItem('Import browser bookmarks…', null, () => { if (window.__rbBulk) window.__rbBulk.pickBookmarks(); }));
    const z = $('#btn-zotero');
    if (z) items.push(menuItem('Import from Zotero…', null, () => z.click()));
    items.push(h('div', { class: 'menu-sep' }), menuItem('Fit the map to the window', null, () => refitView()));
    showMenu('Add here', items, e);
  }

  /** One change to the regions as a whole (app/region_edit.py: a region into another, a subsection out as a region),
   *  on the undo list. */
  async function regionChange(change, done, label) {
    const post = (path, body) => api('POST', path, body);
    const after = async () => { await refreshGraph(); window.dispatchEvent(new CustomEvent('rb:topics-changed', { detail: {} })); };
    try {
      let r = await post('/api/regions/changes/apply', { changes: [change] });
      toast(done, 'ok');
      undoable({ label,
        undo: async () => { await post('/api/regions/changes/undo', { token: r.token }); await after(); },
        redo: async () => { r = await post('/api/regions/changes/apply', { changes: [change] }); await after(); } });
      await after();
    } catch (err) { toastErr(err, 'Could not change the regions'); }
  }
  /** Right-click a region's name: put the whole region in another one, where it becomes a subsection. */
  function regionMenu(r, e) {
    closeNodeMenu();
    const c = (S.clusters || []).find((x) => x.id === r.cid);
    if (!c || !c.label) { backgroundMenu(e); return; }
    const name = regionName(c.label);
    const focused = S.focusCluster === c.id;
    const items = [
      menuItem(focused ? 'Show all regions' : 'Focus this region', null, () => (focused ? unfocusRegion() : focusRegion(c.id))),
      menuItem('Subsections…', null, () => { if (S.focusCluster !== c.id) focusRegion(c.id); regionSubsections(c.id); })];
    const others = (S.clusters || []).filter((x) => x.id !== c.id && x.label).sort((a, b) => a.label.localeCompare(b.label));
    if (others.length) {
      items.push(h('div', { class: 'menu-sep' }), h('div', { class: 'menu-label', text: 'Make it a subsection of' }),
        ...others.slice(0, 40).map((o) => menuItem(truncate(regionName(o.label), 44), `${o.count != null ? o.count : o.size} papers`, () => {
          if (S.focusCluster === c.id) unfocusRegion(false);
          regionChange({ op: 'nest', region: c.label, to: o.label },
            `${name} is a subsection of ${regionName(o.label)} now.`, `put ${name} in ${regionName(o.label)}`);
        })));
    }
    showMenu(truncate(name, 60), items, e);
  }
  /** Right-click a subsection's name (its region is focused): take it out of the region, change it, or delete it. */
  function subMenu(x, e) {
    closeNodeMenu();
    if (x.rest) { backgroundMenu(e); return; }  // "Not in a subsection" is no subsection
    const c = (S.clusters || []).find((y) => y.id === x.region);
    const name = regionName(x.name), reg = c ? regionName(c.label) : 'its region';
    const items = [];
    if (c) items.push(menuItem(`Take out of ${truncate(reg, 36)}`, 'it becomes a region of its own',
      () => regionChange({ op: 'unnest', subsection: x.name, region: c.label }, `${name} is a region of its own now.`, `took ${name} out of ${reg}`)));
    if (c) items.push(menuItem('Rename or change its papers…', null, () => editSubsection(c.id, x)));
    items.push(menuItem('Delete subsection', `its papers stay in ${truncate(reg, 30)}`,
      () => regionChange({ op: 'subdelete', subsection: x.name, region: c ? c.label : '' }, `Took away the subsection ${name}.`, `deleted the subsection ${name}`)));
    showMenu(truncate(name, 60), items, e);
  }

  function nodeMenu(n, e) {
    closeNodeMenu();
    if (!n) return;
    const items = [];
    const cur = S.cur && S.cur.id !== n.id && n.type !== 'fragment' ? S.cur : null;
    const curLinked = cur && (cur.links || []).includes(n.id);
    if (cur && !curLinked) items.push(menuItem(`Link to ${truncate(tt(cur.title) || cur.id, 40)}`, null, () => linkNotes(cur.id, n.id)));
    if (n.type !== 'fragment') items.push(menuItem('Link to…', null, () => startLinkMode(n)));
    items.push(menuItem('Open', null, () => openNote(n.id, { center: true })));
    if (n.type === 'paper') {
      const isRead = n.status === 'read';
      items.push(menuItem(isRead ? 'Mark as unread' : 'Mark as read', isRead ? 'Back to To read' : 'It turns white on the map', () => markRead(n, !isRead)));
    }
    if (n.type === 'paper' && window.__rbPdfMerge) items.push(menuItem(n.has_pdf ? 'This is the PDF of…' : 'Use a PDF already in your library…', n.has_pdf ? 'a paper you added without its PDF' : 'one imported as a separate paper', () => window.__rbPdfMerge.pick(n)));
    if (n.__userPin) items.push(menuItem('Let it move freely', 'You placed this dot: it settles where you put it. This gives it back to the layout', () => unpinNode(n)));
    // regions: move it to another one (out of the one it's drawn in), take it out of one, or, in several, choose the
    // one it's drawn in (its main region). Filled in once its regions are known.
    if (n.type !== 'fragment') {
      const slot = h('div', { class: 'menu-regions' });
      items.push(slot);
      Promise.all([api('GET', `/api/notes/${encodeURIComponent(n.id)}/regions`), api('GET', '/api/topics')]).then(([mine, list]) => {
        if (!slot.isConnected) return;
        const ins = (mine && mine.topics) || [];
        const inSet = new Set(ins.map((t) => t.slug));
        const here = (S.clusters || []).find((c) => c.id === n.cluster);
        const hereSlug = here && here.topic && here.topic.slug;
        // every region you could send it to: the map's (named) regions, then regions with no papers on the map yet
        const targets = (S.clusters || []).filter((c) => c.id !== n.cluster && c.label && !(c.topic && inSet.has(c.topic.slug)))
          .map((c) => ({ name: c.label, hint: `${c.count != null ? c.count : c.size} papers`, cluster: c, slug: c.topic && c.topic.slug }));
        const seen = new Set(targets.map((t) => t.slug).filter(Boolean));
        for (const t of list || []) if (!seen.has(t.slug) && !inSet.has(t.slug) && t.slug !== hereSlug) targets.push({ name: t.name, hint: String(t.count), slug: t.slug });
        targets.sort((a, b) => a.name.localeCompare(b.name));
        const kids = [];
        if (targets.length) {
          kids.push(h('div', { class: 'menu-sep' }), h('div', { class: 'menu-label', text: 'Move to region' }),
            ...targets.slice(0, 24).map((t) => menuItem(truncate(t.name, 44), t.hint, () => moveToRegion(n, t, hereSlug ? [hereSlug] : []))));
        }
        if (ins.length) {
          kids.push(h('div', { class: 'menu-sep' }), h('div', { class: 'menu-label', text: ins.length > 1 ? 'Its regions' : 'Its region' }));
          for (const t of ins) {
            kids.push(menuItem(`Remove from ${truncate(t.name, 36)}`, null, () => moveToRegion(n, null, [t.slug])));
          }
          if (ins.length > 1) {
            const main = mine.main_region;
            for (const t of ins) {
              if (t.slug === main) kids.push(h('div', { class: 'menu-hint menu-note', text: `Main region: ${truncate(t.name, 40)}` }));
              else kids.push(menuItem(`Make ${truncate(t.name, 30)} its main region`, 'drawn there; still in the others', () => setMainRegion(n, t)));
            }
          }
        }
        if (targets.length) {
          kids.push(h('div', { class: 'menu-sep' }), h('div', { class: 'menu-label', text: 'Also put in' }),
            ...targets.slice(0, 24).map((t) => menuItem(truncate(t.name, 44), 'keeps its other regions',
              () => (t.cluster ? putInSection(n, t.cluster) : addToTopic(n, t.slug, t.name)))));
        }
        slot.append(...kids);
        // the menu grew: keep it inside the window
        if (nodeMenuEl) { const r = nodeMenuEl.getBoundingClientRect(); if (r.bottom > innerHeight - 8) nodeMenuEl.style.top = Math.max(8, innerHeight - r.height - 8) + 'px'; }
      }).catch(() => {});
    }
    // subsections of its region (app/subsections.py): put it in one, make a new one with it, or take it out
    if (n.type !== 'fragment' && n.cluster >= 0) {
      const slot = h('div', { class: 'menu-subs' });
      items.push(slot);
      // the subsections of every region it is in (a paper two regions share is drawn in one of them, but a
      // subsection of the other can hold it too), not only of the region it is drawn in
      Promise.all([api('GET', '/api/subsections'), api('GET', `/api/notes/${encodeURIComponent(n.id)}/regions`).catch(() => ({ topics: [] }))]).then(([all, mine]) => {
        if (!slot.isConnected) return;
        const slugs = new Set(((mine && mine.topics) || []).map((t) => t.slug));
        const regs = new Set([n.cluster, ...(S.clusters || []).filter((c) => c.topic && slugs.has(c.topic.slug)).map((c) => c.id)]);
        const here = new Set((S.subsections || []).filter((x) => regs.has(x.region)).map((x) => x.id));
        const subs = (all || []).filter((x) => here.has(x.id)).sort((a, b) => a.name.localeCompare(b.name));
        const ins = subs.filter((x) => x.members.includes(n.id)), outs = subs.filter((x) => !x.members.includes(n.id));
        const after = async (p) => { try { await p; await refreshGraph(); } catch (err) { toastErr(err, 'Could not change the subsection'); } };
        const kids = [h('div', { class: 'menu-sep' }), h('div', { class: 'menu-label', text: 'Subsection' })];
        for (const x of outs.slice(0, 16)) kids.push(menuItem(`Put in ${truncate(x.name, 36)}`, null,
          () => after(api('POST', `/api/subsections/${encodeURIComponent(x.id)}/notes`, { ids: [n.id] }))));
        for (const x of ins) kids.push(menuItem(`Take out of ${truncate(x.name, 32)}`, null,
          () => after(api('POST', `/api/subsections/${encodeURIComponent(x.id)}/remove`, { ids: [n.id] }))));
        kids.push(menuItem('New subsection…', 'with this paper; tick the others', () => editSubsection(n.cluster, null, [n.id])));
        slot.append(...kids);
        if (nodeMenuEl) { const r = nodeMenuEl.getBoundingClientRect(); if (r.bottom > innerHeight - 8) nodeMenuEl.style.top = Math.max(8, innerHeight - r.height - 8) + 'px'; }
      }).catch(() => {});
    }
    // unlink: just the notes it's linked to, the open note's first
    const own = manualLinksOf(n.id).sort((x, y) => (cur && y.other === cur.id) - (cur && x.other === cur.id));
    if (own.length) {
      items.push(h('div', { class: 'menu-sep' }), h('div', { class: 'menu-label', text: 'Unlink' }));
      for (const { kind, mine, other } of own.slice(0, 8)) items.push(menuItem(truncate(nodeTitle(other), 44), null, () => unlinkAny(kind, mine, other)));
    }
    showMenu(truncate(tt(n.title) || n.id, 60), items, e);
  }
  /** Put a dot in a map section: the region's topic takes it (a region without one gets a topic of its own,
   *  named like the region, holding its papers), and topics hold their papers together on the map. */
  async function putInSection(n, c) {
    try {
      if (c.topic && c.topic.slug) return await addToTopic(n, c.topic.slug, c.label);
      const members = [...S.nodes.values()].filter((x) => x.cluster === c.id && x.type !== 'fragment').map((x) => x.id);
      let t;
      try { t = await api('POST', '/api/topics', { name: c.label, members: [...members, n.id] }); }
      catch (e) {  // a topic with that name exists already: use it
        const list = await api('GET', '/api/topics');
        const same = (list || []).find((x) => x.name.toLowerCase() === c.label.toLowerCase());
        if (!same) throw e;
        await api('POST', `/api/topics/${encodeURIComponent(same.slug)}/notes`, { ids: [...members, n.id] });
        t = same;
      }
      toast(`Put “${truncate(tt(n.title) || n.id, 40)}” in ${c.label}.`, 'ok');
      afterTopicChange(n, t && t.slug);
    } catch (e) { toastErr(e, 'Could not put it there'); }
  }
  /** The region `t` as a topic slug: a region the map found by itself gets a topic of its own first (its papers). */
  async function regionSlug(t, n) {
    if (t.slug) return t.slug;
    const c = t.cluster;
    const members = [...S.nodes.values()].filter((x) => x.cluster === c.id && x.type !== 'fragment' && x.id !== n.id).map((x) => x.id);
    try { return (await api('POST', '/api/topics', { name: c.label, members })).slug; }
    catch (e) {  // a region with that name exists already: use it
      const same = ((await api('GET', '/api/topics')) || []).find((x) => x.name.toLowerCase() === c.label.toLowerCase());
      if (!same) throw e;
      return same.slug;
    }
  }
  /** Move a dot to region `t` (null: only take it out), out of the regions in `outOf`. It is drawn there afterwards:
   *  still in other regions, `t` becomes its main one (app/server.py api_note_move_region). */
  async function moveToRegion(n, t, outOf) {
    try {
      let was = null;
      try { was = await regionState(n.id); } catch { /* no undo for this move */ }
      const lay = layoutSnap();
      const to = t ? await regionSlug(t, n) : '';
      await api('POST', `/api/notes/${encodeURIComponent(n.id)}/region`, { to, out_of: outOf });
      toast(t ? `Moved “${truncate(tt(n.title) || n.id, 40)}” to ${t.name}.` : `Took “${truncate(tt(n.title) || n.id, 40)}” out of that region.`, 'ok');
      undoableMove(n.id, t ? `moved “${truncate(tt(n.title) || n.id, 40)}” to ${t.name}` : `took “${truncate(tt(n.title) || n.id, 40)}” out of a region`, was, lay);
      afterTopicChange(n, to || outOf[0]);
    } catch (e) { toastErr(e, 'Could not move it'); }
  }
  async function setMainRegion(n, t) {
    try {
      await api('PUT', `/api/notes/${encodeURIComponent(n.id)}/main-region`, { slug: t.slug });
      toast(`“${truncate(tt(n.title) || n.id, 40)}” is drawn in ${t.name} now.`, 'ok');
      afterTopicChange(n, t.slug);
    } catch (e) { toastErr(e, 'Could not change it'); }
  }
  async function addToTopic(n, slug, name) {
    try {
      await api('POST', `/api/topics/${encodeURIComponent(slug)}/notes`, { ids: [n.id] });
      toast(`Added “${truncate(tt(n.title) || n.id, 40)}” to ${name}.`, 'ok');
      afterTopicChange(n, slug);
    } catch (e) { toastErr(e, 'Could not add it to the region'); }
  }
  function afterTopicChange(n, slug) {
    refreshGraph();
    if (S.cur && S.cur.id === n.id) reloadCur();
    window.dispatchEvent(new CustomEvent('rb:topics-changed', { detail: { slug } }));  // static/topics.js reloads
  }
  async function markRead(n, read) {
    const v = read ? 'read' : 'to-read';
    const prev = n.status;
    n.status = v; kick(300);
    try {
      if (S.cur && S.cur.id === n.id) { queueSave({ status: v }); S.cur.status = v; const row = $('#status-row'); if (row && row.__redraw) row.__redraw(); }
      else await api('PUT', `/api/notes/${encodeURIComponent(n.id)}`, { status: v });
    } catch (e) { n.status = prev; kick(300); toastErr(e, 'Could not change it'); }
  }
  /** Right-click one of your links (a red line) or a [[mention]]: unlink the two. */
  function linkMenu(l, e) {
    closeNodeMenu();
    if (l && l.kind === 'ai') { aiLinkMenu(l, e); return; }
    if (!l || (l.kind !== 'manual' && l.kind !== 'mention')) return;
    const a = l.sPart || lid(l.source), b = l.tPart || lid(l.target);
    showMenu(`${truncate(nodeTitle(a), 30)} and ${truncate(nodeTitle(b), 30)}`, [
      menuItem('Unlink', null, () => unlinkAny(l.kind, a, b)),
      menuItem('Why are they connected?', null, () => openExplain(a, b))], e);
  }
  /** Right-click a connection your AI found (a dashed line): remove it, or make it a link of your own. */
  function aiLinkMenu(l, e) {
    const a = lid(l.source), b = lid(l.target);
    const go = async (path, done) => {
      try { await api('POST', path, { a, b }); toast(done, 'ok'); refreshGraph(); } catch (err) { toastErr(err, 'Could not change it'); }
    };
    showMenu(`AI connection${l.why ? ': ' + truncate(l.why, 60) : ''}`, [
      menuItem('Remove', 'it won’t be suggested again', () => go('/api/links/ai/remove', 'Removed that AI connection')),
      menuItem('Make it my link', 'a red line', () => go('/api/links/ai/keep', 'Linked')),
      menuItem('Why are they connected?', null, () => openExplain(a, b))], e);
  }
  function showMenu(label, items, e) {
    nodeMenuEl = h('div', { class: 'menu node-menu', role: 'menu' }, label ? h('div', { class: 'menu-label', text: label }) : null, items);  // no label: no empty strip at the top
    document.body.appendChild(nodeMenuEl);
    const w = nodeMenuEl.offsetWidth, ht = nodeMenuEl.offsetHeight;
    // a long menu is as tall as the window at most and scrolls inside (style.css), so it never starts above the top
    Object.assign(nodeMenuEl.style, { left: Math.max(8, Math.min(e.clientX, innerWidth - w - 8)) + 'px', top: Math.max(8, Math.min(e.clientY, innerHeight - ht - 8)) + 'px' });
    const first = $('.menu-item', nodeMenuEl); if (first) first.focus({ preventScroll: true });
  }
  document.addEventListener('pointerdown', (e) => { if (nodeMenuEl && !nodeMenuEl.contains(e.target)) closeNodeMenu(); }, true);
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (nodeMenuEl) closeNodeMenu();
    else if (S.linkFrom) endLinkMode();
  });
  // scrolling the map closes it; scrolling a long menu itself doesn't
  // (capture: the map's zoom stops the wheel event before it would reach window)
  window.addEventListener('wheel', (e) => { if (nodeMenuEl && !nodeMenuEl.contains(e.target)) closeNodeMenu(); }, { passive: true, capture: true });
  /** Copy text to the clipboard: the async clipboard where it's allowed, else a hidden field and the copy command. */
  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); return true; } catch { /* below */ }
    const ta = h('textarea', { 'aria-hidden': 'true', style: 'position:fixed;left:-9999px;top:0;opacity:0' });
    ta.value = text; document.body.appendChild(ta); ta.select();
    let ok = false; try { ok = document.execCommand('copy'); } catch { ok = false; }
    ta.remove();
    return ok;
  }
  // Right-click on selected text: Copy. The Mac window's own right-click menu is empty (pywebview clears it),
  // so without this there was no way to copy with the mouse
  document.addEventListener('contextmenu', (e) => {
    if (e.defaultPrevented || graphEl.contains(e.target)) return;
    const f = e.target.closest && e.target.closest('textarea, input');
    const MC = window.__rbMathCopy;  // static/mathcopy.js: equations as their LaTeX
    const withTex = !f && MC ? MC.selectionWithTex() : null;
    const text = f && typeof f.selectionStart === 'number' ? f.value.slice(f.selectionStart, f.selectionEnd) : withTex ? withTex.text : String(window.getSelection() || '');
    const eq = MC && !f ? MC.eqOf(e.target) : null;
    const eqItems = eq && MC.texOf(eq) ? [MC.copyText ? menuItem('Copy equation as text', null, () => MC.copyText(eq)) : null,
      menuItem('Copy equation as LaTeX', null, () => MC.copyTex(eq)), menuItem('Copy equation for Word', null, () => MC.copyWord(eq))].filter(Boolean) : [];
    const marks = chatMarkItems(e);  // a part of the chat: pin it
    if (!text.trim() && !eqItems.length && !marks.length) return;
    e.preventDefault();
    closeNodeMenu();
    const nov = window.__rbNovelty && text.trim() && !e.target.closest('#chat-input');  // static/novelty.js: into Ask, Novelty mode
    showMenu('', [text.trim() ? menuItem('Copy', null, () => { copyText(text).then((ok) => toast(ok ? 'Copied' : 'Could not copy: press Cmd+C (Ctrl+C) instead', ok ? 'ok' : 'info')); }) : null,
      ...eqItems, nov ? menuItem('Check novelty', null, () => window.__rbNovelty.compose(text)) : null, ...marks], e);
  });

  // "Link to…": the next dot you click is linked to this one
  let linkModeEl = null;
  function startLinkMode(n) {
    endLinkMode();
    S.linkFrom = n.id;
    linkModeEl = h('div', { class: 'link-mode', role: 'status' },
      h('span', null, 'Click the dot to link to ', h('i', { text: truncate(tt(n.title) || n.id, 50) })),
      h('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Cancel', onclick: endLinkMode }));
    document.body.appendChild(linkModeEl);
    graphEl.classList.add('linking');
  }
  function endLinkMode() {
    S.linkFrom = null;
    if (linkModeEl) { linkModeEl.remove(); linkModeEl = null; }
    graphEl.classList.remove('linking');
  }
  /** A dot clicked while linking. Returns true when the click was used. */
  function finishLinkMode(n) {
    const from = S.linkFrom;
    if (!from || n.id === from) return true;  // clicking the same dot again does nothing
    if (n.type === 'fragment') { toast('Link to the paper or note instead of one of its highlights', 'info'); return true; }
    endLinkMode();
    // store it on the note open in the panel when that is one of the two, so the panel shows it at once
    if (S.cur && S.cur.id === n.id) linkNotes(n.id, from); else linkNotes(from, n.id);
    toast(`Linked “${truncate(nodeTitle(from), 40)}” and “${truncate(tt(n.title) || n.id, 40)}”`, 'ok');
    return true;
  }

  /** A link made or removed goes on the undo list: undo is the opposite call (fromUndo: not listed again, and a
   *  failure is the list's to report). */
  function undoableLink(a, b, made) {
    const pair = `“${truncate(nodeTitle(a), 30)}” and “${truncate(nodeTitle(b), 30)}”`;
    const link = () => linkNotes(a, b, null, true), unlink = () => unlinkNotes(a, b, null, true);
    undoable({ label: made ? `linked ${pair}` : `unlinked ${pair}`, undo: made ? unlink : link, redo: made ? link : unlink });
  }
  async function linkNotes(a, b, btn, fromUndo) {
    if (btn) { btn.disabled = true; btn.textContent = 'Linking'; }
    try {
      const upd = await api('POST', `/api/notes/${encodeURIComponent(a)}/link`, { target: b });
      if (S.cur && S.cur.id === a && upd) { S.cur.links = upd.links || [...(S.cur.links || []), b]; rerenderLists(); }
      else if (S.cur && S.cur.id === b && !(S.cur.links || []).includes(a)) { S.cur.links = [...(S.cur.links || []), a]; rerenderLists(); }
      refreshGraph();
      if (!fromUndo) undoableLink(a, b, true);
    } catch (e) {
      if (fromUndo) throw e;
      toastErr(e, 'Could not link');
      if (btn) { btn.disabled = false; btn.textContent = 'Link'; }
    }
  }
  async function unlinkNotes(a, b, btn, fromUndo) {
    if (btn) { btn.disabled = true; btn.textContent = 'Unlinking'; }
    try {
      const upd = await api('DELETE', `/api/notes/${encodeURIComponent(a)}/link/${encodeURIComponent(b)}`);
      if (S.cur && S.cur.id === a) { S.cur.links = upd && upd.links ? upd.links : (S.cur.links || []).filter((x) => x !== b); rerenderLists(); }
      else if (S.cur && S.cur.id === b) { S.cur.links = (S.cur.links || []).filter((x) => x !== a); rerenderLists(); }
      refreshGraph();
      if (!fromUndo) undoableLink(a, b, false);
    } catch (e) {
      if (fromUndo) throw e;
      toastErr(e, 'Could not unlink');
      if (btn) { btn.disabled = false; btn.textContent = 'Unlink'; }
    }
  }
  function rerenderLists() {
    if (!S.cur) return;
    const rel = $('.section[data-sec="Similar"]', pbody), lin = $('.section[data-sec="Links"]', pbody);
    if (rel) { const x = renderRelated(S.cur); rel.replaceWith(x); applyClaude(x); }
    if (lin) { const x = renderLinked(S.cur); applyClaude(x); for (const part of ['.sec-head', '.rows']) $(part, lin).replaceWith($(part, x)); }  // (its box stays: you may be typing in it)
  }

  function renderDanger(n) {
    const del = h('button', { class: 'btn btn-danger', type: 'button', text: n.type === 'fragment' ? 'Delete fragment' : n.type === 'paper' ? 'Delete paper' : 'Delete note' });
    del.onclick = async () => {
      const nf = (n.fragments || []).length;
      const frag = nf ? ` and its ${nf} fragment${nf > 1 ? 's' : ''}` : '';
      let q = '';
      if (n.type === 'paper' && n.has_pdf) {
        // a paper with a PDF: from research brain only, or the PDF from the computer too
        const choice = await confirmDialog(`Delete “${truncate(tt(n.title) || n.id, 60)}”?`,
          `The paper${frag} leaves your library (recoverable from the library's .trash). Its PDF can stay on your computer, in your papers folder under “Removed from library”, or go to your computer's Trash.`,
          'Delete the PDF too', 'Keep the PDF');
        if (!choice) return;
        q = choice === 'alt' ? '?pdf=keep' : '?pdf=trash';
      } else {
        const ok = await confirmDialog(`Delete “${truncate(tt(n.title) || n.id, 60)}”?`,
          `It${frag} will be moved to the library's .trash folder, so you can still recover ${nf ? 'them' : 'it'} from disk.`);
        if (!ok) return;
      }
      del.disabled = true;
      try {
        dropText();
        const r = await api('DELETE', `/api/notes/${encodeURIComponent(n.id)}${q}`);
        const entry = r.restore && r.restore.token ? undoableDelete(n, r.restore.token, q) : null;
        const said = toast(r.pdf === 'kept' ? 'Removed from your library. The PDF is in your papers folder under “Removed from library”.'
          : r.pdf === 'trash' ? 'Deleted, and the PDF is in your computer’s Trash. Undo can’t bring this one back: take the PDF out of the Trash and add it again.'
          : r.pdf === 'library-trash' ? 'Deleted. There’s no system Trash here, so the PDF is in the library’s .trash.' : 'Moved to trash', 'ok',
          entry ? { ms: 8000, action: { label: 'Undo', fn: () => window.RB.undo.take(entry) } } : {});
        if (entry) entry.said = said;
        const parent = n.type === 'fragment' ? n.parent : null;
        S.cur = null; S.selected = null;
        setPanelOpen(false);
        await refreshGraph();
        if (parent && S.nodes.has(parent)) openNote(parent);
      } catch (e) { toastErr(e, 'Could not delete'); del.disabled = false; }
    };
    return h('div', { class: 'danger-zone' },
      h('span', { class: 'hint', id: 'upd-stamp', title: fmtDate(n.updated), text: n.updated ? 'Edited ' + ago(n.updated) : '' }),
      del);
  }

  // ---------- discover ----------
  async function runDiscover(id, btn) {
    const key = 'discover:' + id;
    if (S.ops.has(key)) return;
    S.ops.set(key, { start: Date.now() });
    if (btn) { btn.disabled = true; btn.classList.add('busy'); }
    const slot = () => (S.cur && S.cur.id === id ? $('#discover-slot', pbody) : null);
    if (slot()) { fillDiscover(slot(), id); showDiscover(id, false); } // the results appear below the fold: go there
    let found = null;
    try {
      const data = await api('GET', `/api/notes/${encodeURIComponent(id)}/discover`);
      const prev = S.discover.get(id);
      const tab = prev ? prev.tab : (data.references || []).length ? 'references' : (data.citations || []).length ? 'citations' : 'recommended';
      S.discover.set(id, { data, tab });
      found = data;
    } catch (e) {
      if (/rate-limit|rate limit|allowance/i.test(e.message || '') && window.__rbSettings)
        toast(`Could not find related papers. ${e.message}`, 'error', { ms: 12000, action: { label: 'Add a free key', fn: () => window.__rbSettings.open('lookup') } });
      else toastErr(e, 'Could not find related papers');
    } finally {
      S.ops.delete(key);
      if (btn && btn.isConnected) {
        btn.disabled = false; btn.classList.remove('busy');
        if (found) { btn.textContent = 'Show related papers'; btn.title = 'Jump to the related papers below'; btn.onclick = () => showDiscover(id); }
      }
      if (slot()) fillDiscover(slot(), id);
    }
    if (!found) return;
    const c = (k) => (found[k] || []).length, total = c('references') + c('citations') + c('recommended');
    const what = [[c('references'), 'reference', 'references'], [c('citations'), 'citing paper', 'citing papers'], [c('recommended'), 'recommendation', 'recommendations']]
      .filter(([k]) => k).map(([k, one, many]) => `${k} ${k === 1 ? one : many}`).join(', ');
    const title = (S.nodes.get(id) || {}).title || 'this paper';
    if (!total) toast(`Semantic Scholar lists no related papers for “${truncate(title, 50)}”.`, 'info');
    else if (slot()) { showDiscover(id); toast(`Found ${what}.`, 'ok'); }
    else toast(`Found ${what} for “${truncate(title, 50)}”.`, 'ok', { ms: 8000, action: { label: 'Show', fn: () => showDiscover(id) } });
  }

  /** Bring the Related papers section into view (opening its note first if another one is open) and flash it. */
  async function showDiscover(id, flash = true) {
    if (!S.cur || S.cur.id !== id) await openNote(id);
    const slot = $('#discover-slot', pbody);
    if (!slot) return;
    if (!slot.firstChild) fillDiscover(slot, id);
    const reduce = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
    slot.scrollIntoView({ block: 'start', behavior: reduce ? 'auto' : 'smooth' });
    if (flash) { slot.classList.remove('flash'); void slot.offsetWidth; slot.classList.add('flash'); }
    const tab = slot.querySelector('[role="tab"].on');
    if (flash && tab) tab.focus({ preventScroll: true });
  }

  function fillDiscover(slot, id) {
    const key = 'discover:' + id;
    const op = S.ops.get(key);
    const st = S.discover.get(id);
    if (!op && !st) { slot.replaceChildren(); return; }
    const kids = [];
    if (op) kids.push(working('Asking Semantic Scholar', op.start));
    if (st) {
      const tabsDef = [['references', 'References'], ['citations', 'Cited by'], ['recommended', 'Recommended']];
      const tabs = h('div', { class: 'tabs', role: 'tablist' }, tabsDef.map(([k, label]) =>
        h('button', { type: 'button', role: 'tab', class: st.tab === k ? 'on' : '', onclick: () => { st.tab = k; fillDiscover(slot, id); } },
          label, h('span', { class: 'n', text: String((st.data[k] || []).length) }))));
      const list = h('div', { class: 'rows' });
      const cands = st.data[st.tab] || [];
      if (!cands.length) list.appendChild(h('div', { class: 'empty-list', text: 'Semantic Scholar has nothing listed here.' }));
      for (const c of cands) list.appendChild(candidateRow(c, id, slot));
      kids.push(tabs);
      if (st.data.note) kids.push(h('p', { class: 'disc-src', text: st.data.note }));
      kids.push(list);
    }
    const close = st ? head(h('button', { class: 'btn btn-sm btn-text', type: 'button', text: 'Hide', onclick: () => { S.discover.delete(id); fillDiscover(slot, id); } })) : null;
    slot.replaceChildren(section('Related papers', null, head(h('div', { class: 'spacer' })), close, kids));
  }

  function candidateRow(c, curId, slot) {
    const sub = [c.year, fmtAuthors(c.authors, 2)].filter(Boolean);
    let right;
    if (c.in_library) {
      right = h('button', { class: 'btn btn-sm btn-text', type: 'button', title: 'Already in your library. Open it.', text: 'In library', onclick: () => openNote(c.in_library, { center: true }) });
    } else {
      const addBtn = right = h('button', { class: 'btn btn-sm', type: 'button', title: 'Add to your library and link it to this note' }, 'Add');
      addBtn.onclick = async () => {
        const q = c.doi || (c.arxiv ? 'arXiv:' + c.arxiv : '');
        if (!c.s2_id && !q) { toast("This paper has no DOI, arXiv id or Semantic Scholar id, so it can't be added from here. Try adding it by title.", 'error'); return; }
        addBtn.disabled = true; addBtn.replaceChildren(h('span', { class: 'spin' }), 'Adding');
        try {
          const note = c.s2_id ? await api('POST', '/api/import/s2', { s2_id: c.s2_id, link_to: curId })
            : await api('POST', '/api/import/lookup', { query: q, link_to: curId });
          c.in_library = note.id;
          if (note.duplicate) toast('Already in your library. Linked it to this note.', 'info');
          else toast(`Added “${truncate(tt(note.title), 60)}”`, 'ok', { action: { label: 'Open', fn: () => openNote(note.id, { center: true }) } });
          await refreshGraph();
          if (S.cur && S.cur.id === curId) {
            if (!(S.cur.links || []).includes(note.id)) S.cur.links = [...(S.cur.links || []), note.id];
            rerenderLists();
          }
        } catch (e) {
          toastErr(e, 'Could not add the paper');
        } finally {
          if (slot.isConnected) fillDiscover(slot, curId);
        }
      };
    }
    const title = h('div', { class: 'r-title', text: c.title || '(untitled)' });
    const main = h('div', { class: 'r-main', title: c.title || '' }, title, h('div', { class: 'r-sub' }, sub.map((x) => h('span', { text: String(x) }))));
    const view = c.in_library ? null : onlineView(c);
    if (c.in_library) main.onclick = () => openNote(c.in_library, { center: true });
    else if (view) { main.onclick = () => window.open(view.href, '_blank', 'noopener,noreferrer'); main.title = `${c.title || ''}\n\n${view.title}`; }
    else main.style.cursor = 'default';
    if (view) {
      const acc = ACCESS[c.access];
      const v = h('a', { class: 'btn btn-sm btn-text', href: view.href, target: '_blank', rel: 'noopener noreferrer', title: acc ? `${view.title}\n${acc.tip}` : view.title });
      v.innerHTML = acc ? `<span class="access-ico ${c.access}" aria-label="${esc(acc.text)}">${acc.icon}</span>View` : 'View';
      right = h('span', { class: 'cand-acts' }, v, right);
    }
    return h('div', { class: 'row cand' },
      h('span', { class: 'tdot ' + (c.in_library ? 'paper' : 'hollow') }),
      main,
      h('span', { class: 'cites', title: 'Citations', text: c.citationCount != null ? fmtNum(c.citationCount) + ' cit.' : '' }),
      h('div', { class: 'r-actions' }, right));
  }
  const fmtNum = (x) => (x >= 10000 ? Math.round(x / 1000) + 'k' : x >= 1000 ? (x / 1000).toFixed(1) + 'k' : String(x));

  // ======================================================================
  // Explain ("why are these connected?")
  // ======================================================================
  async function openExplain(a, b, refresh = false) {
    if (!a || !b) return;
    const box = $('#explain');
    const key = linkKey(a, b);
    S.explain = { a, b, key };
    box.hidden = false;
    const pair = $('#explain-pair');
    const mk = (id) => h('button', { type: 'button', title: nodeTitle(id), onclick: () => openNote(id, { center: true }) }, h('span', { class: 'tdot ' + nodeType(id) }), h('span', { class: 't', text: nodeTitle(id) }));
    pair.replaceChildren(mk(a), h('span', { class: 'and', text: 'and' }), mk(b));
    const body = $('#explain-body');
    const cached = S.explainCache.get(key);
    if (cached && !refresh) { showExplain(cached); applyClaude(box); return; }
    if (!S.claudeOK) {
      body.replaceChildren(h('div', { class: 'empty-list', text: `${AI()} isn't available. ${S.claudeWhy}` }));
      applyClaude(box); return;
    }
    const opKey = 'explain:' + key;
    if (S.ops.has(opKey)) { body.replaceChildren(h('div', { class: 'machine' }, working(`${AI()} is comparing the two`, S.ops.get(opKey).start, { think: true }))); return; }
    const start = Date.now();
    S.ops.set(opKey, { start });
    body.replaceChildren(h('div', { class: 'machine' }, working(`${AI()} is comparing the two`, start, { think: true })));
    const rb = $('#btn-explain-refresh'); rb.classList.add('busy'); applyClaude(box);
    try {
      const r = await api('POST', '/api/explain', { a, b, refresh: !!refresh });
      S.explainCache.set(key, r);
      r.at = r.at || new Date().toISOString();
      if (S.explain && S.explain.key === key && !box.hidden) showExplain(r);
    } catch (e) {
      toastErr(e, `${AI()} could not explain this link`);
      if (S.explain && S.explain.key === key) body.replaceChildren(h('div', { class: 'machine' }, h('div', { class: 'msg error' }, h('div', { class: 'msg-body', text: e.message }))));
    } finally {
      S.ops.delete(opKey);
      rb.classList.remove('busy'); applyClaude(box);
    }
  }
  function showExplain(r) {
    $('#explain-body').replaceChildren(h('div', { class: 'machine' },
      h('div', { class: 'machine-head' }, h('span', { text: r.cached ? `${AI()}'s explanation, saved earlier` : `${AI()}'s explanation, ${ago(r.at)}` })),
      mdEl(r.text)));
  }
  function closeExplain() { $('#explain').hidden = true; S.explain = null; releaseLit(); kick(260); }

  // ======================================================================
  // Chat
  // ======================================================================
  const chatLog = $('#chat-log');
  // Wide equations and tables are fitted again when the chat is resized (fitWide): only in the messages on screen
  // (or near it). Measuring one off screen lays it out, and those are skipped while the chat is laid out (style.css,
  // content-visibility): a message coming into view is fitted then, if the chat's width changed since.
  let chatFitW = 0;
  const chatNear = new Set();
  const fitMsg = (m) => { if (m.__fitW !== chatFitW) { m.__fitW = chatFitW; fitWide(m); } };
  const chatIO = window.IntersectionObserver ? new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (e.isIntersecting) {
        chatNear.add(e.target);
        if (chatFitW) fitMsg(e.target);
        if (!chatLog.classList.contains('chat-resizing')) refigure([e.target]);
      } else chatNear.delete(e.target);
    }
  }, { root: chatLog, rootMargin: '400px 0px' }) : null;
  function chatWatch() {
    if (!chatIO) return;
    for (const m of chatNear) if (!m.isConnected) { chatNear.delete(m); chatIO.unobserve(m); }
    for (const m of chatLog.children) if (!m.__io) { m.__io = 1; m.__fitW = chatFitW; m.__figW = figRoom(); chatIO.observe(m); }
  }
  /** Charts and diagrams are drawn for the room they had (static/figures.js roomWidth: the chat's width less its
   *  margins, 300 to 760 px). The chat made narrower or wider by more than a tenth, they're drawn again: a chart
   *  shrunk to half its size had 6 px labels until a reload. Those on screen when a resize stops, the rest as they
   *  come into view; never during the drag. What you were reading stays where it was once they're drawn. */
  const figRoom = () => Math.max(300, Math.min(760, Math.round((chatLog.clientWidth || 0) - 64)));
  let figHold = null;  // the hold on your place while figures are drawn again (refigure)
  function refigure(msgs) {
    if (!window.RBVisuals || $('#chat').hidden || !chatLog.clientWidth) return;
    const room = figRoom(), redo = [];
    for (const m of msgs) {
      if (!m.isConnected || !m.__figW) continue;
      if (Math.abs(room - m.__figW) <= 0.1 * m.__figW) continue;
      m.__figW = room;
      const boxes = m.querySelectorAll('.md-visual-chart, .md-visual-diagram');
      if (boxes.length) redo.push([m, boxes]);
    }
    if (!redo.length) return;
    // One hold at a time. Figures of another message asked to be drawn again while a hold is on (a message coming
    // into view as the log settles) join it and its place: a second hold took its own place from the log as it
    // stood at that moment, which could be between a figure above growing and the first hold putting the view
    // back, and the two then pulled against each other until the first gave up (the view ended a figure's height
    // away from what you were reading, about one resize in seven with the chat's line heights of late 2026).
    const joined = figHold && figHold.since === chatUserAt ? figHold : null;
    const hold = joined || { a: !chatFollow ? chatAnchor() : null, since: chatUserAt, redo: [], still: 0, until: 0 };
    hold.until = performance.now() + 3000; hold.still = 0;
    hold.redo.push(...redo);
    for (const [m, boxes] of redo) {
      for (const box of boxes) {
        // a mermaid flowchart the app drew as a diagram is drawn again from the mermaid the answer holds
        const orig = box._rbOrig, code = box.querySelector(':scope > .md-visual-code code');
        const lang = orig ? orig.lang : box.classList.contains('md-visual-chart') ? 'chart' : 'diagram';
        const src = orig ? orig.src : code && code.textContent.trim();
        if (!src || !box.parentElement) continue;
        const pre = document.createElement('pre'), c = document.createElement('code');
        c.className = 'language-' + lang; c.textContent = src; pre.append(c);
        box.replaceWith(pre);
      }
      window.RBVisuals.draw(m);
    }
    // the figures draw a moment later (a task each, and a chart's drawing replaces its placeholder a frame after
    // that): your place is held each frame until the log has stayed still for a while, unless you scroll meanwhile
    if (joined) return;
    figHold = hold;
    let lastH = -1;
    const settle = () => {
      if (figHold !== hold) return;
      if (chatUserAt !== hold.since || !chatLog.isConnected) { figHold = null; return; }
      if (chatFollow) chatScroll(chatLog.scrollHeight);
      else if (hold.a) chatToAnchor(hold.a);
      const busy = hold.redo.some(([m]) => m.querySelector('.md-visual-wait, pre > code.language-chart, pre > code.language-diagram, pre > code.language-mermaid'));
      const hgt = chatLog.scrollHeight;
      hold.still = !busy && hgt === lastH ? hold.still + 1 : 0;
      lastH = hgt;
      if (hold.still < 12 && performance.now() < hold.until) requestAnimationFrame(settle);
      else figHold = null;
    };
    requestAnimationFrame(settle);
  }
  /** A resize (the window, or the chat's edge dragged) starting or stopping: while it lasts, messages off screen
   *  aren't laid out (style.css .chat-resizing); when it stops they are, once, and what you were reading stays
   *  where it was (or the end stays in view if you were there). */
  let resizingT = 0, resizingHeld = false, resizingAnchor = null, chatLastPlace = null, chatPlaceQ = 0;
  function chatResizing(on, held) {
    const root = chatLog;  // the class on the log: on the page's root it restyled every element of the page (WebKit)
    if (held !== undefined) resizingHeld = held;
    clearTimeout(resizingT);
    if (on) {
      if (!root.classList.contains('chat-resizing')) {
        // each message stands in at the height it has now. The browser's own remembered size isn't reliable (Chrome
        // can remember 0), and messages skipped at 0 px collapsed the log and lost your place mid-drag. Layout is
        // current here, so these reads cost nothing; once per resize, not per step.
        const hs = [];
        for (const m of root.children) hs.push(m.offsetHeight);
        let i = 0;
        for (const m of root.children) { const hh = hs[i++]; if (hh > 0) m.style.containIntrinsicSize = `auto ${hh}px`; }
        // where you're reading, taken now while everything is laid out (at the end, skipped messages made it drift)
        // (a drag takes it before anything moves; a window resize only now, after the first step, so the place last
        // seen while scrolling is the one)
        resizingAnchor = !$('#chat').hidden && !chatFollow ? (held ? chatAnchor() : chatLastPlace || chatAnchor()) : null;
        root.classList.add('chat-resizing');
      }
      if (!resizingHeld) resizingT = setTimeout(() => chatResizing(false), 250);
      return;
    }
    if (resizingHeld || !root.classList.contains('chat-resizing')) return;
    const open = !$('#chat').hidden;
    const a = open && !chatFollow ? (resizingAnchor || chatAnchor()) : null;
    resizingAnchor = null;
    root.classList.remove('chat-resizing');
    if (!open) return;
    if (chatFollow) chatScroll(chatLog.scrollHeight);
    else if (a) chatToAnchor(a);
    chatJumpShow();
    refigure(chatIO ? [...chatNear] : [...chatLog.children]);
  }
  // any window resize: the chat is laid out again on each step even when its own width stays the same
  window.addEventListener('resize', () => { if (!$('#chat').hidden) chatResizing(true); });
  // A narrow chat (560 px or less) rearranges its header and buttons (style.css .chat-narrow): a class set when
  // the width crosses that line. It was a container query, and WebKit restyled the whole chat (every equation)
  // on every pixel of a resize to check it.
  if (window.ResizeObserver) {
    const chatBox = $('#chat');
    new ResizeObserver((es) => {
      const w = es[es.length - 1].contentRect.width;
      if (w > 0) chatBox.classList.toggle('chat-narrow', w <= 560);
    }).observe(chatBox);
  }
  if (window.ResizeObserver) {
    let fitT = 0;
    new ResizeObserver(() => {
      const w = chatLog.clientWidth;
      if (w === chatFitW) return;
      if (chatFitW) chatResizing(true);  // the chat's width is changing (a window resize that moves it, a drag)
      chatFitW = w; cancelAnimationFrame(fitT);
      fitT = requestAnimationFrame(() => { if (chatIO) for (const m of chatNear) fitMsg(m); else fitWide(chatLog); });
    }).observe(chatLog);
  }
  // Follow the answer as it's written only while you're at the bottom: scroll up and the log stays where you
  // put it (no pull back down with each new line, nor when the answer finishes); scroll back to the bottom, or
  // click "Jump to latest", to follow again.
  // Only your own scrolling (wheel, touch, keys, dragging the scrollbar) changes that: the log growing or
  // shrinking as an answer is redrawn moves scrollTop too, and once counted as "back at the bottom", so the next
  // redraw pulled you down. A scrollbar drag counts for as long as the button is held (it used to count for
  // only 0.8 s after the press, so a slow drag up was undone by the next line of the answer).
  let chatFollow = true, chatTop = 0, chatUserAt = -1e9, chatDrag = false;
  const chatUser = () => { chatUserAt = performance.now(); chatSettle = null; chatPinning = false; };  // you scroll: it stops gliding to your message
  chatLog.addEventListener('wheel', (e) => { chatUser(); if (e.deltaY < 0) { chatFollow = false; chatJumpShow(); } }, { passive: true });
  for (const ev of ['touchmove', 'keydown']) chatLog.addEventListener(ev, chatUser, { passive: true });
  chatLog.addEventListener('pointerdown', () => { chatUser(); chatDrag = true; }, { passive: true });
  for (const ev of ['pointerup', 'pointercancel', 'blur']) window.addEventListener(ev, () => { if (chatDrag) { chatDrag = false; chatUser(); } }, { passive: true });
  // the log's own moves (following the bottom, keeping what you read in place) are told apart from yours
  let chatProg = NaN;
  function chatScroll(v) { chatLog.scrollTop = v; chatProg = chatLog.scrollTop; }
  chatLog.addEventListener('scroll', () => {
    const top = chatLog.scrollTop;
    const gap = chatLog.scrollHeight - top - chatLog.clientHeight;
    if (chatDrag || performance.now() - chatUserAt < 800) {
      if (chatDrag) chatUser();
      if (gap < 24 && top >= chatTop) chatFollow = true;
      else if (top < chatTop - 1) chatFollow = false;
    } else if (top < chatTop - 1 && gap > 24 && Math.abs(top - chatProg) >= 2) {
      // it moved up, the log didn't move it, and it isn't the log getting shorter at the bottom: that was you
      // (a way of scrolling that sends no wheel or key event, e.g. momentum or the scrollbar's arrows)
      chatFollow = false; chatSettle = null;
    }
    chatTop = top;
    chatJumpShow();
    // where you're reading, kept as you scroll (layout is clean then): a window resize, the chat's grip moved with
    // the keys, or the switch into the phone layout is only seen once the new width is laid out, and the place
    // measured then had already moved
    if (!chatPlaceQ && !chatLog.classList.contains('chat-resizing')) {
      chatPlaceQ = requestAnimationFrame(() => { chatPlaceQ = 0; chatLastPlace = !chatFollow ? chatAnchor() : null; });
    }
  }, { passive: true });
  // "Jump to latest": shown whenever you're not following and there is more below; one click follows again
  const chatJump = document.createElement('button');
  chatJump.type = 'button';
  chatJump.className = 'chat-jump';
  chatJump.hidden = true;
  chatJump.title = 'Jump to the latest (and follow the answer as it is written)';
  chatJump.setAttribute('aria-label', 'Jump to the latest');
  chatJump.innerHTML = '<svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 4.5v11"/><path d="M5.5 11 10 15.5 14.5 11"/></svg>';
  chatJump.addEventListener('click', () => { chatFollow = true; chatSettle = null; chatGlide(); });
  chatLog.insertAdjacentElement('afterend', chatJump);
  /** chatJumpShow, at most every 200 ms and outside the paint: reading the log's height right after a repaint of a
   *  streaming answer forced a layout of the whole log on every frame. */
  let jumpT = 0;
  function chatJumpSoon() { if (!jumpT) jumpT = setTimeout(() => { jumpT = 0; chatJumpShow(); }, 200); }
  function chatJumpShow() {
    const gap = chatLog.scrollHeight - chatLog.scrollTop - chatLog.clientHeight;
    const show = !chatFollow && gap > 80;
    if (chatJump.hidden === show) chatJump.hidden = !show;
    chatJump.classList.toggle('busy', show && !!S.chatBusy);
  }
  // Scrolled up to read: what you're reading stays put when the log is redrawn (an answer finishing) and while its
  // math and diagrams draw afterwards. Kept as the paragraph you're reading: the message's place in the
  // conversation (data-mi, so a banner or a queued message added above doesn't shift it onto your question), the
  // paragraph's place in the answer, and its distance from the log's top.
  let chatSettle = null, chatInstant = true;  // the first drawing of a conversation (opening it) goes straight to the end
  const BLOCKS = ':scope .msg-body > *, :scope .rs-live > *';
  function chatAnchor() {
    const top = chatLog.getBoundingClientRect().top;
    for (const m of chatLog.children) {
      const r = m.getBoundingClientRect();
      if (r.bottom <= top) continue;
      const mi = m.dataset.mi;
      if (mi === undefined) return { el: m, off: r.top - top };  // not a message (a banner): as it is
      const blocks = [...m.querySelectorAll(BLOCKS)];
      for (let j = 0; j < blocks.length; j++) {
        const b = blocks[j].getBoundingClientRect();
        if (b.bottom > top) return { mi, j, off: b.top - top };
      }
      return { mi, j: -1, off: r.top - top };
    }
    return null;
  }
  function chatToAnchor(a) {
    let el = a.el && a.el.isConnected ? a.el : null;
    if (!el && a.mi !== undefined) {
      const m = chatLog.querySelector(`:scope > [data-mi="${a.mi}"]`);
      if (!m) return;
      const blocks = a.j >= 0 ? m.querySelectorAll(BLOCKS) : [];
      el = (a.j >= 0 && blocks[Math.min(a.j, blocks.length - 1)]) || m;
    }
    if (!el) return;
    const d = el.getBoundingClientRect().top - chatLog.getBoundingClientRect().top - a.off;
    if (Math.abs(d) >= 1) { chatScroll(chatLog.scrollTop + d); chatTop = chatLog.scrollTop; }
  }
  // A figure that begins above the view and is drawn only now (chatHold waits 2.5 s for the drawings of a redraw, and
  // none is on when you scroll in an answer still being drawn): the log moves by as much as the figure grew, so the
  // lines under it stay where they are.
  chatLog.addEventListener('rb:figure-resized', (e) => {
    if (chatSettle || figHold || e.target.getBoundingClientRect().top >= chatLog.getBoundingClientRect().top) return;
    chatScroll(chatLog.scrollTop + e.detail.now - e.detail.was);
    chatTop = chatLog.scrollTop;
  });
  function chatHold(a) {
    if (!a || chatFollow) return;
    chatToAnchor(a);
    const until = performance.now() + 2500;  // drawings finish within that
    const hold = (chatSettle = { a });
    const tick = () => {
      if (chatSettle !== hold) return;
      if (chatFollow || performance.now() > until) { chatSettle = null; return; }
      chatToAnchor(a);
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }
  /** Paint the answer so far into its bubble without rebuilding what is already there: only the paragraphs
   *  that changed (usually just the last one) are replaced, so the math, tables and text above stay the same
   *  nodes and don't jump while you read them (each repaint used to re-render the whole answer, and the
   *  paragraphs above you moved as their math was laid out again). Returns the new nodes. */
  function patchLive(el, html) {
    const tpl = document.createElement('template');
    tpl.innerHTML = html;
    const next = [...tpl.content.childNodes];
    const cur = [...el.childNodes];
    const src = (n) => (n.nodeType === 1 ? n.outerHTML : n.textContent);
    let k = 0;
    while (k < cur.length && k < next.length && cur[k].__rbSrc !== undefined && cur[k].__rbSrc === src(next[k])) k++;
    for (let j = cur.length - 1; j >= k; j--) cur[j].remove();
    const fresh = next.slice(k);
    for (const n of fresh) n.__rbSrc = src(n);
    el.append(...fresh);
    return fresh;
  }
  /** Following the answer: glide to the bottom over a few frames instead of jumping there, so each new line
   *  slides into view (each line used to snap the log up by its height: 20-60 px a step). A shorter log is
   *  followed at once (nothing to glide). */
  let glideRAF = 0;
  function chatGlide() {
    if (glideRAF || !chatFollow) return;
    const step = () => {
      glideRAF = 0;
      if (!chatFollow) return;
      const cur = chatLog.scrollTop, d = chatLog.scrollHeight - chatLog.clientHeight - cur;
      if (d < -0.5) { chatScroll(chatLog.scrollHeight); return; }
      if (d <= 0.5) return;
      chatScroll(cur + Math.min(d, Math.max(1, d * (d > 400 ? 0.3 : 0.22))));  // a long way (Jump to latest) a bit faster
      chatJumpShow();
      glideRAF = requestAnimationFrame(step);
    };
    glideRAF = requestAnimationFrame(step);
  }
  // ---- Sending a message, as in Claude: the log glides until your message is at its top, and the answer is
  // then written below it with the view standing still (nothing follows it down; if it runs past the bottom,
  // "Jump to latest" appears, and from there it follows). The answer gets room to fill the rest of the view
  // (chatSpace, a min-height), so your message can reach the top even when the answer is short; the room stays
  // after it finishes (taking it away would shorten the log and move it) and goes with the next message.
  let chatPinning = false, pinRAF = 0, chatPinNext = false, chatSpace = null;
  /** Call before drawing a message you just sent (sendChat, static/research.js, static/novelty.js). */
  function chatSent() { chatFollow = false; chatSettle = null; chatPinNext = true; }
  function applySpace() {
    for (const el of $$(':scope > [data-space]', chatLog)) { if (!chatSpace || el.dataset.mi !== chatSpace.mi) { el.style.minHeight = ''; delete el.dataset.space; } }
    if (!chatSpace || chatSpace.thread !== S.chat) return;
    const el = chatLog.querySelector(`:scope > [data-mi="${chatSpace.mi}"]`);
    if (el) { el.style.minHeight = `${chatSpace.px}px`; el.dataset.space = '1'; }
  }
  function chatStartPin() {
    let ui = S.chat.length - 1;
    while (ui >= 0 && S.chat[ui].role !== 'user') ui--;
    const uEl = ui >= 0 && chatLog.querySelector(`:scope > [data-mi="${ui}"]`);
    if (!uEl) return;
    const cs = getComputedStyle(chatLog);
    const padT = parseFloat(cs.paddingTop) || 0, padB = parseFloat(cs.paddingBottom) || 0, gap = parseFloat(cs.rowGap) || 0;
    const last = S.chat.length - 1;
    chatSpace = last > ui ? { mi: String(last), thread: S.chat, px: Math.max(0, Math.ceil(chatLog.clientHeight - padT - padB - uEl.getBoundingClientRect().height - gap) + 1) } : null;  // a pixel to spare: the log scrolls in whole pixels and your message can sit a fraction of one lower
    applySpace();
    cancelAnimationFrame(pinRAF);
    chatPinning = true;
    // by the clock, not by the frame: a frame covers what a 60 a second screen would have covered in the time since
    // the last one (0.22 of the way left each 1/60 s, at least a pixel), so the glide takes the same half second
    // on a computer that draws slowly. Counted in frames it took as many frames there as anywhere (25 or so: 3 s
    // at 8 frames a second), and was still moving the log when the answer's first words were written.
    let pinAt = performance.now();
    const step = () => {
      pinRAF = 0;
      if (!chatPinning) return;
      const now = performance.now(), f = Math.max(1, (now - pinAt) / (1000 / 60));
      pinAt = now;
      const el = chatLog.querySelector(`:scope > [data-mi="${ui}"]`);
      if (!el) { chatPinning = false; return; }
      const want = Math.min(chatLog.scrollHeight - chatLog.clientHeight,
        chatLog.scrollTop + el.getBoundingClientRect().top - chatLog.getBoundingClientRect().top - padT);
      const d = want - chatLog.scrollTop;
      if (Math.abs(d) <= 0.5) { chatPinning = false; chatTop = chatLog.scrollTop; chatJumpShow(); return; }
      chatScroll(chatLog.scrollTop + Math.sign(d) * Math.min(Math.abs(d), Math.max(f, Math.abs(d) * (1 - Math.pow(0.78, f)))));
      chatTop = chatLog.scrollTop;
      chatJumpShow();
      pinRAF = requestAnimationFrame(step);
    };
    pinRAF = requestAnimationFrame(step);
  }
  /** Change the log with fn(), then follow the bottom, or keep what you're reading where it was. */
  function chatKeep(fn) {
    const a = chatFollow || chatPinning ? null : chatAnchor();  // gliding to your message: it is moving the log itself
    fn();
    if (chatFollow) chatGlide();
    else if (a) chatToAnchor(a);
    chatJumpShow();
  }
  // ---- The live answer, block by block. Markdown is cut into its top-level blocks (blank lines outside code
  // fences and display math; a list keeps its items together). Finished blocks are rendered once (KaTeX and all)
  // and their nodes kept; only the block still being written is rendered again on each paint. Rendering and
  // comparing the whole answer on every frame (and measuring the log after each change) made streaming stutter
  // once answers got long.
  const mdCacheMap = new Map();
  function mdCached(src) {
    let html = mdCacheMap.get(src);
    if (html === undefined) {
      html = renderMD(src);
      if (!html.includes('class="le-held"')) mdCacheMap.set(src, html);  // (one waiting for its click is asked for anew)
      if (mdCacheMap.size > 600) mdCacheMap.delete(mdCacheMap.keys().next().value);
    }
    return html;
  }
  const LIST_RE = /^\s{0,3}(?:[-*+]|\d+[.)])\s/;
  /** Whether a block's text leaves something open that the renderer (static/latex-editor.js render, then marked)
   *  would carry past the next blank line: an inline code span, $$ or \[ \( math, or an HTML block (<pre>,
   *  <script>, <style>, <textarea>, a comment) that runs until its closing tag. The same replacements, in the same
   *  order, as the renderer, so a block that is closed here is closed there. */
  function mdOpen(prose) {
    const { codeSpans, upTo } = window.LatexEditor;
    let s = codeSpans(prose, () => '');
    if (s.includes('`')) return true;
    s = s.replace(/\$\$([\s\S]+?)\$\$/g, '');
    if (s.includes('$$')) return true;
    s = upTo(s, '\\]', /\\\[([\s\S]+?)\\\]/g, '');
    if (s.includes('\\[')) return true;
    s = upTo(s, '\\)', /\\\(([\s\S]+?)\\\)/g, '');
    if (s.includes('\\(')) return true;
    if (s.lastIndexOf('<!--') > s.lastIndexOf('-->')) return true;
    for (const tag of ['pre', 'script', 'style', 'textarea']) {
      const o = (s.match(new RegExp(`<${tag}[\\s>]`, 'gi')) || []).length, c = (s.match(new RegExp(`</${tag}>`, 'gi')) || []).length;
      if (o > c) return true;
    }
    return false;
  }
  /** The answer's top-level blocks, each rendering exactly as it does inside the whole answer: cut only at a blank
   *  line where nothing is open (a code fence, by the renderer's own rule: closed only by a line holding the same
   *  fence alone; or anything mdOpen finds). Joining two blocks is always safe, so anything in doubt stays joined:
   *  an indented line, and a list item after a list, carry on the block before them (a loose list stays one list).
   *  So does the rest of a text in which something stays open so long that this has read READ characters for it. */
  function mdBlocks(src) {
    src = String(src || '');
    // raw HTML blocks and reference-style link definitions reach across blocks in ways not worth mirroring (and
    // answers hardly ever hold them): such an answer is one block, rendered whole as before
    if (/<(?:\/?(?:pre|script|style|textarea|div|table|details)\b|!--)/i.test(src) || /^ {0,3}\[[^\]]+\]:/m.test(src)) return src.trim() ? [src] : [];
    const lines = src.replace(/\r\n?/g, '\n').split('\n');
    const out = [], READ = 2e7;
    let cur = [], prose = [], gap = [], fence = null, fenceBody = false, read = 0;
    const open = () => { if (read > READ) return true; const s = prose.join('\n'); read += s.length; return mdOpen(s); };
    const flush = () => { if (cur.length) { out.push({ lines: cur, prose }); cur = []; prose = []; } };
    for (const line of lines) {
      if (fence) {
        cur.push(line);
        // the renderer's fence pattern needs a line of body first: a close right after the opener doesn't close
        if (fenceBody && fence.test(line)) fence = null;
        fenceBody = true;
        continue;
      }
      if (!line.trim()) {
        if (cur.length && !open()) { flush(); gap = []; }
        if (cur.length) cur.push(line); else gap.push(line);
        continue;
      }
      if (!cur.length && out.length && (/^[ \t]/.test(line) || (LIST_RE.test(line) && out[out.length - 1].lines.some((l) => LIST_RE.test(l))))) {
        const prev = out.pop();
        cur = prev.lines.concat(gap); prose = prev.prose;
      }
      gap = [];
      cur.push(line);
      const f = line.match(/^[ \t]*(`{3,}|~{3,})/);
      if (f) { fence = new RegExp(`^[ \\t]*${f[1]}[ \\t]*$`); fenceBody = false; }
      else prose.push(line);
    }
    flush();
    return out.map((b) => b.lines.join('\n'));
  }
  /** A finished answer, from the blocks already rendered while it streamed (only new ones are rendered now): the
   *  final redraw of a long answer was one long task. Identical to renderMD (mdBlocks cuts only where that holds). */
  function renderAnswerMD(src) {
    return mdBlocks(src).map(mdCached).join('\n');
  }
  /** Words just written come in softly (style.css .rb-new, a short fade): the block being written is drawn again
   *  on every repaint, so each stretch of new text is wrapped with the moment it first showed and its fade carries
   *  on from there (a negative animation-delay) instead of starting over. `f` is what the block showed before
   *  ({len, marks: [from, to, when]}, counted in characters of text; an equation or a drawing counts as one).
   *  Nothing is wrapped with reduced motion, and nothing runs once the answer is finished (it is drawn plain). */
  const SOFT_MS = 300;
  const calmQ = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  // How long the frames of an answer being written take on this computer (a running mean of the last few). Where
  // they take over 50 ms (a computer that draws slowly, or a busy one), new words are shown plain: a 0.3 s fade is
  // three or four such frames, not a fade, and wrapping every stretch of new text and animating it was more work
  // for each of them (frames of 110 to 116 ms where they were under 90, on the Linux build's WebKit, which draws
  // without a graphics card). It comes back when frames are under 34 ms again.
  let liveMs = 16, liveSlow = false;
  function liveFrame(ms) {
    liveMs += (Math.min(ms, 400) - liveMs) * 0.25;
    liveSlow = liveSlow ? liveMs > 34 : liveMs > 50;
  }
  function softNew(root, f, now) {
    if (calmQ && calmQ.matches) return null;
    f = f || { len: 0, marks: [] };
    const parts = [];
    let len = 0;
    const visit = (n) => {
      for (let c = n.firstChild; c; c = c.nextSibling) {
        if (c.nodeType === 3) { if (/\S/.test(c.data)) parts.push([c, len]); len += c.data.length; }
        else if (c.nodeType === 1) {
          if (c.classList.contains('katex') || c.localName === 'svg' || c.localName === 'img') { parts.push([c, len]); len += 1; }
          else visit(c);
        }
      }
    };
    visit(root);
    if (liveSlow) return { len, marks: [] };  // plain, and what is there now is not new when the fade comes back
    if (len > f.len) f.marks.push([f.len, len, now]);
    f.len = len;
    f.marks = f.marks.filter((m) => now - m[2] < SOFT_MS);
    if (!f.marks.length) return f;
    const soft = (t) => { const sp = document.createElement('span'); sp.className = 'rb-new'; sp.style.animationDelay = `-${Math.round(now - t)}ms`; return sp; };
    for (const [node, start] of parts) {
      if (node.nodeType === 1) {
        const m = f.marks.find((x) => start >= x[0] && start < x[1]);
        if (m) { node.classList.add('rb-new'); node.style.animationDelay = `-${Math.round(now - m[2])}ms`; }
        continue;
      }
      const L = node.data.length;
      for (let c = f.marks.length - 1; c >= 0; c--) {  // from the end, so the offsets before it still hold
        const a = Math.max(f.marks[c][0], start) - start, b = Math.min(f.marks[c][1], start + L) - start;
        if (a >= b) continue;
        const mid = a ? node.splitText(a) : node;
        if (b - a < mid.data.length) mid.splitText(b - a);
        if (!/\S/.test(mid.data)) continue;
        const sp = soft(f.marks[c][2]);
        mid.replaceWith(sp);
        sp.append(mid);
        if (!a) break;  // the node itself went into the span: nothing is left before it
      }
    }
    return f;
  }
  /** One live repaint from the answer's Markdown: only the blocks that changed (normally the last) are rendered
   *  and swapped in; the log is measured only when something at or above what you're reading changed. */
  function paintLiveMD(el, md) {
    const a = chatFollow || chatPinning ? null : chatAnchor();
    // a page being written is brought up to date in place (static/pages.js liveKeep): its preview is never rebuilt
    if (window.RBPages && window.RBPages.liveKeep && window.RBPages.liveKeep(el, md)) { if (chatFollow) chatGlide(); else if (a) chatToAnchor(a); chatJumpSoon(); return; }
    const blocks = mdBlocks(md);
    let st = el.__md;
    if (!st) { el.replaceChildren(); st = el.__md = []; }
    let k = 0;
    while (k < st.length && k < blocks.length - 1 && !st[k].tail && st[k].src === blocks[k]) k++;
    let kept = 0;
    for (let i = 0; i < k; i++) kept += st[i].els;
    // a table being written that is already as small as it gets keeps that size as it grows (its width only grows):
    // not measured again at full size on every repaint
    const was = st.length && st[st.length - 1].tail ? st[st.length - 1].nodes.find((n) => n.nodeType === 1 && n.classList.contains('md-table')) : null;
    const wasT = was && was.querySelector('table'), small = wasT && wasT.style.fontSize === '75%' ? wasT.__natW : undefined, wasAt = st.length - 1;
    const fades = [], now = performance.now();
    for (let i = st.length - 1; i >= k; i--) { fades[i] = st[i].fade; for (const n of st[i].nodes) n.remove(); }
    st.length = k;
    let wide = false;
    for (let i = k; i < blocks.length; i++) {
      const tail = i === blocks.length - 1;
      const tpl = document.createElement('template');
      tpl.innerHTML = tail ? partialMD(blocks[i]) : mdCached(blocks[i]);
      // a figure's placeholder goes in before the block's nodes are kept: put in afterwards (in the page), it took
      // the place of the <pre> the block's record held, so the next repaint removed only that detached <pre> and a
      // figure being written left one more placeholder behind on every repaint (dozens of boxes for two figures)
      if (tpl.content.querySelector('pre')) drawLater(tpl.content);
      if (!wide && tpl.content.querySelector('table, .katex-display')) wide = true;
      const fade = softNew(tpl.content, fades[i], now);
      const nodes = [...tpl.content.childNodes];
      if (tail && small !== undefined && i === wasAt) {
        const box = nodes.find((n) => n.nodeType === 1 && n.classList.contains('md-table')), t = box && box.querySelector('table');
        if (t) { t.__natW = small; t.style.fontSize = '75%'; }
      }
      el.append(...nodes);
      st.push({ src: blocks[i], nodes, tail, fade, els: nodes.filter((n) => n.nodeType === 1).length });
    }
    // citations are numbers from the first word (not boxes that turn into numbers when the answer ends)
    const lm = el.closest('[data-mi]');
    if (lm) numberCitations(lm, S.chat[Number(lm.dataset.mi)]);
    // a wide table or equation is fitted to the chat as it is written (fitted only once the answer was finished, or
    // when a font happened to arrive, it shrank then and everything under it moved up)
    if (wide) fitWide(el);
    if (chatFollow) chatGlide();
    else if (a) {
      // what you're reading moves only if something above it changed: a paragraph of this answer at or after
      // the first one redrawn, or a banner (not a message)
      const live = el.closest('[data-mi]');
      if (a.el || (live && a.mi === live.dataset.mi && a.j >= kept)) chatToAnchor(a);
    }
    chatJumpSoon();
  }
  /** One live repaint: patch, draw what's new, then follow the bottom or hold what you're reading. */
  function paintLive(el, html) {
    const a = chatFollow || chatPinning ? null : chatAnchor();  // gliding to your message: it is moving the log itself
    const fresh = patchLive(el, html);
    if (fresh.length) drawLater(el);
    if (chatFollow) chatGlide();
    else if (a) chatToAnchor(a);
    chatJumpShow();
  }
  function openChat(opts) {
    // opts.place: open where you were reading (static/mobile.js, the window narrowing into the phone layout), not
    // at the end
    const place = opts && opts.place && (opts.place.mi !== undefined || opts.place.el) ? opts.place : null;
    $('#chat').hidden = false;
    document.body.classList.add('chat-open');
    restoreChat(chatKey());
    renderChatScope();  // the scope switch shows where you are as soon as it opens
    chatInstant = !place; chatFollow = !place; chatPinning = false;
    renderChat();
    if (place) { chatHold(place); chatLastPlace = place; resizingAnchor = resizingAnchor && place; }  // held while it draws
    fitChatInput();  // a question kept from last time was put in the box while the chat was closed
    setTimeout(() => $('#chat-input').focus({ preventScroll: true }), 0);
  }
  /** the question box is as tall as what is in it, up to 160 px */
  function fitChatInput() { const t = $('#chat-input'); if (!t.value) return; t.style.height = 'auto'; t.style.height = Math.min(160, t.scrollHeight + 2) + 'px'; }
  function closeChat() { $('#chat').hidden = true; document.body.classList.remove('chat-open'); }
  /** Switch the chat to talk about one paper (id) or back to the whole library (null). Each scope keeps its
   *  own conversation. */
  // a paper's conversation is kept in localStorage, with its library, shared with the PDF viewer's Ask tab
  const paperKey = (id) => Drafts.at(`paperChat.${id}`);
  const PAPER_THREAD_MAX = 40;
  /** A conversation kept by an older version, which sent the app's own follow-up ("Here is what you asked to
   *  read: ...") as a message of yours: that message goes, and the answer after it takes the place of the one
   *  before, with a note of what was read (the same as app/chats.py tidy). */
  const ROUND_RE = /^Here is what you asked to (?:read: ([^\n]{1,500})|see from the paper)\.$/;
  function tidyRounds(msgs) {
    const out = [];
    let note = null;
    for (const m of msgs || []) {
      const prev = out[out.length - 1];
      const r = m && m.role === 'user' && prev && prev.role === 'assistant' ? ROUND_RE.exec(String(m.content || '').trim()) : null;
      if (r) {
        note = r[1] ? `Read ${r[1].replace(/\s+/g, ' ')}` : 'Looked at pages of the paper';
        continue;
      }
      if (note && m && m.role === 'assistant' && prev && prev.role === 'assistant') {
        out[out.length - 1] = { ...m, notes: [...(prev.notes || []), note, ...(m.notes || [])].slice(0, 6),
          content: String(m.content || '').trim() ? m.content : prev.content };
        note = null;
        continue;
      }
      note = null;
      if (m) out.push(m);
    }
    return out;
  }
  function loadPaperThread(id) {
    try {
      const t = Drafts.thread(id);
      if (t) {
        // a message that was here already stays the one it was: what is drawn of it, and an edit of it, goes on
        const had = (S.chatThreads[id] || []).filter((m) => !m.pending && !m.error);
        return S.chatThreads[id] = tidyRounds(t).map((m) => {
          const i = had.findIndex((x) => sameMsg(x, m)), was = i < 0 ? null : had.splice(i, 1)[0];
          if (!was) return { ...m, passages: [] };
          delete was.failed;
          return Object.assign(was, m);
        });
      }
    } catch { /* storage unavailable */ }
    return S.chatThreads[id] || [];
  }
  function savePaperThread(id, thread) {
    S.chatThreads[id] = thread;
    const more = Drafts.others(id, thread, answerIn());
    if (more === null) { RB.later(chatLog, catchUp); return; }
    if (more) {  // asked beside its PDF meanwhile
      for (const m of thread) if (!m.passages) m.passages = [];
      if (thread === S.chat) queueMicrotask(renderChat);
    }
    const keep = thread.filter((m) => !m.pending && !m.error).slice(-PAPER_THREAD_MAX)
      .map((m) => ({ role: m.role, content: m.content, ...(m.sel ? { sel: m.sel } : {}), ...(m.sources ? { sources: m.sources } : {}), ...(m.views ? { views: m.views } : {}), ...(m.given ? { given: m.given } : {}),
        ...(m.regionEdit ? { regionEdit: m.regionEdit } : {}), ...(m.citecheck ? { citecheck: m.citecheck } : {}),
        ...(m.cut ? { cut: true } : {}), ...(m.stopped ? { stopped: true } : {}), ...((m.notes || []).length ? { notes: m.notes } : {}), ...(m.withheld ? { withheld: m.withheld } : {}), ...(m.sent ? { sent: m.sent } : {}), ...(m.left_out ? { left_out: m.left_out } : {}), ...(m.week ? { week: m.week } : {}), ...(m.weeks ? { weeks: m.weeks } : {}),
        ...((m.images || []).length || m.imagesDropped ? { imagesDropped: (m.images || []).length || m.imagesDropped } : {}) }));  // images: only how many
    if (!Drafts.lib) return;
    if (keep.length) Drafts.keepThread(id, keep);
    else try { localStorage.removeItem(paperKey(id)); } catch { /* storage unavailable */ }
  }
  window.addEventListener('storage', (e) => {
    if (S.chatPaper && !S.chatBusy && e.key === paperKey(S.chatPaper.id) && !RB.later(chatLog, catchUp)) { S.chat = loadPaperThread(S.chatPaper.id); renderChat(); }
  });
  /** You left the box of an answer you were in: what another window did to the conversation meanwhile is shown. */
  function catchUp() {
    if (S.chatPaper && !S.chatBusy && !(Drafts.thread(S.chatPaper.id) || []).length) {  // a new conversation was begun there, and nothing was typed here since
      S.chat = loadPaperThread(S.chatPaper.id); renderChat(); return;
    }
    if (S.chatPaper) savePaperThread(S.chatPaper.id, S.chat);
    persistChat(); renderChat();
  }
  /** What an earlier version kept of this paper's conversation, not known of which library: asked about (static/drafts.js). */
  async function askBefore(id) {
    await Drafts.ready;
    const b = await Drafts.before(id);
    await restoring;
    if (!b || !b.more.length || !S.chatPaper || S.chatPaper.id !== id || askBefore.on === id) return;
    askBefore.on = id;
    const el = toast(Drafts.whose(b), 'info', { ms: 30000, action: { label: 'Add to this library', fn: () => {
      if (S.chatBusy || !S.chatPaper || S.chatPaper.id !== id) { toast('Open the chat about this paper when no answer is being written: it asks again there.', 'info'); return; }
      S.chat = Drafts.take(id, b, S.chat).map((m) => ({ ...m, passages: m.passages || [] }));
      savePaperThread(id, S.chat); persistChat(); renderChat();
    } }, also: { label: 'Of another library', fn: () => Drafts.settle(id) } });
    if (el) new MutationObserver((_, o) => { if (!el.isConnected) { askBefore.on = ''; o.disconnect(); } }).observe(el.parentNode, { childList: true });
  }
  // ---------- remembered conversations (app/chats.py): one per scope, kept with the library ----------
  /** What the current conversation is about, as a key: library, paper-<id>, topics-<slug>+<slug>. */
  function chatKey() {
    if (S.chatGeneral) return 'general';
    if (S.chatPaper) return `paper-${S.chatPaper.id}`;
    if (S.chatTopics && S.chatTopics.length) return 'topics-' + S.chatTopics.map((t) => t.slug).sort().join('+');
    return 'library';
  }
  function chatTitle() {
    if (S.chatGeneral) return 'General';
    if (S.chatPaper) return S.chatPaper.title;
    if (S.chatTopics && S.chatTopics.length) return S.chatTopics.map((t) => t.name).join(', ');
    return 'Whole library';
  }
  // a novelty check (static/novelty.js) is kept once it has started: its run id brings the report back. A question is kept
  // from the moment it is asked, with or without an answer (unanswered)
  const kept = (thread) => thread.filter((m) => !m.pending && !m.error && m.mode !== 'research' && !(m.mode === 'novelty' && !m.novelty));
  /** A question that nothing follows: the app stopped or the window was closed while its answer was written, or it failed. */
  const unanswered = (m) => { const next = S.chat[S.chat.indexOf(m) + 1]; return m.role === 'user' && (m.failed || !next || next.role === 'user'); };
  // questions asked here that are not yet saved with their conversation: until they are, they stay with what is being typed
  const asked = new Set();
  /** What is in the box, the questions waiting for their turn and those not saved yet, kept in this browser (Drafts). */
  function keepBox() { const text = [...asked, ...S.chatQueue, $('#chat-input').value].filter((x) => x.trim()).join('\n\n'); Drafts.set('chat', text ? { text } : null); }
  /** A question and what was drawn under it go out of the conversation: back into the box, or to be asked again. */
  function takeOut(i, n = 2) {
    if (i < 0) return;  // (another conversation is open by now)
    for (const m of S.chat.splice(i, n)) asked.delete(m.content);
    if (S.chatPaper) savePaperThread(S.chatPaper.id, S.chat);
  }
  /** Tells the other windows that the question asked here has its answer, or gets none: its conversation is saved. */
  let answered = null;
  function answerSaved() {
    const over = answered;
    answered = null;
    if (over) chatSaving.then(over).then(() => { if (S.chat.some(unanswered)) renderChat(); });
  }
  /** A question that nothing follows here: null while that is not known, else what is said of it. One that is being answered
   *  in another window is not asked again here; its answer is shown once it is saved. */
  const noAnswer = (m) => ({ true: 'It is being answered in another window.', false: 'No answer was saved.' })[Drafts.elsewhere(chatKey(), m.content, async (over) => {
    if (over) await takeAnswers(chatKey());  // (its window was closed with it)
    if (over && !S.chatBusy && S.chat.includes(m)) persistChat().then(renderChat); else renderChat();
  })] || null;
  /** The question just put in the conversation is saved with it, not only once it is answered. A conversation that is still
   *  being fetched, to be shown or put away, goes first (restoreChat). */
  function saveAsked(question) {
    asked.add(question); keepBox();
    const thread = S.chat, key = chatKey(), title = chatTitle();
    if (answered) answered();
    answered = Drafts.answering(key, question);
    if (S.chatPaper) savePaperThread(S.chatPaper.id, thread);
    restoring.then(() => { if (S.chat === thread) persistChat(key, thread, title); });
  }
  const keepable = (thread) => kept(thread)
    .map((m) => ({ role: m.role, content: m.content, ...(m.sel ? { sel: m.sel } : {}), ...(m.sources ? { sources: m.sources } : {}), ...(m.views ? { views: m.views } : {}), ...(m.given ? { given: m.given } : {}), ...(m.novelty ? { novelty: m.novelty } : {}), ...(m.intent ? { intent: m.intent } : {}), ...(m.make ? { make: m.make } : {}),
      ...(m.regionEdit ? { regionEdit: m.regionEdit } : {}),  // Apply or Dismiss on its region changes (static/regionedit.js)
      ...(m.deep ? { deep: m.deep } : {}),  // a deep research run it suggests (deepOffer)
      ...(m.citecheck ? { citecheck: m.citecheck } : {}),  // citations that could not be confirmed (static/citecheck.js)
      ...(m.pin ? { pin: { b: m.pin.b | 0 } } : {}),  // a part of it you pinned (paintChatMarks)
      ...(m.cut ? { cut: true } : {}), ...(m.stopped ? { stopped: true } : {}), ...((m.notes || []).length ? { notes: m.notes } : {}), ...(m.withheld ? { withheld: m.withheld } : {}), ...(m.sent ? { sent: m.sent } : {}), ...(m.left_out ? { left_out: m.left_out } : {}), ...(m.week ? { week: m.week } : {}), ...(m.weeks ? { weeks: m.weeks } : {}),
      ...((m.images || []).length || m.imagesDropped ? { imagesDropped: (m.images || []).length || m.imagesDropped } : {}) }));
  // answers shown here that are not yet saved with their conversation, kept in this browser until they are (Drafts): the
  // window can be closed the moment an answer is there, or a letter is typed in its slides. conversation -> [{msg, question,
  // answer, instead, fresh, title}]
  const answers = new Map();
  function setAnswers(key, list) {
    if (list.length) answers.set(key, list); else if (!answers.delete(key)) return;
    Drafts.set('answer.' + key, list.length ? { list: list.map(({ msg, ...x }) => x) } : null);
  }
  /** `fields`: the answer to q, which `msg` shows; instead: the answer it takes the place of (a round of it, sendChat). */
  function keepAnswer(q, msg, fields, instead = '') {
    const key = chatKey(), list = answers.get(key) || [], had = list.find((x) => x.msg === msg);
    const [question, answer] = keepable([q, { ...fields, role: 'assistant' }]);
    if (!answer || !answer.content.trim()) return;
    const fresh = asked.has(q.content) || !!(had && had.fresh);  // the question is not saved either
    setAnswers(key, [...list.filter((x) => x !== had), { msg, question, answer, instead, fresh, title: chatTitle() }]);
    if (Drafts.get(Drafts.own('answer.' + key)) && asked.delete(q.content)) keepBox();  // it is kept with its answer now, not in the box
  }
  // an answer edited here -> what the library can have of it: the text saved last, and those sent since
  const savedAs = new WeakMap();
  /** An answer was edited, which said `was` before. */
  function keepEdit(key, thread, m, was) {
    const q = thread.slice(0, thread.indexOf(m)).reverse().find((x) => x.role === 'user'), list = answers.get(key) || [], had = list.find((x) => x.msg === m);
    const [question, answer] = q ? keepable([q, m]) : [];
    if (!answer) return;
    if (!savedAs.has(m)) savedAs.set(m, [was, ...(had && had.instead ? [had.instead] : [])]);
    const alike = kept(thread).filter((x) => sameMsg(x, q)), turn = [alike.indexOf(q), alike.length];  // (the same words can be asked twice)
    setAnswers(key, [...list.filter((x) => x !== had), { msg: m, question, answer, instead: savedAs.get(m), turn, fresh: !!(had && had.fresh), title: had ? had.title : thread === S.chat ? chatTitle() : '' }]);
  }
  /** The conversation is being sent. */
  function answersSent(key, sent) {
    for (const [m, text] of sent) { const t = savedAs.get(m); if (t && !t.includes(text)) savedAs.set(m, [t[0], ...t.slice(1).slice(-2), text]); }
    const list = answers.get(key) || [];
    if (list.some((x) => savedAs.has(x.msg))) setAnswers(key, list.map((x) => ({ ...x, instead: savedAs.get(x.msg) || x.instead })));
  }
  /** What was just saved of a conversation is kept here no longer. */
  function answersSaved(key, mine, sent) {
    for (const [m, text] of sent) if (savedAs.has(m)) savedAs.set(m, [text]);
    const has = (m) => mine.some((x) => x.role === m.role && x.content === m.content);
    setAnswers(key, (answers.get(key) || []).filter((x) => !has(x.answer)).map((x) => ({ ...x, instead: savedAs.get(x.msg) || x.instead, fresh: x.fresh && !has(x.question) })));
  }
  /** Answers that closed windows left of a conversation go into it, each under its question (app/chats.py add_answer).
   *  Whether there were any. */
  async function takeAnswers(key) {
    await Drafts.ready;
    let any = false;
    for (const [name, d] of await Drafts.left('answer.' + key)) {
      if (name === Drafts.own('answer.' + key)) continue;  // (shown here, and being saved)
      try {
        for (const x of d.list) any = (await api('POST', `/api/chats/${encodeURIComponent(key)}/answer`, x)).added || any;
        Drafts.drop(name);
      } catch (e) { console.warn('could not save an answer of a closed window', e); }  // (the next time)
    }
    return any;
  }
  // images aren't kept with a saved conversation (only how many there were): "[2 images attached]"
  function imagesNote(n) { return `${n} image${n === 1 ? '' : 's'} attached`; }
  /** Save the conversation with the library (older turns are condensed there, see app/chats.py). */
  const chatSeen = {};  // key -> the marks of the messages the server last gave this window (app/chats.py merge)
  let chatSaveErr = '', chatSaving = Promise.resolve();
  let chatLeft = null;  // saves the conversation that could not be saved, once research brain is there again (loadStatus)
  function persistChat(key = chatKey(), thread = S.chat, title = chatTitle()) {
    S.chatThreads[key] = thread;
    let mine = [], sent;
    // as it is once the save before this one is done, which can bring what another window said, and once it is known what the
    // library has of it (restoreChat): what it had already would count as said in another window
    return chatSaving = chatSaving.then(() => restoring).then(() => {
        mine = keepable(thread); sent = new Map(kept(thread).map((m) => [m, m.content]));
        answersSent(key, sent);
        return api('PUT', `/api/chats/${encodeURIComponent(key)}`, { messages: mine, title, seen: chatSeen[key] || [], library: Drafts.lib });
      })
      .then((d) => {
        chatSaveErr = ''; chatLeft = null;
        unsay(CHAT_UNSAVED);
        if (key === chatKey()) S.chatSummarised = !!d.summary;
        const here = S.chatThreads[key] === thread;
        if (!d.merged) chatSeen[key] = d.seen;
        else if (here && !staysHere(thread, d.merged, sent)) { chatSeen[key] = d.seen; takeMerged(thread, d.merged, sent); }
        else {  // what the other window said comes with the next save: until then it is not something this one has seen
          const has = (m) => [...sent].some(([x, was]) => sameMsg({ ...x, content: was }, m));
          chatSeen[key] = [...(chatSeen[key] || []), ...d.seen.filter((_, i) => has(d.messages[i]))];
          if (here && !RB.later(chatLog, catchUp)) persistChat(key, thread, title);
        }
        if (mine.filter((m) => asked.delete(m.content)).length) keepBox();
        answersSaved(key, mine, sent);
        return true;
      })
      .catch((e) => {
        console.warn('could not save the conversation', e);
        chatLeft = mine.length ? () => { if (thread === S.chat && !S.chatBusy) persistChat(key, thread, title); else if (thread !== S.chat) chatLeft = null; } : null;
        // (research brain is not there: a question that goes unanswered says so in the conversation)
        if (!e.status && (S.chatBusy || (S.chat.length && S.chat[S.chat.length - 1].error))) return;
        const told = chatSaveErr === e.message;
        chatSaveErr = e.message;
        if (!told) toastErr(e, mine.length ? CHAT_UNSAVED : 'The conversation kept here before was not put away');
      });
  }
  const sameMsg = (a, b) => a.role === b.role && String(a.content || '').trim() === String(b.content || '').trim();
  /** Another window has a newer version of an answer that was edited here since it was sent, or that you are in a box of:
   *  this one stays as it is. */
  function staysHere(thread, all, sent) {
    const at = answerIn();
    return thread.some((m) => sent.has(m) && (m === at || m.content !== sent.get(m)) && !all.some((x) => sameMsg({ ...m, content: sent.get(m) }, x)));
  }
  /** Another window went on with this conversation: what was said there is shown here too, each message once. */
  function takeMerged(thread, all, sent) {
    const mine = thread.slice(), had = mine.length;
    const now = mine.findIndex((m) => m.pending), q = now > 0 ? mine[now - 1] : null;  // being answered: the two stay together
    const next = all.map((m) => {
      const i = mine.findIndex((x) => sameMsg(sent.has(x) ? { ...x, content: sent.get(x) } : x, m));  // (edited here since it was sent)
      if (i < 0) return { ...m, passages: [] };
      for (const k of ['pin', 'regionEdit']) if (m[k]) mine[i][k] = m[k]; else delete mine[i][k];  // done to it there (app/chats.py DONE_TO)
      return mine.splice(i, 1)[0];
    });
    thread.splice(0, thread.length, ...next, ...mine.filter((m) => !sent.has(m)));  // (one just asked, or never kept)
    const at = q ? thread.indexOf(q) : -1;
    if (at >= 0) { thread.splice(at, 1); thread.splice(thread.findIndex((m) => m.pending), 0, q); }
    if (thread !== S.chat) return;
    if (S.chatPaper) savePaperThread(S.chatPaper.id, S.chat);
    renderChat();
    const twice = thread.some((m, i) => i && m.role === 'assistant' && thread[i - 1].role === 'assistant' && sent.has(m) !== sent.has(thread[i - 1]));
    if (thread.length > had) toast(twice ? 'This answer was changed in another window too. Both versions are here now, one under the other.'
      : 'This conversation went on in another window. What was said there is here now too.', 'info');
  }
  /** The remembered conversation for a key: this session's copy, else the one kept with the library when it was
   *  used in the last hour (you closed the app and came back: it goes on). One left longer ago is put away in Past
   *  chats and the chat opens on a new conversation (it opened on whatever was last asked, however long ago: "a
   *  random chat"). One picked in Past chats opens however old it is (chatPicked). A paper keeps its conversation. */
  const CHAT_RECENT_S = 3600;
  let chatPicked = '', restoring = Promise.resolve();
  const restoreChat = (key) => { const p = restoreNow(key); restoring = Promise.all([restoring, p]); return p; };
  async function restoreNow(key) {
    if (S.chatThreads[key] && S.chatThreads[key].length) return;
    const gen = S.chatGen || 0;
    try {
      const late = await takeAnswers(key);
      const d = await api('GET', `/api/chats/${encodeURIComponent(key)}`);
      const stale = key !== chatPicked && !key.startsWith('paper-') && d.updated && Date.now() / 1000 - d.updated > CHAT_RECENT_S;
      if (stale && d.messages && d.messages.length) { await api('POST', `/api/chats/${encodeURIComponent(key)}/put-away`); return; }
      // the conversation changed meanwhile (a question sent, New chat, the current one deleted or another opened):
      // it stays as it is. A question: sendChat checks a few things before it shows it, and the remembered
      // conversation landing in that moment took its place (the question then went on with the old history).
      // New chat: the conversation it had just put away came back, and was saved again.
      // What was remembered goes to Past chats then: saved in one place, the two would be one conversation.
      if (key !== chatKey()) return;
      if (S.chatBusy || (S.chatGen || 0) !== gen) {
        if (d.messages && d.messages.length && !d.messages.some((m) => S.chat.some((x) => sameMsg(x, m)))) {
          chatSaving = chatSaving.then(() => api('POST', `/api/chats/${encodeURIComponent(key)}/put-away`)).catch((e) => console.warn('could not put the conversation away', e));
        }
        return;
      }
      S.chatSummarised = !!d.summary;
      chatSeen[key] = d.seen.filter((_, i) => !S.chat.length || S.chat.some((m) => [m.content, ...(savedAs.get(m) || [])].some((content) => sameMsg({ ...m, content }, d.messages[i]))));  // (edited here meanwhile)
      if (d.messages && d.messages.length && !S.chat.length) { S.chat = tidyRounds(d.messages).map((m) => ({ ...m, passages: [] })); S.chatThreads[key] = S.chat; renderChat(); }
      else if (late) persistChat();  // (a paper's conversation is shown from this browser's own copy)
    } catch (e) {
      console.warn('could not load the conversation', e);
      if (e.status === 503) toastErr(e, 'Your last conversation is not shown');  // (its file can't be opened just now)
    }
  }
  function setChatScope(id, topics = null, general = false) {
    if (S.chatBusy) { toast(`Wait for ${ai()} to finish the current answer first.`, 'info'); return false; }
    if (S.chatPaper) savePaperThread(S.chatPaper.id, S.chat);
    S.chatThreads[chatKey()] = S.chat;
    S.chatGeneral = !!general;
    if (general) { S.chatPaper = null; S.chatTopics = null; }
    else if (id) {
      const t = (S.cur && S.cur.id === id && S.cur.title) || nodeTitle(id) || 'this paper';
      S.chatPaper = { id, title: t }; S.chatTopics = null;
    } else { S.chatPaper = null; S.chatTopics = topics && topics.length ? topics : null; }
    const key = chatKey();
    S.chatSummarised = false;
    S.chat = id && !general ? loadPaperThread(id) : (S.chatThreads[key] || []);
    renderChatScope();
    restoreChat(key);
    if (S.chatPaper) askBefore(S.chatPaper.id);
    return true;
  }
  /** General: ask the agent anything, no library; it may search the web if Settings allow it. */
  async function chatGeneral() {
    if (setChatScope(null, null, true) === false) return;
    openChat();
    renderChat();
    try {
      const d = await api('GET', '/api/privacy');
      S.webAllowed = !!(d && d.settings && d.settings.web_search);
    } catch { S.webAllowed = false; }
    renderChatScope();
    renderChat();
  }
  // ---------- General: things of yours the agent may read (papers, notes, questions, topics) ----------
  S.chatAttach = [];
  const saveAttach = () => { if (Drafts.lib) try { localStorage.setItem(Drafts.at('generalAttach'), JSON.stringify(S.chatAttach)); } catch { /* storage off */ } };
  Drafts.ready.then(() => {
    try { localStorage.removeItem('rb.generalAttach'); if (!S.chatAttach.length) S.chatAttach = JSON.parse(localStorage.getItem(Drafts.at('generalAttach')) || '[]'); } catch { /* storage off */ }
    if (S.chatAttach.length) { renderAttachChips(); if (S.chatGeneral) renderChatScope(); }
  });
  const ATTACH_KIND = { paper: 'Paper', note: 'Note', question: 'Question', fragment: 'Highlight', topic: 'Region' };
  function renderAttachChips() {
    const box = $('#cs-chips');
    if (!box) return;
    box.replaceChildren(...S.chatAttach.map((a, i) => h('span', { class: 'cs-chip', title: `${ATTACH_KIND[a.kind] || a.kind}: ${a.title}` },
      h('span', { class: 'cs-chip-k', text: ATTACH_KIND[a.kind] || a.kind }), truncate(tt(a.title), 38),
      h('button', { type: 'button', 'aria-label': `Remove ${a.title}`, text: '×', onclick: () => { S.chatAttach.splice(i, 1); saveAttach(); renderAttachChips(); renderChatScope(); } }))));
    const btn = $('#cs-attach');
    if (btn) btn.textContent = S.chatAttach.length ? 'Attach more…' : 'Attach…';
  }
  async function chooseAttachments() {
    let topics = [];
    try { topics = (await api('GET', '/api/topics')).filter((t) => t.count > 0); } catch { /* none */ }
    const input = h('input', { type: 'search', class: 'ca-q', placeholder: 'Search your papers, notes, questions and regions', 'aria-label': 'Search what to attach' });
    const list = h('div', { class: 'ca-list', role: 'listbox' });
    const done = h('button', { type: 'button', class: 'btn btn-primary', text: 'Done' });
    const sheet = h('div', { class: 'menu ca-sheet', role: 'dialog', 'aria-label': 'Attach to this conversation' },
      h('div', { class: 'menu-label', text: 'The agent may read these in this conversation' }), input, list,
      h('p', { class: 'ca-hint', text: 'Private items stay on this computer and can’t be attached. With web search on, only the published parts of papers go along unless you allow your own notes too.' }),
      h('div', { class: 'tp-acts' }, done));
    const has = (kind, key) => S.chatAttach.some((a) => a.kind === kind && a.key === key);
    const add = (item) => { if (!has(item.kind, item.key)) { S.chatAttach.push(item); saveAttach(); renderAttachChips(); renderChatScope(); } draw(lastRows); };
    let lastRows = [], seq = 0;
    function draw(rows) {
      lastRows = rows;
      list.replaceChildren(...(rows.length ? rows.map((r) => h('button', { type: 'button', class: 'ca-row' + (has(r.kind, r.key) ? ' on' : ''), disabled: has(r.kind, r.key),
        onclick: () => add(r) }, h('span', { class: 'cs-chip-k', text: ATTACH_KIND[r.kind] || r.kind }), h('span', { class: 'ca-t', text: r.title }),
        r.sub ? h('span', { class: 'ca-n', text: r.sub }) : null)) : [h('div', { class: 'ca-empty', text: 'Nothing matches.' })]));
    }
    async function search() {
      const q = input.value.trim(), my = ++seq;
      const ql = q.toLowerCase();
      const trows = topics.filter((t) => !q || t.name.toLowerCase().includes(ql)).slice(0, 6)
        .map((t) => ({ kind: 'topic', key: t.slug, title: t.name, sub: `${t.count} paper${t.count === 1 ? '' : 's'}` }));
      let nrows = [];
      try {
        nrows = (await api('GET', `/api/search?q=${encodeURIComponent(q)}&limit=20`))
          .filter((n) => n.type !== 'fragment')
          .map((n) => ({ kind: n.type, key: n.id, title: n.title || n.id, sub: n.year ? String(n.year) : '' }));
      } catch { /* show topics only */ }
      if (my === seq) draw([...trows, ...nrows]);
    }
    let t = null;
    input.addEventListener('input', () => { clearTimeout(t); t = setTimeout(search, 150); });
    const close = () => { sheet.remove(); document.removeEventListener('pointerdown', off, true); };
    const off = (e) => { if (!sheet.contains(e.target)) close(); };
    done.onclick = close;
    input.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } });
    document.body.append(sheet);
    setTimeout(() => document.addEventListener('pointerdown', off, true), 0);
    input.focus();
    search();
  }

  /** Talk about the papers in one or more topics ([{slug, name}]). */
  function chatAboutTopics(topics) {
    if (!topics || !topics.length) return;
    if (setChatScope(null, topics) === false) return;
    if (window.__rbResearch && window.__rbResearch.setMode) window.__rbResearch.setMode('quick');
    openChat();
    renderChat();
  }
  /** Pick topics to ask about (checkboxes), from the chat header or the command palette. */
  async function chooseChatTopics() {
    let list = [];
    try { list = await api('GET', '/api/topics'); } catch (e) { toastErr(e, 'Could not load your regions'); return; }
    list = list.filter((t) => t.count > 0);
    if (!list.length) { toast('Make a region and add papers to it first (Regions, at the top).', 'info'); return; }
    const chosen = new Set((S.chatTopics || []).map((t) => t.slug));
    const boxes = list.map((t) => {
      const cb = h('input', { type: 'checkbox', value: t.slug });
      cb.checked = chosen.has(t.slug);
      return h('label', { class: 'tp-row' }, cb, h('span', { class: 'tp-name', text: t.name }), h('span', { class: 'tp-n', text: `${t.count} paper${t.count === 1 ? '' : 's'}` }));
    });
    const go = h('button', { type: 'button', class: 'btn btn-primary', text: 'Ask about these' });
    const cancel = h('button', { type: 'button', class: 'btn btn-text', text: 'Cancel' });
    // Select all: ticks or clears every topic; shows a partial tick when only some are chosen
    const all = h('input', { type: 'checkbox', id: 'tp-all' });
    const allRow = h('label', { class: 'tp-row tp-all' }, all, h('span', { class: 'tp-name', text: 'Select all' }),
      h('span', { class: 'tp-n', text: `${list.length} region${list.length === 1 ? '' : 's'}` }));
    const inputs = () => boxes.map((b) => b.querySelector('input'));
    const sync = () => {
      const on = inputs().filter((i) => i.checked);
      all.checked = on.length === boxes.length;
      all.indeterminate = on.length > 0 && on.length < boxes.length;
      // papers can be in several topics; the count is of topics' papers, not de-duplicated
      const papers = on.reduce((n, i) => n + ((list.find((t) => t.slug === i.value) || {}).count || 0), 0);
      go.textContent = on.length ? `Ask about ${on.length === boxes.length && boxes.length > 1 ? 'all ' : ''}${on.length} region${on.length === 1 ? '' : 's'} (${papers} paper${papers === 1 ? '' : 's'})` : 'Ask about these';
      go.disabled = !on.length;
    };
    all.addEventListener('change', () => { for (const i of inputs()) i.checked = all.checked; sync(); });
    for (const i of inputs()) i.addEventListener('change', sync);
    const sheet = h('div', { class: 'menu tp-sheet', role: 'dialog', 'aria-label': 'Ask about regions' },
      h('div', { class: 'menu-label', text: 'Ask about the papers in…' }), boxes.length > 1 ? allRow : null,
      h('div', { class: 'tp-list' }, boxes), h('div', { class: 'tp-acts' }, cancel, go));
    sync();
    // Esc closes this sheet only (first, before the chat's own Esc would close the whole chat)
    const esc = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); close(); } };
    const close = () => { sheet.remove(); document.removeEventListener('pointerdown', off, true); window.removeEventListener('keydown', esc, true); };
    const off = (e) => { if (!sheet.contains(e.target)) close(); };
    window.addEventListener('keydown', esc, true);
    cancel.onclick = close;
    go.onclick = () => {
      const picked = boxes.map((b) => b.querySelector('input')).filter((i) => i.checked).map((i) => list.find((t) => t.slug === i.value));
      if (!picked.length) { toast('Tick at least one region.', 'info'); return; }
      close();
      chatAboutTopics(picked.map((t) => ({ slug: t.slug, name: t.name })));
    };
    document.body.append(sheet);
    setTimeout(() => document.addEventListener('pointerdown', off, true), 0);
    const first = sheet.querySelector('input'); if (first) first.focus();
  }
  function chatAboutPaper(id) {
    if (!id) return;
    if (setChatScope(id) === false) return;
    if (window.__rbResearch && window.__rbResearch.setMode) window.__rbResearch.setMode('quick');
    openChat();
  }
  // the globe's choice is kept per kind of chat (General, the library, regions, a paper): off until you turn it on
  S.chatWebBy = {};
  Object.defineProperty(S, 'chatWeb', { configurable: true,
    get: () => !!S.chatWebBy[S.chatGeneral ? 'general' : S.chatPaper ? 'paper' : S.chatTopics && S.chatTopics.length ? 'topics' : 'library'],
    set: (v) => { S.chatWebBy[S.chatGeneral ? 'general' : S.chatPaper ? 'paper' : S.chatTopics && S.chatTopics.length ? 'topics' : 'library'] = !!v; } });
  function renderChatScope() {
    const bar = $('#chat-scope'), title = $('.chat-title');
    const ta = $('#chat-input');
    if (!bar) return;
    const mode = S.chatGeneral ? 'general' : (S.chatTopics && S.chatTopics.length && !S.chatPaper) ? 'topics' : S.chatPaper ? 'paper' : 'library';
    for (const b of document.querySelectorAll('.chat-modes button')) { const on = b.dataset.mode === mode; b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); }
    const gen = $('#chat-general');
    if (gen) gen.hidden = mode !== 'general';
    const csw = $('#cs-web');  // the globe's state, in every scope (static/chatscope.js draws it)
    if (csw) { csw.disabled = !S.webAllowed; csw.checked = !!(S.webAllowed && S.chatWeb); }
    if (mode === 'general') {
      bar.hidden = true;
      document.body.classList.add('chat-scoped');
      if (title) title.textContent = 'Ask anything';
      const web = $('#cs-web'), wrap = $('#cs-web-wrap');
      if (web) { web.disabled = !S.webAllowed; web.checked = !!(S.webAllowed && S.chatWeb); }
      if (wrap) wrap.title = S.webAllowed ? 'The agent may search the web for this answer (only your question and this conversation go along)' : 'Turn it on in Settings › Library settings › Permissions';
      renderAttachChips();
      const n = S.chatAttach.length;
      if (ta) ta.placeholder = (n ? `Ask about what you attached${S.chatWeb && S.webAllowed ? ', and the web' : ''}` : S.chatWeb && S.webAllowed ? 'Ask anything; the agent can search the web' : 'Ask anything');
      const note = $('#chat-general .cs-note');
      if (note) note.textContent = n ? `The agent may read the ${n === 1 ? 'item' : `${n} items`} you attached, and nothing else of yours.` : 'Ask anything. Your library isn’t sent unless you attach something.';
      return;
    }
    const rel = $('.cs-related', bar);
    if (!S.chatPaper && !(S.chatTopics && S.chatTopics.length)) {
      bar.hidden = true;
      if (title) title.textContent = 'Ask your library';
      if (ta) ta.placeholder = 'Ask about your papers and notes';
      document.body.classList.remove('chat-scoped');
      return;
    }
    bar.hidden = false;
    document.body.classList.add('chat-scoped');
    if (S.chatTopics && S.chatTopics.length && !S.chatPaper) {
      const names = S.chatTopics.map((t) => t.name).join(', ');
      if (title) title.textContent = S.chatTopics.length > 1 ? 'These regions' : 'This region';
      $('.cs-title', bar).textContent = names;
      $('.cs-title', bar).title = 'Choose other regions';
      if (rel) rel.hidden = true;
      if (ta) ta.placeholder = 'Ask about the papers in ' + (S.chatTopics.length > 1 ? 'these regions' : 'this region');
      return;
    }
    if (rel) rel.hidden = false;
    if (title) title.textContent = 'This paper';
    $('.cs-title', bar).textContent = S.chatPaper.title;
    $('.cs-title', bar).title = S.chatPaper.title;
    $('#cs-related').checked = !!S.chatRelated;
    if (ta) ta.placeholder = 'Ask anything about this paper';
  }

  // a follow-up that sends no new library material (a live session, app/chat_session.py) is "thinking", not reading
  window.addEventListener('rb:stream-meta', (e) => {
    const m = S.chat[S.chat.length - 1];
    if (m && m.pending && !m.live && e.detail && e.detail.library === false) { m.thinking = true; renderChat(); }
  });
  // a model on this computer says what it is doing before its first words ("Loading the model…", "Reading 14 passages…")
  window.addEventListener('rb:stream-status', (e) => {
    const m = S.chat[S.chat.length - 1];
    if (m && m.pending && !m.live && e.detail && e.detail.text && m.waiting !== e.detail.text) { m.waiting = String(e.detail.text).slice(0, 120); renderChat(); }
    // the AI has what was sent and thinks before it writes: the line says so (it said "reading your library" until the first word)
    else if (m && m.pending && !m.live && e.detail && e.detail.phase === 'thinking' && !m.thinking) { m.thinking = true; renderChat(); }
  });
  // Messages already drawn are kept (chatCache) and reused while they and what they show are unchanged: a
  // finished message is never rebuilt or typeset again. A message still being answered, a novelty check (its
  // report lives in static/novelty.js) and anything chatEpoch says changed (papers On deck) are drawn afresh.
  const chatCache = new WeakMap();
  /** The answer you are in a text box of. */
  const answerIn = () => { const box = RB.typingIn(chatLog); return (box && drawnFor.get(box.closest('#chat-log > [data-mi]'))) || null; };
  const drawnFor = new WeakMap();  // an answer on the screen, also one that was drawn again since -> its message in S.chat
  // an answer drawn before the library had loaded (a remembered conversation as the chat opens, a first question asked
  // quickly) showed its citations as notes not made yet, and kept them so: drawn again once the library is in
  // (its blocks are kept rendered by their text, mdCacheMap: those with such a citation are rendered again too).
  // The same for the line naming private notes that were not sent (static/privacy.js): drawn before the library
  // was in, it said how many but named none (its sig changes with S.nodes.size, so it is built again)
  // And whenever the library has more or fewer notes than the messages were drawn with (every message's sig has
  // S.nodes.size): drawn again here, as the library changes. Left to the next draw, that was your next question:
  // sending it drew the whole conversation again first (150 ms with 80 messages on a Mac, a second on a slow
  // computer), which is what test_enter_sends_at_once_in_a_long_conversation caught whenever the library came in
  // after the chat was drawn.
  let chatDrawnNodes = -1;
  window.addEventListener('rb:graph', () => {
    const log = $('#chat-log');
    if (!log) return;
    const stale = !!log.querySelector('.cite.unresolved, .msg-withheld[data-missing]');
    if (!stale && (S.nodes.size === chatDrawnNodes || !S.chat.length)) return;
    if (stale) {
      for (const [k, v] of mdCacheMap) if (v.includes('cite unresolved')) mdCacheMap.delete(k);
      // those messages are built again whatever their sig says (one with a page keeps its sig as the library changes)
      for (const x of log.querySelectorAll('.cite.unresolved, .msg-withheld[data-missing]')) {
        const el = x.closest('[data-mi]'), m = el && S.chat[Number(el.dataset.mi)];
        if (m) chatCache.delete(m);
      }
    }
    if (!S.chatBusy) { renderChat(); return; }
    // an answer being written: only its paragraphs with such a citation are drawn again, now and not as it finishes
    for (const el of $$('.chat-live, .rs-live', log)) {
      const live = el.closest('[data-mi]'), m = live && S.chat[Number(live.dataset.mi)];
      if (!m || !m.live || !el.querySelector('.cite.unresolved')) continue;
      for (const b of el.__md || []) if (b.nodes.some((n) => n.nodeType === 1 && (n.matches('.cite.unresolved') || n.querySelector('.cite.unresolved')))) b.src = null;
      paintLiveMD(el, noRegionBlock(noMemoryTag(noAskMarkers(m.live))));
    }
  });
  let chatEpoch = 0;
  const holdsPage = (m) => /^```(?:page|slides)\b/m.test(m.content || '');
  /** What a finished answer's head shows: the AI's name, and Read aloud when this computer can. */
  function headSig(m) {
    const V = window.__rbVoice;
    return [ai(), V && V.isReading(m) ? 1 : 0, V && V.canSpeak && V.canSpeak() ? 1 : 0].join('\u0001');
  }
  function chatSig(m, i) {
    if (m.pending || m.mode === 'novelty' || m.novelty) return '';
    let body;
    try { body = JSON.stringify(m); } catch { return ''; }
    // a message with an interactive page or a deck is not drawn again because the library changed, or its head did (headSig):
    // its frame would be loaded again and what you had done in it lost (test_pages_e2e: Count: 1 back to Count: 0)
    const around = holdsPage(m) ? '' : [S.nodes.size, headSig(m)].join('\u0001');
    return [chatEpoch, i, around,
      m.role === 'user' && unanswered(m) ? noAnswer(m) || 1 : 0, window.__rbRegionEdit ? 1 : 0, window.RBCopy ? 1 : 0, S.chatGeneral ? 1 : 0, S.chatPaper ? S.chatPaper.id : '', body].join('\u0001');
  }
  /** The head of a finished answer: the AI's name, Read aloud and Copy. */
  function answerHead(m) {
    const ICO_COPY = '<svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><rect x="6.5" y="6.5" width="10" height="10" rx="2"/><path d="M13.5 6.5V5a1.5 1.5 0 0 0-1.5-1.5H5A1.5 1.5 0 0 0 3.5 5v7A1.5 1.5 0 0 0 5 13.5h1.5"/></svg>';
    const ICO_OK = '<svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 10.5l3.5 3.5 7.5-8"/></svg>';
    // the whole answer in one click, labelled so it's plain to see (static/codeblocks.js; it used to be a faint icon)
    const copyBtn = window.RBCopy ? window.RBCopy.button(() => noRegionBlock(noMemoryTag(m.content || '')).trim(), { cls: 'msg-act msg-copy' })
      : h('button', { class: 'btn btn-icon msg-act msg-copy', type: 'button', html: ICO_COPY, title: 'Copy this answer (as Markdown)', 'aria-label': 'Copy',
        onclick: () => copyText(noRegionBlock(m.content || '').trim()).then((ok) => {
          copyBtn.innerHTML = ok ? ICO_OK : ICO_COPY; copyBtn.title = ok ? 'Copied' : 'Could not copy'; copyBtn.classList.toggle('done', ok);
          setTimeout(() => { copyBtn.innerHTML = ICO_COPY; copyBtn.title = 'Copy this answer (as Markdown)'; copyBtn.classList.remove('done'); }, 1600);
        }) });
    const V = window.__rbVoice;
    const reading = V && V.isReading(m);
    const readBtn = V && V.canSpeak() ? h('button', { class: 'btn btn-icon msg-act msg-read' + (reading ? ' on' : ''), type: 'button', title: reading ? 'Stop reading' : 'Read aloud (beta)', 'aria-label': reading ? 'Stop reading' : 'Read aloud (beta)',
      html: reading ? '<svg width="16" height="16" viewBox="0 0 20 20" aria-hidden="true"><rect x="5.5" y="5.5" width="9" height="9" rx="1.5" fill="currentColor"/></svg>'
        : '<svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 8v4h3l4 3.5v-11l-4 3.5z"/><path d="M13.5 7.5a3.5 3.5 0 0 1 0 5M15.5 5a7 7 0 0 1 0 10"/></svg>',
      onclick: () => V.readAloud(m) }) : null;
    return h('div', { class: 'machine-head' }, h('span', { text: ai() }), readBtn, copyBtn);
  }
  function renderChat() {
    chatDrawnNodes = S.nodes.size;
    const kids = [];
    if (S.chatSummarised && S.chat.length) kids.push(h('div', { class: 'chat-earlier', text: 'Earlier messages in this conversation are kept as a short summary, which goes along with your questions.' }));
    if (!S.chat.length && S.chatGeneral) {
      const examples = [
        'Explain the Bohm criterion intuitively, then with the math.',
        'What are good recent review papers on Hall thruster erosion?',
        'Help me plan an outline for a literature review chapter.',
      ];
      kids.push(h('div', { class: 'chat-empty' },
        S.webAllowed ? `Ask ${ai()} anything. Turn on the globe by the question and it searches the web and links its sources. Your library isn’t sent.`
          : `Ask ${ai()} anything. Your library isn’t sent. To let it search the web, turn that on in Settings › Library settings › Permissions.`,
        examples.map((x) => h('button', { type: 'button', class: 'ex', text: x, onclick: () => { const ta = $('#chat-input'); ta.value = x; ta.dispatchEvent(new Event('input')); ta.focus(); } }))));
    } else if (!S.chat.length && !S.chatPaper && S.chatTopics && S.chatTopics.length) {
      const examples = [
        'What do these papers agree on, and where do they disagree?',
        'Summarise the main methods used across these papers.',
        'What gaps or open questions do these papers leave?',
      ];
      kids.push(h('div', { class: 'chat-empty' },
        `${AI()} reads every paper in ${S.chatTopics.map((t) => '“' + t.name + '”').join(' and ')} (title, your summary or the abstract) and the passages that best match your question, and cites them. Your private notes are never included.`,
        examples.map((x) => h('button', { type: 'button', class: 'ex', text: x, onclick: () => { const ta = $('#chat-input'); ta.value = x; ta.dispatchEvent(new Event('input')); ta.focus(); } }))));
    } else if (!S.chat.length && S.chatPaper) {
      const examples = [
        'What is the main result, and what evidence supports it?',
        'Walk me through the key derivation step by step.',
        'What assumptions does this rely on, and where could it break?',
        'How does this compare with what I wrote in my summary?',
      ];
      kids.push(h('div', { class: 'chat-empty' },
        `${AI()} reads this paper, with your summary and notes on it, and answers with page citations. Private notes and highlights are left out.`,
        examples.map((x) => h('button', { type: 'button', class: 'ex', text: x, onclick: () => { const ta = $('#chat-input'); ta.value = x; ta.dispatchEvent(new Event('input')); ta.focus(); } }))));
    } else if (!S.chat.length) {
      const examples = [
        'Which papers in my library discuss plasma instabilities, and how do their approaches differ?',
        'Summarise what my notes say about attention mechanisms.',
        'What open questions come up repeatedly across my notes?',
      ];
      kids.push(h('div', { class: 'chat-empty' },
        `${AI()} answers from your papers and notes, and cites the ones it used. Click a citation to open it.`,
        examples.map((x) => h('button', { type: 'button', class: 'ex', text: x, onclick: () => { const ta = $('#chat-input'); ta.value = x; ta.dispatchEvent(new Event('input')); ta.focus(); } }))));
    }
    for (const m of S.chat) rememberSections(m.passages);
    const fresh = [];  // the messages drawn now (the rest are kept from before, already typeset)
    // everything done with a message is marked as its text is (static/blocks.js hang), and one that never got onto the
    // screen last time is shown as it was written
    const H = window.LatexEditor && window.RBBlocks && window.RBBlocks.hang;
    const keyIn = (m) => (H && window.LatexEditor.heavy(String(m.content || '')) ? H.keyOf('text', m.content) : '');
    const marked = (m, fn) => { const k = keyIn(m); return k && !H.held(k) ? H.run(k, fn) : fn(); };  // (run makes the mark anew: asked before)
    const build = (m, i) => {
      if (!m.pending && keyIn(m) && H.held(keyIn(m))) {
        kids.push(h('div', { class: 'msg ' + (m.role === 'user' ? 'user' : 'assistant') }, h('div', { class: 'msg-body md msg-held', html: window.LatexEditor.heldText(m.content) })));
        return false;
      }
      const ext = m.mode === 'research' && window.__rbResearch ? window.__rbResearch.renderMsg(m, i) // static/research.js
        : (m.mode === 'novelty' || m.novelty) && window.__rbNovelty ? window.__rbNovelty.renderMsg(m, i) : null; // static/novelty.js
      if (ext) { kids.push(ext); return; }
      if (m.role === 'user') {
        kids.push(h('div', { class: 'msg user' }, h('div', { class: 'msg-role', text: m.sel ? `You · selection on p. ${m.sel.page}` : 'You' }),
          m.sel ? h('div', { class: 'msg-sel', text: m.sel.text }) : null,
          (m.images || []).length ? h('div', { class: 'msg-images' }, m.images.map((src, k) => h('img', { src, alt: `Image ${k + 1} you attached`, loading: 'lazy' }))) : null,
          (m.files || []).length ? h('div', { class: 'msg-files' }, m.files.map((name, k) => {
            const id = (m.fileIds || [])[k], F = window.__rbChatFiles, on = !!(id && F && F.held(id));
            return h('span', { class: 'msg-file' + (on ? ' on' : ''), title: on ? 'A PDF you gave this chat (read for the chat, not added to your library). It goes with your later questions too, until you take it off.' : 'A PDF you gave this chat (read for the chat, not added to your library)' },
              h('span', { class: 'msg-file-name', text: name }),
              on ? h('button', { type: 'button', class: 'msg-file-x', text: '×', title: 'Take this PDF off: later questions go without it', 'aria-label': `Take ${name} off`,
                onclick: () => { F.drop(id); m.fileIds = m.fileIds.map((x) => (x === id ? '' : x)); renderChat(); } }) : null);
          })) : null,
          (m.imagesDropped && !(m.images || []).length) ? h('div', { class: 'msg-images-note', text: imagesNote(m.imagesDropped) }) : null,
          h('div', { class: 'msg-body md', html: renderMD(m.content) }),
          m.make && window.__rbMake ? h('div', { class: 'msg-make', text: `asked for ${window.__rbMake.article(m.make)}` }) : null,
          !m.failed && unanswered(m) && noAnswer(m) ? h('div', { class: 'msg-unanswered' }, h('span', { text: noAnswer(m) }),
            /another/.test(noAnswer(m)) ? null : h('button', { class: 'btn btn-sm needs-claude', type: 'button', text: 'Ask again', onclick: () => askAgain(m) })) : null));
      } else if (m.pending && m.live) { // streaming: the answer so far (re-rendered by sendChat)
        const mkMode = m.make ? 'make' : (m.mode || '');
        kids.push(h('div', { class: 'msg assistant' }, h('div', { class: 'machine streaming', 'aria-live': 'polite' },
          h('div', { class: 'machine-head' }, h('span', { class: 'think-lbl', text: `${AI()}, writing…` }), thinkMark({ mode: mkMode })),
          askNotes(m),
          h('div', { class: 'msg-body md chat-live', html: partialMD(noRegionBlock(noMemoryTag(noAskMarkers(m.live)))) }))));
      } else if (m.pending) {
        // a round reading what the answer asked for (sendChat opts.round): says what it is reading
        const reading = (m.notes || []).length ? m.notes[m.notes.length - 1].replace(/^Read /, 'reading ').replace(/^Looked at /, 'looking at ')
          .replace(/^Searched your library for /, 'searching your library for ').replace(/^Looked up published papers on /, 'looking up published papers on ')
          .replace(/^Searched the web for /, 'searching the web for ') : '';
        const mkMode = m.make ? 'make' : (m.mode || '');
        kids.push(h('div', { class: 'msg assistant' }, h('div', { class: 'machine' }, window.__rbMakeLevel ? window.__rbMakeLevel.head(m) : null, working(m.waiting ? m.waiting : reading ? `${AI()} is ${reading}` : S.chatGeneral ? (m.web ? `${AI()} is searching the web` : `${AI()} is thinking`) : m.thinking ? `${AI()} is thinking` : (S.chatPaper ? `${AI()} is reading the paper` : S.chatTopics ? `${AI()} is reading the papers in your regions` : `${AI()} is reading your library`) + (m.web ? ' and searching the web' : ''), m.start, { think: true, mode: mkMode }))));
      } else if (m.error) {
        kids.push(h('div', { class: 'msg error' }, h('div', { class: 'msg-role', text: `${AI()} couldn't answer` }), h('div', { class: 'msg-body', text: m.content }),
          h('div', { class: 'actions' }, h('button', { class: 'btn btn-sm needs-claude', type: 'button', text: 'Retry', onclick: () => retryChat(i) }))));
      } else {
        const srcRow = (s) => h('button', { type: 'button', class: 'src', 'data-sid': s.id, title: s.score != null ? `${tt(s.title)} (match ${Number(s.score).toFixed(2)})` : tt(s.title), onclick: () => openNote(s.id, { center: true }) },
          h('span', { class: 'tdot ' + nodeType(s.id) }), h('span', { class: 't', html: th(s.title || s.id) }),
          s.score != null ? h('span', { class: 's', text: Number(s.score).toFixed(2) }) : null);
        let src = null;
        if ((m.sources || []).length) {
          const list = h('div', { class: 'src-list' }, m.sources.map(srcRow));
          src = h('details', { class: 'sources' },
            h('summary', { class: 'lbl' }, 'Sources ', h('span', { class: 'psg-count', text: String(m.sources.length) })),
            list);
        }
        const privEl = window.__rbPrivacy && window.__rbPrivacy.withheldLine ? window.__rbPrivacy.withheldLine(m) : null;
        const psgEl = chatPassages(m);
        const metaItems = [src, psgEl, privEl].filter(Boolean);
        const metaBar = metaItems.length ? h('div', { class: 'msg-meta-bar' }, ...metaItems) : null;
        kids.push(h('div', { class: 'msg assistant' + (m.stopped ? ' stopped' : ''), 'data-intent': m.intent || null }, h('div', { class: 'machine' },
          answerHead(m),
          askNotes(m),
          h('div', { class: 'msg-body md', html: renderAnswerMD(noRegionBlock(noMemoryTag(noAskMarkers(m.content)))) }),
          m.stopped ? h('div', { class: 'msg-stopped', text: 'Stopped' }) : null,
          window.__rbRegionEdit ? window.__rbRegionEdit.card(m) : null, metaBar, window.__rbPrivacy ? window.__rbPrivacy.leftOutLine(m) : null, window.__rbWeeks ? window.__rbWeeks.footer(m) : null, window.__rbVision ? window.__rbVision.footer(m) : null, chatPapers(m), gradedHelpBar(m, i), deepOffer(m),
          (m.remembered || []).length ? h('div', { class: 'msg-remembered', title: 'Saved to Memory › About you, which every chat uses. Edit or delete it there.' },
            h('span', { class: 'lbl', text: 'Remembered' }), ' ', m.remembered.join(' '), ' ',
            h('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Memory', onclick: () => { const mm = window.__rbMemory; if (mm && mm.open) mm.open(); } })) : null)));
      }
    };
    const compactAt = window.__rbCompact ? window.__rbCompact.dividerAt() : -1;  // static/compact.js
    // a message you are typing in (the searches of a check, the words of a slide) stays as it is: drawn once you have left it
    const box = RB.typingIn(chatLog), typed = box && box.closest('#chat-log > [data-mi]'), of = typed && drawnFor.get(typed);
    S.chat.forEach((m, i) => {
      if (i === compactAt && i > 0) kids.push(window.__rbCompact.divider());
      if (of && m === of) {
        typed.dataset.mi = String(i); kids.push(typed);
        RB.later(typed, renderChat);
        return;
      }
      const sig = chatSig(m, i);
      const hit = sig && chatCache.get(m);
      if (hit && hit.sig === sig) {
        const head = headSig(m), old = hit.head !== head && hit.el.querySelector('.machine-head');
        if (old) { old.replaceWith(answerHead(m)); hit.head = head; }  // (a message with a page or a deck: only its head is new)
        hit.el.dataset.mi = String(i); kids.push(hit.el); return;
      }
      const at = kids.length, whole = marked(m, () => build(m, i)) !== false;
      if (kids[at]) { kids[at].dataset.mi = String(i); drawnFor.set(kids[at], m); if (whole) fresh.push(kids[at]); if (sig && whole) chatCache.set(m, { sig, head: headSig(m), el: kids[at] }); }
    });
    S.chatQueue.forEach((q, i) => kids.push(h('div', { class: 'msg user queued' },
      h('div', { class: 'msg-queued' }, h('span', { class: 'lbl', text: i ? `Queued (${i + 1})` : `Queued: sends when ${ai()} finishes` }),
        h('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Edit', title: 'Take it back into the box to change it',
          onclick: () => { const [x] = S.chatQueue.splice(i, 1); const ta = $('#chat-input'); ta.value = ta.value.trim() ? `${x}\n${ta.value}` : x; ta.dispatchEvent(new Event('input')); ta.focus(); renderChat(); } }),
        h('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Remove', title: 'Don’t send this', onclick: () => { S.chatQueue.splice(i, 1); keepBox(); renderChat(); } })),
      h('div', { class: 'msg-body md', html: renderMD(q) }))));
    const keepTop = chatLog.scrollTop;
    const anchor = chatFollow ? null : chatAnchor();
    RB.reconcileKids(chatLog, kids);
    applySpace();
    // (the live answer drawn here is rebuilt block by block from its Markdown on the next repaint: paintLiveMD)
    // typeset, diagrams, paper links and fitting: only for what was drawn now (each pass over the whole log cost
    // a few ms per earlier message, so sending in a long chat took up to a second before the request went out)
    for (const el of fresh) {
      const m = S.chat[Number(el.dataset.mi)];
      marked(m, () => { drawVisuals(el); linkMentions(el); fitWide(el); numberCitations(el, m); });
    }
    chatWatch();
    for (const lv of $$('.chat-live', chatLog)) drawLater(lv);
    if (chatPinNext) { chatPinNext = false; chatScroll(keepTop); chatStartPin(); }
    else if (chatFollow) { if (chatInstant) { chatInstant = false; chatScroll(chatLog.scrollHeight); } else { chatScroll(keepTop); chatGlide(); } }
    else if (chatPinning) chatScroll(keepTop);  // gliding to your message: it carries on from where it is
    else { chatScroll(keepTop); chatTop = keepTop; chatHold(anchor); }  // scrolled up to read: stay there
    chatJumpShow();
    paintChatMarks();
    applyClaude($('#chat'));
    paintSendButton();
    applyClaude($('#chat'));
  }
  // ---------- pins: a part of the conversation you pinned (right-click it), one click away above the chat ----------
  // A message keeps `pin: {b}`: the block of it you right-clicked (0: its start). Saved with the conversation
  // (keepable, app/chats.py _clean). Not to be confused with chatPinning above, which holds your new question in view.
  const chatMarks = h('div', { id: 'chat-pins', class: 'chat-pins', role: 'group', 'aria-label': 'Pinned parts of this conversation' });
  chatMarks.hidden = true;
  chatLog.insertAdjacentElement('beforebegin', chatMarks);
  const ICO_PIN = '<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 9.5v5"/><path d="M5.2 2h5.6l-.9 4 2.1 3.5H4l2.1-3.5z"/></svg>';
  /** the pinned part of message i as it is drawn: the block, else the message */
  function chatMarkEl(i) {
    const m = S.chat[i], el = chatLog.querySelector(`:scope > [data-mi="${i}"]`);
    if (!m || !m.pin || !el) return null;
    const body = el.querySelector('.msg-body');
    return (body && body.children[m.pin.b]) || el;
  }
  function paintChatMarks() {
    for (const el of $$('[data-pinned]', chatLog)) delete el.dataset.pinned;
    const kids = [];
    S.chat.forEach((m, i) => {
      const t = m.pin ? chatMarkEl(i) : null;
      if (!t) return;
      t.dataset.pinned = '1';
      const words = (t.textContent || m.content || '').replace(/\s+/g, ' ').trim();
      const go = h('button', { type: 'button', class: 'chat-pin-go', title: `Go to this pinned part: ${truncate(words, 160)}`, onclick: () => chatGoMark(i) });
      go.innerHTML = ICO_PIN;
      go.append(h('span', { text: truncate(words, 46) || 'Pinned' }));
      kids.push(h('span', { class: 'chat-pin' }, go,
        h('button', { type: 'button', class: 'chat-pin-x', text: '×', title: 'Unpin', 'aria-label': `Unpin: ${truncate(words, 60)}`, onclick: () => chatSetMark(i, null) })));
    });
    chatMarks.replaceChildren(...kids);
    chatMarks.hidden = !kids.length;
  }
  /** Bring the pinned part to the top of the chat, and stay there (a running answer goes on below). */
  function chatGoMark(i) {
    const t = chatMarkEl(i);
    if (!t) return;
    chatUser(); chatFollow = false;
    chatLog.scrollTop = Math.max(0, t.getBoundingClientRect().top - chatLog.getBoundingClientRect().top + chatLog.scrollTop - 14);
    chatTop = chatLog.scrollTop;
    chatJumpShow();
    t.classList.remove('pin-flash'); void t.offsetWidth; t.classList.add('pin-flash');
    setTimeout(() => t.classList.remove('pin-flash'), 1400);
  }
  function chatSetMark(i, pin) {
    const m = S.chat[i];
    if (!m) return;
    if (pin) m.pin = pin; else delete m.pin;
    persistChat();
    renderChat();
    // above the divider of a compacted conversation (static/compact.js) the AI has only the summary of it: a
    // message you pin there is sent word for word again
    if (pin && window.__rbCompact && window.__rbCompact.dividerAt() > 0) {
      const { history, msgs } = chatHistory(true), index = msgs.indexOf(m);
      if (index >= 0) api('POST', `/api/chats/${encodeURIComponent(chatKey())}/compact/keep`, { history, index }).catch((e) => console.warn('could not keep the pinned message for the AI', e));
    }
  }
  /** Right-click in a finished message: pin that part of it, move its pin there, or unpin. */
  function chatMarkItems(e) {
    const el = e.target.closest && e.target.closest('#chat-log > [data-mi]');
    const i = el ? Number(el.dataset.mi) : NaN, m = S.chat[i];
    if (!m || m.pending) return [];
    const body = el.querySelector('.msg-body');
    let k = body && body.contains(e.target) ? e.target : null;
    while (k && k.parentElement !== body) k = k.parentElement;
    const b = k ? Math.max(0, [...body.children].indexOf(k)) : 0;
    if (!m.pin) return [menuItem('Pin this part', 'one click brings you back to it', () => chatSetMark(i, { b }))];
    const items = [menuItem('Unpin', null, () => chatSetMark(i, null))];
    if (m.pin.b !== b) items.unshift(menuItem('Move the pin here', null, () => chatSetMark(i, { b })));
    return items;
  }
  /** While an answer is written the send button is Stop (the same place and size, a square); Enter in the box
   *  still queues what you typed. Without a way to stop (an older flow), it stays the queue button. */
  const ICO_STOP = '<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><rect x="2" y="2" width="10" height="10" rx="2" fill="currentColor"/></svg>';
  function paintSendButton() {
    const send = $('#btn-chat-send');
    if (!send) return;
    const stop = !!(S.chatBusy && S.chatStop);
    send.classList.toggle('busy', S.chatBusy && !stop);
    // the title applyClaude keeps (dataset.title0) is the one shown
    const title = stop ? 'Stop (Esc)' : S.chatBusy ? 'Queue it: sends when {AI} finishes (Enter)' : 'Ask (Enter)';
    send.dataset.title0 = title;
    send.title = RB.aiText(title);
    if (stop === send.classList.contains('stop')) return;
    if (stop) send._rbIcon = send.innerHTML;  // the send arrow, back when the answer is done
    send.classList.toggle('stop', stop);
    send.innerHTML = stop ? ICO_STOP : (send._rbIcon || send.innerHTML);
    send.setAttribute('aria-label', stop ? 'Stop the answer' : 'Ask');
  }
  /** Stop the answer being written (the Stop button, Esc in the chat box): what it wrote so far stays, marked
   *  Stopped; nothing more is asked for it (no follow-up reads or pages, no queued question); the server ends the
   *  agent's work (app/cancel.py). */
  function stopChat() {
    if (!S.chatBusy || !S.chatStop) return false;
    S.chatReadNext = null; S.chatShowNext = null;
    S.chatStopped = true;  // sendChat / research.js mark the answer Stopped
    if (window.RBBlocks && window.RBBlocks.stopRepairs) window.RBBlocks.stopRepairs();
    S.chatStop();
    return true;
  }

  /** What the answer read or looked at to be written ("Read page 2 of Khakoo et al."): small notes, like a tool
   *  use, with the answer (never a message of yours). */
  function askNotes(m) {
    const lv = window.__rbMakeLevel ? window.__rbMakeLevel.head(m) : null;  // how much a make read first (static/makelevel.js)
    const ns = m.notes || [];
    if (!ns.length) return lv;
    const list = h('div', { class: 'msg-notes' }, ns.map((n) => h('span', { class: 'msg-note', text: n })));
    if (!m.pending && ns.length > 1) {
      return [lv, h('details', { class: 'msg-notes-fold' }, h('summary', { class: 'msg-notes-sum', text: `${ns.length} steps` }), list)];
    }
    return [lv, list];
  }
  /** Graded help (Hint -> Nudge -> Full answer) bar shown on study/hint turns so learning progresses without spoiling. */
  function gradedHelpBar(m, i) {
    if (!m || m.pending || m.error) return null;
    const prev = i > 0 ? S.chat[i - 1] : null;
    const prevTxt = String((prev && prev.content) || '');
    const isHint = /\b(give me a socratic hint|give me a hint first|step 1\/3)\b/i.test(prevTxt);
    const isNudge = /\b(give me a stronger nudge|step 2\/3)\b/i.test(prevTxt);
    if (!isHint && !isNudge) return null;
    const sendFollow = (text) => {
      if (S.chatBusy) return;
      const ta = $('#chat-input');
      if (!ta) return;
      ta.value = text; ta.dispatchEvent(new Event('input'));
      sendChat();
    };
    return h('div', { class: 'msg-graded' },
      h('span', { class: 'lbl', text: isHint ? 'Graded help · Step 1/3 (Hint)' : 'Graded help · Step 2/3 (Nudge)' }),
      isHint ? h('button', { type: 'button', class: 'btn btn-sm', text: 'Next: Nudge →',
        onclick: () => sendFollow('Give me a stronger nudge (step 2/3): point to the exact passage or equation without giving the full answer yet.') }) : null,
      h('button', { type: 'button', class: 'btn btn-sm', text: 'Reveal full answer',
        onclick: () => sendFollow('Give the full grounded answer now (step 3/3), citing the exact passages and equations.') }));
  }
  /** The AI thought the question needs a full literature review ([[deep research: ...]]): a button that starts
   *  Deep research on it (static/novelty.js; you see its searches and choose how deep before anything runs). */
  function deepOffer(m) {
    if (!m.deep || !window.__rbNovelty) return null;
    return h('div', { class: 'msg-deep' },
      h('span', { class: 'msg-note', text: `${AI()} suggests a deep literature search for this` }),
      h('button', { class: 'btn btn-sm', type: 'button', text: `Deep research: ${truncate(m.deep, 60)}`,
        title: 'Search every paper index, screen every abstract, follow citations and write a report. You see the searches and choose how deep first.',
        onclick: () => { if (S.chatBusy) { toast(`Wait for ${ai()} to finish the current answer first.`, 'info'); return; } window.__rbNovelty.send(m.deep, { mode: 'deep' }); } }));
  }
  /** The papers a web-search answer names, as the same cards Find papers shows On deck (static/finder.js):
   *  Add to library, Open, PDF, a free copy, Dismiss. Each card follows the paper's current state On deck. */
  function chatPapers(m) {
    const items = m.papers || [];
    const F = window.__rbFinder;
    if (!items.length || !F || !F.paperRow) return null;
    const live = new Map(((F.data && F.data.items) || []).map((i) => [i.id, i]));
    const rows = items.map((it) => F.paperRow(live.get(it.id) || it));
    return h('div', { class: 'chat-papers' },
      h('span', { class: 'lbl', text: `Papers in this answer (${items.length})` }), rows,
      h('div', { class: 'cp-note', text: 'They’re also On deck in Find papers, to review later.' }));
  }
  window.addEventListener('rb:finder-changed', () => { if (S.chat.some((m) => m.papers)) { chatEpoch++; renderChat(); } });
  // the style of creations changed (static/looks.js: the default, or the last answer's blocks restyled): drawn again
  window.addEventListener('rb:look-changed', () => { chatEpoch++; renderChat(); });
  // a block the AI fixed after it couldn't be drawn, or you edited (static/blocks.js repaired): the answer has the new version
  // at once, so it is drawn with it whenever that is, and the new block is what's copied and saved
  window.addEventListener('rb:block-repaired', (e) => {
    const { lang, before, after, to, of } = (e && e.detail) || {};
    if (!lang || !before || !after) return;
    const opens = new RegExp('```[ \\t]*' + lang.replace(/[^a-z0-9_+-]/g, '') + '[^\\n]*\\n', 'g');
    // a polished block may come back as another kind (a mermaid flowchart redone as a ```diagram, static/harness.js)
    const head = to && to !== lang ? '```' + to.replace(/[^a-z0-9_+-]/g, '') + '\n' : null;
    const put = (m) => {
      if (!m || m.role !== 'assistant' || typeof m.content !== 'string' || !m.content.includes(before)) return false;
      const src = m.content;
      opens.lastIndex = 0;
      for (let o; (o = opens.exec(src)); opens.lastIndex = o.index + 3) {  // (looked for as text: a large deck is too long for a pattern)
        const from = o.index + o[0].length, end = from + before.length;
        if (!src.startsWith(before, from) || !/^\n?```/.test(src.slice(end, end + 4))) continue;
        m.content = src.slice(0, o.index) + (head || o[0]) + after + src.slice(end);
        return m.content !== src;
      }
      return false;
    };
    if (of === undefined) { if (S.chat.filter(put).length) saveEdited(chatKey(), S.chat); return; }
    const was = (drawnFor.get(of) || of).content;
    // an edit you made changes the answer it was made in only, whichever conversation is open by now
    const gone = of instanceof Node && !of.isConnected, m = drawnFor.get(of) || of;
    const key = S.chat.includes(m) ? chatKey() : (Object.entries(S.chatThreads).find(([k, t]) => t.includes(m) && S.chatThreads['paper-' + k] !== t) || [])[0];  // (a paper's is there under its id too)
    if (key !== undefined && put(m)) {
      saveEdited(key, S.chat.includes(m) ? S.chat : S.chatThreads[key], m, was);
      if (gone) renderChat();  // it was drawn again since: what is on the screen has it too
    } else if (gone) toast('That edit wasn’t kept: this answer was changed or taken away meanwhile. Make it again where it is now.', 'info');
  });
  /** An answer was edited: that is kept in this browser at once (another window may be writing in a paper's conversation, and
   *  this one may be closed), and the library's copy at once too, or, when letters follow one another, when the typing pauses. */
  const editT = {};
  function saveEdited(key, thread, m, was) {
    if (m) keepEdit(key, thread, m, was);
    if (key.startsWith('paper-')) savePaperThread(key.slice(6), thread);
    const title = thread === S.chat ? chatTitle() : '';
    const typing = editT[key];
    clearTimeout(typing);
    if (!typing) persistChat(key, thread, title);
    editT[key] = setTimeout(() => {
      delete editT[key];
      const now = key === chatKey() ? S.chat : S.chatThreads[key];  // (the conversation may have been read again since)
      if (now && (typing || now !== thread) && (!m || now.includes(m))) persistChat(key, now, title);
    }, 450);
  }
  // a figure the app made from what the answer already holds (static/harness.js: a table as a chart, steps as a
  // diagram): added to the answer, so it's kept, copied and saved with it
  /** Where the `at.k`-th top-level list, table or paragraph of an answer ends in its Markdown (at: {type, k, total},
   *  counted on the page by static/harness.js). -1 when the Markdown's blocks are not the ones on the page. */
  function blockEnd(src, at) {
    const lex = at && window.marked && window.marked.lexer;
    if (!lex) return -1;
    let toks;
    try { toks = lex(src); } catch { return -1; }
    let pos = 0, seen = 0, end = -1;
    for (const t of toks) {
      if (src.substr(pos, t.raw.length) !== t.raw) return -1;
      pos += t.raw.length;
      if (t.type === at.type && seen++ === at.k) end = pos;
    }
    return seen === at.total ? end : -1;
  }
  // a figure made from part of an answer (a list's diagram, a table's chart) goes in right after that part
  window.addEventListener('rb:answer-append', (e) => {
    const { mi, text, after } = (e && e.detail) || {};
    const m = S.chat[mi];
    if (!m || m.role !== 'assistant' || m.pending || typeof text !== 'string' || !text.trim()) return;
    const src = String(m.content || ''), end = blockEnd(src, after), rest = end < 0 ? '' : src.slice(end).replace(/^\s+/, '');
    m.content = end < 0 ? src + text : src.slice(0, end).replace(/\s+$/, '') + text + (rest ? '\n\n' + rest : '');
    if (S.chatPaper) savePaperThread(S.chatPaper.id, S.chat);
    persistChat();
    renderChat();
  });
  /** The passages chat retrieved: page + one-line excerpt; a paper page opens the PDF viewer there. */
  function chatPassages(m) {
    const ps = m.passages || [];
    if (!ps.length) return null;
    const SHOW = 4;
    const multi = new Set(ps.map((p) => p.id)).size > 1; // name the note only when passages span several
    const row = (p) => {
      const excerpt = String(p.text || '').replace(/^(Abstract|Student's (summary|notes)|Quoted passage): /, '').replace(/\s+/g, ' ');
      const where = p.page ? `p. ${p.page}` : p.section ? `§${truncate(p.section, 14)}` : p.src === 'fragment' ? 'fragment' : p.src === 'text' ? 'text' : 'note';
      const attrs = { class: 'psg', title: `${p.title}${p.page ? `, page ${p.page}` : p.section ? `, ${p.section_title || '§' + p.section}` : ''}${p.linked ? ' (opens the article)' : ''}\n\n${truncate(excerpt, 400)}` };
      const kids = [h('span', { class: 'pg', text: where }), h('span', { class: 'x' }, multi ? h('span', { class: 'pt', text: truncate(tt(p.title) || p.id, 32) }) : null, multi ? ' ' : null, excerpt)];
      if (p.pdf && p.page) return h('a', { ...attrs, href: `/viewer/${encodeURIComponent(p.pdf)}#page=${p.page}`, target: '_blank', rel: 'noopener' }, ...kids);
      if (p.linked && httpUrl(p.url) && p.src === 'text') return h('a', { ...attrs, href: httpUrl(p.url), target: '_blank', rel: 'noopener noreferrer' }, ...kids);
      return h('button', { ...attrs, type: 'button', onclick: () => openNote(p.id, { center: true }) }, ...kids);
    };
    const list = h('div', { class: 'psg-list' }, ps.slice(0, SHOW).map(row));
    if (ps.length > SHOW) {
      const more = h('button', { type: 'button', class: 'psg-more', text: `Show ${ps.length - SHOW} more`,
        onclick: () => { more.replaceWith(...ps.slice(SHOW).map(row)); } });
      list.append(more);
    }
    return h('details', { class: 'passages' },
      h('summary', { class: 'lbl' }, `Passages ${ai()} read `, h('span', { class: 'psg-count', text: String(ps.length) })),
      list);
  }

  /** The ids of what an answer was given to be written. They go along with the conversation, to this computer's server only:
   *  once one of them is private, the AI is not sent the answer any more (app/chats.py drew_on). */
  function drewOn(m) {
    if (m.role !== 'assistant') return {};
    const ids = [...new Set([...(m.sources || []), ...(m.passages || [])].map((s) => s.id).concat((m.views || []).map((v) => v.paper), m.given || []).filter(Boolean))];
    return ids.length ? { sources: ids } : {};
  }

  /** The conversation as the agent is sent it (each message as it is fingerprinted for compacting,
   *  app/compaction.py). With refs, also the chat messages they come from, in the same order. */
  function chatHistory(refs = false, upto = S.chat.length) {
    const msgs = S.chat.slice(0, upto).filter((m) => !m.pending && !m.error && !unanswered(m));
    const history = msgs.map((m) => {
      let content = m.sel ? `[about the passage on p. ${m.sel.page}: "${String(m.sel.text).slice(0, 300)}"]\n${m.content}`
        : m.stopped ? `${m.content} [the user stopped this answer here]`
        : m.cut ? `${m.content} [the user interrupted here]` : m.content;
      // what the answer read to be written ([[read: ...]] rounds): context with the answer, never a turn of yours
      if (m.role === 'assistant' && (m.notes || []).length) content = `[${m.notes.join('; ')}]\n${content}`;
      // earlier images aren't sent again: the agent is told they were there
      const n = (m.images || []).length || m.imagesDropped || 0;
      if (n) content += `\n[${imagesNote(n)} earlier]`;
      // region changes it proposed and you turned down (static/regionedit.js): not proposed again
      const re = (m.regionEdit || {}).state;
      if (re === 'dismissed' || re === 'undone') content += `\n[the user ${re} these region changes: don't propose them again unless asked]`;
      return { role: m.role, content, ...drewOn(m) };
    });
    return refs ? { history, msgs } : history;
  }

  /** One line saying what an answer read or looked at to be written (a [[read: ...]] or [[show: ...]] round):
   *  "Read pages 4 to 5 of Khakoo et al.", shown small with the answer, never as a message of yours. */
  function paperRef(id, title) {
    const n = S.nodes.get(id) || (S.folded && S.folded.get(id));
    const sur = (a) => String(a || '').split(',')[0].trim().split(/\s+/).pop() || '';
    const au = (n && n.authors) || [];
    if (au.length) return sur(au[0]) + (au.length > 2 ? ' et al.' : au.length === 2 ? ` and ${sur(au[1])}` : '');
    return truncate(tt(title || (n && n.title)) || 'the paper', 48);
  }
  function readNote(r) {
    const ref = paperRef(r.paper, r.title);
    if (r.page && r.to && Number(r.to) !== Number(r.page)) return `Read pages ${r.page} to ${r.to} of ${ref}`;
    if (r.page) return `Read page ${r.page} of ${ref}`;
    if (r.part) return `Read the ${String(r.part).toLowerCase()} of ${ref}`;
    return `Read the beginning of ${ref}`;
  }
  /** What a second look searched for ([[search:]], [[papers:]], [[web:]], app/libctx.py). */
  function moreNotes(more) {
    if (!more) return [];
    return [...(more.search || []).map((w) => `Searched your library for “${w}”`),
      ...(more.papers || []).map((w) => `Looked up published papers on “${w}”`),
      ...(more.web ? [`Searched the web for “${more.web}”`] : [])];
  }
  function viewNote(v) {
    const ref = paperRef(v.paper, v.title);
    const kind = String(v.kind || 'page').toLowerCase();
    const what = /^fig/.test(kind) ? 'figure' : /^tab/.test(kind) ? 'table' : 'page';
    return `Looked at ${what} ${v.n || v.page || ''} of ${ref}`.replace(/\s+of/, ' of');
  }
  /** The AI's requests to the app ([[read: ...]], [[show: ...]]) are never shown, live or saved; one still being
   *  written at the end of a streamed answer is held back until it's complete (and then dropped). */
  function noAskMarkers(text) {
    let t = String(text || '');
    if (!t.includes('[[')) return t;
    t = t.replace(/[ \t]*\[\[(?:read|show|search|papers|web|deep research):(?:\[\[[^[\]\n]{0,160}\]\]|[^[\]\n]){0,300}\]\][ \t]*/gi, '');
    t = t.replace(/\[\[(?:r(?:e(?:a(?:d(?::[^\]\n]*(?:\][^\]\n]*)?)?)?)?)?|s(?:h(?:o(?:w(?::[^\]\n]*)?)?)?)?)?$/i, '');
    // a request to go further still being written ([[search: ..., [[papers: ..., [[web: ..., [[deep research: ...)
    t = t.replace(/\[\[(?:s(?:e(?:a(?:r(?:c(?:h)?)?)?)?)?|p(?:a(?:p(?:e(?:r(?:s)?)?)?)?)?|w(?:e(?:b)?)?|d(?:e(?:e(?:p(?: (?:r(?:e(?:s(?:e(?:a(?:r(?:c(?:h)?)?)?)?)?)?)?)?)?)?)?)?)(?::[^\]\n]*)?$/i, '');
    return t.replace(/\n{3,}/g, '\n\n');
  }
  /** A stopped answer that ends inside a code block: the block is closed as plain text, so a half-written figure
   *  isn't drawn (and isn't sent to the AI to be repaired). */
  function closeCutBlock(text) {
    const t = String(text || '');
    const fences = t.match(/^[ \t]*```/gm) || [];
    if (fences.length % 2 === 0) return t;
    const at = t.lastIndexOf('```');
    const nl = t.indexOf('\n', at);
    return t.slice(0, at) + '```text' + (nl === -1 ? '\n' : t.slice(nl)) + '\n```';
  }

  async function sendChat(question, opts = {}) {
    if (S.chatBusy) return;
    if (claudeBlocked()) return;
    // a follow-up round of an answer (opts.round: the text or pages the AI asked for, sent with the same question):
    // it fills in the same answer; no message of yours is added and nothing else is asked on its behalf
    const round = opts.round && S.chat.includes(opts.round) ? opts.round : null;
    if (opts.round && !round) return;
    S.chatGen = (S.chatGen || 0) + 1;  // restoreChat: a send started (it checks a few things before showing it)
    question = question.trim();
    if (!question) return;
    // weeks of your weekly memory on this question (static/weeks.js: the chip above it), sent as `weeks`; the first
    // time one would go to an AI that is not on this computer, a dialog shows what is sent, and Cancel sends nothing
    const wkSent = round || opts.voice || !window.__rbWeeks || !window.__rbWeeks.chips().length ? null : await window.__rbWeeks.take(question);
    if (wkSent && wkSent.cancel) return;
    if (!round) {
      // "turn this chart into a slide": a figure or table already here, made into a slide with no AI; "titles in
      // Georgia 36 pt": the newest deck's fonts and sizes (static/slidetext.js). Not with images or in voice mode.
      if (!opts.voice && !(opts.images && opts.images.length) && window.RBSlideText) {
        const mk = opts.make != null ? opts.make : (window.__rbMake && window.__rbMake.get ? window.__rbMake.get() : '');
        if (await window.RBSlideText.convert(question, mk)) { keepBox(); return; }
        if (!mk && await window.RBSlideText.fromChat(question)) { keepBox(); return; }
      }
      // "make it look more professional": only a different look for what was made, applied here with no AI
      // (static/looks.js, app/looks.py). Not with images, a picked format or in voice mode.
      if (!opts.voice && !(opts.images && opts.images.length) && !opts.make && !(window.__rbMake && window.__rbMake.get())
        && window.RBLooks && await window.RBLooks.fromChat(question)) { keepBox(); return; }
      emit('asked', { voice: !!opts.voice });
    }
    // images you pasted, dropped or attached (static/chatimg.js) go with a Quick answer, whatever the mode
    let images = round ? [] : opts.images || [];
    // "how well does your chart reproduce Fig. 2?": the figure drawn in the last answer goes along as a picture,
    // and the paper's figure is attached by the server (static/pdfvision.js, app/pdfvision.py)
    let ownFig = false;
    if (!images.length && !opts.voice && !opts.showRound && !round && window.__rbVision) {
      const o = await window.__rbVision.own(question);
      if (o.length) { images = o; ownFig = true; }
    }
    const at = round ? S.chat.indexOf(round) : -1;
    const asked = round ? S.chat[at - 1] : null;  // your question the round answers
    // an old slide deck given to mimic (static/mimic.js: its chip in the composer), sent as `mimic`; it picks Slides
    const mimic = round ? (asked && asked.mimic) || '' : (!opts.voice && opts.make == null && window.__rbMimic ? window.__rbMimic.take() : '');
    // the format picked in the composer (static/makepicker.js: Chart, Diagram, Page, Slides, Python), sent as `make`
    const make = round ? (asked && asked.make) || '' : opts.make != null ? opts.make : (!opts.voice && window.__rbMake ? window.__rbMake.take() || (window.__rbMake.asked ? window.__rbMake.asked(question) : '') : '');
    if (!round) {
      if (S.chat.includes(opts.again)) takeOut(S.chat.indexOf(opts.again), 1);
      const otherMode = (window.__rbNovelty && window.__rbNovelty.wants(opts)) || (!S.chatGeneral && !S.chatPaper && !S.chatTopics && window.__rbResearch && window.__rbResearch.wants(opts));
      if (images.length && !opts.voice && otherMode) toast('Images go with Quick answers, so this one is answered in Quick mode.', 'info');
      // a make chooses how much to read itself (app/intent.py make_level); Novelty and Deep research don't run for it
      else if (make && !opts.voice && window.__rbNovelty && window.__rbNovelty.wants(opts)) toast(`${window.__rbMake ? window.__rbMake.name(make) : 'That'} is built from your library, with no ${window.__rbResearch && window.__rbResearch.mode === 'deep' ? 'deep research run' : 'novelty check'}.`, 'info');
      // Novelty mode: what you typed is an idea to check against the literature (static/novelty.js), in any scope
      if (!images.length && !make && !opts.voice && window.__rbNovelty && window.__rbNovelty.wants(opts)) return window.__rbNovelty.send(question, opts);
      // Research mode searches the whole library; a chat about one paper always answers from that paper
      if (!images.length && !make && !opts.voice && !S.chatGeneral && !S.chatPaper && !S.chatTopics && window.__rbResearch && window.__rbResearch.wants(opts)) return window.__rbResearch.send(question);
    }
    const scope = S.chatPaper ? { paper: S.chatPaper.id, include_related: !!S.chatRelated }
      : S.chatTopics ? { topics: S.chatTopics.map((t) => t.slug) } : {};
    scope.thread = chatKey();
    if (S.chatPaper && !round) S.chat = loadPaperThread(S.chatPaper.id); // pick up what was asked in the viewer meanwhile
    // a round is sent the conversation before your question, and the question again, with what was asked for
    const history = round ? chatHistory(false, at - 1) : chatHistory();
    // shown in the log as small copies; what goes to the agent is the full image (sent once, not kept)
    const docs = window.__rbChatFiles ? window.__rbChatFiles.list() : [];  // PDFs given to this chat (static/chatimg.js)
    // those this question is the first to carry: shown on it, and their chips leave the question box with it
    const fresh = round ? [] : docs.filter((d) => !d.sent);
    if (fresh.length) window.__rbChatFiles.sent();
    const userMsg = round ? asked : { role: 'user', content: question, ...(fresh.length ? { files: fresh.map((d) => d.name), fileIds: fresh.map((d) => d.id) } : {}), ...(images.length ? { images: images.map((im) => im.thumb) } : {}), ...(make ? { make } : {}), ...(mimic ? { mimic } : {}), ...(wkSent ? { weeks: wkSent.keys } : {}) };
    const before = round ? { content: round.content, sources: round.sources, passages: round.passages } : null;
    const pending = round || { role: 'assistant', pending: true, start: Date.now(), web: !!(S.chatWeb && S.webAllowed && (S.chatGeneral || !($('#btn-chat-web') || {}).hidden)) };  // the globe, in any scope where it shows
    // a second look the AI asked for may search the web (General, when Settings allow it: app/libctx.py [[web:]])
    if (round) Object.assign(round, { pending: true, start: Date.now(), web: !!(S.chatGeneral && opts.more && opts.more.web && S.webAllowed) });
    else {
      S.chat.push(userMsg, pending);
      saveAsked(question);
    }
    S.chatBusy = true;
    S.chatStopped = false;
    // Stop (the button, Esc; stopChat) and voice mode cutting in when you talk over the answer (static/voice.js):
    // what was written so far is kept
    const ctl = window.AbortController ? new AbortController() : null;
    let soFar = '';
    S.chatStop = () => { if (ctl) ctl.abort(); };
    if (!round) chatSent();  // your message glides to the top, and the answer is written below it (chatStartPin)
    renderChat();
    // paint only the live bubble while streaming, and keep the log pinned to the bottom unless scrolled up
    // (pending.live is what is shown so far: a redraw of the whole log mid-answer draws no more than that)
    /** The answer as it is shown and kept. */
    const answerOf = (r) => {
      const answer = noAskMarkers(r.answer || '');
      // a round that was stopped before it wrote anything keeps the answer as it was
      const keep = round && !answer.trim();
      return { pending: false, content: keep ? before.content : answer,
        sources: keep ? before.sources || [] : r.sources || [], passages: keep ? before.passages || [] : r.passages || [],
        ...((r.remembered || []).length ? { remembered: r.remembered } : {}), ...(r.cut ? { cut: true } : {}), ...(r.stopped ? { stopped: true } : {}),
        ...(r.papers && (r.papers.items || []).length ? { papers: r.papers.items } : {}),
        ...(r.intent ? { intent: r.intent } : {}), ...((r.views || []).length ? { views: r.views } : {}), ...(!keep && r.given ? { given: r.given } : {}),
        ...(r.more && r.more.deep ? { deep: r.more.deep } : {}),
        ...(!keep && r.withheld ? { withheld: r.withheld } : {}), ...(!keep && r.sent ? { sent: r.sent } : {}), ...(!keep && r.left_out ? { left_out: r.left_out } : {}), ...(!keep && r.week ? { week: r.week } : {}),
        ...(!keep && (r.notes || []).length ? { notes: [...(pending.notes || []), ...r.notes].slice(0, 6) } : {}),  // papers searched in place of web search (app/litsearch.py)  // private notes that matched and were not sent (static/privacy.js)
        ...(!keep && r.citecheck ? { citecheck: r.citecheck } : {}) };  // (static/citecheck.js) what was asked for (app/intent.py): static/harness.js offers it if missing
    };
    const live = streamRenderer((text) => {
      pending.live = text || ' ';
      const el = $$('.chat-live', chatLog).pop();
      if (!el) { renderChat(); return; }
      paintLiveMD(el, noRegionBlock(noMemoryTag(noAskMarkers(text))));
    }, { reveal: true });
    try {
      let r;
      try {
        const url = S.chatGeneral ? '/api/general/stream' : '/api/chat/stream';
        const body = S.chatGeneral ? { question, history, web: pending.web,
          attach: S.chatAttach.filter((a) => a.kind !== 'topic').map((a) => a.key),
          topics: S.chatAttach.filter((a) => a.kind === 'topic').map((a) => a.key) } : { question, history, ...scope, ...(pending.web ? { web: true } : {}) };
        if (opts.voice) body.voice = true;  // asked out loud (static/voice.js): answered as spoken conversation
        if (make) body.make = make;  // picked in the composer: the server tells the AI that format (app/intent.py)
        if (make && window.__rbResearch) body.mode = opts.mode || window.__rbResearch.mode;  // the mode bar: how much it reads first
        if (mimic) body.mimic = mimic;  // the old deck whose structure the AI is told (app/slides_mimic.py)
        const weeks = round ? (asked && asked.weeks) || null : wkSent && wkSent.keys;  // (a round sends them again: you agreed when you asked)
        if (weeks && weeks.length) { body.weeks = weeks; body.weeks_ok = true; }
        if (opts.longOk) body.long_ok = true;  // past what the AI holds, you chose to send anyway (static/compact.js)
        if (images.length) body.images = images.map((im) => ({ media_type: im.media_type, data: im.data }));
        if (docs.length) body.files = docs.map((d) => d.id);
        if (ownFig) body.own_figure = true;
        if (opts.views) body.views = opts.views;  // what the AI asked to see ([[show: ...]]), with web search too
        if (opts.reads) body.reads = opts.reads;  // what the AI asked to read ([[read: ...]], app/libctx.py)
        if (opts.more) {  // what else it asked for: more of the library, published papers ([[search:]], [[papers:]])
          if ((opts.more.search || []).length) body.searches = opts.more.search;
          if ((opts.more.papers || []).length) body.paper_searches = opts.more.papers;
        }
        r = await apiStream(url, body, (t) => {
          soFar = t;
          if (!pending.live) { pending.live = ' '; renderChat(); }
          live.push(t);
          if (S.voiceHook) S.voiceHook.live(t);  // t is the answer so far
        }, ctl && ctl.signal);
        keepAnswer(userMsg, pending, answerOf(r), before ? before.content : '');
        await live.drain();  // the rest is revealed (quickly) before the answer is drawn complete
      } catch (e) {
        live.cancel();
        if (ctl && ctl.signal.aborted) {
          const said = noAskMarkers(noMemoryTag(soFar)).trim();
          r = { answer: S.chatStopped ? closeCutBlock(heldMD(said).trim()) : said, cut: true, stopped: !!S.chatStopped };
        } else if (e.claude || S.chatGeneral || round || pending.web) throw e;
        else {
          console.warn('chat streaming failed, retrying without streaming:', e);
          pending.live = '';
          renderChat();
          r = await api('POST', '/api/chat', { question, history, ...scope, ...(make ? { make } : {}), ...(docs.length ? { files: docs.map((d) => d.id) } : {}), ...(images.length ? { images: images.map((im) => ({ media_type: im.media_type, data: im.data })) } : {}) });
          wroteHere(r);
        }
      }
      delete pending.live;
      Object.assign(pending, answerOf(r));
      keepAnswer(userMsg, pending, pending, before ? before.content : '');
      if (!r.cut) {
        // the AI asked to see a page or figure it wasn't shown: asked again once, with it (app/pdfvision.py)
        if ((r.show || []).length && !opts.showRound && !pending.web) S.chatShowNext = { views: r.show, msg: pending };
        // the AI asked to read library text it wasn't given: asked again once, with it (app/libctx.py)
        // ...or to search more of the library, look up published papers or search the web: the same second look
        const more = r.more && ((r.more.search || []).length || (r.more.papers || []).length || r.more.web) ? r.more : null;
        if (((r.read || []).length || more) && !opts.showRound) S.chatReadNext = { reads: r.read || [], more, msg: pending };
      }
      if (r.papers && r.papers.search && window.__rbFinder) window.__rbFinder.refresh();  // they're On deck too
    } catch (e) {
      if (round) {  // the follow-up round failed: the answer stays as it was, and says what it couldn't read
        delete pending.live;
        Object.assign(pending, { pending: false, ...before });
        if (!usageHeld(e)) toastErr(e, `${AI()} couldn't finish reading`);
        return;
      }
      if (usageHeld(e)) {  // you chose Stop at the plan warning (or the limit is reached): nothing failed, it wasn't sent
        takeOut(S.chat.indexOf(pending) - 1);
        S.chatBusy = false;
        renderChat();
        const ta = $('#chat-input');
        if (ta) { ta.value = ta.value.trim() ? `${question}\n${ta.value}` : question; ta.dispatchEvent(new Event('input')); ta.focus(); }
        toast(usageNote(e), 'info', { ms: 8000 });
        unqueueChat();
        return;
      }
      if (e.status === 409 && e.data && e.data.code === 'compact_required') {  // nearly as long as the AI holds: ask first
        takeOut(S.chat.indexOf(pending) - 1);
        S.chatBusy = false;
        renderChat();
        if (window.__rbCompact) setTimeout(() => window.__rbCompact.required(question, opts, e.data), 0);
        else { const ta = $('#chat-input'); if (ta && !ta.value) ta.value = question; }
        return;
      }
      if (e.status === 409 && (S.chatGeneral || pending.web)) {  // your own writing + web search: confirm once (Settings keep it)
        takeOut(S.chat.indexOf(pending) - 1);
        S.chatBusy = false;
        unqueueChat();
        renderChat();
        const ok = await confirmDialog('Send your own notes along with web search?',
          'Published papers go along as they are. Your own writing (notes, open questions, highlights, your summaries) would share this session with web search, and a web page the agent reads could try to get it to send that text somewhere. Private items never go. You can change this later in Settings › Library settings › Permissions.',
          'Allow and ask');
        if (ok === true || ok === 'ok') {
          try { await api('PUT', '/api/privacy/settings', { web_with_attachments: true }); } catch (e2) { toastErr(e2, 'Could not save that'); return; }
          setTimeout(() => sendChat(question, opts), 0);  // after this call's cleanup (finally) has run
          return;
        }
        const ta = $('#chat-input'); if (ta && !ta.value) { ta.value = question; ta.dispatchEvent(new Event('input')); }
        return;
      }
      userMsg.failed = true;
      delete pending.live;
      Object.assign(pending, { pending: false, error: true, content: e.message, question, ...(images.length ? { sendImages: images } : {}) });
      if ($('#chat').hidden) toastErr(e, `${AI()} couldn't answer`);  // (else it is said under the question)
    } finally {
      S.chatBusy = false; S.chatStop = null; S.chatStopped = false;
      if (S.chatPaper) savePaperThread(S.chatPaper.id, S.chat);
      persistChat();
      renderChat();
      if (S.voiceHook) S.voiceHook.done(pending);  // voice mode (static/voice.js): speak the rest, then listen
      chatDone();
    }
  }
  /** An answer has finished (here or in static/research.js): send the next queued message. If the answer
   *  failed or was cut off, nothing more goes out on its own: the queue goes back into the box to look at. */
  function chatDone() {
    emit('ai-done');  // AI usage (static/usage.js) refreshes its numbers
    // the text the AI asked to read goes first (once per question), then the pages to see, then the queue: each a
    // round of the same answer, which notes what it read ("Read page 2 of Khakoo et al."), never a message of yours
    const next = S.chatReadNext || S.chatShowNext;
    if (next) {
      if (S.chatReadNext) S.chatReadNext = null; else S.chatShowNext = null;
      const m = next.msg, i = S.chat.indexOf(m), q = i > 0 ? S.chat[i - 1] : null;
      if (m && q && q.role === 'user' && !m.cut && !m.error) {
        m.notes = [...(m.notes || []), ...(next.reads ? [...next.reads.map(readNote), ...moreNotes(next.more)] : next.views.map(viewNote))].slice(0, 6);
        renderChat();
        setTimeout(() => {
          if (!S.chatBusy) sendChat(q.content, next.reads ? { reads: next.reads, more: next.more, showRound: true, round: m } : { views: next.views, showRound: true, round: m });
          if (!S.chatBusy) answerSaved();  // (it could not go on)
        }, 0);
        return;
      }
      S.chatReadNext = null; S.chatShowNext = null;
    }
    answerSaved();
    if (!S.chatQueue.length) return;
    const last = S.chat[S.chat.length - 1];
    if (last && (last.error || last.cut)) { unqueueChat(); renderChat(); return; }
    setTimeout(() => {
      if (S.chatBusy || !S.chatQueue.length) return;
      if (!S.claudeOK) { unqueueChat(); renderChat(); claudeBlocked(); return; }
      sendChat(S.chatQueue.shift());
    }, 0);
  }
  /** Queued messages back into the chat box, unsent. */
  function unqueueChat() {
    if (!S.chatQueue.length) return;
    const ta = $('#chat-input');
    ta.value = [...S.chatQueue, ta.value].filter((x) => x.trim()).join('\n\n');
    S.chatQueue = [];
    ta.dispatchEvent(new Event('input'));
    toast('Not sent: your queued messages are back in the box.', 'info');
  }
  function retryChat(i) {
    const m = S.chat[i];
    if (!m || !m.error || S.chatBusy) return;
    const q = m.question, images = m.sendImages;
    takeOut(i - 1);  // the question that failed and the error
    sendChat(q, images ? { images } : {});
  }
  /** A question that has no answer, asked again (it is in the conversation once, at its end now). Its images were not kept. */
  async function askAgain(m) {
    if (S.chatBusy) { toast(`Wait for ${ai()} to finish the current answer first.`, 'info'); return; }
    if (claudeBlocked()) return;
    // another window may have it answered by now, or just be at it
    if (await Drafts.isElsewhere(chatKey(), m.content)) { renderChat(); return; }
    await persistChat();
    if (S.chatBusy || !S.chat.includes(m)) return;
    if (!unanswered(m)) { renderChat(); return; }
    const q = m.sel ? `${m.content}\n\nThis is about the passage on p. ${m.sel.page}: “${m.sel.text}”` : m.content;
    if (!m.imagesDropped) { sendChat(q, { again: m, ...(m.make ? { make: m.make } : {}) }); return; }
    const ta = $('#chat-input');
    ta.value = ta.value.trim() ? `${q}\n${ta.value}` : q;
    takeOut(S.chat.indexOf(m), 1);
    ta.dispatchEvent(new Event('input')); ta.focus();
    persistChat(); renderChat();
    toast(`The question is back in the box. ${m.imagesDropped === 1 ? 'Its image was' : 'Its images were'} not kept: attach ${m.imagesDropped === 1 ? 'it' : 'them'} again, then send.`, 'info');
  }

  $('#chat-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const ta = $('#chat-input');
    const CI = window.__rbChatImages;  // pasted, dropped or attached images (static/chatimg.js)
    const hasImages = !!(CI && CI.count());
    if (!ta.value.trim() && !hasImages) return;
    if (!statusKnown) { const f = e.target; firstStatus.then(() => f.requestSubmit()); return; }  // not known yet
    if (!S.claudeOK) { claudeBlocked(); return; }
    if (window.__rbMimic && window.__rbMimic.busy()) { toast('Still reading the old deck…', 'info'); return; }
    if (hasImages && S.chatBusy) { toast(`Images go with the next question once ${ai()} has finished this answer.`, 'info'); return; }
    if (hasImages && CI.busy()) { toast('Still preparing your image…', 'info'); return; }
    if (window.__rbChatFiles && window.__rbChatFiles.busy()) { toast('Still reading your PDF…', 'info'); return; }
    const images = hasImages ? CI.take() : [];
    const q = ta.value.trim() ? ta.value : 'Look at the image' + (images.length === 1 ? '' : 's') + ' I attached.'; ta.value = ''; ta.style.height = '';
    $('#chat-preview').innerHTML = '';
    if (S.chatBusy) {  // still answering: queue it, sent once the answer finishes (chatDone)
      S.chatQueue.push(q.trim()); keepBox();
      renderChat();  // under the answer; the view stays with the answer being written (Jump to latest shows it)
      return;
    }
    sendChat(q, images.length ? { images } : {});
  });
  // LaTeX helper first, so its autocomplete gets Enter before "send" does
  const chatLE = latex($('#chat-input'), $('#chat-preview'));
  $('#chat-input').addEventListener('input', () => { const p = $('#chat-preview'); if (!/[$\\]/.test($('#chat-input').value)) p.innerHTML = ''; });
  $('#chat-input').addEventListener('keydown', (e) => {
    // Esc while an answer is written stops it (a popup of the LaTeX helper takes Esc first)
    if (e.key === 'Escape' && !e.defaultPrevented && !e.isComposing && S.chatBusy && S.chatStop) { e.preventDefault(); e.stopPropagation(); stopChat(); return; }
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !e.defaultPrevented) { e.preventDefault(); $('#chat-form').requestSubmit(); }
  });
  // the send button is Stop while an answer is written (paintSendButton): a click stops, it doesn't submit
  $('#btn-chat-send').addEventListener('click', (e) => {
    if (S.chatBusy && S.chatStop) { e.preventDefault(); e.stopImmediatePropagation(); stopChat(); $('#chat-input').focus(); }
  }, true);
  void chatLE;
  $('#chat-input').addEventListener('input', (e) => { const t = e.target; t.style.height = 'auto'; t.style.height = Math.min(160, t.scrollHeight + 2) + 'px'; });
  // A question being typed (Drafts) is back in the box the next time the app opens, until it is sent or deleted.
  $('#chat-input').addEventListener('input', () => firstStatus.then(keepBox));
  firstStatus.then(async () => {
    const ta = $('#chat-input'), left = await Drafts.left('chat');  // of each window that was closed
    if (!left.length || ta.value) return;
    ta.value = left.map(([, d]) => d.text || d).join('\n\n'); ta.dispatchEvent(new Event('input'));
    for (const [name] of left) if (name !== Drafts.own('chat')) Drafts.drop(name);
  });
  $('#btn-chat-clear').addEventListener('click', async () => {
    if (S.chatBusy) { toast('Wait for the current answer to finish first.', 'info'); return; }
    S.chatGen = (S.chatGen || 0) + 1;  // a remembered conversation still loading (restoreChat) doesn't come back
    const had = keepable(S.chat).length;
    if (!await archiveChat()) return;
    S.chat = []; asked.clear(); keepBox(); setAnswers(chatKey(), []); S.chatSummarised = false; if (S.chatPaper) savePaperThread(S.chatPaper.id, S.chat); persistChat();
    // a new conversation starts with nothing attached: what you attached (papers, notes, questions, regions) and
    // images waiting in the question box went with the last one
    S.chatAttach = []; saveAttach(); renderAttachChips();
    if (window.__rbChatImages && window.__rbChatImages.clear) window.__rbChatImages.clear();
    if (window.__rbMimic) window.__rbMimic.clear();
    renderChatScope(); renderChat();
    if (had) toast('Started a new conversation. The last one is in Past chats.', 'ok', { action: { label: 'Past chats', fn: openPastChats } });
  });
  $('#btn-chat-history').addEventListener('click', () => openPastChats());

  // ---------- Continue on your phone: the conversation as one prompt for any AI app (app/chats.py handoff) ----------
  // Nothing is sent: you copy it (on a Mac and iPhone with the same Apple ID, paste it on the phone) or share it.
  // Private notes stay out, as in an export.
  async function continueOnPhone() {
    if (S.chatBusy) { toast('Wait for the current answer to finish first.', 'info'); return; }
    const msgs = keepable(S.chat);
    if (!msgs.length) { toast('Ask something first: there’s nothing to continue yet.', 'info'); return; }
    let r;
    try { r = await api('POST', `/api/chats/${encodeURIComponent(chatKey())}/handoff`, { messages: msgs }); }
    catch (e) { toastErr(e, 'Could not write out the conversation'); return; }
    const notes = [];
    if (r.left_out) notes.push(`${r.left_out === 1 ? 'One message quotes' : `${r.left_out} messages quote`} a private note, so ${r.left_out === 1 ? 'it’s' : 'they’re'} left out.`);
    if (r.condensed) notes.push(`The oldest ${r.condensed} messages are condensed to fit.`);
    CMD.panel({ title: 'Continue on your phone', className: 'ho-sheet', render: (body, { close }) => {
      const ta = h('textarea', { class: 'ho-text', readonly: '', rows: 10, 'aria-label': 'The prompt' });
      ta.value = r.text;
      const copy = h('button', { class: 'btn btn-primary', type: 'button', text: 'Copy prompt', onclick: async () => {
        if (await copyText(r.text)) { copy.textContent = 'Copied'; toast('Copied. Paste it into the AI app on your phone.', 'ok'); setTimeout(close, 700); }
        else { ta.focus(); ta.select(); toast('Could not copy it. It’s selected: press ⌘C.', 'info'); }
      } });
      const share = navigator.share ? h('button', { class: 'btn', type: 'button', text: 'Share…', onclick: () => {
        navigator.share({ title: 'Conversation from research brain', text: r.text }).catch(() => { /* cancelled */ });
      } }) : null;
      body.replaceChildren(...[
        h('p', { class: 'ho-lead', text: 'Paste this into the AI app on your phone (Claude, ChatGPT, Gemini…) and keep talking there. It holds the conversation and the papers it drew on. Nothing is sent from here.' }),
        notes.length ? h('p', { class: 'ho-note', text: notes.join(' ') }) : null,
        ta,
        h('div', { class: 'ho-actions' }, copy, share),
        h('p', { class: 'ho-hint', text: 'On a Mac and an iPhone signed in to the same Apple ID, copy it here and paste on the phone (Universal Clipboard). What you say there doesn’t come back to research brain.' })].filter(Boolean));
      setTimeout(() => copy.focus(), 0);
    } });
  }
  $('#btn-chat-handoff').addEventListener('click', () => continueOnPhone());

  // ---------- Past chats: a new conversation keeps the last one (as <key>~<stamp>, app/chats.py) ----------
  /** Keep the conversation on screen as an earlier one, so starting another doesn't lose it. */
  async function archiveChat(key = chatKey(), thread = S.chat, title = chatTitle()) {
    const msgs = keepable(thread);
    if (!msgs.length) return true;
    try { await api('PUT', `/api/chats/${encodeURIComponent(key + '~' + Date.now().toString(36))}`, { messages: msgs, title, library: Drafts.lib }); return true; }
    catch (e) { toastErr(e, 'The conversation could not be kept in Past chats, so it stays open'); return false; }
  }
  function chatScopeName(base, title) {
    if (base === 'library') return 'Library';
    if (base === 'general') return 'General';
    if (base.startsWith('paper-')) return 'Paper: ' + truncate(nodeTitle(base.slice(6)) || title || base.slice(6), 60);
    if (base.startsWith('topics-')) return 'Regions: ' + truncate(title || base.slice(7).split('+').join(', '), 60);
    return title || base;
  }
  const whenText = (t) => {
    if (!t) return '';
    const d = new Date(t * 1000), mins = (Date.now() - d) / 60000;
    if (mins < 1) return 'just now';
    if (mins < 60) return `${Math.round(mins)} min ago`;
    if (mins < 60 * 24) return `${Math.round(mins / 60)} h ago`;
    return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: d.getFullYear() === new Date().getFullYear() ? undefined : 'numeric' });
  };
  function openPastChats() {
    const CMD = window.RB && window.RB.commands;
    if (!CMD || !CMD.panel) return;
    CMD.panel({ title: 'Past chats', className: 'pc-sheet', render: async (body) => {
      body.replaceChildren(h('div', { class: 'pc-empty', text: 'Loading' }));
      let rows = [];
      try { const r = await api('GET', '/api/chats'); rows = Array.isArray(r) ? r : (r && r.threads) || []; } catch (e) { body.replaceChildren(h('div', { class: 'pc-empty', text: 'Could not load your conversations.' })); return; }
      const held = rows.filter((t) => t.held).length;
      rows = rows.filter((t) => t.count > 0);
      const heldNote = held ? h('div', { class: 'pc-empty', text: `${held === 1 ? 'One conversation is' : `${held} conversations are`} not listed: research brain can’t open ${held === 1 ? 'its file' : 'their files'} just now. Another program may be using ${held === 1 ? 'it' : 'them'}, or your cloud folder has not downloaded ${held === 1 ? 'it' : 'them'} yet. Nothing is lost: open Past chats again in a moment.` }) : null;
      if (held && !rows.length) { body.replaceChildren(heldNote); return; }
      if (!rows.length) { body.replaceChildren(h('div', { class: 'pc-empty', text: 'No conversations yet. They’re kept here as you talk with ' + ai() + '.' })); return; }
      const cur = chatKey();
      body.replaceChildren(...(heldNote ? [heldNote] : []), h('div', { class: 'pc-list' }, rows.map((t) => {
        const [base, stamp] = t.key.split('~');
        const now = !stamp && base === cur;
        const del = h('button', { class: 'btn btn-text btn-sm pc-del', type: 'button', text: 'Delete', title: 'Delete this conversation',
          onclick: async (e) => {
            e.stopPropagation();
            try { await api('DELETE', `/api/chats/${encodeURIComponent(t.key)}`); } catch (err) { toastErr(err, 'Could not delete it'); return; }
            if (now || (!stamp && S.chatThreads[base])) { S.chatThreads[base] = []; if (now) { S.chatGen = (S.chatGen || 0) + 1; S.chat = []; renderChat(); } }
            if (!stamp) setAnswers(base, []);
            if (!stamp && base.startsWith('paper-')) savePaperThread(base.slice(6), []);
            row.remove();
          } });
        const row = h('div', { class: 'pc-row' + (now ? ' now' : ''), role: 'button', tabindex: '0', title: now ? 'The conversation you’re in' : 'Open this conversation',
          onclick: () => { if (now) { CMD.close(false); openChat(); return; } CMD.close(false); openPastChat(t); },
          onkeydown: (e) => { if (e.key === 'Enter') row.click(); } },
          h('div', { class: 'pc-top' }, h('span', { class: 'pc-scope', text: chatScopeName(base, t.title) }),
            h('span', { class: 'pc-when', text: (now ? 'Open now · ' : !stamp ? 'Current · ' : '') + whenText(t.updated) }), del),
          h('div', { class: 'pc-first', text: t.first || '(no question)' }),
          h('div', { class: 'pc-n', text: `${Math.ceil(t.count / 2)} question${t.count > 2 ? 's' : ''}` + (t.summarised ? ', older part summarised' : '') }));
        return row;
      })));
    } });
  }
  /** Open a conversation from Past chats in its own scope. An earlier one becomes the current conversation
   *  there again (and the one that was current there is kept in Past chats). */
  async function openPastChat(t) {
    const [base, stamp] = t.key.split('~');
    chatPicked = stamp ? '' : base;  // the current conversation of a scope, picked: it opens however old it is
    let ok;
    if (base === 'general') { ok = setChatScope(null, null, true); if (ok !== false) { try { const d = await api('GET', '/api/privacy'); S.webAllowed = !!(d && d.settings && d.settings.web_search); } catch { S.webAllowed = false; } } }
    else if (base === 'library') ok = setChatScope(null);
    else if (base.startsWith('paper-')) ok = setChatScope(base.slice(6));
    else if (base.startsWith('topics-')) {
      const names = (t.title || '').split(', ');
      ok = setChatScope(null, base.slice(7).split('+').map((slug, i) => ({ slug, name: names[i] || slug })));
    }
    if (ok === false) return;
    openChat();
    if (stamp) {
      let d;
      try { d = await api('GET', `/api/chats/${encodeURIComponent(t.key)}`); } catch (e) { toastErr(e, 'Could not open that conversation'); return; }
      await restoreChat(base);
      if (!await archiveChat(base, S.chat, chatTitle())) return;
      setAnswers(base, []);
      S.chatGen = (S.chatGen || 0) + 1;
      S.chat = tidyRounds(d.messages || []).map((m) => ({ ...m, passages: [] }));
      S.chatSummarised = !!d.summary;
      S.chatThreads[base] = S.chat;
      if (S.chatPaper) savePaperThread(S.chatPaper.id, S.chat);
      if (await persistChat(base, S.chat, d.title || chatTitle())) {  // (not saved: it stays in Past chats)
        try { await api('DELETE', `/api/chats/${encodeURIComponent(t.key)}`); } catch { /* it stays listed; harmless */ }
      }
    } else {
      await restoreChat(base);
    }
    chatFollow = true;
    renderChatScope();
    renderChat();
  }
  $('#cs-clear').addEventListener('click', () => { if (setChatScope(null) !== false) { renderChat(); $('#chat-input').focus(); } });
  $('#cs-open').addEventListener('click', () => { if (S.chatPaper) openNote(S.chatPaper.id, { center: true }); else if (S.chatTopics) chooseChatTopics(); });
  for (const b of document.querySelectorAll('.chat-modes button')) b.addEventListener('click', () => {
    const m = b.dataset.mode;
    if (m === 'general') chatGeneral();
    else if (m === 'topics') chooseChatTopics();
    else if (setChatScope(null) !== false) { renderChat(); $('#chat-input').focus(); }
  });
  const csAttach = $('#cs-attach');
  if (csAttach) csAttach.addEventListener('click', () => chooseAttachments());
  const csWeb = $('#cs-web');
  if (csWeb) csWeb.addEventListener('change', (e) => { S.chatWeb = e.target.checked; renderChatScope(); });
  // web search is offered in every scope when Settings allow it (read at start, and when the setting is changed)
  api('GET', '/api/privacy').then((d) => { S.webAllowed = !!(d && d.settings && d.settings.web_search); renderChatScope(); }).catch(() => {});
  window.addEventListener('rb:privacy-settings', (e) => { S.webAllowed = !!(e.detail && e.detail.web_search); renderChatScope(); });
  $('#cs-related').addEventListener('change', (e) => { S.chatRelated = e.target.checked; });
  // (dictation mic wiring lives in static/dictation.js)
  $('#btn-chat-close').addEventListener('click', closeChat);
  // Click off the chat onto the map and it closes. The other side windows next to it (the note panel, "Why are
  // these connected?", the note's reopen tab) are not "off": each closes only with its own X or Esc, so closing
  // or using one never closes the chat beside it. A drag (panning the map, selecting text that started in the
  // chat) doesn't count, nor does the top bar (its menus and search work alongside the chat), nor the dialogs,
  // menus and messages the chat itself opens.
  {
    const KEEP = '#chat, #panel, #explain, .reopen-tab, #topbar, #tasks, #btn-chat, #modal, .modal, [role="dialog"], [role="menu"], .menu, .node-menu, .toast, #toasts, .mm, .rbk-ov, .rbk-sheet, .fp-sheet, .mc-bar, .ug-ov, .win-caption';  // .mc-bar: copying an equation (static/mathcopy.js); .win-caption: the Windows window's own minimise, maximise and close (static/live.js)
    let down = null;
    document.addEventListener('pointerdown', (e) => {
      down = $('#chat').hidden || e.button !== 0 || (e.target.closest && e.target.closest(KEEP)) ? null : { x: e.clientX, y: e.clientY };
    }, true);
    document.addEventListener('pointerup', (e) => {
      const d = down; down = null;
      if (!d || $('#chat').hidden || Math.hypot(e.clientX - d.x, e.clientY - d.y) > 5) return;
      if (e.target.closest && e.target.closest(KEEP)) return;
      closeChat();
    }, true);
  }
  $('#btn-chat').addEventListener('click', () => {
    if (!$('#chat').hidden) { closeChat(); return; }
    openChat();
  });

  // ======================================================================
  // Imports
  // ======================================================================
  async function importPdfs(files, section = null) {
    const pdfs = Array.from(files || []).filter((f) => f && (f.type === 'application/pdf' || /\.pdf$/i.test(f.name)));
    if (!pdfs.length) { toast('Only PDF files can be added. Drop a .pdf file.', 'error'); return; }
    let last = null;
    const seq0 = openSeq;
    for (const f of pdfs) {
      const t = task(f.name);
      try {
        const note = await upload('/api/import/pdf', f, (p) => t.progress(p));
        last = note;
        if (section) { try { await intoSection(note, section); } catch { /* added either way */ } }
        addedToast(note);
      } catch (e) {
        toastErr(e, `Could not add ${f.name}`);
      } finally { t.done(); }
    }
    if (last) { await refreshGraph(); openOrOffer(last, seq0); }
  }

  function addedToast(note) {
    if (note.duplicate) toast(note.same_file ? `You already have this exact file: “${truncate(tt(note.title), 60)}”. No second copy was made.` : `Already in your library: “${truncate(tt(note.title), 60)}”`, 'info');
    else if (note.possible_duplicate) toast(`Added “${truncate(tt(note.title), 60)}”. It looks like “${truncate(tt(note.possible_duplicate.title), 60)}”, which you already have: open it to merge the two.`, 'info', { ms: 8000 });
    else toast(`Added “${truncate(tt(note.title), 70)}”`, 'ok');
    if (note.downloads_copy) offerTrashDownload(note.downloads_copy);
    if (window.__rbOcr) window.__rbOcr.imported(note);  // a scan: offer to recognise its text (static/ocr.js)
  }

  /** The file just added is still in Downloads (same name, same bytes): offer to send that copy to the Trash,
   *  so the papers folder holds the only one. */
  function offerTrashDownload(path) {
    const name = path.split(/[\\/]/).pop();
    toast(`“${truncate(name, 50)}” is also in your Downloads. Your library has its own copy.`, 'info', {
      ms: 12000,
      action: { label: 'Move that copy to Trash…', fn: async () => {
        const ok = await confirmDialog(`Move “${truncate(name, 50)}” to the Trash?`,
          `Your library keeps its own copy, so nothing in research brain changes. The one in Downloads goes to the computer's Trash, where you can still get it back.`, 'Move to Trash');
        if (ok !== true) return;
        try {
          const r = await api('POST', '/api/papers/trash-copies', { paths: [path] });
          toast(r.trashed.length ? 'Moved to the Trash.' : 'Left it where it is (it no longer matches the library copy).', r.trashed.length ? 'ok' : 'info');
        } catch (e) { toastErr(e, 'Could not move it to the Trash'); }
      } },
    });
  }

  /** Open a freshly imported note unless the user opened something else meanwhile (then offer it). */
  function openOrOffer(note, seq0) {
    // you opened something else meanwhile: don't take it away, offer this one
    if (openSeq !== seq0 && !panel.hidden) {
      toast(`Ready: “${truncate(tt(note.title), 60)}”`, 'ok', { action: { label: 'Open', fn: () => openNote(note.id, { center: true }) } });
    } else openNote(note.id, { center: true });
  }

  async function attachPdf(id, file, btn) {
    if (!(file.type === 'application/pdf' || /\.pdf$/i.test(file.name))) { toast('That file is not a PDF. Choose a .pdf file.', 'error'); return; }
    const t = task('Attach: ' + file.name);
    if (btn) btn.disabled = true;
    try {
      await upload(`/api/notes/${encodeURIComponent(id)}/pdf`, file, (p) => t.progress(p));
      toast('PDF attached', 'ok');
      if (S.cur && S.cur.id === id) await reloadCur();
      refreshGraph();
    } catch (e) {
      toastErr(e, 'Could not attach the PDF');
      if (btn && btn.isConnected) btn.disabled = false;
    } finally { t.done(); }
  }

  /** "Through your library" (app/libraryget.py): the paper's page through your library's sign-in, in your browser;
   *  meanwhile the app watches Downloads and attaches its PDF when it arrives. With no library link set yet, it
   *  says where to add one. */
  S.libraryProxy = '';
  api('GET', '/api/settings').then((r) => { S.libraryProxy = (r && r.library_proxy) || ''; if (S.libraryProxy && S.cur && S.cur.type === 'paper') reloadCur(); }).catch(() => {});
  window.addEventListener('rb:settings-changed', (e) => { S.libraryProxy = (e.detail && e.detail.library_proxy) || ''; if (S.cur && S.cur.type === 'paper') reloadCur(); });
  function libraryButton(n) {
    const tip = 'Open it with your library’s subscription (your browser, your account). Download its PDF there and it’s attached here';
    if (!S.libraryProxy) {
      return h('button', { class: 'btn btn-text', 'data-act': 'library', title: tip, onclick: () => {
        toast('Add your library’s sign-in link first (Settings › Adding papers › Your library).', 'info',
          { ms: 9000, action: { label: 'Settings', fn: () => window.__rbSettings && window.__rbSettings.open('library') } });
      } }, 'Through your library');
    }
    const t = n.doi ? 'https://doi.org/' + n.doi : httpUrl(n.url);
    const href = S.libraryProxy.includes('{url}') ? S.libraryProxy.replace('{url}', t) : S.libraryProxy + t;
    return h('a', { class: 'btn btn-text', href, target: '_blank', rel: 'noopener noreferrer', 'data-act': 'library', title: tip, onclick: () => {
      api('POST', `/api/notes/${encodeURIComponent(n.id)}/library-access`)
        .then(() => toast('Opened through your library. Download the PDF there: it’s attached here when it lands in Downloads.', 'info', { ms: 9000 }))
        .catch((e) => toastErr(e, 'Could not open it through your library'));
    } }, 'Through your library');
  }

  /** Where to read a paper you don't have the PDF of, in the browser (nothing is downloaded or stored):
   *  arXiv's PDF, else the open-access PDF Semantic Scholar knows, else the publisher's page via the DOI,
   *  else the saved link, else its Semantic Scholar page. */
  function onlineView(n) {
    const arx = String(n.arxiv || '').replace(/^arxiv:/i, '').trim();
    if (arx) return { href: `https://arxiv.org/pdf/${encodeURIComponent(arx).replace(/%2F/g, '/')}`, title: 'Read it on arXiv (opens a new tab; nothing is downloaded)' };
    if (httpUrl(n.oa_pdf)) return { href: httpUrl(n.oa_pdf), title: 'Read the open-access PDF online (opens a new tab)' };
    if (n.doi) return { href: 'https://doi.org/' + encodeURI(n.doi), title: 'Open it on the publisher’s site through its DOI (your browser, your access)' };
    if (httpUrl(n.url)) return { href: httpUrl(n.url), title: 'Open its page (new tab)' };
    if (n.s2_id) return { href: 'https://www.semanticscholar.org/paper/' + encodeURIComponent(n.s2_id), title: 'Open it on Semantic Scholar' };
    return null;
  }

  /** A quiet note on whether a paper can be read without an account: an open or closed lock and a few words,
   *  the details on hover. When a free copy exists elsewhere (a repository, the author's page), `link` is
   *  pointed at it. Unknown access shows nothing. */
  const LOCK_OPEN = '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M5 7V5a3 3 0 0 1 5.8-1" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><rect x="3" y="7" width="10" height="7" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>';
  const LOCK_SHUT = '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M5 7V5a3 3 0 0 1 6 0v2" fill="none" stroke="currentColor" stroke-width="1.4"/><rect x="3" y="7" width="10" height="7" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>';
  const ACCESS = {
    open: { icon: LOCK_OPEN, text: 'Free to read', tip: 'A free, legal copy is online, so you won’t need an account.' },
    free: { icon: LOCK_OPEN, text: 'Free on the publisher’s site', tip: 'Free to read on the publisher’s site, which may ask you to register (no payment).' },
    closed: { icon: LOCK_SHUT, text: 'Paywalled', tip: 'The publisher asks for a subscription or an account. Your library’s login usually works; or attach the PDF if you have it.' },
  };
  function accessBadge(state, el = h('span', { class: 'access-badge' })) {
    const a = ACCESS[state];
    if (!a) { el.hidden = true; return el; }
    el.hidden = false; el.className = `access-badge ${state}`; el.title = a.tip;
    el.innerHTML = `${a.icon}<span>${esc(a.text)}</span>`;
    return el;
  }
  async function showAccess(n, link, badge, retarget = true) {
    let r;
    try { r = await api('GET', `/api/notes/${encodeURIComponent(n.id)}/access`); } catch { return; }
    if (!badge.isConnected) return;
    accessBadge(r.state, badge);
    if (retarget && httpUrl(r.url) && r.state !== 'closed') {
      link.href = httpUrl(r.url);
      link.title = r.via === 'arxiv' ? 'Read it on arXiv (opens a new tab; nothing is downloaded)' : 'Read the free copy online (opens a new tab; nothing is downloaded)';
    }
  }

  /** "Get the PDF" on a linked paper: (a) a free legal copy (the server's open-access lookup), else
   *  (b) the browser extension's "Save PDF too" on the article page, which uses the user's own access. */
  async function getPdf(n, btn) {
    const id = n.id;
    const extHint = 'Open the article and click “Save PDF too” in the research_brain browser extension while signed in to the site.';
    if (btn) { btn.disabled = true; btn.replaceChildren(h('span', { class: 'spin' }), 'Looking for a free copy'); }
    const reset = () => { if (btn && btn.isConnected) { btn.disabled = false; btn.textContent = 'Get the PDF'; } };
    const hint = () => {
      if (btn && btn.isConnected && btn.parentNode && !btn.parentNode.parentNode.querySelector('.get-pdf-hint')) btn.parentNode.after(h('p', { class: 'get-pdf-hint', text: extHint }));
    };
    let st;
    try { st = await api('POST', `/api/notes/${encodeURIComponent(id)}/acquire`); }
    catch (e) { reset(); hint(); toast(`Open-access lookup isn’t available (${e.message}). ${extHint}`, 'info'); return; }
    for (let i = 0; st && st.state === 'running' && i < 120; i++) {
      await new Promise((r) => setTimeout(r, 1000));
      try { st = await api('GET', `/api/notes/${encodeURIComponent(id)}/acquire`); } catch { break; }
    }
    if (st && (st.state === 'found' || st.state === 'has-pdf' || st.has_pdf)) {
      toast('Found a free copy. The PDF is attached.', 'ok');
      if (S.cur && S.cur.id === id) await reloadCur();
      refreshGraph();
      return;
    }
    reset();
    if (st && st.state === 'no-space') { toast(st.message || 'Not enough disk space for the PDF.', 'error'); return; }
    if (st && st.message && /^You stopped/.test(st.message)) { toast(st.message, 'info'); return; }
    hint();
    toast(`No free copy found. ${extHint}`, 'info');
  }

  /** "Refresh metadata": POST /api/notes/{id}/refresh-metadata (Crossref / arXiv / PubMed / ... by identifier). */
  async function refreshMetadata(id, btn) {
    if (btn) { btn.disabled = true; btn.replaceChildren(h('span', { class: 'spin' }), 'Looking up'); }
    try {
      const out = await api('POST', `/api/notes/${encodeURIComponent(id)}/refresh-metadata`, { keep_edits: true });
      const m = out.metadata || {};
      const names = { crossref: 'Crossref', datacite: 'DataCite', arxiv: 'arXiv', pubmed: 'PubMed', openlibrary: 'Open Library', osti: 'OSTI', ntrs: 'NASA NTRS', 'translation-server': 'Zotero translation-server', s2: 'Semantic Scholar', page: 'the article page' };
      if (!m.found) toast('No record found for this paper’s identifiers. You can edit the details by hand.', 'info');
      else toast(m.changed ? `Metadata updated from ${names[m.source] || m.source}.` : `Metadata already matches ${names[m.source] || m.source}.`, 'ok');
      if (S.cur && S.cur.id === id) await reloadCur();
      refreshGraph();
    } catch (e) {
      toastErr(e, 'Could not refresh the metadata');
    } finally {
      if (btn && btn.isConnected) { btn.disabled = false; btn.textContent = 'Refresh metadata'; }
    }
  }

  // ---------- adding a paper straight into a section ----------
  /** The sections, by name (for the Add menu's picker and the Add to library menus). */
  const sectionList = () => (S.clusters || []).filter((c) => c.label).sort((a, b) => a.label.localeCompare(b.label));
  function fillSectionPicker() {
    const sel = $('#add-section');
    if (!sel) return;
    const keep = sel.value;
    sel.replaceChildren(h('option', { value: '', text: 'Sort automatically, by similarity' }),
      ...sectionList().map((c) => h('option', { value: String(c.id), text: `${truncate(c.label, 48)} (${c.count != null ? c.count : c.size})` })));
    sel.value = [...sel.options].some((o) => o.value === keep) ? keep : '';
  }
  /** the section picked in the Add menu, or null */
  const chosenSection = () => { const v = ($('#add-section') || {}).value; return v ? (S.clusters || []).find((c) => String(c.id) === v) || null : null; };
  /** After a paper is added: into the chosen section (none chosen: the map sorts it by similarity). */
  async function intoSection(note, section) {
    if (!note || !note.id || !section) return;
    await refreshGraph();
    await putInSection({ id: note.id, title: note.title || '' }, section);
  }
  /** "Add to library" elsewhere (Find papers, the chat's paper cards): pick a section, or let the map sort it.
   *  Resolves to a section, null for automatic, or undefined if you closed the menu. */
  function chooseSection(e) {
    const list = sectionList();
    if (!list.length) return Promise.resolve(null);
    return new Promise((resolve) => {
      let done = false;
      const pick = (v) => { if (!done) { done = true; resolve(v); } };
      const items = [menuItem('Sort automatically', 'it joins the papers it’s most like', () => pick(null)),
        h('div', { class: 'menu-sep' }), h('div', { class: 'menu-label', text: 'Into a region' }),
        ...list.map((c) => menuItem(truncate(c.label, 44), `${c.count != null ? c.count : c.size} papers`, () => pick(c)))];
      const r = e && e.currentTarget && e.currentTarget.getBoundingClientRect ? e.currentTarget.getBoundingClientRect() : null;
      showMenu('Add to library', items, r ? { clientX: r.left, clientY: r.bottom + 4 } : e);
      const watch = setInterval(() => { if (!nodeMenuEl) { clearInterval(watch); pick(undefined); } }, 200);
    });
  }

  async function lookup(query, btn, input) {
    query = (query || '').trim();
    if (!query) { input && input.focus(); toast('Type a DOI, arXiv id, URL or title first.', 'info'); return; }
    const label = btn ? btn.textContent : '';
    if (btn) { btn.disabled = true; btn.replaceChildren(h('span', { class: 'spin' }), 'Adding'); }
    const t = task('Lookup: ' + truncate(query, 40));
    const seq0 = openSeq;
    t.label('Looking up');
    try {
      const section = chosenSection();
      const note = await api('POST', '/api/import/lookup', { query });
      if (input) input.value = '';
      if (note.duplicate) { S.placeNext = null; toast(`Already in your library: “${truncate(tt(note.title), 60)}”`, 'info'); }
      else toast(`Added “${truncate(tt(note.title), 70)}”`, 'ok');
      await refreshGraph();
      if (section) await intoSection(note, section);
      openOrOffer(note, seq0);
    } catch (e) {
      toastErr(e, 'Could not add the paper');
    } finally {
      t.done();
      if (btn) { btn.disabled = false; btn.textContent = label; }
    }
  }

  async function newNote() {
    const btn = $('#btn-new-note');
    btn.disabled = true;
    // Until the new note opens, the previous note's fields must not take keystrokes: otherwise typing
    // right after "Write a note" renames whatever was open before.
    const pb = $('#panel-body');
    if (document.activeElement && pb && pb.contains(document.activeElement)) document.activeElement.blur();
    await flushSave();
    if (pb) pb.inert = true;
    try {
      const note = await api('POST', '/api/notes', { type: 'note', title: 'Untitled note' });
      await refreshGraph();
      S.bodyMode[note.id] = 'edit';
      if (pb) pb.inert = false;  // openNote renders the new note and focuses its title
      undoableCreate(note.id, note.title || 'Untitled note');
      await openNote(note.id, { center: true, focusTitle: true });
    } catch (e) { toastErr(e, 'Could not create the note'); }
    finally { btn.disabled = false; if (pb) pb.inert = false; }
  }

  // ======================================================================
  // Wiring
  // ======================================================================
  // ---------- top-bar menus (Add / View) ----------
  const menus = [['#btn-add-menu', '#add-menu'], ['#btn-view-menu', '#view-menu']];
  function closeMenus(except) {
    let closed = false;
    for (const [b, m] of menus) {
      if (m === except || $(m).hidden) continue;
      $(m).hidden = true; $(b).setAttribute('aria-expanded', 'false'); closed = true;
    }
    return closed;
  }
  function openMenu(btnSel, menuSel) {
    if (menuSel === '#add-menu') fillSectionPicker();  // the sections as they are now
    closeMenus(menuSel);
    $(menuSel).hidden = false; $(btnSel).setAttribute('aria-expanded', 'true');
    const first = $('input:not([type=checkbox]):not([type=range]), .menu-item, input', $(menuSel));
    if (menuSel === '#add-menu') { const i = $('#lookup-input'); i.focus(); i.select(); }
    else if (first && first.focus) first.focus({ preventScroll: true });
  }
  for (const [b, m] of menus) {
    $(b).addEventListener('click', (e) => { e.stopPropagation(); if ($(m).hidden) openMenu(b, m); else closeMenus(); });
  }
  document.addEventListener('pointerdown', (e) => { if (!e.target.closest('.menu-wrap')) closeMenus(); });

  $('#btn-add-pdf').addEventListener('click', () => { closeMenus(); $('#pdf-input').click(); });
  $('#btn-import-folder').addEventListener('click', () => { closeMenus(); if (window.__rbBulk) window.__rbBulk.pickFolder(); });
  $('#btn-link-folder').addEventListener('click', () => { closeMenus(); if (window.__rbBulk) window.__rbBulk.pickLinkFolder(); });
  $('#btn-import-bookmarks').addEventListener('click', () => { closeMenus(); if (window.__rbBulk) window.__rbBulk.pickBookmarks(); });
  $('#pdf-input').addEventListener('change', (e) => { const fs = Array.from(e.target.files || []); e.target.value = ''; if (fs.length) importPdfs(fs, chosenSection()); });
  $('#lookup-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const q = $('#lookup-input').value.trim();
    if (q) closeMenus();  // progress + result show as a task and toast
    await lookup(q, $('#btn-lookup'), $('#lookup-input'));
  });
  $('#empty-lookup-form').addEventListener('submit', (e) => { e.preventDefault(); lookup($('#empty-lookup-input').value, $('button', e.currentTarget), $('#empty-lookup-input')); });
  $('#btn-new-note').addEventListener('click', () => { closeMenus(); newNote(); });
  $('#empty-state').addEventListener('click', (e) => {
    const a = e.target.closest('[data-action]');
    if (!a) return;
    if (a.dataset.action === 'pick-pdf') $('#pdf-input').click();
    if (a.dataset.action === 'new-note') newNote();
  });
  $('#btn-panel-close').addEventListener('click', closePanel);
  $('#btn-explain-close').addEventListener('click', closeExplain);
  $('#btn-explain-refresh').addEventListener('click', (e) => {
    if (claudeBlocked(e.currentTarget) || !S.explain) return;
    openExplain(S.explain.a, S.explain.b, true);
  });
  $('#btn-zoom-fit').addEventListener('click', () => { if (S.focusCluster != null) unfocusRegion(); else if (fg) smoothFit(T(700), 70); });
  graphEl.addEventListener('pointermove', (e) => {
    if (e.pointerType === 'touch') return;
    // the graph works out what's under the pointer only while it draws; it pauses when nothing moves, so
    // wake it briefly or it keeps the last dot you hovered (and a right-click on empty map opens that dot's menu)
    kick(120);
    if (S.dragging) return;  // the dragged dot's drop target lights instead (dropHint)
    const sh = S.hover ? null : subHit(e);
    if ((sh ? sh.sub : null) !== (S.hoverSub ?? null)) { S.hoverSub = sh ? sh.sub : null; kick(300); }
    if (sh) { graphEl.style.cursor = 'pointer'; return; }
    const r = S.hover ? null : labelHit(e);
    const id = r ? r.cid : null;
    if (r && S.hoverLink) setHoverLink(null);
    if (id !== (S.hoverRegion ?? null)) { S.hoverRegion = id; if (id != null) takeLit(null, id, () => S.hoverRegion === id && !(pointerAt && holding() && lineAtLit(LINE_PX))); else { clearTimeout(hold.take); releaseLit(); } graphEl.style.cursor = r ? 'pointer' : (S.hover ? 'pointer' : ''); kick(50); }
  });
  graphEl.addEventListener('pointerleave', () => { if (S.hoverSub != null) { S.hoverSub = null; kick(300); } if (S.hoverRegion != null) { S.hoverRegion = null; clearTimeout(hold.take); releaseLit(); kick(50); } });
  // Drag a section: press on its cloud or its name tag (not on a paper) and the whole section comes with you,
  // its papers keeping their places in it; drop it and it stays there (only that section moves). The map's own
  // panning is off for that press, so the press can't drag the whole map; a plain click still works as before.
  {
    let rd = null;
    const graphXY = (e) => { const rect = graphEl.getBoundingClientRect(); return fg.screen2GraphCoords(e.clientX - rect.left, e.clientY - rect.top); };
    graphEl.addEventListener('pointerdown', (e) => {
      if (!fg || e.button !== 0 || S.hover || S.linkFrom || e.pointerType === 'touch') return;
      const p = graphXY(e);
      const tag = labelHit(e);
      const cid = tag ? tag.cid : cloudAt(p.x, p.y);
      if (cid == null) return;
      const rf = fg.d3Force('regions');
      if (!rf || !rf.moveRegion || !rf.regionAt(cid)) return;
      rd = { cid, x: p.x, y: p.y, sx: e.clientX, sy: e.clientY, moved: false, rf };
      fg.enablePanInteraction(false);
    }, true);
    window.addEventListener('pointermove', (e) => {
      if (!rd) return;
      if (!rd.moved && Math.hypot(e.clientX - rd.sx, e.clientY - rd.sy) < 4) return;
      if (!rd.moved) { rd.moved = true; rd.before = layoutSnap(); motion.tween = null; S.dragRegion = rd.cid; graphEl.style.cursor = 'grabbing'; }
      const p = graphXY(e);
      rd.rf.moveRegion(rd.cid, p.x - rd.x, p.y - rd.y);
      rd.x = p.x; rd.y = p.y;
      kick(60);
    });
    const end = () => {
      if (!rd) return;
      const d = rd; rd = null;
      fg.enablePanInteraction(true);
      if (!d.moved) return;
      S.dragRegion = null; graphEl.style.cursor = '';
      const a = d.rf.regionAt(d.cid);
      if (a) { regionPos[regionKey(d.cid)] = [Math.round(a.x * 10) / 10, Math.round(a.y * 10) / 10]; LS.set('regionPos', regionPos); }
      if (d.rf.apart && d.rf.apart()) rememberLayout();  // dropped over another region's dots: none on another
      // the drag ends a click that force-graph would otherwise see on the map
      S.swallowClick = performance.now();
      traceGrid.frame = -1;
      replanLabels();
      { const c = (S.clusters || []).find((x) => x.id === d.cid); undoableLayout(c && c.label ? `moved the region “${truncate(regionName(c.label), 40)}”` : 'moved a region', d.before); }
    };
    window.addEventListener('pointerup', end);
    window.addEventListener('pointercancel', end);
  }
  $('#rf-show-all') && $('#rf-show-all').addEventListener('click', () => unfocusRegion());
  $('#rf-rename') && $('#rf-rename').addEventListener('click', () => renameRegion());
  $('#rf-subs') && $('#rf-subs').addEventListener('click', () => regionSubsections());
  $('#btn-regions') && $('#btn-regions').addEventListener('click', (e) => { e.stopPropagation(); chooseRegion(); });

  // search
  const searchInput = $('#search-input');
  // a map of thousands of dots takes several frames' time to redraw, and every letter waited for it: there the
  // matches are marked once typing pauses (Enter still searches at once)
  let searchT = 0;
  searchInput.addEventListener('input', () => {
    S.search = searchInput.value;
    clearTimeout(searchT);
    if (S.unloaded) refreshGraph();
    if (S.nodes.size > 3000) searchT = setTimeout(() => updateSearch(), 150); else updateSearch();
  });
  searchInput.addEventListener('keydown', async (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      updateSearch();
      const asked = S.search;
      if (asked.trim() && !(S.ranked || []).length) await findWords(asked.trim().toLowerCase(), 0);
      if (S.search !== asked) return;
      const first = (S.ranked || [])[0];
      if (first) openNote(first.id, { center: true });
      else if (S.search.trim()) toast(nothingFound(), 'info', { ms: 2000 });
    } else if (e.key === 'Escape') {
      e.stopPropagation();
      if (searchInput.value) { searchInput.value = ''; S.search = ''; updateSearch(); }
      else searchInput.blur();
    }
  });

  // threshold + toggle
  $('#sim-threshold').addEventListener('input', (e) => setThreshold(e.target.value));
  $('#sim-toggle').addEventListener('change', (e) => setShowSim(e.target.checked));
  const citesToggle = $('#cites-toggle');
  if (citesToggle) {
    citesToggle.checked = S.showCites;
    citesToggle.addEventListener('change', (e) => {
      S.showCites = e.target.checked; LS.set('showCites', S.showCites);
      configureLinkForce(); simNudge();
    });
  }
  $('#lines-mode').value = S.lines;
  { // the legend stops where the buttons on the right begin. Without room the count goes first, then whole entries
    // from the end (never a word cut in half). It's worked out again whenever a side window opens or closes: worked
    // out while the chat or a panel was open, it stayed that narrow after it closed and showed only "Paper, un".
    const lg = $('#legend'), tools = document.querySelector('.graph-tools'), count = $('#legend-count');
    const fit = () => {
      if (!lg || !tools || !lg.offsetParent) return;
      const room = tools.getBoundingClientRect().left - lg.getBoundingClientRect().left - 16;
      lg.style.maxWidth = `${Math.max(0, room)}px`;
      const items = [...lg.children];
      for (const el of items) el.classList.remove('lg-off');
      const order = [count, ...items.filter((el) => el !== count).reverse()].filter(Boolean);
      for (const el of order) { if (lg.scrollWidth <= lg.clientWidth + 1) break; el.classList.add('lg-off'); }
    };
    const soon = () => { fit(); requestAnimationFrame(fit); setTimeout(fit, 350); };  // (after the sheets slide)
    if (window.ResizeObserver && lg && tools) { const ro = new ResizeObserver(fit); ro.observe(tools); ro.observe(document.body); }
    if (window.MutationObserver) new MutationObserver(soon).observe(document.body, { attributes: true, attributeFilter: ['class'] });
    if (tools) tools.addEventListener('transitionend', fit);
    addEventListener('resize', fit);
    S.fitLegend = fit;
  }
  { const b = $('#btn-lines'); if (b) { b.setAttribute('aria-pressed', String(S.lines === 'all')); b.addEventListener('click', () => setLines(S.lines === 'all' ? 'few' : 'all')); } }
  $('#lines-mode').addEventListener('change', (e) => setLines(e.target.value));
  S.labelMode = LS.get('labelMode', 'author');
  $('#label-mode').value = S.labelMode;
  $('#label-mode').addEventListener('change', (e) => { S.labelMode = e.target.value; LS.set('labelMode', S.labelMode); kick(300); });
  $('#ambient-toggle').checked = S.ambient;
  $('#ambient-toggle').addEventListener('change', (e) => { S.ambient = e.target.checked; LS.set('ambient', S.ambient); runMotion(); });

  // global citation chips ([[id]]) anywhere
  // a click that ends a text selection is a selection (to copy), not a click on the citation under it
  const selecting = (el) => { const sel = window.getSelection(); return !!(sel && !sel.isCollapsed && String(sel).trim() && el && sel.containsNode(el, true) && String(sel).trim() !== el.textContent.trim()); };
  document.addEventListener('keydown', (e) => {
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('span.cite[role="button"], span.paper-mention')) { e.preventDefault(); e.target.click(); }
  });
  document.addEventListener('click', (e) => {
    const pick = e.target.closest && e.target.closest('.cite, .paper-mention');
    if (pick && selecting(pick)) return;
    const c = e.target.closest('[data-open]');
    if (c && !c.classList.contains('missing')) { e.preventDefault(); openNote(c.dataset.open, { center: true }); }
    const u = !c && e.target.closest('[data-create]');
    if (u) { e.preventDefault(); e.stopPropagation(); offerCreate(u.dataset.create); }
  });

  // keyboard: commands live in the registry (static/commands.js; most are in static/shortcuts.js).
  // Esc closes the innermost open layer first: dialog, menu, explanation, top-bar field, chat, panel.
  function addById() {
    if (!$('#empty-state').hidden) { const inp = $('#empty-lookup-input'); inp.focus(); inp.select(); return; }
    openMenu('#btn-add-menu', '#add-menu');
  }
  const CMD = window.RB && window.RB.commands;
  if (CMD) {
    const inside = (c, sel) => !!(c && c.typing && c.target && c.target.closest && c.target.closest(sel));
    CMD.layer({ id: 'app.modal', order: 100, isOpen: () => !!S.modalClose, close: () => S.modalClose() });
    CMD.layer({ id: 'app.menus', order: 90, isOpen: () => menus.some(([, m]) => !$(m).hidden), close: (c) => { closeMenus(); if (c.typing) c.target.blur(); } });
    CMD.layer({ id: 'app.explain', order: 70, isOpen: () => !$('#explain').hidden, close: closeExplain });
    CMD.layer({ id: 'app.topbar-field', order: 60, isOpen: (c) => inside(c, '#topbar'), close: (c) => c.target.blur() });
    CMD.layer({ id: 'app.chat', order: 50, isOpen: (c) => !$('#chat').hidden && (!(c && c.typing) || inside(c, '#chat')), close: closeChat });
    CMD.layer({ id: 'app.panel', order: 40, isOpen: () => !panel.hidden, close: (c) => { if (c.typing) c.target.blur(); closePanel(); } });
    CMD.layer({ id: 'app.region-chooser', order: 95, isOpen: () => !!S.regionChooserClose, close: () => S.regionChooserClose() });
    CMD.layer({ id: 'app.region-focus', order: 35, isOpen: () => S.focusCluster != null, close: () => unfocusRegion() });
    // a search left on the map (after Enter, or a click on a match): Esc ends it, once an open paper is closed
    CMD.layer({ id: 'app.search', order: 38, isOpen: (c) => !!S.search.trim() && !(c && c.typing), close: () => { const i = $('#search-input'); i.value = ''; S.search = ''; updateSearch(); } });
    CMD.register({ id: 'graph.focusRegion', title: 'Focus a region…', group: 'Graph', keys: ['G then C'],
      aliases: ['region', 'cluster', 'topic', 'zoom to region', 'isolate', 'only this group'],
      description: 'Zooms to one region and dims the rest. Click a region\'s name on the graph to do the same; Esc shows everything again.',
      run: chooseRegion });
    CMD.register({ id: 'graph.cleanUp', title: 'Clean up the map', group: 'Graph',
      aliases: ['clean up', 'tidy', 'tidy up', 'neaten', 'align', 'fix overlaps', 'organize map'],
      description: 'Tidies the map as you arranged it: dots that overlap step apart, every dot inside its region, nearly lined-up dots in rows and columns, each moving as little as it can. Regions stay where they are. Undo from the message.',
      run: cleanUp });
    CMD.register({ id: 'graph.unpinAll', title: 'Let every dot move freely', group: 'Graph',
      aliases: ['unpin', 'unpin all', 'reset positions', 'release dots', 'auto layout'],
      description: 'Dots you dragged stay where you dropped them. This lets all of them move with the layout again.',
      run: unpinAll });
    CMD.register({ id: 'graph.renameRegion', title: 'Rename this region', group: 'Graph',
      when: () => S.focusCluster != null,
      aliases: ['region name', 'name region', 'rename cluster', 'label region'],
      description: 'Names the focused region. The name is the same on the map and in the Regions drawer.',
      run: () => renameRegion() });
    CMD.register({ id: 'topics.autoSort', title: 'Sort papers that have no region into regions', group: 'Library',
      aliases: ['region', 'auto sort', 'organize', 'organise', 'sort into topics', 'group papers', 'categorize', 'cluster papers'],
      description: 'The AI agent groups your papers that aren’t in a region yet by what they’re about, reusing your regions where they fit (without an AI, by similarity).',
      run: async () => {
        const t = task('Sorting papers into regions');
        try {
          const r = await api('POST', '/api/topics/auto-sort', { unsorted: true });
          if (!r.sorted) toast(r.note || 'Every paper is already in a region.', 'info');
          else toast(`Sorted ${r.sorted} paper${r.sorted === 1 ? '' : 's'} into ${r.topics.length} region${r.topics.length === 1 ? '' : 's'}${r.by === 'regions' ? ' by similarity' : ''}: ${r.topics.map((x) => x.name).join(', ')}`, 'ok');
          if (r.why) toast(`Your AI couldn’t sort the papers, so they were sorted by text similarity. What went wrong: ${r.why}`, 'error');
          refreshGraph();
          window.dispatchEvent(new CustomEvent('rb:topics-changed'));
        } catch (e) { toastErr(e, 'Could not sort the papers'); }
        finally { t.done(); }
      } });
    CMD.register({ id: 'chat.general', title: 'Ask anything (General)', group: 'Research',
      aliases: ['general chat', 'ask ai', 'web search', 'search the web', 'ask agent', 'assistant'],
      description: 'Ask the agent anything, without your library. With web search allowed in Settings, it can look things up and link sources.',
      run: () => chatGeneral() });
    CMD.register({ id: 'chat.aboutTopics', title: 'Ask about regions…', group: 'Research',
      aliases: ['region', 'chat about topic', 'ask topic', 'topic chat', 'group of papers', 'ask about these papers'],
      description: 'Pick one or more regions: the agent reads every paper in them and the passages that best match your question.',
      run: () => chooseChatTopics() });
    CMD.register({ id: 'chat.aboutPaper', title: 'Ask about this paper', group: 'Note',
      when: () => !!(S.cur && S.cur.type === 'paper'),
      aliases: ['talk about paper', 'chat with paper', 'discuss', 'explain this paper', 'question this paper'],
      description: 'Opens a conversation about the open paper only: the agent reads the paper, with your summary and notes on it.',
      run: () => chatAboutPaper(S.cur.id) });
    CMD.register({ id: 'chat.handoff', title: 'Continue on your phone', group: 'Research',
      when: () => keepable(S.chat).length > 0,
      aliases: ['continue on phone', 'hand off', 'handoff', 'take with me', 'export chat', 'copy conversation', 'continue elsewhere'],
      description: 'This conversation as one prompt to paste into the AI app on your phone, so you can keep going there. Private notes stay out.',
      run: () => continueOnPhone() });
    CMD.register({ id: 'chat.wholeLibrary', title: 'Ask about the whole library', group: 'Research',
      when: () => !!S.chatPaper, description: 'Switches the chat back from one paper to your whole library.',
      run: () => { if (setChatScope(null) !== false) { renderChat(); openChat(); } } });
    CMD.register({ id: 'graph.showAllRegions', title: 'Show all regions', group: 'Graph', when: () => S.focusCluster != null,
      description: 'Leaves region focus and fits the whole library.', run: () => unfocusRegion() });
    CMD.register({ id: 'nav.search', title: 'Search your library', group: 'Navigate', keys: '/', aliases: ['find', 'filter', 'look up'],
      description: 'Highlights matching papers, notes and fragments. Enter opens the first match.',
      run: () => { searchInput.focus(); searchInput.select(); } });
    CMD.register({ id: 'note.save', title: 'Save the note', group: 'Note', keys: 'Mod+S', allowInInput: true, scope: 'any',
      aliases: ['save', 'write'], description: 'Saves the open note now. It also saves by itself a moment after you stop typing.',
      run: async () => { if (!S.cur) { toast('No note open to save.', 'info'); return; } if (await saveNow()) toast('Saved.', 'ok'); } });
    CMD.register({ id: 'library.addById', title: 'Add paper by DOI, arXiv id or title…', group: 'Library', keys: ['Mod+Shift+A', 'G then A'], allowInInput: true,
      aliases: ['doi', 'arxiv', 'import', 'lookup', 'new paper', 'semantic scholar'],
      description: 'Looks the paper up on Semantic Scholar and adds it, with its abstract.', run: addById });
    CMD.register({ id: 'view.focus', title: 'Reading focus mode', group: 'View', keys: 'Mod+.', allowInInput: true,
      aliases: ['focus', 'zen', 'reading', 'centered', 'dim graph'],
      description: 'Dims the map and centers chat and notes for distraction-free reading.', run: () => toggleReadingFocus() });
    CMD.register({ id: 'study.hint', title: 'Ask with graded help (Hint → Nudge → Answer)', group: 'Research',
      aliases: ['hint', 'socratic', 'graded help', 'nudge', 'learn', 'study'],
      description: 'Starts a 3-step graded help question: Socratic hint first, then nudge, then full grounded answer.',
      run: () => {
        openChat();
        const ta = $('#chat-input');
        if (ta) {
          const cur = ta.value.trim();
          ta.value = cur ? `Give me a Socratic hint (step 1/3, do not spoil the full answer yet) for: ${cur}`
            : 'Give me a Socratic hint (step 1/3, do not spoil the full answer yet) for: ';
          ta.dispatchEvent(new Event('input')); ta.focus();
        }
      } });
    CMD.register({ id: 'study.quiz', title: 'Quiz me on the current paper or library', group: 'Research',
      aliases: ['quiz', 'test me', 'flashcards', 'check understanding', 'questions'],
      description: 'Generates 3 grounded conceptual/quantitative quiz questions from your current scope, one at a time.',
      run: () => {
        openChat();
        const ta = $('#chat-input');
        if (ta) {
          ta.value = 'Quiz me with 3 grounded questions from these papers (mix conceptual and quantitative). Ask question 1 first, wait for my answer, and cite exact pages when grading me.';
          ta.dispatchEvent(new Event('input')); ta.focus();
        }
      } });
  }
  function toggleReadingFocus(force) {
    const on = typeof force === 'boolean' ? force : !document.body.classList.contains('focus-mode');
    document.body.classList.toggle('focus-mode', on);
    const btn = $('#btn-reading-focus');
    if (btn) { btn.classList.toggle('on', on); btn.setAttribute('aria-pressed', String(on)); }
    if (on && $('#chat').hidden && $('#panel').hidden) openChat();
  }
  const focusBtn = $('#btn-reading-focus');
  if (focusBtn) focusBtn.addEventListener('click', () => toggleReadingFocus());

  // drag & drop PDFs, and links to PDFs (a paper dragged from OneDrive on the web is only a link: dropLink)
  let dragDepth = 0, dragInside = false;
  const types = (e) => Array.from((e.dataTransfer && e.dataTransfer.types) || []);
  const hasFiles = (e) => types(e).includes('Files');
  const editable = (t) => !!(t && t.closest && t.closest('input, textarea, [contenteditable=""], [contenteditable="true"]'));
  // a link from another app or browser tab (not one dragged inside this page, and not into a text field)
  const hasLink = (e) => !dragInside && !hasFiles(e) && !editable(e.target) && types(e).some((t) => /^(text\/uri-list|downloadurl)$/i.test(t));
  const dropping = (e) => hasFiles(e) || hasLink(e);
  window.addEventListener('dragstart', () => { dragInside = true; });
  window.addEventListener('dragend', () => { dragInside = false; });
  window.addEventListener('dragenter', (e) => { if (!dropping(e)) return; e.preventDefault(); dragDepth++; $('#drop-overlay').hidden = false; });
  window.addEventListener('dragover', (e) => { if (!dropping(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; });
  window.addEventListener('dragleave', (e) => { if (!dropping(e)) return; dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) $('#drop-overlay').hidden = true; });
  window.addEventListener('drop', (e) => {
    const link = hasLink(e);
    dragInside = false;
    if (!hasFiles(e) && !link) return;
    e.preventDefault(); dragDepth = 0; $('#drop-overlay').hidden = true;
    const dt = e.dataTransfer;
    if (!hasFiles(e)) { const url = droppedUrl(dt); if (url) dropLink(url); return; }
    const files = Array.from(dt.files || []);
    // folders come as entries (read now: the drop's data is gone once this handler returns)
    const entries = Array.from(dt.items || []).map((it) => (it.kind === 'file' && it.webkitGetAsEntry ? it.webkitGetAsEntry() : null));
    const dirs = entries.filter((en) => en && en.isDirectory);
    if (!dirs.length) { importPdfs(files); return; }
    const live = window.__rbLive;
    const paths = live && live.droppedPaths ? live.droppedPaths(dt.files, dirs.map((d) => d.name)) : Promise.resolve(null);
    droppedFolders(dirs, files, paths);
  });

  /** The address a dragged link carries: a browser's file drag (DownloadURL, "type:name:url"), a link, or a
   *  page address dragged as text. */
  function droppedUrl(dt) {
    const web = (u) => (/^https?:\/\/\S+$/i.test((u || '').trim()) ? u.trim() : '');
    const dl = (dt.getData('DownloadURL') || '').match(/(https?:\/\/\S+)$/i);
    if (dl) return dl[1];
    const list = (dt.getData('text/uri-list') || '').split(/\r?\n/).map((l) => l.trim()).find((l) => l && !l.startsWith('#'));
    if (web(list)) return web(list);
    if (web(dt.getData('text/plain'))) return web(dt.getData('text/plain'));
    const a = (dt.getData('text/html') || '').match(/href="(https?:[^"]+)"/i);
    return a ? web(a[1].replace(/&amp;/g, '&')) : '';
  }

  /** A link dropped on the window: the PDF it points at, added like a dropped file. A file in your OneDrive (or
   *  SharePoint) opens only for you, signed in: research brain's own window downloads it with your sign-in,
   *  asking for it the first time (app/cloudfetch.py); anything else the server downloads (/api/import/url). */
  async function dropLink(url) {
    const live = window.__rbLive;
    // a PowerPoint file in OneDrive is an old deck to mimic, given to the chat (static/mimic.js), never a paper
    const Mi = window.__rbMimic;
    if (Mi && Mi.isDeckLink && Mi.isDeckLink(url)) { if ($('#chat').hidden) openChat(); Mi.giveLink(url); return; }
    const work = /^https:\/\/[^/?#]+\.sharepoint(-mil)?\.(com|us|cn|de)(\/|$)/i.test(url);
    const share = work && /^https:\/\/[^/]+\/:[a-z]:\/[a-z]\//i.test(url);
    const seq0 = openSeq;
    const t = task(work ? 'From OneDrive' : truncate(url.replace(/^https?:\/\//, ''), 40));
    t.label('Downloading');
    try {
      let note = null;
      if (share) { try { note = await api('POST', '/api/import/url', { url }); } catch { /* not shared with anyone: sign in */ } }
      if (!note && work && live && live.cloudFetch) {
        note = await live.cloudFetch(url, () => t.label('Sign in to OneDrive in the window that opened'));
      }
      if (!note) note = await api('POST', '/api/import/url', { url });
      addedToast(note);
      await refreshGraph();
      openOrOffer(note, seq0);
    } catch (err) {
      toastErr(err, work ? 'Could not add it from OneDrive' : 'Could not add that link');
    } finally { t.done(); }
  }

  /** Folders dropped on the window. In research brain's own window (Mac or Windows) it knows where they are, so
   *  they're added like Add folders of papers: kept where they are, each folder a topic. In a browser, which
   *  never sees where a folder is, its PDFs are read from the drop and imported (copied) like Import a folder. */
  async function droppedFolders(dirs, files, pathsP) {
    const bulk = window.__rbBulk;
    const dirNames = new Set(dirs.map((d) => d.name));
    const loose = files.filter((f) => !dirNames.has(f.name) && /\.pdf$/i.test(f.name));
    if (loose.length) importPdfs(loose);
    if (dirs.length > 1) toast(`Adding “${dirs[0].name}”. Drop the other folders one at a time.`, 'info');
    const dir = dirs[0];
    const paths = await pathsP;
    const found = paths && paths.find((p) => p.name === dir.name || p.path.replace(/[\\/]+$/, '').split(/[\\/]/).pop() === dir.name);
    if (found && bulk && bulk.linkDialog) { bulk.linkDialog(found.path.replace(/[\\/]+$/, '') || found.path); return; }
    const t = task(`Reading “${dir.name}”`);
    let all = [];
    try { all = await readFolder(dir); } catch (err) { toastErr(err, `Could not read “${dir.name}”`); }
    finally { t.done(); }
    if (bulk && bulk.folderDialog) bulk.folderDialog(all.length ? all : [Object.defineProperty(new File([], '.'), 'webkitRelativePath', { value: `${dir.name}/.` })]);
  }

  /** Every file in a dropped folder and its subfolders (up to 20,000), each with its path from the folder, as
   *  the browser's own folder picker gives them (webkitRelativePath). */
  async function readFolder(root, limit = 20000) {
    const out = [];
    const readAll = (reader) => new Promise((resolve, reject) => {
      const acc = [];
      const next = () => reader.readEntries((batch) => { if (!batch.length) resolve(acc); else { acc.push(...batch); next(); } }, reject);
      next();
    });
    const fileOf = (en) => new Promise((resolve, reject) => en.file(resolve, reject));
    const walk = async (dir, rel) => {
      for (const en of await readAll(dir.createReader())) {
        if (out.length >= limit) return;
        if (en.name.startsWith('.')) continue;
        if (en.isDirectory) { await walk(en, `${rel}/${en.name}`); continue; }
        if (!/\.pdf$/i.test(en.name)) continue;
        try {
          const f = await fileOf(en);
          out.push(Object.defineProperty(f, 'webkitRelativePath', { value: `${rel}/${en.name}`, configurable: true }));
        } catch { /* unreadable (online only, no permission): skipped */ }
      }
    };
    await walk(root, root.name);
    return out;
  }

  // ---------- resizing the note panel and the chat: drag the grip on their left edge ----------
  // Either can be as wide as the window less ~240 px of map (with both open, together). Widths are kept.
  (() => {
    const MAP_MIN = 240, MIN = 320;
    const root = document.documentElement;
    const cur = (v) => parseFloat(getComputedStyle(root).getPropertyValue(v)) || 0;
    const other = (v) => (v === '--panel-w' ? (!$('#chat').hidden ? cur('--chat-w') : 0) : (!$('#panel').hidden ? cur('--panel-w') : 0));
    // While you drag, the new width goes straight onto what uses it (the chat or the panel, and the map's buttons
    // beside them), not onto the page's root: a variable changed there restyles every element of the page, which
    // in WebKit (the Mac window) took about 100 ms a step with a long chat. The root gets it when you let go.
    const USERS = '.graph-tools, .legend, .reopen-tab';
    function setLive(v, w) {
      const chat = $('#chat'), panel = $('#panel');
      if (v === '--chat-w') chat.style.width = w + 'px';
      else { panel.style.width = w + 'px'; chat.style.right = document.body.classList.contains('panel-open') ? w + 'px' : ''; }
      for (const el of $$(USERS)) el.style.setProperty(v, w + 'px');
    }
    function endLive() {
      const chat = $('#chat'), panel = $('#panel');
      chat.style.width = ''; chat.style.right = ''; panel.style.width = '';
      for (const el of $$(USERS)) { el.style.setProperty('--chat-w', ''); el.style.setProperty('--panel-w', ''); }
    }
    function setW(v, w, live) {
      const max = Math.max(MIN, window.innerWidth - MAP_MIN - other(v));
      w = Math.max(MIN, Math.min(max, Math.round(w)));
      if (live) setLive(v, w);
      else if (root.style.getPropertyValue(v) !== w + 'px') root.style.setProperty(v, w + 'px');
      kick(100);
      return w;
    }
    function wire(rz, v, key) {
      if (!rz) return;
      const saved = LS.get(key, null);
      if (saved && window.innerWidth > 860) setW(v, saved);
      rz.addEventListener('pointerdown', (e) => {
        e.preventDefault(); rz.setPointerCapture(e.pointerId); rz.classList.add('drag');
        document.body.classList.add('resizing'); chatResizing(true, true);
        const edge = rz.parentElement.getBoundingClientRect().right;  // the panel's right edge stays put
        const move = (ev) => setW(v, edge - ev.clientX, true);
        const up = (ev) => {
          rz.classList.remove('drag'); document.body.classList.remove('resizing');
          rz.removeEventListener('pointermove', move); rz.removeEventListener('pointerup', up);
          LS.set(key, setW(v, edge - ev.clientX));
          endLive();
          chatResizing(false, false);
        };
        rz.addEventListener('pointermove', move); rz.addEventListener('pointerup', up);
      });
      rz.addEventListener('keydown', (e) => {  // ← wider, → narrower (Shift: in bigger steps)
        const step = e.shiftKey ? 80 : 20;
        if (e.key === 'ArrowLeft') { e.preventDefault(); LS.set(key, setW(v, cur(v) + step)); }
        else if (e.key === 'ArrowRight') { e.preventDefault(); LS.set(key, setW(v, cur(v) - step)); }
      });
      rz.addEventListener('dblclick', () => { root.style.removeProperty(v); LS.set(key, null); kick(100); });
    }
    wire($('#panel-resizer'), '--panel-w', 'panelW');
    wire($('#chat-resizer'), '--chat-w', 'chatW');
    // a smaller window: keep the panels inside it
    window.addEventListener('resize', () => {
      if (window.innerWidth <= 860) return;
      for (const v of ['--panel-w', '--chat-w']) if (root.style.getPropertyValue(v)) setW(v, cur(v));
    });
  })();

  // ======================================================================
  // Theme (light / dark / system)
  // ======================================================================
  function applyTheme(mode) {
    const root = document.documentElement;
    if (mode === 'light' || mode === 'dark') root.dataset.theme = mode; else delete root.dataset.theme;
    LS.set('theme', mode === 'light' || mode === 'dark' ? mode : null);
    for (const b of $$('.theme button')) { const on = b.dataset.theme === (mode || 'system'); b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); }
    readTokens();
    kick(300);
  }
  $$('.theme button').forEach((b) => b.addEventListener('click', () => applyTheme(b.dataset.theme)));
  if (window.matchMedia) window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { readTokens(); });

  // ======================================================================
  // Boot
  // ======================================================================
  async function boot() {
    applyTheme(LS.get('theme', null) || 'system');
    setShowSim(S.showSim);
    $('#sim-threshold-val').textContent = S.threshold.toFixed(2);
    initGraph();
    await loadStatus();
    await refreshGraph();
    // deep links: the viewer, its fragment cards and the Chrome extension link to /#note=<id>
    const openFromHash = () => {
      const m = /(?:^#|&)note=([^&]+)/.exec(location.hash || '');
      if (!m) return false;
      let id = m[1];
      try { id = decodeURIComponent(id); } catch { /* keep raw */ }
      history.replaceState(null, '', location.pathname + location.search);
      openNote(id, { center: true });
      return true;
    };
    keptTexts(openFromHash());
    window.addEventListener('hashchange', openFromHash);
    setInterval(loadStatus, 30000);
    setInterval(() => { if (notices.some((n) => n.now) && !document.hidden) loadStatus(); }, 5000);  // it goes soon after its cause
    if (window.RBEvents) {  // at once when research brain stops, and when it is there again
      window.RBEvents.on('down', loadStatus);
      window.RBEvents.onLive(() => { if (S.status) loadStatus(); });
    }
    // refresh when returning to the tab (e.g. after clipping from the browser extension / viewer)
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') {
        refreshGraph();
        loadStatus();
        if (S.cur && !S.saveTimer && !Object.keys(S.patch).length && !document.activeElement.closest?.('#panel')) reloadCur();
      }
    });
  }
  // expose for debugging/tests
  window.__rb = { S, renderMD, renderAnswerMD, mdBlocks, partialMD, refreshGraph, openNote, linkGeom, relayout, nodeRadius, drawnRadius, kick, get fg() { return fg; }, get cards() { return cards.map((c) => ({ id: c.id, p: c.p, box: c.L && [c.L.x0, c.L.y0, c.L.w, c.L.h] })); },
    // tests: why the map is drawing (it should stop once nothing moves)
    get motionState() { return { level: litLevel(), fade: hold.fade, holding: holding(), seen: hold.seen, since: hold.since, pulses: pulses.length,
      tween: !!motion.tween, floating: floating(), animUntilIn: Math.round(animUntil - performance.now()) }; } };
  // hooks for static/review.js and static/views.js (review mode, critique history, graph views)
  Object.assign(window.__rb, {
    h, api, toast, toastErr, latex, mdEl, ago, fmtDate, truncate, kick, closeMenus, flushSave, reloadCur, nodeRadius, applyClaude, loadStatus,
    setNodeFilter(fn) { S.nodeFilter = typeof fn === 'function' ? fn : null; kick(400); },
    setHidden(set) { S.hidden = set && set.size ? set : null; S.focusCache = null; configureLinkForce(); kick(400); },
    chatHistory, drewOn, chatKey, chatBusy: () => !!S.chatBusy, stoppable, stopChat,
    chooseSection, intoSection, renderChat, chatFollowing: () => chatFollow, usageHeld, usageNote, paintLive, paintLiveMD, chatKeep, chatSent, partialMD, streamRenderer, chatPassages, apiStream, openChat, sendChat,
    // where you're reading in the chat (static/mobile.js: kept when the window narrows into the phone layout)
    chatPlace: () => (!$('#chat').hidden && !chatFollow ? (chatLastPlace || chatAnchor()) : null),
    chatDone, chatAboutPaper, chatAboutTopics, chatGeneral, setChatScope, nodeType, working, thinkMark, claudeBlocked, confirmDialog, nothing, nothingFound, saveNow, unsaved, askBeforeClose, errText,
    rerenderCritique() { const s = S.cur && $('#summary-sec', pbody); if (s && s.__refresh) s.__refresh(); },
    // static/topics.js: run fn(note, panelBody) after every panel render; queueSave patches the open note
    onPanelRender(fn) { (S.panelHooks || (S.panelHooks = [])).push(fn); if (S.cur && !panel.hidden) fn(S.cur, pbody); },
    queueSave, centerOn, closePanel, persistChat, saveAsked, answerSaved, unanswered, takeOut, Drafts, offerKept,
    // static/questions.js: a note type with its own panel ({label, render(note) -> nodes}) and the parts it reuses
    registerRenderer(type, r) { (S.renderers || (S.renderers = {}))[type] = r; if (S.cur && S.cur.type === type && !panel.hidden) renderPanel(); },
    titleField, unreadableNote, changedElsewhere, changedNow, section, renderTags, renderBacklinks, renderLinked, renderDanger, renderMD, autosize, renderPanel,
    // static/shortcuts.js (keyboard commands, palette actions, tour)
    openMenu, addById, openChat, closeChat, closeExplain, focusRegion, unfocusRegion, newNote, runCritique, updateSearch, setShowSim, setLines, linkDrawn, linkNotes, unlinkNotes, moveToRegion, offerCreate,
    pickPdf: () => $('#pdf-input').click(),
    upload, task,
    zoomFit: () => fg && smoothFit(T(700), 70), mapLabel,
    smoothFit,
    chooseRegion,
  });
  boot();
  // when started from the app icon, the server stops a few minutes after the last window closes: say we're here
  const beat = () => fetch('/api/heartbeat', { cache: 'no-store' }).catch(() => {});
  setInterval(beat, 60000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) beat(); });
})();
