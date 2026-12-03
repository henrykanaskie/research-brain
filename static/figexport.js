/* Figures saved as files (static/figexport.js): one way out for every chart, diagram, Mermaid drawing and SVG figure,
 * from every place that saves one (the figure's Save buttons, the figure editor, slides, pictures sent to an AI).
 *
 * A figure on screen leans on things a file doesn't have: the app's stylesheet and its colour variables, Mermaid's
 * own <style> with rules keyed to an id, currentColor, HTML labels in <foreignObject> (Word, PowerPoint, Inkscape,
 * Illustrator and previews draw those as nothing, so a class or state diagram came out as empty boxes), and the dark
 * theme (white words on a transparent file: invisible on a white page). standalone() turns a drawing into a file that
 * looks the same anywhere:
 *
 *   - every style that matters is written on the element itself (fill, stroke, widths, dashes, opacity, fonts,
 *     anchors), as the browser worked it out, so CSS variables and currentColor are resolved, and the drawing's own
 *     <style> is then dropped (an editor applies it differently, or not at all);
 *   - HTML labels become SVG <text>, line by line where the browser broke them, with a label's background kept;
 *   - ids are made unique (two figures in one document no longer share "arrowhead"), and every url(#id) and href
 *     follows; anything pointing outside the file is dropped;
 *   - it has xmlns, a viewBox and a width and height of its own, and the background asked for.
 *
 *   RBFigExport.standalone(svg, {width, height, kind, background}) -> string    (svg: markup or an <svg> element)
 *   RBFigExport.figureSvg(kind, src, fig) -> Promise<string>    the light (paper) drawing of a figure, as a file
 *   RBFigExport.png(svgText, scale, background) -> Promise<Blob|null>
 */
