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

  const pop = el('div', { id: 'usage-pop', class: 'usage-pop', role: 'dialog', 'aria-label': 'AI usage', hidden: true, tabindex: '-1' });
  document.body.appendChild(pop);
  let data = null, err = '', loading = null;

  async function load() {
    if (loading) return loading;
    loading = fetch('/api/ai-usage?days=7', { headers: { Accept: 'application/json' } })
      .then(async (r) => { if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `HTTP ${r.status}`); return r.json(); })
      .then((d) => { data = d; err = ''; }).catch((e) => { err = e.message || 'Couldn’t load'; })
      .finally(() => { loading = null; if (!pop.hidden) paint(); });
    return loading;
  }

  function stat(label, n, cls) {
    return el('div', { class: 'up-stat' + (cls ? ' ' + cls : '') }, el('span', { class: 'up-n', text: fmt(n) }), el('span', { class: 'up-l', text: label }));
  }
  function paint() {
    pop.replaceChildren();
    pop.append(el('div', { class: 'up-head' }, el('span', { class: 'up-title', text: 'AI usage' }),
      el('button', { type: 'button', class: 'btn btn-icon up-x', 'aria-label': 'Close', title: 'Close (Esc)', text: '×', onclick: () => close(true) })));
    if (!data) { pop.append(el('p', { class: 'up-p', text: err ? `Couldn’t load AI usage: ${err}` : 'Loading…' })); return; }
    const u = data.usage || {}, t = u.today || {};
    pop.append(el('div', { class: 'up-sec', text: 'Today' }),
      el('div', { class: 'up-stats' }, stat('sent', t.tokens), stat('received', t.received, 'rcv'), stat('total', t.total),
        stat(t.requests === 1 ? 'request' : 'requests', t.requests)));
    // the last 7 days, stacked: sent below, received on top
    const days = u.by_day || [];
    const max = Math.max(1, ...days.map((d) => (d.tokens || 0) + (d.received || 0)));
    const chart = el('div', { class: 'up-chart', role: 'img',
      'aria-label': `Last 7 days: about ${fmt(u.tokens)} tokens sent and ${fmt(u.received)} received` });
    for (const d of days) {
      const sent = d.tokens || 0, got = d.received || 0, all = sent + got;
      const col = el('div', { class: 'up-col', title: `${new Date(d.day + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'long', month: 'short', day: 'numeric' })}: about ${fmt(sent)} sent, ${fmt(got)} received` });
      const stack = el('div', { class: 'up-stack' + (all ? '' : ' zero') });
      stack.style.height = all ? `${Math.max(4, Math.round((all / max) * 100))}%` : '1px';
      if (got) { const b = el('div', { class: 'up-bar rcv' }); b.style.flexGrow = String(got); stack.append(b); }
      if (sent) { const b = el('div', { class: 'up-bar' }); b.style.flexGrow = String(sent); stack.append(b); }
      col.append(el('div', { class: 'up-track' }, stack), el('div', { class: 'up-d', text: new Date(d.day + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'narrow' }) }));
      chart.append(col);
    }
    pop.append(el('div', { class: 'up-sec' }, 'Last 7 days', el('span', { class: 'up-key' },
      el('span', { class: 'k' }), 'Sent', el('span', { class: 'k rcv' }), 'Received')), chart,
      el('div', { class: 'up-sum', text: `About ${fmt(u.tokens)} sent and ${fmt(u.received)} received in ${u.requests || 0} request${u.requests === 1 ? '' : 's'}` }));
    const top = (u.by_purpose || []).filter((p) => (p.tokens || 0) + (p.received || 0) > 0).slice(0, 4);
    if (top.length) {
      pop.append(el('div', { class: 'up-sec', text: 'Most used' }), el('ul', { class: 'up-list' }, top.map((p) =>
        el('li', {}, el('span', { class: 'nm', text: PURPOSE[p.purpose] || p.purpose }),
          el('span', { class: 'v', text: `${fmt(p.tokens)} sent · ${fmt(p.received)} received` })))));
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
    load();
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
  window.addEventListener('rb:ai-done', () => { if (!pop.hidden) load(); else data = null; });

  const C = window.RB && window.RB.commands;
  if (C && C.layer) C.layer({ id: 'usage-pop', order: 90, isOpen: () => !pop.hidden, close: () => close(true) });
  if (C && C.register) {
    C.register({ id: 'ai.usage', title: 'Show AI usage', group: 'General',
      description: 'What research brain sent to your agent and what it wrote back, today and this week.',
      aliases: ['tokens', 'usage', 'limits', 'plan', 'sent', 'received'], run: () => open() });
  }
  window.__rbUsage = { open, close, refresh: load };
})();
