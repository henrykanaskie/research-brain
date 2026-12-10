/* research brain: what each AI model can do here (app/capability.py).
 *
 * Settings, AI agent, shows under every AI that is ready what the app found in a small check of that model: whether
 * it follows exact instructions, writes data the app can read, writes an interactive page itself, holds a long
 * request and reads pictures, and which instructions it therefore gets. The check sends a few short made-up
 * requests through the AI's usual path (nothing from the library); it runs on the button here and once when an AI
 * or model without a record is chosen (settings.js calls chosen()).
 * Endpoints: GET /api/agents/capability, POST /api/agents/capability/check (see API.md).
 */
(() => {
  'use strict';
  const rb = () => window.__rb || null;

  const css = document.createElement('style');
  css.textContent = `
  .ag-cap { margin: 8px 0 4px 22px; padding-top: 8px; border-top: 1px dashed var(--rule); }
  .ag-cap-head { font-size: 12.5px; font-weight: 600; color: var(--ink); }
  .ag-cap-head .ag-cap-model { font-weight: 400; color: var(--ink-2); margin-left: 6px; }
  .ag-cap-lines { list-style: none; margin: 6px 0 0; padding: 0; display: grid; gap: 4px; }
  .ls-agents .ag-cap-lines li, .ag-cap-lines li { display: flex; gap: 8px; align-items: baseline; padding: 0; border: 0;
    box-shadow: none; background: none; font-size: 12.5px; line-height: 1.45; color: var(--ink-2); }
  .ag-cap-mark { flex: none; min-width: 30px; text-align: center; font: 600 10.5px/16px var(--sans); border-radius: 999px;
    padding: 0 6px; border: 1px solid var(--rule); color: var(--ink-2); }
  .ag-cap-lines li.yes .ag-cap-mark { color: var(--moss); border-color: color-mix(in srgb, var(--moss) 50%, transparent); }
  .ag-cap-lines li.no .ag-cap-mark { color: var(--ochre); border-color: color-mix(in srgb, var(--ochre) 50%, transparent); }
  .ag-cap-sum { margin-top: 6px; font-size: 12.5px; line-height: 1.5; color: var(--ink); }
  .ag-cap-foot { margin-top: 3px; font-size: 12px; line-height: 1.45; color: var(--ink-2); }
  .ag-cap-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 7px; }
  .ag-cap-out { font-size: 12.5px; color: var(--ink-2); overflow-wrap: anywhere; }
  .ag-cap-out.bad { color: var(--ochre); }
  `;
  document.head.append(css);

  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === 'text') n.textContent = v; else if (k === 'class') n.className = v; else n.setAttribute(k, v);
    }
    n.append(...kids.filter((x) => x !== null && x !== undefined));
    return n;
  }

  async function call(method, path, body) {
    const app = rb();
    if (app && app.api) return app.api(method, path, body);
    const res = await fetch(path, body ? { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : { method });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `The request failed (${res.status})`);
    return data;
  }

  const MARK = { yes: 'Yes', no: 'No', unk: 'Not sure' };
  const HOW = 'The check sends 3 or 4 short made-up requests through this AI, the way a question goes: a few seconds '
    + 'for a large model, a minute or two for a model on this computer. Nothing from your library is sent.';

  function when(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  }

  function paint(root, agent, v) {
    const lines = (v.lines || []).map((l) => {
      const cls = l.ok === true ? 'yes' : (l.ok === false ? 'no' : 'unk');
      return el('li', { class: cls, 'data-part': l.key }, el('span', { class: 'ag-cap-mark', text: MARK[cls] }), el('span', { text: l.text }));
    });
    const out = el('span', { class: 'ag-cap-out', role: 'status' });
    const btn = el('button', { class: 'btn', type: 'button', text: v.checked ? 'Check again' : 'Check what it can do',
      'aria-label': `${v.checked ? 'Check again what' : 'Check what'} ${agent.name} can do` });
    const busy = (r) => {
      btn.disabled = true;
      out.className = 'ag-cap-out';
      out.textContent = `Checking: ${r.label || 'starting'}${r.of ? ` (${r.step} of ${r.of})` : ''}…`;
    };
    btn.addEventListener('click', async () => {
      busy({ label: 'starting' });
      try {
        const r = await call('POST', '/api/agents/capability/check', { id: agent.id });
        if (r.running) { busy(r.running); watch(root, agent); } else {
          btn.disabled = false;
          out.textContent = r.busy ? 'Another AI is being checked now. Try again when it has finished.' : (r.error || '');
        }
      } catch (e) { btn.disabled = false; out.classList.add('bad'); out.textContent = e.message; }
    });
    const kids = [el('div', { class: 'ag-cap-head' }, document.createTextNode('What it can do here'),
      v.model ? el('span', { class: 'ag-cap-model', text: v.model }) : null)];
    if (lines.length) kids.push(el('ul', { class: 'ag-cap-lines' }, ...lines));
    kids.push(el('div', { class: 'ag-cap-sum', text: v.summary || '' }));
    kids.push(el('div', { class: 'ag-cap-foot', text: v.checked
      ? `Checked on ${when(v.checked)} with ${v.requests} short made-up request${v.requests === 1 ? '' : 's'} (${Math.round(v.seconds)} s). Nothing from your library was sent.`
      : HOW }));
    kids.push(el('div', { class: 'ag-cap-row' }, btn, out));
    root.replaceChildren(...kids);
    root.dataset.state = v.running ? 'running' : (v.checked ? 'checked' : 'unchecked');
    root.dataset.tier = v.tier || '';
    if (v.running) { busy(v.running); watch(root, agent); } else if (v.error) {
      out.classList.add('bad');
      out.textContent = `The check could not run: ${v.error} Nothing was changed.`;
    }
  }

  /** While a check of this AI runs: its step, then the result. Stops when the block is gone (Settings closed). */
  function watch(root, agent) {
    if (root._watching) return;
    root._watching = true;
    const tick = async () => {
      if (!root.isConnected) { root._watching = false; return; }
      let v;
      try { v = await call('GET', `/api/agents/capability?id=${encodeURIComponent(agent.id)}`); } catch (_) { v = null; }
      if (v && !v.running) { root._watching = false; paint(root, agent, v); return; }
      if (v) {
        const out = root.querySelector('.ag-cap-out');
        if (out) out.textContent = `Checking: ${v.running.label || 'starting'}${v.running.of ? ` (${v.running.step} of ${v.running.of})` : ''}…`;
      }
      setTimeout(tick, 1000);
    };
    setTimeout(tick, 700);
  }

  /** The block for one AI of GET /api/agents (settings.js puts it under the AI's Test button). */
  function block(agent) {
    const root = el('div', { class: 'ag-cap', 'data-agent': agent.id, 'data-state': 'loading' });
    call('GET', `/api/agents/capability?id=${encodeURIComponent(agent.id)}`)
      .then((v) => paint(root, agent, v))
      .catch(() => { root.remove(); });
    return root;
  }

  /** An AI or model was just chosen in Settings: check it once, when it has no record yet. Resolves when the
   *  request to start has been answered (the check itself goes on in the background). */
  function chosen(id) {
    return call('POST', '/api/agents/capability/check', { id, only_new: true }).catch(() => null);
  }

  window.__rbCapability = { block, chosen };
})();
