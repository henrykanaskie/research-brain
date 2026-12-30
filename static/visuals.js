/* Diagrams, charts and figures in AI answers, shared by the main app (static/app.js) and the PDF viewer
 * (static/viewer.html): window.RBVisuals.
 *
 *   ```mermaid blocks become diagrams and charts (static/vendor/mermaid.min.js, loaded the first time one shows):
 *     flowchart, sequenceDiagram, timeline, mindmap, pie, xychart-beta (bar and line charts) and the rest.
 *   ```svg blocks become figures, drawn as an image so nothing in them can run.
 *
 * Both fit the width they're in, with Show code and Save image under them. A diagram whose code has a mistake
 * is first tried again with the common mistakes fixed (labels with brackets or punctuation left unquoted);
 * if it still doesn't draw, its code shows with a short note. While an answer is still being written, a
 * diagram shows as one quiet "Drawing diagram…" line (half a diagram never draws, so it never flashes an error).
 * Drawn diagrams are cached by their source, so drawing the chat again doesn't redraw them.
 */
(function () {
  'use strict';

  const CSS = `
.md-visual{margin:6px 0 12px;border:1px solid var(--rule,#D5D7D1);border-radius:var(--r,3px);background:var(--sheet,#F7F7F4);padding:10px 10px 4px;max-width:100%;box-sizing:border-box}
.md-visual-fig{display:flex;justify-content:center;overflow-x:auto}
.md-visual-fig svg,.md-visual-fig img{max-width:100%;height:auto;display:block}
.md-visual-svg .md-visual-fig img{background:#fff;border-radius:2px}
.md-visual-err button{font:inherit;color:inherit;background:none;border:1px solid currentColor;border-radius:3px;padding:2px 8px;margin-left:8px;cursor:pointer}
.md-visual-tools{display:flex;justify-content:flex-end;gap:2px;margin-top:4px}
.md-visual-tools button,.md-visual-tools .btn.btn-sm{font:500 12px/1.4 var(--sans,system-ui,sans-serif)!important;color:var(--ink-2,#61676C);background:none;border:0;height:auto!important;min-height:0!important;padding:3px 7px!important;cursor:pointer;border-radius:6px;letter-spacing:0}
.md-visual-tools button:hover{background:color-mix(in srgb,var(--ink,#15181B) 6%,transparent)}
.md-visual{position:relative}
.rb-figtip{position:fixed;z-index:3000;pointer-events:none;background:var(--sheet,#F7F7F4);color:var(--ink,#15181B);border:1px solid var(--rule,#D5D7D1);border-radius:8px;padding:6px 9px;box-shadow:0 4px 14px rgba(0,0,0,.14);font:12px/1.45 Helvetica Neue,Helvetica,Arial,sans-serif;max-width:280px}
.rb-figtip[hidden]{display:none}
.rb-figtip div{display:flex;gap:10px;justify-content:space-between}
.rb-figtip .k{color:var(--ink-2,#61676C)}
.rb-figtip .v{font-weight:600;font-variant-numeric:tabular-nums}
.rb-chart svg{display:block;margin:0 auto}
.md-visual-tools button:hover{color:var(--ink,#15181B)}
.md-visual-tools button[hidden]{display:none}
.md-visual-code{margin:4px 0 6px;font-size:12px;max-height:240px;overflow:auto;white-space:pre}
.md-visual-err,.md-visual-wait{font-size:13px;color:var(--ink-2,#61676C);padding:10px 0;text-align:center}
.md-visual-pending{display:flex;align-items:center;gap:8px;margin:4px 0 10px;padding:0;height:22px;box-sizing:border-box;font:500 13px/22px var(--sans,system-ui,sans-serif);color:var(--ink-2,#61676C);white-space:nowrap;overflow:hidden;max-width:100%}
.md-visual .md-visual-busy{display:flex;align-items:center;gap:8px;height:22px;padding:0;font:500 13px/22px var(--sans,system-ui,sans-serif);color:var(--ink-2,#61676C);white-space:nowrap;overflow:hidden}
.md-visual.md-visual-drawing{border-color:transparent;background:none;padding:0}
.md-visual.md-visual-drawing .md-visual-fig{justify-content:flex-start}
/* a deck fits any width: its toolbar folds once the width is known, and no scrollbar may come and go before that */
.md-visual-slides .md-visual-fig{overflow-x:clip}
.md-visual.md-visual-drawing .md-visual-tools,.md-visual.md-visual-drawing>:not(.md-visual-fig){display:none}
.mvp-t{overflow:hidden;text-overflow:ellipsis}
.md-visual-pending .mvp-n{color:var(--ink-3,#8A8F93);font-weight:400}
.mvp-dots{display:inline-flex;gap:3px;flex:none}
.mvp-dots i{width:5px;height:5px;border-radius:50%;background:var(--machine,#4A6487);opacity:.25;animation:mvp-pulse 1.2s ease-in-out infinite}
.mvp-dots i:nth-child(2){animation-delay:.2s}
.mvp-dots i:nth-child(3){animation-delay:.4s}
@keyframes mvp-pulse{0%,80%,100%{opacity:.25}40%{opacity:1}}
@media (prefers-reduced-motion:reduce){.mvp-dots i{animation:none;opacity:.6}}
`;
  function injectCSS() {
    if (document.getElementById('rb-visuals-style')) return;
    const st = document.createElement('style');
    st.id = 'rb-visuals-style';
    st.textContent = CSS;
    (document.head || document.documentElement).appendChild(st);
  }

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'text') e.textContent = v;
      else if (k === 'onclick') e.addEventListener('click', v);
      else if (k === 'hidden') e.hidden = true;
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids) if (c) e.appendChild(c);
    return e;
  }

  const darkTheme = () => document.documentElement.dataset.theme === 'dark'
    || (document.documentElement.dataset.theme !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches);

  let mermaidReady = null;
  function loadMermaid() {
    if (mermaidReady) return mermaidReady;
    mermaidReady = new Promise((resolve, reject) => {
      if (window.mermaid) { resolve(window.mermaid); return; }
      const sc = document.createElement('script');
      sc.src = '/static/vendor/mermaid.min.js';
      sc.onload = () => (window.mermaid ? resolve(window.mermaid) : reject(new Error('mermaid did not load')));
      sc.onerror = () => { mermaidReady = null; reject(new Error('mermaid did not load')); };
      document.head.appendChild(sc);
    });
    return mermaidReady;
  }

  let seq = 0, theme = '';
  function setTheme(mm, paper) {
    // paper: the light colours whatever the app's theme, for a saved file (static/figexport.js): the dark drawing
    // saved as it was shown had white words on a transparent file, invisible on a page or a slide
    const t = paper ? 'paper' : darkTheme() ? 'dark' : 'light';
    if (t === theme) return;
    // the page's own colours; a plain system font, which mermaid measures and draws the same (a web font it
    // measured before it loaded cut labels short)
    const cs = getComputedStyle(document.documentElement);
    const dark = t === 'dark';
    const v = (n, light, darkv) => (paper ? (n === '--sheet' ? '#FFFFFF' : light) : cs.getPropertyValue(n).trim() || (dark ? darkv : light));
    const ink = v('--ink', '#15181B', '#E5E6E1'), ink2 = v('--ink-2', '#61676C', '#969CA0'), sheet = v('--sheet', '#F7F7F4', '#171B1F');
    const ground = v('--ground', '#EEEFEB', '#121518'), rule = v('--rule', '#D5D7D1', '#2A2F34'), machine = v('--machine', '#4A6487', '#8DA3C4');
    const red = v('--red', '#BD3A2C', '#EC6A58'), ochre = v('--ochre', '#A8761E', '#D2A24C'), moss = v('--moss', '#5E7A3A', '#94B36B'),
      violet = v('--violet', '#6E5A9A', '#A895D2');
    const font = 'Helvetica, Arial, sans-serif';
    // htmlLabels off for every kind (flowchart already had it): an HTML label (in a foreignObject) was measured narrower
    // than it shows (a class diagram's "+float thrust" cut to "+float thrus"), and files and editors can't draw HTML
    mm.initialize({ startOnLoad: false, securityLevel: 'strict', theme: 'base', fontFamily: font, htmlLabels: false,
      themeVariables: { fontFamily: font, fontSize: '14px', darkMode: dark, background: sheet,
        // the same palette and tints as the app's own charts and diagrams (static/figures.js), so they look like one family
        primaryColor: dark ? '#203247' : '#EAF0F7', primaryTextColor: ink, primaryBorderColor: dark ? '#82A9D9' : '#3E6FA8', lineColor: ink2,
        secondaryColor: dark ? '#3A2A1E' : '#FBEEE4', tertiaryColor: dark ? '#1F3329' : '#E8F3EE', textColor: ink,
        mainBkg: dark ? '#203247' : '#EAF0F7', nodeBorder: dark ? '#82A9D9' : '#3E6FA8', clusterBkg: dark ? '#1B232C' : '#F4F7FA', clusterBorder: dark ? '#2E445C' : '#C9D7E6',
        titleColor: ink, edgeLabelBackground: sheet, noteBkgColor: sheet, noteTextColor: ink, noteBorderColor: rule,
        actorBkg: ground, actorBorder: machine, actorTextColor: ink, signalColor: ink2, signalTextColor: ink,
        pie1: dark ? '#82A9D9' : '#3E6FA8', pie2: dark ? '#F09C63' : '#D8763A', pie3: dark ? '#6DC39E' : '#3D9673', pie4: dark ? '#E07D8C' : '#C24D5E',
        pie5: dark ? '#AA95DB' : '#7D63B3', pie6: dark ? '#E0C163' : '#BF9A2D', pie7: dark ? '#62C0D3' : '#2E8EA6', pieStrokeColor: sheet,
        pieTitleTextColor: ink, pieSectionTextColor: sheet, pieLegendTextColor: ink,
        xyChart: { backgroundColor: sheet, titleColor: ink, xAxisLabelColor: ink2, yAxisLabelColor: ink2, xAxisTitleColor: ink2,
          yAxisTitleColor: ink2, xAxisLineColor: rule, yAxisLineColor: rule, xAxisTickColor: rule, yAxisTickColor: rule,
          plotColorPalette: (dark ? ['#82A9D9', '#F09C63', '#6DC39E', '#E07D8C', '#AA95DB'] : ['#3E6FA8', '#D8763A', '#3D9673', '#C24D5E', '#7D63B3']).join(',') } },
      flowchart: { useMaxWidth: true, htmlLabels: false, padding: 14, curve: 'basis', nodeSpacing: 34, rankSpacing: 48 }, sequence: { useMaxWidth: true }, gantt: { useMaxWidth: true },
      xyChart: { useMaxWidth: true, height: 320 } });
    theme = t;
  }

  /** mermaid leaves its scratch element (and, on a failed draw, a "Syntax error" picture) in <body>: remove it */
  function sweep(id) {
    for (const x of [id, 'd' + id, 'i' + id]) {
      const n = document.getElementById(x);
      if (n && !n.closest('.md-visual-fig')) n.remove();
    }
  }
  async function valid(mm, src) {
    try { return (await mm.parse(src, { suppressErrors: true })) !== false; } catch { return false; }
  }
  async function render(mm, src) {
    const id = 'rb-mm-' + (++seq);
    try { return (await mm.render(id, src)).svg; } finally { sweep(id); }
  }

  /** Draws mermaid source to SVG markup. Tries the source as written (with list-like labels made safe), then
   *  with common mistakes fixed; throws an Error whose message is mermaid's first line if neither parses. */
  async function mermaidSvg(src, opts = {}) {
    const mm = await loadMermaid();
    if (opts.light) {
      // drawn in paper colours for a file, then the app's own theme is put back for the chat's drawings
      setTheme(mm, true);
      try { return await mermaidSvgIn(mm, src); } finally { setTheme(mm); }
    }
    setTheme(mm);
    return mermaidSvgIn(mm, src);
  }
  async function mermaidSvgIn(mm, src) {
    // the style kept in the block (static/figedit.js, a %% rbStyle line): its fonts, colours and spacing go to mermaid
    // as an init directive, its background and text edits onto the drawing
    const FE = window.RBFigEdit, st = FE ? (FE.drawStyle ? FE.drawStyle(src, 'mermaid') : FE.styleIn(src, 'mermaid')) : null;
    if (st) src = FE.bare(src, 'mermaid');
    let code = mermaidSafe(src, false);
    if (!(await valid(mm, code))) {
      const fixed = mermaidSafe(fixMermaid(src), false);
      if (fixed !== code && (await valid(mm, fixed))) code = fixed;
      else {
        let why = '';
        try { await mm.parse(code); } catch (e) { why = String((e && e.message) || e || '').split('\n')[0]; }
        throw new Error(why || 'the diagram code has a mistake');
      }
    }
    // mermaid reads each label as Markdown and can't show a list or heading there: a label that starts like
    // "1. Fit", "- check" or "# Step" came out as "Unsupported markdown: list". Those starts are escaped
    // (mermaidSafe); if that error still shows in the drawing, draw it again with the markers left out.
    if (st) code = FE.mermaidSource(code, st, { dark: theme === 'dark' });
    code = await ganttInReach(mm, code);
    let svg = await render(mm, code);
    if (/Unsupported markdown/i.test(svg)) svg = await render(mm, mermaidSafe(code, true));
    return st ? FE.finishSvg(svg, st) : svg;
  }
  /** A Gantt chart kept to what can be drawn. More than 2000 dates along it (a tick a day over ten years) and its
   *  tickInterval is taken out: Mermaid then picks the ticks itself, as it does when none is given. Days left out
   *  (excludes) are counted one by one, so over more than 200 years that is refused. Neither came to an end. */
  const TICK_MS = { millisecond: 1, second: 1e3, minute: 6e4, hour: 36e5, day: 864e5, week: 6048e5, month: 2592e6 };
  async function ganttInReach(mm, code) {
    if (!/^[ \t]*gantt\b/m.test(code) || !/tickInterval|excludes/i.test(code)) return code;
    // (on a line of its own, on more than one, or in the settings at the top: the shortest counts)
    const ticks = [...code.matchAll(/tickInterval["'\s:]{1,20}(\d{1,9})[ \t]{0,9}(millisecond|second|minute|hour|day|week|month)/gi)].map((m) => Math.max(1, +m[1]) * TICK_MS[m[2].toLowerCase()]);
    const without = (word) => code.replace(new RegExp(`^[ \\t]*${word}\\b.*$|["']?${word}["']?[ \\t]*:[ \\t]*(?:"[^"\\n]*"|'[^'\\n]*')[ \\t]*,?`, 'gim'), '');
    let from = Infinity, to = -Infinity;
    try { for (const t of (await mm.mermaidAPI.getDiagramFromText(without('(?:tickInterval|excludes)'))).db.getTasks()) { from = Math.min(from, +t.startTime); to = Math.max(to, +t.endTime); } } catch { return code; }
    if (/^[ \t]*excludes\b/im.test(code) && to - from > 200 * 366 * 864e5) throw new Error('its tasks span more than 200 years, too many to leave out days one by one (excludes)');
    return ticks.length && (to - from) / Math.min(...ticks) > 2000 ? without('tickInterval') : code;
  }
  function mermaidSafe(src, strip) {
    const START = String.raw`(^|[\[("'|{]|\n|<br\s*/?>)([ \t]*)`;
    const num = new RegExp(START + String.raw`(\d+)\.(?=[ \t])`, 'g');
    const mark = new RegExp(START + String.raw`([-*+#>])(?=[ \t])`, 'g');
    return String(src).split('\n').map((line, i) => {
      if (i === 0 || /^\s*(%%|classDef|style|linkStyle|click|class\s)/.test(line)) return line;  // the diagram type and styling lines
      // a no-break space after the marker: looks the same, but Markdown no longer reads it as a list or heading
      return strip ? line.replace(num, '$1$2$3)').replace(mark, '$1$2')
        : line.replace(new RegExp(num.source + String.raw`[ \t]`, 'g'), '$1$2$3. ')
          .replace(new RegExp(START + String.raw`([-*+])[ \t]`, 'g'), '$1$2$3 ')
          .replace(new RegExp(START + String.raw`([#>])(?=[ \t])`, 'g'), '$1$2\\$3');  // mermaid's own syntax uses # and >: escaped
    }).join('\n');
  }

  // ---------- light fixes for the usual mistakes in AI-written diagrams ----------
  const OPEN = { '[': ']', '(': ')', '{': '}' };
  const CLOSE = { ']': '[', ')': '(', '}': '{' };
  const qtext = (s) => '"' + s.trim().replace(/"/g, '#quot;') + '"';
  /** A flowchart line with each plain node label quoted: A[Fit (step 2)] -> A["Fit (step 2)"]. Labels that
   *  are already quoted, and the shapes that start with two brackets ([( stadium, [[ subroutine, (( circle ...)
   *  are left as they are. */
  function quoteNodes(line) {
    let out = '', i = 0;
    while (i < line.length) {
      const c = line[i];
      if (c === '"') {  // a quoted label or edge label: as it is
        const e = line.indexOf('"', i + 1);
        const to = e < 0 ? line.length : e + 1;
        out += line.slice(i, to); i = to; continue;
      }
      if (OPEN[c] && i > 0 && /\w/.test(line[i - 1])) {
        const nx = line[i + 1];
        if (nx === '"' || nx === '`' || '[({/\\>'.includes(nx || '')) { out += c; i++; continue; }
        // the matching close: every kind of bracket nests, quotes are skipped
        const stack = [c];
        let j = i + 1, q = false;
        for (; j < line.length && stack.length; j++) {
          const d = line[j];
          if (d === '"') q = !q;
          else if (q) continue;
          else if (OPEN[d]) stack.push(d);
          else if (CLOSE[d]) { if (stack[stack.length - 1] === CLOSE[d]) stack.pop(); else break; }
        }
        if (!stack.length) {
          const inner = line.slice(i + 1, j - 1);
          if (inner.trim()) { out += c + qtext(inner) + OPEN[c]; i = j; continue; }
        }
      }
      out += c; i++;
    }
    return out;
  }
  function fixMermaid(src) {
    const s = String(src).replace(/[“”]/g, '"').replace(/\r\n?/g, '\n');
    const lines = s.split('\n');
    const head = (lines[0] || '').trim();
    if (/^(flowchart|graph)\b/i.test(head)) {
      return lines.map((line, i) => {
        if (i === 0 || /^\s*(%%|classDef|style|linkStyle|click|class\s|direction\b|end\s*$)/.test(line)) return line;
        if (/^\s*subgraph\b/.test(line)) return line.replace(/^(\s*subgraph\s+[\w-]+\s*)\[([^"\]][^\]]*)\]\s*$/, (m, a, t) => a + '[' + qtext(t) + ']');
        // edge labels: -->|f(x) > 0| -> -->|"f(x) > 0"|
        line = line.replace(/([-=.>ox])\|([^|"\n]+)\|/g, (m, a, t) => a + '|' + qtext(t) + '|');
        return quoteNodes(line);
      }).join('\n');
    }
    if (/^xychart(-beta)?\b/i.test(head)) {
      // axis categories and titles with spaces or punctuation must be quoted
      return lines.map((line) => line
        .replace(/^(\s*x-axis\s*)\[([^\]]*)\]/, (m, a, items) => a + '[' + items.split(',').map((t) => (/^\s*".*"\s*$/.test(t) ? t.trim() : qtext(t))).join(', ') + ']')
        .replace(/^(\s*(?:title|x-axis|y-axis)\s+)(?!["[])([^"\n]*?[^\d\s>-][^"\n]*?)(\s+-?\d[\d.]*\s*-->\s*-?\d[\d.]*)?\s*$/, (m, a, t, range) => a + qtext(t) + (range || ''))
      ).join('\n');
    }
    return s;
  }

  // ---------- the box a diagram or figure sits in ----------
  function visualBox(kind, src, makeFigure) {
    injectCSS();
    const fig = el('div', { class: 'md-visual-fig' });
    const code = el('pre', { class: 'md-visual-code', hidden: true }, el('code', { text: src }));
    const show = el('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Show code',
      onclick: () => { code.hidden = !code.hidden; show.textContent = code.hidden ? 'Show code' : 'Hide code'; } });
    const save = el('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Save image', onclick: async () => {
      // a drawing Mermaid made: saved on its journal's column, as its PNG, TIFF and EPS are (static/figures.js)
      if (kind === 'mermaid' && window.RBFigures && window.RBFigures.saveMermaid) { window.RBFigures.saveMermaid('svg', code.textContent.trim() || src); return; }
      // a file that looks the same anywhere, in paper colours (static/figexport.js); the drawing as shown if that fails
      let svg = '';
      try { if (window.RBFigExport) svg = await window.RBFigExport.figureSvg(kind, code.textContent.trim() || src, fig); } catch { /* below */ }
      if (!svg) svg = fig.querySelector('svg') ? fig.querySelector('svg').outerHTML : kind === 'svg' ? (window.RBFigEdit ? window.RBFigEdit.svgSource(src) : src) : '';
      if (!svg) return;
      const name = kind === 'svg' ? 'figure.svg' : 'diagram.svg';
      // through the server (static/blocks.js saveFile): the Mac window doesn't save blob: links
      if (window.RBBlocks && window.RBBlocks.saveFile) { window.RBBlocks.saveFile(name, 'image/svg+xml', svg); return; }
      const url = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }));
      const a = el('a', { href: url, download: name });
      document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 2000);
    } });
    const box = el('div', { class: 'md-visual md-visual-' + kind }, fig, el('div', { class: 'md-visual-tools' }, show, save), code);
    makeFigure(fig, { code, show, save });
    // Edit figure (static/figedit.js): its look, text and size, for charts, diagrams, mermaid and SVG figures
    if (window.RBFigEdit) window.RBFigEdit.attach(box, kind);
    // Style (static/looks.js): Presentation, Paper, Minimal or Expressive for this one, or for everything
    if (window.RBLooks) window.RBLooks.attach(box, kind);
    if (sizes) sizes.observe(box);
    return box;
  }
  // A figure's box changed height (it was drawn, however long that took): said on the box with how much, so the log
  // it stands in can keep what you are reading in place (static/app.js).
  const heights = new WeakMap();
  const sizes = window.ResizeObserver ? new ResizeObserver((entries) => {
    for (const { target } of entries) {
      const was = heights.get(target), now = target.offsetHeight;
      if (!now) continue;  // not shown (a closed chat): it has the same height when it is shown again
      heights.set(target, now);
      if (was && was !== now) target.dispatchEvent(new CustomEvent('rb:figure-resized', { bubbles: true, detail: { was, now } }));
    }
  }) : null;

  /** mermaid fits its drawing to the chat's width however wide it is: a sequence of five actors came out with 4 px
   *  words. Shrunk no further than its smallest words stay readable (10 px); past that it keeps that size and the
   *  figure scrolls sideways, from its left edge. */
  function readableMermaid(fig) {
    const svg = fig.querySelector('svg');
    const vb = svg && svg.viewBox && svg.viewBox.baseVal;
    if (!vb || !vb.width || !fig.clientWidth) return;
    let small = 14;
    for (const t of svg.querySelectorAll('text')) {
      const f = parseFloat(getComputedStyle(t).fontSize);
      if (f && t.textContent.trim()) small = Math.min(small, f);
    }
    // (words of 10 px or less as drawn, a Gantt chart's dates, keep their size: they were shrunk to 4 px)
    const scale = fig.clientWidth / vb.width, min = Math.min(1, 10 / Math.max(small, 8));
    if (scale >= min) return;
    svg.style.maxWidth = 'none';
    svg.style.width = Math.ceil(vb.width * min) + 'px';
    svg.style.flex = '0 0 auto';
    fig.style.justifyContent = 'flex-start';
  }

  /** A figure being drawn (or fixed) shows as the same quiet line as while the answer was written, in a box
   *  without its frame and buttons: a bordered box with only buttons in it read as a glitch. busy(fig, false)
   *  gives the box back its frame for the figure or the error. */
  function busy(fig, text) {
    const box = fig.parentElement;
    if (box) box.classList.toggle('md-visual-drawing', !!text);
    if (!text) return;
    fig.replaceChildren(el('div', { class: 'md-visual-wait md-visual-busy' },
      el('span', { class: 'mvp-dots', 'aria-hidden': 'true' }, el('i'), el('i'), el('i')), el('span', { class: 'mvp-t', text })));
  }

  /** A block that couldn't be drawn says why, with its code open under it. fix: what its Fix it button does. */
  function failed(fig, t, text, why, fix) {
    busy(fig, false);
    fig.replaceChildren(el('div', { class: 'md-visual-err', title: why || '', text }));
    if (fix) fig.firstChild.append(el('button', { type: 'button', text: 'Fix it', title: 'Ask the AI to fix it', onclick: fix }));
    t.code.hidden = false; t.show.textContent = 'Hide code'; t.save.hidden = true;
  }
  /** What happens when a block can't be drawn: one of an answer just written here is sent to the AI by itself, once;
   *  any other shows its error and Fix it (static/blocks.js repair). fail(fix) shows the error; draw(fixed) draws the
   *  corrected block, and throws or rejects when that can't be drawn either: it is not sent again by itself. */
  async function mend(lang, src, why, fig, t, what, { fail, draw }, byYou) {
    if (t.saves === undefined) t.saves = !t.save.hidden;
    if (byYou) { t.code.hidden = true; t.show.textContent = 'Show code'; busy(fig, `Fixing the ${what}…`); }
    const fixed = B() ? await B().repair(lang, src, why, fig, byYou) : '';
    if (!fixed) { fail(fixed === null ? () => mend(lang, src, why, fig, t, what, { fail, draw }, true) : null); return; }
    busy(fig, `Fixing the ${what}…`);
    try { await draw(fixed); } catch { fail(null); return; }
    if (t.saves) t.save.hidden = false;
    t.code.firstChild.textContent = fixed;
    B().repaired(lang, src, fixed);
  }

  /** The mark that a block is being drawn (static/blocks.js hang): taken away by the function this gives back. */
  const H = () => (B() && B().hang) || { keyOf: () => '', held: () => false, run: (h, fn) => fn(), begin: () => () => {}, allow() {} };
  /** A block whose last drawing never ended: not drawn again by itself. go: draws it, because you asked. */
  function heldBox(pre, kind, src, go) {
    const box = visualBox(kind, src, (fig, t) => {
      t.save.hidden = true;
      fig.replaceChildren(el('div', { class: 'md-visual-err md-visual-held', role: 'status',
        text: 'This figure did not finish drawing last time, so it was not drawn again by itself. It may stop the app from answering.' },
      el('button', { type: 'button', text: 'Draw it', onclick: () => go(box) })));
    });
    pre.replaceWith(box);
  }

  let line = Promise.resolve();  // Mermaid draws one at a time: each is marked when its turn comes
  const inLine = (fn) => { const p = line.then(fn); line = p.catch(() => {}); return p; };
  const cache = new Map();  // theme + source -> {svg} | {err} | Promise
  function drawMermaid(pre, src) {
    // (the default look and the journal the figures are for change the drawing)
    const key = (darkTheme() ? 'd' : 'l') + (window.RBLooks ? window.RBLooks.current() + JSON.stringify(window.RBLooks.target ? window.RBLooks.target() : null) : '') + '\u0000' + src;
    pre.replaceWith(visualBox('mermaid', src, (fig, t) => {
      // once drawn: readable in the chat, then on its journal's column and checked (static/figures.js mermaidDrawn)
      const mark = H().keyOf('mermaid', src);
      const ok = (svg, s) => { H().run(mark, () => { busy(fig, false); fig.innerHTML = svg; }); requestAnimationFrame(() => H().run(mark, () => { readableMermaid(fig);
        if (window.RBFigures && window.RBFigures.mermaidDrawn) window.RBFigures.mermaidDrawn(fig, s || src); })); };
      const make = (s) => inLine(async () => { await loadMermaid(); const done = H().begin(mark); try { return await mermaidSvg(s); } finally { done(); } });
      const fail = (e) => {
        const why = (e && e.message) || String(e);
        mend('mermaid', src, why, fig, t, 'diagram', {
          fail: (fix) => failed(fig, t, 'Couldn’t draw this diagram: its code has a mistake. Here is the code instead.', why, fix),
          draw: async (fixed) => ok(await make(fixed), fixed),
        });
      };
      let v = cache.get(key);
      if (v && !(v instanceof Promise)) { if (v.err) fail(v.err); else ok(v.svg); return; }
      busy(fig, 'Drawing diagram…');
      if (!v) {
        v = make(src).then((svg) => ({ svg }), (err) => ({ err }));
        cache.set(key, v);
        v.then((r) => cache.set(key, r));
      }
      v.then((r) => { if (r.err) fail(r.err); else ok(r.svg); });
    }));
  }

  // ---------- blocks other features registered (static/blocks.js: charts, pages, slides, …) ----------
  const langOf = (code) => { const m = /(?:^|\s)language-(\S+)/.exec(code.className); return m ? m[1].toLowerCase() : ''; };
  const B = () => window.RBBlocks || null;
  function codeSel() {
    // (not CSS.escape: this file's own `CSS` is its stylesheet text; registered names are plain words anyway)
    const extra = B() ? B().langs().filter((l) => /^[a-z0-9_-]+$/.test(l)).map((l) => `pre > code.language-${l}`) : [];
    return ['pre > code.language-mermaid', 'pre > code.language-svg', ...extra].join(', ');
  }
  /** A registered block drawn in the usual box; when it can't be drawn, see mend. */
  function drawRegistered(pre, spec, src, opts = {}) {
    const box = visualBox(spec.lang, src, (fig, t) => {
      for (const s of spec.save || []) {
        t.save.parentElement.insertBefore(el('button', { class: 'btn btn-text btn-sm', type: 'button', text: s.label,
          onclick: (e) => s.run(t.src || src, fig, e.currentTarget) }), t.save);
      }
      t.save.hidden = !spec.saveSvg;
      busy(fig, spec.lang === 'diagram' ? 'Drawing diagram…' : spec.lang === 'slides' ? 'Building slides…' : `Building ${spec.label}…`);
      // each figure is drawn in a task of its own (not a microtask of the redraw that placed it): an answer that
      // finished with a chart and a diagram drew both, and the whole answer, in one long frame
      // (while a kind fetches what it needs first there is no mark: one that hangs leaves none on those that were only
      // waiting for a library or the server)
      const key = H().keyOf(...(opts.orig ? [opts.orig.lang, opts.orig.src] : [spec.lang, src])), paints = spec.lang !== 'page';
      const attempt = async (s) => {
        await new Promise((r) => setTimeout(r, 0));
        let got;
        if (spec.ready) { got = await H().run(key, () => spec.ready(s), paints); await new Promise((r) => setTimeout(r, 0)); }
        const done = H().begin(key);
        try { return { node: await H().run(key, () => spec.draw(s, { dark: darkTheme(), lang: spec.lang, got }), paints), done }; } catch (e) { done(); throw e; }
      };
      const show = ({ node, done }, s) => { t.src = s; busy(fig, false); fig.replaceChildren(node); t.code.firstChild.textContent = s; done(paints); };
      attempt(src).then((got) => show(got, src), (e) => {
        // read from a Mermaid block (static/figures.js fromMermaid) and it didn't work out: Mermaid draws the original
        if (opts.fallback) { H().run(key, () => opts.fallback(box)); return; }
        const why = (e && e.message) || String(e);
        mend(spec.lang, src, why, fig, t, spec.label, {
          fail: (fix) => failed(fig, t, `Couldn’t draw this ${spec.label}: ${why || 'its description has a mistake'}. Here is its code instead.`, why, fix),
          draw: async (fixed) => show(await attempt(fixed), fixed),
        });
      });
    });
    if (opts.cls) box.classList.add(opts.cls);
    if (opts.orig) box._rbOrig = opts.orig;  // drawn from another block (a mermaid flowchart): edits are kept in that
    pre.replaceWith(box);
  }

  // ---------- SVG schematics: light XML fix, validation and repair ----------
  function cleanSvg(src) {
    let s = String(src || '').trim();
    // add standard SVG namespace if the model forgot it (required for <img src="data:image/svg+xml...">)
    if (!/\bxmlns\s*=/i.test(s)) s = s.replace(/<svg\b/i, '<svg xmlns="http://www.w3.org/2000/svg"');
    // escape bare ampersands that aren't valid XML entities (e.g. "A & B")
    s = s.replace(/&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)/g, '&amp;');
    // synthesize viewBox when width & height are plain numbers but viewBox is absent
    if (!/\bviewBox\s*=/i.test(s)) {
      const wm = /<svg\b[^>]*\bwidth\s*=\s*["'](\d+(?:\.\d+)?)(?:px)?["']/i.exec(s);
      const hm = /<svg\b[^>]*\bheight\s*=\s*["'](\d+(?:\.\d+)?)(?:px)?["']/i.exec(s);
      if (wm && hm) s = s.replace(/<svg\b/i, `<svg viewBox="0 0 ${wm[1]} ${hm[1]}"`);
    }
    return s;
  }
  /** How many parts a browser draws for an SVG: each one as often as it is used. A <use> of a group of ten <use>s of a group
   *  of ten ... is a few hundred characters and a billion parts; a marker is drawn at every point of its line, and
   *  patterns, masks and clips hold drawings of their own. */
  const MAX_PARTS = 100000, TOO_MANY = 'it repeats its own parts too many times to be drawn';
  function svgParts(doc) {
    const byId = new Map(), known = new Map(), open = new Set();
    for (const e of doc.querySelectorAll('[id]')) if (!byId.has(e.id)) byId.set(e.id, e);
    if (!byId.size) return 0;
    // a style sheet's rules that name another part, by the elements they are for: the browser is asked once for each rule,
    // and one that needs longer than a second for them all is too much to draw
    const rules = new Map(), until = performance.now() + 1000;
    let many = 0;
    for (const st of doc.querySelectorAll('style')) for (const r of st.textContent.split('}')) {
      const [body, sel] = r.split('{').reverse();   // (the last two: what is before them is an @media around the rule)
      if (!sel || !body.includes('url(') || ++many > 200) continue;
      if (performance.now() > until) return Infinity;
      try { for (const e of doc.querySelectorAll(sel)) { const has = rules.get(e); if (has) has.push(body); else rules.set(e, [body]); } } catch { /* not one a browser reads */ }
    }
    const POINTS = /marker(?:-start|-mid|-end)?/;
    const count = (e) => {
      if (known.has(e)) return known.get(e);
      if (open.has(e)) return 0;   // (one that holds itself: a browser leaves it out)
      open.add(e);
      let n = 1;
      const add = (id, times = 1) => { const x = byId.get(id); if (x) n += times * count(x); };
      const named = (text, prop) => {
        for (const m of text.matchAll(/url\(\s*["']?#([^"')\s]+)/g)) add(m[1], POINTS.test(prop) ? ((e.getAttribute('d') || e.getAttribute('points') || '').match(/-?[\d.]+/g) || []).length / 2 + 2 : 1);
      };
      for (const a of e.attributes) {
        if (a.localName === 'href' && a.value.trim()[0] === '#') add(a.value.trim().slice(1));
        else if (a.value.includes('url(')) for (const one of a.name === 'style' ? a.value.split(';') : [`${a.name}:${a.value}`]) named(one, one.slice(0, one.indexOf(':')));
      }
      for (const body of rules.get(e) || []) for (const one of body.split(';')) named(one, one.slice(0, one.indexOf(':')));
      for (const c of e.children) n += count(c);
      open.delete(e);
      known.set(e, n);
      return n;
    };
    return count(doc.documentElement);
  }
  function parseSvgError(src) {
    try {
      const doc = new DOMParser().parseFromString(src, 'image/svg+xml');
      const err = doc.querySelector('parsererror');
      if (err) return (err.textContent || 'invalid SVG XML').trim().split('\n')[0].slice(0, 200);
      if (!doc.documentElement || doc.documentElement.nodeName.toLowerCase() !== 'svg') return 'root element is not <svg>';
      if (svgParts(doc) > MAX_PARTS) return TOO_MANY;
      return '';
    } catch (e) {
      return (e && e.message) || 'invalid SVG XML';
    }
  }
  function drawSvg(pre, src) {
    pre.replaceWith(visualBox('svg', src, (fig, t) => {
      const show = (raw) => H().run(H().keyOf('svg', src), () => {
        const shown = cleanSvg(window.RBFigEdit ? window.RBFigEdit.svgSource(raw) : raw);
        const err = parseSvgError(shown);
        if (err) return err;
        busy(fig, false);
        const done = H().begin(H().keyOf('svg', src));
        const img = el('img', { alt: 'Figure' });
        img.onload = () => done(true); img.onerror = () => done();
        img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(shown);
        fig.replaceChildren(img);
        t.code.firstChild.textContent = raw;
        // its maths typeset (static/figmath.js): the picture is replaced once that is done, and slides, Save image
        // and Polish take the typeset one (they read the picture); fig._rbMath says when it is there
        const FM = window.RBFigMath;
        if (FM && FM.has(shown)) {
          fig._rbMath = FM.svg(shown).then((out) => {
            if (out !== shown && img.isConnected) img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(out);
          }, () => {});
        }
        return '';
      });
      const err = show(src);
      if (!err) return;
      if (B() && B().justWrote(src)) busy(fig, 'Fixing the figure…');
      mend('svg', src, err, fig, t, 'figure', {
        fail: (fix) => failed(fig, t, `Couldn’t draw this figure: ${err === TOO_MANY ? err : 'its SVG has a syntax error'}. Here is the code instead.`, err, fix),
        draw: async (fixed) => { const e2 = show(fixed); if (e2) throw new Error(e2); },
      });
    }));
  }

  /** Draws every ```mermaid and ```svg block, and every registered block, inside `containers` (a selector) under root. */
  function draw(root, containers) {
    if (!root) return;
    const CODE_SEL = codeSel();
    const sel = String(containers || '*').split(',').map((c) => CODE_SEL.split(', ').map((x) => c.trim() + ' ' + x).join(', ')).join(', ');
    for (const code of root.querySelectorAll(sel)) {
      if (code.parentElement.parentElement) drawOne(code.parentElement, code);
    }
  }
  function drawOne(pre, code) {
    const src = code.textContent.trim();
    if (!src) return;
    const spec = B() && B().get(langOf(code));
    const mermaid = code.classList.contains('language-mermaid'), svg = code.classList.contains('language-svg');
    const kind = svg ? 'svg' : spec && !mermaid ? spec.lang : 'mermaid', key = H().keyOf(kind, src);
    if (H().held(key)) {
      heldBox(pre, kind, src, (box) => { H().allow(key); box.replaceWith(pre); drawOne(pre, code); });
      return;
    }
    // marked before anything is done with it, in the page's own checks too
    H().run(key, () => place(pre, code, src, spec, svg, mermaid), kind !== 'page');
  }
  function place(pre, code, src, spec, svg, mermaid) {
    if (svg && !/^(?:<\?xml[^>]*>\s*|<!--[\s\S]*?-->\s*)*<svg[\s>]/i.test(src)) return;
    if (svg) { drawSvg(pre, src); return; }
    if (spec && !mermaid) { drawRegistered(pre, spec, src); return; }
    // a Mermaid flowchart, xychart or timeline is drawn by the app's own renderers (static/figures.js): one family
    // of figures, laid out properly, and a sloppy block still reads; anything else stays Mermaid's
    const conv = window.RBFigures && window.RBFigures.fromMermaid(src);
    if (conv && window.RBFigEdit) conv.src = window.RBFigEdit.carry('mermaid', conv.lang, src, conv.src);
    const cspec = conv && B() && B().get(conv.lang);
    if (cspec) {
      drawRegistered(pre, cspec, conv.src, { cls: 'md-visual-mermaid', orig: { lang: 'mermaid', src }, fallback: (box) => {
        const p2 = el('pre', {}, el('code', { class: 'language-mermaid', text: src }));
        box.replaceWith(p2);
        drawMermaid(p2, src);
      } });
      return;
    }
    drawMermaid(pre, src);
  }
  /** What a block being written says: "Drawing diagram…", "Building chart…". */
  function pendingLabel(code) {
    const lang = langOf(code), spec = B() && B().get(lang);
    if (lang === 'svg') return 'Drawing figure…';
    if (lang === 'mermaid' || lang === 'diagram' || !spec) return 'Drawing diagram…';
    if (lang === 'slides') return 'Building slides…';
    return `Building ${spec.label}…`;
  }
  /** While an answer is being written: each diagram or figure (complete or not) shows as one quiet line, "Drawing
   *  diagram…" with three pulsing dots, the height of a line of text. It becomes the figure when the answer is
   *  finished (a big empty frame per figure, several in an answer, read as a glitch). `root` may be a fragment not
   *  yet in the page (static/app.js paintLiveMD), so the placeholder is part of what is kept for that block. */
  function pending(root) {
    if (!root) return;
    injectCSS();
    for (const code of root.querySelectorAll(codeSel())) {
      // a page being written shows itself being built (static/pages.js liveCard)
      if (langOf(code) === 'page' && window.RBPages && window.RBPages.liveCard) { code.parentElement.replaceWith(window.RBPages.liveCard(code.textContent)); continue; }
      // a long block (slides) takes a while to write: the line says how far it has got
      const n = code.textContent.split('\n').filter((l) => l.trim()).length;
      const dots = el('span', { class: 'mvp-dots', 'aria-hidden': 'true' }, el('i'), el('i'), el('i'));
      const line = el('div', { class: 'md-visual-pending' }, dots,
        el('span', { class: 'mvp-t', text: pendingLabel(code) }),
        n > 2 ? el('span', { class: 'mvp-n', text: `${n} lines so far` }) : null);
      code.parentElement.replaceWith(line);
    }
  }

  window.RBVisuals = { draw, pending, mermaidSvg, fixMermaid, cleanSvg, darkTheme };
})();
