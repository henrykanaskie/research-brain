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

  const { el, addCSS } = window.RB.dom;

  addCSS(`
  .pd-field { display: block; width: 100%; box-sizing: border-box; height: 32px; margin-top: 12px; padding: 0 9px;
    font: 14px var(--sans); color: var(--ink); background: var(--ground); border: 1px solid var(--rule); border-radius: var(--r); }
  .pd-field:focus { outline: none; border-color: var(--ink-2); }`);

  let n = 0;
  function promptDialog(title, { text = '', value = '', okLabel = 'OK', placeholder = '' } = {}) {
    return new Promise((resolve) => {
      const id = `pd-${++n}`;
      const input = el('input', { type: 'text', class: 'pd-field', placeholder, spellcheck: 'false', 'aria-labelledby': `${id}-title`, 'aria-describedby': text ? `${id}-text` : null });
      input.value = String(value || '');
      const wrap = el('div', { class: 'modal rb-prompt', onmousedown: (e) => { if (e.target === wrap) done(null); } },
        el('div', { class: 'modal-card', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': `${id}-title` },
          el('div', { class: 'modal-title', id: `${id}-title`, text: title }),
          text ? el('div', { class: 'modal-text', id: `${id}-text`, text }) : null, input,
          el('div', { class: 'modal-actions' },
            el('button', { type: 'button', class: 'btn', text: 'Cancel', onclick: () => done(null) }),
            el('button', { type: 'button', class: 'btn btn-primary', text: okLabel, onclick: () => done(input.value) }))));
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
      document.body.appendChild(wrap);
      setTimeout(() => { input.focus(); input.select(); }, 0);
    });
  }
  rb.promptDialog = promptDialog;
})();
