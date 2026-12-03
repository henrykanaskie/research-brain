/* research_brain: Find (Cmd/Ctrl+F) in the chat, the open note and the PDF viewer.
 *
 * The Mac and Windows windows (pywebview) have no find bar of their own, and a browser's find can't see a PDF page
 * that isn't drawn yet, so the app has its own:
 *   App, chat open           the conversation: your messages and the answers, with tables, code, math (as shown,
 *                            and as its LaTeX or readable text, static/copytext.js), figure captions and sources
 *   App, note panel focused  the open note (or the note panel when the chat is closed)
 *   App, nothing open        the map: Cmd/Ctrl+F puts the cursor in the library search (the same as /); pressed
 *                            again there, the browser's own find (in a browser tab)
 *   A dialog open            the browser's own find (nothing is taken)
 *   PDF viewer               every page of the PDF (its text, drawn or not) and the side panel's open tab
 * Enter / Shift+Enter or Cmd/Ctrl+G / Shift+Cmd/Ctrl+G step through the matches; Esc closes the bar (before the
 * chat or anything under it), clears the marks and puts the cursor back where it was.
 *
 * Matches are painted with the CSS Custom Highlight API (no change to the page's DOM, so the chat's block-by-block
 * redraw of a streaming answer, static/app.js paintLiveMD, is untouched); without it, <mark> elements are wrapped in
 * and taken out again around each search. Matches update as you type and as an answer streams in, keeping the one
 * you're on. Stepping to a match stops the chat following a streaming answer (as a scroll of yours would), so the
 * match stays in view; while you only watch, the bar never scrolls the chat.
 *
 * The viewer gives the bar its pages through window.__rbViewerFind (static/viewer.html).
 * RB.findbar: open(opts) / close() / next() / prev() / isOpen() / state()
 */
