/* research_brain: anything that takes time says so, and can be stopped.
 *
 * The owner, 2026-12-15: "for everything that takes time, there should be a stop/exit and also a progress indicator
 * of some kind so the user can know if it's stuck or not". Until now each part of the app decided that for itself,
 * and most requests that wait on the AI showed a line of text or a disabled button for up to four minutes, with
 * no way out. This file is the one place that decides it for every request the page makes to the app:
 *
 *   - a request still unanswered after 2.5 s gets a row in the strip at the top (#tasks): what it is, and how long
 *     it has been running, counted every second, so slow and stuck can be told apart;
 *   - a request that waits on the AI (AI_WORK), and any request that only reads (GET), has a Stop on its row. Stop
 *     ends it on the server (POST /api/stream/cancel with the name this file gave it: the AI process is killed,
 *     app/cancel.py request_stream) and ends the page's wait; whoever asked gets an AbortError that reads
 *     "Stopped.";
 *   - a download from a link is stopped the same way (SERVER_STOPS), also one that hangs;
 *   - any other request that changes something (a file import, a restore) has no Stop here, because the server
 *     would finish it anyway: it gets the row and the time only;
 *   - work the server does in the background, after its request was answered (suggesting ideas, Find papers, an
 *     import from Zotero, a setup), is listed by the server and gets the same row with a Stop: see "background
 *     jobs" below.
 *
 * Left alone: streams (an answer has its own Stop and timer in the chat), requests a caller already named
 * (X-RB-Stream), and the few with a screen of their own (QUIET). A row is not added while an upload's own row
 * (static/app.js task) is showing. Loads before every script that asks the app for something.
 *
 * Several at once are one notice, not a pile of them (the owner, 2026-12-16: "they were just all on the screen and
 * it looked like a bug"): "Working on 3 things" with the longest time, and a click opens the list, each row with its
 * own time and Stop. One alone is shown as itself.
 */
