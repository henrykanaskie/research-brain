/* research_brain — the harness helping the model: what the app does so any AI's answer comes out well.
 *
 *   Polish          a figure (```chart, ```diagram, ```mermaid) gets a Polish button: the app takes a picture of how it
 *                   drew the block and sends it, with the block, to the AI (agents that can see images), which looks at
 *                   its own work and answers with a better block (POST /api/blocks/polish). It replaces the figure;
 *                   "Show original" swaps back. With "Polish figures automatically" (Settings › AI usage) each new
 *                   answer's figures are polished once, right after it is written.
 *   Rescue          what a weaker model wrote instead of a figure becomes one, here, with no AI: a table of numbers
 *                   gets "Make a chart", a numbered list of steps "Make a diagram", a Python plot of inline numbers
 *                   "Show as chart". The block is put into the answer right after what it was made from
 *                   (rb:answer-append, static/app.js).
 * window.RBHarness has the pure conversions (tests use them).
 */
(() => {
  'use strict';
  const POLISHABLE = new Set(['chart', 'diagram', 'mermaid', 'svg']);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === 'text') n.textContent = v; else if (k.startsWith('on')) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids) if (c != null) n.append(c);
    return n;
  };
  const say = (msg, kind = 'ok') => { const rb = window.__rb; if (rb && rb.toast) rb.toast(msg, kind); };
  const hash = (s) => { let h = 5381; for (let i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) | 0; return (h >>> 0).toString(36); };
  const store = {
    get(k, d) { try { return JSON.parse(localStorage.getItem(k) || 'null') || d; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window */ } },
  };

  // ====================================================================== Polish
  let setting = null;  // {auto, available, agent}
  async function loadSetting() {
    try { const r = await fetch('/api/blocks/polish'); setting = r.ok ? await r.json() : null; } catch { setting = null; }
    for (const b of $$('.hx-polish')) b.hidden = !(setting && setting.available);
    return setting;
  }
  const langOf = (box) => { const m = /(?:^|\s)md-visual-([\w-]+)/.exec(box.className); return m ? m[1] : ''; };
  const srcOf = (box) => { const c = box.querySelector('.md-visual-code code'); return c ? c.textContent.trim() : ''; };
  // pairs of a figure before and after polishing, by the hash of either: {o: original, p: polished}
  const PAIRS = 'rb.polishPairs';
  const pairOf = (src) => store.get(PAIRS, {})[hash(src)] || null;
  function remember(orig, pol) {
    const all = store.get(PAIRS, {});
    const keys = Object.keys(all);
    if (keys.length > 300) for (const k of keys.slice(0, keys.length - 300)) delete all[k];
    const p = { o: orig, p: pol };
    all[hash(orig)] = p; all[hash(pol)] = p;
    store.set(PAIRS, all);
  }

  async function svgPng(svgText, w, h, scale) {
    const img = new Image();
    await new Promise((res, rej) => { img.onload = res; img.onerror = () => rej(new Error('the picture did not draw')); img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svgText); });
    const k = Math.min(scale, 1600 / Math.max(1, w));
    const c = document.createElement('canvas');
    c.width = Math.max(1, Math.round(w * k)); c.height = Math.max(1, Math.round(h * k));
    const g = c.getContext('2d');
    g.fillStyle = '#FFFFFF'; g.fillRect(0, 0, c.width, c.height);
    g.drawImage(img, 0, 0, c.width, c.height);
    return c.toDataURL('image/png');
  }
  /** A PNG (data URL) of a figure as the app draws it, on paper white (what a reader of a paper would see). */
  async function pictureOf(box, lang, src) {
    const F = window.RBFigures;
    try {
      if (lang === 'diagram' && F && F.diagramText) {
        const r = await F.diagramText(src, F.paper(), 900);
        return await svgPng(r.svg, r.w, r.h, 2);
      }
      if (lang === 'chart' && F && F.vegaView) {
        const view = await F.vegaView(src, F.paper(), 'none', 640);
        const canvas = await view.toCanvas(2);
        if (canvas.width > 1600) { const c = document.createElement('canvas'); const k = 1600 / canvas.width; c.width = 1600; c.height = Math.round(canvas.height * k); c.getContext('2d').drawImage(canvas, 0, 0, c.width, c.height); return c.toDataURL('image/png'); }
        return canvas.toDataURL('image/png');
      }
    } catch { /* the drawn picture below */ }
    if (lang === 'svg') {
      const fig = box.querySelector('.md-visual-fig');
      const img = fig && fig.querySelector('img');
      const X = window.RBFigExport;
      let file = '';
      if (X) { try { file = await X.figureSvg('svg', src, fig); } catch { /* fallback below */ } }
      if (!file) file = (window.RBVisuals && window.RBVisuals.cleanSvg) ? window.RBVisuals.cleanSvg(src) : src;
      const head = (/<svg[^>]*>/i.exec(file) || [''])[0];
      const dim = (a) => +((new RegExp(`\\b${a}="([\\d.]+)`, 'i').exec(head) || [])[1] || 0);
      const vb = /\bviewBox="[^"]*?\s([\d.]+)\s+([\d.]+)"/i.exec(head);
      const w = dim('width') || (vb && +vb[1]) || (img && img.naturalWidth) || 640;
      const h = dim('height') || (vb && +vb[2]) || (img && img.naturalHeight) || 360;
      return await svgPng(file, w, h, 2);
    }
    const svg = box.querySelector('.md-visual-fig svg');
    if (!svg) throw new Error('nothing drawn yet');
    const r = svg.getBoundingClientRect();
    // a Mermaid or SVG figure in paper colours, every label as text (static/figexport.js): what a reader would see
    const X = window.RBFigExport;
    if (X) {
      try {
        const file = await X.figureSvg(lang === 'mermaid' ? 'mermaid' : lang === 'svg' ? 'svg' : 'live', src, box.querySelector('.md-visual-fig'));
        const head = /<svg[^>]*>/.exec(file)[0], dim = (a) => +((new RegExp(`\\b${a}="([\\d.]+)`).exec(head) || [])[1] || 0);
        return await svgPng(file, dim('width') || r.width || 600, dim('height') || r.height || 400, 2);
      } catch { /* the drawing as it is, below */ }
    }
    const c = svg.cloneNode(true);
    c.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
    if (!c.getAttribute('width')) c.setAttribute('width', String(Math.round(r.width)));
    if (!c.getAttribute('height')) c.setAttribute('height', String(Math.round(r.height)));
    return svgPng(new XMLSerializer().serializeToString(c), r.width || 600, r.height || 400, 2);
  }
  function replaceBlock(lang, before, after, newLang, box) {
    // this answer only (the figure you polished, not the same one in another answer)
    const m = box && box.closest && box.closest('[data-mi]');
    const detail = { lang, before, after, to: newLang || lang };
    if (m) detail.mi = Number(m.dataset.mi);
    window.dispatchEvent(new CustomEvent('rb:block-repaired', { detail }));
    const rb = window.__rb; if (rb && rb.renderChat) rb.renderChat();
  }
  const busy = new Set();
  async function polish(box, { auto = false } = {}) {
    const lang = langOf(box), src = srcOf(box);
    if (!POLISHABLE.has(lang) || !src || busy.has(src)) return false;
    busy.add(src);
    const btn = box.querySelector('.hx-polish');
    if (btn) { btn.disabled = true; btn.textContent = 'Polishing…'; }
    try {
      const image = await pictureOf(box, lang, src);
      const r = await fetch('/api/blocks/polish', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ lang, src, image, auto }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || 'Could not polish it');
      let out = String(d.src || '').trim();
      // the look you gave it (Edit figure, static/figedit.js) stays on the polished figure
      if (out && window.RBFigEdit) out = window.RBFigEdit.carry(lang, d.lang || lang, src, out);
      if (!out || out === src) { if (!auto) say('It looked fine as it was: nothing to change.', 'info'); return false; }
      if (window.RBBlocks && window.RBBlocks.get(d.lang || lang) && window.RBBlocks.get(d.lang || lang).draw) {
        try { await window.RBBlocks.get(d.lang || lang).draw(out, { dark: false, lang: d.lang || lang }); } catch (e) { throw new Error('the polished version did not draw (' + (e.message || e) + '), so the original stays'); }
      }
      remember(src, out);
      replaceBlock(lang, src, out, d.lang, box);
      return true;
    } catch (e) {
      if (!auto) say(`Couldn’t polish it: ${e.message || e}`, 'error');
      return false;
    } finally {
      busy.delete(src);
      if (btn && btn.isConnected) { btn.disabled = false; btn.textContent = 'Polish'; }
    }
  }
  function dress(box) {
    if (box.dataset.hx) return;
    const lang = langOf(box);
    if (!POLISHABLE.has(lang)) return;
    const tools = box.querySelector('.md-visual-tools');
    if (!tools) return;
    box.dataset.hx = '1';
    const btn = el('button', { type: 'button', class: 'btn btn-text btn-sm hx-polish', text: 'Polish',
      title: 'Your AI looks at a picture of this figure and improves it (one request to your AI plan)',
      onclick: () => polish(box) });
    btn.hidden = !(setting && setting.available);
    tools.prepend(btn);
    const pair = pairOf(srcOf(box));
    if (pair) {
      const isPol = srcOf(box) === pair.p;
      tools.prepend(el('button', { type: 'button', class: 'btn btn-text btn-sm hx-swap', text: isPol ? 'Show original' : 'Show polished',
        onclick: () => replaceBlock(lang, isPol ? pair.p : pair.o, isPol ? pair.o : pair.p, undefined, box) }));
    }
  }

  // after an answer is written: its figures polished once, when the setting is on
  window.addEventListener('rb:ai-done', async () => {
    const s = setting || await loadSetting();
    if (!s || !s.auto) return;
    const msgs = $$('#chat-log .msg.assistant');
    const last = msgs[msgs.length - 1];
    if (!last) return;
    await new Promise((r) => setTimeout(r, 1500));  // drawn when the answer is finished
    for (const box of $$('.md-visual', last)) {
      const src = srcOf(box);
      if (!POLISHABLE.has(langOf(box)) || !src || pairOf(src)) continue;
      for (let i = 0; i < 20 && !box.querySelector('.md-visual-fig svg'); i++) await new Promise((r) => setTimeout(r, 300));
      if (box.isConnected && box.querySelector('.md-visual-fig svg')) await polish(box, { auto: true });
    }
  });

  // ====================================================================== Rescue
  const NUM = /^\s*([-+]?(?:\d+(?:[.,]\d+)?|\.\d+)(?:e[-+]?\d+)?)\s*(?:(?:±|\+\/-|\+-)\s*([-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?))?\s*%?\s*[a-zA-Zµ°/^\d.-]*\s*$/i;
  function num(s) {
    const m = NUM.exec(String(s).replace(/,(?=\d{3}\b)/g, '').replace(/\*\*/g, ''));
    return m ? { v: parseFloat(m[1].replace(',', '.')), e: m[2] != null ? parseFloat(m[2]) : null } : null;
  }
  const unitOf = (h) => { const m = /\(([^)]+)\)\s*$|\[([^\]]+)\]\s*$/.exec(h); return m ? (m[1] || m[2]).trim() : ''; };
  const bare = (h) => h.replace(/\s*(\([^)]*\)|\[[^\]]*\])\s*$/, '').trim() || h;
  /** A chart spec (the app's simple spec) from a table: {head: [..], rows: [[..]]}, or null when it has no numbers. */
  function tableToChart(t, title) {
    const head = t.head.map((h) => String(h).trim()), rows = t.rows.filter((r) => r.length >= 2);
    if (head.length < 2 || rows.length < 2) return null;
    const cols = head.map((h, j) => rows.map((r) => num(r[j])));
    const numeric = head.map((h, j) => j > 0 && cols[j].filter(Boolean).length >= Math.max(2, rows.length * 0.7));
    const ys = head.map((h, j) => j).filter((j) => numeric[j]);
    if (!ys.length) return null;
    const xNum = cols[0].every(Boolean);
    const years = xNum && cols[0].every((c) => c && Number.isInteger(c.v) && c.v >= 1000 && c.v <= 2999);
    const key = (h) => bare(h).replace(/[^\w]+/g, '_').replace(/^_|_$/g, '').toLowerCase() || 'v';
    const xKey = key(head[0]);
    // numbers on x that span two decades or more (doses 0.1 to 100, concentrations): a log axis, or most points
    // crowd at the left
    const xs = xNum ? cols[0].map((c) => c.v) : [];
    const xLog = xNum && !years && xs.every((v) => v > 0) && Math.max(...xs) / Math.min(...xs) >= 100;
    const spec = { title: title || `${bare(head[ys[0]])} by ${bare(head[0]).toLowerCase()}` };
    if (ys.length === 1) {
      const j = ys[0], yKey = key(head[j]);
      const hasErr = cols[j].some((c) => c && c.e != null);
      spec.kind = xNum && !years ? 'scatter' : xNum ? 'line' : 'bar';
      spec.data = rows.map((r, i) => {
        const o = { [xKey]: xNum ? cols[0][i].v : String(r[0]).replace(/\*\*/g, '').trim() };
        const c = cols[j][i]; if (c) { o[yKey] = c.v; if (hasErr && c.e != null) o.err = c.e; }
        return o;
      }).filter((o) => o[yKey] != null);
      spec.x = xNum ? { field: xKey, title: bare(head[0]), ...(unitOf(head[0]) ? { unit: unitOf(head[0]) } : {}), ...(xLog ? { log: true } : {}) } : xKey;
      spec.y = { field: yKey, title: bare(head[j]), ...(unitOf(head[j]) ? { unit: unitOf(head[j]) } : {}) };
      if (hasErr) spec.error = 'err';
      return spec;
    }
    // several numeric columns: one series each (lines over a number, grouped bars over names)
    spec.kind = xNum ? 'line' : 'grouped';
    spec.data = [];
    rows.forEach((r, i) => {
      for (const j of ys) {
        const c = cols[j][i];
        if (c) spec.data.push({ [xKey]: xNum ? cols[0][i].v : String(r[0]).replace(/\*\*/g, '').trim(), series: bare(head[j]), value: c.v });
      }
    });
    spec.x = xNum ? { field: xKey, title: bare(head[0]), ...(xLog ? { log: true } : {}) } : xKey;
    const units = [...new Set(ys.map((j) => unitOf(head[j])))];
    spec.y = { field: 'value', title: units.length === 1 && units[0] ? 'Value' : 'Value', ...(units.length === 1 && units[0] ? { unit: units[0] } : {}) };
    spec.series = 'series';
    return spec;
  }
  /** A diagram spec from list items: [{text, kids: [...]}] (top-level items with sub-items become groups). */
  function listToDiagram(items, title) {
    const clean = (s) => String(s).replace(/\*\*|__|`/g, '').replace(/^\s*(step\s*)?\d+[.):]\s*/i, '').trim();
    const nodes = [], edges = [], groups = [];
    let prev = null, n = 0;
    const node = (text, group) => {
      const t = clean(text);
      // "Label: detail" or "Label - detail" keeps the detail as the second line; a hyphen inside a word ("96-well
      // plate", "cross-link") is part of the label, so only a colon or a dash with a space before it splits
      const m = /^(.{2,48}?)(?::|\s[–—-])\s*(.+)$/.exec(t);
      const id = 'n' + (++n);
      nodes.push({ id, label: clip(m ? m[1] : t, 64), ...(m ? { sub: brief(m[2], 96) } : {}), ...(group ? { group } : {}),
        ...(/\?\s*$/.test(t) ? { shape: 'diamond' } : {}) });
      if (prev) edges.push({ from: prev, to: id });
      prev = id;
      return id;
    };
    items.forEach((it, i) => {
      if (it.kids && it.kids.length) {
        const g = 'g' + (i + 1);
        groups.push({ id: g, label: clip(clean(it.text), 40) });
        for (const k of it.kids) node(k.text || k, g);
      } else node(it.text);
    });
    if (nodes.length < 3) return null;
    return { ...(title ? { title } : {}), nodes, edges, ...(groups.length ? { groups } : {}) };
  }
  /** A chart spec from a Python plot of inline numbers (x = [..], y = [..], plt.plot/scatter/bar(x, y)). */
  function pythonToChart(code) {
    const lists = {};
    for (const m of code.matchAll(/^\s*(\w+)\s*=\s*(?:np\.array\()?\[([^\]\n]{1,4000})\]\)?\s*$/gm)) {
      const parts = m[2].split(',').map((s) => s.trim()).filter(Boolean);
      const vals = parts.map((p) => (/^['"].*['"]$/.test(p) ? p.slice(1, -1) : (Number.isFinite(+p) ? +p : null)));
      if (vals.every((v) => v !== null)) lists[m[1]] = vals;
    }
    const call = /plt\.(plot|scatter|bar|barh|errorbar)\(\s*(\w+)\s*,\s*(\w+)/.exec(code);
    if (!call || !lists[call[2]] || !lists[call[3]]) return null;
    const xs = lists[call[2]], ys = lists[call[3]];
    if (xs.length !== ys.length || xs.length < 2 || ys.some((v) => typeof v !== 'number')) return null;
    const lab = (fn) => { const m = new RegExp(`plt\\.${fn}\\(\\s*(?:r?f?)["']([^"']{1,80})["']`).exec(code); return m ? m[1] : ''; };
    const kind = { plot: 'line', scatter: 'scatter', bar: 'bar', barh: 'hbar', errorbar: 'scatter' }[call[1]];
    return { kind, title: lab('title') || 'Figure', data: xs.map((x, i) => ({ x, y: ys[i] })),
      x: { field: 'x', title: lab('xlabel') || call[2] }, y: { field: 'y', title: lab('ylabel') || call[3] } };
  }

  /** Steps or a timeline from a run of headings: "1. Raw spectra", "Step 2: Fit", or "1964 SERT-1" (with the first
   *  sentence of the text under each as its detail). Returns {kind: 'diagram'|'timeline', items: [{label, detail}]}. */
  function headingRun(hs) {
    const first = (h) => {
      let n = h.nextElementSibling, t = '';
      while (n && !/^H[1-6]$/.test(n.tagName) && !t) { t = seen(n).replace(/^\s*(description|details?)\s*:\s*/i, '').trim(); n = n.nextElementSibling; }
      if (/[\\{}=]/.test(t)) return '';  // a formula as a detail line reads as noise: left out
      const m = /^(.{8,140}?[.!?])(\s|$)/.exec(t);
      return clip(m ? m[1] : t, 140);
    };
    const years = hs.map((h) => /^\s*((?:1[5-9]|20)\d\d)s?\b\s*[:.–—-]?\s*(.*)$/.exec(h.textContent.trim()));
    if (years.filter(Boolean).length >= 3)
      return { kind: 'timeline', items: hs.map((h, i) => years[i] && { date: years[i][1], label: (years[i][2] || years[i][1]).slice(0, 60), detail: first(h) }).filter(Boolean) };
    const steps = hs.map((h) => /^\s*(?:step\s*)?\d+\s*[.):]\s*(.+)$/i.exec(h.textContent.trim()));
    if (steps.filter(Boolean).length >= 3)
      return { kind: 'diagram', items: hs.map((h, i) => steps[i] && { label: clip(steps[i][1].replace(/(?::|\s[–—-]).*$/, ''), 48), detail: first(h) }).filter(Boolean) };
    return null;
  }
  /** A series written inline: "48% (2010), 52% (2013), 55% (2016)" or "Xe: 4.1, Kr: 3.2, Ar: 2.1" (3 or more). */
  function inlineSeries(text) {
    const t = String(text).replace(/\$/g, '').replace(/\\%/g, '%');
    let m, pts = [];
    const a = /([-+]?\d+(?:\.\d+)?)\s*(%|[a-zA-Zµ/^0-9]{1,8})?\s*\(\s*([^()]{1,24}?)\s*\)/g;
    while ((m = a.exec(t))) pts.push({ label: m[3], v: +m[1], unit: m[2] || '' });
    if (pts.length < 3) {
      pts = [];
      const b = /(?:^|[,;]\s*|\band\s+)([A-Za-z][\w ./+-]{0,20}?)\s*[:=]\s*([-+]?\d+(?:\.\d+)?)\s*(%|[a-zA-Zµ/^0-9]{1,8})?/g;
      while ((m = b.exec(t))) pts.push({ label: m[1].trim(), v: +m[2], unit: m[3] || '' });
    }
    if (pts.length < 3 || new Set(pts.map((p) => p.label)).size < pts.length) return null;
    const years = pts.every((p) => /^(1[5-9]|20)\d\d$/.test(p.label));
    const unit = pts.every((p) => p.unit === pts[0].unit) ? pts[0].unit : '';
    return { kind: years ? 'line' : 'bar', data: pts.map((p) => ({ x: years ? +p.label : p.label, y: p.v })),
      x: years ? { field: 'x', title: 'Year' } : 'x', y: { field: 'y', title: 'Value', ...(unit ? { unit } : {}) } };
  }

  /** What a reader sees in an element: maths as typeset (not KaTeX's hidden MathML copy with its TeX). */
  function seen(n) {
    if (!n) return '';
    const c = n.cloneNode(true);
    for (const x of c.querySelectorAll('.katex-mathml, annotation, .hx-chips, .md-visual')) x.parentNode.removeChild(x);
    return (c.textContent || '').replace(/\s+/g, ' ').trim();
  }
  /** At most `max` characters, cut at a word, with an ellipsis when cut. */
  function clip(t, max) {
    t = String(t || '').trim();
    if (t.length <= max) return t;
    const cut = t.slice(0, max - 1).replace(/\s+\S*$/, '');
    return (cut || t.slice(0, max - 1)).replace(/[,;:\s]+$/, '') + '…';
  }

  /** A box's second line from a sentence: the sentence if it fits, else its first clause, else cut at a word. */
  function brief(t, max) {
    t = String(t || '').trim().replace(/[.!?;:,]+$/, '');
    if (t.length <= max) return t;
    const m = /^(.{12,}?)(?:[,;:]\s|\s\(|\s[–—-]\s|,?\s(?:which|that|where|while|so that|because)\s)/.exec(t);
    return m && m[1].length <= max ? m[1] : clip(t, max);
  }

  const USED = 'rb.rescued';
  function used(k) { return store.get(USED, []).includes(k); }
  function markUsed(k) { const u = store.get(USED, []); u.push(k); store.set(USED, u.slice(-500)); }
  /** Which of the answer's top-level lists, tables or paragraphs `elm` is, so the figure made from it goes in right
   *  after it (static/app.js finds the same block in the answer's Markdown). null: the figure goes at the end. */
  const KINDS = { list: ':scope > ol, :scope > ul', table: ':scope > .md-table, :scope > table', paragraph: ':scope > p' };
  function place(msg, type, elm) {
    const body = msg.querySelector('.msg-body'), all = body && KINDS[type] ? $$(KINDS[type], body) : [];
    const k = all.indexOf(elm);
    return k < 0 ? null : { type, k, total: all.length };
  }
  function append(msg, lang, obj, key, after) {
    const mi = msg && msg.dataset.mi;
    if (mi == null) return;
    markUsed(key);
    const text = '\n\n```' + lang + '\n' + JSON.stringify(obj, null, 1).replace(/\n\s*/g, ' ') + '\n```';
    window.dispatchEvent(new CustomEvent('rb:answer-append', { detail: { mi: Number(mi), text, after: after || null } }));
  }
  function captionFor(elm) {
    let p = elm.previousElementSibling;
    while (p && !/^(P|H[1-6])$/.test(p.tagName)) p = p.previousElementSibling;
    const t = p ? p.textContent.replace(/[:.]\s*$/, '').trim() : '';
    if (/^(here(?:'s| is| are)|below|the (?:results|data|values|numbers|table)|these are|this (?:is|table)|results?|data|summary|as follows|i (?:got|have|measured|found)|we (?:got|have|measured|found))\b[^,;]{0,40}$/i.test(t)) return '';
    return t && t.length <= 90 ? t : '';
  }
  function chip(label, title, onclick) {
    return el('button', { type: 'button', class: 'hx-chip', title, onclick: (e) => { e.currentTarget.disabled = true; onclick(); } }, label);
  }
  function rescue(msg) {
    if (msg.dataset.hxr || msg.querySelector('.chat-live')) return;
    const body = msg.querySelector('.msg-body');
    if (!body) return;
    msg.dataset.hxr = '1';
    for (const table of $$('table', body)) {
      if (table.closest('.md-visual, .hx-chips')) continue;
      const head = $$('thead th', table).map((c) => c.textContent);
      const rows = $$('tbody tr', table).map((tr) => $$('td', tr).map((c) => c.textContent));
      const spec = tableToChart({ head, rows }, captionFor(table.closest('.md-table') || table));
      if (!spec) continue;
      const key = 't' + hash(JSON.stringify(rows));
      if (used(key)) continue;
      const anchor = table.closest('.md-table') || table;
      anchor.after(el('div', { class: 'hx-chips' }, chip('Make a chart', 'Draw this table as a chart (made here, no AI)', () => append(msg, 'chart', spec, key, place(msg, 'table', anchor)))));
    }
    for (const list of $$(':scope > ol, :scope > ul', body)) {
      const lis = $$(':scope > li', list);
      if (lis.length < 3) continue;
      const intro = captionFor(list);
      const steps = list.tagName === 'OL' || /\b(steps?|stages?|pipeline|process|workflow|procedure|phases?|cycle|mechanism|how it works)\b/i.test(intro);
      if (!steps || lis.some((li) => li.textContent.length > 220)) continue;
      const items = lis.map((li) => {
        const sub = li.querySelector('ol, ul');
        const text = [...li.childNodes].filter((n) => n !== sub).map((n) => n.textContent).join('').trim();
        return { text, kids: sub ? $$(':scope > li', sub).map((k) => ({ text: k.textContent.trim() })) : [] };
      });
      const d = listToDiagram(items, intro);
      if (!d) continue;
      const key = 'l' + hash(JSON.stringify(items));
      if (used(key)) continue;
      list.after(el('div', { class: 'hx-chips' }, chip('Make a diagram', 'Draw these steps as a diagram (made here, no AI)', () => append(msg, 'diagram', d, key, place(msg, 'list', list)))));
    }
    // a run of numbered or dated headings (how small models often lay out steps and timelines)
    const hs = $$(':scope > h2, :scope > h3, :scope > h4', body);
    const run = hs.length >= 3 && headingRun(hs);
    if (run) {
      const key = 'h' + hash(run.items.map((i) => i.label).join('|'));
      if (!used(key)) {
        const title = (body.querySelector(':scope > h1, :scope > p > strong') || {}).textContent || '';
        const block = run.kind === 'timeline'
          ? ['chart', { kind: 'timeline', title: title.slice(0, 80) || 'Timeline', events: run.items.map((i) => ({ date: i.date, label: i.label, detail: i.detail })) }]
          : ['diagram', { ...(title ? { title: title.slice(0, 80) } : {}), nodes: run.items.map((i, k) => ({ id: 'n' + (k + 1), label: i.label, ...(i.detail ? { sub: brief(i.detail, 96) } : {}) })),
            edges: run.items.slice(1).map((_, k) => ({ from: 'n' + (k + 1), to: 'n' + (k + 2) })) }];
        hs[hs.length - 1].parentElement.append(el('div', { class: 'hx-chips' },
          chip(run.kind === 'timeline' ? 'Make a timeline' : 'Make a diagram', 'Draw these as a figure (made here, no AI)', () => append(msg, block[0], block[1], key))));
      }
    }
    // a series of numbers written in a sentence
    for (const p of $$(':scope > p', body)) {
      const spec = inlineSeries(p.textContent);
      if (!spec) continue;
      const key = 's' + hash(p.textContent);
      if (used(key)) continue;
      const lead = /^([^\d$]{3,80}?)\s*:/.exec(seen(p));
      const cap = (lead && lead[1]) || captionFor(p) || (p.previousElementSibling && seen(p.previousElementSibling).replace(/[:.]\s*$/, '')) || '';
      spec.title = clip(cap.replace(/\s+trend$/i, ' over time'), 80) || 'Figure';
      if (lead && spec.y.title === 'Value') spec.y.title = clip(lead[1].replace(/\s+(trend|over (the )?years|by year)$/i, ''), 40);
      p.after(el('div', { class: 'hx-chips' }, chip('Make a chart', 'Draw these numbers as a chart (made here, no AI)', () => append(msg, 'chart', spec, key, place(msg, 'paragraph', p)))));
    }
    for (const code of $$('pre code', body)) {
      if (!/language-(python|py)\b/.test(code.className) && !/\bplt\./.test(code.textContent)) continue;
      const spec = pythonToChart(code.textContent);
      if (!spec) continue;
      const key = 'p' + hash(code.textContent);
      if (used(key)) continue;
      const block = code.closest('.code-block') || code.closest('pre');
      block.after(el('div', { class: 'hx-chips' }, chip('Show as chart', 'Draw this plot here as a chart, without running the code', () => append(msg, 'chart', spec, key))));
    }
    wanted(msg, body);
  }

  // ---- asked for one format, answered in another ("Show as ...")
  // The question asked for a chart, a diagram, a page, slides or code (app/intent.py: the answer carries it as
  // data-intent) but the answer has none: a conversion made here comes first (offered above, now marked as what you
  // asked for), else one click asks the AI for exactly that, as a follow-up.
  const NAMES = { chart: 'chart', diagram: 'diagram', page: 'interactive page', slides: 'slides', python: 'runnable Python' };
  const ARTICLE = { chart: 'a chart', diagram: 'a diagram', page: 'an interactive page', slides: 'slides', python: 'runnable Python' };
  const LANGS = { chart: ['chart', 'vega-lite'], diagram: ['diagram', 'mermaid'], page: ['page'], slides: ['slides'], python: ['python', 'py'] };
  function hasKind(body, kind) {
    return (LANGS[kind] || []).some((l) => body.querySelector(`.md-visual-${l}, code.language-${l}`));
  }
  function wanted(msg, body) {
    const kind = msg.dataset.intent;
    if (!kind || !NAMES[kind] || msg.dataset.hxw || hasKind(body, kind)) return;
    msg.dataset.hxw = '1';
    const made = $$('.hx-chip', body).find((b) => (kind === 'chart' && /chart|timeline/i.test(b.textContent)) || (kind === 'diagram' && /diagram/i.test(b.textContent)));
    if (made) { made.classList.add('hx-want'); made.title += ' (what you asked for)'; return; }
    const rb = window.__rb;
    if (!rb || !rb.sendChat) return;
    const ask = `Show that as ${ARTICLE[kind]}.`;
    body.append(el('div', { class: 'hx-chips hx-wanted' }, chip(`Show as ${NAMES[kind]}`, `You asked for ${ARTICLE[kind]}: ask the AI for it (sends "${ask}")`,
      () => { if (!rb.S || !rb.S.chatBusy) rb.sendChat(ask, { make: kind }); })));
  }

  // ====================================================================== watch the answers
  let pending = false;
  function scan() {
    pending = false;
    // only what hasn't been looked at yet: this runs once a frame while an answer streams
    for (const box of $$('.md-visual:not([data-hx])')) dress(box);
    for (const msg of $$('#chat-log .msg.assistant:not([data-hxr])')) rescue(msg);
  }
  new MutationObserver(() => { if (!pending) { pending = true; requestAnimationFrame(scan); } })
    .observe(document.documentElement, { childList: true, subtree: true });
  window.addEventListener('rb:status', loadSetting);
  loadSetting();

  window.RBHarness = { tableToChart, listToDiagram, pythonToChart, headingRun, inlineSeries, polish, pictureOf, loadSetting, hasKind };
})();
