/* research_brain: the maths in a figure, typeset. window.RBFigMath.
 *
 * The owner, 2026-12-15: "the figures need to be all typeset, if there is any math". A label of a figure (an SVG
 * drawing, a diagram, a chart's saved or slide version) that has maths between dollar signs ("Anode ($+V_d$)",
 * "$\dot m$", "$E \times B$ drift") is drawn with the maths typeset by MathJax (static/vendor/mathjax), as SVG
 * paths: they look the same in the answer, in a saved SVG or PNG and on a slide, in PowerPoint too, with no font
 * to install. The words around it stay text in the label's own font, size, colour and alignment.
 *
 *   RBFigMath.has(svg)           the SVG source (a string) has a label with maths to typeset
 *   RBFigMath.svg(svg) -> Promise<string>   the same SVG, its maths typeset (unchanged if there is none, or if
 *                                the typesetter can't load; a formula TeX can't read keeps its text)
 *
 * Only labels change: the figure is read into a detached document, never put in the page, so nothing in it runs.
 * MathJax loads the first time a figure has maths (2 MB), with no menu and nothing fetched from the network.
 */
(() => {
  'use strict';
  if (window.RBFigMath) return;
  const NS = 'http://www.w3.org/2000/svg';
  // $...$ with no line break and no space just inside the dollars ("costs $5 and $6" is not maths); \$ is a dollar
  const MATH = /(?<!\\)\$(?=\S)((?:\\\$|[^$\n])*?\S)(?<!\\)\$/g;
  const hasMath = (s) => { MATH.lastIndex = 0; return MATH.test(String(s || '')); };

  let loading = null;
  function load() {
    if (window.MathJax && window.MathJax.tex2svg) return Promise.resolve(window.MathJax);
    if (loading) return loading;
    window.MathJax = {
      startup: { typeset: false },
      options: { enableMenu: false, enableAssistiveMml: false, enableEnrichment: false, renderActions: { addMenu: [], checkLoading: [] } },
      loader: { load: [] },
      svg: { fontCache: 'none' },  // every glyph a path of its own: the figure needs nothing from the page
    };
    loading = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = '/static/vendor/mathjax/tex-svg-full.js';
      s.onload = () => {
        const mj = window.MathJax;
        if (mj && mj.startup && mj.startup.promise) mj.startup.promise.then(() => resolve(mj), reject);
        else reject(new Error('The maths typesetter did not start.'));
      };
      s.onerror = () => reject(new Error('The maths typesetter could not be loaded.'));
      document.head.append(s);
    });
    loading.catch(() => { loading = null; });
    return loading;
  }

  // ---------------------------------------------------------------- a label's own look, read up its ancestors
  // The figure's own style sheets, as [{sel: [simple selectors], css}]: a look sets a drawing's font in one
  // ("text,tspan{font-family:…}", static/figedit.js withSvgLook), and a sheet beats an attribute. Only the font was
  // read from attributes, so the words of a label were measured in the default serif and drawn in the look's wider
  // sans: every formula after them was put too early, on top of the words (the owner, 2026-12-15: "a lot of
  // components overlapping"). Simple selectors are read (a tag, .class, #id, *), which is what figures use.
  const sheets = new WeakMap();
  function rulesOf(node) {
    const root = node.ownerDocument && node.ownerDocument.documentElement && node.ownerDocument.documentElement.localName === 'svg'
      ? node.ownerDocument.documentElement : node.closest('svg');
    if (!root) return [];
    if (!sheets.has(root)) {
      const out = [];
      for (const st of root.querySelectorAll('style')) {
        const css = (st.textContent || '').replace(/\/\*[\s\S]*?\*\//g, '');
        for (let m, re = /([^{}]+)\{([^{}]*)\}/g; (m = re.exec(css));) out.push({ sel: m[1].split(',').map((x) => x.trim()).filter(Boolean), css: m[2] });
      }
      sheets.set(root, out);
    }
    return sheets.get(root);
  }
  const matches = (n, sel) => sel === '*' || sel === n.localName || (sel[0] === '.' && (n.getAttribute('class') || '').split(/\s+/).includes(sel.slice(1)))
    || (sel[0] === '#' && n.getAttribute('id') === sel.slice(1))
    || (/^[a-z]+\.[\w-]+$/i.test(sel) && sel.split('.')[0] === n.localName && (n.getAttribute('class') || '').split(/\s+/).includes(sel.split('.')[1]));
  function styleOf(node, prop) {
    const decl = new RegExp(`(?:^|;)\\s*${prop}\\s*:\\s*([^;]+)`, 'i');
    for (let n = node; n && n.nodeType === 1; n = n.parentNode) {
      const st = n.getAttribute('style') || '';
      const m = decl.exec(st);
      if (m) return m[1].trim();
      let sheet = '';
      for (const r of rulesOf(n)) if (r.sel.some((x) => matches(n, x))) { const d = decl.exec(r.css); if (d) sheet = d[1].replace(/\s*!important\s*$/i, '').trim(); }
      if (sheet) return sheet;
      const a = n.getAttribute(prop);
      if (a != null && a !== '') return a.trim();
      if (n.localName === 'svg' && !(n.parentNode && n.parentNode.namespaceURI === NS)) break;  // (not the page around it)
    }
    return '';
  }
  function px(v, fs) {
    const m = /^(-?[\d.]+)\s*(px|pt|em|%)?$/i.exec(String(v || '').trim());
    if (!m) return null;
    const n = parseFloat(m[1]);
    return m[2] === 'pt' ? n * 4 / 3 : m[2] === 'em' ? n * (fs || 16) : m[2] === '%' ? n / 100 * (fs || 16) : n;
  }
  let ctx2d = null;
  function measure(text, font) {
    ctx2d = ctx2d || document.createElement('canvas').getContext('2d');
    ctx2d.font = font;
    return ctx2d.measureText(text).width;
  }

  /** The pieces of `text`: [{math: bool, s}] */
  function pieces(text) {
    const out = [];
    let at = 0;
    MATH.lastIndex = 0;
    for (let m; (m = MATH.exec(text));) {
      if (m.index > at) out.push({ math: false, s: text.slice(at, m.index) });
      out.push({ math: true, s: m[1].replace(/\\\$/g, '\\$') });
      at = m.index + m[0].length;
    }
    if (at < text.length) out.push({ math: false, s: text.slice(at) });
    return out.map((p) => (p.math ? p : { ...p, s: p.s.replace(/\\\$/g, '$') }));
  }

  /** One formula as a detached <svg> of paths, or null when TeX can't read it. Its viewBox is in 1/1000 em with the
   *  baseline at y = 0. */
  function formula(mj, tex) {
    let node;
    try { node = mj.tex2svg(tex, { display: false }); } catch { return null; }
    const svg = node && node.querySelector('svg');
    if (!svg || svg.querySelector('[data-mjx-error], merror')) return null;
    return svg;
  }

  const KEEP = ['font-family', 'font-size', 'font-weight', 'font-style', 'fill', 'fill-opacity', 'opacity', 'letter-spacing', 'class', 'stroke', 'stroke-width', 'paint-order'];

  /** A line of a label (a <text>, or a <tspan> with a place of its own) rewritten as a <g> of text and formulas. */
  function typesetLine(mj, unit, text) {
    const host = unit.localName === 'tspan' ? unit.closest('text') || unit.parentNode : unit;
    const doc = unit.ownerDocument;
    const fs = px(styleOf(unit, 'font-size'), 16) || 16;
    const family = styleOf(unit, 'font-family') || 'serif';  // (an SVG with no font is drawn in the default, a serif)
    const weight = styleOf(unit, 'font-weight') || 'normal';
    const italic = styleOf(unit, 'font-style') || 'normal';
    const fill = styleOf(unit, 'fill') || 'currentColor';
    const anchor = styleOf(unit, 'text-anchor') || 'start';
    const base = styleOf(unit, 'dominant-baseline') || styleOf(unit, 'alignment-baseline') || '';
    const num = (n, a) => { const v = parseFloat((n.getAttribute(a) || '').split(/[\s,]+/)[0]); return Number.isFinite(v) ? v : null; };
    let x = num(unit, 'x'); if (x == null) x = num(host, 'x') || 0;
    let y = num(unit, 'y'); if (y == null) y = num(host, 'y') || 0;
    x += (num(unit, 'dx') || 0); y += (num(unit, 'dy') || 0);
    // the baseline the label sits on (a centred label's y is its middle)
    if (/middle|central/.test(base)) y += 0.34 * fs;
    else if (/hanging|text-before-edge|text-top/.test(base)) y += 0.8 * fs;
    const font = `${italic} ${weight} ${fs}px ${family}`;
    const parts = [];
    let w = 0;
    for (const p of pieces(text)) {
      if (p.math) {
        const f = formula(mj, p.s);
        if (f) {
          const vb = f.viewBox.baseVal;
          const k = fs / 1000;
          parts.push({ f, x: w, w: vb.width * k, h: vb.height * k, top: vb.y * k, vb });
          w += vb.width * k;
          continue;
        }
        p.s = `$${p.s}$`;  // TeX can't read it: its text, as written
      }
      if (!p.s) continue;
      parts.push({ s: p.s, x: w });
      w += measure(p.s, font);
    }
    if (!parts.some((p) => p.f)) return null;  // no formula TeX could read: the label stays as it was
    const x0 = x - (anchor === 'middle' ? w / 2 : anchor === 'end' ? w : 0);
    const g = doc.createElementNS(NS, 'g');
    g.setAttribute('class', 'rb-math-label');
    const tr = host.getAttribute('transform');
    if (tr) g.setAttribute('transform', tr);
    for (const p of parts) {
      if (p.f) {
        const s = doc.importNode(p.f, true);
        for (const a of ['style', 'role', 'focusable', 'aria-hidden', 'width', 'height']) s.removeAttribute(a);
        s.setAttribute('x', (x0 + p.x).toFixed(2));
        s.setAttribute('y', (y + p.top).toFixed(2));
        s.setAttribute('width', p.w.toFixed(2));
        s.setAttribute('height', p.h.toFixed(2));
        s.setAttribute('overflow', 'visible');
        s.setAttribute('color', fill === 'none' ? 'currentColor' : fill);  // its paths are filled with currentColor
        g.append(s);
      } else {
        const t = doc.createElementNS(NS, 'text');
        for (const a of KEEP) { const v = styleOf(unit, a); if (v && a !== 'class') t.setAttribute(a, v); }
        if (unit.getAttribute('class')) t.setAttribute('class', unit.getAttribute('class'));
        t.setAttribute('font-size', String(fs));
        t.setAttribute('x', (x0 + p.x).toFixed(2));
        t.setAttribute('y', y.toFixed(2));
        t.setAttribute('xml:space', 'preserve');
        t.setAttribute('style', 'white-space: pre');
        t.textContent = p.s;
        g.append(t);
      }
    }
    return g;
  }

  /** Typeset every label of `root` (an <svg> element in a detached document). */
  function typesetIn(mj, root) {
    let n = 0;
    for (const text of [...root.querySelectorAll('text')]) {
      if (!hasMath(text.textContent)) continue;
      const lines = [...text.querySelectorAll('tspan')].filter((t) => t.hasAttribute('x') || t.hasAttribute('y') || t.hasAttribute('dy'));
      if (lines.length) {
        // a label of several lines: each line that has maths becomes a group of its own, after the label
        let after = text;
        for (const line of lines) {
          if (!hasMath(line.textContent)) continue;
          const g = typesetLine(mj, line, line.textContent);
          if (!g) continue;
          after.after(g); after = g;
          line.remove();
          n++;
        }
        if (!text.textContent.trim()) text.remove();
      } else {
        const g = typesetLine(mj, text, text.textContent);
        if (g) { text.replaceWith(g); n++; }
      }
    }
    return n;
  }

  /** The SVG source with its maths typeset. */
  async function svg(src) {
    const s = String(src || '');
    if (!hasMath(s)) return s;
    let mj;
    try { mj = await load(); } catch { return s; }
    const doc = new DOMParser().parseFromString(s, 'image/svg+xml');
    const root = doc.documentElement;
    if (!root || root.localName !== 'svg' || doc.querySelector('parsererror')) return s;
    if (!typesetIn(mj, root)) return s;
    return new XMLSerializer().serializeToString(root);
  }

  /** The maths of an <svg> in the page typeset where it is (a chart Vega drew): its labels are replaced. */
  async function inPlace(el) {
    if (!el || !hasMath(el.textContent)) return 0;
    return typesetIn(await load(), el);
  }

  window.RBFigMath = { has: (s) => hasMath(s) && /<text\b/i.test(String(s)), svg, inPlace, load, _pieces: pieces };
})();
