/* research brain: model & effort picker inside the chat composer bar (like Claude Desktop / Antigravity).
 *
 * Sits in .cmp-right right beside the answer mode picker (Research/Quick). Shows the active model (and effort
 * when supported), persists any selection to PUT /api/agents/active and PUT /api/ai-usage so future chats remember
 * it until changed, and keeps the top-bar brand dropdown focused on switching AI providers.
 */
(() => {
  'use strict';

  const CSS = `
  .cmp-model-wrap { position: relative; display: inline-flex; }
  .cmp-model-btn { all: unset; box-sizing: border-box; cursor: pointer; display: inline-flex; align-items: center; gap: 4px;
    height: 30px; padding: 0 7px 0 8px; border-radius: 8px; font: 500 12px/1 var(--sans);
    color: var(--ink-2); white-space: nowrap; transition: background-color .15s, color .15s; }
  .cmp-model-btn:hover, .cmp-model-btn[aria-expanded="true"] { background: color-mix(in srgb, var(--ink) 7%, transparent); color: var(--ink); }
  .cmp-model-btn:focus-visible { outline: 2px solid var(--ink); outline-offset: -2px; }
  .cmp-model-ico { display: none; flex: none; }
  .cmp-model-lbl { white-space: nowrap; }
  .cmp-model-btn .cmp-chev { flex: none; color: var(--ink-3); transition: transform .15s ease-out; }
  .cmp-model-btn[aria-expanded="true"] .cmp-chev { transform: rotate(180deg); }
  .chat-v2 .cmp-bar:not(.cmp-roomy) .cmp-model-btn { width: 28px; min-width: 28px; height: 28px; padding: 0; justify-content: center; }
  .chat-v2 .cmp-bar:not(.cmp-roomy) .cmp-model-lbl,
  .chat-v2 .cmp-bar:not(.cmp-roomy) .cmp-model-btn .cmp-chev { display: none; }
  .chat-v2 .cmp-bar:not(.cmp-roomy) .cmp-model-ico { display: block; }
  /* the narrowest chat (static/chatui.js fitBar .cmp-min): the picker folds behind "+", kept in place unseen so its
     menu still opens above the bar */
  .chat-v2 .cmp-bar.cmp-min .cmp-model-wrap { position: absolute !important; right: 0; top: 0; }
  .chat-v2 .cmp-bar.cmp-min .cmp-model-btn { visibility: hidden; pointer-events: none; }
  .cmp-model-menu { position: absolute; right: 0; bottom: calc(100% + 6px); z-index: 70; width: 280px;
    max-width: calc(100vw - 24px); max-height: min(420px, calc(100vh - 140px)); overflow-y: auto;
    overscroll-behavior: contain; background: var(--sheet); border: 1px solid var(--rule); border-radius: 10px;
    padding: 6px; box-shadow: 0 12px 32px -10px color-mix(in srgb, var(--ink) 26%, transparent);
    font: 13px/1.35 var(--sans); color: var(--ink); }
  .cmp-model-h { margin: 6px 8px 4px; font: 600 11px/1.2 var(--sans); text-transform: uppercase; letter-spacing: .04em; color: var(--ink-3); }
  .cmp-model-row { display: flex; align-items: center; gap: 8px; width: 100%; text-align: left; border: 0;
    background: none; padding: 6px 8px; border-radius: 6px; color: var(--ink); font: inherit; cursor: pointer; }
  .cmp-model-row:hover, .cmp-model-row:focus-visible { background: var(--ground); outline: none; }
  .cmp-model-row[aria-checked="true"] { font-weight: 600; background: color-mix(in srgb, var(--ink) 7%, transparent); }
  .cmp-model-chk { margin-left: auto; color: var(--ink-2); font-size: 12px; }
  .cmp-model-sep { border-top: 1px solid var(--rule); margin: 6px 4px; }
  .cmp-effort-seg { display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px; padding: 4px 4px 2px; }
  .cmp-effort-btn { all: unset; cursor: pointer; text-align: center; padding: 6px 4px; border-radius: 6px;
    font: 500 12px/1.2 var(--sans); color: var(--ink-2); border: 1px solid var(--rule); background: var(--sheet);
    transition: background .12s, color .12s, border-color .12s; }
  .cmp-effort-btn:hover { color: var(--ink); background: var(--ground); }
  .cmp-effort-btn[aria-pressed="true"] { color: var(--ink); background: color-mix(in srgb, var(--ochre, var(--red)) 15%, var(--sheet));
    border-color: color-mix(in srgb, var(--ink) 28%, var(--rule)); font-weight: 600; }
  .cmp-model-other { display: flex; gap: 6px; padding: 4px 6px 4px; }
  .cmp-model-other input { flex: 1; height: 28px; border: 1px solid var(--rule); border-radius: 6px;
    background: var(--ground); color: var(--ink); padding: 0 8px; font: 12.5px var(--sans); }
  `;
  const st = document.createElement('style');
  st.textContent = CSS;
  document.head.appendChild(st);

  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === 'class') n.className = v;
      else if (k === 'text') n.textContent = v;
      else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? '' : String(v));
    }
    for (const c of kids.flat()) if (c != null) n.append(c);
    return n;
  };

  const api = async (method, path, body) => {
    const r = await fetch(path, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || `HTTP ${r.status}`);
    return d;
  };
  const toast = (m, k) => (window.__rb && window.__rb.toast ? window.__rb.toast(m, k) : null);

  let agentsData = null;
  let depth = 'standard';
  let wrap = null, btn = null, lbl = null, menu = null;

  const DEPTHS = [
    { id: 'fast', label: 'Low', short: 'Low', title: 'Fast answers (low thinking effort)' },
    { id: 'standard', label: 'Medium', short: 'Med', title: 'Balanced answers (medium thinking effort)' },
    { id: 'deep', label: 'High', short: 'High', title: 'Thorough answers (higher thinking effort)' },
  ];

  function shortModel(m) {
    if (!m) return 'Auto';
    let s = String(m).trim();
    s = s.replace(/^gemini-[0-9.]+-/, '').replace(/^claude-/, '');
    s = s.replace(/-medium$/i, ' · Med').replace(/-high$/i, ' · High').replace(/-xhigh$/i, ' · XHigh').replace(/-low$/i, ' · Low');
    return s.charAt(0).toUpperCase() + s.slice(1);
  }

  function activeAgent() {
    if (!agentsData || !Array.isArray(agentsData.agents)) return null;
    return agentsData.agents.find((a) => a.id === agentsData.active) || null;
  }

  function updateLabel() {
    if (!lbl || !btn) return;
    const act = activeAgent();
    if (!act) {
      lbl.textContent = 'Model';
      btn.title = 'Choose AI model and effort';
      return;
    }
    const m = act.model || '';
    const dObj = DEPTHS.find((d) => d.id === depth) || DEPTHS[1];
    const showEffort = act.id === 'claude';
    const base = shortModel(m);
    const nonDefaultEffort = showEffort && depth !== 'standard';
    lbl.textContent = nonDefaultEffort ? `${base} · ${dObj.short}` : base;
    btn.title = `${act.name}: ${m || 'Default (auto)'}${showEffort ? ` (${dObj.label} effort)` : ''}. Remembered for future chats.`;
    btn.setAttribute('aria-label', `Model: ${lbl.textContent}`);
  }

  async function loadData(force = false) {
    try {
      const [ag, bg] = await Promise.all([
        (!agentsData || force) ? (window.__rbAgents ? window.__rbAgents(force === true) : api('GET', '/api/agents')).catch(() => agentsData) : Promise.resolve(agentsData),
        api('GET', '/api/ai-usage').catch(() => null),
      ]);
      if (ag) agentsData = ag;
      if (bg && bg.answer_depth) depth = bg.answer_depth;
    } finally {
      updateLabel();
      if (menu && !menu.hidden && !window.RB.later(menu, fillMenu)) fillMenu();  // (not under the name of a model you are typing)
    }
  }

  async function selectModel(id, model) {
    const act = activeAgent();
    if (act && act.id === id) act.model = model;
    updateLabel();
    closeMenu();
    try {
      const res = await api('PUT', '/api/agents/active', { id, model });
      if (agentsData && res && res.agent) {
        const idx = (agentsData.agents || []).findIndex((a) => a.id === res.agent.id);
        if (idx >= 0) agentsData.agents[idx] = res.agent;
      }
      updateLabel();
      if (window.__rb && window.__rb.loadStatus) await window.__rb.loadStatus();
    } catch (e) {
      toast(`Could not switch model: ${e.message}`, 'error');
      loadData(true);
    }
  }

  async function selectDepth(nextDepth) {
    depth = nextDepth;
    updateLabel();
    if (menu && !menu.hidden) fillMenu();
    try {
      await api('PUT', '/api/ai-usage', { answer_depth: nextDepth });
    } catch (e) {
      toast(`Could not update effort: ${e.message}`, 'error');
    }
  }

  function fillMenu() {
    if (!menu) return;
    const act = activeAgent();
    const kids = [];
    if (!act) {
      kids.push(el('div', { class: 'cmp-model-h', text: 'Loading models…' }));
      menu.replaceChildren(...kids);
      return;
    }
    kids.push(el('div', { class: 'cmp-model-h', text: `Model · ${act.name}` }));
    const cur = act.model || '';
    const opts = [''].concat(act.models || []);
    if (cur && !opts.includes(cur)) opts.push(cur);
    for (const m of opts) {
      kids.push(el('button', {
        type: 'button', class: 'cmp-model-row', role: 'menuitemradio',
        'aria-checked': String(m === cur),
        onclick: () => selectModel(act.id, m),
      },
        el('span', { text: m || 'Default (auto)' }),
        m === cur ? el('span', { class: 'cmp-model-chk', text: '✓' }) : null));
    }
    if (act.kind !== 'local-server') {
      const inp = el('input', {
        type: 'text', placeholder: 'Other model name…', 'aria-label': 'Other model name', maxlength: '120',
      });
      inp.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && inp.value.trim()) {
          e.preventDefault();
          selectModel(act.id, inp.value.trim());
        }
      });
      kids.push(el('div', { class: 'cmp-model-other' }, inp));
    }

    if (act.id === 'claude') {
      kids.push(el('div', { class: 'cmp-model-sep' }),
        el('div', { class: 'cmp-model-h', text: 'Effort' }),
        el('div', { class: 'cmp-effort-seg', role: 'group', 'aria-label': 'Thinking effort' },
          ...DEPTHS.map((d) => el('button', {
            type: 'button', class: 'cmp-effort-btn',
            'aria-pressed': String(depth === d.id),
            title: d.title, text: d.label,
            onclick: () => selectDepth(d.id),
          }))));
    }
    menu.replaceChildren(...kids);
  }

  function closeMenu() {
    if (!menu || menu.hidden) return;
    menu.hidden = true;
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }

  function toggleMenu() {
    if (!menu) return;
    const opening = menu.hidden;
    if (opening) {
      menu.hidden = false;
      btn.setAttribute('aria-expanded', 'true');
      fillMenu();
      loadData(true);
    } else {
      closeMenu();
    }
  }

  function mount() {
    const form = document.getElementById('chat-form');
    const right = form && form.querySelector('.cmp-bar .cmp-right');
    if (!right || document.getElementById('btn-chat-model')) return !!right;
    wrap = el('div', { class: 'cmp-model-wrap' });
    lbl = el('span', { class: 'cmp-model-lbl', text: 'Auto' });
    btn = el('button', {
      type: 'button', id: 'btn-chat-model', class: 'cmp-model-btn',
      'aria-haspopup': 'menu', 'aria-expanded': 'false',
      'aria-label': 'Model: Auto',
      title: 'Choose AI model and effort (remembered for future chats)',
      onclick: (e) => { e.stopPropagation(); toggleMenu(); },
    }, lbl);
    btn.insertAdjacentHTML('afterbegin',
      '<svg class="cmp-model-ico" width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" aria-hidden="true">'
      + '<path d="M2.5 4.5h11M2.5 8h11M2.5 11.5h11"/>'
      + '<circle cx="5.5" cy="4.5" r="1.4" fill="var(--sheet)"/>'
      + '<circle cx="10.5" cy="8" r="1.4" fill="var(--sheet)"/>'
      + '<circle cx="6.5" cy="11.5" r="1.4" fill="var(--sheet)"/></svg>');
    btn.insertAdjacentHTML('beforeend',
      '<svg class="cmp-chev" width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">'
      + '<path d="M2.5 6.2 5 3.7l2.5 2.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>');
    menu = el('div', { class: 'cmp-pop cmp-model-menu', role: 'menu', hidden: true });
    wrap.append(btn, menu);
    const modeWrap = right.querySelector('.cmp-mode-wrap');
    if (modeWrap) modeWrap.before(wrap);
    else right.prepend(wrap);

    // a press outside closes it (a press, not a click: the "+" menu's item opens it from its own click)
    document.addEventListener('pointerdown', (e) => {
      if (menu && !menu.hidden && !wrap.contains(e.target)) closeMenu();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && menu && !menu.hidden) { e.stopPropagation(); closeMenu(); btn.focus(); }
    });
    loadData('shared');
    return true;
  }

  // the status changed: read the list again, sharing a request already on its way (static/app.js agentsInfo)
  window.addEventListener('rb:status', () => { loadData('shared'); });

  if (!mount()) {
    const mo = new MutationObserver(() => { if (mount()) mo.disconnect(); });
    mo.observe(document.documentElement, { childList: true, subtree: true });
  }
})();
