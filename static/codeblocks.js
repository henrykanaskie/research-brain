/* research_brain — one-click copy (the app and the PDF viewer).
 *
 *   Code blocks   every fenced code block in an answer or a note (drawn by static/latex-editor.js, coloured by
 *                 static/vendor/highlight) has a header with its language and a Copy button: the code exactly
 *                 as written (tabs, blank lines and all), never the colouring around it.
 *   Answers       RBCopy.button(getText) makes the labelled "Copy" button under an answer (static/app.js,
 *                 research.js, viewer.html): one click copies the whole answer as readable text (static/copytext.js),
 *                 its ⌄ offers Markdown with LaTeX and Copy for Word.
 * Copying works in the Mac window too, where the clipboard API can be refused: it falls back to the copy event.
 */
(() => {
  'use strict';
  const ICON = '<svg width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true"><rect x="6.5" y="6.5" width="10" height="10" rx="2"/><path d="M13.5 6.5V5a1.5 1.5 0 0 0-1.5-1.5H5A1.5 1.5 0 0 0 3.5 5v7A1.5 1.5 0 0 0 5 13.5h1.5"/></svg>';
  const ICON_OK = '<svg width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 10.5l3.5 3.5 7.5-8"/></svg>';

  /** Put text on the clipboard. Resolves true when it worked. */
  async function copy(text) {
    text = String(text == null ? '' : text);
    try { if (navigator.clipboard && window.isSecureContext !== false) { await navigator.clipboard.writeText(text); return true; } } catch { /* below */ }
    let ok = false;
    const onCopy = (e) => { e.clipboardData.setData('text/plain', text); e.preventDefault(); e.stopImmediatePropagation(); ok = true; };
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

  /** Show "Copied" (or "Couldn't copy") on a button for a moment. */
  function flash(btn, ok, label = 'Copy') {
    const span = btn.querySelector('span');
    const svg = btn.querySelector('svg');
    clearTimeout(btn.__rbT);
    btn.classList.toggle('done', ok);
    if (span) span.textContent = ok ? 'Copied' : 'Couldn’t copy';
    if (svg && ok) svg.outerHTML = ICON_OK;
    btn.__rbT = setTimeout(() => {
      btn.classList.remove('done');
      if (span) span.textContent = label;
      const s = btn.querySelector('svg'); if (s) s.outerHTML = ICON;
    }, 1600);
  }

  /** The code inside a code block, exactly as written: its text, one trailing newline dropped (Markdown adds it). */
  function codeOf(block) {
    const code = block && block.querySelector('pre > code');
    return code ? code.textContent.replace(/\n$/, '') : '';
  }

  // one listener for every code block, wherever and whenever it was drawn (answers are redrawn as they stream)
  document.addEventListener('click', (e) => {
    const btn = e.target.closest && e.target.closest('.code-copy');
    if (!btn) return;
    e.preventDefault(); e.stopPropagation();
    copy(codeOf(btn.closest('.code-block'))).then((ok) => flash(btn, ok));
  });
  // the Copy button never takes the focus or the selection away (the chat's question box keeps both)
  document.addEventListener('mousedown', (e) => { if (e.target.closest && e.target.closest('.code-copy')) e.preventDefault(); });

  /** The answer as drawn, beside a Copy button (for the formatted copy): the app's .msg-body, the viewer's .txt. */
  function answerOf(btn) {
    const m = btn && btn.closest('.msg, .am');
    return m ? m.querySelector('.msg-body, .txt') : null;
  }
  /** Copy an answer's Markdown the way asked ('text' readable, 'markdown', 'word'; static/copytext.js), or as is. */
  function copyAnswer(md, el, how) {
    return window.RBCopyText ? window.RBCopyText.copyAnswer(md, el, how) : copy(md);
  }
  const CHEV = '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 3.8l3 3 3-3"/></svg>';
  /** The menu under Copy's ⌄: the other ways to copy this answer. */
  function menu(anchor, getMd, getEl, flashBtn) {
    document.querySelectorAll('.rb-copy-menu').forEach((x) => x.remove());
    const box = document.createElement('div');
    box.className = 'rb-copy-menu';
    box.setAttribute('role', 'menu');
    const r = anchor.getBoundingClientRect();
    box.style.cssText = `position:fixed;z-index:9999;top:${Math.round(r.bottom + 4)}px;left:${Math.round(Math.max(8, r.right - 230))}px;width:230px;`
      + 'background:var(--paper,#fff);color:var(--ink,#1d1d1b);border:1px solid var(--rule,#d8d6cf);border-radius:8px;'
      + 'box-shadow:0 6px 24px rgba(0,0,0,.14);padding:4px;font:13px/1.35 var(--sans,system-ui,sans-serif)';
    const close = () => { box.remove(); document.removeEventListener('mousedown', away, true); document.removeEventListener('keydown', esc, true); anchor.focus(); };
    const away = (e) => { if (!box.contains(e.target) && e.target !== anchor && !anchor.contains(e.target)) close(); };
    const esc = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } };
    const item = (label, sub, how) => {
      const b = document.createElement('button');
      b.type = 'button'; b.setAttribute('role', 'menuitem'); b.className = 'rb-copy-item'; b.dataset.how = how;
      b.style.cssText = 'display:block;width:100%;text-align:left;background:none;border:0;border-radius:6px;padding:6px 8px;cursor:pointer;color:inherit;font:inherit';
      b.innerHTML = `<span style="display:block">${label}</span><span style="display:block;font-size:11.5px;opacity:.65">${sub}</span>`;
      b.addEventListener('mouseenter', () => { b.style.background = 'var(--hover,rgba(0,0,0,.06))'; });
      b.addEventListener('mouseleave', () => { b.style.background = 'none'; });
      b.addEventListener('mousedown', (e) => e.preventDefault());
      b.addEventListener('click', (e) => { e.stopPropagation(); close(); copyAnswer(getMd(), getEl(), how).then((ok) => flash(flashBtn, ok)); });
      return b;
    };
    box.append(item('Copy as text', 'Equations as σⱼ, 10⁻¹⁷: for speaker notes, email', 'text'),
      item('Copy as Markdown', 'With LaTeX, as the AI wrote it', 'markdown'),
      item('Copy for Word', 'Real equations and figures in Word', 'word'));
    document.body.append(box);
    document.addEventListener('mousedown', away, true);
    document.addEventListener('keydown', esc, true);
    box.addEventListener('keydown', (e) => {
      const its = [...box.querySelectorAll('.rb-copy-item')], k = its.indexOf(document.activeElement);
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); its[(k + (e.key === 'ArrowDown' ? 1 : its.length - 1)) % its.length].focus(); }
    });
    box.querySelector('.rb-copy-item').focus();
    return box;
  }

  /** A labelled Copy button for a whole answer (getText() is its Markdown), with a ⌄ for the other ways to copy.
   *  Copy gives readable text (math as Unicode) unless Settings › Creations › Copying says LaTeX. */
  function button(getText, { title = 'Copy this answer (equations as readable text)', cls = '' } = {}) {
    const wrap = document.createElement('span');
    wrap.className = 'rb-copy-split';
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'rb-copy' + (cls ? ' ' + cls : '');
    b.title = title;
    b.setAttribute('aria-label', 'Copy');
    b.innerHTML = ICON + '<span>Copy</span>';
    b.addEventListener('mousedown', (e) => e.preventDefault());
    b.addEventListener('click', (e) => { e.stopPropagation(); copyAnswer(getText(), answerOf(b)).then((ok) => flash(b, ok)); });
    const more = document.createElement('button');
    more.type = 'button';
    more.className = 'rb-copy-more';
    more.title = 'More ways to copy: Markdown with LaTeX, or for Word';
    more.setAttribute('aria-label', 'More ways to copy');
    more.setAttribute('aria-haspopup', 'menu');
    more.innerHTML = CHEV;
    more.addEventListener('mousedown', (e) => e.preventDefault());
    more.addEventListener('click', (e) => { e.stopPropagation(); menu(more, getText, () => answerOf(b), b); });
    wrap.append(b, more);
    return wrap;
  }

  window.RBCopy = { copy, button, codeOf, flash, copyAnswer, menu, answerOf };
})();
