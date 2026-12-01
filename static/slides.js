/* research_brain: slides from your own PowerPoint template (```slides blocks; app/slides.py makes the file).
 *
 * The AI (any agent) writes a short JSON outline; this draws it as a strip of slides in the template's look
 * (its colours, fonts, background, logos and where each kind of slide puts its title and text, read on the
 * server), lets you edit it here (click a slide: title, bullets, notes, layout; move, add, delete), asks the AI
 * to revise it ("Revise with AI"), and downloads a .pptx made from the template's own layouts (figures drawn
 * earlier in the answer go in as pictures). Edits are kept in the answer (rb:block-repaired, static/app.js).
 *
 * The preview is an approximation: positions and colours come from the template, but fonts the computer
 * doesn't have are replaced, text is not shrunk to fit as PowerPoint does, and only the master's and layouts'
 * pictures and backgrounds are shown (not shapes or effects). The downloaded file is the real thing.
 */
(() => {
  'use strict';
  const B = () => window.RBBlocks || null;
  if (!B()) return;

  const KINDS = [['title', 'Title'], ['section', 'Section'], ['bullets', 'Bullets'], ['two-column', 'Two columns'],
    ['figure', 'Figure'], ['quote', 'Quote'], ['closing', 'Closing']];
  const PPTX = 'application/vnd.openxmlformats-officedocument.presentationml.presentation';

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
.sl-strip{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px 8px;padding:2px 2px 8px;max-height:260px;overflow-y:auto;overscroll-behavior:contain}
.sl-th{min-width:0;cursor:pointer;position:relative;border-radius:4px;outline-offset:2px}
.sl-th.on{outline:2px solid var(--machine,#4A6487)}
.sl-th .sl-num{display:block;margin-top:3px;font:11px var(--sans,system-ui,sans-serif);color:var(--ink-2,#61676C);font-variant-numeric:tabular-nums}
.sl-slide{position:relative;width:100%;overflow:hidden;container-type:inline-size;border:1px solid var(--rule,#D5D7D1);border-radius:3px;background:#fff;box-sizing:border-box}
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
.sl-big{margin:4px 0 8px;max-width:640px}
.sl-ed{display:grid;grid-template-columns:110px 1fr;gap:6px 10px;align-items:start;max-width:640px;margin:0 0 6px}
.sl-ed label{color:var(--ink-2,#61676C);padding-top:5px}
.sl-ed textarea{min-height:64px;resize:vertical;width:100%}
.sl-ed input{width:100%}
.sl-acts{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 4px}
.sl-rev{display:flex;gap:6px;margin:6px 0;max-width:640px}
.sl-rev input{flex:1}
.sl-msg{color:var(--ink-2,#61676C);font-size:12px;margin:4px 0}
.sl-msg.err{color:var(--red,#BD3A2C)}
@media (max-width:520px){.sl-ed{grid-template-columns:1fr}.sl-ed label{padding-top:0}.sl-strip{grid-template-columns:repeat(auto-fill,minmax(120px,1fr))}}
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
    if (!c.getAttribute('xmlns')) c.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
    if (!c.getAttribute('width') && r.width) c.setAttribute('width', String(Math.round(r.width)));
    if (!c.getAttribute('height') && r.height) c.setAttribute('height', String(Math.round(r.height)));
    return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(c));
  }
  /** A figure's picture as a URL the preview can show (SVG as it is). */
  function figureUrl(v) {
    if (!v) return '';
    const img = v.querySelector('.md-visual-fig img');
    if (img && img.src) return img.src;
    const svg = v.querySelector('.md-visual-fig svg');
    return svg ? svgDataUrl(svg) : '';
  }
  /** The same as PNG (what goes into the .pptx): drawn at twice its size, on white. '' when it can't be
   *  (a figure whose labels are HTML can't be turned into a picture in some browsers). */
  function figurePng(v) {
    const url = figureUrl(v);
    if (!url) return Promise.resolve('');
    return new Promise((resolve) => {
      const im = new Image();
      im.onload = () => {
        try {
          const w = im.naturalWidth || 800, h = im.naturalHeight || 600;
          const k = Math.min(2, 2400 / Math.max(w, h));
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

  // ---------------------------------------------------------------- one slide, in the template's look
  const pct = (b) => ({ left: `${b.x * 100}%`, top: `${b.y * 100}%`, width: `${b.w * 100}%`, height: `${b.h * 100}%` });
  const place = (node, b) => { Object.assign(node.style, pct(b)); return node; };
  function fontStack(name, fallback) { return name ? `"${String(name).replace(/["\\]/g, '')}", ${fallback}` : fallback; }

  function drawSlide(s, th, figs) {
    // a figure slide with no figure in this answer is saved as a plain slide (app/slides.py export): shown the same
    if (s.layout === 'figure' && (!s.figure || !(figs || [])[s.figure - 1])) {
      s = { ...s, layout: 'bullets', bullets: [...(s.bullets || []), ...(s.caption ? [s.caption] : [])] };
    }
    const k = (th.kinds && th.kinds[s.layout]) || (th.kinds && th.kinds.bullets) || {};
    const colors = th.colors || {};
    const bg = (k.background && (k.background.color || k.background.image)) ? k.background : (th.background || {});
    const dark = !!k.dark;
    // the master's own text styles (app/slides.py _text_style): the colour, weight and font the file will show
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
    const list = (items, box, head) => {
      const b = place(el('div', { class: 'sl-b' }), box);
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
      list(s.bullets, bodyBox(0) || content);
    }
    if (s.cite && s.cite.length) slide.append(el('div', { class: 'sl-cite', text: s.cite.join('; ') }));
    return slide;
  }

  // ---------------------------------------------------------------- the block: strip, editor, export, revise
  const themes = new Map();  // template id -> theme (from /api/slides/preview)
  let templatesP = null;
  const templates = (fresh) => { if (fresh || !templatesP) templatesP = api('GET', '/api/slides/templates').catch(() => ({ templates: [], default: '' })); return templatesP; };

  async function draw(src) {
    injectCSS();
    let d;
    try { d = await api('POST', '/api/slides/preview', { src }); }
    catch (e) { throw new Error(e.message.replace(/^These slides can.t be read: /, '')); }  // shown, and sent to the AI to fix
    themes.set(d.theme.template || '', d.theme);
    return build(d.outline, d.theme, d.warnings || [], src);
  }

  // the slide being edited, by the block's text: an edit is saved into the answer, and when the chat draws that
  // answer again the new box opens the same slide (the editor used to close in the middle of editing)
  const selMemo = new Map();
  const remember = (text, i) => {
    const k = String(text || '').trim();
    selMemo.delete(k);
    if (i >= 0) selMemo.set(k, i);
    while (selMemo.size > 40) selMemo.delete(selMemo.keys().next().value);
  };
  function build(outline, theme, warnings, src) {
    let cur = src;              // the block's text as the answer has it (what an edit replaces)
    let th = theme;
    const was = selMemo.get(String(src || '').trim());
    let sel = Number.isInteger(was) && was < outline.slides.length ? was : -1;
    const box = el('div', { class: 'sl-box' });
    const msg = el('div', { class: 'sl-msg' });
    const strip = el('div', { class: 'sl-strip', role: 'list', 'aria-label': 'Slides' });
    const big = el('div', { class: 'sl-big' });
    const editor = el('div');
    const count = el('span', { class: 'sl-n' });
    const tpl = el('select', { 'aria-label': 'Template', title: 'Which PowerPoint template these slides use' });
    const file = el('input', { type: 'file', accept: '.pptx,application/vnd.openxmlformats-officedocument.presentationml.presentation', hidden: true });
    const dl = el('button', { class: 'sl-btn sl-main', type: 'button', text: 'Download .pptx', title: 'A PowerPoint file made from your template (opens in PowerPoint, Keynote and Google Slides)' });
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
        const vis = box.closest('.md-visual');
        const code = vis && vis.querySelector('.md-visual-code code');
        if (code) code.textContent = next;
      };
      if (now) go(); else saveT = setTimeout(go, 450);
    }

    function figs() { return answerFigures(box); }
    function paintStrip() {
      const f = figs();
      strip.replaceChildren(...outline.slides.map((s, i) => {
        const t = el('div', { class: 'sl-th' + (i === sel ? ' on' : ''), role: 'listitem', tabindex: '0',
          title: `Slide ${i + 1}: ${s.title || s.layout}. Click to edit`,
          onclick: () => select(i === sel ? -1 : i),
          onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); select(i === sel ? -1 : i); } } },
        drawSlide(s, th, f), el('span', { class: 'sl-num', text: String(i + 1) }));
        return t;
      }));
      count.textContent = `${outline.slides.length} slide${outline.slides.length === 1 ? '' : 's'}`;
    }
    function paintBig() {
      if (sel < 0 || !outline.slides[sel]) { big.replaceChildren(); return; }
      big.replaceChildren(drawSlide(outline.slides[sel], th, figs()));
    }
    function changed(structural) {
      if (structural) paintStrip(); else {
        const t = strip.children[sel];
        if (t) t.replaceChildren(drawSlide(outline.slides[sel], th, figs()), el('span', { class: 'sl-num', text: String(sel + 1) }));
      }
      paintBig();
      persist(structural);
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
        s.layout = kind.value;
        if (['title', 'section', 'closing'].includes(s.layout) && s.subtitle == null) s.subtitle = '';
        if (s.layout === 'bullets' && !s.bullets) s.bullets = [...(s.left || []), ...(s.right || [])];
        if (s.layout === 'two-column' && !s.left && !s.right) { const b = s.bullets || []; const h = Math.ceil(b.length / 2); s.left = b.slice(0, h); s.right = b.slice(h); }
        if (s.layout === 'figure' && !s.figure) s.figure = 1;
        changed(true); paintEditor();
      });
      const rows = [...field('Layout', kind), ...field('Title', input(s.title, (v) => { s.title = v; }))];
      if (['title', 'section', 'closing'].includes(s.layout)) rows.push(...field('Subtitle', input(s.subtitle, (v) => { s.subtitle = v; })));
      if (s.layout === 'bullets' || (s.layout === 'figure')) {
        rows.push(...field(s.layout === 'figure' ? 'Points beside it' : 'Bullets',
          area(itemsToText(s.bullets), (v) => { s.bullets = textToItems(v); }, { title: 'One per line. Indent a line with two spaces for a sub-point.' })));
      }
      if (s.layout === 'two-column') {
        rows.push(...field('Left heading', input(s.left_title, (v) => { s.left_title = v; })),
          ...field('Left', area(itemsToText(s.left), (v) => { s.left = textToItems(v); })),
          ...field('Right heading', input(s.right_title, (v) => { s.right_title = v; })),
          ...field('Right', area(itemsToText(s.right), (v) => { s.right = textToItems(v); })));
      }
      if (s.layout === 'figure') {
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
    function select(i) {
      sel = i;
      remember(cur, sel);
      for (const [j, t] of [...strip.children].entries()) t.classList.toggle('on', j === sel);
      paintBig(); paintEditor();
    }

    // template: pick one, upload one, make it the default
    async function fillTemplates(fresh) {
      const d = await templates(fresh);
      const want = outline.template || th.template || '';
      // one entry per template, named once: "" is the default (your template when you've set one, else the
      // built-in one), "__none__" the built-in one when it isn't the default ("Default template" and
      // "lab-template (default)" used to be listed as if they were two)
      const def = d.default ? d.templates.find((t) => t.id === d.default) : null;
      tpl.replaceChildren(
        el('option', { value: '', text: def ? `${def.name} (default)` : 'Built-in (plain)' }),
        ...d.templates.filter((t) => t.id !== d.default).map((t) => el('option', { value: t.id, text: t.name })),
        ...(def ? [el('option', { value: '__none__', text: 'Built-in (plain)' })] : []),
        el('option', { value: '__upload', text: 'Add a PowerPoint template…' }));
      tpl.value = want === '__none__' && def ? '__none__'
        : d.templates.some((t) => t.id === want) && want !== d.default ? want : '';
    }
    async function useTemplate(tid) {
      say('Loading the template…');
      try {
        let t = themes.get(tid);
        if (!t) {
          const d = await api('POST', '/api/slides/preview', { src: JSON.stringify({ ...outline, template: tid || undefined }), template: tid || '' });
          t = d.theme; themes.set(tid, t);
        }
        th = t;
        if (tid) outline.template = tid; else delete outline.template;
        paintStrip(); paintBig(); persist(true); say('');
      } catch (e) { say(`Couldn’t use that template: ${e.message}`, true); }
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
        themes.delete(t.id); themes.delete('');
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
        for (const s of outline.slides) {
          if (s.layout !== 'figure' || !s.figure || figures[s.figure]) continue;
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
        sel = -1; paintStrip(); paintBig(); paintEditor(); persist(true);
        revIn.value = ''; rev.hidden = true; revBtn.setAttribute('aria-expanded', 'false');
        say((r.warnings && r.warnings.length) ? `Revised. ${r.warnings[0]}` : 'Revised.');
      } catch (e) { say(e.message, true); }
      finally { revGo.disabled = false; }
    }
    revGo.addEventListener('click', revise);
    revIn.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); revise(); } if (e.key === 'Escape') { e.stopPropagation(); rev.hidden = true; } });

    box.append(el('div', { class: 'sl-bar' }, count, tpl, file, el('span', { class: 'sl-sp' }), revBtn, dl), rev, strip, big, editor, msg);
    paintStrip();
    if (sel >= 0) { paintBig(); paintEditor(); }
    fillTemplates(false);
    if (warnings.length) say(warnings.slice(0, 2).join('. ') + '.');
    // figures earlier in the answer finish drawing after this: show them in the slides once they have
    if (outline.slides.some((s) => s.layout === 'figure' && s.figure)) {
      // repainted only when a figure has appeared (repainting every time made the thumbnails flicker and move
      // under the mouse while the figures drew)
      let n = 0, seen = '';
      const sig = () => figs().map((v) => (figureUrl(v) ? 1 : 0)).join('');
      seen = sig();
      const t = setInterval(() => {
        if (!box.isConnected || ++n > 20) { clearInterval(t); return; }
        const now = sig();
        if (now !== seen) { seen = now; paintStrip(); paintBig(); }
      }, 600);
    }
    return box;
  }

  B().register('slides', { label: 'set of slides', draw });
  window.RBSlides = { drawSlide, textToItems, itemsToText };
})();
