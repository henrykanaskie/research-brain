/* research_brain — copy equations as LaTeX (the app and the PDF viewer).
 *
 * Every equation KaTeX draws keeps its source (a MathML <annotation encoding="application/x-tex">), so what you
 * copy is the exact LaTeX that was written, not a guess from the drawing:
 *   Selecting text    copying (Cmd/Ctrl+C, or right-click › Copy) puts each equation in the selection as readable
 *                     text (σⱼ ≈ 10⁻¹⁷ cm², static/textitle.js) or, set in Settings › Creations › Copying, as LaTeX:
 *                     $…$ inline and $$…$$ on its own line for display math. Selecting part of an equation copies
 *                     all of it. (Before, the drawing's letters came out doubled and jumbled.)
 *   Hovering one      a small bar over the equation: "LaTeX" copies its source alone, without $ signs, ready for
 *                     PowerPoint or Word (Insert › Equation, switch it to LaTeX, paste) or Overleaf; "Word"
 *                     copies it as MathML, which Word turns into an editable equation when pasted.
 *   Right-click one   the same two, in the menu.
 * Equations drawn without their source (titles on the map) are left alone.
 */
(() => {
  'use strict';
  const TEX = 'annotation[encoding="application/x-tex"]';

  /** The LaTeX of a rendered equation (.katex or .katex-display), or '' when it wasn't kept. */
  function texOf(el) {
    const a = el && el.querySelector(TEX);
    return a ? a.textContent.trim() : '';
  }
  const isDisplay = (k) => !!(k.closest('.katex-display'));
  /** The outermost element of one equation: its .katex-display for display math, else its .katex. */
  function eqOf(node) {
    const el = node && (node.nodeType === 1 ? node : node.parentElement);
    const k = el && el.closest && el.closest('.katex');
    if (!k) return null;
    return k.closest('.katex-display') || k;
  }
  /** MathML for Word: the <math> element without KaTeX's annotation, with its namespace. */
  function mathmlOf(eq) {
    const m = eq && eq.querySelector('math');
    if (!m) return '';
    const c = m.cloneNode(true);
    for (const a of c.querySelectorAll('annotation')) a.remove();
    const sem = c.querySelector('semantics');
    if (sem && sem.children.length === 1) sem.replaceWith(sem.firstElementChild);
    c.setAttribute('xmlns', 'http://www.w3.org/1998/Math/MathML');
    if (isDisplay(eq.querySelector('.katex') || eq)) c.setAttribute('display', 'block');
    return c.outerHTML;
  }
  const wrap = (tex, display) => (display ? `$$${tex}$$` : `$${tex}$`);
  /** How a selection gives its math (Settings › Creations › Copying, static/copytext.js): readable Unicode by
   *  default ("σⱼ ≈ 10⁻¹⁷"), or LaTeX in $ signs. */
  const readable = () => !(window.RBCopyText && window.RBCopyText.mode() === 'latex');
  const plainOf = (tex) => (window.RBTitle && window.RBTitle.mathText ? window.RBTitle.mathText(tex) : tex);

  /** The selection as text, with each equation in it as its LaTeX. Returns null when it holds no equation. */
  function selectionWithTex(sel = window.getSelection()) {
    if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
    const range = sel.getRangeAt(0).cloneRange();
    // a selection that starts or ends inside an equation takes the whole equation
    const a = eqOf(range.startContainer), b = eqOf(range.endContainer);
    if (a) range.setStartBefore(a);
    if (b) range.setEndAfter(b);
    const frag = range.cloneContents();
    const eqs = [...frag.querySelectorAll('.katex-display, .katex')].filter((k) => !k.parentElement || !k.parentElement.closest('.katex-display, .katex'));
    if (!eqs.length) return null;
    let any = false;
    for (const k of eqs) {
      const tex = texOf(k);
      if (!tex) continue;
      any = true;
      const disp = k.classList.contains('katex-display');
      const shown = readable() ? plainOf(tex) : wrap(tex, disp);
      k.replaceWith(document.createTextNode(disp ? `\n\n${shown}\n\n` : shown));
    }
    if (!any) return null;
    const box = document.createElement('div');
    box.appendChild(frag);
    const text = textOf(box).replace(/\n{3,}/g, '\n\n').trim();
    const html = box.innerHTML;
    return { text, html };
  }
  /** Readable text of copied HTML: paragraphs and list items on their own lines. */
  function textOf(box) {
    let out = '';
    const walk = (n) => {
      if (n.nodeType === 3) { out += n.textContent; return; }
      if (n.nodeType !== 1) return;
      const tag = n.tagName;
      if (tag === 'BR') { out += '\n'; return; }
      const block = /^(P|DIV|LI|H[1-6]|TR|BLOCKQUOTE|PRE|UL|OL|TABLE)$/.test(tag);
      if (block && out && !out.endsWith('\n')) out += '\n';
      if (tag === 'LI') out += '- ';
      for (const c of n.childNodes) walk(c);
      if (tag === 'TD' || tag === 'TH') out += '\t';
      if (block && !out.endsWith('\n')) out += '\n';
      if (/^(P|H[1-6]|UL|OL|TABLE|BLOCKQUOTE|PRE)$/.test(tag)) out += '\n';
    };
    walk(box);
    return out;
  }

  // ---- Cmd/Ctrl+C (and anything else that copies the page's selection)
  document.addEventListener('copy', (e) => {
    const t = e.target;
    if (t && t.closest && t.closest('textarea, input, [contenteditable="true"]')) return;  // a field copies its own text
    const got = selectionWithTex();
    if (!got || !e.clipboardData) return;
    e.clipboardData.setData('text/plain', got.text);
    e.clipboardData.setData('text/html', got.html);
    e.preventDefault();
  }, true);

  // ---- copying, with a fallback where the clipboard API isn't allowed (the Mac window)
  async function copy(text, type = 'text/plain') {
    if (type === 'text/plain') {
      try { await navigator.clipboard.writeText(text); return true; } catch { /* below */ }
    }
    let ok = false;
    const onCopy = (e) => { e.clipboardData.setData('text/plain', text); e.preventDefault(); ok = true; };
    document.addEventListener('copy', onCopy, true);
    try { document.execCommand('copy'); } catch { ok = false; }
    document.removeEventListener('copy', onCopy, true);
    if (ok) return true;
    const ta = document.createElement('textarea');
    ta.value = text; ta.setAttribute('aria-hidden', 'true');
    ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0';
    document.body.appendChild(ta); ta.select();
    try { ok = document.execCommand('copy'); } catch { ok = false; }
    ta.remove();
    return ok;
  }
  function say(msg, ok = true) {
    const rb = window.__rb;
    if (rb && rb.toast) { rb.toast(msg, ok ? 'ok' : 'info'); return; }
    let n = document.getElementById('mc-toast');
    if (!n) { n = document.createElement('div'); n.id = 'mc-toast'; n.className = 'mc-toast'; n.setAttribute('role', 'status'); document.body.appendChild(n); }
    n.textContent = msg; n.classList.add('on');
    clearTimeout(say.t); say.t = setTimeout(() => n.classList.remove('on'), 1600);
  }
  async function copyTex(eq) {
    const tex = texOf(eq);
    if (!tex) return;
    const ok = await copy(tex);
    say(ok ? 'Copied the equation as LaTeX' : 'Couldn’t copy: select it and press Cmd+C (Ctrl+C)', ok);
  }
  async function copyText(eq) {
    const tex = texOf(eq);
    if (!tex) return;
    const ok = await copy(plainOf(tex));
    say(ok ? 'Copied the equation as text' : 'Couldn’t copy: select it and press Cmd+C (Ctrl+C)', ok);
  }
  async function copyWord(eq) {
    const ml = mathmlOf(eq);
    if (!ml) return;
    const ok = await copy(ml);
    say(ok ? 'Copied as MathML for Word' : 'Couldn’t copy', ok);
  }

  // ---- the bar over a hovered equation (one bar for the page, placed over whichever equation you point at)
  const bar = document.createElement('div');
  bar.className = 'mc-bar';
  bar.hidden = true;
  bar.setAttribute('role', 'toolbar');
  bar.setAttribute('aria-label', 'Copy this equation');
  const btn = (label, title, fn) => {
    const b = document.createElement('button');
    b.type = 'button'; b.textContent = label; b.title = title;
    b.addEventListener('mousedown', (e) => e.preventDefault());  // keep the selection and focus where they are
    b.addEventListener('click', (e) => { e.stopPropagation(); if (cur) fn(cur); });
    return b;
  };
  bar.append(
    btn('Text', 'Copy this equation as readable text (σⱼ, 10⁻¹⁷): for speaker notes, email or a plain text box', copyText),
    btn('LaTeX', 'Copy this equation as LaTeX (for PowerPoint or Word: Insert › Equation, switch to LaTeX, paste)', copyTex),
    btn('Word', 'Copy this equation as MathML: Word can turn it into an editable equation when you paste it', copyWord));
  let cur = null, showT = 0, hideT = 0;
  const mount = () => { if (!bar.isConnected) document.body.appendChild(bar); };
  function place(eq) {
    const k = eq.classList.contains('katex-display') ? (eq.querySelector('.katex') || eq) : eq;
    const r = k.getBoundingClientRect();
    if (!r.width && !r.height) { hide(); return; }
    mount();
    bar.hidden = false;
    const bw = bar.offsetWidth || 96, bh = bar.offsetHeight || 24;
    let x = Math.min(window.innerWidth - bw - 6, Math.max(6, r.right - bw));
    let y = r.top - bh - 4;
    if (y < 4) y = r.bottom + 4;
    bar.style.left = `${Math.round(x)}px`;
    bar.style.top = `${Math.round(y)}px`;
  }
  function hide() { clearTimeout(showT); cur = null; bar.hidden = true; }
  document.addEventListener('mouseover', (e) => {
    if (e.target === bar || bar.contains(e.target)) { clearTimeout(hideT); clearTimeout(showT); return; }
    const eq = eqOf(e.target);
    if (eq && texOf(eq)) {
      clearTimeout(hideT);
      if (eq === cur) return;
      clearTimeout(showT);
      // a moment's pause: not on every pass of the mouse, nor when crossing another equation on the way to the bar
      showT = setTimeout(() => { if (menuOpen()) return; cur = eq; place(eq); }, cur ? 180 : 250);
      return;
    }
    clearTimeout(showT);
    if (cur) { clearTimeout(hideT); hideT = setTimeout(hide, 300); }  // time to move onto the bar
  }, { passive: true });
  window.addEventListener('scroll', () => { if (cur) hide(); }, { passive: true, capture: true });
  window.addEventListener('keydown', (e) => { if (e.key === 'Escape' && cur) hide(); });
  // a right-click menu covers the equation: the bar goes, and doesn't come back while a menu is open
  document.addEventListener('contextmenu', () => { if (cur) hide(); }, true);
  const menuOpen = () => !!document.querySelector('.node-menu');  // the app's right-click menu (static/app.js showMenu)

  window.__rbMathCopy = { texOf, mathmlOf, selectionWithTex, copyTex, copyWord, copyText, eqOf };
})();
