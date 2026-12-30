/* research_brain: asks before research brain uses the last of your AI plan (app/planlimits.py).
 *
 * Every AI request the server holds back answers 409 {code: "usage_buffer", ...}: the plan's 5-hour session,
 * week (or an estimate's window) is within the buffer you set in Settings > AI usage (10% by default). This
 * script wraps fetch for the whole page (the app, Research mode, Settings, the PDF viewer), so there is one place
 * that asks, whatever made the request:
 *   "You've used 91% of your Claude 5-hour session (resets 3:40 pm). Keep going?"   Keep going / Stop
 * Keep going tells the server (POST /api/plan-usage/continue; it won't ask again for that window until it
 * resets) and sends the request again, once; the caller never sees the 409. Stop hands the 409 back, so the
 * caller shows its usual message. A window that is used up is not asked about: it says when it resets.
 * Several requests held back at once share one question. Loaded first, before anything that fetches.
 */
(() => {
  'use strict';
  if (window.__rbUsageGate) return;
  const real = window.fetch.bind(window);
  const CSS = `
.ug-ov{position:fixed;inset:0;z-index:3000;background:rgba(15,17,19,.32);display:flex;align-items:center;justify-content:center;padding:16px}
.ug-card{box-sizing:border-box;width:min(400px,100%);background:var(--sheet,#F7F7F4);color:var(--ink,#15181B);border:1px solid var(--rule,#D5D7D1);border-radius:12px;padding:18px 20px 14px;box-shadow:0 12px 40px rgba(0,0,0,.25);font:14px/1.5 var(--sans,system-ui,sans-serif)}
.ug-card h2:focus{outline:none}
.ug-card h2{margin:0 0 6px;font:600 16px/1.3 var(--sans,system-ui,sans-serif)}
.ug-bar{height:8px;border-radius:4px;background:color-mix(in srgb,var(--ink,#15181B) 10%,transparent);overflow:hidden;margin:10px 0 4px}
.ug-bar>span{display:block;height:100%;background:var(--red,#BD3A2C)}
.ug-meta{font-size:12px;color:var(--ink-2,#61676C);margin:0 0 10px}
.ug-note{font-size:12.5px;color:var(--ink-2,#61676C);margin:6px 0 0}
.ug-acts{display:flex;justify-content:flex-end;gap:8px;margin-top:14px}
.ug-acts button{font:500 13.5px var(--sans,system-ui,sans-serif);padding:7px 14px;border-radius:8px;border:1px solid var(--rule,#D5D7D1);background:transparent;color:var(--ink,#15181B);cursor:pointer}
.ug-acts button.go{background:var(--ink,#15181B);color:var(--sheet,#F7F7F4);border-color:var(--ink,#15181B)}
.ug-acts button:focus-visible{outline:2px solid var(--machine,#4A6487);outline-offset:2px}
`;
  function injectCSS() {
    if (document.getElementById('ug-css')) return;
    const s = document.createElement('style');
    s.id = 'ug-css'; s.textContent = CSS;
    (document.head || document.documentElement).appendChild(s);
  }
  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null) continue;
      if (k === 'text') e.textContent = v; else if (k === 'class') e.className = v; else e.setAttribute(k, v);
    }
    for (const c of kids) if (c != null) e.append(c);
    return e;
  }
  const when = (ts) => {
    if (!ts) return '';
    const d = new Date(ts * 1000), now = new Date();
    const t = d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
    return d.toDateString() === now.toDateString() ? t : `${d.toLocaleDateString(undefined, { weekday: 'short' })} ${t}`;
  };

  /** Shows the question (or, when the window is used up, the notice). Resolves true for Keep going. */
  function ask(info) {
    injectCSS();
    return new Promise((resolve) => {
      const pct = Math.min(100, Math.round((info.used || 0) * 100));
      const est = info.kind === 'estimate';
      const label = String(info.label || 'session').toLowerCase();
      const resets = info.resets_at ? ` (resets ${when(info.resets_at)})` : '';
      const done = (v) => { ov.remove(); document.removeEventListener('keydown', key, true); if (prev && prev.focus) prev.focus(); resolve(v); };
      const key = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(false); } };
      const prev = document.activeElement;
      const bar = el('div', { class: 'ug-bar' }, el('span', {}));
      bar.firstChild.style.width = `${pct}%`;
      const card = info.reached
        ? el('div', { class: 'ug-card', role: 'alertdialog', 'aria-modal': 'true', 'aria-labelledby': 'ug-h' },
          el('h2', { id: 'ug-h', tabindex: -1, text: `Your ${info.name || 'AI'} ${label} limit is reached` }), bar,
          el('p', { class: 'ug-meta', text: info.resets_at ? `It resets ${when(info.resets_at)}.` : 'Try again later.' }),
          el('p', { class: 'ug-note', text: 'Research brain can’t use your AI until then. A local model (Settings > AI) has no limit.' }),
          el('div', { class: 'ug-acts' }, el('button', { type: 'button', class: 'go', text: 'OK' })))
        : el('div', { class: 'ug-card', role: 'alertdialog', 'aria-modal': 'true', 'aria-labelledby': 'ug-h' },
          el('h2', { id: 'ug-h', tabindex: -1, text: `You’ve used ${est ? 'about ' : ''}${pct}% of your ${info.name || 'AI'} ${label}${resets}. Keep going?` }), bar,
          el('p', { class: 'ug-meta', text: est ? 'An estimate from what research brain sent. Use of the same plan elsewhere isn’t counted.' : `As ${info.source || 'reported by your agent'}.` }),
          el('p', { class: 'ug-note', text: 'Keep going won’t ask again until it resets. You can change when to ask in Settings > AI usage.' }),
          el('div', { class: 'ug-acts' }, el('button', { type: 'button', class: 'stop', text: 'Stop' }), el('button', { type: 'button', class: 'go', text: 'Keep going' })));
      const ov = el('div', { class: 'ug-ov', 'data-ug': '' }, card);
      ov.addEventListener('click', (e) => {
        const b = e.target.closest && e.target.closest('button');
        if (b) done(!info.reached && b.classList.contains('go'));
      });
      document.addEventListener('keydown', key, true);
      document.body.appendChild(ov);
      card.querySelector('#ug-h').focus();  // no button: it comes while you may be typing on, and a key would answer it
    });
  }

  let asking = null;  // one question for every request held back at the same time
  async function decide(info) {
    if (!asking) {
      asking = ask(info).then(async (go) => {
        if (go) {
          try {
            await real('/api/plan-usage/continue', { method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ provider: info.provider, window: info.window, resets_at: info.resets_at || null }) });
          } catch { return false; }
        }
        try { window.dispatchEvent(new CustomEvent('rb:plan-usage')); } catch { /* old browser */ }
        return go;
      }).finally(() => { setTimeout(() => { asking = null; }, 0); });
    }
    return asking;
  }

  window.fetch = async function (input, init) {
    let res = await real(input, init);
    // each window held back is asked about in turn (the 5-hour session, then the week), at most three
    for (let i = 0; i < 3 && res.status === 409; i++) {
      let info = null;
      try { info = await res.clone().json(); } catch { return res; }
      if (!info || info.code !== 'usage_buffer') return res;
      if (!(await decide(info))) return res;
      res = await real(input, init);
    }
    return res;
  };
  window.__rbUsageGate = { ask, decide };
})();
