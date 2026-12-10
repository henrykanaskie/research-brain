/* The app's own box for a question with a typed answer, in place of the computer's plain window.prompt: the same
 * card, title and buttons as the confirm dialog (static/app.js confirmDialog).
 *
 * window.__rb.promptDialog(title, { text, value, okLabel, placeholder }) -> Promise<string | null>
 *   resolves the typed text (trimmed of nothing: the caller decides), or null when cancelled.
 *   Enter in the field confirms (as window.prompt did: typing a name and pressing Enter is the point), Escape and a
 *   click outside cancel, and focus goes back to where it was.
 * Loaded after static/app.js. */
(function () {
  'use strict';
  const rb = window.__rb || (window.__rb = {});

  const css = document.createElement('style');
  css.textContent = `
  .pd-field { display: block; width: 100%; box-sizing: border-box; height: 32px; margin-top: 12px; padding: 0 9px;
    font: 14px var(--sans); color: var(--ink); background: var(--ground); border: 1px solid var(--rule); border-radius: var(--r); }
  .pd-field:focus { outline: none; border-color: var(--ink-2); }`;
  document.head.appendChild(css);

  let n = 0;
  function promptDialog(title, { text = '', value = '', okLabel = 'OK', placeholder = '' } = {}) {
    return new Promise((resolve) => {
      const id = `pd-${++n}`;
      const mk = (tag, props) => Object.assign(document.createElement(tag), props || {});
      const input = mk('input', { type: 'text', className: 'pd-field', value: String(value || ''), placeholder, spellcheck: false });
      input.setAttribute('aria-labelledby', `${id}-title`);
      const ok = mk('button', { type: 'button', className: 'btn btn-primary', textContent: okLabel });
      const cancel = mk('button', { type: 'button', className: 'btn', textContent: 'Cancel' });
      const card = mk('div', { className: 'modal-card' });
      card.setAttribute('role', 'dialog'); card.setAttribute('aria-modal', 'true'); card.setAttribute('aria-labelledby', `${id}-title`);
      card.append(mk('div', { className: 'modal-title', id: `${id}-title`, textContent: title }));
      if (text) { const p = mk('div', { className: 'modal-text', id: `${id}-text`, textContent: text }); card.append(p); input.setAttribute('aria-describedby', p.id); }
      const acts = mk('div', { className: 'modal-actions' }); acts.append(cancel, ok);
      card.append(input, acts);
      const wrap = mk('div', { className: 'modal rb-prompt' }); wrap.append(card);
      const prev = document.activeElement;
      const done = (v) => {
        document.removeEventListener('keydown', key, true);
        wrap.remove();
        if (prev && prev.focus && prev.isConnected) prev.focus();
        resolve(v);
      };
      // capture: this box is on top, so Escape closes it alone (not a panel or menu underneath)
      function key(e) {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(null); }
        else if (e.key === 'Enter' && !e.isComposing && e.target === input) { e.preventDefault(); e.stopPropagation(); done(input.value); }
      }
      document.addEventListener('keydown', key, true);
      ok.addEventListener('click', () => done(input.value));
      cancel.addEventListener('click', () => done(null));
      wrap.addEventListener('mousedown', (e) => { if (e.target === wrap) done(null); });
      document.body.appendChild(wrap);
      setTimeout(() => { input.focus(); input.select(); }, 0);
    });
  }
  rb.promptDialog = promptDialog;
})();
