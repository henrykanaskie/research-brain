/* research_brain — Research mode for "Ask your library".
 * Quick (the default) is the one-shot answer from pre-retrieved passages. Research lets Claude search
 * the library itself with research_brain's own read-only tools: several searches, opening pages,
 * following citations, consulting memory. Steps stream in as a compact trail above the answer
 * (POST /api/research/stream, see API.md), and the trail folds away once the answer is done.
 * Claude can only read the library here; the notice in the answer mode's menu says so (static/chatui.js puts it there).
 * Depends on window.__rb from app.js (renderChat calls renderMsg for research messages; sendChat
 * hands over to send() when Research is on).
 */
(() => {
  'use strict';
  const rb = window.__rb;
  if (!rb) return;
  const { S, h, toast, toastErr, renderMD } = rb;
  const $ = (sel, root = document) => root.querySelector(sel);
  const LS = {
    get(k, d) { try { const v = localStorage.getItem('rb.' + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem('rb.' + k, JSON.stringify(v)); } catch { /* private window */ } },
  };
  const NOTICE = () => `${RB.AIName()} can only read your library here — it can’t browse, click, or touch anything else.`;

  const CSS = `
  .rs-mode { display: flex; align-items: center; gap: 12px; margin: 0 0 8px; flex-wrap: wrap; }
  .rs-seg { display: inline-flex; border: 1px solid var(--rule); border-radius: 3px; overflow: hidden; }
  .rs-seg button { all: unset; cursor: pointer; font: 500 12.5px/1 var(--sans); color: var(--ink-2); padding: 7px 12px; }
  .rs-seg button + button { border-left: 1px solid var(--rule); }
  .rs-seg button[aria-pressed="true"] { background: var(--ink); color: var(--sheet); }
  .rs-seg button:focus-visible { outline: 2px solid var(--ink); outline-offset: -2px; }
  .rs-notice { flex-basis: 100%; font-size: 12px; color: var(--ink-2); line-height: 1.4; }
  .rs-trail { margin: 0 0 10px; font-size: 12.5px; color: var(--ink-2); }
  .rs-trail > summary { cursor: pointer; list-style: none; display: flex; gap: 8px; align-items: baseline; padding: 2px 0; }
  .rs-trail > summary::-webkit-details-marker { display: none; }
  .rs-trail > summary::before { content: ''; width: 0; height: 0; border: 4px solid transparent; border-left: 5px solid var(--ink-2); transform: translateY(1px); }
  .rs-trail[open] > summary::before { transform: rotate(90deg) translateX(1px); }
  .rs-saying { font-size: 12.5px; color: var(--ink-2); margin: 0 0 6px; }
  .rs-saying:empty { display: none; }
  .rs-steps { list-style: none; margin: 4px 0 0; padding: 0 0 0 2px; display: flex; flex-direction: column; gap: 3px; }
  .rs-step { display: grid; grid-template-columns: 14px 1fr auto; gap: 6px; align-items: baseline; line-height: 1.4; }
  .rs-step .mk { width: 6px; height: 6px; border-radius: 50%; border: 1px solid var(--machine); transform: translateY(-1px); }
  .rs-step.done .mk { background: var(--machine); }
  .rs-step.error .mk { border-color: var(--red); background: var(--red); }
  .rs-step.running .mk { animation: rsPulse 1s ease-in-out infinite alternate; }
  @keyframes rsPulse { from { opacity: .25; } }
  @media (prefers-reduced-motion: reduce) { .rs-step.running .mk { animation: none; } }
  .rs-step .lb { color: var(--ink); overflow-wrap: anywhere; }
  .rs-step .lb .cite { font-size: 12px; }
  .rs-step .nt { color: var(--ink-2); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .rs-step.error .nt { color: var(--red); white-space: normal; }
  .rs-time { font-variant-numeric: tabular-nums; }
  `;
  const style = document.createElement('style');
  style.textContent = CSS;
  document.head.appendChild(style);

  // ====================================================================== mode toggle
  // Novelty (static/novelty.js): what you type is an idea, checked against the published literature
  // Deep research (static/novelty.js too): a topic, searched across every paper index, written up as a report
  const MODES = ['quick', 'research', 'novelty', 'deep'];
  const R = { mode: MODES.includes(LS.get('chatMode', 'quick')) ? LS.get('chatMode', 'quick') : 'quick', fast: !!LS.get('researchFast', false) };
  const form = $('#chat-form');
  const bar = h('div', { class: 'rs-mode' });
  const seg = h('div', { class: 'rs-seg', role: 'group', 'aria-label': 'Answer mode' });
  const bQuick = h('button', { type: 'button', text: 'Quick', title: 'One answer from the most relevant passages (fast)', onclick: () => setMode('quick') });
  const bRes = h('button', { type: 'button', text: 'Research', title: `${RB.AIName()} searches your library itself: several searches, opens pages, follows citations`, onclick: () => setMode('research') });
  const bNov = h('button', { type: 'button', text: 'Novelty', title: 'Describe an idea: how many papers already did something like it, and how close they came. You see the searches before anything is sent.', onclick: () => setMode('novelty') });
  const bDeep = h('button', { type: 'button', text: 'Deep research', title: 'Name a subject: your AI searches every paper index, screens every abstract, follows citations until they turn up nothing new, reads the best papers in full and writes a report. You choose Thorough or Exhaustive, and see the searches first.', onclick: () => setMode('deep') });
  seg.append(bQuick, bRes, bNov, bDeep);
  // the faster model: a small toggle in the question box's bar (static/chatui.js puts it there), for Research only
  const fast = h('button', { type: 'button', class: 'btn btn-icon rs-fast', id: 'btn-chat-fast' });
  fast.innerHTML = '<svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 2.5 4.5 11.2h5l-1 6.3 6.5-8.7h-5z"/></svg><span class="rs-fast-lbl">Fast</span>';
  fast.addEventListener('mousedown', (e) => e.preventDefault());  // keep the question focused
  fast.addEventListener('click', () => { R.fast = !R.fast; LS.set('researchFast', R.fast); paintFast(); });
  function paintFast() {
    fast.setAttribute('aria-pressed', String(R.fast));
    fast.classList.toggle('on', R.fast);
    fast.setAttribute('aria-label', 'Faster model');
    fast.title = R.fast ? 'Faster model: on. Research uses a lighter model (RB_AGENT_FAST_MODEL, default haiku). Click to use the usual one'
      : 'Use a faster, lighter model for this research (RB_AGENT_FAST_MODEL, default haiku)';
  }
  paintFast();
  const notice = h('div', { class: 'rs-notice', text: NOTICE() });
  bar.append(seg, fast, notice);
  if (form) form.insertBefore(bar, form.firstChild);

  function setMode(m) {
    R.mode = MODES.includes(m) ? m : 'quick';
    LS.set('chatMode', R.mode);
    paintMode();
  }
  function paintMode() {
    bQuick.setAttribute('aria-pressed', String(R.mode === 'quick'));
    bRes.setAttribute('aria-pressed', String(R.mode === 'research'));
    bNov.setAttribute('aria-pressed', String(R.mode === 'novelty'));
    bDeep.setAttribute('aria-pressed', String(R.mode === 'deep'));
    notice.hidden = R.mode !== 'research';
    paintFastShown();
    const ta = $('#chat-input');
    const scoped = window.__rb && window.__rb.S && window.__rb.S.chatPaper;
    if (ta && R.mode === 'novelty') ta.placeholder = 'Describe your idea: the problem, your approach, the setting';
    else if (ta && R.mode === 'deep') ta.placeholder = 'Name a subject for deep research: what you want the literature on';
    else if (ta && scoped) ta.placeholder = 'Ask anything about this paper';
    else if (ta) ta.placeholder = R.mode === 'research' ? `Ask a question for ${RB.aiName()} to research in your library` : 'Ask about your papers and notes';
  }
  // Research (and so the faster model) applies to the whole library only: a paper, regions or General hide it
  function paintFastShown() {
    const show = R.mode === 'research' && !document.body.classList.contains('chat-scoped');
    if (fast.hidden === show) fast.hidden = !show;
  }
  new MutationObserver(paintFastShown).observe(document.body, { attributes: true, attributeFilter: ['class'] });
  paintMode();

  // ====================================================================== the stream
  /** POST + read the research SSE stream. on(event, data) for step / delta / reset; resolves with `done`. */
  async function stream(body, on, signal) {
    const opt = { method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream', ...(window.RBDrafts.lib ? { 'X-RB-Library': encodeURIComponent(window.RBDrafts.lib) } : {}) }, body: JSON.stringify(body) };
    if (signal) { opt.signal = signal; if (rb.stoppable) rb.stoppable(opt, signal); }  // Stop ends the research on the server too
    const res = await fetch('/api/research/stream', opt);
    if (!res.ok) {
      let d = null;
      try { d = await res.json(); } catch { /* not json */ }
      const err = new Error((d && typeof d.detail === 'string') ? d.detail : `Research failed (HTTP ${res.status})`);
      err.status = res.status; err.data = d;
      throw err;
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = '', done = null;
    const handle = (frame) => {
      let ev = 'message';
      const data = [];
      for (const line of frame.split('\n')) {
        if (line.startsWith('event:')) ev = line.slice(6).trim();
        else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''));
      }
      if (!data.length) return;
      let d;
      try { d = JSON.parse(data.join('\n')); } catch { return; }
      if (ev === 'done') done = d;
      else if (ev === 'error') throw new Error(d.detail || 'Research failed');
      else on(ev, d);
    };
    for (;;) {
      const { value, done: end } = await reader.read();
      if (value) buf += dec.decode(value, { stream: true });
      buf = buf.replace(/\r\n?/g, '\n');
      let i;
      while ((i = buf.indexOf('\n\n')) !== -1) { const f = buf.slice(0, i); buf = buf.slice(i + 2); handle(f); }
      if (end) break;
    }
    if (buf.trim()) handle(buf);
    if (!done) throw new Error('The research stream ended early');
    if (window.RBBlocks) window.RBBlocks.wrote(done.answer || done.text || '');  // (its blocks may be fixed without a click)
    return done;
  }

  function wants(opts) {
    if (opts && opts.mode) return opts.mode === 'research';
    return R.mode === 'research';
  }

  async function send(question, { fast: f } = {}) {
    if (S.chatBusy) return;
    if (rb.claudeBlocked && rb.claudeBlocked()) return;
    const history = S.chat.filter((m) => !m.pending && !m.error && !rb.unanswered(m)).map((m) => ({ role: m.role, content: m.content, ...rb.drewOn(m) }));
    const userMsg = { role: 'user', content: question };
    const msg = { role: 'assistant', mode: 'research', pending: true, start: Date.now(), steps: [], live: '', question };
    S.chat.push(userMsg, msg);
    rb.saveAsked(question);  // as it is asked (static/app.js)
    S.chatBusy = true;
    // Stop (the button, Esc: app.js stopChat) ends the research; what was written so far stays, marked Stopped
    const ctl = window.AbortController ? new AbortController() : null;
    S.chatStopped = false;
    S.chatStop = ctl ? () => ctl.abort() : null;
    if (rb.chatSent) rb.chatSent();  // your message glides to the top; the answer is written below it
    rb.renderChat();
    const log = $('#chat-log');
    // revealed at a steady pace (static/app.js streamRenderer); msg.live is what is shown so far
    const live = rb.streamRenderer((text) => {
      msg.live = text || ' ';
      const el = log && log.querySelector('.rs-live:last-of-type');
      if (!el) { rb.renderChat(); return; }
      rb.paintLiveMD(el, text);  // only the block being written; scrolled up to read: what you read stays put
    }, { reveal: true });
    let text = '', answering = false;
    try {
      const r = await stream({ question, history, fast: f === undefined ? R.fast : !!f }, (ev, d) => {
        if (ev === 'step') {
          const i = msg.steps.findIndex((s) => s.id === d.id);
          if (i === -1) msg.steps.push(d); else msg.steps[i] = d;
          paintTrail(msg);
        } else if (ev === 'delta') {
          text += d.text;
          // A line the agent writes before a step ("I'll look for the breathing mode measurements") is what it is
          // doing, not the start of the answer: it was written into the answer, then wiped when the step began
          // (the owner, 2026-12-17: "the ai starts responding but then cuts off and gives another response").
          // What is written shows as the answer once it is more than such a line; until then, under the steps.
          if (!answering && !isAnswer(text)) { paintSaying(msg, text); return; }
          if (!answering) { answering = true; msg.saying = ''; msg.live = ' '; rb.renderChat(); }
          live.push(text);
        } else if (ev === 'reset') {
          text = ''; answering = false; msg.live = ''; live.cancel(); rb.renderChat();
        }
      }, ctl && ctl.signal);
      await live.drain();
      Object.assign(msg, { pending: false, live: '', saying: '', content: r.answer || text, sources: r.sources || [], passages: r.passages || [], ...(r.given ? { given: r.given } : {}), ...(r.left_out ? { left_out: r.left_out } : {}),
        ...(r.citecheck ? { citecheck: r.citecheck } : {}),  // static/citecheck.js marks what could not be confirmed
        steps: r.steps || msg.steps, timing: r.timing || {}, ended: r.ended, elapsed: Date.now() - msg.start });
    } catch (e) {
      live.cancel();
      if (ctl && ctl.signal.aborted) {  // stopped: the answer so far is kept
        Object.assign(msg, { pending: false, live: '', content: text.trim(), cut: true, stopped: !!S.chatStopped,
          steps: msg.steps.map((s) => (s.status === 'running' ? { ...s, status: 'done', note: 'stopped' } : s)), ended: 'stopped', elapsed: Date.now() - msg.start });
        return;
      }
      if (rb.usageHeld && rb.usageHeld(e)) {  // held back at the plan warning: back in the box, not an error
        rb.takeOut(S.chat.indexOf(msg) - 1); rb.persistChat();
        const ta = $('#chat-input');
        if (ta) { ta.value = ta.value.trim() ? `${question}\n${ta.value}` : question; ta.dispatchEvent(new Event('input')); }
        toast(rb.usageNote(e), 'info', { ms: 8000 });
        return;
      }
      userMsg.failed = true;
      Object.assign(msg, { pending: false, error: true, live: '', content: e.message });
      if ($('#chat').hidden) toastErr(e, "Research couldn't finish");
    } finally {
      S.chatBusy = false; S.chatStop = null; S.chatStopped = false;
      rb.renderChat();
      if (rb.chatDone) rb.chatDone();  // send what was queued meanwhile (static/app.js)
    }
  }

  // ====================================================================== rendering
  function stepRow(s) {
    const note = s.status === 'running' ? '' : (s.note || '');
    return h('li', { class: `rs-step ${s.status || 'done'}` }, h('span', { class: 'mk', 'aria-hidden': 'true' }),
      h('span', { class: 'lb', html: renderMD(s.label, { inline: true }) }),
      h('span', { class: 'nt', text: note }));
  }
  function summaryText(m) {
    const calls = (m.steps || []).filter((s) => !['seed', 'finish', 'init'].includes(s.tool)).length;
    const secs = ((m.timing && m.timing.total_ms) || m.elapsed || 0) / 1000;
    const how = calls ? `${calls} tool call${calls === 1 ? '' : 's'}` : 'answered from the first search';
    const end = m.ended === 'budget' ? ', time budget reached' : m.ended === 'max_turns' ? ', step limit reached' : m.ended === 'stopped' ? ', stopped' : '';
    return `Researched in ${secs.toFixed(1)} s: ${how}${end}`;
  }
  function trail(m) {
    const d = h('details', { class: 'rs-trail' });
    d.open = !!m.trailOpen;
    d.addEventListener('toggle', () => { m.trailOpen = d.open; });
    const sum = h('summary', {}, m.pending ? h('span', {}, 'Researching ', h('span', { class: 'rs-time', 'data-start': m.start, text: '0 s' })) : h('span', { text: summaryText(m) }));
    d.append(sum, h('ol', { class: 'rs-steps' }, (m.steps || []).map(stepRow)));
    return d;
  }
  /** More than a line said before a step: a second paragraph, a heading, a list or a table, or longer than a line is. */
  const isAnswer = (t) => t.length > 240 || /\n[^\S\n]*\n\s*\S|^\s*(#{1,6}\s|[-*]\s|\d+\.\s|\|)/m.test(t);
  /** What the agent says it is doing, under its steps while it researches (not kept once it has answered). */
  function paintSaying(m, text) {
    m.saying = text.trim();
    const els = document.querySelectorAll('#chat-log .rs-saying');
    const el = els[els.length - 1];
    if (!el || !m.pending) { rb.renderChat(); return; }
    el.textContent = m.saying;
  }
  function paintTrail(m) {
    const els = document.querySelectorAll('#chat-log .rs-trail');
    const el = els[els.length - 1];
    if (!el || !m.pending) { rb.renderChat(); return; }
    rb.chatKeep(() => el.querySelector('.rs-steps').replaceChildren(...m.steps.map(stepRow)));
  }
  setInterval(() => {
    for (const t of document.querySelectorAll('.rs-time[data-start]')) t.textContent = `${Math.round((Date.now() - Number(t.dataset.start)) / 1000)} s`;
  }, 500);

  function renderMsg(m, i) {
    if (m.role !== 'assistant') return null;
    const head = (label) => h('div', { class: 'machine-head' }, h('span', { text: label }));
    if (m.error) {
      return h('div', { class: 'msg error' }, h('div', { class: 'msg-role', text: "Research couldn't finish" }), h('div', { class: 'msg-body', text: m.content }),
        (m.steps || []).length ? trail(m) : null,
        h('div', { class: 'actions' }, h('button', { class: 'btn btn-sm needs-claude', type: 'button', text: 'Retry', onclick: () => retry(i) })));
    }
    if (m.pending) {
      const lbl = m.live ? `${RB.AIName()}, writing…` : `${RB.AIName()}, researching…`;
      const hd = h('div', { class: 'machine-head' },
        h('span', { class: 'think-lbl', text: lbl }),
        rb.thinkMark ? rb.thinkMark({ mode: 'research' }) : null);
      return h('div', { class: 'msg assistant' }, h('div', { class: 'machine streaming', 'aria-live': 'polite' },
        hd, trail(m),
        m.live ? null : h('div', { class: 'rs-saying', text: m.saying || '' }),
        m.live ? h('div', { class: 'msg-body md rs-live', html: rb.partialMD(m.live) }) : null));
    }
    const src = (m.sources || []).length ? h('details', { class: 'sources' },
      h('summary', { class: 'lbl' }, 'Sources ', h('span', { class: 'psg-count', text: String(m.sources.length) })),
      h('div', { class: 'src-list' }, m.sources.map((s) => h('button', { type: 'button', class: 'src', title: s.title, onclick: () => rb.openNote(s.id, { center: true }) },
        h('span', { class: 'tdot ' + rb.nodeType(s.id) }), h('span', { class: 't', text: s.title || s.id }),
        s.cited ? h('span', { class: 's', text: 'cited' }) : null)))) : null;
    const hd = head(`${RB.AIName()}, researched`);
    if (window.RBCopy) hd.append(window.RBCopy.button(() => (window.__rbRegionEdit ? window.__rbRegionEdit.strip(m.content || '') : (m.content || '')).trim(), { cls: 'msg-act msg-copy' }));  // static/codeblocks.js
    return h('div', { class: 'msg assistant' + (m.stopped ? ' stopped' : '') }, h('div', { class: 'machine' },
      hd, trail(m),
      // region changes it proposes: a card with Apply (static/regionedit.js), not the JSON
      h('div', { class: 'msg-body md', html: renderMD(window.__rbRegionEdit ? window.__rbRegionEdit.strip(m.content) : m.content) }),
      m.stopped ? h('div', { class: 'msg-stopped', text: 'Stopped' }) : null,
      window.__rbRegionEdit ? window.__rbRegionEdit.card(m) : null, src, rb.chatPassages(m), window.__rbPrivacy ? window.__rbPrivacy.leftOutLine(m) : null));
  }
  function retry(i) {
    const m = S.chat[i];
    if (!m || !m.error || S.chatBusy) return;
    rb.takeOut(i - 1);
    send(m.question);
  }

  // ====================================================================== commands (static/commands.js, if present)
  function register() {
    const reg = window.RB && window.RB.commands && window.RB.commands.register;
    if (!reg) return;
    const cmds = [
      { id: 'research.toggle', title: 'Toggle research mode', group: 'Research', keys: 'Alt+R', allowInInput: true,
        description: 'Switches Ask your library between Quick (one answer) and Research (the AI searches your library itself).',
        aliases: ['agent', 'deep', 'quick', 'mode', 'search library'],
        run: () => { setMode(R.mode === 'research' ? 'quick' : 'research'); rb.openChat(); toast(R.mode === 'research' ? `Research mode: ${RB.aiName()} searches your library itself.` : 'Quick mode.', 'info'); } },
      { id: 'research.ask', title: 'Ask with research', group: 'Research',
        description: 'Sends the question in the chat box in Research mode, whatever the toggle says.',
        aliases: ['research question', 'investigate', 'deep search'],
        when: () => !S.chatBusy,
        run: () => {
          rb.openChat();
          const ta = $('#chat-input');
          const q = ta && ta.value.trim();
          if (!q) { setMode('research'); ta && ta.focus(); return; }
          ta.value = ''; ta.style.height = '';
          send(q);
        } },
    ];
    for (const c of cmds) { try { reg(c); } catch (e) { console.error(e); } }
  }
  register();

  // trail: the steps of a research run, also drawn above a make that researched first (static/makelevel.js)
  window.__rbResearch = { wants, send, renderMsg, setMode, trail, get mode() { return R.mode; }, get NOTICE() { return NOTICE(); } };
})();