(() => {
  'use strict';
  const RB = (window.RB = window.RB || {});
  if (RB.findbar) return;

  const isMac = /Mac|iPhone|iPad|iPod/.test(navigator.platform || navigator.userAgent || '');
  const useHL = () => !window.__rbFindNoHighlightAPI && typeof CSS !== 'undefined' && !!CSS.highlights && typeof Highlight === 'function';
  const MAX_PAINT = 5000;  // matches painted at most (all are counted)
  const $ = (s, r) => (r || document).querySelector(s);

  // ------------------------------------------------------------------ text, folded for matching
  // one character in, at most one out, so every matched character points back at the page's text: case (unless
  // Match case), Unicode minus and dashes to "-", curly quotes to straight, any white space to one space
  const FOLD = { '\u2212': '-', '\u2010': '-', '\u2011': '-', '\u2012': '-', '\u2013': '-', '\u2014': '-',
    '\u2018': "'", '\u2019': "'", '\u201C': '"', '\u201D': '"', '\u00A0': ' ' };
  const ZW = /[\u200B-\u200D\u2060\uFEFF\u00AD]/;  // KaTeX's struts, soft hyphens: skipped
  const SPACE = /\s/;
  const HARD = '\u0001';  // between blocks (paragraphs, cells, list items): no match runs across one
  function fold(c, mc) {
    if (FOLD[c]) c = FOLD[c];
    if (SPACE.test(c)) return ' ';
    if (!mc) { const l = c.toLowerCase(); if (l.length === 1) c = l; }
    return c;
  }
  function foldQuery(q, mc) {
    let out = '', sp = false;
    for (const ch of String(q || '')) {
      if (ZW.test(ch)) continue;
      const c = fold(ch, mc);
      if (c === ' ') { if (sp) continue; sp = true; } else sp = false;
      out += c;
    }
    return out;
  }

  /** A run of text as matched: s (folded), pos[i] (the raw offset of s[i], -1 for a break put in), segs (the text
   *  nodes, by raw start), alts (math: its LaTeX and readable text, matched as a whole). */
  function Builder(mc) {
    const out = [], pos = [], segs = [], alts = [];
    let raw = 0, sp = true;
    return {
      get len() { return out.length; },
      text(node, t) {
        segs.push({ node, start: raw, end: raw + t.length });
        for (let i = 0; i < t.length; i++) {
          const ch = t[i];
          if (ZW.test(ch)) continue;
          const c = fold(ch, mc);
          if (c === ' ') { if (sp) continue; sp = true; } else sp = false;
          out.push(c); pos.push(raw + i);
        }
        raw += t.length;
      },
      brk(hard) {
        if (hard) { if (out.length && out[out.length - 1] !== HARD) { out.push(HARD); pos.push(-1); } sp = true; }
        else if (!sp) { out.push(' '); pos.push(-1); sp = true; }
      },
      alt(el, words, a, b) { alts.push({ el, words, a, b }); },
      done(key) { return { key, s: out.join(''), pos, segs, alts }; },
    };
  }

  // what isn't searched: hidden math markup (its LaTeX is matched through alts), the AI's name and "You" above each
  // message, its Copy / Read buttons, other buttons (Copy and Run on code), form fields, the bar itself
  const SKIP = 'script, style, template, noscript, textarea, input, select, option, .katex-mathml, .rbf-bar, .msg-role, .machine-head, .msg-act, .endOfContent, '
    + 'button:not(.src):not(.psg):not(.cs-title)';
  const BLOCK = new Set(['P', 'DIV', 'LI', 'UL', 'OL', 'TD', 'TH', 'TR', 'TABLE', 'THEAD', 'TBODY', 'PRE', 'BLOCKQUOTE', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6',
    'FIGURE', 'FIGCAPTION', 'SECTION', 'ARTICLE', 'ASIDE', 'HEADER', 'FOOTER', 'DETAILS', 'SUMMARY', 'DL', 'DT', 'DD', 'HR']);
  const ROW = (c) => c.classList.contains('psg') || c.classList.contains('src');  // a source or passage: its own line
  const texOf = (k) => { const a = k.querySelector('annotation[encoding="application/x-tex"]'); return a ? a.textContent : ''; };
  function mathWords(tex) {
    if (!tex) return '';
    let readable = '';
    try { readable = window.RBTitle && window.RBTitle.mathText ? window.RBTitle.mathText(tex) : ''; } catch { readable = ''; }
    return tex + HARD + readable;
  }
  function walkDom(node, B, opts) {
    for (let c = node.firstChild; c; c = c.nextSibling) {
      if (c.nodeType === 3) { if (c.nodeValue) B.text(c, c.nodeValue); continue; }
      if (c.nodeType !== 1) continue;
      if (c.hidden || c.matches(SKIP)) continue;
      const tag = c.tagName;
      if (tag === 'BR') { B.brk(!opts.pdf); continue; }
      const block = !opts.pdf && (BLOCK.has(tag) || ROW(c));
      if (block) B.brk(true);
      if (c.classList.contains('katex')) {
        const a = B.len;
        walkDom(c, B, opts);
        B.alt(c, mathWords(texOf(c)), a, B.len);
      } else walkDom(c, B, opts);
      if (block) B.brk(true);
    }
  }
  /** a PDF page's text from PDF.js (getTextContent items), built as its text layer will be: each item's text in
   *  order, a line end as a space */
  function pdfDoc(items, mc, key) {
    const B = Builder(mc);
    for (const [str, eol] of items) { if (str) B.text(null, str); if (eol) B.brk(false); }
    return B.done(key);
  }
  function domDoc(el, mc, opts) {
    const B = Builder(mc);
    if (el.nodeType === 3) B.text(el, el.nodeValue || '');
    else walkDom(el, B, opts || {});
    return B.done(el);
  }
  /** [a, b) of every match of q in doc (and math matched only by its LaTeX or readable text, as a whole) */
  function matchDoc(doc, q, mc) {
    const out = [];
    if (!q) return out;
    for (let i = doc.s.indexOf(q); i >= 0; i = doc.s.indexOf(q, i + q.length)) out.push({ a: i, b: i + q.length });
    if (doc.alts.length) {
      let extra = false;
      for (const al of doc.alts) {
        if (!al.words) continue;
        if (out.some((m) => m.a < al.b && m.b > al.a)) continue;  // already matched as shown
        if (foldQuery(al.words, mc).includes(q)) { out.push({ a: al.a, b: Math.max(al.a, al.b), el: al.el }); extra = true; }
      }
      if (extra) out.sort((x, y) => x.a - y.a);
    }
    return out;
  }
  // a match's place in the page's text nodes
  function rawAt(doc, i, dir) {
    for (; i >= 0 && i < doc.pos.length; i += dir) if (doc.pos[i] >= 0) return doc.pos[i];
    return -1;
  }
  function segAt(doc, raw) {
    let lo = 0, hi = doc.segs.length - 1;
    while (lo <= hi) {
      const m = (lo + hi) >> 1, s = doc.segs[m];
      if (raw < s.start) hi = m - 1; else if (raw >= s.end) lo = m + 1; else return s;
    }
    return null;
  }
  function rangeIn(doc, m) {
    try {
      if (m.el) {
        if (!m.el.isConnected) return null;
        const r = document.createRange();
        r.selectNodeContents(m.el.querySelector('.katex-html') || m.el);
        return r;
      }
      const ra = rawAt(doc, m.a, 1), rb = rawAt(doc, m.b - 1, -1);
      if (ra < 0 || rb < 0) return null;
      const sa = segAt(doc, ra), sb = segAt(doc, rb);
      if (!sa || !sb || !sa.node || !sa.node.isConnected || !sb.node.isConnected) return null;
      const r = document.createRange();
      r.setStart(sa.node, ra - sa.start);
      r.setEnd(sb.node, rb + 1 - sb.start);
      return r;
    } catch { return null; }
  }
  /** the text-node pieces of a match: [{node, from, to}] */
  function piecesOf(doc, m) {
    const ra = rawAt(doc, m.a, 1), rb = rawAt(doc, m.b - 1, -1) + 1;
    const out = [];
    if (ra < 0 || rb <= ra) return out;
    for (const s of doc.segs) {
      if (s.end <= ra || s.start >= rb || !s.node) continue;
      out.push({ node: s.node, from: Math.max(ra, s.start) - s.start, to: Math.min(rb, s.end) - s.start });
    }
    return out;
  }

  // ------------------------------------------------------------------ sources of text
  /** Text in the page (the chat log, a note, the viewer's side panel): one doc per child of the root, rebuilt only
   *  when that child changes (a streaming answer redraws only its own message). */
  function DomSource(opts) {
    let root = null, mo = null;
    const cache = new Map();  // child -> {mc, doc}
    const dirty = new Set();
    let onChange = null;
    const top = (n) => { while (n && n.parentNode !== root) n = n.parentNode; return n; };
    function watch(r) {
      if (mo) mo.disconnect();
      cache.clear(); dirty.clear();
      root = r;
      if (!r) return;
      mo = new MutationObserver((recs) => {
        let any = false;
        for (const rec of recs) {
          any = true;
          if (rec.target === root) {
            // a message put in or taken out (a whole redraw reuses some): neither keeps what was read of it before
            for (const n of rec.addedNodes) dirty.add(n);
            for (const n of rec.removedNodes) cache.delete(n);
            continue;
          }
          const t = top(rec.target);
          if (t) dirty.add(t);
          else cache.clear();  // a change in something already taken out: which message it was is unknown, so all are read again
        }
        if (any && onChange) onChange();
      });
      mo.observe(r, { childList: true, subtree: true, characterData: true });
    }
    const src = {
      kind: 'dom',
      label: opts.label,
      root: () => root,
      start(cb) { onChange = cb; watch(opts.root()); },
      stop() { onChange = null; if (mo) mo.disconnect(); mo = null; root = null; cache.clear(); dirty.clear(); },
      pause() { if (mo) mo.takeRecords(); },
      forget() { cache.clear(); dirty.clear(); },
      find(q, mc) {
        const r = opts.root();
        if (r !== root) watch(r);
        if (!root || !root.isConnected) return [];
        const out = [];
        for (const child of root.childNodes) {
          if (child.nodeType === 1 && (child.hidden || child.matches(SKIP))) continue;
          if (child.nodeType !== 1 && child.nodeType !== 3) continue;
          let hit = cache.get(child);
          if (!hit || hit.mc !== mc || dirty.has(child)) {
            hit = { mc, doc: domDoc(child, mc) };
            cache.set(child, hit);
            dirty.delete(child);
          }
          matchDoc(hit.doc, q, mc).forEach((m, k) => out.push(Object.assign(m, { src, doc: hit.doc, k })));
        }
        return out;
      },
      range: (m) => rangeIn(m.doc, m),
      afterView(m) {
        const sc = scrollerOf(m.doc.key.nodeType === 1 ? m.doc.key : m.doc.key.parentElement);
        if (!sc) return true;
        const top = sc.getBoundingClientRect().top;
        const k = m.doc.key.nodeType === 1 ? m.doc.key : null;
        if (k && k.getBoundingClientRect().bottom <= top) return false;
        const r = src.range(m);
        return !r || r.getBoundingClientRect().bottom > top;
      },
      async show(m) { const r = rng(m); if (r) openAround(r); return r; },
      pieces: (m) => piecesOf(m.doc, m),
      beforeScroll: opts.beforeScroll,
    };
    return src;
  }

  /** The PDF's pages, through the viewer (static/viewer.html window.__rbViewerFind): every page's text from PDF.js,
   *  so a page not drawn yet is searched too; a match on it is marked once you go there and it's drawn. */
  function PdfSource(V) {
    const texts = new Map();  // page -> items
    let layerDocs = new WeakMap();  // text layer -> {mc, doc}
    let mo = null, onChange = null;
    const src = {
      kind: 'pdf',
      start(cb) {
        onChange = cb;
        const el = V.pagesEl();
        if (el) {
          mo = new MutationObserver((recs) => {
            // a page drawn (scrolled to, or zoomed): its matches can be marked now
            if (recs.some((r) => [...r.addedNodes].some((n) => n.nodeType === 1 && (n.classList.contains('textLayer') || n.querySelector && n.querySelector('.textLayer'))))) onChange && onChange('paint');
          });
          mo.observe(el, { childList: true, subtree: true });
        }
      },
      stop() { onChange = null; if (mo) mo.disconnect(); mo = null; },
      pause() { if (mo) mo.takeRecords(); },
      forget() { layerDocs = new WeakMap(); },  // marks put in or taken out: the layers' text nodes changed
      async find(q, mc, alive) {
        const n = V.count();
        const out = [];
        for (let p = 1; p <= n; p++) {
          let items = texts.get(p);
          if (!items) {
            try { items = await V.text(p); } catch { items = []; }
            texts.set(p, items);
            if (!alive()) return null;
          }
          matchDoc(pdfDoc(items, mc, p), q, mc).forEach((m, k) => out.push(Object.assign(m, { src, page: p, k, q, mc })));
        }
        return out;
      },
      layerDoc(tl, mc) {
        let hit = layerDocs.get(tl);
        if (!hit || hit.mc !== mc || hit.n !== tl.childNodes.length) { hit = { mc, n: tl.childNodes.length, doc: domDoc(tl, mc, { pdf: true }) }; layerDocs.set(tl, hit); }
        return hit.doc;
      },
      /** the match in the drawn page's text layer (the same text as PDF.js gave, so the k-th match is the same one) */
      locate(m) {
        const tl = V.layer(m.page);
        if (!tl) return null;
        const doc = src.layerDoc(tl, m.mc);
        const key = m.mc + '\u0000' + m.q;
        if (doc.mkey !== key) { doc.mkey = key; doc.ms = matchDoc(doc, m.q, m.mc); }
        const ms = doc.ms;
        const hit = ms[m.k] || ms.find((x) => x.a >= m.a) || null;
        return hit ? { doc, m: hit } : null;
      },
      range(m) {
        const l = src.locate(m);
        return l ? rangeIn(l.doc, l.m) : null;
      },
      afterView: (m) => m.page >= V.current(),
      async show(m) {
        await V.show(m.page);
        return rng(m);
      },
      pieces(m) { const l = src.locate(m); return l ? piecesOf(l.doc, l.m) : []; },
    };
    return src;
  }

  /** a match's range: around its marks when they're in (no Highlight API), else from its source */
  function rng(m) {
    if (m.marks && m.marks.length) {
      if (!m.marks[0].isConnected) return null;
      const r = document.createRange();
      r.setStartBefore(m.marks[0]); r.setEndAfter(m.marks[m.marks.length - 1]);
      return r;
    }
    return m.src.range(m);
  }

  // ------------------------------------------------------------------ scrolling a match into view
  function scrollerOf(el) {
    for (let p = el; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
      if (p.scrollHeight > p.clientHeight + 1) {
        const oy = getComputedStyle(p).overflowY;
        if (oy === 'auto' || oy === 'scroll' || oy === 'overlay') return p;
      }
    }
    return document.scrollingElement || document.documentElement;
  }
  /** a match inside a closed <details> (or one hidden until its section opens): opened */
  function openAround(r) {
    let el = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement;
    for (; el; el = el.parentElement) if (el.tagName === 'DETAILS' && !el.open) el.open = true;
  }
  function rectOf(r) {
    const b = r.getBoundingClientRect();
    if (b.width || b.height) return b;
    const el = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement;
    return el ? el.getBoundingClientRect() : b;
  }
  /** the match centred in its scrolling box when it isn't already in view (and in a table, code or wide equation
   *  that scrolls sideways, brought into view across too) */
  function centre(r, force) {
    const el = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement;
    if (!el || !el.isConnected) return false;
    const sc = scrollerOf(el);
    const b = rectOf(r);
    for (let p = el; p && p !== sc; p = p.parentElement) {
      if (p.scrollWidth > p.clientWidth + 1 && /auto|scroll/.test(getComputedStyle(p).overflowX)) {
        const pr = p.getBoundingClientRect();
        if (b.left < pr.left || b.right > pr.right) p.scrollLeft += (b.left + b.width / 2) - (pr.left + pr.width / 2);
      }
    }
    const isDoc = sc === document.scrollingElement || sc === document.documentElement;
    const sr = isDoc ? { top: 0, bottom: innerHeight, height: innerHeight } : sc.getBoundingClientRect();
    const pad = Math.min(48, sr.height / 6);
    const inView = b.top >= sr.top + pad && b.bottom <= sr.bottom - pad;
    if (inView && !force) return false;
    const d = (b.top + b.height / 2) - (sr.top + sr.height / 2);
    if (Math.abs(d) >= 1) sc.scrollTop += d;
    return true;
  }

  // ------------------------------------------------------------------ the bar
  const CSS_TEXT = `
  :root { --rbf-hit: rgba(255, 200, 40, .42); --rbf-cur: #FF9A3C; --rbf-cur-ink: #15181B; }
  @media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --rbf-hit: rgba(214, 160, 40, .38); --rbf-cur: #E8913A; --rbf-cur-ink: #121417; } }
  :root[data-theme="dark"] { --rbf-hit: rgba(214, 160, 40, .38); --rbf-cur: #E8913A; --rbf-cur-ink: #121417; }
  ::highlight(rb-find) { background-color: var(--rbf-hit); }
  ::highlight(rb-find-cur) { background-color: var(--rbf-cur); color: var(--rbf-cur-ink); }
  .textLayer ::highlight(rb-find-cur) { color: transparent; }
  mark.rbf-mark { background: var(--rbf-hit); color: inherit; padding: 0; margin: 0; border-radius: 1px; }
  mark.rbf-mark.cur { background: var(--rbf-cur); color: var(--rbf-cur-ink); }
  .textLayer mark.rbf-mark, .textLayer mark.rbf-mark.cur { color: transparent; }
  .katex.rbf-alt { background: var(--rbf-hit); border-radius: 2px; }
  .katex.rbf-alt.cur { background: var(--rbf-cur); }
  .rbf-bar { position: fixed; z-index: 60; display: flex; align-items: center; gap: 2px; height: 36px; box-sizing: border-box;
    width: min(380px, calc(100vw - 24px)); padding: 0 4px 0 10px; background: var(--sheet); color: var(--ink);
    border: 1px solid var(--rule); border-radius: 6px; font: 13px/1 var(--sans);
    box-shadow: 0 8px 24px -10px color-mix(in srgb, var(--ink) 30%, transparent); }
  .rbf-bar[hidden] { display: none !important; }
  .rbf-bar input { all: unset; flex: 1; min-width: 60px; height: 100%; font: 13.5px var(--sans); color: var(--ink); -webkit-user-select: text; user-select: text; }
  .rbf-bar input::placeholder { color: var(--ink-2); }
  .rbf-count { flex: none; padding: 0 6px; color: var(--ink-2); font-size: 12px; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .rbf-count.none { color: var(--red); }
  .rbf-sep { flex: none; width: 1px; height: 18px; background: var(--rule); margin: 0 3px; }
  .rbf-btn { all: unset; flex: none; box-sizing: border-box; width: 26px; height: 26px; display: inline-flex; align-items: center; justify-content: center;
    border-radius: 4px; color: var(--ink-2); cursor: pointer; font: 600 12px var(--sans); }
  .rbf-btn:hover { background: var(--ground); color: var(--ink); }
  .rbf-btn:focus-visible { outline: 2px solid color-mix(in srgb, var(--ink) 35%, transparent); }
  .rbf-btn:disabled { opacity: .4; cursor: default; background: none; }
  .rbf-btn[aria-pressed="true"] { background: color-mix(in srgb, var(--ink) 12%, transparent); color: var(--ink); }
  `;
  function injectCSS() {
    if (document.getElementById('rbf-style')) return;
    const st = document.createElement('style');
    st.id = 'rbf-style';
    st.textContent = CSS_TEXT;
    (document.head || document.documentElement).appendChild(st);
  }

  const UP = '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 7.5 6 4l3.5 3.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const DOWN = '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const X = '<svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M1 1l8 8M9 1l-8 8" stroke="currentColor" stroke-width="1.3"/></svg>';
  const keyText = (k) => (RB.commands && RB.commands.seqText ? RB.commands.seqText(RB.commands.parseSeq(k)) : k);

  const F = { bar: null, input: null, count: null, caseBtn: null, prevBtn: null, nextBtn: null,
    target: null, matches: [], cur: -1, mc: false, seq: 0, prevFocus: null, typeT: 0, liveT: 0, busy: false, hostMO: null, ro: null, marks: false };

  function build() {
    if (F.bar) return;
    injectCSS();
    const bar = document.createElement('div');
    bar.className = 'rbf-bar';
    bar.setAttribute('role', 'search');
    bar.hidden = true;
    bar.innerHTML = '<input type="text" spellcheck="false" autocomplete="off" aria-label="Find">'
      + '<span class="rbf-count" aria-live="polite"></span><span class="rbf-sep"></span>'
      + '<button type="button" class="rbf-btn rbf-case" aria-pressed="false" aria-label="Match case">Aa</button>'
      + `<button type="button" class="rbf-btn rbf-prev" aria-label="Previous match">${UP}</button>`
      + `<button type="button" class="rbf-btn rbf-next" aria-label="Next match">${DOWN}</button>`
      + `<button type="button" class="rbf-btn rbf-close" aria-label="Close">${X}</button>`;
    F.bar = bar;
    F.input = bar.querySelector('input');
    F.count = bar.querySelector('.rbf-count');
    F.caseBtn = bar.querySelector('.rbf-case');
    F.prevBtn = bar.querySelector('.rbf-prev');
    F.nextBtn = bar.querySelector('.rbf-next');
    F.caseBtn.title = 'Match case';
    F.prevBtn.title = `Previous match (${isMac ? '⇧↵' : 'Shift+Enter'} or ${keyText('Shift+Mod+G')})`;
    F.nextBtn.title = `Next match (${isMac ? '↵' : 'Enter'} or ${keyText('Mod+G')})`;
    bar.querySelector('.rbf-close').title = 'Close (Esc)';
    // the bar keeps the cursor in its field: a click on a button doesn't take it away
    bar.addEventListener('mousedown', (e) => { if (e.target !== F.input) e.preventDefault(); });
    F.caseBtn.addEventListener('click', () => { F.mc = !F.mc; F.caseBtn.setAttribute('aria-pressed', String(F.mc)); search({ scroll: true }); });
    F.prevBtn.addEventListener('click', () => step(-1));
    F.nextBtn.addEventListener('click', () => step(1));
    bar.querySelector('.rbf-close').addEventListener('click', () => close());
    F.input.addEventListener('input', () => {
      clearTimeout(F.typeT);
      F.typeT = setTimeout(() => { F.typeT = 0; search({ scroll: true }); }, F.input.value.length > 2 ? 90 : 160);
    });
    F.input.addEventListener('keydown', (e) => {
      if (e.isComposing) return;
      if (e.key === 'Enter') {
        e.preventDefault();
        if (F.typeT) { clearTimeout(F.typeT); F.typeT = 0; search({ scroll: true }).then(() => { if (e.shiftKey) step(-1); }); return; }
        step(e.shiftKey ? -1 : 1);
      }
    });
    document.body.appendChild(bar);
    window.addEventListener('resize', place, { passive: true });
  }

  function place() {
    if (!F.bar || F.bar.hidden || !F.target) return;
    const a = F.target.anchor();
    if (!a) return;
    const r = a.getBoundingClientRect();
    const w = F.bar.offsetWidth || 380;
    const right = Math.max(12, innerWidth - r.right + 16);
    F.bar.style.top = Math.max(8, Math.round(r.top + 8)) + 'px';
    F.bar.style.right = Math.min(right, Math.max(12, innerWidth - w - 12)) + 'px';
    F.bar.style.left = 'auto';
  }

  // ------------------------------------------------------------------ targets
  const shown = (el) => !!el && !el.hidden && el.getClientRects().length > 0;
  function modalOpen() {
    return [...document.querySelectorAll('[aria-modal="true"], #modal')].some((el) => shown(el) && !el.closest('.rbf-bar'));
  }
  const chatTarget = {
    id: 'chat', label: 'Find in this conversation',
    host: () => $('#chat'), anchor: () => $('#chat-log'),
    sources: [DomSource({ label: 'chat', root: () => $('#chat-log'),
      // stepping to a match while an answer streams: stop following it, as your own scroll does (static/app.js),
      // so the match isn't pulled away by the next line of the answer
      beforeScroll: () => { const L = $('#chat-log'); if (L) L.dispatchEvent(new WheelEvent('wheel', { deltaY: -1, bubbles: false })); } })],
  };
  const panelTarget = {
    id: 'panel', label: 'Find in this note',
    host: () => $('#panel'), anchor: () => $('#panel-body') || $('#panel'),
    sources: [DomSource({ label: 'note', root: () => $('#panel-body') })],
  };
  let viewerTarget = null;
  function viewerTargetOf(V) {
    if (viewerTarget) return viewerTarget;
    const sidePane = () => {
      const side = $('#side');
      if (!shown(side)) return null;
      return [...side.querySelectorAll('[role="tabpanel"]')].find((p) => !p.hidden) || null;
    };
    viewerTarget = {
      id: 'viewer', label: 'Find in this paper',
      host: () => null, anchor: () => $('#viewer'),
      sources: [PdfSource(V), DomSource({ label: 'side', root: sidePane })],
    };
    return viewerTarget;
  }
  function pickTarget() {
    const V = window.__rbViewerFind;
    if (V && /^\/viewer\//.test(location.pathname)) return viewerTargetOf(V);
    const chat = $('#chat'), panel = $('#panel');
    const chatOpen = shown(chat), panelOpen = shown(panel);
    const a = document.activeElement;
    if (panelOpen && a && panel.contains(a)) return panelTarget;
    if (chatOpen) return chatTarget;
    if (panelOpen) return panelTarget;
    return null;
  }

  // ------------------------------------------------------------------ open, close
  function open(opts = {}) {
    if (modalOpen()) return false;
    const t = opts.target || pickTarget();
    if (!t) {
      // the map: the library search is its find (pressed again there: the browser's own)
      const s = $('#search-input');
      if (s && shown(s) && document.activeElement !== s && RB.commands && RB.commands.available && RB.commands.available('nav.search')) {
        RB.commands.run('nav.search');
        return true;
      }
      return false;
    }
    build();
    const wasOpen = !F.bar.hidden;
    if (!wasOpen) {
      const a = document.activeElement;
      F.prevFocus = a && a !== document.body && !F.bar.contains(a) ? a : null;
    }
    // the selection, if any, is what you're looking for
    let sel = '';
    try { const s = window.getSelection(); sel = s && !s.isCollapsed && !F.bar.contains(s.anchorNode) ? s.toString() : ''; } catch { sel = ''; }
    sel = sel.replace(/\s+/g, ' ').trim();
    if (opts.query != null) F.input.value = String(opts.query);
    else if (sel && sel.length <= 300) F.input.value = sel;
    const moved = F.target !== t;
    if (moved) { stopTarget(); F.target = t; startTarget(); }
    // inside the chat or the note panel (a click in the bar is a click in the chat, which keeps it open)
    const home = t.host() || document.body;
    if (F.bar.parentNode !== home) home.appendChild(F.bar);
    F.input.placeholder = t.label;
    F.input.setAttribute('aria-label', t.label);
    F.bar.hidden = false;
    place();
    F.input.focus({ preventScroll: true });
    F.input.select();
    if (!wasOpen || moved || sel || opts.query != null) search({ scroll: true });
    return true;
  }
  function startTarget() {
    const t = F.target;
    for (const s of t.sources) s.start((why) => {
      if (why === 'paint' && !F.marks) { paint(); return; }
      // new text (an answer streaming in): matches again a moment later, keeping the one you're on, no scrolling
      // (at most every 200 ms: an answer streams in faster than that)
      if (!F.liveT) F.liveT = setTimeout(() => { F.liveT = 0; search({ keep: true }); }, 200);
    });
    const host = t.host();
    if (host) {
      // the chat or the note closed under the bar: the bar closes with it
      F.hostMO = new MutationObserver(() => { if (!shown(host)) close({ noFocus: true }); });
      F.hostMO.observe(host, { attributes: true, attributeFilter: ['hidden', 'class', 'style'] });
    }
    const a = t.anchor();
    if (a && typeof ResizeObserver === 'function') { F.ro = new ResizeObserver(place); F.ro.observe(a); }
  }
  function stopTarget() {
    if (!F.target) return;
    for (const s of F.target.sources) s.stop();
    if (F.hostMO) F.hostMO.disconnect();
    if (F.ro) F.ro.disconnect();
    F.hostMO = F.ro = null;
  }
  function close(opts = {}) {
    if (!F.bar || F.bar.hidden) return;
    clearTimeout(F.typeT); clearTimeout(F.liveT); F.typeT = F.liveT = 0;
    F.seq++;
    unpaint();
    stopTarget();
    F.target = null;
    F.matches = []; F.cur = -1;
    const hadFocus = F.bar.contains(document.activeElement);
    F.bar.hidden = true;
    const back = F.prevFocus;
    F.prevFocus = null;
    if (!opts.noFocus && hadFocus) {
      if (back && back.isConnected && shown(back)) { try { back.focus({ preventScroll: true }); } catch { /* fine */ } }
      else if (document.activeElement && F.bar.contains(document.activeElement)) document.activeElement.blur();
    }
  }
  const isOpen = () => !!F.bar && !F.bar.hidden;

  // ------------------------------------------------------------------ searching
  /** which message (or page) a match is in, by something that survives a redraw: the chat's message index */
  function matchId(m) {
    if (!m.doc) return 'p' + m.page;
    const k = m.doc.key;
    return k.nodeType === 1 && k.dataset && k.dataset.mi !== undefined ? 'mi' + k.dataset.mi : k;
  }
  async function search(opts = {}) {
    if (!isOpen() || !F.target) return;
    const my = ++F.seq;
    const mc = F.mc;
    const q = foldQuery(F.input.value, mc);
    const before = opts.keep && F.cur >= 0 ? F.matches[F.cur] : null;
    const fallback = !useHL();
    {
      if (fallback) clearMarks();  // marks are taken out first: the text is searched as it is
      if (!q.trim()) { F.matches = []; F.cur = -1; show(); paint(); return; }
      let all = [];
      for (const s of F.target.sources) {
        if (s.kind === 'pdf') { F.count.textContent = 'Searching…'; F.count.classList.remove('none'); }
        const ms = await s.find(q, mc, () => my === F.seq);
        if (my !== F.seq || ms == null) return;
        all = all.concat(ms);
      }
      F.matches = all;
      if (before) {
        // the same match as before (the same message, the same occurrence in it), or the nearest one
        // the same match as before: the same message (its place in the conversation, so the live bubble becoming
        // the final message, or a redraw of the whole log, keeps it) and the same occurrence in it; else the nearest
        // one after it in that message, else the same place in the list
        const id = matchId(before);
        let i = before.doc ? all.findIndex((m) => m.doc && m.doc.key === before.doc.key && m.k === before.k) : -1;  // the same element
        if (i < 0) i = all.findIndex((m) => m.src === before.src && matchId(m) === id && m.k === before.k);
        if (i < 0) i = all.findIndex((m) => m.src === before.src && matchId(m) === id && m.k > before.k);
        if (i < 0) i = Math.min(F.cur, all.length - 1);
        F.cur = all.length ? Math.max(0, i) : -1;
      } else if (opts.scroll) {
        F.cur = all.length ? Math.max(0, all.findIndex((m) => m.src.afterView(m))) : -1;
      } else F.cur = all.length ? Math.min(Math.max(F.cur, 0), all.length - 1) : -1;
      show();
      paint();
      if (opts.scroll && F.cur >= 0) await reveal(F.cur, my);
    }
  }
  function show() {
    const n = F.matches.length;
    const q = F.input.value.trim();
    F.count.textContent = !q ? '' : n ? `${F.cur + 1} of ${n}` : 'No results';
    F.count.classList.toggle('none', !!q && !n);
    F.prevBtn.disabled = F.nextBtn.disabled = n === 0;
  }
  async function step(d) {
    if (!isOpen()) return;
    if (F.typeT) { clearTimeout(F.typeT); F.typeT = 0; await search({ scroll: false }); }
    const n = F.matches.length;
    if (!n) return;
    F.cur = (F.cur + d + n) % n;
    show();
    paint();
    await reveal(F.cur, F.seq);
  }
  async function reveal(i, my) {
    const m = F.matches[i];
    if (!m) return;
    if (m.src.beforeScroll) m.src.beforeScroll();
    const r = await m.src.show(m);
    if (my !== F.seq || F.matches[F.cur] !== m) return;
    if (!r) return;
    // a match on a page just drawn (the viewer) is marked now
    paint();
    const r2 = rng(m) || r;
    centre(r2, false);
    // a message that was skipped while off screen (content-visibility) takes its real height once drawn: look again
    for (let k = 0; k < 2; k++) {
      await new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(res)));
      if (my !== F.seq || F.matches[F.cur] !== m) return;
      const r3 = rng(m);
      if (r3) centre(r3, false);
    }
  }

  // ------------------------------------------------------------------ painting
  function paint() {
    if (!F.target) return;
    if (!useHL()) { paintMarks(); return; }
    const all = new Highlight(), cur = new Highlight();
    try { cur.priority = 1; } catch { /* old engines */ }
    const n = Math.min(F.matches.length, MAX_PAINT);
    // around the current one first, so a long list still paints what you're looking at
    const lo = Math.max(0, Math.min(F.cur - (n >> 1), F.matches.length - n));
    for (let i = lo; i < lo + n; i++) {
      const m = F.matches[i];
      if (!m.range || !m.range.startContainer.isConnected || m.src.kind === 'pdf') m.range = rng(m);
      if (!m.range) continue;
      (i === F.cur ? cur : all).add(m.range);
    }
    CSS.highlights.set('rb-find', all);
    CSS.highlights.set('rb-find-cur', cur);
  }
  function unpaint() {
    if (typeof CSS !== 'undefined' && CSS.highlights) { CSS.highlights.delete('rb-find'); CSS.highlights.delete('rb-find-cur'); }
    clearMarks();
  }
  // without the Highlight API: <mark> elements, put in from the last match back (so the earlier ones' text nodes
  // and offsets still hold) and taken out again before the next search
  function paintMarks() {
    if (F.marks) {  // only the current one changed: move the class
      F.matches.forEach((m, i) => { if (m.marks) for (const el of m.marks) el.classList.toggle('cur', i === F.cur); });
      return;
    }
    const n = Math.min(F.matches.length, MAX_PAINT);
    for (let i = n - 1; i >= 0; i--) {
      const m = F.matches[i];
      if (m.el) { m.el.classList.add('rbf-alt'); m.el.classList.toggle('cur', i === F.cur); m.marks = [m.el]; continue; }
      const ps = m.src.pieces(m);
      if (!ps.length) continue;
      m.marks = [];
      for (let j = ps.length - 1; j >= 0; j--) {
        const { node, from, to } = ps[j];
        if (!node.isConnected || to <= from) continue;
        if (to < node.nodeValue.length) node.splitText(to);
        const mid = from > 0 ? node.splitText(from) : node;
        const mk = document.createElement('mark');
        mk.className = 'rbf-mark' + (i === F.cur ? ' cur' : '');
        mid.parentNode.insertBefore(mk, mid);
        mk.appendChild(mid);
        m.marks.unshift(mk);
      }
      m.range = null;
    }
    F.marks = true;
    for (const s of F.target.sources) { s.pause(); s.forget(); }
  }
  function clearMarks() {
    const marks = document.querySelectorAll('mark.rbf-mark');
    const alts = document.querySelectorAll('.rbf-alt');
    if (!marks.length && !alts.length) { F.marks = false; return; }
    const parents = new Set();
    for (const mk of marks) {
      const p = mk.parentNode;
      if (!p) continue;
      while (mk.firstChild) p.insertBefore(mk.firstChild, mk);
      p.removeChild(mk);
      parents.add(p);
    }
    for (const p of parents) if (p.isConnected) p.normalize();
    for (const a of alts) a.classList.remove('rbf-alt', 'cur');
    F.marks = false;
    if (F.target) for (const s of F.target.sources) { s.pause(); s.forget(); }
  }

  // ------------------------------------------------------------------ commands
  function register() {
    const C = RB.commands;
    if (!C) return;
    C.register({
      id: 'find.open', title: 'Find in the chat, note or paper', group: 'General', keys: 'Mod+F', scope: 'any', allowInInput: true, noRecent: true,
      description: 'Finds words in the open chat (questions and answers, tables, code and math), in the open note, or in every page of a PDF in the viewer. With nothing open it puts the cursor in the library search.',
      aliases: ['find', 'search', 'find in page', 'search text', 'look for', 'ctrl f', 'cmd f'],
      run: () => (open() ? undefined : false),
    });
    C.register({
      id: 'find.next', title: 'Next match', group: 'General', keys: 'Mod+G', scope: 'any', allowInInput: true, noRecent: true,
      description: 'In the find bar: the next match (Enter does the same).', aliases: ['find next', 'next result'],
      when: isOpen, run: () => { step(1); },
    });
    C.register({
      id: 'find.prev', title: 'Previous match', group: 'General', keys: 'Shift+Mod+G', scope: 'any', allowInInput: true, noRecent: true,
      description: 'In the find bar: the previous match (Shift+Enter does the same).', aliases: ['find previous', 'previous result'],
      when: isOpen, run: () => { step(-1); },
    });
    // Esc closes the bar before the chat, the panel or a selection under it (menus and dialogs stay above it)
    C.layer({ id: 'find.bar', order: 75, isOpen: () => isOpen(), close: () => close() });
  }
  if (RB.commands) register();
  else document.addEventListener('DOMContentLoaded', register, { once: true });

  RB.findbar = {
    open, close, isOpen, next: () => step(1), prev: () => step(-1),
    state,
  };
  /** for tests and the console: what the bar shows, and where the current match is (table, code, math, a PDF page
   *  or text) and whether it's in view in its scrolling box */
  function state() {
    const m = F.matches[F.cur];
    const r = m ? rng(m) : null;
    const el = r ? (r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement) : null;
    let at = null, inView = false;
    if (el) {
      const pg = el.closest('.textLayer') && el.closest('[data-page]');
      at = el.closest('td, th') ? 'table' : el.closest('pre') ? 'code' : el.closest('.katex') ? 'math' : pg ? 'page ' + pg.dataset.page : 'text';
      const b = rectOf(r), sc = scrollerOf(el).getBoundingClientRect();
      inView = b.bottom > sc.top && b.top < sc.bottom && b.height > 0;
    }
    return { open: isOpen(), query: F.input ? F.input.value : '', count: F.matches.length, current: F.cur + 1,
      target: F.target ? F.target.id : null, text: F.count ? F.count.textContent : '', marks: !!F.marks, at, inView };
  }
})();
