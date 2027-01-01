/* research_brain: Edit figure (window.RBFigEdit).
 *
 * Every figure an AI writes (```chart, ```diagram, ```mermaid, ```svg) gets an "Edit figure" button. It opens a
 * panel with the figure on paper at the size it will print, and everything a paper or a talk needs changed:
 *
 *   Data     for a chart: a table of your own (pasted, a .csv or .tsv file chosen or dropped, also onto the chart
 *            itself) becomes its data, read by static/figures.js parseTable; you choose the columns for x, y (one
 *            or more), the series and the error bars over a first guess that needs no AI, with the preview live;
 *            your AI can be asked for the mapping (it is sent the column names and three sample rows). The table
 *            is kept in the chart ("table"), so the columns can be chosen again and Copy data gives it back
 *   Size     journal column widths (AIAA, AGU, Nature, Science and IEEE from the one table of them, static/figures.js
 *            VENUES, with the venue's smallest text and tallest figure; APS 8.6 and 17.8 cm), a 16:9 slide, or your
 *            own size; the shape (aspect ratio); the smallest text at that size, in points; and the journal every
 *            figure without a size of its own is for (static/looks.js keeps it)
 *   Text     font, sizes in points, colour, hide the title, and every word in the figure editable (titles, axis
 *            titles, legend entries, labels, notes)
 *   Colours  background (the app's, white, none or any colour, with its opacity), palettes made for papers
 *            (Okabe-Ito and Tol for colour blindness, Viridis, greys), each series' own colour, a greyscale check
 *   Marks    line width, markers and their size and shape, fill opacity, dashes and shapes per series (so a
 *            figure reads in black and white), grid, axis frame, legend place
 *   Layout   for diagrams: direction, spacing, edge routing, line weight, node fill, shadows
 *   Export   SVG at its physical size, PNG at 150 to 1200 DPI (the DPI written into the file, so Word and LaTeX
 *            place it at its size), PDF, and Copy as image
 *
 * Undo, Redo and Reset (back to what the AI wrote). Save keeps the style in the block itself, so it is saved
 * with the answer, copied with it and works with any AI and on any computer:
 *
 *   ```chart / ```diagram   a "rbStyle" key in the JSON
 *   ```mermaid              a last line "%% rbStyle {...}" (a mermaid comment)
 *   ```svg                  a comment "<!-- rbStyle {...} -->" before </svg>
 *
 * The drawing code (static/figures.js, static/visuals.js) reads it there through the functions at the end of this
 * file; a figure redone by Polish (static/harness.js) keeps it (carry).
 */
