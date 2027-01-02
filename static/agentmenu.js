/* research brain: the AI agent pill in the top bar.
 * The pill shows the active agent (and model) with a green or red dot. Clicking it opens a menu to
 * switch agent and model right there; the same choices are in Library settings.
 */
(() => {
  const { el, addCSS, call: api, toast } = window.RBDom;
  const C = window.RB && window.RB.commands;
  const pill = document.getElementById('status');
  if (!pill) return;

  addCSS(`
  #status { cursor: pointer; border-radius: 999px; padding: 4px 10px 4px 8px; border: 1px solid transparent; }
  #status:hover, #status[aria-expanded="true"] { border-color: var(--rule); background: var(--sheet); }
  #status .st-model { color: var(--ink-3); margin-left: 4px; }
  .agent-menu { position: fixed; z-index: 60; width: 300px; background: var(--sheet); border: 1px solid var(--rule);
    border-radius: 6px; padding: 6px; box-shadow: 0 12px 32px -12px color-mix(in srgb, var(--ink) 22%, transparent);
    font: 13px/1.35 var(--sans); color: var(--ink);
    max-height: calc(100vh - var(--topbar-h) - 16px); overflow-y: auto; overscroll-behavior: contain; }  /* a short window: it scrolls, never runs off the bottom */
  .agent-menu h4 { margin: 8px 8px 4px; font: italic 500 14px var(--display); color: var(--ink-2); }
  .agent-menu button.am-row { display: flex; align-items: center; gap: 8px; width: 100%; text-align: left; border: 0;
    background: none; padding: 6px 8px; border-radius: 3px; color: var(--ink); font: inherit; cursor: pointer; }
  .agent-menu button.am-row:hover, .agent-menu button.am-row:focus-visible { background: var(--ground); outline: none; }
  .agent-menu button.am-row[disabled] { color: var(--ink-3); cursor: default; }
  .agent-menu button.am-row[disabled]:hover { background: none; }
  .agent-menu .am-dot { width: 6px; height: 6px; border-radius: 50%; flex: none; background: var(--red); }
  .agent-menu .am-dot.on { background: var(--moss); }
  .agent-menu .am-check { margin-left: auto; color: var(--ink-2); }
  .agent-menu button.am-row[aria-checked="true"] { font-weight: 600; background: color-mix(in srgb, var(--ink) 6%, transparent); }
  .agent-menu button.am-row[aria-checked="true"] .am-check { color: var(--ink); }
  .agent-menu .am-sub { color: var(--ink-3); font-size: 12px; }
  .agent-menu .am-sep { border-top: 1px solid var(--rule); margin: 6px 4px; }
  `);

  let menu = null, data = null;
  pill.setAttribute('role', 'button');
  pill.setAttribute('aria-haspopup', 'menu');
  pill.setAttribute('aria-expanded', 'false');


  async function choose(id, model) {
    close();
    const prevActive = data ? data.active : null;
    const target = data && (data.agents || []).find((a) => a.id === id);
    const prevModel = target ? target.model : undefined;
    if (data) {
      data.active = id;
      if (target && model !== undefined) target.model = model;
    }
    try {
      const res = await api('PUT', '/api/agents/active', model === undefined ? { id } : { id, model });
      if (data && res && res.agent) {
        const idx = (data.agents || []).findIndex((a) => a.id === res.agent.id);
        if (idx >= 0) data.agents[idx] = res.agent;
      }
      if (window.__rb && window.__rb.loadStatus) await window.__rb.loadStatus();
    } catch (e) {
      if (data) {
        data.active = prevActive;
        if (target && model !== undefined) target.model = prevModel;
      }
      toast(`Couldn't switch: ${e.message}`, 'error');
    }
  }

  function render() {
    const kids = [el('h4', { text: 'AI agent' })];
    for (const a of data.agents) {
      const det = a.detection || {};
      const ok = det.available && det.signed_in !== false;
      const ver = (String(det.version || '').match(/\d+(?:\.\d+)+/) || [''])[0];
      const sub = !det.available ? 'not found' : det.signed_in === false ? 'signed out' : ver;
      kids.push(el('button', { class: 'am-row', type: 'button', role: 'menuitemradio', 'aria-checked': String(a.id === data.active),
        disabled: !det.available, title: det.note || a.cost_note || '', onclick: () => choose(a.id) },
        el('span', { class: 'am-dot' + (ok ? ' on' : '') }), el('span', { text: a.name }),
        sub ? el('span', { class: 'am-sub', text: sub }) : null,
        a.id === data.active ? el('span', { class: 'am-check', text: '✓' }) : null));
    }
    kids.push(el('div', { class: 'am-sep' }), el('button', { class: 'am-row', type: 'button', text: 'Library settings…',
      onclick: () => { close(); if (C && C.run) C.run('library.settings'); } }));
    menu.replaceChildren(...kids);
  }

  // detection runs each CLI's --version, which takes a few seconds; fetch it once in the background so
  // the menu opens instantly, and refresh it whenever the menu is opened
  let pending = null;
  const fetchAgents = () => (pending = pending || (window.__rbAgents ? window.__rbAgents() : api('GET', '/api/agents')).then((d) => { data = d; return d; }).finally(() => { pending = null; }));
  setTimeout(() => fetchAgents().catch(() => {}), 1500);

  async function open() {
    if (menu) return close();
    menu = el('div', { class: 'agent-menu', role: 'menu' }, el('div', { class: 'am-sub', text: 'Checking agents…', style: 'padding:8px' }));
    if (data) setTimeout(() => menu && render(), 0);
    document.body.append(menu);
    const r = pill.getBoundingClientRect();
    menu.style.top = `${r.bottom + 6}px`;
    menu.style.left = `${Math.max(8, Math.min(r.right - 300, window.innerWidth - 308))}px`;
    pill.setAttribute('aria-expanded', 'true');
    try { await fetchAgents(); if (menu) render(); }
    catch (e) { if (menu) menu.replaceChildren(el('div', { class: 'am-sub', text: `Couldn't list agents: ${e.message}`, style: 'padding:8px' })); }
  }
  function close() {
    if (!menu) return;
    menu.remove(); menu = null;
    pill.setAttribute('aria-expanded', 'false');
  }
  pill.addEventListener('click', open);
  pill.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } });
  document.addEventListener('mousedown', (e) => { if (menu && !menu.contains(e.target) && !pill.contains(e.target)) close(); });
  if (C && C.layer) C.layer({ id: 'agent-menu', order: 90, isOpen: () => !!menu, close });
  if (C && C.register) {
    C.register({ id: 'agent.menu', title: 'Switch AI agent or model', group: 'General',
      description: 'Opens the agent menu in the top bar to pick an agent and its model.',
      aliases: ['model', 'agent', 'claude', 'codex', 'antigravity', 'agy', 'gemini', 'ollama'], run: () => open() });
  }
})();
