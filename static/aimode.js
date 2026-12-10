/* research brain: what the AI may do. One choice for the whole app, secure or normal (app/agents/policy.py).
 *
 * Secure (the default): the AI only writes text, as it always has here.
 * Normal: the same, and an AI that has its own web search may use it while the globe is on (today: Antigravity).
 *
 * This file draws the choice in Settings, AI agent (settings.js asks for settingsSection), asks before switching
 * to normal (the app's own confirm dialog, which starts on Cancel), switches back to secure at once, and shows a
 * "Normal mode" chip by the globe in the chat box while the mode is normal.
 * Endpoints: GET and PUT /api/agents/mode (see API.md). Nothing else changes the mode.
 */
(() => {
  'use strict';
  const rb = () => window.__rb || null;
  const state = { mode: 'secure', adds: [] };

  const TEXT = {
    secure: ['Secure (recommended)',
      'The AI only writes text. It cannot open, change or send your files, run programs or use add-ons. It searches the web only where the app can check its tools first (Claude Code). For other AIs the app searches published papers.'],
    normal: ['Normal',
      'The same, and an AI with its own web search may use it when you turn on the globe (now: Antigravity). The app cannot check its tools first, so it watches each step and stops the answer if the AI tries anything but a web search.'],
  };
  const CONFIRM_TITLE = 'Switch to normal mode?';
  const CONFIRM_TEXT = 'What changes: with the globe on, Antigravity may search the web itself with Google search. The words it searches for go to Google, the company that already gets your question.\n\n'
    + 'The app cannot check Antigravity’s tools before it starts. It watches each step and stops the answer if the AI tries anything but a web search.\n\n'
    + 'What stays the same: no AI can open, change or send your files, run programs, open a web address, use add-ons or start other agents. Private notes are never sent to an AI on the internet. Every other AI works as before.\n\n'
    + 'You can switch back to secure at any time, here in Settings.';

  const css = document.createElement('style');
  css.textContent = `
  .ai-mode { margin-top: 14px; }
  .ai-mode .ls-check { align-items: flex-start; }
  .ai-mode .am-name { font-weight: 600; color: var(--ink); }
  .ai-mode .am-what { display: block; color: var(--ink-2); font-size: 12.5px; line-height: 1.5; margin-top: 1px; }
  .ai-mode-row { display: flex; padding: 0 0 3px; }
  .ai-mode-row[hidden] { display: none; }
  .ai-mode-chip { display: inline-flex; align-items: center; height: 18px; padding: 0 7px; border-radius: 999px;
    font: 500 11px/1 var(--sans); white-space: nowrap; cursor: default; flex: none;
    color: var(--machine, #2f5d8a); border: 1px solid color-mix(in srgb, var(--machine, #2f5d8a) 45%, transparent);
    background: color-mix(in srgb, var(--machine, #2f5d8a) 8%, transparent); }
  .ai-mode-chip.idle { color: var(--ink-2); border-color: var(--rule); background: none; }
  `;
  document.head.append(css);

  async function call(method, body) {
    const app = rb();
    if (app && app.api) return app.api(method, '/api/agents/mode', body);
    const res = await fetch('/api/agents/mode', body ? { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { method });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `The request failed (${res.status})`);
    return data;
  }

  function take(d) {
    state.mode = d && d.mode === 'normal' ? 'normal' : 'secure';   // anything else is the locked mode
    state.adds = (d && Array.isArray(d.normal_adds)) ? d.normal_adds : [];
    paintChip();
    window.dispatchEvent(new CustomEvent('rb:ai-mode', { detail: { mode: state.mode } }));
  }

  // ---------------------------------------------------------------- the chip by the globe
  // In a row of its own just above the globe, not in the bar: the bar folds its buttons away when it runs out of
  // room (static/chatui.js fitBar), and a chip in it would cost the globe its place in a narrow chat.
  let chip = null, row = null;
  function paintChip() {
    const globe = document.getElementById('btn-chat-web');
    const bar = globe && globe.closest('.cmp-bar');
    if (!globe || !bar) return;
    if (!chip) {
      row = document.createElement('div');
      row.className = 'ai-mode-row';
      chip = document.createElement('span');
      chip.id = 'chat-mode-chip'; chip.className = 'ai-mode-chip'; chip.textContent = 'Normal mode';
      chip.setAttribute('role', 'note');
      row.append(chip);
    }
    if (row.nextElementSibling !== bar) bar.insertAdjacentElement('beforebegin', row);
    const on = globe.classList.contains('on') || globe.getAttribute('aria-pressed') === 'true';
    row.hidden = state.mode !== 'normal' || globe.hidden;
    if (!row.hidden) {  // above the globe where it shows; at the bar's left edge while it is folded behind "+"
      const folded = getComputedStyle(globe).visibility === 'hidden';
      const x = folded ? 0 : globe.getBoundingClientRect().left - bar.getBoundingClientRect().left;
      const at = Math.max(0, Math.min(Math.round(x), Math.max(0, bar.clientWidth - chip.offsetWidth)));
      if (chip.style.marginLeft !== at + 'px') chip.style.marginLeft = at + 'px';
    }
    chip.classList.toggle('idle', !on);
    chip.title = on
      ? 'Normal mode: for this answer an AI with its own web search (now: Antigravity) may search the web. Nothing else is allowed. Change it in Settings › AI agent.'
      : 'Normal mode: when you turn on the globe, an AI with its own web search (now: Antigravity) may search the web. Change it in Settings › AI agent.';
  }
  function watchGlobe() {
    const globe = document.getElementById('btn-chat-web');
    if (!globe) return false;
    new MutationObserver(paintChip).observe(globe, { attributes: true, attributeFilter: ['hidden', 'class', 'aria-pressed'] });
    const bar = globe.closest('.cmp-bar');
    if (bar) {
      new MutationObserver(paintChip).observe(bar, { attributes: true, attributeFilter: ['class'] });
      if (window.ResizeObserver) new ResizeObserver(paintChip).observe(bar);
    }
    paintChip();
    return true;
  }
  if (!watchGlobe()) {  // the chat box is built by another file (static/chatscope.js): wait for its globe
    const mo = new MutationObserver(() => { if (watchGlobe()) mo.disconnect(); });
    mo.observe(document.documentElement, { childList: true, subtree: true });
  }

  // ---------------------------------------------------------------- Settings, AI agent
  function settingsSection(say) {
    const tell = typeof say === 'function' ? say : () => {};
    const box = document.createElement('div');
    box.className = 'ai-mode'; box.id = 'ls-ai-mode';
    const head = document.createElement('div');
    head.className = 'ls-h'; head.textContent = 'What the AI may do';
    box.append(head);
    const radios = {};
    for (const m of ['secure', 'normal']) {
      const label = document.createElement('label');
      label.className = 'ls-check';
      const input = document.createElement('input');
      input.type = 'radio'; input.name = 'rb-ai-mode'; input.value = m;
      const words = document.createElement('span');
      const name = document.createElement('span');
      name.className = 'am-name'; name.textContent = TEXT[m][0];
      const what = document.createElement('span');
      what.className = 'am-what'; what.textContent = TEXT[m][1];
      words.append(name, what);
      label.append(input, words);
      box.append(label);
      radios[m] = input;
    }
    const show = () => { radios.secure.checked = state.mode !== 'normal'; radios.normal.checked = state.mode === 'normal'; };
    const set = async (mode) => {
      try { take(await call('PUT', { mode })); tell(mode === 'normal' ? 'Normal mode is on.' : 'Secure mode is on.'); }
      catch (e) { tell(`Could not change the mode. ${e.message}`, true); }
      show();
    };
    radios.secure.addEventListener('change', () => { if (radios.secure.checked && state.mode !== 'secure') set('secure'); });
    radios.normal.addEventListener('change', async () => {
      if (!radios.normal.checked || state.mode === 'normal') return;
      show();  // stays on secure until you say yes
      const app = rb();
      const ok = app && app.confirmDialog
        ? await app.confirmDialog(CONFIRM_TITLE, CONFIRM_TEXT, 'Switch to normal mode', '', { danger: false })
        : false;
      if (ok === true) await set('normal'); else show();
    });
    show();
    call('GET').then((d) => { take(d); show(); }).catch(() => show());
    return box;
  }

  call('GET').then(take).catch(() => {});
  window.__rbAiMode = { settingsSection, get mode() { return state.mode; }, refresh: () => call('GET').then(take) };
})();
