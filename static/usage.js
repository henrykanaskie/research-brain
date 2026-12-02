/* research brain: AI usage at a glance, from the top bar.
 * A small meter button beside the agent pill opens a popover with what research brain sent to your agent and
 * what the agent wrote back: today, each of the last 7 days (stacked: sent, received), and the features that
 * used the most. The numbers are estimates in tokens (characters ÷ 4) from the AI logs, which hold sizes only,
 * never content (GET /api/ai-usage, app/budget.py usage()). The level itself is chosen in Library settings ›
 * AI and privacy › AI usage. Refreshed when it opens and after each chat answer (rb:ai-done, static/app.js).
 */
(() => {
  'use strict';
  const pill = document.getElementById('status');
  if (!pill) return;
  const LEVEL = { light: 'Light', balanced: 'Balanced', thorough: 'Thorough' };
  const PURPOSE = { chat: 'Chat', general: 'General chat', 'general-web': 'Web answers', critique: 'Critiques', research: 'Research',
    'research tool': 'Research lookups', explain: 'Link explanations', 'review check': 'Review checks', 'card-extraction': 'Idea cards',
    'question summary': 'Question summaries', 'ai summary': 'AI summaries', 'region names': 'Region names', transcribe: 'Transcriptions', other: 'Other' };
  const fmt = (n) => { n = Math.max(0, Math.round(n || 0)); return n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n); };
  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'text') e.textContent = v;
      else if (k === 'class') e.className = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids.flat()) if (c != null && c !== false) e.append(c instanceof Node ? c : document.createTextNode(String(c)));
    return e;
  }

  const btn = el('button', { type: 'button', id: 'btn-usage', class: 'btn btn-icon tb-usage', 'aria-haspopup': 'dialog', 'aria-expanded': 'false',
    'aria-controls': 'usage-pop', 'aria-label': 'AI usage', title: 'AI usage: what was sent to your agent and what it wrote back' });
  btn.innerHTML = '<svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true">'
    + '<path d="M3 16.5h14"/><path d="M5.5 13.5v-3"/><path d="M8.5 13.5v-6"/><path d="M11.5 13.5V9"/><path d="M14.5 13.5V4.5"/></svg>';
  pill.parentElement.insertBefore(btn, pill);

  const ICON = btn.innerHTML;
  const pop = el('div', { id: 'usage-pop', class: 'usage-pop', role: 'dialog', 'aria-label': 'AI usage', hidden: true, tabindex: '-1' });
  document.body.appendChild(pop);
  let data = null, err = '', loading = null;

  // ---------- your plan (app/planlimits.py, GET /api/plan-usage): what's left of the session and the week
  let plan = null, planLoading = null;
  function loadPlan() {
    if (planLoading) return planLoading;
    planLoading = fetch('/api/plan-usage', { headers: { Accept: 'application/json' } })
      .then((r) => (r.ok ? r.json() : null)).then((d) => { if (d) plan = d; }).catch(() => {})
      .finally(() => { planLoading = null; ring(); if (!pop.hidden) paint(); });
    return planLoading;
  }
  const activePlan = () => (plan && (plan.agents || []).find((a) => a.provider === plan.active)) || null;
  const pctOf = (u) => Math.min(100, Math.round((u || 0) * 100));
  const clock = (ts) => {
    const d = new Date(ts * 1000), now = new Date();
    const t = d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
    return d.toDateString() === now.toDateString() ? t : `${d.toLocaleDateString(undefined, { weekday: 'short' })} ${t}`;
  };
  const resetsIn = (ts) => {
    const s = Math.max(0, ts - Date.now() / 1000);
    const mins = Math.round(s / 60), h = Math.floor(mins / 60), m = mins % 60;  // whole minutes first: never "2 h 60 min"
    if (h >= 48) return `resets ${clock(ts)}`;
    return h ? `resets in ${h} h ${m} min` : `resets in ${m} min`;
  };
  const money = (x) => (x >= 10 ? `$${x.toFixed(0)}` : `$${x.toFixed(2)}`);
  /** The button: a ring filled to the 5-hour session's share, with its percent inside (the number people watch);
   *  without a session reading, the most-used window. It turns red when ANY window (the week too) is in the buffer. */
  function ring() {
    const a = activePlan();
    const ws = (a && a.windows) || [];
    const most = ws.reduce((m, w) => (!m || w.used > m.used ? w : m), null);
    const top = ws.find((w) => w.window === 'five_hour') || most;
    const buf = (plan && plan.settings && plan.settings.buffer) || 0;
    const tight = ws.some((w) => w.status === 'rejected' || (buf > 0 && w.used >= 1 - buf));
    btn.classList.toggle('has-ring', !!top);
    btn.classList.toggle('near', !!top && tight);
    if (!top) {
      btn.innerHTML = ICON;
      const sp = a && a.spend;
      btn.title = sp ? `AI usage: ${money(sp.today)} today, ${money(sp.week)} this week${sp.estimate ? ' (estimate)' : ''}` : 'AI usage: what was sent to your agent and what it wrote back';
      btn.setAttribute('aria-label', 'AI usage');
      return;
    }
    const p = pctOf(top.used), C = 2 * Math.PI * 15;
    btn.innerHTML = `<svg class="up-ring" width="30" height="30" viewBox="0 0 34 34" aria-hidden="true"><circle cx="17" cy="17" r="15" class="tr"/>`
      + `<circle cx="17" cy="17" r="15" class="fl" stroke-dasharray="${(C * p / 100).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 17 17)"/>`
      + `<text x="17" y="21" text-anchor="middle">${p}</text></svg>`;
    // red because of another window (the week): say which, so the ring's number isn't the puzzle
    const other = ws.find((w) => w !== top && (w.status === 'rejected' || (buf > 0 && w.used >= 1 - buf)));
    btn.title = `AI usage: ${top.kind === 'estimate' ? 'about ' : ''}${p}% of your ${a.name} ${top.label.toLowerCase()} used`
      + (top.resets_at ? `, ${resetsIn(top.resets_at)}` : '')
      + (other ? `. Your ${other.label.toLowerCase()} is at ${pctOf(other.used)}%` : '');
    btn.setAttribute('aria-label', `AI usage, ${p}% of your ${top.label.toLowerCase()} used`);
  }
  async function setPlan(provider, planId) {
    try {
      const r = await fetch('/api/plan-usage/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ provider, plan: planId }) });
      if (r.ok) plan = await r.json();
    } catch { /* shown as it was */ }
    ring(); if (!pop.hidden) paint();
  }
  function planSection() {
    const a = activePlan();
    if (!plan) return [el('div', { class: 'up-sec', text: 'Your plan' }), el('p', { class: 'up-p', text: 'Loading…' })];
    if (!a) return [el('div', { class: 'up-sec', text: 'Your plan' }), el('p', { class: 'up-p', text: 'No AI agent is connected.' })];
    const out = [el('div', { class: 'up-sec' }, `Your plan · ${a.name}`)];
    const buf = (plan.settings && plan.settings.buffer) || 0;
    for (const w of a.windows || []) {
      const p = pctOf(w.used), near = w.status === 'rejected' || (buf > 0 && w.used >= 1 - buf);
      const fill = el('span', {}); fill.style.width = `${p}%`;
      const when = [w.resets_at ? resetsIn(w.resets_at) : 'rolling window',
        w.kind === 'estimate' ? 'estimate' : (w.stale ? `as of ${clock(w.as_of)}` : 'just now')].join(' · ');
      out.push(el('div', { class: 'up-win' + (near ? ' near' : '') },
        el('div', { class: 'up-win-top' }, el('span', { text: w.label }), el('b', { text: `${w.kind === 'estimate' ? '~' : ''}${p}%` })),
        el('div', { class: 'up-meter', role: 'img', 'aria-label': `${p}% of the ${w.label.toLowerCase()} used` }, fill),
        el('div', { class: 'up-win-meta', text: when, title: w.source || '' }),
        w.share != null ? el('div', { class: 'up-win-meta', text: `Research brain: about ${pctOf(w.share)}% · other use of your plan: ${pctOf(Math.max(0, w.used - w.share))}%`,
          title: 'Your plan is shared with everything else on your Claude account (Claude Code, claude.ai, other apps). Research brain counts only its own input and output; the rest is other use. An estimate.' }) : null));
    }
    if (a.spend) {
      out.push(el('div', { class: 'up-win' }, el('div', { class: 'up-win-top' }, el('span', { text: 'Spent' }),
        el('b', { text: `${money(a.spend.today)} today · ${money(a.spend.week)} this week` })),
        a.spend.estimate ? el('div', { class: 'up-win-meta', text: 'estimate at list prices' }) : null));
    }
    if (a.note) out.push(el('p', { class: 'up-p', text: a.note }));
    if (!a.local && (a.plans || []).length > 1) {
      const sel = el('select', { class: 'up-plan', 'aria-label': `Your ${a.name} plan` },
        el('option', { value: '', text: 'Choose your plan…' }), ...(a.plans.map((p) => el('option', { value: p.id, text: p.name }))));
      sel.value = a.plan || '';
      sel.addEventListener('change', () => setPlan(a.provider, sel.value));
      out.push(el('label', { class: 'up-plan-row' }, el('span', { text: 'Plan' }), sel));
    }
    out.push(el('p', { class: 'up-p', text: buf > 0 ? `Research brain asks before using the last ${Math.round(buf * 100)}% of a window.` : 'Asking before the last of a window is off.' }));
    return out;
  }

  async function load() {
    if (loading) return loading;
    loading = fetch('/api/ai-usage?days=7', { headers: { Accept: 'application/json' } })
      .then(async (r) => { if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `HTTP ${r.status}`); return r.json(); })
      .then((d) => { data = d; err = ''; }).catch((e) => { err = e.message || 'Couldn’t load'; })
      .finally(() => { loading = null; if (!pop.hidden) paint(); });
    return loading;
  }

  function stat(label, n, cls, tip) {
    return el('div', { class: 'up-stat' + (cls ? ' ' + cls : ''), title: tip || '' }, el('span', { class: 'up-n', text: fmt(n) }), el('span', { class: 'up-l', text: label }));
  }
  function paint() {
    pop.replaceChildren();
    pop.append(el('div', { class: 'up-head' }, el('span', { class: 'up-title', text: 'AI usage' }),
      el('button', { type: 'button', class: 'btn btn-icon up-x', 'aria-label': 'Close', title: 'Close (Esc)', text: '×', onclick: () => close(true) })));
    pop.append(...planSection());
    if (!data) { pop.append(el('p', { class: 'up-p', text: err ? `Couldn’t load AI usage: ${err}` : 'Loading…' })); return; }
    const u = data.usage || {}, t = u.today || {};
    pop.append(el('div', { class: 'up-sec', text: 'Today, as the AI counts it' }),
      el('div', { class: 'up-stats' }, stat('input', t.tokens, '', 'Input: what the AI read (your question, papers and notes)'),
        stat('output', t.received, 'rcv', 'Output: what the AI wrote back'), stat('total', t.total),
        stat(t.requests === 1 ? 'request' : 'requests', t.requests)));
    // the last 7 days, stacked: input below, output on top
    const days = u.by_day || [];
    const max = Math.max(1, ...days.map((d) => (d.tokens || 0) + (d.received || 0)));
    const chart = el('div', { class: 'up-chart', role: 'img',
      'aria-label': `Last 7 days: about ${fmt(u.tokens)} input tokens and ${fmt(u.received)} output` });
    for (const d of days) {
      const sent = d.tokens || 0, got = d.received || 0, all = sent + got;
      const col = el('div', { class: 'up-col', title: `${new Date(d.day + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'long', month: 'short', day: 'numeric' })}: about ${fmt(sent)} input, ${fmt(got)} output` });
      const stack = el('div', { class: 'up-stack' + (all ? '' : ' zero') });
      stack.style.height = all ? `${Math.max(4, Math.round((all / max) * 100))}%` : '1px';
      if (got) { const b = el('div', { class: 'up-bar rcv' }); b.style.flexGrow = String(got); stack.append(b); }
      if (sent) { const b = el('div', { class: 'up-bar' }); b.style.flexGrow = String(sent); stack.append(b); }
      col.append(el('div', { class: 'up-track' }, stack), el('div', { class: 'up-d', text: new Date(d.day + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'narrow' }) }));
      chart.append(col);
    }
    pop.append(el('div', { class: 'up-sec' }, 'Last 7 days', el('span', { class: 'up-key' },
      el('span', { class: 'k' }), el('span', { text: 'Input', title: 'What the AI read' }), el('span', { class: 'k rcv' }), el('span', { text: 'Output', title: 'What the AI wrote back' }))), chart,
      el('div', { class: 'up-sum', text: `About ${fmt(u.tokens)} input and ${fmt(u.received)} output in ${u.requests || 0} request${u.requests === 1 ? '' : 's'}` }));
    const top = (u.by_purpose || []).filter((p) => (p.tokens || 0) + (p.received || 0) > 0).slice(0, 4);
    if (top.length) {
      pop.append(el('div', { class: 'up-sec', text: 'Most used' }), el('ul', { class: 'up-list' }, top.map((p) =>
        el('li', {}, el('span', { class: 'nm', text: PURPOSE[p.purpose] || p.purpose }),
          el('span', { class: 'v', text: `${fmt(p.tokens)} input · ${fmt(p.received)} output` })))));
    }
    const S = window.__rbSettings;
    pop.append(el('div', { class: 'up-level' }, el('span', { text: `Level: ${LEVEL[data.level] || data.level || '—'}` }),
      S && S.open ? el('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Change in Settings',
        onclick: () => { close(false); S.open('usage'); } }) : null),
      el('p', { class: 'up-p', text: u.note || 'Estimated as characters ÷ 4.' }));
  }

  function place() {
    const r = btn.getBoundingClientRect();
    const w = Math.min(320, window.innerWidth - 32);
    pop.style.width = `${w}px`;
    pop.style.top = `${Math.round(r.bottom + 8)}px`;
    pop.style.left = `${Math.round(Math.max(16, Math.min(window.innerWidth - w - 16, r.right - w)))}px`;
  }
  function open() {
    paint(); place();
    pop.hidden = false;
    btn.setAttribute('aria-expanded', 'true');
    pop.focus({ preventScroll: true });
    load(); loadPlan();
  }
  function close(refocus) {
    if (pop.hidden) return;
    pop.hidden = true;
    btn.setAttribute('aria-expanded', 'false');
    if (refocus) btn.focus({ preventScroll: true });
  }
  btn.addEventListener('click', () => (pop.hidden ? open() : close(true)));
  pop.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(true); } });
  document.addEventListener('pointerdown', (e) => { if (!pop.hidden && !pop.contains(e.target) && !btn.contains(e.target)) close(false); }, true);
  window.addEventListener('resize', () => { if (!pop.hidden) place(); });
  window.addEventListener('rb:ai-done', () => { if (!pop.hidden) load(); else data = null; loadPlan(); });
  window.addEventListener('rb:plan-usage', () => loadPlan());
  // the readings come with each request: look again now and then, and when the window comes back to the front
  loadPlan();
  setInterval(() => { if (!document.hidden) loadPlan(); }, 120000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) loadPlan(); });

  const C = window.RB && window.RB.commands;
  if (C && C.layer) C.layer({ id: 'usage-pop', order: 90, isOpen: () => !pop.hidden, close: () => close(true) });
  if (C && C.register) {
    C.register({ id: 'ai.usage', title: 'Show AI usage', group: 'General',
      description: 'What research brain sent to your agent and what it wrote back, today and this week.',
      aliases: ['tokens', 'usage', 'limits', 'plan', 'input', 'output', 'sent', 'received'], run: () => open() });
  }
  window.__rbUsage = { open, close, refresh: () => { loadPlan(); return load(); } };
})();
