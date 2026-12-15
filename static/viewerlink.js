/* research brain: citations reuse the paper's open viewer tab, and select the paper on the map.
 *
 * Every link to a paper's viewer (/viewer/<id>#page=N&hl=...: chat citations, sources, "Shown to the AI", the
 * viewer's own citations) goes through here:
 *   - a viewer tab already showing that paper jumps to the cited page (and flashes the passage, as a fresh tab
 *     would) instead of a second tab opening. A tab this page opened is focused directly; any other one (opened
 *     from the Mac or Windows app window, typed, reloaded) is found through the server's list of open viewers
 *     (app/viewers.py) and told over the live stream (GET /api/events, `viewer-goto`), or over a
 *     BroadcastChannel in the same browser. A short note then says where the page is showing.
 *   - in the app, the cited paper is selected on the map, like clicking its dot (the note opens beside the chat,
 *     ready to cite), and the map pans to it if it's off screen. Your typing in the chat isn't interrupted.
 *   - in a viewer, a citation to its own paper jumps in place; a citation to another paper also selects that
 *     paper in the app (`viewer-select`).
 * Viewer pages register themselves once their live stream is connected (so a citation never goes to a tab that
 * can't hear it yet), then every 8 s and on focus; bye when they close. A tab in the background still moves: the
 * page at once, the quote's place and highlight when you look at it (static/viewer.html).
 */
