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
  const isSpec = (s) => /^\s*\{/.test(String(s || ''));
  function check(src, lenient) {
    const s = String(src || '').trim();
    if (!s) throw new Error('the page is empty');
    if (isSpec(s)) {  // a page spec (static/pagekit/spec.js): checked here, so a mistake goes back to the AI
      if (!window.RBSpec) throw new Error('page specs can\'t be read here');
      window.RBSpec.parse(s, lenient ? { lenient: true } : undefined);
      return s;
    }
    if (!/<[a-z!]/i.test(s)) throw new Error('it is not HTML: write one complete HTML document, or a JSON page spec');
    const m = REMOTE.exec(s);
    if (m) throw new Error(`it loads a file from the internet (a <${m[1].toLowerCase()}> with an external ${m[2]}), and pages run offline: put all the code and styles inline (D3, THREE, Chart, KaTeX and preact are already there, just use them)`);
    if (/<script[^>]*type=["']text\/(babel|jsx)["']/i.test(s) || /\bimport\s+React\b|from\s+['"]react['"]/.test(s))
      throw new Error('it uses React with JSX or imports, which don\'t run here: use preact with htm instead (const { html, render, useState } = preact; render(html`<${App}/>`, document.body)), no imports');
    if (/^\s*import\s.+from\s+['"]/m.test(s))
      throw new Error('it uses import statements, which don\'t run here: the libraries are globals already (d3, THREE, Chart, katex, preact), so drop the imports');
    if (s.length > 1500000) throw new Error('the page is too large');
    return s;
  }
  const specTitle = (s) => { try { return JSON.parse(s).title || ''; } catch { return ''; } };
  const titleOf = (src) => { if (isSpec(src)) return specTitle(src); const m = /<title[^>]*>([^<]{1,120})<\/title>/i.exec(src); return m ? m[1].trim() : ''; };

  // ---------- the page kit: design system, components and the libraries a page uses (static/pagekit/kit.js),
  // handed to the sealed frame inline with the page, so the frame still loads nothing from anywhere
  const KIT = {
    css: '/static/pagekit/kit.css', kit: '/static/pagekit/kit.js', spec: '/static/pagekit/spec.js',
    preact: '/static/vendor/pagekit/preact-htm.js', d3: '/static/vendor/pagekit/d3.min.js', three: '/static/vendor/pagekit/three.min.js',
    chart: '/static/vendor/pagekit/chart.umd.js', katex: '/static/vendor/katex/katex.min.js', katexAuto: '/static/vendor/katex/contrib/auto-render.min.js',
    katexCss: '/api/pagekit/katex.css',
  };
  const texts = new Map();
  const text = (url) => {
    if (!texts.has(url)) texts.set(url, fetch(url).then((r) => { if (!r.ok) throw new Error(`couldn't load ${url}`); return r.text(); }));
    return texts.get(url);
  };
  /** The libraries a page uses: named in <!-- uses: d3, katex --> or seen in its code. */
  function libsOf(html, spec) {
    const out = new Set();
    const named = /<!--\s*uses\s*:([^>]*)-->/i.exec(html) || /<meta[^>]+name=["']rb-uses["'][^>]+content=["']([^"']*)/i.exec(html);
    if (named) for (const w of named[1].split(/[\s,]+/)) { const k = w.toLowerCase().replace(/[^a-z0-9]/g, ''); if (k === 'threejs') out.add('three'); else if (k === 'chartjs') out.add('chart'); else if (['d3', 'three', 'chart', 'katex', 'preact', 'react'].includes(k)) out.add(k === 'react' ? 'preact' : k); }
    if (/\bd3\./.test(html)) out.add('d3');
    if (/\bTHREE\.|rb\.stage\(/.test(html)) out.add('three');
    if (/new\s+Chart\s*\(|rb\.chart\(/.test(html)) out.add('chart');
    if (/\bpreact\b|\bhtm\b|html`/.test(html)) out.add('preact');
    if (/rb-eq|rb\.label|katex|\$\$|\\\(|\\\[|\$[^$\n<>]{1,200}\$/.test(html)) out.add('katex');
    if (spec) { out.add('chart'); out.add('katex'); }
    return out;
  }
  const inlineScript = (code) => `<script>${String(code).replace(/<\/(script)/gi, '<\\/$1')}</script>`;
  const inlineStyle = (code) => `<style>${String(code).replace(/<\/(style)/gi, '<\\/$1')}</style>`;
  /** {html, kit}: the document to run and the kit to put before its own code. A spec becomes a whole page. */
  async function prepare(src) {
    const spec = isSpec(src);
    const html = spec
      ? `<!doctype html><html><head><meta charset="utf-8"><title>${specTitle(src).replace(/[<&]/g, '')}</title></head><body>`
        + `<script type="application/json" id="rb-spec">${String(src).replace(/</g, '\\u003c')}</script>`
        + '<script>RBSpec.render(RBSpec.parse(document.getElementById("rb-spec").textContent, {lenient: true}), document.body)</script></body></html>'
      : src;
    const libs = libsOf(html, spec);
    const parts = [text(KIT.css).then(inlineStyle)];
    if (libs.has('katex')) parts.push(text(KIT.katexCss).then(inlineStyle), text(KIT.katex).then(inlineScript), text(KIT.katexAuto).then(inlineScript));
    if (libs.has('preact')) parts.push(text(KIT.preact).then((c) => inlineScript(c) + inlineScript('window.preact = window.htmPreact;')));
    for (const k of ['d3', 'three', 'chart']) if (libs.has(k)) parts.push(text(KIT[k]).then(inlineScript));
    parts.push(text(KIT.kit).then(inlineScript));
    if (spec) parts.push(text(KIT.spec).then(inlineScript));
    // the page's style (static/looks.js: its own, else the default): after the kit, so its tokens win
    const LK = window.RBLooks, lookCss = LK ? LK.pageCSS(LK.lookOf('page', src)) : '';
    if (lookCss) parts.push(Promise.resolve(inlineStyle(lookCss)));
    const kit = (await Promise.all(parts)).join('');
    return { html, kit };
  }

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
        const src = e.source;
        prepare(f.src).then((p) => {
          // the frame may have been redrawn while the kit was being put together: send only to one still there
          const win = f.iframe.isConnected ? (f.iframe.contentWindow || src) : null;
          if (win) win.postMessage({ type: 'rb-page-load', html: p.html, kit: p.kit, token: t, theme: themeCSS() }, '*');
        }, (err) => f.onError && f.onError(String(err && err.message || err)));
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
  async function saveHtml(src) {
    const p = await prepare(src);
    let html = p.html;
    const meta = `<meta http-equiv="Content-Security-Policy" content="${SAVED_CSP}">` + themeCSS() + p.kit;
    const m = /<head[^>]*>/i.exec(html);
    html = m ? html.slice(0, m.index + m[0].length) + meta + html.slice(m.index + m[0].length)
      : /<html[^>]*>/i.test(html) ? html.replace(/<html[^>]*>/i, (x) => `${x}<head>${meta}</head>`)
        : `<!doctype html><html><head><meta charset="utf-8">${meta}</head><body>${html}</body></html>`;
    // dashes between words stay hyphens ("Dose-response", not "Doseresponse"), and no doubled hyphens where punctuation was
    const name = (titleOf(src).replace(/[\u2010-\u2015\u2212]/g, '-').replace(/[^\w\s-]/g, ' ').trim().replace(/\s+/g, '-')
      .replace(/-{2,}/g, '-').replace(/^-|-$/g, '').slice(0, 60) || 'page') + '.html';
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
    // a spec with one broken piece still shows (what couldn't be built is listed on it), and the AI is asked to fix
    // the rest in the background: a small model's slip costs a line, not the whole page
    let later = '';
    if (isSpec(src0)) {
      try { check(src0); } catch (e) {
        check(src0, true);
        // every piece that couldn't be built goes back to the AI at once (the strict check stops at the first)
        let all = [];
        try { all = (window.RBSpec.parse(String(src0).trim(), { lenient: true }).issues || []); } catch { all = []; }
        later = all.length > 1 ? `these parts couldn't be built: ${all.join('; ')}` : e.message;
      }
    }
    const original = later ? String(src0).trim() : check(src0);
    const wrap = el('div', { class: 'pg-wrap' });
    const err = el('div', { class: 'pg-err', hidden: true, role: 'status' });
    // a spec built in part already says so on the page (one quiet folded note): its background fix stays quiet too,
    // with no red banner beside it, whether the AI's fix works or not
    const st = { src: original, tried: new Set(), loadedAt: 0, quiet: !!later };
    wrap.__rbPage = st;

    const codeEl = () => { const box = wrap.closest('.md-visual'); return box && box.querySelector('.md-visual-code code'); };
    async function fix(message) {
      const B = window.RBBlocks;
      if (!B || st.tried.has(st.src)) return false;
      st.tried.add(st.src);
      if (!st.quiet) { err.hidden = false; err.replaceChildren(el('span', { text: 'Fixing the page…' })); }
      const fixed = await B.repair('page', st.src, message, wrap);
      let ok = '';
      try { ok = fixed ? check(fixed) : ''; } catch { try { ok = fixed && isSpec(fixed) ? check(fixed, true) : ''; } catch { ok = ''; } }
      if (!ok) { if (st.quiet) err.hidden = true; else showError(message, false); return false; }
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
        // as tall as the page, so it never scrolls inside itself (with a thick scrollbar on Windows): long pages
        // (5000 px) were stopped at 2400 and scrolled in their own frame; the chat scrolls instead
        onHeight: (h) => { ifr.style.height = `${Math.min(h, 20000)}px`; },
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
    if (later) setTimeout(() => fix(later), 0);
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
