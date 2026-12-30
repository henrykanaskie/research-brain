/* research brain: one live-update stream (GET /api/events) per browser, shared by all its tabs.
 *
 * A browser allows only six connections at once to a server (HTTP/1.1), and a live stream holds one for as long as
 * its tab is open. With a stream per tab, the app and five PDF viewers took all six: a new viewer's page, scripts
 * and PDF waited for a free one, and it stayed blank (or never opened). Here one tab (the leader, chosen with a Web
 * Lock) holds the stream and passes every event on to the others over a BroadcastChannel; when it closes, another
 * tab takes over and opens the stream again. A browser without Web Locks or BroadcastChannel (or a page that isn't
 * a secure context) opens a stream per tab, as before.
 *
 *   RBEvents.on(type, fn)    fn(event) for each `type` event; event.data is the JSON text the server sent
 *   RBEvents.onLive(fn)      fn() each time the stream connects (its `hello`), or at once in a tab that joins
 *   RBEvents.on('down', fn)  the stream broke off (research brain was closed, or crashed); it is opened again by itself
 *   RBEvents.live            the stream is connected
 *   RBEvents.close()         this tab stops listening (research brain stopped); the other tabs carry on
 *   RBEvents.open()          it listens again (research brain is there again)
 *
 * Every event the server sends goes to every tab (app/live.py): an event meant for one tab (`viewer-goto`) names
 * it, and the tab checks (static/viewerlink.js).
 */
(() => {
  'use strict';
  if (window.RBEvents) return;
  const HAS_ES = typeof EventSource === 'function';
  const SHARED = HAS_ES && typeof BroadcastChannel === 'function' && !!(navigator.locks && navigator.locks.request);
  const chan = SHARED ? new BroadcastChannel('rb-events') : null;
  const handlers = new Map();  // type -> Set of fn
  const liveFns = [];
  const listened = new Map();  // type -> the stream's listener (leader, or a tab with its own stream)
  let es = null, live = false, leader = false, closed = false, retry = 2000;
  let release = null, waiting = null;  // the held lock's release; the pending lock request's abort

  const call = (fn, ...a) => { try { fn(...a); } catch (e) { console.error(e); } };
  function becameLive() {
    live = true;
    for (const fn of liveFns.slice()) call(fn);
  }
  function deliver(type, data) {
    if (closed) return;
    if (type === 'hello') becameLive();
    const set = handlers.get(type);
    if (!set || !set.size) return;
    const ev = new MessageEvent(type, { data });
    for (const fn of [...set]) call(fn, ev);
  }
  function setDown() {
    if (!live) return;
    live = false;
    if (leader && chan) chan.postMessage({ t: 'state', live: false });
    deliver('down', '');
  }

  // ---------------------------------------------------------------- the stream (the leader's, or this tab's own)
  function listen(type) {
    if (listened.has(type)) return;
    const fn = (e) => {
      if (type === 'hello') retry = 2000;
      if (leader && chan) chan.postMessage({ t: 'ev', type, data: e.data });
      deliver(type, e.data);
    };
    listened.set(type, fn);
    if (es) es.addEventListener(type, fn);
  }
  function open() {
    if (closed || es || (SHARED && !leader)) return;
    try { es = new EventSource('/api/events'); } catch { es = null; return; }
    for (const [t, fn] of listened) es.addEventListener(t, fn);
    es.onerror = () => {
      setDown();
      if (es && es.readyState === 2) {  // CLOSED: the browser won't retry on its own
        es = null;
        setTimeout(open, retry);
        retry = Math.min(retry * 2, 30000);
      }
    };
  }
  function shut() {
    if (es) { es.onerror = null; es.close(); es = null; }
  }
  listen('hello');

  // ---------------------------------------------------------------- who holds it (shared mode)
  function elect() {
    if (!SHARED || closed || leader || waiting) return;
    const ctl = typeof AbortController === 'function' ? new AbortController() : null;
    waiting = ctl || {};
    navigator.locks.request('rb-events', ctl ? { signal: ctl.signal } : {}, () => new Promise((res) => {
      waiting = null;
      if (closed) { res(); return; }
      release = res; leader = true; live = false;
      chan.postMessage({ t: 'wants?' });  // the event types the other tabs listen for
      open();
    })).catch(() => { waiting = null; });
  }
  function abdicate() {
    if (waiting && waiting.abort) waiting.abort();
    waiting = null;
    if (leader) {
      shut();
      leader = false; live = false;
      if (release) { release(); release = null; }
    }
  }
  if (chan) {
    chan.onmessage = (e) => {
      const m = e.data || {};
      if (m.t === 'ev') { if (!leader) deliver(m.type, m.data); }
      else if (m.t === 'state') {
        if (leader || closed) return;
        if (m.live && !live) becameLive(); else if (!m.live) setDown();
      } else if (m.t === 'state?') { if (leader) chan.postMessage({ t: 'state', live }); }
      else if (m.t === 'want') { if (leader) (m.types || []).forEach(listen); }
      else if (m.t === 'wants?') { if (!leader && !closed) chan.postMessage({ t: 'want', types: [...handlers.keys()] }); }
    };
  }

  window.RBEvents = {
    get live() { return live; },
    shared: SHARED,
    get leader() { return SHARED ? leader : !!es; },  // this tab holds the stream
    on(type, fn) {
      if (!handlers.has(type)) handlers.set(type, new Set());
      handlers.get(type).add(fn);
      listen(type);
      if (chan && !leader) chan.postMessage({ t: 'want', types: [type] });
    },
    onLive(fn) {
      liveFns.push(fn);
      if (live) call(fn);
    },
    close() {
      closed = true;
      live = false;
      if (SHARED) abdicate(); else shut();
    },
    /** listens again after close() */
    open() {
      if (!closed) return;
      closed = false;
      if (SHARED) { elect(); chan.postMessage({ t: 'want', types: [...handlers.keys()] }); chan.postMessage({ t: 'state?' }); } else open();
    },
  };

  if (!HAS_ES) return;
  if (SHARED) {
    elect();
    chan.postMessage({ t: 'state?' });
    // a page kept in the back/forward cache lets go of the stream, and takes part again when it's shown
    window.addEventListener('pagehide', (e) => { if (e.persisted) { abdicate(); live = false; } });
    window.addEventListener('pageshow', (e) => {
      if (!e.persisted || closed) return;
      elect();
      chan.postMessage({ t: 'want', types: [...handlers.keys()] });
      chan.postMessage({ t: 'state?' });
    });
  } else {
    open();
    window.addEventListener('pagehide', () => { shut(); live = false; });
    window.addEventListener('pageshow', (e) => { if (e.persisted && !closed) open(); });
  }
})();