(() => {
  'use strict';
  const VIEWER = /^\/viewer\/[^/]+\/?$/.test(location.pathname);
  // research brain's own Mac or Windows window (static/live.js): its new tabs open in your browser
  const DESKTOP = (() => { try { return !!sessionStorage.getItem('rb.appWindow'); } catch { return false; } })();
  const ME = VIEWER ? decodeURIComponent(location.pathname.replace(/\/+$/, '').split('/').pop() || '') : '';
  const TAB = (Math.random().toString(36).slice(2) + Date.now().toString(36)).slice(0, 24);
  let APP = false;  // research brain's own window is open (the server says so each time this viewer registers)
  const chan = typeof BroadcastChannel === 'function' ? new BroadcastChannel('rb-viewers') : null;
  const post = (path, body, keepalive) => fetch(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), keepalive: !!keepalive,
  }).then((r) => (r.ok ? r.json() : null)).catch(() => null);

  // ------------------------------------------------------------------ a viewer: register, follow gotos
  if (VIEWER && ME) {
    // The live stream (GET /api/events) that carries `viewer-goto`: the browser's one stream, shared by all its
    // research brain tabs (static/rbevents.js), since a browser allows only a few connections to the server at once
    // and a stream per tab used them all up. static/viewer.html listens to it for highlights too
    // (window.RBViewerEvents.on). The tab registers with the server only once the stream is connected (its `hello`),
    // so a citation is never sent to a tab that can't hear it yet, and again each time it connects anew.
    const R = window.RBEvents;
    const ES = !!(R && window.EventSource);
    if (R) window.RBViewerEvents = { on: R.on };
    const hello = (focused) => {
      if (ES && !R.live) return;  // not listening yet: the stream's hello registers the tab
      post('/api/viewers/hello', { tab: TAB, paper: ME, focused: !!focused }).then((r) => { APP = !!(r && r.app); });
      if (chan) chan.postMessage({ t: 'here', tab: TAB, paper: ME });
    };
    setInterval(() => hello(!document.hidden && document.hasFocus()), 8000);
    window.addEventListener('focus', () => hello(true));
    document.addEventListener('visibilitychange', () => { if (!document.hidden) hello(document.hasFocus()); });
    window.addEventListener('pagehide', () => {
      post('/api/viewers/bye', { tab: TAB }, true);
      if (chan) chan.postMessage({ t: 'gone', tab: TAB, paper: ME });
    });
    let title = '';  // the tab's own title while it shows where a citation moved it
    const seen = new Set();
    const go = (hash, n) => {
      if (n) { if (seen.has(n)) return; seen.add(n); }
      hash = String(hash || '').replace(/^#/, '');
      // the jump itself: static/viewer.html follows the hash (the page now; the quote's place and highlight as
      // soon as the page is drawn, which a hidden tab waits to do until you look at it)
      if (hash) {
        if (location.hash.slice(1) === hash) window.dispatchEvent(new HashChangeEvent('hashchange'));
        else location.hash = hash;
      }
      try { window.focus(); } catch { /* not allowed */ }
      // a tab in the background can't bring itself forward: its title says it moved
      if (hash && document.hidden) {
        if (!title) {
          title = document.title;
          const back = () => {
            if (document.hidden) return;
            if (title) document.title = title;
            title = '';
            document.removeEventListener('visibilitychange', back);
          };
          document.addEventListener('visibilitychange', back);
        }
        const pg = new URLSearchParams(hash).get('page');
        document.title = `▶ ${pg ? 'p. ' + pg + ' · ' : ''}${title}`;
      }
      if (n) post('/api/viewers/went', { tab: TAB, n });  // the server waits for this before saying the tab was reused
    };
    if (chan) chan.addEventListener('message', (e) => {
      const m = e.data || {};
      if (m.t === 'who') { if (!ES || R.live) chan.postMessage({ t: 'here', tab: TAB, paper: ME }); }
      else if (m.t === 'goto' && (m.tab === TAB || (!m.tab && m.paper === ME))) go(m.hash, m.n);
    });
    if (R) {
      R.on('viewer-goto', (e) => {
        let d = {}; try { d = JSON.parse(e.data); } catch { return; }
        if (d.tab === TAB) go(d.hash, d.n);
      });
      R.onLive(() => hello(document.hasFocus()));
    }
    if (!ES) hello(document.hasFocus());  // no live stream in this browser: same-browser messages only
  }

  // ------------------------------------------------------------------ which papers are open in a viewer
  const open = new Map();  // paper -> Set of tabs (from this browser's viewers and the server's list)
  const serverOpen = new Map();  // paper -> count (any browser, the app window's viewers included)
  async function refresh() {
    try {
      const r = await fetch('/api/viewers', { cache: 'no-store' });
      const d = r.ok ? await r.json() : null;
      serverOpen.clear();
      for (const [p, n] of Object.entries((d && d.papers) || {})) serverOpen.set(p, n);
    } catch { /* offline */ }
  }
  if (chan) {
    chan.addEventListener('message', (e) => {
      const m = e.data || {};
      if (m.t === 'here' && m.paper && m.tab !== TAB) { if (!open.has(m.paper)) open.set(m.paper, new Set()); open.get(m.paper).add(m.tab); }
      if (m.t === 'gone' && m.paper && open.has(m.paper)) open.get(m.paper).delete(m.tab);
    });
    chan.postMessage({ t: 'who' });
  }
  refresh();
  window.addEventListener('focus', refresh);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
  setInterval(() => { if (!document.hidden) refresh(); }, 10000);
  const isOpen = (paper) => (open.get(paper) && open.get(paper).size > 0) || (serverOpen.get(paper) || 0) > 0;

  // ------------------------------------------------------------------ selecting the paper on the map
  // what had focus before the press on a citation (a press on a link focuses the link in some browsers)
  let before = null;
  document.addEventListener('pointerdown', (e) => {
    before = e.target && e.target.closest && e.target.closest('a[href^="/viewer/"]') ? document.activeElement : null;
  }, true);
  function select(paper) {
    const rb = window.__rb;
    if (!rb || !rb.S || !rb.openNote) return false;
    if (!rb.S.nodes || !rb.S.nodes.has(paper)) return false;
    const keep = before && before !== document.body ? before : null;
    before = null;
    const chatLog = document.getElementById('chat-log');
    const top = chatLog ? chatLog.scrollTop : 0;
    Promise.resolve(rb.openNote(paper)).then(() => {
      // pan only when the dot is off the visible part of the map (between the panels): your zoom stays
      try {
        const n = rb.S.nodes.get(paper), fg = rb.fg;
        if (n && fg && n.x !== undefined && fg.graph2ScreenCoords) {
          const p = fg.graph2ScreenCoords(n.x, n.y);
          const panel = document.getElementById('panel'), chat = document.getElementById('chat');
          const right = window.innerWidth - (panel && !panel.hidden ? panel.offsetWidth : 0) - (chat && !chat.hidden ? chat.offsetWidth : 0);
          if (p.x < 24 || p.x > right - 24 || p.y < 60 || p.y > window.innerHeight - 24) rb.centerOn(paper);
        }
      } catch { /* the map isn't drawn (phone layout) */ }
    }).catch(() => {}).finally(() => {
      if (keep && keep !== document.activeElement && document.contains(keep) && typeof keep.focus === 'function') {
        try { keep.focus({ preventScroll: true }); } catch { /* fine */ }
      }
      if (chatLog && Math.abs(chatLog.scrollTop - top) > 1) chatLog.scrollTop = top;
    });
    return true;
  }
  // a viewer's citation to another paper: the app selects it
  window.addEventListener('rb:viewer-select', (e) => { if (!VIEWER && e.detail && e.detail.paper) select(e.detail.paper); });
  if (chan && !VIEWER) chan.addEventListener('message', (e) => { const m = e.data || {}; if (m.t === 'select' && m.paper) select(m.paper); });

  // ------------------------------------------------------------------ a small note (the app's toast, or the viewer's)
  function note(msg, action) {
    const rb = window.__rb;
    if (rb && rb.toast) { rb.toast(msg, 'info', action ? { action, ms: 6000 } : {}); return; }
    const t = document.getElementById('toast');
    if (!t) return;
    t.innerHTML = ''; t.append(document.createTextNode(msg));
    if (action) {
      const b = document.createElement('button'); b.type = 'button'; b.textContent = action.label;
      b.onclick = () => { t.className = ''; action.fn(); };
      t.append(b);
    }
    t.className = 'show' + (action ? ' act' : '');
    clearTimeout(note._t); note._t = setTimeout(() => { t.className = ''; }, 6000);
  }

  // ------------------------------------------------------------------ opening a citation
  const handles = new Map();  // paper -> the window this page opened for it
  const nonce = () => Math.random().toString(36).slice(2, 12);
  function fresh(paper, url) {
    const w = window.open(url, 'rb-viewer-' + paper);
    if (w) handles.set(paper, w);
    return w;
  }
  async function openViewer(paper, hash, url) {
    const page = new URLSearchParams(hash).get('page');
    // 1. a tab this page opened: go there directly (a browser lets the page that opened a tab bring it forward)
    const w = handles.get(paper);
    if (w && !w.closed) {
      try {
        if (w.location.pathname.replace(/\/+$/, '') === `/viewer/${encodeURIComponent(paper)}`) {
          if (w.location.hash.slice(1) === hash) w.dispatchEvent(new w.HashChangeEvent('hashchange'));
          else w.location.hash = hash;
          w.focus();
          return 'handle';
        }
      } catch { /* navigated elsewhere */ }
    }
    // 2. a tab opened some other way (or in another browser): the server tells it over the live stream
    if (isOpen(paper)) {
      const n = nonce();
      // through the server only: it picks the one tab you used last and waits for it to confirm
      const r = await post('/api/viewers/goto', { paper, hash, n });
      if (r && r.reused) {
        note(`Showing ${page ? 'page ' + page : 'it'} in the tab where this paper is already open.`,
          { label: 'Open a new tab', fn: () => fresh(paper, url) });
        return 'told';
      }
      serverOpen.delete(paper);  // it closed (a browser that quit doesn't say goodbye)
      if (open.has(paper)) open.get(paper).clear();
      // after the wait a browser may refuse a new tab: then a button opens it (a click is always allowed)
      if (!fresh(paper, url) && !DESKTOP) note('The paper\u2019s tab has closed.', { label: 'Open the paper', fn: () => fresh(paper, url) });
      return 'new';
    }
    // 3. nothing open: a new tab, named after the paper so the next citation reuses it
    if (!fresh(paper, url) && !DESKTOP && !(window.__rb && window.__rb.S)) location.href = url;
    return 'new';
  }
  window.RBViewerLink = { open: openViewer, isOpen, select, refresh, tab: TAB };

  const parse = (a) => {
    let u;
    try { u = new URL(a.getAttribute('href'), location.href); } catch { return null; }
    if (u.origin !== location.origin) return null;
    const m = /^\/viewer\/([^/]+)\/?$/.exec(u.pathname);
    return m ? { paper: decodeURIComponent(m[1]), hash: u.hash.slice(1), url: u.pathname + u.hash } : null;
  };
  // A link to a paper's note (/#note=<id>: a paper the AI names without a page, a highlight's Open, Back to the
  // map) clicked in a viewer, while research brain's own window is open: the note opens there and that window
  // comes forward. The owner, 2026-12-15: "i clicked a link to a paper in the ai extension and it took me to the web
  // browser when it should have taken me to the app". Without that window, the browser is where the app is.
  document.addEventListener('click', (e) => {
    if (!VIEWER || !APP || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target && e.target.closest && e.target.closest('a[href^="/#note="]');
    const m = a && /^\/#note=([^&]+)/.exec(a.getAttribute('href') || '');
    if (!m) return;
    e.preventDefault();
    let paper = m[1];
    try { paper = decodeURIComponent(paper); } catch { /* as written */ }
    post('/api/viewers/select', { paper, show: true }).then((r) => {
      if (r && r.shown) note('Opened in research brain.');
      else window.location.assign(a.href);   // the app's window closed meanwhile: here, as before
    });
  }, true);

  document.addEventListener('click', (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target && e.target.closest && e.target.closest('a[href^="/viewer/"]');
    if (!a || a.hasAttribute('download')) return;
    const t = parse(a);
    if (!t || !t.paper) return;
    e.preventDefault();
    if (VIEWER && t.paper === ME) {  // this paper: jump in place
      if (location.hash.slice(1) === t.hash) window.dispatchEvent(new HashChangeEvent('hashchange'));
      else location.hash = t.hash;
      return;
    }
    openViewer(t.paper, t.hash, t.url);
    if (VIEWER) {
      post('/api/viewers/select', { paper: t.paper });
      if (chan) chan.postMessage({ t: 'select', paper: t.paper });
    } else {
      select(t.paper);
    }
  }, true);
})();