(function () {
  'use strict';
  const SVGNS = 'http://www.w3.org/2000/svg', XLINK = 'http://www.w3.org/1999/xlink', XHTML = 'http://www.w3.org/1999/xhtml';

  // what is written on each element: inherited ones only where they differ from the parent, the others where they
  // aren't at their initial value
  const INHERITED = ['fill', 'fill-opacity', 'fill-rule', 'stroke', 'stroke-width', 'stroke-opacity', 'stroke-dasharray',
    'stroke-dashoffset', 'stroke-linecap', 'stroke-linejoin', 'stroke-miterlimit', 'font-family', 'font-size', 'font-weight',
    'font-style', 'text-anchor', 'letter-spacing', 'visibility', 'paint-order', 'marker-start', 'marker-mid', 'marker-end'];
  const OWN = { opacity: '1', 'dominant-baseline': 'auto', 'alignment-baseline': 'auto', display: 'inline', 'mix-blend-mode': 'normal' };
  const STYLED = new Set([...INHERITED, ...Object.keys(OWN), 'color', 'stop-color', 'stop-opacity', 'flood-color', 'flood-opacity', 'lighting-color']);
  const SKIP = new Set(['style', 'script', 'title', 'desc', 'metadata']);

  let seq = 0;
  const num = (v) => { const n = parseFloat(v); return Number.isFinite(n) ? n : 0; };
  const hasUnit = (v) => /[a-z%]/i.test(String(v));

  function toElement(svg) {
    if (svg && svg.nodeType === 1) return svg.cloneNode(true);
    const text = String(svg || '').replace(/^\s*<\?xml[^>]*>\s*/, '');
    const doc = new DOMParser().parseFromString(text.includes('xmlns=') ? text : text.replace(/<svg\b/, `<svg xmlns="${SVGNS}"`), 'image/svg+xml');
    if (doc.querySelector('parsererror') || !doc.documentElement || doc.documentElement.nodeName.toLowerCase() !== 'svg') {
      // HTML entities (&nbsp;) and other HTML-isms: parsed as HTML instead, in a document of its own (inert: nothing
      // in it loads or runs, unlike a <div> of this page, where an <img onerror> would fire)
      const box = document.implementation.createHTMLDocument('').createElement('div');
      box.innerHTML = text;
      const s = box.querySelector('svg');
      if (!s) throw new Error('not an SVG drawing');
      return inert(s);
    }
    return inert(doc.documentElement);
  }
  /** An SVG given as text (an AI's ```svg block) made safe before it joins this page to be measured and saved: no
   *  scripts or embedded frames, no event handlers, and no links or pictures outside the drawing (a remote href or
   *  CSS url() is a request to the internet carrying whatever its URL holds). The page's Content-Security-Policy
   *  blocks all of these too; this keeps them out of the saved file as well. */
  const LOCAL_REF = /^\s*(#|data:image\/[a-z0-9.+-]+[;,])/i;
  const REMOTE_URL = /url\(\s*(?!['"]?\s*(#|data:))[^)]*\)/gi;  // (a data: URL is the drawing's own font or picture)
  function inert(svg) {
    for (const n of [...svg.querySelectorAll('script, iframe, object, embed, frame, frameset, link, meta, form')]) n.remove();
    for (const n of [...svg.querySelectorAll('animate, set, animateTransform, animateMotion')]) {
      if (/href|^on/i.test(n.getAttribute('attributeName') || '')) n.remove();
    }
    for (const n of [svg, ...svg.querySelectorAll('*')]) {
      for (const a of [...n.attributes]) {
        const name = a.name.toLowerCase();
        if (name.startsWith('on')) n.removeAttribute(a.name);
        else if ((name === 'href' || name.endsWith(':href') || name === 'src') && !LOCAL_REF.test(a.value)) n.removeAttribute(a.name);
        else if (name === 'style' && /url\(|@import/i.test(a.value)) n.setAttribute(a.name, a.value.replace(/@import[^;]*;?/gi, '').replace(REMOTE_URL, 'none'));
      }
      if (n.localName === 'style') n.textContent = n.textContent.replace(/@import[^;]*;?/gi, '').replace(REMOTE_URL, 'none');
    }
    return document.importNode(svg, true);
  }

  /** a sandbox to lay the drawing out in: a shadow root, so the app's stylesheet doesn't reach it (only the
   *  drawing's own <style> does), off screen and at its own size */
  function sandbox() {
    const host = document.createElement('div');
    host.setAttribute('aria-hidden', 'true');
    host.style.cssText = 'position:fixed;left:-20000px;top:0;width:auto;height:auto;overflow:visible;pointer-events:none;contain:layout style;';
    document.body.appendChild(host);
    const root = host.attachShadow ? host.attachShadow({ mode: 'open' }) : host;
    const reset = document.createElement('style');
    // defaults a file viewer has: black text in a plain sans-serif, on white
    reset.textContent = ':host{all:initial;display:block;color:#000;font:16px Helvetica,Arial,sans-serif;}';
    root.appendChild(reset);
    return { host, root };
  }

  function sizeOf(svg) {
    const vb = svg.viewBox && svg.viewBox.baseVal && svg.viewBox.baseVal.width ? svg.viewBox.baseVal : null;
    const wa = svg.getAttribute('width'), ha = svg.getAttribute('height');
    let w = wa && !/%/.test(wa) && !hasUnit(wa.replace(/px$/, '')) ? num(wa) : 0;
    let h = ha && !/%/.test(ha) && !hasUnit(ha.replace(/px$/, '')) ? num(ha) : 0;
    if ((!w || !h) && vb) { if (!w && !h) { w = vb.width; h = vb.height; } else if (!w) w = h * vb.width / vb.height; else h = w * vb.height / vb.width; }
    if (!w || !h) { const r = svg.getBoundingClientRect(); w = w || r.width || 600; h = h || r.height || 400; }
    return { w, h, vb };
  }

  /** HTML labels (<foreignObject>) as SVG text: each line where the browser broke it, in its colour and font,
   *  and the label's background as a rectangle under it */
  function labelsToText(svg) {
    for (const fo of [...svg.querySelectorAll('foreignObject')]) {
      const parent = fo.parentNode;
      const inv = parent.getScreenCTM && parent.getScreenCTM();
      const g = document.createElementNS(SVGNS, 'g');
      if (!inv) { parent.replaceChild(g, fo); continue; }
      const m = inv.inverse();
      const pt = (x, y) => new DOMPoint(x, y).matrixTransform(m);
      const k = Math.hypot(m.a, m.b) || 1;  // screen px to the drawing's units
      // the label's background (Mermaid's edge labels): a box under the words
      for (const e of fo.querySelectorAll('*')) {
        const cs = getComputedStyle(e), bg = cs.backgroundColor;
        if (!bg || bg === 'transparent' || /rgba\([^)]*,\s*0\)$/.test(bg)) continue;
        const r = e.getBoundingClientRect();
        if (r.width < 1 || r.height < 1) continue;
        const a = pt(r.left, r.top);
        const rect = document.createElementNS(SVGNS, 'rect');
        rect.setAttribute('x', a.x.toFixed(2)); rect.setAttribute('y', a.y.toFixed(2));
        rect.setAttribute('width', (r.width * k).toFixed(2)); rect.setAttribute('height', (r.height * k).toFixed(2));
        rect.setAttribute('fill', bg);
        g.appendChild(rect);
      }
      // the words, a line at a time: characters grouped by the line they were laid out on
      const walker = document.createTreeWalker(fo, NodeFilter.SHOW_TEXT);
      const lines = [];
      for (let t = walker.nextNode(); t; t = walker.nextNode()) {
        if (!t.data.trim()) continue;
        const el = t.parentElement, cs = getComputedStyle(el);
        if (cs.display === 'none' || cs.visibility === 'hidden') continue;
        const range = document.createRange();
        for (let i = 0; i < t.data.length; i++) {
          range.setStart(t, i); range.setEnd(t, i + 1);
          const rr = range.getClientRects()[0];
          if (!rr) continue;
          const mid = rr.top + rr.height / 2;
          let line = lines.find((l) => Math.abs(l.mid - mid) < rr.height * 0.45 && l.el === el);
          if (!line) { line = { mid, top: rr.top, bottom: rr.bottom, left: rr.left, right: rr.right, text: '', el, cs }; lines.push(line); }
          line.text += t.data[i];
          line.left = Math.min(line.left, rr.left); line.right = Math.max(line.right, rr.right);
          line.top = Math.min(line.top, rr.top); line.bottom = Math.max(line.bottom, rr.bottom);
        }
      }
      for (const l of lines) {
        const text = l.text.replace(/\s+/g, ' ').trim();
        if (!text) continue;
        const cs = l.cs, fs = num(cs.fontSize) || 14;
        const align = cs.textAlign;
        const centred = /center/.test(align) || (fo.querySelector('[style*="center"], .label, .nodeLabel, .edgeLabel') && !/left|start|right|end/.test(align));
        const xScreen = centred ? (l.left + l.right) / 2 : /right|end/.test(align) ? l.right : l.left;
        const p = pt(xScreen, l.mid + fs * 0.35);
        const tx = document.createElementNS(SVGNS, 'text');
        tx.setAttribute('x', p.x.toFixed(2)); tx.setAttribute('y', p.y.toFixed(2));
        // as a style of its own: the drawing's stylesheet (Mermaid's "#id text {...}") must not restyle it
        tx.setAttribute('style', `text-anchor:${centred ? 'middle' : /right|end/.test(align) ? 'end' : 'start'};fill:${cs.color};`
          + `stroke:none;font-family:${cs.fontFamily};font-size:${(fs * k).toFixed(2)}px;font-weight:${cs.fontWeight};`
          + `font-style:${cs.fontStyle};dominant-baseline:auto;opacity:1`);
        tx.textContent = text;
        g.appendChild(tx);
      }
      parent.replaceChild(g, fo);
    }
  }

  /** a colour as #rrggbb and its alpha: rgba() and CSS colour names aren't read by every editor (older Illustrator) */
  function hexOf(v) {
    const m = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:[\s,/]+([\d.]+%?))?\s*\)$/.exec(String(v).trim());
    if (!m) return null;
    const h = (n) => Math.max(0, Math.min(255, Math.round(+n))).toString(16).padStart(2, '0');
    const a = m[4] == null ? 1 : /%$/.test(m[4]) ? parseFloat(m[4]) / 100 : +m[4];
    return { hex: '#' + h(m[1]) + h(m[2]) + h(m[3]), a };
  }
  const OPACITY_OF = { fill: 'fill-opacity', stroke: 'stroke-opacity', 'stop-color': 'stop-opacity' };
  function writeColours(e, o) {
    for (const [p, op] of Object.entries(OPACITY_OF)) {
      const v = e.getAttribute(p);
      const c = v && hexOf(v);
      if (!c) continue;
      if (c.a <= 0) { e.setAttribute(p, 'none'); continue; }
      e.setAttribute(p, c.hex);
      // its opacity as worked out (inherited or its own), times the colour's alpha
      if (c.a < 1) e.setAttribute(op, String(+(num(o && o[op] != null ? o[op] : e.getAttribute(op) || 1) * c.a).toFixed(3)));
    }
  }

  /** every style that matters, as the browser worked it out, written onto the elements */
  function inlineStyles(svg) {
    const all = [svg, ...svg.querySelectorAll('*')];
    const computed = new Map();
    for (const e of all) {
      if (SKIP.has(e.localName)) continue;
      const cs = getComputedStyle(e), o = {};
      for (const p of INHERITED) o[p] = cs.getPropertyValue(p);
      for (const p of Object.keys(OWN)) o[p] = cs.getPropertyValue(p);
      o['stop-color'] = cs.getPropertyValue('stop-color'); o['stop-opacity'] = cs.getPropertyValue('stop-opacity');
      computed.set(e, o);
    }
    for (const e of all) {
      const o = computed.get(e);
      if (!o) continue;
      const po = e === svg ? null : computed.get(e.parentNode);
      for (const a of [...e.attributes]) if (STYLED.has(a.name)) e.removeAttribute(a.name);
      e.removeAttribute('style');
      for (const p of INHERITED) {
        const v = o[p];
        if (!v || (po && po[p] === v)) continue;
        if (/^marker-/.test(p) && v === 'none' && (!po || po[p] === 'none')) continue;
        e.setAttribute(p, v.replace(/"/g, "'"));
      }
      for (const [p, init] of Object.entries(OWN)) {
        const v = o[p];
        if (!v || v === init || (p === 'display' && v !== 'none')) continue;
        e.setAttribute(p, v);
      }
      if (e.localName === 'stop') { e.setAttribute('stop-color', o['stop-color']); e.setAttribute('stop-opacity', o['stop-opacity']); }
      writeColours(e, o);
    }
    for (const s of [...svg.querySelectorAll('style')]) s.remove();
  }

  /** ids made unique to this file, and every reference to one following it; links out of the file dropped */
  function uniqueIds(svg) {
    const pre = 'rbf' + Date.now().toString(36).slice(-4) + (++seq) + '-';
    const map = new Map();
    for (const e of svg.querySelectorAll('[id]')) { const n = pre + e.id; map.set(e.id, n); e.id = n; }
    const fix = (v) => String(v).replace(/url\(\s*(['"]?)#([^)'"]+)\1\s*\)/g, (m, q, id) => (map.has(id) ? `url(#${map.get(id)})` : 'none'));
    for (const e of [svg, ...svg.querySelectorAll('*')]) {
      for (const a of [...e.attributes]) {
        if (a.value.includes('url(')) e.setAttribute(a.name, fix(a.value));
        if (a.localName === 'href') {
          const v = a.value;
          if (v.startsWith('#')) { const n = map.get(v.slice(1)); if (n) e.setAttributeNS(a.namespaceURI, a.name, '#' + n); else e.removeAttributeNS(a.namespaceURI, a.localName); }
          else if (!v.startsWith('data:')) e.removeAttributeNS(a.namespaceURI, a.localName);
        }
        if (/^aria-|^role$|^tabindex$|^data-/.test(a.name)) e.removeAttribute(a.name);
      }
    }
  }

  /** Words split across <tspan>s (mermaid writes "+float" and " thrust" as two) keep the space between them in a
   *  file: SVG's default whitespace rule drops a space at the start or end of a text piece, and browsers keep it
   *  anyway but file viewers (rsvg, Inkscape, Word) don't, giving "+floatthrust". Such text is marked to keep its
   *  spaces, with any run of whitespace in it made one space first (what the default rule would have done). */
  function keepSpaces(svg) {
    const XML = 'http://www.w3.org/XML/1998/namespace';
    for (const t of svg.querySelectorAll('text')) {
      if (t.getAttributeNS(XML, 'space')) continue;
      const parts = [...t.querySelectorAll('tspan')].filter((x) => !x.querySelector('tspan'));
      if (parts.length < 2 || !parts.some((x) => /^\s|\s$/.test(x.textContent))) continue;
      const walk = document.createTreeWalker(t, NodeFilter.SHOW_TEXT);
      for (let n = walk.nextNode(); n; n = walk.nextNode()) n.data = n.data.replace(/\s+/g, ' ');
      // whitespace-only text between pieces (indentation) would now show as a space: dropped
      for (const n of [...t.childNodes]) if (n.nodeType === 3 && !n.data.trim()) n.remove();
      t.setAttributeNS(XML, 'xml:space', 'preserve');
    }
  }

  function standalone(input, opts = {}) {
    const svg = toElement(input);
    const { host, root } = sandbox();
    try {
      // its size: what it was asked to be, else its own, never a percentage of a page it no longer sits in
      svg.removeAttribute('style');
      root.appendChild(svg);
      const s = sizeOf(svg);
      if (!s.vb) svg.setAttribute('viewBox', `0 0 ${+s.w.toFixed(2)} ${+s.h.toFixed(2)}`);
      svg.setAttribute('width', String(+s.w.toFixed(2)));
      svg.setAttribute('height', String(+s.h.toFixed(2)));
      for (const sc of svg.querySelectorAll('script')) sc.remove();
      labelsToText(svg);
      inlineStyles(svg);
      uniqueIds(svg);
      keepSpaces(svg);
      for (const a of ['class', 'role', 'aria-roledescription', 'aria-labelledby', 'aria-describedby']) svg.removeAttribute(a);
      svg.setAttribute('xmlns', SVGNS);
      if (svg.querySelector('[*|href]')) svg.setAttribute('xmlns:xlink', XLINK);
      const bg = opts.background;
      if (bg && bg !== 'transparent' && bg !== 'none') {
        const vb = svg.viewBox.baseVal, r = document.createElementNS(SVGNS, 'rect');
        r.setAttribute('x', vb.x); r.setAttribute('y', vb.y); r.setAttribute('width', vb.width); r.setAttribute('height', vb.height);
        r.setAttribute('fill', bg);
        svg.insertBefore(r, svg.firstChild);
      }
      if (opts.width != null) svg.setAttribute('width', String(opts.width));
      if (opts.height != null) svg.setAttribute('height', String(opts.height));
      return new XMLSerializer().serializeToString(svg).replace(/ xmlns:xhtml="[^"]*"/g, '');
    } finally {
      host.remove();
    }
  }

  /** the figure as a file, drawn in the light (paper) colours whatever the app's theme: what a paper or a slide is */
  async function figureSvg(kind, src, fig) {
    const F = window.RBFigures, V = window.RBVisuals, FE = window.RBFigEdit;
    if (kind === 'mermaid' && V && V.mermaidSvg) return standalone(await V.mermaidSvg(src, { light: true }), { kind });
    if (kind === 'svg') return standalone(FE && FE.svgSource ? FE.svgSource(src) : src, { kind });
    if (kind === 'chart' && F && F.paperChartSvg) return standalone(await F.paperChartSvg(src), { kind });
    if (kind === 'diagram' && F && F.paperDiagram) return standalone((await F.paperDiagram(src, fig)).svg, { kind });
    const live = fig && fig.querySelector('svg');
    if (!live) throw new Error('nothing drawn yet');
    return standalone(live, { kind });
  }

  async function png(svgText, scale = 3, background = '#FFFFFF') {
    const doc = new DOMParser().parseFromString(svgText.replace(/^\s*<\?xml[^>]*>\s*/, ''), 'image/svg+xml');
    const s = doc.documentElement;
    const w = num(s.getAttribute('width')) || 600, h = num(s.getAttribute('height')) || 400;
    const img = new Image();
    await new Promise((res, rej) => { img.onload = res; img.onerror = () => rej(new Error('the figure did not draw as a picture')); img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svgText); });
    for (const k of [scale, 2, 1]) {
      const c = document.createElement('canvas');
      c.width = Math.ceil(w * k); c.height = Math.ceil(h * k);
      const g = c.getContext('2d');
      if (background && background !== 'transparent') { g.fillStyle = background; g.fillRect(0, 0, c.width, c.height); }
      g.drawImage(img, 0, 0, c.width, c.height);
      const b = await new Promise((res) => c.toBlob(res, 'image/png'));
      if (b) return b;
    }
    return null;
  }

  window.RBFigExport = { standalone, figureSvg, png };
})();