(() => {
  'use strict';
  const KEY = 'rbStyle';
  const EDITABLE = new Set(['chart', 'diagram', 'mermaid', 'svg']);
  const F = () => window.RBFigures || null;
  const say = (msg, kind = 'ok') => { const rb = window.__rb; if (rb && rb.toast) rb.toast(msg, kind); };

  // ------------------------------------------------------------------ choices
  const UNIT_PX = { mm: 96 / 25.4, cm: 96 / 2.54, in: 96, px: 1 };
  // the journals' column widths come from the one table of them (static/figures.js VENUES, loaded before this file)
  const JOURNAL = window.RBFigures ? [...window.RBFigures.venuePresets(), ...window.RBFigures.OTHER_WIDTHS] : [];
  const SIZES = [
    { id: 'auto', label: 'Natural size' },
    ...JOURNAL.map((p) => ({ id: p.id, label: p.label, w: p.w, unit: p.unit, kind: 'journal', ...(p.venue ? { venue: p.venue, col: p.col } : {}) })),
    { id: 'slide', label: 'Slide, 16:9, full (33.9 × 19.1 cm)', w: 33.867, h: 19.05, unit: 'cm', kind: 'slide' },
    { id: 'slidehalf', label: 'Slide, half (16 × 12 cm)', w: 16, h: 12, unit: 'cm', kind: 'slide' },
    { id: 'custom', label: 'Custom size' },
  ];
  const ASPECTS = [['', 'As drawn'], ['1.618', 'Golden (1.62 : 1)'], ['1.5', '3 : 2'], ['1.333', '4 : 3'], ['1.778', '16 : 9'], ['1', 'Square'], ['0.75', 'Tall (3 : 4)']];
  // text sizes that suit each kind of size, in points (journals ask for 5 to 7 pt at the least, at print size)
  const TEXT_FOR = { journal: { labelPt: 7, titlePt: 8, headPt: 9 }, slide: { labelPt: 16, titlePt: 18, headPt: 24 } };
  const FONTS = {
    helvetica: { label: 'Helvetica (app default)', css: 'Helvetica Neue, Helvetica, Arial, sans-serif' },
    arial: { label: 'Arial', css: 'Arial, Helvetica, sans-serif' },
    times: { label: 'Times New Roman', css: '\'Times New Roman\', Times, serif' },
    cmu: { label: 'Computer Modern (LaTeX, if installed)', css: '\'CMU Serif\', \'Latin Modern Roman\', \'Computer Modern\', \'Times New Roman\', serif' },
    palatino: { label: 'Palatino', css: 'Palatino, \'Palatino Linotype\', \'Book Antiqua\', serif' },
    georgia: { label: 'Georgia', css: 'Georgia, serif' },
    system: { label: 'System sans', css: 'system-ui, -apple-system, \'Segoe UI\', Roboto, sans-serif' },
    mono: { label: 'Monospace', css: 'Menlo, Consolas, \'DejaVu Sans Mono\', monospace' },
  };
  const PALETTES = {
    app: { label: 'App colours', c: null },
    okabe: { label: 'Okabe-Ito (colour-blind safe)', c: ['#0072B2', '#E69F00', '#009E73', '#D55E00', '#56B4E9', '#CC79A7', '#F0E442', '#000000'] },
    tolb: { label: 'Tol bright (colour-blind safe)', c: ['#4477AA', '#EE6677', '#228833', '#CCBB44', '#66CCEE', '#AA3377', '#BBBBBB'] },
    tolm: { label: 'Tol muted (colour-blind safe)', c: ['#332288', '#88CCEE', '#44AA99', '#117733', '#999933', '#DDCC77', '#CC6677', '#882255', '#AA4499'] },
    tableau: { label: 'Tableau 10', c: ['#4E79A7', '#F28E2B', '#E15759', '#76B7B2', '#59A14F', '#EDC948', '#B07AA1', '#FF9DA7', '#9C755F', '#BAB0AC'] },
    viridis: { label: 'Viridis (reads in greyscale)', c: ['#440154', '#3B528B', '#21918C', '#5EC962', '#FDE725', '#482878', '#2C728E', '#9FDA3A'] },
    greys: { label: 'Greys (black and white print)', c: ['#111111', '#7A7A7A', '#BDBDBD', '#454545', '#A0A0A0', '#D9D9D9'] },
    mono: { label: 'One colour (blue)', c: ['#2F5D8C'] },
    print: { label: 'Okabe-Ito for print (no yellow; Paper style)', c: ['#0072B2', '#D55E00', '#009E73', '#CC79A7', '#E69F00', '#56B4E9', '#000000', '#7F7F7F'] },
    accent: { label: 'Greys and one accent (Minimal style)', c: ['#1F4E79', '#4D4D4D', '#8C8C8C', '#BDBDBD', '#262626', '#A6A6A6'] },
  };
  const RAMPS = {
    app: { label: 'App blues', c: null },
    viridis: { label: 'Viridis', c: ['#440154', '#482878', '#3E4A89', '#31688E', '#26828E', '#1F9E89', '#35B779', '#6DCD59', '#B4DE2C', '#FDE725'] },
    cividis: { label: 'Cividis', c: ['#00224E', '#123570', '#3B496C', '#575D6D', '#707173', '#8A8779', '#A69D75', '#C4B56C', '#E4CF5B', '#FEE838'] },
    magma: { label: 'Magma', c: ['#000004', '#1C1044', '#4F127B', '#812581', '#B5367A', '#E55064', '#FB8761', '#FEC287', '#FCFDBF'] },
    blues: { label: 'Blues', c: ['#F7FBFF', '#DEEBF7', '#C6DBEF', '#9ECAE1', '#6BAED6', '#4292C6', '#2171B5', '#08519C', '#08306B'] },
    greys: { label: 'Greys', c: ['#FFFFFF', '#F0F0F0', '#D9D9D9', '#BDBDBD', '#969696', '#737373', '#525252', '#252525', '#000000'] },
  };
  const SHAPES = ['circle', 'square', 'triangle-up', 'diamond', 'cross'];
  const DPIS = [150, 300, 600, 1200];

  // ------------------------------------------------------------------ the style object
  const num = (v, lo, hi) => (typeof v === 'number' && Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : undefined);
  const hex = (v) => (typeof v === 'string' && /^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(v.trim()) ? v.trim() : undefined);
  const oneOf = (v, list) => (list.includes(v) ? v : undefined);
  // a name looked up in a table of choices: its own entries only ("constructor" or "__proto__" written by an AI
  // found the object's inherited ones, and the figure failed to draw)
  const own = (table, k) => typeof k === 'string' && Object.prototype.hasOwnProperty.call(table, k);
  // sizes a figure can sensibly have, per unit: 5 mm to 1 m (a poster), so an AI can't ask for a 480,000 px chart
  const SIZE_LIMIT = { mm: [5, 1000], cm: [0.5, 100], in: [0.2, 40], px: [20, 3780] };
  /** A style as written in a block (perhaps by an AI, perhaps hand-edited), kept to what is known and sensible. */
  function sane(x) {
    if (!x || typeof x !== 'object' || Array.isArray(x)) return null;
    const o = {};
    const put = (k, v) => { if (v !== undefined) o[k] = v; };
    put('font', own(FONTS, x.font) ? x.font : undefined);
    put('labelPt', num(x.labelPt, 4, 48)); put('titlePt', num(x.titlePt, 4, 60)); put('headPt', num(x.headPt, 4, 72));
    put('fk', num(x.fk, 0.5, 2.5));
    put('ink', hex(x.ink));
    put('bg', x.bg === 'transparent' ? 'transparent' : hex(x.bg));
    put('bgAlpha', num(x.bgAlpha, 0, 1));
    put('palette', own(PALETTES, x.palette) && x.palette !== 'app' ? x.palette : undefined);
    put('ramp', own(RAMPS, x.ramp) && x.ramp !== 'app' ? x.ramp : undefined);
    if (x.colors && typeof x.colors === 'object') {
      const c = {};
      for (const [k, v] of Object.entries(x.colors).slice(0, 60)) if (hex(v)) c[String(k).slice(0, 200)] = hex(v);
      if (Object.keys(c).length) o.colors = c;
    }
    put('lineW', num(x.lineW, 0.25, 8));
    put('markers', typeof x.markers === 'boolean' ? x.markers : undefined);
    put('markerSize', num(x.markerSize, 4, 600));
    put('markerShape', oneOf(x.markerShape, SHAPES));
    put('opacity', num(x.opacity, 0.05, 1));
    // (each series has its own dash and marker shape unless turned off: static/figures.js seriesChannels)
    put('dashes', x.dashes === false ? false : undefined);
    put('shapes', x.shapes === false ? false : undefined);
    put('grid', oneOf(x.grid, ['none', 'x', 'y', 'both']));
    put('frame', oneOf(x.frame, ['open', 'L', 'box', 'none']));
    put('legend', oneOf(x.legend, ['top', 'right', 'bottom', 'left', 'inside', 'none']));
    put('hideTitle', x.hideTitle === true ? true : undefined);
    if (x.size && typeof x.size === 'object') {
      const u = oneOf(x.size.unit, ['mm', 'cm', 'in', 'px']);
      const [lo, hi] = SIZE_LIMIT[u] || [0, 0];
      const w = u && x.size.w > 0 ? num(x.size.w, lo, hi) : undefined;
      const hh = u && x.size.h > 0 ? num(x.size.h, lo, hi) : undefined;
      if (u && w) o.size = { preset: typeof x.size.preset === 'string' ? x.size.preset.slice(0, 20) : 'custom', w, unit: u, ...(hh ? { h: hh } : {}) };
    }
    put('aspect', num(x.aspect, 0.2, 5));
    put('dpi', DPIS.includes(x.dpi) ? x.dpi : undefined);
    if (x.text && typeof x.text === 'object') {
      const t = {};
      for (const [k, v] of Object.entries(x.text).slice(0, 200)) if (typeof v === 'string' && k !== v) t[String(k)] = v.slice(0, 400);
      if (Object.keys(t).length) o.text = t;
    }
    put('direction', oneOf(x.direction, ['down', 'right', 'up', 'left']));
    put('space', num(x.space, 0.4, 3));
    put('route', oneOf(x.route, ['rounded', 'sharp', 'straight']));
    put('lineK', num(x.lineK, 0.3, 4));
    put('fillMode', oneOf(x.fillMode, ['tint', 'outline', 'solid']));
    put('flat', x.flat === true ? true : undefined);
    // the look it was given (Style under it, static/looks.js) and what a look sets that the panel doesn't
    put('look', oneOf(x.look, ['presentation', 'paper', 'minimal', 'expressive']));
    put('icons', x.icons === false ? false : undefined);
    put('radius', num(x.radius, 0, 16));
    put('emph', oneOf(x.emph, ['quiet']));
    return Object.keys(o).length ? o : null;
  }
  const isObj = (x) => x && typeof x === 'object' && !Array.isArray(x);
  // in a comment the text "--" isn't allowed (SVG) and a line ends a mermaid comment: written as JSON escapes
  const oneLine = (st) => JSON.stringify(st).replace(/--/g, '-\\u002d');
  const MM_LINE = /^[ \t]*%%[ \t]*rbStyle[ \t]+(\{.*\})[ \t]*$/m;
  const SVG_NOTE = /<!--\s*rbStyle\s+(\{[\s\S]*?\})\s*-->/;
  function parseLoose(s) { try { return JSON.parse(s); } catch { return null; } }
  function parseBlock(src) {
    const P = F();
    try { return P ? P.parseJSON(src, 'figure') : JSON.parse(src); } catch { return null; }
  }
  /** The style kept in a block (its parsed JSON, or the text of a mermaid or SVG block), or null. */
  function styleIn(x, lang) {
    if (isObj(x)) return sane(x[KEY]);
    const s = String(x == null ? '' : x);
    if (lang === 'mermaid') { const m = MM_LINE.exec(s); return m ? sane(parseLoose(m[1])) : null; }
    if (lang === 'svg' || /^\s*(<\?xml[^>]*>\s*)?<svg[\s>]/i.test(s)) { const m = SVG_NOTE.exec(s); return m ? sane(parseLoose(m[1])) : null; }
    if (!s.includes(KEY)) return null;
    const o = parseBlock(s);
    return isObj(o) ? sane(o[KEY]) : null;
  }
  /** The block without its style. */
  function bare(x, lang) {
    if (isObj(x)) { if (!(KEY in x)) return x; const o = { ...x }; delete o[KEY]; return o; }
    const s = String(x == null ? '' : x);
    if (lang === 'mermaid') return s.replace(/\n?^[ \t]*%%[ \t]*rbStyle[ \t]+\{.*\}[ \t]*$/m, '');
    return s.replace(/\s*<!--\s*rbStyle\s+\{[\s\S]*?\}\s*-->/, '');
  }
  /** The block's text with this style kept in it (none: the style taken out). */
  function withStyle(lang, src, style) {
    const st = sane(style);
    src = String(src);
    if (lang === 'mermaid') {
      const b = bare(src, 'mermaid').replace(/\s+$/, '');
      return st ? `${b}\n%% ${KEY} ${oneLine(st)}` : b;
    }
    if (lang === 'svg') {
      const b = bare(src, 'svg');
      if (!st) return b;
      const i = b.toLowerCase().lastIndexOf('</svg>');
      const note = `<!-- ${KEY} ${oneLine(st)} -->`;
      return i < 0 ? b + '\n' + note : b.slice(0, i) + note + '\n' + b.slice(i);
    }
    const o = parseBlock(src);
    if (!isObj(o)) return src;
    // the style spliced into the block's own text: everything the AI wrote stays as written (a 20-digit number,
    // "1.10", its layout), where reading and writing the JSON again rounded numbers and re-indented it all
    const spliced = spliceStyle(src, st);
    if (spliced != null) {
      const back = parseBlock(spliced);
      if (isObj(back) && JSON.stringify(bare(back)) === JSON.stringify(bare(o)) && JSON.stringify(sane(back[KEY])) === JSON.stringify(st)) return spliced;
    }
    delete o[KEY];
    if (st) o[KEY] = st;
    const indent = /\n( {2,4}|\t)"/.exec(src);
    return JSON.stringify(o, null, indent ? indent[1] : (src.includes('\n') ? 2 : 0));
  }
  /** Where the top-level object of a JSON text is, and where its "rbStyle" entry is: {open, close, key, end}
   *  (indexes into the text), or null when the text isn't one object. Strings are skipped whole. */
  function topLevel(text, key = KEY) {
    const start = text.indexOf('{');
    if (start < 0 || text.slice(0, start).trim()) return null;
    let depth = 0, i = start, keyAt = -1, keyEnd = -1, expectKey = true, lastKey = null, lastKeyAt = -1;
    for (; i < text.length; i++) {
      const c = text[i];
      if (c === '"') {
        const a = i;
        for (i++; i < text.length && text[i] !== '"'; i++) if (text[i] === '\\') i++;
        if (depth === 1 && expectKey) { lastKey = text.slice(a + 1, i); lastKeyAt = a; expectKey = false; }
        continue;
      }
      if (c === '{' || c === '[') { depth++; continue; }
      if (c === '}' || c === ']') {
        depth--;
        if (depth === 1 && keyAt >= 0 && keyEnd < 0) keyEnd = i + 1;
        if (depth === 0) break;
        continue;
      }
      if (depth !== 1) continue;
      if (c === ':' && lastKey === key && keyAt < 0) {
        keyAt = lastKeyAt;
        // a value that isn't an object or array: ends at the next comma or the closing brace
        let j = i + 1; while (/\s/.test(text[j] || '')) j++;
        if (text[j] !== '{' && text[j] !== '[') { let k = j; if (text[k] === '"') { for (k++; k < text.length && text[k] !== '"'; k++) if (text[k] === '\\') k++; k++; } while (k < text.length && !/[,}]/.test(text[k])) k++; keyEnd = k; }
      }
      if (c === ',') expectKey = true;
    }
    if (depth !== 0 || i >= text.length || text.slice(i + 1).trim()) return null;
    return { open: start, close: i, key: keyAt, end: keyEnd };
  }
  /** The block's text with "rbStyle" replaced, added before the closing brace, or taken out; null if it can't be. */
  function spliceStyle(src, st, key = KEY) {
    const t = topLevel(src, key);
    if (!t) return null;
    let text = src, close = t.close;
    if (t.key >= 0) {
      if (t.end < 0) return null;
      let a = t.key, b = t.end;
      let f = b; while (/\s/.test(text[f] || '')) f++;
      if (text[f] === ',') { b = f + 1; while (/\s/.test(text[b] || '')) b++; } else {
        let r = a - 1; while (r > t.open && /\s/.test(text[r])) r--;
        if (text[r] === ',') a = r;
      }
      text = text.slice(0, a) + text.slice(b);
      close -= b - a;
    }
    if (st == null) return text;
    let r = close - 1; while (r > t.open && /\s/.test(text[r])) r--;
    const multi = text.slice(t.open, close).includes('\n');
    const ind = (/\n( {1,8}|\t+)"/.exec(text) || [null, '  '])[1];
    const entry = `"${key}": ${JSON.stringify(st)}`;
    if (r === t.open) return text.slice(0, t.open + 1) + (multi ? `\n${ind}${entry}\n` : entry) + text.slice(close);
    return text.slice(0, r + 1) + (multi ? `,\n${ind}${entry}` : `, ${entry}`) + text.slice(r + 1);
  }
  /** A JSON block's text with one top-level entry set (value null: taken out), everything else as it was written;
   *  null when the text can't be spliced (not one plain JSON object). A figure's caption is kept this way. */
  function spliceKey(src, key, value) {
    const o = parseLoose(src);
    if (!isObj(o)) return null;
    const out = spliceStyle(String(src), value, key);
    if (out == null) return null;
    const back = parseLoose(out);
    if (!isObj(back)) return null;
    const want = { ...o }; delete want[key]; if (value != null) want[key] = value;
    const same = (a, b) => JSON.stringify(Object.keys(a).sort().map((k) => [k, a[k]])) === JSON.stringify(Object.keys(b).sort().map((k) => [k, b[k]]));
    return same(back, want) ? out : null;
  }
  /** A block made from another (a mermaid flowchart read as a diagram, a figure redone by Polish) keeps the style. */
  function carry(fromLang, toLang, fromSrc, toSrc) {
    try {
      const st = styleIn(fromSrc, fromLang);
      if (!st || styleIn(toSrc, toLang)) return toSrc;
      return withStyle(toLang, toSrc, st);
    } catch { return toSrc; }
  }

  // ------------------------------------------------------------------ applying a style
  const fontCss = (st) => (own(FONTS, st.font) ? FONTS[st.font].css : null);
  const pt2px = (pt) => +(pt * 96 / 72).toFixed(2);
  function rgb(h) { h = h.replace('#', ''); if (h.length === 3) h = h.split('').map((c) => c + c).join(''); return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)); }
  function luminance(h) {
    const c = rgb(h).map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }
  const lstar = (h) => { const y = luminance(h); return y > 0.008856 ? 116 * Math.cbrt(y) - 16 : 903.3 * y; };
  function rgba(h, a) { const [r, g, b] = rgb(h); return a == null || a >= 1 ? h : `rgba(${r},${g},${b},${a})`; }
  function paletteOf(st, t) {
    let cat = own(PALETTES, st.palette) && PALETTES[st.palette].c ? PALETTES[st.palette].c.slice() : (t.cat || []).slice();
    if (st.colors && st.colors['*']) cat = [st.colors['*'], ...cat.slice(1)];
    return cat;
  }
  /** The figure theme (static/figures.js theme()) with the style's background, text, palette and lines. */
  function theme(t0, st) {
    if (!st) return t0;
    const P = F();
    let t = { ...t0 };
    if (st.bg && st.bg !== 'transparent' && P) {
      const dark = luminance(st.bg) < 0.18;
      t = { ...(dark ? P.theme(true) : P.paper()), card: st.bg, sheet: st.bg };
    }
    if (st.font) t.font = fontCss(st);
    if (st.palette || (st.colors && st.colors['*'])) t.cat = paletteOf(st, t);
    if (own(RAMPS, st.ramp) && RAMPS[st.ramp].c) t.seq = RAMPS[st.ramp].c.slice();
    if (st.ink) { t.ink = st.ink; t.ink2 = st.ink; }
    if (st.lineK) t.lineK = st.lineK;
    if (st.flat) t.flat = true;
    if (st.fillMode) t.fillMode = st.fillMode;
    if (st.route) t.route = st.route;
    if (st.icons === false) t.icons = false;
    if (st.radius != null) t.radius = st.radius;
    if (st.emph) t.emph = st.emph;
    if (st.anatomy) t.sci = st.anatomy;  // the look's diagram anatomy (static/looks.js, static/figures.js SCI)
    return t;
  }
  /** The style a figure is drawn with: its look's base (static/looks.js, the default or the one kept in it) with
   *  its own edits over it; null when neither changes anything. */
  function drawStyle(x, lang) {
    const own = styleIn(x, lang);
    let st = window.RBLooks ? window.RBLooks.drawStyle(own) : own;
    if (lang === 'mermaid') {
      // a mermaid drawing takes its type, sizes and palette from its look in every look (mermaidSource), Expressive
      // with no edits too; and it must know whether a palette is the user's own or only the look's base
      if (!st) st = { look: window.RBLooks ? window.RBLooks.current() : 'presentation' };
      Object.defineProperty(st, 'ownPalette', { value: !!(own && own.palette !== undefined), enumerable: false });
    }
    return st;
  }
  /** The size the figure is drawn at, in CSS px (96 per inch), or null to fit the room. */
  function physical(st) {
    if (!st || !st.size) return null;
    // not rounded: 89 mm at 600 DPI is 2102 pixels (rounding to whole CSS px first made it 2100)
    const k = UNIT_PX[st.size.unit] || 1;
    return { w: st.size.w * k, h: st.size.h ? st.size.h * k : null };
  }
  function chartWidth(st, width) { const p = physical(st); return p ? Math.round(p.w) : width; }

  /** Words replaced (style.text: {"as drawn": "as wanted"}) anywhere a word is shown: titles, axis titles, legend
   *  entries and categories (data values, and the orders and domains made from them), labels and notes. Field
   *  names, types and expressions are left alone; an encoding titled by its field name gets the new title. */
  const NOT_TEXT = new Set(['field', 'type', 'mark', 'as', 'param', 'name', 'timeUnit', 'aggregate', 'format', 'formatType', 'orient', 'op',
    'expr', 'calculate', 'filter', 'test', 'groupby', 'fields', 'scheme', 'interpolate', 'shape', 'align', 'baseline', 'anchor', 'font',
    'fontWeight', 'color', 'fill', 'stroke', 'url', 'id', 'from', 'to', 'group', 'icon', 'style', 'direction', 'layout', 'kind', 'chart',
    'x', 'y', 'series', 'value', 'error', 'lo', 'hi', 'sort_by', 'unit', 'scale', 'stack', 'bin', 'resolve', 'cursor', 'strokeCap',
    'strokeJoin', 'role', 'axis_type']);
  const DATA_KEYS = new Set(['values', 'data', 'domain', 'sort', 'events']);
  // never changed: a transform names the data's own fields and values (a fold of "Control" renamed to "Vehicle"
  // found no "Vehicle" column, and that series' data was lost); an imputation or a parameter likewise
  const KEEP = new Set(['transform', 'impute', 'params', 'selection']);
  function remap(node, map, key, inData, hit) {
    // in the data (rows, categories, events) every value is a word that is shown; elsewhere, not names and types
    if (typeof node === 'string') {
      if ((inData || !NOT_TEXT.has(key)) && Object.prototype.hasOwnProperty.call(map, node)) { if (hit) hit.add(node); return map[node]; }
      return node;
    }
    if (Array.isArray(node)) { const d = inData || DATA_KEYS.has(key); return node.map((x) => remap(x, map, d ? '' : key, d, hit)); }
    if (!isObj(node)) return node;
    const out = {};
    for (const [k, v] of Object.entries(node)) out[k] = KEEP.has(k) ? v : remap(v, map, k, inData, hit);
    // an encoding (or a node) shown by its name: titled anew
    if (typeof node.field === 'string' && node.title === undefined && Object.prototype.hasOwnProperty.call(map, node.field) && node.type) out.title = map[node.field];
    return out;
  }
  const VIEW_KIDS = ['layer', 'hconcat', 'vconcat', 'concat'];
  function rowsOf(v, up) { return v && v.data && Array.isArray(v.data.values) ? v.data.values : up; }
  function walkViews(v, fn, rows) {
    if (!isObj(v)) return;
    const r = rowsOf(v, rows);
    fn(v, r);
    for (const k of VIEW_KIDS) if (Array.isArray(v[k])) v[k].forEach((c) => walkViews(c, fn, r));
    if (isObj(v.spec)) walkViews(v.spec, fn, r);
  }
  const markOf = (v) => (typeof v.mark === 'string' ? { type: v.mark } : isObj(v.mark) ? { ...v.mark } : null);
  const COLOR_CH = ['color', 'fill', 'stroke'];
  /** A Vega-Lite spec as the app made it (static/figures.js vlFor), with the style's marks, axes, legend, size,
   *  colours and words. */
  /** The colour chosen for a series, by the name it has in the data (a colour kept when the series is renamed),
   *  or by the name it is shown with (styles saved before). */
  function colourFor(st, shown) {
    if (!st.colors) return undefined;
    const inv = inverseText(st);
    const k = Object.prototype.hasOwnProperty.call(inv, shown) ? inv[shown] : shown;
    return st.colors[k] || st.colors[shown];
  }
  function inverseText(st) {
    const inv = {};
    for (const [k, v] of Object.entries(st.text || {})) if (!Object.prototype.hasOwnProperty.call(inv, v)) inv[v] = k;
    return inv;
  }
  /** Labels a word map couldn't reach in the spec (categories a transform makes, like a fold's): renamed where they
   *  are shown, on the axes, legends and headers, by a label expression. */
  function relabel(vl, map) {
    const pairs = Object.entries(map);
    if (!pairs.length) return;
    const lut = '{' + pairs.map(([k, v]) => `${JSON.stringify(k)}: ${JSON.stringify(v)}`).join(', ') + '}';
    const expr = `isValid(${lut}[datum.label]) ? ${lut}[datum.label] : datum.label`;
    const put = (o, k) => { if (o[k] === null) return; o[k] = { ...(isObj(o[k]) ? o[k] : {}) }; if (o[k].labelExpr === undefined) o[k].labelExpr = expr; };
    walkViews(vl, (v) => {
      const enc = v.encoding;
      if (!isObj(enc)) return;
      for (const [ch, e] of Object.entries(enc)) {
        if (!isObj(e) || !e.field || e.type === 'quantitative' || e.type === 'temporal') continue;
        if (ch === 'x' || ch === 'y') put(e, 'axis');
        else if (ch === 'row' || ch === 'column' || ch === 'facet') put(e, 'header');
        else if (['color', 'fill', 'stroke', 'shape', 'strokeDash', 'size', 'opacity'].includes(ch)) put(e, 'legend');
      }
    });
    if (isObj(vl.facet)) for (const ch of ['row', 'column']) if (isObj(vl.facet[ch]) && vl.facet[ch].field) put(vl.facet[ch], 'header');
  }
  function restyleVL(vl0, st, t) {
    let vl = JSON.parse(JSON.stringify(vl0));
    if (st.text) {
      const hit = new Set();
      vl = remap(vl, st.text, '', false, hit);
      // words the spec doesn't hold anywhere: categories made by a transform; renamed as labels. A word that is
      // also a new name elsewhere is left alone (relabelling it would rename the renamed series again).
      const targets = new Set(Object.values(st.text));
      const rest = {};
      for (const [k, v] of Object.entries(st.text)) if (!hit.has(k) && !targets.has(k)) rest[k] = v;
      relabel(vl, rest);
    }
    if (st.hideTitle) delete vl.title;
    const labelPx = st.labelPt ? pt2px(st.labelPt) : null;
    // room kept for names at the lines' ends grows with their type
    if (labelPx && isObj(vl.padding) && vl.padding.right > 14) vl.padding = { ...vl.padding, right: Math.ceil(vl.padding.right * labelPx / 11) };
    const cat = t && t.cat ? t.cat : paletteOf(st, {});
    walkViews(vl, (v, rows) => {
      const m = markOf(v);
      if (m) {
        const ty = m.type;
        if (ty === 'line' || ty === 'trail') {
          if (st.lineW) m.strokeWidth = st.lineW;
          if (st.markers === true) m.point = { filled: true, size: st.markerSize || 30, ...(st.markerShape ? { shape: st.markerShape } : {}) };
          if (st.markers === false) m.point = false;
          else if (isObj(m.point) && (st.markerSize || st.markerShape)) m.point = { ...m.point, ...(st.markerSize ? { size: st.markerSize } : {}), ...(st.markerShape ? { shape: st.markerShape } : {}) };
        }
        if (ty === 'rule' && st.lineW && m.strokeWidth) m.strokeWidth = Math.max(0.5, st.lineW * 0.6);
        if (ty === 'point' || ty === 'circle' || ty === 'square') {
          if (st.markerSize) m.size = st.markerSize;
          if (st.markerShape && ty === 'point') m.shape = st.markerShape;
        }
        if (st.opacity != null && ['bar', 'area', 'rect', 'arc', 'point', 'circle', 'square', 'boxplot'].includes(ty)) m.fillOpacity = st.opacity;
        if (ty === 'text' && labelPx) m.fontSize = +((m.fontSize || 11) * labelPx / 11).toFixed(1);
        if (ty === 'text' && st.ink && !m.color) m.color = st.ink;
        v.mark = m;
      }
      const enc = v.encoding;
      if (!isObj(enc)) return;
      for (const ch of ['x', 'y']) {
        const e = enc[ch];
        if (!isObj(e) || e.axis === null) continue;
        if (st.grid) e.axis = { ...(e.axis || {}), grid: st.grid === 'both' || st.grid === ch };
        if (st.frame && st.frame !== 'open') {
          const on = st.frame !== 'none';
          e.axis = { ...(e.axis || {}), domain: on, ticks: on, ...(on ? { domainColor: t.ink, tickColor: t.ink } : {}) };
        }
      }
      for (const ch of [...COLOR_CH, 'shape', 'strokeDash', 'size', 'opacity']) {
        const e = enc[ch];
        if (!isObj(e) || !e.field) continue;
        if (st.legend === 'none') e.legend = null;
        else if (st.legend) e.legend = { ...(isObj(e.legend) ? e.legend : {}), orient: st.legend === 'inside' ? 'top-right' : st.legend };
      }
      // each series' own colour: the scale's domain (as written, or the data's categories in Vega's order) and a
      // range with those colours, the palette's for the rest
      const named = st.colors ? Object.keys(st.colors).filter((k) => k !== '*') : [];  // keyed by the data's names
      for (const ch of COLOR_CH) {
        const e = enc[ch];
        if (!isObj(e) || !e.field || e.type === 'quantitative' || e.type === 'temporal') continue;
        if (named.length) {
          let dom = e.scale && Array.isArray(e.scale.domain) ? e.scale.domain : Array.isArray(e.sort) ? e.sort : null;
          if (!dom && rows) dom = [...new Set(rows.map((r) => r && r[e.field]).filter((x) => x !== undefined && x !== null))].sort((a, b) => (String(a) < String(b) ? -1 : String(a) > String(b) ? 1 : 0));
          if (dom && dom.some((d) => colourFor(st, String(d)))) e.scale = { ...(e.scale || {}), domain: dom, range: dom.map((d, i) => colourFor(st, String(d)) || cat[i % cat.length]) };
        }
        break;
      }
    });
    // the size: the whole figure (axes, legend and title in it) fills the width, and the height when one is set
    const single = !VIEW_KIDS.slice(1).some((k) => Array.isArray(vl[k])) && !vl.facet && !vl.repeat;
    const p = physical(st);
    if (single && p) {
      vl.width = Math.round(p.w);
      const h = p.h ? Math.round(p.h) : (st.aspect ? Math.round(p.w / st.aspect) : null);
      if (h) { vl.height = h; vl.autosize = { type: 'fit', contains: 'padding' }; } else vl.autosize = { type: 'fit-x', contains: 'padding' };
    } else if (single && st.aspect && typeof vl.width === 'number') {
      vl.height = Math.round(vl.width / st.aspect);
      vl.autosize = { type: 'fit', contains: 'padding' };
    }
    return vl;
  }
  /** Vega's config (static/figures.js chartConfig) with the style's type sizes, background, grid, frame and legend. */
  function vegaConfig(cfg0, st, t) {
    const cfg = JSON.parse(JSON.stringify(cfg0));
    const sub = (k) => (cfg[k] = cfg[k] || {});
    if (st.labelPt) {
      const px = pt2px(st.labelPt);
      sub('axis').labelFontSize = px; sub('legend').labelFontSize = px; sub('header').labelFontSize = px; sub('text').fontSize = px;
      if (!st.titlePt) { cfg.axis.titleFontSize = +(px * 1.05).toFixed(2); cfg.legend.titleFontSize = +(px * 1.05).toFixed(2); }
      cfg.legend.symbolSize = Math.round(Math.max(30, px * px * 0.7));
    }
    if (st.titlePt) { const px = pt2px(st.titlePt); sub('axis').titleFontSize = px; sub('legend').titleFontSize = px; sub('header').titleFontSize = px; }
    if (st.headPt) { const px = pt2px(st.headPt); sub('title').fontSize = px; cfg.title.subtitleFontSize = +(px * 0.8).toFixed(2); }
    if (st.bg) cfg.background = st.bg === 'transparent' ? null : rgba(st.bg, st.bgAlpha);
    if (st.grid) { sub('axisX').grid = st.grid === 'both' || st.grid === 'x'; sub('axisY').grid = st.grid === 'both' || st.grid === 'y'; }
    if (st.frame === 'L' || st.frame === 'box') {
      Object.assign(sub('axis'), { domain: true, ticks: true, domainColor: t.ink, tickColor: t.ink, domainWidth: 1, tickWidth: 1 });
      Object.assign(sub('axisY'), { domain: true, ticks: true });
      Object.assign(sub('axisBand'), { ticks: true });
      if (st.frame === 'box') Object.assign(sub('view'), { stroke: t.ink, strokeWidth: 1 });
    }
    if (st.frame === 'none') { Object.assign(sub('axis'), { domain: false, ticks: false }); }
    if (st.lineW) { sub('line').strokeWidth = st.lineW; }
    if (st.markerSize) sub('point').size = st.markerSize;
    if (st.markerShape) sub('point').shape = st.markerShape;
    if (st.legend && st.legend !== 'none') sub('legend').orient = st.legend === 'inside' ? 'top-right' : st.legend;
    if (st.ink) {
      Object.assign(sub('axis'), { labelColor: st.ink, titleColor: st.ink });
      Object.assign(sub('legend'), { labelColor: st.ink, titleColor: st.ink });
      Object.assign(sub('title'), { color: st.ink, subtitleColor: st.ink });
    }
    return cfg;
  }
  /** A ```diagram's JSON with the style's words, direction and group colours. */
  function restyleDiagram(d0, st) {
    let d = JSON.parse(JSON.stringify(d0));
    if (st.text) {
      const map = st.text;
      const has = (k) => Object.prototype.hasOwnProperty.call(map, k);
      // a node or group shown by its id (no label of its own) gets the new words as its label
      for (const list of [d.nodes, d.groups, d.steps]) if (Array.isArray(list)) for (const n of list) {
        if (isObj(n) && n.label === undefined && n.name === undefined && has(String(n.id))) n.label = map[String(n.id)];
      }
      d = remap(d, map, '');
    }
    if (st.direction) d.direction = st.direction;
    if (st.colors && Array.isArray(d.groups)) for (const g of d.groups) {
      if (!isObj(g)) continue;
      const c = colourFor(st, String(g.label != null ? g.label : g.id)) || st.colors[String(g.id)];
      if (c) { g.color = c; g._userColor = true; }  // chosen here: kept even in a look that draws groups in grey
    }
    return d;
  }
  function diagramOpts(st) {
    const o = {};
    if (st.font) o._font = fontCss(st);
    if (st.fk) o._fk = st.fk;
    if (st.space) o._space = st.space;
    if (st.route) o._route = st.route;
    if (st.direction) o._fixedDir = true;
    return o;
  }
  function restyleTimeline(s0, st) {
    let s = JSON.parse(JSON.stringify(s0));
    if (st.text) s = remap(s, st.text, '');
    if (st.hideTitle) { delete s.title; delete s.subtitle; }
    return s;
  }
  /** A font stack mermaid keeps in an init directive. Its directive sanitizer blanks a theme value with any character
   *  outside [0-9A-Za-z "#%(),.;], so "Helvetica, Arial, sans-serif" (the hyphen) or "'Times New Roman'" (the quotes)
   *  was emptied: the drawing then had no font, mermaid measured its labels in the page's font and they showed in the
   *  answer's (wider), cut short on screen and unlike the saved file. Quotes dropped (an unquoted name of plain words
   *  is valid CSS), "sans-serif" spelled out as common sans faces (no generic is left without a hyphen), other names
   *  with a hyphen left out. */
  const SANS = ['Helvetica Neue', 'Helvetica', 'Arial', 'Liberation Sans', 'Arimo', 'DejaVu Sans', 'Segoe UI', 'Roboto', 'Noto Sans'];
  function mmFont(css) {
    const out = [];
    for (let f of String(css || '').split(',')) {
      f = f.trim().replace(/^['"]|['"]$/g, '').trim();
      if (!f) continue;
      if (/^sans-serif$/i.test(f)) out.push(...SANS);
      else if (/^[0-9A-Za-z ]+$/.test(f)) out.push(f);
    }
    return [...new Set(out)].join(', ') || SANS.join(', ');
  }
  /* What each look means for a drawing Mermaid makes itself (a sequence, class, state, ER, Gantt or pie diagram: a
   * flowchart, xychart or timeline is drawn by the app's own renderers, static/figures.js). The type face and the
   * text size are those of the look's diagrams (static/figures.js SCI and CHART_LOOKS), so a sequence diagram beside
   * a flowchart reads as the same figure family: large for a talk, small Arial for a journal, light for Minimal,
   * Avenir for Expressive. The colours of anything that is a series (a pie's slices, an xychart's lines) are the
   * charts' one tested palette in every look. */
  const MM_LOOK = {
    presentation: { font: 'Helvetica Neue, Helvetica, Arial, sans-serif', size: 15 },
    paper: { font: 'Arial, Helvetica, sans-serif', size: 11.5 },
    minimal: { font: 'Helvetica Neue, Helvetica, Arial, sans-serif', size: 12.5 },
    expressive: { font: 'Avenir Next, Avenir, Segoe UI, Helvetica Neue, Helvetica, Arial, sans-serif', size: 14 },
  };
  /** A mermaid block with the style as an init directive (fonts, sizes, colours, spacing, curves) and its direction.
   *  opts: { dark, target, width }: the journal the figure is for (default: the one in the settings; null for none)
   *  and the width a Gantt chart is laid out at (default: the journal's column, else the room the chat has). */
  function mermaidSource(code, st, opts = {}) {
    const P = F(), LK = own(MM_LOOK, st.look) ? MM_LOOK[st.look] : MM_LOOK.presentation;
    // (a figure with a size of its own: that venue's floor, or none; else the journal in the settings)
    const T = opts.target !== undefined ? opts.target : (P && P.figTarget ? P.figTarget(st, null, true) : null);
    // the journal's smallest text, in px of the drawing (a CSS px is 0.75 pt when the drawing is not made smaller)
    const floor = T ? Math.ceil((T.minPt / 0.75) * 10) / 10 : 0;
    const px = (v) => Math.max(Math.round(v * (st.fk || 1) * 10) / 10, floor);
    const size = px(LK.size), face = mmFont(fontCss(st) || LK.font);
    // (a directive's theme starts from mermaid's own, Trebuchet at 16 px: the look's face and size are always given)
    // (the face and size are given at the top too: a sequence diagram takes its own from there, not from the theme)
    const tv = { fontFamily: face, fontSize: size + 'px' }, cfg = { theme: 'base', themeVariables: tv, flowchart: {}, htmlLabels: false, fontFamily: face, fontSize: size };
    // each kind of diagram has sizes of its own beside the theme's: a sequence's actors, messages and notes, an ER
    // diagram's names, a pie's title, slices and legend, a Gantt chart's bars, sections and dates
    cfg.sequence = { actorFontSize: size, messageFontSize: size, noteFontSize: Math.max(size - 1, floor), actorFontFamily: face, messageFontFamily: face, noteFontFamily: face };
    cfg.er = { fontSize: size };
    // (a pie has one width, about 600 px, whatever its text: for a column narrower than that its words are set larger,
    // so they are at the venue's smallest size once the pie is on the column)
    const pie = T && T.w < 600 ? Math.max(size, Math.min(floor * 600 / T.w, size * 2.4)) : size;
    Object.assign(tv, { pieTitleTextSize: Math.round(pie * 1.3) + 'px', pieSectionTextSize: Math.round(pie * 10) / 10 + 'px', pieLegendTextSize: Math.round(pie * 10) / 10 + 'px' });
    const bar = Math.max(Math.min(size, 13), floor, 10);
    // a Gantt chart is laid out at a width it is given (it took the page's, 1400 px, and was then fitted to the
    // chat: its 10 px dates showed at 4 px): the journal's column, else the room the chat has
    const mine = physical(st);
    const room = opts.width || (T ? T.w : mine ? mine.w : P && P.roomWidth ? P.roomWidth() : 0);
    cfg.gantt = { fontSize: bar, sectionFontSize: bar, ...(room ? { useWidth: Math.round(room) } : {}) };
    let css = `.titleText,.sectionTitle,.taskText,.taskTextOutsideRight,.taskTextOutsideLeft,.grid .tick text{font-family:${face}!important}`
      + `.grid .tick text{font-size:${Math.max(10, floor)}px!important}`
      // WebKit (the Mac window) does not hand a text's baseline on to the pieces inside it: a label mermaid centres
      // on its box (a sequence's actors, its notes) sat 3 to 5 px above the middle there, and in the pictures saved there
      + 'text tspan{dominant-baseline:inherit}'
      // (a pie's legend is set 12% narrower by mermaid: Helvetica Neue then shows in its bold condensed face)
      + '.legend text{font-stretch:normal!important}';
    if (st.anatomy) {
      // the scientific anatomy (static/figures.js SCI): white boxes with one thin dark outline, square corners,
      // straight connectors, plain edge labels, no tints; light or dark as drawn
      const dk = !!opts.dark, line = dk ? '#C9CDD0' : '#2B2F33', box = dk ? '#1E2429' : '#FFFFFF', band = dk ? '#232A30' : '#F3F4F2';
      Object.assign(tv, { primaryColor: box, mainBkg: box, secondaryColor: box, tertiaryColor: box, primaryBorderColor: line, nodeBorder: line,
        lineColor: line, clusterBkg: st.anatomy === 'paper' ? box : band, clusterBorder: st.anatomy === 'paper' ? (dk ? '#6B7177' : '#9A9FA4') : band,
        edgeLabelBackground: box, actorBkg: box, actorBorder: line, signalColor: line, noteBkgColor: band, noteBorderColor: line });
      cfg.flowchart.curve = 'linear';
      css += '.node rect,.node polygon,.node circle,.node path,rect.actor,.note,.cluster rect{stroke-width:1px!important}'
        + '.node rect,.cluster rect,rect.actor,.note{rx:0!important;ry:0!important}'
        + '.edgePath .path,.flowchart-link,.messageLine0,.messageLine1{stroke-width:1px!important}'
        + (st.anatomy === 'paper' ? '.cluster rect{stroke-dasharray:4 3}' : '')
        + 'svg *{filter:none!important}';
    }
    cfg.themeCSS = css;
    // series colours: the user's own palette (Edit figure) when there is one, else the charts' tested palette, in
    // every look (a look's base palette, Paper's or Minimal's, is not the user's choice: its charts ignore it too)
    const pal = P && P.palette ? P.palette()[opts.dark ? 'dark' : 'light'].cat : [];
    const own1 = st.ownPalette || !!(st.colors && st.colors['*']) || (st.palette && st.ownPalette === undefined);
    const cat = own1 ? paletteOf(st, { cat: pal }) : pal.slice();
    if (cat.length) {
      const tint = (c) => { const [r, g, b] = rgb(c); return '#' + [r, g, b].map((v) => Math.round(v * 0.14 + 255 * 0.86).toString(16).padStart(2, '0')).join(''); };
      const c = cat[0];
      if (!st.anatomy && (own1 || !opts.dark)) Object.assign(tv, { primaryColor: tint(c), mainBkg: tint(c), primaryBorderColor: c, nodeBorder: c });
      cat.slice(0, 12).forEach((x, i) => { tv['pie' + (i + 1)] = x; });
      tv.pieOpacity = '1';  // the slices in the palette's own colours, as its legend shows them (mermaid draws them at 70%)
      tv.xyChart = { plotColorPalette: cat.join(',') };
      // a Gantt chart's "today" line and its critical tasks: the palette's red (mermaid's own is pure #FF0000)
      const red = cat[2] || c;
      Object.assign(tv, { todayLineColor: red, critBorderColor: red, ...(opts.dark ? {} : { critBkgColor: tint(red) }) });
    }
    if (st.ink) Object.assign(tv, { primaryTextColor: st.ink, textColor: st.ink, lineColor: st.ink, titleColor: st.ink });
    if (st.space) { cfg.flowchart.nodeSpacing = Math.round(34 * st.space); cfg.flowchart.rankSpacing = Math.round(48 * st.space); }
    if (st.route) cfg.flowchart.curve = { rounded: 'basis', sharp: 'step', straight: 'linear' }[st.route];
    if (!Object.keys(cfg.flowchart).length) delete cfg.flowchart;
    let body = String(code);
    if (st.direction) {
      const dir = { down: 'TD', up: 'BT', right: 'LR', left: 'RL' }[st.direction];
      body = body.replace(/^(\s*(?:flowchart|graph)\b)[ \t]*(TD|TB|BT|LR|RL)?/im, (m0, a) => `${a} ${dir}`);
    }
    return `%%{init: ${JSON.stringify(cfg)}}%%\n${body}`;
  }

  /** An SVG (text) with the style's background, font, line weight (mermaid) and words. Inert: parsed, never run. */
  function finishSvg(svgText, st) {
    if (!st || !svgText) return svgText;
    let doc;
    try { doc = new DOMParser().parseFromString(String(svgText), 'image/svg+xml'); } catch { return svgText; }
    const svg = doc.documentElement;
    if (!svg || svg.nodeName.toLowerCase() !== 'svg' || doc.getElementsByTagName('parsererror').length) return svgText;
    const NS = 'http://www.w3.org/2000/svg';
    if (st.text) replaceWords(svg, st.text);
    const css = [];
    const font = fontCss(st);
    if (font) css.push(`text,tspan{font-family:${font}!important}`);
    if (st.lineK && svg.querySelector('.flowchart-link, .edgePath, .node')) {
      css.push(`.flowchart-link,.edgePath .path,.edge-thickness-normal{stroke-width:${(1.5 * st.lineK).toFixed(2)}px!important}`
        + `.node rect,.node polygon,.node circle,.node path{stroke-width:${(1 * st.lineK).toFixed(2)}px!important}`);
    }
    if (css.length) { const s = doc.createElementNS(NS, 'style'); s.textContent = css.join(''); svg.insertBefore(s, svg.firstChild); }
    if (st.bg) {
      if (svg.style) svg.style.removeProperty('background-color');
      if (st.bg !== 'transparent') {
        const vb = (svg.getAttribute('viewBox') || '').split(/[\s,]+/).map(Number);
        const [x, y, w, h] = vb.length === 4 && vb.every(Number.isFinite) ? vb : [0, 0, parseFloat(svg.getAttribute('width')) || 0, parseFloat(svg.getAttribute('height')) || 0];
        const r = doc.createElementNS(NS, 'rect');
        r.setAttribute('x', x); r.setAttribute('y', y); r.setAttribute('width', w || '100%'); r.setAttribute('height', h || '100%');
        r.setAttribute('fill', st.bg); if (st.bgAlpha != null && st.bgAlpha < 1) r.setAttribute('fill-opacity', String(st.bgAlpha));
        r.setAttribute('data-rb-bg', '1');
        const after = [...svg.children].find((c) => !/^(style|defs|title|desc)$/i.test(c.nodeName));
        svg.insertBefore(r, after || null);
      }
    }
    return new XMLSerializer().serializeToString(svg);
  }
  /** Words in a drawing replaced where a text (or one of its lines) reads exactly as one of the map's keys. */
  function replaceWords(root, map) {
    const has = (k) => Object.prototype.hasOwnProperty.call(map, k);
    for (const tx of root.querySelectorAll('text')) {
      const whole = (tx.textContent || '').replace(/​/g, '').trim();
      if (has(whole)) {
        const leaves = [...tx.querySelectorAll('tspan')].filter((s) => !s.querySelector('tspan') && s.textContent.replace(/​/g, '').trim());
        if (!leaves.length) { tx.textContent = map[whole]; continue; }
        leaves[0].textContent = map[whole];
        for (const l of leaves.slice(1)) l.textContent = '';
        continue;
      }
      for (const s of tx.querySelectorAll('tspan')) {
        if (s.querySelector('tspan')) continue;
        const w = s.textContent.trim();
        if (has(w)) s.textContent = map[w];
      }
    }
  }
  /** An ```svg block as it is shown: without its style note, with the style applied. */
  function svgSource(src) {
    const st = styleIn(src, 'svg');
    const out = st ? finishSvg(bare(src, 'svg'), st) : src;
    return withSvgLook(out, (st && st.look) || (window.RBLooks ? window.RBLooks.current() : null), st);
  }
  /* A hand-written SVG in the look. The owner, 2026-12-14: "the changing of styles for figures still doesn't work":
   * a drawing only changed its font (and went grey in Minimal), so every style looked the same. Each look now redraws
   * it: its inks, its surfaces, its line weights and its corners, as well as its type (the AI's own font-family is
   * overruled: a style sheet beats an attribute; the user's own font, Edit figure, wins).
   *   Presentation  the drawing as it was made, in the talk's type
   *   Paper         journal line art: black rules a little thinner, colour only where the drawing had colour and
   *                 darker (it prints), pale panels white, square corners
   *   Minimal       greys and hairlines: no colour at all, white surfaces, lighter text
   *   Expressive    stronger colour, heavier lines and type, rounded panels
   * ink: what is drawn (lines, text, dark fills); surface: a pale fill behind them. */
  const SVG_LOOK = {
    presentation: { font: '"Helvetica Neue",Helvetica,Arial,sans-serif', css: '' },
    paper: { font: 'Arial,Helvetica,sans-serif', css: '', line: 0.8, square: true,
      ink: (c) => (c.s < 0.2 ? (c.l < 0.62 ? hsl(0, 0, 0) : c) : hsl(c.h, Math.min(1, c.s * 1.05), Math.min(c.l, 0.36))),
      surface: (c) => (c.s < 0.2 ? hsl(0, 0, 1) : hsl(c.h, c.s * 0.5, 0.97)) },
    minimal: { font: '"Helvetica Neue",Helvetica,Arial,sans-serif', css: 'text{font-weight:400}', line: 0.6, square: true,
      ink: (c) => hsl(0, 0, Math.min(0.62, 0.22 + c.l * 0.5)), surface: () => hsl(0, 0, 1) },
    expressive: { font: '"Avenir Next",Avenir,"Segoe UI",system-ui,sans-serif', css: 'text{font-weight:600}', line: 1.45, round: 10, canvasGrad: true,
      ink: (c) => (c.s < 0.2
        ? (c.l < 0.45 ? hsl(246, 0.45, Math.max(0.16, c.l * 1.05)) : hsl(244, 0.22, c.l))
        : hsl(c.h, Math.min(1, c.s * 1.35 + 0.12), Math.min(c.l, 0.48))),
      surface: (c) => (c.s < 0.2
        ? hsl(250, 0.48, Math.max(0.94, Math.min(0.985, c.l)))
        : hsl(c.h, Math.min(1, c.s * 1.45 + 0.16), Math.max(0.84, c.l - 0.06))) },
  };
  const NAMED = { black: '#000000', white: '#ffffff', gray: '#808080', grey: '#808080', red: '#ff0000', blue: '#0000ff', green: '#008000',
    orange: '#ffa500', purple: '#800080', navy: '#000080', teal: '#008080', silver: '#c0c0c0', lightgray: '#d3d3d3', lightgrey: '#d3d3d3',
    darkgray: '#a9a9a9', darkgrey: '#a9a9a9', dimgray: '#696969', dimgrey: '#696969', crimson: '#dc143c', steelblue: '#4682b4', gold: '#ffd700' };
  function hsl(h, sat, l) { return { h, s: sat, l }; }
  /** "#rgb", "#rrggbb", "rgb(…)" or a common name as {h, s, l, a}; null for none, currentColor, url(#…) and what isn't a colour. */
  function readColor(v) {
    let t = String(v || '').trim().toLowerCase();
    if (NAMED[t]) t = NAMED[t];
    let r, g, b, a = 1, m;
    if ((m = /^#([0-9a-f]{3,8})$/.exec(t))) {
      const x = m[1];
      if (x.length === 3 || x.length === 4) { r = parseInt(x[0] + x[0], 16); g = parseInt(x[1] + x[1], 16); b = parseInt(x[2] + x[2], 16); }
      else if (x.length === 6 || x.length === 8) { r = parseInt(x.slice(0, 2), 16); g = parseInt(x.slice(2, 4), 16); b = parseInt(x.slice(4, 6), 16); }
      else return null;
    } else if ((m = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:[\s,/]+([\d.]+%?))?\s*\)$/.exec(t))) {
      r = +m[1]; g = +m[2]; b = +m[3];
      if (m[4]) a = m[4].endsWith('%') ? parseFloat(m[4]) / 100 : +m[4];
    } else return null;
    r /= 255; g /= 255; b /= 255;
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2, d = mx - mn;
    let h = 0;
    const sat = d ? d / (1 - Math.abs(2 * l - 1)) : 0;
    if (d) h = mx === r ? ((g - b) / d + 6) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
    return { h: h * 60, s: Math.min(1, sat), l, a };
  }
  function writeColor(c, a) {
    const k = (n) => { const q = (n + c.h / 30) % 12; return c.l - c.s * Math.min(c.l, 1 - c.l) * Math.max(-1, Math.min(q - 3, 9 - q, 1)); };
    const hex = [k(0), k(8), k(4)].map((x) => Math.round(Math.max(0, Math.min(1, x)) * 255).toString(16).padStart(2, '0')).join('');
    return a != null && a < 1 ? `rgba(${parseInt(hex.slice(0, 2), 16)},${parseInt(hex.slice(2, 4), 16)},${parseInt(hex.slice(4, 6), 16)},${a})` : '#' + hex;
  }
  /** A colour of the drawing in the look: a pale fill is a surface, everything else (and every line) is ink. */
  function lookColor(L, v, line) {
    const c = readColor(v);
    if (!c) return v;
    const fn = !line && c.l > 0.82 ? L.surface : L.ink;
    return fn ? writeColor(fn(c), c.a) : v;
  }
  const PAINTS = ['fill', 'stroke', 'stop-color', 'color', 'flood-color'];
  function withSvgLook(svg, look, st) {
    const L = SVG_LOOK[look];
    if (!L || !/<svg[\s>]/i.test(svg)) return svg;
    const css = (st && st.font ? '' : `text,tspan{font-family:${L.font}}`) + L.css;
    const sheet = css ? `<style data-rb-look="${look}">${css}</style>` : '';
    const tagged = (text) => (sheet ? text.replace(/<svg\b[^>]*>/i, (m) => m + sheet) : text);
    if (!L.ink && !L.line) return tagged(svg);
    let doc;
    try { doc = new DOMParser().parseFromString(String(svg), 'image/svg+xml'); } catch { return tagged(svg); }
    const root = doc.documentElement;
    if (!root || root.nodeName.toLowerCase() !== 'svg' || doc.getElementsByTagName('parsererror').length) return tagged(svg);
    const decl = (text) => text.replace(/(^|[;{\s])(fill|stroke|stop-color|color|flood-color)\s*:\s*([^;}!]+)/gi,
      (m, pre, prop, val) => `${pre}${prop}:${lookColor(L, val.trim(), /^stroke$/i.test(prop))}`)
      .replace(/(^|[;{\s])stroke-width\s*:\s*([\d.]+)(px)?/gi, (m, pre, w, px) => `${pre}stroke-width:${Math.max(0.5, +(w * (L.line || 1)).toFixed(2))}${px || ''}`);
    const NS = 'http://www.w3.org/2000/svg';
    const vb = (root.getAttribute('viewBox') || '').split(/[\s,]+/).map(Number);
    const hasVb = vb.length === 4 && vb.every(Number.isFinite) && vb[2] > 0 && vb[3] > 0;
    let expDefs = false, expBgSet = false;
    const ensureExpDefs = () => {
      if (expDefs) return;
      expDefs = true;
      const frag = new DOMParser().parseFromString(
        `<svg xmlns="${NS}"><defs data-rb-look-defs="expressive">`
        + '<linearGradient id="rb-exp-bg" x1="0%" y1="0%" x2="100%" y2="100%">'
        + '<stop offset="0%" stop-color="#F4F1FF"/><stop offset="55%" stop-color="#FAF8FF"/><stop offset="100%" stop-color="#FFF5EC"/>'
        + '</linearGradient>'
        + '<filter id="rb-exp-sh" x="-8%" y="-8%" width="118%" height="122%">'
        + '<feDropShadow dx="0" dy="3" stdDeviation="4" flood-color="#2B2168" flood-opacity="0.12"/>'
        + '</filter></defs></svg>',
        'image/svg+xml'
      ).documentElement.firstChild;
      root.appendChild(doc.importNode(frag, true));
    };
    const isCanvasRect = (el) => {
      if (el.parentNode !== root) return false;
      const rx = parseFloat(el.getAttribute('x') || 0), ry = parseFloat(el.getAttribute('y') || 0);
      const rw = parseFloat(el.getAttribute('width')), rh = parseFloat(el.getAttribute('height'));
      const fullPct = el.getAttribute('width') === '100%' && el.getAttribute('height') === '100%';
      return fullPct || (hasVb && Math.abs(rx - vb[0]) <= 2 && Math.abs(ry - vb[1]) <= 2 && rw >= vb[2] * 0.96 && rh >= vb[3] * 0.96);
    };
    for (const el of root.querySelectorAll('*')) {
      const tag = el.nodeName.toLowerCase();
      if (tag === 'style') { if (!el.hasAttribute('data-rb-look')) el.textContent = decl(el.textContent || ''); continue; }
      if (el.hasAttribute('data-rb-bg') || el.closest('[data-rb-look-defs]')) continue;  // the user's own background (Edit figure)
      const origFill = el.getAttribute('fill');
      if (L.ink) for (const p of PAINTS) if (el.hasAttribute(p)) el.setAttribute(p, lookColor(L, el.getAttribute(p), p === 'stroke'));
      if (el.hasAttribute('style')) el.setAttribute('style', decl(el.getAttribute('style')));
      if (L.line) {
        const own = el.getAttribute('stroke-width'), stroked = el.hasAttribute('stroke') && el.getAttribute('stroke') !== 'none';
        // a line with no width of its own or of a group above it is 1 wide
        if (own != null && Number.isFinite(parseFloat(own))) el.setAttribute('stroke-width', String(Math.max(0.5, +(parseFloat(own) * L.line).toFixed(2))));
        else if (stroked && !(el.closest('[stroke-width]')) && !/stroke-width/i.test(el.getAttribute('style') || '')) el.setAttribute('stroke-width', String(L.line));
      }
      if (tag === 'rect') {
        if (L.square) { el.removeAttribute('rx'); el.removeAttribute('ry'); }
        const w = parseFloat(el.getAttribute('width')), h = parseFloat(el.getAttribute('height'));
        if (L.canvasGrad && !(st && st.bg) && !expBgSet && isCanvasRect(el)) {
          const c = readColor(origFill);
          if (c && c.s < 0.2 && c.l > 0.9) {
            ensureExpDefs();
            el.setAttribute('fill', 'url(#rb-exp-bg)');
            expBgSet = true;
            continue;
          }
        }
        // a panel or a box gets round corners (and subtle depth in Expressive), never the sheet the drawing lies on or a thin bar
        if (L.round && Math.min(w, h) >= 24 && !isCanvasRect(el) && !(parseFloat(el.getAttribute('x') || 0) === 0 && parseFloat(el.getAttribute('y') || 0) === 0)) {
          if (!el.hasAttribute('rx')) el.setAttribute('rx', String(Math.min(L.round, Math.min(w, h) / 4)));
          if (L.canvasGrad && Math.min(w, h) >= 48 && !el.hasAttribute('filter') && el.getAttribute('fill') && el.getAttribute('fill') !== 'none') {
            ensureExpDefs();
            el.setAttribute('filter', 'url(#rb-exp-sh)');
          }
        }
      }
    }
    if (L.canvasGrad && !(st && st.bg) && !expBgSet && hasVb) {
      ensureExpDefs();
      const bg = doc.createElementNS(NS, 'rect');
      bg.setAttribute('x', String(vb[0])); bg.setAttribute('y', String(vb[1]));
      bg.setAttribute('width', String(vb[2])); bg.setAttribute('height', String(vb[3]));
      bg.setAttribute('fill', 'url(#rb-exp-bg)');
      const after = [...root.children].find((c) => !/^(style|defs|title|desc)$/i.test(c.nodeName));
      root.insertBefore(bg, after || null);
    }
    if (sheet) { const holder = new DOMParser().parseFromString(`<svg xmlns="http://www.w3.org/2000/svg">${sheet}</svg>`, 'image/svg+xml').documentElement.firstChild; root.insertBefore(doc.importNode(holder, true), root.firstChild); }
    return new XMLSerializer().serializeToString(root);
  }

  // ------------------------------------------------------------------ drawing a figure for the editor and exports
  /** The figure as SVG text on paper, as it is saved: {svg, w, h, series: [names], kind}. */
  async function renderFig(lang, src) {
    const P = F();
    if (lang === 'svg') {
      // its maths typeset, as in the answer (static/figmath.js); `plain` has the words as they were written
      const plain = svgSource(src);
      const svg = P && P.mathSvg ? await P.mathSvg(plain) : plain;
      const sz = svgSize(svg);
      return { svg: withNs(svg), plain, w: sz.w, h: sz.h, series: [], kind: 'svg', inert: true };
    }
    if (lang === 'mermaid') {
      // (as it is saved: in the paper colours, on the journal's column when one is chosen and it has no size of its own)
      if (P && P.paperMermaid) { const r = await P.paperMermaid(src, { plain: true }); return { svg: withNs(r.svg), w: r.w, h: r.h, series: [], kind: 'mermaid', target: r.target || null }; }
      const svg = await window.RBVisuals.mermaidSvg(src);
      const sz = svgSize(svg);
      return { svg: withNs(svg), w: sz.w, h: sz.h, series: [], kind: 'mermaid' };
    }
    if (lang === 'diagram') {
      const r = await P.diagramText(src, P.paper(), 900, { venue: true });
      const groups = Array.isArray(r.d && r.d.groups) ? r.d.groups.map((g) => String(g.label != null ? g.label : g.id)) : [];
      return { svg: r.svg, w: r.w, h: r.h, series: groups, kind: 'diagram', target: r.target || null };
    }
    const spec = P.parseJSON(src, 'chart');
    if (P.isSimple(bare(spec)) && P.checkSimple(bare(spec)) === 'timeline') {
      const r = P.styledTimeline(spec, P.paper(), 640);
      return { svg: r.svg, w: r.w, h: r.h, series: [], kind: 'timeline' };
    }
    const st = styleIn(spec);
    const view = await P.vegaView(spec, P.paper(), 'none', P.printWidth(bare(spec)), null, { venue: true });
    const target = view._rbTarget || null;
    let series = [], colors = [];
    for (const name of ['color', 'fill', 'stroke']) {
      try {
        const sc = view.scale(name);
        if (sc && sc.domain && typeof sc.domain === 'function' && sc.type !== 'linear' && sc.type !== 'sequential') {
          series = sc.domain().map(String); colors = series.map((x) => sc(x)); break;
        }
      } catch { /* no such scale */ }
    }
    let svg = await view.toSVG();
    if (window.RBFigures && window.RBFigures.mathSvg) svg = await window.RBFigures.mathSvg(svg);  // its maths typeset
    const check = view._rbCheck || null;  // what the figure check could not repair (static/figures.js)
    view.finalize();
    // a word the spec doesn't hold (an axis titled by Vega itself, "Count"): replaced on the drawing
    if (st && st.text) svg = finishSvg(svg, { text: st.text });
    const sz = svgSize(svg);
    // series told apart by more than colour: lines by their dashes, points by their shapes (static/figures.js)
    const told = /class="mark-line[^"]*role-mark/.test(svg) ? !(st && st.dashes === false) : /class="mark-symbol[^"]*role-mark/.test(svg) ? !(st && st.shapes === false) : false;
    return { svg, w: sz.w, h: sz.h, series, colors, kind: 'chart', told, check, target };
  }
  /** An SVG's ids (clip paths, gradients, markers) made its own: placed in the page, a "#clip1" of another figure
   *  in the chat was the one used, and clipped this one's labels away. */
  function ownIds(svg, pre) {
    const ids = new Set([...svg.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]));
    if (!ids.size) return svg;
    return svg.replace(/(\sid=")([^"]+)"/g, (m, a, id) => `${a}${pre}${id}"`)
      .replace(/url\(#([^)]+)\)/g, (m, id) => (ids.has(id) ? `url(#${pre}${id})` : m))
      .replace(/(href=")#([^"]+)"/g, (m, a, id) => (ids.has(id) ? `${a}#${pre}${id}"` : m))
      // and in its stylesheet (mermaid styles its drawing by its root's id)
      .replace(/(<style[^>]*>)([\s\S]*?)(<\/style>)/g, (m, a, css, z) => a + css.replace(/#([\w-]+)/g, (x, id) => (ids.has(id) ? `#${pre}${id}` : x)) + z);
  }
  function withNs(svg) { return /xmlns=/.test(svg.slice(0, 400)) ? svg : svg.replace(/<svg\b/i, '<svg xmlns="http://www.w3.org/2000/svg"'); }
  function svgSize(svg) {
    const head = (/<svg\b[^>]*>/i.exec(svg) || [''])[0];
    const attr = (n) => { const m = new RegExp(`\\s${n}="([\\d.]+)(px)?"`).exec(head); return m ? parseFloat(m[1]) : NaN; };
    const vb = /viewBox="([^"]+)"/i.exec(head);
    const v = vb ? vb[1].split(/[\s,]+/).map(Number) : null;
    let w = attr('width'), h = attr('height');
    if (!(w > 0) && v) w = v[2];
    if (!(h > 0) && v) h = v[3];
    if (v && w > 0 && !(h > 0)) h = (w * v[3]) / v[2];
    return { w: w > 0 ? w : 600, h: h > 0 ? h : 400 };
  }
  /** The SVG with its root sized as given (a viewBox kept, or added, so the drawing scales into it). */
  function sizedSvg(r, w, h) {
    const svg = withNs(r.svg);
    const head = (/<svg\b[^>]*>/i.exec(svg) || [''])[0];
    let h2 = head.replace(/\s(width|height)="[^"]*"/gi, '').replace(/\sstyle="[^"]*"/i, '');
    if (!/viewBox=/i.test(h2)) h2 = h2.replace(/<svg\b/i, `<svg viewBox="0 0 ${r.w} ${r.h}"`);
    h2 = h2.replace(/<svg\b/i, `<svg width="${w}" height="${h}"`);
    return svg.replace(head, h2);
  }
  /** The one way every export gets the figure as a standalone SVG of a given outer size (SVG, PNG, PDF and Copy all
   *  come through here): a shared exporter (static/figexport.js, window.RBFigExport.standalone, when present) makes
   *  it self-contained; otherwise the drawing as it is. */
  function standaloneSvg(r, w, h) {
    const svg = sizedSvg(r, w, h);
    const X = window.RBFigExport;
    if (X && typeof X.standalone === 'function') { try { const out = X.standalone(svg, { width: w, height: h, kind: r.kind }); if (typeof out === 'string' && out) return out; } catch { /* the drawing as it is */ } }
    return svg;
  }
  /** The SVG to save: its size written in the unit it was chosen in (89mm), so it places at that size anywhere. */
  function physicalSvg(r, st) {
    // (no size of its own: the journal target it was drawn for, static/figures.js figTarget)
    const size = (st && st.size) || (r.target ? { w: +r.target.mm.toFixed(3), unit: 'mm' } : null);
    if (!size) return standaloneSvg(r, r.w, r.h);
    const u = UNIT_PX[size.unit] || 1, ps = printSize(r, st);
    return standaloneSvg(r, +(ps.w / u).toFixed(3) + size.unit, +(ps.h / u).toFixed(3) + size.unit);
  }
  /** Its size at print: width and height in CSS px, and the scale from its drawing to print. With a height too (a
   *  slide), the figure fits inside width × height: a tall diagram at a slide's width was three slides tall. */
  function printSize(r, st) {
    const p = physical(st) || (r && r.target ? { w: r.target.w, h: null } : null);
    if (!p) return { w: r.w, h: r.h, k: 1 };
    const k = p.h ? Math.min(p.w / r.w, p.h / r.h) : p.w / r.w;
    return { w: r.w * k, h: r.h * k, k };
  }
  /** The smallest text in the drawing, in points at print size. */
  function smallestPt(svgText, k) {
    let doc;
    try { doc = new DOMParser().parseFromString(svgText, 'image/svg+xml'); } catch { return null; }
    const cssSize = (() => {
      // a mermaid drawing sets its sizes in a stylesheet: its usual size
      const m = /font-size:\s*([\d.]+)px/.exec(svgText);
      return m ? parseFloat(m[1]) : 16;
    })();
    let min = Infinity;
    const sizeOf = (e) => {
      for (let n = e; n && n.getAttribute; n = n.parentNode) {
        const a = n.getAttribute('font-size') || ((/font-size:\s*([\d.]+)/.exec(n.getAttribute('style') || '') || [])[1]);
        if (a) return parseFloat(a);
      }
      return cssSize;
    };
    for (const e of doc.querySelectorAll('text, tspan')) {
      if (e.nodeName === 'text' && e.querySelector('tspan[font-size]')) { /* its lines are measured */ }
      const own = [...e.childNodes].filter((c) => c.nodeType === 3).map((c) => c.data).join('').replace(/​/g, '').trim();
      if (!own) continue;
      const s = sizeOf(e);
      if (s > 0) min = Math.min(min, s);
    }
    return Number.isFinite(min) ? +(min * k * 0.75).toFixed(1) : null;
  }
  /** The words in a drawing that a person might change (not bare numbers like tick labels), in reading order. */
  function wordsOf(svgText) {
    let doc;
    try { doc = new DOMParser().parseFromString(svgText, 'image/svg+xml'); } catch { return []; }
    const seen = new Set(), out = [];
    for (const tx of doc.querySelectorAll('text')) {
      const w = (tx.textContent || '').replace(/​/g, '').trim();
      if (!w || seen.has(w) || /^[-+−]?[\d.,\s]+(%|k|M|e[-+]?\d+)?$/.test(w)) continue;
      seen.add(w); out.push(w);
      if (out.length >= 80) break;
    }
    return out;
  }

  // ------------------------------------------------------------------ pictures: PNG with its DPI, PDF, the clipboard
  async function rasterize(r, st, dpi) {
    const ps = printSize(r, st);
    // pixels for the print size at this DPI (96 CSS px to the inch). A canvas larger than the engine allows is
    // drawn at the largest DPI that fits, and said so. WebKit on a phone or tablet stops at 16.7 megapixels; on a
    // Mac (the desktop window) it draws and encodes far larger ones, as Chromium and Firefox do (kept to 80
    // megapixels and 32,767 a side, for memory): a 2 x 2 figure at two columns and 600 DPI is 20 to 30 megapixels,
    // and was saved at a lower resolution in the Mac window only. A canvas the engine refuses all the same (it
    // then draws nothing) is found by reading a pixel back, and drawn again within the small limit.
    const full = (ps.w / r.w) * (dpi / 96);
    const ua = navigator.userAgent || '';
    const webkit = /AppleWebKit/.test(ua) && !/Chrome|Chromium|Edg\//.test(ua);
    const handheld = webkit && (/iPhone|iPad|iPod/.test(ua) || navigator.maxTouchPoints > 1);
    const fit = (maxPx, maxSide) => {
      let k = full;
      const area = r.w * k * r.h * k;
      if (area > maxPx) k *= Math.sqrt(maxPx / area);
      if (Math.max(r.w, r.h) * k > maxSide) k *= maxSide / (Math.max(r.w, r.h) * k);
      return k;
    };
    const SMALL = [16_000_000, 16_384];
    let scale = handheld ? fit(...SMALL) : fit(80_000_000, 32_767);
    const img = new Image();
    const svg = standaloneSvg(r, r.w, r.h);
    await new Promise((res, rej) => { img.onload = res; img.onerror = () => rej(new Error('the figure did not draw as a picture')); img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg); });
    const c = document.createElement('canvas');
    let g = null;
    const works = () => {
      c.width = Math.max(1, Math.round(r.w * scale)); c.height = Math.max(1, Math.round(r.h * scale));
      g = c.getContext('2d');
      if (!g) return false;
      try {
        g.fillStyle = '#123456'; g.fillRect(c.width - 1, c.height - 1, 1, 1);
        const d = g.getImageData(c.width - 1, c.height - 1, 1, 1).data;
        g.clearRect(c.width - 1, c.height - 1, 1, 1);
        return d[0] === 0x12 && d[1] === 0x34 && d[2] === 0x56 && d[3] === 255;
      } catch { return false; }
    };
    if (!works() && scale > fit(...SMALL)) { scale = fit(...SMALL); works(); }
    const capped = scale < full * 0.999;
    // what isn't drawn is paper white unless a background was chosen: none, or a colour (with its opacity, which
    // the drawing paints itself; white under it made a 30% blue opaque)
    if (!(st && st.bg)) { g.fillStyle = '#FFFFFF'; g.fillRect(0, 0, c.width, c.height); }
    g.drawImage(img, 0, 0, c.width, c.height);
    // the resolution written into the file: the one asked for, or when the engine's limit lowered it, the one it
    // really has (its pixels over its print width in inches), so the stated print size stays right
    const got = capped ? c.width / (ps.w / 96) : dpi;
    return { canvas: c, dpi: got };
  }
  const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  function crc32(bytes) { let c = 0xFFFFFFFF; for (let i = 0; i < bytes.length; i++) c = CRC[(c ^ bytes[i]) & 0xFF] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; }
  /** A PNG with its resolution written in it (a pHYs chunk), so it is placed at its print size. */
  async function pngWithDpi(canvas, dpi) {
    const blob = await new Promise((res) => canvas.toBlob(res, 'image/png'));
    if (!blob) return null;
    const b = new Uint8Array(await blob.arrayBuffer());
    const ppm = Math.round(dpi / 0.0254);
    const chunk = new Uint8Array(21);
    const dv = new DataView(chunk.buffer);
    dv.setUint32(0, 9);
    chunk.set([0x70, 0x48, 0x59, 0x73], 4);  // pHYs
    dv.setUint32(8, ppm); dv.setUint32(12, ppm); chunk[16] = 1;
    dv.setUint32(17, crc32(chunk.subarray(4, 17)));
    const at = 8 + 25;  // after the signature and IHDR
    const out = new Uint8Array(b.length + 21);
    out.set(b.subarray(0, at)); out.set(chunk, at); out.set(b.subarray(at), at + 21);
    return new Blob([out], { type: 'image/png' });
  }
  /** Bytes compressed as TIFF's LZW (codes from 9 to 12 bits, most significant bit first, the table cleared when it
   *  is full, the code widths changing where libtiff's own writer changes them). */
  function lzwTiff(src) {
    const out = new Uint8Array(Math.ceil(src.length * 1.6) + 64);
    const table = new Int16Array(4096 * 256), used = new Int32Array(4096);
    let o = 0, acc = 0, bits = 0, next = 258, width = 9, nUsed = 0;
    const put = (code) => {
      acc = (acc << width) | code; bits += width;
      while (bits >= 8) { out[o++] = (acc >>> (bits - 8)) & 255; bits -= 8; }
      acc &= (1 << bits) - 1;
    };
    put(256);
    if (src.length) {
      let w = src[0];
      for (let i = 1; i < src.length; i++) {
        const key = (w << 8) | src[i], code = table[key];
        if (code) { w = code; continue; }
        put(w);
        table[key] = next++; used[nUsed++] = key;
        if (next === 4094) {
          put(256);
          for (let k = 0; k < nUsed; k++) table[used[k]] = 0;
          nUsed = 0; next = 258; width = 9;
        } else if (next === (1 << width)) width++;
        w = src[i];
      }
      put(w);
      // (the end code is read at the width the reader has by then: it adds an entry for the last code too)
      next++;
      if (next === 4094) { put(256); width = 9; } else if (next === (1 << width)) width++;
    }
    put(257);
    if (bits) out[o++] = (acc << (8 - bits)) & 255;
    return out.subarray(0, o);
  }
  /** A TIFF file of RGBA pixels (a canvas's): RGB, 8 bits a channel, on white where the picture is see-through,
   *  LZW-compressed in strips, with its resolution written in (XResolution, YResolution, in dots per inch), so it
   *  is placed at its print size. No CMYK: the colours are the screen's RGB, as in the PNG. */
  function tiffBytes(px, W, H, dpi) {
    const rowBytes = W * 3, rps = Math.max(1, Math.min(H, Math.floor(262144 / rowBytes) || 1)), nStrips = Math.ceil(H / rps);
    const strips = [];
    let total = 0;
    for (let s = 0; s < nStrips; s++) {
      const y0 = s * rps, rows = Math.min(rps, H - y0), raw = new Uint8Array(rows * rowBytes);
      for (let i = y0 * W * 4, j = 0, e = (y0 + rows) * W * 4; i < e; i += 4, j += 3) {
        const a = px[i + 3];
        if (a === 255) { raw[j] = px[i]; raw[j + 1] = px[i + 1]; raw[j + 2] = px[i + 2]; }
        else { const k = a / 255, w = 255 * (1 - k); raw[j] = Math.round(px[i] * k + w); raw[j + 1] = Math.round(px[i + 1] * k + w); raw[j + 2] = Math.round(px[i + 2] * k + w); }
      }
      const z = lzwTiff(raw);
      strips.push(z); total += z.length + (z.length & 1);
    }
    const tags = 14, ifdAt = 8 + total, ifdLen = 2 + tags * 12 + 4;
    const extraAt = ifdAt + ifdLen, software = 'research brain\0';
    const bpsAt = extraAt, xresAt = bpsAt + 6, yresAt = xresAt + 8, offsAt = yresAt + 8, cntAt = offsAt + (nStrips > 1 ? nStrips * 4 : 0);
    const softAt = cntAt + (nStrips > 1 ? nStrips * 4 : 0);
    const out = new Uint8Array(softAt + software.length + (software.length & 1)), dv = new DataView(out.buffer);
    out.set([0x49, 0x49, 42, 0]); dv.setUint32(4, ifdAt, true);
    const offs = [];
    let at = 8;
    for (const z of strips) { offs.push(at); out.set(z, at); at += z.length + (z.length & 1); }
    let p = ifdAt;
    dv.setUint16(p, tags, true); p += 2;
    const tag = (id, type, count, value) => { dv.setUint16(p, id, true); dv.setUint16(p + 2, type, true); dv.setUint32(p + 4, count, true); if (type === 3 && count === 1) dv.setUint16(p + 8, value, true); else dv.setUint32(p + 8, value, true); p += 12; };
    tag(256, 4, 1, W); tag(257, 4, 1, H); tag(258, 3, 3, bpsAt); tag(259, 3, 1, 5); tag(262, 3, 1, 2);
    tag(273, 4, nStrips, nStrips > 1 ? offsAt : offs[0]); tag(277, 3, 1, 3); tag(278, 4, 1, rps);
    tag(279, 4, nStrips, nStrips > 1 ? cntAt : strips[0].length); tag(282, 5, 1, xresAt); tag(283, 5, 1, yresAt);
    tag(284, 3, 1, 1); tag(296, 3, 1, 2); tag(305, 2, software.length, softAt);
    dv.setUint32(p, 0, true);
    for (let i = 0; i < 3; i++) dv.setUint16(bpsAt + i * 2, 8, true);
    const res = Math.round(dpi * 1000);
    for (const r of [xresAt, yresAt]) { dv.setUint32(r, res, true); dv.setUint32(r + 4, 1000, true); }
    if (nStrips > 1) strips.forEach((z, i) => { dv.setUint32(offsAt + i * 4, offs[i], true); dv.setUint32(cntAt + i * 4, z.length, true); });
    for (let i = 0; i < software.length; i++) out[softAt + i] = software.charCodeAt(i);
    return out;
  }
  /** The canvas as a TIFF file with its resolution written in (tiffBytes), or null when it cannot be read. */
  function tiffOf(canvas, dpi) {
    let px;
    try { px = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data; } catch { return null; }
    return new Blob([tiffBytes(px, canvas.width, canvas.height, dpi)], { type: 'image/tiff' });
  }
  /** The figure as a vector EPS made by the server (app/figpdf.py, POST /api/figures/eps) from its standalone SVG, at
   *  its print size in points: {blob, flattened} or {why}. Lines and fills stay vectors and the words are drawn as
   *  outlines; `flattened` counts the see-through paints made solid (PostScript has no transparency). */
  async function vectorEps(svgText, wPt, hPt, title) {
    try {
      const r = await fetch('/api/figures/eps', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ svg: svgText, width_pt: wPt, height_pt: hPt, title: title || null }) });
      if (!r.ok) {
        let why = '';
        try { why = (await r.json()).detail || ''; } catch { /* no detail */ }
        return { why: String(why).slice(0, 120) || `the server said ${r.status}` };
      }
      const blob = await r.blob();
      return blob && blob.size > 100 ? { blob, flattened: parseInt(r.headers.get('X-RB-Flattened') || '0', 10) || 0 } : { why: 'the EPS came back empty' };
    } catch (e) { return { why: 'the app could not be reached' }; }
  }
  /** An EPS the size of the figure at print that holds it as a picture (for a figure that cannot be drawn as vectors). */
  function epsOf(canvas, wPt, hPt) {
    const W = canvas.width, H = canvas.height;
    const px = canvas.getContext('2d').getImageData(0, 0, W, H).data;
    const head = `%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 ${Math.ceil(wPt - 1e-6)} ${Math.ceil(hPt - 1e-6)}\n%%HiResBoundingBox: 0 0 ${wPt.toFixed(4)} ${hPt.toFixed(4)}\n`
      + `%%Creator: research_brain\n%%LanguageLevel: 2\n%%Pages: 1\n%%EndComments\n%%Page: 1 1\ngsave ${wPt.toFixed(4)} ${hPt.toFixed(4)} scale /DeviceRGB setcolorspace\n`
      + `<< /ImageType 1 /Width ${W} /Height ${H} /BitsPerComponent 8 /Decode [0 1 0 1 0 1] /ImageMatrix [${W} 0 0 -${H} 0 ${H}] /DataSource currentfile /ASCIIHexDecode filter >> image\n`;
    const tail = '>\ngrestore\nshowpage\n%%Trailer\n%%EOF\n';
    const perLine = 39, n = W * H * 3, lines = Math.ceil(n / perLine);
    const out = new Uint8Array(head.length + n * 2 + lines + tail.length);
    let o = 0;
    for (let i = 0; i < head.length; i++) out[o++] = head.charCodeAt(i);
    const HEX = '0123456789abcdef';
    for (let i = 0, k = 0; i < W * H * 4; i += 4) {
      const a = px[i + 3] / 255;
      for (let c = 0; c < 3; c++, k++) {
        const v = a === 1 ? px[i + c] : Math.round(px[i + c] * a + 255 * (1 - a));
        out[o++] = HEX.charCodeAt(v >> 4); out[o++] = HEX.charCodeAt(v & 15);
        if (k % perLine === perLine - 1) out[o++] = 10;
      }
    }
    for (let i = 0; i < tail.length; i++) out[o++] = tail.charCodeAt(i);
    return new Blob([out.subarray(0, o)], { type: 'application/postscript' });
  }
  async function deflate(bytes) {
    if (typeof CompressionStream === 'undefined') return null;
    try {
      const cs = new CompressionStream('deflate');
      const out = new Response(new Blob([bytes]).stream().pipeThrough(cs));
      return new Uint8Array(await out.arrayBuffer());
    } catch { return null; }
  }
  /** The figure as a vector PDF made by the server (app/figpdf.py, POST /api/figures/pdf) from its standalone SVG, at
   *  its print size in points: {blob} or {why} when it can't be (the caller then saves a picture PDF). */
  async function vectorPdf(svgText, wPt, hPt, title) {
    try {
      const r = await fetch('/api/figures/pdf', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ svg: svgText, width_pt: wPt, height_pt: hPt, title: title || null }) });
      if (!r.ok) {
        let why = '';
        try { why = (await r.json()).detail || ''; } catch { /* no detail */ }
        return { why: String(why).slice(0, 120) || `the server said ${r.status}` };
      }
      const blob = await r.blob();
      return blob && blob.size > 100 ? { blob } : { why: 'the PDF came back empty' };
    } catch (e) { return { why: 'the app could not be reached' }; }
  }
  /** A one-page PDF the size of the figure at print, holding it as a picture at the chosen DPI (lossless). */
  async function pdfOf(canvas, wPt, hPt) {
    const W = canvas.width, H = canvas.height;
    const px = canvas.getContext('2d').getImageData(0, 0, W, H).data;
    const rgbB = new Uint8Array(W * H * 3), a = new Uint8Array(W * H);
    let alpha = false;
    for (let i = 0, j = 0; i < W * H; i++, j += 4) {
      rgbB[i * 3] = px[j]; rgbB[i * 3 + 1] = px[j + 1]; rgbB[i * 3 + 2] = px[j + 2]; a[i] = px[j + 3];
      if (px[j + 3] !== 255) alpha = true;
    }
    let img = await deflate(rgbB), filter = '/FlateDecode', smask = null;
    if (img && alpha) smask = await deflate(a);
    if (!img) {
      // no CompressionStream (an old engine): a JPEG at high quality on white
      const c2 = document.createElement('canvas'); c2.width = W; c2.height = H;
      const g = c2.getContext('2d'); g.fillStyle = '#FFFFFF'; g.fillRect(0, 0, W, H); g.drawImage(canvas, 0, 0);
      const b64 = c2.toDataURL('image/jpeg', 0.96).split(',')[1];
      img = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)); filter = '/DCTDecode';
    }
    const enc = new TextEncoder();
    const parts = [], offs = [];
    let len = 0;
    const push = (x) => { const b = typeof x === 'string' ? enc.encode(x) : x; parts.push(b); len += b.length; };
    const obj = (n, head, stream) => {
      offs[n] = len;
      push(`${n} 0 obj\n${head}\n`);
      if (stream) { push('stream\n'); push(stream); push('\nendstream\n'); }
      push('endobj\n');
    };
    const f = (v) => +v.toFixed(3);
    push('%PDF-1.4\n%\xE2\xE3\xCF\xD3\n');
    const content = enc.encode(`q ${f(wPt)} 0 0 ${f(hPt)} 0 0 cm /Im0 Do Q`);
    obj(1, '<< /Type /Catalog /Pages 2 0 R >>');
    obj(2, '<< /Type /Pages /Kids [3 0 R] /Count 1 >>');
    obj(3, `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${f(wPt)} ${f(hPt)}] /Resources << /XObject << /Im0 5 0 R >> >> /Contents 4 0 R >>`);
    obj(4, `<< /Length ${content.length} >>`, content);
    obj(5, `<< /Type /XObject /Subtype /Image /Width ${W} /Height ${H} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter ${filter} /Length ${img.length}${smask ? ' /SMask 6 0 R' : ''} >>`, img);
    if (smask) obj(6, `<< /Type /XObject /Subtype /Image /Width ${W} /Height ${H} /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length ${smask.length} >>`, smask);
    const n = smask ? 7 : 6;
    const xref = len;
    let x = `xref\n0 ${n}\n0000000000 65535 f \n`;
    for (let i = 1; i < n; i++) x += String(offs[i]).padStart(10, '0') + ' 00000 n \n';
    push(x);
    push(`trailer\n<< /Size ${n} /Root 1 0 R /Info << /Producer (research_brain) >> >>\nstartxref\n${xref}\n%%EOF\n`);
    return new Blob(parts, { type: 'application/pdf' });
  }

  // ------------------------------------------------------------------ the editor
  const CSS = `
.fe-sheet{position:fixed;inset:0;z-index:2100;background:rgba(15,18,20,.55);display:flex;align-items:center;justify-content:center;padding:18px}
.fe-card{background:var(--sheet,#F7F7F4);color:var(--ink,#15181B);border-radius:10px;box-shadow:0 20px 60px rgba(0,0,0,.35);width:min(1480px,100%);height:min(960px,100%);display:flex;flex-direction:column;overflow:hidden;font:13px/1.4 var(--sans,system-ui,sans-serif)}
.fe-bar{display:flex;align-items:center;gap:4px;padding:8px 10px 8px 16px;border-bottom:1px solid var(--rule,#D5D7D1);flex:none}
.fe-bar .t{font-weight:650;margin-right:auto;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.fe-bar button,.fe-panel button{font:500 12.5px var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);background:none;border:1px solid transparent;border-radius:6px;padding:5px 10px;cursor:pointer}
.fe-bar button:hover,.fe-panel button:hover{background:color-mix(in srgb,var(--ink,#15181B) 7%,transparent)}
.fe-bar button:disabled{opacity:.4;cursor:default;background:none}
.fe-bar button.fe-primary{background:var(--ink,#15181B);color:var(--sheet,#F7F7F4)}
.fe-bar button.fe-primary:hover{opacity:.88}
.fe-bar button[aria-pressed="true"]{border-color:var(--rule,#D5D7D1);background:color-mix(in srgb,var(--ink,#15181B) 8%,transparent)}
.fe-main{flex:1;display:flex;min-height:0}
.fe-stage{flex:1;min-width:0;display:flex;flex-direction:column;background:var(--ground,#EEEFEB)}
.fe-view{flex:1;min-height:0;overflow:auto;display:flex;align-items:center;justify-content:center;padding:24px}
.fe-paper{background:#FFFFFF;box-shadow:0 1px 3px rgba(0,0,0,.12),0 8px 30px rgba(0,0,0,.10);flex:none;position:relative;transform-origin:center center}
.fe-paper.fe-checker{background-color:#FFFFFF;background-image:linear-gradient(45deg,#E4E4E4 25%,transparent 25%),linear-gradient(-45deg,#E4E4E4 25%,transparent 25%),linear-gradient(45deg,transparent 75%,#E4E4E4 75%),linear-gradient(-45deg,transparent 75%,#E4E4E4 75%);background-size:14px 14px;background-position:0 0,0 7px,7px -7px,-7px 0}
.fe-paper>svg,.fe-paper>img{display:block;width:100%;height:100%}
.fe-paper.fe-grey{filter:grayscale(1)}
.fe-info{flex:none;display:flex;flex-wrap:wrap;gap:4px 16px;padding:8px 16px;border-top:1px solid var(--rule,#D5D7D1);color:var(--ink-2,#61676C);font-size:12px;background:var(--sheet,#F7F7F4)}
.fe-info b{color:var(--ink,#15181B);font-weight:600}
.fe-info .fe-bad{color:var(--red,#BD3A2C)}
.fe-info .fe-good{color:var(--moss,#4F7A55)}
.fe-err{color:var(--red,#BD3A2C);padding:20px;max-width:520px}
.fe-panel{width:340px;flex:none;overflow-y:auto;border-left:1px solid var(--rule,#D5D7D1);padding:4px 0 24px}
.fe-panel details{border-bottom:1px solid var(--rule,#D5D7D1)}
.fe-panel summary{cursor:pointer;padding:10px 16px;font-weight:650;list-style:none;display:flex;align-items:center;gap:6px;user-select:none}
.fe-panel summary::-webkit-details-marker{display:none}
.fe-panel summary::before{content:'';width:0;height:0;border:4px solid transparent;border-left:5px solid var(--ink-2,#61676C);transition:transform .12s;margin-right:2px}
.fe-panel details[open]>summary::before{transform:rotate(90deg) translateX(2px)}
.fe-sec{padding:0 16px 12px;display:grid;gap:8px}
.fe-row{display:grid;grid-template-columns:118px 1fr;align-items:center;gap:8px}
.fe-row>span{color:var(--ink-2,#61676C);font-size:12px}
.fe-row select,.fe-row input[type=text],.fe-row input[type=number],.fe-words input{font:13px var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);background:var(--ground,#EEEFEB);border:1px solid var(--rule,#D5D7D1);border-radius:6px;padding:4px 7px;min-width:0;width:100%;box-sizing:border-box;user-select:text;-webkit-user-select:text}
.fe-row input[type=range]{width:100%;accent-color:var(--ink,#15181B)}
.fe-pair{display:flex;gap:6px;align-items:center}
.fe-pair input[type=color]{width:34px;height:26px;padding:0;border:1px solid var(--rule,#D5D7D1);border-radius:6px;background:none;flex:none}
.fe-pair output{font-size:12px;color:var(--ink-2,#61676C);min-width:42px;text-align:right}
.fe-check{display:flex;gap:8px;align-items:center;font-size:12.5px}
.fe-words{display:grid;gap:6px}
.fe-words label{display:grid;gap:2px}
.fe-words small{color:var(--ink-3,#9A9EA0);font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fe-hint{color:var(--ink-3,#9A9EA0);font-size:11.5px}
.fe-differs{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;margin:0 0 10px;padding:8px 10px;border:1px solid var(--rule,#D5D7D1);border-radius:6px;font-size:12.5px;color:var(--ink-2,#61676C)}
.fe-differs button{flex:none}
.fe-exp{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.fe-exp button{border:1px solid var(--rule,#D5D7D1)!important}
.fe-swatches{display:grid;gap:6px}
.fe-data textarea{font:12px/1.4 var(--mono,ui-monospace,Menlo,monospace);color:var(--ink,#15181B);background:var(--ground,#EEEFEB);border:1px solid var(--rule,#D5D7D1);border-radius:6px;padding:6px 8px;width:100%;box-sizing:border-box;min-height:74px;resize:vertical;white-space:pre;overflow:auto}
.fe-data-btns{display:flex;flex-wrap:wrap;gap:6px}
.fe-data-btns button{border:1px solid var(--rule,#D5D7D1)!important}
.fe-data-sum{font-weight:600;overflow-wrap:anywhere}
.fe-data-note{color:var(--ink-2,#61676C);font-size:12px}
.fe-data-msg{font-size:12px;color:var(--ink-2,#61676C)}
.fe-data-msg.fe-bad{color:var(--red,#BD3A2C)}
.fe-data-ys{display:grid;gap:3px;max-height:150px;overflow:auto}
.fe-data-table{overflow:auto;max-height:132px;border:1px solid var(--rule,#D5D7D1);border-radius:6px;background:var(--ground,#EEEFEB)}
.fe-data-table table{border-collapse:collapse;font:11.5px/1.35 var(--sans,system-ui,sans-serif);font-variant-numeric:tabular-nums;white-space:nowrap}
.fe-data-table th,.fe-data-table td{padding:2px 8px;text-align:left;border-bottom:1px solid var(--rule,#D5D7D1)}
.fe-data-table th{font-weight:600;position:sticky;top:0;background:var(--ground,#EEEFEB)}
.fe-data-table th small{display:block;font-weight:400;color:var(--ink-3,#9A9EA0)}
.fe-data-table td.fe-num{text-align:right}
.fe-data-ai{display:flex;gap:6px}
.fe-data-ai input{flex:1;min-width:0;font:13px var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);background:var(--ground,#EEEFEB);border:1px solid var(--rule,#D5D7D1);border-radius:6px;padding:4px 7px}
.fe-data-ai button{border:1px solid var(--rule,#D5D7D1)!important;white-space:nowrap}
.fe-sheet.fe-dropping .fe-view{outline:2px dashed var(--machine,#4A6487);outline-offset:-10px}
.md-visual.fe-picked{outline:1.5px solid color-mix(in srgb,var(--machine,#4A6487) 55%,transparent);outline-offset:2px}
.md-visual.fe-drop{outline:2px dashed var(--machine,#4A6487);outline-offset:2px}
.md-visual.fe-drop::after{content:'Drop the table to draw this chart from it';position:absolute;left:50%;top:10px;transform:translateX(-50%);z-index:2;padding:4px 10px;border-radius:6px;background:var(--ink,#15181B);color:var(--sheet,#F7F7F4);font:500 12px var(--sans,system-ui,sans-serif);white-space:nowrap;pointer-events:none}
@media (max-width:820px){.fe-main{flex-direction:column}.fe-panel{width:auto;border-left:0;border-top:1px solid var(--rule,#D5D7D1);max-height:50%}}
`;
  let cssIn = false;
  const h = (tag, attrs = {}, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') e.className = v;
      else if (k === 'text') e.textContent = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const k of kids.flat()) if (k != null && k !== false) e.append(k);
    return e;
  };
  const clone = (x) => JSON.parse(JSON.stringify(x || {}));
  let openNow = null;

  // ---- a table dragged onto a chart or the editor (a .csv or .tsv file, or rows of text)
  const TABLE_FILE = /\.(csv|tsv|tab|txt|dat)$/i;
  const dragTypes = (e) => Array.from((e.dataTransfer && e.dataTransfer.types) || []);
  /** Whether what is dragged may be a table: a file that is not a PDF or a picture, or plain text. */
  function tableDrag(e) {
    const ty = dragTypes(e);
    if (ty.includes('Files')) {
      const items = Array.from((e.dataTransfer && e.dataTransfer.items) || []).filter((i) => i.kind === 'file');
      return !items.length || items.some((i) => !/^(application\/pdf|image\/|video\/|audio\/)/.test(i.type || ''));
    }
    return ty.includes('text/plain') && !ty.includes('text/uri-list');
  }
  /** The table that was dropped: { file } or { text }, or null (a PDF, a link: the app's own drop takes it). */
  function droppedTable(e) {
    const dt = e.dataTransfer;
    if (!dt) return null;
    const file = Array.from(dt.files || []).find((f) => TABLE_FILE.test(f.name) || /^text\/(csv|tab-separated-values|plain)$/.test(f.type || ''));
    if (file) return { file };
    if (dt.files && dt.files.length) return null;
    const text = dt.getData ? dt.getData('text/plain') : '';
    return text && F() && F().looksTabular && F().looksTabular(text) ? { text } : null;
  }
  /** The app's "drop PDFs here" sheet is not for a table: hidden while one is over a chart, and (done) its count of
   *  drags is settled, since the drop never reaches it. */
  function calmOverlay(done) {
    const o = document.getElementById('drop-overlay');
    if (o) o.hidden = true;
    if (!done) return;
    for (let i = 0; i < 12; i++) {
      const ev = new Event('dragleave');
      Object.defineProperty(ev, 'dataTransfer', { value: { types: ['Files'], files: [], items: [] } });
      window.dispatchEvent(ev);
    }
  }

  /** Opens the editor for a figure. src: the block's text; onSave(newSrc) keeps it, or gives false when it can't. */
  async function open(lang, src, { title, onSave } = {}) {
    if (!EDITABLE.has(lang)) return null;
    if (openNow) openNow.close(true);
    if (!cssIn) { document.head.append(h('style', { text: CSS })); cssIn = true; }
    const base0 = bare(lang === 'chart' || lang === 'diagram' ? (parseBlock(src) ? withStyle(lang, src, null) : src) : src, lang);
    let base = base0;  // what is drawn: the block as written, or the chart of your own table (Data, below)
    const first = styleIn(src, lang) || {};
    let st = clone(first);
    const past = [], future = [];
    let saved = JSON.stringify(sane(st) || {});
    let last = null, seq = 0, words = null, grey = false, escOnce = false, origSeries = null;

    // ---- the data of a chart: a table of your own, pasted or from a file (static/figures.js parseTable, tableChart).
    // `dat` says which table and which of its columns are x, y, the series and the error; it is part of every
    // history step, so Undo takes a table or a choice of columns back. The texts stay in `texts` (a step holds a
    // number, not the table).
    const P = F();
    let spec0 = null;
    try { spec0 = lang === 'chart' && P ? P.parseJSON(base0, 'chart') : null; } catch { spec0 = null; }
    const canData = !!(spec0 && P.parseTable && !(P.isPanels && P.isPanels(spec0)));
    const keep0 = spec0 || {};
    const texts = [], parsed = new Map();
    let dat = null, tb = null, drawn = null, dataMsg = null, replacing = false, dataOpen = false, aiBusy = null, aiTries = 0;
    if (canData) {
      const kept = P.tableOf(spec0);
      if (kept) { texts.push(spec0.table.text); dat = { t: 0, name: kept.table.name || '', header: kept.table.header, map: kept.map }; parsed.set('0:' + kept.table.header, kept.table); tb = kept.table; }
    }
    const dat0 = JSON.stringify(dat);
    const dataChanged = () => JSON.stringify(dat) !== dat0;
    function tableFor(d) {
      const k = d.t + ':' + d.header;
      if (!parsed.has(k)) parsed.set(k, P.parseTable(texts[d.t], { header: d.header, name: d.name }));
      return parsed.get(k);
    }
    const keepFor = (d) => (typeof d.title === 'string' ? { ...keep0, title: d.title } : keep0);
    /** `base` and `tb` made to agree with `dat` (after a change, an undo, a reset). */
    function rebase() {
      const was = base;
      tb = dat ? tableFor(dat) : null;
      if (!dataChanged()) { base = base0; drawn = null; }
      else { drawn = P.tableChart(tb, dat.map, keepFor(dat)); base = P.tableBlock(drawn.spec); }
      // other series and words now: the lists are made again from the new drawing
      if (base !== was) { words = null; origSeries = null; seriesKey = null; }
    }
    const snap = () => JSON.stringify([st, dat]);
    function restore(s) { [st, dat] = JSON.parse(s); if (canData) rebase(); }

    const bar = h('div', { class: 'fe-bar' });
    const name = h('span', { class: 't', text: 'Edit figure' + (title ? ': ' + title : '') });
    const undoB = h('button', { type: 'button', title: 'Undo (⌘Z)', text: 'Undo', onclick: () => undo() });
    const redoB = h('button', { type: 'button', title: 'Redo (⇧⌘Z)', text: 'Redo', onclick: () => redo() });
    // Reset rebuilds the controls too (they showed the old size, palette and words)
    const resetB = h('button', { type: 'button', title: 'Back to the figure as your AI wrote it', text: 'Reset', onclick: () => { change(() => { st = {}; if (canData) { dat = JSON.parse(dat0); rebase(); } }, true); build(); } });
    const greyB = h('button', { type: 'button', 'aria-pressed': 'false', title: 'See it as it prints in black and white', text: 'Greyscale', onclick: () => { grey = !grey; greyB.setAttribute('aria-pressed', String(grey)); paper.classList.toggle('fe-grey', grey); } });
    // Cancel asks first when there are changes, like Esc and a click outside
    const cancelB = h('button', { type: 'button', text: 'Cancel', onclick: () => { closing = 'esc'; close(); closing = ''; } });
    const saveB = h('button', { type: 'button', class: 'fe-primary', text: 'Save', title: 'Keep these changes in the answer (⌘S)', onclick: () => save() });
    bar.append(name, undoB, redoB, resetB, greyB, cancelB, saveB);
    const paper = h('div', { class: 'fe-paper' });
    const view = h('div', { class: 'fe-view' }, paper);
    const info = h('div', { class: 'fe-info', 'aria-live': 'polite' });
    const stage = h('div', { class: 'fe-stage' }, view, info);
    const panel = h('div', { class: 'fe-panel' });
    const card = h('div', { class: 'fe-card' }, bar, h('div', { class: 'fe-main' }, stage, panel));
    const sheet = h('div', { class: 'fe-sheet', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Edit figure' }, card);
    // focus goes back where it was when the editor closes (the "Edit figure" button)
    const opener = document.activeElement;
    document.body.append(sheet);

    const dirty = () => JSON.stringify(sane(st) || {}) !== saved || (canData && dataChanged());
    // the warning stays while it applies: the status line is rebuilt on every redraw, and a redraw landing just after
    // Cancel (a choice made a moment before) wiped it, so the next Cancel discarded the changes without a word
    const unsavedNote = () => h('span', { class: 'fe-bad fe-unsaved', text: 'Unsaved changes: press Cancel or Esc again to discard them, or Save.' });
    function close(force) {
      if (!force && dirty() && !escOnce && closing === 'esc') { escOnce = true; info.prepend(unsavedNote()); return; }
      sheet.remove(); window.removeEventListener('keydown', onKey, true); window.removeEventListener('resize', fit);
      document.removeEventListener('paste', onPaste, true);
      if (aiBusy) { try { aiBusy.abort(); } catch { /* done */ } }
      if (openNow === api) openNow = null;
      if (opener && opener.isConnected && typeof opener.focus === 'function') { try { opener.focus({ preventScroll: true }); } catch { /* gone */ } }
    }
    let closing = '';
    function onKey(e) {
      const mod = e.metaKey || e.ctrlKey;
      if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); closing = 'esc'; close(); closing = ''; return; }
      // Tab stays in the editor (it is a dialog: Tab went on to the page behind it)
      if (e.key === 'Tab') {
        const all = [...sheet.querySelectorAll('button, select, input, textarea, summary, [tabindex]:not([tabindex="-1"])')]
          .filter((x) => !x.disabled && x.getClientRects().length && !x.closest('details:not([open]) > .fe-sec'));
        // moved here every time: WebKit's own Tab skips buttons, and from the last field it left the editor
        if (all.length) {
          const i = all.indexOf(document.activeElement);
          const to = i < 0 ? all[0] : all[(i + (e.shiftKey ? -1 : 1) + all.length) % all.length];
          e.preventDefault();
          to.focus();
        }
        return;
      }
      // a select keeps no text of its own: Cmd+Z there undoes the last change (it is focused after every choice)
      const typing = e.target && /^(INPUT|TEXTAREA)$/.test(e.target.tagName) && e.target.type !== 'range' && e.target.type !== 'checkbox' && e.target.type !== 'color';
      if (mod && (e.key === 's' || e.key === 'S')) {
        e.preventDefault();
        // the field being typed in is kept first: its change is only sent when it loses focus
        const a = document.activeElement;
        if (a && sheet.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) a.blur();
        save();
        return;
      }
      if (mod && !typing && (e.key === 'z' || e.key === 'Z')) { e.preventDefault(); e.shiftKey ? redo() : undo(); return; }
      if (mod && !typing && (e.key === 'y' || e.key === 'Y')) { e.preventDefault(); redo(); }
    }
    window.addEventListener('keydown', onKey, true);
    sheet.addEventListener('mousedown', (e) => { if (e.target === sheet) { closing = 'esc'; close(); closing = ''; } });

    // ---- history: each change is one step (a slider's drag is one step, kept when it is let go)
    let pending = null;
    function change(fn, step = true) {
      // a step: kept in the history from where it began (a drag's first move, or now). A slider or colour picker
      // sends moves (not steps) and then a step when let go: the step is kept from the drag's start (it was lost).
      const before = pending || snap();
      if (!step && !pending) pending = before;
      fn();
      st = sane(st) || {};
      if (step) {
        pending = null;
        if (snap() !== before) { past.push(before); future.length = 0; }
      }
      escOnce = false;
      refreshButtons();
      draw();
    }
    function settle() { if (pending) { past.push(pending); future.length = 0; pending = null; refreshButtons(); } }
    function undo() { settle(); if (!past.length) return; future.push(snap()); restore(past.pop()); dataMsg = null; refreshButtons(); build(); draw(); }
    function redo() { if (!future.length) return; past.push(snap()); restore(future.pop()); dataMsg = null; refreshButtons(); build(); draw(); }
    function refreshButtons() { undoB.disabled = !past.length && !pending; redoB.disabled = !future.length; resetB.disabled = !Object.keys(st).length && !(canData && dataChanged()); }

    // ---- a table of your own as the chart's data
    const say2 = (text, bad) => { dataMsg = text ? { text, bad: !!bad } : null; };
    /** Draws the chart from this table (its text), with a first choice of columns that needs no AI. */
    function useTable(text, name) {
      if (!canData) { say('Only a chart of one plot can be drawn from a table.', 'info'); return false; }
      let t, g;
      try {
        t = P.parseTable(text, { name: name || '' });
        g = P.guessMap(t);
        P.tableChart(t, g, keep0);
      } catch (e) { say2((e && e.message) || 'This table could not be read.', true); dataOpen = true; build(); return false; }
      texts.push(t.text);
      const d = { t: texts.length - 1, name: t.name || '', header: t.header, map: P.saneMap(t, g) };
      parsed.set(d.t + ':' + d.header, t);
      replacing = false; dataOpen = true;
      say2(`Read ${t.rows.toLocaleString('en-US')} ${t.rows === 1 ? 'row' : 'rows'} and ${t.columns.length} ${t.columns.length === 1 ? 'column' : 'columns'}. The columns below are a first guess: change them as you need.`);
      change(() => { dat = d; rebase(); }, true);
      build();
      return true;
    }
    /** A file's table (.csv, .tsv, .txt). */
    async function useFile(file) {
      if (!file) return false;
      if (file.size > 8e6) { say2(`“${file.name}” is too large to read here (${Math.round(file.size / 1e6)} MB): at most 8 MB.`, true); dataOpen = true; build(); return false; }
      let text;
      try { text = await file.text(); } catch { say2(`“${file.name}” could not be read.`, true); dataOpen = true; build(); return false; }
      return useTable(text, file.name);
    }
    /** Other columns, or another kind of chart, for the table in use. False (and a message) when it cannot be drawn. */
    function setMap(next) {
      if (!dat || !tb) return false;
      const auto = (m) => P.saneMap(tb, { ...m, kind: 'auto' }).kind;
      let m = { ...dat.map, ...next }, r;
      // the kind follows the columns until you choose one yourself
      if (!('kind' in next) && dat.map.kind === auto(dat.map)) m.kind = 'auto';
      // the error column that belongs to the first y column goes with it, unless you chose one yourself
      if ('y' in next && !('error' in next) && (dat.map.error || null) === P.tableErrorFor(tb, dat.map.y[0])) m.error = m.y.length ? P.tableErrorFor(tb, m.y[0]) : null;
      try { m = P.saneMap(tb, m); r = P.tableChart(tb, m, keepFor(dat)); } catch (e) { say2((e && e.message) || 'These columns cannot be drawn.', true); build(); return false; }
      const title = typeof next.title === 'string' && next.title.trim() ? { title: next.title.trim() } : {};
      say2('');
      change(() => { dat = { ...dat, ...title, map: r.map }; rebase(); }, true);
      build();
      return true;
    }
    function setHeader(on) {
      if (!dat) return;
      const d = { ...dat, header: !!on };
      try { const t = tableFor(d); d.map = P.saneMap(t, P.guessMap(t)); P.tableChart(t, d.map, keepFor(d)); } catch (e) { say2((e && e.message) || 'This table could not be read that way.', true); build(); return; }
      say2('');
      change(() => { dat = d; rebase(); }, true);
      build();
    }
    /** Your AI chooses the columns: it is sent their names, types and three sample rows, never the table. */
    async function askAI(ask) {
      if (!dat || !tb || aiBusy) return false;
      const forT = dat.t, forH = dat.header, table = tb;
      aiBusy = window.AbortController ? new AbortController() : { abort() {} };
      const ctl = aiBusy;
      say2('Asking your AI which columns to draw…');
      build();
      const own = window.RB.typingIn(panel), had = own && own.value;
      const got = await P.askMapping(table, ask, ctl.signal || undefined, aiTries);
      const at = window.RB.typingIn(panel);
      if (at && (at !== own || at.value !== had)) await new Promise((r) => { window.RB.later(panel, r); });  // you went on typing in the panel, which is drawn again below
      if (aiBusy !== ctl || !sheet.isConnected) return false;
      aiBusy = null;
      if (!dat || dat.t !== forT || dat.header !== forH) { say2(''); build(); return false; }  // another table by now
      if (got.error) { aiTries++; say2(got.error, true); build(); return false; }
      const ok = setMap({ ...got.map, ...(got.title ? { title: got.title } : {}) });
      if (ok) { say2('Your AI chose these columns. The numbers are your table’s own.'); build(); }
      return ok;
    }
    function onPaste(e) {
      if (!canData || !sheet.isConnected) return;
      const t = e.target, a = document.activeElement;
      if (a && a !== document.body && !sheet.contains(a)) return;
      const field = t && t.closest ? t.closest('input, textarea') : null;
      if (field && !field.classList.contains('fe-data-in')) return;  // typing somewhere else: an ordinary paste
      const text = (e.clipboardData && e.clipboardData.getData('text/plain')) || '';
      if (!text.trim() || !P.looksTabular(text)) return;
      e.preventDefault(); e.stopPropagation();
      useTable(text, '');
    }
    document.addEventListener('paste', onPaste, true);
    if (canData) {
      sheet.addEventListener('dragover', (e) => { if (!tableDrag(e)) return; e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = 'copy'; sheet.classList.add('fe-dropping'); calmOverlay(false); });
      sheet.addEventListener('dragleave', (e) => { if (e.target === sheet || !sheet.contains(e.relatedTarget)) sheet.classList.remove('fe-dropping'); });
      sheet.addEventListener('drop', (e) => {
        sheet.classList.remove('fe-dropping');
        const got = droppedTable(e);
        if (!got) return;
        e.preventDefault(); e.stopPropagation(); calmOverlay(true);
        if (got.file) useFile(got.file); else useTable(got.text, '');
      });
    }

    // ---- the preview, drawn again a moment after each change (the latest wins)
    let timer = 0;
    function draw() { clearTimeout(timer); timer = setTimeout(drawNow, 90); }
    async function drawNow() {
      const my = ++seq;
      const cur = withStyle(lang, base, st);
      let r;
      try { r = await renderFig(lang, cur); } catch (e) {
        if (my !== seq) return;
        paper.replaceChildren(h('div', { class: 'fe-err', text: `This style can’t be drawn: ${(e && e.message) || e}. Undo the last change.` }));
        paper.style.width = ''; paper.style.height = ''; paper.style.transform = '';
        return;
      }
      if (my !== seq) return;
      last = r;
      if (r.inert) paper.replaceChildren(h('img', { alt: 'Figure', src: 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(r.svg) }));
      else paper.innerHTML = ownIds(r.svg, 'fe' + my + '-');
      const s = paper.firstElementChild;
      if (s && s.tagName.toLowerCase() === 'svg') { s.removeAttribute('style'); s.setAttribute('preserveAspectRatio', 'xMidYMid meet'); if (!s.getAttribute('viewBox')) s.setAttribute('viewBox', `0 0 ${r.w} ${r.h}`); }
      paper.classList.toggle('fe-checker', st.bg === 'transparent');
      fit();
      report();
      if (!words) { words = []; buildWords(); }
      if (r.series && seriesKey !== r.series.join('\u0000')) { seriesKey = r.series.join('\u0000'); buildSeries(); }
    }
    function fit() {
      if (!last) return;
      const ps = printSize(last, st);
      const W = view.clientWidth - 48, H = view.clientHeight - 48;
      const z = Math.min(2.5, W / ps.w, H / ps.h);
      paper.style.width = ps.w + 'px'; paper.style.height = ps.h + 'px';
      paper.style.transform = `scale(${z})`;
      // the scaled paper keeps its layout box: the room around it is set so it centres without scrolling
      paper.style.margin = `${(ps.h * z - ps.h) / 2}px ${(ps.w * z - ps.w) / 2}px`;
      paper.dataset.zoom = z.toFixed(3);
    }
    window.addEventListener('resize', fit);
    function report() {
      const r = last, ps = printSize(r, st), out = [];
      const u = st.size ? st.size.unit : r.target ? 'mm' : null;
      const T = r.target || null;  // the journal it is for: its own size's venue, or the one in the settings
      const fmt = (px) => (u ? `${+(px / UNIT_PX[u]).toFixed(u === 'mm' ? 0 : 2)} ${u}` : `${Math.round(px)} px`);
      out.push(h('span', {}, 'Size ', h('b', { text: `${fmt(ps.w)} × ${fmt(ps.h)}` })));
      const z = parseFloat(paper.dataset.zoom || '1');
      out.push(h('span', { text: `shown at ${Math.round(z * 100)}%` }));
      const pt = smallestPt(r.svg, ps.k);
      if (pt != null) {
        const low = pt < (st.size && /^slide/.test(st.size.preset || '') ? 12 : T ? T.minPt - 0.05 : 5.5);
        out.push(h('span', { class: low ? 'fe-bad' : '' }, 'Smallest text ', h('b', { text: `${pt} pt` }), low ? (st.size && /^slide/.test(st.size.preset || '') ? ': small for a slide, make the text larger' : T ? `: below the ${T.minPt} pt ${T.name.split(',')[0]} asks for: make the text larger` : ': below what journals accept (5 to 7 pt): make the text larger') : ''));
        if (T) out.push(h('span', { class: 'fe-target', text: `For ${T.name}` }));
      }
      const gw = greyWarning(r);
      if (gw) out.push(h('span', { class: gw.ok ? 'fe-good' : 'fe-bad', text: gw.text }));
      // taller than a journal's page (about 247 mm of text block)
      const tallest = T ? T.maxHmm : 247;
      if ((st.size || T) && !/^slide/.test((st.size && st.size.preset) || '') && ps.h / UNIT_PX.mm > tallest + 0.5) {
        out.push(h('span', { class: 'fe-bad fe-tall', text: T ? `Taller than ${T.name.split(',')[0]} allows (${Math.round(ps.h / UNIT_PX.mm)} mm, at most ${tallest} mm): choose a wider size, a wider shape, or Left to right`
          : `Taller than a journal page (${Math.round(ps.h / UNIT_PX.mm)} mm, a page holds about 247 mm): choose a wider size, a wider shape, or Left to right` }));
      }
      // two series given the same name: drawn as one
      const merged = sameNames();
      if (merged) out.push(h('span', { class: 'fe-bad fe-merged', text: `“${merged[0]}” and “${merged[1]}” now have the same name, so their data is drawn as one series` }));
      for (const m of layoutProblems()) out.push(h('span', { class: 'fe-bad fe-layout', text: m }));
      // what the figure check found and could not repair itself (no units on an axis, text cut short)
      for (const m of (r.check && r.check.open) || []) out.push(h('span', { class: 'fe-bad fe-figcheck', text: `Check: ${m}` }));
      if (escOnce && dirty()) out.unshift(unsavedNote());
      info.replaceChildren(...out);
    }
    /** Two series (as your AI wrote them) whose new names are the same, or null. */
    function sameNames() {
      if (!origSeries || origSeries.length < 2 || !st.text) return null;
      const by = new Map();
      for (const n of origSeries) {
        const to = Object.prototype.hasOwnProperty.call(st.text, n) ? st.text[n] : n;
        if (by.has(to)) return [by.get(to), n];
        by.set(to, n);
      }
      return null;
    }
    /** Text that runs past the figure's edge, or a plot squeezed to nothing (a very long name at a line's end), in
     *  the drawing as previewed. */
    function layoutProblems() {
      const svg = paper.firstElementChild, out = [];
      if (!svg || svg.tagName.toLowerCase() !== 'svg') return out;
      const box = paper.getBoundingClientRect(), z = parseFloat(paper.dataset.zoom || '1') || 1, slack = 2 * z;
      let past = 0;
      for (const t of svg.querySelectorAll('text')) {
        if (!(t.textContent || '').trim()) continue;
        const b = t.getBoundingClientRect();
        if (!b.width) continue;
        if (b.left < box.left - slack || b.right > box.right + slack || b.top < box.top - slack || b.bottom > box.bottom + slack) past++;
      }
      if (past) out.push(`${past === 1 ? 'Some text runs' : `${past} pieces of text run`} past the figure’s edge: shorten them or make the text smaller`);
      if (isChart) {
        // the plot's own area (Vega's frame for each view): a sliver when the labels took the room
        const frames = [...svg.querySelectorAll('.role-frame > g > .background, .mark-group.role-scope > g > .background, g.mark-group > g > path.background')];
        const plots = frames.map((f) => f.getBoundingClientRect()).filter((b) => b.width || b.height);
        if (plots.length && plots.every((b) => b.width < Math.max(24, box.width * 0.08) || b.height < Math.max(24, box.height * 0.08))) out.push('The plot has almost no room left: shorten the long labels or move the legend');
      }
      return out;
    }
    /** Series that print as the same grey, told by their lightness (CIE L*). */
    function greyWarning(r) {
      const cols = (r.colors && r.colors.length ? r.colors : []).filter((c) => typeof c === 'string' && /^#[0-9a-f]{6}$/i.test(c));
      if (cols.length < 2) return null;
      if (r.told) return { ok: true, text: 'Series told apart by line or marker too: reads in black and white' };
      const L = cols.map(lstar);
      let worst = Infinity, pair = null;
      for (let i = 0; i < L.length; i++) for (let j = i + 1; j < L.length; j++) { const d = Math.abs(L[i] - L[j]); if (d < worst) { worst = d; pair = [i, j]; } }
      if (worst >= 12) return { ok: true, text: 'Greyscale: every series a different grey' };
      const nm = (i) => (r.series[i] != null ? `“${r.series[i]}”` : `series ${i + 1}`);
      return { ok: false, text: `Greyscale: ${nm(pair[0])} and ${nm(pair[1])} print as the same grey (keep dashes and shapes on, or use Viridis or Greys)` };
    }

    // ---- the controls
    const isChart = lang === 'chart', isDiag = lang === 'diagram' || lang === 'mermaid';
    const sec = (titleText, openIt, ...rows) => h('details', openIt ? { open: true } : {}, h('summary', { text: titleText }), h('div', { class: 'fe-sec' }, ...rows));
    const row = (label, ctl) => {
      // a label names only the first control in it: the others (a colour's hex code, a size's height and unit)
      // get their own names
      if (ctl && ctl.querySelectorAll) {
        const els = [...(ctl.matches('input, select') ? [ctl] : []), ...ctl.querySelectorAll('input, select')];
        els.slice(1).forEach((x) => { if (!x.getAttribute('aria-label')) x.setAttribute('aria-label', `${label}: ${x.dataset.name || (x.type === 'text' ? 'colour code' : x.tagName === 'SELECT' ? 'unit' : x.placeholder || x.type)}`); });
      }
      return h('label', { class: 'fe-row' }, h('span', { text: label }), ctl);
    };
    const select = (opts, val, on) => {
      const s = h('select', { onchange: () => on(s.value) }, ...opts.map(([v, l]) => h('option', { value: v, text: l })));
      s.value = val == null ? '' : String(val);
      return s;
    };
    const range = (min, max, step, val, def, on, fmt = (v) => String(v)) => {
      const r = h('input', { type: 'range', min, max, step });
      r.value = String(val == null ? def : val);
      const o = h('output', { text: fmt(+r.value) });
      r.addEventListener('input', () => { o.textContent = fmt(+r.value); on(+r.value, false); });
      r.addEventListener('change', () => { on(+r.value, true); settle(); });
      return h('div', { class: 'fe-pair' }, r, o);
    };
    let building = false;
    const live = (el) => el.isConnected && !building;
    const numIn = (val, placeholder, on, step = 0.5) => {
      const i = h('input', { type: 'number', step, min: 0, placeholder });
      if (val != null) i.value = String(val);
      // a field the panel was rebuilt without sends its change late (Chrome, when it loses focus by being removed):
      // ignored, or a width typed in mm came back in the newly chosen unit
      i.addEventListener('change', () => { if (live(i)) on(i.value === '' ? undefined : +i.value); });
      return i;
    };
    const check = (label, val, on) => {
      const c = h('input', { type: 'checkbox' }); c.checked = !!val;
      c.addEventListener('change', () => on(c.checked));
      return h('label', { class: 'fe-check' }, c, label);
    };
    const colour = (val, fallback, on) => {
      const c = h('input', { type: 'color' }); c.value = val || fallback || '#000000';
      const t = h('input', { type: 'text', placeholder: fallback || '#RRGGBB', spellcheck: 'false' }); t.defaultValue = val || '';
      c.addEventListener('input', () => { t.value = c.value; on(c.value, false); });
      c.addEventListener('change', () => { on(c.value, true); settle(); });
      t.addEventListener('change', () => { if (!live(t)) return; const v = hex(t.value); if (v) { c.value = v.length === 4 ? '#' + v.slice(1).split('').map((x) => x + x).join('') : v; } on(v, true); });
      return h('div', { class: 'fe-pair' }, c, t);
    };
    const set = (k, v, step = true) => change(() => { if (v === undefined || v === null || v === '') delete st[k]; else st[k] = v; }, step);

    // Part of the panel rebuilt (a redraw a moment after a change brings new series names, or the words, or the
    // whole panel): the keyboard stays on the same control. The focused one was removed and focus fell to the page
    // behind the dialog, so Tab and the keys went there.
    const FOCUSABLE = 'button, select, input, textarea, summary, [tabindex]:not([tabindex="-1"])';
    function keepFocus(box, fn) {
      const a = document.activeElement;
      const at = a && box.contains(a) ? [...box.querySelectorAll(FOCUSABLE)].indexOf(a) : -1;
      fn();
      if (at < 0 || a.isConnected) return;
      const all = [...box.querySelectorAll(FOCUSABLE)];
      const to = all[Math.min(at, all.length - 1)] || [...sheet.querySelectorAll(FOCUSABLE)][0];
      if (to) { try { to.focus({ preventScroll: true }); } catch { /* gone */ } }
    }
    let seriesKey = null, seriesBox = h('div', { class: 'fe-swatches' }), wordsBox = h('div', { class: 'fe-words' });
    function buildSeries() {
      const at = window.RB.typingIn(seriesBox);
      if (at && at.value !== at.defaultValue && window.RB.later(seriesBox, buildSeries)) return;  // (half a colour is typed in it)
      const names = (last && last.series) || [];
      const pal = paletteOf(st, { cat: (last && last.colors && last.colors.length ? last.colors : (F() ? F().paper().cat : [])) });
      const rows = [];
      if (!names.length) {
        rows.push(row(isDiag ? 'Main colour' : 'Colour', colour(st.colors && st.colors['*'], pal[0], (v, step) => change(() => { st.colors = { ...(st.colors || {}) }; if (v) st.colors['*'] = v; else delete st.colors['*']; }, step))));
      } else {
        // each colour kept under the series' name in the data, so it stays when the series is renamed
        const inv = inverseText(st), targets = new Set(Object.values(st.text || {}));
        names.slice(0, 24).forEach((n, i) => {
          const key = Object.prototype.hasOwnProperty.call(inv, n) ? inv[n] : n;
          const shown = !targets.has(n) && st.text && Object.prototype.hasOwnProperty.call(st.text, n) ? st.text[n] : n;
          const fallback = (last.colors && last.colors[i]) || pal[i % pal.length];
          rows.push(row(shown.length > 18 ? shown.slice(0, 17) + '…' : shown, colour(colourFor(st, n), fallback, (v, step) => change(() => {
            st.colors = { ...(st.colors || {}) }; delete st.colors[n];
            if (v) st.colors[key] = v; else delete st.colors[key];
          }, step))));
        });
        if (names.length > 24) rows.push(h('div', { class: 'fe-hint', text: `The other ${names.length - 24} series take the palette’s colours in turn.` }));
      }
      keepFocus(seriesBox, () => seriesBox.replaceChildren(...rows));
    }
    function buildWords() {
      // the words as your AI wrote them, each with what it now reads (from a drawing without the word changes)
      const orig = (async () => {
        try { const r = await renderFig(lang, withStyle(lang, base, { ...st, text: undefined })); origSeries = r.series || null; return wordsOf(r.plain || r.svg); } catch { return wordsOf(last.plain || last.svg); }
      })();
      orig.then((list) => {
        words = list;
        for (const k of Object.keys(st.text || {})) if (!words.includes(k)) words.push(k);
        keepFocus(wordsBox, () => wordsBox.replaceChildren(...words.map((w) => {
          const i = h('input', { type: 'text', spellcheck: 'true' });
          i.value = st.text && st.text[w] != null ? st.text[w] : w;
          i.addEventListener('change', () => { if (live(i)) change(() => { st.text = { ...(st.text || {}) }; if (i.value === w) delete st.text[w]; else st.text[w] = i.value; }); });
          return h('label', {}, h('small', { text: w, title: w }), i);
        })));
        if (!words.length) wordsBox.replaceChildren(h('div', { class: 'fe-hint', text: 'No words to change in this figure.' }));
        if (last) report();
      });
    }
    function dataSec() {
      const rows = [];
      const msg = dataMsg ? h('div', { class: 'fe-data-msg' + (dataMsg.bad ? ' fe-bad' : ''), role: 'status', text: dataMsg.text }) : null;
      const pick = h('input', { type: 'file', accept: '.csv,.tsv,.tab,.txt,.dat,text/csv,text/tab-separated-values,text/plain', hidden: true, 'aria-label': 'A table file', tabindex: '-1' });
      pick.addEventListener('change', () => { if (pick.files && pick.files[0]) useFile(pick.files[0]); });
      if (!dat || replacing) {
        const ta = h('textarea', { class: 'fe-data-in', spellcheck: 'false', 'aria-label': 'Your table', placeholder: 'Paste a table here: rows of values set apart by commas, tabs or semicolons, with the names in the first row' });
        rows.push(
          h('div', { class: 'fe-hint', text: 'Draw this chart from your own numbers: paste a table (from a spreadsheet, or the text of a .csv file), choose a file, or drop one on the chart. The numbers are read here as they are written; your AI never retypes them.' }),
          ta,
          h('div', { class: 'fe-data-btns' },
            h('button', { type: 'button', class: 'fe-data-use', text: 'Use this table', onclick: () => { if (ta.value.trim()) useTable(ta.value, ''); else { say2('Paste a table first, or choose a file.', true); build(); } } }),
            h('button', { type: 'button', class: 'fe-data-file', text: 'Choose a file…', onclick: () => pick.click() }),
            replacing ? h('button', { type: 'button', text: 'Keep the table in use', onclick: () => { replacing = false; say2(''); build(); } }) : null),
          pick, msg);
        return h('details', { class: 'fe-data' }, h('summary', { text: 'Data' }), h('div', { class: 'fe-sec' }, ...rows));
      }
      const m = dat.map, cols = tb.columns, nums = cols.filter((c) => c.type === 'number');
      const how = `${tb.rows.toLocaleString('en-US')} ${tb.rows === 1 ? 'row' : 'rows'}, ${cols.length} ${cols.length === 1 ? 'column' : 'columns'}, set apart by ${tb.delimiter}${tb.decimal === ',' ? ', decimal commas' : ''}`;
      rows.push(h('div', { class: 'fe-data-sum', text: `${tb.name || 'Your table'}: ${how}` }));
      if (msg) rows.push(msg);
      for (const n of tb.notes) rows.push(h('div', { class: 'fe-data-note' + (tb.capped && /rows/.test(n) ? ' fe-data-cap' : ''), text: n }));
      if (drawn && drawn.skipped) rows.push(h('div', { class: 'fe-data-note', text: `${drawn.skipped} ${drawn.skipped === 1 ? 'row has' : 'rows have'} no value in these columns and ${drawn.skipped === 1 ? 'is' : 'are'} left out.` }));
      const colName = (c) => (c.unit && !/[([]/.test(c.name) ? `${c.name} (${c.unit})` : c.name);
      const sel = (key, opts, val, on) => { const x = select(opts, val, on); x.dataset.map = key; return x; };
      rows.push(row('Chart', sel('kind', P.TABLE_KINDS, m.kind, (v) => setMap({ kind: v }))));
      rows.push(row(m.kind === 'histogram' ? 'Values' : 'X', sel('x', cols.map((c) => [c.key, colName(c)]), m.x, (v) => setMap({ x: v, y: m.y.filter((k) => k !== v) }))));
      if (m.kind === 'heatmap') {
        // a heat map: the two axes and the number in each cell
        const others = (k) => nums.filter((c) => c.key !== k).map((c) => [c.key, colName(c)]);
        rows.push(row('Y', sel('y', cols.filter((c) => c.key !== m.x).map((c) => [c.key, colName(c)]), m.y[0] || '', (v) => setMap({ y: [v], value: m.value === v ? null : m.value }))));
        rows.push(row('Value (colour)', sel('value', others(m.x).filter(([k]) => k !== m.y[0]), m.value || '', (v) => setMap({ value: v }))));
        rows.push(check('Contour lines', !!m.contours, (v) => setMap({ contours: v || undefined })));
      } else if (m.kind !== 'histogram') {
        const ys = h('div', { class: 'fe-data-ys', role: 'group', 'aria-label': 'Y columns' }, ...nums.filter((c) => c.key !== m.x).map((c) => {
          const b = h('input', { type: 'checkbox', 'data-y': c.key }); b.checked = m.y.includes(c.key);
          // in the table's order, whichever was ticked first
          b.addEventListener('change', () => {
            if (!live(b)) return;
            const y = nums.map((n) => n.key).filter((k) => (k === c.key ? b.checked : m.y.includes(k)));
            if (!y.length) { say2('A chart needs a y column: tick another one first, or choose Histogram to count this column’s values.', true); build(); return; }
            setMap({ y });
          });
          return h('label', { class: 'fe-check' }, b, colName(c));
        }));
        rows.push(h('div', { class: 'fe-row' }, h('span', { text: 'Y (one or more)' }), ys));
        rows.push(row('Series', sel('series', [['', 'None'], ...cols.filter((c) => c.key !== m.x && !m.y.includes(c.key)).map((c) => [c.key, colName(c)])], m.series || '', (v) => setMap({ series: v || null }))));
        rows.push(row('Error bars', sel('error', [['', 'None'], ...nums.filter((c) => c.key !== m.x && !m.y.includes(c.key)).map((c) => [c.key, colName(c)])], m.error || '', (v) => setMap({ error: v || null }))));
      }
      rows.push(check('The first row holds the names', dat.header, (v) => setHeader(v)));
      // the first rows, as they were read
      const n = Math.min(5, tb.rows);
      rows.push(h('div', { class: 'fe-data-table' }, h('table', {},
        h('thead', {}, h('tr', {}, ...cols.map((c) => h('th', {}, colName(c), h('small', { text: c.type === 'number' ? 'numbers' : c.type === 'date' ? 'dates' : 'text' }))))),
        h('tbody', {}, ...Array.from({ length: n }, (_, i) => h('tr', {}, ...cols.map((c) => h('td', { class: c.type === 'number' ? 'fe-num' : '', text: c.values[i] == null ? '' : String(c.values[i]) }))))))));
      const ask = h('input', { type: 'text', class: 'fe-data-ask', placeholder: 'What should it show? (optional)', 'aria-label': 'What the chart should show' });
      const aiB = h('button', { type: 'button', class: 'fe-data-aibtn', text: aiBusy ? 'Asking…' : 'Ask your AI', disabled: !!aiBusy, title: 'Your AI chooses the columns and the kind of chart. It is sent the column names and three sample rows, never the table.', onclick: () => askAI(ask.value) });
      ask.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); askAI(ask.value); } });
      rows.push(h('div', { class: 'fe-data-ai' }, ask, aiB));
      rows.push(h('div', { class: 'fe-hint', text: 'Your AI only chooses the columns: for that it is sent their names and three sample rows, and the chart is drawn from your table as it is.' }));
      rows.push(h('div', { class: 'fe-data-btns' },
        h('button', { type: 'button', class: 'fe-data-guess', text: 'First guess', title: 'Back to the columns the app chose itself', onclick: () => setMap(P.guessMap(tb)) }),
        h('button', { type: 'button', class: 'fe-data-replace', text: 'Another table…', onclick: () => { replacing = true; say2(''); build(); } }),
        h('button', { type: 'button', class: 'fe-data-copy', text: 'Copy the table', onclick: async () => { try { await navigator.clipboard.writeText(tb.text); say('Copied the table'); } catch { say('This window can’t copy it: use Copy data under the chart.', 'info'); } } })));
      return h('details', { class: 'fe-data' }, h('summary', { text: 'Data' }), h('div', { class: 'fe-sec' }, ...rows));
    }
    function build() {
      // with no size of its own a figure is for the journal in the settings (static/looks.js), when there is one
      const LK = window.RBLooks, jt = LK && LK.target ? LK.target() : null;
      const autoLabel = jt && lang !== 'svg' ? `The journal below: ${LK.targetText(jt).split(':')[0]}` : 'Natural size';
      const journal = LK && LK.targetControl && lang !== 'svg' ? row('Journal', LK.targetControl(() => { build(); draw(); })) : null;
      const sizeSel = select(SIZES.map((s) => [s.id, s.id === 'auto' ? autoLabel : s.label]), st.size ? (SIZES.some((s) => s.id === st.size.preset) ? st.size.preset : 'custom') : 'auto', (v) => change(() => {
        const p = SIZES.find((s) => s.id === v);
        if (v === 'auto') delete st.size;
        else if (v === 'custom') st.size = { preset: 'custom', w: st.size ? st.size.w : 120, unit: st.size ? st.size.unit : 'mm', ...(st.size && st.size.h ? { h: st.size.h } : {}) };
        else {
          st.size = { preset: v, w: p.w, unit: p.unit, ...(p.h ? { h: p.h } : {}) };
          // type that suits the size, unless you've set your own
          const rec = TEXT_FOR[p.kind];
          if (rec && isChart) for (const k of Object.keys(rec)) if (st[k] == null) st[k] = rec[k];
          if (rec && !isChart && st.fk == null && p.kind === 'slide') st.fk = 1.3;
        }
        build();
      }));
      // your own size: a width (and a height, or none to keep the shape) within what a figure can be, shown back as
      // it was taken; a change of unit keeps the size (89 mm becomes 3.5 in, not 89 in)
      const sizeIn = (k) => {
        const lim = SIZE_LIMIT[st.size.unit] || [0.1, 1e4];
        const i = numIn(st.size[k], k === 'w' ? 'width' : 'auto', (v) => {
          if (v === undefined && k === 'h') { change(() => { delete st.size.h; }); return; }
          if (!(v > 0)) { i.value = st.size[k] != null ? String(st.size[k]) : ''; say(`A ${k === 'w' ? 'width' : 'height'} must be more than 0.`, 'info'); return; }
          const c = Math.min(lim[1], Math.max(lim[0], v));
          if (c !== v) { i.value = String(c); say(`Sizes go from ${lim[0]} to ${lim[1]} ${st.size.unit}: set to ${c} ${st.size.unit}.`, 'info'); }
          change(() => { st.size[k] = c; });
        }, 0.1);
        i.dataset.name = k === 'w' ? 'width' : 'height';
        i.min = String(lim[0]); i.max = String(lim[1]);
        return i;
      };
      const unitDp = { mm: 1, cm: 2, in: 2, px: 0 };
      const custom = st.size && st.size.preset === 'custom' ? h('div', { class: 'fe-pair' },
        sizeIn('w'), '×', sizeIn('h'),
        select([['mm', 'mm'], ['cm', 'cm'], ['in', 'in'], ['px', 'px']], st.size.unit, (v) => change(() => {
          const k = UNIT_PX[st.size.unit] / UNIT_PX[v], dp = unitDp[v];
          const conv = (x) => +(x * k).toFixed(dp);
          st.size = { ...st.size, unit: v, w: conv(st.size.w), ...(st.size.h ? { h: conv(st.size.h) } : {}) };
          build();
        }))) : null;
      const aspectSel = isChart && !(st.size && st.size.h) ? row('Shape', select(ASPECTS, st.aspect ? String(st.aspect) : '', (v) => set('aspect', v ? +v : undefined))) : null;
      const fontSel = select(Object.entries(FONTS).map(([k, f]) => [k, f.label]), st.font || 'helvetica', (v) => set('font', v === 'helvetica' ? undefined : v));
      const bgMode = !st.bg ? 'app' : st.bg === 'transparent' ? 'none' : st.bg.toUpperCase() === '#FFFFFF' || st.bg.toUpperCase() === '#FFF' ? 'white' : 'custom';
      const bgSel = select([['app', 'Paper (white when saved)'], ['white', 'White'], ['none', 'None (transparent)'], ['custom', 'A colour']], bgMode, (v) => change(() => {
        if (v === 'app') { delete st.bg; delete st.bgAlpha; } else if (v === 'white') st.bg = '#FFFFFF'; else if (v === 'none') { st.bg = 'transparent'; delete st.bgAlpha; } else st.bg = st.bg && st.bg !== 'transparent' ? st.bg : '#F4F1EA';
        build();
      }));
      const parts = [];
      if (canData) parts.push(dataSec());
      parts.push(sec('Size', true,
        row('Size', sizeSel), custom ? row('Width × height', custom) : null, aspectSel, journal,
        h('div', { class: 'fe-hint', text: journal ? 'The preview is the figure at this size; text sizes are in points at print. Journal is the one every figure without a size of its own is drawn and saved for: its column width, its smallest text and its tallest figure, at 600 DPI.'
          : 'The preview is the figure at this size; text sizes are in points at print.' })));
      const textRows = [row('Font', fontSel)];
      if (isChart) {
        textRows.push(row('Labels (pt)', numIn(st.labelPt, '8.3', (v) => set('labelPt', v))));
        textRows.push(row('Axis titles (pt)', numIn(st.titlePt, '8.6', (v) => set('titlePt', v))));
        textRows.push(row('Title (pt)', numIn(st.headPt, '11.3', (v) => set('headPt', v))));
      } else if (lang !== 'svg') {
        textRows.push(row('Text size', range(0.6, 2, 0.05, st.fk, 1, (v, step) => set('fk', v === 1 ? undefined : v, step), (v) => Math.round(v * 100) + '%')));
      }
      if (lang !== 'svg') textRows.push(row('Text colour', colour(st.ink, '#15181B', (v, step) => set('ink', v, step))));
      if (isChart) textRows.push(check('Hide the title (a paper puts it in the caption)', st.hideTitle, (v) => set('hideTitle', v || undefined)));
      textRows.push(h('div', { class: 'fe-hint', text: 'Change any word in the figure:' }), wordsBox);
      parts.push(sec('Text', true, ...textRows));
      const colRows = [row('Background', bgSel)];
      if (bgMode === 'custom') colRows.push(row('Colour', colour(st.bg, '#F4F1EA', (v, step) => set('bg', v || '#FFFFFF', step))));
      if (bgMode === 'custom' || bgMode === 'white') colRows.push(row('Opacity', range(0, 1, 0.05, st.bgAlpha, 1, (v, step) => set('bgAlpha', v === 1 ? undefined : v, step), (v) => Math.round(v * 100) + '%')));
      if (lang !== 'svg') {
        colRows.push(row('Palette', select(Object.entries(PALETTES).map(([k, p]) => [k, p.label]), st.palette || 'app', (v) => change(() => { if (v === 'app') delete st.palette; else st.palette = v; if (st.colors) { const keep = {}; if (st.colors['*'] && v === 'app') keep['*'] = st.colors['*']; st.colors = keep; } seriesKey = null; }))));
        if (isChart) colRows.push(row('Colour scale', select(Object.entries(RAMPS).map(([k, p]) => [k, p.label]), st.ramp || 'app', (v) => set('ramp', v === 'app' ? undefined : v))));
        colRows.push(h('div', { class: 'fe-hint', text: isChart ? 'Each series:' : 'Colours:' }), seriesBox);
      }
      parts.push(sec('Colours', true, ...colRows));
      if (isChart) {
        parts.push(sec('Lines and marks', false,
          row('Line width', range(0.5, 5, 0.25, st.lineW, 2.2, (v, step) => set('lineW', v, step), (v) => v + ' px')),
          row('Markers on lines', select([['', 'As drawn'], ['on', 'On'], ['off', 'Off']], st.markers === true ? 'on' : st.markers === false ? 'off' : '', (v) => set('markers', v === 'on' ? true : v === 'off' ? false : undefined))),
          row('Marker size', range(8, 200, 2, st.markerSize, 52, (v, step) => set('markerSize', v, step))),
          row('Marker shape', select([['', 'As drawn'], ...SHAPES.map((s) => [s, s.replace('-up', '')])], st.markerShape || '', (v) => set('markerShape', v || undefined))),
          row('Fill opacity', range(0.1, 1, 0.05, st.opacity, 1, (v, step) => set('opacity', v === 1 ? undefined : v, step), (v) => Math.round(v * 100) + '%')),
          check('Dashes for each series (lines)', st.dashes !== false, (v) => set('dashes', v ? undefined : false)),
          check('Shapes for each series (points)', st.shapes !== false, (v) => set('shapes', v ? undefined : false))));
        parts.push(sec('Axes and legend', false,
          row('Grid', select([['', 'As drawn'], ['none', 'None'], ['y', 'Horizontal lines'], ['x', 'Vertical lines'], ['both', 'Both']], st.grid || '', (v) => set('grid', v || undefined))),
          row('Axis lines', select([['', 'As drawn'], ['L', 'Left and bottom (classic)'], ['box', 'Box around the plot'], ['none', 'None']], st.frame || '', (v) => set('frame', v || undefined))),
          row('Legend', select([['', 'As drawn'], ['top', 'Top'], ['right', 'Right'], ['bottom', 'Bottom'], ['left', 'Left'], ['inside', 'Inside, top right'], ['none', 'Hidden']], st.legend || '', (v) => set('legend', v || undefined)))));
      }
      if (isDiag) {
        parts.push(sec('Layout', false,
          row('Direction', select([['', 'As drawn'], ['down', 'Top to bottom'], ['right', 'Left to right'], ['up', 'Bottom to top'], ['left', 'Right to left']], st.direction || '', (v) => set('direction', v || undefined))),
          row('Spacing', range(0.5, 2.5, 0.1, st.space, 1, (v, step) => set('space', v === 1 ? undefined : v, step), (v) => Math.round(v * 100) + '%')),
          row('Edges', select([['', 'Rounded corners'], ['sharp', 'Square corners'], ['straight', 'Straight lines']], st.route === 'rounded' ? '' : st.route || '', (v) => set('route', v || undefined))),
          row('Line weight', range(0.5, 3, 0.1, st.lineK, 1, (v, step) => set('lineK', v === 1 ? undefined : v, step), (v) => Math.round(v * 100) + '%')),
          lang === 'diagram' ? row('Boxes', select([['', 'Tinted'], ['outline', 'Outlined'], ['solid', 'Solid colour']], st.fillMode === 'tint' ? '' : st.fillMode || '', (v) => set('fillMode', v || undefined))) : null,
          lang === 'diagram' ? check('Flat (no shadows)', st.flat, (v) => set('flat', v || undefined)) : null));
      }
      const dpiSel = select(DPIS.map((d) => [String(d), `${d} DPI${d === 300 ? ' (journals: photos, colour)' : d === 600 ? ' (journals: line art)' : ''}`]), String(st.dpi || 600), (v) => set('dpi', +v === 600 ? undefined : +v));
      parts.push(sec('Export', true,
        row('Resolution', dpiSel),
        h('div', { class: 'fe-exp' },
          h('button', { type: 'button', text: 'SVG (vector)', onclick: () => exportAs('svg') }),
          h('button', { type: 'button', text: 'PNG', onclick: () => exportAs('png') }),
          h('button', { type: 'button', text: 'PDF', onclick: () => exportAs('pdf') }),
          h('button', { type: 'button', text: 'TIFF', onclick: () => exportAs('tiff') }),
          h('button', { type: 'button', text: 'EPS', onclick: () => exportAs('eps') }),
          h('button', { type: 'button', text: 'Copy as image', onclick: () => exportAs('copy') })),
        h('div', { class: 'fe-hint', text: 'SVG and PDF keep every line sharp at any size, with the words as real text (the PDF embeds its fonts). SVG opens in Illustrator, Inkscape, Word and PowerPoint. PNG and TIFF hold the figure at the resolution above, with its size written in (the TIFF in RGB, LZW-compressed). EPS, for journals that ask for it, keeps the lines as vectors and draws the words as outlines; it cannot hold see-through colours, which are made solid.' })));
      const openState = [...panel.querySelectorAll('details')].map((d) => d.open);
      // the focused field, removed here, sends its change while it goes (Chrome): ignored (live())
      building = true;
      try { keepFocus(panel, () => panel.replaceChildren(...parts)); } finally { building = false; }
      // a locked project style (static/looks.js) and a style of its own here: said, with one click back to the project's
      const PL = window.RBLooks;
      if (PL && PL.differs && PL.differs(st)) {
        panel.prepend(h('div', { class: 'fe-differs', role: 'note' },
          h('span', { text: 'Differs from the project style: this figure has a style of its own.' }),
          h('button', { type: 'button', class: 'fe-differs-use', text: 'Use project style', title: `Take out what departs from the project style (${PL.projectText()}); its words and legend stay`,
            onclick: () => { change(() => { st = PL.projectOnly(st) || {}; }, true); build(); } })));
      }
      if (openState.length === parts.length) [...panel.querySelectorAll('details')].forEach((d, i) => { d.open = openState[i]; });
      // the Data section opens when a table is in use or was just given
      if (canData && (dataOpen || (dat && !openState.length))) { const d = panel.querySelector('details.fe-data'); if (d) d.open = true; dataOpen = false; }
      buildSeries();
      if (words) {
        for (const i of wordsBox.querySelectorAll('input')) {
          const w = i.parentElement.querySelector('small').textContent;
          i.value = st.text && st.text[w] != null ? st.text[w] : w;
        }
      }
    }
    const fileBase = () => {
      const P = F();
      try { if ((lang === 'chart' || lang === 'diagram') && P) return P.slug(parseBlock(withStyle(lang, base, st)) || {}, lang); } catch { /* below */ }
      return lang === 'svg' ? 'figure' : lang;
    };
    async function exportAs(kind) {
      settle();
      // the figure as it is now (drawn again if a change is still to be drawn)
      if (timer) { clearTimeout(timer); timer = 0; await drawNow(); }
      if (!last) { say('The figure isn’t drawn yet.', 'error'); return; }
      const name = fileBase();
      const dpi = st.dpi || 600;
      try {
        if (kind === 'svg') {
          // a drawing's labels stay text in the file, maths included (static/figmath.js text)
          const M = window.RBFigMath;
          const file = last.plain && M && M.text && M.has(last.plain) ? { ...last, svg: withNs(await M.text(last.plain)) } : last;
          await window.RBBlocks.saveFile(name + '.svg', 'image/svg+xml', physicalSvg(file, st));
          return;
        }
        if (kind === 'pdf') {
          // vector: lines and words as they are (selectable, sharp at any zoom), fonts embedded (app/figpdf.py)
          const ps = printSize(last, st);
          const vec = await vectorPdf(physicalSvg(last, st), ps.w * 0.75, ps.h * 0.75, name);
          if (vec.blob) { await window.RBBlocks.saveFile(name + '.pdf', 'application/pdf', vec.blob); return; }
          const pic = await rasterize(last, st, dpi);
          await window.RBBlocks.saveFile(name + '.pdf', 'application/pdf', await pdfOf(pic.canvas, ps.w * 0.75, ps.h * 0.75));
          say(`Saved the PDF as a picture at ${Math.round(pic.dpi)} DPI: the figure couldn’t be drawn as vectors${vec.why ? ` (${vec.why})` : ''}. SVG keeps it sharp.`, 'info');
          return;
        }
        if (kind === 'eps') {
          const ps = printSize(last, st);
          const vec = await vectorEps(physicalSvg(last, st), ps.w * 0.75, ps.h * 0.75, name);
          if (vec.blob) {
            await window.RBBlocks.saveFile(name + '.eps', 'application/postscript', vec.blob);
            if (vec.flattened) say(`Saved. An EPS holds no see-through colours: ${vec.flattened} ${vec.flattened === 1 ? 'was' : 'were'} made solid. PDF keeps them.`, 'info');
            return;
          }
          const pic = await rasterize(last, st, Math.min(dpi, 300));
          await window.RBBlocks.saveFile(name + '.eps', 'application/postscript', epsOf(pic.canvas, ps.w * 0.75, ps.h * 0.75));
          say(`Saved the EPS as a picture at ${Math.round(pic.dpi)} DPI: the figure couldn’t be drawn as vectors${vec.why ? ` (${vec.why})` : ''}.`, 'info');
          return;
        }
        const { canvas, dpi: got } = await rasterize(last, st, dpi);
        if (got < dpi - 0.5) say(`Saved at ${Math.round(got)} DPI: the figure is too large for ${dpi} DPI in this window.`, 'info');
        if (kind === 'png') { const b = await pngWithDpi(canvas, got); if (!b) throw new Error('the picture could not be made'); await window.RBBlocks.saveFile(name + '.png', 'image/png', b); return; }
        if (kind === 'tiff') { const b = tiffOf(canvas, got); if (!b) throw new Error('the picture could not be made'); await window.RBBlocks.saveFile(name + '.tif', 'image/tiff', b); return; }
        if (kind === 'copy') {
          const b = await new Promise((res) => canvas.toBlob(res, 'image/png'));
          try {
            await navigator.clipboard.write([new window.ClipboardItem({ 'image/png': b })]);
            say('Copied the figure as a picture');
          } catch {
            // the window doesn't allow pictures on the clipboard (some do not): saved instead
            await window.RBBlocks.saveFile(name + '.png', 'image/png', await pngWithDpi(canvas, got));
            say('This window can’t put a picture on the clipboard, so it was saved as a PNG.', 'info');
          }
        }
      } catch (e) { say(`Couldn’t export it: ${(e && e.message) || e}`, 'error'); }
    }
    function save() {
      settle();
      // a table of your own: the block is the chart drawn from it, with the table kept in it
      const data = canData && dataChanged();
      const out = withStyle(lang, data ? base : src, sane(st));
      const was = saved;
      saved = JSON.stringify(sane(st) || {});
      if (out !== src && onSave && onSave(out, { data }) === false) { saved = was; return; }  // (your work stays here)
      close(true);
    }
    const api = { useTable, useFile, setMap, askAI, data: () => (dat ? { ...clone(dat), text: texts[dat.t] } : null), source: () => withStyle(lang, base, sane(st)),
      close, sheet, state: () => clone(st), set: (o) => change(() => { st = { ...st, ...o }; }, true), undo, redo, save, exportAs, last: () => last, wait: async () => { if (timer) { clearTimeout(timer); timer = 0; await drawNow(); } return last; } };
    openNow = api;
    build();
    refreshButtons();
    await drawNow();
    // Save takes the keyboard once the figure is drawn, unless you're already in the editor: drawing can take a
    // moment, and focus pulled to Save while you typed in a field lost what you typed
    requestAnimationFrame(() => { if (sheet.isConnected && !sheet.contains(document.activeElement)) saveB.focus({ preventScroll: true }); });
    return api;
  }

  /** An "Edit figure" button for a figure box (static/visuals.js visualBox). */
  function attach(box, kind) {
    if (!EDITABLE.has(kind) || !box || box.querySelector('.fe-edit')) return;
    const tools = box.querySelector('.md-visual-tools');
    if (!tools) return;
    const btn = h('button', { type: 'button', class: 'btn btn-text btn-sm fe-edit', text: 'Edit figure',
      title: kind === 'chart' ? 'Change its size for a paper or a slide, its fonts, colours, words and lines, draw it from a table of your own, and export it'
        : 'Change its size for a paper or a slide, its fonts, colours, words and lines, and export it',
      onclick: () => editBox(box, kind) });
    tools.insertBefore(btn, tools.children[1] || null);
    if (kind === 'chart') tableOnto(box, kind);
    // its caption and number under it (static/figures.js)
    if (F() && F().attachCaption) F().attachCaption(box, kind);
  }
  /** A table dropped on a chart (a .csv or .tsv file, or rows of text), or pasted after a click on it: the
   *  editor opens with the chart drawn from it and the columns to choose. Nothing is kept until you Save. */
  function withTable(box, kind, got) {
    if (!cssIn) { document.head.append(h('style', { text: CSS })); cssIn = true; }
    const ed = editBox(box, kind);
    if (!ed) return null;
    return ed.then((api) => { if (!api) return null; return Promise.resolve(got.file ? api.useFile(got.file) : api.useTable(got.text, '')).then(() => api); });
  }
  let pasteOn = false;
  function tableOnto(box, kind) {
    if (!cssIn) { document.head.append(h('style', { text: CSS })); cssIn = true; }
    box.addEventListener('dragover', (e) => { if (!tableDrag(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; box.classList.add('fe-drop'); calmOverlay(false); });
    box.addEventListener('dragleave', (e) => { if (!box.contains(e.relatedTarget)) box.classList.remove('fe-drop'); });
    box.addEventListener('drop', (e) => {
      box.classList.remove('fe-drop');
      const got = droppedTable(e);
      if (!got) return;  // a PDF: added to the library as anywhere else
      e.preventDefault(); e.stopPropagation(); calmOverlay(true);
      withTable(box, kind, got);
    });
    if (pasteOn) return;
    pasteOn = true;
    // a chart you clicked is the one a pasted table goes to (it shows a ring), until you click elsewhere or type:
    // the chat's box keeps the keyboard, so where the keyboard is says nothing
    let picked = null;
    const pick = (b) => { if (picked === b) return; if (picked) picked.classList.remove('fe-picked'); picked = b; if (b) b.classList.add('fe-picked'); };
    document.addEventListener('pointerdown', (e) => {
      const t = e.target && e.target.closest ? e.target : null;
      const b = t && !openNow ? t.closest('.md-visual-chart') : null;
      pick(b && !t.closest('.md-visual-tools, .md-visual-code, .rb-figcap') ? b : null);
    }, true);
    document.addEventListener('keydown', (e) => {
      if (!picked || /^(Meta|Control|Shift|Alt)$/.test(e.key) || ((e.metaKey || e.ctrlKey) && /^[vV]$/.test(e.key))) return;
      pick(null);
    }, true);
    document.addEventListener('paste', (e) => {
      if (openNow || e.defaultPrevented || !picked) return;
      const on = picked;
      if (!on.isConnected) { pick(null); return; }
      const text = (e.clipboardData && e.clipboardData.getData('text/plain')) || '';
      if (!text.trim() || !F() || !F().looksTabular || !F().looksTabular(text)) return;
      e.preventDefault(); e.stopPropagation();
      pick(null);
      withTable(on, 'chart', { text });
    }, true);
  }
  function editBox(box, kind) {
    if (box.querySelector('.md-visual-err') || !box.querySelector('.md-visual-fig svg, .md-visual-fig img')) { say('This figure isn’t drawn, so it can’t be edited. Show code to see it.', 'info'); return null; }
    // a mermaid flowchart or chart the app drew itself (as a ```diagram or ```chart): edited as it is shown, and the
    // style kept in the mermaid block the answer holds
    const orig = box._rbOrig;
    const code = box.querySelector('.md-visual-code code');
    const lang = kind;
    const src = code ? code.textContent.trim() : '';
    if (!src) return null;
    const keepLang = orig ? orig.lang : lang, keepSrc = orig ? orig.src : src;
    let title = '';
    try { const o = (lang === 'chart' || lang === 'diagram') && parseBlock(src); const tt = o && (o.title && (o.title.text || o.title)); title = Array.isArray(tt) ? tt.join(' ') : (typeof tt === 'string' ? tt : ''); } catch { /* none */ }
    return open(lang, src, { title, onSave: (next0, info) => {
      // drawn from a table of your own now: a mermaid chart becomes the chart it is drawn as, with the table in it
      const swap = !!(orig && info && info.data);
      const next = orig && !swap ? withStyle(keepLang, keepSrc, styleIn(next0, lang)) : next0;
      // kept in the answer (static/app.js saves the chat on rb:block-repaired), and drawn again in place
      if (next !== keepSrc && window.RBBlocks && !window.RBBlocks.repaired(keepLang, keepSrc, next, box, swap ? lang : undefined)) {  // this answer only
        if (box.isConnected) say('This couldn’t be saved: the answer no longer has the figure as it was. Your work is still here.', 'error');
        return false;
      }
      const pre = document.createElement('pre'), c = document.createElement('code');
      c.className = 'language-' + (swap ? lang : keepLang); c.textContent = next; pre.append(c);
      const parent = box.parentElement;
      box.replaceWith(pre);
      if (window.RBVisuals && parent) window.RBVisuals.draw(parent);
      say('Figure saved');
    } });
  }

  window.RBFigEdit = {
    attach, open, editBox,
    styleIn, drawStyle, bare, withStyle, carry, sane, spliceKey,
    theme, chartWidth, restyleVL, vegaConfig, restyleDiagram, diagramOpts, restyleTimeline, mermaidSource, finishSvg, svgSource,
    renderFig, physicalSvg, standaloneSvg, printSize, rasterize, smallestPt, wordsOf, pngWithDpi, pdfOf, vectorPdf, tiffOf, tiffBytes, vectorEps, epsOf, printSize,
    SIZES, FONTS, PALETTES,
  };
})();
