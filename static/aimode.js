/* research brain: what the AI may do. One panel in Settings (Permissions), a preset or your own mix.
 *
 * By default the AI only writes text. Four things can be switched on, each kept where it always was on the server:
 *   web     the globe: Claude Code's own two web tools (privacy setting web_search, PUT /api/privacy/settings)
 *   own     Antigravity's own web search with the globe (the app's mode "normal", PUT /api/agents/mode,
 *           app/agents/policy.py); it only does anything with `web` on, so it is offered only then
 *   studio  Agent Video Studio: the AI's command-line tools in a scratch folder, sandboxed except Claude on Windows
 *           (PUT /api/video/studio/settings, app/agent_video.py)
 *   pagenet interactive pages may load libraries and data from the internet over https; they stay in their sealed
 *           frame (PUT /api/pages/settings, app/pages_api.py)
 * Barebones is none of them, Advanced all of them, Custom any mix: the preset is read off the switches, it
 * is not a setting of its own. Nothing here lets an AI open, change or send your files in a chat.
 *
 * This file draws the panel (settings.js asks for settingsSection), asks before Antigravity's own search or the
 * whole Advanced preset is switched on (the app's own confirm dialog, which starts on Cancel), switches things
 * off at once, and asks the first time you press the globe with web search off (askWeb), instead of sending
 * you to Settings.
 */
