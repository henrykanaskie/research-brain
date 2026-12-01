/* research_brain: slides (```slides blocks; app/slides.py and app/slides_design.py make them).
 *
 * The AI (any agent) writes a short JSON outline; the server plans the deck (a key number becomes a big-number
 * slide, steps a process, rows a table, a long list two slides; a title, agenda, references and closing slide are
 * added when missing) and draws every slide as primitives in the chosen theme. This page draws the same
 * primitives, so the preview is the file: Lab, Conference, Minimal and Paper themes, or your own PowerPoint
 * template (then the template's own kinds of slide are drawn from its layouts, here and in the file).
 *
 * Click a slide to edit the outline slide it came from (title, points, layout, notes); slides the app added say so
 * and follow the deck. Edits are kept in the answer (rb:block-repaired, static/app.js). "Revise with AI" asks the
 * user's AI agent; "Download .pptx" saves a real PowerPoint file with the answer's figures in it.
 */
(() => {
  'use strict';
  const B = () => window.RBBlocks || null;
  if (!B()) return;

  const KINDS = [['title', 'Title'], ['section', 'Section'], ['bullets', 'Bullets'], ['two-column', 'Two columns'],
    ['figure', 'Figure'], ['stat', 'Big number'], ['table', 'Table'], ['process', 'Process / timeline'],
    ['image', 'Full-slide picture'], ['quote', 'Quote'], ['agenda', 'Agenda'], ['references', 'References'], ['closing', 'Closing']];
  const AUTO = { title: 'a title slide', agenda: 'an agenda', references: 'the references', closing: 'a closing slide' };
  const PT = 100 / 960;  // a 16:9 slide is 960 pt wide: 1 pt in container width units

  const CSS = `
.sl-box{font:13px/1.4 var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);width:100%}
.sl-bar{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;margin:0 0 8px}
.sl-bar .sl-n{color:var(--ink-2,#61676C)}
.sl-bar select,.sl-ed select,.sl-ed input,.sl-ed textarea,.sl-rev input{font:13px var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);background:var(--sheet,#F7F7F4);border:1px solid var(--rule,#D5D7D1);border-radius:6px;padding:4px 6px;box-sizing:border-box}
.sl-bar .sl-sp{flex:1}
.sl-btn{font:12.5px var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);background:none;border:1px solid var(--rule,#D5D7D1);border-radius:6px;padding:4px 9px;cursor:pointer}
.sl-btn:hover{background:color-mix(in srgb,var(--ink,#15181B) 6%,transparent)}
.sl-btn[disabled]{opacity:.5;cursor:default}
.sl-btn.sl-main{background:var(--ink,#15181B);color:var(--sheet,#F7F7F4);border-color:var(--ink,#15181B)}
.sl-strip{display:grid;grid-template-columns:repeat(auto-fill,minmax(168px,1fr));gap:12px 10px;padding:2px 2px 8px}
.sl-more{grid-column:1/-1;justify-self:start;font:12.5px/1.4 var(--sans,system-ui,sans-serif);color:var(--machine,#4A6487);background:none;border:0;padding:4px 2px;cursor:pointer;border-radius:4px}
.sl-more:hover{text-decoration:underline}
.sl-more:focus-visible{outline:2px solid var(--machine,#4A6487);outline-offset:2px}
.sl-th{min-width:0;cursor:pointer;position:relative;border-radius:4px;outline-offset:2px}
.sl-th.on{outline:2px solid var(--machine,#4A6487)}
.sl-th.sub{outline:1px dashed var(--machine,#4A6487)}
.sl-th .sl-num{display:block;margin-top:3px;font:11px var(--sans,system-ui,sans-serif);color:var(--ink-2,#61676C);font-variant-numeric:tabular-nums}
.sl-th .sl-num i{font-style:normal;opacity:.75}
.sl-slide{position:relative;width:100%;overflow:hidden;container-type:inline-size;border:1px solid var(--rule,#D5D7D1);border-radius:3px;background:#fff;box-sizing:border-box;box-shadow:0 1px 2px rgba(0,0,0,.06)}
.sl-slide .sl-bg{position:absolute;inset:0;background-size:cover;background-position:center}
.sl-slide .sl-pic{position:absolute;object-fit:contain}
.sl-slide .sl-t,.sl-slide .sl-b{position:absolute;overflow:hidden;box-sizing:border-box;z-index:2}
.sl-slide .sl-t{font-weight:600;line-height:1.1;display:flex;align-items:center;font-size:4.6cqw}
.sl-slide .sl-t.center{justify-content:center;text-align:center;font-size:6.4cqw}
.sl-slide .sl-b{font-size:2.5cqw;line-height:1.3}
.sl-slide .sl-b ul{margin:0;padding-left:1.2em}
.sl-slide .sl-b li{margin:0 0 .35em}
.sl-slide .sl-b li li{font-size:.86em;margin:.2em 0}
.sl-slide .sl-b .sl-colh{font-weight:600;margin:0 0 .3em}
.sl-slide .sl-sub{text-align:center;font-size:3cqw;opacity:.85}
.sl-slide .sl-quote{font-size:3.6cqw;font-style:italic;display:flex;flex-direction:column;justify-content:center;text-align:center}
.sl-slide .sl-quote .by{font-style:normal;font-size:2.4cqw;margin-top:.6em;opacity:.8}
.sl-slide .sl-fig{display:flex;align-items:center;justify-content:center;border:1px dashed currentColor;opacity:.75;font-size:2.4cqw}
.sl-slide .sl-fig img{max-width:100%;max-height:100%;object-fit:contain}
.sl-slide .sl-cap{position:absolute;font-size:1.9cqw;font-style:italic;text-align:center;z-index:2}
.sl-slide .sl-cite{position:absolute;left:7%;right:7%;bottom:2%;font-size:1.5cqw;opacity:.7;z-index:2;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sl-slide .sp{position:absolute;box-sizing:border-box;z-index:1}
.sl-slide .sp-t{display:flex;flex-direction:column;overflow:hidden;z-index:1}
.sl-slide .sp-t.m{justify-content:center}.sl-slide .sp-t.b{justify-content:flex-end}
.sl-slide .sp-p{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;font-kerning:normal}
.sl-slide .sp-p.bul{display:grid;grid-template-columns:var(--hang) 1fr}
.sl-slide .sp-p.bul>span:first-child{white-space:nowrap}
.sl-slide .sp-line{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible;z-index:1}
.sl-slide .sp-pic{display:flex;align-items:center;justify-content:center;z-index:1}
.sl-slide .sp-pic img{max-width:100%;max-height:100%;object-fit:contain}
.sl-slide table.sp-tab{position:absolute;border-collapse:collapse;table-layout:fixed;z-index:1}
.sl-slide table.sp-tab td,.sl-slide table.sp-tab th{padding:.35em .7em;text-align:left;vertical-align:middle;overflow:hidden;overflow-wrap:anywhere}
.sl-big{margin:4px 0 8px;max-width:720px}
.sl-auto{font-size:12px;color:var(--ink-2,#61676C);margin:0 0 8px}
.sl-ed{display:grid;grid-template-columns:110px 1fr;gap:6px 10px;align-items:start;max-width:720px;margin:0 0 6px}
.sl-ed label{color:var(--ink-2,#61676C);padding-top:5px}
.sl-ed textarea{min-height:64px;resize:vertical;width:100%}
.sl-ed input{width:100%}
.sl-acts{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 4px}
.sl-rev{display:flex;gap:6px;margin:6px 0;max-width:720px}
.sl-rev input{flex:1}
.sl-msg{color:var(--ink-2,#61676C);font-size:12px;margin:4px 0}
.sl-msg.err{color:var(--red,#BD3A2C)}
@media (max-width:520px){.sl-ed{grid-template-columns:1fr}.sl-ed label{padding-top:0}.sl-strip{grid-template-columns:repeat(auto-fill,minmax(130px,1fr))}}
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
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'text') e.textContent = v;
      else if (k === 'class') e.className = v;
      else if (k.startsWith('on') && typeof v === 'function') e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const k of kids.flat()) if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(String(k)));
    return e;
  }
  const SVGNS = 'http://www.w3.org/2000/svg';
  async function api(method, url, body) {
    const opt = { method, headers: {} };
    if (body instanceof FormData) opt.body = body;
    else if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    const r = await fetch(url, opt);
    let d = null;
    try { d = await r.json(); } catch { d = null; }
    if (!r.ok) {
      const det = d && d.detail;
      throw new Error(typeof det === 'string' ? det : `Something went wrong (${r.status})`);
    }
    return d;
  }
  const toast = (msg, kind) => { const rb = window.__rb; if (rb && rb.toast) rb.toast(msg, kind || 'info'); };

  // ---------------------------------------------------------------- bullets as text and back
  function itemsToText(items) {
    const out = [];
    for (const it of items || []) {
      if (Array.isArray(it)) for (const s of it) out.push('  - ' + s);
      else out.push(it);
    }
    return out.join('\n');
  }
  function textToItems(text) {
    const out = [];
    for (const raw of String(text || '').split('\n')) {
      if (!raw.trim()) continue;
      const sub = /^(\s{2,}|\t)/.test(raw);
      const t = raw.replace(/^\s*([-*\u2022]|\d+[.)])\s+/, '').trim();
      if (!t) continue;
      if (sub && out.length) {
        if (Array.isArray(out[out.length - 1])) out[out.length - 1].push(t);
        else out.push([t]);
      } else out.push(t);
    }
    return out;
  }
  const rowsToText = (cols, rows) => [cols || [], ...(rows || [])].map((r) => r.join(' | ')).join('\n');
  function textToRows(text) {
    const lines = String(text || '').split('\n').filter((l) => l.trim()).map((l) => l.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim()));
    return { columns: lines[0] || [], rows: lines.slice(1) };
  }
  const stepsToText = (steps) => (steps || []).map((s) => (s.text ? `${s.title}: ${s.text}` : s.title)).join('\n');
  function textToSteps(text) {
    return String(text || '').split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
      const i = l.indexOf(': ');
      return i > 0 && i <= 40 ? { title: l.slice(0, i), text: l.slice(i + 2) } : { title: l, text: '' };
    });
  }

  // ---------------------------------------------------------------- figures from the same answer
  /** The figures drawn in the same answer (charts, diagrams, figures), in order: figure 1 is the first. */
  function answerFigures(box) {
    const root = box.closest('.msg-body, .ai-sum-body, .md') || document;
    return [...root.querySelectorAll('.md-visual')].filter((v) => !v.contains(box) && !v.classList.contains('md-visual-slides')
      && !v.classList.contains('md-visual-page'));
  }
  function svgDataUrl(svg) {
    const c = svg.cloneNode(true);
    const r = svg.getBoundingClientRect();
    if (!c.getAttribute('xmlns')) c.setAttribute('xmlns', SVGNS);
    if (!c.getAttribute('width') && r.width) c.setAttribute('width', String(Math.round(r.width)));
    if (!c.getAttribute('height') && r.height) c.setAttribute('height', String(Math.round(r.height)));
    return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(c));
  }
  /** A diagram drawn for the narrow chat comes out tall (a pipeline one box wide), and on a 16:9 slide even a
   *  full-height column made it unreadable. For slides it is laid out again for a slide's width (static/figures.js
   *  diagramText: the chain wraps into bands or turns sideways), kept when that is clearly wider. Cached per
   *  figure box; onReady redraws the slides once it is there. */
  const wideCache = new WeakMap();
  function wideDiagram(v, onReady) {
    if (!v || !v.classList.contains('md-visual-diagram')) return null;
    if (wideCache.has(v)) return wideCache.get(v);
    const F = window.RBFigures, svg = v.querySelector('.md-visual-fig svg'), code = v.querySelector('.md-visual-code code');
    const r = svg && svg.getBoundingClientRect();
    if (!F || !F.diagramText || !svg || !code || !r || !r.width || r.height < r.width * 1.25) { wideCache.set(v, null); return null; }
    wideCache.set(v, null);  // asked once
    Promise.resolve().then(() => F.diagramText(code.textContent, F.theme(false), 960)).then((out) => {
      if (!out || !out.svg || !out.w || !out.h || out.w / out.h < (r.width / r.height) * 1.4) return;
      const url = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(out.svg.includes('xmlns') ? out.svg : out.svg.replace('<svg', `<svg xmlns="${SVGNS}"`));
      wideCache.set(v, { url, aspect: +(out.w / out.h).toFixed(3) });
      if (onReady) onReady();
    }).catch(() => {});
    return null;
  }
  /** A figure's picture as a URL the preview can show (SVG as it is; a tall diagram in its slide layout). */
  function figureUrl(v) {
    if (!v) return '';
    const wide = wideCache.get(v);
    if (wide) return wide.url;
    const img = v.querySelector('.md-visual-fig img');
    if (img && img.src) return img.src;
    const svg = v.querySelector('.md-visual-fig svg');
    return svg ? svgDataUrl(svg) : '';
  }
  /** The same as PNG (what goes into the .pptx): sharp enough for a projector, on white. '' when it can't be. */
  function figurePng(v) {
    const url = figureUrl(v);
    if (!url) return Promise.resolve('');
    return new Promise((resolve) => {
      const im = new Image();
      im.onload = () => {
        try {
          const w = im.naturalWidth || 800, h = im.naturalHeight || 600;
          const k = Math.min(3, 3000 / Math.max(w, h));
          const cv = document.createElement('canvas');
          cv.width = Math.max(1, Math.round(w * k)); cv.height = Math.max(1, Math.round(h * k));
          const g = cv.getContext('2d');
          g.fillStyle = '#fff'; g.fillRect(0, 0, cv.width, cv.height);
          g.drawImage(im, 0, 0, cv.width, cv.height);
          resolve(cv.toDataURL('image/png'));
        } catch { resolve(''); }
      };
      im.onerror = () => resolve('');
      im.src = url;
    });
  }

  // ---------------------------------------------------------------- drawing primitives (app/slides_design.py)
  const pc = (f) => `${(f * 100).toFixed(3)}%`;
  function box(node, p) { Object.assign(node.style, { left: pc(p.x), top: pc(p.y), width: pc(p.w), height: pc(p.h) }); return node; }
  const fs = (pt) => `${(pt * PT).toFixed(3)}cqw`;
  function para(p) {
    const n = el('p', { class: 'sp-p' });
    n.style.fontSize = fs(p.size);
    n.style.fontFamily = p.css || 'system-ui, sans-serif';
    n.style.color = p.color || '#111';
    n.style.fontWeight = p.bold ? '700' : '400';
    n.style.fontStyle = p.italic ? 'italic' : 'normal';
    n.style.textAlign = p.align === 'c' ? 'center' : p.align === 'r' ? 'right' : 'left';
    n.style.lineHeight = String(p.line || 1.15);
    if (p.after) n.style.marginBottom = fs(p.after);
    if (p.level) n.style.marginLeft = fs(18 * p.level);
    if (p.bullet) {
      n.classList.add('bul');
      n.style.setProperty('--hang', fs(p.size * 1.05));
      const mark = el('span', { text: p.bullet });
      if (!/^\d+\.$/.test(p.bullet)) mark.style.color = p.level ? 'inherit' : 'currentColor';
      n.append(mark, el('span', { text: p.text }));
    } else n.textContent = p.text;
    return n;
  }
  function drawPrims(slide, prims, figs) {
    let svg = null;
    const lines = () => {
      if (!svg) {
        svg = document.createElementNS(SVGNS, 'svg');
        svg.setAttribute('class', 'sp-line');
        svg.setAttribute('viewBox', '0 0 960 540');
        svg.setAttribute('preserveAspectRatio', 'none');
      }
      return svg;
    };
    for (const p of prims || []) {
      if (p.type === 'rect' || p.type === 'oval') {
        const n = box(el('div', { class: 'sp' }), p);
        // a gradient as PowerPoint draws it: its angle is measured clockwise from left-to-right (CSS: from bottom-to-top)
        n.style.background = p.grad ? `linear-gradient(${90 + (+p.grad.angle || 0)}deg, ${p.fill}, ${p.grad.to})` : (p.fill || 'transparent');
        if (p.line) n.style.border = `${Math.max(0.5, (p.lw || 0.75)) * PT}cqw solid ${p.line}`;
        if (p.alpha != null) n.style.opacity = String(p.alpha);  // as the file's <a:alpha>
        if (p.type === 'oval') n.style.borderRadius = '50%';
        else if (p.radius) n.style.borderRadius = `${Math.min(p.w, p.h * 9 / 16) * p.radius * 100}cqw`;
        slide.append(n);
      } else if (p.type === 'line') {
        // each line in its own layer keeps the drawing order (a line under the text drawn after it)
        const s = document.createElementNS(SVGNS, 'svg');
        s.setAttribute('class', 'sp-line'); s.setAttribute('viewBox', '0 0 960 540'); s.setAttribute('preserveAspectRatio', 'none');
        const l = document.createElementNS(SVGNS, 'line');
        l.setAttribute('x1', p.x1 * 960); l.setAttribute('y1', p.y1 * 540); l.setAttribute('x2', p.x2 * 960); l.setAttribute('y2', p.y2 * 540);
        l.setAttribute('stroke', p.color); l.setAttribute('stroke-width', p.lw || 1);
        if (p.dash) l.setAttribute('stroke-dasharray', '6 4');
        s.append(l);
        slide.append(s);
      } else if (p.type === 'text') {
        const n = box(el('div', { class: 'sp sp-t' + (p.valign === 'm' ? ' m' : p.valign === 'b' ? ' b' : '') }), p);
        for (const q of p.paras || []) n.append(para(q));
        slide.append(n);
      } else if (p.type === 'pic') {
        const n = box(el('div', { class: 'sp sp-pic' }), p);
        const url = figureUrl((figs || [])[p.figure - 1]);
        if (url) n.append(el('img', { src: url, alt: `Figure ${p.figure}` }));
        slide.append(n);
      } else if (p.type === 'table') {
        const t = box(el('table', { class: 'sp-tab' }), p);
        t.style.fontFamily = p.css || 'system-ui, sans-serif';
        t.style.fontSize = fs(p.size);
        const rows = [p.columns || [], ...(p.rows || [])];
        rows.forEach((r, i) => {
          const tr = el('tr');
          for (const c of r) {
            const td = el(i ? 'td' : 'th', { text: c });
            td.style.background = i === 0 ? p.head_fill : (i % 2 === 0 ? p.stripe : '#FFFFFF');
            td.style.color = i === 0 ? p.head_color : p.ink;
            td.style.fontWeight = i === 0 ? '700' : '400';
            td.style.borderBottom = `${0.75 * PT}cqw solid ${p.rule}`;
            tr.append(td);
          }
          t.append(tr);
        });
        slide.append(t);
      }
    }
    void lines;
    return slide;
  }

  // ---------------------------------------------------------------- an uploaded template's own kinds of slide
  const pct = (b) => ({ left: `${b.x * 100}%`, top: `${b.y * 100}%`, width: `${b.w * 100}%`, height: `${b.h * 100}%` });
  const place = (node, b) => { Object.assign(node.style, pct(b)); return node; };
  function fontStack(name, fallback) { return name ? `"${String(name).replace(/["\\]/g, '')}", ${fallback}` : fallback; }

  function drawTemplateSlide(s, th, figs, prims) {
    const drawn = !!prims;
    if (drawn) s = { ...s, layout: 'bullets', bullets: [] };  // the template's title layout; the app draws the rest
    if (s.layout === 'agenda' || s.layout === 'references') s = { ...s, layout: 'bullets' };
    // a figure slide with no figure in this answer is saved as a plain slide (app/slides.py export): shown the same
    if (s.layout === 'figure' && (!s.figure || !(figs || [])[s.figure - 1])) {
      s = { ...s, layout: 'bullets', bullets: [...(s.bullets || []), ...(s.caption ? [s.caption] : [])] };
    }
    const k = (th.kinds && th.kinds[s.layout]) || (th.kinds && th.kinds.bullets) || {};
    const colors = th.colors || {};
    const bg = (k.background && (k.background.color || k.background.image)) ? k.background : (th.background || {});
    const dark = !!k.dark;
    const ts = th.title_style || {}, bs = th.body_style || {};
    const ink = dark ? (colors.lt1 || '#ffffff') : (bs.color || colors.dk1 || '#111111');
    const titleInk = dark ? (colors.lt1 || '#ffffff') : (ts.color || colors.dk1 || '#111111');
    const slide = el('div', { class: 'sl-slide', role: 'img', 'aria-label': s.title || s.layout });
    slide.style.aspectRatio = String(th.aspect || 16 / 9);
    slide.style.color = ink;
    slide.style.fontFamily = fontStack(bs.font || (th.fonts && th.fonts.minor), 'system-ui, sans-serif');
    const layer = el('div', { class: 'sl-bg' });
    layer.style.backgroundColor = bg.color || colors.lt1 || '#ffffff';
    if (bg.image) layer.style.backgroundImage = `url("${bg.image}")`;
    slide.append(layer);
    for (const p of [...(th.pictures || []), ...(k.pictures || [])]) {
      if (/^data:image\/(png|jpeg);base64,/.test(p.src)) slide.append(place(el('img', { class: 'sl-pic', src: p.src, alt: '' }), p));
    }
    const defT = { x: 0.07, y: 0.06, w: 0.86, h: 0.16 };
    const content = { x: 0.07, y: ((k.title || defT).y + (k.title || defT).h) + 0.03, w: 0.86, h: 0 };
    content.h = Math.max(0.2, 0.9 - content.y);
    const tBox = k.title || defT;
    const title = (text, center) => {
      if (!text) return;
      const t = place(el('div', { class: 'sl-t' + (center ? ' center' : ''), text }), tBox);
      t.style.color = titleInk;
      t.style.fontWeight = ts.bold ? '700' : '400';
      t.style.fontFamily = fontStack(ts.font || (th.fonts && th.fonts.major), 'system-ui, sans-serif');
      slide.append(t);
    };
    const list = (items, bx, head) => {
      const b = place(el('div', { class: 'sl-b' }), bx);
      if (head) b.append(el('div', { class: 'sl-colh', text: head }));
      const ul = el('ul');
      let last = null;
      for (const it of items || []) {
        if (Array.isArray(it)) {
          const sub = el('ul');
          for (const x of it) sub.append(el('li', { text: x }));
          (last || ul).append(sub);
        } else { last = el('li', { text: it }); ul.append(last); }
      }
      b.append(ul);
      slide.append(b);
    };
    const bodyBox = (i) => (k.body && k.body[i]) || null;
    if (s.layout === 'title' || s.layout === 'closing' || s.layout === 'section') {
      title(s.title, s.layout !== 'section' || !!k.center);
      if (s.subtitle) {
        const sb = k.subtitle || { x: 0.1, y: Math.min(0.85, tBox.y + tBox.h + 0.02), w: 0.8, h: 0.12 };
        slide.append(place(el('div', { class: 'sl-b sl-sub', text: s.subtitle }), sb));
      }
    } else if (s.layout === 'two-column') {
      title(s.title);
      const half = { ...content, w: content.w / 2 - 0.015 };
      list(s.left, bodyBox(0) || half, s.left_title);
      list(s.right, bodyBox(1) || { ...half, x: content.x + content.w / 2 + 0.015 }, s.right_title);
    } else if (s.layout === 'figure') {
      title(s.title);
      let area = k.picture || content;
      if (s.bullets && s.bullets.length) {
        const side = { ...content, x: content.x + content.w * 0.64, w: content.w * 0.36 };
        list(s.bullets, side);
        area = k.picture || { ...content, w: content.w * 0.6 };
      }
      const capH = s.caption ? 0.06 : 0;
      const fb = place(el('div', { class: 'sl-b sl-fig' }), { ...area, h: area.h - capH });
      const url = s.figure ? figureUrl(figs[s.figure - 1]) : '';
      if (url) fb.append(el('img', { src: url, alt: `Figure ${s.figure}` }));
      else fb.append(document.createTextNode(s.figure ? `Figure ${s.figure} (not in this answer)` : 'A picture goes here'));
      if (url) fb.style.border = '0';
      slide.append(fb);
      if (s.caption) slide.append(place(el('div', { class: 'sl-cap', text: s.caption }), { ...area, y: area.y + area.h - capH, h: capH }));
    } else if (s.layout === 'quote') {
      title(s.title);
      const q = place(el('div', { class: 'sl-b sl-quote' }), s.title ? content : { x: 0.1, y: 0.18, w: 0.8, h: 0.64 });
      q.append(el('div', { text: `\u201c${s.quote || ''}\u201d` }));
      if (s.by) q.append(el('div', { class: 'by', text: s.by }));
      slide.append(q);
    } else {
      title(s.title);
      if (!drawn) list(s.bullets, bodyBox(0) || content);
    }
    if (drawn) drawPrims(slide, prims, figs);
    if (s.cite && s.cite.length) slide.append(el('div', { class: 'sl-cite', text: s.cite.join('; ') }));
    return slide;
  }

  /** One planned slide as the page shows it: the theme's primitives, or an uploaded template's look. */
  function drawSlide(s, view, i, figs) {
    if (view.theme && view.theme.mode === 'theme') {
      const slide = el('div', { class: 'sl-slide', role: 'img', 'aria-label': s.title || s.layout });
      slide.style.aspectRatio = String(16 / 9);
      return drawPrims(slide, (view.prims || [])[i] || [], figs);
    }
    return drawTemplateSlide(s, view.theme || {}, figs, (view.prims || [])[i] || null);
  }

  // ---------------------------------------------------------------- the block: strip, editor, export, revise
  let templatesP = null;
  const templates = (fresh) => { if (fresh || !templatesP) templatesP = api('GET', '/api/slides/templates').catch(() => ({ templates: [], default: '', themes: [] })); return templatesP; };

  async function draw(src) {
    injectCSS();
    let d;
    try { d = await api('POST', '/api/slides/preview', { src }); }
    catch (e) { throw new Error(e.message.replace(/^These slides can.t be read: /, '')); }  // shown, and sent to the AI to fix
    return build(d, src);
  }

  // the slide being edited, by the block's text: an edit is saved into the answer, and when the chat draws that
  // answer again the new box opens the same slide
  const selMemo = new Map();
  const remember = (text, i) => {
    const k = String(text || '').trim();
    selMemo.delete(k);
    if (i >= 0) selMemo.set(k, i);
    while (selMemo.size > 40) selMemo.delete(selMemo.keys().next().value);
  };
  function build(first, src) {
    const outline = first.outline;
    let view = { theme: first.theme, planned: first.planned || [], prims: first.prims || [] };
    let cur = src;              // the block's text as the answer has it (what an edit replaces)
    const was = selMemo.get(String(src || '').trim());
    let sel = Number.isInteger(was) && was < outline.slides.length ? was : -1;
    const bx = el('div', { class: 'sl-box' });
    const msg = el('div', { class: 'sl-msg' });
    const strip = el('div', { class: 'sl-strip', role: 'list', 'aria-label': 'Slides' });
    const big = el('div', { class: 'sl-big' });
    const editor = el('div');
    const count = el('span', { class: 'sl-n' });
    const tpl = el('select', { 'aria-label': 'Theme or template', title: 'The look of these slides: a built-in theme or your own PowerPoint template' });
    const file = el('input', { type: 'file', accept: '.pptx,application/vnd.openxmlformats-officedocument.presentationml.presentation', hidden: true });
    const dl = el('button', { class: 'sl-btn sl-main', type: 'button', text: 'Download .pptx', title: 'A PowerPoint file (opens in PowerPoint, Keynote and Google Slides)' });
    const revBtn = el('button', { class: 'sl-btn', type: 'button', text: 'Revise with AI', 'aria-expanded': 'false' });
    const rev = el('div', { class: 'sl-rev', hidden: true });
    const revIn = el('input', { type: 'text', placeholder: 'How should they change? e.g. “shorter, and add a slide on methods”', 'aria-label': 'How to revise the slides' });
    const revGo = el('button', { class: 'sl-btn sl-main', type: 'button', text: 'Revise' });
    rev.append(revIn, revGo);
    const say = (t, err) => { msg.textContent = t || ''; msg.classList.toggle('err', !!err); };

    // keep an edit: the answer gets the new outline (static/app.js rb:block-repaired), and Show code shows it
    let saveT = 0;
    function persist(now) {
      clearTimeout(saveT);
      const go = () => {
        const next = JSON.stringify(outline, null, 2);
        if (next === cur) return;
        B().repaired('slides', cur, next);
        cur = next;
        remember(cur, sel);
        const vis = bx.closest('.md-visual');
        const code = vis && vis.querySelector('.md-visual-code code');
        if (code) code.textContent = next;
      };
      if (now) go(); else saveT = setTimeout(go, 450);
    }

    function figs() { return answerFigures(bx); }
    // how many slides the question asked for ("a 10-slide defense outline", "make 7 slides"): a shorter outline gets
    // its structure filled in by the app (app/slides_design.py _fill_to), and a small model is asked once for the rest
    function askedFromQuestion() {
      if ((outline.asked && (outline.kind || outline.template)) || !bx.isConnected) return;
      const msg = bx.closest('.msg');
      let q = msg && msg.previousElementSibling;
      while (q && !q.classList.contains('user')) q = q.previousElementSibling;
      // what the deck is for, when the outline doesn't say ("a journal club", "a conference talk"): it picks the look
      // (the server writes it into new answers; this covers earlier ones)
      const kind = !outline.kind && !outline.template && q && /journal club|reading group|conference(?: talk)?|symposium|seminar|colloquium|invited talk|keynote|workshop|thesis|dissertation|committee|defen[cs]e|qualif\w*|group meeting|lab meeting|weekly update|progress update|\btalk\b/i.exec(q.textContent || '');
      if (kind) outline.kind = kind[0].toLowerCase();
      if (outline.asked) return;
      const words = { five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12, fifteen: 15, twenty: 20 };
      const m = q && /\b(\d{1,2}|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)[\s-]*(?:slides?|slide deck|-slide)\b/i.exec(q.textContent || '');
      const n = m ? (words[m[1].toLowerCase()] || parseInt(m[1], 10)) : 0;
      if (n >= 3 && n <= 60) outline.asked = n;
    }
    // once the box is on the page: the asked length, and a redraw when it changes what the app adds
    (function whenAttached(tries) {
      if (!bx.isConnected) { if (tries < 40) setTimeout(() => whenAttached(tries + 1), 50); return; }
      const had = outline.asked, hadKind = outline.kind;
      askedFromQuestion();
      if ((outline.asked && outline.asked !== had) || outline.kind !== hadKind) refresh(0);
    })(0);
    let expanded = !!outline.expanded;
    async function expandOnce(d) {
      if (expanded || !d || !d.lite || !outline.asked || (d.planned || []).length >= outline.asked) return;
      expanded = true; outline.expanded = true;
      const have = (d.planned || []).length;
      say(`Asking your AI for ${outline.asked - have} more slide${outline.asked - have === 1 ? '' : 's'}…`);
      try {
        const r = await api('POST', '/api/slides/revise', { outline, instruction: `The deck has ${have} slides but ${outline.asked} were asked for. Add ${outline.asked - have} slides with real content from the topic (methods, results, discussion, limitations, next steps), each with a clear title and 2 to 4 short points. Keep every existing slide.` });
        if (r && r.outline && (r.outline.slides || []).length > (outline.slides || []).length) {
          outline.slides = r.outline.slides; persist(true); await refresh(0); say('');
        } else say('');
      } catch (e) { say(''); }
    }
    // the deck as planned by the server for the outline as it is now (after an edit: asked again, shortly)
    let seq = 0, refT = 0;
    async function refresh(delay) {
      clearTimeout(refT);
      const run = async () => {
        const mine = ++seq;
        try {
          // each figure's proportions as drawn: a tall one gets a full-height column (the file measures its PNG the same way)
          askedFromQuestion();  // attached by now: the question above the answer can be read
          const aspects = figs().map((v) => {
            const wide = wideDiagram(v, () => refresh(0));  // a tall diagram: laid out for the slide, then asked again
            if (wide) return wide.aspect;
            const g = v.querySelector('.md-visual-fig svg, .md-visual-fig img'); const r = g && g.getBoundingClientRect();
            return r && r.height > 0 ? +(r.width / r.height).toFixed(3) : null; });
          const d = await api('POST', '/api/slides/preview', { outline, template: outline.template || '', figures: figs().length, aspects });
          if (mine !== seq) return;
          const was = view && view.theme ? `${view.theme.name}|${view.theme.why}` : '';
          view = { theme: d.theme, planned: d.planned || [], prims: d.prims || [] };
          expandOnce(d);
          paintStrip(); paintBig();
          if (d.theme && `${d.theme.name}|${d.theme.why}` !== was && !outline.template) fillTemplates(false);  // the menu names it
        } catch (e) { if (mine === seq) say(e.message, true); }
      };
      if (delay) refT = setTimeout(run, delay); else await run();
    }
    function numLabel(p, j) {
      const n = el('span', { class: 'sl-num', text: String(j + 1) });
      if (p.src == null && AUTO[p.layout]) n.append(el('i', { text: ` · added: ${AUTO[p.layout]}` }));
      else if (p.auto && p.src != null) n.append(el('i', { text: p.auto === 'two-column' ? ' · as two columns' : p.auto === 'stat' ? ' · as a big number' : p.auto === 'process' ? ' · as a process' : p.auto === 'table' ? ' · as a table' : '' }));
      return n;
    }
    // the strip grows with the deck instead of scrolling inside itself (a thick inner scrollbar on Windows): the first
    // FEW slides, then "Show all N slides", which stays open, and opens by itself when the slide being edited is further down
    const FEW = 6;
    let allSlides = false;
    function paintStrip() {
      const f = figs();
      const n = view.planned.length, at = sel >= 0 ? view.planned.findIndex((q) => q.src === sel) : -1;
      if (at >= FEW || bigAt >= FEW) allSlides = true;
      const upto = allSlides || n <= FEW + 1 ? n : FEW;
      const more = n > upto || (allSlides && n > FEW + 1) ? el('button', { type: 'button', class: 'sl-more',
        text: n > upto ? `Show all ${n} slides` : 'Show fewer slides',
        onclick: () => { allSlides = n > upto; paintStrip(); } }) : null;
      strip.replaceChildren(...view.planned.slice(0, upto).map((p, j) => {
        const on = p.src != null && p.src === sel;
        const t = el('div', { class: 'sl-th' + (on ? ' on' : ''), role: 'listitem', tabindex: '0',
          title: p.src == null ? `Slide ${j + 1}: added by the app (it follows the deck)` : `Slide ${j + 1}: ${p.title || p.layout}. Click to edit`,
          onclick: () => pick(p, j),
          onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(p, j); } } },
        drawSlide(p, view, j, f), numLabel(p, j));
        return t;
      }), ...(more ? [more] : []));
      count.textContent = `${view.planned.length} slide${view.planned.length === 1 ? '' : 's'}`;
    }
    let bigAt = -1;  // which planned slide the large view shows
    function shown() { return bigAt >= 0 ? bigAt : (sel >= 0 ? view.planned.findIndex((q) => q.src === sel) : -1); }
    /** A click on slide j shows it large and opens the outline slide it came from (clicking it again closes it). A
     *  long list split over two slides comes from one outline slide: either half opens it. */
    function pick(p, j) {
      if (shown() === j) { bigAt = -1; select(-1); return; }
      bigAt = j;
      select(p.src == null ? -1 : p.src, true);
    }
    function paintBig() {
      const j = shown();
      if (j < 0 || !view.planned[j]) { big.replaceChildren(); return; }
      const p = view.planned[j];
      const note = p.src == null && AUTO[p.layout] ? el('div', { class: 'sl-auto', text: `Added by the app: ${AUTO[p.layout]}. It follows the deck as you edit it.` }) : null;
      big.replaceChildren(...[drawSlide(p, view, j, figs()), note].filter(Boolean));
    }
    function changed(structural) {
      persist(structural);
      refresh(structural ? 0 : 280);
    }

    function field(label, node) { return [el('label', { text: label, for: node.id }), node]; }
    let uid = 0;
    const id = () => `sl-f-${Date.now().toString(36)}-${uid++}`;
    function input(value, on, attrs = {}) {
      const n = el('input', { type: 'text', id: id(), ...attrs });
      n.value = value || '';
      n.addEventListener('input', () => { on(n.value); changed(false); });
      return n;
    }
    function area(value, on, attrs = {}) {
      const n = el('textarea', { id: id(), ...attrs });
      n.value = value || '';
      n.addEventListener('input', () => { on(n.value); changed(false); });
      return n;
    }
    function paintEditor() {
      if (sel < 0 || !outline.slides[sel]) { editor.replaceChildren(); return; }
      const s = outline.slides[sel];
      const kind = el('select', { id: id() });
      for (const [v, l] of KINDS) { const o = el('option', { value: v, text: l }); if (v === s.layout) o.selected = true; kind.append(o); }
      kind.addEventListener('change', () => {
        const pts = [...(s.bullets || []), ...(s.left || []), ...(s.right || [])];
        s.layout = kind.value;
        if (['title', 'section', 'closing'].includes(s.layout) && s.subtitle == null) s.subtitle = '';
        if (['bullets', 'agenda', 'references'].includes(s.layout) && !s.bullets) s.bullets = pts;
        if (s.layout === 'two-column' && !s.left && !s.right) { const b = s.bullets || []; const h = Math.ceil(b.length / 2); s.left = b.slice(0, h); s.right = b.slice(h); }
        if ((s.layout === 'figure' || s.layout === 'image') && !s.figure) s.figure = 1;
        if (s.layout === 'stat' && !s.stat) { s.stat = ''; s.label = s.label || ''; }
        if (s.layout === 'table' && !s.rows) { s.columns = ['', '']; s.rows = (s.bullets || []).filter((x) => typeof x === 'string').map((x) => [x, '']); }
        if (s.layout === 'process' && !s.steps) s.steps = (s.bullets || []).filter((x) => typeof x === 'string').map((x) => ({ title: x, text: '' }));
        changed(true); paintEditor();
      });
      const rows = [...field('Layout', kind), ...field('Title', input(s.title, (v) => { s.title = v; }))];
      if (['title', 'section', 'closing'].includes(s.layout)) rows.push(...field('Subtitle', input(s.subtitle, (v) => { s.subtitle = v; })));
      if (['bullets', 'figure', 'stat', 'agenda', 'references'].includes(s.layout)) {
        rows.push(...field(s.layout === 'figure' ? 'Points beside it' : s.layout === 'stat' ? 'Context' : s.layout === 'references' ? 'References' : s.layout === 'agenda' ? 'Items' : 'Bullets',
          area(itemsToText(s.bullets), (v) => { s.bullets = textToItems(v); }, { title: 'One per line. Indent a line with two spaces for a sub-point.' })));
      }
      if (s.layout === 'stat') {
        rows.push(...field('Number', input(s.stat, (v) => { s.stat = v; }, { placeholder: 'e.g. 4×, 27 %, 3 ms' })),
          ...field('What it means', input(s.label, (v) => { s.label = v; })));
      }
      if (s.layout === 'table') {
        rows.push(...field('Rows', area(rowsToText(s.columns, s.rows), (v) => { const r = textToRows(v); s.columns = r.columns; s.rows = r.rows; },
          { title: 'The first line is the header. Separate cells with |.' })), ...field('Caption', input(s.caption, (v) => { s.caption = v; })));
      }
      if (s.layout === 'process') {
        rows.push(...field('Steps', area(stepsToText(s.steps), (v) => { s.steps = textToSteps(v); }, { title: 'One step per line: “Name: a few words”.' })));
      }
      if (s.layout === 'two-column') {
        rows.push(...field('Left heading', input(s.left_title, (v) => { s.left_title = v; })),
          ...field('Left', area(itemsToText(s.left), (v) => { s.left = textToItems(v); })),
          ...field('Right heading', input(s.right_title, (v) => { s.right_title = v; })),
          ...field('Right', area(itemsToText(s.right), (v) => { s.right = textToItems(v); })));
      }
      if (s.layout === 'figure' || s.layout === 'image') {
        const n = figs().length;
        rows.push(...field('Figure', input(s.figure ? String(s.figure) : '', (v) => { const x = parseInt(v, 10); s.figure = x > 0 ? x : 0; },
          { inputmode: 'numeric', title: n ? `1 to ${n}: the charts and diagrams earlier in this answer, in order` : 'There are no charts or diagrams in this answer' })),
        ...field('Caption', input(s.caption, (v) => { s.caption = v; })));
      }
      if (s.layout === 'quote') rows.push(...field('Quote', area(s.quote, (v) => { s.quote = v; })), ...field('By', input(s.by, (v) => { s.by = v; })));
      rows.push(...field('Speaker notes', area(s.notes, (v) => { s.notes = v; }, { placeholder: 'What to say (goes in the notes, not on the slide)' })),
        ...field('Source', input((s.cite || []).join('; '), (v) => { s.cite = v.split(';').map((x) => x.trim()).filter(Boolean); },
          { placeholder: '[[note-id]] p. 3 (shown small at the bottom)' })));
      const move = (d) => {
        const j = sel + d;
        if (j < 0 || j >= outline.slides.length) return;
        const [x] = outline.slides.splice(sel, 1); outline.slides.splice(j, 0, x); sel = j;
        changed(true); paintEditor();
      };
      const acts = el('div', { class: 'sl-acts' },
        el('button', { class: 'sl-btn', type: 'button', text: 'Move left', disabled: sel === 0, onclick: () => move(-1) }),
        el('button', { class: 'sl-btn', type: 'button', text: 'Move right', disabled: sel === outline.slides.length - 1, onclick: () => move(1) }),
        el('button', { class: 'sl-btn', type: 'button', text: 'Add slide after', onclick: () => {
          outline.slides.splice(sel + 1, 0, { layout: 'bullets', title: 'New slide', bullets: ['A point'], notes: '', cite: [] });
          sel += 1; changed(true); paintEditor();
        } }),
        el('button', { class: 'sl-btn', type: 'button', text: 'Duplicate', onclick: () => {
          outline.slides.splice(sel + 1, 0, JSON.parse(JSON.stringify(s))); sel += 1; changed(true); paintEditor();
        } }),
        el('button', { class: 'sl-btn', type: 'button', text: 'Delete slide', disabled: outline.slides.length <= 1, onclick: () => {
          outline.slides.splice(sel, 1); sel = Math.min(sel, outline.slides.length - 1); changed(true); paintEditor();
        } }),
        el('button', { class: 'sl-btn', type: 'button', text: 'Done', onclick: () => select(-1) }));
      editor.replaceChildren(el('div', { class: 'sl-ed' }, rows), acts);
    }
    function select(i, keepBig) {
      sel = i;
      if (!keepBig) bigAt = -1;
      remember(cur, sel);
      for (const [j, t] of [...strip.children].entries()) {
        const p = view.planned[j];
        t.classList.toggle('on', !!p && p.src != null && p.src === sel);
      }
      paintBig(); paintEditor();
    }

    // theme or template: a built-in theme, one of your templates, or add one
    async function fillTemplates(fresh) {
      const d = await templates(fresh);
      const want = outline.template || '';
      const def = d.default ? d.templates.find((t) => t.id === d.default) : null;
      const themes = d.themes || [];
      // the first entry is what these slides use when you haven't picked: say which theme the app chose, and why
      const th = view && view.theme;
      const autoName = th && th.auto && th.name ? `${th.name}${th.why ? `, chosen for ${th.why}` : ' (default)'}` : '';
      const opts = [el('option', { value: '', text: def ? `${def.name} (default)` : autoName || `${(themes[0] || { name: 'Lab' }).name} theme (default)` })];
      for (const t of d.templates.filter((x) => x.id !== d.default)) opts.push(el('option', { value: t.id, text: t.name }));
      // every theme once: the one the first entry already stands for (the theme the app chose, or Lab as the plain
      // default) isn't repeated, and every other one can be picked (the menu used to skip the first theme, Lab, even
      // when the app had chosen another one, so Lab couldn't be picked and the chosen one showed twice)
      const shown = def ? null : autoName ? (themes.find((t) => t.name === th.name) || null) : themes[0];
      for (const t of themes) if (t !== shown) opts.push(el('option', { value: t.id, text: `Built-in: ${t.name}`, title: t.about }));
      opts.push(el('option', { value: '__upload', text: 'Add a PowerPoint template…' }));
      tpl.replaceChildren(...opts);
      const known = [...tpl.options].some((o) => o.value === want);
      tpl.value = known ? want : '';
    }
    async function useTemplate(tid) {
      if (tid) outline.template = tid; else delete outline.template;
      say('');
      await refresh(0);
      persist(true);
    }
    tpl.addEventListener('change', () => {
      if (tpl.value === '__upload') { tpl.value = outline.template || ''; file.click(); return; }
      useTemplate(tpl.value);
    });
    file.addEventListener('change', async () => {
      const f = file.files && file.files[0];
      file.value = '';
      if (!f) return;
      say('Adding the template…');
      try {
        const fd = new FormData(); fd.append('file', f, f.name);
        const t = await api('POST', '/api/slides/templates', fd);
        await fillTemplates(true);
        const d2 = await templates();
        const tid = t.id === d2.default ? '' : t.id;  // the default is the first entry, not listed again
        tpl.value = tid;
        await useTemplate(tid);
        toast(`Added the template “${t.name}”. New slides use your default template (change it in this list).`, 'ok');
      } catch (e) { say(e.message, true); }
    });

    dl.addEventListener('click', async () => {
      dl.disabled = true; say('Making the PowerPoint file…');
      try {
        const f = figs(), figures = {};
        const missing = [];
        for (const s of view.planned) {
          if (!['figure', 'image'].includes(s.layout) || !s.figure || figures[s.figure] || !f[s.figure - 1]) continue;
          const png = await figurePng(f[s.figure - 1]);
          if (png) figures[s.figure] = png; else missing.push(s.figure);
        }
        const r = await api('POST', '/api/slides/export', { outline, template: outline.template || '', figures });
        const a = el('a', { href: r.url, download: r.name, rel: 'noopener' });
        a.style.display = 'none'; document.body.append(a); a.click(); a.remove();
        say(missing.length ? `Downloaded. Figure ${missing.join(', ')} couldn’t be turned into a picture: add it in PowerPoint.` : `Downloaded ${r.name}.`, !!missing.length);
      } catch (e) { say(`Couldn’t make the file: ${e.message}`, true); }
      finally { dl.disabled = false; }
    });

    revBtn.addEventListener('click', () => {
      rev.hidden = !rev.hidden; revBtn.setAttribute('aria-expanded', String(!rev.hidden));
      if (!rev.hidden) revIn.focus();
    });
    async function revise() {
      const how = revIn.value.trim();
      if (!how) { revIn.focus(); return; }
      revGo.disabled = true; say('Revising with your AI…');
      try {
        const r = await api('POST', '/api/slides/revise', { outline, instruction: how });
        outline.slides = r.outline.slides; outline.title = r.outline.title;
        sel = -1; bigAt = -1; paintEditor(); persist(true); await refresh(0);
        revIn.value = ''; rev.hidden = true; revBtn.setAttribute('aria-expanded', 'false');
        say((r.warnings && r.warnings.length) ? `Revised. ${r.warnings[0]}` : 'Revised.');
      } catch (e) { say(e.message, true); }
      finally { revGo.disabled = false; }
    }
    revGo.addEventListener('click', revise);
    revIn.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); revise(); } if (e.key === 'Escape') { e.stopPropagation(); rev.hidden = true; } });

    bx.append(el('div', { class: 'sl-bar' }, count, tpl, file, el('span', { class: 'sl-sp' }), revBtn, dl), rev, strip, big, editor, msg);
    paintStrip();
    if (sel >= 0) { paintBig(); paintEditor(); }
    fillTemplates(false);
    if ((first.warnings || []).length) say(first.warnings.slice(0, 2).join('. ') + '.');
    // figures earlier in the answer finish drawing after this: plan again once they have (a figure slide shows it)
    if (outline.slides.some((s) => (s.layout === 'figure' || s.layout === 'image') && s.figure)) {
      let n = 0, seen = '';
      const sig = () => figs().map((v) => (figureUrl(v) ? 1 : 0)).join('');
      seen = sig();
      if (figs().length) refresh(0);
      const t = setInterval(() => {
        if (!bx.isConnected || ++n > 20) { clearInterval(t); return; }
        const now = sig();
        if (now !== seen) { seen = now; refresh(0); }
      }, 600);
    }
    return bx;
  }

  B().register('slides', { label: 'set of slides', draw });
  window.RBSlides = { drawSlide, drawPrims, textToItems, itemsToText };
})();
