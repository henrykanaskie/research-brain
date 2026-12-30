/* research_brain: figures any AI agent can make (registered with static/blocks.js, drawn by static/visuals.js).
 *
 *   ```chart     a data chart. Either a SIMPLE spec the app designs ({"kind": "bar", "data": [...], "x", "y",
 *                "error", "series", "annotations", ...}: what a small model can write reliably, expanded here into
 *                a polished Vega-Lite figure), or a full Vega-Lite spec (capable models), which gets the same theme
 *                and the same fixes. Drawn live by Vega (static/vendor/vega) with its expression interpreter, so
 *                nothing is evaluated as code (the app's CSP allows no eval): hover for values, drag to zoom a line
 *                or scatter (double-click resets), click a legend entry to pick out a series.
 *                A timeline ({"kind": "timeline", "events": [...]}) is drawn by the app itself.
 *                Save SVG, Save PNG (3x, paper white, column widths), Copy data (CSV).
 *                A chart can be drawn from a table of your own (parseTable, guessMap, tableChart below; the
 *                picker is in static/figedit.js): the table's text is kept in the chart as "table": {"text",
 *                "name", "header", "map"}, and Copy data gives that table back.
 *                Every chart is checked after it is built and before it is shown or saved (the figure check: a
 *                placeholder title, missing units, too many series, text that overlaps or is cut, text under 6 pt,
 *                series that merge in greyscale); what needs no AI is repaired, the rest shows as a status chip.
 *   ```diagram   a flowchart, pipeline, mechanism or architecture as a small JSON graph (nodes, edges, groups),
 *                laid out by ELK (static/vendor/elk): layered, rounded right-angle edges, titled group panels,
 *                icons and node kinds inferred from the labels, simple math in labels (T_e, n_i, \alpha), and a
 *                ring layout for a cycle (a mechanism that repeats). Save SVG, Save PNG.
 *   fromMermaid  a Mermaid flowchart, xychart or timeline (what a small model reaches for first) is read and drawn
 *                by the renderers above instead (static/visuals.js asks), so every figure looks like one family and
 *                a sloppy Mermaid block still becomes a good figure.
 *
 * The libraries load the first time a figure shows. Colours come from the app's theme (light or dark); saved
 * files use paper white and plain fonts so they look the same wherever they're opened. A block that can't be
 * drawn throws a readable message, which static/visuals.js sends back to the AI once to fix (static/blocks.js
 * repair). Saving goes through RBBlocks.saveFile, which works in the Mac and Windows windows and in browsers.
 */
(() => {
  'use strict';
  const B = window.RBBlocks;
  if (!B) return;

  // ---------------------------------------------------------------- loading the libraries, once
  const loaded = new Map();
  function script(src) {
    if (!loaded.has(src)) {
      loaded.set(src, new Promise((resolve, reject) => {
        const s = document.createElement('script');
        s.src = src; s.async = false;
        s.onload = () => resolve();
        s.onerror = () => { loaded.delete(src); reject(new Error('the drawing library did not load')); };
        document.head.appendChild(s);
      }));
    }
    return loaded.get(src);
  }
  const V = '/static/vendor/';
  async function loadVega() {
    if (window.vega && window.vegaLite && window.vegaInterpreter) return;
    await script(V + 'vega/vega.min.js');
    await script(V + 'vega/vega-lite.min.js');
    await script(V + 'vega/vega-interpreter.js');
  }
  async function loadElk() { if (!window.ELK) await script(V + 'elk/elk.bundled.js'); }

  // ---------------------------------------------------------------- theme
  // One palette for every style, tested (tests/test_figure_palette.py): blue, ochre, red, green, plum, sky, olive,
  // slate. Every pair stays apart for readers with deuteranopia, protanopia and tritanopia (CIEDE2000 of 10 or more
  // in each simulation), every colour has 3:1 contrast on each style's background, and the first four print as
  // different greys; past that, each series' dash and marker tell it apart (seriesChannels). Dark mode has lighter
  // colours of the same hues, tested the same way. The sequential ramp starts at a step that shows on its background.
  const PAL = {
    light: {
      cat: ['#215CBE', '#B4861C', '#86091A', '#478456', '#703E72', '#018ECC', '#6F6E0F', '#1E3E41'],
      seq: ['#C8D8EA', '#B0C7E1', '#93B3D6', '#7099C5', '#4F7FB2', '#33639A', '#1E4675', '#122E50'],
      div: ['#A8423A', '#D98468', '#F1C9B7', '#F4F3EF', '#C2D5E9', '#7DA6CF', '#3E6FA8'],
    },
    dark: {
      cat: ['#5888CA', '#F1B67F', '#FF6AA0', '#B4F0BD', '#BDA2FB', '#5DDFE2', '#DEDD2B', '#7A9590'],
      seq: ['#2B3F56', '#2F4D6E', '#365D85', '#41709D', '#5285B5', '#6C9CCB', '#8EB6DE', '#C5DBF1'],
      div: ['#E3806F', '#A85848', '#4F3632', '#2A2E33', '#33506F', '#5C88B9', '#8FB8E6'],
    },
  };
  const FONT = 'Helvetica Neue, Helvetica, Arial, sans-serif';
  function theme(dark) {
    const cs = getComputedStyle(document.documentElement);
    const v = (name, light, darkv) => (cs.getPropertyValue(name).trim() || (dark ? darkv : light));
    const p = dark ? PAL.dark : PAL.light;
    return {
      dark,
      ink: v('--ink', '#15181B', '#E5E6E1'), ink2: v('--ink-2', '#5B6166', '#A2A8AC'), ink3: dark ? '#6E757A' : '#9AA0A4',
      rule: v('--rule', '#D5D7D1', '#2A2F34'), grid: dark ? '#262C32' : '#E9EAE5',
      sheet: v('--sheet', '#F7F7F4', '#171B1F'), card: dark ? '#1E2429' : '#FFFFFF',
      cat: p.cat, seq: p.seq, div: p.div, font: FONT,
    };
  }
  /** The light theme for saved files: they go into papers and slides, which are white. */
  const paper = () => ({ ...theme(false), ink: '#15181B', ink2: '#4A5055', ink3: '#8C9296', rule: '#C9CCC5',
    grid: '#E6E7E2', sheet: '#FFFFFF', card: '#FFFFFF', cat: PAL.light.cat, seq: PAL.light.seq, div: PAL.light.div });

  /* Each look (static/looks.js) is a whole design system for charts, not a change of hue: type (face, sizes,
   * weights), line weights, marks, palette, axes and gridlines, background and the figure's width. The look owns
   * these: what an AI wrote into a spec (colours, fonts, stroke widths, backgrounds, corner radii) is taken out
   * (stripVisual), and only the user's own edits (Edit figure, kept in "rbStyle") go over the look.
   * The series' colours are the same in every look (PAL: one tested colour-blind-safe palette).
   *   Presentation  large, readable type; a bold key line; light horizontal gridlines
   *   Paper         journal figure: 3.5 in wide (7 in for "size": "double"), small regular type, black axes with
   *                 ticks out, no gridlines, thin lines, no background, panel letters
   *                 set small and bold (every look letters the panels of a multi-panel figure, in its own title type)
   *   Minimal       greyscale and one accent, no chrome (no axis lines, ticks or gridlines), light type
   *   Expressive    heavy type, smooth lines with gradient fills, rounded bars, a tinted card */
  const SANS = 'Helvetica Neue, Helvetica, Arial, sans-serif';
  const CHART_LOOKS = {
    presentation: { font: SANS, title: [17, 700], sub: 13, label: 12.5, axisTitle: [13, 600], text: 12.5, ann: 12.5, line: 3, rule: 1.6,
      point: 44, bar: 2, grid: 'y', ticks: false, domain: 'x', ink: '#111418', ink2: '#3A4046', gridColor: '#E1E3DF', pad: 12,
      annColor: 2, hRatio: 0.6 },
    paper: { font: 'Arial, Helvetica, sans-serif', title: [10.5, 400], sub: 9.5, label: 9.5, axisTitle: [10, 400], text: 9.5, ann: 9.5,
      line: 1.25, rule: 0.8, point: 16, bar: 0, barStroke: 0.6, grid: false, ticks: 'out', domain: 'both', ink: '#000000', ink2: '#000000',
      pad: 4, width: 336, wide: 672, hRatio: 0.74, panelLetters: true, annColor: 'ink', noBg: true },
    minimal: { font: SANS, title: [13, 500], sub: 11, label: 11, axisTitle: [11, 400], text: 11, ann: 11, line: 1.75, rule: 1, point: 0,
      bar: 0, grid: false, ticks: false, domain: false, ink: '#262626', ink2: '#7A7F84', pad: 8, annColor: 0, hRatio: 0.55 },
    expressive: { font: '"Avenir Next", Avenir, "Segoe UI", system-ui, sans-serif', title: [19, 800], sub: 13, label: 12, axisTitle: [12.5, 700],
      text: 12, ann: 12.5, line: 3.4, rule: 2, point: 70, bar: 7, grid: 'dash', ticks: false, domain: false, ink: '#1B1740', ink2: '#5B5675',
      gridColor: '#E4E0F2', pad: 14,
      bg: '#FBFAFF', gradient: true, smooth: true, annColor: 2, hRatio: 0.62 },
  };
  const lookNow = () => (window.RBLooks && window.RBLooks.current ? window.RBLooks.current() : 'presentation');
  const chartLook = (l) => CHART_LOOKS[l] || CHART_LOOKS.presentation;
  /** The theme with the look's type and (in the light theme) its palette and ink. */
  function lookTheme(t, L) {
    // a theme a caller made for its own setting (a slide theme's colours and type, static/slides.js): kept as it is
    if (t.fixed) return { ...t, L };
    const o = { ...t, font: L.font, L };
    if (!t.dark) {
      if (L.cat) o.cat = L.cat.slice();
      o.ink = L.ink; o.ink2 = L.ink2;
      if (L.gridColor) o.grid = L.gridColor;
      if (L.bg && !L.noBg) o.lookBg = L.bg;
    }
    return o;
  }
  /** The colour annotations are drawn in, in this look: Paper black, Minimal its accent, the others the palette's
   *  dark red (its words are read: the ochre has the contrast of a mark, not of text). */
  const annColour = (t) => { const L = t.L || CHART_LOOKS.presentation; return L.annColor === 'ink' ? t.ink : t.cat[L.annColor || 0] || t.cat[0]; };

  // ---------------------------------------------------------------- simple maths in chart text, as Unicode
  // Vega draws plain text, so a chart's "m^-3", "n_j", "10^7 s^-1" or "σ_app" showed with its carets and underscores.
  // Written as Unicode super- and subscripts where every character has one (m⁻³, nⱼ, 10⁷ s⁻¹, σₐₚₚ).
  const SUPS = { 0: '⁰', 1: '¹', 2: '²', 3: '³', 4: '⁴', 5: '⁵', 6: '⁶', 7: '⁷', 8: '⁸', 9: '⁹', '+': '⁺', '-': '⁻', '−': '⁻', '=': '⁼', '(': '⁽', ')': '⁾', n: 'ⁿ', i: 'ⁱ' };
  const SUBS = { 0: '₀', 1: '₁', 2: '₂', 3: '₃', 4: '₄', 5: '₅', 6: '₆', 7: '₇', 8: '₈', 9: '₉', '+': '₊', '-': '₋', '=': '₌', '(': '₍', ')': '₎',
    a: 'ₐ', e: 'ₑ', h: 'ₕ', i: 'ᵢ', j: 'ⱼ', k: 'ₖ', l: 'ₗ', m: 'ₘ', n: 'ₙ', o: 'ₒ', p: 'ₚ', r: 'ᵣ', s: 'ₛ', t: 'ₜ', u: 'ᵤ', v: 'ᵥ', x: 'ₓ' };
  function uniText(s) {
    if (typeof s !== 'string' || !/[_^\\$]/.test(s)) return s;
    // maths between dollar signs stays as written: the chart's picture has it typeset (static/figmath.js, mathSvg)
    const keep = [];
    if (window.RBFigMath) s = s.replace(/\$[^$\n]+\$/g, (m) => { keep.push(m); return `\u0004${keep.length - 1}\u0004`; });
    const t = texLite(s).replace(/\u0004(\d+)\u0004/g, (x, i) => keep[+i]);
    return t.replace(/([\u0001\u0002])([^\u0003]*)\u0003/g, (m, k, body) => {
      const map = k === SUB ? SUBS : SUPS;
      return [...body].every((c) => map[c]) ? [...body].map((c) => map[c]).join('') : (k === SUB ? '_' : '^') + body;
    });
  }
  const uniAny = (v) => (Array.isArray(v) ? v.map(uniAny) : uniText(v));
  /** A log axis labelled 10⁻³ … 10¹⁶ (Vega wrote "1e+16"); plain numbers between 0.01 and 100. */
  function logLabelExpr() {
    const e = 'round(log(datum.value) / LN10)';
    let sup = `'' + ${e}`;
    for (const [c, u] of Object.entries(SUPS).filter(([c]) => /[0-9-]/.test(c))) sup = `replace(replace(${sup}, '${c}', '${u}'), '${c}', '${u}')`;
    return `abs(log(datum.value) / LN10 - ${e}) > 0.001 ? '' : abs(${e}) < 3 ? format(datum.value, '~g') : '10' + ${sup}`;
  }

  const DECADE = 'abs(log(datum.value) / LN10 - round(log(datum.value) / LN10)) < 0.001';
  /** A log axis: labelled 10ⁿ, gridlines and long ticks at the decades only (a gridline at every 2, 3 … 9 was a
   *  dense grey comb). */
  const logAxis = () => ({ labelExpr: logLabelExpr(), gridOpacity: { condition: { test: DECADE, value: 1 }, value: 0 },
    tickSize: { condition: { test: DECADE, value: 4 }, value: 2 } });

  /** What an AI hard-coded into a full Vega-Lite spec to style it, taken out so the look styles it: the spec's
   *  config, background and padding; each mark's colours, stroke widths, fonts and corner radii; colour scales'
   *  ranges and schemes; axis, legend and title fonts, colours, gridlines and widths. Data, encodings, scales'
   *  domains and types, formats, sorting and the words stay. (The user's own edits are applied after this.) */
  const MARK_LOOK_KEYS = /^(color|fill|stroke|strokeWidth|font|fontSize|fontWeight|fontStyle|cornerRadius\w*|strokeCap|strokeJoin|fillOpacity|strokeOpacity)$/;
  const GUIDE_LOOK_KEYS = /(Color|Font|FontSize|FontWeight|Width|Dash|Opacity)$|^(grid|domain|ticks|tickSize|font|fontSize|fontWeight|color|offset|gridDash|labelPadding|titlePadding)$/;
  function stripVisual(spec) {
    const walk = (v, top) => {
      if (!v || typeof v !== 'object') return;
      if (top || v.layer || v.hconcat || v.vconcat || v.concat || v.mark !== undefined) {
        delete v.config; delete v.background;
        if (!top) delete v.padding;
      }
      if (v.mark && typeof v.mark === 'object') {
        for (const k of Object.keys(v.mark)) if (MARK_LOOK_KEYS.test(k)) delete v.mark[k];
        if (v.mark.point && typeof v.mark.point === 'object') for (const k of Object.keys(v.mark.point)) if (MARK_LOOK_KEYS.test(k)) delete v.mark.point[k];
      }
      const enc = v.encoding;
      if (enc && typeof enc === 'object') {
        for (const ch of ['color', 'fill', 'stroke']) {
          const e = enc[ch];
          if (!e || typeof e !== 'object') continue;
          if (e.value !== undefined && !e.field && !e.condition) { delete enc[ch]; continue; }
          if (e.scale && typeof e.scale === 'object') { delete e.scale.range; delete e.scale.scheme; }
        }
        if (enc.strokeWidth && enc.strokeWidth.value !== undefined && !enc.strokeWidth.field) delete enc.strokeWidth;
        for (const e of Object.values(enc)) {
          if (!e || typeof e !== 'object') continue;
          for (const g of ['axis', 'legend', 'header']) if (e[g] && typeof e[g] === 'object') for (const k of Object.keys(e[g])) if (GUIDE_LOOK_KEYS.test(k)) delete e[g][k];
        }
      }
      if (v.title && typeof v.title === 'object') for (const k of Object.keys(v.title)) if (/(Color|Font|FontSize|FontWeight)$|^(color|font|fontSize|fontWeight|anchor|offset)$/.test(k)) delete v.title[k];
      for (const k of ['layer', 'hconcat', 'vconcat', 'concat']) if (Array.isArray(v[k])) v[k].forEach((c) => walk(c, false));
      if (v.spec) walk(v.spec, false);
    };
    walk(spec, true);
    return spec;
  }
  /** Words of a full Vega-Lite spec (titles, axis and legend titles) with their simple maths as Unicode. */
  function uniSpec(spec) {
    const walk = (v) => {
      if (!v || typeof v !== 'object') return;
      if (typeof v.title === 'string' || Array.isArray(v.title)) v.title = uniAny(v.title);
      else if (v.title && typeof v.title === 'object') { if (v.title.text !== undefined) v.title.text = uniAny(v.title.text); if (v.title.subtitle !== undefined) v.title.subtitle = uniAny(v.title.subtitle); }
      if (v.encoding) for (const e of Object.values(v.encoding)) {
        if (!e || typeof e !== 'object') continue;
        if (typeof e.title === 'string') e.title = uniText(e.title);
        for (const g of ['axis', 'legend']) if (e[g] && typeof e[g].title === 'string') e[g].title = uniText(e[g].title);
        // a log axis without a format of its own: 10ⁿ
        if (e.scale && e.scale.type === 'log' && e.type === 'quantitative' && e.axis !== null && !(e.axis && (e.axis.format || e.axis.labelExpr))) e.axis = { ...(e.axis || {}), ...logAxis() };
      }
      for (const k of ['layer', 'hconcat', 'vconcat', 'concat']) if (Array.isArray(v[k])) v[k].forEach(walk);
      if (v.spec) walk(v.spec);
    };
    walk(spec);
    return spec;
  }
  /** Panel letters: each panel of a multi-panel figure titled a, b, c … at its top left, in every look (the text
   *  says "panel b"); Paper sets them as a journal does, the others in their own title type. */
  function panelLetters(spec, L) {
    const panels = Array.isArray(spec.hconcat) ? spec.hconcat : Array.isArray(spec.vconcat) ? spec.vconcat : Array.isArray(spec.concat) ? spec.concat : null;
    if (!panels || panels.length < 2) return;
    panels.forEach((p, i) => {
      if (!p || typeof p !== 'object') return;
      const ch = String.fromCharCode(97 + i);
      const was = typeof p.title === 'string' || Array.isArray(p.title) ? p.title : p.title && (typeof p.title.text === 'string' || Array.isArray(p.title.text)) ? p.title.text : '';
      const more = p.title && typeof p.title === 'object' && !Array.isArray(p.title) ? p.title : {};
      p.title = { ...more, text: Array.isArray(was) ? [`${ch}   ${was[0]}`, ...was.slice(1)] : was ? `${ch}   ${was}` : ch, anchor: 'start', frame: 'group',
        ...(!L || L.panelLetters ? { fontWeight: 700, fontSize: 11 } : {}) };
    });
  }
  /** A dash and a marker for each series, as well as its colour, so series are told apart without colour (in black
   *  and white print, by a colour-blind reader, where two of many colours are close). The first line is solid, each
   *  later one has its own dash; markers (a scatter's points, the points on a line) have a shape per series. The
   *  dashes are sized to the line's weight, whose round ends lengthen each dash and shorten each gap by it. */
  const SERIES_SHAPES = ['circle', 'square', 'triangle-up', 'diamond', 'triangle-down', 'cross', 'triangle-right', 'triangle-left'];
  function seriesDashes(w) {
    const u = Math.max(1, w || 1);
    const p = (...seen) => seen.map((v, i) => +(i % 2 ? v * u + u : Math.max(1.5, v * u - u)).toFixed(2));  // dash, gap, dash, gap as seen (a dot stays a mark in the legend, whose lines have square ends)
    return [[1, 0], p(4.5, 1.5), p(1, 1.5), p(7, 1.5, 1, 1.5), p(10, 2.2), p(4.5, 1.5, 1, 1.5, 1, 1.5), p(2.4, 1.2), p(10, 1.5, 3, 1.5)];
  }
  function seriesChannels(v, m, L, own) {
    const enc = v.encoding, c = enc && enc.color;
    if (!c || typeof c !== 'object' || !c.field || c.type === 'quantitative' || c.type === 'temporal' || c.bin || c.aggregate || c.timeUnit) return;
    const line = m.type === 'line', pts = m.type === 'point' || (line && !!m.point);
    // the same series in the same order, in the same legend entry (Vega-Lite merges legends of one field)
    const same = { field: c.field, type: 'nominal', ...(c.sort !== undefined ? { sort: c.sort } : {}), ...(c.title !== undefined ? { title: c.title } : {}),
      ...(c.legend !== undefined ? { legend: c.legend && JSON.parse(JSON.stringify(c.legend)) } : {}) };
    const dom = c.scale && Array.isArray(c.scale.domain) ? { domain: c.scale.domain.slice() } : {};
    const add = {};
    if (line && m.strokeDash === undefined && !enc.strokeDash && own.dashes !== false) add.strokeDash = { ...same, scale: { ...dom, range: seriesDashes(typeof m.strokeWidth === 'number' ? m.strokeWidth : L.line) } };
    if (pts && !enc.shape && m.shape === undefined && own.shapes !== false) add.shape = { ...same, scale: { ...dom, range: SERIES_SHAPES } };
    if (!add.strokeDash && !add.shape) return;
    // lines without markers: the legend shows a length of each line, long enough for its dash to be seen (the
    // legend's dots would all be alike)
    if (add.strokeDash && !add.shape && c.legend !== null) {
      const w = typeof m.strokeWidth === 'number' ? m.strokeWidth : L.line;
      const sym = { symbolType: 'stroke', symbolSize: Math.round((Math.max(20, 8 * w)) ** 2), symbolStrokeWidth: w };
      v.encoding = { ...enc, color: { ...c, legend: { ...(c.legend || {}), ...sym } } };
      add.strokeDash.legend = { ...(add.strokeDash.legend || {}), ...sym };
      v.encoding = { ...v.encoding, ...add };
      return;
    }
    // (a dashed line's markers stay whole: their outline took the dashes)
    if (add.strokeDash && m.point) m.point = { ...(typeof m.point === 'object' ? m.point : { filled: true }), strokeWidth: 0 };
    v.encoding = { ...enc, ...add };
  }
  /** Marks styled in the look: line and rule weights, points, bar corners and outlines, text sizes, a dash and a
   *  marker per series, and (Expressive) smooth lines and gradient fills. `own` is the user's own style: what it
   *  sets stays (restyleVL applies it). */
  function lookMarks(vl, L, t, own) {
    own = own || {};
    const k = L.text / 11;
    const grad = (c) => ({ x1: 1, y1: 1, x2: 1, y2: 0, gradient: 'linear', stops: [{ offset: 0, color: mix(c, '#FFFFFF', 0.04) }, { offset: 1, color: mix(c, '#FFFFFF', 0.45) }] });
    const extra = [];
    const walk = (v) => {
      if (!v || typeof v !== 'object') return;
      for (const kk of ['layer', 'hconcat', 'vconcat', 'concat']) if (Array.isArray(v[kk])) v[kk].forEach(walk);
      if (v.spec) walk(v.spec);
      const m = v.mark && typeof v.mark === 'object' ? v.mark : typeof v.mark === 'string' ? (v.mark = { type: v.mark }) : null;
      if (!m) return;
      const enc = v.encoding || {};
      const coloured = enc.color && enc.color.field;
      if (m.type === 'line' || m.type === 'trail') {
        if (!own.lineW) m.strokeWidth = m.strokeDash ? Math.max(0.75, L.line * 0.6) : L.line;
        if (L.smooth && !m.interpolate) m.interpolate = 'monotone';
        if (m.point && own.markers === undefined) {
          if (!L.point) m.point = false;
          else if (typeof m.point === 'object') m.point = { ...m.point, size: L.point, ...(L.ticks === 'out' ? { stroke: null, strokeWidth: 0 } : {}) };
        }
        // Expressive: a single line gets a gradient fill under it
        if (L.gradient && !coloured && !t.dark && !m.strokeDash && enc.x && enc.y && enc.y.type === 'quantitative' && !v._rbFill
          && !(enc.y.scale && enc.y.scale.type === 'log')) {  // (an area down to zero on a log axis broke the panel)
          v._rbFill = true;
          extra.push({ host: v, layer: { mark: { type: 'area', clip: true, color: grad(typeof m.color === 'string' ? m.color : t.cat[0]), tooltip: false, ...(m.interpolate ? { interpolate: m.interpolate } : {}) }, encoding: { x: enc.x, y: { field: enc.y.field, type: 'quantitative' } } } });
        }
      } else if (m.type === 'rule') {
        if (!own.lineW && typeof m.strokeWidth === 'number') m.strokeWidth = m.strokeDash ? L.rule : Math.max(L.rule, m.strokeWidth * L.rule / 1.6);
      } else if (m.type === 'bar') {
        // bars side by side in a group fill their own slot of it: at the usual share of a band they were inset by
        // that share of the whole group's width, so the group stood to the right of its label and its error bars
        const slot = enc.xOffset ? 'width' : enc.yOffset ? 'height' : null;
        if (slot && m[slot] === undefined && m.size === undefined) m[slot] = { band: 1 };
        // the corners the app's own bars have, in the look's radius (none added to a spec's bars: Vega-Lite draws a
        // rounded bar end in a way that lost the clip of bars on an axis not starting at zero, 79,000 px tall)
        for (const c of ['cornerRadius', 'cornerRadiusEnd', 'cornerRadiusTopLeft', 'cornerRadiusTopRight']) if (m[c] !== undefined) { if (m.clip) delete m[c]; else m[c] = L.bar; }
        if (L.barStroke) { m.stroke = t.dark ? '#E5E6E1' : '#000000'; m.strokeWidth = L.barStroke; }
        // Minimal: one series of bars in grey (its accent is for what a note or a line points at)
        if (L === CHART_LOOKS.minimal && !coloured && !t.dark) m.color = '#8C8C8C';
        if (L.gradient && !coloured && !t.dark && !m.opacity && enc.x && enc.y) {
          const c = typeof m.color === 'string' ? m.color : t.cat[0], vert = enc.y.type === 'quantitative';
          m.color = { gradient: 'linear', ...(vert ? { x1: 1, y1: 1, x2: 1, y2: 0 } : { x1: 0, y1: 1, x2: 1, y2: 1 }),
            stops: [{ offset: 0, color: mix(c, '#FFFFFF', 0.62) }, { offset: 1, color: c }] };
        }
      } else if (m.type === 'rect' && m.cornerRadius !== undefined) {
        m.cornerRadius = Math.min(L.bar, 6);
      } else if (m.type === 'point' || m.type === 'circle') {
        if (!own.markerSize && typeof m.size === 'number' && m.size < 200) m.size = L.ticks === 'out' ? Math.max(14, L.point + 8) : Math.max(30, L.point || 40);
        if (L.ticks === 'out') { m.stroke = m.filled === false ? m.stroke : null; m.strokeWidth = m.filled === false ? 1 : 0; }
      } else if (m.type === 'errorbar') {
        m.thickness = L.ticks === 'out' ? 0.8 : L === CHART_LOOKS.expressive ? 2 : 1.4;
        if (!coloured && m.color === undefined) m.color = t.dark ? '#C9CCC8' : L.ink;
      } else if (m.type === 'text' && !own.labelPt) {
        if (typeof m.fontSize === 'number') m.fontSize = +(m.fontSize * k).toFixed(2);
        if (L.ticks === 'out' && Number(m.fontWeight) >= 600) m.fontWeight = 400;
      }
      seriesChannels(v, m, L, own);  // (unless the user turned them off in Edit figure)
    };
    walk(vl);
    for (const x of extra) {
      // the fill drawn under its line: as a layer of the same view (the line's view becomes a layer group)
      const h = x.host, line = { mark: h.mark, encoding: h.encoding, ...(h.params ? { params: h.params } : {}), ...(h.transform ? { transform: h.transform } : {}) };
      delete h.mark; delete h.encoding; delete h.params; delete h._rbFill;
      if (h.transform) { x.layer.transform = h.transform; delete h.transform; }
      h.layer = [x.layer, line];
    }
    return vl;
  }
  /** Vega config in the look (static/figedit.js vegaConfig puts the user's own edits over it). */
  function lookConfig(cfg0, L, t) {
    const cfg = JSON.parse(JSON.stringify(cfg0));
    cfg.font = t.font;
    // room on the right for half of a wide last tick label ("2,000"), which is centred on the axis end: heavier faces
    // and other systems' fonts (Linux) are wider, and it ran past the figure's edge in Expressive
    const right = t.lookBg ? Math.max(L.pad + 2, Math.round((L.label || 11) * 2)) : L.pad + 2;  // the card looks (Expressive)
    cfg.padding = { left: 4, right, top: Math.max(4, L.pad - 6), bottom: 4 };
    if (t.lookBg) { cfg.background = t.lookBg; cfg.padding = { left: L.pad, right, top: L.pad, bottom: L.pad }; }
    Object.assign(cfg.title, { fontSize: L.title[0], fontWeight: L.title[1], subtitleFontSize: L.sub, color: t.ink, subtitleColor: t.ink2, font: t.font, subtitleFont: t.font });
    const ax = cfg.axis;
    Object.assign(ax, { labelFontSize: L.label, titleFontSize: L.axisTitle[0], titleFontWeight: L.axisTitle[1], labelFont: t.font, titleFont: t.font,
      labelColor: t.ink2, titleColor: L.ticks === 'out' ? t.ink : t.ink2, gridColor: t.grid });
    const edge = t.dark ? t.rule : L.ticks === 'out' ? '#000000' : t.rule;
    if (L.ticks === 'out') Object.assign(ax, { ticks: true, tickSize: 3.5, tickWidth: 0.8, domain: true, domainWidth: 0.8, domainColor: edge, tickColor: edge, labelPadding: 3, titlePadding: 5, tickCount: 5 });
    else Object.assign(ax, { ticks: false, labelPadding: 6 });
    cfg.axisY = { ...cfg.axisY, domain: L.domain === 'both', ticks: L.ticks === 'out', grid: L.grid === 'y' || L.grid === 'dash', ...(L.grid === 'dash' ? { gridDash: [2, 4] } : {}), labelPadding: L.ticks === 'out' ? 3 : 7 };
    // without ticks the x labels sit further down, clear of the y axis's lowest label in the corner ("9.50" on "0.0")
    cfg.axisX = { ...cfg.axisX, domain: L.domain === 'both' || L.domain === 'x', ticks: L.ticks === 'out', grid: false, ...(L.ticks === 'out' ? {} : { labelPadding: 9 }) };
    cfg.axisBand = { ...cfg.axisBand, ticks: L.ticks === 'out' };
    if (L.domain === false) cfg.axisX.domain = false;
    Object.assign(cfg.legend, { labelFontSize: L.label, titleFontSize: L.axisTitle[0], labelFont: t.font, titleFont: t.font, labelColor: t.ink2, titleColor: t.ink });
    cfg.header = { ...cfg.header, labelFontSize: L.label + 1, labelFont: t.font, titleFont: t.font };
    cfg.text = { ...cfg.text, fontSize: L.text, font: t.font, color: t.ink };
    cfg.line = { ...cfg.line, strokeWidth: L.line, ...(L.smooth ? { interpolate: 'monotone' } : {}) };
    cfg.rule = { ...cfg.rule, strokeWidth: L.rule };
    cfg.point = { ...cfg.point, size: L.point || 30 };
    cfg.bar = { ...cfg.bar, ...(L.barStroke ? { stroke: t.dark ? '#E5E6E1' : '#000000', strokeWidth: L.barStroke } : {}) };
    cfg.mark = { ...cfg.mark, color: t.cat[0] };
    cfg.range = { ...cfg.range, category: catRange(t) };
    cfg.errorbar = { ...cfg.errorbar, color: t.dark ? '#C9CCC8' : L.ink, thickness: L.ticks === 'out' ? 0.8 : 1.4 };
    cfg.view = { stroke: null };
    return cfg;
  }

  // LaTeX in a JSON string that happens to be a valid escape: "\\beta" "\\frac" "\\theta" "\\nu" "\\rho" parse as
  // backspace, form feed, tab, newline and return and lose their backslash ("eta", "rac"). Put back where a TeX command
  // was clearly meant (never intended in a chart's text: backspace and form feed; the others only before a command name).
  const TEX_AFTER = { '\b': 'b', '\f': 'f' };
  function texSafe(k, v) {
    if (typeof v !== 'string' || !/[\b\f\t\n\r]/.test(v)) return v;
    return v.replace(/[\b\f]/g, (c) => '\\' + TEX_AFTER[c])
      .replace(/\t(?=(au|heta|imes|ilde|ext|frac|op)\b|au|heta|imes|ext)/g, '\\t')
      .replace(/\n(?=(u|abla|eq|ot|eg|i)\b|u_|u\^|abla|eq|ot)/g, '\\n')
      .replace(/\r(?=(ho|ightarrow|m)\b|ho|ightarrow|m\{)/g, '\\r');
  }
  function parseJSON(src, what) {
    const p = parseJSONRaw(src, what);
    return JSON.parse(JSON.stringify(p), texSafe);
  }
  function parseJSONRaw(src, what) {
    let s = String(src || '').trim();
    // a fenced block inside the block, or text around the JSON (a small model's habit): keep the outermost object
    if (!s.startsWith('{') && !s.startsWith('[')) { const a = s.indexOf('{'), b = s.lastIndexOf('}'); if (a >= 0 && b > a) s = s.slice(a, b + 1); }
    try { return JSON.parse(s); } catch (e) {
      // common slips: trailing commas, comments, single quotes, smart quotes
      // and "..." standing in for more rows, a small model's habit ({"x": 1}, ..., {"x": 9})
      const fixed = s.replace(/\/\/[^\n"]*$/gm, '').replace(/^\s*(\.\.\.|…)\s*,?\s*$/gm, '').replace(/,\s*(\.\.\.|…)\s*(?=[,\]}])/g, '')
        .replace(/([}\]],)[ \t]*[^\s{\["\]}\n][^\n]*$/gm, '$1')  // a note after a row: {...}, *Cathode replaced*
        .replace(/,\s*([}\]])/g, '$1').replace(/[“”]/g, '"').replace(/[‘’]/g, "'");
      try { return JSON.parse(fixed); } catch { /* below */ }
      try { return JSON.parse(fixed.replace(/'([^'\\]*)'/g, '"$1"')); } catch { /* below */ }
      // a backslash JSON doesn't know (LaTeX in a label, "\alpha", "\(" or a Windows path), the slip llama makes most:
      // kept as a literal backslash ("Bad escaped character" otherwise). Read in pairs, so "\\mu" (an escaped
      // backslash, then mu) stays as it is and only a lone "\m" or "\," is doubled
      const esc = escapeLone(fixed);
      try { return JSON.parse(esc); } catch { /* below */ }
      try { return JSON.parse(esc.replace(/'([^'\\]*)'/g, '"$1"')); } catch { /* below */ }
      // arithmetic written where a number goes (1/298, np.log(0.012), 2**3, math.exp(-1)): worked out, never run
      const calc = numbersFromArithmetic(esc);
      if (calc !== esc) {
        try { return JSON.parse(calc); } catch { /* below */ }
        try { return JSON.parse(calc.replace(/'([^'\\]*)'/g, '"$1"')); } catch { /* below */ }
      }
      throw new Error(`the ${what} is not valid JSON (${e.message})`);
    }
  }
  /** Backslashes JSON doesn't know, doubled, reading escapes in pairs ("\\" is one escaped backslash). */
  function escapeLone(s) {
    return s.replace(/\\(u[0-9a-fA-F]{4}|.|$)/gs, (m, c) => (/^(u[0-9a-fA-F]{4}|["\\/bfnrt])$/.test(c) ? m : '\\\\' + c));
  }
  /** Values outside strings that are arithmetic, not JSON numbers, replaced by the number they work out to
   *  (safeArith: no eval). Anything that isn't arithmetic is left for the error message. */
  function numbersFromArithmetic(s) {
    let out = '', i = 0;
    const n = s.length;
    while (i < n) {
      const c = s[i];
      if (c === '"') {  // a string: copied as it is
        let j = i + 1;
        while (j < n && s[j] !== '"') j += s[j] === '\\' ? 2 : 1;
        out += s.slice(i, j + 1); i = j + 1; continue;
      }
      if (c === ':' || c === '[' || c === ',') {
        out += c; i++;
        let j = i;
        while (j < n && /\s/.test(s[j])) j++;
        // the value: up to the next , ] } outside brackets
        let k = j, depth = 0;
        while (k < n) {
          const d = s[k];
          if (d === '"' || d === '{' || (d === '[' && depth === 0 && k === j)) break;
          if (d === '(') depth++;
          else if (d === ')') depth--;
          else if (depth <= 0 && (d === ',' || d === ']' || d === '}')) break;
          k++;
        }
        const raw = s.slice(j, k).trim();
        if (raw && !/^(-?\d+(\.\d+)?([eE][-+]?\d+)?|true|false|null)$/.test(raw) && /[\d)]/.test(raw)) {
          const v = safeArith(raw);
          if (v !== null) { out += s.slice(i, j) + JSON.stringify(Number(v.toPrecision(12))); i = k; continue; }
        }
        continue;
      }
      out += c; i++;
    }
    return out;
  }
  // ---------------------------------------------------------------- the order categories are drawn in
  // Vega-Lite sorts categories alphabetically unless told otherwise: "After" came before "Before", so a slope chart
  // of gains drew every gain as a fall. Categories keep the order the data gives them, or, when they are a known
  // sequence (before/after, months, weekdays, low/medium/high, Q1-Q4, "Site 2" before "Site 10"), that order.
  const SEQUENCES = [
    ['before', 'during', 'after'], ['pre', 'post'], ['pre-treatment', 'post-treatment'], ['baseline', 'follow-up', 'followup', 'end'],
    ['control', 'treatment', 'treated'], ['placebo', 'drug'], ['old', 'new'], ['past', 'present', 'future'],
    ['none', 'very low', 'low', 'low-medium', 'medium', 'moderate', 'medium-high', 'high', 'very high', 'extreme'],
    ['small', 'medium', 'large', 'extra large'], ['min', 'mean', 'median', 'max'], ['first', 'second', 'third', 'fourth', 'fifth'],
    ['morning', 'afternoon', 'evening', 'night'], ['spring', 'summer', 'autumn', 'fall', 'winter'],
    ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'],
    ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'],
    ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'], ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'],
    ['q1', 'q2', 'q3', 'q4'], ['h1', 'h2'], ['train', 'validation', 'val', 'test'], ['training', 'validation', 'testing', 'test'],
  ];
  const seqKey = (v) => String(v).trim().toLowerCase().replace(/[.\s]+$/, '').replace(/^(\w{3,})\.$/, '$1');
  /** The order to draw these category values in (first appearance in the data, unless they are a known sequence
   *  or labels told apart by a number). */
  function catOrder(values) {
    const seen = [];
    for (const v of values) if (v !== undefined && v !== null && v !== '' && !seen.some((x) => x === v)) seen.push(v);
    if (seen.length < 2) return seen;
    const keys = seen.map(seqKey);
    for (const seq of SEQUENCES) {
      if (keys.every((k) => seq.includes(k) || seq.some((q) => k.startsWith(q + ' ') || k.endsWith(' ' + q)))) {
        const rank = (k) => { const i = seq.indexOf(k); return i >= 0 ? i : seq.findIndex((q) => k.startsWith(q + ' ') || k.endsWith(' ' + q)); };
        return seen.map((v, i) => [v, rank(keys[i]), i]).sort((a, b) => a[1] - b[1] || a[2] - b[2]).map((x) => x[0]);
      }
    }
    // the same words with a number ("Site 2", "Site 10", "Week 3", "T1"): by the number
    const m = seen.map((v) => /^(.*?)(\d+(?:\.\d+)?)(\D*)$/.exec(String(v)));
    if (m.every((x) => x && x[1] === m[0][1] && x[3] === m[0][3])) return seen.map((v, i) => [v, Number(m[i][2]), i]).sort((a, b) => a[1] - b[1] || a[2] - b[2]).map((x) => x[0]);
    return seen;
  }
  const CALC_RE = /\b(np|numpy|math)\.|\b(log|ln|log10|log2|exp|sqrt)\s*\(|\*\*/;
  /** A number from a cell: written normally ("4.1", "1,200", "35%"), or as arithmetic with a maths call or a power. */
  const numOrCalc = (v) => { const n = num(v); return n !== null ? n : typeof v === 'string' && CALC_RE.test(v) ? safeArith(v) : null; };
  /** A number from simple arithmetic (+ - * / ** ^, brackets, log/ln/log10/log2/exp/sqrt/abs/pow/sin/cos/tan, pi
   *  and e, with or without "np." / "math." / "numpy."), or null. A small recursive reader: nothing is run. */
  function safeArith(src) {
    const s = String(src).replace(/\b(?:np|numpy|math|Math)\./g, '').replace(/\*\*/g, '^').replace(/[\u2212\u2013]/g, '-').trim();
    if (!s || s.length > 200 || /[^\w\s.+\-*/^(),]/.test(s)) return null;
    const FN = { log: Math.log, ln: Math.log, log10: Math.log10, log2: Math.log2, exp: Math.exp, sqrt: Math.sqrt, abs: Math.abs,
      sin: Math.sin, cos: Math.cos, tan: Math.tan, floor: Math.floor, ceil: Math.ceil, round: Math.round };
    const CONST = { pi: Math.PI, e: Math.E, PI: Math.PI, E: Math.E };
    let i = 0;
    const ws = () => { while (/\s/.test(s[i] || '')) i++; };
    const fail = () => { throw new Error('not arithmetic'); };
    function expr() { let v = term(); for (;;) { ws(); const c = s[i]; if (c === '+' || c === '-') { i++; const r = term(); v = c === '+' ? v + r : v - r; } else return v; } }
    function term() { let v = power(); for (;;) { ws(); const c = s[i]; if (c === '*' || c === '/') { i++; const r = power(); v = c === '*' ? v * r : v / r; } else return v; } }
    function power() { const b = unary(); ws(); if (s[i] === '^') { i++; return b ** power(); } return b; }
    function unary() { ws(); if (s[i] === '-') { i++; return -unary(); } if (s[i] === '+') { i++; return unary(); } return atom(); }
    function atom() {
      ws();
      if (s[i] === '(') { i++; const v = expr(); ws(); if (s[i] !== ')') fail(); i++; return v; }
      const m = /^(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?/.exec(s.slice(i));
      if (m) { i += m[0].length; return Number(m[0]); }
      const w = /^[A-Za-z_]\w*/.exec(s.slice(i));
      if (!w) fail();
      i += w[0].length; ws();
      if (s[i] === '(') {
        i++; const args = [expr()]; ws();
        while (s[i] === ',') { i++; args.push(expr()); ws(); }
        if (s[i] !== ')') fail(); i++;
        if (w[0] === 'pow' || w[0] === 'power') { if (args.length !== 2) fail(); return args[0] ** args[1]; }
        if (w[0] === 'log' && args.length === 2) return Math.log(args[0]) / Math.log(args[1]);
        if (!FN[w[0]] || args.length !== 1) fail();
        return FN[w[0]](args[0]);
      }
      if (w[0] in CONST) return CONST[w[0]];
      return fail();
    }
    try { const v = expr(); ws(); if (i !== s.length || !Number.isFinite(v)) return null; return v; } catch { return null; }
  }

  // ---------------------------------------------------------------- reading numbers the way people write them
  const PM = /^\s*([-+]?\d[\d,]*\.?\d*(?:e[-+]?\d+)?)\s*(?:±|\+\/-|\+-|\+\/−)\s*(\d[\d,]*\.?\d*(?:e[-+]?\d+)?)\s*([%a-zA-Zµμ/^\d]*)\s*$/i;
  function num(v) {
    if (typeof v === 'number') return Number.isFinite(v) ? v : null;
    if (typeof v !== 'string' || v.length > 200) return null;  // (no number is written that long)
    const s = v.trim().replace(/[\u2212\u2013]/g, '-');
    if (!s) return null;
    const m = /^([-+]?)\$?\s*(\d[\d,]*\.?\d*|\.\d+)(?:e([-+]?\d+))?\s*(%|[a-zA-Zµμ/]{0,6})?$/i.exec(s);
    if (!m || (m[2].includes(',') && !/^\d{1,3}(,\d{3})+(\.\d*)?$/.test(m[2]))) return null;
    const x = Number(m[1] + m[2].replace(/,/g, '') + (m[3] ? 'e' + m[3] : ''));
    return Number.isFinite(x) ? x : null;
  }
  /** the unit a number was written with ("300 V", "45%", "12 ms") */
  const UNIT_END = /\d\s*(%|[a-zA-Zµμ/]{1,6})$/;
  /** A d3 number format for labels of these values: about three significant figures of the smallest, with thousands
   *  separators and never an exponent for everyday sizes (1540.5 read "1.54e+3"). `show` writes a value the same way. */
  function numFmt(vals) {
    const a = vals.map(Number).filter((v) => Number.isFinite(v) && v !== 0).map(Math.abs);
    const lo = a.length ? Math.min(...a) : 1, hi = a.length ? Math.max(...a) : 1;
    if (lo < 1e-3 || hi >= 1e9) return { format: ',.3~g', show: (v) => String(Number(Number(v).toPrecision(3))) };
    const whole = vals.every((v) => Number.isInteger(Number(v)));
    const d = whole ? 0 : Math.max(0, Math.min(3, 2 - Math.floor(Math.log10(lo))));
    return { format: d ? `,.${d}~f` : ',.0f', show: (v) => Number(v).toLocaleString('en-US', { maximumFractionDigits: d }) };
  }
  const MONTHS = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, sept: 9, oct: 10, nov: 11, dec: 12 };
  /** An ISO date (YYYY-MM-DD) from what people write ("2022-03", "Mar 2023", "March 2023", "2023/03/14"), or null. */
  function isoDate(v) {
    if (typeof v !== 'string') return null;
    const s = v.trim();
    let m = /^(\d{4})[-/](\d{1,2})(?:[-/](\d{1,2}))?(?:[T ].*)?$/.exec(s);
    if (m) return `${m[1]}-${m[2].padStart(2, '0')}-${(m[3] || '1').padStart(2, '0')}`;
    m = /^([A-Za-z]{3,9})\.?\s+(\d{1,2},?\s+)?(\d{4})$/.exec(s);
    if (m && MONTHS[m[1].slice(0, 4).toLowerCase()] !== undefined || (m && MONTHS[m[1].slice(0, 3).toLowerCase()])) {
      const mo = MONTHS[m[1].slice(0, 4).toLowerCase()] || MONTHS[m[1].slice(0, 3).toLowerCase()];
      return `${m[3]}-${String(mo).padStart(2, '0')}-${(m[2] ? parseInt(m[2], 10) : 1).toString().padStart(2, '0')}`;
    }
    return null;
  }
  const isYear = (x) => Number.isInteger(x) && x >= 1000 && x <= 2999;
  /** relative luminance of a #rrggbb colour (0 black, 1 white) */
  function lum(hex) {
    const h = String(hex).replace('#', '');
    const c = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }
  /** where on a colour ramp (0 to 1) the background turns dark enough that white text reads better than black */
  function darkFrom(ramp) {
    const n = ramp.length - 1;
    const dark = ramp.map((c) => lum(c) < 0.2);  // below about 0.2, white text has the better contrast
    if (dark[0] && !dark[n]) { const i = dark.indexOf(false); return { at: (i - 0.5) / n, darkBelow: true }; }
    const i = dark.indexOf(true);
    return { at: i < 0 ? 2 : (i - 0.5) / n, darkBelow: false };
  }
  /** What a column holds: 'year', 'date', 'num' or 'cat'. */
  function kindOf(rows, f) {
    const vals = rows.map((r) => r && r[f]).filter((x) => x !== undefined && x !== null && x !== '');
    if (!vals.length) return 'cat';
    if (vals.every((x) => typeof x === 'number')) return vals.every(isYear) ? 'year' : 'num';
    if (vals.every((x) => typeof x === 'string' && isoDate(x))) return 'date';
    return 'cat';
  }
  /** Rows cleaned: numbers written as text become numbers, "4.1 ± 0.3" splits into the value and <field>__err,
   *  dates become ISO dates. The fields that had an uncertainty are returned too. */
  function cleanRows(rows) {
    const errFields = new Set(), written = {};
    const out = rows.filter((r) => r && typeof r === 'object' && !Array.isArray(r)).map((r) => {
      const o = {};
      for (const [k, v] of Object.entries(r)) {
        if (typeof v === 'string') {
          const pm = v.length <= 200 && PM.exec(v);
          if (pm) { o[k] = Number(pm[1].replace(/,/g, '')); o[k + '__err'] = Number(pm[2].replace(/,/g, '')); errFields.add(k); continue; }
          const n = num(v);
          if (n !== null && !/^\d{4}[-/]\d/.test(v.trim())) {
            o[k] = n;
            const u = UNIT_END.exec(v.trim());
            if (u) { const w = written[k] || (written[k] = { labels: new Map(), units: new Set(), n: 0 }); w.labels.set(n, v.trim()); w.units.add(u[1]); }
            continue;
          }
          // arithmetic written as text ("np.log(0.012)", "2**10", "exp(-0.5)"): worked out. Only with a maths call or
          // a power, so a label like "2-3" or "1/2" stays a label
          const a = CALC_RE.test(v) ? safeArith(v) : null;
          if (a !== null) { o[k] = a; continue; }
          const d = isoDate(v);
          o[k] = d || v;
        } else o[k] = v;
      }
      return o;
    });
    // a column that is mostly numbers with a stray text cell keeps the text as-is; one that is all numbers is numeric
    // a column written with a unit ("300 V", "45%"): what each number was written as (when the column names
    // categories they are drawn as written), and the unit when every cell has the same one (for the axis title)
    const units = {};
    for (const [k, w] of Object.entries(written)) {
      const all = out.every((r) => r[k] === undefined || r[k] === null || r[k] === '' || (typeof r[k] === 'number' && w.labels.has(r[k])));
      units[k] = { labels: w.labels, unit: all && w.units.size === 1 ? [...w.units][0] : null };
    }
    return { rows: out, errFields, units };
  }
  // ---------------------------------------------------------------- a field of numbers: ramps, levels, contour lines
  const hexRgb = (h) => [1, 3, 5].map((i) => parseInt(String(h).slice(i, i + 2), 16));
  /** The colour a share f (0 to 1) of the way along a ramp of hex colours (straight between its steps, as Vega and
   *  an SVG gradient both draw it, so a cell, its place on the colour bar and a contour's label agree). */
  function rampAt(ramp, f) {
    const n = ramp.length - 1, p = Math.max(0, Math.min(1, Number.isFinite(f) ? f : 0)) * n, i = Math.min(n - 1, Math.floor(p));
    const a = hexRgb(ramp[i]), b = hexRgb(ramp[i + 1]), u = p - i;
    return '#' + a.map((v, k) => Math.round(v + (b[k] - v) * u).toString(16).padStart(2, '0')).join('').toUpperCase();
  }
  /** Round values from lo to hi, about n of them (1, 2 or 5 times a power of ten apart). */
  function roundSteps(lo, hi, n) {
    if (!(hi > lo)) return [];
    const raw = (hi - lo) / Math.max(1, n), mag = 10 ** Math.floor(Math.log10(raw)), e = raw / mag;
    const st = (e >= 7.07 ? 10 : e >= 3.16 ? 5 : e >= 1.41 ? 2 : 1) * mag, out = [];
    for (let k = Math.ceil(lo / st - 1e-9); k * st <= hi + st * 1e-9; k++) out.push(+(k * st).toPrecision(12));
    return out;
  }
  /** The lines along which a gridded field z[j][i] (at xs[i], ys[j]) has the value `level`: a list of lines, each a
   *  list of [x, y]. Marching squares, each crossing placed by straight interpolation along its grid edge; a saddle
   *  is decided by the square's mean. Squares with a missing corner have no line. */
  function contourLines(xs, ys, z, level) {
    const nx = xs.length, ny = ys.length, segs = [], at = new Map();
    const pt = (kind, i, j) => {  // the crossing on the edge from node (i, j) to the right ('h') or upwards ('v')
      const a = z[j][i], b = kind === 'h' ? z[j][i + 1] : z[j + 1][i], u = (level - a) / (b - a);
      return kind === 'h' ? [xs[i] + u * (xs[i + 1] - xs[i]), ys[j]] : [xs[i], ys[j] + u * (ys[j + 1] - ys[j])];
    };
    const add = (e1, e2) => {
      const k = segs.length;
      segs.push({ e: [e1.join(), e2.join()], p: [pt(...e1), pt(...e2)], used: false });
      for (const e of segs[k].e) { if (!at.has(e)) at.set(e, []); at.get(e).push(k); }
    };
    for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) {
      const a = z[j][i], b = z[j][i + 1], c = z[j + 1][i + 1], d = z[j + 1][i];
      if (![a, b, c, d].every(Number.isFinite)) continue;
      const A = a >= level, B = b >= level, C = c >= level, D = d >= level;
      const bottom = ['h', i, j], right = ['v', i + 1, j], top = ['h', i, j + 1], left = ['v', i, j];
      const cross = [A !== B && bottom, B !== C && right, C !== D && top, D !== A && left].filter(Boolean);
      if (cross.length === 2) add(cross[0], cross[1]);
      else if (cross.length === 4) {
        const mid = (a + b + c + d) / 4 >= level;
        if (mid !== A) { add(left, bottom); add(right, top); } else { add(bottom, right); add(top, left); }
      }
    }
    // the pieces joined end to end into lines (open ones from an end, then the closed ones)
    const lines = [];
    const walk = (k0, e0) => {
      const line = [];
      let k = k0, from = e0;
      for (;;) {
        const sg = segs[k]; sg.used = true;
        const i = sg.e[0] === from ? 0 : 1;
        if (!line.length) line.push(sg.p[i]);
        line.push(sg.p[1 - i]);
        from = sg.e[1 - i];
        const next = (at.get(from) || []).find((q) => !segs[q].used);
        if (next === undefined) break;
        k = next;
      }
      return line;
    };
    for (const [e, ks] of at) if (ks.length === 1 && !segs[ks[0]].used) lines.push(walk(ks[0], e));
    segs.forEach((sg, k) => { if (!sg.used) lines.push(walk(k, sg.e[0])); });
    return lines;
  }
  const human = (f) => String(f).replace(/__err$/, '').replace(/[_]+/g, ' ').replace(/\s+/g, ' ').trim().replace(/^./, (c) => c.toUpperCase());
  const asField = (v) => (typeof v === 'string' ? { field: v } : v && typeof v === 'object' && v.field ? { ...v } : null);
  const titleOf = (fs, fallback) => {
    if (!fs) return fallback;
    const base = fs.title != null ? String(fs.title) : human(fs.field);
    return fs.unit && !base.includes('(') ? `${base} (${fs.unit})` : base;
  };
  const KINDS = {
    bar: 'bar', bars: 'bar', column: 'bar', columns: 'bar', 'bar chart': 'bar', 'bar-chart': 'bar', vbar: 'bar',
    hbar: 'hbar', 'horizontal bar': 'hbar', 'horizontal-bar': 'hbar', barh: 'hbar',
    grouped: 'grouped', 'grouped bar': 'grouped', 'grouped-bar': 'grouped', clustered: 'grouped',
    stacked: 'stacked', 'stacked bar': 'stacked', 'stacked-bar': 'stacked',
    line: 'line', lines: 'line', 'line chart': 'line', 'time series': 'line', timeseries: 'line', 'time-series': 'line',
    area: 'area', scatter: 'scatter', 'scatter plot': 'scatter', points: 'scatter', point: 'scatter', xy: 'scatter',
    heatmap: 'heatmap', 'heat map': 'heatmap', matrix: 'heatmap', histogram: 'histogram', hist: 'histogram',
    box: 'box', boxplot: 'box', 'box plot': 'box', dot: 'dot', lollipop: 'dot', timeline: 'timeline',
    field: 'heatmap', 'field map': 'heatmap', 'continuous heatmap': 'heatmap', 'filled contour': 'heatmap', 'contour map': 'heatmap',
    contour: 'heatmap', contourf: 'heatmap', surface: 'heatmap', '3d': 'heatmap', mesh: 'heatmap', 'color map': 'heatmap', colormap: 'heatmap', density: 'heatmap', grid: 'heatmap', imshow: 'heatmap', pcolormesh: 'heatmap',
    'line plot': 'line', plot: 'auto', chart: 'auto', 'scatterplot': 'scatter', bubble: 'scatter', column_chart: 'bar',
    errorbar: 'bar', 'error bar': 'bar', 'error bars': 'bar', violin: 'box', 'step': 'line', spline: 'line', curve: 'line',
    events: 'timeline', chronology: 'timeline', 'bar-chart-horizontal': 'hbar', horizontal: 'hbar', auto: 'auto',
  };
  const isSimple = (s) => !!(s && typeof s === 'object' && !Array.isArray(s) && s.mark === undefined && !s.layer && !s.hconcat
    && !s.vconcat && !s.concat && !s.facet && !s.repeat && !s.spec && (s.kind || s.chart || Array.isArray(s.data) || Array.isArray(s.events)
      || Array.isArray(s.panels) || (s.data && Array.isArray(s.data.values))));
  /** A figure of several panels in the simple spec: {"panels": [{a simple chart}, ...], "columns": 2, "share": "y"}.
   *  What the figure itself says (kind, data, x, y, series ...) is each panel's default; a panel says what differs. */
  const isPanels = (s) => isSimple(s) && Array.isArray(s.panels);
  const PANEL_OWN = new Set(['panels', 'title', 'subtitle', 'caption', 'columns', 'cols', 'share', 'shareX', 'shareY', 'sharex', 'sharey',
    'size', 'rbStyle', 'annotations', 'annotate', 'note', 'notes', 'legend']);
  const panelSpecs = (s) => {
    const base = Object.fromEntries(Object.entries(s).filter(([k]) => !PANEL_OWN.has(k)));
    return s.panels.map((p) => ({ ...base, ...(p && typeof p === 'object' && !Array.isArray(p) ? p : {}) }));
  };
  /** Which axes the panels share: {x, y} from "share": "x" | "y" | "both" | "none" (or shareX / shareY: true). */
  const panelShare = (s) => {
    const w = String(s.share === true ? 'both' : s.share || '').toLowerCase().trim();
    const yes = (v) => v === true || /^(true|yes|all|row|col|column|shared)$/i.test(String(v));
    return { x: /^(x|both|xy|x,\s*y|all|axes)$/.test(w) || yes(s.shareX) || yes(s.sharex), y: /^(y|both|xy|x,\s*y|all|axes)$/.test(w) || yes(s.shareY) || yes(s.sharey) };
  };

  /** A simple spec checked for the repair loop (readable messages a small model can act on). */
  function checkSimple(s) {
    if (Array.isArray(s.panels)) {
      if (!s.panels.length) throw new Error('"panels" is empty: give each panel as a simple chart, {"kind", "data", "x", "y", "title"}');
      if (s.panels.length > 12) throw new Error('a figure has at most 12 panels');
      panelSpecs(s).forEach((p, i) => {
        const where = `panel ${String.fromCharCode(97 + i)}`;
        if (!s.panels[i] || typeof s.panels[i] !== 'object' || Array.isArray(s.panels[i])) throw new Error(`${where} must be an object: a simple chart, {"kind", "data", "x", "y", "title"}`);
        if (Array.isArray(p.panels)) throw new Error(`${where} has panels of its own: a panel is one simple chart`);
        let k;
        try { k = checkSimple(p); } catch (e) { throw new Error(`${where}: ${e.message}`); }
        if (k === 'timeline') throw new Error(`${where} is a timeline: a timeline is a figure of its own, not a panel`);
      });
      return 'panels';
    }
    const raw = String(s.kind || s.chart || '').toLowerCase().trim();
    // an unknown kind (a small model's "contourf", "radar"): the app chooses one from the data instead of failing
    const kind = KINDS[raw] || KINDS[raw.replace(/[ _-]?(chart|plot|graph)$/, '')] || 'auto';
    if (kind === 'timeline') {
      const ev = s.events || s.data;
      if (!Array.isArray(ev) || !ev.length) throw new Error('a timeline needs "events": [{"date": "2003", "label": "..."}, ...]');
      return kind;
    }
    const rows = Array.isArray(s.data) ? s.data : s.data && Array.isArray(s.data.values) ? s.data.values : null;
    if (!rows || !rows.length) throw new Error('the chart has no data: add "data": [{"x": ..., "y": ...}, ...] with the numbers inline');
    if (!rows.some((r) => r && typeof r === 'object' && !Array.isArray(r))) throw new Error('"data" must be a list of objects like {"group": "A", "value": 3}');
    return kind;
  }

  /** A chart whose numbers aren't there must not draw as an empty frame with a "0.000000" axis: it fails with what
   *  is wrong, so the AI is asked to fix it (static/blocks.js repair) or the reader is told. `field` is the value
   *  column, `binned` a histogram's column; `kind` the chart kind ('line' needs two points). */
  function degenerateCheck(rows, field, binned, kind) {
    for (const f of [field, binned].filter(Boolean)) {
      const vals = rows.map((r) => r && r[f]).filter((v) => v !== undefined && v !== null && v !== '');
      if (!vals.length) throw new Error(`no row has a value for "${f}": put the numbers in the data`);
      if (vals.some((v) => Array.isArray(v) || (v && typeof v === 'object'))) {
        throw new Error(`"${f}" holds lists, not numbers: give one row per value, e.g. [{"group": "A", "month": 1, "${f}": 120}, ...]`);
      }
      const nums = vals.map(numOrCalc).filter((v) => v !== null && Number.isFinite(v));
      if (!nums.length) throw new Error(`"${f}" has no numbers (it holds ${JSON.stringify(String(vals[0])).slice(0, 40)}): use plain numbers`);
      if (nums.length < vals.length / 2) throw new Error(`most values of "${f}" are not numbers: use plain numbers`);
      if (nums.length > 1 && nums.every((v) => v === 0)) throw new Error(`every value of "${f}" is 0: the real numbers are missing`);
    }
    if ((kind === 'line' || kind === 'area') && rows.length < 2) throw new Error('a line needs at least two points: add the other data rows');
  }
  /** The same check for each mark of a Vega-Lite spec, on the fields it plots (computed fields are left alone). */
  function degenerateVL(spec) {
    if (JSON.stringify(spec).includes('"transform"')) return;  // a calculated field: its values aren't in the rows
    const near = rowsByView(spec);
    for (const v of viewsOf(spec)) {
      const rows = near.get(v);
      if (!rows || !rows.length || !v.encoding) continue;
      const m = typeof v.mark === 'string' ? v.mark : v.mark && v.mark.type;
      for (const ch of ['x', 'y', 'theta']) {
        const e = v.encoding[ch];
        if (!e || typeof e !== 'object' || !e.field || e.type !== 'quantitative' || (e.aggregate && e.aggregate !== 'mean' && e.aggregate !== 'sum') || e.bin) continue;
        if (!rows.some((r) => r && r[e.field] !== undefined)) continue;  // a field from elsewhere (a fold, a lookup)
        degenerateCheck(rows, e.field, null, m === 'line' || m === 'area' ? 'line' : m);
      }
    }
  }

  /** A chart's plot height at this width in this look (its shape: Paper a journal panel, Minimal flatter). */
  const chartHeight = (kind, width, L) => Math.round(Math.min(340, Math.max(L && L.width ? 170 : 220, width * ((L && L.hRatio) || 0.58))));
  /** An axis's range as Vega rounds it ("nice"), about n ticks. */
  function niceRange(lo, hi, n, log) {
    if (log) return [10 ** Math.floor(Math.log10(lo)), 10 ** Math.ceil(Math.log10(hi))];
    if (!(hi > lo)) return [lo - 1, hi + 1];
    const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw)), st = [1, 2, 5, 10].map((k) => k * mag).find((k) => k >= raw) || 10 * mag;
    return [Math.floor(lo / st) * st, Math.ceil(hi / st) * st];
  }

  // ---------------------------------------------------------------- the simple spec, expanded into Vega-Lite
  /** {vl} for a Vega-Lite spec, or {timeline} for a timeline. `width` is the room the chart has. */
  function expandSimple(s0, t, width) {
    const s = { ...s0 };
    let kind = checkSimple(s);
    if (kind === 'timeline') return { timeline: s };
    if (kind === 'panels') return expandPanels(s, t, width);
    const raw = Array.isArray(s.data) ? s.data : s.data.values;
    const { rows, errFields, units } = cleanRows(raw);
    const L = t.L || CHART_LOOKS.presentation;
    const cols = [...new Set(rows.flatMap((r) => Object.keys(r)))].filter((c) => !c.endsWith('__err'));
    const kinds = Object.fromEntries(cols.map((c) => [c, kindOf(rows, c)]));
    const numeric = cols.filter((c) => kinds[c] === 'num' || kinds[c] === 'year');
    let x = asField(s.x), y = asField(s.y);
    const series = asField(s.series || s.color || s.group || s.groupBy);
    const value = asField(s.value || s.z || (kind === 'heatmap' ? s.color : null));
    if (kind === 'heatmap' && value && series && value.field === series.field) series.field = null;
    const used = new Set([x, y, series, value].filter(Boolean).map((f) => f.field));
    if (!x) { const c = cols.find((c) => !used.has(c) && kinds[c] !== 'num') || cols.find((c) => !used.has(c)); if (c) { x = { field: c }; used.add(c); } }
    if (!y && kind !== 'histogram') { const c = numeric.find((c) => !used.has(c)); if (c) { y = { field: c }; used.add(c); } }
    if (!x) throw new Error('the chart needs an "x" field (a column of the data)');
    if (kind !== 'histogram' && !y) throw new Error('the chart needs a numeric "y" field (a column of numbers in the data)');
    for (const f of [x, y, series, value]) if (f && f.field && !cols.includes(f.field)) throw new Error(`"${f.field}" is not a column of the data (the columns are ${cols.join(', ')})`);
    let xk = kinds[x.field];
    const yk = y ? kinds[y.field] : 'num';
    degenerateCheck(rows, y && y.field, kind === 'histogram' ? x.field : null, kind);
    if (kind === 'auto') {
      // a value per (x, y) cell, or the data a full x by y grid with another number: that is a heatmap
      const third = numeric.find((c) => c !== x.field && c !== (y && y.field));
      const grid = y && third && new Set(rows.map((r) => r[x.field])).size * new Set(rows.map((r) => r[y.field])).size === rows.length && rows.length >= 4;
      kind = value || grid ? 'heatmap' : xk === 'num' && yk === 'num' ? 'scatter' : xk === 'date' || xk === 'year' ? 'line' : series ? 'grouped' : 'bar';
    }
    if ((kind === 'bar' || kind === 'dot') && series) kind = 'grouped';
    // a column that names categories and was written with a unit ("300 V", "400 V") is drawn as written: read as
    // numbers its legend and axis said 300, 400 with no unit anywhere
    const asWritten = (f) => {
      const u = f && units[f.field];
      if (!u || (kinds[f.field] !== 'num' && kinds[f.field] !== 'year')) return null;
      for (const r of rows) if (typeof r[f.field] === 'number' && u.labels.has(r[f.field])) r[f.field] = u.labels.get(r[f.field]);
      kinds[f.field] = 'cat';
      return u.labels;
    };
    asWritten(series);
    const xWritten = ['bar', 'hbar', 'grouped', 'stacked', 'dot', 'box'].includes(kind) ? asWritten(x) : null;
    if (xWritten) xk = 'cat';
    // a column of numbers written with one unit, drawn as numbers: the unit goes into its title
    for (const f of [x, y, value]) {
      const u = f && units[f.field];
      if (u && u.unit && !f.unit && kinds[f.field] !== 'cat' && !new RegExp(`(^|[^A-Za-z])${u.unit.replace(/[/]/g, '\\/')}($|[^A-Za-z])`).test(String(f.title != null ? f.title : ''))) f.unit = u.unit;
    }
    // the uncertainty: a field named in "error", "<y>__err" from "4.1 ± 0.3", or a column named like one
    let err = typeof s.error === 'string' ? s.error : s.error && s.error.field;
    if (!err && y && errFields.has(y.field)) err = y.field + '__err';
    if (!err && y) err = cols.find((c) => c !== y.field && /^(err(or)?|sd|std|stdev|sem|se|uncertainty|ci|sigma|±)$/i.test(c.replace(/[ _-]?(err(or)?|sd|std)$/i, (m) => m) ) && kinds[c] === 'num') || null;
    const lo = asField(s.lo || s.low || s.lower), hi = asField(s.hi || s.high || s.upper);

    const T = { tooltipFields: [] };
    const xTitle = uniText(titleOf(x, human(x.field))), yTitle = y ? uniText(titleOf(y, human(y.field))) : 'Count';
    const fmtY = y && y.format ? y.format : undefined;
    const sortCats = s.sort === 'desc' || s.sort === 'descending' ? '-y' : s.sort === 'asc' || s.sort === 'ascending' ? 'y' : null;
    const cats = [...new Set(rows.map((r) => r[x.field]))];
    let data = rows, note = '';
    // too many categories to read: the largest ones, sorted, and a note saying so
    if ((kind === 'bar' || kind === 'hbar' || kind === 'dot') && cats.length > 24) {
      data = [...rows].sort((a, b) => (b[y.field] || 0) - (a[y.field] || 0)).slice(0, 20);
      note = `the 20 largest of ${cats.length}`;
    }
    const longLabels = cats.some((c) => String(c).length > 14);
    if (kind === 'bar' && (cats.length > 10 || (longLabels && cats.length > 3))) kind = 'hbar';  // long names read across
    const ord = { field: x.field, type: 'nominal', sort: sortCats || catOrder(data.map((r) => r[x.field])), title: xTitle, axis: { labelLimit: 200 } };
    const quant = (f, title) => ({ field: f.field, type: 'quantitative', title, ...(f.log ? { scale: { type: 'log' } } : {}),
      axis: { ...(isYear(Number((data[0] || {})[f.field])) && kinds[f.field] === 'year' ? { format: 'd' } : {}), ...(f.format ? { format: f.format } : f.log ? logAxis() : {}) } });
    const xEnc = () => (xk === 'date' ? { field: x.field, type: 'temporal', title: xTitle } : xk === 'num' || xk === 'year'
      ? { ...quant(x, xTitle), scale: { zero: false, ...(x.log ? { type: 'log' } : {}) }, ...(x.log ? {} : { axis: { ...quant(x, xTitle).axis, tickCount: Math.max(3, Math.round((width - 80) / (L.ticks === 'out' ? 70 : 95))) } }) } : { ...ord, type: 'ordinal' });
    const tip = (fields) => fields.filter(Boolean).map((f) => ({ field: f.field, type: f.type || 'nominal', title: f.title || human(f.field), ...(f.format ? { format: f.format } : {}) }));
    const yTip = y ? { field: y.field, type: 'quantitative', title: yTitle, format: fmtY || ',.4~g' } : null;
    const layers = [];
    let enc, legend = true, params = [], endRoom = 0;
    /* A continuous heatmap: a field of numbers on a grid of two numeric columns (a field map, a parameter sweep),
     * drawn as an image of cells that meet edge to edge on numeric axes, with a colour bar beside the plot, and
     * contour lines when asked. In the simple spec:
     *   "kind": "heatmap" with numeric "x" and "y" and a "value": continuous when the grid is larger than a table of
     *       cells is read as (more than 80 cells, or 12 along a side), or when asked: "continuous": true (false keeps
     *       the table of cells), or a kind that says so ("contour", "field", "surface", "imshow" ...) with three
     *       or more values a side;
     *   "contours": true | a count | a list of levels, "contourLabels": false to leave their numbers off;
     *   the colours: the sequential ramp, or the diverging one centred on zero when the values cross zero or
     *       "diverging": true ("center": c centres it elsewhere; "diverging": false keeps the sequential ramp);
     *       "scale": "log" (or "value": {"field", "log": true}) for a log colour scale; "value": {"domain": [lo, hi]}
     *       for a range of its own. "x" and "y" take "log": true like any axis.
     * The colour bar is a layer of the same view, on a y scale of its own: a rectangle filled with the ramp as one
     * gradient, right of the plot, and that scale's axis (ticks, numbers, the value's title and unit) beside it. */
    let field = null;
    const fieldMap = (v, vals) => {
      const rawKind = String(s.kind || s.chart || '').toLowerCase();
      const isN = (f) => kinds[f.field] === 'num' || kinds[f.field] === 'year';
      let want = [s.contours, s.contour, s.levels].find((q) => q !== undefined);
      if (want === 0 || want === null || want === 'none') want = false;
      const scaleWord = String(s.colorScale || s.colourScale || s.scale || v.scale || '').toLowerCase();
      const log = v.log === true || /^log/.test(scaleWord);
      const explicit = s.continuous === true || !!want;
      if (s.continuous === false || !isN(x) || !isN(y)) return null;
      const uniq = (f) => [...new Set(data.map((r) => r[f.field]).filter((q) => typeof q === 'number' && Number.isFinite(q)))].sort((a, b) => a - b);
      const xs = uniq(x), ys = uniq(y), nx = xs.length, ny = ys.length;
      if (nx < 2 || ny < 2) return null;
      const gridded = data.length >= 0.6 * nx * ny;
      if (!gridded) {
        if (explicit) throw new Error(`a continuous heatmap needs a grid: a "${v.field}" for each pair of "${x.field}" and "${y.field}" (${nx} by ${ny} values here, and ${data.length} rows)`);
        return null;
      }
      // a kind that names a field ("contour", "surface", "imshow" ...) asks for it too, from three values a side
      // (a small model's "contourf" of four cells stays a table of cells)
      const byKind = /contour|surface|field|imshow|pcolor|mesh|density|colou?r ?map|continuous/.test(rawKind) && nx >= 3 && ny >= 3;
      if (!explicit && !log && !byKind && !(kinds[x.field] === 'num' && kinds[y.field] === 'num' && (nx * ny > 80 || Math.max(nx, ny) > 12))) return null;
      if (want === undefined && byKind && /contour/.test(rawKind)) want = true;
      if (nx * ny > 40000) throw new Error('a continuous heatmap takes up to 40,000 cells (200 by 200): give a coarser grid');
      if ((x.log && xs[0] <= 0) || (y.log && ys[0] <= 0)) throw new Error('a log axis needs values above zero');
      const lo = Math.min(...vals), hi = Math.max(...vals);
      if (log && !(lo > 0)) throw new Error(`a log colour scale needs every "${v.field}" above zero (the smallest here is ${lo})`);
      const mid = [s.center, s.centre, s.midpoint].map(num).find((q) => q !== null);
      const isDiv = !log && s.diverging !== false && !/^(seq|lin)/.test(scaleWord) && (!!s.diverging || /^div/.test(scaleWord) || mid !== undefined || (lo < 0 && hi > 0));
      let dom = Array.isArray(v.domain) && v.domain.length === 2 && v.domain.every((q) => num(q) !== null) ? v.domain.map(num).sort((a, b) => a - b) : null;
      if (dom && (!(dom[1] > dom[0]) || (log && !(dom[0] > 0)))) dom = null;
      if (!dom) {
        const c0 = mid === undefined ? 0 : mid, m = Math.max(Math.abs(hi - c0), Math.abs(lo - c0)) || 1;
        dom = isDiv ? [c0 - m, c0 + m] : hi > lo ? [lo, hi] : log ? [lo / 2, hi * 2] : [lo - 1, hi + 1];
      }
      // the sequential ramp from its first step that shows on the background (a ramp chosen in Edit figure, or a
      // look's own greys, can start at white: the lowest part of the field was then the colour of the page)
      const shows = (c) => { const a = lum(c), b = lum(t.lookBg || t.card || '#FFFFFF'); return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) >= 1.3; };
      let ramp = isDiv ? t.div : t.seq;
      if (!isDiv) {
        const a = ramp.findIndex(shows), b = ramp.length - 1 - ramp.slice().reverse().findIndex(shows);
        if (a >= 0 && b - a >= 2 && (a > 0 || b < ramp.length - 1)) ramp = ramp.slice(a, b + 1);
      }
      const tr = (q) => (log ? Math.log10(q) : q);
      const share = (q) => (tr(q) - tr(dom[0])) / (tr(dom[1]) - tr(dom[0]));
      // each cell reaches halfway to its neighbours (on a log axis, halfway in the logarithm)
      const edges = (u0, lg) => {
        const u = lg ? u0.map(Math.log10) : u0, n = u.length, e = [u[0] - (u[1] - u[0]) / 2];
        for (let i = 0; i < n - 1; i++) e.push((u[i] + u[i + 1]) / 2);
        e.push(u[n - 1] + (u[n - 1] - u[n - 2]) / 2);
        return lg ? e.map((q) => 10 ** q) : e;
      };
      const ex = edges(xs, x.log), ey = edges(ys, y.log);
      const ix = new Map(xs.map((q, i) => [q, i])), iy = new Map(ys.map((q, j) => [q, j]));
      const z = ys.map(() => new Array(nx).fill(NaN)), cells = [];
      for (const r of data) {
        const i = ix.get(r[x.field]), j = iy.get(r[y.field]), q = r[v.field];
        if (i === undefined || j === undefined || typeof q !== 'number' || !Number.isFinite(q) || (log && q <= 0)) continue;
        z[j][i] = q;
        cells.push({ ...r, _x0: ex[i], _x1: ex[i + 1], _y0: ey[j], _y1: ey[j + 1] });
      }
      const H = chartHeight(kind, width, L);
      const pos = (f, fld, e, title, n) => ({ field: fld, type: 'quantitative', title,
        scale: { domain: [e[0], e[e.length - 1]], nice: false, zero: false, ...(f.log ? { type: 'log' } : {}) },
        axis: { grid: false, ...(f.log ? {} : { tickCount: n }), ...(kinds[f.field] === 'year' ? { format: 'd' } : {}), ...(f.format ? { format: f.format } : f.log ? logAxis() : {}) } });
      enc = { x: pos(x, '_x0', ex, xTitle, Math.max(3, Math.round((width - 150) / (L.ticks === 'out' ? 70 : 95)))), x2: { field: '_x1' },
        y: pos(y, '_y0', ey, yTitle, Math.max(3, Math.round(H / 55))), y2: { field: '_y1' } };
      const vt = uniText(titleOf(v, human(v.field)));
      const nf = numFmt(vals), fmtV = v.format || nf.format;
      const colour = { field: v.field, type: 'quantitative', scale: { type: log ? 'log' : 'linear', domain: dom, range: ramp, clamp: true, nice: false }, legend: null };
      // (each cell outlined in its own colour: cells that only touch showed hairlines of the background between them)
      layers.push({ name: 'rb_field', data: { values: cells }, mark: { type: 'rect', clip: true, strokeWidth: 0.7 },
        encoding: { ...enc, fill: colour, stroke: colour,
          tooltip: tip([{ ...x, type: 'quantitative', title: xTitle }, { ...y, type: 'quantitative', title: yTitle }, { field: v.field, type: 'quantitative', title: vt, format: fmtV }]) } });
      const sx = { field: '_ax', type: 'quantitative', scale: enc.x.scale }, sy = { field: '_ay', type: 'quantitative', scale: enc.y.scale };
      // ---- contour lines: dark on the light part of the ramp, white on the dark part, their numbers on the line
      let levels = [];
      if (want) {
        if (Array.isArray(want)) levels = want.map(num).filter((q) => q !== null && (!log || q > 0));
        else if (log) {
          const d0 = Math.floor(Math.log10(dom[0])), d1 = Math.ceil(Math.log10(dom[1]));
          for (let d = d0; d <= d1; d++) for (const m of d1 - d0 <= 3 ? [1, 2, 5] : [1]) levels.push(+(m * 10 ** d).toPrecision(12));
        } else levels = roundSteps(dom[0], dom[1], typeof want === 'number' && want > 0 ? Math.min(40, want) : 7);
        const eps = 1e-9 * Math.abs(tr(dom[1]) - tr(dom[0]));
        levels = [...new Set(levels)].filter((q) => tr(q) > tr(dom[0]) + eps && tr(q) < tr(dom[1]) - eps).sort((a, b) => a - b).slice(0, 40);
        const ax = x.log ? xs.map(Math.log10) : xs, ay = y.log ? ys.map(Math.log10) : ys, zz = log ? z.map((row) => row.map(Math.log10)) : z;
        const back = (p) => [x.log ? 10 ** p[0] : p[0], y.log ? 10 ** p[1] : p[1]];
        const segs = [], dashed = [], labels = [], placed = [];
        const lf = numFmt(levels);
        const plotW = Math.max(120, width - 150);
        const tr0 = (q, lg) => (lg ? Math.log10(q) : q);
        // (where a point of the grid is drawn, about: y runs up)
        const px = (p) => [(p[0] - tr0(ex[0], x.log)) / (tr0(ex[nx], x.log) - tr0(ex[0], x.log)) * plotW, (1 - (p[1] - tr0(ey[0], y.log)) / (tr0(ey[ny], y.log) - tr0(ey[0], y.log))) * H];
        TXT = { ...TXT0, font: t.font || FONT };
        for (const lv of levels) {
          const bg = rampAt(ramp, share(lv)), col = lum(bg) < 0.2 ? '#FFFFFF' : '#15181B';
          const lines = contourLines(ax, ay, zz, tr(lv));
          // (on a diverging field the lines below its centre are dashed: the sign reads without colour, in print too)
          const below = isDiv && share(lv) < 0.5 - 1e-9;
          for (const ln of lines) for (let i = 0; i + 1 < ln.length; i++) { const a = back(ln[i]), b = back(ln[i + 1]); (below ? dashed : segs).push({ _ax: a[0], _ay: a[1], _bx: b[0], _by: b[1], _col: col }); }
          if (s.contourLabels === false || s.labels === false || !lines.length) continue;
          // its number on its longest line, where it is clear of the plot's edge and of the numbers before it
          const txt = lf.show(lv), tw = measure(txt, Math.max(10 * L.text / 11, 9.2), 600) + 8, th = Math.max(12 * L.text / 11, 11) + 4;
          const ln = lines.reduce((a, b) => (b.length > a.length ? b : a));
          for (const f of [0.5, 0.3, 0.7, 0.15, 0.85]) {
            const p = ln[Math.min(ln.length - 1, Math.floor(ln.length * f))], q = px(p);
            if (q[0] < tw / 2 + 4 || q[0] > plotW - tw / 2 - 4 || q[1] < th / 2 + 2 || q[1] > H - th / 2 - 2) continue;
            if (placed.some((o) => Math.abs(o[0] - q[0]) < (o[2] + tw) / 2 + 4 && Math.abs(o[1] - q[1]) < th + 2)) continue;
            placed.push([q[0], q[1], tw]);
            const w = back(p);
            labels.push({ _ax: w[0], _ay: w[1], _t: txt, _col: col, _bg: bg });
            break;
          }
        }
        const paint = (f) => ({ field: f, type: 'nominal', scale: null, legend: null });
        const lineOf = (name, values, dash) => ({ name, data: { values }, mark: { type: 'rule', clip: true, strokeWidth: 1, strokeCap: dash ? 'butt' : 'round', tooltip: false, ...(dash ? { strokeDash: [3, 2.5] } : {}) },
          encoding: { x: sx, y: sy, x2: { field: '_bx' }, y2: { field: '_by' }, stroke: paint('_col') } });
        if (segs.length) layers.push(lineOf('rb_contours', segs, false));
        if (dashed.length) layers.push(lineOf('rb_contours_below', dashed, true));
        if (labels.length) {
          // (in type no smaller than the figure's smallest readable size, whatever the look's scale)
          const text = { type: 'text', clip: true, fontSize: +Math.max(10, 9.2 * 11 / L.text).toFixed(2), fontWeight: 600, baseline: 'middle', tooltip: false };
          // (each number on a patch of its line's own cell colour, so the line does not run through it)
          layers.push({ data: { values: labels }, mark: { ...text, strokeWidth: 3.5, strokeJoin: 'round' }, encoding: { x: sx, y: sy, text: { field: '_t' }, fill: paint('_bg'), stroke: paint('_bg') } });
          layers.push({ name: 'rb_contour_labels', data: { values: labels }, mark: text, encoding: { x: sx, y: sy, text: { field: '_t' }, fill: paint('_col') } });
        }
      }
      // ---- the colour bar
      const gap = L.ticks === 'out' ? 8 : 12, thick = L.ticks === 'out' ? 9 : 13;
      const edge = t.dark ? t.rule : L.ticks === 'out' ? '#000000' : t.ink3;
      const bar = { name: 'rb_colorbar', data: { values: [{ _lo: dom[0], _hi: dom[1] }] },
        mark: { type: 'rect', clip: false, x: { expr: `width + ${gap}` }, x2: { expr: `width + ${gap + thick}` }, tooltip: false, stroke: edge, strokeWidth: 0.6,
          color: { gradient: 'linear', x1: 0, y1: 1, x2: 0, y2: 0, stops: ramp.map((c, i) => ({ offset: +(i / (ramp.length - 1)).toFixed(4), color: c })) } },
        encoding: { y: { field: '_lo', type: 'quantitative', title: vt, scale: { type: log ? 'log' : 'linear', domain: dom, nice: false, zero: false },
          axis: { orient: 'right', offset: gap + thick, grid: false, domain: false, ticks: true, tickSize: 3.5, tickColor: edge, labelPadding: 3,
            ...(log ? logAxis() : { tickCount: Math.max(3, Math.round(H / 55)), ...(v.format ? { format: v.format } : {}) }) } }, y2: { field: '_hi' } } };
      // the cell a value of x and y falls in (an annotation's "x" and "y")
      const near = (u, q) => u.reduce((b, w, i) => (Math.abs(w - q) < Math.abs(u[b] - q) ? i : b), 0);
      const cellOf = (qx, qy) => { const i = near(xs, Number(num(qx) ?? qx)), j = near(ys, Number(num(qy) ?? qy)); return { _x0: ex[i], _x1: ex[i + 1], _y0: ey[j], _y1: ey[j + 1] }; };
      return { bar, cellOf, height: H, dom, levels, log, diverging: isDiv };
    };
    const nSeries = series ? new Set(data.map((r) => r[series.field])).size : 1;
    const seriesOrder = series ? catOrder(data.map((r) => r[series.field])) : null;
    // the series' colours: one categorical scale (its domain in the series' order) shared by every layer that colours
    // by series. The legend has a title when the series are bare numbers (300, 400: of what?) or the spec gave one
    const seriesTitle = series ? uniText(titleOf(series, human(series.field))) : '';
    const legendTitle = series && (series.title != null || series.unit || kinds[series.field] === 'num' || kinds[series.field] === 'year') ? seriesTitle : null;
    // a legend above the plot runs in rows that fit across it (nine names ran off the figure's edge)
    const legendCols = (() => {
      if (!series) return {};
      TXT = { ...TXT0, font: t.font || FONT };
      const each = Math.max(...seriesOrder.map((n) => measure(String(n), L.label, 400))) + 34;
      const all = seriesOrder.reduce((a, n) => a + measure(String(n), L.label, 400) + 34, legendTitle ? measure(legendTitle, L.axisTitle[0], 600) + 16 : 0);
      return all > width - 30 ? { columns: Math.max(1, Math.floor((width - 30) / each)) } : {};
    })();
    const colorEnc = series ? { field: series.field, type: 'nominal', title: seriesTitle, sort: seriesOrder, scale: { domain: seriesOrder }, legend: { orient: 'top', title: legendTitle, ...legendCols } } : undefined;
    const colorQuiet = series ? { ...colorEnc, legend: null } : undefined;  // the same colours, for a layer that adds no legend entry
    const pick = series && nSeries <= 10 ? { name: 'pick', select: { type: 'point', fields: [series.field] }, bind: 'legend' } : null;
    const fade = pick ? { opacity: { condition: { param: 'pick', value: 1, empty: true }, value: 0.18 } } : {};

    if (kind === 'bar' || kind === 'hbar' || kind === 'grouped' || kind === 'stacked' || kind === 'dot') {
      const horiz = kind === 'hbar' || (kind === 'dot');
      const catEnc = { ...ord, axis: { labelLimit: 220, ...(horiz ? {} : { labelAngle: longLabels ? -30 : 0 }) } };
      const valEnc = { ...quant(y, yTitle), ...(kind === 'stacked' ? { stack: 'zero' } : {}) };
      enc = horiz ? { y: catEnc, x: valEnc } : { x: catEnc, y: valEnc };
      if (series) { enc.color = colorEnc; if (kind !== 'stacked') enc[horiz ? 'yOffset' : 'xOffset'] = { field: series.field, sort: seriesOrder, scale: { paddingInner: 0.06 } }; }
      enc.tooltip = tip([{ ...x, type: 'nominal', title: xTitle }, series && { ...series, title: titleOf(series, human(series.field)) }, yTip && { ...yTip, field: y.field, type: 'quantitative' }, err && { field: err, type: 'quantitative', title: '±' }]);
      if (kind === 'dot') {
        // the stem from zero to each dot. Not on a log axis: there is no zero on it, and a stem drawn to log(0) left
        // the axis with no range at all, so every dot sat at the left edge with no ticks (the owner's figure of
        // 2026-12-15: four log panels, "stuff like this is just bad"). On a log axis the dots stand on gridlines.
        if (!y.log) layers.push({ mark: { type: 'rule', color: t.rule, strokeWidth: 1.5 }, encoding: { y: catEnc, x: { field: y.field, type: 'quantitative' }, x2: { datum: 0 } } });
        layers.push({ mark: { type: 'point', filled: true, size: 90, color: t.cat[0] }, encoding: { ...enc, ...fade }, ...(pick ? { params: [pick] } : {}) });
      } else {
        layers.push({ mark: { type: 'bar', ...(horiz ? { cornerRadiusEnd: 2 } : { cornerRadiusTopLeft: 2, cornerRadiusTopRight: 2 }), ...(series ? {} : { color: t.cat[0] }) },
          encoding: { ...enc, ...fade }, ...(pick ? { params: [pick] } : {}) });
      }
      // an error bar on a grouped bar stands on its own bar's middle: moved from the middle of the group by where the
      // bar sits in it (an offset channel on a rule put it on the bar's edge)
      const grouped = series && kind !== 'stacked', off = horiz ? 'yOffset' : 'xOffset', axis = horiz ? 'y' : 'x';
      const onBar = grouped ? { [off]: { expr: `scale('${off}', datum[${JSON.stringify(series.field)}]) + bandwidth('${off}') / 2 - bandwidth('${axis}') / 2` } } : {};
      if (err) {
        const eEnc = horiz ? { y: catEnc, x: { field: y.field, type: 'quantitative' }, xError: { field: err } }
          : { x: catEnc, y: { field: y.field, type: 'quantitative' }, yError: { field: err } };
        layers.push({ mark: { type: 'errorbar', ticks: { size: 7, ...onBar }, ...(grouped ? { rule: onBar } : {}), thickness: 1.4, color: t.dark ? '#C9CCC8' : '#30363B' }, encoding: eEnc });
      } else if (lo && hi) {
        const eEnc = horiz ? { y: catEnc, x: { field: lo.field, type: 'quantitative' }, x2: { field: hi.field } }
          : { x: catEnc, y: { field: lo.field, type: 'quantitative' }, y2: { field: hi.field } };
        layers.push({ mark: { type: 'errorbar', ticks: { size: 7, ...onBar }, ...(grouped ? { rule: onBar } : {}), thickness: 1.4, color: t.dark ? '#C9CCC8' : '#30363B' }, encoding: eEnc });
      }
      // the value on each bar, when there are few enough to read and nothing else is drawn there
      if (!series && !err && !(lo && hi) && data.length <= 14 && kind !== 'dot') {
        const fmt = fmtY || numFmt(data.map((r) => r[y.field])).format;
        layers.push({ name: 'rb_values', mark: { type: 'text', fontSize: 11, fontWeight: 600, color: t.ink2, ...(horiz ? { align: 'left', dx: 5 } : { baseline: 'bottom', dy: -4 }) },
          encoding: { ...(horiz ? { y: catEnc, x: { field: y.field, type: 'quantitative' } } : { x: catEnc, y: { field: y.field, type: 'quantitative' } }), text: { field: y.field, format: fmt } } });
      }
      legend = !!series;
    } else if (kind === 'line' || kind === 'area') {
      enc = { x: xEnc(), y: { ...quant(y, yTitle), scale: { zero: false, ...(y.log ? { type: 'log' } : {}) } } };
      if (series) enc.color = colorQuiet;
      const perSeries = series ? data.length / Math.max(1, nSeries) : data.length;
      enc.tooltip = tip([{ ...x, type: xk === 'date' ? 'temporal' : xk === 'cat' ? 'nominal' : 'quantitative', title: xTitle, ...(xk === 'year' ? { format: 'd' } : xk === 'date' ? { format: '%b %Y' } : {}) }, series && { ...series, title: titleOf(series, human(series.field)) }, yTip, err && { field: err, type: 'quantitative', title: '±' }]);
      // the uncertainty: a capped bar on each point where the points are few enough to stand apart (each one is a
      // measurement), a band along the line where they are dense (a bar on each was a comb)
      const sparse = perSeries <= Math.min(30, Math.max(4, Math.floor(width / 22)));
      if ((err || (lo && hi)) && sparse) {
        // (a little room at the axis's ends, so the caps of the first and last bar are whole inside the plot's clip)
        if (enc.x.type === 'quantitative' || enc.x.type === 'temporal') enc.x = { ...enc.x, scale: { ...(enc.x.scale || {}), padding: 5 } };
        layers.push({ mark: { type: 'errorbar', ticks: { size: 6 }, thickness: 1.4, ...(series ? {} : { color: t.cat[0] }) },
          encoding: { x: enc.x, ...(err ? { y: { field: y.field, type: 'quantitative' }, yError: { field: err } } : { y: { field: lo.field, type: 'quantitative' }, y2: { field: hi.field } }),
            ...(series ? { color: colorQuiet } : {}) } });
      } else if (err) {
        layers.push({ transform: [{ calculate: `datum[${JSON.stringify(y.field)}] - datum[${JSON.stringify(err)}]`, as: '_lo' }, { calculate: `datum[${JSON.stringify(y.field)}] + datum[${JSON.stringify(err)}]`, as: '_hi' }],
          mark: { type: 'area', opacity: t.dark ? 0.22 : 0.16, ...(series ? {} : { color: t.cat[0] }) }, encoding: { x: enc.x, y: { field: '_lo', type: 'quantitative' }, y2: { field: '_hi' }, ...(series ? { color: colorQuiet } : {}) } });
      } else if (lo && hi) {
        layers.push({ mark: { type: 'area', opacity: t.dark ? 0.22 : 0.16, ...(series ? {} : { color: t.cat[0] }) }, encoding: { x: enc.x, y: { field: lo.field, type: 'quantitative' }, y2: { field: hi.field }, ...(series ? { color: colorQuiet } : {}) } });
      }
      if (kind === 'area') layers.push({ mark: { type: 'area', opacity: t.dark ? 0.3 : 0.2, line: false, ...(series ? {} : { color: t.cat[0] }) }, encoding: { x: enc.x, y: { ...enc.y, scale: { zero: true } }, ...(series ? { color: enc.color } : {}) } });
      params = [{ name: 'zoom', select: { type: 'interval', encodings: ['x'] }, bind: 'scales' }];
      layers.push({ mark: { type: 'line', strokeWidth: 2.2, ...(s.smooth ? { interpolate: 'monotone' } : {}), point: perSeries <= 30 ? { filled: true, size: 34, stroke: t.card, strokeWidth: 1 } : false, ...(series ? {} : { color: t.cat[0] }) },
        encoding: enc, params });
      // series named at their ends instead of a legend (the eye doesn't travel)
      legend = false;
      const xAt0 = (v) => (xk === 'date' ? Date.parse(isoDate(String(v)) || String(v)) : Number(num(v) ?? v));
      // (more lines than can be named at their ends: a legend above the plot)
      const wantLegend = nSeries > 8 || !!(t.hints && t.hints.legend);  // (or the names at the ends ran into each other: the figure check)
      if (series && wantLegend) { legend = true; enc.color = { ...colorEnc }; }
      if (series && !wantLegend) {
        // room on the right for the names, or the longest was cut off at the figure's edge
        TXT = { ...TXT0, font: t.font || FONT };
        const fs = +(11.5 * L.text / 11).toFixed(2);
        endRoom = Math.ceil(Math.max(0, ...seriesOrder.map((n) => measure(String(n), fs, L.ticks === 'out' ? 400 : 600)))) + 9;
        // each name where its line ends, moved apart where two lines end close together (two spectra ending at the
        // same height drew "70 / 30 split" over "40 / 60 split"): where Vega will put each end, in pixels, then
        // nudged down (and back up at the bottom) to a line's height apart
        const H0 = chartHeight(kind, width, L);
        const ends = seriesOrder.map((n) => {
          const rs = data.filter((r) => r[series.field] === n && Number.isFinite(Number(r[y.field])));
          const last = rs.reduce((a, r) => (a === null || xAt0(r[x.field]) >= xAt0(a[x.field]) ? r : a), null);
          return last ? { n, v: Number(last[y.field]) } : null;
        }).filter(Boolean);
        const ys = data.map((r) => Number(r[y.field])).filter(Number.isFinite);
        const [lo0, hi0] = niceRange(Math.min(...ys), Math.max(...ys), Math.max(2, H0 / 40), y.log);
        const py = (v) => (y.log ? (1 - (Math.log10(v) - Math.log10(lo0)) / (Math.log10(hi0) - Math.log10(lo0) || 1)) : (1 - (v - lo0) / (hi0 - lo0 || 1))) * H0;
        const gap = fs * 1.25;
        const placed = ends.map((e) => ({ ...e, p: py(e.v) })).sort((a, b) => a.p - b.p);
        placed.forEach((e, i) => { e.q = i ? Math.max(e.p, placed[i - 1].q + gap) : e.p; });
        // (the lowest no further down than the plot's bottom edge, where the x axis's numbers are)
        for (let i = placed.length - 1; i >= 0; i--) { const lim = i === placed.length - 1 ? H0 - fs * 0.6 : placed[i + 1].q - gap; if (placed[i].q > lim) placed[i].q = lim; }
        if (placed.length && placed[0].q < -gap / 2) { legend = true; endRoom = 0; enc.color = { ...colorEnc }; } else {
          // each row knows its series by number: a filter by the series' name lost the label when the user renamed
          // the series in the figure editor (the rows are renamed, a transform is not)
          for (const r of data) r._rbs = seriesOrder.indexOf(r[series.field]);
          for (const e of placed) {
            layers.push({ name: `rb_end_${seriesOrder.indexOf(e.n)}`, transform: [{ filter: `datum._rbs === ${seriesOrder.indexOf(e.n)}` }, { window: [{ op: 'row_number', as: '_r' }], sort: [{ field: x.field, order: 'descending' }] }, { filter: 'datum._r == 1' }],
              // not clipped to the plot (a zoomable chart clips its layers): the names sit just past its right edge
              mark: { type: 'text', align: 'left', baseline: 'middle', dx: 7, dy: Math.round((e.q - e.p) * 10) / 10, fontSize: 11.5, fontWeight: 600, clip: false },
              encoding: { x: enc.x, y: { field: y.field, type: 'quantitative' }, color: colorQuiet, text: { field: series.field } } });
          }
        }
      }

    } else if (kind === 'scatter') {
      if (xk !== 'num' && xk !== 'year') throw new Error(`a scatter needs a numeric "x" ("${x.field}" isn't numbers)`);
      enc = { x: { ...quant(x, xTitle), scale: { zero: false, ...(x.log ? { type: 'log' } : {}) } }, y: { ...quant(y, yTitle), scale: { zero: false, ...(y.log ? { type: 'log' } : {}) } } };
      if (series) enc.color = colorEnc;
      // "size" sizes the points only when it names a column ("size": "single" is the paper column width)
      const size = (() => { const f = asField(s.pointSize || s.size); return f && cols.includes(f.field) ? f : null; })();
      if (size) enc.size = { field: size.field, type: 'quantitative', title: titleOf(size, human(size.field)), legend: { orient: 'right' } };
      const label = (() => { const f = asField(s.label || s.labels); return f && cols.includes(f.field) ? f : null; })();
      enc.tooltip = tip([label && { ...label }, series && { ...series }, { ...x, type: 'quantitative', title: xTitle }, yTip, size && { ...size, type: 'quantitative' }]);
      params = [{ name: 'zoom', select: 'interval', bind: 'scales' }, ...(pick ? [pick] : [])];
      if (err) layers.push({ mark: { type: 'errorbar', ticks: { size: 5 }, color: t.ink3 }, encoding: { x: enc.x, y: { field: y.field, type: 'quantitative' }, yError: { field: err } } });
      const fit = s.fit || s.trend || s.regression;
      if (fit) {
        let method = { linear: 'linear', line: 'linear', true: 'linear', quadratic: 'quad', quad: 'quad', poly: 'poly', exp: 'exp', exponential: 'exp', log: 'log', pow: 'pow', power: 'pow' }[String(fit === true ? 'linear' : fit).toLowerCase()] || 'linear';
        // a straight line on log axes is a power law (both log), a logarithm (log x) or an exponential (log y): a
        // line fitted to the plain numbers ran below zero, which a log axis can't show, and the plot collapsed
        if (method === 'linear') method = x.log && y.log ? 'pow' : x.log ? 'log' : y.log ? 'exp' : 'linear';
        layers.push({ transform: [{ regression: y.field, on: x.field, method, ...(series ? { groupby: [series.field] } : {}) }],
          mark: { type: 'line', strokeWidth: 2, strokeDash: [6, 4], ...(series ? {} : { color: t.cat[2] }) }, encoding: { x: { field: x.field, type: 'quantitative' }, y: { field: y.field, type: 'quantitative' }, ...(series ? { color: { field: series.field, type: 'nominal', sort: seriesOrder, scale: { domain: seriesOrder } } } : {}) } });  // (a legend: null here hid the points' legend)
        if (!series) {
          layers.push({ transform: [{ regression: y.field, on: x.field, method, params: true }, { calculate: `'fit: R² = ' + format(datum.rSquared, '.3f')`, as: '_t' }],
            _halo: true, mark: { type: 'text', align: 'right', baseline: 'top', x: 'width', y: 4, dx: -4, fontSize: 11, color: t.cat[2], fontWeight: 600 }, encoding: { text: { field: '_t' } } });
        }
      }
      layers.push({ mark: { type: 'point', filled: true, size: 64, opacity: 0.9, stroke: t.card, strokeWidth: 0.8, ...(series ? {} : { color: t.cat[0] }) }, encoding: { ...enc, ...fade }, params });
      if (label && data.length <= 20) layers.push({ mark: { type: 'text', align: 'left', dx: 7, dy: -6, fontSize: 10.5, color: t.ink2 }, encoding: { x: enc.x, y: enc.y, text: { field: label.field } } });
      legend = !!series;
    } else if (kind === 'heatmap') {
      const v = value || (() => { const c = numeric.find((c) => c !== x.field && c !== y.field) || (y && numeric.find((c) => c !== x.field)); if (!c) throw new Error('a heatmap needs a "value" field: the number in each cell'); return { field: c }; })();
      if (v.field === y.field) { const c = cols.find((c) => c !== x.field && c !== v.field); if (!c) throw new Error('a heatmap needs "x", "y" and "value" fields'); y = { field: c }; }
      const vals = data.map((r) => Number(r[v.field])).filter(Number.isFinite);
      const div = s.diverging || (Math.min(...vals) < 0 && Math.max(...vals) > 0);
      field = fieldMap(v, vals);
      if (!field) {
      const axisOf = (f) => ({ field: f.field, type: 'ordinal', title: titleOf(f, human(f.field)), sort: kinds[f.field] === 'cat' ? catOrder(data.map((r) => r[f.field])) : 'ascending', axis: { labelAngle: 0, ticks: false, domain: false } });
      enc = { x: axisOf(x), y: { ...axisOf(y), sort: kinds[y.field] === 'cat' ? null : 'descending' } };
      const vt = uniText(titleOf(v, human(v.field)));
      const nf = numFmt(vals), fmtV = v.format || nf.format;
      layers.push({ mark: { type: 'rect', cornerRadius: 3, stroke: t.card, strokeWidth: 2 }, encoding: { ...enc,
        color: { field: v.field, type: 'quantitative', title: vt, scale: div ? { range: t.div, domainMid: 0 } : { range: t.seq }, legend: { orient: 'right', gradientLength: 160, titleOrient: 'top' } },
        tooltip: tip([{ ...x, type: 'nominal', title: titleOf(x, human(x.field)) }, { ...y, type: 'nominal', title: titleOf(y, human(y.field)) }, { field: v.field, type: 'quantitative', title: vt, format: fmtV }]) } });
      const cells = new Set(data.map((r) => r[x.field])).size * new Set(data.map((r) => r[y.field])).size;
      // the numbers in the cells, when each fits across its own cell (at the width of a column of text ten columns'
      // numbers ran into each other): in smaller type if that fits, else left to the tooltip
      const k = L.text / 11, nx = new Set(data.map((r) => r[x.field])).size;
      TXT = { ...TXT0, font: t.font || FONT };
      const cellW = Math.max(8, (width - Math.max(60, measure(vt, L.axisTitle[0], 600)) - 150) / Math.max(1, nx)) - 10;  // (less the legend, the y axis and the gaps between cells)
      const shown = v.format ? vals.map((n) => String(n)) : vals.map(nf.show);
      const cellFs = [cells > 40 ? 10 : 11.5, 10, 9.2].find((fs) => fs * k >= 8.9 && Math.max(...shown.map((w) => measure(w, fs * k, 600))) <= cellW);
      if (cells <= 80 && cellFs) {
        // each number in black or white by its own cell's brightness (where the ramp turns dark), in either theme
        const lo = Math.min(...vals), hi = Math.max(...vals), F_ = `datum[${JSON.stringify(v.field)}]`;
        let test;
        if (div) {
          const m = Math.max(...vals.map(Math.abs)) || 1;
          test = `abs(${F_}) > ${(m * 0.62).toFixed(6)}`;  // the diverging ramp's ends are dark in both themes
        } else {
          const d0 = darkFrom(t.seq), cut = lo + d0.at * (hi - lo);
          test = d0.at > 1 ? 'false' : d0.darkBelow ? `${F_} < ${cut.toFixed(6)}` : `${F_} > ${cut.toFixed(6)}`;
        }
        layers.push({ name: 'rb_cells', mark: { type: 'text', fontSize: cellFs, fontWeight: 600 }, encoding: { ...enc, text: { field: v.field, format: fmtV },
          color: { condition: { test, value: '#FFFFFF' }, value: '#15181B' } } });
      }
      }
      legend = true;
    } else if (kind === 'histogram') {
      if (xk !== 'num' && xk !== 'year') throw new Error(`a histogram needs a numeric "x" ("${x.field}" isn't numbers)`);
      // labels at round values a few bins apart, not at every bin's edge (Vega labels each edge of a binned axis
      // whatever tick count it is given): the edges Vega's own binning makes, every 1st, 2nd, 5th, 10th ... of them
      const hx = data.map((r) => Number(r[x.field])).filter(Number.isFinite);
      const b = window.vega && window.vega.bin && hx.length ? window.vega.bin({ extent: [Math.min(...hx), Math.max(...hx)], maxbins: s.bins || 24 }) : null;
      let edges = null;
      if (b && b.step > 0 && (b.stop - b.start) / b.step <= 200) {
        const n = Math.round((b.stop - b.start) / b.step), want = Math.max(3, Math.min(10, Math.round((width - 60) / 55)));
        const every = [1, 2, 5, 10, 20, 50, 100].find((k) => n / k + 1 <= want) || 100;
        const big = b.step * every, first = Math.ceil(b.start / big - 1e-9) * big;
        edges = [];
        for (let v = first; v <= b.stop + b.step * 1e-6; v += big) edges.push(+v.toPrecision(12));
        if (edges.length < 2) edges = null;
      }
      enc = { x: { field: x.field, type: 'quantitative', bin: { maxbins: s.bins || 24 }, title: xTitle, ...(edges ? { axis: { values: edges } } : {}) }, y: { aggregate: 'count', type: 'quantitative', title: 'Count' } };
      if (series) { enc.color = colorEnc; enc.y.stack = null; }
      layers.push({ mark: { type: 'bar', ...(series ? { opacity: 0.6 } : { color: t.cat[0] }), cornerRadiusTopLeft: 1, cornerRadiusTopRight: 1, binSpacing: 1 }, encoding: { ...enc, tooltip: [{ field: x.field, bin: { maxbins: s.bins || 24 }, title: xTitle }, { aggregate: 'count', title: 'Count' }] } });  // (the same bins as the bars: the tooltip's own default bins split a bar's count in two, drawn over each other)
      legend = !!series;
    } else if (kind === 'box') {
      enc = { x: { ...ord }, y: { ...quant(y, yTitle), scale: { zero: false } } };
      layers.push({ mark: { type: 'boxplot', extent: 1.5, size: 28, median: { color: t.card, strokeWidth: 2 }, rule: { color: t.ink2 }, outliers: { size: 18, color: t.ink2 }, ticks: false },
        encoding: { ...enc, color: { field: (series || x).field, type: 'nominal', legend: series ? { orient: 'top', title: legendTitle, ...legendCols } : null, sort: series ? seriesOrder : ord.sort } } });
      legend = !!series;
    }

    // ---- annotations: reference lines and bands, highlighted points, all labelled
    const anns = [].concat(s.annotations || s.annotation || s.annotate || s.marks || []);
    // where a value sits across the x axis (0 left, 1 right): a label in the right part reads leftwards from its line
    const xNum = (v) => (xk === 'date' ? Date.parse(isoDate(String(v)) || String(v)) : Number(num(v) ?? v));
    const xVals = enc && enc.x && (enc.x.type === 'quantitative' || enc.x.type === 'temporal') ? data.map((r) => xNum(r[x.field])).filter(Number.isFinite) : [];
    const xMin = Math.min(...xVals), xMax = Math.max(...xVals);
    // categories (Before, After) sit across the axis in its own order: the last one is at the right edge
    const xCats = !xVals.length && enc && enc.x && x ? (Array.isArray(enc.x.sort) ? enc.x.sort.map(String) : [...new Set(data.map((r) => String(r[x.field])))]) : [];
    const frac = (v) => (xVals.length && xMax > xMin ? (xNum(v) - xMin) / (xMax - xMin)
      : xCats.length > 1 && xCats.indexOf(String(v)) >= 0 ? xCats.indexOf(String(v)) / (xCats.length - 1) : 0);
    const notes = [];  // annotations on a heatmap's cells: named in the subtitle, the cells outlined
    const plotW = Math.max(160, width - 80);
    const lines = (text, px) => {
      const max = Math.max(10, Math.floor(px / 6.6)), out = [];
      let cur = '';
      for (const w of String(text).split(/\s+/)) { const n = cur ? cur + ' ' + w : w; if (cur && n.length > max) { out.push(cur); cur = w; } else cur = n; }
      if (cur) out.push(cur);
      return out.length > 1 ? out : out[0] || '';
    };
    let labY = 5;  // labels of lines and spans at the top of the plot: each one below the last (by its own lines)
    const nextY = (txt) => { const y0 = labY; labY += (Array.isArray(txt) ? txt.length : 1) * 13 + 5; return y0; };
    const quantX = enc && enc.x && (enc.x.type === 'quantitative' || enc.x.type === 'temporal');
    const xAnn = (val) => { if (xk === 'date') return isoDate(String(val)) || val; const n = num(val); return xWritten ? (xWritten.get(n) ?? val) : n ?? val; };
    // a label beside a line or a point reads away from the nearer edge: decided where it is drawn, every time the
    // chart is drawn (dragging to zoom moved a line near the edge and its label ran off it: "IC50 ~ 3. (log-inte")
    const xAt = (f) => (xk === 'date' ? `scale('x', toDate(datum[${JSON.stringify(f)}]))` : `scale('x', datum[${JSON.stringify(f)}])`);
    const side = (f, gap) => ({ align: { expr: `${xAt(f)} > width * 0.55 ? 'right' : 'left'` }, dx: { expr: `${xAt(f)} > width * 0.55 ? ${-gap} : ${gap}` } });
    // where Vega will draw the data's points, in pixels of the plot (labels are placed off them): its axes run to
    // "nice" round ends (1.6 to 3.6 for data from 1.87 to 3.41), a tick every 40 px or so
    const ysAll = y ? data.map((r) => Number(r[y.field])).filter(Number.isFinite) : [];
    const geom = (() => {
      if (!quantX || !ysAll.length || xVals.length !== ysAll.length) return null;
      const plotH = chartHeight(kind, width, L);
      const zeroY = enc.y && enc.y.scale && enc.y.scale.zero;
      const y0 = Math.min(...ysAll, ...(zeroY ? [0] : [])), y1 = Math.max(...ysAll, ...(zeroY ? [0] : []));
      const nice = (lo, hi, n) => {
        if (!(hi > lo)) return [lo - 1, hi + 1];
        const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw)), st = [1, 2, 5, 10].map((k) => k * mag).find((k) => k >= raw) || 10 * mag;
        return [Math.floor(lo / st) * st, Math.ceil(hi / st) * st];
      };
      const [nx0, nx1] = xk === 'date' ? [xMin, xMax] : nice(xMin, xMax, Math.max(2, plotW / 40));
      const [ny0, ny1] = nice(y0, y1, Math.max(2, plotH / 40));
      const X = (v) => (xNum(v) - nx0) / (nx1 - nx0 || 1) * plotW, Y = (v) => (1 - (v - ny0) / (ny1 - ny0 || 1)) * plotH;
      const pts = data.map((r) => [X(r[x.field]), Y(Number(r[y.field]))]);
      // a line covers the space between its points too (a span's label at the top sat on a line running along it)
      if (kind === 'line' || kind === 'area') {
        const bySeries = new Map();
        for (const r of data) { const k = series ? r[series.field] : ''; if (!bySeries.has(k)) bySeries.set(k, []); bySeries.get(k).push([X(r[x.field]), Y(Number(r[y.field]))]); }
        for (const ps of bySeries.values()) {
          ps.sort((a, b) => a[0] - b[0]);
          for (let i = 1; i < ps.length; i++) {
            const [a, b] = [ps[i - 1], ps[i]], n = Math.floor(Math.hypot(b[0] - a[0], b[1] - a[1]) / 6);
            for (let k = 1; k < n; k++) pts.push([a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n]);
          }
        }
      }
      // the fit's "R² =" note in the top right corner is in the way too
      const fitBox = (s.fit || s.trend || s.regression) && !series ? [plotW - 4 - 100, 4, plotW - 4, 18] : null;
      // how many of the data's points (and the fit's note) a label at xa..xa+w, ya..ya+h covers
      const under = (xa, w, ya, h, skip) => taken.filter((b) => xa < b[2] && xa + w > b[0] && ya < b[3] && ya + h > b[1]).length * 4 + pts.filter(([qx, qy]) => qx > xa - 7 && qx < xa + w + 7 && qy > ya - 7 && qy < ya + h + 7 && !(skip && Math.hypot(qx - skip[0], qy - skip[1]) <= 3)).length
        + (fitBox && xa < fitBox[2] + 4 && xa + w > fitBox[0] - 4 && ya < fitBox[3] + 3 && ya + h > fitBox[1] - 3 ? 3 : 0);
      return { plotH, X, Y, under };
    })();
    const taken = [];  // the labels placed so far, in plot pixels: the next one keeps off them
    const take = (xa, ya, l) => { const b = textBox(l); taken.push([xa, ya, xa + b.w, ya + b.h]); };
    const textBox = (l) => { const arr = Array.isArray(l) ? l : [l], k = L.ann / 11; return { w: Math.max(...arr.map((q) => String(q).length)) * 6.6 * k, h: arr.length * 13 * k, n: arr.length }; };
    anns.forEach((a, i) => {
      if (!a || typeof a !== 'object') return;
      const lab = uniText(String(a.label || a.text || a.note || ''));
      const col = annColour(t);  // the look's (an AI's own colour for a note is not used)
      const horiz = kind === 'hbar' || kind === 'dot';
      const xv = a.x !== undefined ? a.x : a.at !== undefined && !Array.isArray(a.at) ? a.at : undefined;
      const range = Array.isArray(a.x) ? a.x : Array.isArray(a.at) ? a.at : a.from !== undefined && a.to !== undefined ? [a.from, a.to] : null;
      const xEncA = (f) => ({ field: f, type: enc.x.type === 'temporal' ? 'temporal' : enc.x.type === 'quantitative' ? 'quantitative' : enc.x.type });
      if (kind === 'heatmap' && a.x !== undefined && a.y !== undefined) {
        if (field) {
          layers.push({ data: { values: [field.cellOf(a.x, a.y)] }, mark: { type: 'rect', filled: false, clip: true, stroke: t.dark ? '#FFFFFF' : '#15181B', strokeWidth: 2, tooltip: false },
            encoding: { x: { field: '_x0', type: 'quantitative', scale: enc.x.scale }, x2: { field: '_x1' }, y: { field: '_y0', type: 'quantitative', scale: enc.y.scale }, y2: { field: '_y1' } } });
          if (lab) notes.push(lab);
          return;
        }
        const like = (v, f) => { const ex = data.find((r) => String(r[f]) === String(v) || Number(r[f]) === Number(v)); return ex ? ex[f] : v; };
        layers.push({ data: { values: [{ a: like(a.x, x.field), b: like(a.y, y.field) }] }, mark: { type: 'rect', filled: false, stroke: t.dark ? '#FFFFFF' : '#15181B', strokeWidth: 2.5, cornerRadius: 3 },
          encoding: { x: { ...enc.x, field: 'a' }, y: { ...enc.y, field: 'b' } } });  // the heatmap's own axes, sorted the same
        if (lab) notes.push(lab);
        return;
      }
      if (range && quantX) {
        layers.push({ data: { values: [{ a: xAnn(range[0]), b: xAnn(range[1]), l: lab }] }, mark: { type: 'rect', color: col, opacity: t.dark ? 0.14 : 0.09 }, encoding: { x: xEncA('a'), x2: { field: 'b' } } });
        // the span's label inside it, from whichever end has the room
        const right = frac(range[0]) > 0.5;
        const spanPx = Math.max(90, Math.abs(frac(range[1]) - frac(range[0])) * plotW - 10);
        const ll = lines(lab, spanPx);
        // at the top, below the labels before it, unless the data runs there: then the height that covers least
        let sy = null;
        if (lab && geom) {
          const { w, h } = textBox(ll), px = geom.X(right ? range[1] : range[0]), xa = right ? px - 5 - w : px + 5;
          const at = (yy) => geom.under(xa, w, yy, h) + yy / geom.plotH * 0.5;
          let bc = at(labY);
          if (bc >= 1) for (let yy = labY + 8; yy + h <= geom.plotH - 4; yy += 8) { const k = at(yy); if (k < bc - 0.2) { bc = k; sy = yy; } }
          take(xa, sy !== null ? sy : labY, ll);
        }
        if (lab) layers.push({ data: { values: [{ a: xAnn(right ? range[1] : range[0]), l: ll }] }, _halo: true, mark: { type: 'text', align: right ? 'right' : 'left', baseline: 'top', dx: right ? -5 : 5, y: sy !== null ? sy : nextY(ll), fontSize: 11, fontWeight: 600, color: col, lineHeight: 13 }, encoding: { x: xEncA('a'), text: { field: 'l' } } });
      } else if (xv !== undefined && a.y !== undefined) {  // a highlighted point, on a numeric or a category axis
        layers.push({ data: { values: [{ a: xAnn(xv), b: num(a.y) ?? a.y, l: lab }] }, mark: { type: 'point', shape: 'circle', size: 220, filled: false, strokeWidth: 2, color: col }, encoding: { x: xEncA('a'), y: { field: 'b', type: 'quantitative' } } });
        let right = frac(xv) > 0.55;
        // its label wraps to the room on its side of the plot (a long one on the last category ran off the edge:
        // "Site 3: smalle")
        const wrapFor = (r) => lines(lab, Math.min(plotW * 0.6, Math.max(80, (r ? frac(xv) : 1 - frac(xv)) * plotW - 16)));
        let ll = wrapFor(right);
        // a point near the top of the plot has its label below it, so it never climbs into the title
        const yv = Number(num(a.y) ?? a.y);
        let high = ysAll.length && Math.max(...ysAll) > Math.min(...ysAll) && (yv - Math.min(...ysAll)) / (Math.max(...ysAll) - Math.min(...ysAll)) > 0.75, extra = 0;
        // and on whichever side of it (above or below, left or right) covers the fewest of the data's own points:
        // above and to the right sat on the next points of a rising scatter ("30.2 µm, largest grain")
        if (lab && geom) {
          const { plotH } = geom, px = geom.X(xv), py = geom.Y(yv);
          // each side, at its usual distance or further out; a label wrapped into more lines, moved further out or
          // turned to the other side costs a little, a data point under it costs more
          const cost = (r, up, ex) => {
            const { w, h, n } = textBox(wrapFor(r));
            const xa = r ? px - 12 - w : px + 12, ya = up ? py - 12 - ex - h : py + 16 + ex;
            if (xa < -4 || xa + w > plotW + 4 || (up && ya < 0) || (!up && ya + h > plotH)) return 1e6;  // off the plot
            return geom.under(xa, w, ya, h, [px, py]) + 0.6 * (n - 1) + ex / 40 + (r !== right ? 0.1 : 0) + (up === !!high ? 0.05 : 0);
          };
          let best = null, bc = 1e6;
          for (const ex of [0, 14, 28]) for (const r of [right, !right]) for (const up of [!high, !!high]) {
            const k = cost(r, up, ex);
            if (k < bc - 1e-9) { bc = k; best = [r, up, ex]; }
          }
          if (best) {
            right = best[0]; high = !best[1]; extra = best[2]; ll = wrapFor(right);
            const { w, h } = textBox(ll);
            take(right ? px - 12 - w : px + 12, high ? py + 16 + extra : py - 12 - extra - h, ll);
          }
        }
        // on its usual side, that side is still decided where it is drawn (zoomed to the edge, it turns around)
        const hside = quantX && right === frac(xv) > 0.55 ? side('a', 12) : { align: right ? 'right' : 'left', dx: right ? -12 : 12 };
        if (lab) layers.push({ data: { values: [{ a: xAnn(xv), b: num(a.y) ?? a.y, l: ll }] }, _halo: true, mark: { type: 'text', ...hside, dy: high ? 16 + extra : -12 - extra, baseline: high ? 'top' : 'bottom', fontSize: 11, fontWeight: 600, color: col, lineHeight: 13, clip: true }, encoding: { x: xEncA('a'), y: { field: 'b', type: 'quantitative' }, text: { field: 'l' } } });
      } else if (xv !== undefined) {
        layers.push({ data: { values: [{ a: xAnn(xv), l: lab }] }, mark: { type: 'rule', color: col, strokeWidth: 1.6, strokeDash: [5, 4] }, encoding: { x: xEncA('a') } });
        const right = frac(xv) > 0.55;
        const roomPx = (right ? frac(xv) : 1 - frac(xv)) * plotW - 10;
        const ll = lines(lab, Math.max(80, Math.min(plotW * 0.45, roomPx)));
        // at the top of the plot, below the labels before it; when that covers the data's points (a line running
        // along the top), the height down the line that covers fewest
        let ty = null;
        if (lab && geom) {
          const { w, h } = textBox(ll), px = geom.X(xv), xa = right ? px - 5 - w : px + 5;
          const at = (yy) => geom.under(xa, w, yy, h) + yy / geom.plotH * 0.5;
          let bc = at(labY);
          if (bc >= 1) for (let yy = labY + 10; yy + h <= geom.plotH - 4; yy += 10) { const k = at(yy); if (k < bc - 0.2) { bc = k; ty = yy; } }
          take(xa, ty !== null ? ty : labY, ll);
        }
        if (lab) layers.push({ data: { values: [{ a: xAnn(xv), l: ll }] }, _halo: true, mark: { type: 'text', ...(quantX ? side('a', 5) : { align: right ? 'right' : 'left', dx: right ? -5 : 5 }), baseline: 'top', y: ty !== null ? ty : nextY(ll), fontSize: 11, fontWeight: 600, color: col, lineHeight: 13, clip: true }, encoding: { x: xEncA('a'), text: { field: 'l' } } });
      } else if (a.y !== undefined && horiz) {
        // a value on a horizontal bar chart: the value axis is x (it made a second, numeric y axis beside the
        // categories, drawn as a column of repeated names and "0 10 20")
        const v = num(a.y) ?? a.y;
        layers.push({ data: { values: [{ b: v }] }, mark: { type: 'rule', color: col, strokeWidth: 1.6, strokeDash: [5, 4] }, encoding: { x: { field: 'b', type: 'quantitative' } } });
        const vals = data.map((r) => Number(r[y.field])).filter(Number.isFinite), right = Number(v) > Math.max(...vals, 0) * 0.55;
        if (lab) layers.push({ data: { values: [{ b: v, l: lab }] }, _halo: true, mark: { type: 'text', align: right ? 'right' : 'left', baseline: 'bottom', dx: right ? -4 : 4, y: -2, fontSize: 11, fontWeight: 600, color: col, clip: false }, encoding: { x: { field: 'b', type: 'quantitative' }, text: { field: 'l' } } });
      } else if (a.y !== undefined) {
        const yv = num(a.y) ?? a.y;
        layers.push({ data: { values: [{ b: yv, l: lab }] }, mark: { type: 'rule', color: col, strokeWidth: 1.6, strokeDash: [5, 4] }, encoding: { y: { field: 'b', type: 'quantitative' } } });
        if (lab) layers.push({ data: { values: [{ b: yv, l: lab }] }, _halo: true, mark: { type: 'text', align: 'right', baseline: 'bottom', x: 'width', dx: -2, dy: -3, fontSize: 11, fontWeight: 600, color: col }, encoding: { y: { field: 'b', type: 'quantitative' }, text: { field: 'l' } } });
      }
    });

    // annotation labels get a halo in the background colour: legible where they cross a line, a band or a point
    for (let i = layers.length - 1; i >= 0; i--) {
      const l = layers[i];
      if (!l._halo) continue;
      delete l._halo;
      layers.splice(i, 0, { ...l, mark: { ...l.mark, stroke: t.card, strokeWidth: 4, strokeJoin: 'round', strokeOpacity: 0.92, color: t.card } });
    }
    const sub = [s.subtitle, note && `(${note})`, notes.length && `Outlined: ${notes.join('; ')}`].filter(Boolean).join(' ');
    const title = s.title ? { text: uniText(String(s.title)), ...(sub ? { subtitle: uniText(sub) } : {}) } : undefined;
    const nCats = kind === 'hbar' || kind === 'dot' ? new Set(data.map((r) => r[x.field])).size : 0;
    const vl = {
      $schema: 'https://vega.github.io/schema/vega-lite/v6.json',
      ...(title ? { title } : {}),
      data: { values: data },
      width: width,
      height: kind === 'hbar' || kind === 'dot' ? Math.max(120, nCats * (series ? 16 * nSeries + 8 : 26) * (L.ticks === 'out' ? 0.8 : 1)) : field ? field.height : kind === 'heatmap' ? Math.min(360, Math.max(160, new Set(data.map((r) => r[y.field])).size * 42)) : chartHeight(kind, width, L),
      layer: layers,
      ...(legend ? {} : { config: { legend: { disable: false } } }),
      autosize: { type: 'fit-x', contains: 'padding' },
      ...(endRoom ? { padding: { left: 4, right: Math.max(14, endRoom), top: 6, bottom: 4 } } : {}),
    };
    shareCategoryOrder(vl);
    shareTitles(vl);
    // a continuous heatmap's colour bar: beside the plot's own layers, on a y scale (and axis) of its own
    if (field) { vl.layer = [{ layer: layers }, field.bar]; vl.resolve = { scale: { y: 'independent' } }; }
    return { vl };
  }
  /** A figure of panels ({"panels": [...]}, see isPanels) as one Vega-Lite concat, `width` the whole figure's.
   *  - every plot is the same size, and Vega's grid puts the plots of a column under each other and those of a row
   *    side by side (the room for axes is per column and per row), so the plot areas line up;
   *  - a shared axis ("share") is one scale across the panels, drawn once: its labels and title stay on the left
   *    column (y) and the bottom row (x) only;
   *  - panels that colour by the same series have one colour scale and one legend, above the figure;
   *  - too narrow for the columns asked for, the panels take fewer columns (down to one).
   *  Panels have no zoom or legend clicks: one selection cannot drive scales several panels share. */
  const PANEL_MIN = 150, PANEL_GAP = 22;
  function expandPanels(s, t, width) {
    const L = t.L || CHART_LOOKS.presentation;
    const specs = panelSpecs(s), n = specs.length, asked0 = panelShare(s);
    // "share" names the spec's axes, and a dot or horizontal bar chart draws its "x" (the categories) down the side:
    // sharing "x" there is one set of category labels on the left, not one value axis for panels that each measure
    // something else (the owner's figure of 2026-12-15: four panels' value axes became one, titled by the last).
    const sideways = specs.every((p) => ['dot', 'hbar'].includes(KINDS[String((p && p.kind) || '').toLowerCase().trim()]));
    const share = sideways ? { x: asked0.y, y: asked0.x } : asked0;
    const asked = Math.round(Number(s.columns || s.cols)) || (n <= 3 ? n : n === 4 ? 2 : 3);
    let cols = Math.max(1, Math.min(n, asked));
    // the room that is not plot: a column's own axis (labels and a title) takes about 58 px, one that shows no
    // labels 8; the drawing is measured after it is drawn and brought to the width (vegaView)
    const perFor = (c) => Math.floor((width - 58 - (c - 1) * (share.y ? 8 : 58) - (c - 1) * PANEL_GAP - 6) / c);
    // (decided once for a drawing: drawn again a little narrower or wider to fit, it keeps its columns)
    if (t.hints && t.hints._cols > 0) cols = Math.min(n, t.hints._cols);
    else while (cols > 1 && perFor(cols) < PANEL_MIN) cols--;
    const per = Math.max(110, perFor(cols)), rows = Math.ceil(n / cols);
    const tt = { ...t, hints: { ...(t.hints || {}), legend: true } };  // series are named in the one legend, not at each panel's lines
    const views = specs.map((p) => {
      const v = expandSimple(p, tt, per).vl;
      for (const k of ['$schema', 'autosize', 'padding', 'config']) delete v[k];
      return v;
    });
    const layersOf = (v) => { const out = []; const walk = (x) => { if (!x || typeof x !== 'object') return; if (Array.isArray(x.layer)) x.layer.forEach(walk); else out.push(x); }; walk(v); return out; };
    const height = Math.max(...views.map((v) => (typeof v.height === 'number' ? v.height : 0)), 120);
    views.forEach((v) => {
      v.width = per; v.height = height;
      for (const l of layersOf(v)) {
        delete l.params;
        const o = l.encoding && l.encoding.opacity;
        if (o && typeof o === 'object' && o.condition && o.condition.param) delete l.encoding.opacity;
      }
    });
    // -- one legend: the panels' series on one scale, in the order they first appear, the legend kept by one panel
    const SER = ['color', 'fill', 'stroke', 'shape', 'strokeDash'];
    const seriesEnc = (v) => { for (const l of layersOf(v)) { const c = l.encoding && l.encoding.color; if (c && typeof c === 'object' && c.field && c.type === 'nominal' && c.scale && Array.isArray(c.scale.domain)) return c; } return null; };
    const withSeries = views.map((v) => seriesEnc(v)).map((c, i) => (c ? { i, field: c.field, domain: c.scale.domain.map(String) } : null)).filter(Boolean);
    const resolve = { scale: {}, axis: {}, legend: {} };
    if (withSeries.length > 1) {
      const first = withSeries[0];
      const same = withSeries.every((w) => w.field === first.field || w.domain.some((d) => first.domain.includes(d)));
      if (same) {
        const union = [];
        for (const w of withSeries) for (const d of seriesEnc(views[w.i]).scale.domain) if (!union.some((u) => String(u) === String(d))) union.push(d);
        // the legend's rows are worked out for the whole figure's width
        TXT = { ...TXT0, font: t.font || FONT };
        const each = Math.max(...union.map((u) => measure(String(u), L.label, 400))) + 34;
        const all = union.reduce((a, u) => a + measure(String(u), L.label, 400) + 34, 0);
        const legend0 = seriesEnc(views[first.i]).legend || {};
        const legend = { orient: 'top', title: legend0.title != null ? legend0.title : null, ...(all > width - 30 ? { columns: Math.max(1, Math.floor((width - 30) / each)) } : {}) };
        const title = seriesEnc(views[first.i]).title;
        withSeries.forEach((w) => {
          for (const l of layersOf(views[w.i])) for (const ch of SER) {
            const c = l.encoding && l.encoding[ch];
            if (!c || typeof c !== 'object' || c.field !== w.field || c.type !== 'nominal') continue;
            c.scale = { ...(c.scale || {}), domain: union.slice() };
            c.sort = union.slice();
            if (title !== undefined) c.title = title;
            if (c.legend !== null) c.legend = { ...legend };  // (the same on every panel: Vega-Lite makes them one)
          }
        });
        for (const ch of SER) { resolve.scale[ch] = 'shared'; resolve.legend[ch] = 'shared'; }
      } else for (const ch of SER) { resolve.scale[ch] = 'independent'; resolve.legend[ch] = 'independent'; }
    }
    // -- shared axes: one scale, its labels and title on the left column (y) and the bottom row (x)
    const posOf = (v, ch) => { for (const l of layersOf(v)) { const e = l.encoding && l.encoding[ch]; if (e && typeof e === 'object' && e.field && e.type) return e; } return null; };
    const scaleKind = (e) => (e ? `${e.type === 'ordinal' ? 'nominal' : e.type}/${(e.scale && e.scale.type) || ''}/${e.bin ? 'bin' : ''}` : '');
    const shared = { x: false, y: false };
    for (const ch of ['x', 'y']) {
      if (!share[ch] || n < 2) { resolve.scale[ch] = 'independent'; continue; }
      const kinds = new Set(views.map((v) => scaleKind(posOf(v, ch))));
      if (kinds.size !== 1 || kinds.has('')) { resolve.scale[ch] = 'independent'; continue; }  // a category axis and a number axis cannot be one
      resolve.scale[ch] = 'shared'; resolve.axis[ch] = 'independent'; shared[ch] = true;
      views.forEach((v, i) => {
        const col = i % cols;
        // the last panel of a column carries the x axis (a short last row leaves the one above it at the bottom)
        const edge = ch === 'y' ? col === 0 : i + cols >= n;
        if (edge) return;
        for (const l of layersOf(v)) {
          const e = l.encoding && l.encoding[ch];
          if (!e || typeof e !== 'object' || Array.isArray(e) || e.axis === null || l.name === 'rb_colorbar') continue;
          if (!(e.field || e.aggregate || e.datum !== undefined)) continue;
          e.title = null;
          // (a y axis keeps its labels' height, unseen and a pixel wide: a panel's title stands above its axis, and
          // without them the titles of a row stood at different heights)
          e.axis = { ...(e.axis || {}), title: null, ...(ch === 'y' ? { labelOpacity: 0, labelLimit: 1, labelPadding: 0 } : { labels: false }) };
        }
      });
    }
    const sub = s.subtitle ? uniText(String(s.subtitle)) : '';
    const title = s.title ? { text: uniText(String(s.title)), ...(sub ? { subtitle: sub } : {}), anchor: 'start' } : undefined;
    views.forEach((v) => wrapTitle(v, per - 18, L, t.font));
    const vl = {
      $schema: 'https://vega.github.io/schema/vega-lite/v6.json',
      ...(title ? { title } : {}),
      concat: views,
      columns: cols,
      spacing: { column: PANEL_GAP, row: shared.x ? 14 : PANEL_GAP },  // (a column's gap keeps the end labels of two x axes apart)
      align: 'all',
      bounds: 'full',
      resolve,
    };
    return { vl, panels: { n, cols, rows, per, shared } };
  }
  /** Layers drawn on one axis share its title: a layer without one (the error bars, the value labels) made Vega-Lite
   *  join the titles ("Ion current density (mA/cm²), j"). */
  function shareTitles(spec) {
    if (!Array.isArray(spec.layer)) return;
    for (const ch of ['x', 'y']) {
      const encs = spec.layer.map((l) => l && l.encoding && l.encoding[ch]).filter((e) => e && typeof e === 'object' && e.field);
      const given = encs.find((e) => e.title !== undefined);
      if (given) for (const e of encs) if (e.title === undefined) e.title = given.title;
    }
  }
  /** Layers drawn on one axis share its order: a layer without one of its own (an annotation, a label) takes the
   *  order its siblings give the axis. Left out, Vega-Lite merged the orders and fell back to alphabetical: the
   *  annotation layer of a before/after chart put "After" first again. */
  function shareCategoryOrder(spec) {
    const walk = (s) => {
      if (!s || typeof s !== 'object') return;
      for (const k of ['layer', 'hconcat', 'vconcat', 'concat']) if (Array.isArray(s[k])) s[k].forEach(walk);
      if (s.spec) walk(s.spec);
      if (!Array.isArray(s.layer)) return;
      for (const ch of ['x', 'y', 'color', 'xOffset', 'yOffset']) {
        const encs = s.layer.map((l) => l && l.encoding && l.encoding[ch]).filter((e) => e && typeof e === 'object' && (e.type === 'nominal' || e.type === 'ordinal'));
        const given = encs.find((e) => Array.isArray(e.sort));
        if (!given) continue;
        // layers that encode the axis from different fields (the data's "phase", an annotation's own field) have
        // their domains merged, and Vega-Lite then drops a custom order: the domain itself is stated on every layer
        const fields = new Set(encs.map((e) => e.field));
        const order = given.sort.slice();
        for (const e of encs) {
          if (e.sort === undefined) e.sort = order.slice();
          if (fields.size > 1 && !(e.scale && e.scale.domain)) e.scale = { ...(e.scale || {}), domain: order.slice() };
        }
      }
    };
    walk(spec);
  }

  // ---------------------------------------------------------------- full Vega-Lite specs: checked and fixed
  const MARKS = new Set(['bar', 'line', 'point', 'circle', 'square', 'area', 'rule', 'tick', 'text', 'rect', 'boxplot',
    'errorbar', 'errorband', 'arc', 'trail', 'geoshape', 'image']);
  const MARK_FIX = { scatter: 'point', column: 'bar', columns: 'bar', lines: 'line', heatmap: 'rect', dots: 'point', dot: 'point', pie: 'arc', box: 'boxplot' };
  const viewsOf = (spec) => {
    const views = [];
    const walk = (s) => {
      if (!s || typeof s !== 'object') return;
      for (const k of ['layer', 'hconcat', 'vconcat', 'concat']) if (Array.isArray(s[k])) s[k].forEach(walk);
      if (s.spec) walk(s.spec);
      if (s.mark !== undefined) views.push(s);
    };
    walk(spec);
    return views;
  };
  /** Each mark's rows: its own data, else the nearest view's above it (a panel of an hconcat, a layer group, the
   *  top), the way Vega-Lite itself inherits data. Map of view -> rows (or null). */
  const rowsByView = (spec) => {
    const out = new Map();
    const vals = (x) => (x && x.data && Array.isArray(x.data.values) ? x.data.values : null);
    const walk = (x, up) => {
      if (!x || typeof x !== 'object') return;
      const here = vals(x) || up;
      for (const k of ['layer', 'hconcat', 'vconcat', 'concat']) if (Array.isArray(x[k])) x[k].forEach((c) => walk(c, here));
      if (x.spec) walk(x.spec, here);
      if (x.mark !== undefined) out.set(x, here);
    };
    walk(spec, null);
    return out;
  };
  /** The mistakes models make in Vega-Lite, fixed before it's checked: data given as a bare list, a mark name
   *  from another library ("scatter", "column", "heatmap"), numbers written as text, a field's type missing. */
  function fixVegaLite(spec) {
    const s = spec;
    if (Array.isArray(s.data)) s.data = { values: s.data };
    if (!s.data && Array.isArray(s.values)) { s.data = { values: s.values }; delete s.values; }
    const fixList = (x) => { if (!x || typeof x !== 'object') return; if (Array.isArray(x.data)) x.data = { values: x.data };
      for (const k of ['layer', 'hconcat', 'vconcat', 'concat']) if (Array.isArray(x[k])) x[k].forEach(fixList); if (x.spec) fixList(x.spec); };
    fixList(s);  // a bare list as data, on any view
    const near = rowsByView(s);
    for (const v of viewsOf(s)) {
      const m = typeof v.mark === 'string' ? v.mark : v.mark && v.mark.type;
      if (MARK_FIX[m]) { if (typeof v.mark === 'string') v.mark = MARK_FIX[m]; else v.mark.type = MARK_FIX[m]; }
      if (m === 'histogram') { v.mark = 'bar'; const e = v.encoding || {}; if (e.x && !e.x.bin) e.x.bin = true; if (!e.y) e.y = { aggregate: 'count', type: 'quantitative' }; }
      const rows = near.get(v);
      if (rows && v.encoding) {
        for (const ch of ['x', 'y', 'x2', 'y2', 'color', 'size', 'theta']) {
          const e = v.encoding[ch];
          if (!e || typeof e !== 'object' || !e.field) continue;
          const vals = rows.map((r) => r && r[e.field]).filter((x) => x !== undefined && x !== null && x !== '');
          const allNum = vals.length && vals.every((x) => numOrCalc(x) !== null);
          if (allNum && (e.type === 'quantitative' || !e.type) && vals.some((x) => typeof x === 'string')) {
            for (const r of rows) if (r && typeof r[e.field] === 'string' && numOrCalc(r[e.field]) !== null) r[e.field] = numOrCalc(r[e.field]);
          }
          if (!e.type && !e.aggregate && !e.bin && !e.timeUnit) e.type = allNum ? 'quantitative' : vals.every((x) => isoDate(String(x))) ? 'temporal' : 'nominal';
        }
      }
    }
    return s;
  }
  function checkChart(spec) {
    if (!spec || typeof spec !== 'object' || Array.isArray(spec)) throw new Error('a chart must be one JSON object (a simple chart spec or a Vega-Lite spec)');
    if (isSimple(spec)) { checkSimple(spec); return; }
    fixVegaLite(spec);
    const views = viewsOf(spec);
    if (!views.length) throw new Error('the chart has no "mark" (bar, line, point, area, boxplot, errorbar, …); or write a simple spec with "kind" and "data"');
    for (const s of views) {
      const m = typeof s.mark === 'string' ? s.mark : s.mark && s.mark.type;
      if (!MARKS.has(m)) throw new Error(`"${m}" is not a mark Vega-Lite knows (use bar, line, point, area, boxplot, errorbar, rect, …)`);
    }
    // every mark must reach data: its own, or that of any view it sits in (a panel of an hconcat, a layer, a facet's
    // spec). Multi-panel figures keep their data on each panel, with the marks in layers inside it: looking only at
    // the top and at the marks called such a valid figure "no data".
    const urls = [];
    const findUrls = (o) => { if (o && typeof o === 'object') { if (typeof o.url === 'string') urls.push(o.url); Object.values(o).forEach(findUrls); } };
    const starved = [];
    const walk = (s, inherited) => {
      if (!s || typeof s !== 'object') return;
      if (s.data) findUrls(s.data);
      const has = inherited || !!(s.data && (s.data.values || s.data.name || s.data.sequence || s.data.sphere || s.data.graticule));
      let kids = 0;
      for (const k of ['layer', 'hconcat', 'vconcat', 'concat']) if (Array.isArray(s[k])) s[k].forEach((c) => { kids++; walk(c, has); });
      if (s.spec) { kids++; walk(s.spec, has); }
      if (!kids && s.mark !== undefined && !has) starved.push(s);
    };
    walk(spec, false);
    if (urls.length) throw new Error('the chart loads its data from a URL: put the numbers inline in "data": {"values": [...]}');
    if (starved.length) throw new Error('the chart has no data: add "data": {"values": [{...}, ...]}');
    degenerateVL(spec);
  }

  /** The colours series are drawn in: the palette, then a lighter (in the dark theme, deeper) tint of each, so a
   *  ninth series is not drawn in the first one's colour again. */
  const catRange = (t) => [...t.cat, ...t.cat.map((c) => mix(c, t.dark ? '#000000' : '#FFFFFF', 0.55))];
  function chartConfig(t) {
    return {
      background: null, padding: { left: 4, right: 14, top: 6, bottom: 4 },
      font: t.font,
      view: { stroke: null },
      title: { color: t.ink, fontSize: 15, fontWeight: 650, anchor: 'start', offset: 12, subtitleColor: t.ink2, subtitleFontSize: 12,
        subtitleFontWeight: 400, subtitlePadding: 4, frame: 'bounds' },  // from the figure's left edge (wrapped to its width)
      axis: { domainColor: t.rule, tickColor: t.rule, gridColor: t.grid, labelColor: t.ink2, titleColor: t.ink2, labelFontSize: 11,
        titleFontSize: 11.5, titleFontWeight: 600, titlePadding: 9, labelPadding: 5, tickSize: 4, domainWidth: 1, gridWidth: 1,
        labelOverlap: 'greedy', labelSeparation: 6, labelFlush: false },
      axisY: { domain: false, ticks: false, gridDash: [], labelPadding: 7 },
      axisX: { grid: false },
      axisBand: { grid: false, ticks: false },
      axisXDiscrete: { labelAngle: 0 },  // categories read across (a spec can still set its own angle)
      legend: { labelColor: t.ink2, titleColor: t.ink, labelFontSize: 11, titleFontSize: 11.5, titleFontWeight: 600, symbolType: 'circle',
        symbolSize: 80, symbolStrokeWidth: 0, rowPadding: 6, columnPadding: 14, labelLimit: 220 },
      header: { labelColor: t.ink2, titleColor: t.ink, labelFontSize: 12, labelFontWeight: 600 },
      range: { category: catRange(t), ramp: t.seq, heatmap: t.seq, diverging: t.div, ordinal: t.seq },
      mark: { color: t.cat[0] },
      bar: { color: t.cat[0], continuousBandSize: 16, discreteBandSize: { band: 0.68 } },
      line: { strokeWidth: 2.2, strokeCap: 'round', strokeJoin: 'round' },
      point: { filled: true, size: 52 },
      area: { opacity: 0.85 },
      rule: { color: t.ink2 },
      text: { color: t.ink, fontSize: 11 },
      errorbar: { color: t.dark ? '#C9CCC8' : '#30363B', thickness: 1.4 },
      errorband: { band: { opacity: 0.18 } },
      boxplot: { size: 26 },
      scale: { bandPaddingInner: 0.28, bandPaddingOuter: 0.18, bandWithNestedOffsetPaddingInner: 0.18 },
    };
  }
  const MAX_H = 640, MAX_W = 1200;
  /** A chart that stays a chart whatever the spec says: every mark is clipped to its plot (a bar chart with an
   *  axis that doesn't start at zero, e.g. years 2005-2013, drew its bars far below the axis and made the
   *  figure 39,000 px tall), the size is capped, year-like numbers read 2013, not 2,013, and every mark gets a
   *  tooltip unless the spec says otherwise. */
  function tame(s) {
    const views = viewsOf(s);
    const near = rowsByView(s);
    const rowsOf = (v) => near.get(v) || [];
    for (const v of views) {
      if (typeof v.mark === 'string') v.mark = { type: v.mark };
      // clipped to its plot where marks could spill out of it: an axis range the spec set itself (years 2005-2013 put
      // bars far below the axis). Only there: clipping every mark hid grouped bars (xOffset) inside layers.
      const ranged = (x) => x && typeof x === 'object' && x.scale && (Array.isArray(x.scale.domain) || x.scale.domainMin !== undefined || x.scale.domainMax !== undefined);
      if (v.mark && typeof v.mark === 'object' && v.mark.clip === undefined && Object.values(v.encoding || {}).some(ranged)) v.mark.clip = true;
      if (v.mark && v.mark.tooltip === undefined && !(v.encoding && v.encoding.tooltip) && !['text', 'rule'].includes(v.mark.type)) v.mark.tooltip = { content: 'encoding' };
      const rows = rowsOf(v);
      // a bar ranged on one axis (a histogram's bins, x to x2) is a column standing on zero on the other: without its
      // own baseline Vega-Lite drew it as a box of fixed height centred on the count (floating bars, an axis to -2)
      const enc = v.encoding || {};
      const isQ = (e) => e && typeof e === 'object' && (e.type === 'quantitative' || (!e.type && (e.field || e.aggregate)));
      if (v.mark && ['bar', 'rect'].includes(v.mark.type)) {
        for (const [a, b] of [['x', 'y'], ['y', 'x']]) {
          if (enc[a] && enc[a + '2'] && isQ(enc[b]) && !enc[b + '2']) {
            enc[b + '2'] = { datum: 0 };
            if (!enc[b].scale || enc[b].scale.zero === undefined) enc[b].scale = { ...(enc[b].scale || {}), zero: true };
          }
        }
        // any bar's value axis starts at zero (a layer drawn on top, a fit line, can't drag it below)
        const along = enc.x && enc.x.type !== 'quantitative' ? 'y' : enc.y && enc.y.type !== 'quantitative' ? 'x' : null;
        if (along && isQ(enc[along])) {
          const sc = enc[along].scale || {};
          if (sc.zero === undefined && !Array.isArray(sc.domain) && sc.type !== 'log') enc[along].scale = { ...sc, zero: true };
        }
      }
      // categories in the data's order (or a known sequence's), never alphabetical unless the spec asks: a channel
      // with no sort of its own gets the order explicitly
      for (const ch of ['x', 'y', 'color', 'xOffset', 'yOffset', 'column', 'row', 'facet', 'shape', 'strokeDash', 'detail']) {
        const e = v.encoding && v.encoding[ch];
        if (!e || typeof e !== 'object' || !e.field || e.sort !== undefined || e.aggregate || e.bin || e.timeUnit) continue;
        if (e.type && e.type !== 'nominal' && e.type !== 'ordinal') continue;
        const vals = rows.map((r) => r && r[e.field]);
        if (!e.type && vals.some((x) => x !== undefined && x !== null && x !== '' && typeof x !== 'string')) continue;
        const order = catOrder(vals);
        if (order.length >= 2) e.sort = order;
      }
      for (const ch of ['x', 'y', 'x2', 'y2', 'color', 'size']) {
        const e = v.encoding && v.encoding[ch];
        if (!e || typeof e !== 'object' || (e.type && e.type !== 'quantitative')) continue;
        const vals = e.field ? rows.map((r) => r && r[e.field]).filter((x) => x !== undefined && x !== null && x !== '') : [];
        // years by their values, or by the axis's own range ("domain": [2005, 2013] on any axis, a count axis too)
        const dom = e.scale && Array.isArray(e.scale.domain) ? e.scale.domain : null;
        const yearly = (xs) => xs.length && xs.every((x) => Number.isInteger(Number(x)) && Number(x) >= 1000 && Number(x) <= 2999);
        if (!yearly(vals) && !(dom && yearly(dom))) continue;
        if (ch === 'color' || ch === 'size') { if (e.legend !== null) e.legend = { format: 'd', ...(e.legend || {}) }; }
        else if (e.axis !== null) e.axis = { format: 'd', ...(e.axis || {}) };
      }
    }
    // a note written beside a line or a point ("align": "left") reads away from the nearer edge instead, decided
    // where it is drawn: a label left-aligned on a line at 60% of the width ran off a narrow chart's right edge
    // ("Cathode replaced (Mar 2"). Only in one plot (a side-by-side chart names its scales differently)
    if (!s.hconcat && !s.vconcat && !s.concat && !s.facet && !s.repeat) {
      for (const v of views) {
        const m = v.mark, e = v.encoding && v.encoding.x;
        if (!m || m.type !== 'text' || !['left', 'right'].includes(m.align) || !e || !e.field || e.aggregate || e.bin || e.timeUnit) continue;
        if (!['quantitative', 'temporal'].includes(e.type) || rowsOf(v).length > 4) continue;
        const gap = Math.abs(typeof m.dx === 'number' ? m.dx : 5);
        const at = `scale('x', ${e.type === 'temporal' ? `toDate(datum[${JSON.stringify(e.field)}])` : `datum[${JSON.stringify(e.field)}]`})`;
        // measured, in the type it's drawn in: the side it fits on (a long note at a narrow width, or in wider type
        // than Helvetica, ran past the plot's left edge over the axis's numbers), else the roomier side, cut to fit
        const tf = v.encoding.text && v.encoding.text.field;
        const texts = rowsOf(v).map((r) => (tf ? r[tf] : m.text)).filter((q) => q != null).map(String);
        TXT = TXT0;
        const W = Math.ceil(Math.max(0, ...texts.map((q) => measure(q, typeof m.fontSize === 'number' ? m.fontSize : 11,
          m.fontWeight === 'bold' || Number(m.fontWeight) >= 600 ? 700 : 400)))) + 2;
        const fitsL = `(${at} + ${gap + W} <= width)`, fitsR = `(${at} - ${gap + W} >= 0)`;
        const right = `((${fitsL} && ${fitsR}) ? ${at} > width * 0.55 : ${fitsL} ? false : ${fitsR} ? true : ${at} > width / 2)`;
        m.align = { expr: `${right} ? 'right' : 'left'` };
        m.dx = { expr: `${right} ? ${-gap} : ${gap}` };
        m.limit = { expr: `max(24, ${right} ? ${at} - ${gap} : width - ${at} - ${gap})` };
      }
    }
    if (typeof s.height === 'number' && s.height > MAX_H) s.height = MAX_H;
    if (typeof s.width === 'number' && s.width > MAX_W) s.width = MAX_W;
    return s;
  }
  /** The room a figure has where it's drawn: the chat's width (or the PDF viewer's answer column). */
  function roomWidth() {
    const host = document.querySelector('#chat:not([hidden]) #chat-log') || document.querySelector('.am-list, .am-log, #ask-log');
    const w = host ? host.clientWidth - 64 : Math.min(720, window.innerWidth - 80);
    return Math.max(300, Math.min(760, Math.round(w)));
  }
  const PRINT = { single: 340, column: 340, one: 340, double: 700, full: 700, two: 700, wide: 860, slide: 860 };

  // ---------------------------------------------------------------- the journal a figure is for
  // One table for every place that needs a journal's sizes (drawing, the quick Save buttons, Edit figure in
  // static/figedit.js, the pickers in static/looks.js). Per venue: its column widths in mm, the smallest text it
  // accepts in points at print size, the tallest a figure may be in mm, and the resolution of a saved picture.
  // From each publisher's author guidelines (see `src`); `sure` is false where the guidelines give no number and a
  // conservative common value stands in.
  const MM_PX = 96 / 25.4;
  const VENUES = {
    none: { name: 'None', key: '' },
    aiaa: { name: 'AIAA', key: 'aiaa', cols: { single: 82.55, double: 177.8 }, minPt: 8, maxH: 228, dpi: 600, says: { single: '3.25 in', double: '7 in' },
      sure: { single: true, double: false, minPt: true, maxH: false }, src: 'aiaa.org: Guidelines for Journal Figures and Tables' },
    agu: { name: 'AGU', key: 'agu', cols: { single: 95, double: 190 }, minPt: 8, maxH: 230, dpi: 600, says: { single: '95 mm', double: '190 mm' },
      sure: { single: true, double: true, minPt: true, maxH: true }, src: 'agu.org: Graphic Requirements' },
    nature: { name: 'Nature', key: 'nat', cols: { single: 89, double: 183 }, minPt: 5, maxH: 170, dpi: 600, says: { single: '89 mm', double: '183 mm' },
      sure: { single: true, double: true, minPt: true, maxH: true }, src: 'research-figure-guide.nature.com' },
    science: { name: 'Science', key: 'sci', cols: { single: 57, double: 121, full: 184 }, minPt: 5, maxH: 220, dpi: 600, says: { single: '5.7 cm', double: '12.1 cm', full: '18.4 cm' },
      sure: { single: true, double: true, full: true, minPt: true, maxH: false }, src: 'science.org: Instructions for preparing an initial manuscript' },
    ieee: { name: 'IEEE', key: 'ieee', cols: { single: 88.9, double: 181.864 }, minPt: 8, maxH: 220, dpi: 600, says: { single: '3.5 in', double: '7.16 in' },
      sure: { single: true, double: true, minPt: false, maxH: true }, src: 'journals.ieeeauthorcenter.ieee.org: Create graphics for your article' },
  };
  const VENUE_IDS = ['none', 'aiaa', 'agu', 'nature', 'science', 'ieee'];
  const COL_NAMES = { single: '1 column', double: '2 columns', full: 'full width' };
  const COL_N = { single: 1, double: 2, full: 3 };
  // widths Edit figure also offers that are no venue's column (no text floor or height of their own)
  const OTHER_WIDTHS = [
    { id: 'nat15', label: 'Nature: 1.5 columns (120 mm)', w: 120, unit: 'mm' },
    { id: 'aps1', label: 'APS (Phys. Rev.): 1 column (8.6 cm)', w: 8.6, unit: 'cm' },
    { id: 'aps2', label: 'APS (Phys. Rev.): 2 columns (17.8 cm)', w: 17.8, unit: 'cm' },
    { id: 'thesis', label: 'Thesis or report page (15 cm)', w: 15, unit: 'cm' },
  ];
  const ownKey = (o, k) => typeof k === 'string' && Object.prototype.hasOwnProperty.call(o, k);
  /** A venue's column as a target: { venue, col, name, preset, mm, w, maxHmm, maxH, minPt, dpi } (w and maxH in CSS
   *  px at 96 to the inch), or null for "none" or a venue or column that is not in the table. */
  function venueTarget(venue, col) {
    const v = ownKey(VENUES, venue) ? VENUES[venue] : null;
    if (!v || !v.cols) return null;
    const c = ownKey(v.cols, col) ? col : 'single';
    return { venue, col: c, name: `${v.name}, ${COL_NAMES[c]}`, preset: v.key + COL_N[c], mm: v.cols[c], w: v.cols[c] * MM_PX,
      maxHmm: v.maxH, maxH: v.maxH * MM_PX, minPt: v.minPt, dpi: v.dpi };
  }
  /** The sizes of the table as Edit figure's presets: [{ id, label, w, unit, venue, col }]. */
  function venuePresets() {
    const out = [];
    for (const id of VENUE_IDS) {
      const v = VENUES[id];
      for (const c of Object.keys(v.cols || {})) out.push({ id: v.key + COL_N[c], label: `${v.name}: ${COL_NAMES[c]} (${v.says[c]})`, w: v.cols[c], unit: 'mm', venue: id, col: c });
    }
    return out;
  }
  const presetTarget = (id) => { const p = venuePresets().find((x) => x.id === id); return p ? venueTarget(p.venue, p.col) : null; };
  /** The target in the user's settings (static/looks.js keeps it), or null. */
  const targetNow = () => { const L = window.RBLooks, s = L && L.target ? L.target() : null; return s ? venueTarget(s.venue, s.col) : null; };
  /** The target a figure is drawn and saved for. Its own size (Edit figure) comes first: a venue's column brings
   *  that venue's text floor and height, any other size none. Without one, `ask` decides: true is the setting
   *  (a spec's own "size": "single" or "double" picks the column), {venue, col} that one, anything else none. */
  function figTarget(own, hint, ask) {
    if (own && own.size) {
      const T = presetTarget(own.size.preset);
      if (!T) return null;
      const k = { mm: MM_PX, cm: MM_PX * 10, in: 96, px: 1 }[own.size.unit] || 1;
      return { ...T, w: own.size.w * k, mm: own.size.w * k / MM_PX, own: true };
    }
    let T = ask === true ? targetNow() : ask && typeof ask === 'object' ? venueTarget(ask.venue, ask.col) : null;
    if (!T) return null;
    const h = String(hint || '').toLowerCase();
    if (/^(single|column|one)$/.test(h)) T = venueTarget(T.venue, 'single');
    else if (/^(double|two|wide)$/.test(h)) T = venueTarget(T.venue, 'double');
    else if (h === 'full') T = venueTarget(T.venue, ownKey(VENUES[T.venue].cols, 'full') ? 'full' : 'double');
    return T;
  }
  /** A drawing { svg, w, h } on a canvas the target's width when printed: the drawing is never enlarged (a narrow
   *  diagram stands in the middle of the column at its own size) and is made smaller only as far as it must be to fit
   *  the width and the tallest the venue allows. `target.k` is its scale from drawing to print. */
  function onTarget(r, T) {
    const k = Math.min(1, T.w / r.w, T.maxH / r.h);
    const W = +(T.w / k).toFixed(2), x = +((W - r.w) / 2).toFixed(2);
    const head = (/<svg\b[^>]*>/i.exec(r.svg) || [''])[0];
    // (a drawing whose viewBox does not start at 0 0, as mermaid's often do, keeps its origin)
    const vb = ((/\sviewBox="([^"]*)"/i.exec(head) || [])[1] || '').trim().split(/[\s,]+/).map(Number);
    const [x0, y0] = vb.length === 4 && vb.every(Number.isFinite) ? vb : [0, 0];
    const h2 = head.replace(/\sviewBox="[^"]*"/i, '').replace(/\s(width|height)="[^"]*"/gi, '').replace(/\sstyle="[^"]*max-width[^"]*"/i, '').replace(/<svg\b/i, `<svg viewBox="${+(x0 - x).toFixed(2)} ${y0} ${W} ${r.h}" width="${W}" height="${r.h}"`);
    // a background chosen in Edit figure (a rect the size of the drawing) covers the whole column
    const svg = r.svg.replace(head, h2).replace(/<rect\b[^>]*\sdata-rb-bg="1"[^>]*>/i, (m) => m.replace(/\sx="[^"]*"/, ` x="${+(x0 - x).toFixed(2)}"`).replace(/\swidth="[^"]*"/, ` width="${W}"`));
    return { ...r, svg, w: W, h: r.h, target: { ...T, k } };
  }
  /** A title or subtitle too long for the width, as lines (Vega draws a list as lines; a long one was cut off). */
  function wrapTitle(vl, width, L, font) {
    L = L || CHART_LOOKS.presentation;
    TXT = { ...TXT0, font: font || L.font };
    // measured in the title's own type (a fixed width per letter let a bold title run past the edge)
    const lines = (text, size, weight) => {
      const words = String(text).split(/\s+/), out = [];
      let cur = '';
      for (const w of words) { const next = cur ? cur + ' ' + w : w; if (cur && measure(next, size, weight) > width - 24) { out.push(cur); cur = w; } else cur = next; }
      if (cur) out.push(cur);
      return out.length > 1 ? out : out[0] || '';
    };
    if (typeof vl.title === 'string') vl.title = { text: vl.title };
    if (vl.title && typeof vl.title === 'object') {
      if (typeof vl.title.text === 'string') vl.title.text = lines(vl.title.text, L.title[0], L.title[1]);
      if (typeof vl.title.subtitle === 'string') vl.title.subtitle = lines(vl.title.subtitle, L.sub, 400);
    }
    // the y axis's title runs up the side of the plot: one longer than the plot is tall ran past the figure's top
    // and over the title (in wider type than Helvetica, Arial on Windows, DejaVu on Linux, even at a usual length)
    if (typeof vl.height === 'number') {
      const room = vl.height - 8;
      const fitY = (enc) => {
        const y = enc && enc.y;
        if (!y || typeof y !== 'object') return;
        const tt = typeof y.title === 'string' ? y.title : (y.axis && typeof y.axis.title === 'string' ? y.axis.title : null);
        if (!tt || measure(tt, L.axisTitle[0], L.axisTitle[1]) <= room) return;
        const words = tt.split(/\s+/), out = [];
        let cur = '';
        for (const w of words) { const next = cur ? cur + ' ' + w : w; if (cur && measure(next, L.axisTitle[0], L.axisTitle[1]) > room) { out.push(cur); cur = w; } else cur = next; }
        if (cur) out.push(cur);
        if (out.length < 2) return;
        if (typeof y.title === 'string') y.title = out; else y.axis.title = out;
      };
      fitY(vl.encoding);
      for (const l of vl.layer || []) fitY(l && l.encoding);
    }
    return vl;
  }
  /** The Vega-Lite spec to draw (simple specs expanded), at `width`. */
  function vlFor(spec, t, width) {
    if (isSimple(spec)) {
      const e = expandSimple(spec, t, width);
      if (e.timeline) return { timeline: e.timeline };
      return { vl: wrapTitle(e.vl, width, t.L, t.font), ...(e.panels ? { panels: e.panels } : {}) };
    }
    const s = tame(fixVegaLite(JSON.parse(JSON.stringify(spec))));
    shareCategoryOrder(s);
    const single = !s.facet && !s.hconcat && !s.vconcat && !s.concat && !s.repeat;
    if (single && (s.width === undefined || s.width === 'container' || (typeof s.width === 'number' && s.width > width))) {
      const was = typeof s.width === 'number' ? s.width : null;
      s.width = width; s.autosize = { type: 'fit-x', contains: 'padding' };
      // a height the spec set for its own (wider) width shrinks with it, so the proportions stay
      if (was && typeof s.height === 'number') s.height = Math.max(180, Math.round(s.height * Math.max(0.7, width / was)));
    }
    if (single && s.height === undefined) s.height = Math.round(Math.min(340, Math.max(220, width * 0.56)));
    // panels side by side (or stacked) share the width they're drawn at: each kept Vega-Lite's 200 px default, so a
    // two-panel figure stayed small in a wide view and overflowed a narrow one
    const fitPanel = (pv, w) => {
      if (!pv || typeof pv !== 'object' || pv.facet || pv.repeat) return;
      if (pv.width === undefined || pv.width === 'container' || (typeof pv.width === 'number' && pv.width > w)) {
        const was = typeof pv.width === 'number' ? pv.width : null;
        pv.width = w;
        if (was && typeof pv.height === 'number') pv.height = Math.max(160, Math.round(pv.height * Math.max(0.7, w / was)));
      }
      if (pv.height === undefined) pv.height = Math.round(Math.min(300, Math.max(180, w * 0.62)));
    };
    let across = Array.isArray(s.hconcat) ? s.hconcat : Array.isArray(s.concat) && !(s.columns > 0 && s.columns < s.concat.length) ? s.concat : null;
    // too narrow for them side by side (the chat): the panels are stacked, each the full width, instead of the whole
    // figure shrunk until its words were 8 px
    if (across && (width - 70 * across.length) / across.length < 170 && !s.vconcat) {
      s.vconcat = across;
      delete s.hconcat; delete s.concat; delete s.columns;
      across = null;
    }
    if (across) {
      const n = across.length, per = Math.max(140, Math.floor((width - 70 * n) / n));
      across.forEach((pv) => fitPanel(pv, per));
    }
    if (Array.isArray(s.vconcat)) s.vconcat.forEach((pv) => fitPanel(pv, Math.max(200, width - 80)));
    fitValueLabels(s, width);
    return { vl: wrapTitle(s, typeof s.width === 'number' ? s.width : width, t.L, t.font) };
  }
  /** Value labels on bars that don't fit across their bar (three models side by side under each task: "76.1",
   *  "81.6", "82.1" ran into each other) stand upright above it instead; too many even for that, they are left to
   *  the tooltip. Only labels the spec draws itself, on bars split by xOffset (or many narrow bars). */
  function fitValueLabels(spec, room) {
    const walk = (v, enc0, rows0, w0) => {
      if (!v || typeof v !== 'object') return;
      const enc = { ...(enc0 || {}), ...(v.encoding || {}) };
      const rows = (v.data && Array.isArray(v.data.values)) ? v.data.values : rows0;
      const w = typeof v.width === 'number' ? v.width : w0;
      for (const k of ['hconcat', 'vconcat', 'concat']) if (Array.isArray(v[k])) v[k].forEach((c) => walk(c, null, rows, w));
      if (Array.isArray(v.layer)) v.layer.forEach((c) => walk(c, enc, rows, w));
      const m = v.mark && (typeof v.mark === 'string' ? { type: v.mark } : v.mark);
      if (!m || m.type !== 'text' || !rows || !rows.length || !enc.x || !enc.text) return;
      const cat = enc.x.field, off = enc.xOffset && enc.xOffset.field;
      if (!cat || (enc.x.type && enc.x.type !== 'nominal' && enc.x.type !== 'ordinal')) return;
      const nCat = new Set(rows.map((r) => r && r[cat])).size || 1, nOff = off ? new Set(rows.map((r) => r && r[off])).size || 1 : 1;
      const band = (w * 0.7) / (nCat * nOff);  // the width of one bar, about (padding between groups and bars)
      const size = m.fontSize || 11;
      const f = enc.text.field;
      const longest = Math.max(...rows.map((r) => String(r && r[f] !== undefined ? (typeof r[f] === 'number' && enc.text.format && /\.(\d)f/.test(enc.text.format) ? r[f].toFixed(Number(/\.(\d)f/.exec(enc.text.format)[1])) : r[f]) : '').length));
      const need = longest * size * 0.62 + 2;
      if (need <= band) return;
      if (band >= size * 1.1) {  // room for the label standing up: above its bar, reading upwards
        const nm = { ...m, angle: 270, align: 'left', baseline: 'middle', dx: 4, dy: 0 };
        v.mark = nm;
      } else {
        v.mark = { ...m, opacity: 0 };  // too narrow even upright: the bar's tooltip has the value
        v.encoding = { ...(v.encoding || {}), opacity: { value: 0 } };
      }
    };
    walk(spec, null, null, typeof spec.width === 'number' ? spec.width : room);
  }
  const POINTER = /^(mouse|pointer|touch)/;
  /** make() is Vega's View, which adds its listeners as it is made. Those for the pointer anywhere in the window are kept
   *  out of the window until a press begins on the chart, and are taken away once it is released. */
  function listensWhilePressed(container, make) {
    if (!container) return make();
    const wants = [], add = window.addEventListener;
    window.addEventListener = function (type, fn, opts) {
      if (this === window && POINTER.test(type)) { wants.push([type, fn, opts]); return undefined; }
      return add.call(this, type, fn, opts);
    };
    let view;
    try { view = make(); } finally { window.addEventListener = add; }
    if (!wants.length) return view;
    const ends = ['mouseup', 'pointerup', 'pointercancel', 'touchend', 'touchcancel'];
    const off = () => {
      for (const w of wants) window.removeEventListener(...w);
      for (const ev of ends) window.removeEventListener(ev, ended);
    };
    const ended = () => setTimeout(off, 0);  // (after the chart has seen the release: its drag ends on window:mouseup)
    const on = () => {
      for (const w of wants) window.addEventListener(...w);
      for (const ev of ends) window.addEventListener(ev, ended, { passive: true });
    };
    for (const ev of ['mousedown', 'pointerdown', 'touchstart']) container.addEventListener(ev, on, { capture: true, passive: true });
    return view;
  }
  /** What a chart asks for by a number and not by its data is kept to what can be drawn: ticks (a hundred million of them never
   *  came to an end), and rows counted out by a sequence. */
  function withinReach(o) {
    if (!o || typeof o !== 'object') return;
    if (typeof o.tickCount === 'number' && o.tickCount > 500) o.tickCount = 500;
    if (typeof o.maxbins === 'number' && o.maxbins > 5000) o.maxbins = 5000;
    if (typeof o.steps === 'number' && o.steps > 5000) o.steps = 5000;
    if (o.stop != null && (o.stop - (o.start || 0)) / (o.step || 1) > 1e6) throw new Error('its sequence has more than a million rows');
    for (const k in o) if (!(k === 'values' && Array.isArray(o[k]))) withinReach(o[k]);
  }
  /** Vega's loader for a chart: it loads nothing and opens nothing. A chart is written by the AI, which text in a
   *  paper can steer: a data or lookup URL could read this app's own API (/api/...), an image mark could beacon to
   *  the internet, and an `href` encoding would send a click, with whatever the chart holds in its URL, to any
   *  site. Data is inline (checkSpec says so), links belong in the answer's text, and pictures may only be data:. */
  function sealedLoader() {
    const l = window.vega.loader();
    l.load = () => Promise.reject(new Error('a chart can’t load data from a URL: put the numbers inline'));
    l.sanitize = (uri, opt) => (opt && opt.context === 'image' && /^data:image\/(png|jpeg|gif|webp);/i.test(String(uri))
      ? Promise.resolve({ href: String(uri) })
      : Promise.reject(new Error('a chart can’t open links or load files')));
    return l;
  }
  // ---------------------------------------------------------------- the figure check (always on, no AI)
  /* After a chart is built and before it is shown or saved, vegaView checks it and repairs what needs no AI; what
   * it cannot repair is reported on the view (view._rbCheck = { fixed: [...], open: [...] }) and shown as a small
   * status chip on the figure (checkChip). It needs no model and is always on.
   *
   * A check is registered with figureCheck({ id, stage, run }):
   *   stage 'spec'   run(fig) once, on the Vega-Lite about to be compiled (fig.vl) and its Vega config (fig.cfg)
   *   stage 'drawn'  run(fig, scene) after each drawing, on the text as Vega laid it out (scene.texts, figure px)
   * A repair is fig.fixed(key, text, apply, hint): apply(fig) changes fig.vl or fig.cfg (and is run again if the
   * chart is rebuilt), hint is merged into fig.hints, which expandSimple reads (t.hints), and the chart is built
   * again. fig.fixed returns false when that repair was tried already (each key once; five drawings at most), and
   * then the check says what is left with fig.open(key, text). fig.target is the size the figure is for:
   * { ptPerPx, minPt } (a CSS px is 0.75 pt at the size the chart is drawn; opts.target.scale when it is placed
   * at another size, opts.target.minPt for another floor). */
  const FIG_CHECKS = [];
  const figureCheck = (c) => { FIG_CHECKS.push(c); return c; };
  const GREY_MIN = 8;      // series whose greys are closer than this (CIE L*) print as one
  const MAX_SERIES = 8;    // the palette's size: more series than colours
  const lstar = (hex) => { const y = lum(hex); return y > 0.008856 ? 116 * Math.cbrt(y) - 16 : 903.3 * y; };
  const textOf = (v) => (Array.isArray(v) ? v.join(' ') : v == null ? '' : String(v));
  /** A title that says nothing: "X", "Val", "Chart", "Chart of results", "Y vs X". */
  const PLACEHOLDER = new RegExp('^(' + [
    'x|y|z|val|vals|value|values|data|var|variable|cat|category|categories|group|groups|item|items|label|labels|name|names|field|series',
    'col(umn)? ?\\d*|[xyz][- ]?(axis|label|value|values|title)|(x|y|value|data|series|group|category) ?\\d+',
    'title|untitled|chart|figure|plot|graph|histogram|heatmap|results?|(chart|figure|plot|graph|axis) title',
    '(my|new|sample|example|test|untitled|a|the) (chart|plot|graph|figure)',
    '(bar|line|scatter|area|pie|column) ?(chart|plot|graph)',
    '((bar |line )?chart|plot|graph|figure|summary|overview) of (the )?(results?|data|values?)',
    '(x|y|val|value|values|data) (vs\\.?|versus|by|over|against|per) (x|y|val|value|category|group|time|name|label)',
  ].join('|') + ')$', 'i');
  const isPlaceholder = (s) => PLACEHOLDER.test(textOf(s).trim().replace(/[.:!]+$/, '').replace(/\s+/g, ' '));
  /** A unit in an axis title: "(mN)", "[V]", "Thrust / mN", "Mass, kg", "Length in mm", "%", "°". */
  const HAS_UNIT = /[([{][^)\]}]+[)\]}]|[%°$€£¥‰]|\S ?\/ ?\S|,\s*\S+\s*$|\s(in|per)\s+\S+\s*$/;
  /** Quantities that have no unit (counts, shares, scores), by the words of the title. */
  const NO_UNIT = /(^|[^a-z])(count|counts|number|num|no|n|fraction|ratio|share|percent|percentage|proportion|probability|likelihood|odds|score|scores|rank|index|accuracy|precision|recall|f1|auc|auroc|r2|r|correlation|coefficient|p|p-value|frequency|normali[sz]ed|relative|fold|factor|ph|snr|year|years|log|au|a\.u|arb|unitless|dimensionless|z-score|rating|grade|step|steps|epoch|epochs|iteration|iterations|bleu|rouge|error|loss|similarity|quantity|total)($|[^a-z])|[#×²]/i;
  const panelsOf = (vl) => { const k = ['hconcat', 'vconcat', 'concat'].find((q) => Array.isArray(vl[q]) && vl[q].length > 1); return k ? vl[k] : [vl]; };
  /** The nominal colour field of a view: its series ({ e, field }), or null. */
  const seriesOf = (v) => { const e = v.encoding && v.encoding.color; return e && typeof e === 'object' && e.field && e.type !== 'quantitative' && e.type !== 'temporal' && !e.bin && !e.aggregate && !e.timeUnit ? e : null; };
  /** The series' names in the order the colour scale has them. */
  function seriesDomain(e, rows) {
    if (e.scale && Array.isArray(e.scale.domain)) return e.scale.domain.slice();
    if (Array.isArray(e.sort)) return e.sort.slice();
    const u = [...new Set((rows || []).map((r) => r && r[e.field]).filter((x) => x !== undefined && x !== null))];
    return u.sort((a, b) => (typeof a === 'number' && typeof b === 'number' ? a - b : String(a) < String(b) ? -1 : String(a) > String(b) ? 1 : 0));
  }

  // -- a placeholder title: dropped (a subtitle that says something becomes the title)
  figureCheck({ id: 'title', stage: 'spec', run(fig) {
    const drop = (f) => {
      const ti = f.vl.title;
      if (!ti) return;
      const sub = typeof ti === 'object' && !Array.isArray(ti) ? ti.subtitle : null;
      if (sub && !isPlaceholder(sub)) f.vl.title = { ...ti, text: sub, subtitle: undefined }; else delete f.vl.title;
      if (f.vl.title) delete f.vl.title.subtitle;
    };
    const ti = fig.vl.title, text = ti && typeof ti === 'object' && !Array.isArray(ti) ? ti.text : ti;
    if (text != null && textOf(text).trim() && isPlaceholder(text)) fig.fixed('title', `placeholder title “${textOf(text).trim()}” dropped`, drop);
  } });

  // -- axis titles: a placeholder ("X", "Val") and a number axis without a unit
  figureCheck({ id: 'axes', stage: 'spec', run(fig) {
    const panels = panelsOf(fig.vl), near = rowsByView(fig.vl);
    panels.forEach((panel, pi) => {
      const where = panels.length > 1 ? ` (panel ${String.fromCharCode(97 + pi)})` : '';
      const views = viewsOf(panel).filter((v) => v.encoding);
      for (const ch of ['x', 'y']) {
        const encs = views.map((v) => ({ v, e: v.encoding[ch] })).filter((q) => q.e && typeof q.e === 'object' && (q.e.field || q.e.aggregate));
        if (!encs.length) continue;
        const main = encs[0].e;
        if (main.axis === null) continue;
        const given = encs.map((q) => (q.e.title !== undefined ? q.e.title : q.e.axis && q.e.axis.title !== undefined ? q.e.axis.title : undefined)).find((x) => x !== undefined);
        const title = given !== undefined ? given : main.field;
        const quant = main.type === 'quantitative' && main.aggregate !== 'count';
        const key = `${ch}${where}`;
        if (title == null || !textOf(title).trim()) continue;
        if (isPlaceholder(title)) {
          // categories and dates speak for themselves: the placeholder over them is dropped
          if (main.type !== 'quantitative') {
            fig.fixed(`axis-title-${key}`, `placeholder ${ch} axis title “${textOf(title)}” dropped`, (f) => {
              const ps = panelsOf(f.vl);
              for (const v of viewsOf(ps[pi] || f.vl)) { const e = v.encoding && v.encoding[ch]; if (e && typeof e === 'object' && (e.field || e.aggregate)) { e.title = null; if (e.axis && e.axis.title !== undefined) delete e.axis.title; } }
            });
          } else fig.open(`axis-title-${key}`, `${ch} axis is titled “${textOf(title)}”${where}`);
          continue;
        }
        if (!quant || main.timeUnit) continue;
        const t = textOf(title);
        if (HAS_UNIT.test(t) || NO_UNIT.test(t) || /[%$€£]/.test(String((main.axis && main.axis.format) || main.format || ''))) continue;
        const rows = near.get(encs[0].v) || [];
        const vals = main.field ? rows.map((r) => r && r[main.field]).filter((x) => typeof x === 'number' && Number.isFinite(x)) : [];
        if (vals.length && vals.every(isYear)) continue;
        // whole numbers under a plural ("Papers", "Citations") are a count
        if (vals.length && vals.every((x) => Number.isInteger(x) && x >= 0) && /[^su]s$/i.test(t.trim())) continue;
        fig.open(`units-${key}`, `no units on ${ch}${where}`);
      }
    });
  } });

  // -- more series than the palette has colours
  figureCheck({ id: 'series', stage: 'spec', run(fig) {
    const near = rowsByView(fig.vl);
    let most = 0;
    for (const v of viewsOf(fig.vl)) {
      const e = seriesOf(v);
      if (!e || ['x', 'y'].some((ch) => v.encoding[ch] && v.encoding[ch].field === e.field)) continue;  // (the axis names them)
      most = Math.max(most, seriesDomain(e, near.get(v)).length);
    }
    if (most > MAX_SERIES) fig.open('series', `${most} series: more than ${MAX_SERIES} are hard to tell apart`);
  } });

  // -- series that merge in greyscale. Lines and markers have a dash and a shape each (seriesChannels); filled marks
  //    (bars, areas, slices) take the colours of the palette and its tints whose greys are furthest apart
  figureCheck({ id: 'greyscale', stage: 'spec', run(fig) {
    const FILLED = new Set(['bar', 'area', 'arc', 'rect', 'boxplot', 'circle', 'square']);
    const near = rowsByView(fig.vl);
    const pool = (fig.cfg.range && Array.isArray(fig.cfg.range.category) ? fig.cfg.range.category : catRange(fig.t)).filter((c) => /^#[0-9a-f]{6}$/i.test(c));
    const minGap = (cols) => { const L = cols.map(lstar).sort((a, b) => a - b); let g = Infinity; for (let i = 1; i < L.length; i++) g = Math.min(g, L[i] - L[i - 1]); return g; };
    const seen = new Set();
    for (const v of viewsOf(fig.vl)) {
      const e = seriesOf(v), m = v.mark && (v.mark.type || v.mark);
      if (!e || !FILLED.has(m) || seen.has(e.field) || ['x', 'y'].some((ch) => v.encoding[ch] && v.encoding[ch].field === e.field)) continue;
      seen.add(e.field);
      const dom = seriesDomain(e, near.get(v)), n = dom.length;
      if (n < 2 || n > MAX_SERIES) continue;   // (more than the palette: the 'series' check says so)
      const own = e.scale && Array.isArray(e.scale.range) ? e.scale.range.filter((c) => typeof c === 'string' && /^#[0-9a-f]{6}$/i.test(c)) : null;
      const now = own && own.length >= n ? own.slice(0, n) : pool.slice(0, n);
      if (now.length < n || minGap(now) >= GREY_MIN) continue;
      const pair = (cols) => { let best = null; for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) { const d = Math.abs(lstar(cols[i]) - lstar(cols[j])); if (!best || d < best[0]) best = [d, i, j]; } return best; };
      const say = (cols) => { const p = pair(cols); fig.open(`grey-${e.field}`, `“${dom[p[1]]}” and “${dom[p[2]]}” print as the same grey`); };
      const chosen = fig.own && (fig.own.palette !== undefined || fig.own.colors);  // (in Edit figure)
      if (own || chosen || fig.t.fixed || pool.length < n) { say(now); continue; }   // the user's own colours stay (and a slide theme's)
      // the n colours of the pool whose greys are furthest apart (the palette's own before its tints)
      let best = null;
      const pick = (from, chosen) => {
        if (chosen.length === n) {
          // far enough apart is enough: then the earliest colours (the palette's own, blue first); else the furthest apart
          const g = Math.min(GREY_MIN, minGap(chosen.map((i) => pool[i]))), cost = chosen.reduce((a, i) => a + i, 0);
          if (!best || g > best.g + 1e-6 || (Math.abs(g - best.g) <= 1e-6 && cost < best.cost)) best = { g, cost, idx: chosen.slice() };
          return;
        }
        for (let i = from; i <= pool.length - (n - chosen.length); i++) { chosen.push(i); pick(i + 1, chosen); chosen.pop(); }
      };
      pick(0, []);
      const range = best.idx.map((i) => pool[i]);
      if (best.g > minGap(now) + 0.5) {
        fig.fixed(`grey-${e.field}`, 'series given colours that print as different greys', (f) => {
          for (const w of viewsOf(f.vl)) for (const ch of ['color', 'fill', 'stroke']) { const c = w.encoding && w.encoding[ch]; if (c && typeof c === 'object' && c.field === e.field && c.type !== 'quantitative') c.scale = { ...(c.scale || {}), domain: dom.slice(), range: range.slice() }; }
        });
      }
      if (best.g < GREY_MIN) say(range);
    }
  } });

  /** The text of a drawn chart as Vega laid it out: [{ s, size, role, axis, orient, name, box: [x1, y1, x2, y2],
   *  pts: its four corners (turned text), clip, cut, hidden }] in the figure's px, with the figure's size. */
  function sceneTexts(view) {
    const vg = window.vega, TM = vg.Marks && vg.Marks.text;
    const pad = view.padding(), org = view.origin();
    const W = (view._viewWidth != null ? view._viewWidth : view.width()) + pad.left + pad.right;
    const H = (view._viewHeight != null ? view._viewHeight : view.height()) + pad.top + pad.bottom;
    const texts = [];
    let axisN = 0;
    const walk = (mark, ox, oy, group, ctx) => {
      if (!mark || !mark.items) return;
      let c = ctx;
      if (mark.role === 'axis' || mark.role === 'legend' || mark.role === 'title') c = { ...ctx, part: mark.role, id: ++axisN, orient: mark.items[0] && (mark.items[0].orient || (mark.items[0].datum && mark.items[0].datum.orient)) };
      if (mark.role && /^(axis|legend|title)-/.test(mark.role)) c = { ...c, role: mark.role };
      if (mark.name) c = { ...c, name: mark.name };
      for (const it of mark.items) {
        if (mark.marktype === 'group') {
          const gx = ox + (it.x || 0), gy = oy + (it.y || 0);
          const g = { x1: gx, y1: gy, x2: gx + (it.width || 0), y2: gy + (it.height || 0) };
          const cc = { ...c, alpha: (c.alpha == null ? 1 : c.alpha) * (it.opacity == null ? 1 : it.opacity), clip: it.clip ? g : c.clip };
          for (const m of it.items || []) walk(m, gx, gy, g, cc);
        } else if (mark.marktype === 'text') {
          const s = textOf(it.text).trim();
          if (!s || !(it.fontSize > 0)) continue;
          const b = new vg.Bounds();
          TM.bound(b, it, 1);  // its box before it is turned
          const a = (it.angle || 0) * Math.PI / 180, px = it.x || 0, py = it.y || 0, cos = Math.cos(a), sin = Math.sin(a);
          const pts = [[b.x1, b.y1], [b.x2, b.y1], [b.x2, b.y2], [b.x1, b.y2]].map(([x, y]) => [ox + px + (x - px) * cos - (y - py) * sin, oy + py + (x - px) * sin + (y - py) * cos]);
          const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
          const hidden = (c.alpha == null ? 1 : c.alpha) * (it.opacity == null ? 1 : it.opacity) * (it.fillOpacity == null ? 1 : it.fillOpacity) === 0 || !it.fill || it.fill === 'transparent';
          let cut = false;
          if (it.limit > 0) { try { cut = [].concat(it.text).some((line) => vg.textMetrics.width({ ...it, limit: 0 }, line) > it.limit + 0.5); } catch { cut = false; } }
          texts.push({ s: s.slice(0, 40), size: it.fontSize, role: c.role || 'mark', part: c.part || 'mark', id: c.id || 0, orient: c.orient, name: c.name || '', angle: it.angle || 0,
            box: [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)], pts, clip: mark.clip ? group : c.clip || null, cut, hidden, value: it.datum && it.datum.value });
        }
      }
    };
    const root = view.scenegraph().root;
    walk(root, pad.left + org[0], pad.top + org[1], null, {});
    return { texts, width: W, height: H };
  }
  /** Whether two pieces of text lie on each other: their boxes (each as it is turned), by more than a sliver. */
  function textsOverlap(a, b) {
    if (a.box[2] - 1.5 <= b.box[0] || b.box[2] - 1.5 <= a.box[0] || a.box[3] - 2.5 <= b.box[1] || b.box[3] - 2.5 <= a.box[1]) return false;
    if (!a.angle && !b.angle) return true;
    // turned text: the boxes are apart when some edge of either separates them (a little inside, for the sliver)
    const shrink = (t) => { const cx = (t.pts[0][0] + t.pts[2][0]) / 2, cy = (t.pts[0][1] + t.pts[2][1]) / 2; return t.pts.map(([x, y]) => { const dx = x - cx, dy = y - cy, d = Math.hypot(dx, dy) || 1; return [x - dx / d * 1.6, y - dy / d * 1.6]; }); };
    const A = shrink(a), B2 = shrink(b);
    for (const P of [A, B2]) for (let i = 0; i < 2; i++) {
      const nx = P[i + 1][1] - P[i][1], ny = P[i][0] - P[i + 1][0];
      const pr = (Q) => Q.map(([x, y]) => x * nx + y * ny);
      const pa = pr(A), pb = pr(B2);
      if (Math.max(...pa) <= Math.min(...pb) || Math.max(...pb) <= Math.min(...pa)) return false;
    }
    return true;
  }
  /** Every text size of a config or a spec raised to `floor` px (data rows left alone). */
  function raiseText(o, floor) {
    if (!o || typeof o !== 'object') return;
    for (const [k, v] of Object.entries(o)) {
      if (k === 'data' || k === 'datasets' || k === 'values') continue;
      if (typeof v === 'number' && /(^f|F)ontSize$/.test(k)) { if (v < floor) o[k] = floor; } else if (v && typeof v === 'object') raiseText(v, floor);
    }
  }
  const eachEnc = (vl, chans, fn) => { for (const v of viewsOf(vl)) for (const ch of chans) { const e = v.encoding && v.encoding[ch]; if (e && typeof e === 'object' && !Array.isArray(e)) fn(e, v, ch); } };

  // -- text under 6 pt at the size the figure is for: every size raised to the floor
  figureCheck({ id: 'text-size', stage: 'drawn', run(fig, sc) {
    const k = fig.target.ptPerPx, min = fig.target.minPt;
    const small = sc.texts.filter((x) => !x.hidden && x.size * k < min - 0.05);
    if (!small.length) return;
    const floor = Math.ceil(min / k * 10) / 10, least = Math.min(...small.map((x) => x.size * k));
    const ok = fig.fixed('text-size', `text under ${min} pt enlarged to ${min} pt`, (f) => {
      raiseText(f.cfg, floor); raiseText(f.vl, floor);
      if (!f.cfg.text || !(f.cfg.text.fontSize >= floor)) f.cfg.text = { ...(f.cfg.text || {}), fontSize: floor };
    });
    if (!ok) fig.open('text-size', `text is ${least.toFixed(1)} pt at this size (under ${min} pt)`);
  } });

  // -- text that overlaps other text, runs past the figure's edge, is cut off by the plot or cut short. Repaired
  //    where the text is one the app knows: category labels are turned, a number axis's labels thinned, a legend
  //    wrapped into rows, names at the lines' ends become a legend, value labels that collide go (the tooltip has
  //    them). Anything else is reported.
  figureCheck({ id: 'layout', stage: 'drawn', run(fig, sc) {
    const T = [];
    for (const x of sc.texts) { if (x.hidden) continue; if (!T.some((c) => c.s === x.s && Math.abs(c.box[0] - x.box[0]) < 1 && Math.abs(c.box[1] - x.box[1]) < 1)) T.push(x); }  // (a halo is its text again)
    const bad = [];  // { kind, a, b }
    for (const a of T) {
      if (a.box[0] < -1 || a.box[1] < -1 || a.box[2] > sc.width + 1 || a.box[3] > sc.height + 1) bad.push({ kind: 'edge', a });
      else if (a.clip && (a.box[0] < a.clip.x1 - 1 || a.box[1] < a.clip.y1 - 1 || a.box[2] > a.clip.x2 + 1 || a.box[3] > a.clip.y2 + 1)) bad.push({ kind: 'clip', a });
      if (a.cut) bad.push({ kind: 'cut', a });
    }
    for (let i = 0; i < T.length; i++) for (let j = i + 1; j < T.length; j++) if (textsOverlap(T[i], T[j])) bad.push({ kind: 'overlap', a: T[i], b: T[j] });
    // a category axis's labels that Vega left out because they did not fit
    const discrete = (ch) => { let d = false; eachEnc(fig.vl, [ch], (e) => { if (e.field && (e.type === 'nominal' || e.type === 'ordinal') && !e.timeUnit) d = true; }); return d; };
    const xAxis = (x) => x.role === 'axis-label' && (x.orient === 'bottom' || x.orient === 'top');
    const hiddenX = discrete('x') ? sc.texts.filter((x) => x.hidden && xAxis(x)).length : 0;
    const left = [];
    const groups = { xcat: [], axis: [], legend: [], ends: [], values: [], cells: [] };
    for (const p of bad) {
      const both = [p.a, p.b].filter(Boolean), every = (f) => both.every(f), some = (f) => both.some(f);
      if (some((x) => /^rb_end_/.test(x.name)) && !some((x) => x.part === 'title')) groups.ends.push(p);
      else if (some((x) => /^rb_values/.test(x.name))) groups.values.push(p);
      else if (some((x) => /^rb_cells/.test(x.name))) groups.cells.push(p);
      else if (some((x) => x.part === 'legend') && (p.kind !== 'overlap' || every((x) => x.part === 'legend'))) groups.legend.push(p);
      else if (every(xAxis) && discrete('x')) groups.xcat.push(p);
      else if (p.kind === 'overlap' && every((x) => x.role === 'axis-label') && p.a.id === p.b.id) groups.axis.push(p);
      else left.push(p);
    }
    const setAxis = (ch, props) => (f) => eachEnc(f.vl, [ch], (e) => { if (e.field && e.axis !== null) e.axis = { ...(e.axis || {}), ...props }; });
    if (groups.xcat.length || hiddenX) {
      const ok = fig.fixed('x-turn', 'x labels turned to fit', setAxis('x', { labelAngle: -40, labelOverlap: false, labelLimit: 300, maxExtent: 320 }))
        || fig.fixed('x-upright', 'x labels set upright to fit', setAxis('x', { labelAngle: -90, labelOverlap: false, labelAlign: 'right', labelBaseline: 'middle', labelLimit: 300, maxExtent: 320 }))
        || fig.fixed('x-thin', null, setAxis('x', { labelAngle: -90, labelOverlap: 'greedy', labelAlign: 'right', labelBaseline: 'middle', labelLimit: 300, maxExtent: 320 }));
      if (!ok) fig.open('x-labels', hiddenX ? `${hiddenX} x labels are left out: they do not fit` : 'x labels overlap or are cut short');
    }
    if (groups.axis.length) {
      const ch = ['left', 'right'].includes(groups.axis[0].a.orient) ? 'y' : 'x';
      if (!fig.fixed(`thin-${ch}`, `${ch} axis labels thinned`, setAxis(ch, { labelOverlap: 'greedy', labelSeparation: 6 }))) left.push(...groups.axis);
    }
    if (groups.legend.length) {
      // as many columns as fit from where the legend starts (the plot's left edge): a symbol, the widest name, a gap
      const labels = sc.texts.filter((x) => x.role === 'legend-label'), widest = Math.max(40, ...labels.map((x) => x.box[2] - x.box[0]));
      const x0 = Math.max(0, Math.min(sc.width / 2, ...labels.map((x) => x.box[0])) - 30);
      const columns = Math.max(1, Math.floor((sc.width - x0 - 4 + 14) / (widest + 46)));
      const wrap = (f) => eachEnc(f.vl, ['color', 'fill', 'stroke', 'shape', 'strokeDash', 'size', 'opacity'], (e) => {
        if (e.field && e.legend !== null) e.legend = { ...(e.legend || {}), orient: 'top', columns, labelLimit: Math.max(60, columns > 1 ? Math.ceil(widest) + 2 : sc.width - x0 - 50), titleLimit: Math.max(60, sc.width - x0 - 8) };
      });
      if (!fig.fixed('legend-wrap', 'legend wrapped into rows', wrap)) left.push(...groups.legend);
    }
    if (groups.ends.length && !fig.fixed('ends-legend', 'series named in a legend (their names at the lines’ ends did not fit)', null, { legend: true })) left.push(...groups.ends);
    for (const [g, name, text] of [['values', 'rb_values', 'value labels that ran into each other taken off (hover for the values)'], ['cells', 'rb_cells', 'numbers that did not fit their cells taken off (hover for the values)']]) {
      if (!groups[g].length) continue;
      const drop = (f) => { const go = (v) => { if (!v || typeof v !== 'object') return; for (const k of ['layer', 'hconcat', 'vconcat', 'concat']) if (Array.isArray(v[k])) { v[k] = v[k].filter((c) => !(c && c.name === name)); v[k].forEach(go); } }; go(f.vl); };
      if (!fig.fixed(`drop-${g}`, text, drop)) left.push(...groups[g]);
    }
    const q = (x) => `“${x.s.length > 28 ? x.s.slice(0, 27) + '…' : x.s}”`;
    const by = (k) => left.filter((p) => p.kind === k);
    const more = (n) => (n > 1 ? ` and ${n - 1} more` : '');
    if (by('overlap').length) fig.open('overlap', `text overlaps: ${q(by('overlap')[0].a)} on ${q(by('overlap')[0].b)}${more(by('overlap').length)}`);
    if (by('edge').length) fig.open('edge', `text runs past the figure’s edge: ${q(by('edge')[0].a)}${more(by('edge').length)}`);
    if (by('clip').length) fig.open('clip', `text is cut off by the plot: ${q(by('clip')[0].a)}${more(by('clip').length)}`);
    if (by('cut').length) fig.open('cut', `text is cut short: ${q(by('cut')[0].a)}${more(by('cut').length)}`);
  } });

  /** A figure being checked (see figureCheck). */
  function figState(base) {
    return { ...base, hints: {}, repairs: [], tried: new Set(), done: new Map(), openSpec: new Map(), openDrawn: new Map(), stage: 'spec', again: false, rebuild: false,
      fixed(key, text, apply, hint) {
        if (this.tried.has(key)) return false;
        this.tried.add(key);
        if (text) this.done.set(key, text);
        if (hint) { Object.assign(this.hints, hint); this.rebuild = true; }
        if (apply) { this.repairs.push(apply); apply(this); }
        this.again = true;
        return true;
      },
      open(key, text) { (this.stage === 'spec' ? this.openSpec : this.openDrawn).set(key, text); },
      report() { return { fixed: [...this.done.values()], open: [...this.openSpec.values(), ...this.openDrawn.values()] }; },
    };
  }
  function runChecks(fig, stage, scene) {
    fig.stage = stage;
    for (const c of FIG_CHECKS) {
      if (c.stage !== stage) continue;
      // a check that fails says nothing: it must never cost the reader the chart
      try { c.run(fig, scene); } catch (e) { if (window.console) console.warn(`figure check "${c.id}" failed:`, e); }
    }
  }
  /** The status chip of a checked figure: what the check could not repair, the list on hover and on a click. */
  const CHIP_CSS = `
.rb-figcheck{display:flex;flex-direction:column;align-items:flex-end;margin:2px 0 0;font:500 11.5px/1.45 var(--sans,system-ui,sans-serif)}
.rb-figcheck-chip{font:inherit;display:inline-flex;align-items:center;gap:6px;max-width:100%;padding:1px 9px 1px 8px;border:1px solid var(--rule,#D5D7D1);border-radius:10px;background:none;color:var(--ink-2,#61676C);cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rb-figcheck-chip::before{content:"";flex:none;width:6px;height:6px;border-radius:50%;background:#B4861C}
.rb-figcheck-chip:hover,.rb-figcheck-chip[aria-expanded="true"]{color:var(--ink,#15181B);border-color:var(--ink-2,#61676C)}
.rb-figcheck-list{margin:4px 0 0;padding:7px 12px 7px 26px;max-width:min(360px,100%);box-sizing:border-box;text-align:left;border:1px solid var(--rule,#D5D7D1);border-radius:8px;background:var(--sheet,#F7F7F4);color:var(--ink,#15181B);font-weight:400}
.rb-figcheck-list[hidden]{display:none}
.rb-figcheck-list li.fixed{color:var(--ink-2,#61676C);list-style:"✓  "}
.rb-figcheck-chip.rb-figcheck-na::before{background:var(--ink-2,#61676C);opacity:.5}
.rb-figcheck-list li.na{color:var(--ink-2,#61676C);list-style:none;margin-left:-14px}
.rb-figcheck-list{-webkit-user-select:text;user-select:text}
`;
  let chipCSS = false;
  function checkChip(rep) {
    if (!rep || !rep.open || !rep.open.length) return null;
    if (!chipCSS) { const st = document.createElement('style'); st.textContent = CHIP_CSS; document.head.appendChild(st); chipCSS = true; }
    const wrap = document.createElement('div'); wrap.className = 'rb-figcheck';
    const chip = document.createElement('button'); chip.type = 'button'; chip.className = 'rb-figcheck-chip';
    chip.textContent = rep.open[0] + (rep.open.length > 1 ? `  +${rep.open.length - 1}` : '');
    chip.title = [...rep.open, ...rep.fixed.map((f) => `repaired: ${f}`)].join('\n');
    chip.setAttribute('aria-expanded', 'false');
    chip.setAttribute('aria-label', `Figure check: ${rep.open.join('; ')}`);
    const list = document.createElement('ul'); list.className = 'rb-figcheck-list'; list.hidden = true;
    for (const o of rep.open) { const li = document.createElement('li'); li.textContent = o; list.append(li); }
    for (const f of rep.fixed) { const li = document.createElement('li'); li.className = 'fixed'; li.textContent = `repaired: ${f}`; list.append(li); }
    chip.addEventListener('click', () => { list.hidden = !list.hidden; chip.setAttribute('aria-expanded', String(!list.hidden)); });
    wrap.append(chip, list);
    return wrap;
  }

  /** Every plot's height in a spec multiplied by k (a figure taller than its venue allows). */
  function scaleHeights(vl, k) {
    const one = (v) => { if (v && typeof v.height === 'number') v.height = Math.max(40, Math.round(v.height * k)); };
    one(vl);
    for (const key of ['hconcat', 'vconcat', 'concat']) for (const pv of Array.isArray(vl[key]) ? vl[key] : []) { one(pv); if (pv && pv.spec) one(pv.spec); }
    if (vl.spec) one(vl.spec);
  }
  /** Minor ticks, added to a compiled Vega spec (Vega has none of its own): for every axis of numbers on a linear
   *  scale, a second axis on the same scale that draws only short tick marks, between the numbered ones: five to a
   *  step of 1, 5 or 10 and four to a step of 2 (so they fall on round values), whole numbers only on an axis of
   *  years or counts. Their places follow the scale as it is, zoomed or not (a signal works out the step Vega takes
   *  for the axis's tick count). They are shorter and thinner than the look's own ticks; a look without ticks gets
   *  them in its rule colour. A log axis gets the 2 to 9 of each decade the same way (Vega draws them itself only
   *  over a few decades, and only where the look has ticks), left out where the decades are too close to show them.
   *  Category and date axes have none.
   *  `cfg` is the Vega config the chart is drawn with (whether the look draws ticks, their size and colour). */
  function minorTicks(vg, cfg, t) {
    const scales = new Map();
    const collect = (g) => {
      if (!g || typeof g !== 'object') return;
      for (const sc of Array.isArray(g.scales) ? g.scales : []) if (sc && sc.name) scales.set(sc.name, sc);
      for (const m of Array.isArray(g.marks) ? g.marks : []) if (m && m.type === 'group') collect(m);
    };
    collect(vg);
    let n = 0;
    const c = cfg || {}, base = c.axis || {};
    const visit = (g) => {
      if (!g || typeof g !== 'object') return;
      for (const m of Array.isArray(g.marks) ? g.marks : []) if (m && m.type === 'group') visit(m);
      if (!Array.isArray(g.axes)) return;
      const add = [];
      for (const a of g.axes) {
        const sc = a && scales.get(a.scale);
        if (!sc || a.grid === true || a.ticks === false && a.labels === false || a._rbMinor) continue;
        const type = sc.type || 'linear';
        if (type !== 'linear' && type !== 'log') continue;
        const side = a.orient === 'left' || a.orient === 'right' ? c.axisY || {} : c.axisX || {};
        const major = a.ticks !== undefined ? a.ticks !== false : side.ticks !== undefined ? side.ticks !== false : base.ticks !== false;
        const size = typeof a.tickSize === 'number' ? a.tickSize : typeof base.tickSize === 'number' ? base.tickSize : 4;
        const width = typeof a.tickWidth === 'number' ? a.tickWidth : typeof base.tickWidth === 'number' ? base.tickWidth : 1;
        const colour = (major && (a.tickColor || base.tickColor)) || t.rule;
        const mine = { scale: a.scale, orient: a.orient, grid: false, domain: false, labels: false, ticks: true, aria: false, minExtent: 0, maxExtent: 0,
          tickSize: major ? Math.max(1.5, +(size * 0.55).toFixed(2)) : 3, tickWidth: major ? Math.max(0.5, +(width * 0.75).toFixed(2)) : 1, tickColor: colour,
          tickOpacity: major ? 0.8 : 1, zindex: a.zindex || 0, ...(a.offset !== undefined ? { offset: a.offset } : {}), ...(a.position !== undefined ? { position: a.position } : {}) };
        if (type === 'log') {
          // every 2 to 9 of every decade (the scale's own ticks, asked for more than it has), while a decade is
          // 24 px or more: closer than that they would be a grey band
          const dq = `domain(${JSON.stringify(a.scale)})`, rq = `range(${JSON.stringify(a.scale)})`;
          // (the count asked for is one more than the decades the axis touches: with fewer than that the scale gives
          // only the powers of ten, and asked for many more than it has, 200 as this did, it gives up on decades and
          // returns that many evenly spaced values, which on an axis of three decades was a solid grey band)
          const lg = (e) => `(log(max(1e-300, ${e})) / LN10)`;
          mine.tickCount = { signal: `ceil(${lg(`max(${dq}[0], ${dq}[1])`)}) - floor(${lg(`min(${dq}[0], ${dq}[1])`)}) + 1` };
          mine.tickOpacity = { signal: `abs(${rq}[1] - ${rq}[0]) / max(1e-9, abs(log(${dq}[1] / ${dq}[0]) / LN10)) >= 24 ? ${major ? 0.8 : 1} : 0` };
          add.push(mine); continue;
        }
        const id = `rb_minor_${n++}`, d = `domain(${JSON.stringify(a.scale)})`;
        const lo = `min(${d}[0], ${d}[1])`, hi = `max(${d}[0], ${d}[1])`;
        let step;  // the numbered ticks' step, as an expression or a number
        if (Array.isArray(a.values) && a.values.length > 1 && a.values.every((v) => typeof v === 'number')) {
          const st = Math.abs(a.values[1] - a.values[0]), mant = st / 10 ** Math.floor(Math.log10(st) + 1e-9);
          step = String(st / (Math.abs(mant - 2) < 0.01 ? 4 : Math.abs(mant - 1) < 0.01 || Math.abs(mant - 5) < 0.01 ? 5 : 2));
        } else if (a.values !== undefined) continue;
        else {
          const count = typeof a.tickCount === 'number' ? String(a.tickCount) : a.tickCount && a.tickCount.signal ? `(${a.tickCount.signal})` : a.orient === 'left' || a.orient === 'right' ? 'ceil(height / 40)' : 'ceil(width / 40)';
          const raw = `((${hi} - ${lo}) / max(1, ${count}))`, pw = `pow(10, floor(log(${raw}) / LN10))`, e = `(${raw} / ${pw})`;
          step = `((${e} >= 7.0711 ? 2 : ${e} >= 3.1623 ? 1 : ${e} >= 1.4142 ? 0.5 : 0.2) * ${pw})`;
        }
        if (a.format === 'd') step = `max(1, ${step})`;
        (g.signals || (g.signals = [])).push({ name: `${id}_step`, update: step },
          { name: id, update: `${hi} > ${lo} && isFinite(${id}_step) && ${id}_step > 0 && (${hi} - ${lo}) / ${id}_step < 400 ? sequence(ceil(${lo} / ${id}_step - 1e-6) * ${id}_step, ${hi} + ${id}_step * 1e-6, ${id}_step) : []` });
        mine.values = { signal: id };
        add.push(mine);
      }
      g.axes.push(...add);
    };
    visit(vg);
    return vg;
  }
  /** A chart drawn: built in the look, checked and repaired (the figure check above), then drawn. `opts.target`
   *  is the size it is for when that is not the size it is drawn at: { scale, minPt }. `opts.venue` asks for the
   *  journal target (figTarget: true is the setting, or { venue, col }): the chart is then drawn at the column's
   *  true width, no text under the venue's floor and no taller than it allows; `view._rbTarget` says which. */
  async function vegaView(spec, t, renderer, width, container, opts) {
    await loadVega();
    let sp = typeof spec === 'string' ? parseJSON(spec, 'chart') : spec;
    const FE = window.RBFigEdit, st = FE ? FE.drawStyle(sp) : null;
    // the look owns the styling (CHART_LOOKS): what the AI hard-coded comes out, the user's own edits go over it
    const own = FE ? FE.styleIn(sp) : null;
    const L = chartLook((st && st.look) || lookNow());
    if (FE) sp = FE.bare(sp);
    if (!isSimple(sp)) { sp = uniSpec(stripVisual(JSON.parse(JSON.stringify(sp)))); delete sp.caption; }  // (the caption is the app's, not Vega-Lite's)
    t = lookTheme(t, L);
    // minor ticks are drawn unless the chart says "minorTicks": false
    const minor = !(isSimple(sp) && sp.minorTicks === false);
    const simplePanels = isPanels(sp) && sp.panels.length > 1;
    const panels = simplePanels ? Number(sp.columns || sp.cols) !== 1 : !isSimple(sp) && [sp.hconcat, sp.concat].some((a) => Array.isArray(a) && a.length > 1);
    // (two columns, or the room there is: shrunk to fit the chat its type fell below a readable size)
    const T = figTarget(own, sp.size, opts && opts.venue);
    if (T && !T.own) width = +T.w.toFixed(2);
    else if (L.width && !(own && own.size)) width = panels || /^(double|full|two|wide)$/i.test(String(sp.size || '')) ? Math.min(L.wide, width || L.wide) : L.width;
    // the series' colours are the one tested palette in every look: a look's own base palette (static/looks.js,
    // for diagrams) is not a chart's, only a palette the user chose in Edit figure is
    const stTheme = st && st.palette && !(own && own.palette !== undefined) ? { ...st, palette: undefined } : st;
    if (st) { t = FE.theme(t, stTheme); width = FE.chartWidth(st, width || 520); }
    /** The Vega-Lite and the Vega config to draw, in the look and with the user's own style. */
    let panelCols = 0;  // the columns a figure of panels took when it was first built
    const build = (hints) => {
      if (panelCols) hints = { ...(hints || {}), _cols: panelCols };
      const tt = hints && Object.keys(hints).length ? { ...t, hints } : t;
      const v = vlFor(sp, tt, (hints && hints._drawW) || width || 520);
      if (v.panels && !panelCols) panelCols = v.panels.cols;
      if (v.timeline) throw new Error('a timeline is not a Vega chart');
      if (hints && hints._hk) scaleHeights(v.vl, hints._hk);
      panelLetters(v.vl, L);
      v.vl = lookMarks(v.vl, L, tt, own);
      if (st) v.vl = FE.restyleVL(v.vl, st, tt);
      const cfg = lookConfig(chartConfig(tt), L, tt);
      withinReach(v.vl);
      return { vl: v.vl, cfg: st ? FE.vegaConfig(cfg, st, tt) : cfg };
    };
    const draw = async (b) => {
      let vg;
      try { vg = window.vegaLite.compile(b.vl, { config: b.cfg }).spec; } catch (e) { throw new Error(`Vega-Lite can't read the chart: ${e.message}`); }
      if (minor) minorTicks(vg, b.cfg, t);
      const runtime = window.vega.parse(vg, null, { ast: true });
      // A zoomable chart (an interval bound to its scales) listens to the pointer in the whole window for its drag, and
      // Vega works out where the pointer is on the chart (getScreenCTM, a layout) for every move and click anywhere in the
      // app before it filters it out: a dozen charts in a chat laid the page out a dozen times for each. And the window
      // held on to every chart that was ever drawn. The only time it needs them is while a press that began on it is held.
      const view = listensWhilePressed(container, () => new window.vega.View(runtime, { expr: window.vegaInterpreter.expressionInterpreter,
        loader: sealedLoader(), renderer: renderer || 'none', ...(container ? { container, hover: true } : {}) }));
      view.logLevel(window.vega.Error);
      if (container) view.tooltip(tooltipHandler);
      await view.runAsync();
      return view;
    };
    const scale = opts && opts.target && opts.target.scale > 0 ? opts.target.scale : 1;
    const fig = figState({ src: sp, own, L, t, width: width || 520, target: { ptPerPx: 0.75 * scale, minPt: (opts && opts.target && opts.target.minPt) || (T ? T.minPt : 6) } });
    // the journal target: the whole drawing (axes, legend and all) is brought to the column's width by drawing the
    // plot wider or narrower (twice at most; what is left is the scale it is saved at), then its height under the
    // venue's tallest. Text sizes are then judged at that scale.
    let drawW = width || 520, wTries = 0;
    const hSeen = [];  // [plot-height factor, the figure's height at print]: what is not plot (titles, axes) does not shrink
    const fitWidth = (sc, want) => {
      if (Math.abs(sc.width - want) > 0.75 && wTries < 2) { wTries++; drawW = Math.max(120, drawW + (want - sc.width)); fig.hints._drawW = drawW; return true; }
      return false;
    };
    const fitTarget = (sc) => {
      if (fitWidth(sc, T.w)) return true;
      const k = T.w / sc.width;
      fig.target.ptPerPx = 0.75 * k;
      if (sc.height * k > T.maxH + 1 && hSeen.length < 3) {
        const hk = fig.hints._hk || 1, H = sc.height * k, was = hSeen[hSeen.length - 1];
        hSeen.push([hk, H]);
        const per = was && was[0] > hk && was[1] > H ? (was[1] - H) / (was[0] - hk) : H / hk;  // height per unit of factor
        fig.hints._hk = Math.max(0.15, hk - (H - T.maxH * 0.985) / per);
        fig.done.set('target-height', `made shorter to fit ${T.maxHmm} mm, the tallest ${VENUES[T.venue].name} allows`);
        return true;
      }
      if (sc.height * k > T.maxH + 1) fig.openDrawn.set('target-height', `${Math.round(sc.height * k / MM_PX)} mm tall: more than the ${T.maxHmm} mm ${VENUES[T.venue].name} allows`);
      return false;
    };
    const stamp = (v) => { if (T) { let w = T.w; try { const p = v.padding(); w = (v._viewWidth != null ? v._viewWidth : v.width()) + p.left + p.right; } catch { /* as asked */ } v._rbTarget = { ...T, k: T.w / w }; } return v; };
    Object.assign(fig, build(null));
    if (opts && opts.check === false) return stamp(await draw(fig));
    runChecks(fig, 'spec');
    let view = null;
    const LAST = T ? 7 : simplePanels ? 6 : 4;
    try {
      for (let pass = 0; ; pass++) {
        view = await draw(fig);
        fig.again = false; fig.openDrawn.clear();
        const scene = sceneTexts(view);
        // (panels are not Vega-Lite's fit-x: the figure is brought to the width it has by drawing its plots narrower or wider)
        if (pass < LAST && (T ? fitTarget(scene) : simplePanels && fitWidth(scene, fig.width))) { fig.again = true; fig.rebuild = true; } else runChecks(fig, 'drawn', scene);
        if (!fig.again) break;
        view.finalize(); view = null;
        if (container) container.replaceChildren();
        if (fig.rebuild) { fig.rebuild = false; Object.assign(fig, build(fig.hints)); for (const r of fig.repairs) r(fig); }
        if (pass >= LAST) { view = await draw(fig); break; }  // (the last repair drawn, not checked again)
      }
    } catch (e) {
      // a repair that broke the chart is undone: the chart as it was built, unchecked
      if (!fig.tried.size) throw e;
      if (window.console) console.warn('figure check: a repair failed, the chart is drawn without it:', e);
      if (view) view.finalize();
      if (container) container.replaceChildren();
      view = await draw(build(null));
      view._rbCheck = { fixed: [], open: [] };
      return stamp(view);
    }
    view._rbCheck = fig.report();
    return stamp(view);
  }

  // ---------------------------------------------------------------- hover tooltips (one for the page)
  let tipEl = null;
  function tooltipHandler(handler, event, item, value) {
    if (!tipEl) {
      tipEl = document.createElement('div');
      tipEl.className = 'rb-figtip';
      tipEl.setAttribute('role', 'tooltip');
      document.body.appendChild(tipEl);
    }
    if (value == null || value === '' || !event) { tipEl.hidden = true; return; }
    const rows = typeof value === 'object' ? Object.entries(value) : [['', value]];
    tipEl.replaceChildren(...rows.filter(([k]) => !String(k).startsWith('_')).slice(0, 8).map(([k, v]) => {
      const r = document.createElement('div');
      if (k) { const b = document.createElement('span'); b.className = 'k'; b.textContent = k; r.append(b); }
      const val = document.createElement('span'); val.className = 'v';
      val.textContent = typeof v === 'number' ? (Math.abs(v) >= 1e4 || (Math.abs(v) > 0 && Math.abs(v) < 1e-3) ? v.toPrecision(4) : String(+v.toPrecision(6))) : String(v);
      r.append(val);
      return r;
    }));
    tipEl.hidden = false;
    const pad = 14, w = tipEl.offsetWidth, h = tipEl.offsetHeight;
    let x = event.clientX + pad, y = event.clientY + pad;
    if (x + w > window.innerWidth - 8) x = event.clientX - w - pad;
    if (y + h > window.innerHeight - 8) y = event.clientY - h - pad;
    tipEl.style.left = `${Math.max(4, x)}px`; tipEl.style.top = `${Math.max(4, y)}px`;
  }
  document.addEventListener('scroll', () => { if (tipEl) tipEl.hidden = true; }, { passive: true, capture: true });

  // ---------------------------------------------------------------- simple maths in labels (T_e, n_i, \alpha)
  const GREEK = { alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', varepsilon: 'ε', zeta: 'ζ', eta: 'η', theta: 'θ',
    iota: 'ι', kappa: 'κ', lambda: 'λ', mu: 'μ', nu: 'ν', xi: 'ξ', pi: 'π', rho: 'ρ', sigma: 'σ', tau: 'τ', phi: 'φ', varphi: 'φ',
    chi: 'χ', psi: 'ψ', omega: 'ω', Gamma: 'Γ', Delta: 'Δ', Theta: 'Θ', Lambda: 'Λ', Xi: 'Ξ', Pi: 'Π', Sigma: 'Σ', Phi: 'Φ',
    Psi: 'Ψ', Omega: 'Ω', cdot: '·', times: '×', pm: '±', approx: '≈', sim: '~', le: '≤', leq: '≤', ge: '≥', geq: '≥', ne: '≠',
    neq: '≠', to: '→', rightarrow: '→', leftarrow: '←', infty: '∞', partial: '∂', nabla: '∇', propto: '∝', degree: '°', circ: '°',
    langle: '⟨', rangle: '⟩', hbar: 'ħ', ell: 'ℓ', sum: 'Σ', int: '∫', sqrt: '√' };
  const SUB = '\u0001', SUP = '\u0002', END = '\u0003';
  /** A label with simple TeX turned into text (Greek letters, symbols) and marked sub/superscripts. */
  function texLite(s) {
    let t = String(s == null ? '' : s);
    const math = (m) => m
      .replace(/\\(?:mathrm|text|mathbf|mathit|operatorname)\{([^}]*)\}/g, '$1')
      .replace(/\\frac\{([^}]*)\}\{([^}]*)\}/g, '$1/$2')
      .replace(/\\sqrt\{([^}]*)\}/g, '√($1)')
      .replace(/\\([A-Za-z]+)/g, (x, w) => (GREEK[w] !== undefined ? GREEK[w] : w))
      .replace(/_\{([^}]*)\}|_([A-Za-z0-9])/g, (x, a, b) => SUB + (a || b) + END)
      .replace(/\^\{([^}]*)\}|\^([A-Za-z0-9+\-−])/g, (x, a, b) => SUP + (a || b) + END)
      .replace(/[{}]/g, '');
    t = t.replace(/\$\$?([^$]+)\$\$?/g, (x, m) => math(m));
    t = t.replace(/\\([A-Za-z]+)/g, (x, w) => (GREEK[w] !== undefined ? GREEK[w] : x));
    // outside $...$: only the unmistakable kind (one letter, then _ or ^ and a short index): T_e, n_i, x^2, cm^-3
    // (a Greek letter counts as a letter, and a bracket can carry one too: ν_iz, <σv>_iz; and a derivative's d: dσ_j)
    t = t.replace(/(?<![A-Za-z0-9α-ωΑ-Ω])((?:[d∂](?=[α-ωΑ-Ω]))?[A-Za-zα-ωΑ-Ω])_(\{[^}]{1,6}\}|[A-Za-z0-9]{1,3})(?![A-Za-z0-9_])/g, (x, a, b) => a + SUB + b.replace(/[{}]/g, '') + END);
    t = t.replace(/([)\]>])_(\{[^}]{1,6}\}|[A-Za-z0-9]{1,3})(?![A-Za-z0-9_])/g, (x, a, b) => a + SUB + b.replace(/[{}]/g, '') + END);
    t = t.replace(/([A-Za-z0-9)])\^(\{[^}]{1,6}\}|[-−+]?[0-9]{1,2}|[A-Za-z])(?![A-Za-z0-9])/g, (x, a, b) => a + SUP + b.replace(/[{}]/g, '') + END);
    return t;
  }
  const plainOf = (s) => String(s).replace(/[\u0001\u0002\u0003]/g, '');
  // A diagram's label keeps its maths between dollar signs as written: the finished diagram's maths is typeset
  // (static/figmath.js, in diagramText). Measured, and wrapped, as the simple version of it (one formula is one word).
  const MATH_RUN = /\$[^$\n]+\$/g;
  function labelText(s) {
    if (!window.RBFigMath) return texLite(s);
    const keep = [];
    const t = texLite(String(s == null ? '' : s).replace(MATH_RUN, (m) => { keep.push(m); return `\u0004${keep.length - 1}\u0004`; }));
    return t.replace(/\u0004(\d+)\u0004/g, (x, i) => keep[+i]);
  }
  const mathWidthText = (s) => String(s).replace(MATH_RUN, (m) => plainOf(texLite(m)));

  // ---------------------------------------------------------------- ```diagram (a JSON graph, laid out by ELK)
  const SHAPES = new Set(['box', 'round', 'diamond', 'circle', 'note', 'data', 'database', 'start', 'end', 'pill', 'hexagon']);
  const SHAPE_FIX = { rect: 'box', rectangle: 'box', process: 'box', rounded: 'round', stadium: 'pill', decision: 'diamond',
    rhombus: 'diamond', cylinder: 'database', db: 'database', storage: 'database', parallelogram: 'data', input: 'data',
    output: 'data', ellipse: 'circle', oval: 'round', terminal: 'pill', document: 'note', doc: 'note', hex: 'hexagon' };
  function normalizeDiagram(d) {
    if (Array.isArray(d)) d = { nodes: d };
    if (!d.nodes && Array.isArray(d.steps)) d.nodes = d.steps;
    if (!d.edges && Array.isArray(d.links)) d.edges = d.links;
    if (!d.edges && Array.isArray(d.connections)) d.edges = d.connections;
    if (Array.isArray(d.nodes)) {
      d.nodes = d.nodes.map((n, i) => (typeof n === 'string' ? { id: n, label: n } : n && n.id === undefined && (n.label || n.name) ? { ...n, id: n.name || n.label || `n${i}` } : n));
      for (const n of d.nodes) {
        if (n && n.label === undefined && n.name !== undefined) n.label = n.name;
        if (n && n.shape && !SHAPES.has(n.shape) && SHAPE_FIX[String(n.shape).toLowerCase()]) n.shape = SHAPE_FIX[String(n.shape).toLowerCase()];
        if (n && n.sublabel !== undefined && n.sub === undefined) n.sub = n.sublabel;
        if (n && n.subtitle !== undefined && n.sub === undefined) n.sub = n.subtitle;
        if (n && n.description !== undefined && n.sub === undefined && String(n.description).length < 60) n.sub = n.description;
      }
    }
    if (Array.isArray(d.edges)) {
      d.edges = d.edges.map((e) => (Array.isArray(e) ? { from: e[0], to: e[1], label: e[2] } : e && e.from === undefined && e.source !== undefined ? { ...e, from: e.source, to: e.target } : e));
    }
    // a group with the same id as a node (a small model names the "Data" group and a "Data" node alike): the group
    // gets its own id, and nodes that belong to it follow
    if (Array.isArray(d.groups) && Array.isArray(d.nodes)) {
      const nodeIds = new Set(d.nodes.filter(Boolean).map((n) => String(n.id)));
      for (const g of d.groups) {
        if (!g || !nodeIds.has(String(g.id))) continue;
        const old = String(g.id), nu = old + ' (group)';
        g.id = nu;
        // every node in it follows, the namesake node too (it was left in a group that no longer existed, and the
        // diagram failed: "node wv is in group wv, which isn't in groups")
        for (const n of d.nodes) if (n && n.group !== undefined && String(n.group) === old) n.group = nu;
      }
    }
    // nodes listed inside a group ({"groups": [{"id", "label", "nodes": [...]}]}) as well as the other way round
    if (Array.isArray(d.groups)) {
      for (const g of d.groups) {
        const ms = g && (g.nodes || g.members || g.children);
        if (Array.isArray(ms)) for (const m of ms) { const n = d.nodes && d.nodes.find((x) => x && String(x.id) === String(typeof m === 'object' ? m.id : m)); if (n && n.group === undefined) n.group = g.id; }
      }
    }
    return d;
  }
  /** A diagram's structure, mended rather than refused: a slip in how the parts refer to each other is the
   *  commonest mistake (a node in a group that was never declared, an edge to a node never listed, the same id
   *  twice) and the intent is plain, so the diagram draws as meant. Only a diagram with nothing in it fails. */
  function healDiagram(d) {
    const title = (id) => { const s = String(id).replace(/[_-]+/g, ' ').trim(); return s.charAt(0).toUpperCase() + s.slice(1); };
    const nodes = [], byId = new Map();
    let k = 0;
    for (const raw of d.nodes) {
      if (!raw || typeof raw !== 'object') continue;
      const n = { ...raw };
      if (n.id === undefined || n.id === null || n.id === '') n.id = n.label ? String(n.label) : `n${++k}`;
      n.id = String(n.id);
      if (n.shape && !SHAPES.has(n.shape)) delete n.shape;  // an unknown shape: the default box
      const seen = byId.get(n.id);
      if (seen) { for (const [key, v] of Object.entries(n)) if (seen[key] === undefined) seen[key] = v; continue; }  // the same id twice: one node
      byId.set(n.id, n); nodes.push(n);
    }
    const groups = (Array.isArray(d.groups) ? d.groups : []).filter((g) => g && g.id !== undefined && g.id !== null).map((g) => ({ ...g, id: String(g.id) }));
    const gids = new Set(groups.map((g) => g.id));
    for (const n of nodes) {
      if (n.group === undefined || n.group === null || n.group === '') { delete n.group; continue; }
      n.group = String(n.group);
      if (byId.has(n.group) && !gids.has(n.group)) n.group += ' (group)';  // a group named like a node
      if (!gids.has(n.group)) { groups.push({ id: n.group, label: title(n.group.replace(/ \(group\)$/, '')) }); gids.add(n.group); }  // never declared: made
    }
    const edges = [];
    for (const e of Array.isArray(d.edges) ? d.edges : []) {
      if (!e || e.from === undefined || e.to === undefined || e.from === null || e.to === null) continue;
      const ends = [String(e.from), String(e.to)];
      for (const id of ends) if (!byId.has(id)) { const n = { id, label: title(id) }; byId.set(id, n); nodes.push(n); }  // an edge to a node never listed: the node
      edges.push({ ...e, from: ends[0], to: ends[1] });
    }
    d.nodes = nodes; d.edges = edges;
    if (groups.length) d.groups = groups; else delete d.groups;
    return d;
  }
  function checkDiagram(d) {
    if (!d || typeof d !== 'object' || Array.isArray(d)) throw new Error('a diagram must be one JSON object with "nodes" and "edges"');
    if (!Array.isArray(d.nodes) || !d.nodes.some((n) => n && typeof n === 'object')) throw new Error('the diagram has no "nodes": add "nodes": [{"id": "a", "label": "..."}]');
    healDiagram(d);
  }

  // icons, 20x20, drawn with strokes in the node's colour (made for this app)
  const ICONS = {
    database: 'M4 5c0-1.4 2.7-2.5 6-2.5s6 1.1 6 2.5-2.7 2.5-6 2.5S4 6.4 4 5zm0 0v10c0 1.4 2.7 2.5 6 2.5s6-1.1 6-2.5V5M4 10c0 1.4 2.7 2.5 6 2.5s6-1.1 6-2.5',
    gear: 'M10 7a3 3 0 1 0 0 6 3 3 0 0 0 0-6zm0-4.5v2.2m0 10.6v2.2M2.5 10h2.2m10.6 0h2.2M4.7 4.7l1.6 1.6m7.4 7.4 1.6 1.6m0-10.6-1.6 1.6m-7.4 7.4-1.6 1.6',
    chart: 'M3 16.5h14M5.5 14V9.5m4 4.5V5.5m4 8.5v-6',
    doc: 'M5.5 2.5h6l3.5 3.5v11.5h-9.5zM11.5 2.5V6H15M8 10h5M8 13h5',
    person: 'M10 9.5a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM4 17c.8-3.2 3.2-5 6-5s5.2 1.8 6 5',
    sensor: 'M10 11.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM6.5 6.5a5 5 0 0 0 0 7m7-7a5 5 0 0 1 0 7M4 4a8.5 8.5 0 0 0 0 12m12-12a8.5 8.5 0 0 1 0 12',
    model: 'M4.5 6a1.5 1.5 0 1 0 0-.1M4.5 14a1.5 1.5 0 1 0 0-.1M10 3.5a1.5 1.5 0 1 0 0-.1M10 10a1.5 1.5 0 1 0 0-.1M10 16.5a1.5 1.5 0 1 0 0-.1M15.5 10a1.5 1.5 0 1 0 0-.1M6 6l2.6-1.6M6 6.6l2.7 2.6M6 13.4l2.7-2.6M6 14l2.6 1.6M11.5 4.6l2.8 4.3M11.5 10h2.5M11.5 15.4l2.8-4.3',
    cpu: 'M6 6h8v8H6zM8.5 8.5h3v3h-3zM8 3v3m4-3v3M8 14v3m4-3v3M3 8h3m-3 4h3m8-4h3m-3 4h3',
    flask: 'M8 2.5h4M8.5 2.5v5L4 15.5c-.5 1 .2 2 1.3 2h9.4c1.1 0 1.8-1 1.3-2l-4.5-8v-5M6 12h8',
    sliders: 'M4 5h12M4 10h12M4 15h12M7 3.5v3m6 2v3M9 13.5v3',
    target: 'M10 17.5a7.5 7.5 0 1 0 0-15 7.5 7.5 0 0 0 0 15zm0-4a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zm0-3.4v-.2',
    cloud: 'M6 15.5h8.5a3.5 3.5 0 0 0 .4-7A5 5 0 0 0 5.2 9 3.3 3.3 0 0 0 6 15.5z',
    check: 'M4 10.5l4 4 8-9',
    alert: 'M10 3l8 14H2zM10 8.5v4m0 2.2v.1',
    bolt: 'M11 2.5 4.5 11h5l-1 6.5L15.5 9h-5z',
    clock: 'M10 17.5a7.5 7.5 0 1 0 0-15 7.5 7.5 0 0 0 0 15zM10 6v4l2.5 2',
    atom: 'M10 11a1 1 0 1 0 0-2 1 1 0 0 0 0 2zM10 17.5c1.9 0 3.5-3.4 3.5-7.5S11.9 2.5 10 2.5 6.5 5.9 6.5 10s1.6 7.5 3.5 7.5zM3.5 6.3c1-1.6 4.7-1.3 8.2.7s5.8 5.2 4.8 6.8-4.7 1.3-8.2-.7S2.5 7.9 3.5 6.3z',
    wave: 'M2.5 10c1.2-3 2.5-3 3.7 0s2.5 3 3.8 0 2.5-3 3.7 0 2.5 3 3.8 0',
    code: 'M7 6 3 10l4 4m6-8 4 4-4 4m-2-10-2 12',
    folder: 'M2.5 5.5h5l1.5 2h8.5v9h-15z',
    filter: 'M3 4h14l-5.5 6.5V16l-3 1.5v-7z',
  };
  const ICON_WORDS = [
    [/\b(data ?base|dataset|data set|database|archive|records|repository|library|store|storage|catalog)/i, 'database'],
    [/\b(simulat|pic\b|cfd|solver|monte carlo|numerical|kinetic code|code run)/i, 'cpu'],
    [/\b(neural|network|deep|machine learning|\bml\b|surrogate|regress|classif|transformer|train)/i, 'model'],
    [/\b(sensor|probe|measur|diagnos|camera|detector|spectrom|oscilloscope|acquisition|instrument)/i, 'sensor'],
    [/\b(filter|denois|smooth)/i, 'filter'],
    [/\b(fit|fitting|process|transform|extract|clean|comput|calculat|analy|estimat|feature|preprocess|pipeline|integrat)/i, 'gear'],
    [/\b(compar|plot|chart|visuali|result|evaluat|metric|valid|benchmark|score)/i, 'chart'],
    [/\b(paper|report|document|publish|manuscript|write|notes?\b|reference)/i, 'doc'],
    [/\b(user|person|operator|student|team|researcher|people|reviewer|human)/i, 'person'],
    [/\b(optimi|design|tune|tuning|target|objective|goal)/i, 'target'],
    [/\b(control|real-time|realtime|controller|feedback|actuat|setting)/i, 'sliders'],
    [/\b(uncertain|risk|error|warning|fail|instab)/i, 'alert'],
    [/\b(experiment|lab\b|laboratory|test|chamber|sample)/i, 'flask'],
    [/\b(ion|electron|neutral|plasma|atom|particle|molecul|collision|ioniz)/i, 'atom'],
    [/\b(oscillat|wave|frequency|mode|spectrum|signal|vibrat)/i, 'wave'],
    [/\b(power|energy|voltage|current|discharge|field|accelerat|thrust)/i, 'bolt'],
    [/\b(time|delay|period|schedule|cycle)/i, 'clock'],
    [/\b(cloud|server|deploy|api|service)/i, 'cloud'],
    [/\b(code|script|software|program|implement)/i, 'code'],
    [/\b(done|success|accept|pass|ok\b|output|final)/i, 'check'],
  ];
  function iconFor(n) {
    if (n.icon === false || n.icon === 'none') return null;
    if (n.icon && ICONS[n.icon]) return n.icon;
    const text = `${n.label || ''} ${n.sub || ''}`;
    for (const [re, ic] of ICON_WORDS) if (re.test(text)) return ic;
    return null;
  }

  let measureCtx = null;
  const NF = 13, NL = 17, SF = 11.5, SL = 15;  // label and subtitle font sizes and line heights
  /* The scientific anatomy (the Paper and Minimal looks, static/looks.js "anatomy"), after journal
   * practice for schematics (scratchpad notes: Nature, IEEE, Cell; ISO 5807 shapes): one sans in a regular weight,
   * one thin line weight for boxes and connectors, square corners, white boxes with a dark outline, small filled
   * arrowheads, straight or orthogonal connectors with square corners, groups as a thin frame or a light band with a
   * plain label, edge labels as plain text on a knockout, emphasis by a heavier line (one muted accent at most), no
   * icons, shadows or tints, equal box widths, compact spacing, variables in italics. Sizes are px at the diagram's
   * natural size (about 7 to 8 pt when exported at a journal column's width).
   * Presentation and Expressive keep the coloured anatomy: tinted cards, each group in its own colour, rounded
   * corners. Presentation had this one too from 2.7.0 (white boxes with a black outline, grey group bands), and the
   * owner's diagrams lost their colour with it ("this is visually unappealing", "they used to be very good",
   * 2026-12-15): it is for a paper, not for a talk. Expressive adds icons, a filled key step, and its own heavy
   * type (the charts' Expressive face), so the two are still told apart at a glance. */
  // Paper small Arial in black, hairlines, dashed group frames, tight; Minimal grey hairlines, no fills, thin solid
  // frames, its one accent only on the emphasised step.
  const SCI = {
    paper: { label: [11.5, 400], sub: [10.5, 400], edge: [10.5, 400], group: [11, 500], line: 0.9, emph: 1.8, arrow: 6,
      band: false, accent: false, space: 0.72, font: 'Arial, Helvetica, sans-serif', ink: '#000000' },
    minimal: { label: [12.5, 400], sub: [11, 400], edge: [11, 400], group: [11.5, 400], line: 0.75, emph: 1.6, arrow: 6,
      band: false, frame: 'dotted', accent: true, accentFill: 0, space: 0.85, font: FONT, ink: '#4A4E52' },
  };
  const sciOf = (t) => (t && t.sci && SCI[t.sci]) || null;
  /** The anatomy's colours from the theme (light or dark): outline, connectors, band, accent. */
  function sciInk(t) {
    const S = sciOf(t);
    const line = t.dark ? '#C9CDD0' : (S && S.ink) || '#2B2F33';
    return { line, soft: t.dark ? '#8A9096' : '#6B7177', band: mix(t.ink, t.card, t.dark ? 0.07 : 0.045),
      frame: mix(t.ink, t.card, t.dark ? 0.35 : 0.4), accent: t.cat[0] };
  }
  // the smallest text a diagram draws is 11 px (edge labels); fitted to the chat it is scaled down no further than
  // 10 px on screen (D3's pathway came out at 6 px), and past that it is shown as an overview to open larger
  const SMALLEST_TEXT = 11, READ_MIN = 10 / SMALLEST_TEXT;
  // the type a diagram is measured in: its style's font and text size (static/figedit.js), set at the start of each
  // part that measures (each runs without a break, so two diagrams drawn at once never mix theirs)
  const TXT0 = { font: FONT, k: 1, sci: null, w: 600, lead: 1 };
  // (Expressive's face as CHART_LOOKS has it, quoted to sit inside an SVG attribute)
  const XP_FONT = "'Avenir Next', Avenir, 'Segoe UI', system-ui, sans-serif";
  let TXT = TXT0;
  const txtOf = (d) => (d && (d._font || d._fk || d._sci) ? { font: d._font || FONT, k: d._fk || 1, sci: d._sci ? SCI[d._sci] : null, w: d._heavy ? 800 : 600, lead: d._heavy ? 1.1 : 1 } : TXT0);
  function measure(text, size, weight) {
    measureCtx = measureCtx || document.createElement('canvas').getContext('2d');
    measureCtx.font = `${weight || 400} ${size}px ${TXT.font}`;
    // a sub/superscript is drawn smaller
    let w = 0;
    let small = false;
    for (const part of mathWidthText(text).split(/([\u0001\u0002\u0003])/)) {
      if (part === SUB || part === SUP) { small = true; continue; }
      if (part === END) { small = false; continue; }
      w += measureCtx.measureText(part).width * (small ? 0.75 : 1);
    }
    return w;
  }
  function wrap(text, max, size = NF, weight = 600, lh = NL) {
    if (TXT.k !== 1) { size = +(size * TXT.k).toFixed(2); lh = +(lh * TXT.k).toFixed(2); max *= TXT.k; }
    if (TXT.lead !== 1) lh = +(lh * TXT.lead).toFixed(2);  // Expressive's face stands taller in its line: more leading
    const lines = [];
    for (const para of String(text == null ? '' : text).split(/\n|<br\s*\/?>/i)) {
      let cur = '';
      for (const w of para.match(/(?:\$[^$\n]+\$|[^\s$]+|\$)+/g) || []) {
        const next = cur ? cur + ' ' + w : w;
        if (cur && measure(next, size, weight) > max) { lines.push(cur); cur = w; } else cur = next;
      }
      lines.push(cur);
    }
    const width = Math.max(0, ...lines.map((l) => measure(l, size, weight)));
    return { lines, width, height: lines.length * lh, size, weight, lh };
  }
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  /** One line of a label as SVG tspans, its sub and superscripts lowered and raised. */
  function spans(line, size, ital) {
    let out = '', shift = 0;
    const parts = String(line).split(/([\u0001\u0002\u0003])/);
    for (let i = 0; i < parts.length; i++) {
      const part = parts[i];
      // a variable before its index (E_0, T_e, n_i) in italics, as mathematics is set (the scientific anatomy)
      const v = ital && parts[i + 1] === SUB ? /(^|[^A-Za-z])([A-Za-z])$/.exec(part) : null;
      if (v) { out += esc(part.slice(0, part.length - 1)) + `<tspan font-style="italic">${esc(v[2])}</tspan>`; continue; }
      if (part === SUB) { out += `<tspan dy="${(size * 0.28).toFixed(1)}" font-size="${(size * 0.75).toFixed(1)}">`; shift = size * 0.28; continue; }
      if (part === SUP) { out += `<tspan dy="${(-size * 0.4).toFixed(1)}" font-size="${(size * 0.75).toFixed(1)}">`; shift = -size * 0.4; continue; }
      if (part === END) { out += `</tspan><tspan dy="${(-shift).toFixed(1)}">\u200B</tspan>`; shift = 0; continue; }
      out += esc(part);
    }
    return out;
  }
  function textBlock(x, y, tl, color, t, anchor = 'middle') {
    return tl.lines.map((l, i) => `<text x="${x.toFixed(1)}" y="${(y + i * tl.lh).toFixed(1)}" text-anchor="${anchor}" font-family="${t.font}" font-size="${tl.size}" font-weight="${tl.weight}" fill="${color}">${spans(l, tl.size, !!sciOf(t))}</text>`).join('');
  }
  /** a colour mixed with the background: tints for fills */
  function mix(hex, bg, a) {
    const p = (h) => { h = h.replace('#', ''); if (h.length === 3) h = h.split('').map((c) => c + c).join(''); return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)); };
    const c = p(hex), b = p(bg);
    return '#' + c.map((v, i) => Math.round(v * a + b[i] * (1 - a)).toString(16).padStart(2, '0')).join('');
  }

  /** Roles, shapes and colours the model didn't give, inferred from the graph: a question is a decision, a node
   *  nothing leads into starts the flow, one that leads nowhere ends it. */
  function enrich(d) {
    const ins = new Map(), outs = new Map();
    for (const e of d.edges || []) { outs.set(String(e.from), (outs.get(String(e.from)) || 0) + 1); ins.set(String(e.to), (ins.get(String(e.to)) || 0) + 1); }
    const nodes = d.nodes.map((n) => {
      const m = { ...n, _label: labelText(n.label != null ? n.label : n.id), _sub: n.sub != null && n.sub !== '' ? labelText(n.sub) : '' };
      if (!m.shape) {
        const lab = String(n.label || '');
        if (/\?\s*$/.test(lab) || /^(is|are|does|do|can|should|if|whether)\b/i.test(lab)) m.shape = 'diamond';
        else if (/\b(data ?base|dataset|archive|repository|storage)\b/i.test(lab)) m.shape = 'database';
      }
      m._icon = m.shape === 'diamond' ? null : iconFor(n);
      m._role = !ins.get(String(n.id)) && outs.get(String(n.id)) ? 'start' : !outs.get(String(n.id)) && ins.get(String(n.id)) ? 'end' : 'mid';
      return m;
    });
    return { ...d, nodes };
  }

  /** A cycle (every node has one way in and one way out, all in one loop): drawn as a ring, which is what it is. */
  function isCycle(d) {
    if (d.layout === 'cycle' || d.layout === 'ring' || d.layout === 'circle') return true;
    if (d.layout || !d.edges || d.nodes.length < 3 || d.nodes.length > 9 || d.edges.length !== d.nodes.length) return false;
    const next = new Map();
    for (const e of d.edges) { if (next.has(String(e.from))) return false; next.set(String(e.from), String(e.to)); }
    let cur = String(d.nodes[0].id), seen = 0;
    const visited = new Set();
    while (!visited.has(cur)) { visited.add(cur); cur = next.get(cur); seen++; if (cur === undefined) return false; }
    return seen === d.nodes.length && cur === String(d.nodes[0].id);
  }
  /** The ring order: following the edges from the first node. */
  function ringOrder(d) {
    const next = new Map(d.edges.map((e) => [String(e.from), String(e.to)]));
    const byId = new Map(d.nodes.map((n) => [String(n.id), n]));
    const out = [], seen = new Set();
    let cur = String(d.nodes[0].id);
    while (cur !== undefined && !seen.has(cur) && byId.has(cur)) { out.push(byId.get(cur)); seen.add(cur); cur = next.get(cur); }
    for (const n of d.nodes) if (!seen.has(String(n.id))) out.push(n);
    return out;
  }

  function nodeBox(n, narrow) {
    const shape = n.shape || 'box';
    const iconW = n._icon ? 26 : 0;
    // narrow (a ring or a loop) and compact (a layered diagram in the narrow chat) keep each node's text narrower
    const compact = narrow === 'compact';
    const S = TXT.sci;  // the scientific anatomy: regular weight, tighter padding
    const max = (shape === 'diamond' ? 130 : compact ? 112 : narrow ? 128 : 176) * (S ? Math.max(1, S.label[0] / 13) : 1);
    const tl = S ? wrap(n._label, max, S.label[0], S.label[1], Math.round(S.label[0] * 1.3)) : wrap(n._label, max, NF, TXT.w, NL);
    const sl = n._sub ? (S ? wrap(n._sub, Math.max(max, tl.width), S.sub[0], S.sub[1], Math.round(S.sub[0] * 1.3)) : wrap(n._sub, Math.max(max, tl.width), SF, 400, SL)) : null;
    const textW = Math.max(tl.width, sl ? sl.width : 0), textH = tl.height + (sl ? sl.height + (S ? 2 : 3) : 0);
    let w = S ? Math.max(compact ? 84 : 100, textW + (compact ? 20 : 24) + iconW) : Math.max(compact ? 96 : 118, textW + (compact ? 26 : 32) + iconW);
    let h = S ? Math.max(compact ? 32 : 36, textH + (compact ? 14 : 16)) : Math.max(compact ? 40 : 44, textH + (compact ? 18 : 22));
    if (shape === 'diamond') { w = Math.max(120, textW * 1.55 + 34); h = Math.max(70, textH * 1.75 + 26); }
    if (shape === 'circle') { const s = Math.max(w * 0.86, h, 64); w = s; h = s; }
    if (shape === 'database') h += 12;
    return { w, h, tl, sl, iconW };
  }

  async function layoutDiagram(d) {
    await loadElk();
    TXT = txtOf(d);
    const S = TXT.sci;
    const sp = (v) => String(Math.round(v * (d._space || 1) * (S ? S.space : 1)));
    const dir = { right: 'RIGHT', left: 'LEFT', down: 'DOWN', up: 'UP', lr: 'RIGHT', td: 'DOWN', tb: 'DOWN' }[String(d.direction || 'down').toLowerCase()] || 'DOWN';
    // compact (a narrow chat): narrower text in each node and tighter spacing, so the diagram is readable in the room
    // instead of a shrunken overview
    const c = !!d._compact, vertical = dir === 'DOWN' || dir === 'UP';
    const mk = (n) => {
      const b = nodeBox(n, c ? 'compact' : false);
      return { id: String(n.id), width: b.w, height: b.h, _n: n, _b: b };
    };
    // the scientific anatomy: boxes of one width (and height) where their sizes are close, as a drawn schematic has
    const evenOut = (nodes) => {
      if (!S) return nodes;
      const boxy = nodes.filter((k) => !['diamond', 'circle'].includes(k._n.shape || 'box'));
      if (boxy.length < 2) return nodes;
      const ws = boxy.map((k) => k.width).sort((a, b) => a - b), hs = boxy.map((k) => k.height).sort((a, b) => a - b);
      const med = ws[Math.floor(ws.length / 2)], wMax = ws[ws.length - 1], hMed = hs[Math.floor(hs.length / 2)];
      const wTo = wMax <= med * 1.45 ? wMax : med;
      for (const k of boxy) { k.width = Math.max(k.width, wTo); if (k.height < hMed) k.height = hMed; k._b = { ...k._b, w: k.width, h: k.height }; }
      return nodes;
    };
    // a group is at least as wide as its title (wrapped past 240), and its top padding is the title's height, so a
    // long title never wraps onto the nodes below it
    const groups = (Array.isArray(d.groups) ? d.groups : []).map((g) => {
      const gl = S ? wrap(labelText(g.label != null ? g.label : g.id), c ? 200 : 240, S.group[0], S.group[1], Math.round(S.group[0] * 1.3))
        : wrap(labelText(g.label != null ? g.label : g.id), c ? 200 : 240, 11.5, 700, 15);
      const top = S ? Math.ceil(7 + gl.height + (c ? 9 : 12)) : Math.ceil(9 + gl.height + 6 + (c ? 10 : 14)), side = S ? (c ? 10 : 14) : c ? 12 : 18;
      return { id: String(g.id), _g: g, children: [], layoutOptions: { 'elk.padding': `[top=${top},left=${side},bottom=${side},right=${side}]`,
        // ELK reads a group's minimum size transposed in a top-down or bottom-up layout (measured: (300,80) came out
        // 124 wide and 300 tall), so it is given (height,width) there
        'elk.nodeSize.constraints': 'MINIMUM_SIZE', 'elk.nodeSize.minimum': vertical ? `(${top + 30},${Math.ceil(gl.width + 40)})` : `(${Math.ceil(gl.width + 40)},${top + 30})` } };
    });
    const byGroup = new Map(groups.map((g) => [g.id, g]));
    const top = [];
    for (const n of d.nodes) {
      const node = mk(n);
      if (n.group === undefined || n.group === null || !byGroup.has(String(n.group))) { top.push(node); continue; }
      const g = byGroup.get(String(n.group));
      if (!top.includes(g)) top.push(g);
      g.children.push(node);
    }
    evenOut([...top.filter((x) => !x._g), ...groups.flatMap((g) => g.children)]);
    // a group with nothing in it says nothing: left out (a small model declares groups it never fills)
    const edges = (d.edges || []).map((e, i) => {
      const edge = { id: 'e' + i, sources: [String(e.from)], targets: [String(e.to)], _e: e };
      if (e.label) {
        const t = S ? wrap(labelText(e.label), (c ? 112 : 150) * Math.max(1, S.edge[0] / 11), S.edge[0], S.edge[1], Math.round(S.edge[0] * 1.25)) : wrap(labelText(e.label), c ? 112 : 150, 11, 500, 14);
        edge.labels = [{ text: String(e.label), width: t.width + (S ? 6 : 14), height: t.height + (S ? 2 : 6), _t: t }];
      }
      return edge;
    });
    const graph = { id: 'root', children: top, edges, layoutOptions: {
      'elk.algorithm': 'layered', 'elk.direction': dir, 'elk.edgeRouting': d._route === 'straight' ? 'POLYLINE' : 'ORTHOGONAL',
      'elk.hierarchyHandling': 'INCLUDE_CHILDREN', 'elk.layered.spacing.nodeNodeBetweenLayers': sp(c ? 36 : 52),
      'elk.spacing.nodeNode': sp(c ? 18 : 34), 'elk.spacing.edgeLabel': '6', 'elk.layered.nodePlacement.strategy': 'BRANDES_KOEPF',
      'elk.edgeLabels.inline': 'false', 'elk.spacing.edgeNode': sp(c ? 14 : 22), 'elk.spacing.edgeEdge': sp(c ? 10 : 14),
      'elk.layered.spacing.edgeNodeBetweenLayers': sp(c ? 14 : 22), 'elk.spacing.componentComponent': sp(c ? 24 : 40),
      // a loop back ("no, try again") is drawn as the loop, not as the first step: the order the nodes and
      // edges were written in is the order of the flow
      'elk.layered.cycleBreaking.strategy': 'MODEL_ORDER', 'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
      // every edge's points (and its labels) in the diagram's own coordinates, wherever ELK keeps the edge
      'elk.json.edgeCoords': 'ROOT',
      // asked to wrap (a long chain in a room too narrow for it): its layers break into side-by-side bands
      ...(d._wrap ? { 'elk.layered.wrapping.strategy': 'MULTI_EDGE', 'elk.aspectRatio': String(d._wrap),
        'elk.layered.wrapping.additionalEdgeSpacing': '18', 'elk.layered.wrapping.correctionFactor': '1.2' } : {}),
      ...(d._elk || {}) } };
    const elk = new window.ELK();
    try { return await elk.layout(graph); } catch (e) { throw new Error(`the diagram couldn't be laid out: ${e.message || e}`); }
  }

  /** an orthogonal route with its corners rounded */
  function roundedPath(pts, r = 9) {
    if (pts.length < 2) return '';
    let d = `M${pts[0].x.toFixed(1)},${pts[0].y.toFixed(1)}`;
    for (let i = 1; i < pts.length - 1; i++) {
      const p = pts[i - 1], c = pts[i], n = pts[i + 1];
      const d1 = Math.hypot(c.x - p.x, c.y - p.y), d2 = Math.hypot(n.x - c.x, n.y - c.y);
      const k = Math.min(r, d1 / 2, d2 / 2);
      const a = { x: c.x - ((c.x - p.x) / (d1 || 1)) * k, y: c.y - ((c.y - p.y) / (d1 || 1)) * k };
      const b = { x: c.x + ((n.x - c.x) / (d2 || 1)) * k, y: c.y + ((n.y - c.y) / (d2 || 1)) * k };
      d += ` L${a.x.toFixed(1)},${a.y.toFixed(1)} Q${c.x.toFixed(1)},${c.y.toFixed(1)} ${b.x.toFixed(1)},${b.y.toFixed(1)}`;
    }
    const last = pts[pts.length - 1];
    return d + ` L${last.x.toFixed(1)},${last.y.toFixed(1)}`;
  }

  function colorsFor(d, t) {
    const groupColor = new Map();
    (Array.isArray(d.groups) ? d.groups : []).forEach((g, i) => {
      const c = g.color && /^#[0-9a-f]{3,8}$/i.test(g.color) ? g.color : t.cat[i % (t.cat.length - 1)];
      groupColor.set(String(g.id), c);
    });
    return (n) => {
      if (n.color && /^#[0-9a-f]{3,8}$/i.test(n.color)) return n.color;
      if (n.group !== undefined && groupColor.has(String(n.group))) return groupColor.get(String(n.group));
      if (n.shape === 'diamond') return t.cat[5];
      if (n.shape === 'note') return t.ink3;
      return t.cat[0];
    };
  }

  /** One node, drawn at (x, y) with its box size. */
  function drawNode(n, x, y, w, h, b, col, t, out) {
    if (sciOf(t)) return drawNodeSci(n, x, y, w, h, b, t, out);
    const bg = t.card;
    // a quiet look (static/looks.js) marks an emphasised node with a firmer outline and tint, not a saturated block
    const quiet = t.emph === 'quiet' && t.fillMode !== 'solid' && (n.emphasis || n.style === 'emphasis');
    const em = !quiet && (n.emphasis || n.style === 'emphasis' || t.fillMode === 'solid');
    const fill = em ? col : quiet ? mix(col, bg, t.dark ? 0.3 : 0.16) : t.fillMode === 'outline' ? bg : mix(col, bg, t.dark ? 0.2 : 0.09);
    const stroke = quiet || t.fillMode === 'outline' ? col : mix(col, bg, t.dark ? 0.75 : 0.62);
    const textCol = em ? (t.dark ? '#10151A' : '#FFFFFF') : t.ink;
    const subCol = em ? textCol : t.ink2;
    const cx = x + w / 2, cy = y + h / 2;
    const shape = n.shape || 'box';
    const common = `data-node="${esc(String(n.id))}" fill="${fill}" stroke="${stroke}" stroke-width="${((quiet ? 2 : 1.3) * (t.lineK || 1)).toFixed(2)}"${t.dark || t.flat ? '' : ' filter="url(#rb-shadow)"'}`;
    if (shape === 'diamond') out.push(`<polygon points="${cx},${y} ${x + w},${cy} ${cx},${y + h} ${x},${cy}" ${common} stroke-linejoin="round"/>`);
    else if (shape === 'circle') out.push(`<circle cx="${cx}" cy="${cy}" r="${w / 2}" ${common}/>`);
    else if (shape === 'round' || shape === 'pill' || shape === 'start' || shape === 'end') out.push(`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${h / 2}" ${common}/>`);
    else if (shape === 'data') out.push(`<polygon points="${x + 12},${y} ${x + w},${y} ${x + w - 12},${y + h} ${x},${y + h}" ${common} stroke-linejoin="round"/>`);
    else if (shape === 'hexagon') out.push(`<polygon points="${x + 14},${y} ${x + w - 14},${y} ${x + w},${cy} ${x + w - 14},${y + h} ${x + 14},${y + h} ${x},${cy}" ${common} stroke-linejoin="round"/>`);
    else if (shape === 'database') {
      const ry = 7;
      out.push(`<path d="M${x},${y + ry} A${w / 2},${ry} 0 0 1 ${x + w},${y + ry} V${y + h - ry} A${w / 2},${ry} 0 0 1 ${x},${y + h - ry} Z" ${common}/>`);
      out.push(`<path d="M${x},${y + ry} A${w / 2},${ry} 0 0 0 ${x + w},${y + ry}" fill="none" stroke="${stroke}" stroke-width="1.3"/>`);
    } else if (shape === 'note') out.push(`<path d="M${x},${y} H${x + w - 14} L${x + w},${y + 14} V${y + h} H${x} Z" ${common.replace(fill, mix(t.cat[5], bg, t.dark ? 0.14 : 0.08))}/><path d="M${x + w - 14},${y} V${y + 14} H${x + w}" fill="none" stroke="${stroke}" stroke-width="1.1"/>`);
    else out.push(`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${t.radius != null ? t.radius : 9}" ${common}/>`);
    // contents: icon on the left, label (and a smaller second line) beside it
    const textH = b.tl.height + (b.sl ? b.sl.height + 3 : 0);
    const iconX = x + 14, textCx = b.iconW ? cx + b.iconW / 2 - 4 : cx;
    if (n._icon) {
      const ic = em ? textCol : col;
      out.push(`<g transform="translate(${(iconX).toFixed(1)},${(cy - 9).toFixed(1)}) scale(0.9)"><path d="${ICONS[n._icon]}" fill="none" stroke="${ic}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></g>`);
    }
    let ty = cy - textH / 2 + b.tl.size - 2 + (shape === 'database' ? 5 : 0);
    out.push(textBlock(textCx, ty, b.tl, textCol, t));
    if (b.sl) out.push(textBlock(textCx, ty + b.tl.height + 3, b.sl, subCol, t));
  }

  /** One node in the scientific anatomy: a white box with one thin dark outline and square corners; emphasis is a
   *  heavier outline (Presentation: in its one muted accent, with the faintest tint); no icons. */
  function drawNodeSci(n, x, y, w, h, b, t, out) {
    const S = sciOf(t), K = sciInk(t), k = t.lineK || 1;
    const em = !!(n.emphasis || n.style === 'emphasis');
    const stroke = em && S.accent ? K.accent : K.line;
    const fill = em && S.accent && S.accentFill !== 0 ? mix(K.accent, t.card, t.dark ? 0.12 : S.accentFill || 0.06) : n.shape === 'note' ? K.band : t.card;
    const sw = ((em ? S.emph : S.line) * k).toFixed(2);
    const r = t.radius != null ? Math.min(t.radius, 3) : 0;
    const cx = x + w / 2, cy = y + h / 2;
    const shape = n.shape || 'box';
    const common = `data-node="${esc(String(n.id))}" fill="${fill}" stroke="${stroke}" stroke-width="${sw}"`;
    if (shape === 'diamond') out.push(`<polygon points="${cx},${y} ${x + w},${cy} ${cx},${y + h} ${x},${cy}" ${common} stroke-linejoin="miter"/>`);
    else if (shape === 'circle') out.push(`<circle cx="${cx}" cy="${cy}" r="${w / 2}" ${common}/>`);
    else if (shape === 'pill' || shape === 'start' || shape === 'end') out.push(`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${h / 2}" ${common}/>`);  // ISO 5807 terminator
    else if (shape === 'data') out.push(`<polygon points="${x + 10},${y} ${x + w},${y} ${x + w - 10},${y + h} ${x},${y + h}" ${common} stroke-linejoin="miter"/>`);
    else if (shape === 'hexagon') out.push(`<polygon points="${x + 12},${y} ${x + w - 12},${y} ${x + w},${cy} ${x + w - 12},${y + h} ${x + 12},${y + h} ${x},${cy}" ${common} stroke-linejoin="miter"/>`);
    else if (shape === 'database') {
      const ry = 6;
      out.push(`<path d="M${x},${y + ry} A${w / 2},${ry} 0 0 1 ${x + w},${y + ry} V${y + h - ry} A${w / 2},${ry} 0 0 1 ${x},${y + h - ry} Z" ${common}/>`);
      out.push(`<path d="M${x},${y + ry} A${w / 2},${ry} 0 0 0 ${x + w},${y + ry}" fill="none" stroke="${stroke}" stroke-width="${sw}"/>`);
    } else if (shape === 'note') out.push(`<path d="M${x},${y} H${x + w - 10} L${x + w},${y + 10} V${y + h} H${x} Z" ${common}/><path d="M${x + w - 10},${y} V${y + 10} H${x + w}" fill="none" stroke="${stroke}" stroke-width="${sw}"/>`);
    else out.push(`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" ${common}/>`);  // a box (and "round": square too)
    const textH = b.tl.height + (b.sl ? b.sl.height + 2 : 0);
    const ty = cy - textH / 2 + b.tl.size - 1.5 + (shape === 'database' ? 4 : 0);
    out.push(textBlock(cx, ty, b.tl, t.ink, t));
    if (b.sl) out.push(textBlock(cx, ty + b.tl.height + 2, b.sl, K.soft, t));
  }

  function svgFrame(W, H, t, inner, title) {
    const S = sciOf(t);
    if (S) {
      // small filled arrowheads, the same everywhere (sized in the diagram's units, not by the line's width)
      const K = sciInk(t), a = S.arrow;
      const head = (id, c, s) => `<marker id="${id}" viewBox="0 0 10 10" refX="9.5" refY="5" markerUnits="userSpaceOnUse" markerWidth="${s}" markerHeight="${s}" orient="auto-start-reverse"><path d="M0,1 L10,5 L0,9 z" fill="${c}"/></marker>`;
      return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img">${title ? `<title>${esc(title)}</title>` : ''}`
        + `<defs>${head('rb-arrow', K.line, a)}${head('rb-arrow-em', S.accent ? K.accent : K.line, a * 1.2)}</defs>${inner}</svg>`;
    }
    const shadow = `<filter id="rb-shadow" x="-10%" y="-10%" width="120%" height="130%"><feDropShadow dx="0" dy="1" stdDeviation="1.2" flood-color="#000" flood-opacity="0.08"/></filter>`;
    const arrow = (id, c) => `<marker id="${id}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto-start-reverse"><path d="M1,1.2 L9,5 L1,8.8 Q2.6,5 1,1.2 z" fill="${c}"/></marker>`;
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img">${title ? `<title>${esc(title)}</title>` : ''}`
      + `<defs>${t.flat ? '' : shadow}${arrow('rb-arrow', t.ink2)}${arrow('rb-arrow-em', t.cat[1])}</defs>`
      + `${t.wash ? `<rect width="${W}" height="${H}" rx="10" fill="${t.wash}"/>` : ''}${inner}</svg>`;
  }
  function edgeAttrs(src, t) {
    const em = src.style === 'emphasis' || src.style === 'bold' || src.emphasis;
    const S = sciOf(t);
    if (S) {
      const K = sciInk(t), col = em && S.accent ? K.accent : K.line;
      const dash = src.style === 'dashed' ? ' stroke-dasharray="4 3"' : src.style === 'dotted' ? ' stroke-dasharray="1 2.5"' : '';
      return { col, attrs: `fill="none" stroke="${col}" stroke-width="${((em ? S.emph : S.line) * (t.lineK || 1)).toFixed(2)}" stroke-linejoin="miter"${dash}${src.arrow === false ? '' : ` marker-end="url(#${em ? 'rb-arrow-em' : 'rb-arrow'})"`}` };
    }
    const col = em ? t.cat[1] : t.ink2;
    const dash = src.style === 'dashed' ? ' stroke-dasharray="6 5"' : src.style === 'dotted' ? ' stroke-dasharray="1.5 4" stroke-linecap="round"' : '';
    return { col, attrs: `fill="none" stroke="${col}" stroke-width="${((em ? 2.4 : 1.5) * (t.lineK || 1)).toFixed(2)}"${dash}${src.arrow === false ? '' : ` marker-end="url(#${em ? 'rb-arrow-em' : 'rb-arrow'})"`}` };
  }
  function labelPill(cx, cy, l, t, out) {
    const w = l.width, h = l.height;
    if (sciOf(t)) {  // plain text on a knockout of the background: no pill, no border
      out.push(`<rect x="${(cx - w / 2).toFixed(1)}" y="${(cy - h / 2).toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" fill="${t.card}"/>`);
      out.push(textBlock(cx, cy - h / 2 + 1 + l._t.size * 0.92, l._t, sciInk(t).soft, t));
      return;
    }
    out.push(`<rect x="${(cx - w / 2).toFixed(1)}" y="${(cy - h / 2).toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" rx="${(h / 2).toFixed(1)}" fill="${t.card}" stroke="${t.rule}" stroke-width="1"/>`);
    out.push(textBlock(cx, cy - h / 2 + 3 + l._t.size, l._t, t.ink2, t));
  }
  function legendRows(d, t, color) {
    const items = Array.isArray(d.legend) ? d.legend : [];
    return items.map((it, i) => {
      if (typeof it === 'string') return { label: it, color: t.cat[i % t.cat.length] };
      const g = it.group !== undefined && (d.groups || []).find((x) => String(x.id) === String(it.group));
      return { label: it.label || (g && g.label) || '', color: it.color && /^#[0-9a-f]{3,8}$/i.test(it.color) ? it.color : g ? color({ group: g.id }) : t.cat[i % t.cat.length], style: it.style };
    }).filter((x) => x.label);
  }
  function drawLegend(rows, x, y, t, out) {
    let cx = x;
    for (const r of rows) {
      const tl = wrap(labelText(r.label), 200, 11.5, 500, 15);
      if (r.style) out.push(`<line x1="${cx}" y1="${y}" x2="${cx + 22}" y2="${y}" ${edgeAttrs({ style: r.style }, t).attrs.replace(/marker-end="[^"]*"/, '')}/>`);
      else if (sciOf(t)) out.push(`<rect x="${cx}" y="${y - 6}" width="14" height="12" fill="${t.card}" stroke="${sciInk(t).line}" stroke-width="${sciOf(t).line}"/>`);
      else out.push(`<rect x="${cx}" y="${y - 6}" width="14" height="12" rx="3" fill="${mix(r.color, t.card, t.dark ? 0.3 : 0.16)}" stroke="${r.color}" stroke-width="1.2"/>`);
      out.push(textBlock(cx + (r.style ? 28 : 20), y + 4, tl, t.ink2, t, 'start'));
      cx += (r.style ? 28 : 20) + tl.width + 22;
    }
    return cx - x;
  }

  function diagramSvg(laid, d, t) {
    TXT = txtOf(d);
    const color = colorsFor(d, t);
    const groupsOut = [], edgesOut = [], nodesOut = [], labelsOut = [], titles = [];
    const pad = 10;
    for (const c of laid.children || []) {
      if (!c._g) continue;
      const col = color({ group: c.id });
      const S = sciOf(t);
      if (S) {
        // a light band (Presentation, Minimal) or a thin dashed frame (Paper), with a plain label at the top left
        const K = sciInk(t), r = t.radius != null ? Math.min(t.radius, 3) : 0;
        // a colour the user chose for the group (Edit figure) tints its band or frame; an AI's colour doesn't
        const uc = c._g._userColor && /^#[0-9a-f]{3,8}$/i.test(String(c._g.color)) ? c._g.color : null;
        const bandFill = uc ? mix(uc, t.card, t.dark ? 0.16 : 0.08) : K.band;
        groupsOut.push(S.band ? `<rect x="${c.x}" y="${c.y}" width="${c.width}" height="${c.height}" rx="${r}" fill="${bandFill}"${uc ? ` stroke="${uc}" stroke-width="${S.line}"` : ' stroke="none"'}/>`
          : `<rect x="${c.x}" y="${c.y}" width="${c.width}" height="${c.height}" rx="${r}" fill="none" stroke="${uc || K.frame}" stroke-width="${S.line}" stroke-dasharray="${S.frame === 'dotted' ? '1 2.5' : '4 3'}"/>`);
        const gl = wrap(labelText(c._g.label != null ? c._g.label : c.id), Math.min(Math.max(80, c.width - 24), 240), S.group[0], S.group[1], Math.round(S.group[0] * 1.3));
        // on a knockout of the band (or paper), so a connector entering the group never runs through its name
        titles.push(`<rect x="${(c.x + 6).toFixed(1)}" y="${(c.y + 4).toFixed(1)}" width="${(gl.width + 6).toFixed(1)}" height="${(gl.height + 4).toFixed(1)}" fill="${S.band ? bandFill : t.card}"/>`
          + textBlock(c.x + 9, c.y + 6 + gl.size, gl, t.ink, t, 'start'));
        continue;
      }
      groupsOut.push(`<rect x="${c.x}" y="${c.y}" width="${c.width}" height="${c.height}" rx="${t.radius != null ? t.radius + 2 : 14}" fill="${mix(col, t.card, t.dark ? 0.1 : 0.05)}" stroke="${mix(col, t.card, t.dark ? 0.45 : 0.35)}" stroke-width="1.1"/>`);
      const gl = wrap(labelText(c._g.label != null ? c._g.label : c.id), Math.min(Math.max(80, c.width - 30), 240), 11.5, 700, 15);
      titles.push(`<rect x="${(c.x + 10).toFixed(1)}" y="${(c.y + 9).toFixed(1)}" width="${(gl.width + 14).toFixed(1)}" height="${gl.height + 6}" rx="${(gl.height + 6) / 2}" fill="${mix(col, t.card, t.dark ? 0.24 : 0.13)}"/>`
        + textBlock(c.x + 17, c.y + 9 + 3 + gl.size, gl, mix(col, t.dark ? '#FFFFFF' : '#000000', t.dark ? 0.85 : 0.82), t, 'start').replace(/<text /g, '<text letter-spacing="0.2" '));
    }
    const edgeList = [...(laid.edges || [])];
    for (const c of laid.children || []) if (c._g && c.edges) edgeList.push(...c.edges);
    for (const e of edgeList) {
      const src = e._e || {};
      const { attrs } = edgeAttrs(src, t);
      for (const s of e.sections || []) {
        const pts = [s.startPoint, ...(s.bendPoints || []), s.endPoint];
        edgesOut.push(`<path data-edge="${esc(String(src.from))}>${esc(String(src.to))}" data-points="${pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')}" d="${roundedPath(pts, sciOf(t) || t.route === 'sharp' || d._route === 'straight' ? 0 : 9)}" ${attrs}/>`);
      }
      for (const l of e.labels || []) labelPill(l.x + l.width / 2, l.y + l.height / 2, l, t, labelsOut);
    }
    const place = (k, ox, oy) => drawNode(k._n, ox + k.x, oy + k.y, k.width, k.height, k._b, color(k._n), t, nodesOut);
    for (const c of laid.children || []) {
      if (c._g) for (const k of c.children || []) place(k, c.x, c.y);
      else place(c, 0, 0);
    }
    let W = Math.ceil(laid.width) + pad * 2, H = Math.ceil(laid.height) + pad * 2;
    const legend = legendRows(d, t, color);
    const legendOut = [];
    if (legend.length) { const lw = drawLegend(legend, pad, H + 6, t, legendOut); W = Math.max(W, lw + pad * 2); H += 28; }
    const inner = `<g transform="translate(${pad},${pad})">${groupsOut.join('')}${edgesOut.join('')}${titles.join('')}${nodesOut.join('')}${labelsOut.join('')}</g>${legendOut.join('')}`;
    return { svg: svgFrame(W, H, t, inner, d.title), w: W, h: H };
  }

  /** A cycle drawn as a ring: the steps around a circle, curved arrows between them, the cycle's name inside. */
  function ringSvg(d, t) {
    TXT = txtOf(d);
    const color = colorsFor(d, t);
    const order = ringOrder(d);
    const boxes = order.map((n) => ({ n, b: nodeBox(n, true) }));
    const k = boxes.length;
    const maxW = Math.max(...boxes.map((x) => x.b.w)), maxH = Math.max(...boxes.map((x) => x.b.h));
    // the radius that keeps neighbours apart
    let R = Math.max(130, (Math.max(maxW, maxH) + 46) / (2 * Math.sin(Math.PI / k)) * 0.82, k <= 4 ? 120 : 0);
    // and far enough out that no step's box reaches the circle with the cycle's name in the middle (a wide box on
    // the left or right side came over the name)
    const name = d.center || d.title;
    if (name) {
      const nt = wrap(labelText(name), 200, 14, 700, 18), need = Math.max(54, nt.width / 2 + 22) + 12;
      boxes.forEach((x, i) => {
        const a = -Math.PI / 2 + (2 * Math.PI * i) / k;
        R = Math.max(R, Math.abs(Math.cos(a)) * x.b.w / 2 + Math.abs(Math.sin(a)) * x.b.h / 2 + need);
      });
    }
    let cx, cy, pos, out, arrows, labels, ctl, midR, missed;
    const center = d.center || d.title;
    // laid out around the ring; when an edge label finds no clear place (wider type, as on Windows and Linux,
    // where Arial or DejaVu stand in for Helvetica), the ring grows and everything is placed again
    for (let tries = 0; ; tries++) {
      cx = R + maxW / 2 + 14; cy = R + maxH / 2 + 14;
      missed = 0;
      pos = boxes.map((x, i) => { const a = -Math.PI / 2 + (2 * Math.PI * i) / k; return { ...x, a, x: cx + R * Math.cos(a), y: cy + R * Math.sin(a) }; });
      out = []; arrows = []; labels = [];
      // where the ring meets a box: walk along the circle from the centre angle until outside the box
      const exitAngle = (p, dir) => {
        const hw = p.b.w / 2 + 6, hh = p.b.h / 2 + 6;
        for (let s = 0.02; s < Math.PI; s += 0.01) {
          const a = p.a + dir * s, x = cx + R * Math.cos(a), y = cy + R * Math.sin(a);
          if (Math.abs(x - p.x) > hw || Math.abs(y - p.y) > hh) return a;
        }
        return p.a + dir * 0.3;
      };
      const byId = new Map(pos.map((p) => [String(p.n.id), p]));
      const placed = [];
      // the circle in the middle, behind the cycle's name (labels keep off it)
      ctl = center ? wrap(labelText(center), Math.min(200, R * 1.1), 14, sciOf(t) ? 500 : 700, 18) : null;
      midR = ctl ? Math.min(R * 0.55, Math.max(54, ctl.width / 2 + 22)) : 0;
      for (const e of d.edges) {
        const a = byId.get(String(e.from)), b = byId.get(String(e.to));
        if (!a || !b) continue;
        let a0 = exitAngle(a, 1), a1 = exitAngle(b, -1);
        while (a1 < a0) a1 += 2 * Math.PI;
        const p0 = { x: cx + R * Math.cos(a0), y: cy + R * Math.sin(a0) }, p1 = { x: cx + R * Math.cos(a1), y: cy + R * Math.sin(a1) };
        const large = a1 - a0 > Math.PI ? 1 : 0;
        const { attrs } = edgeAttrs(e, t);
        arrows.push(`<path data-edge="${esc(String(e.from))}>${esc(String(e.to))}" data-points="${p0.x.toFixed(1)},${p0.y.toFixed(1)} ${p1.x.toFixed(1)},${p1.y.toFixed(1)}" d="M${p0.x.toFixed(1)},${p0.y.toFixed(1)} A${R.toFixed(1)},${R.toFixed(1)} 0 ${large} 1 ${p1.x.toFixed(1)},${p1.y.toFixed(1)}" ${attrs}/>`);
        if (e.label) {
          const am = (a0 + a1) / 2;
          const lt = wrap(labelText(e.label), 120, 11, 500, 14);
          const lw = lt.width + 14, lh = lt.height + 6;
          // on the arc's middle, moved in or out along the radius (then along the arc) until it is clear of every
          // step's box and of the other labels: between two big boxes the middle of a short arc is a box's corner
          const hits = (x, y) => pos.some((q) => Math.abs(x - q.x) < (q.b.w + lw) / 2 + 5 && Math.abs(y - q.y) < (q.b.h + lh) / 2 + 5)
            || placed.some((q) => Math.abs(x - q.x) < (q.w + lw) / 2 + 4 && Math.abs(y - q.y) < (q.h + lh) / 2 + 3)
            || x - lw / 2 < 4 || x + lw / 2 > 2 * cx - 4 || y - lh / 2 < 4 || y + lh / 2 > 2 * cy - 4
            || Math.hypot(Math.max(0, Math.abs(x - cx) - lw / 2), Math.max(0, Math.abs(y - cy) - lh / 2)) < midR + 4;
          let best = null;
          for (const da of [0, 0.06, -0.06, 0.12, -0.12]) {
            for (const dr of [2, -14, 16, -28, 30, -42, 44, -56]) {
              const x = cx + (R + dr) * Math.cos(am + da), y = cy + (R + dr) * Math.sin(am + da);
              if (!hits(x, y)) { best = { x, y }; break; }
            }
            if (best) break;
          }
          if (!best) missed++;
          best = best || { x: cx + (R + 2) * Math.cos(am), y: cy + (R + 2) * Math.sin(am) };
          placed.push({ x: best.x, y: best.y, w: lw, h: lh });
          labelPill(best.x, best.y, { width: lw, height: lh, _t: lt }, t, labels);
        }
      }
      if (!missed || tries >= 6) break;
      R *= 1.14;
    }
    for (const p of pos) drawNode(p.n, p.x - p.b.w / 2, p.y - p.b.h / 2, p.b.w, p.b.h, p.b, color(p.n), t, out);
    // the cycle's name in the middle, with a faint circular arrow behind it
    const mid = [];
    if (center) {
      const tl = ctl;
      if (!sciOf(t)) mid.push(`<circle cx="${cx}" cy="${cy}" r="${midR}" fill="${mix(t.cat[0], t.card, t.dark ? 0.12 : 0.05)}" stroke="${mix(t.cat[0], t.card, 0.3)}" stroke-width="1" stroke-dasharray="3 4"/>`);
      mid.push(textBlock(cx, cy - tl.height / 2 + 13, tl, t.ink, t));
    }
    let W = Math.ceil(cx * 2), H = Math.ceil(cy * 2);
    const legend = legendRows(d, t, color), legendOut = [];
    if (legend.length) { const lw = drawLegend(legend, 12, H + 4, t, legendOut); W = Math.max(W, lw + 24); H += 26; }
    const ring = sciOf(t) ? '' : `<circle cx="${cx}" cy="${cy}" r="${R}" fill="none" stroke="${t.rule}" stroke-width="1" stroke-dasharray="2 5" opacity="0.6"/>`;
    return { svg: svgFrame(W, H, t, ring + mid.join('') + arrows.join('') + out.join('') + labels.join('') + legendOut.join(''), d.title), w: W, h: H };
  }

  /** A cycle in a narrow room: the steps down one column and back up the other, joined by U-turns, so even an
   *  eight-step mechanism fits the chat at full size. */
  function loopSvg(d, t) {
    TXT = txtOf(d);
    const color = colorsFor(d, t);
    const order = ringOrder(d);
    const boxes = order.map((n) => ({ n, b: nodeBox(n, true) }));
    const k = boxes.length, half = Math.ceil(k / 2);
    const colW = Math.max(...boxes.map((x) => x.b.w)), gapX = 46, gapY = 34;
    const left = boxes.slice(0, half), right = boxes.slice(half).reverse();
    const out = [], arrows = [], labels = [];
    const x0 = 14, x1 = x0 + colW + gapX;
    let titleH = 0;
    const center = d.center || d.title;
    if (center) {
      const tl = wrap(labelText(center), x1 + colW - x0, 14, sciOf(t) ? 500 : 700, 18);
      out.push(textBlock((x0 + x1 + colW) / 2, 14 + 13, tl, t.ink, t));
      titleH = tl.height + 16;
    }
    // the U-turn back to the first step crosses above the columns, with its label: room for both under the title
    const topTurn = d.edges.some((e) => { const i = order.findIndex((n) => String(n.id) === String(e.from)), j = order.findIndex((n) => String(n.id) === String(e.to)); return i >= half && j < half; });
    const turnLabel = d.edges.find((e) => { const i = order.findIndex((n) => String(n.id) === String(e.from)), j = order.findIndex((n) => String(n.id) === String(e.to)); return i >= half && j < half && e.label; });
    const top = 16 + titleH + (topTurn ? 30 + (turnLabel ? 16 : 0) : 14);
    const rowH = Math.max(...boxes.map((x) => x.b.h));
    const pos = new Map();
    left.forEach((x, i) => pos.set(String(x.n.id), { ...x, x: x0, y: top + i * (rowH + gapY) + (rowH - x.b.h) / 2, col: 0 }));
    const rOff = (half - right.length) * (rowH + gapY);  // an odd count: the right column starts lower
    right.forEach((x, i) => pos.set(String(x.n.id), { ...x, x: x1 + (colW - x.b.w) / 2, y: top + rOff + i * (rowH + gapY) + (rowH - x.b.h) / 2, col: 1 }));
    for (const p of pos.values()) if (p.col === 0) p.x = x0 + (colW - p.b.w) / 2;
    for (const e of d.edges) {
      const a = pos.get(String(e.from)), b = pos.get(String(e.to));
      if (!a || !b) continue;
      const { attrs } = edgeAttrs(e, t);
      const ax = a.x + a.b.w / 2, bx = b.x + b.b.w / 2;
      let path, pts, lx, ly;
      if (a.col === b.col) {  // down the left, up the right
        const down = b.y > a.y;
        const p0 = { x: ax, y: down ? a.y + a.b.h : a.y }, p1 = { x: bx, y: down ? b.y - 2 : b.y + b.b.h + 2 };
        path = `M${p0.x},${p0.y} L${p1.x},${p1.y}`; pts = [p0, p1]; lx = ax; ly = (p0.y + p1.y) / 2;
      } else {  // a U-turn across the bottom (left to right) or the top (right to left)
        const bottom = a.col === 0;
        const ya = bottom ? a.y + a.b.h : a.y, yb = bottom ? b.y + b.b.h : b.y;
        const yy = bottom ? Math.max(ya, yb) + 26 : Math.min(ya, yb) - 26;
        const p0 = { x: ax, y: ya }, p1 = { x: bx, y: yb + (bottom ? 2 : -2) };
        path = `M${p0.x},${p0.y} C${p0.x},${yy} ${p1.x},${yy} ${p1.x},${p1.y}`; pts = [p0, p1];
        lx = (ax + bx) / 2; ly = yy + (bottom ? -3 : 3);
      }
      arrows.push(`<path data-edge="${esc(String(e.from))}>${esc(String(e.to))}" data-points="${pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')}" d="${path}" ${attrs}/>`);
      if (e.label) {
        const lt = wrap(labelText(e.label), 130, 11, 500, 14);
        labelPill(lx, ly, { width: lt.width + 14, height: lt.height + 6, _t: lt }, t, labels);
      }
    }
    for (const p of pos.values()) drawNode(p.n, p.x, p.y, p.b.w, p.b.h, p.b, color(p.n), t, out);
    let W = x1 + colW + 14, H = top + half * (rowH + gapY) + 12;
    const legend = legendRows(d, t, color), legendOut = [];
    if (legend.length) { const lw = drawLegend(legend, 12, H + 2, t, legendOut); W = Math.max(W, lw + 24); H += 26; }
    return { svg: svgFrame(W, H, t, arrows.join('') + out.join('') + labels.join('') + legendOut.join(''), d.title), w: W, h: H };
  }

  /** A diagram as SVG text {svg, w, h, d}, with the style kept in the block (static/figedit.js) applied. */
  /** `opts.venue` asks for the journal target (figTarget): the diagram is then arranged for the column's width and
   *  the venue's tallest figure with its text at or above the venue's floor (fitDiagram), on a canvas of that width;
   *  `target` in what comes back says which, and its scale to print. */
  async function diagramText(src, t, room, opts) {
    const FE = window.RBFigEdit;
    let raw = typeof src === 'string' ? parseJSON(src, 'diagram') : JSON.parse(JSON.stringify(src));
    const T = figTarget(FE ? FE.styleIn(raw) : null, null, opts && opts.venue);
    const st = FE ? FE.drawStyle(raw) : null;  // its look (static/looks.js) and its own edits
    // its maths typeset (static/figmath.js): in the answer, saved, and on a slide
    const typeset = async (r) => (window.RBFigMath && window.RBFigMath.has(r.svg) ? { ...r, svg: await window.RBFigMath.svg(r.svg) } : r);
    // Expressive is the look that sets nothing (static/looks.js): no style at all, or one that names it
    if (!st) return typeset(await diagramText0(raw, { ...t, _dopts: { _xp: true } }, room, T));
    raw = FE.restyleDiagram(FE.bare(raw), st);
    const r = await diagramText0(raw, { ...FE.theme(t, st), _dopts: { ...FE.diagramOpts(st), _xp: st.look === 'expressive' } }, room, T);
    return typeset({ ...r, svg: FE.finishSvg(r.svg, st) });
  }
  /** How many times the connectors of a laid-out diagram cross each other (two edges' segments cutting through one
   *  another; edges that only meet at a node, or run along each other, do not count). */
  function edgeCrossings(laid) {
    const segs = [];
    edgesOf(laid).forEach((e, i) => { for (const s of e.sections || []) { const p = [s.startPoint, ...(s.bendPoints || []), s.endPoint]; for (let j = 0; j + 1 < p.length; j++) segs.push([i, p[j], p[j + 1]]); } });
    const side = (a, b, c) => (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
    let n = 0;
    for (let i = 0; i < segs.length; i++) for (let j = i + 1; j < segs.length; j++) {
      const [ea, a, b] = segs[i], [eb, c, d] = segs[j];
      if (ea === eb) continue;
      const d1 = side(a, b, c), d2 = side(a, b, d), d3 = side(c, d, a), d4 = side(c, d, b), E = 0.5;
      if (((d1 > E && d2 < -E) || (d1 < -E && d2 > E)) && ((d3 > E && d4 < -E) || (d3 < -E && d4 > E))) n++;
    }
    return n;
  }
  const edgesOf = (laid) => { const all = [...(laid.edges || [])]; for (const c of laid.children || []) if (c._g && c.edges) all.push(...c.edges); return all; };
  function edgeLength(laid) {
    let n = 0;
    for (const e of edgesOf(laid)) for (const s of e.sections || []) { const p = [s.startPoint, ...(s.bendPoints || []), s.endPoint]; for (let j = 0; j + 1 < p.length; j++) n += Math.hypot(p[j + 1].x - p[j].x, p[j + 1].y - p[j].y); }
    return n;
  }
  const smallestFont = (svg) => { let m = Infinity; for (const x of svg.matchAll(/font-size="([\d.]+)"/g)) m = Math.min(m, parseFloat(x[1])); return Number.isFinite(m) ? m : SMALLEST_TEXT; };
  /** A diagram arranged for a journal column: both directions, the compact layout and, for a diagram with no groups,
   *  its chain wrapped into bands are each laid out; kept is one that fits the column's width and the venue's tallest
   *  figure with its smallest text at or above the floor, with no connector crossing another where any arrangement
   *  has none (a loop back is then also tried routed as ELK's own feedback edge and with its layers placed anew),
   *  at the largest scale, the direction it was written in first. Type under the floor at full size is enlarged
   *  before anything is laid out. */
  const FIT_MEMO = new Map();  // the arrangement found for a diagram and a target (a chat redraws its diagrams often)
  async function fitDiagram(d0, t, T) {
    let d = d0, key = '';
    try { key = JSON.stringify([d0, T.w, T.maxH, T.minPt, t.sci || '', t.font || '', t.radius, t.route || '']); } catch { key = ''; }
    const memo = key && FIT_MEMO.get(key);
    if (memo) {
      try { const dd = { ...d0, ...memo.v }, laid = await layoutDiagram(dd); return { ...diagramSvg(laid, dd, t), fit: memo.fit }; } catch (e) { FIT_MEMO.delete(key); }
    }
    const dir = /^(right|left|lr|rl)$/.test(String(d.direction || 'down').toLowerCase()) ? 'right' : 'down';
    const one = async (dd) => {
      try {
        const laid = await layoutDiagram(dd), r = diagramSvg(laid, dd, t);
        const k = Math.min(1, T.w / r.w, T.maxH / r.h), pt = smallestFont(r.svg) * 0.75 * k;
        return { laid, r, k, pt, ok: pt >= T.minPt - 0.05, cross: edgeCrossings(laid), len: edgeLength(laid) };
      } catch (e) { return null; }
    };
    let base = await one(d);
    if (!base) { const laid = await layoutDiagram(d); return diagramSvg(laid, d, t); }  // (the error, as without a target)
    const small = smallestFont(base.r.svg) * 0.75;
    if (small < T.minPt) { d = { ...d, _fk: +((d._fk || 1) * (T.minPt / small) * 1.01).toFixed(3) }; base = (await one(d)) || base; }
    const dirs = d._fixedDir ? [d.direction || 'down'] : [d.direction || 'down', dir === 'right' ? 'down' : 'right'];
    const variants = [];
    for (const direction of dirs) for (const _compact of [false, true]) {
      if (!(direction === dirs[0] && !_compact)) variants.push({ ...d, direction, _compact });
      if (!(d.groups && d.groups.length) && d.nodes.length >= 5) for (const a of [T.w / T.maxH, 1, 1.8]) variants.push({ ...d, direction, _compact, _wrap: a.toFixed(2) });
    }
    const better = (a, b) => {  // is a better than b
      if (a.ok !== b.ok) return a.ok;
      if (!a.ok) return a.pt > b.pt + 0.05;
      if ((a.cross === 0) !== (b.cross === 0)) return a.cross === 0;
      if (Math.abs(a.k - b.k) > 0.04) return a.k > b.k;
      if (a.cross !== b.cross) return a.cross < b.cross;
      // shorter on the page, unless its connectors take the long way round to get there (a wrapped chain's do)
      return a.r.h * a.k < b.r.h * b.k * 0.8 && a.len <= b.len * 1.5;
    };
    let best = base, bestD = d;
    const tryAll = async (list) => { for (const dd of list) { const c = await one(dd); if (c && better(c, best)) { best = c; bestD = dd; } } };
    await tryAll(variants);
    if (best.cross > 0) {
      const routes = [{ 'elk.layered.feedbackEdges': 'true' }, { 'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX' },
        { 'elk.layered.considerModelOrder.strategy': 'NONE', 'elk.layered.cycleBreaking.strategy': 'GREEDY' }];
      const from = bestD;
      await tryAll(routes.flatMap((_elk) => [{ ...from, _elk }, { ...d, _elk }]));
    }
    const fit = { ok: best.ok, cross: best.cross, k: best.k, pt: best.pt };
    if (key) {
      if (FIT_MEMO.size > 200) FIT_MEMO.clear();
      FIT_MEMO.set(key, { fit, v: { direction: bestD.direction, _compact: bestD._compact, _wrap: bestD._wrap, _elk: bestD._elk, _fk: bestD._fk } });
    }
    return { ...best.r, fit };
  }
  async function diagramText0(src, t, room, T) {
    const d0 = normalizeDiagram(typeof src === 'string' ? parseJSON(src, 'diagram') : JSON.parse(JSON.stringify(src)));
    checkDiagram(d0);
    const d = enrich(d0);
    if (t._dopts) Object.assign(d, t._dopts);
    if (t.icons === false) for (const n of d.nodes) n._icon = null;  // no decorative icons (static/looks.js)
    if (d._xp) {  // Expressive: the type face and the wash its charts have (CHART_LOOKS), heavy labels
      d._heavy = true;
      if (!d._font) d._font = XP_FONT;
      t = { ...t, font: d._font, wash: t.dark ? '#1B1830' : CHART_LOOKS.expressive.bg };
    }
    if (sciOf(t)) {  // the scientific anatomy (SCI above), in its look's type unless the user chose one
      d._sci = t.sci; for (const n of d.nodes) n._icon = null;
      if (!d._font && sciOf(t).font) d._font = sciOf(t).font;
      t = { ...t, font: d._font || t.font };
    }
    room = room || 760;
    if (isCycle(d)) {
      if (d.groups && d.groups.length && !d.legend) d.legend = d.groups.filter((g) => d.nodes.some((n) => String(n.group) === String(g.id))).map((g) => ({ group: g.id }));
      const ring = ringSvg(d, t);
      // a ring where it fits; in a narrow room the loop, which keeps every step at full size
      if (T) return { ...onTarget(ring.w <= T.w * 1.08 || d.layout === 'ring' || d.layout === 'circle' ? ring : loopSvg(d, t), T), d };
      if (ring.w <= room * 1.08 || d.layout === 'ring' || d.layout === 'circle') return { ...ring, d };
      return { ...loopSvg(d, t), d };
    }
    if (T) return { ...onTarget(await fitDiagram(d, t, T), T), d };
    let laid = await layoutDiagram(d), r = diagramSvg(laid, d, t), cur = d;  // cur: the variant drawn
    // far wider than the room (the chat is narrow): the other direction is tried too, and kept when it shows the
    // diagram clearly bigger in this room (sideways to top-down, and top-down to sideways when its rows are what is
    // wide, like an encoder and a decoder side by side). How well it fits: its scale at the room's width, a little
    // less for a diagram so tall it needs a long scroll.
    const dir = String(d.direction || 'down').toLowerCase();
    if (r.w > room / READ_MIN && !d._fixedDir) {
      const other = /^(right|left|lr|rl)$/.test(dir) ? 'down' : 'right';
      const d2 = { ...d, direction: other };
      try {
        const laid2 = await layoutDiagram(d2), r2 = diagramSvg(laid2, d2, t);
        const fit = (x) => { const s = Math.min(1, room / x.w); return (s >= READ_MIN ? 2 : 1) * s * Math.min(1, 1400 / (x.h * s)); };  // readable first
        if (fit(r2) > fit(r) * 1.15) { laid = laid2; r = r2; cur = d2; }
      } catch (e) { /* the other direction can't be laid out: as it was */ }
    }
    // still too wide to read in this room (the narrow chat): the compact layout, in both directions, kept when it is
    // clearly more readable (most diagrams then fit the chat at full size instead of showing as an overview)
    if (r.w > room / READ_MIN && !d._fixedDir) {
      const fit = (x) => { const s = Math.min(1, room / x.w); return (s >= READ_MIN ? 2 : 1) * s * Math.min(1, 1600 / (x.h * s)); };
      for (const dd of ['down', /^(right|left|lr|rl)$/.test(dir) ? dir : 'right']) {
        const d4 = { ...d, direction: dd, _compact: true };
        try {
          const laid4 = await layoutDiagram(d4), r4 = diagramSvg(laid4, d4, t);
          if (fit(r4) > fit(r) * 1.1) { laid = laid4; r = r4; cur = d4; }
        } catch (e) { /* as it was */ }
      }
    }
    // far taller than wide, with room to spare beside it (a long pipeline): its chain wraps into bands that use the
    // width, kept only when it fits the room and is clearly less tall (a slide or a page gets a sensible shape too)
    // Only a real chain is wrapped (6 steps or more, each with at most one way in and one way out): a small flowchart
    // with a decision or a loop back came out as a two-row snake, its "yes"/"no" edges running round the outside. And
    // it wraps in the direction it is drawn in (it used to go back to the one it was written in: an LR chart turned
    // top-down to fit was wrapped sideways again).
    const ins = new Map(), outs = new Map();
    for (const e of d.edges || []) { outs.set(String(e.from), (outs.get(String(e.from)) || 0) + 1); ins.set(String(e.to), (ins.get(String(e.to)) || 0) + 1); }
    const chain = d.nodes.length >= 6 && d.nodes.every((n) => (ins.get(String(n.id)) || 0) <= 1 && (outs.get(String(n.id)) || 0) <= 1);
    if (chain && r.h > r.w * 1.7 && r.w < room * 0.72 && !d.groups?.length) {
      const d3 = { ...cur, _wrap: Math.max(1, (room / (r.h * 0.6))).toFixed(2) };
      try {
        const laid3 = await layoutDiagram(d3), r3 = diagramSvg(laid3, d3, t);
        if (r3.w <= room * 1.02 && r3.h < r.h * 0.75) { laid = laid3; r = r3; }
      } catch (e) { /* wrapping isn't possible for this graph: as it was */ }
    }
    return { ...r, d };
  }

  // ---------------------------------------------------------------- timelines (drawn by the app itself)
  /** {when, sort, label, detail} for each event, sorted, from what people write ("1960s", "2003", "Mar 2019"). */
  function timelineEvents(s) {
    const raw = s.events || s.data || [];
    const evs = raw.map((e) => {
      if (typeof e === 'string') { const m = /^([^:]+):\s*(.+)$/.exec(e.trimStart()); return m && m[1].trim() ? { when: m[1].trim(), label: m[2] } : { when: '', label: e }; }
      const when = e.date ?? e.year ?? e.when ?? e.time ?? e.period ?? e.x ?? '';
      return { when: String(when), label: String(e.label ?? e.event ?? e.title ?? e.name ?? e.text ?? ''), detail: e.detail ?? e.description ?? e.note ?? '', highlight: !!(e.highlight || e.emphasis), group: e.group };
    }).filter((e) => e.label || e.when);
    for (const e of evs) {
      const iso = isoDate(e.when);
      const y = /(-?\d{3,4})/.exec(e.when);
      e.sort = iso ? Date.parse(iso) / 3.15576e10 + 1970 : y ? Number(y[1]) + (/s\b/.test(e.when) ? 4.5 : 0) : NaN;
    }
    if (evs.every((e) => Number.isFinite(e.sort))) evs.sort((a, b) => a.sort - b.sort);
    return evs;
  }
  function timelineSvg(s, t, width) {
    TXT = TXT0;
    const evs = timelineEvents(s);
    if (!evs.length) throw new Error('a timeline needs "events": [{"date": "2003", "label": "..."}, ...]');
    const W = Math.max(360, Math.min(820, width));
    const dateW = 92, lineX = 26 + dateW, cardX = lineX + 24, cardW = W - cardX - 12;
    const out = [];
    let y = 14;
    const title = s.title ? wrap(texLite(s.title), W - 20, 15, 650, 19) : null;
    if (title) { out.push(textBlock(10, y + 14, title, t.ink, t, 'start')); y += title.height + 10; }
    if (s.subtitle) { const st = wrap(texLite(s.subtitle), W - 20, 12, 400, 16); out.push(textBlock(10, y + 10, st, t.ink2, t, 'start')); y += st.height + 10; }
    y += 8;
    const top = y;
    // spacing follows time where the gaps differ a lot, never closer than a card needs
    const spans = evs.map((e, i) => (i && Number.isFinite(e.sort) && Number.isFinite(evs[i - 1].sort) ? e.sort - evs[i - 1].sort : 1));
    const med = [...spans.slice(1)].sort((a, b) => a - b)[Math.floor((spans.length - 1) / 2)] || 1;
    const rows = [];
    evs.forEach((e, i) => {
      const lab = wrap(texLite(e.label), cardW - 32, 13.5, 600, 18);
      const det = e.detail ? wrap(texLite(e.detail), cardW - 32, 12, 400, 16.5) : null;
      const h = lab.height + (det ? det.height + 6 : 0) + 26;
      const gap = i ? Math.min(56, Math.max(18, 18 + 10 * Math.log2(Math.max(0.25, spans[i] / med)))) : 0;
      y += gap;
      rows.push({ e, lab, det, y, h, i });
      y += h;
    });
    const bottom = y;
    // The look (static/looks.js; the owner, 2026-12-14: "the changing of styles for figures still doesn't work": a
    // timeline changed its corners and nothing else). Presentation: tinted cards on a rule. Paper: white cards ruled
    // in black, solid black markers, a thin rule. Minimal: no cards at all, small grey markers on a hairline.
    // Expressive: a heavy rule, large markers, cards in a stronger tint.
    const look = t.sci === 'paper' || t.sci === 'minimal' ? t.sci : (t.flat ? 'presentation' : 'expressive');
    const K = { presentation: { rail: 2, dot: 5.5, ring: 2.4, tint: 0.07, edge: 0.35, edgeW: 1 },
      paper: { rail: 1, dot: 4, ring: 0, tint: 0, edge: 1, edgeW: 0.75 },
      minimal: { rail: 0.75, dot: 3, ring: 0, tint: 0, edge: 0, edgeW: 0 },
      expressive: { rail: 3.5, dot: 7, ring: 3.2, tint: 0.16, edge: 0.6, edgeW: 1.5 } }[look];
    const line = look === 'paper' ? t.ink : t.rule;
    out.push(`<line x1="${lineX}" y1="${top - 6}" x2="${lineX}" y2="${bottom + 6}" stroke="${line}" stroke-width="${K.rail}" stroke-linecap="round"/>`);
    for (const r of rows) {
      const own = r.e.highlight ? t.cat[1] : t.cat[(r.e.group !== undefined ? Number(r.e.group) || 0 : 0) % t.cat.length];
      const col = look === 'paper' ? (r.e.highlight ? own : t.ink) : look === 'minimal' ? (r.e.highlight ? t.ink : t.ink2) : own;
      const cy = r.y + Math.min(r.h / 2, 18);
      const dl = wrap(r.e.when, dateW - 6, 12.5, 700, 16);
      out.push(textBlock(lineX - 14, cy + 4 - (dl.height - 16) / 2, dl, col, t, 'end'));
      out.push(K.ring ? `<circle cx="${lineX}" cy="${cy}" r="${r.e.highlight ? K.dot + 1.5 : K.dot}" fill="${t.card}" stroke="${col}" stroke-width="${K.ring}"/>`
        : `<circle cx="${lineX}" cy="${cy}" r="${r.e.highlight ? K.dot + 1.5 : K.dot}" fill="${col}"/>`);
      const fill = K.tint ? mix(col, t.card, t.dark ? K.tint + 0.09 : K.tint) : t.card;
      const edge = K.edge >= 1 ? col : mix(col, t.card, t.dark ? Math.min(1, K.edge + 0.15) : K.edge);
      if (K.edgeW) {
        out.push(`<rect data-event="${r.i}" x="${cardX}" y="${r.y}" width="${cardW}" height="${r.h}" rx="${t.radius != null ? t.radius : 10}" fill="${fill}" stroke="${edge}" stroke-width="${K.edgeW}"/>`);
        out.push(`<path d="M${cardX},${cy - 6} L${cardX - 7},${cy} L${cardX},${cy + 6}" fill="${fill}" stroke="${edge}" stroke-width="${K.edgeW}"/>`);
        out.push(`<rect x="${cardX + 0.6}" y="${cy - 5}" width="2" height="10" fill="${fill}"/>`);
      } else out.push(`<rect data-event="${r.i}" x="${cardX}" y="${r.y}" width="${cardW}" height="${r.h}" fill="none" pointer-events="all"/>`);
      out.push(textBlock(cardX + 16, r.y + 13 + 13.5, r.lab, t.ink, t, 'start'));
      if (r.det) out.push(textBlock(cardX + 16, r.y + 13 + r.lab.height + 6 + 12, r.det, t.ink2, t, 'start'));
    }
    const H = Math.ceil(bottom + 18);
    return { svg: svgFrame(W, H, t, out.join(''), s.title), w: W, h: H };
  }

  // ---------------------------------------------------------------- Mermaid, read into the app's own renderers
  const mmLabel = (s) => String(s).trim().replace(/^["'`]+|["'`]+$/g, '').replace(/<br\s*\/?>/gi, '\n')
    .replace(/<sub>([^<]{1,8})<\/sub>/gi, '_{$1}').replace(/<sup>([^<]{1,8})<\/sup>/gi, '^{$1}').replace(/<\/?[a-z][^>]*>/gi, '')
    .replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/\*\*|__/g, '').trim();  // a label is text: "# done?" keeps its #, "1. Fit" its number
  const NODE_RE = /^([A-Za-z0-9_][\w.\-]*)\s*(\[\[([\s\S]*?)\]\]|\[\(([\s\S]*?)\)\]|\(\(\(([\s\S]*?)\)\)\)|\(\(([\s\S]*?)\)\)|\(\[([\s\S]*?)\]\)|\[\/([\s\S]*?)[/\\]\]|\[\\([\s\S]*?)[/\\]\]|\{\{([\s\S]*?)\}\}|\[([\s\S]*?)\]|\(([\s\S]*?)\)|\{([\s\S]*?)\}|>([\s\S]*?)\])?(?:\s*:::\w+)?$/;
  function mmNode(tok) {
    const s = tok.trim();
    const m = NODE_RE.exec(s);
    if (!m) {
      const w = /^([A-Za-z][\w .\-/]*?)\s*(?:\[\s*\d*\s*\])?$/.exec(s);
      if (!w || !w[1].trim()) return null;
      const name = w[1].trim();
      return { id: name.replace(/\W+/g, '_'), label: name };
    }
    const g = m.slice(3);
    const shapes = ['box', 'database', 'circle', 'circle', 'pill', 'data', 'data', 'hexagon', 'box', 'round', 'diamond', 'box'];
    const i = g.findIndex((x) => x !== undefined);
    return { id: m[1], label: i >= 0 ? mmLabel(g[i]) : undefined, shape: i >= 0 ? shapes[i] : undefined };
  }
  const EDGE_RE = /\s*(?:(<?)(--|==|-\.)\s*(?:"([^"]*)"|([^-=.>|][^>|]*?))\s*(-->|==>|-\.->|---|===|-\.-)|(<?)(-{2,}>|={2,}>|-\.+->|-{3,}|={3,}|-\.+-|--[ox]|~~~|--\|[^|]*\|>|->))\s*(?:\|\s*"?([^|"]*)"?\s*\|)?\s*/g;
  function fromMermaidFlowchart(src) {
    const lines = src.split('\n').map((l) => l.replace(/%%.*$/, '').trim()).filter(Boolean);
    const head = /^(flowchart|graph)\b\s*(TD|TB|BT|LR|RL)?/i.exec(lines[0] || '');
    if (!head) return null;
    const dir = { TD: 'down', TB: 'down', BT: 'up', LR: 'right', RL: 'left' }[(head[2] || 'TD').toUpperCase()];
    const nodes = new Map(), edges = [], groups = [], stack = [];
    const touch = (n) => {
      if (!n) return null;
      const g = stack.length ? stack[stack.length - 1] : undefined;
      if (!nodes.has(n.id)) nodes.set(n.id, { id: n.id, label: n.label !== undefined ? n.label : n.id, ...(n.shape && n.shape !== 'box' ? { shape: n.shape } : {}), ...(g ? { group: g } : {}) });
      else {
        const o = nodes.get(n.id);
        if (n.label !== undefined) o.label = n.label;
        if (n.shape && n.shape !== 'box') o.shape = n.shape;
        if (g && o.group === undefined) o.group = g;
      }
      return n.id;
    };
    let ok = 0;
    const statements = [];
    for (const line of lines.slice(1)) {
      let depth = 0, q = false, cur = '';
      for (const ch of line) {
        if (ch === '"') q = !q;
        if (!q && '[({'.includes(ch)) depth++;
        if (!q && '])}'.includes(ch)) depth = Math.max(0, depth - 1);
        if (!q && depth === 0 && (ch === ';' || ch === ',')) { if (cur.trim()) statements.push(cur.trim()); cur = ''; continue; }
        cur += ch;
      }
      if (cur.trim()) statements.push(cur.trim());
    }
    for (const line of statements) {
      if (/^(classDef|class|style|linkStyle|click|direction|accTitle|accDescr)\b/i.test(line)) continue;
      const sg = /^subgraph\s+(?:([\w.\-]+)\s*\[\s*"?([^\]"]*)"?\s*\]|"([^"]+)"|(.+))\s*$/i.exec(line);
      if (sg) {
        const id = (sg[1] || sg[3] || sg[4] || `g${groups.length}`).trim();
        const gid = 'g_' + id.replace(/\W+/g, '_');
        groups.push({ id: gid, label: mmLabel(sg[2] || sg[3] || sg[4] || id) });
        stack.push(gid);
        continue;
      }
      if (/^end\b/i.test(line)) { stack.pop(); continue; }
      // split a chain into node tokens and the edges between them
      const parts = [], ops = [];
      EDGE_RE.lastIndex = 0;
      let last = 0, m;
      const body = line.replace(/;\s*$/, '');
      while ((m = EDGE_RE.exec(body))) {
        if (m.index === EDGE_RE.lastIndex) EDGE_RE.lastIndex++;
        parts.push(body.slice(last, m.index));
        const op = m[5] || m[7] || '';
        const inl = /^--\|([^|]*)\|>$/.exec(op);  // "--|label|>"
        ops.push({ label: m[3] || m[4] || m[8] || (inl ? inl[1] : ''), style: /\./.test(op) ? 'dashed' : /=/.test(op) ? 'emphasis' : undefined, arrow: !/^(---|===|-\.-|~~~)$/.test(op) && !/-{3,}$|={3,}$/.test(op) });
        last = EDGE_RE.lastIndex;
      }
      parts.push(body.slice(last));
      const groupsOf = parts.map((p) => p.split(/\s*&\s*/).map((x) => touch(mmNode(x))).filter(Boolean));
      if (groupsOf.some((g) => !g.length) && ops.length) return null;  // something it couldn't read: let Mermaid have it
      if (!ops.length && groupsOf[0] && groupsOf[0].length) { ok++; continue; }
      ops.forEach((op, i) => {
        for (const a of groupsOf[i]) for (const b of groupsOf[i + 1]) {
          edges.push({ from: a, to: b, ...(op.label ? { label: mmLabel(op.label) } : {}), ...(op.style ? { style: op.style } : {}), ...(op.arrow ? {} : { arrow: false }) });
        }
      });
      ok++;
    }
    if (nodes.size < 2 || !ok) return null;
    const usedGroups = new Set([...nodes.values()].map((n) => n.group).filter(Boolean));
    return { direction: dir, nodes: [...nodes.values()], edges, ...(usedGroups.size ? { groups: groups.filter((g) => usedGroups.has(g.id)) } : {}) };
  }
  const listOf = (s) => {
    const inner = /\[([\s\S]*)\]/.exec(s);
    if (!inner) return null;
    const out = [];
    const re = /\s*(?:"([^"]*)"|'([^']*)'|([^,]+))\s*,?/g;
    let m;
    while ((m = re.exec(inner[1]))) { const v = (m[1] ?? m[2] ?? m[3] ?? '').trim(); if (v !== '') out.push(v); }
    return out;
  };
  function fromMermaidXY(src) {
    const lines = [];
    for (const l of src.split('\n').map((x) => x.replace(/%%.*$/, '').trim()).filter(Boolean)) {
      const prev = lines[lines.length - 1];
      if (prev && (prev.match(/\[/g) || []).length > (prev.match(/\]/g) || []).length) lines[lines.length - 1] = prev + ' ' + l; else lines.push(l);
    }
    if (!/^xychart(-beta)?\b/i.test(lines[0] || '')) return null;
    let title = '', xs = null, xTitle = '', yTitle = '';
    const series = [];
    for (const l of lines.slice(1)) {
      let m;
      if ((m = /^title\s+"?([^"]*)"?/i.exec(l))) title = m[1];
      else if ((m = /^x-axis\s*(?:"([^"]*)"|([^[\d"-][^[]*?))?\s*(\[.*\])?/i.exec(l))) { xTitle = (m[1] || m[2] || '').trim(); if (m[3]) xs = listOf(m[3]); }
      else if ((m = /^y-axis\s*(?:"([^"]*)"|([^\d"-][^-]*?))?\s*/i.exec(l))) yTitle = (m[1] || m[2] || '').trim();
      else if ((m = /^(bar|line)\s*(?:"([^"]*)")?\s*(\[.*\])/i.exec(l))) series.push({ type: m[1].toLowerCase(), name: m[2] || '', vals: listOf(m[3]) });
    }
    // a series of words, not numbers (a small model's filler), is no series
    for (let i = series.length - 1; i >= 0; i--) if (!series[i].vals || !series[i].vals.some((v) => num(String(v)) !== null || PM.test(String(v)))) series.splice(i, 1);
    if (!series.length) return null;
    let n = Math.max(...series.map((s) => s.vals.length));
    if (xs && xs.length >= 2 && xs.length < n && xs.length >= n * 0.8) { n = xs.length; for (const s of series) s.vals = s.vals.slice(0, n); }
    xs = xs && xs.length >= n ? xs : Array.from({ length: n }, (_, i) => String(i + 1));
    const rows = [];
    for (const s of series) s.vals.forEach((v, i) => {
      const pm = PM.exec(String(v));
      const y = pm ? Number(pm[1]) : num(String(v));
      if (y === null || y === undefined) return;
      rows.push({ x: xs[i], y, ...(pm ? { err: Number(pm[2]) } : {}), ...(series.length > 1 ? { series: s.name || (s.type === 'bar' ? 'Bars' : 'Line') } : {}) });
    });
    if (!rows.length) return null;
    const allYears = xs.every((x) => /^\d{4}$/.test(x));
    const kinds = new Set(series.map((s) => s.type));
    const isLine = kinds.size === 1 && kinds.has('line');
    return { kind: isLine ? 'line' : series.length > 1 ? 'grouped' : 'bar', title, data: allYears ? rows.map((r) => ({ ...r, x: Number(r.x) })) : rows,
      x: { field: 'x', title: xTitle || '' }, y: { field: 'y', title: yTitle || '' }, ...(rows.some((r) => r.err !== undefined) ? { error: 'err' } : {}), ...(series.length > 1 ? { series: 'series' } : {}) };
  }
  function fromMermaidTimeline(src) {
    const lines = src.split('\n').map((l) => l.replace(/%%.*$/, '').trim()).filter(Boolean);
    if (!/^timeline\b/i.test(lines[0] || '')) return null;
    let title = '';
    const events = [];
    let group = -1, prev = null;
    for (const l of lines.slice(1)) {
      let m;
      if ((m = /^title\s+(.+)$/i.exec(l))) { title = mmLabel(m[1]); continue; }
      if (/^section\s+/i.test(l)) { group++; continue; }
      const parts = l.split(/\s*:\s*/);
      if (parts[0] === '' && prev) { prev.detail = [prev.detail, ...parts.slice(1).map(mmLabel)].filter(Boolean).join('; '); continue; }
      if (parts.length >= 2) { prev = { date: mmLabel(parts[0]), label: mmLabel(parts[1]), detail: parts.slice(2).map(mmLabel).join('; '), ...(group >= 0 ? { group } : {}) }; events.push(prev); }
    }
    return events.length ? { kind: 'timeline', title, events } : null;
  }
  /** {lang, src} for a Mermaid block the app draws better itself (flowcharts, xycharts, timelines), or null. */
  function fromMermaid(src) {
    if (/.{2000}/.test(String(src || ''))) return null;  // a line nobody writes, slow to take apart: it stays Mermaid's
    try {
      const s = String(src || '').trim().replace(/^---[\s\S]*?---\s*/, '').replace(/^%%\{[\s\S]*?\}%%\s*/, '');
      const head = (s.split('\n')[0] || '').trim();
      let out = null;
      if (/^(flowchart|graph)\b/i.test(head)) { const d = fromMermaidFlowchart(s); if (d) { checkDiagram(normalizeDiagram(d)); out = { lang: 'diagram', src: JSON.stringify(d, null, 1) }; } }
      else if (/^xychart/i.test(head)) { const c = fromMermaidXY(s); if (c) { checkSimple(c); out = { lang: 'chart', src: JSON.stringify(c, null, 1) }; } }
      else if (/^timeline\b/i.test(head)) { const c = fromMermaidTimeline(s); if (c) out = { lang: 'chart', src: JSON.stringify(c, null, 1) }; }
      return out;
    } catch { return null; }
  }

  // ---------------------------------------------------------------- a table of your own (pasted, or a .csv / .tsv file)
  // The numbers of a chart can come from a table you paste or drop: read here, in the browser, as it is written
  // (commas, tabs or semicolons, quoted fields, a first row of names or none, units in the names or the cells,
  // decimal commas), mapped to x, y, series and error columns by a first guess that needs no AI (guessMap), and made
  // into a simple chart (tableChart). The AI is only ever shown the column names, types and a few sample rows
  // (tableBrief) and answers with a mapping (mapFromAnswer): it never retypes a number. The table's text stays in
  // the chart ("table": {"text", ...}) so it can be mapped again and Copy data gives it back.
  const TABLE_ROWS = 2000, TABLE_COLS = 60, TABLE_CHARS = 8e6;
  const TABLE_NA = /^(|na|n\/a|nan|null|none|nil|-|--|\u2014|\u2013|\?|#n\/a|#div\/0!|#value!|#ref!|missing)$/i;
  const DELIMS = [['\t', 'tabs'], [';', 'semicolons'], [',', 'commas'], ['|', 'bars']];
  /** Records of delimited text (quoted fields, "" for a quote, a line break inside quotes), with where each record
   *  ends in the text. `d` null: fields are set apart by blank space. */
  function splitDelimited(text, d, max = Infinity) {
    const rows = [], ends = [];
    if (d === null) {
      let at = 0;
      for (const line of text.split('\n')) {
        at += line.length + 1;
        if (line.trim()) { rows.push(line.trim().split(/\s+/)); ends.push(Math.min(at, text.length)); if (rows.length >= max) break; }
      }
      return { rows, ends };
    }
    let row = [], cell = '', q = false, was = false;
    const endCell = () => { row.push(was ? cell : cell.trim()); cell = ''; was = false; };
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (q) {
        if (c !== '"') cell += c;
        else if (text[i + 1] === '"') { cell += '"'; i++; }
        else q = false;
        continue;
      }
      if (c === '"' && !was && cell.trim() === '') { q = true; was = true; cell = ''; continue; }
      if (c === d) { endCell(); continue; }
      if (c === '\n') {
        endCell();
        if (row.some((x) => x !== '')) { rows.push(row); ends.push(i + 1); if (rows.length >= max) return { rows, ends }; }
        row = [];
        continue;
      }
      if (!was || c.trim()) cell += c;
    }
    if (cell !== '' || row.length) { endCell(); if (row.some((x) => x !== '')) { rows.push(row); ends.push(text.length); } }
    return { rows, ends };
  }
  /** What separates the fields: the first of tab, semicolon, comma, bar that gives most lines the same number
   *  (two or more) of fields; else blank space, when that does; else the text is one column. */
  function tableDelimiter(text) {
    const cut = text.length > 20000 ? text.slice(0, text.lastIndexOf('\n', 20000) + 1 || 20000) : text;
    const even = (rows) => {
      if (!rows.length) return 0;
      const by = new Map();
      for (const r of rows) by.set(r.length, (by.get(r.length) || 0) + 1);
      const [n, k] = [...by.entries()].sort((a, b) => b[1] - a[1])[0];
      return n >= 2 && k / rows.length >= 0.8 ? n : 0;
    };
    for (const [d, name] of DELIMS) if (even(splitDelimited(cut, d, 40).rows)) return { d, name };
    if (even(splitDelimited(cut, null, 40).rows)) return { d: null, name: 'spaces' };
    return { d: '\n', name: 'one column' };
  }
  /** How a cell that may be a number is written: which mark is its decimal one, as far as it shows. */
  function decimalHint(s) {
    const m = /[-+]?\d[\d.,]*\d|\d/.exec(s);
    if (!m) return null;
    const t = m[0], dot = t.lastIndexOf('.'), com = t.lastIndexOf(',');
    if (dot >= 0 && com >= 0) return dot > com ? '.' : ',';
    if (com >= 0) return /^[-+]?\d{1,3}(,\d{3})+$/.test(t) ? null : ',';   // 1,234 may be either
    if (dot >= 0) return /^[-+]?\d{1,3}(\.\d{3}){2,}$/.test(t) ? ',' : /^[-+]?\d{1,3}\.\d{3}$/.test(t) ? null : '.';
    return null;
  }
  /** A cell as a number ({ v, err, unit }), or null: "1,234.5", "3,14" (dec ','), "300 V", "45%", "4.1 ± 0.3". */
  function cellNumber(s0, dec) {
    let s = String(s0).trim();
    if (!s || /^\d{4}[-/]\d/.test(s)) return null;
    s = s.replace(/^([-+]?\d{1,3})((?: \d{3})+)(?=\D|$)/, (_, a, b) => a + b.replace(/ /g, ''));   // 1 234 567,5
    if (dec === ',') s = s.replace(/(\d)\.(?=\d{3}(\D|$))/g, '$1').replace(/(\d),(?=\d)/g, '$1.');
    const pm = s.length <= 200 && PM.exec(s);
    if (pm) {
      const v = Number(pm[1].replace(/,/g, '')), e = Number(pm[2].replace(/,/g, ''));
      return Number.isFinite(v) && Number.isFinite(e) ? { v, err: e, unit: pm[3] && !/^\d/.test(pm[3]) ? pm[3] : null } : null;
    }
    const v = num(s);
    if (v === null) return null;
    const u = UNIT_END.exec(s);
    return { v, err: null, unit: u && !/e[-+]?\d+$/i.test(s) ? u[1] : null };
  }
  /** A column's name as it is written and the unit in it: "Thrust (mN)", "Thrust [mN]". */
  function headerUnit(name) {
    const m = name.length <= 300 && /^(.*\S)\s*[([]\s*([^()[\]]{1,20}?)\s*[)\]]$/.exec(name);
    return m ? { base: m[1], unit: m[2] } : { base: name, unit: null };
  }
  const ERR_WORD = /(^|[^a-z])(err|error|errors|sd|std|stdev|stddev|sem|se|sigma|unc|uncert|uncertainty|ci|dev|deviation|pm|delta)($|[^a-z])|[±σΔ]/i;
  /** The table in a text: { text, columns, rows, total, capped, header, delimiter, decimal, notes } or an error.
   *  columns: [{ key, name, title, unit, type: 'number' | 'date' | 'text', values, raw, err, distinct, bad }].
   *  opts.header: true or false to say whether the first row is names (else it is worked out). */
  function parseTable(input, opts = {}) {
    let text = String(input == null ? '' : input);
    if (text.length > TABLE_CHARS) throw new Error(`This table is too large to read here (${Math.round(text.length / 1e6)} MB): at most ${TABLE_CHARS / 1e6} MB`);
    text = text.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n').replace(/[\u00A0\u202F\u2009]/g, ' ');
    if (!text.trim()) throw new Error('There is no table here: paste rows of values set apart by commas, tabs or semicolons');
    const { d, name: delimiter } = tableDelimiter(text);
    let { rows: recs, ends } = splitDelimited(text, d === '\n' ? '\u0000' : d);
    if (d === '|') {
      // a Markdown table: the bars at each end are not fields, the row of dashes is not data
      const keep = recs.map((r) => !r.every((c) => /^:?-{2,}:?$|^$/.test(c)));
      ends = ends.filter((_, i) => keep[i]);
      recs = recs.filter((_, i) => keep[i]).map((r) => r.slice(r[0] === '' ? 1 : 0, r[r.length - 1] === '' ? -1 : undefined));
    }
    if (!recs.length) throw new Error('There is no table here: paste rows of values set apart by commas, tabs or semicolons');
    const width = Math.min(TABLE_COLS, Math.max(...recs.slice(0, 200).map((r) => r.length)));
    const notes = [];
    if (Math.max(...recs.slice(0, 200).map((r) => r.length)) > TABLE_COLS) notes.push(`The table has more than ${TABLE_COLS} columns: the first ${TABLE_COLS} are read.`);
    // the decimal mark: a comma when cells show it ("3,14", "1.234,5") and none shows a point
    const hint = { '.': 0, ',': 0 }, colHint = Array.from({ length: width }, () => ({ '.': 0, ',': 0 }));
    for (const r of recs.slice(1, 400)) for (let j = 0; j < width; j++) { const k = r[j] ? decimalHint(r[j]) : null; if (k) { hint[k]++; colHint[j][k]++; } }
    const tableDec = d !== ',' && hint[','] > 0 && hint['.'] === 0 ? ',' : '.';
    const decOf = (j) => (colHint[j][','] > 0 && colHint[j]['.'] === 0 ? ',' : colHint[j]['.'] > 0 ? '.' : tableDec);
    const isNum = (s, j) => cellNumber(s, decOf(j)) !== null;
    // the first row is names when a column of numbers has a word on top, or when no cell of it is a number
    const first = recs[0], below = recs.slice(1, 200);
    const topNum = first.slice(0, width).some((c, j) => c && isNum(c, j));
    const wordOnNumbers = first.slice(0, width).some((c, j) => {
      if (!c || isNum(c, j)) return false;
      const col = below.map((r) => r[j]).filter((x) => x && !TABLE_NA.test(x));
      return col.length > 0 && col.filter((x) => isNum(x, j) || isoDate(x)).length >= col.length * 0.6;
    });
    const header = typeof opts.header === 'boolean' ? opts.header : (recs.length > 1 && (wordOnNumbers || !topNum));
    const body = header ? recs.slice(1) : recs;
    const total = body.length, capped = total > TABLE_ROWS;
    const used = capped ? body.slice(0, TABLE_ROWS) : body;
    if (!used.length) throw new Error('The table has names but no rows of values under them');
    if (capped) notes.push(`The table has ${total.toLocaleString('en-US')} rows: the first ${TABLE_ROWS.toLocaleString('en-US')} are drawn and kept with the figure.`);
    const keys = new Set();
    const keyFor = (base, j) => {
      let k = String(base).replace(/[.[\]\\'"`]/g, ' ').replace(/\s+/g, ' ').trim().replace(/__err$/, ' err') || `Column ${j + 1}`;
      if (k === 'series' || k === 'value' || k === 'error' || k === 'panel') k += ' ';
      let out = k.trim() === k ? k : k.trim() + '_';
      for (let n = 2; keys.has(out); n++) out = `${k.trim()} ${n}`;
      keys.add(out);
      return out;
    };
    const columns = [];
    for (let j = 0; j < width; j++) {
      const name = header && first[j] ? first[j].replace(/\s+/g, ' ').trim() : `Column ${j + 1}`;
      const hu = headerUnit(name), dec = decOf(j);
      const raw = used.map((r) => (r[j] == null ? '' : r[j]));
      const full = raw.filter((x) => !TABLE_NA.test(x));
      const nums = raw.map((x) => (TABLE_NA.test(x) ? null : cellNumber(x, dec)));
      const nNum = nums.filter(Boolean).length, nDate = full.filter((x) => isoDate(x)).length;
      const type = full.length && nNum >= full.length * 0.8 ? 'number' : full.length && nDate >= full.length * 0.8 ? 'date' : 'text';
      const c = { key: keyFor(hu.base, j), name, title: name, unit: hu.unit, type, raw, err: null, bad: 0, values: null, decimal: dec };
      if (type === 'number') {
        c.values = nums.map((x) => (x ? x.v : null));
        c.bad = full.length - nNum;
        if (nums.some((x) => x && x.err !== null)) c.err = nums.map((x) => (x && x.err !== null ? x.err : null));
        const units = new Set(nums.filter(Boolean).map((x) => x.unit || ''));
        if (!c.unit && units.size === 1 && !units.has('')) { c.unit = [...units][0]; c.title = `${name} (${c.unit})`; c.cellUnit = true; }
        if (c.bad) notes.push(`${c.bad} ${c.bad === 1 ? 'cell' : 'cells'} of “${name}” ${c.bad === 1 ? 'is' : 'are'} not ${c.bad === 1 ? 'a number' : 'numbers'} and ${c.bad === 1 ? 'is' : 'are'} left out.`);
      } else if (type === 'date') c.values = raw.map((x) => (isoDate(x) ? x.trim() : null));
      else c.values = raw.map((x) => (x === '' ? null : x));
      c.distinct = new Set(c.values.filter((v) => v !== null)).size;
      c.filled = c.values.filter((v) => v !== null).length;
      columns.push(c);
    }
    while (columns.length > 1 && !columns[columns.length - 1].filled && /^Column \d+$/.test(columns[columns.length - 1].name)) columns.pop();
    const decimal = columns.some((c) => c.type === 'number' && c.decimal === ',' && c.raw.some((x) => /\d,\d/.test(x))) ? ',' : '.';
    const end = capped ? ends[(header ? 1 : 0) + TABLE_ROWS - 1] : text.length;
    return { text: (capped && end ? text.slice(0, end) : text).replace(/\s+$/, '') + '\n', name: opts.name ? String(opts.name) : '', columns,
      rows: used.length, total, capped, header, delimiter, decimal, notes };
  }
  /** Whether a text reads as a table worth offering as a chart's data: two or more columns and rows, with numbers. */
  function looksTabular(text) {
    try {
      const t = parseTable(String(text || '').slice(0, 200000));
      return t.columns.length >= 2 && t.rows >= 2 && t.columns.some((c) => c.type === 'number');
    } catch { return false; }
  }
  const tableCol = (tb, k) => (k == null ? null : tb.columns.find((c) => c.key === k) || tb.columns.find((c) => c.name === k)
    || tb.columns.find((c) => c.name.toLowerCase() === String(k).toLowerCase().trim() || c.key.toLowerCase() === String(k).toLowerCase().trim()) || null);
  const isErrCol = (c) => c.type === 'number' && ERR_WORD.test(headerUnit(c.name).base.replace(/[_\-.]+/g, ' '));
  const stem = (name) => headerUnit(name).base.toLowerCase().replace(/[_\-.]+/g, ' ').replace(ERR_WORD, ' ').replace(/\bof\b/g, ' ').replace(/\s+/g, ' ').trim();
  /** The error column that belongs to a y column: one named after it ("Thrust err", "sd_thrust"), else the only one. */
  function errorFor(tb, y) {
    const errs = tb.columns.filter((c) => c !== y && isErrCol(c));
    if (!errs.length) return null;
    const want = stem(y.name);
    return errs.find((c) => stem(c.name) === want) || errs.find((c) => stem(c.name) && want.includes(stem(c.name)))
      || (errs.length === 1 && (!stem(errs[0].name) || errs.every((c) => !stem(c.name))) ? errs[0] : errs.find((c) => !stem(c.name)) || null);
  }
  /** x of each series in order with no value twice: a line; else points. */
  function sweeps(xs, groups) {
    const by = new Map();
    xs.forEach((x, i) => { if (x === null) return; const g = groups ? groups[i] : ''; if (!by.has(g)) by.set(g, []); by.get(g).push(x); });
    for (const a of by.values()) {
      let up = true, down = true;
      for (let i = 1; i < a.length; i++) { if (!(a[i] > a[i - 1])) up = false; if (!(a[i] < a[i - 1])) down = false; }
      if (!up && !down) return false;
    }
    return true;
  }
  /** Two columns of numbers that are the axes of a grid: every pair of their values once (a field map, a sweep of
   *  two parameters), three or more values along each. */
  function isGrid(a, b) {
    if (!a || !b || a === b || a.type !== 'number' || b.type !== 'number' || a.distinct < 3 || b.distinct < 3) return false;
    const seen = new Set();
    let n = 0;
    for (let i = 0; i < a.values.length; i++) {
      if (a.values[i] === null || b.values[i] === null) continue;
      const k = a.values[i] + '\u0000' + b.values[i];
      if (seen.has(k)) return false;
      seen.add(k); n++;
    }
    return n >= 9 && n >= 0.6 * a.distinct * b.distinct;
  }
  const TABLE_KINDS = [['line', 'Line'], ['scatter', 'Points'], ['bar', 'Bars'], ['hbar', 'Bars, sideways'], ['stacked', 'Stacked bars'], ['area', 'Area'], ['box', 'Box plot'], ['histogram', 'Histogram'], ['heatmap', 'Heat map']];
  /** The chart kind that suits a mapping. */
  function kindFor(tb, m) {
    const x = tableCol(tb, m.x), s = tableCol(tb, m.series);
    if (!x) return 'bar';
    if (m.value && (m.y || []).length === 1 && isGrid(x, tableCol(tb, m.y[0]))) return 'heatmap';
    if (!(m.y || []).length) return x.type === 'number' ? 'histogram' : 'bar';
    if (x.type === 'date') return 'line';
    if (x.type === 'number') return sweeps(x.values, s ? s.raw : null) && x.filled > 2 ? 'line' : 'scatter';
    // names that come several times (many values for each): their spread, as a box plot; one bar would hide them
    if (m.y.length === 1) {
      const seen = new Set();
      for (let i = 0; i < x.values.length; i++) {
        if (x.values[i] === null) continue;
        const k = x.values[i] + '\u0000' + (s ? s.raw[i] : '');
        if (seen.has(k)) return 'box';
        seen.add(k);
      }
    }
    return 'bar';
  }
  /** A first mapping, with no AI: the first column of numbers or dates is x (a first column of names, one to a row,
   *  is x for bars), the other number columns are y (those in the first one's unit), a text column with few values
   *  that repeat is the series, a column named like an error (err, sd, sigma, ±) is the error. */
  function guessMap(tb) {
    const cols = tb.columns.filter((c) => c.filled > 0);
    const numsAll = cols.filter((c) => c.type === 'number');
    const errs = new Set(numsAll.filter(isErrCol));
    // every number column named like an error: they are the values
    if (errs.size === numsAll.length) errs.clear();
    const vals = numsAll.filter((c) => !errs.has(c));
    const texts = cols.filter((c) => c.type === 'text');
    const m = { kind: 'auto', x: null, y: [], series: null, error: null };
    // two columns of numbers that make a grid and a third with a number for each pair: a heat map of the third
    if (vals.length >= 3 && isGrid(vals[0], vals[1])) return { kind: 'heatmap', x: vals[0].key, y: [vals[1].key], series: null, error: null, value: vals[2].key };
    const labels = cols[0] && cols[0].type === 'text' && cols[0].distinct === cols[0].filled && vals.length >= 1 ? cols[0] : null;
    let x = labels || cols.find((c) => (c.type === 'number' && !errs.has(c)) || c.type === 'date') || cols[0] || null;
    // one number column and a text one: the names are x, the numbers y
    if (x && x.type === 'number' && vals.length === 1 && texts.length) x = texts[0];
    if (!x) return m;
    m.x = x.key;
    const s = texts.find((c) => c !== x && c.distinct >= 2 && c.distinct <= 12 && c.distinct < c.filled) || null;
    if (s) m.series = s.key;
    const ys = vals.filter((c) => c !== x);
    if (ys.length) {
      const u = ys[0].unit || '';
      m.y = (s ? ys.slice(0, 1) : ys.filter((c) => (c.unit || '') === u).slice(0, 8)).map((c) => c.key);
      const y0 = tableCol(tb, m.y[0]), e = errorFor(tb, y0);
      if (e) m.error = e.key;
    }
    m.kind = kindFor(tb, m);
    return m;
  }
  /** A mapping made whole against a table: columns that are there, a kind that can be drawn. */
  function saneMap(tb, m0) {
    const m = m0 && typeof m0 === 'object' ? m0 : {};
    const key = (k) => { const c = tableCol(tb, k && typeof k === 'object' ? k.field : k); return c ? c.key : null; };
    const out = { kind: 'auto', x: key(m.x), y: [], series: key(m.series || m.group || m.color), error: key(m.error || m.err) };
    for (const k of Array.isArray(m.y) ? m.y : m.y == null ? [] : [m.y]) { const c = key(k); if (c && !out.y.includes(c) && tableCol(tb, c).type === 'number') out.y.push(c); }
    if (!out.x) { const g = guessMap(tb); out.x = g.x; }
    out.y = out.y.filter((k) => k !== out.x || tb.columns.length === 1);
    if (out.series === out.x || out.y.includes(out.series)) out.series = null;
    if (out.error && (out.error === out.x || out.y.includes(out.error) || tableCol(tb, out.error).type !== 'number')) out.error = null;
    const raw = String(m.kind || m.chart || '').toLowerCase().trim();
    const k = KINDS[raw] || KINDS[raw.replace(/[ _-]?(chart|plot|graph)$/, '')] || 'auto';
    const val = key(m.value || m.z);
    if (val && val !== out.x && !out.y.includes(val) && tableCol(tb, val).type === 'number') out.value = val;
    out.kind = k === 'grouped' ? 'bar' : TABLE_KINDS.some(([id]) => id === k) ? k : kindFor(tb, out);
    if (out.kind === 'heatmap') {
      // x and y are the two axes, the value the number in each cell: the next y column, else the first other one
      const more = out.y.slice(1), free = tb.columns.filter((c) => c.type === 'number' && c.key !== out.x && c.key !== out.y[0] && !isErrCol(c));
      if (!out.value) out.value = more[0] || (free[0] && free[0].key) || null;
      if (!out.y.length && free.length > 1) { out.y = [free[0].key]; if (out.value === free[0].key) out.value = free[1].key; }
      out.y = out.y.slice(0, 1); out.series = null; out.error = null;
      if (!out.value || !out.y.length) { delete out.value; out.kind = kindFor(tb, out); } else if (m.contours) out.contours = true;
    } else delete out.value;
    if (out.kind === 'histogram') { out.y = []; out.error = null; if (tableCol(tb, out.x).type !== 'number') out.kind = 'bar'; }
    else if (!out.y.length) out.kind = tableCol(tb, out.x).type === 'number' ? 'histogram' : out.kind;
    return out;
  }
  /** The simple chart of a table and a mapping. `keep`: the title, subtitle and caption the figure had. Every number
   *  is the table's own (read once, by parseTable); rows with no x or no y are left out. */
  function tableChart(tb, map0, keep = {}) {
    const m = saneMap(tb, map0);
    const x = tableCol(tb, m.x), ys = m.y.map((k) => tableCol(tb, k)), s = tableCol(tb, m.series), e = tableCol(tb, m.error);
    if (!x) throw new Error('Choose the column for x');
    if (m.kind !== 'histogram' && !ys.length) throw new Error('Choose a column of numbers for y');
    const spec = {};
    for (const k of ['title', 'subtitle', 'caption']) if (typeof keep[k] === 'string' && keep[k].trim()) spec[k] = keep[k];
    spec.kind = m.kind;
    const label = (c, i) => (c.type === 'number' ? c.raw[i].trim() : c.values[i]);
    const rows = [];
    let skipped = 0;
    if (m.kind === 'histogram') {
      for (let i = 0; i < tb.rows; i++) { if (x.values[i] === null) { skipped++; continue; } rows.push({ [x.key]: x.values[i] }); }
      spec.x = { field: x.key, title: x.title };
    } else if (m.kind === 'heatmap') {
      const y = ys[0], v = tableCol(tb, m.value);
      for (let i = 0; i < tb.rows; i++) {
        if (x.values[i] === null || y.values[i] === null || v.values[i] === null) { skipped++; continue; }
        rows.push({ [x.key]: x.values[i], [y.key]: y.values[i], [v.key]: v.values[i] });
      }
      spec.x = { field: x.key, title: x.title };
      spec.y = { field: y.key, title: y.title };
      spec.value = { field: v.key, title: v.title };
      // two columns of numbers that make a grid: a continuous field (numeric axes, a colour bar), however small
      if (isGrid(x, y)) spec.continuous = true;
      if (m.contours) spec.contours = true;
    } else if (ys.length === 1) {
      const y = ys[0], ek = e ? e.key : y.err ? `${y.key} error` : null, ev = e ? e.values : y.err;
      for (let i = 0; i < tb.rows; i++) {
        if (x.values[i] === null || y.values[i] === null) { skipped++; continue; }
        const r = { [x.key]: x.values[i], [y.key]: y.values[i] };
        if (s) r[s.key] = label(s, i) == null || label(s, i) === '' ? '(none)' : label(s, i);
        if (ek && ev[i] !== null) r[ek] = ev[i];
        rows.push(r);
      }
      spec.x = { field: x.key, title: x.title };
      spec.y = { field: y.key, title: y.title };
      if (s) spec.series = s.type === 'number' ? { field: s.key, title: s.title } : s.key;
      if (ek) spec.error = ek;
    } else {
      // several y columns: one series for each, named as the column is (without the unit they share)
      const units = new Set(ys.map((c) => c.unit || ''));
      const unit = units.size === 1 && !units.has('') ? [...units][0] : null;
      const names = ys.map((c) => (unit && !c.cellUnit ? headerUnit(c.name).base : c.name));
      const errOf = ys.map((c) => (m.error ? errorFor(tb, c) : null));
      const errVals = ys.map((c, j) => (errOf[j] ? errOf[j].values : m.error ? c.err : null));
      for (let i = 0; i < tb.rows; i++) {
        if (x.values[i] === null) { skipped++; continue; }
        ys.forEach((y, j) => {
          if (y.values[i] === null) return;
          const sv = s ? (label(s, i) == null || label(s, i) === '' ? '(none)' : label(s, i)) : null;
          const r = { [x.key]: x.values[i], series: s ? `${sv}, ${names[j]}` : names[j], value: y.values[i] };
          if (errVals[j] && errVals[j][i] !== null) r.error = errVals[j][i];
          rows.push(r);
        });
      }
      // what the y axis says: the words the names share, with the unit; else the names
      const words = names.map((n) => n.split(/\s+/));
      const shared = words[0].filter((w) => words.every((ws) => ws.includes(w)));
      const joined = names.join(', ');
      spec.x = { field: x.key, title: x.title };
      spec.y = { field: 'value', title: unit ? `${shared.join(' ') || 'Value'} (${unit})` : joined.length <= 48 ? joined : 'Value' };
      spec.series = 'series';
      if (rows.some((r) => r.error !== undefined)) spec.error = 'error';
    }
    if (!rows.length) throw new Error('No row has both an x and a y value in these columns');
    spec.data = rows;
    spec.table = { text: tb.text, ...(tb.name ? { name: tb.name } : {}), header: tb.header, map: { kind: m.kind, x: m.x, y: m.y, series: m.series, error: m.error, ...(m.value ? { value: m.value } : {}), ...(spec.contours ? { contours: true } : {}) } };
    return { spec, map: m, skipped, rows: rows.length };
  }
  /** A chart drawn from a table as the text of its block: a row of data to a line, the table on one line. */
  function tableBlock(spec) {
    const lines = [];
    for (const [k, v] of Object.entries(spec)) {
      if (k === 'data' && Array.isArray(v)) lines.push(' "data": [\n' + v.map((r) => '  ' + JSON.stringify(r)).join(',\n') + '\n ]');
      else lines.push(' ' + JSON.stringify(k) + ': ' + JSON.stringify(v));
    }
    return '{\n' + lines.join(',\n') + '\n}';
  }
  /** The table kept in a chart ({ table, map }), read again, or null. */
  function tableOf(spec) {
    const t = spec && typeof spec === 'object' && !Array.isArray(spec) ? spec.table : null;
    if (!t || typeof t !== 'object' || typeof t.text !== 'string' || !t.text.trim()) return null;
    try {
      const table = parseTable(t.text, { header: typeof t.header === 'boolean' ? t.header : undefined, name: typeof t.name === 'string' ? t.name : '' });
      return { table, map: saneMap(table, t.map) };
    } catch { return null; }
  }
  /** What the AI is shown of a table: its columns (name, type, unit, how many different values) and a few sample
   *  rows as they are written. Never the table. */
  function tableBrief(tb, samples = 3) {
    const n = Math.min(samples, tb.rows);
    return {
      rows: tb.total,
      columns: tb.columns.map((c) => ({ name: c.key, type: c.type, ...(c.unit ? { unit: c.unit } : {}), distinct: c.distinct })),
      sample: Array.from({ length: n }, (_, i) => tb.columns.map((c) => String(c.raw[i]).slice(0, 40))),
    };
  }
  /** The block that asks the AI for a mapping, and what is said with it. It holds the brief and no data. */
  function mappingRequest(tb, ask, again = 0) {
    const g = guessMap(tb);
    // `again`: asked once more after an answer that could not be used (the server keeps one answer for one request)
    const src = JSON.stringify({ kind: g.kind, title: '', x: g.x, y: g.y, series: g.series, error: g.error,
      ...(ask && String(ask).trim() ? { asked: String(ask).trim().slice(0, 600) } : {}), ...(again ? { attempt: again + 1 } : {}), table: tableBrief(tb) }, null, 1);
    const error = 'This chart is drawn from a table the app holds: "table" lists its columns (name, type, unit, number of '
      + 'different values) and a few sample rows; the rows themselves are joined in by the app, so write NO "data" and no '
      + 'numbers. Choose the mapping' + (ask && String(ask).trim() ? ' for what was asked ("asked")' : '') + ': reply with ONLY a ```chart block holding '
      + '{"kind": one of ' + TABLE_KINDS.map(([k]) => k).join(', ') + ', "title": a short title that says what is shown, "x": a column name, '
      + '"y": [one or more number column names], "series": a column name or null, "error": a column name or null}. For a heatmap '
      + '(a number for each pair of two columns) "x" and "y" are the two columns and "value" the number\'s column. Use the '
      + 'column names exactly as listed.';
    return { src, error };
  }
  /** The mapping in the AI's answer (a block's text or an object), checked against the table; null when it names
   *  no column of it. Numbers in the answer are ignored: the data is the table's. */
  function mapFromAnswer(tb, answer) {
    let o = answer;
    if (typeof answer === 'string') {
      const m = /```[^\n]*\n([\s\S]*?)\n?```/.exec(answer);
      try { o = parseJSONRaw((m ? m[1] : answer).trim(), 'chart'); } catch { return null; }
    }
    if (!o || typeof o !== 'object' || Array.isArray(o)) return null;
    const f = (v) => (v && typeof v === 'object' && !Array.isArray(v) ? v.field : v);
    const ys = (Array.isArray(o.y) ? o.y : o.y == null ? [] : [o.y]).map(f);
    if (!tableCol(tb, f(o.x)) && !ys.some((k) => tableCol(tb, k))) return null;
    const map = saneMap(tb, { kind: o.kind || o.chart, x: f(o.x), y: ys, series: f(o.series || o.group || o.color), error: f(o.error), value: f(o.value || o.z) });
    const title = typeof o.title === 'string' ? o.title.trim().slice(0, 200) : o.title && typeof o.title.text === 'string' ? o.title.text.trim().slice(0, 200) : '';
    return { map, title };
  }
  /** Ask the user's AI for a mapping of this table: { map, title } or { error }. Only the brief is sent (through the
   *  block repair request, which asks for one corrected block). */
  async function askMapping(tb, ask, signal, again = 0) {
    const { src, error } = mappingRequest(tb, ask, again);
    let d;
    try {
      const r = await fetch('/api/blocks/repair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ lang: 'chart', src, error, asked: true }), ...(signal ? { signal } : {}) });
      if (!r.ok) { let why = ''; try { why = (await r.json()).detail || ''; } catch { /* no reason given */ } return { error: why || 'Your AI could not be asked.' }; }
      d = await r.json();
    } catch { return { error: 'Your AI could not be reached.' }; }
    if (d && d.stopped) return { error: 'Stopped.' };
    const got = d && d.src ? mapFromAnswer(tb, d.src) : null;
    return got || { error: (d && d.error) || 'Your AI gave no mapping for these columns.' };
  }

  // ---------------------------------------------------------------- saving
  function toCSV(rows) {
    const keys = [...new Set(rows.flatMap((r) => (r && typeof r === 'object' ? Object.keys(r) : [])))];
    const cell = (v) => { const s = v == null ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    return [keys.join(','), ...rows.map((r) => keys.map((k) => cell(r[k])).join(','))].join('\n') + '\n';
  }
  function inlineValues(spec) {
    // a figure of panels: every panel's rows, each with its panel's letter
    if (isPanels(spec)) return panelSpecs(spec).flatMap((p, i) => (inlineValues(p) || []).map((r) => (r && typeof r === 'object' && !Array.isArray(r) ? { panel: String.fromCharCode(97 + i), ...r } : r)));
    if (isSimple(spec)) return Array.isArray(spec.data) ? spec.data : spec.data && spec.data.values ? spec.data.values : spec.events || null;
    const out = [];
    const take = (s) => { if (s && s.data && Array.isArray(s.data.values)) out.push(s.data.values); (s && s.layer || []).forEach(take); };
    take(spec);
    return out[0] || null;
  }
  const slug = (spec, fallback) => {
    const t = spec && (typeof spec.title === 'string' ? spec.title : spec.title && spec.title.text);
    // a dash between words ("Dose–response") is a hyphen in the name, not dropped ("Doseresponse")
    return (String(t || fallback).replace(/[\u2010-\u2015\u2212]/g, '-').replace(/[^\w\- ]+/g, '').trim().replace(/\s+/g, '-')
      .replace(/-{2,}/g, '-').replace(/^-|-$/g, '').slice(0, 60) || fallback);
  };
  async function pngOfSvg(svgText, w, h, scale) {
    const img = new Image();
    img.decoding = 'sync';
    const url = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svgText);
    await new Promise((res, rej) => { img.onload = res; img.onerror = () => rej(new Error('the image did not draw')); img.src = url; });
    const c = document.createElement('canvas');
    c.width = Math.ceil(w * scale); c.height = Math.ceil(h * scale);
    const g = c.getContext('2d');
    g.fillStyle = '#FFFFFF'; g.fillRect(0, 0, c.width, c.height);
    g.drawImage(img, 0, 0, c.width, c.height);
    return new Promise((res) => c.toBlob(res, 'image/png'));
  }
  const say = (msg, kind = 'ok') => { const rb = window.__rb; if (rb && rb.toast) rb.toast(msg, kind); };
  /** a saved chart's width: a paper's column ("size": "single" or "double"), else a comfortable figure width */
  // (no size given: the width it has on screen, so the file is the figure that was shown, ticks and wrapping alike)
  const printWidth = (spec) => PRINT[String((spec && spec.size) || '').toLowerCase()] || roomWidth();
  async function pngBlob(make) {
    for (const scale of [3, 2, 1]) { const b = await make(scale); if (b) return b; }
    return null;
  }
  // A figure saved for a journal target ({ svg, w, h, kind, target }): the SVG says its size in mm, the PNG has the
  // venue's resolution at that width (600 DPI, written into the file), both through Edit figure's own exports
  // (static/figedit.js), so the quick Save buttons and the editor give the same file.
  const targetSize = (r) => ({ size: { preset: r.target.preset, w: +r.target.mm.toFixed(3), unit: 'mm' } });
  const targetSvg = (r) => window.RBFigEdit.physicalSvg(r, targetSize(r));
  async function targetPng(r) {
    const FE = window.RBFigEdit;
    const { canvas, dpi } = await FE.rasterize(r, targetSize(r), r.target.dpi);
    if (dpi < r.target.dpi - 0.5) say(`Saved at ${Math.round(dpi)} DPI: the figure is too large for ${r.target.dpi} DPI in this window.`, 'info');
    return FE.pngWithDpi(canvas, dpi);
  }
  /** A drawing { svg, w, h, kind, target } saved as a TIFF: at the journal target's resolution and width, else
   *  600 DPI at the size it has (static/figedit.js tiffOf: RGB, LZW, the resolution written in). */
  async function saveTiff(r, name) {
    const FE = window.RBFigEdit, want = r.target ? r.target.dpi : 600;
    const { canvas, dpi } = await FE.rasterize(r, r.target ? targetSize(r) : null, want);
    const blob = FE.tiffOf(canvas, dpi);
    if (!blob) { say('This figure is too large to save as a picture. Try Save SVG.', 'error'); return; }
    if (dpi < want - 0.5) say(`Saved at ${Math.round(dpi)} DPI: the figure is too large for ${want} DPI in this window.`, 'info');
    B.saveFile(name + '.tif', 'image/tiff', blob);
  }
  /** The same drawing saved as an EPS at its print size: vectors, the words as outlines (app/figpdf.py to_eps). */
  async function saveEps(r, name) {
    const FE = window.RBFigEdit, st = r.target ? targetSize(r) : null, ps = FE.printSize(r, st);
    const vec = await FE.vectorEps(FE.physicalSvg(r, st), ps.w * 0.75, ps.h * 0.75, name);
    if (vec.blob) {
      B.saveFile(name + '.eps', 'application/postscript', vec.blob);
      if (vec.flattened) say(`Saved. An EPS holds no see-through colours: ${vec.flattened} ${vec.flattened === 1 ? 'was' : 'were'} made solid. Edit figure saves a PDF that keeps them.`, 'info');
      return;
    }
    const pic = await FE.rasterize(r, st, 300);
    B.saveFile(name + '.eps', 'application/postscript', FE.epsOf(pic.canvas, ps.w * 0.75, ps.h * 0.75));
    say(`Saved the EPS as a picture at ${Math.round(pic.dpi)} DPI: the figure couldn’t be drawn as vectors${vec.why ? ` (${vec.why})` : ''}.`, 'info');
  }
  /** A chart's or diagram's SVG with its maths typeset (static/figmath.js); unchanged when it has none. */
  const mathSvg = async (svg) => (window.RBFigMath && window.RBFigMath.has(svg) ? window.RBFigMath.svg(svg) : svg);
  const sized = (svg) => { const m = /<svg\b[^>]*>/i.exec(svg) || ['']; const a = (n) => parseFloat((new RegExp(`\\s${n}="([\\d.]+)`).exec(m[0]) || [0, '0'])[1]); return { w: a('width'), h: a('height') }; };
  /** A chart as a file in the paper colours: { svg, w, h, kind, target } (target: the journal it is for, or null). */
  async function paperChart(src) {
    const spec = parseJSON(src, 'chart');
    if (isSimple(spec) && checkSimple(spec) === 'timeline') {
      const T = figTarget(window.RBFigEdit ? window.RBFigEdit.styleIn(spec) : null, spec.size, true);
      const r = styledTimeline(spec, paper(), T && !T.own ? Math.round(T.w) : 640);
      const svg = await mathSvg(r.svg);
      return T && r.w > 0 ? { svg, w: r.w, h: r.h, kind: 'timeline', target: { ...T, k: T.w / r.w } } : { svg, w: r.w, h: r.h, kind: 'timeline', target: null };
    }
    const view = await vegaView(spec, paper(), 'none', printWidth(spec), null, { venue: true });
    try { const svg = await mathSvg(await view.toSVG()), z = sized(svg); return { svg, w: z.w, h: z.h, kind: 'chart', target: view._rbTarget && z.w > 0 ? { ...view._rbTarget, k: view._rbTarget.w / z.w } : null }; } finally { view.finalize(); }
  }

  // ---------------------------------------------------------------- Open larger (charts and diagrams)
  // A window-sized view of a figure: a diagram can be dragged and zoomed (wheel or pinch, + and -, Fit), a chart is
  // drawn again at the window's width. Esc, Close or a click outside closes it; the keyboard starts on Close (in the
  // Mac window's WebKit the keys otherwise stayed behind the sheet).
  const BIG_CSS = `
.fg-big{position:fixed;inset:0;z-index:2000;background:rgba(15,18,20,.55);display:flex;align-items:center;justify-content:center;padding:24px}
.fg-big-card{background:var(--sheet,#F7F7F4);color:var(--ink,#15181B);border-radius:10px;box-shadow:0 20px 60px rgba(0,0,0,.35);width:min(1400px,100%);height:min(920px,100%);display:flex;flex-direction:column;overflow:hidden}
.fg-big-bar{display:flex;align-items:center;gap:4px;padding:8px 10px 8px 16px;border-bottom:1px solid var(--rule,#D5D7D1);font:13px var(--sans,system-ui,sans-serif)}
.fg-big-bar .t{flex:1;min-width:0;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fg-big-bar button{font:12.5px var(--sans,system-ui,sans-serif);background:none;border:1px solid transparent;color:var(--ink-2,#61676C);padding:4px 9px;border-radius:6px;cursor:pointer}
.fg-big-bar button:hover{color:var(--ink,#15181B);border-color:var(--rule,#D5D7D1)}
.fg-big-stage{flex:1;position:relative;overflow:hidden;cursor:grab;touch-action:none;background:var(--sheet,#F7F7F4)}
.fg-big-stage.dragging{cursor:grabbing}
.fg-big-stage>.fg-big-pan{position:absolute;left:0;top:0;transform-origin:0 0}
.fg-big-stage>.fg-big-pan svg{display:block}
.fg-big-chart{flex:1;overflow:auto;display:flex;align-items:flex-start;justify-content:center;padding:18px}
.fg-big-chart svg{max-width:100%;height:auto}
`;
  let bigCSS = false, bigClose = null;
  function bigSheet(title, body, extra = []) {
    if (bigClose) bigClose();
    if (!bigCSS) { const st = document.createElement('style'); st.textContent = BIG_CSS; document.head.appendChild(st); bigCSS = true; }
    const btn = (label, fn, tip) => { const b = document.createElement('button'); b.type = 'button'; b.textContent = label; if (tip) b.title = tip; b.onclick = fn; return b; };
    const sheet = document.createElement('div');
    sheet.className = 'fg-big'; sheet.setAttribute('role', 'dialog'); sheet.setAttribute('aria-modal', 'true'); sheet.setAttribute('aria-label', title);
    const card = document.createElement('div'); card.className = 'fg-big-card';
    const bar = document.createElement('div'); bar.className = 'fg-big-bar';
    const t = document.createElement('span'); t.className = 't'; t.textContent = title;
    const close = () => { sheet.remove(); window.removeEventListener('keydown', onKey, true); bigClose = null; };
    const onKey = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); close(); return; }
      for (const x of extra) if (x.key && x.key.includes(e.key)) { e.preventDefault(); x.run(); }
    };
    const closeBtn = btn('Close', close, 'Close (Esc)');
    bar.append(t, ...extra.map((x) => btn(x.label, x.run, x.tip)), closeBtn);
    card.append(bar, body);
    sheet.append(card);
    sheet.addEventListener('click', (e) => { if (e.target === sheet) close(); });
    document.body.appendChild(sheet);
    window.addEventListener('keydown', onKey, true);
    bigClose = close;
    requestAnimationFrame(() => closeBtn.focus({ preventScroll: true }));
    return sheet;
  }
  /** A diagram, larger: dragged to move, zoomed with the wheel, a pinch or the buttons, fitted to start. */
  async function openDiagramLarger(src, dark) {
    const r = await diagramText(src, theme(!!dark), Math.max(760, Math.min(1300, window.innerWidth - 120)));
    const stage = document.createElement('div'); stage.className = 'fg-big-stage';
    const pan = document.createElement('div'); pan.className = 'fg-big-pan'; pan.innerHTML = r.svg;
    const svg = pan.querySelector('svg');
    if (svg) { svg.setAttribute('width', String(r.w)); svg.setAttribute('height', String(r.h)); }
    stage.append(pan);
    let k = 1, x = 0, y = 0;
    const apply = () => { pan.style.transform = `translate(${x}px, ${y}px) scale(${k})`; };
    const fit = () => { const W = stage.clientWidth, H = stage.clientHeight; k = Math.min(2, Math.max(0.1, Math.min((W - 40) / r.w, (H - 40) / r.h))); x = (W - r.w * k) / 2; y = Math.max(20, (H - r.h * k) / 2); apply(); };
    const zoomAt = (f, cx = stage.clientWidth / 2, cy = stage.clientHeight / 2) => {
      const nk = Math.min(6, Math.max(0.1, k * f)); x = cx - (cx - x) * (nk / k); y = cy - (cy - y) * (nk / k); k = nk; apply();
    };
    stage.addEventListener('wheel', (e) => { e.preventDefault(); const b = stage.getBoundingClientRect(); zoomAt(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0025)), e.clientX - b.left, e.clientY - b.top); }, { passive: false });
    let drag = null;
    stage.addEventListener('pointerdown', (e) => { drag = { px: e.clientX, py: e.clientY, x, y }; stage.setPointerCapture(e.pointerId); stage.classList.add('dragging'); });
    stage.addEventListener('pointermove', (e) => { if (!drag) return; x = drag.x + e.clientX - drag.px; y = drag.y + e.clientY - drag.py; apply(); });
    const end = () => { drag = null; stage.classList.remove('dragging'); };
    stage.addEventListener('pointerup', end); stage.addEventListener('pointercancel', end);
    stage.addEventListener('dblclick', fit);
    bigSheet((r.d && r.d.title) || 'Diagram', stage, [
      { label: '−', tip: 'Zoom out (-)', key: ['-', '_'], run: () => zoomAt(1 / 1.25) },
      { label: '+', tip: 'Zoom in (+)', key: ['+', '='], run: () => zoomAt(1.25) },
      { label: 'Fit', tip: 'Fit to the window (0)', key: ['0'], run: fit },
    ]);
    requestAnimationFrame(fit);
    return { stage, fit, zoomAt, state: () => ({ k, x, y }) };
  }
  /** A chart, larger: drawn again at the width of the window, with its own hover and zoom. */
  async function openChartLarger(src, dark) {
    const spec = parseJSON(src, 'chart');
    const body = document.createElement('div'); body.className = 'fg-big-chart';
    const title = (spec.title && (spec.title.text || spec.title)) || 'Chart';
    bigSheet(Array.isArray(title) ? title.join(' ') : String(title), body);
    const width = Math.max(560, Math.min(1240, window.innerWidth - 160));
    if (isSimple(spec) && checkSimple(spec) === 'timeline') { body.innerHTML = styledTimeline(spec, theme(!!dark), width).svg; return; }
    const holder = document.createElement('div'); body.append(holder);
    holder._rbView = await vegaView(spec, theme(!!dark), 'svg', width, holder);
  }
  /** A timeline with the style kept in its block (static/figedit.js). */
  function styledTimeline(spec, t, width) {
    const FE = window.RBFigEdit, st = FE ? FE.drawStyle(spec) : null;
    if (!st) return timelineSvg(spec, t, width);
    const r = timelineSvg(FE.restyleTimeline(FE.bare(spec), st), FE.theme(t, st), FE.chartWidth(st, width));
    return { ...r, svg: FE.finishSvg(r.svg, st) };
  }
  const darkNow = () => (window.RBVisuals && window.RBVisuals.darkTheme ? !!window.RBVisuals.darkTheme() : false);

  B.register('chart', {
    label: 'chart',
    ready: loadVega,
    async draw(src, ctx) {
      const spec = parseJSON(src, 'chart');
      checkChart(spec);
      const t = theme(!!(ctx && ctx.dark));
      const width = roomWidth();
      if (isSimple(spec) && checkSimple(spec) === 'timeline') {
        const r = styledTimeline(spec, t, width);
        const box = document.createElement('div');
        box.className = 'rb-chart rb-timeline';
        box.innerHTML = r.svg;
        const svg = box.querySelector('svg');
        if (svg) { svg.style.maxWidth = '100%'; svg.style.height = 'auto'; }
        return box;
      }
      const box = document.createElement('div');
      box.className = 'rb-chart';
      const view = await vegaView(spec, t, 'svg', width, box, { venue: true });
      box._rbView = view;
      const svg = box.querySelector('svg');
      // its maths typeset where it is drawn (the labels Vega wrote with the TeX in them)
      if (svg && window.RBFigMath && window.RBFigMath.has(svg.outerHTML)) await window.RBFigMath.inPlace(svg).catch(() => {});
      if (svg) { svg.style.maxWidth = '100%'; svg.style.height = 'auto'; svg.setAttribute('role', 'img');
        svg.setAttribute('aria-label', slug(spec, 'chart').replace(/-/g, ' ')); }
      // what the figure check could not repair, as a small chip under the chart
      const chip = checkChip(view._rbCheck);
      if (chip) box.append(chip);
      return box;
    },
    save: [
      { label: 'Open larger', async run(src) { await openChartLarger(src, darkNow()); } },
      { label: 'Save SVG', async run(src) {
        const spec = parseJSON(src, 'chart');
        const r = await paperChart(src);
        B.saveFile(slug(spec, r.kind) + '.svg', 'image/svg+xml', r.target ? targetSvg(r) : asFile(r.svg, 'chart'));
      } },
      { label: 'Save PNG', async run(src) {
        const spec = parseJSON(src, 'chart');
        let blob;
        if (targetNow() || figTarget(window.RBFigEdit ? window.RBFigEdit.styleIn(spec) : null)) {
          // for a journal: the venue's resolution at the column's true width
          const r = await paperChart(src);
          if (r.target) { blob = await targetPng(r); if (blob) { B.saveFile(slug(spec, r.kind) + '.png', 'image/png', blob); return; } }
        }
        if (isSimple(spec) && checkSimple(spec) === 'timeline') {
          const r = styledTimeline(spec, paper(), 640);
          blob = await pngBlob((scale) => pngOfSvg(r.svg, r.w, r.h, scale));
        } else {
          const view = await vegaView(spec, paper(), 'none', printWidth(spec));
          view.background('#FFFFFF');
          // with maths in its words: drawn from its typeset SVG (Vega's own picture has the TeX as written)
          const svg = await mathSvg(await view.toSVG());
          if (svg.includes('rb-math-label')) {
            const z = sized(svg);
            view.finalize();
            blob = await pngBlob((scale) => pngOfSvg(svg, z.w, z.h, scale));
            if (!blob) { say('This chart is too large to save as a picture. Try Save SVG.', 'error'); return; }
            B.saveFile(slug(spec, 'chart') + '.png', 'image/png', blob);
            return;
          }
          // 3x for papers and slides; a canvas too big to encode gives no image (toBlob hands back null, and the
          // download went to the address "null"), so it steps down to 2x and 1x before giving up
          blob = await pngBlob(async (scale) => { const canvas = await view.toCanvas(scale); return new Promise((res) => canvas.toBlob(res, 'image/png')); });
          view.finalize();
        }
        if (!blob) { say('This chart is too large to save as a picture. Try Save SVG.', 'error'); return; }
        B.saveFile(slug(spec, 'chart') + '.png', 'image/png', blob);
      } },
      { label: 'Save TIFF', async run(src) { const r = await paperChart(src); await saveTiff(r, slug(parseJSON(src, 'chart'), r.kind)); } },
      { label: 'Save EPS', async run(src) { const r = await paperChart(src); await saveEps(r, slug(parseJSON(src, 'chart'), r.kind)); } },
      { label: 'Copy data', async run(src) {
        const spec = parseJSON(src, 'chart');
        // a chart drawn from your table: the table as you gave it
        const kept = tableOf(spec);
        if (kept) {
          try { await navigator.clipboard.writeText(kept.table.text); say(`Copied the table (${kept.table.rows} rows)`); }
          catch { B.saveFile(kept.table.name || 'chart-data.csv', 'text/csv', kept.table.text); }
          return;
        }
        const rows = inlineValues(spec);
        if (!rows || !rows.length) { say('This chart has no data of its own to copy.', 'info'); return; }
        const csv = toCSV(rows);
        try { await navigator.clipboard.writeText(csv); say(`Copied ${rows.length} rows as CSV`); }
        catch { B.saveFile('chart-data.csv', 'text/csv', csv); }
      } },
    ],
  });

  B.register('diagram', {
    label: 'diagram',
    ready: loadElk,
    async draw(src, ctx) {
      const r = await diagramText(src, theme(!!(ctx && ctx.dark)), roomWidth(), { venue: true });
      const box = document.createElement('div');
      box.className = 'rb-diagram';
      // centred when it fits (auto margins); wider, it starts at the left and scrolls: the figure box centres
      // its contents, which would put a wider one's left side out of reach, so it aligns to the start once
      // the diagram is in it
      box.style.margin = '0 auto';
      requestAnimationFrame(() => { if (box.parentElement) box.parentElement.style.justifyContent = 'flex-start'; });
      box.innerHTML = r.svg;
      const svg = box.querySelector('svg');
      // fits the chat's width: scaled down only as far as its smallest words stay readable (10 px on screen). A
      // diagram wider than that is shown whole, fitted, as an overview of its shape (a sideways scroll showed a
      // slice of it), marked as one, and a click on it opens it larger, readable, to drag and zoom.
      const room = roomWidth(), MIN = READ_MIN;
      if (svg) {
        svg.style.height = 'auto';
        if (r.w <= room) { svg.style.maxWidth = '100%'; }
        else { svg.style.width = '100%'; svg.style.maxWidth = room + 'px'; }
      }
      const scale = Math.min(1, room / r.w);
      box.dataset.scale = scale.toFixed(2);
      box.dataset.layoutW = String(room);  // a saved file keeps this arrangement (paperDiagram)
      if (scale < MIN) {
        box.dataset.overview = '1';
        box.style.cursor = 'zoom-in';
        box.title = 'Click to open larger';
        box.style.position = 'relative';
        const tag = document.createElement('div');
        tag.className = 'rb-overview-tag';
        tag.textContent = 'Overview: click to open larger and read it';
        tag.style.cssText = 'position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);font:600 12.5px var(--sans,system-ui,sans-serif);'
          + 'padding:7px 14px;border-radius:16px;background:var(--ink,#15181B);color:var(--sheet,#F7F7F4);box-shadow:0 2px 10px rgba(0,0,0,.18);'
          + 'pointer-events:none;white-space:nowrap;opacity:.92';
        box.append(tag);
        box.addEventListener('click', () => openDiagramLarger(src, !!(ctx && ctx.dark)));
      }
      return box;
    },
    save: [
      { label: 'Open larger', async run(src) { await openDiagramLarger(src, darkNow()); } },
      { label: 'Save SVG', async run(src, fig) {
        const r = await paperDiagram(src, fig);
        B.saveFile(slug(r.d, 'diagram') + '.svg', 'image/svg+xml', r.target ? targetSvg({ ...r, kind: 'diagram' }) : asFile(r.svg, 'diagram'));
      } },
      { label: 'Save PNG', async run(src, fig) {
        const r = await paperDiagram(src, fig);
        const file = r.target ? '' : asFile(r.svg, 'diagram');
        const blob = r.target ? await targetPng({ ...r, kind: 'diagram' }) : await pngBlob((scale) => pngOfSvg(file, r.w, r.h, scale));
        if (!blob) { say('This diagram is too large to save as a picture. Try Save SVG.', 'error'); return; }
        B.saveFile(slug(r.d, 'diagram') + '.png', 'image/png', blob);
      } },
      { label: 'Save TIFF', async run(src, fig) { const r = await paperDiagram(src, fig); await saveTiff({ ...r, kind: 'diagram' }, slug(r.d, 'diagram')); } },
      { label: 'Save EPS', async run(src, fig) { const r = await paperDiagram(src, fig); await saveEps({ ...r, kind: 'diagram' }, slug(r.d, 'diagram')); } },
    ],
  });

  /** A chart as a file: drawn in the paper colours at its print width (static/figexport.js makes it standalone). */
  async function paperChartSvg(src) {
    const spec = parseJSON(src, 'chart');
    if (isSimple(spec) && checkSimple(spec) === 'timeline') return styledTimeline(spec, paper(), 640).svg;
    return (await paperChart(src)).svg;
  }
  /** A diagram as a file, in the paper colours and arranged as it is on screen (it was laid out again at 900 px,
   *  so the saved file didn't look like the one you saw). Only one shown as an overview, too small to read, is
   *  laid out for a page instead. */
  async function paperDiagram(src, fig) {
    const shown = fig && fig.querySelector && fig.querySelector('.rb-diagram');
    const w = shown && shown.dataset.layoutW && shown.dataset.overview !== '1' ? +shown.dataset.layoutW : 900;
    return diagramText(src, paper(), w || 900, { venue: true });
  }
  // ---------------------------------------------------------------- drawings Mermaid makes itself
  /* A sequence, class, state, ER, Gantt or pie diagram is drawn by Mermaid (static/visuals.js), not by the renderers
   * above. What of a figure's rules reaches it:
   *   style      its look's type face, text size and anatomy, and the charts' palette for anything that is a series
   *              (static/figedit.js mermaidSource writes them into the block's init directive)
   *   journal    it is shown and saved on the column's width (never enlarged, made smaller only to fit the column and
   *              the venue's tallest figure), its text is set no smaller than the venue's floor, a Gantt chart is laid
   *              out at the column's width, and PNG and TIFF are saved at the venue's resolution
   *   saves      SVG, PNG, TIFF and EPS under More, PDF and the rest in Edit figure: the same exporters as a chart's
   *   caption    kept in the block ("%% caption: ..."), numbered with the other figures
   *   the check  measured on the drawing: text under the floor at print size, text past the figure's edge. Its
   *              title, units, series count and overlapping text are not judged and nothing is repaired (the app
   *              has no model of a Mermaid drawing to change), and the chip under the figure says so. */
  /** A Gantt chart's dates, thinned until none lies on the next (Mermaid writes one at every tick whatever the
   *  width: at a column's width they ran into each other). `svg` is in the page, so its text can be measured. */
  function thinGanttDates(svg) {
    const ticks = [...svg.querySelectorAll('.grid .tick')].map((g) => ({ g, t: g.querySelector('text') })).filter((x) => x.t && x.t.textContent.trim());
    if (ticks.length < 3) return 0;
    const box = ticks.map((x) => x.t.getBoundingClientRect());
    if (!box.some((b) => b.width > 0)) return 0;
    const order = ticks.map((x, i) => i).sort((a, b) => box[a].left - box[b].left);
    let step = 1;
    const clear = (n) => { let last = null; for (let i = 0; i < order.length; i += n) { const b = box[order[i]]; if (last && b.left < last.right + 4) return false; last = b; } return true; };
    while (step < order.length && !clear(step)) step++;
    if (step === 1) return 0;
    order.forEach((ix, i) => { if (i % step) ticks[ix].t.setAttribute('display', 'none'); });
    return step;
  }
  /** Mermaid's drawing (SVG text) with what the app repairs on it done: measured in a hidden corner of the page. */
  function mermaidRepaired(raw) {
    if (!/class="[^"]*\bgrid\b/.test(raw) || !/\btick\b/.test(raw)) return raw;
    const host = document.createElement('div');
    host.style.cssText = 'position:absolute;left:-99999px;top:0;width:2000px;visibility:hidden;pointer-events:none';
    try {
      host.innerHTML = raw;
      document.body.append(host);
      const svg = host.querySelector('svg');
      if (!svg || !thinGanttDates(svg)) return raw;
      return svg.outerHTML;
    } catch { return raw; } finally { host.remove(); }
  }
  /** A Mermaid drawing as it is saved: { svg, w, h, kind, target }, in the paper colours, on its journal's column.
   *  opts.plain: as Mermaid wrote it (its own stylesheet and ids), for Edit figure, which makes the file itself. */
  async function paperMermaid(src, opts = {}) {
    const V = window.RBVisuals, X = window.RBFigExport, FE = window.RBFigEdit;
    if (!V || !V.mermaidSvg) throw new Error('nothing drawn yet');
    let svg = mermaidRepaired(await V.mermaidSvg(src, { light: true }));
    if (!/xmlns=/.test(svg.slice(0, 400))) svg = svg.replace(/<svg\b/i, '<svg xmlns="http://www.w3.org/2000/svg"');
    const head = (/<svg\b[^>]*>/i.exec(svg) || [''])[0];
    const vb = ((/\sviewBox="([^"]*)"/i.exec(head) || [])[1] || '').trim().split(/[\s,]+/).map(Number);
    const at = (n) => { const m = new RegExp(`\\s${n}="([\\d.]+)(px)?"`).exec(head); return m ? parseFloat(m[1]) : NaN; };
    const w = vb[2] > 0 ? vb[2] : at('width') > 0 ? at('width') : 600, h = vb[3] > 0 ? vb[3] : at('height') > 0 ? at('height') : 400;
    let r = { svg, w, h, kind: 'mermaid' };
    const T = figTarget(FE ? FE.styleIn(src, 'mermaid') : null, null, true);
    if (T) r = onTarget(r, T);
    if (!opts.plain && X) { try { r = { ...r, svg: X.standalone(r.svg, { kind: 'mermaid' }) }; } catch { /* the drawing as it is */ } }
    return r;
  }
  /** One of a Mermaid figure's quick saves: 'svg', 'png', 'tiff' or 'eps'. */
  async function saveMermaid(kind, src) {
    let r;
    try { r = await paperMermaid(src); } catch { say('This diagram could not be drawn, so there is nothing to save.', 'error'); return; }
    const name = 'diagram';
    if (kind === 'svg') { B.saveFile(name + '.svg', 'image/svg+xml', r.target ? targetSvg(r) : r.svg); return; }
    if (kind === 'tiff') { await saveTiff(r, name); return; }
    if (kind === 'eps') { await saveEps(r, name); return; }
    const blob = r.target ? await targetPng(r) : await pngBlob((scale) => pngOfSvg(r.svg, r.w, r.h, scale));
    if (!blob) { say('This diagram is too large to save as a picture. Try Save SVG.', 'error'); return; }
    B.saveFile(name + '.png', 'image/png', blob);
  }
  /** Save PNG, TIFF and EPS for the box of a drawing Mermaid made (its Save image button saves the SVG). */
  function mermaidSaves(box) {
    const tools = box.querySelector('.md-visual-tools');
    if (!tools || tools.querySelector('.rb-mm-save')) return;
    const src = () => { const c = box.querySelector('.md-visual-code code'); return c ? c.textContent.trim() : ''; };
    for (const [label, kind] of [['Save PNG', 'png'], ['Save TIFF', 'tiff'], ['Save EPS', 'eps']]) {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'btn btn-text btn-sm rb-mm-save'; b.textContent = label;
      b.addEventListener('click', () => { saveMermaid(kind, src()); });
      tools.append(b);
    }
  }
  const MM_CANNOT = 'Mermaid drew this figure, not the app: the figure check measured its text size and its edges only. It cannot judge the title, units, colours or overlapping text here, and repairs nothing. (A flowchart, an xychart and a timeline are drawn and checked by the app.)';
  /** After Mermaid drew into `fig` (static/visuals.js): the drawing is put on its journal's column, measured, and
   *  given its chip. Returns what the check found: { open: [...], k } (k: its scale from drawing to print). */
  function mermaidDrawn(fig, src) {
    const box = fig && fig.parentElement, svg = fig && fig.querySelector('svg');
    if (!box || !svg) return null;
    for (const old of box.querySelectorAll('.rb-figcheck-mm')) old.remove();
    const vb = svg.viewBox && svg.viewBox.baseVal;
    if (!vb || !vb.width || !vb.height) return null;
    const FE = window.RBFigEdit;
    const T = figTarget(FE ? FE.styleIn(src, 'mermaid') : null, null, true);
    let k = 1;
    if (T) {
      // on the column, as it prints: never enlarged, smaller only to fit the column and the venue's tallest figure
      k = Math.min(1, T.w / vb.width, T.maxH / vb.height);
      svg.style.width = Math.round(vb.width * k) + 'px'; svg.style.maxWidth = '100%'; svg.style.height = 'auto'; svg.style.flex = '0 1 auto';
      fig.style.justifyContent = '';
    }
    thinGanttDates(svg);
    const min = T ? T.minPt : 6, sr = svg.getBoundingClientRect(), shown = sr.width / vb.width;
    const open = [];
    if (sr.width > 1 && shown > 0) {
      const q = (t) => { const s = t.textContent.trim().replace(/\s+/g, ' '); return `“${s.length > 28 ? s.slice(0, 27) + '…' : s}”`; };
      let least = Infinity, past = [];
      for (const t of svg.querySelectorAll('text')) {
        if (!t.textContent.trim() || !t.getClientRects().length) continue;
        const cs = getComputedStyle(t);
        if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0) continue;
        const m = t.getScreenCTM(), size = (parseFloat(cs.fontSize) || 0) * (m ? Math.hypot(m.a, m.b) : shown) / shown;  // in the drawing's own px
        if (size > 0) least = Math.min(least, size * k * 0.75);
        const b = t.getBoundingClientRect();
        if (b.width > 0.5 && (b.left < sr.left - 1.5 || b.right > sr.right + 1.5 || b.top < sr.top - 1.5 || b.bottom > sr.bottom + 1.5)) past.push(t);
      }
      if (least < min - 0.05) open.push(`text is ${least.toFixed(1)} pt ${T ? 'on the column' : 'at this size'} (under ${min} pt)${T && k < 0.999 ? ': the drawing is wider than the column' : ''}`);
      if (past.length) open.push(`text runs past the figure’s edge: ${q(past[0])}${past.length > 1 ? ` and ${past.length - 1} more` : ''}`);
    }
    const wrap = checkChip({ open: open.length ? open : ['Not fully checked: Mermaid drew this figure'], fixed: [] });
    if (wrap) {
      wrap.classList.add('rb-figcheck-mm');
      const chip = wrap.querySelector('.rb-figcheck-chip'), list = wrap.querySelector('.rb-figcheck-list');
      if (!open.length) { chip.classList.add('rb-figcheck-na'); list.replaceChildren(); }
      const li = document.createElement('li'); li.className = 'na'; li.textContent = MM_CANNOT; list.append(li);
      chip.title = [...open, MM_CANNOT].join('\n');
      chip.setAttribute('aria-label', `Figure check: ${[...open, 'not fully checked, Mermaid drew this figure'].join('; ')}`);
      fig.after(wrap);
    }
    box.dataset.mmCheck = JSON.stringify({ open, k: +k.toFixed(4), target: T ? T.preset : '' });
    return { open, k };
  }

  /** through the shared exporter (static/figexport.js) when it's there: styles on the elements, ids unique, a size */
  const asFile = (svg, kind) => { const X = window.RBFigExport; try { return X ? X.standalone(svg, { kind }) : svg; } catch { return svg; } };

  // ---------------------------------------------------------------- captions and figure numbers
  /* A figure's caption is kept in its block, so it is saved, copied and exported with the figure:
   *   ```chart / ```diagram   a "caption" key in the JSON
   *   ```mermaid              a line "%% caption: ..." (a mermaid comment)
   *   ```svg                  a comment "<!-- caption: ... -->" before </svg>
   * Its number is not kept anywhere: figures are numbered in the order they stand in their document (an answer, a
   * summary), so a figure moved or taken out leaves the rest numbered rightly. Every figure counts, captioned or not.
   * The caption shows under the figure ("Figure 2. ..."), is edited there (a click, or the Caption button), and goes
   * out with the answer when it is copied (static/copytext.js) and with a note's export (app/figcaptions.py). */
  const FIGURE_LANGS = ['chart', 'diagram', 'mermaid', 'svg'];
  const CAP_MM = /^[ \t]*%%[ \t]*caption(?:[ \t]*:|[ \t])(.*)$/im;   // (what is found is trimmed, capClean)
  const CAP_SVG = /<!--\s*caption(?:\s*:|\s)([\s\S]*?)-->/i;
  const capClean = (v) => (typeof v === 'string' ? v.replace(/\s+/g, ' ').trim().slice(0, 2000) : '');
  /** The caption kept in a block ('' when it has none). */
  function captionOf(lang, src) {
    src = String(src == null ? '' : src);
    lang = String(lang || '').toLowerCase();
    if (lang === 'mermaid') { const m = CAP_MM.exec(src); return m ? capClean(m[1]) : ''; }
    if (lang === 'svg') { const m = CAP_SVG.exec(src); return m ? capClean(m[1].replace(/&#45;/g, '-')) : ''; }
    if (!src.includes('"caption"')) return '';
    try { const o = parseJSON(src, 'figure'); return o && typeof o === 'object' ? capClean(o.caption) : ''; } catch { return ''; }
  }
  /** The block's text with this caption kept in it ('' takes it out); what else it says stays as written. */
  function withCaption(lang, src, text) {
    src = String(src == null ? '' : src);
    lang = String(lang || '').toLowerCase();
    const cap = capClean(String(text == null ? '' : text));
    if (lang === 'mermaid') {
      const b = src.replace(new RegExp('\\n?' + CAP_MM.source, 'im'), '');
      if (!cap) return b;
      // before the style's line, which stays last (static/figedit.js)
      const lines = b.replace(/\s+$/, '').split('\n'), at = lines.findIndex((l) => /^[ \t]*%%[ \t]*rbStyle[ \t]/.test(l));
      lines.splice(at < 0 ? lines.length : at, 0, `%% caption: ${cap}`);
      return lines.join('\n');
    }
    if (lang === 'svg') {
      const b = src.replace(new RegExp('\\s*' + CAP_SVG.source, 'i'), '');
      if (!cap) return b;
      const note = `<!-- caption: ${cap.replace(/-(?=-)/g, '&#45;').replace(/-$/, '&#45;')} -->`, i = b.toLowerCase().lastIndexOf('</svg>');
      return i < 0 ? b + '\n' + note : b.slice(0, i) + note + '\n' + b.slice(i);
    }
    const FE = window.RBFigEdit;
    const spliced = FE && FE.spliceKey ? FE.spliceKey(src, 'caption', cap || null) : null;
    if (spliced != null) return spliced;
    let o;
    try { o = parseJSON(src, 'figure'); } catch { return src; }
    if (!o || typeof o !== 'object' || Array.isArray(o)) return src;
    delete o.caption;
    if (cap) o.caption = cap;
    return JSON.stringify(o, null, src.includes('\n') ? 1 : 0);
  }
  /** "Figure 2. Its caption" for the nth figure block of a text (count: { n }, raised for every figure block), or
   *  '' when the block is no figure or has no caption. The text ways out of an answer use it (static/copytext.js). */
  function captionLine(lang, src, count) {
    lang = String(lang || '').toLowerCase();
    if (!FIGURE_LANGS.includes(lang)) return '';
    count.n = (count.n || 0) + 1;
    const cap = captionOf(lang, src);
    return cap ? `Figure ${count.n}. ${uniText(cap)}` : '';
  }
  const CAP_CSS = `
.rb-figcap{margin:8px 4px 4px;font:13px/1.5 var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);text-align:left;overflow-wrap:anywhere}
.rb-figcap[hidden]{display:none}
.rb-figcap-n{font-weight:600}
.rb-figcap-t{cursor:text;border-radius:3px}
.rb-figcap-t:hover{background:color-mix(in srgb,var(--ink,#15181B) 6%,transparent)}
.rb-figcap textarea{display:block;width:100%;box-sizing:border-box;margin:2px 0 0;padding:5px 7px;font:inherit;color:inherit;background:var(--ground,#EEEFEB);border:1px solid var(--rule,#D5D7D1);border-radius:4px;resize:vertical;min-height:2.6em}
.rb-figcap textarea:focus{outline:2px solid color-mix(in srgb,var(--ink,#15181B) 35%,transparent);outline-offset:1px}
.md-visual-drawing .rb-figcap{display:none}
.rb-figcap-t,.rb-figcap-n,.rb-figcap textarea,.md-visual-fig svg text{-webkit-user-select:text;user-select:text}
.md-visual .md-visual-tools{position:relative;align-items:center}
.md-visual .md-visual-tools button{white-space:nowrap}
.md-visual .md-visual-tools button.rb-figmore-btn[aria-expanded="true"]{background:color-mix(in srgb,var(--ink,#15181B) 9%,transparent);color:var(--ink,#15181B)}
.rb-figmore{position:absolute;right:0;bottom:calc(100% + 4px);z-index:40;min-width:148px;padding:4px;display:flex;flex-direction:column;background:var(--sheet,#F7F7F4);border:1px solid var(--rule,#D5D7D1);border-radius:8px;box-shadow:0 6px 20px rgba(0,0,0,.16)}
.rb-figmore.rb-figmore-down{bottom:auto;top:calc(100% + 4px)}
.rb-figmore[hidden]{display:none}
.md-visual .md-visual-tools .rb-figmore button{text-align:left;padding:6px 10px!important;color:var(--ink,#15181B)}
.md-visual .md-visual-tools .rb-figmore button[hidden]{display:none}
`;
  // ---- the row of buttons under a figure, on one line: what is used most stays in the row (Style, Edit figure,
  // Caption, Larger), and the rest (the quick saves, Copy data, Show code) is in a menu at its end, More. All in
  // words: a drawn icon would be one more svg in the figure's box, where the only svg is the figure.
  const MENU_ORDER = ['Save SVG', 'Save PNG', 'Save TIFF', 'Save EPS', 'Save image', 'Copy data', 'Show code', 'Hide code'];
  function tidyTools(box) {
    const tools = box.querySelector('.md-visual-tools');
    if (!tools || tools.querySelector('.rb-figmore')) return;
    const mine = [...tools.children].filter((b) => b.tagName === 'BUTTON' && !b.matches('.fe-edit, .rb-figcap-btn, .lk-btn, .hx-polish, .hx-swap'));
    const larger = mine.find((b) => b.textContent.trim() === 'Open larger');
    const rest = mine.filter((b) => b !== larger).sort((a, b) => MENU_ORDER.indexOf(a.textContent.trim()) - MENU_ORDER.indexOf(b.textContent.trim()));
    if (!rest.length) return;
    if (larger) {
      larger.textContent = 'Larger';
      larger.setAttribute('aria-label', 'Open larger'); larger.title = 'Open larger';
      tools.append(larger);
    }
    const menu = document.createElement('div');
    menu.className = 'rb-figmore'; menu.hidden = true; menu.setAttribute('role', 'menu'); menu.setAttribute('aria-label', 'More for this figure');
    for (const b of rest) { b.setAttribute('role', 'menuitem'); menu.append(b); }
    const more = document.createElement('button');
    more.type = 'button'; more.className = 'btn btn-text btn-sm rb-figmore-btn'; more.textContent = 'More';
    more.setAttribute('aria-haspopup', 'menu'); more.setAttribute('aria-expanded', 'false');
    more.title = 'More: save it as a file, copy its data, show its code';
    const outside = (e) => { if (!menu.contains(e.target) && !more.contains(e.target)) close(); };
    const onKey = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); more.focus(); return; }
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      const items = [...menu.querySelectorAll('button')].filter((b) => !b.hidden);
      if (!items.length) return;
      e.preventDefault();
      const i = items.indexOf(document.activeElement);
      items[(i + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length].focus();
    };
    function close() {
      if (menu.hidden) return;
      menu.hidden = true; more.setAttribute('aria-expanded', 'false');
      document.removeEventListener('mousedown', outside, true); tools.removeEventListener('keydown', onKey);
    }
    more.addEventListener('click', () => {
      if (!menu.hidden) { close(); return; }
      menu.hidden = false; menu.classList.remove('rb-figmore-down'); more.setAttribute('aria-expanded', 'true');
      // above the row, over the figure; below it when there is no room above (a figure at the top of what is shown)
      const scroller = box.closest('#chat-log, .panel-body, .modal-body');
      const top = scroller ? scroller.getBoundingClientRect().top : 0;
      if (menu.getBoundingClientRect().top < Math.max(4, top)) menu.classList.add('rb-figmore-down');
      document.addEventListener('mousedown', outside, true); tools.addEventListener('keydown', onKey);
      const first = [...menu.querySelectorAll('button')].find((b) => !b.hidden);
      if (first) first.focus({ preventScroll: true });
    });
    menu.addEventListener('click', (e) => { if (e.target.closest('button')) close(); });
    tools.append(more, menu);
  }
  let capCSS = false;
  const FIG_BOX = FIGURE_LANGS.map((l) => `.md-visual-${l}`).join(', ');
  /** The document a figure stands in: the answer or summary it is part of. */
  const docOf = (box) => (box.closest && box.closest('.msg-body, .ai-sum-body, .md')) || box.parentElement;
  /** Figures numbered in the order they stand in `doc`: "Figure 1." on each caption, the number on the box. */
  function numberFigures(doc) {
    if (!doc || !doc.querySelectorAll) return 0;
    let n = 0;
    for (const box of doc.querySelectorAll(FIG_BOX)) {
      n++;
      box.dataset.figure = String(n);
      const lab = box.querySelector('.rb-figcap-n');
      if (lab) lab.textContent = `Figure ${n}.`;
    }
    return n;
  }
  /** {lang, src} of the block a figure box shows (a mermaid block the app drew itself: the mermaid it came from). */
  function blockOfBox(box, kind) {
    const orig = box._rbOrig, code = box.querySelector('.md-visual-code code');
    return orig ? { lang: orig.lang, src: orig.src } : { lang: kind, src: code ? code.textContent.trim() : '' };
  }
  /** The caption under a figure box and its Caption button (static/figedit.js attach, for every figure box). */
  function attachCaption(box, kind) {
    if (!FIGURE_LANGS.includes(kind) || !box || box.querySelector('.rb-figcap')) return;
    const tools = box.querySelector('.md-visual-tools'), fig = box.querySelector('.md-visual-fig');
    if (!tools || !fig) return;
    if (!capCSS) { const st = document.createElement('style'); st.id = 'rb-figcap-style'; st.textContent = CAP_CSS; document.head.appendChild(st); capCSS = true; }
    const row = document.createElement('div'); row.className = 'rb-figcap'; row.hidden = true;
    const lab = document.createElement('span'); lab.className = 'rb-figcap-n'; lab.textContent = 'Figure';
    const txt = document.createElement('span'); txt.className = 'rb-figcap-t'; txt.title = 'Click to edit the caption';
    row.append(lab, ' ', txt);
    fig.after(row);
    let cap = '';
    const show = () => { txt.textContent = uniText(cap); row.hidden = !cap; btn.textContent = cap ? 'Edit caption' : 'Caption'; };
    const keep = (text) => {
      const { lang, src } = blockOfBox(box, kind);
      const next = src ? withCaption(lang, src, text) : src;
      if (!src || next === src) { show(); return; }
      // kept in the answer (static/app.js saves the chat on rb:block-repaired), and drawn again in place
      if (B && B.repaired) B.repaired(lang, src, next, box);
      const pre = document.createElement('pre'), c = document.createElement('code');
      c.className = 'language-' + lang; c.textContent = next; pre.append(c);
      const parent = box.parentElement, doc = docOf(box);
      box.replaceWith(pre);
      if (window.RBVisuals && parent) window.RBVisuals.draw(parent);
      numberFigures(doc);
    };
    const edit = () => {
      if (row.querySelector('textarea')) { row.querySelector('textarea').focus(); return; }
      const ta = document.createElement('textarea');
      ta.value = cap; ta.rows = 2; ta.placeholder = 'What the figure shows (Enter to keep, Esc to cancel)';
      ta.setAttribute('aria-label', 'Figure caption');
      row.hidden = false; txt.hidden = true;
      row.append(ta);
      let done = false;
      const end = (save) => {
        if (done) return;
        done = true;
        const v = capClean(ta.value);
        ta.remove(); txt.hidden = false;
        if (save && v !== cap) keep(v); else show();
      };
      ta.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); end(true); }
        else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(false); }
      });
      ta.addEventListener('blur', () => end(true));
      ta.focus(); ta.select();
    };
    const btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'btn btn-text btn-sm rb-figcap-btn'; btn.textContent = 'Caption';
    btn.title = 'A caption under this figure, kept with it and exported with it; figures are numbered in order';
    btn.addEventListener('click', edit);
    txt.addEventListener('click', edit);
    const after = tools.querySelector('.fe-edit');
    tools.insertBefore(btn, after ? after.nextSibling : tools.children[1] || null);
    if (kind === 'mermaid') mermaidSaves(box);
    tidyTools(box);
    // the box joins the page (and is told which block it came from) just after this: its caption, series sources and number then
    Promise.resolve().then(() => {
      const blk = blockOfBox(box, kind);
      cap = captionOf(blk.lang, blk.src);
      show();
      // Source-linked plot series: optional `sources: { "Series": "[[id p. N]]" }` in a ```chart spec
      if (kind === 'chart' && blk.src && !box.querySelector('.rb-fig-sources')) {
        let sp = null;
        try { sp = parseJSON(blk.src, 'chart'); } catch { /* a chart shown as its code (it didn't parse) names no sources */ }
        const srcs = sp && typeof sp.sources === 'object' && !Array.isArray(sp.sources) ? sp.sources : null;
        if (srcs && Object.keys(srcs).length) {
          const srow = document.createElement('div');
          srow.className = 'rb-fig-sources';
          for (const [series, ref] of Object.entries(srcs)) {
            const chip = document.createElement('span');
            chip.className = 'rb-fig-src';
            const nm = document.createElement('span');
            nm.className = 'rb-fig-src-name';
            nm.textContent = String(series);
            const raw = String(ref || '').trim();
            const m = raw.match(/\[\[([^\[\]\n|]+?)(?:\|[^\[\]\n]*)?\]\](?:,?\s*pp?\.\s*(\d+))?/);
            if (m && window.__rb && window.__rb.openNote) {
              const btnS = document.createElement('button');
              btnS.type = 'button';
              btnS.className = 'cite';
              btnS.textContent = m[2] ? `${m[1].slice(0, 22)} p. ${m[2]}` : m[1].slice(0, 26);
              btnS.title = `Open source for ${series}`;
              btnS.addEventListener('click', () => {
                const n = window.__rb.S && window.__rb.S.nodes && window.__rb.S.nodes.get(m[1]);
                if (n && n.has_pdf && m[2]) window.open(`/viewer/${encodeURIComponent(n.id)}#page=${encodeURIComponent(m[2])}`, '_blank', 'noopener');
                else window.__rb.openNote(m[1], { center: true });
              });
              chip.append(nm, ' ', btnS);
            } else {
              const txtS = document.createElement('span');
              txtS.className = 'rb-fig-src-ref';
              txtS.textContent = raw;
              chip.append(nm, ': ', txtS);
            }
            srow.append(chip);
          }
          (row.hidden ? fig : row).after(srow);
        }
      }
      const doc = docOf(box);
      if (doc) numberFigures(doc);
    });
  }

  window.RBFigures = { captionOf, withCaption, captionLine, attachCaption, numberFigures, FIGURE_LANGS, isPanels, paperChartSvg, paperDiagram, checkChart, checkDiagram, checkSimple, expandSimple, isSimple, fixVegaLite, diagramText, vegaView, parseJSON, slug, catOrder, safeArith, vlFor,
    timelineSvg, styledTimeline, texLite, mathSvg, fromMermaid, toCSV, cleanRows, theme, paper, chartConfig, roomWidth, printWidth, pngOfSvg,
    parseTable, looksTabular, guessMap, saneMap, tableChart, tableBlock, tableOf, tableErrorFor: (tb, y) => { const c = tableCol(tb, y), e = c ? errorFor(tb, c) : null; return e ? e.key : null; }, tableBrief, mappingRequest, mapFromAnswer, askMapping, TABLE_KINDS, TABLE_ROWS,
    figureCheck, figureChecks: FIG_CHECKS, isPlaceholder, checkChip, palette: () => JSON.parse(JSON.stringify(PAL)), seriesDashes,
    VENUES, VENUE_IDS, COL_NAMES, OTHER_WIDTHS, venueTarget, venuePresets, presetTarget, figTarget, targetNow, paperChart, edgeCrossings,
    paperMermaid, saveMermaid, mermaidDrawn,
    contourLines, rampAt, roundSteps, minorTicks };
})();
