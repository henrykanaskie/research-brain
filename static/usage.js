/* research brain: AI usage at a glance, from the top bar.
 * A small meter button beside the agent pill opens a popover with what research brain sent to your agent and
 * what the agent wrote back: today's output (what the AI wrote, the big number) and input (what you typed), each of the last 7 days (stacked: input, output), the features that used the
 * most, and research brain's last AI request (when and what for, from the AI log: a meter that rises while research
 * brain sat idle can be told apart from other use of the plan at a glance). The buffer (ask before the last N% of a
 * window, 0 to 50, 0 off) is set right under the sentence that states it (PUT /api/plan-usage/settings). The numbers are tokens as the agent reported them (app/budget.py with_plan), or estimates (characters ÷ 4) from the AI logs where it reported none; the logs hold sizes only,
 * never content (GET /api/ai-usage, app/budget.py usage()). The level itself is chosen in Library settings ›
 * AI usage. Refreshed when it opens, after each chat answer (rb:ai-done, static/app.js), every
 * 2 minutes while it's open and when the window comes back to the front; a new day is never shown as the last one.
 */
(() => {
  'use strict';
  const pill = document.getElementById('status');
  if (!pill) return;
  const LEVEL = { light: 'Light', balanced: 'Balanced', thorough: 'Thorough' };
  // what each AI log purpose is called; the ones that can run without you pressing anything say "Automatic"
  const PURPOSE = { chat: 'Chat', general: 'General chat', 'general-web': 'Web answers', 'chat-web': 'Chat with web search', critique: 'Critiques', research: 'Research',
    'research tool': 'Research lookups', explain: 'Link explanations', 'review check': 'Review checks', 'card-extraction': 'Idea cards',
    'question summary': 'Question summaries', 'ai summary': 'AI summaries', transcribe: 'Transcriptions', other: 'Other', ask: 'Other',
    polish: 'Figure polish', 'auto polish': 'Automatic figure polish', 'block repair': 'Automatic figure fixes',
    'region names': 'Automatic region names', 'paper details': 'Paper details', 'topic sorting': 'Region sorting',
    'topic names for folders': 'Folder region names', 'novelty check': 'Novelty checks', 'deep novelty check': 'Deep novelty checks', 'deep research': 'Deep research', 'chat compact': 'Chat compacting',
    'research directions': 'Research directions', 'writing help': 'Writing help', 'connection analysis': 'Connections',
    'slides revise': 'Slides', 'question agent search': 'Question agent search', 'weekly agent search': 'Automatic weekly agent search',
    'find papers': 'Find papers', dictate: 'Dictation' };
  const purposeName = (p) => PURPOSE[p] || (p ? p.charAt(0).toUpperCase() + p.slice(1) : 'Other');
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
  let data = null, err = '', loading = null, dataDay = '';
  // the day on this computer: "today" and the last bar of the chart are this day's, so a page left open across
  // midnight (or a Mac asleep through it) reads again instead of showing yesterday as today
  const dayNow = () => new Date().toDateString();
  // a request that never answers (the Mac slept with it in flight) must not hold the next ones back forever
  const fresh = () => (window.AbortSignal && AbortSignal.timeout ? { signal: AbortSignal.timeout(30000) } : {});

  // ---------- your plan (app/planlimits.py, GET /api/plan-usage): what's left of the session and the week
  let plan = null, planLoading = null, planRefreshing = false;
  const typingBuffer = () => document.activeElement && document.activeElement.id === 'up-buffer';
  function loadPlan() {
    if (planLoading) return planLoading;
    planLoading = fetch('/api/plan-usage', { headers: { Accept: 'application/json' }, cache: 'no-store', ...fresh() })
      .then((r) => (r.ok ? r.json() : null)).then((d) => { if (d) plan = d; }).catch(() => {})
      .finally(() => { planLoading = null; ring(); if (!pop.hidden && !typingBuffer()) paint(); });
    return planLoading;
  }
  async function refreshLivePlan() {
    if (planRefreshing) return;
    planRefreshing = true;
    if (!pop.hidden && !typingBuffer()) paint();
    try {
      const r = await fetch('/api/plan-usage/refresh', { method: 'POST', headers: { Accept: 'application/json' }, cache: 'no-store', ...fresh() });
      if (r.ok) plan = await r.json();
    } catch { /* keep last known reading */ }
    finally { planRefreshing = false; ring(); if (!pop.hidden && !typingBuffer()) paint(); }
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
  /** Research brain's part of a window the agent reports for your whole plan (app/planlimits.py). It knows its own
   *  tokens; what they are in percent it can only bound from above, so it says "at most", and says so when even
   *  that can't be told (it used to say "about X% · other use 0%" with other use all around it). */
  function partLine(w, a) {
    const who = a.name || 'AI';
    const line = (text, title) => el('div', { class: 'up-win-meta up-part', text, title });
    const shared = `Your plan is shared with everything else on your ${who} account (${who} in other apps, on the web, on other computers). `;
    // Claude Code's own logs on this computer say what it used outside research brain (app/cclogs.py): a real split
    if (w.share != null && w.cc_tokens > 0) return el('div', { class: 'up-part-two' },
      line(`Research brain: about ${pctOf(w.share)}% · other use of your plan: about ${pctOf(Math.max(0, w.used - w.share))}%`,
        shared + `Split by tokens: research brain's own, and what ${who} logged on this computer outside research brain. Use that isn't on this computer (the web, a phone, another computer) is in neither count; with any, research brain's part is smaller still.`),
      el('div', { class: 'up-win-meta up-part-tok', text: `Research brain ${fmt(w.rb_tokens || 0)} tokens · ${who} on this computer ${fmt(w.cc_tokens)}`,
        title: `Read from ${who}'s own logs on this computer: token counts and times only. Nothing leaves this computer.` }));
    if (w.share != null) return line(`Research brain: about ${pctOf(w.share)}% · other use of your plan: ${pctOf(Math.max(0, w.used - w.share))}%`,
      shared + 'Research brain counts only its own input and output; the rest is other use.');
    if (w.share_max != null) {
      const most = Math.max(1, Math.ceil(w.share_max * 100 - 1e-9)), all = pctOf(w.used);
      return line(most >= all ? `Research brain: ${fmt(w.rb_tokens || 0)} tokens of this · not known in percent`
        : `Research brain: at most about ${most}% · other use of your plan: at least ${all - most}%`,
        shared + `${who} reports only the total. Research brain knows its own tokens, and from how the total rose while it worked, the most they can be. Its real part is that or less.`);
    }
    if (w.rb_tokens > 0) return line(`Research brain: ${fmt(w.rb_tokens)} tokens of this · not known in percent`,
      shared + `${who} reports only the total, and research brain can't tell yet how much of it its own tokens are.`);
    return null;
  }
  /** The button: a ring filled to the 5-hour session's share, with its percent inside (the number people watch);
   *  without a session reading, the most-used window. It turns red when ANY window (the week too) is in the buffer. */
  function ring() {
    const a = activePlan();
    const allWs = (a && a.windows) || [];
    const pool = a && a.active_pool;
    const poolWs = pool ? allWs.filter((w) => String(w.window || '').startsWith(pool + '_')) : [];
    const ws = poolWs.length ? poolWs : allWs;
    const most = ws.reduce((m, w) => (!m || w.used > m.used ? w : m), null);
    const top = ws.find((w) => w.window === 'five_hour' || (pool && w.window === pool + '_five_hour') || w.window === 'gemini_five_hour') || most;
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
  // ---------- the buffer: ask before using the last N% of a window (0 to 50; 0 is off)
  const bufferSentence = (b) => (b > 0 ? `Research brain asks before using the last ${Math.round(b * 100)}% of a window.`
    : 'Asking before the last of a window is off.');
  let bufferT = null;
  function bufferRow(buf) {
    const say = el('p', { class: 'up-p', id: 'up-buffer-say', text: bufferSentence(buf) });
    const msg = el('span', { class: 'up-buf-msg', role: 'status', 'aria-live': 'polite' });
    const inp = el('input', { type: 'number', id: 'up-buffer', class: 'up-buf-in', min: '0', max: '50', step: '1', inputmode: 'numeric',
      value: String(Math.round(buf * 100)), 'aria-describedby': 'up-buffer-say',
      title: 'Research brain asks before it uses this last part of a 5-hour session or a week. 0 turns it off; up to 50.' });
    const read = () => {
      const t = inp.value.trim();
      const n = Number(t);
      return t !== '' && Number.isFinite(n) && n >= 0 && n <= 50 ? Math.round(n) : null;
    };
    async function save() {
      clearTimeout(bufferT);
      const n = read();
      if (n == null) { msg.textContent = 'From 0 (off) to 50.'; inp.setAttribute('aria-invalid', 'true'); return; }
      inp.removeAttribute('aria-invalid');
      if (plan && plan.settings && Math.round((plan.settings.buffer || 0) * 100) === n) { msg.textContent = ''; return; }
      try {
        const r = await fetch('/api/plan-usage/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ buffer: n / 100 }) });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || `HTTP ${r.status}`);
        plan = d;
        // only if the box still says what was saved: a value typed while this was on its way (an invalid one too)
        // keeps its own message instead of "Saved." arriving over it
        if (read() === n) msg.textContent = 'Saved.';
        ring();
      } catch (e) { if (read() === n) msg.textContent = `Not saved: ${e.message || e}`; }
    }
    inp.addEventListener('input', () => {
      const n = read();
      msg.textContent = '';
      if (n == null) { inp.setAttribute('aria-invalid', 'true'); msg.textContent = inp.value.trim() === '' ? '' : 'From 0 (off) to 50.'; return; }
      inp.removeAttribute('aria-invalid');
      say.textContent = bufferSentence(n / 100);  // the sentence follows what you type
      clearTimeout(bufferT); bufferT = setTimeout(save, 700);
    });
    inp.addEventListener('change', save);
    inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); save(); } });
    return [say, el('label', { class: 'up-plan-row up-buf', for: 'up-buffer' },
      el('span', { text: 'Ask before the last' }), el('span', { class: 'up-buf-field' }, inp, el('span', { text: '% of a window' }))),
      el('div', { class: 'up-win-meta' }, '0 turns it off. ', msg)];
  }
  /** "Last AI request from research brain: 2:15 pm (Region names)", from the AI log (every request research brain
   *  sends is written there, with what it was for). */
  function lastLine(last) {
    const tip = 'Every request research brain sends to your AI is in its AI log (Settings › Permissions). If your plan’s use rose after this, it came from something else on your account.';
    if (!last) return el('p', { class: 'up-p up-last', id: 'up-last', title: tip, text: 'Last AI request from research brain: none yet.' });
    const d = new Date(last.ts * 1000), now = new Date();
    const old = now - d > 6 * 86400000;
    const when = old ? d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: d.getFullYear() === now.getFullYear() ? undefined : 'numeric' }) : clock(last.ts);
    const ago = Math.max(0, Math.round((now - d) / 60000));
    const rel = ago < 1 ? 'just now' : ago < 60 ? `${ago} min ago` : ago < 48 * 60 ? `${Math.round(ago / 60)} h ago` : '';
    return el('p', { class: 'up-p up-last', id: 'up-last', title: tip },
      'Last AI request from research brain: ', el('b', { text: when }), rel ? `, ${rel}` : '', ` (${purposeName(last.purpose)})`);
  }
  function planSection() {
    const a = activePlan();
    if (!plan) return [el('div', { class: 'up-sec', text: 'Your plan' }), el('p', { class: 'up-p', text: 'Loading…' })];
    if (!a) return [el('div', { class: 'up-sec', text: 'Your plan' }), el('p', { class: 'up-p', text: 'No AI agent is connected.' })];
    const refreshBtn = a.refreshable ? el('button', {
      type: 'button', class: 'btn btn-text btn-sm up-refresh',
      text: planRefreshing ? 'Checking…' : 'Refresh', disabled: planRefreshing,
      title: `Fetch live usage from ${a.name}`,
      onclick: () => refreshLivePlan(),
    }) : null;
    const out = [el('div', { class: 'up-sec' }, el('span', { text: `Your plan · ${a.name}` }), refreshBtn)];
    const buf = (plan.settings && plan.settings.buffer) || 0;
    for (const w of a.windows || []) {
      const p = pctOf(w.used), near = w.status === 'rejected' || (buf > 0 && w.used >= 1 - buf);
      const fill = el('span', {}); fill.style.width = `${p}%`;
      const when = [w.resets_at ? resetsIn(w.resets_at) : 'rolling window',
        w.kind === 'estimate' ? 'estimate' : (w.stale ? `as of ${clock(w.as_of)}` : 'just now')].join(' · ');
      out.push(el('div', { class: 'up-win' + (near ? ' near' : ''), 'data-provider': a.provider },
        el('div', { class: 'up-win-top' }, el('span', { text: w.label }), el('b', { text: `${w.kind === 'estimate' ? '~' : ''}${p}%` })),
        el('div', { class: 'up-meter', role: 'img', 'aria-label': `${p}% of the ${w.label.toLowerCase()} used` }, fill),
        el('div', { class: 'up-win-meta', text: when, title: w.source || '' }),
        partLine(w, a)));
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
    out.push(...bufferRow(buf));
    return out;
  }

  async function load() {
    if (loading) return loading;
    const day = dayNow();
    loading = fetch('/api/ai-usage?days=7', { headers: { Accept: 'application/json' }, cache: 'no-store', ...fresh() })
      .then(async (r) => { if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `HTTP ${r.status}`); return r.json(); })
      .then((d) => { data = d; err = ''; dataDay = day; }).catch((e) => { err = e.message || 'Couldn’t load'; if (dataDay !== dayNow()) data = null; })
      .finally(() => { loading = null; if (!pop.hidden && !typingBuffer()) paint(); });
    return loading;
  }

  // Two numbers, and together they are what research brain used of your plan (the owner, 2026-12-17: "everything
  // that a user types is input. Every thing that research brain uses the plan for is output"). Input: what you
  // typed (your question, a follow-up, text you pasted in). Output: everything else, which is what research brain
  // sent along (papers, notes, the conversation so far) and what the AI wrote back. Both are on the count the plan
  // above goes by, the agent's own, so "Research brain N tokens" there and these agree (app/budget.py with_plan).
  const TIP = { input: 'Input: what you typed (your questions and follow-ups, and text you pasted in)',
    output: 'Output: everything else research brain used your plan for (the papers, notes and conversation it sent along, and what the AI wrote back)' };
  const typedOf = (x) => (x && (x.input != null ? x.input : x.typed)) || 0;
  const outOf = (x) => (x && (x.output != null ? x.output : Math.max(0, (x.total || 0) - (x.typed || 0)))) || 0;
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
    pop.append(lastLine(u.last));
    pop.append(el('div', { class: 'up-sec', text: 'Today' }),
      el('div', { class: 'up-stats' }, stat('output', outOf(t), 'rcv main', TIP.output), stat('input', typedOf(t), '', TIP.input)));
    // the last 7 days, stacked: input (what you typed) at the bottom, output on top
    const days = u.by_day || [];
    const max = Math.max(1, ...days.map((d) => typedOf(d) + outOf(d)));
    const chart = el('div', { class: 'up-chart', role: 'img',
      'aria-label': `Last 7 days: about ${fmt(outOf(u))} output and ${fmt(typedOf(u))} input you typed` });
    for (const d of days) {
      const typed = typedOf(d), got = outOf(d), all = typed + got;
      const col = el('div', { class: 'up-col', title: `${new Date(d.day + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'long', month: 'short', day: 'numeric' })}: about ${fmt(got)} output, ${fmt(typed)} input` });
      const stack = el('div', { class: 'up-stack' + (all ? '' : ' zero') });
      stack.style.height = all ? `${Math.max(4, Math.round((all / max) * 100))}%` : '1px';
      for (const [n, cls] of [[got, 'up-bar rcv'], [typed, 'up-bar']]) {
        if (n) { const b = el('div', { class: cls }); b.style.flexGrow = String(n); stack.append(b); }
      }
      col.append(el('div', { class: 'up-track' }, stack), el('div', { class: 'up-d', text: new Date(d.day + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'narrow' }) }));
      chart.append(col);
    }
    pop.append(el('div', { class: 'up-sec' }, 'Last 7 days', el('span', { class: 'up-key' },
      el('span', { class: 'k rcv' }), el('span', { text: 'Output', title: TIP.output }),
      el('span', { class: 'k' }), el('span', { text: 'Input', title: TIP.input }))), chart,
      el('div', { class: 'up-sum', text: `About ${fmt(outOf(u))} output and ${fmt(typedOf(u))} input in ${u.requests || 0} request${u.requests === 1 ? '' : 's'}` }));
    const top = (u.by_purpose || []).filter((p) => typedOf(p) + outOf(p) > 0)
      .sort((a, b) => outOf(b) - outOf(a)).slice(0, 4);
    if (top.length) {
      pop.append(el('div', { class: 'up-sec', text: 'Most used' }), el('ul', { class: 'up-list' }, top.map((p) =>
        el('li', {}, el('span', { class: 'nm', text: purposeName(p.purpose) }),
          el('span', { class: 'v', title: `${TIP.output}; ${TIP.input}`,
            text: `${fmt(outOf(p))} output · ${fmt(typedOf(p))} input` })))));
    }
    const S = window.__rbSettings;
    pop.append(el('div', { class: 'up-level' }, el('span', { text: `Level: ${LEVEL[data.level] || data.level || '—'}` }),
      S && S.open ? el('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Change in Settings',
        onclick: () => { close(false); S.open('usage'); } }) : null),
      el('p', { class: 'up-p', text: u.reported ? 'Counted in tokens as your agent reports them: the count your plan goes by. Input and output together are what research brain used of it.' : 'Estimated as characters ÷ 4 (your agent reported no token counts). Input and output together are what research brain used.' }));
  }

  function place() {
    const r = btn.getBoundingClientRect();
    const w = Math.min(320, window.innerWidth - 32);
    pop.style.width = `${w}px`;
    pop.style.top = `${Math.round(r.bottom + 8)}px`;
    pop.style.left = `${Math.round(Math.max(16, Math.min(window.innerWidth - w - 16, r.right - w)))}px`;
  }
  function open() {
    if (data && dataDay !== dayNow()) data = null;  // yesterday's numbers are never shown as today's
    paint(); place();
    pop.hidden = false;
    btn.setAttribute('aria-expanded', 'true');
    pop.focus({ preventScroll: true });
    load(); loadPlan().then(() => {
      const a = activePlan();
      if (a && a.refreshable && (!(a.windows || []).length || a.windows.some((w) => w.stale))) refreshLivePlan();
    });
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
  // (or wakes from sleep); an open popover reads its numbers again too, and a new day is never shown as the old one
  function refresh() {
    loadPlan();
    if (!pop.hidden) load();
    else if (data && dataDay !== dayNow()) data = null;
  }
  loadPlan();
  setInterval(() => { if (!document.hidden) refresh(); }, 120000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
  window.addEventListener('focus', refresh);
  window.addEventListener('pageshow', (e) => { if (e.persisted) refresh(); });

  const C = window.RB && window.RB.commands;
  if (C && C.layer) C.layer({ id: 'usage-pop', order: 90, isOpen: () => !pop.hidden, close: () => close(true) });
  if (C && C.register) {
    C.register({ id: 'ai.usage', title: 'Show AI usage', group: 'General',
      description: 'What research brain sent to your agent and what it wrote back, today and this week.',
      aliases: ['tokens', 'usage', 'limits', 'plan', 'input', 'output', 'sent', 'received'], run: () => open() });
  }
  window.__rbUsage = { open, close, purposeName, refresh: () => { loadPlan(); return load(); } };
})();
