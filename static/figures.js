/* research_brain: figures any AI agent can make (registered with static/blocks.js, drawn by static/visuals.js).
 *
 *   ```chart     a data chart as a Vega-Lite spec (JSON): bar, grouped or stacked bar, line, scatter, error bars,
 *                histogram, box plot, heatmap, log axes, facets. Drawn by Vega (static/vendor/vega) with its
 *                expression interpreter, so nothing is evaluated as code (the app's CSP allows no eval).
 *                Save SVG, Save PNG (3x, for papers and slides), Copy data (CSV).
 *   ```diagram   a flowchart or block diagram as a small JSON graph (nodes, edges, optional groups), laid out
 *                by ELK (static/vendor/elk), the layout engine used for real diagrams: layered, with
 *                right-angled edges routed around boxes and groups drawn as boxes around their members.
 *                Save SVG, Save PNG.
 *
 * The libraries load the first time a chart or diagram shows. Colours come from the app's theme (light or
 * dark); saved files use plain colours and fonts so they look the same wherever they're opened. A block that
 * can't be drawn throws a readable message, which static/visuals.js sends back to the AI once to fix
 * (static/blocks.js repair): that is how a small local model's mistakes get corrected.
 * Saving goes through RBBlocks.saveFile, which works in the Mac and Windows windows and in browsers.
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
  function theme(dark) {
    const cs = getComputedStyle(document.documentElement);
    const v = (name, light, darkv) => (cs.getPropertyValue(name).trim() || (dark ? darkv : light));
    return {
      dark,
      ink: v('--ink', '#15181B', '#E5E6E1'), ink2: v('--ink-2', '#61676C', '#969CA0'), rule: v('--rule', '#D5D7D1', '#2A2F34'),
      sheet: v('--sheet', '#F7F7F4', '#171B1F'),
      // categorical colours, readable on both backgrounds and for common colour blindness
      cat: dark ? ['#8DA3C4', '#EC6A58', '#86B48A', '#D9A54B', '#A795CF', '#5FB7B2', '#C98FB0', '#A8A8A0']
        : ['#4A6487', '#BD3A2C', '#4F7A55', '#A9761F', '#6B5A93', '#2E8580', '#A3577D', '#7A7A72'],
      font: 'Helvetica Neue, Helvetica, Arial, sans-serif',
    };
  }
  /** The light theme for saved files: they go into papers and slides, which are white. */
  const paper = () => ({ ...theme(false), ink: '#15181B', ink2: '#4A4F53', rule: '#D5D7D1', sheet: '#FFFFFF',
    cat: ['#4A6487', '#BD3A2C', '#4F7A55', '#A9761F', '#6B5A93', '#2E8580', '#A3577D', '#7A7A72'] });

  // ---------------------------------------------------------------- ```chart (Vega-Lite)
  function parseJSON(src, what) {
    const s = String(src || '').trim();
    try { return JSON.parse(s); } catch (e) {
      // a common small-model slip: trailing commas
      try { return JSON.parse(s.replace(/,\s*([}\]])/g, '$1')); } catch { /* below */ }
      throw new Error(`the ${what} is not valid JSON (${e.message})`);
    }
  }
  const MARKS = new Set(['bar', 'line', 'point', 'circle', 'square', 'area', 'rule', 'tick', 'text', 'rect', 'boxplot',
    'errorbar', 'errorband', 'arc', 'trail', 'geoshape', 'image']);
  function checkChart(spec) {
    if (!spec || typeof spec !== 'object' || Array.isArray(spec)) throw new Error('a chart must be one JSON object (a Vega-Lite spec)');
    const views = [];
    const walk = (s) => {
      if (!s || typeof s !== 'object') return;
      for (const k of ['layer', 'hconcat', 'vconcat', 'concat']) if (Array.isArray(s[k])) s[k].forEach(walk);
      if (s.spec) walk(s.spec);
      if (s.mark !== undefined) views.push(s);
    };
    walk(spec);
    if (!views.length) throw new Error('the chart has no "mark" (bar, line, point, area, boxplot, errorbar, …)');
    for (const s of views) {
      const m = typeof s.mark === 'string' ? s.mark : s.mark && s.mark.type;
      if (!MARKS.has(m)) throw new Error(`"${m}" is not a mark Vega-Lite knows (use bar, line, point, area, boxplot, errorbar, rect, …)`);
    }
    const hasData = (s) => !!(s && (s.data || (s.layer || []).some(hasData) || (s.spec && hasData(s.spec))));
    const urls = [];
    const findUrls = (o) => { if (o && typeof o === 'object') { if (typeof o.url === 'string') urls.push(o.url); Object.values(o).forEach(findUrls); } };
    findUrls(spec.data); (spec.layer || []).forEach((l) => findUrls(l.data));
    if (urls.length) throw new Error('the chart loads its data from a URL: put the numbers inline in "data": {"values": [...]}');
    if (!hasData(spec) && !views.every(hasData)) throw new Error('the chart has no data: add "data": {"values": [{...}, ...]}');
  }
  function chartConfig(t) {
    return {
      background: null, padding: 6,
      font: t.font,
      view: { stroke: null },
      axis: { domainColor: t.rule, tickColor: t.rule, gridColor: t.rule, gridOpacity: 0.6, labelColor: t.ink2, titleColor: t.ink,
        labelFontSize: 11, titleFontSize: 12, titleFontWeight: 600 },
      legend: { labelColor: t.ink2, titleColor: t.ink, labelFontSize: 11, titleFontSize: 12 },
      title: { color: t.ink, fontSize: 14, fontWeight: 600, anchor: 'start' },
      header: { labelColor: t.ink2, titleColor: t.ink },
      axisXDiscrete: { labelAngle: 0 },  // categories read across (a spec can still set its own angle)
      range: { category: t.cat },
      mark: { color: t.cat[0] },
      text: { color: t.ink },
    };
  }
  const MAX_H = 600, MAX_W = 1200;
  /** A chart that stays a chart whatever the spec says: every mark is clipped to its plot (a bar chart with an
   *  axis that doesn't start at zero, e.g. years 2005-2013, drew its bars far below the axis and made the
   *  figure 39,000 px tall), the size is capped, and year-like numbers read 2013, not 2,013. */
  function tame(s) {
    const views = [];
    const walk = (v) => {
      if (!v || typeof v !== 'object') return;
      for (const k of ['layer', 'hconcat', 'vconcat', 'concat']) if (Array.isArray(v[k])) v[k].forEach(walk);
      if (v.spec) walk(v.spec);
      if (v.mark !== undefined) views.push(v);
    };
    walk(s);
    const rowsOf = (v) => (v.data && Array.isArray(v.data.values) ? v.data.values : s.data && Array.isArray(s.data.values) ? s.data.values : []);
    for (const v of views) {
      if (typeof v.mark === 'string') v.mark = { type: v.mark };
      if (v.mark && typeof v.mark === 'object' && v.mark.clip === undefined) v.mark.clip = true;
      const rows = rowsOf(v);
      for (const ch of ['x', 'y', 'x2', 'y2', 'color', 'size']) {
        const e = v.encoding && v.encoding[ch];
        if (!e || typeof e !== 'object' || !e.field || (e.type && e.type !== 'quantitative')) continue;
        const vals = rows.map((r) => r && r[e.field]).filter((x) => x !== undefined && x !== null && x !== '');
        if (!vals.length || !vals.every((x) => Number.isInteger(Number(x)) && Number(x) >= 1000 && Number(x) <= 2999)) continue;
        if (ch === 'color' || ch === 'size') { if (e.legend !== null) e.legend = { format: 'd', ...(e.legend || {}) }; }
        else if (e.axis !== null) e.axis = { format: 'd', ...(e.axis || {}) };
      }
    }
    if (typeof s.height === 'number' && s.height > MAX_H) s.height = MAX_H;
    if (typeof s.width === 'number' && s.width > MAX_W) s.width = MAX_W;
    return s;
  }
  async function vegaView(spec, t, renderer) {
    await loadVega();
    const s = tame(JSON.parse(JSON.stringify(spec)));
    if (s.width === undefined && !s.facet && !s.hconcat && !s.concat && !s.repeat) s.width = 480;
    if (s.height === undefined && !s.facet && !s.vconcat && !s.concat && !s.repeat) s.height = 260;
    let vg;
    try {
      vg = window.vegaLite.compile(s, { config: chartConfig(t) }).spec;
    } catch (e) { throw new Error(`Vega-Lite can't read the chart: ${e.message}`); }
    const runtime = window.vega.parse(vg, null, { ast: true });
    const view = new window.vega.View(runtime, { expr: window.vegaInterpreter.expressionInterpreter, renderer: renderer || 'none' });
    view.logLevel(window.vega.Error);
    await view.runAsync();
    return view;
  }
  function inlineValues(spec) {
    const out = [];
    const take = (s) => { if (s && s.data && Array.isArray(s.data.values)) out.push(s.data.values); (s && s.layer || []).forEach(take); };
    take(spec);
    return out[0] || null;
  }
  function toCSV(rows) {
    const keys = [...new Set(rows.flatMap((r) => (r && typeof r === 'object' ? Object.keys(r) : [])))];
    const cell = (v) => { const s = v == null ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    return [keys.join(','), ...rows.map((r) => keys.map((k) => cell(r[k])).join(','))].join('\n') + '\n';
  }
  const slug = (spec, fallback) => {
    const t = spec && (typeof spec.title === 'string' ? spec.title : spec.title && spec.title.text);
    return (String(t || fallback).replace(/[^\w\- ]+/g, '').trim().replace(/\s+/g, '-').slice(0, 60) || fallback);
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

  B.register('chart', {
    label: 'chart',
    async draw(src, ctx) {
      const spec = parseJSON(src, 'chart');
      checkChart(spec);
      const view = await vegaView(spec, theme(!!(ctx && ctx.dark)), 'svg');
      const box = document.createElement('div');
      box.className = 'rb-chart';
      box.innerHTML = await view.toSVG();
      view.finalize();
      const svg = box.querySelector('svg');
      if (svg) { svg.removeAttribute('height'); svg.style.maxWidth = '100%'; svg.style.height = 'auto'; svg.setAttribute('role', 'img');
        svg.setAttribute('aria-label', slug(spec, 'chart').replace(/-/g, ' ')); }
      return box;
    },
    save: [
      { label: 'Save SVG', async run(src) {
        const spec = parseJSON(src, 'chart');
        const view = await vegaView(spec, paper());
        const svg = await view.toSVG(); view.finalize();
        B.saveFile(slug(spec, 'chart') + '.svg', 'image/svg+xml', svg);
      } },
      { label: 'Save PNG', async run(src) {
        const spec = parseJSON(src, 'chart');
        const view = await vegaView(spec, paper());
        view.background('#FFFFFF');
        // 3x for papers and slides; a canvas too big to encode gives no image (toBlob hands back null, and the
        // download went to the address "null"), so it steps down to 2x and 1x before giving up
        let blob = null;
        for (const scale of [3, 2, 1]) {
          const canvas = await view.toCanvas(scale);
          blob = await new Promise((res) => canvas.toBlob(res, 'image/png'));
          if (blob) break;
        }
        view.finalize();
        if (!blob) { say('This chart is too large to save as a picture. Try Save SVG.', 'error'); return; }
        B.saveFile(slug(spec, 'chart') + '.png', 'image/png', blob);
      } },
      { label: 'Copy data', async run(src) {
        const rows = inlineValues(parseJSON(src, 'chart'));
        if (!rows || !rows.length) { say('This chart has no data of its own to copy.', 'info'); return; }
        const csv = toCSV(rows);
        try { await navigator.clipboard.writeText(csv); say(`Copied ${rows.length} rows as CSV`); }
        catch { B.saveFile('chart-data.csv', 'text/csv', csv); }
      } },
    ],
  });

  // ---------------------------------------------------------------- ```diagram (a JSON graph, laid out by ELK)
  const SHAPES = new Set(['box', 'round', 'diamond', 'circle', 'note', 'data', 'start', 'end']);
  function checkDiagram(d) {
    if (!d || typeof d !== 'object' || Array.isArray(d)) throw new Error('a diagram must be one JSON object with "nodes" and "edges"');
    if (!Array.isArray(d.nodes) || !d.nodes.length) throw new Error('the diagram has no "nodes": add "nodes": [{"id": "a", "label": "..."}]');
    const ids = new Set();
    const groups = new Set((Array.isArray(d.groups) ? d.groups : []).map((g) => g && String(g.id)));
    for (const n of d.nodes) {
      if (!n || n.id === undefined || n.id === null || n.id === '') throw new Error('every node needs an "id"');
      const id = String(n.id);
      if (ids.has(id) || groups.has(id)) throw new Error(`the id "${id}" is used twice`);
      ids.add(id);
      if (n.shape && !SHAPES.has(n.shape)) throw new Error(`"${n.shape}" is not a shape (use ${[...SHAPES].join(', ')})`);
      if (n.group !== undefined && !groups.has(String(n.group))) throw new Error(`node "${id}" is in group "${n.group}", which isn't in "groups"`);
    }
    for (const e of Array.isArray(d.edges) ? d.edges : []) {
      if (!e || !ids.has(String(e.from)) || !ids.has(String(e.to))) {
        throw new Error(`an edge goes from "${e && e.from}" to "${e && e.to}", but ${!ids.has(String(e && e.from)) ? `"${e && e.from}"` : `"${e && e.to}"`} is not a node id`);
      }
    }
    if (d.edges !== undefined && !Array.isArray(d.edges)) throw new Error('"edges" must be a list');
  }
  let measureCtx = null;
  const FONT = 13, LINE = 17;
  function wrap(text, max) {
    measureCtx = measureCtx || document.createElement('canvas').getContext('2d');
    measureCtx.font = `${FONT}px Helvetica Neue, Helvetica, Arial, sans-serif`;
    const lines = [];
    for (const para of String(text == null ? '' : text).split(/\n/)) {
      let cur = '';
      for (const w of para.split(/\s+/).filter(Boolean)) {
        const next = cur ? cur + ' ' + w : w;
        if (cur && measureCtx.measureText(next).width > max) { lines.push(cur); cur = w; } else cur = next;
      }
      lines.push(cur);
    }
    const width = Math.max(0, ...lines.map((l) => measureCtx.measureText(l).width));
    return { lines, width, height: lines.length * LINE };
  }
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  async function layoutDiagram(d) {
    await loadElk();
    const dir = { right: 'RIGHT', left: 'LEFT', down: 'DOWN', up: 'UP' }[String(d.direction || 'down').toLowerCase()] || 'DOWN';
    const nodeOf = new Map();
    const mk = (n) => {
      const shape = n.shape || 'box';
      const t = wrap(n.label != null ? n.label : n.id, shape === 'diamond' ? 130 : 170);
      let w = Math.max(70, t.width + 28), h = Math.max(36, t.height + 18);
      if (shape === 'diamond') { w = Math.max(90, t.width * 1.5 + 30); h = Math.max(60, t.height * 1.6 + 24); }
      if (shape === 'circle' || shape === 'start' || shape === 'end') { const s = Math.max(w, h, 54); w = s; h = s; }
      const node = { id: String(n.id), width: w, height: h, _n: n, _t: t };
      nodeOf.set(node.id, node);
      return node;
    };
    const groups = (Array.isArray(d.groups) ? d.groups : []).map((g) => ({ id: String(g.id), _g: g, children: [],
      layoutOptions: { 'elk.padding': '[top=30,left=14,bottom=14,right=14]' } }));
    const byGroup = new Map(groups.map((g) => [g.id, g]));
    // the order things were written in is the order of the flow (ELK keeps it): a group goes where its first
    // member is, not after every loose node
    const top = [];
    for (const n of d.nodes) {
      const node = mk(n);
      if (n.group === undefined) { top.push(node); continue; }
      const g = byGroup.get(String(n.group));
      if (!top.includes(g)) top.push(g);
      g.children.push(node);
    }
    for (const g of groups) if (!top.includes(g)) top.push(g);  // an empty group still shows
    const edges = (d.edges || []).map((e, i) => {
      const edge = { id: 'e' + i, sources: [String(e.from)], targets: [String(e.to)], _e: e };
      if (e.label) { const t = wrap(e.label, 140); edge.labels = [{ text: String(e.label), width: t.width + 8, height: t.height + 2, _t: t }]; }
      return edge;
    });
    const graph = { id: 'root', children: top, edges, layoutOptions: {
      'elk.algorithm': 'layered', 'elk.direction': dir, 'elk.edgeRouting': 'ORTHOGONAL',
      'elk.hierarchyHandling': 'INCLUDE_CHILDREN', 'elk.layered.spacing.nodeNodeBetweenLayers': '46',
      'elk.spacing.nodeNode': '30', 'elk.spacing.edgeLabel': '4', 'elk.layered.nodePlacement.strategy': 'BRANDES_KOEPF',
      'elk.edgeLabels.inline': 'false', 'elk.spacing.edgeNode': '18',
      // a loop back ("no, try again") is drawn as the loop, not as the first step: the order the nodes and
      // edges were written in is the order of the flow
      'elk.layered.cycleBreaking.strategy': 'MODEL_ORDER', 'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
      // every edge's points (and its labels) in the diagram's own coordinates, wherever ELK keeps the edge: edges
      // inside a group used to be drawn offset by the group's position (stubs under a box, arrows to nowhere,
      // none at all inside a group)
      'elk.json.edgeCoords': 'ROOT' } };
    const elk = new window.ELK();
    try { return await elk.layout(graph); } catch (e) { throw new Error(`the diagram couldn't be laid out: ${e.message || e}`); }
  }
  function diagramSvg(laid, d, t) {
    const parts = [];
    const W = Math.ceil(laid.width + 8), H = Math.ceil(laid.height + 8);
    const fill = t.dark ? '#20262C' : '#FFFFFF';
    const text = (x, y, tl, color, anchor = 'middle', weight = 400) => tl.lines.map((l, i) =>
      `<text x="${x.toFixed(1)}" y="${(y + i * LINE).toFixed(1)}" text-anchor="${anchor}" font-family="${t.font}" font-size="${FONT}" font-weight="${weight}" fill="${color}">${esc(l)}</text>`).join('');
    const accent = (n, i) => (n.color && /^#[0-9a-f]{3,8}$/i.test(n.color) ? n.color : t.cat[i % t.cat.length]);
    const groupIdx = new Map();
    // groups first (behind), then edges, then nodes
    const drawNode = (node, ox, oy) => {
      const n = node._n, x = ox + node.x, y = oy + node.y, w = node.width, h = node.height, cx = x + w / 2, cy = y + h / 2;
      const gi = n.group !== undefined ? groupIdx.get(String(n.group)) : undefined;
      const stroke = n.color ? accent(n, 0) : gi !== undefined ? t.cat[gi % t.cat.length] : t.ink2;
      const shape = n.shape || 'box';
      const common = `data-node="${esc(node.id)}" fill="${fill}" stroke="${stroke}" stroke-width="1.4"`;
      if (shape === 'diamond') parts.push(`<polygon points="${cx},${y} ${x + w},${cy} ${cx},${y + h} ${x},${cy}" ${common}/>`);
      else if (shape === 'circle' || shape === 'start' || shape === 'end') parts.push(`<circle cx="${cx}" cy="${cy}" r="${w / 2}" ${common}${shape === 'end' ? ' stroke-width="2.6"' : ''}/>`);
      else if (shape === 'round') parts.push(`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${Math.min(18, h / 2)}" ${common}/>`);
      else if (shape === 'data') parts.push(`<polygon points="${x + 12},${y} ${x + w},${y} ${x + w - 12},${y + h} ${x},${y + h}" ${common}/>`);
      else if (shape === 'note') parts.push(`<path data-node="${esc(node.id)}" d="M${x},${y} H${x + w - 12} L${x + w},${y + 12} V${y + h} H${x} Z" fill="${t.dark ? '#2A2618' : '#FBF6E6'}" stroke="${t.ink2}" stroke-width="1.2"/>`);
      else parts.push(`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="4" ${common}/>`);
      const tl = node._t;
      parts.push(text(cx, cy - tl.height / 2 + FONT - 1, tl, t.ink));
    };
    const edgeLayer = [], labelLayer = [];
    const drawEdges = (edges, ox, oy) => {
      for (const e of edges || []) {
        const src = e._e || {};
        for (const s of e.sections || []) {
          const pts = [s.startPoint, ...(s.bendPoints || []), s.endPoint].map((p) => `${(ox + p.x).toFixed(1)},${(oy + p.y).toFixed(1)}`);
          edgeLayer.push(`<polyline data-edge="${esc(String(src.from))}>${esc(String(src.to))}" points="${pts.join(' ')}" fill="none" stroke="${t.ink2}" stroke-width="1.3"${src.style === 'dashed' ? ' stroke-dasharray="5 4"' : ''}${src.arrow === false ? '' : ' marker-end="url(#rb-arrow)"'}/>`);
        }
        for (const l of e.labels || []) {
          const x = ox + l.x, y = oy + l.y;
          labelLayer.push(`<rect x="${x}" y="${y}" width="${l.width}" height="${l.height}" fill="${t.dark ? '#171B1F' : '#FFFFFF'}" opacity="0.9"/>`);
          labelLayer.push(text(x + l.width / 2, y + FONT, l._t, t.ink2));
        }
      }
    };
    (laid.children || []).forEach((c, i) => { if (c._g) groupIdx.set(c.id, i); });
    const groupLabels = [];
    let gi = 0;
    for (const c of laid.children || []) {
      if (!c._g) continue;
      const col = t.cat[gi++ % t.cat.length];
      parts.push(`<rect x="${c.x}" y="${c.y}" width="${c.width}" height="${c.height}" rx="6" fill="${col}" fill-opacity="${t.dark ? 0.12 : 0.07}" stroke="${col}" stroke-opacity="0.55" stroke-dasharray="4 3"/>`);
      // the group's title goes on top of the edges, on a backing in the group's own tint: an edge entering the
      // group used to run straight through its words
      const gl = wrap(c._g.label != null ? c._g.label : c.id, Math.max(60, c.width - 20));
      groupLabels.push(`<rect x="${(c.x + 6).toFixed(1)}" y="${(c.y + 4).toFixed(1)}" width="${(gl.width + 8).toFixed(1)}" height="${gl.height + 4}" rx="3" fill="${fill}"/>`
        + `<rect x="${(c.x + 6).toFixed(1)}" y="${(c.y + 4).toFixed(1)}" width="${(gl.width + 8).toFixed(1)}" height="${gl.height + 4}" rx="3" fill="${col}" fill-opacity="${t.dark ? 0.12 : 0.07}"/>`
        + text(c.x + 10, c.y + 18, gl, col, 'start', 600));
      groupIdx.set(c.id, gi - 1);
    }
    drawEdges(laid.edges, 0, 0);
    for (const c of laid.children || []) if (c._g) drawEdges(c.edges, 0, 0);  // absolute too (elk.json.edgeCoords ROOT)
    const nodeParts = [];
    const swap = parts.splice(0);
    for (const c of laid.children || []) {
      if (c._g) for (const k of c.children || []) drawNode(k, c.x, c.y);
      else drawNode(c, 0, 0);
    }
    nodeParts.push(...parts.splice(0));
    const title = d.title ? `<title>${esc(d.title)}</title>` : '';
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-4 -4 ${W} ${H}" width="${W}" height="${H}" role="img">${title}`
      + `<defs><marker id="rb-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="${t.ink2}"/></marker></defs>`
      + swap.join('') + edgeLayer.join('') + groupLabels.join('') + nodeParts.join('') + labelLayer.join('') + '</svg>';
  }
  async function diagramText(src, t) {
    const d = parseJSON(src, 'diagram');
    checkDiagram(d);
    const laid = await layoutDiagram(d);
    return { svg: diagramSvg(laid, d, t), w: laid.width + 8, h: laid.height + 8, d };
  }

  B.register('diagram', {
    label: 'diagram',
    async draw(src, ctx) {
      const r = await diagramText(src, theme(!!(ctx && ctx.dark)));
      const box = document.createElement('div');
      box.className = 'rb-diagram';
      // centred when it fits (auto margins); wider, it starts at the left and scrolls: the figure box centres
      // its contents, which would put a wider one's left side out of reach, so it aligns to the start once
      // the diagram is in it
      box.style.margin = '0 auto';
      requestAnimationFrame(() => { if (box.parentElement) box.parentElement.style.justifyContent = 'flex-start'; });
      box.innerHTML = r.svg;
      const svg = box.querySelector('svg');
      // fits the width it's in, but never shrinks below 70% (its words stay readable): wider ones scroll sideways
      if (svg) { svg.style.maxWidth = '100%'; svg.style.height = 'auto'; svg.style.minWidth = Math.round(r.w * 0.7) + 'px'; }
      return box;
    },
    save: [
      { label: 'Save SVG', async run(src) {
        const r = await diagramText(src, paper());
        B.saveFile(slug(r.d, 'diagram') + '.svg', 'image/svg+xml', r.svg);
      } },
      { label: 'Save PNG', async run(src) {
        const r = await diagramText(src, paper());
        let blob = null;
        for (const scale of [3, 2, 1]) { blob = await pngOfSvg(r.svg, r.w, r.h, scale); if (blob) break; }
        if (!blob) { say('This diagram is too large to save as a picture. Try Save SVG.', 'error'); return; }
        B.saveFile(slug(r.d, 'diagram') + '.png', 'image/png', blob);
      } },
    ],
  });

  window.RBFigures = { checkChart, checkDiagram, diagramText, vegaView, toCSV };
})();
