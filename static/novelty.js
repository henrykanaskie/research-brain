/* research_brain — Novelty check, a mode of "Ask your library" next to Quick and Research.
 * You describe an idea and send it (or right-click selected text: "Check novelty", or the command novelty.check).
 * 1. The answer card shows the preview: the idea split into parts (by your AI agent) and the searches that will
 *    go to OpenAlex and arXiv. You can edit both; nothing goes to a paper index until "Check novelty".
 * 2. It runs in the background (app/novelty.py): searches, follows the citations of the closest hits, scores
 *    every paper against the idea and each part on this computer, and the AI reads the closest abstracts. The
 *    card follows it, and you're told when it's done (a toast with Open report when the chat isn't showing it).
 * 3. The card ends as a short report; Full report opens a sheet: very close / overlaps in part / background,
 *    which parts each paper covers (● covers, ◐ touches, ○ not), what none of them does, similar work by year,
 *    Add to library. A started check is saved with the conversation (its run id), so it comes back with it.
 * Deep research (the "Deep research" mode) runs the same way on a topic: you see its aspects and searches, pick
 * Thorough or Exhaustive, and it runs the deep search (app/deepsearch.py): every index, every abstract screened,
 * new searches in the field's words, citations to saturation, the best papers read in full. The card ends as the
 * report itself, its citations [P3] clickable (the paper, Open, Add to library), the papers it found and "What was
 * examined" (searches, rounds, what was read in full and what wasn't). A novelty check can run as deep too.
 * Server: /api/novelty* (app/novelty_api.py), POST /api/import/lookup to add. Needs window.__rb.
 */
