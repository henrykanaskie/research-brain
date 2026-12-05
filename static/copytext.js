/* research_brain: copying answers as readable text (the app and the PDF viewer).
 *
 * An answer is Markdown with LaTeX math. Pasted as it is into speaker notes, an email or a plain text box, that reads
 * "$\sigma_j \approx 10^{-17}\,\text{cm}^2$". So copying gives readable text by default:
 *   Copy (the answer's button)   text with the math as Unicode ("σⱼ ≈ 10⁻¹⁷ cm²"), the Markdown marks gone (headings
 *                                as lines, bullets as "• ", tables as tab-separated rows, which paste into PowerPoint,
 *                                Excel and Word tables, links as their words), plus formatted HTML for editors that
 *                                take it (math as the same Unicode)
 *   its menu (the ⌄ beside it)   Copy as text · Copy as Markdown (with LaTeX) · Copy for Word (HTML with MathML
 *                                equations, which Word turns into real equations; figures as pictures)
 *   Selecting and Cmd/Ctrl+C     inside an answer: the same readable text (static/mathcopy.js asks here)
 * Settings › Creations › Copying chooses what Copy and a selection give for math: readable (default) or LaTeX.
 * The conversion is static/textitle.js mathText(), the same one app/texplain.py follows for slide notes.
 */
