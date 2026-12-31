/* research_brain — live updates.
 * Subscribes to GET /api/events (Server-Sent Events). When note files change outside the app
 * (Obsidian, an editor, a sync), the server sends `notes-changed` {ids}; we refresh the graph and
 * reload the open note if it changed and has no unsaved edits. The app's own saves are filtered
 * out on the server, so typing in the panel never triggers a reload of what you just wrote.
 * Loaded after app.js; uses window.__rb (S, refreshGraph, openNote).
 */
(() => {
  'use strict';
  if (!window.EventSource) return;
  const rb = () => window.__rb || null;
  let es = null;
  let retryMs = 2000;
  let refreshT = null;
  const pending = new Set();

  function hasUnsaved(S) {
    if (!S) return true;
    if (S.saveTimer || S.saving || (S.patch && Object.keys(S.patch).length)) return true;
    return false;
  }

  function flush() {
    refreshT = null;
    const app = rb();
    if (!app) return;
    const ids = new Set(pending);
    pending.clear();
    app.refreshGraph();
    const S = app.S;
    const cur = S && S.cur;
    if (!cur || !ids.has(cur.id)) return;
    if (S.opening && S.opening !== cur.id) return;  // you are already on your way to another note
    if (hasUnsaved(S)) {
      // keep the user's typing; try again shortly in case the save is about to land
      ids.forEach((i) => pending.add(i));
      refreshT = setTimeout(flush, 1500);
      return;
    }
    const panel = document.getElementById('panel');
    const pbody = document.getElementById('panel-body');
    const top = pbody ? pbody.scrollTop : 0;
    const focused = document.activeElement && panel && panel.contains(document.activeElement);
    if (focused && /^(TEXTAREA|INPUT)$/.test(document.activeElement.tagName)) {
      // the user is in a field (maybe about to type): don't yank it away, retry when they leave it
      ids.forEach((i) => pending.add(i));
      document.activeElement.addEventListener('blur', () => { if (!refreshT) refreshT = setTimeout(flush, 200); }, { once: true });
      return;
    }
    Promise.resolve(app.openNote(cur.id)).then(() => { if (pbody) pbody.scrollTop = top; }).catch(() => {});
  }

  function connect() {
    // the browser's one live stream, shared by all its research brain tabs (static/rbevents.js); a stream of this
    // tab's own only where that isn't loaded
    const shared = window.RBEvents || null;
    if (!shared) { try { es = new EventSource('/api/events'); } catch { return; } }
    const on = shared ? shared.on : (type, fn) => es.addEventListener(type, fn);
    on('hello', () => { retryMs = 2000; });
    on('server-stopped', () => stopped());
    const _macBridge = () => window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.rb;
    const _isDesktop = () => !!(_macBridge() || (window.chrome && window.chrome.webview));
    if (_isDesktop()) {
      const pingDesktop = () => fetch('/api/heartbeat?desktop=1', { cache: 'no-store' }).catch(() => {});
      pingDesktop();
      setInterval(pingDesktop, 45000);
    }
    on('desktop-open', (e) => {
      if (!_isDesktop()) return;
      let data = null;
      try { data = JSON.parse(e.data); } catch { return; }
      const nxt = String((data && data.next) || '/');
      const m = /#note=([^&]+)/.exec(nxt);
      if (m && window.__rb && window.__rb.openNote) {
        window.__rb.openNote(decodeURIComponent(m[1]), { center: true });
      }
      const mb = _macBridge();
      if (mb) try { mb.postMessage(JSON.stringify({ focus: true })); } catch {}
    });
    // a Find papers search finished (app/finder_api.py): static/finder.js tells you to come back
    on('finder-done', (e) => {
      let data = null;
      try { data = JSON.parse(e.data); } catch { return; }
      window.dispatchEvent(new CustomEvent('rb:finder-done', { detail: data }));
    });
    // a citation clicked in a PDF viewer (app/viewers.py): static/viewerlink.js selects that paper on the map
    on('viewer-select', (e) => {
      let data = null;
      try { data = JSON.parse(e.data); } catch { return; }
      window.dispatchEvent(new CustomEvent('rb:viewer-select', { detail: data }));
    });
    // a novelty check finished (app/novelty_api.py): static/novelty.js says so
    on('novelty-done', (e) => {
      let data = null;
      try { data = JSON.parse(e.data); } catch { return; }
      window.dispatchEvent(new CustomEvent('rb:novelty-done', { detail: data }));
    });
    on('notes-changed', (e) => {
      let data = null;
      try { data = JSON.parse(e.data); } catch { return; }
      (data.ids || []).forEach((i) => pending.add(i));
      if (data.reason === 'library-pdf' && window.__rb && window.__rb.toast) {  // app/libraryget.py found it in Downloads
        window.__rb.toast(`Attached the PDF you downloaded (${data.file || 'from Downloads'}).`, 'ok');
      }
      clearTimeout(refreshT);
      refreshT = setTimeout(flush, 150);
    });
    if (shared) return;
    es.onerror = () => {
      // the browser retries on its own while CONNECTING; if it gave up (CLOSED), reconnect with backoff
      if (es && es.readyState === EventSource.CLOSED) {
        es = null;
        setTimeout(connect, retryMs);
        retryMs = Math.min(retryMs * 2, 30000);
      }
    };
  }

  // research brain stopped (Quit on the Dock icon, the menu, or no window for a few minutes): the window the
  // app opened (?app=1) closes itself, so no dead window is left behind; any other tab says what happened
  // ?app=mac: research brain's own Mac window (app/macwindow.py), no title bar
  // ?app=win: research brain's own Windows window (app/winwindow.py); with &titlebar=custom it has no title
  // bar (the header is one, with the window buttons at its right end), else Windows' own title bar
  let appKind = '', winTitlebar = '';
  try {
    const params = new URLSearchParams(location.search);
    const q = params.get('app');
    if (q === '1' || q === 'mac' || q === 'win') {
      sessionStorage.setItem('rb.appWindow', q);
      if (q === 'win') sessionStorage.setItem('rb.winTitlebar', params.get('titlebar') === 'custom' ? 'custom' : '');
      history.replaceState(null, '', location.pathname + location.hash);
    }
    appKind = sessionStorage.getItem('rb.appWindow') || '';
    if (appKind === 'win') winTitlebar = sessionStorage.getItem('rb.winTitlebar') || '';
  } catch { /* storage unavailable */ }
  // research brain's own channel to its window: the Mac window (app/macwindow.py, WebKit) or the Windows
  // window (?app=win, app/winwindow.py, WebView2, which reads the message's "rb" key); false anywhere else
  const post = (msg) => {
    if (appKind === 'mac') {
      const h = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.rb;
      if (!h) return false;
      h.postMessage(JSON.stringify(msg));
      return true;
    }
    if (appKind === 'win') {
      const w = window.chrome && window.chrome.webview;
      if (!w) return false;
      w.postMessage({ rb: msg });
      return true;
    }
    return false;
  };
  if (appKind === 'mac' || appKind === 'win') {
    const nativeOpen = window.open.bind(window);
    // the window has no tabs: new windows (the PDF viewer, articles) open in your browser
    window.open = (u, ...rest) => {
      if (u && post({ open: new URL(String(u), location.href).href })) return null;
      return nativeOpen(u, ...rest);
    };
  }
  if (appKind === 'mac') {
    // the window buttons sit at the left of the header, and pressing an empty part of the header drags the
    // window (app/macwindow.py): tell it where the header's buttons and fields are, so those still click
    // (the Windows window does this with app-region in style.css, below)
    document.documentElement.classList.add('mac-window');
    const CLICKABLE = 'button, input, select, textarea, a[href], label, summary, [role="button"], [role="menuitem"], [tabindex]:not([tabindex="-1"]), [contenteditable=""], [contenteditable="true"]';
    let sendT = 0;
    const send = () => {
      clearTimeout(sendT);
      sendT = setTimeout(() => {
        const bar = document.getElementById('topbar');
        if (!bar) return;
        // the header's own, and those of anything laid over the header (the bar of an interactive page opened
        // larger, a tall dialog): its Close button sat in the band that drags the window and could not be pressed.
        // Only what is on top where it is drawn counts: a header button under a sheet is not a button there
        const band = bar.getBoundingClientRect().bottom;
        const over = [...document.body.children].filter((c) => !c.contains(bar) && c.getBoundingClientRect().top < band);
        const onTop = (el, r) => {
          const hit = document.elementFromPoint(r.left + r.width / 2, Math.min(r.top + r.height / 2, band - 1));
          return !!hit && (el === hit || el.contains(hit));
        };
        const rects = [bar, ...over].flatMap((c) => [...c.querySelectorAll(CLICKABLE)])
          .map((el) => [el, el.getBoundingClientRect()])
          .filter(([el, r]) => r.width && r.height && r.top < band && r.bottom > 0 && onTop(el, r))
          .map(([, r]) => [r.left - 2, r.top - 2, r.width + 4, r.height + 4]);
        post({ keep_clear: rects });
      }, 60);
    };
    window.addEventListener('resize', send);
    window.addEventListener('load', send);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(send);
    const watch = () => {
      const bar = document.getElementById('topbar');
      if (!bar) return;
      new MutationObserver(send).observe(bar, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'hidden', 'style'] });
      // something is laid over the page, or taken away again (sheets and dialogs are children of the body)
      new MutationObserver(send).observe(document.body, { childList: true, attributes: true, attributeFilter: ['class', 'hidden', 'style'] });
      // and whatever changed without a sign: looked at again as the pointer comes up to the header
      let near = false;
      window.addEventListener('mousemove', (e) => { const now = e.clientY < bar.getBoundingClientRect().bottom + 24; if (now && !near) send(); near = now; }, { passive: true });
      send();
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', watch); else watch();
  }
  if (appKind === 'win' && winTitlebar === 'custom') {
    // no title bar (app/winwindow.py): the header is the title bar (style.css marks it a drag region, so an
    // empty part of it moves the window and a double-click maximizes it, both done by Windows), and the
    // minimize, maximize and close buttons are drawn here, at its right end, like a Windows 11 app's
    const root = document.documentElement;
    root.classList.add('win-window');
    const GLYPH = { minimize: '\uE921', maximize: '\uE922', restore: '\uE923', close: '\uE8BB' };
    const bar = document.createElement('div');
    bar.className = 'win-caption';
    const button = (cls, caption, glyph, label) => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = cls; b.textContent = glyph;
      b.title = label; b.setAttribute('aria-label', label); b.tabIndex = -1;
      b.addEventListener('click', () => post({ caption }));
      bar.appendChild(b);
      return b;
    };
    button('wc-min', 'minimize', GLYPH.minimize, 'Minimize');
    const max = button('wc-max', 'maximize', GLYPH.maximize, 'Maximize');
    button('wc-close', 'close', GLYPH.close, 'Close');
    const setMaximized = (on) => {
      const label = on ? 'Restore' : 'Maximize';
      max.textContent = on ? GLYPH.restore : GLYPH.maximize;
      max.title = label; max.setAttribute('aria-label', label);
    };
    // the header's color, so the window paints the thin edge above the page (where it resizes) to match. The
    // header is see-through (color(srgb ... / .88)): painted over the page's own background on a 1 px canvas
    const px = document.createElement('canvas');
    px.width = px.height = 1;
    const hex = (under, over) => {
      const g = px.getContext('2d', { willReadFrequently: true });
      if (!g) return '';
      g.clearRect(0, 0, 1, 1);
      g.fillStyle = '#ffffff'; g.fillRect(0, 0, 1, 1);
      for (const c of [under, over]) { try { g.fillStyle = c; g.fillRect(0, 0, 1, 1); } catch { /* unknown color */ } }
      const d = g.getImageData(0, 0, 1, 1).data;
      return '#' + [d[0], d[1], d[2]].map((v) => v.toString(16).padStart(2, '0')).join('');
    };
    let lastChrome = '';
    const sendChrome = () => {
      const tb = document.getElementById('topbar');
      if (!tb) return;
      const c = hex(getComputedStyle(document.body).backgroundColor, getComputedStyle(tb).backgroundColor);
      if (c && c !== lastChrome) { lastChrome = c; post({ chrome: c }); }
    };
    const mount = () => {
      document.body.appendChild(bar);
      sendChrome();
      new MutationObserver(() => requestAnimationFrame(sendChrome))
        .observe(root, { attributes: true, attributeFilter: ['data-theme', 'class', 'style'] });
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount); else mount();
    window.addEventListener('load', sendChrome);
    try { matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => requestAnimationFrame(sendChrome)); } catch { /* old engine */ }
    // from the window: maximized or not (the middle button's glyph), active or not (dimmed buttons)
    try {
      window.chrome.webview.addEventListener('message', (e) => {
        const m = e && e.data && e.data.rb;
        if (!m || typeof m !== 'object') return;
        if ('window' in m) setMaximized(m.window === 'maximized');
        if ('active' in m) root.classList.toggle('win-inactive', !m.active);
      });
    } catch { /* not the Windows window */ }
  }
  function stopped() {
    if (es) { es.close(); es = null; }
    if (window.RBEvents) window.RBEvents.close();  // this tab stops listening; the browser's other tabs carry on
    // stopping to update (static/updates.js): stay open, it says what's happening and reloads when it's back
    if (window.__rbUpdating) return;
    if (appKind === '1') window.close();  // the Mac and Windows windows are closed by app/macwindow.py and app/winwindow.py
    setTimeout(() => {  // still here: not the app's window, or the browser kept it open
      const d = cover();
      if (!d) return;
      d.innerHTML = '<div><b>research brain has stopped.</b> Open it again from its icon, or run <code>research-brain open</code>.</div>';
      whenThereAgain(d);
    }, 400);
  }
  /** What is laid over the window, or null when it is there already. */
  function cover() {
    if (document.getElementById('rb-stopped')) return null;
    const d = document.createElement('div');
    d.id = 'rb-stopped'; d.className = 'rb-stopped'; d.setAttribute('role', 'status');
    // nothing that lies under it takes a key: a form left open there would save (static/commands.js keeps the shortcuts off)
    const under = [...document.body.children].filter((x) => !x.inert), at = document.activeElement;
    for (const x of under) x.inert = true;
    d.uncover = () => { d.remove(); for (const x of under) x.inert = false; if (at && at.isConnected) at.focus({ preventScroll: true }); };
    d.tabIndex = -1; d.style.outline = 'none';
    document.body.appendChild(d);
    d.focus();
    return d;
  }
  /** research brain has another library open than this window's (static/app.js loadStatus). */
  function other(vault) {
    const d = window.__rbUpdating ? null : cover();
    if (!d) return;
    if (es) { es.close(); es = null; }
    if (window.RBEvents) window.RBEvents.close();
    sayOther(d);
    whenThereAgain(d, vault);
  }
  function sayOther(d) {
    const own = window.RBDrafts ? window.RBDrafts.lib : '';
    const box = document.createElement('div'), b = document.createElement('b'), go = document.createElement('button');
    b.textContent = 'research brain has another library open now.';
    go.type = 'button'; go.className = 'btn btn-primary'; go.textContent = 'Show the library that is open'; go.style.marginTop = '14px';
    go.onclick = () => location.reload();
    box.style.maxWidth = '46em';
    box.append(b, ` This window shows the one in ${own}. Anything you typed here and did not save is kept, and is there again when that library is opened.`, document.createElement('br'), go);
    d.replaceChildren(box);
  }
  /** What covers the window goes once research brain is there again with this window's library. With another one (you changed
   *  the library in another window) it says so: what is in this window belongs to its own. */
  async function whenThereAgain(d, said = '') {
    const own = window.RBDrafts ? window.RBDrafts.lib : '';
    while (d.isConnected) {
      await new Promise((r) => setTimeout(r, 2000));
      const st = await fetch('/api/status', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
      if (!st || !st.vault) continue;
      if (!own || st.vault === own) {
        d.uncover();
        if (window.RBEvents) window.RBEvents.open(); else connect();
        if (rb()) { rb().loadStatus(); rb().refreshGraph(); }
        return;
      }
      if (said === st.vault) continue;
      said = st.vault;
      sayOther(d);
    }
  }
  window.__rbStopped = stopped;
  window.__rbOther = other;

  window.addEventListener('beforeunload', () => { if (es) es.close(); });
  connect();
  // Where dropped files and folders are on disk: only research brain's own window knows (a page never sees
  // paths). The Windows window reads them from the dropped File objects (WebView2), the Mac window from the drag
  // itself (app/macwindow.py). Resolves to [{name, path}], or null in a browser or if the window doesn't answer.
  const dropWaits = new Map();
  let dropSeq = 0;
  function droppedPaths(files, names) {
    if (appKind !== 'mac' && appKind !== 'win') return Promise.resolve(null);
    const id = `d${Date.now()}-${++dropSeq}`;
    const p = new Promise((resolve) => {
      dropWaits.set(id, resolve);
      setTimeout(() => { if (dropWaits.delete(id)) resolve(null); }, 2000);
    });
    try {
      if (appKind === 'win') {
        const w = window.chrome && window.chrome.webview;
        if (!w || !w.postMessageWithAdditionalObjects) { dropWaits.get(id)(null); dropWaits.delete(id); return p; }
        w.postMessageWithAdditionalObjects({ rb: { dropped: id } }, files);
      } else if (!post({ dropped: id, names })) { dropWaits.get(id)(null); dropWaits.delete(id); }
    } catch { const r = dropWaits.get(id); dropWaits.delete(id); if (r) r(null); }
    return p;
  }
  function droppedReply(m) {
    const r = m && dropWaits.get(m.dropped);
    if (!r) return;
    dropWaits.delete(m.dropped);
    r(Array.isArray(m.paths) ? m.paths.filter((x) => x && typeof x.path === 'string') : null);
  }
  if (appKind === 'win') {
    try { window.chrome.webview.addEventListener('message', (e) => { const m = e && e.data && e.data.rb; if (m && m.dropped) droppedReply(m); }); }
    catch { /* not the Windows window */ }
  }
  window.__rbDropped = droppedReply;  // the Mac window answers through this (app/macwindow.py)
  // A OneDrive link dropped on the page: research brain's own window downloads the PDF with your OneDrive sign-in
  // and adds it (app/cloudfetch.py). Resolves to the paper; rejects with what went wrong. onSignin(): the sign-in
  // window opened. Only in the Mac and Windows windows (cloudFetch is missing in a browser).
  const cloudWaits = new Map();
  let cloudSeq = 0;
  // kind 'deck': a PowerPoint file, taken as an old deck to mimic (resolves to its template; static/mimic.js giveLink)
  function cloudFetch(url, onSignin, kind = 'pdf') {
    const id = `c${Date.now()}-${++cloudSeq}`;
    return new Promise((resolve, reject) => {
      cloudWaits.set(id, { resolve, reject, onSignin });
      if (!post({ cloud: { id, url, kind } })) { cloudWaits.delete(id); resolve(null); }
    });
  }
  window.__rbCloud = (m) => {
    const w = m && cloudWaits.get(m.cloud);
    if (!w) return;
    if (m.signin) { if (w.onSignin) w.onSignin(); return; }
    cloudWaits.delete(m.cloud);
    if (m.error) w.reject(new Error(m.error)); else w.resolve(m.note || null);
  };
  window.__rbLive = { get source() { return es; }, flush, native: post, get app() { return appKind; }, droppedPaths,
    ...(appKind === 'mac' || appKind === 'win' ? { cloudFetch } : {}) };
})();