(() => {
  'use strict';
  const rb = window.__rb;
  if (!rb) return;
  const { S, h, api, toast, toastErr, truncate, fmtDate } = rb;
  const $ = (sel, root = document) => root.querySelector(sel);
  const enc = encodeURIComponent;
  const CMD = window.RB && window.RB.commands;

  const BAND = { close: 'Very close', partial: 'Overlaps in part', background: 'Background' };
  const BAND_HINT = {
    close: 'Does essentially what the idea says',
    partial: 'Shares some of the idea’s parts',
    background: 'Same area, a different aim; or prior work the close papers keep citing',
  };
  const STAGE = { searching: 'Searching OpenAlex, arXiv and your library', citations: 'Following citations of the closest papers',
    scoring: 'Comparing every paper with your idea', reading: 'Your AI is reading the closest abstracts', done: 'Done' };
  // a deep run's stages (app/deepsearch.py)
  const DEEP_STAGE = { searching: 'Searching OpenAlex, arXiv, Semantic Scholar and your library', screening: 'Your AI is screening every abstract',
    citations: 'Following citations', reading: 'Downloading free copies to read in full', notes: 'Your AI is reading the full texts',
    writing: 'Your AI is writing the report', judging: 'Your AI is comparing the closest papers with your idea', done: 'Done' };
  const DEPTH = {
    quick: { label: 'Quick', about: 'A few searches, the 15 closest abstracts read. About a minute or two.', queries: 5 },
    thorough: { label: 'Thorough', about: 'Every index, up to ~500 abstracts screened, citations followed until they turn up nothing new, ~25 papers read in full. About 10 to 20 minutes; roughly 10 to 20 questions’ worth of your plan.', queries: 15 },
    exhaustive: { label: 'Exhaustive', about: 'Up to ~1500 abstracts screened, more searches and citation rounds, ~60 papers read in full. About 30 to 60 minutes, and a large share of a 5-hour window.', queries: 15 },
  };
  const isDeep = (x) => !!x && (x.depth === 'thorough' || x.depth === 'exhaustive');
  const isTopic = (x) => !!x && x.kind === 'topic';
  const NAME = (x) => (isTopic(x) ? 'Deep research' : isDeep(x) ? 'Deep novelty check' : 'Novelty check');
  const DOT = ['○', '◐', '●'];
  const DOT_WORD = ['doesn’t cover', 'touches', 'covers'];

  const STYLE = `
  .nv-idea { font: italic 15px/1.5 var(--serif); color: var(--ink-2); margin: 0 0 14px; border-left: 2px solid var(--rule); padding-left: 10px; }
  .nv-h { font: 600 13px var(--sans); color: var(--ink); margin: 18px 0 6px; display: flex; gap: 8px; align-items: baseline; }
  .nv-h .sub { font-weight: 400; color: var(--ink-2); }
  .nv-row { display: flex; gap: 6px; align-items: center; margin-bottom: 6px; }
  .nv-row input { box-sizing: border-box; height: 30px; border: 1px solid var(--rule); border-radius: var(--r, 3px); background: var(--sheet); color: var(--ink); font: 13.5px var(--sans); padding: 0 8px; min-width: 0; }
  .nv-row input.nv-name { width: 110px; flex: none; font-weight: 500; }
  .nv-row input.nv-text { flex: 1; }
  .nv-row .btn { height: 26px; padding: 0 8px; }
  .nv-note { font-size: 12px; color: var(--ink-3); line-height: 1.5; margin: 6px 0 0; }
  .nv-note.warn { color: var(--ink-2); }
  .nv-go { display: flex; gap: 8px; align-items: center; margin-top: 18px; flex-wrap: wrap; }
  .nv-go .sp { flex: 1; }
  .nv-meta { font-size: 12.5px; color: var(--ink-2); font-variant-numeric: tabular-nums; display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: baseline; }
  .nv-meta .sp { flex: 1; }
  .nv-meta .btn { height: 24px; font-size: 12px; }
  .nv-err { color: var(--red); font-size: 13px; margin-top: 8px; }
  .nv-bands { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin: 14px 0 4px; }
  .nv-band { border: 1px solid var(--rule); border-radius: var(--r, 3px); padding: 8px 10px; background: var(--sheet); }
  .nv-band .n { font: 500 22px/1.1 var(--display, var(--serif)); color: var(--ink); font-variant-numeric: tabular-nums; }
  .nv-band .l { font-size: 12px; color: var(--ink-2); margin-top: 2px; }
  .nv-band.close .n { color: var(--red); }
  .nv-new { font-size: 12.5px; color: var(--red); margin-top: 6px; }
  .nv-verdict { margin-top: 12px; }
  .nv-years { display: flex; align-items: flex-end; gap: 2px; height: 34px; margin-top: 4px; }
  .nv-years span { flex: 1; min-width: 3px; max-width: 14px; background: var(--ink-3); border-radius: 1px 1px 0 0; }
  .nv-years-l { display: flex; justify-content: space-between; font-size: 11px; color: var(--ink-3); font-variant-numeric: tabular-nums; max-width: calc(var(--n, 10) * 16px); }
  .nv-legend { font-size: 12px; color: var(--ink-3); margin: 4px 0 0; }
  .nv-legend b { font-weight: 500; color: var(--ink-2); }
  .nv-paper { padding: 11px 0; border-top: 1px solid var(--rule); }
  .nv-paper:first-of-type { border-top: 0; }
  .nv-title { all: unset; cursor: pointer; font: 15px/1.35 var(--serif); color: var(--ink); }
  .nv-title:hover { text-decoration: underline; text-underline-offset: 3px; text-decoration-color: var(--ink-2); }
  .nv-by { font-size: 12px; color: var(--ink-2); margin-top: 3px; display: flex; flex-wrap: wrap; column-gap: 10px; }
  .nv-by .new { color: var(--red); font-weight: 500; }
  .nv-parts { display: flex; flex-wrap: wrap; gap: 4px 12px; margin-top: 5px; font-size: 12px; color: var(--ink-2); }
  .nv-parts .d { font-size: 13px; color: var(--ink); margin-right: 3px; }
  .nv-parts .p0 { color: var(--ink-3); }
  .nv-why { font: 13px/1.5 var(--sans); color: var(--machine, var(--ink-2)); margin-top: 5px; }
  .nv-via { font-size: 12px; color: var(--ink-3); margin-top: 3px; }
  .nv-acts { display: flex; gap: 4px; margin-top: 7px; flex-wrap: wrap; }
  .nv-acts .btn { height: 24px; font-size: 12px; padding: 0 8px; }
  details.nv-bg { margin-top: 16px; }
  details.nv-bg > summary { cursor: pointer; font: 600 13px var(--sans); color: var(--ink-2); }
  .nv-past { margin-top: 26px; font-size: 12.5px; color: var(--ink-2); }
  .nv-past button { all: unset; cursor: pointer; display: block; padding: 4px 0; color: var(--ink-2); }
  .nv-past button:hover { color: var(--ink); text-decoration: underline; }
  .nv-past button.on { color: var(--ink); font-weight: 500; }
  .nv-fine { font-size: 12px; color: var(--ink-3); line-height: 1.5; margin-top: 22px; }
  .nv-card .nv-h:first-of-type { margin-top: 4px; }
  .nv-card .nv-row input.nv-name { width: 92px; }
  .nv-card .nv-go { margin-top: 10px; }
  .nv-card .nv-meta { margin-bottom: 2px; }
  .nv-bands.sm { gap: 6px; margin: 8px 0; }
  .nv-bands.sm .nv-band { padding: 6px 8px; }
  .nv-bands.sm .n { font-size: 18px; }
  .nv-bands.sm .l { font-size: 11.5px; }
  .nv-verdict-t { margin: 6px 0 4px; font-weight: 500; }
  .nv-unc { margin: 4px 0 8px; }
  .nv-unc .md, .nv-unc p { display: inline; margin: 0; }
  .nv-mini { padding: 6px 0; border-top: 1px solid var(--rule); font: 14px/1.4 var(--serif); }
  .nv-mini a { color: var(--ink); }
  .nv-mini .yr { color: var(--ink-2); font: 12px var(--sans); }
  .nv-mini .nv-why { font-size: 12.5px; margin-top: 3px; }
  .nv-tag { font: 500 10.5px/1 var(--sans); text-transform: uppercase; letter-spacing: .04em; padding: 2px 5px; border-radius: 3px; margin-right: 6px; vertical-align: 2px; border: 1px solid var(--rule); color: var(--ink-2); }
  .nv-tag.close { color: var(--red); border-color: var(--red); }
  .nv-depth { display: inline-flex; align-self: flex-start; width: max-content; max-width: 100%; border: 1px solid var(--rule); border-radius: 3px; overflow: hidden; margin-top: 4px; }
  .nv-depth button { all: unset; cursor: pointer; font: 500 12.5px/1 var(--sans); color: var(--ink-2); padding: 7px 12px; }
  .nv-depth button + button { border-left: 1px solid var(--rule); }
  .nv-depth button[aria-pressed="true"] { background: var(--ink); color: var(--sheet); }
  .nv-depth button:focus-visible { outline: 2px solid var(--ink); outline-offset: -2px; }
  .nv-progress { font-size: 12.5px; color: var(--ink-2); font-variant-numeric: tabular-nums; margin-top: 4px; }
  .nv-report { margin-top: 8px; }
  .nv-report h2 { font: 600 15px/1.3 var(--sans); margin: 16px 0 6px; }
  .nv-report h3 { font: 600 13.5px/1.3 var(--sans); margin: 12px 0 4px; }
  .nv-cite { all: unset; cursor: pointer; font: 500 11.5px/1 var(--sans); color: var(--machine, var(--ink-2)); padding: 1px 3px; border-radius: 3px;
    border: 1px solid color-mix(in srgb, var(--machine, var(--ink-2)) 35%, transparent); vertical-align: 1px; margin: 0 1px; white-space: nowrap; }
  .nv-cite:hover, .nv-cite[aria-expanded="true"] { background: color-mix(in srgb, var(--machine, var(--ink-2)) 12%, transparent); }
  .nv-cite:focus-visible { outline: 2px solid var(--ink); outline-offset: 1px; }
  .nv-pop { position: fixed; z-index: 70; box-sizing: border-box; width: min(420px, calc(100vw - 24px)); max-height: 60vh; overflow: auto; background: var(--sheet);
    border: 1px solid var(--rule); border-radius: 8px; padding: 2px 12px 8px; box-shadow: 0 12px 32px -12px color-mix(in srgb, var(--ink) 30%, transparent); }
  .nv-pop .nv-paper { border-top: 0; }
  details.nv-cov, details.nv-list { margin-top: 12px; }
  details.nv-cov > summary, details.nv-list > summary { cursor: pointer; font: 600 13px var(--sans); color: var(--ink-2); }
  .nv-funnel { list-style: none; margin: 8px 0 0; padding: 0; font-size: 13px; line-height: 1.6; font-variant-numeric: tabular-nums; }
  .nv-funnel b { font-weight: 600; }
  .nv-rec { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 10px 0 2px; }
  .nv-rec .l { font-size: 12.5px; color: var(--ink-2); margin-right: 2px; }
  .nv-qs { width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 6px; font-variant-numeric: tabular-nums; }
  .nv-qs td, .nv-qs th { text-align: left; padding: 3px 6px 3px 0; border-top: 1px solid var(--rule); vertical-align: top; }
  .nv-qs th { font-weight: 500; color: var(--ink-3); border-top: 0; }
  .nv-qs td.n { text-align: right; color: var(--ink-2); }
  .nv-qs td.err { color: var(--red); }
  .nv-cov .nv-note { margin-top: 4px; }
  .nv-mini .nv-acts { margin-top: 4px; }
  @media (max-width: 560px) { .nv-bands { grid-template-columns: 1fr; } .nv-row input.nv-name { width: 84px; } }
  `;
  const style = document.createElement('style');
  style.id = 'rb-novelty-style';
  style.textContent = STYLE;
  document.head.appendChild(style);

  const N = { body: null, note: null, run: null, runs: [], pollT: null, told: new Set(), watching: new Set() };

  function sheet(title, fill) {
    if (!CMD || !CMD.panel) return;
    clearTimeout(N.pollT);
    CMD.panel({ title, wide: true, className: 'nv-sheet', render: (body) => { N.body = body; fill(body); } });
  }
  const live = () => N.body && N.body.isConnected;
  /** Fill the sheet (skipping the parts that don't apply: null). */
  const put = (...kids) => N.body.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== ''));

  // ====================================================================== in Ask: the Novelty mode
  // You type the idea and send it. The answer is a card in the chat: first the preview (the parts and the
  // searches, both editable, and what will be sent where), then "Check novelty" starts the run in the
  // background; the card follows it and ends as a short report with Full report.
  const RUNS = new Map();   // run id -> the run, as last fetched
  const joined = (t, x) => { t = (t || '').trim(); x = (x || '').trim(); return !t || !x ? t || x : `${t}${/[.?!:]$/.test(t) ? '' : '.'} ${x}`; };
  const aiName = () => (window.RB && RB.aiName ? RB.aiName() : 'your AI');
  const AIName = () => (window.RB && RB.AIName ? RB.AIName() : 'Your AI');  // to start a sentence with
  const running = (r) => r && (r.running || r.status === 'running');

  const modeNow = (opts) => (opts && opts.mode) || (window.__rbResearch && window.__rbResearch.mode) || '';
  /** Novelty mode, or Deep research: both run here. */
  function wants(opts) {
    const m = modeNow(opts);
    return m === 'novelty' || m === 'deep';
  }

  /** Put text in Ask's box, in Novelty mode (or Deep research), ready to send (right-click "Check novelty", the commands). */
  function compose(text = '', mode = 'novelty') {
    if (window.__rbResearch) window.__rbResearch.setMode(mode);
    if (rb.openChat) rb.openChat();
    setTimeout(() => {
      const ta = $('#chat-input');
      if (!ta) return;
      if (text.trim()) { ta.value = text.trim(); ta.dispatchEvent(new Event('input')); }
      ta.focus();
    }, 30);
  }

  async function send(text, opts) {
    text = (text || '').trim();
    if (!text) return;
    const kind = modeNow(opts) === 'deep' ? 'topic' : 'novelty';
    const msg = { role: 'assistant', mode: 'novelty', kind, depth: 'thorough', stage: 'plan', text, start: Date.now(), content: '' };
    S.chat.push({ role: 'user', content: text }, msg);
    if (rb.saveAsked) rb.saveAsked(text);  // as it is asked (static/app.js)
    if (rb.chatSent) rb.chatSent();  // your message glides to the top (static/app.js)
    rb.renderChat();
    try {
      msg.plan = await api('POST', '/api/novelty/plan', { text, kind, depth: msg.depth });
      msg.stage = 'preview';
    } catch (e) {
      msg.stage = 'error';
      msg.problem = rb.errText ? rb.errText(e) : e.message;
    }
    rb.renderChat();
    if (rb.answerSaved) rb.answerSaved();
  }

  async function start(msg, btn) {
    const pl = msg.plan;
    const parts = pl.parts.filter((p) => (p.text || '').trim().length >= 3);
    const queries = pl.online ? pl.queries.map((q) => q.trim()).filter((q) => q.length >= 3) : [];
    if (!parts.length) { toast(isTopic(msg) ? 'Give at least one aspect of the subject' : 'Give at least one part of the idea', 'info'); return; }
    if (pl.online && !queries.length) { toast('Give at least one search, a few words', 'info'); return; }
    btn.disabled = true;
    try {
      const r = await api('POST', '/api/novelty', { text: msg.text, parts, queries, kind: msg.kind || 'novelty', depth: msg.depth || 'quick' });
      RUNS.set(r.run.id, r.run);
      msg.novelty = r.run.id;
      msg.stage = 'run';
      msg.content = `${NAME(r.run)} started: ${truncate(msg.text, 200)}`;
      if (rb.persistChat) rb.persistChat();
      rb.renderChat();
      poll();
    } catch (e) { btn.disabled = false; toastErr(e, 'Could not start the check'); }
  }

  /** The chat message (static/app.js renderChat calls this for mode "novelty" or a saved message with a run). */
  function renderMsg(m) {
    const card = h('div', { class: 'machine nv-card' });
    const wrap = h('div', { class: 'msg assistant nv-msg', dataset: m.novelty ? { nv: m.novelty } : {} }, card);
    fillCard(card, m);
    return wrap;
  }

  function fillCard(card, m) {
    const head = (t) => h('div', { class: 'machine-head' }, h('span', { text: t }));
    const name = isTopic(m) ? 'Deep research' : 'Novelty check';
    if (m.stage === 'plan') { card.replaceChildren(head(name), rb.working(isTopic(m) ? 'Planning the search: the subject’s aspects and the searches' : 'Splitting your idea into parts', m.start, { think: true, mode: isTopic(m) ? 'deep' : 'novelty' })); return; }
    if (m.stage === 'error') { card.replaceChildren(head(name), h('div', { class: 'nv-err', text: m.problem || 'Something went wrong.' })); return; }
    if (m.stage === 'preview' && m.plan) { card.replaceChildren(head(isTopic(m) ? 'Deep research: what will be searched' : 'Novelty check: what will be checked'), ...previewKids(m)); return; }
    const r = m.novelty && RUNS.get(m.novelty);
    if (!r) {
      card.replaceChildren(head(/^Deep research/.test(m.content || '') ? 'Deep research' : name), h('div', { class: 'nv-note', text: m.content || 'Loading the report' }));
      if (m.novelty) fetchRun(m.novelty);
      return;
    }
    card.replaceChildren(head(running(r) ? `${NAME(r)}, running` : NAME(r)), ...reportKids(r));
    if (isTopic(r) || isDeep(r)) citeify(card, r);
  }

  function previewKids(m) {
    const pl = m.plan;
    const partsBox = h('div'), qBox = h('div');
    const drawParts = () => partsBox.replaceChildren(...[...pl.parts.map((p, i) => {
      const name = h('input', { class: 'nv-name', type: 'text', maxlength: 40, 'aria-label': `Part ${i + 1} name` });
      const text = h('input', { class: 'nv-text', type: 'text', maxlength: 400, 'aria-label': `Part ${i + 1}` });
      name.value = p.name; text.value = p.text;
      name.oninput = () => { p.name = name.value; };
      text.oninput = () => { p.text = text.value; };
      const rm = h('button', { class: 'btn btn-text', type: 'button', text: '×', title: 'Remove this part', 'aria-label': 'Remove this part',
        disabled: pl.parts.length < 2, onclick: () => { pl.parts.splice(i, 1); drawParts(); } });
      return h('div', { class: 'nv-row' }, name, text, rm);
    }), pl.parts.length < 5 ? h('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Add a part', onclick: () => { pl.parts.push({ name: 'Part ' + (pl.parts.length + 1), text: '' }); drawParts(); } }) : null].filter(Boolean));
    const drawQ = () => qBox.replaceChildren(...[...pl.queries.map((q, i) => {
      const inp = h('input', { class: 'nv-text', type: 'text', maxlength: 200, 'aria-label': `Search ${i + 1}` });
      inp.value = q;
      inp.oninput = () => { pl.queries[i] = inp.value; };
      const rm = h('button', { class: 'btn btn-text', type: 'button', text: '×', title: 'Don’t send this search', 'aria-label': 'Remove this search',
        disabled: pl.queries.length < 2, onclick: () => { pl.queries.splice(i, 1); drawQ(); } });
      return h('div', { class: 'nv-row' }, inp, rm);
    }), pl.queries.length < DEPTH[m.depth || 'quick'].queries ? h('button', { class: 'btn btn-text btn-sm', type: 'button', text: 'Add a search', onclick: () => { pl.queries.push(''); drawQ(); } }) : null].filter(Boolean));
    drawParts(); drawQ();
    const topic = isTopic(m);
    const go = h('button', { class: 'btn btn-primary btn-sm', type: 'button', text: topic ? 'Start deep research' : 'Check novelty' });
    go.onclick = () => start(m, go);
    // how deep: chosen for each run (Thorough first)
    const about = h('span', { class: 'nv-note' });
    const depthSeg = h('div', { class: 'nv-depth', role: 'group', 'aria-label': 'How deep' });
    const paintDepth = () => {
      for (const b of depthSeg.children) b.setAttribute('aria-pressed', String(b.dataset.depth === m.depth));
      about.textContent = DEPTH[m.depth].about + (m.depth === 'quick' && pl.queries.length > 5 ? ' Only the first 5 searches run.' : '');
    };
    for (const d of (topic ? ['thorough', 'exhaustive'] : ['quick', 'thorough', 'exhaustive'])) {
      depthSeg.append(h('button', { type: 'button', text: DEPTH[d].label, dataset: { depth: d }, onclick: () => { m.depth = d; paintDepth(); drawQ(); } }));
    }
    paintDepth();
    const aiLine = pl.ai
      ? (pl.planned_by_ai ? `${AIName()} split the idea into parts. After the search it reads the closest abstracts and says what each did compared with your idea.`
        : `${AIName()} will read the closest abstracts.${pl.plan_error ? ` (It couldn’t split the idea: ${pl.plan_error})` : ''}`)
      : `No AI reading: ${pl.ai_why} Papers are compared with your idea on this computer.`;
    const deepAi = pl.ai ? `${AIName()} screens every abstract it finds, adds searches in the field’s own words, reads the best papers in full${topic ? ' and writes a report citing them' : ' and judges the closest against each part'}.`
      : `No AI reading: ${pl.ai_why} Papers are ranked on this computer${topic ? ', and there is no written report' : ''}.`;
    return [
      h('div', { class: 'nv-h' }, topic ? 'Aspects of the subject' : 'Parts of the idea', h('span', { class: 'sub', text: topic ? 'the search covers each one' : 'each paper is compared with each part' })), partsBox,
      pl.online ? h('div', { class: 'nv-h' }, 'Searches', h('span', { class: 'sub', text: m.depth === 'quick' ? 'these words go to OpenAlex and arXiv' : 'these words go to OpenAlex, arXiv and Semantic Scholar' })) : null,
      pl.online ? qBox : null,
      h('p', { class: 'nv-note' + (pl.online ? '' : ' warn'), text: pl.online ? (m.depth === 'quick' ? 'Only these searches go to the paper indexes. Your library is searched on this computer, and the closest papers’ citations are followed.'
        : 'These searches go to the paper indexes, then the ones your AI adds from the titles it finds (listed in the report). Your library is searched on this computer. Citations are followed round after round until they turn up nothing new.') : pl.online_why }),
      h('p', { class: 'nv-note', text: m.depth === 'quick' ? aiLine : deepAi }),
      h('div', { class: 'nv-h' }, 'How deep'), depthSeg, h('div', null, about),
      h('div', { class: 'nv-go' }, go, h('span', { class: 'nv-note', text: 'Runs in the background; you can keep working and stop it any time.' })),
    ].filter(Boolean);
  }

  const plural = (n, one, many) => `${(n || 0).toLocaleString()} ${n === 1 ? one : (many || one + 's')}`;
  /** What a running check is doing, with its counts so far. */
  function progressKids(r) {
    const deep = isDeep(r);
    const st = (deep ? DEEP_STAGE : STAGE)[r.stage] || 'Working';
    const label = r.stage === 'citations' && r.round ? `${st} (round ${r.round})` : st;
    const kids = [rb.working(deep ? label : `${label}${r.examined ? ` · ${r.examined} papers so far` : ''}`, Date.parse(r.started_at) || Date.now(), { think: true, mode: isTopic(r) ? 'deep' : 'novelty' })];
    if (deep) {
      const bits = [r.examined ? `${plural(r.examined, 'paper')} found` : '', r.screened ? `${r.screened.toLocaleString()} screened` : '',
        r.relevant ? `${r.relevant.toLocaleString()} relevant` : '', r.read ? `${r.read.toLocaleString()} read in full` : ''].filter(Boolean);
      if (bits.length) kids.push(h('div', { class: 'nv-progress', text: bits.join(' · ') }));
      const stop = h('button', { class: 'btn btn-sm', type: 'button', text: 'Stop and write up', title: 'Stop searching: the report is written from what it found so far' });
      stop.onclick = async () => {
        stop.disabled = true; stop.textContent = 'Stopping';
        try { await api('POST', `/api/novelty/runs/${enc(r.id)}/stop`); } catch (e) { stop.disabled = false; stop.textContent = 'Stop and write up'; toastErr(e, 'Could not stop it'); }
      };
      kids.push(h('div', { class: 'nv-go' }, stop, h('span', { class: 'nv-note', text: 'Keep working; you’ll be told when the report is ready.' })));
    } else {
      kids.push(h('p', { class: 'nv-note', text: 'Keep working; you’ll be told when the report is ready.' }));
    }
    return kids;
  }

  function resumeBtn(r) {
    if (!r || !r.resumable) return null;
    return h('button', { class: 'btn btn-sm', type: 'button', text: 'Resume from checkpoint', onclick: async (e) => {
      const b = e.currentTarget; b.disabled = true; b.textContent = 'Resuming…';
      try {
        const res = await api('POST', `/api/novelty/runs/${enc(r.id)}/resume`);
        if (res && res.run) { RUNS.set(res.run.id, res.run); N.told.delete(res.run.id); paintRun(res.run); pollRun(res.run.id); }
      } catch (err) { toastErr(err, 'Could not resume'); b.disabled = false; b.textContent = 'Resume from checkpoint'; }
    } });
  }

  function reportKids(r) {
    if (running(r)) return progressKids(r);
    if (r.status === 'error') return [h('div', { class: 'nv-err', text: r.error || 'The check failed.' }), resumeBtn(r)].filter(Boolean);
    if (isTopic(r)) return topicKids(r);
    const c = r.counts || {};
    const kids = [h('div', { class: 'nv-meta' }, h('span', { text: isDeep(r) ? examinedLine(r) : `${c.examined || r.examined || 0} papers examined, from abstracts${r.online ? '' : ', your library only'}` })),
      h('div', { class: 'nv-bands sm' }, ...['close', 'partial', 'background'].map((b) =>
        h('div', { class: 'nv-band ' + b, title: BAND_HINT[b] }, h('div', { class: 'n', text: String(c[b] || 0) }), h('div', { class: 'l', text: BAND[b] }))))];
    if (r.stopped) kids.push(h('p', { class: 'nv-note warn', text: 'You stopped it early: this is what it had found by then.' }));
    if (r.verdict) kids.push(h('p', { class: 'nv-verdict-t', text: r.verdict }));
    if (r.uncovered) kids.push(h('div', { class: 'nv-unc nv-uncov' }, h('b', { text: 'What none of them does: ' }), rb.mdEl(r.uncovered)));
    const top = (r.papers || []).filter((p) => p.band === 'close' || p.band === 'partial').slice(0, isDeep(r) ? 8 : 4);
    for (const p of top) kids.push(miniRow(p, p.band === 'close' ? 'very close' : 'in part', p.band));
    if (!top.length) kids.push(h('p', { class: 'nv-note warn', text: isDeep(r) ? 'Nothing close among the papers examined, after following citations until they turned up nothing new. Still not proof: work can be paywalled, very recent or worded differently.'
      : 'Nothing close among the papers examined. From abstracts only, so a good sign, not proof: try other searches too.' }));
    if (isDeep(r)) kids.push(coverageEl(r));
    kids.push(h('div', { class: 'nv-go' }, h('button', { class: 'btn btn-sm', type: 'button', text: 'Full report', onclick: () => showRun(r) })));
    return kids;
  }

  /** One paper in the chat card: its title (opens it), why, and Open / Add to library. */
  function miniRow(p, tag, tagClass) {
    const url = paperUrl(p);
    const acts = [p.library_id ? h('button', { class: 'btn', type: 'button', text: 'In your library', onclick: () => rb.openNote(p.library_id, { center: true }) }) : addBtn(p)];
    if (url) acts.push(h('a', { class: 'btn btn-text', href: url, target: '_blank', rel: 'noopener noreferrer', text: p.arxiv ? 'arXiv page' : 'Open' }));
    const why = p.why || p.note || '';
    return h('div', { class: 'nv-mini' },
      tag ? h('span', { class: 'nv-tag ' + (tagClass || ''), text: tag }) : null,
      p.handle ? h('span', { class: 'yr', text: `${p.handle} ` }) : null,
      url ? h('a', { href: url, target: '_blank', rel: 'noopener noreferrer', text: p.title }) : h('span', { text: p.title }),
      p.year ? h('span', { class: 'yr', text: ` (${p.year})` }) : null,
      why ? h('div', { class: 'nv-why', text: truncate(why, 320) }) : null,
      h('div', { class: 'nv-acts' }, ...acts));
  }

  function examinedLine(r) {
    const f = (r.coverage || {}).funnel || {};
    return [`${plural(f.found || r.examined, 'paper')} examined`, f.screened_by_ai ? `${f.screened_by_ai.toLocaleString()} screened by ${aiName()}` : '',
      `${(f.relevant || 0).toLocaleString()} relevant`, f.read_in_full ? `${f.read_in_full} read in full` : '', r.online ? '' : 'your library only'].filter(Boolean).join(' · ');
  }

  /** Deep research: the report itself (citations clickable), the papers it found, and what was examined. */
  function topicKids(r) {
    const c = r.counts || {};
    const kids = [h('div', { class: 'nv-meta' }, h('span', { text: examinedLine(r) }))];
    if (r.stopped) kids.push(h('p', { class: 'nv-note warn', text: 'You stopped it early: this report is written from what it had found by then.' }));
    if (r.report) kids.push(h('div', { class: 'nv-report' }, rb.mdEl(r.report)));
    const chk = r.report && r.report_check, nUnk = chk ? (chk.unknown || []).length : 0, nCl = chk ? (chk.claims || []).length : 0;
    // checked on this computer once the report was written (app/citecheck.py): nothing is removed, only marked
    if (r.report && (nUnk || nCl)) kids.push(h('p', { class: 'nv-note warn nv-checknote', text: 'Checked after the report was written: '
      + [nUnk ? `${plural(nUnk, 'citation names', 'citations name')} a paper that is not among the papers found (${chk.unknown.slice(0, 6).join(', ')})` : '',
        nCl ? `${plural(nCl, 'claim has', 'claims have')} a number or wording that is not in the abstract or note of the paper cited` : ''].filter(Boolean).join(', and ')
      + '. They are marked unverified in the report: check them in the papers.' }));
    else if (!r.report) kids.push(h('p', { class: 'nv-note warn nv-nowrite', text: r.ai ? `${AIName()} couldn’t write the report${(r.errors || []).length ? ` (${r.errors[0]})` : ''}. The papers it found are below.` : 'No AI wrote a report (no AI agent may read this). The papers found are below, ranked on this computer.' }));
    const papers = r.papers || [];
    const cited = new Set((r.report || '').match(/P\d+/g) || []);
    const first = papers.filter((p) => cited.has(p.handle));
    const rest = papers.filter((p) => !cited.has(p.handle));
    if (first.length) kids.push(h('details', { class: 'nv-list', open: true }, h('summary', { text: `Papers the report cites (${first.length})` }), ...first.map((p) => miniRow(p, p.rel === 'high' ? 'key' : '', ''))));
    if (rest.length) kids.push(h('details', { class: 'nv-list' }, h('summary', { text: `${first.length ? 'Other relevant' : 'Relevant'} papers (${rest.length}${(c.relevant || 0) > papers.length ? ` of ${c.relevant}` : ''})` }),
      ...rest.slice(0, 150).map((p) => miniRow(p, p.rel === 'high' ? 'key' : '', '')),
      rest.length > 150 ? h('p', { class: 'nv-note', text: `And ${rest.length - 150} more in Full report.` }) : null));
    kids.push(coverageEl(r));
    kids.push(h('div', { class: 'nv-go' }, h('button', { class: 'btn btn-sm', type: 'button', text: 'Full report', onclick: () => showRun(r) })));
    return kids;
  }

  /** "What was examined": the funnel, every search, each citation round, saturation, what couldn't be read. */
  function coverageEl(r) {
    const cov = r.coverage || {}, f = cov.funnel || {};
    const searches = cov.searches || [], rounds = cov.rounds || [], unread = cov.unread || [];
    const d = DEPTH[r.depth] || DEPTH.thorough;
    const li = (...k) => h('li', null, ...k);
    const funnel = h('ul', { class: 'nv-funnel' },
      li(h('b', { text: (f.found || 0).toLocaleString() }), ` papers found: ${(f.from_searches || 0).toLocaleString()} by ${plural(new Set(searches.map((s) => s.query)).size, 'search', 'searches')} on ${(cov.sources || []).join(', ') || 'your library only'}, ${(f.from_citations || 0).toLocaleString()} only through citations, the rest from your library`),
      li(h('b', { text: (f.screened_by_ai || 0).toLocaleString() }), ` screened by ${aiName()} from title and abstract`, f.screened_locally ? `; ${f.screened_locally.toLocaleString()} more ranked on this computer (${cov.ai_screening ? `past the ${d.label} limit` : 'no AI'})` : ''),
      li(h('b', { text: (f.relevant || 0).toLocaleString() }), ` relevant (${(f.high || 0).toLocaleString()} directly on it)`),
      li(h('b', { text: String(f.read_in_full || 0) }), ` read in full; ${f.abstract_only || 0} of the most relevant only from their abstract (no free copy)`));
    const sat = rounds.length ? (cov.saturated ? `Citations were followed for ${plural(rounds.length, 'round')} until a round turned up almost nothing new that’s relevant: the search reached saturation.`
      : `Citations were followed for ${plural(rounds.length, 'round')}, the ${d.label} limit, and the last still found new relevant papers.${r.depth === 'thorough' ? ' An Exhaustive run would go further.' : ''}`) : (r.stopped ? 'Stopped before following citations.' : '');
    const kids = [h('summary', { text: 'What was examined' }), funnel, recordTools(r)];
    if (sat) kids.push(h('p', { class: 'nv-note warn', text: sat }));
    if (rounds.length) kids.push(h('table', { class: 'nv-qs' }, h('tr', null, h('th', { text: 'Citation round' }), h('th', { text: 'Papers followed' }), h('th', { text: 'New papers' }), h('th', { text: 'New relevant' })),
      ...rounds.map((x) => h('tr', null, h('td', { text: String(x.round) }), h('td', { class: 'n', text: String(x.seeds) }), h('td', { class: 'n', text: String(x.found) }), h('td', { class: 'n', text: String(x.new_relevant) })))));
    if ((cov.refined || []).length) kids.push(h('p', { class: 'nv-note', text: `Searches ${aiName()} added from the titles it found: ${cov.refined.join(' · ')}` }));
    if (searches.length) kids.push(h('table', { class: 'nv-qs' }, h('tr', null, h('th', { text: 'Search' }), h('th', { text: 'Index' }), h('th', { text: 'Found' }), h('th', { text: 'New' })),
      ...searches.map((x) => h('tr', null, h('td', { text: x.query }), h('td', { text: x.source }), x.error ? h('td', { class: 'err', colspan: '2', text: 'failed' }) : h('td', { class: 'n', text: String(x.found) }), x.error ? null : h('td', { class: 'n', text: String(x.new) })))));
    if (unread.length) kids.push(h('p', { class: 'nv-note', text: `Read from the abstract only: ${unread.slice(0, 30).map((u) => `${truncate(u.title, 70)} (${u.why})`).join('; ')}${unread.length > 30 ? `; and ${unread.length - 30} more` : ''}.` }));
    if ((r.errors || []).length) kids.push(h('p', { class: 'nv-note warn', text: `Problems along the way: ${r.errors.slice(0, 6).join('; ')}` }));
    kids.push(h('p', { class: 'nv-note', text: 'Paper indexes miss some work: very recent papers, some journals and non-English work. Paywalled papers are judged from their abstract.' }));
    return h('details', { class: 'nv-cov' }, ...kids);
  }

  /** The run's record for a methods section (app/runrecord.py): the paragraph and the flow of records to copy, and
   *  the files to save. Every number comes from the stored run; one it did not keep reads "not recorded". */
  function recordTools(r) {
    let got = null;
    const get = () => got || (got = api('GET', `/api/novelty/runs/${enc(r.id)}/record`).catch((e) => { got = null; throw e; }));
    const copy = (pick, what) => async () => {
      try { const d = await get(); await window.RBCopy.copy(pick(d)); toast(`${what} copied.`, 'ok', { ms: 2500 }); } catch (e) { toastErr(e, 'Could not make the record'); }
    };
    const save = (fmt, mime) => async () => {
      try {
        const res = await fetch(`/api/novelty/runs/${enc(r.id)}/record?format=${fmt}`);
        if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'Could not make the record');
        const name = (/filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') || '') || [])[1] || `search-record.${fmt}`;
        await window.RBBlocks.saveFile(name, mime, await res.text());
      } catch (e) { toastErr(e, 'Could not save the record'); }
    };
    const b = (act, text, title, fn) => h('button', { class: 'btn btn-sm', type: 'button', 'data-act': act, text, title, onclick: fn });
    const row = h('div', { class: 'nv-rec', role: 'group', 'aria-label': 'Record for a methods section' },
      h('span', { class: 'l', text: 'Methods record', title: 'For the methods section of a paper or review: what was searched, when, and how many records were found, screened, kept and read' }),
      b('rec-methods', 'Copy paragraph', 'A methods paragraph in plain prose: the searches, the indexes, the dates, and how many records were found, screened, kept and read', copy((d) => d.methods, 'Methods paragraph')),
      b('rec-flow', 'Copy flow table', 'The flow of records as a table (identified, duplicates removed, screened, excluded, read in full)', copy((d) => d.flow_markdown, 'Flow table')),
      b('rec-md', 'Save methods', 'The paragraph, the flow table, the citation rounds and every search, as a Markdown file', save('md', 'text/markdown')),
      b('rec-json', 'Save data', 'Every search with its index and time, and every count, as a JSON file', save('json', 'application/json')),
      b('rec-csv', 'Save searches', 'One row per search sent, as a CSV file', save('csv', 'text/csv')));
    // fetched as the section opens, so a click copies at once (a copy long after the click is refused by the Mac window)
    queueMicrotask(() => { const det = row.closest('details'); if (det) det.addEventListener('toggle', () => { if (det.open) get().catch(() => {}); }); });
    return row;
  }

  // ---- citations: [P3] or [P3, P12] in a report become buttons that show the paper, with Open and Add to library
  function citeify(root, r) {
    const by = new Map((r.papers || []).filter((p) => p.handle).map((p) => [p.handle, p]));
    if (!by.size) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: (n) => (/\[P\d+/.test(n.nodeValue) && !n.parentElement.closest('button, a, code, pre, .nv-pop') ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT) });
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    // what the check after writing could not confirm (app/citecheck.py check_report), by which [P..] group of the
    // report (or of "What none of them does") it is: a handle that is no paper, a claim not in the cited abstract
    const counts = new Map();
    const flag = (text, why) => h('span', { class: 'nv-flag', 'data-flag': text, role: 'note', 'aria-label': text, title: why });
    for (const node of nodes) {
      const frag = document.createDocumentFragment();
      let last = 0;
      const text = node.nodeValue;
      const box = node.parentElement.closest('.nv-report, .nv-uncov');
      const check = box ? (box.classList.contains('nv-report') ? r.report_check : r.uncovered_check) : null;
      for (const m of text.matchAll(/\[(P\d+(?:\s*[,;]\s*P\d+)*)\]/g)) {
        frag.append(text.slice(last, m.index));
        const g = counts.get(box) || 0;
        counts.set(box, g + 1);
        const claim = check && (check.claims || []).find((c) => c.g === g);
        for (const hd of m[1].split(/\s*[,;]\s*/)) {
          const p = by.get(hd);
          if (!p) {
            // not a paper of this run (with no check kept, an older run: only when its whole list is here)
            const unknown = check ? (check.unknown || []).includes(hd) : (r.papers || []).length < 400;
            if (unknown) frag.append(h('span', { class: 'nv-cite-unknown', text: `[${hd}]` }), flag('unknown paper', `${hd} is not one of the papers this search found, so what it is cited for could not be checked.`));
            else frag.append(`[${hd}]`);
            continue;
          }
          const b = h('button', { type: 'button', class: 'nv-cite', text: hd.slice(1), title: `${p.title}${p.year ? ` (${p.year})` : ''}`, 'aria-haspopup': 'dialog', 'aria-expanded': 'false', 'aria-label': `Paper ${hd.slice(1)}: ${p.title}` });
          b.onclick = (e) => { e.stopPropagation(); citePop(b, p); };
          frag.append(b);
        }
        if (claim) {
          const miss = [(claim.numbers || []).length ? `the number${claim.numbers.length > 1 ? 's' : ''} ${claim.numbers.join(', ')}` : '',
            (claim.terms || []).length ? `the words ${claim.terms.join(', ')}` : ''].filter(Boolean).join('; and ');
          frag.append(flag('unverified', `Not found in the abstract or note of ${(claim.handles || []).join(', ')}: ${miss}. The paper may still say it: check there.`));
        }
        last = m.index + m[0].length;
      }
      frag.append(text.slice(last));
      node.replaceWith(frag);
    }
  }
  let pop = null;
  function closePop() {
    if (!pop) return;
    if (pop.btn) pop.btn.setAttribute('aria-expanded', 'false');
    pop.el.remove();
    pop = null;
  }
  function citePop(btn, p) {
    const again = pop && pop.btn === btn;
    closePop();
    if (again) return;
    const el = h('div', { class: 'nv-pop', role: 'dialog', 'aria-label': p.title, tabindex: '-1' }, paperRow(p, []));
    document.body.append(el);
    btn.setAttribute('aria-expanded', 'true');
    pop = { el, btn };
    placePop();
    el.focus({ preventScroll: true });
  }
  function placePop() {
    const { el, btn } = pop;
    const r = btn.getBoundingClientRect(), w = el.offsetWidth;
    el.style.left = `${Math.max(12, Math.min(window.innerWidth - w - 12, r.left - 20))}px`;
    const below = r.bottom + 6, hgt = el.offsetHeight;
    el.style.top = `${below + hgt < window.innerHeight - 8 ? below : Math.max(8, r.top - hgt - 6)}px`;
  }
  document.addEventListener('pointerdown', (e) => { if (pop && !pop.el.contains(e.target) && e.target !== pop.btn) closePop(); }, true);
  document.addEventListener('keydown', (e) => { if (pop && e.key === 'Escape') { e.stopPropagation(); const b = pop.btn; closePop(); b.focus(); } }, true);
  // a scroll moves the citation: its paper stays beside it, and goes once the citation is out of view. (It closed on
  // any scroll, so one opened while the chat was still gliding to its place was gone at once.)
  window.addEventListener('scroll', (e) => {
    if (!pop || pop.el.contains(e.target)) return;
    const box = pop.btn.closest('#chat-log, .nv-sheet'), r = pop.btn.getBoundingClientRect(), b = box ? box.getBoundingClientRect() : { top: 0, bottom: window.innerHeight };
    if (!pop.btn.isConnected || r.bottom < b.top || r.top > b.bottom) closePop(); else placePop();
  }, true);

  async function fetchRun(id) {
    if (fetchRun.busy.has(id)) return;
    fetchRun.busy.add(id);
    try { const r = await api('GET', `/api/novelty/runs/${enc(id)}`); RUNS.set(id, r); paintRun(r); if (running(r)) poll(); }
    catch { RUNS.set(id, { id, status: 'error', error: 'This report is no longer kept.', counts: {} }); paintRun(RUNS.get(id)); }
    finally { fetchRun.busy.delete(id); }
  }
  fetchRun.busy = new Set();

  /** Redraw just the chat cards of this run (not the whole chat: a preview being edited elsewhere keeps its focus). */
  function paintRun(r) {
    for (const el of document.querySelectorAll(`#chat-log [data-nv="${CSS.escape(r.id)}"]`)) {
      const m = S.chat.find((x) => x.novelty === r.id);
      if (!m) continue;
      if (!running(r) && r.status === 'done' && !/^(Deep research|Deep novelty check|Novelty check):/.test(m.content || '')) {
        const c = r.counts || {};
        m.content = isTopic(r) ? `Deep research: ${c.relevant || 0} relevant papers of ${c.examined || 0} examined, ${c.read || 0} read in full.`
          : `${NAME(r)}: ${c.close || 0} very close, ${c.partial || 0} overlapping in part, of ${c.examined || 0} papers examined.${r.verdict ? ' ' + r.verdict : ''}`;
        if (rb.persistChat) rb.persistChat();
      }
      fillCard(el.querySelector('.nv-card'), m);
    }
    if (live() && N.run && N.run.id === r.id) { N.run = r; drawRun(); }
  }

  let pollT = null;
  function poll() {
    clearTimeout(pollT);
    const ids = [...RUNS.values()].filter(running).map((r) => r.id);
    if (!ids.length) return;
    pollT = setTimeout(async () => {
      for (const id of ids) {
        try { const r = await api('GET', `/api/novelty/runs/${enc(id)}`); RUNS.set(id, r); paintRun(r); } catch { /* next time */ }
      }
      poll();
    }, 2000);
  }

  // ====================================================================== the full report (a sheet)
  async function openRun(rid) {
    try { const r = await api('GET', `/api/novelty/runs/${enc(rid)}`); RUNS.set(rid, r); showRun(r); }
    catch (e) { toastErr(e, 'Could not open the report'); }
  }

  function showRun(run) {
    N.run = run;
    if (!live()) sheet(NAME(run), () => {});
    drawRun();
  }

  function drawRun() {
    if (!live()) return;
    const r = N.run;
    const kids = [h('p', { class: 'nv-idea', text: truncate(joined(r.title, r.idea), 300) })];
    const forget = h('button', { class: 'btn btn-text', type: 'button', text: 'Forget', title: 'Delete this report',
      onclick: async () => {
        try {
          await api('DELETE', `/api/novelty/runs/${enc(r.id)}`);
          RUNS.set(r.id, { id: r.id, status: 'error', error: 'You deleted this report.', counts: {} });
          paintRun(RUNS.get(r.id));
          if (CMD) CMD.close(false);
        }
        catch (e) { toastErr(e, 'Could not delete it'); }
      } });
    if (r.running || r.status === 'running') {
      kids.push(...progressKids(r));
      put(...kids);
      return;
    }
    if (isTopic(r) && r.status !== 'error') {
      kids.push(h('div', { class: 'nv-meta' }, h('span', { text: fmtDate ? fmtDate(r.finished_at || r.started_at) : '' }), h('span', { text: `${DEPTH[r.depth].label}` }),
        r.tokens ? h('span', { text: `~${r.tokens.toLocaleString()} tokens` }) : null, h('span', { class: 'sp' }), forget));
      const yrs = years(r.years || {});
      const body = topicKids(r).filter((k) => !(k.classList && k.classList.contains('nv-go')));
      if (yrs) body.splice(1, 0, h('div', { class: 'nv-h' }, 'Relevant papers by year'), yrs);
      put(...kids, ...body);
      citeify(N.body, r);
      return;
    }
    const c = r.counts || {};
    const meta = [fmtDate ? fmtDate(r.finished_at || r.started_at) : '', isDeep(r) ? `${DEPTH[r.depth].label}: ${examinedLine(r)}` : `${c.examined || r.examined || 0} papers examined (abstracts)`,
      c.via_citations ? `${c.via_citations} found only through citations` : '', c.in_library ? `${c.in_library} of the close or overlapping ones already in your library` : '',
      r.online ? '' : 'your library only', r.tokens ? `~${r.tokens.toLocaleString()} tokens` : ''].filter(Boolean);
    kids.push(h('div', { class: 'nv-meta' }, ...meta.map((m) => h('span', { text: m })), h('span', { class: 'sp' }), forget));
    if (r.status === 'error') {
      kids.push(h('div', { class: 'nv-err', text: r.error || 'The check failed.' }));
      const rbBtn = resumeBtn(r);
      if (rbBtn) kids.push(rbBtn);
      put(...kids);
      return;
    }
    kids.push(h('div', { class: 'nv-bands' }, ...['close', 'partial', 'background'].map((b) =>
      h('div', { class: 'nv-band ' + b, title: BAND_HINT[b] }, h('div', { class: 'n', text: String(c[b] || 0) }), h('div', { class: 'l', text: BAND[b] })))));
    if (c.compared) kids.push(h('div', { class: 'nv-new', text: c.new ? `${c.new} close or overlapping paper${c.new === 1 ? '' : 's'} new since your last check` : 'Nothing close is new since your last check.' }));
    if (r.verdict || r.uncovered) {
      kids.push(h('div', { class: 'machine nv-verdict' },
        h('div', { class: 'machine-head' }, h('span', { text: `${AIName()}, from the abstracts` })),
        r.verdict ? h('p', { text: r.verdict }) : null,
        r.uncovered ? h('div', { class: 'nv-uncov' }, h('b', { text: 'What none of them does: ' }), rb.mdEl ? rb.mdEl(r.uncovered) : r.uncovered) : null));
    }
    const yrs = years(r.years || {});
    if (yrs) kids.push(h('div', { class: 'nv-h' }, 'Similar work by year', h('span', { class: 'sub', text: 'very close and overlapping papers' })), yrs);
    const parts = r.parts || [];
    const papers = r.papers || [];
    if (parts.length > 1 && papers.length) {
      kids.push(h('p', { class: 'nv-legend' }, 'Parts: ', ...parts.flatMap((p, i) => [i ? ' · ' : '', h('b', { text: `${i + 1} ${p.name}` })]), '. ● covers, ◐ touches, ○ doesn’t.'));
    }
    for (const b of ['close', 'partial']) {
      const list = papers.filter((p) => p.band === b);
      if (!list.length) continue;
      kids.push(h('div', { class: 'nv-h' }, BAND[b], h('span', { class: 'sub', text: `${list.length}${(c[b] || 0) > list.length ? ' of ' + c[b] : ''} · ${BAND_HINT[b].toLowerCase()}` })),
        ...list.map((p) => paperRow(p, parts)));
    }
    if (!papers.some((p) => p.band === 'close' || p.band === 'partial')) {
      kids.push(h('p', { class: 'nv-note warn', text: `Nothing close among the ${c.examined || 0} papers examined. That’s from abstracts only, so it is a good sign, not proof: try other words for the searches too.` }));
    }
    const bg = papers.filter((p) => p.band === 'background');
    if (bg.length) kids.push(h('details', { class: 'nv-bg' }, h('summary', { text: `Background (${bg.length})` }), ...bg.map((p) => paperRow(p, parts))));
    if (isDeep(r)) kids.push(coverageEl(r));
    kids.push(h('p', { class: 'nv-fine', text: isDeep(r) ? 'From abstracts, and the full text of the most relevant papers with a free copy. Paywalled, very recent and non-English work can be missing from the indexes. Treat this as a map of what exists, not a verdict on novelty.'
      : 'From titles and abstracts only. Paywalled, very recent and non-English work can be missing from OpenAlex and arXiv, and a close paper can use words nobody searched for. Treat this as a map of what exists, not a verdict on novelty.' }));
    put(...kids);
    if (isDeep(r)) citeify(N.body, r);
  }

  function years(map) {
    const ks = Object.keys(map).map(Number).filter(Number.isFinite).sort((a, b) => a - b);
    if (ks.length < 2) return null;
    const lo = ks[0], hi = ks[ks.length - 1], max = Math.max(...Object.values(map));
    const bars = [];
    for (let y = lo; y <= hi; y++) {
      const n = map[String(y)] || 0;
      bars.push(h('span', { title: `${y}: ${n}`, style: `height:${n ? Math.max(8, Math.round((n / max) * 100)) : 2}%` }));
    }
    return h('div', null, h('div', { class: 'nv-years', style: `max-width:${bars.length * 16}px` }, ...bars),
      h('div', { class: 'nv-years-l', style: `--n:${bars.length}` }, h('span', { text: String(lo) }), h('span', { text: String(hi) })));
  }

  function paperUrl(p) { return p.url || (p.doi ? `https://doi.org/${p.doi}` : p.arxiv ? `https://arxiv.org/abs/${p.arxiv}` : ''); }

  function paperRow(p, parts) {
    const url = paperUrl(p);
    const openIt = () => {
      if (p.library_id) { CMD && CMD.close(false); rb.openNote(p.library_id, { center: true }); }
      else if (url) window.open(url, '_blank', 'noopener,noreferrer');
    };
    const authors = (p.authors || []).length ? `${p.authors.slice(0, 3).join(', ')}${p.authors.length > 3 ? ' et al.' : ''}` : '';
    const via = [];
    if (p.via && p.via.length === 1 && p.via[0] === 'citations') via.push('Found through citations, not by the searches');
    if (p.cited_by_seeds >= 2) via.push(`cited by ${p.cited_by_seeds} of the closest papers`);
    if (p.cites_seeds >= 2) via.push(`cites ${p.cites_seeds} of the closest papers`);
    const acts = [];
    if (p.library_id) acts.push(h('button', { class: 'btn', type: 'button', text: 'In your library', onclick: openIt }));
    else acts.push(addBtn(p));
    if (url) acts.push(h('a', { class: 'btn btn-text', href: url, target: '_blank', rel: 'noopener noreferrer', text: p.arxiv ? 'arXiv page' : 'Open' }));
    return h('div', { class: 'nv-paper' },
      h('button', { class: 'nv-title', type: 'button', text: p.title || '(untitled)', onclick: openIt, title: p.library_id ? 'Open it in your library' : 'Open the paper’s page' }),
      h('div', { class: 'nv-by' }, authors ? h('span', { text: authors }) : null, p.year ? h('span', { text: String(p.year) }) : null,
        p.venue ? h('span', { text: truncate(p.venue, 60) }) : null, p.new ? h('span', { class: 'new', text: 'New since last check' }) : null),
      parts.length > 1 ? h('div', { class: 'nv-parts' }, ...parts.map((pt, i) => {
        const lvl = (p.parts || [])[i] || 0;
        return h('span', { class: 'p' + lvl, title: `${pt.name}: ${DOT_WORD[lvl]} (${pt.text})` }, h('span', { class: 'd', text: DOT[lvl] }), pt.name);
      })) : null,
      p.why ? h('div', { class: 'nv-why', text: p.why }) : null,
      p.note && p.note !== p.why ? h('div', { class: 'nv-why', text: p.note }) : (!p.why && p.abstract ? h('div', { class: 'nv-via', text: truncate(p.abstract, 360) }) : null),
      p.read_from ? h('div', { class: 'nv-via', text: `Read in full (${p.read_from})` }) : null,
      via.length ? h('div', { class: 'nv-via', text: via.join(' · ') }) : null,
      h('div', { class: 'nv-acts' }, ...acts));
  }

  function addBtn(p) {
    const b = h('button', { class: 'btn btn-primary', type: 'button', text: 'Add to library' });
    b.onclick = async (ev) => {
      const section = rb.chooseSection ? await rb.chooseSection(ev) : null;
      if (section === undefined) return;
      b.disabled = true; b.textContent = 'Adding';
      try {
        const note = await api('POST', '/api/import/lookup', { query: p.doi || (p.arxiv ? 'arXiv:' + p.arxiv : p.title) });
        if (section && rb.intoSection) { try { await rb.intoSection(note, section); } catch { /* added either way */ } }
        p.library_id = note.id;
        b.replaceWith(h('button', { class: 'btn', type: 'button', text: 'In your library', onclick: () => { CMD && CMD.close(false); rb.openNote(note.id, { center: true }); } }));
        toast(`Added “${truncate(window.RBTitle.text(note.title) || p.title, 60)}”${section ? ` to ${section.label}` : ''}.`, 'ok');
        if (rb.refreshGraph) rb.refreshGraph();
      } catch (e) { b.disabled = false; b.textContent = 'Add to library'; toastErr(e, 'Could not add it'); }
    };
    return b;
  }

  // ====================================================================== telling you it's done
  window.addEventListener('rb:novelty-done', (e) => {
    const d = e.detail || {};
    if (!d.id || N.told.has(d.id)) return;
    N.told.add(d.id);
    if (N.startToast && N.startToast.remove) { N.startToast.remove(); N.startToast = null; }
    const what = truncate(window.RBTitle.text(d.title) || 'your idea', 50);
    const c = d.counts || {};
    const failed = d.status === 'error';
    const name = NAME(d);
    const msg = failed ? `The ${name.toLowerCase()} of “${what}” didn’t finish: ${d.error || 'something went wrong'}`
      : d.kind === 'topic' ? `Deep research on “${what}” is ready: ${c.relevant || 0} relevant papers of ${c.examined || 0} examined.`
      : `${name} of “${what}”: ${c.close || 0} very close, ${c.partial || 0} overlapping in part, of ${c.examined || 0} papers.`;
    api('GET', `/api/novelty/runs/${enc(d.id)}`).then((r) => { RUNS.set(r.id, r); paintRun(r); }).catch(() => {});
    // the report is in the chat: say so quietly when you're looking at it, else keep the toast until you act
    const inView = !!document.querySelector(`#chat:not([hidden]) #chat-log [data-nv="${CSS.escape(d.id)}"]`);
    toast(msg, failed ? 'error' : 'ok', inView ? {} : { ms: 24 * 3600 * 1000, action: { label: 'Open report', fn: () => openRun(d.id) } });
  });

  // ====================================================================== entry points
  function selection() {
    const f = document.activeElement && /^(TEXTAREA|INPUT)$/.test(document.activeElement.tagName) ? document.activeElement : null;
    if (f && f.id !== 'chat-input' && typeof f.selectionStart === 'number') return f.value.slice(f.selectionStart, f.selectionEnd);
    return String((window.getSelection && window.getSelection()) || '');
  }
  if (CMD) {
    CMD.register({ id: 'novelty.check', title: 'Check novelty', group: 'Research',
      description: 'Ask in Novelty mode: describe an idea and see how many papers already did something like it, and how close they came. Selected text goes in as the idea.',
      aliases: ['novelty', 'prior work', 'has this been done', 'related work', 'similar papers', 'originality'],
      run: () => compose(selection()) });
    CMD.register({ id: 'research.deep', title: 'Deep research', group: 'Research',
      description: 'Ask in Deep research mode: name a subject and your AI searches every paper index, screens every abstract, follows citations until they turn up nothing new, reads the best papers in full and writes a report you can check paper by paper. Selected text goes in as the subject.',
      aliases: ['deep research', 'literature review', 'survey', 'review the literature', 'everything on', 'systematic search'],
      run: () => compose(selection(), 'deep') });
  }
  window.__rbNovelty = { wants, send, renderMsg, compose, openRun };
})();