(() => {
  'use strict';
  const rb = () => window.__rb || null;
  const state = { mode: 'secure', web: false, studio: false, pagenet: false };
  const own = () => state.mode === 'normal';
  const preset = () => (!state.web && !own() && !state.studio && !state.pagenet ? 'barebones' : state.web && own() && state.studio && state.pagenet ? 'advanced' : 'custom');

  const PRESETS = {
    barebones: ['Barebones (recommended)',
      'Nothing below is on. The AI only writes text. It cannot open, change or send your files, run programs or use add-ons. With the globe on, research brain itself searches published papers.'],
    advanced: ['Advanced', 'Everything below is on.'],
    custom: ['Custom', 'Your own mix: tick what you want below.'],
  };
  const PERMS = {
    web: ['Web search with the globe',
      'When you turn on the globe by a question, Claude Code may search the web and open pages with its own two web tools, which the app checks on every run. For other AIs the app searches published papers. Private items never go along, and your own writing goes along with web search only after you confirm it once.'],
    own: ['Antigravity’s own Google search',
      'With the globe on, Antigravity searches the web itself. The app cannot check its tools first, so it watches each step and stops the answer if the AI tries anything but a web search. Needs web search with the globe.'],
    studio: ['Agent Video Studio',
      'In the Make menu: your AI’s command-line tools render a video inside a sandbox held to one temporary folder. They cannot reach your library or your other files, with two exceptions. Codex can read all of them, private notes too, and what it reads goes to OpenAI. On Windows, Claude Code has no sandbox: there its tools can read your files and reach the internet, the same as running Claude yourself. Each video starts only when you press Generate.'],
    pagenet: ['Creations may use the internet',
      'Figures, charts, diagrams and interactive pages your AI makes may load full libraries and data from the internet (Plotly, D3, Vega, Mermaid, Three.js, React, Tailwind, KaTeX) and use rich HTML/SVG or Python instead of the built-in minimal formats. They still run in a sealed frame: they cannot read your library, your files or this app. A creation could send what is written in it, which may quote your papers and notes, to a server on the internet.'],
  };
  const OWN_TITLE = 'Let Antigravity search the web itself?';
  const OWN_TEXT = 'What changes: with the globe on, Antigravity may search the web itself with Google search. The words it searches for go to Google, the company that already gets your question.\n\n'
    + 'The app cannot check Antigravity’s tools before it starts. It watches each step and stops the answer if the AI tries anything but a web search.\n\n'
    + 'What stays the same: no AI can open, change or send your files, run programs, open a web address, use add-ons or start other agents. Private notes are never sent to an AI on the internet. Every other AI works as before.\n\n'
    + 'You can switch it off at any time, here in Settings.';
  const NET_TITLE = 'Let creations use the internet?';
  const NET_TEXT = 'What changes: figures, charts, diagrams and interactive pages your AI makes may load libraries and data from the internet over a secure connection (Plotly, D3, Vega, Mermaid, React, Tailwind, KaTeX). Your AI is told it may prefer these full libraries over the built-in minimal formats.\n\n'
    + 'The risk: a creation is code your AI wrote. With this on, it could send what is written in it to a server on the internet. A creation about your papers may quote them.\n\n'
    + 'What stays the same: it runs in a sealed frame. It cannot read your library, your files, this app or anything else on this computer or your network.\n\n'
    + 'You can switch it off at any time, here in Settings.';
  const ADV_TITLE = 'Switch everything on?';
  const ADV_TEXT = 'Advanced turns on all four:\n\n'
    + '1. Web search with the globe. Claude Code may search the web and open pages when you turn on the globe by a question.\n\n'
    + '2. Antigravity’s own Google search. With the globe on, Antigravity searches the web itself. The app cannot check its tools first, so it watches each step and stops the answer if the AI tries anything but a web search.\n\n'
    + '3. Agent Video Studio. Your AI’s command-line tools render a video inside a sandbox held to one temporary folder. Two exceptions: on Windows, Claude Code has no sandbox and is not held to it; and Codex can read all your files, private notes too, and what it reads goes to OpenAI.\n\n'
    + '4. Creations may use the internet. Figures, charts, diagrams and interactive pages your AI makes may load libraries and data from the internet; they stay in a sealed frame, but could send what is written in them to a server on the internet.\n\n'
    + 'What stays the same: in a chat no AI can open, change or send your files, run programs or use add-ons, and private notes are never sent to an AI on the internet.\n\n'
    + 'You can switch any of them off at any time, here in Settings.';
  const WEB_TITLE = 'Let the AI search the web?';
  const WEB_TEXT = 'Web search is off. Turn it on and the globe by a question lets Claude Code search the web and open pages for that answer; for other AIs research brain searches published papers.\n\n'
    + 'Private items never go along, and your own writing goes along with web search only after you confirm it once.\n\n'
    + 'You can switch it off at any time in Settings, Permissions.';

  const css = document.createElement('style');
  css.textContent = `
  .ai-mode { margin-top: 14px; }
  .ai-mode .ls-check { align-items: flex-start; }
  .ai-mode .am-name { font-weight: 600; color: var(--ink); }
  .ai-mode .am-what { display: block; color: var(--ink-2); font-size: 12.5px; line-height: 1.5; margin-top: 1px; }
  .ai-mode .am-perms { margin: 10px 0 0 2px; padding: 8px 10px 4px; border: 1px solid var(--rule); border-radius: var(--r-sm, 6px);
    background: color-mix(in srgb, var(--ink) 2.5%, var(--sheet)); }
  .ai-mode .am-perms-h { font: 600 10.5px/1.2 var(--sans); text-transform: uppercase; letter-spacing: .04em; color: var(--ink-3); margin: 0 0 4px; }
  .ai-mode .am-perms label.off { opacity: .55; }
  .ai-mode-row { display: flex; padding: 0 0 3px; }
  .ai-mode-row[hidden] { display: none; }
  .ai-mode-chip { display: inline-flex; align-items: center; height: 18px; padding: 0 7px; border-radius: 999px;
    font: 500 11px/1 var(--sans); white-space: nowrap; cursor: default; flex: none;
    color: var(--machine, #2f5d8a); border: 1px solid color-mix(in srgb, var(--machine, #2f5d8a) 45%, transparent);
    background: color-mix(in srgb, var(--machine, #2f5d8a) 8%, transparent); }
  .ai-mode-chip.idle { color: var(--ink-2); border-color: var(--rule); background: none; }
  `;
  document.head.append(css);

  async function call(method, path, body) {
    const app = rb();
    if (app && app.api) return app.api(method, path, body);
    const res = await fetch(path, body ? { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { method });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `The request failed (${res.status})`);
    return data;
  }
  const said = () => { paintChip(); for (const fn of painters) fn(); };
  const painters = new Set();   // open Settings panels, repainted when a switch changes anywhere

  function take(d) {
    state.mode = d && d.mode === 'normal' ? 'normal' : 'secure';   // anything else is the locked mode
    said();
    window.dispatchEvent(new CustomEvent('rb:ai-mode', { detail: { mode: state.mode } }));
  }
  function takePrivacy(settings, tell) {
    state.web = !!(settings && settings.web_search);
    said();
    if (tell) window.dispatchEvent(new CustomEvent('rb:privacy-settings', { detail: settings }));   // the globe (static/app.js)
  }
  const takeStudio = (d) => { state.studio = !!(d && d.enabled); state.agent = (d && d.active_agent) || ''; said(); };
  const takePages = (d) => { state.pagenet = !!(d && d.internet); said(); window.dispatchEvent(new CustomEvent('rb:page-settings', { detail: { internet: state.pagenet } })); };
  window.addEventListener('rb:privacy-settings', (e) => { state.web = !!(e.detail && e.detail.web_search); said(); });
  window.addEventListener('rb:video-studio', (e) => { state.studio = !!(e.detail && e.detail.enabled); said(); });

  async function load() {
    await Promise.all([
      call('GET', '/api/agents/mode').then(take).catch(() => {}),
      call('GET', '/api/privacy').then((d) => takePrivacy(d && d.settings)).catch(() => {}),
      call('GET', '/api/video/studio/status').then(takeStudio).catch(() => {}),
      call('GET', '/api/pages/settings').then(takePages).catch(() => {}),
    ]);
  }
  // each switch is saved where it lives; switching web search off takes Antigravity's own search with it
  const setOwn = async (on) => take(await call('PUT', '/api/agents/mode', { mode: on ? 'normal' : 'secure' }));
  const setStudio = async (on) => takeStudio(await call('PUT', '/api/video/studio/settings', { enabled: !!on, agent: state.agent || '' }));
  const setPageNet = async (on) => takePages(await call('PUT', '/api/pages/settings', { internet: !!on }));
  async function setWeb(on) {
    if (!on && own()) await setOwn(false);
    const d = await call('PUT', '/api/privacy/settings', { web_search: !!on });
    takePrivacy(d && d.settings, true);
  }
  const askFirst = async (title, text, ok) => {
    const app = rb();
    return !!(app && app.confirmDialog) && (await app.confirmDialog(title, text, ok, '', { danger: false })) === true;
  };
  /** The globe was pressed with web search off: ask, and switch it on for a yes. True when it is on afterwards. */
  async function askWeb() {
    if (state.web) return true;
    if (!(await askFirst(WEB_TITLE, WEB_TEXT, 'Turn on web search'))) return false;
    try { await setWeb(true); } catch (e) { const t = rb() && rb().toast; if (t) t(`Could not turn on web search. ${e.message}`, 'error'); return false; }
    return state.web;
  }

  // ---------------------------------------------------------------- the chip by the globe
  // In a row of its own just above the globe, not in the bar: the bar folds its buttons away when it runs out of
  // room (static/chatui.js fitBar), and a chip in it would cost the globe its place in a narrow chat.
  let chip = null, row = null;
  function paintChip() {
    const globe = document.getElementById('btn-chat-web');
    if (!globe) return;
    if (row) row.hidden = true;
    const on = globe.classList.contains('on') || globe.getAttribute('aria-pressed') === 'true';
    if (state.mode === 'normal') {
      globe.title = on
        ? 'Web search on: an AI with its own web search may search the web for this answer. Change in Settings › Permissions.'
        : 'Search the web for this answer. Change in Settings › Permissions.';
    }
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

  // ---------------------------------------------------------------- Settings, Permissions
  function settingsSection(say) {
    const tell = typeof say === 'function' ? say : () => {};
    const mk = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const box = mk('section', 'ls-sec ai-mode'); box.id = 'ls-ai-mode';
    box.append(mk('div', 'ls-h', 'What the AI may do'),
      mk('p', 'ls-p', 'By default the AI only writes text. In a chat it can never open, change or send your files, run programs or use add-ons, whatever you choose here. Pick a preset, or tick what you want.'));
    const row = (input, [name, what]) => {
      const label = mk('label', 'ls-check');
      const words = mk('span');
      words.append(mk('span', 'am-name', name), mk('span', 'am-what', what));
      label.append(input, words);
      return label;
    };
    const radios = {}, checks = {}, labels = {};
    for (const p of ['barebones', 'advanced', 'custom']) {
      const input = mk('input'); input.type = 'radio'; input.name = 'rb-ai-preset'; input.value = p;
      radios[p] = input;
      box.append(row(input, PRESETS[p]));
    }
    const perms = mk('div', 'am-perms');
    perms.append(mk('div', 'am-perms-h', 'What is switched on'));
    for (const k of ['web', 'own', 'studio', 'pagenet']) {
      const input = mk('input'); input.type = 'checkbox'; input.id = `am-${k}`;
      checks[k] = input;
      labels[k] = row(input, PERMS[k]);
      perms.append(labels[k]);
    }
    box.append(perms);
    let picked = '';   // "custom", from choosing Custom itself while the switches still match a preset; a switch ends it
    const show = () => {
      const p = preset();
      const shown = picked === 'custom' ? 'custom' : p;
      for (const k of Object.keys(radios)) radios[k].checked = k === shown;
      checks.web.checked = state.web; checks.own.checked = own(); checks.studio.checked = state.studio; checks.pagenet.checked = state.pagenet;
      checks.own.disabled = !state.web && !own();   // nothing to search with until the globe may be used
      labels.own.classList.toggle('off', checks.own.disabled);
    };
    // one change after another: a switch's save still on its way when Barebones turned everything off could land
    // after it and leave that switch on
    let queue = Promise.resolve();
    const run = (fn, done) => {
      queue = queue.then(async () => {
        try { await fn(); if (done) tell(done); } catch (e) { tell(`Could not change it. ${e.message}`, true); }
        show();
      });
      return queue;
    };
    radios.barebones.addEventListener('change', () => { picked = ''; run(async () => { await setWeb(false); if (own()) await setOwn(false); await setStudio(false); await setPageNet(false); }, 'Barebones: the AI only writes text.'); });
    radios.advanced.addEventListener('change', async () => {
      picked = ''; show();   // stays as it was until you say yes
      if (!(await askFirst(ADV_TITLE, ADV_TEXT, 'Switch everything on'))) return;
      run(async () => { await setWeb(true); await setOwn(true); await setStudio(true); await setPageNet(true); }, 'Advanced: web search, Antigravity’s own search, Agent Video Studio and creations on the internet are on.');
    });
    radios.custom.addEventListener('change', () => { picked = 'custom'; show(); checks.web.focus(); });
    checks.web.addEventListener('change', () => { picked = ''; run(() => setWeb(checks.web.checked),
      checks.web.checked ? 'The AI may search the web when you turn on the globe by a question.' : 'The AI doesn’t search the web.'); });
    checks.own.addEventListener('change', async () => {
      picked = '';
      if (!checks.own.checked) { run(() => setOwn(false), 'Antigravity uses research brain’s paper search again.'); return; }
      show();   // stays off until you say yes
      if (await askFirst(OWN_TITLE, OWN_TEXT, 'Let it search')) run(() => setOwn(true), 'Antigravity may search the web itself with the globe on.');
    });
    checks.studio.addEventListener('change', () => { picked = ''; run(() => setStudio(checks.studio.checked),
      checks.studio.checked ? 'Agent Video Studio is on (Make menu).' : 'Agent Video Studio is off.'); });
    checks.pagenet.addEventListener('change', async () => {
      picked = '';
      if (!checks.pagenet.checked) { run(() => setPageNet(false), 'Creations load nothing from the internet.'); return; }
      show();   // stays off until you say yes
      if (await askFirst(NET_TITLE, NET_TEXT, 'Let creations use the internet')) run(() => setPageNet(true), 'Creations may load libraries and data from the internet.');
    });
    painters.add(show);
    new MutationObserver(() => { if (!box.isConnected) { painters.delete(show); } }).observe(document.body, { childList: true });
    show();
    load().then(show);
    return box;
  }

  load();
  window.__rbAiMode = { settingsSection, askWeb, get mode() { return state.mode; }, get preset() { return preset(); },
    get on() { return { web: state.web, own: own(), studio: state.studio, pagenet: state.pagenet }; }, refresh: load };
})();
