/* research_brain: slides from the chat, with no AI, and the type in a deck.
 *
 *   "turn this chart into a slide", "make that table a slide", "/slides the table above": a figure or table already in
 *   the chat becomes a slide here (POST /api/slides/convert, app/slides_convert.py). Anything that needs writing
 *   ("the results", "your last answer") goes to the AI, which the server tells to make slides (app/intent.py
 *   slides_asked) and to reuse that content.
 *
 *   "titles in Georgia 36 pt", "make the body 20 point", "captions smaller", "use Calibri everywhere", "footer 10pt",
 *   "bigger headings": the most recent deck in the chat gets those fonts and sizes (POST /api/slides/type,
 *   app/slidetype.py), kept in its outline ("type"). "…from now on" makes them the default for every deck (your
 *   style, PUT /api/slides/style).
 *
 *   panel(...): the deck's Text panel (static/slides.js): a font, a size and a weight for each kind of text.
 */
(() => {
  'use strict';
  const FENCE = /```[ \t]*slides[^\n]*\n([\s\S]*?)\n```/g;
  // a cheap check first, so an ordinary question never waits for the server
  const MAYBE_TYPE = /\b(fonts?|typeface|size|pt|pts|points?|bigger|larger|smaller|bold|serif|sans|monospace|twice)\b|\d\s*(pt|px)\b|\b(Georgia|Calibri|Aptos|Arial|Helvetica|Times|Garamond|Cambria|Palatino|Verdana|Tahoma|Trebuchet|Segoe|Gill Sans|Futura|Avenir|Optima|Baskerville|Didot|Consolas|Menlo|Courier|Lato|Roboto|Open Sans|Source|Inter|Montserrat|Fira|Plex|Charter|Computer Modern|Merriweather|Century Gothic|Candara|Corbel)\b/i;
  const MAYBE_SLIDE = /\bslides?\b|\bdeck\b|\bpowerpoint\b|\bppt\b/i;
  const KINDS = [['title', 'Deck title'], ['subtitle', 'Subtitles'], ['heading', 'Slide titles'], ['body', 'Text and points'],
    ['caption', 'Captions'], ['table', 'Tables'], ['footer', 'Footer']];

  const rb = () => window.__rb || {};
  const say = (msg, kind = 'ok') => { const r = rb(); if (r.toast) r.toast(msg, kind); };
  async function post(url, body) {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error(`${r.status}`);
    return r.json();
  }

  /** The newest deck in the chat: {of: its message, src, outline}. */
  function lastDeck() {
    const S = rb().S;
    const chat = (S && S.chat) || [];
    for (let i = chat.length - 1; i >= 0; i--) {
      const m = chat[i];
      if (m.role !== 'assistant' || typeof m.content !== 'string' || m.pending) continue;
      const all = [...m.content.matchAll(FENCE)];
      if (!all.length) continue;
      const src = all[all.length - 1][1];
      try { return { of: m, src, outline: JSON.parse(src) }; } catch { return null; }
    }
    return null;
  }

  /** "titles in Georgia 36 pt": true when the message only asked for fonts or sizes and the deck got them (no AI). */
  async function fromChat(text) {
    if (!MAYBE_TYPE.test(text || '')) return false;
    const deck = lastDeck();
    if (!deck) return false;  // no deck yet: the AI hears it
    let r;
    try { r = await post('/api/slides/type', { text: String(text).slice(0, 400), current: deck.outline.type || {} }); } catch { return false; }
    if (!r || !r.type) return false;
    if (r.default) {
      try {
        const st = await (await fetch('/api/slides/style')).json();
        const d = await post('/api/slides/type', { text: String(text).slice(0, 400), current: (st.style && st.style.type) || {} });
        const put = await fetch('/api/slides/style', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ type: (d && d.type) || r.type }) });
        if (!put.ok) return false;
      } catch { return false; }
    }
    const next = JSON.stringify({ ...deck.outline, type: r.type }, null, 2);
    if (next !== deck.src && window.RBBlocks) window.RBBlocks.repaired('slides', deck.src, next, deck.of);
    if (rb().renderChat) rb().renderChat();
    say(`Done: ${r.said}${r.default ? ', on every deck from now on' : ''} (no AI needed). Use Text above the slides to fine-tune.`);
    return true;
  }

  /** "turn this chart into a slide": true when a figure or table already in the chat was made into a slide here. */
  async function convert(text, make) {
    if (!(MAYBE_SLIDE.test(text || '') || make === 'slides')) return false;
    const r0 = rb(), S = r0.S;
    if (!S || !S.chat) return false;
    const messages = S.chat.map((m, i) => ({ m, i })).filter(({ m }) => m.role === 'assistant' && !m.pending && typeof m.content === 'string').slice(-12).map(({ m, i }) => ({ content: m.content, i }));
    if (!messages.length) return false;
    let r;
    try { r = await post('/api/slides/convert', { text: String(text).slice(0, 400), messages, make: make || '' }); } catch { return false; }
    if (!r || !r.content) return false;
    if (make && window.__rbMake && window.__rbMake.take) window.__rbMake.take();  // the pick was used
    S.chat.push({ role: 'user', content: text, ...(make ? { make } : {}) }, { role: 'assistant', content: r.content, local: 'slides' });
    if (r0.chatSent) r0.chatSent();
    if (r0.renderChat) r0.renderChat();
    if (r0.persistChat) r0.persistChat();
    return true;
  }

  // ------------------------------------------------------------------ the deck's Text panel (static/slides.js)
  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === 'text') n.textContent = v;
      else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? '' : v);
    }
    for (const k of kids) if (k) n.append(k);
    return n;
  };
  let uid = 0;
  /** Rows of font, size and weight for each kind of text; onChange(type) after each edit (the caller saves and
   *  redraws), onClose() for Close and Escape. fonts: the template's or theme's own first. */
  function panel({ type, fonts, onChange, onClose, note }) {
    let typ = JSON.parse(JSON.stringify(type || {}));
    const id = `sltx-${++uid}`;
    const box = el('div', { class: 'sl-text', role: 'group', 'aria-label': 'Fonts and sizes of these slides' });
    const grid = el('div', { class: 'sl-text-grid' });
    const status = el('div', { class: 'sl-text-note', 'aria-live': 'polite', text: note || '' });
    const emit = () => {
      for (const k of Object.keys(typ)) if (!typ[k] || !Object.keys(typ[k]).length) delete typ[k];
      onChange(JSON.parse(JSON.stringify(typ)));
    };
    const fontList = [...new Set((fonts || []).filter(Boolean))];
    const fontSelect = (kind, labelId) => {
      const cur = (typ[kind] || {}).font || '';
      const s = el('select', { 'aria-labelledby': labelId, title: 'Font' });
      s.append(el('option', { value: '', text: kind === 'all' ? 'The theme’s fonts' : 'As the theme' }));
      for (const f of fontList) s.append(el('option', { value: f, text: f }));
      s.append(el('option', { value: '__other', text: 'Other font…' }));
      const other = el('input', { type: 'text', class: 'sl-text-other', placeholder: 'Font name', 'aria-label': 'Font name', hidden: true });
      if (cur && !fontList.includes(cur)) { s.value = '__other'; other.hidden = false; other.value = cur; } else s.value = cur;
      const set = (v) => {
        const spec = { ...(typ[kind] || {}) };
        if (v) spec.font = v; else delete spec.font;
        typ[kind] = spec; emit();
      };
      s.addEventListener('change', () => {
        if (s.value === '__other') { other.hidden = false; other.focus(); if (other.value.trim()) set(other.value.trim()); return; }
        other.hidden = true; set(s.value);
      });
      other.addEventListener('change', () => set(other.value.trim()));
      return el('span', { class: 'sl-text-font' }, s, other);
    };
    const sizeInput = (kind, labelId) => {
      const spec = typ[kind] || {};
      const n = el('input', { type: 'number', min: '6', max: '120', step: '1', inputmode: 'decimal', 'aria-labelledby': labelId,
        title: spec.scale ? `Size in points (now the theme\u2019s size \u00d7${spec.scale})` : 'Size in points (empty: as the theme)',
        placeholder: spec.scale ? `\u00d7${Math.round(spec.scale * 10) / 10}` : '' });
      if (spec.size) n.value = String(spec.size);
      n.addEventListener('change', () => {
        const v = parseFloat(n.value);
        const s2 = { ...(typ[kind] || {}) };
        if (v >= 6 && v <= 120) { s2.size = Math.round(v * 10) / 10; delete s2.scale; } else { delete s2.size; n.value = ''; }
        typ[kind] = s2; emit();
      });
      return el('span', { class: 'sl-text-size' }, n, el('span', { class: 'sl-text-pt', text: 'pt' }));
    };
    const weight = (kind, labelId) => {
      const spec = typ[kind] || {};
      const s = el('select', { 'aria-labelledby': labelId, title: 'Weight' },
        el('option', { value: '', text: 'Theme' }), el('option', { value: 'b', text: 'Bold' }), el('option', { value: 'r', text: 'Regular' }));
      s.value = spec.bold === true ? 'b' : spec.bold === false ? 'r' : '';
      s.addEventListener('change', () => {
        const s2 = { ...(typ[kind] || {}) };
        if (s.value === 'b') s2.bold = true; else if (s.value === 'r') s2.bold = false; else delete s2.bold;
        typ[kind] = s2; emit();
      });
      return s;
    };
    grid.append(el('span', { class: 'sl-text-h', text: '' }), el('span', { class: 'sl-text-h', text: 'Font' }),
      el('span', { class: 'sl-text-h', text: 'Size' }), el('span', { class: 'sl-text-h', text: 'Weight' }));
    const lab = `${id}-all`;
    grid.append(el('span', { id: lab, class: 'sl-text-k', text: 'Everything' }), fontSelect('all', lab), el('span'), weight('all', lab));
    for (const [k, name] of KINDS) {
      const l = `${id}-${k}`;
      grid.append(el('span', { id: l, class: 'sl-text-k', text: name, 'data-kind': k }), fontSelect(k, l), sizeInput(k, l), weight(k, l));
    }
    const reset = el('button', { class: 'sl-btn', type: 'button', text: 'Reset', title: 'Back to the theme’s own fonts and sizes' });
    const close = el('button', { class: 'sl-btn', type: 'button', text: 'Close' });
    reset.addEventListener('click', () => { typ = {}; onChange({}); if (onClose) onClose(true); });
    close.addEventListener('click', () => { if (onClose) onClose(false); });
    box.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); if (onClose) onClose(false); } });
    box.append(el('div', { class: 'sl-gal-h' }, el('span', { text: 'Text' })), el('div', { class: 'sl-text-hint',
      text: 'Fonts and sizes in points, here and in the .pptx. You can also say it in the chat: “titles in Georgia 36 pt”.' }),
    grid, status, el('div', { class: 'sl-acts' }, reset, close));
    box.setStatus = (t) => { status.textContent = t || ''; };
    return box;
  }

  /** The user's type on a slide the page draws from an uploaded template's layouts (static/slides.js
   *  drawTemplateSlide); theme slides come from the server with it already applied. */
  const PT = 100 / 960;
  const BASE = { title: 6.4, heading: 4.6, body: 2.5, subtitle: 3, caption: 1.9, footer: 1.5 };
  function applyToTemplateSlide(slide, s, typ) {
    if (!typ || !Object.keys(typ).length) return;
    const big = s && (s.layout === 'title' || s.layout === 'section' || s.layout === 'closing');
    const spec = (k) => ({ ...(typ.all || {}), ...(typ[k] || {}) });
    const put = (node, k, base) => {
      const sp = spec(k);
      if (sp.font) node.style.fontFamily = `'${sp.font.replace(/'/g, '')}', ${/serif|georgia|times|garamond|cambria|palatino|baskerville|didot|charter|merriweather/i.test(sp.font) && !/sans/i.test(sp.font) ? 'Georgia, serif' : 'Calibri, Arial, sans-serif'}`;
      if (sp.size) node.style.fontSize = `${(sp.size * PT).toFixed(3)}cqw`;
      else if (sp.scale) node.style.fontSize = `${(base * sp.scale).toFixed(3)}cqw`;
      if (sp.bold === true) node.style.fontWeight = '700'; else if (sp.bold === false) node.style.fontWeight = '400';
      if (sp.color) node.style.color = sp.color;
    };
    for (const n of slide.querySelectorAll(':scope > .sl-t')) put(n, big ? 'title' : 'heading', n.classList.contains('center') ? BASE.title : BASE.heading);
    for (const n of slide.querySelectorAll(':scope > .sl-sub')) put(n, 'subtitle', BASE.subtitle);
    for (const n of slide.querySelectorAll(':scope > .sl-b:not(.sl-sub):not(.sl-fig):not(.sl-quote)')) put(n, 'body', BASE.body);
    for (const n of slide.querySelectorAll(':scope > .sl-cap')) put(n, 'caption', BASE.caption);
    for (const n of slide.querySelectorAll(':scope > .sl-cite')) put(n, 'footer', BASE.footer);
  }

  window.RBSlideText = { fromChat, convert, panel, lastDeck, applyToTemplateSlide, KINDS };
})();
