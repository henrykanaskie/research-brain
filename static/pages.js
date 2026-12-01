/* research_brain: interactive pages in AI answers (```page blocks), in the app and the PDF viewer.
 *
 * Any AI agent can write one: a complete HTML document with inline <style> and <script> (an explainer, a
 * simulation, a calculator, a small tool). The app shows it in a sealed frame, so it can run its own scripts
 * but can't touch anything else:
 *   - the iframe is sandbox="allow-scripts" only: an opaque origin, no access to this page, its storage or
 *     cookies, no popups, forms or navigation of the app;
 *   - it loads /pageframe (app/pages_api.py), which has its own Content-Security-Policy: no network at all,
 *     and the server refuses requests from an opaque origin anyway;
 *   - the document is handed over by postMessage only after the frame asks for it, and everything that comes
 *     back (its height, its errors) is accepted only from that frame and with the token given to it.
 *
 * Under it: Open larger, Save as .html (the saved file keeps a no-network policy), Reload, Show code. While the
 * answer is still being written the block is a placeholder (static/visuals.js), so half a document never runs.
 * An error while the page starts is sent to the AI once to be fixed (static/blocks.js repair), and the fixed
 * page replaces it in the answer; a later error (after you click something) shows with a Fix it button.
 * Registered with static/blocks.js; drawn by static/visuals.js.
 */
