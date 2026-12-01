/* research_brain — one-click copy (the app and the PDF viewer).
 *
 *   Code blocks   every fenced code block in an answer or a note (drawn by static/latex-editor.js, coloured by
 *                 static/vendor/highlight) has a header with its language and a Copy button: the code exactly
 *                 as written (tabs, blank lines and all), never the colouring around it.
 *   Answers       RBCopy.button(getText) makes the labelled "Copy" button under an answer (static/app.js,
 *                 research.js, viewer.html): one click copies the whole answer as Markdown.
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

  /** A labelled Copy button for a whole answer: getText() is what goes on the clipboard (its Markdown). */
  function button(getText, { title = 'Copy this answer (as Markdown)', cls = '' } = {}) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'rb-copy' + (cls ? ' ' + cls : '');
    b.title = title;
    b.setAttribute('aria-label', 'Copy');
    b.innerHTML = ICON + '<span>Copy</span>';
    b.addEventListener('mousedown', (e) => e.preventDefault());
    b.addEventListener('click', (e) => { e.stopPropagation(); copy(getText()).then((ok) => flash(b, ok)); });
    return b;
  }

  window.RBCopy = { copy, button, codeOf, flash };
})();