(() => {
  'use strict';
  const real = window.fetch.bind(window);
  const AFTER_MS = 2500;
  // requests that wait on the AI: stopping one kills the AI process on the server. tests/test_slow_requests.py
  // checks that each of these is a route the app has.
  const AI_WORK = [
    [/^\/api\/blocks\/polish$/, 'Polishing'],
    [/^\/api\/blocks\/repair$/, 'Fixing what did not draw'],
    [/^\/api\/chat$/, 'Answering'],
    [/^\/api\/novelty\/plan$/, 'Planning the search'],
    [/^\/api\/notes\/[^/]+\/transcribe$/, 'Writing out the handwriting'],
    [/^\/api\/notes\/[^/]+\/ai-summary$/, 'Writing a summary'],
    [/^\/api\/notes\/[^/]+\/critique$/, 'Reading your summary'],
    [/^\/api\/slides\/revise$/, 'Revising the slides'],
    [/^\/api\/topics\/auto-sort$/, 'Sorting papers into regions'],
    [/^\/api\/topics\/reorganize\/plan$/, 'Planning the regions'],
    [/^\/api\/topics\/[^/]+\/directions$/, 'Looking for directions'],
    [/^\/api\/questions\/[^/]+\/directions$/, 'Looking for directions'],
    [/^\/api\/questions\/[^/]+\/summarize$/, 'Summarising the question'],
    [/^\/api\/questions\/[^/]+\/scout$/, 'Searching for the question'],
    [/^\/api\/chats\/[^/]+\/compact\/draft$/, 'Summarising the conversation'],
    [/^\/api\/agents\/test$/, 'Testing the AI'],
    [/^\/api\/manim\/(verify|elevate)$/, 'Checking the animation'],
    [/^\/api\/papers-folder\/plan$/, 'Planning the folders'],
  ];
  // not the AI's, and the server stops them too: a download ends at once, also one that hangs (app/urlfetch.py)
  const SERVER_STOPS = [
    [/^\/api\/import\/url$/, 'Downloading'],
  ];
  // other slow requests, named (no Stop unless they only read)
  const NAMED = [
    [/^\/api\/chat\/file$/, 'Reading the PDF'],
    [/^\/api\/import\/lookup$/, 'Looking it up'],
    [/^\/api\/import\//, 'Importing'],
    [/^\/api\/manim\/render$/, 'Rendering the animation'],
    [/^\/api\/slides\/.*(export|pdf|open)/, 'Preparing the slides'],
    [/^\/api\/refs?\//, 'Finding references'],
    [/^\/api\/references\//, 'Finding references'],
    [/^\/api\/vault\//, 'Packing your library'],
    [/^\/api\/backup/, 'Backing up'],
    [/^\/api\/programs\/refresh$/, 'Checking the setup'],
    [/^\/api\/agents/, 'Checking your AI'],
    [/^\/api\/graph/, 'Loading the map'],
  ];
  // these have a screen of their own, or are this file's own
  const QUIET = [/^\/api\/stream\/cancel$/, /^\/api\/jobs$/, /^\/api\/update\/(install|cancel|state)$/, /^\/api\/heartbeat/, /^\/api\/events/, /^\/api\/quit$/];

  const find = (table, path) => { const hit = table.find(([re]) => re.test(path)); return hit ? hit[1] : ''; };
  const newId = () => ((window.crypto && crypto.randomUUID) ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2)).slice(0, 64);
  const strip = () => document.getElementById('tasks');
  const rows = new Set();
  let tick = null;
  const clock = (ms) => { const s = Math.floor(ms / 1000); return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s`; };
  // the rows' home in the strip: a summary (shown for two or more) and the list of rows under it
  let group = null, sum = null, sumName = null, sumTime = null, list = null, open = false;
  function home(host) {
    if (group && group.parentNode === host) return list;
    group = document.createElement('div'); group.className = 'slow-group';
    sum = document.createElement('button'); sum.type = 'button'; sum.className = 'slow-sum'; sum.hidden = true;
    sum.setAttribute('aria-controls', 'slow-list');
    const spin = document.createElement('span'); spin.className = 'spin';
    sumName = document.createElement('span'); sumName.className = 't-name';
    sumTime = document.createElement('span'); sumTime.className = 't-state';
    const chev = document.createElement('span'); chev.className = 'slow-chev'; chev.setAttribute('aria-hidden', 'true');
    sum.append(spin, sumName, sumTime, chev);
    sum.addEventListener('click', () => { open = !open; layout(); });
    list = document.createElement('div'); list.className = 'slow-list'; list.id = 'slow-list';
    group.append(sum, list);
    host.appendChild(group);
    return list;
  }
  /** One row: itself. Two or more: the summary, and the rows only while it is open. */
  function layout() {
    if (!group) return;
    const n = list.children.length;
    if (n < 2) open = false;
    group.classList.toggle('many', n > 1);
    group.classList.toggle('open', open);
    sum.hidden = n < 2;
    sum.setAttribute('aria-expanded', String(open));
    sum.title = open ? 'Hide the list' : 'Show what is running, each with its own Stop';
    sumName.textContent = `Working on ${n} things`;
    list.hidden = n > 1 && !open;
    if (!n) { group.remove(); group = null; }
  }
  function paint() {
    const now = Date.now();
    let first = now;
    for (const r of rows) if (r.time) { r.time.textContent = clock(now - r.t0); first = Math.min(first, r.t0); }
    if (sumTime) sumTime.textContent = clock(now - first);
    if (!rows.size && tick) { clearInterval(tick); tick = null; }
  }
  function show(r) {
    const host = strip();
    if (!host || r.el || r.over) return;
    if (host.querySelector('.task:not(.slow)')) { r.timer = setTimeout(() => show(r), 1000); return; }  // an upload's own row is up
    const el = document.createElement('div');
    el.className = 'task slow'; el.setAttribute('role', 'status'); el.dataset.path = r.path;
    const spin = document.createElement('span'); spin.className = 'spin';
    const name = document.createElement('span'); name.className = 't-name'; name.textContent = r.name;
    r.time = document.createElement('span'); r.time.className = 't-state'; r.time.textContent = clock(Date.now() - r.t0);
    el.append(spin, name, r.time);
    if (r.stop) {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'btn btn-text btn-sm t-stop'; b.textContent = 'Stop';
      b.title = r.job ? 'Stop this. What it has done so far is kept.' : r.ai ? 'Stop this. Your AI stops working on it too.' : r.named ? 'Stop this.' : 'Stop waiting for this.';
      b.setAttribute('aria-label', `Stop: ${r.name}`);
      b.addEventListener('click', () => { b.disabled = true; r.stop(); });
      el.append(b);
    }
    el.title = r.job ? `${r.name}: running in the background.` : r.ai ? `${r.name}: waiting for your AI. It gives up by itself after about four minutes.` : r.name;
    r.el = el;
    home(host).appendChild(el);
    layout(); paint();
    if (!tick) tick = setInterval(paint, 1000);
  }
  function hide(r) {
    r.over = true;
    clearTimeout(r.timer);
    if (r.el) r.el.remove();
    rows.delete(r);
    layout();
    paint();
  }

  window.fetch = function (input, init) {
    let path = '';
    try {
      if (typeof input === 'string' || input instanceof URL) {
        const u = new URL(String(input), location.href);
        if (u.origin === location.origin) path = u.pathname;
      }
    } catch { path = ''; }
    if (!path.startsWith('/api/') || QUIET.some((re) => re.test(path))) return real(input, init);
    const opt = { ...(init || {}) };
    const headers = new Headers(opt.headers || {});
    const method = String(opt.method || 'GET').toUpperCase();
    if (headers.has('X-RB-Stream') || /text\/event-stream/i.test(headers.get('Accept') || '') || /\/stream$/.test(path)) return real(input, init);
    const aiName = method === 'GET' ? '' : find(AI_WORK, path);
    const stopName = aiName || (method === 'GET' ? '' : find(SERVER_STOPS, path));
    const r = { path, t0: Date.now(), ai: !!aiName, named: !!stopName, name: stopName || find(NAMED, path) || 'Working', over: false };
    const ctl = new AbortController();
    const theirs = opt.signal;
    if (theirs) { if (theirs.aborted) ctl.abort(theirs.reason); else theirs.addEventListener('abort', () => ctl.abort(theirs.reason), { once: true }); }
    opt.signal = ctl.signal;
    if (r.named) {
      const id = newId();
      headers.set('X-RB-Stream', id);
      opt.headers = headers;
      // (the caller's own abort stops the AI on the server too, not only the page's wait)
      const tell = () => { real('/api/stream/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }), keepalive: true }).catch(() => {}); };
      ctl.signal.addEventListener('abort', tell, { once: true });
    }
    if (r.named || method === 'GET') r.stop = () => ctl.abort(new DOMException('Stopped.', 'AbortError'));
    rows.add(r);
    r.timer = setTimeout(() => show(r), AFTER_MS);
    // the row stays until the answer has been read, not only until its first bytes are here
    return real(input, opt).then((res) => {
      const done = () => hide(r);
      // (a file being downloaded is not read a second time here: only an answer in JSON or text)
      if (!/json|text\//i.test(res.headers.get('content-type') || '')) { done(); return res; }
      try { res.clone().arrayBuffer().then(done, done); } catch { done(); }
      return res;
    }, (e) => { hide(r); throw e; });
  };
  // ---------- the background jobs the server is running (app/cancel.py job(), GET /api/jobs) ----------
  // Work that goes on after its request was answered (suggesting ideas, Find papers, an import) is listed by the
  // server. Each gets the same row, from its start: its name, how long it has run, and a Stop that stops it on the
  // server. The server says at once when the list changes (the `jobs` event of the live stream).
  const tellStop = (id) => real('/api/stream/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }), keepalive: true }).catch(() => {});
  const jobRows = new Map();  // id -> row
  function jobs(list) {
    const now = Date.now(), ids = new Set();
    for (const j of Array.isArray(list) ? list : []) {
      if (!j || !j.id) continue;
      ids.add(j.id);
      if (jobRows.has(j.id)) continue;
      const r = { path: 'job:' + j.id, t0: now - (Number(j.seconds) || 0) * 1000, job: true, name: String(j.name || 'Working'), over: false };
      r.stop = () => tellStop(j.id);
      jobRows.set(j.id, r); rows.add(r);
      show(r);
    }
    for (const [id, r] of [...jobRows]) if (!ids.has(id)) { jobRows.delete(id); hide(r); }
  }
  const askJobs = () => real('/api/jobs').then((r) => (r.ok ? r.json() : null)).then((d) => { if (d) jobs(d.jobs); }).catch(() => {});
  function listen() {
    const ev = window.RBEvents;
    if (!ev) return;
    ev.on('jobs', (e) => { try { jobs(JSON.parse(e.data).jobs); } catch { /* not ours */ } });
    ev.onLive(askJobs);   // at the start, and again when the stream comes back: a job may have ended meanwhile
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', listen, { once: true }); else listen();

  window.__rbSlow = { rows: () => [...rows].filter((r) => r.el).map((r) => ({ path: r.path, name: r.name, stop: !!r.stop })), jobs };
})();
