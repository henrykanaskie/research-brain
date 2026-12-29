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
 * answer is still being written, half a document never runs: the block shows what is being written (how much,
 * which part, the code so far behind a disclosure) and, once enough has arrived, the page so far in the same kind
 * of sealed frame WITHOUT any of the page's own scripts (liveCard, below): its heading, controls and tiles appear
 * as they are written, and the working page takes its place when the answer is finished.
 * An error while a page of an answer just written starts is sent to the AI once to be fixed (static/blocks.js repair),
 * and the fixed page replaces it in the answer; any other error (a page of an older chat, the fixed page, or after you
 * click something) shows with a Fix it button.
 * A page that never came to life the last time it was started (an endless loop, which freezes the app with it) is not
 * started again by itself: its block says so and has a button (see "a page that hangs", below).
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
.pg-note{margin:6px 0 2px;font:12.5px/1.4 var(--sans,system-ui,sans-serif);color:var(--ink-2,#61676C)}
.pg-note[hidden]{display:none}
.pg-note button{font:inherit;color:inherit;background:none;border:1px solid currentColor;border-radius:3px;padding:2px 8px;margin-left:8px;cursor:pointer}
.pg-err.pg-off{color:var(--ink-2,#61676C);background:none;border:1px solid var(--rule,#D5D7D1)}
.pg-err button{font:inherit;color:inherit;background:none;border:1px solid currentColor;border-radius:3px;padding:2px 8px;cursor:pointer;flex:none}
.pg-big{position:fixed;inset:0;z-index:2100;display:flex;flex-direction:column;background:rgba(0,0,0,.45)}
.pg-big-card{margin:28px;flex:1;display:flex;flex-direction:column;min-height:0;background:var(--sheet,#F7F7F4);border:1px solid var(--rule,#D5D7D1);border-radius:6px;overflow:hidden;box-shadow:0 10px 40px rgba(0,0,0,.25)}
.pg-big-bar{display:flex;align-items:center;gap:6px;padding:6px 10px;border-bottom:1px solid var(--rule,#D5D7D1);font:13px var(--sans,system-ui,sans-serif);color:var(--ink-2,#61676C)}
.pg-big-bar .t{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pg-big-bar button{font:inherit;color:var(--ink,#15181B);background:none;border:0;padding:4px 8px;border-radius:4px;cursor:pointer}
.pg-big-bar button:hover{background:color-mix(in srgb,var(--ink,#15181B) 8%,transparent)}
.pg-big .pg-frame{flex:1;height:auto;border-radius:0}
@media (max-width:700px){.pg-big-card{margin:0;border-radius:0}}
.pg-live{margin:4px 0 10px}
.pg-live .md-visual-pending{margin:0 0 6px;height:auto;min-height:22px;flex-wrap:wrap;row-gap:0;white-space:normal;overflow:visible}
.pg-live .mvp-t{flex:none}
.pg-live-view{position:relative;border:1px solid var(--rule,#D5D7D1);border-radius:4px;overflow:hidden;background:var(--sheet,#F7F7F4);margin:0 0 6px}
.pg-live-view[hidden]{display:none}
.pg-live-frame{display:block;width:100%;height:120px;border:0;pointer-events:none;color-scheme:light dark;transition:height .25s ease}
.pg-live-tag{position:absolute;top:6px;right:8px;padding:1px 7px;border-radius:9px;font:500 11px/16px var(--sans,system-ui,sans-serif);color:var(--ink-2,#61676C);background:var(--sheet,#F7F7F4);border:1px solid var(--rule,#D5D7D1)}
.pg-live-code{font:12.5px/1.4 var(--sans,system-ui,sans-serif);color:var(--ink-2,#61676C)}
.pg-live-code summary{cursor:pointer;width:max-content;max-width:100%}
.pg-live-code pre{margin:4px 0 0;max-height:200px;overflow:auto;font:11.5px/1.45 var(--mono,ui-monospace,Menlo,monospace);white-space:pre-wrap;word-break:break-word;color:var(--ink,#15181B);background:var(--ground,#EEEFEB);border-radius:3px;padding:6px 8px}
@media (prefers-reduced-motion:reduce){.pg-live-frame{transition:none}}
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
  // "Pages may use the internet" (Settings, Permissions; app/pages_api.py): off unless the owner switched it on.
  // On, a page may load files over https and the frame gets the open policy; the three checks below are skipped.
  let NET = false;
  const netReady = fetch('/api/pages/settings').then((r) => (r.ok ? r.json() : null)).then((d) => { NET = !!(d && d.internet); }).catch(() => {});
  window.addEventListener('rb:page-settings', (e) => { NET = !!(e.detail && e.detail.internet); });
  function check(src, lenient) {
    const s = String(src || '').trim();
    if (!s) throw new Error('the page is empty');
    if (isSpec(s)) {  // a page spec (static/pagekit/spec.js): checked here, so a mistake goes back to the AI
      if (!window.RBSpec) throw new Error('page specs can\'t be read here');
      window.RBSpec.parse(s, lenient ? { lenient: true } : undefined);
      return s;
    }
    if (!/<[a-z!]/i.test(s)) throw new Error('it is not HTML: write one complete HTML document, or a JSON page spec');
    if (NET) { if (s.length > 1500000) throw new Error('the page is too large'); return s; }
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
    // the page's style (static/looks.js: its own, else the default): injected both after the kit AND at the end of
    // the page's head/body so switching Style visibly overrides any custom <style> block the AI wrote.
    const LK = window.RBLooks, lookCss = LK ? LK.pageCSS(LK.lookOf('page', src)) : '';
    const lookTag = lookCss ? inlineStyle(lookCss) : '';
    if (lookTag) parts.push(Promise.resolve(lookTag));
    const kit = (await Promise.all(parts)).join('');
    let outHtml = html;
    if (lookTag) {
      if (/<\/head\s*>/i.test(outHtml)) outHtml = outHtml.replace(/<\/head\s*>/i, lookTag + '</head>');
      else if (/<\/body\s*>/i.test(outHtml)) outHtml = outHtml.replace(/<\/body\s*>/i, lookTag + '</body>');
      else outHtml += lookTag;
    }
    return { html: outHtml, kit };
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

  // ---------- a page that hangs. A sealed frame runs in the app's own thread, so an endless loop in a page stops the whole
  // app, and did again each time its chat was opened. No code here can run while it does, so it is told by what is
  // left behind: a mark is kept in the browser's storage from the moment a page is handed to its frame until it
  // has answered for ALIVE_MS. A mark that is still there at a later start means it never got that far.
  const MARKS = 'rbpage.starting';   // {hash of the page: when it was started}
  const ALIVE_MS = 2000, START_MS = 6000;  // (a start is over, one way or the other, after START_MS)
  const starting = new Map();  // hash -> the tokens of this window's frames that are starting it
  const hashOf = (s) => {  // (cyrb53: tells pages apart, guards nothing)
    let a = 0xdeadbeef, b = 0x41c6ce57;
    for (let i = 0; i < s.length; i++) { const c = s.charCodeAt(i); a = Math.imul(a ^ c, 2654435761); b = Math.imul(b ^ c, 1597334677); }
    a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
    b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
    return ((b >>> 0) * 0x200000 + (a >>> 11)).toString(36);
  };
  const readMarks = () => { try { return JSON.parse(localStorage.getItem(MARKS)) || {}; } catch { return {}; } };
  const mark = (h, at) => {  // at 0: taken away
    const m = readMarks();
    if (at) m[h] = at; else delete m[h];
    const newest = Object.entries(m).sort((x, y) => y[1] - x[1]).slice(0, 200);
    try { localStorage.setItem(MARKS, JSON.stringify(Object.fromEntries(newest))); } catch { /* storage blocked: every page starts */ }
  };
  const ageOf = (h) => { const at = readMarks()[h]; return at ? Math.abs(Date.now() - at) : 0; };
  function watchStart(t, f) {
    const h = hashOf(f.src), mine = starting.get(h) || new Set();
    starting.set(h, mine.add(t));
    mark(h, Date.now());
    let first = 0;
    const over = () => {
      clearInterval(timer); f.onAlive = null;
      mine.delete(t);
    };
    const timer = setInterval(() => {
      // drawn again or closed meanwhile, and this window still runs: it did not hang
      if (!f.iframe.isConnected) { over(); if (!mine.size) mark(h, 0); return; }
      const win = f.iframe.contentWindow;
      if (win) win.postMessage({ type: 'rb-page-ping', token: t }, '*');
    }, 500);
    f.onAlive = () => {
      if (!first) first = performance.now();
      else if (performance.now() - first >= ALIVE_MS) { over(); mark(h, 0); }
    };
  }
  // a window that closes in the middle of a start was not stuck
  window.addEventListener('pagehide', () => { for (const [h, mine] of starting) if (mine.size && ageOf(h) < START_MS) mark(h, 0); });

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
        (f.prep ? f.prep(t) : prepare(f.src)).then((p) => {
          // the frame may have been redrawn while the kit was being put together: send only to one still there
          const win = f.iframe.isConnected ? (f.iframe.contentWindow || src) : null;
          if (win && f.starts) watchStart(t, f);
          if (win) win.postMessage({ type: 'rb-page-load', html: p.html, kit: p.kit, token: t, theme: themeCSS(), inspect: f.inspect === true }, '*');
        }, (err) => f.onError && f.onError(String(err && err.message || err)));
      }
      return;
    }
    const f = typeof d.token === 'string' ? frames.get(d.token) : null;
    if (!f || f.iframe.contentWindow !== e.source) return;  // not one of ours, or not the frame we gave it to
    if (d.type === 'rb-page-height' && Number.isFinite(d.height)) f.onHeight && f.onHeight(Math.max(40, Math.min(d.height, 20000)));
    else if (d.type === 'rb-page-error') f.onError && f.onError(String(d.message || 'error').slice(0, 500));
    else if (d.type === 'rb-page-ready') f.onReady && f.onReady();
    else if (d.type === 'rb-page-alive') f.onAlive && f.onAlive();
    else if (d.type === 'rb-page-escape') f.onEscape && f.onEscape();
    else if (d.type === 'rb-page-picture') { const w = f.onPicture; f.onPicture = null; if (w) w(typeof d.image === 'string' && d.image.startsWith('data:image/png;base64,') ? d.image : '', String(d.message || '')); }
    else if (d.type === 'rb-page-inspect') f.onInspect && f.onInspect((Array.isArray(d.findings) ? d.findings : []).filter((x) => typeof x === 'string' && x.trim()).slice(0, 8).map((x) => x.slice(0, 300)));
    else if (d.type === 'rb-page-rec-state') f.onRecState && f.onRecState(d);
    else if (d.type === 'rb-page-rec-done') f.onRecDone && f.onRecDone(d);
    else if (d.type === 'rb-page-rec-err') f.onRecErr && f.onRecErr(String(d.message || 'Recording failed'));
  });
  /** A sealed frame running src. hooks: onHeight(px), onError(msg), onReady(); starts: true for a page you see, whose
   *  start is watched (watchStart). Returns the iframe. */
  function frame(src, hooks = {}) {
    const t = token();
    const iframe = el('iframe', { class: 'pg-frame', sandbox: 'allow-scripts', src: NET ? '/pageframe?net=1' : '/pageframe', title: titleOf(src) || 'Interactive page',
      referrerpolicy: 'no-referrer', allow: '', loading: 'eager' });
    iframe.__rbToken = t;
    frames.set(t, { iframe, src, ...hooks });
    // forget it once it's gone from the page (checked lazily: no observer needed)
    const sweep = () => { for (const [k, f] of frames) if (!f.iframe.isConnected && f.placed) frames.delete(k); };
    setTimeout(() => { const f = frames.get(t); if (f) f.placed = true; sweep(); }, 0);
    return iframe;
  }

  // ---------- saving: an .html file that keeps running offline (the policy goes with it)
  const SAVED_CSP = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; font-src data:";
  // a page that loads files from the internet (only made with "Pages may use the internet" on) keeps doing so when saved
  const SAVED_NET_CSP = "default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' https: blob:; style-src 'unsafe-inline' https:; img-src data: blob: https:; media-src data: blob: https:; font-src data: https:; connect-src https:; worker-src blob:";
  async function saveHtml(src) {
    const p = await prepare(src);
    let html = p.html;
    const meta = `<meta http-equiv="Content-Security-Policy" content="${NET && /https:\/\//i.test(src) ? SAVED_NET_CSP : SAVED_CSP}">` + themeCSS() + p.kit;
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

  function saveVideoBlob(buf, mime, src) {
    const ext = /mp4/i.test(mime || '') ? '.mp4' : '.webm';
    const base = (titleOf(src).replace(/[\u2010-\u2015\u2212]/g, '-').replace(/[^\w\s-]/g, ' ').trim().replace(/\s+/g, '-')
      .replace(/-{2,}/g, '-').replace(/^-|-$/g, '').slice(0, 60) || 'animation');
    const url = URL.createObjectURL(new Blob([buf], { type: mime || 'video/webm' }));
    const a = el('a', { href: url, download: base + ext });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 6000);
  }

  function toggleRecord(iframe, src, btn) {
    const t = iframe && iframe.__rbToken;
    const entry = t && frames.get(t);
    const win = iframe && iframe.contentWindow;
    if (!entry || !win) return;
    if (entry._recording) {
      win.postMessage({ type: 'rb-page-rec-stop', token: t }, '*');
      if (btn) btn.textContent = 'Saving video…';
      return;
    }
    const resetBtn = () => {
      entry._recording = false;
      if (entry._recTimer) { clearInterval(entry._recTimer); entry._recTimer = null; }
      if (btn) { btn.textContent = 'Record video'; btn.style.color = ''; }
    };
    entry.onRecState = (d) => {
      if (d.recording) {
        entry._recording = true;
        const t0 = Date.now();
        if (btn) { btn.style.color = 'var(--red)'; btn.textContent = 'Stop & save (0s)'; }
        entry._recTimer = setInterval(() => {
          const s = Math.floor((Date.now() - t0) / 1000);
          if (btn && entry._recording) btn.textContent = `Stop & save (${s}s)`;
        }, 500);
      }
    };
    entry.onRecDone = (d) => {
      resetBtn();
      if (d && d.buf) {
        saveVideoBlob(d.buf, d.mime, src);
        if (window.__rb && window.__rb.toast) window.__rb.toast('Saved recorded video.', 'ok');
      }
    };
    entry.onRecErr = (msg) => {
      resetBtn();
      if (window.__rb && window.__rb.toast) window.__rb.toast(msg || 'Could not record video.', 'error');
    };
    win.postMessage({ type: 'rb-page-rec-start', token: t }, '*');
  }

  // ---------- Open larger: the page in a window-sized sheet (a fresh run of it: a browser reloads a frame that is
  // moved, and the chat panel is a size container, so the frame in the answer can't cover the window in place;
  // what you did in the small one doesn't carry over)
  let bigClose = null;
  function openLarger(src) {
    if (bigClose) bigClose();
    injectCSS();
    const ifr = frame(src, { starts: true, onEscape: () => close() });
    ifr.style.height = '100%';
    const close = () => { sheet.remove(); window.removeEventListener('keydown', onKey, true); bigClose = null; };
    const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); close(); } };
    const recBtn = el('button', { type: 'button', text: 'Record video', title: 'Record the live canvas animation to a video file',
      onclick: () => toggleRecord(ifr, src, recBtn) });
    const sheet = el('div', { class: 'pg-big', role: 'dialog', 'aria-modal': 'true', 'aria-label': titleOf(src) || 'Interactive page',
      onclick: (e) => { if (e.target === sheet) close(); } },
    el('div', { class: 'pg-big-card' },
      el('div', { class: 'pg-big-bar' }, el('span', { class: 't', text: titleOf(src) || 'Interactive page' }),
        recBtn,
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
    /** byYou: you pressed Fix it. By itself only for a page of an answer just written here. */
    async function fix(message, byYou) {
      const B = window.RBBlocks;
      if (!B || st.tried.has(st.src)) return false;
      if (!byYou && !B.justWrote(st.src)) { offer(message); return false; }
      const asking = st.src;
      st.tried.add(asking);
      if (!st.quiet) { err.hidden = false; err.replaceChildren(el('span', { text: 'Fixing the page…' })); }
      const fixed = await B.repair('page', st.src, message, wrap, byYou);
      if (fixed === null) { st.tried.delete(asking); offer(message); return false; }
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
      if (canFix) kids.push(el('button', { type: 'button', text: 'Fix it', title: 'Ask the AI to fix this page', onclick: () => fix(message, true) }));
      err.replaceChildren(...kids);
    }
    /** Not sent to the AI by itself: Fix it. A page that works but for a part of it says so quietly. */
    function offer(message) {
      if (!st.quiet) { showError(message, true); return; }
      note.hidden = false;
      note.replaceChildren(el('span', { text: 'Some parts of this page couldn’t be built.' }), el('button', { type: 'button', text: 'Fix it', title: 'Ask the AI to fix this page',
        onclick: async () => { note.textContent = 'Fixing the page…'; await fix(message, true); if (note.textContent === 'Fixing the page…') note.hidden = true; } }));
    }
    /** Its last start never ended (`age`: how long ago it was): not started by itself. One another window began just
     *  now may still end well, so that one is waited for. */
    function holdBack(age) {
      const wait = START_MS - age;
      const off = el('div', { class: 'pg-err pg-off', role: 'status' }, el('span', { text: wait > 0 ? 'Starting…'
        : 'This page did not finish starting last time, so it was not started again by itself. It may stop the app from answering.' }));
      if (wait > 0) setTimeout(() => { if (off.isConnected) load(); }, wait);
      else off.append(el('button', { type: 'button', text: 'Start it', onclick: () => load(true) }));
      show(off);
    }
    const show = (now) => {
      const old = wrap.querySelector('.pg-frame:not(.pg-twin), .pg-off');
      if (old) old.replaceWith(now); else wrap.prepend(now);
    };
    /** asked: you pressed Start it or Reload. */
    function load(asked) {
      const h = hashOf(st.src), age = ageOf(h), mine = starting.get(h);
      if (!asked && age && !(mine && mine.size && age < START_MS)) { holdBack(age); return; }
      const ifr = frame(st.src, {
        starts: true,
        // as tall as the page, so it never scrolls inside itself (with a thick scrollbar on Windows): long pages
        // (5000 px) were stopped at 2400 and scrolled in their own frame; the chat scrolls instead
        onHeight: (h) => { ifr.style.height = `${Math.min(h, 20000)}px`; },
        onReady: () => { st.loadedAt = performance.now(); ifr.style.minHeight = ''; },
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
      // a page shown while it was written (liveCard): the working page starts at that height, so the answer
      // doesn't shrink to a strip and grow again as it takes the preview's place
      const h0 = liveHeight();
      if (h0) ifr.style.minHeight = `${h0}px`;
      err.hidden = true;
      show(ifr);
    }
    // A look at the page as it is drawn, once, for a page in an answer that has just been written (the owner,
    // 2026-12-15, on pages: "it really isn't super outstanding right now"; the AI writes a page without ever seeing
    // it run). A copy of the page runs out of sight in a frame of the same width, and the frame's own reporter
    // (app/pages_api.py look) says what a person would see at a glance: nothing drawn on a canvas, "NaN" where a
    // number belongs, a page wider than its room, a slider that changes nothing, an error it logged. Those go to
    // the AI once, as an error does, and the better page takes this one's place. The page you see is never touched
    // by the look itself (its sliders are moved in the copy).
    wrap.__rbLook = () => st.look || (st.look = new Promise((resolve) => {
      const shown = wrap.querySelector('.pg-frame');
      if (!shown || !err.hidden || st.tried.has(st.src) || !window.RBBlocks.justWrote(st.src)) { resolve(null); return; }
      const src = st.src;
      let over = false;
      const twin = frame(src, {
        inspect: true,
        onInspect: (findings) => end(findings),
        onError: () => end(null),   // (an error is the visible page's to report and fix)
      });
      const end = async (findings) => {
        if (over) return;
        over = true; clearTimeout(timer); twin.remove();
        wrap.__rbFound = findings || [];
        if (!findings || !findings.length || st.src !== src || !wrap.isConnected) { resolve(findings || []); return; }
        st.quiet = true;   // (the page works: nothing red beside it while the AI improves it)
        note.hidden = false; note.textContent = 'Looking the page over and improving it…';
        const ok = await fix(`The page runs, but looking at it as it is drawn found ${findings.length === 1 ? 'this' : 'these'}: ${findings.map((f, i) => `(${i + 1}) ${f}`).join('; ')}. Fix ${findings.length === 1 ? 'it' : 'them'} and return the whole page; keep everything else as it is.`);
        if (!note.querySelector('button')) note.hidden = true;
        wrap.__rbImproved = ok;
        resolve(findings);
      };
      const timer = setTimeout(() => end(null), 15000);
      Object.assign(twin.style, { position: 'absolute', left: '0', top: '0', width: `${shown.clientWidth || 600}px`, height: `${Math.max(300, Math.min(shown.clientHeight || 600, 2400))}px`,
        opacity: '0', pointerEvents: 'none', zIndex: '-1' });
      twin.setAttribute('aria-hidden', 'true'); twin.tabIndex = -1; twin.classList.add('pg-twin');
      wrap.append(twin);
    }));
    wrap.__rbReload = () => { st.loadedAt = 0; load(true); };
    load();
    const note = el('div', { class: 'pg-note', hidden: true, role: 'status' });
    wrap.append(err, note);
    if (later) setTimeout(() => fix(later), 0);
    return wrap;
  }
  // ---------- a page being written (the answer is still streaming)
  // What the user sees instead of a bare timer: one line saying how far it has got and which part is being
  // written, the code so far behind a disclosure, and the page so far in a sealed frame. The frame is the same
  // /pageframe as a finished page (sandbox="allow-scripts" only, its own no-network policy, app/pages_api.py),
  // and it gets LESS than a finished page does: the kit, and the document's markup with every <script> of the
  // page's own taken out (and it is put in with innerHTML, which never runs scripts). So half-written code never
  // runs, and nothing a preview holds can do more than the finished page could.
  const LIVE_MIN = 160;        // characters of body markup before a preview is worth showing
  const LIVE_EVERY = 350;      // ms between preview updates
  const kb = (n) => (n < 1024 ? `${n} B` : `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB`);
  /** {title, css, body, stage} of a document that is still being written. No script survives. */
  function liveParts(src) {
    let s = String(src || '');
    const low = s.toLowerCase();
    const inScript = low.lastIndexOf('<script') > low.lastIndexOf('</script');
    const closed = /<\/html\s*>\s*$/i.test(s);
    const tm = /<title[^>]*>([^<]{1,120})<\/title>/i.exec(s);
    s = s.replace(/<script\b[\s\S]*?<\/script\s*>/gi, '').replace(/<script\b[\s\S]*$/i, '');
    let css = '';
    s = s.replace(/<style\b[^>]*>([\s\S]*?)<\/style\s*>/gi, (_, c) => { css += c + '\n'; return ''; }).replace(/<style\b[\s\S]*$/i, '');
    s = s.replace(/<!--[\s\S]*?-->/g, '').replace(/<!--[\s\S]*$/, '');
    s = s.replace(/<[^>]*$/, '').replace(/&[#\w]*$/, '');  // a tag or an entity cut off at the end
    // code in an attribute (onclick="...", href="javascript:...") is code of the page's own too: taken out
    s = s.replace(/<[a-z][^>]*>/gi, (tag) => tag.replace(/\s+on[a-z]+\s*=\s*("[^"]*"|'[^']*'|[^\s>]*)/gi, '')
      .replace(/\s+(href|src|action|formaction|xlink:href)\s*=\s*("\s*javascript:[^"]*"|'\s*javascript:[^']*'|javascript:[^\s>]*)/gi, ''));
    const b = /<body[^>]*>/i.exec(s);
    let body = b ? s.slice(b.index + b[0].length) : /<\/head\s*>/i.test(s) ? s.replace(/^[\s\S]*<\/head\s*>/i, '')
      : /<head[\s>]/i.test(s) ? '' : s.replace(/<!doctype[^>]*>/i, '').replace(/<html[^>]*>/i, '');
    body = body.replace(/<\/(body|html)\s*>/gi, '')
      .replace(/<\/?(meta|link|base|iframe|object|embed|form|title)\b[^>]*>/gi, '');
    // maths still open at the end ("$\alpha \Delta") would show as raw TeX until it closes: held back
    const dollars = (body.match(/\$/g) || []).length;
    if (dollars % 2) body = body.slice(0, body.lastIndexOf('$'));
    const h1 = /<h1[^>]*>([\s\S]*?)<\/h1>/i.exec(body);
    const title = (tm ? tm[1] : h1 ? h1[1].replace(/<[^>]*>/g, '') : '').replace(/\s+/g, ' ').trim();
    const stage = closed ? 'done' : inScript ? 'code' : body.trim() ? 'layout' : 'start';
    return { title, css, body, stage };
  }
  const LIVE_SAYS = { start: 'starting', layout: 'laying out the page', code: 'writing its code', done: 'finishing' };
  // the updater that runs inside the preview frame: it takes markup from its parent only, with the frame's token
  const LIVE_UPDATER = `(function () { var T = %TOKEN%, css = null;
  window.addEventListener('message', function (e) {
    var d = e.data;
    if (e.source !== window.parent || !d || d.type !== 'rb-page-preview' || d.token !== T) return;
    if (!css) {
      // drawn again as it grows: nothing rises, fades or pulses each time, and it can't be clicked yet
      var still = document.createElement('style');
      still.textContent = '*,*::before,*::after{animation:none!important;transition:none!important}body{pointer-events:none}';
      document.head.appendChild(still);
      css = document.createElement('style'); document.head.appendChild(css);
    }
    if (css.textContent !== d.css) css.textContent = String(d.css || '');
    var b = document.body; if (!b) return;
    b.innerHTML = String(d.body || '');
    try { if (window.rb && window.rb.math) window.rb.math(b); } catch (err) {}
  });
})();`;
  const LIVE_SHELL = '<!doctype html><html><head><meta charset="utf-8"><title>The page so far</title></head><body><!-- uses: katex --></body></html>';
  let liveSeen = { h: 0, at: 0 };
  /** The height of the page shown while it was written, for the working page that replaces it (once, and only
   *  just after). */
  function liveHeight() {
    const ok = liveSeen.h > 0 && performance.now() - liveSeen.at < 4000;
    const h = ok ? liveSeen.h : 0;
    liveSeen = { h: 0, at: 0 };
    return h;
  }
  /** The block shown for a page that is being written. `card.__rbLive.update(src, closed)` brings it up to date
   *  in place (static/app.js paintLiveMD calls liveKeep), so the preview frame is made once and never reloads. */
  function liveCard(src0) {
    injectCSS();
    const dots = el('span', { class: 'mvp-dots', 'aria-hidden': 'true' }, el('i'), el('i'), el('i'));
    const label = el('span', { class: 'mvp-t', text: 'Building interactive page…' });
    const count = el('span', { class: 'mvp-n' });
    const head = el('div', { class: 'md-visual-pending', role: 'status' }, dots, label, count);
    const tag = el('span', { class: 'pg-live-tag', text: 'Preview: it works when finished' });
    const view = el('div', { class: 'pg-live-view', hidden: true }, tag);
    const pre = el('pre');
    const code = el('details', { class: 'pg-live-code' }, el('summary', { text: 'Code so far' }), pre);
    const after = el('div', { class: 'pg-live-after' });
    const card = el('div', { class: 'pg-live' }, head, view, code);
    const wrap = el('div', { class: 'pg-live-wrap' }, card, after);
    const L = { src: '', prefix: null, updates: 0, frame: null, tok: '', ready: false, sent: '', timer: 0, lastSent: 0, after: '' };
    const showCode = () => { if (code.open) { pre.textContent = L.src; pre.scrollTop = pre.scrollHeight; } };
    code.addEventListener('toggle', showCode);
    function send() {
      L.timer = 0;
      if (!L.frame || !L.ready || !L.frame.isConnected) return;
      const p = liveParts(L.src), key = p.css + '\u0000' + p.body;
      if (key === L.sent) return;
      L.sent = key; L.lastSent = performance.now();
      const win = L.frame.contentWindow;
      if (win) win.postMessage({ type: 'rb-page-preview', token: L.tok, css: p.css, body: p.body }, '*');
    }
    function preview(p) {
      if (!L.frame) {
        if (p.body.length < LIVE_MIN || !/<(h1|main|section|div|p)\b/i.test(p.body)) return;
        L.tok = token();
        L.frame = el('iframe', { class: 'pg-live-frame', sandbox: 'allow-scripts', src: '/pageframe', title: 'The page so far',
          referrerpolicy: 'no-referrer', allow: '', loading: 'eager', tabindex: '-1', 'aria-hidden': 'true' });
        const t = L.tok;
        frames.set(t, { iframe: L.frame, src: '',
          prep: async () => ({ html: LIVE_SHELL, kit: (await prepare(LIVE_SHELL)).kit + inlineScript(LIVE_UPDATER.replace('%TOKEN%', JSON.stringify(t))) }),
          onHeight: (h) => { const px = Math.min(h, 4000); L.frame.style.height = `${px}px`; liveSeen = { h: px, at: performance.now() }; },
          onReady: () => { L.ready = true; send(); } });
        setTimeout(() => { const f = frames.get(t); if (f) f.placed = true; }, 0);
        view.prepend(L.frame);
        view.hidden = false;
        return;
      }
      if (L.timer) return;
      L.timer = setTimeout(send, Math.max(0, LIVE_EVERY - (performance.now() - L.lastSent)));
    }
    L.update = (src, closed, kept) => {
      L.src = String(src || '');
      const p = liveParts(L.src);
      const lines = L.src.split('\n').filter((l) => l.trim()).length;
      count.textContent = lines > 2 ? `${lines} lines so far, ${kb(L.src.length)}: ${closed ? 'written, it starts when the answer is finished' : LIVE_SAYS[p.stage]}` : '';
      showCode();
      if (liveSeen.h) liveSeen.at = performance.now();
      // the frame is made only for a card that is being kept up to date in place: one that is drawn again on
      // every repaint (a block the page can't follow in place) would load a new frame each time
      if (kept) { L.updates++; preview(p); }
    };
    wrap.__rbLive = L;
    L.update(src0, false, false);
    return wrap;
  }
  const FENCE_PAGE = /(^|\n)[ \t]*(`{3,})page[ \t]*\n/;
  /** The live answer in `root` shows a page being written and `md` (the answer so far) only adds to that page,
   *  or to the words after it: brought up to date in place, true. False: draw the answer as usual. */
  function liveKeep(root, md) {
    const wrap = root && root.querySelector ? root.querySelector(':scope > .pg-live-wrap') : null;
    const L = wrap && wrap.__rbLive;
    if (!L) return false;
    const s = String(md || '');
    if (L.prefix == null) {
      const m = FENCE_PAGE.exec(s);
      if (!m) return false;
      L.prefix = s.slice(0, m.index + m[0].length);
      L.ticks = m[2];
    }
    if (!s.startsWith(L.prefix)) return false;
    const rest = s.slice(L.prefix.length);
    const close = new RegExp('(^|\\n)[ \\t]*' + L.ticks + '`*[ \\t]*(\\n|$)').exec(rest);
    const src = close ? rest.slice(0, close.index) : rest;
    const after = close ? rest.slice(close.index + close[0].length) : '';
    if (/(^|\n)[ \t]*(`{3,}|~{3,})/.test(after)) return false;  // another block after it: the usual way
    L.update(src, !!close, true);
    if (after !== L.after) {
      L.after = after;
      const rb = window.__rb, box = wrap.querySelector('.pg-live-after');
      if (after.trim() && rb && rb.partialMD) { box.className = 'pg-live-after md'; box.innerHTML = rb.partialMD(after); } else box.replaceChildren();
    }
    return true;
  }

  const stateOf = (fig) => { const w = fig && fig.querySelector('.pg-wrap'); return w && w.__rbPage; };
  const current = (src, fig) => { const s = stateOf(fig); return (s && s.src) || src; };

  window.RBBlocks.register('page', {
    label: 'interactive page',
    draw: async (src, ctx) => { await netReady; return draw(src, ctx); },  // (the internet setting is known before a page is checked)
    save: [
      { label: 'Open larger', run: (src, fig) => openLarger(current(src, fig)) },
      { label: 'Record video', run: (src, fig, btn) => {
        const ifr = fig && fig.querySelector('iframe.pg-frame');
        if (ifr) toggleRecord(ifr, current(src, fig), btn);
        else if (window.__rb && window.__rb.toast) window.__rb.toast('Start the page first, then record it.');
      } },
      { label: 'Save as .html', run: (src, fig) => saveHtml(current(src, fig)) },
      { label: 'Reload', run: (src, fig) => { const w = fig && fig.querySelector('.pg-wrap'); if (w && w.__rbReload) w.__rbReload(); } },
    ],
  });
  // after an answer is written: each page in it is looked over once it has drawn
  window.addEventListener('rb:ai-done', () => {
    const msgs = document.querySelectorAll('#chat-log .msg.assistant');
    const last = msgs[msgs.length - 1];
    if (!last) return;
    setTimeout(() => { for (const w of last.querySelectorAll('.pg-wrap')) if (w.__rbLook && w.isConnected) w.__rbLook(); }, STARTUP_MS + 500);
  });
  /** A PNG (data URL) of a page as it stands now, drawn by the page itself (app/pages_api.py shoot). */
  function picture(wrap) {
    return new Promise((resolve, reject) => {
      const ifr = wrap && wrap.querySelector('.pg-frame:not(.pg-twin)');
      let hit = null;
      for (const [t, f] of frames) if (f.iframe === ifr) hit = [t, f];
      if (!hit || !ifr.contentWindow) { reject(new Error('the page is not showing')); return; }
      const timer = setTimeout(() => { hit[1].onPicture = null; reject(new Error('the page did not answer')); }, 12000);
      hit[1].onPicture = (image, message) => { clearTimeout(timer); if (image) resolve(image); else reject(new Error(message || 'the page could not be drawn as a picture')); };
      ifr.contentWindow.postMessage({ type: 'rb-page-shoot', token: hit[0] }, '*');
    });
  }
  window.RBPages = { check, picture, themeCSS, saveHtml, openLarger, liveCard, liveKeep, liveParts };
})();