(() => {
  'use strict';
  if (!window.RBBlocks) return;

  const CSS = `
.pg-wrap{position:relative;width:100%}
.pg-frame{display:block;width:100%;height:160px;border:0;border-radius:2px;background:var(--sheet,#F7F7F4);color-scheme:light dark}
.pg-err{display:flex;gap:8px;align-items:center;justify-content:space-between;margin:6px 0 2px;padding:6px 8px;border-radius:3px;font:12.5px/1.4 var(--sans,system-ui,sans-serif);color:var(--red,#BD3A2C);background:var(--red-wash,rgba(189,58,44,.09))}
.pg-err[hidden]{display:none}
.pg-err button{font:inherit;color:inherit;background:none;border:1px solid currentColor;border-radius:3px;padding:2px 8px;cursor:pointer;flex:none}
.pg-big{position:fixed;inset:0;z-index:2100;display:flex;flex-direction:column;background:rgba(0,0,0,.45)}
.pg-big-card{margin:28px;flex:1;display:flex;flex-direction:column;min-height:0;background:var(--sheet,#F7F7F4);border:1px solid var(--rule,#D5D7D1);border-radius:6px;overflow:hidden;box-shadow:0 10px 40px rgba(0,0,0,.25)}
.pg-big-bar{display:flex;align-items:center;gap:6px;padding:6px 10px;border-bottom:1px solid var(--rule,#D5D7D1);font:13px var(--sans,system-ui,sans-serif);color:var(--ink-2,#61676C)}
.pg-big-bar .t{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pg-big-bar button{font:inherit;color:var(--ink,#15181B);background:none;border:0;padding:4px 8px;border-radius:4px;cursor:pointer}
.pg-big-bar button:hover{background:color-mix(in srgb,var(--ink,#15181B) 8%,transparent)}
.pg-big .pg-frame{flex:1;height:auto;border-radius:0}
@media (max-width:700px){.pg-big-card{margin:0;border-radius:0}}
`;
  let cssDone = false;
  function injectCSS() {
    if (cssDone) return;
    cssDone = true;
    const s = document.createElement('style');
    s.textContent = CSS;
    document.head.appendChild(s);
  }
  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'text') n.textContent = v;
      else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids) if (c != null) n.append(c);
    return n;
  }
  const say = (msg, kind) => { const rb = window.__rb; if (rb && rb.toast) rb.toast(msg, kind || 'info'); };

  // ---------- checking what the AI wrote: a mistake it can fix gets a clear message (and is sent back to it)
  const REMOTE = /<(script|link|img|iframe|audio|video|source)\b[^>]*\b(src|href)\s*=\s*["']?\s*(https?:)?\/\//i;
  function check(src) {
    const s = String(src || '').trim();
    if (!s) throw new Error('the page is empty');
    if (!/<[a-z!]/i.test(s)) throw new Error('it is not HTML: write one complete HTML document');
    const m = REMOTE.exec(s);
    if (m) throw new Error(`it loads a file from the internet (a <${m[1].toLowerCase()}> with an external ${m[2]}), and pages run offline: put all the code and styles inline`);
    if (s.length > 1500000) throw new Error('the page is too large');
    return s;
  }
  const titleOf = (src) => { const m = /<title[^>]*>([^<]{1,120})<\/title>/i.exec(src); return m ? m[1].trim() : ''; };

  // ---------- the theme, so a page can match the app (light or dark): CSS variables plus quiet defaults
  function themeCSS() {
    const cs = getComputedStyle(document.documentElement);
    const v = (name, dflt) => (cs.getPropertyValue(name) || '').trim() || dflt;
    const dark = window.RBVisuals && window.RBVisuals.darkTheme ? window.RBVisuals.darkTheme()
      : !!(window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches);
    const vars = {
      '--rb-bg': v('--sheet', dark ? '#171B1F' : '#F7F7F4'), '--rb-fg': v('--ink', dark ? '#E5E6E1' : '#15181B'),
      '--rb-muted': v('--ink-2', dark ? '#969CA0' : '#61676C'), '--rb-rule': v('--rule', dark ? '#2A2F34' : '#D5D7D1'),
      '--rb-accent': v('--machine', dark ? '#8DA3C4' : '#4A6487'), '--rb-red': v('--red', dark ? '#EC6A58' : '#BD3A2C'),
      '--rb-ground': v('--ground', dark ? '#121518' : '#EEEFEB'),
    };
    // only what's safe to pass: colours and keywords, never anything that could close the style tag
    const safe = (s) => String(s).replace(/[^#(),.%\w\s-]/g, '');
    const decl = Object.entries(vars).map(([k, x]) => `${k}:${safe(x)}`).join(';');
    return `<style>:root{${decl};color-scheme:${dark ? 'dark' : 'light'}}`
      + ':where(html){background:var(--rb-bg);color:var(--rb-fg)}'
      + ':where(body){margin:12px;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;background:var(--rb-bg);color:var(--rb-fg)}'
      + ':where(button,input,select,textarea){font:inherit}</style>';
  }

  // ---------- frames and the messages they send (one listener for all of them)
  const frames = new Map();  // token -> {iframe, src, onHeight, onError, onReady}
  const token = () => {
    const a = new Uint8Array(16);
    (window.crypto || window.msCrypto).getRandomValues(a);
    return Array.from(a, (b) => b.toString(16).padStart(2, '0')).join('');
  };
  window.addEventListener('message', (e) => {
    const d = e.data;
    if (!d || typeof d !== 'object' || typeof d.type !== 'string' || !d.type.startsWith('rb-page-')) return;
    if (d.type === 'rb-page-shell') {  // a frame is ready for its page: find which one asked
      for (const [t, f] of frames) {
        if (f.iframe.contentWindow !== e.source || f.sent) continue;
        f.sent = true;
        e.source.postMessage({ type: 'rb-page-load', html: f.src, token: t, theme: themeCSS() }, '*');
      }
      return;
    }
    const f = typeof d.token === 'string' ? frames.get(d.token) : null;
    if (!f || f.iframe.contentWindow !== e.source) return;  // not one of ours, or not the frame we gave it to
    if (d.type === 'rb-page-height' && Number.isFinite(d.height)) f.onHeight && f.onHeight(Math.max(40, Math.min(d.height, 20000)));
    else if (d.type === 'rb-page-error') f.onError && f.onError(String(d.message || 'error').slice(0, 500));
    else if (d.type === 'rb-page-ready') f.onReady && f.onReady();
    else if (d.type === 'rb-page-escape') f.onEscape && f.onEscape();
  });
  /** A sealed frame running src. hooks: onHeight(px), onError(msg), onReady(). Returns the iframe. */
  function frame(src, hooks = {}) {
    const t = token();
    const iframe = el('iframe', { class: 'pg-frame', sandbox: 'allow-scripts', src: '/pageframe', title: titleOf(src) || 'Interactive page',
      referrerpolicy: 'no-referrer', allow: '', loading: 'eager' });
    frames.set(t, { iframe, src, ...hooks });
    // forget it once it's gone from the page (checked lazily: no observer needed)
    const sweep = () => { for (const [k, f] of frames) if (!f.iframe.isConnected && f.placed) frames.delete(k); };
    setTimeout(() => { const f = frames.get(t); if (f) f.placed = true; sweep(); }, 0);
    return iframe;
  }

  // ---------- saving: an .html file that keeps running offline (the policy goes with it)
  const SAVED_CSP = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; font-src data:";
  function saveHtml(src) {
    let html = String(src);
    const meta = `<meta http-equiv="Content-Security-Policy" content="${SAVED_CSP}">`;
    const m = /<head[^>]*>/i.exec(html);
    html = m ? html.slice(0, m.index + m[0].length) + meta + html.slice(m.index + m[0].length)
      : /<html[^>]*>/i.test(html) ? html.replace(/<html[^>]*>/i, (x) => `${x}<head>${meta}</head>`)
        : `<!doctype html><html><head><meta charset="utf-8">${meta}</head><body>${html}</body></html>`;
    const name = (titleOf(src).replace(/[^\w\s-]/g, '').trim().replace(/\s+/g, '-').slice(0, 60) || 'page') + '.html';
    // the same way the app saves images (static/visuals.js): the Mac and Windows windows ask where to save it
    const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
    const a = el('a', { href: url, download: name });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
  }

  // ---------- Open larger: the page in a window-sized sheet (a fresh run of it: a browser reloads a frame that is
  // moved, and the chat panel is a size container, so the frame in the answer can't cover the window in place;
  // what you did in the small one doesn't carry over)
  let bigClose = null;
  function openLarger(src) {
    if (bigClose) bigClose();
    injectCSS();
    const ifr = frame(src, { onEscape: () => close() });
    ifr.style.height = '100%';
    const close = () => { sheet.remove(); window.removeEventListener('keydown', onKey, true); bigClose = null; };
    const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); close(); } };
    const sheet = el('div', { class: 'pg-big', role: 'dialog', 'aria-modal': 'true', 'aria-label': titleOf(src) || 'Interactive page',
      onclick: (e) => { if (e.target === sheet) close(); } },
    el('div', { class: 'pg-big-card' },
      el('div', { class: 'pg-big-bar' }, el('span', { class: 't', text: titleOf(src) || 'Interactive page' }),
        el('button', { type: 'button', text: 'Save as .html', onclick: () => saveHtml(src) }),
        el('button', { type: 'button', text: 'Close', title: 'Close (Esc)', onclick: close })),
      ifr));
    document.body.appendChild(sheet);
    window.addEventListener('keydown', onKey, true);
    bigClose = close;
    // the keyboard starts on Close, so Esc works at once: in WebKit (the Mac window) a sealed frame doesn't get
    // the keys until it is clicked, and with the focus left behind the sheet Esc did nothing
    const closeBtn = sheet.querySelector('.pg-big-bar button:last-child');
    if (closeBtn) requestAnimationFrame(() => closeBtn.focus({ preventScroll: true }));
  }

  // ---------- the block in an answer
  const STARTUP_MS = 2500;  // an error this soon after it loads is the page's own mistake: fixed without asking
  function draw(src0) {
    injectCSS();
    const original = check(src0);
    const wrap = el('div', { class: 'pg-wrap' });
    const err = el('div', { class: 'pg-err', hidden: true, role: 'status' });
    const st = { src: original, tried: new Set(), loadedAt: 0 };
    wrap.__rbPage = st;

    const codeEl = () => { const box = wrap.closest('.md-visual'); return box && box.querySelector('.md-visual-code code'); };
    async function fix(message) {
      const B = window.RBBlocks;
      if (!B || st.tried.has(st.src)) return false;
      st.tried.add(st.src);
      err.hidden = false; err.replaceChildren(el('span', { text: 'Fixing the page…' }));
      const fixed = await B.repair('page', st.src, message);
      let ok = '';
      try { ok = fixed ? check(fixed) : ''; } catch { ok = ''; }
      if (!ok) { showError(message, false); return false; }
      const before = st.src;
      st.src = ok;
      const c = codeEl(); if (c) c.textContent = ok;
      load();
      B.repaired('page', before, ok);
      if (before !== original) B.repaired('page', original, ok);
      return true;
    }
    function showError(message, canFix) {
      err.hidden = false;
      const kids = [el('span', { text: `This page has an error: ${message}` })];
      if (canFix) kids.push(el('button', { type: 'button', text: 'Fix it', title: 'Ask the AI to fix this page', onclick: () => fix(message) }));
      err.replaceChildren(...kids);
    }
    function load() {
      const ifr = frame(st.src, {
        onHeight: (h) => { ifr.style.height = `${Math.min(h, 2400)}px`; },
        onReady: () => { st.loadedAt = performance.now(); },
        onError: (raw) => {
          // WebKit (the Mac window) hides the details of a sealed frame's errors ("Script error."): say so, so the
          // AI looks for the mistake in the code instead of trusting the message
          const message = /^script error\.?$/i.test(raw.trim())
            ? 'a script on the page threw an error as it ran (this browser hides the details): find and fix the mistake in its code'
            : raw;
          const early = !st.loadedAt || performance.now() - st.loadedAt < STARTUP_MS;
          if (early && !st.tried.has(st.src)) fix(message);
          else showError(message, !st.tried.has(st.src));
        },
      });
      err.hidden = true;
      const old = wrap.querySelector('.pg-frame');
      if (old) old.replaceWith(ifr); else wrap.prepend(ifr);
    }
    wrap.__rbReload = () => { st.loadedAt = 0; load(); };
    load();
    wrap.append(err);
    return wrap;
  }
  const stateOf = (fig) => { const w = fig && fig.querySelector('.pg-wrap'); return w && w.__rbPage; };
  const current = (src, fig) => { const s = stateOf(fig); return (s && s.src) || src; };

  window.RBBlocks.register('page', {
    label: 'interactive page',
    draw,
    save: [
      { label: 'Open larger', run: (src, fig) => openLarger(current(src, fig)) },
      { label: 'Save as .html', run: (src, fig) => saveHtml(current(src, fig)) },
      { label: 'Reload', run: (src, fig) => { const w = fig && fig.querySelector('.pg-wrap'); if (w && w.__rbReload) w.__rbReload(); } },
    ],
  });
  window.RBPages = { check, themeCSS, saveHtml, openLarger };
})();