(() => {
  'use strict';
  const KEY = 'rb.copy-math';
  /** 'readable' (default) or 'latex': what copying gives for math. */
  function mode() {
    try { const v = JSON.parse(localStorage.getItem(KEY) || 'null'); return v === 'latex' ? 'latex' : 'readable'; } catch { return 'readable'; }
  }
  function setMode(v) { try { localStorage.setItem(KEY, JSON.stringify(v === 'latex' ? 'latex' : 'readable')); } catch { /* fine */ } }
  const mathText = (tex) => (window.RBTitle && window.RBTitle.mathText ? window.RBTitle.mathText(tex) : String(tex));
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  // ---------------------------------------------------------------- Markdown to readable text
  const VISUAL = { chart: 'Chart', 'vega-lite': 'Chart', vegalite: 'Chart', vega: 'Chart', diagram: 'Diagram', mermaid: 'Diagram',
    svg: 'Figure', page: 'Interactive page', slides: 'Slides' };
  function blockTitle(src) {
    try {
      const o = JSON.parse(src);
      const t = o && (o.title && (o.title.text || o.title));
      return Array.isArray(t) ? t.join(' ') : (typeof t === 'string' ? t : '');
    } catch { const m = /<title>([^<]+)<\/title>/i.exec(src) || /^\s*title\s*:?\s*(.+)$/im.exec(src); return m ? m[1].trim() : ''; }
  }
  // inline math: \( \) and $…$ by Pandoc's rule ("$5 and $10" isn't math)
  const INLINE = /\\\(([\s\S]+?)\\\)|\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\d)/g;
  function inline(s) {
    // code spans first, kept as written
    const code = [];
    s = s.replace(/`([^`]+)`/g, (m, c) => { code.push(c); return `\u0000${code.length - 1}\u0000`; });
    s = s.replace(INLINE, (m, a, b) => mathText(a || b));
    s = s
      .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')                          // images: their words
      .replace(/\[\[([^\]|]+)\|([^\]]+)\]\]/g, '$2')                     // [[id|label]]
      .replace(/\[\[([^\]]+)\]\]/g, '$1')                                // [[note]] or [[paper p. 3]]
      .replace(/\[([^\]]+)\]\((https?:[^)\s]+)[^)]*\)/g, (m, t, u) => (t.trim() === u ? u : t))  // links: their words
      .replace(/<(https?:\/\/[^>]+)>/g, '$1')
      .replace(/\*\*([^*]+)\*\*/g, '$1').replace(/__([^_]+)__/g, '$1')
      .replace(/(^|[^\w*])\*(?!\s)([^*\n]+?)\*(?!\w)/g, '$1$2').replace(/(^|[^\w])_(?!\s)([^_\n]+?)_(?!\w)/g, '$1$2')
      .replace(/~~([^~]+)~~/g, '$1')
      .replace(/<br\s*\/?>/gi, '\n').replace(/<\/?[a-z][^>]*>/gi, '')
      .replace(/\\([\\`*_{}[\]()#+\-.!|>~$])/g, '$1');
    return s.replace(/\u0000(\d+)\u0000/g, (m, k) => code[+k]);
  }
  const cells = (line) => line.trim().replace(/^\|/, '').replace(/\|$/, '').split(/(?<!\\)\|/).map((c) => inline(c.trim()));
  /** Markdown with LaTeX as text that reads well anywhere (speaker notes, email, a plain text box). */
  function fromMarkdown(md) {
    const lines = String(md || '').replace(/\r\n?/g, '\n').split('\n');
    const out = [];
    const figs = { n: 0 }, FG = window.RBFigures;  // figures are numbered in order; a caption kept in a block goes with it
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      // fenced code: code stays exactly as written; a chart or diagram becomes a mention of it
      const f = /^(\s*)(`{3,}|~{3,})\s*([\w.+-]*)/.exec(line);
      if (f) {
        const fence = f[2], lang = (f[3] || '').toLowerCase(), body = [];
        let j = i + 1;
        while (j < lines.length && !lines[j].trim().startsWith(fence)) body.push(lines[j++]);
        i = j;
        if (VISUAL[lang]) {
          const t = blockTitle(body.join('\n')), cap = FG && FG.captionLine ? FG.captionLine(lang, body.join('\n'), figs) : '';
          out.push(`[${VISUAL[lang]}${t ? ': ' + inline(t) : ''}]`, ...(cap ? [cap] : []), '');
        }
        else out.push(...body, '');
        continue;
      }
      // display math: $$ … $$ or \[ … \] (one line or several), on its own line
      const d = /^\s*(\$\$|\\\[)(.*)$/.exec(line);
      if (d) {
        const close = d[1] === '$$' ? '$$' : '\\]';
        let tex = d[2], j = i;
        while (!tex.includes(close) && j + 1 < lines.length) tex += '\n' + lines[++j];
        const at = tex.indexOf(close);
        const rest = at >= 0 ? tex.slice(at + close.length).trim() : '';
        out.push(mathText(at >= 0 ? tex.slice(0, at) : tex));
        if (rest) out.push(inline(rest));
        i = j;
        continue;
      }
      // a table: rows as tab-separated cells (the --- row dropped)
      if (/^\s*\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
        out.push(cells(line).join('\t'));
        let j = i + 2;
        while (j < lines.length && /^\s*\|/.test(lines[j])) out.push(cells(lines[j++]).join('\t'));
        out.push('');
        i = j - 1;
        continue;
      }
      let m;
      if ((m = /^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$/.exec(line))) { if (out.length && out[out.length - 1] !== '') out.push(''); out.push(inline(m[1])); continue; }
      if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) { out.push(''); continue; }  // a rule
      if ((m = /^(\s*)[-*+]\s+\[([ xX])\]\s+(.*)$/.exec(line))) { out.push(`${m[1]}${m[2] === ' ' ? '☐' : '☑'} ${inline(m[3])}`); continue; }
      if ((m = /^(\s*)[-*+]\s+(.*)$/.exec(line))) { out.push(`${m[1]}• ${inline(m[2])}`); continue; }
      if ((m = /^(\s*)>\s?(.*)$/.exec(line))) { out.push(m[1] + inline(m[2])); continue; }
      out.push(inline(line));
    }
    return out.join('\n').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
  }

  // ---------------------------------------------------------------- an answer's HTML, for editors that take it
  const TEX = 'annotation[encoding="application/x-tex"]';
  /** The answer as drawn, cleaned for pasting: math as Unicode ('readable') or MathML ('word'), no buttons. */
  function htmlFrom(el, how = 'readable') {
    if (!el) return '';
    const box = el.cloneNode(true);
    const live = [...el.querySelectorAll('.md-visual')];
    [...box.querySelectorAll('.md-visual')].forEach((v, k) => {
      const kind = ((v.className.match(/md-visual-([\w-]+)/) || [])[1] || 'figure');
      const label = VISUAL[kind] || 'Figure';
      const code = v.querySelector('.md-visual-code');
      const title = code ? blockTitle(code.textContent) : '';
      let rep = null;
      if (how === 'word') {  // the figure itself, as a picture Word keeps
        const svg = live[k] && live[k].querySelector('svg');
        try {
          if (svg && window.RBFigExport) {
            const s = window.RBFigExport.standalone(svg, { kind });
            const img = document.createElement('img');
            img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(typeof s === 'string' ? s : s.outerHTML);
            img.alt = title || label;
            rep = img;
          }
        } catch { rep = null; }
      }
      if (!rep) { rep = document.createElement('p'); rep.textContent = `[${label}${title ? ': ' + title : ''}]`; }
      // its caption and number (static/figures.js), under it
      const cap = v.querySelector('.rb-figcap:not([hidden])'), capText = cap ? [cap.querySelector('.rb-figcap-n'), cap.querySelector('.rb-figcap-t')].map((x) => (x ? x.textContent.trim() : '')).filter(Boolean).join(' ') : '';
      v.replaceWith(rep);
      if (capText) { const p = document.createElement('p'); p.textContent = capText; rep.after(p); }
    });
    for (const n of box.querySelectorAll('button, .code-head, .md-visual-tools, .rb-math-bar, [role="toolbar"], .msg-vision, script, style')) n.remove();
    for (const k of [...box.querySelectorAll('.katex-display, .katex')]) {
      if (!box.contains(k) || (k.parentElement && k.parentElement.closest('.katex'))) continue;  // (the copy isn't on the page)
      const disp = k.classList.contains('katex-display');
      const a = k.querySelector(TEX);
      const tex = a ? a.textContent.trim() : '';
      let rep;
      if (how === 'word' && window.__rbMathCopy && window.__rbMathCopy.mathmlOf(k)) {
        const t = document.createElement('template');
        t.innerHTML = window.__rbMathCopy.mathmlOf(k);
        rep = t.content.firstElementChild;
      } else {
        rep = document.createElement(disp ? 'p' : 'span');
        rep.textContent = tex ? mathText(tex) : k.textContent;
      }
      k.replaceWith(rep);
    }
    return box.innerHTML;
  }

  // ---------------------------------------------------------------- the clipboard: text and HTML together
  async function write(text, html) {
    text = String(text == null ? '' : text);
    if (html && navigator.clipboard && window.ClipboardItem && window.isSecureContext !== false) {
      try {
        await navigator.clipboard.write([new ClipboardItem({ 'text/plain': new Blob([text], { type: 'text/plain' }),
          'text/html': new Blob([html], { type: 'text/html' }) })]);
        return true;
      } catch { /* below */ }
    }
    if (!html && window.RBCopy) return window.RBCopy.copy(text);
    // the copy event (the Mac window refuses the clipboard API): both kinds at once
    let ok = false;
    const onCopy = (e) => { e.clipboardData.setData('text/plain', text); if (html) e.clipboardData.setData('text/html', html); e.preventDefault(); e.stopImmediatePropagation(); ok = true; };
    document.addEventListener('copy', onCopy, true);
    try { document.execCommand('copy'); } catch { ok = false; }
    document.removeEventListener('copy', onCopy, true);
    if (ok) return true;
    return window.RBCopy ? window.RBCopy.copy(text) : false;
  }

  /** Copy one answer: `md` its Markdown, `el` the answer as drawn (optional), `how` 'text' | 'markdown' | 'word'. */
  function copyAnswer(md, el, how) {
    how = how || (mode() === 'latex' ? 'markdown' : 'text');
    if (how === 'markdown') return write(String(md || '').trim(), '');
    const text = fromMarkdown(md);
    return write(text, el ? htmlFrom(el, how === 'word' ? 'word' : 'readable') : '');
  }

  /** Settings › Creations › Copying: math as readable text or LaTeX. */
  function settingsSection() {
    const sec = document.createElement('section');
    sec.className = 'ls-sec'; sec.id = 'ls-copying';
    const h = document.createElement('div'); h.className = 'ls-h'; h.textContent = 'Copying';
    const p = document.createElement('p'); p.className = 'ls-p';
    p.textContent = 'What Copy under an answer, and copying a selection from one, give for equations and symbols. Readable text pastes cleanly into speaker notes, email and plain text boxes. The ⌄ beside Copy always offers Markdown with LaTeX, and Copy for Word.';
    const row = document.createElement('div'); row.className = 'ls-row';
    const sel = document.createElement('select'); sel.id = 'ls-copy-math'; sel.setAttribute('aria-label', 'Equations when you copy');
    for (const [v, t] of [['readable', 'Readable text (σⱼ ≈ 10⁻¹⁷ cm²)'], ['latex', 'LaTeX ($\\sigma_j \\approx 10^{-17}$)']]) {
      const o = document.createElement('option'); o.value = v; o.textContent = t; sel.append(o);
    }
    sel.value = mode();
    sel.addEventListener('change', () => setMode(sel.value));
    const lab = document.createElement('label'); lab.textContent = 'Equations when you copy ';
    lab.append(sel); row.append(lab);
    sec.append(h, p, row);
    return sec;
  }

  window.RBCopyText = { fromMarkdown, htmlFrom, copyAnswer, write, mode, setMode, settingsSection, inline };
})();
