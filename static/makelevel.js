/* How much a make read before it was built (app/intent.py make_level, app/makelevel.py).
 *
 * A chart, diagram, page, slides or code is made at one of three levels, chosen from the request: quick (the
 * chat's usual material, nothing shown), reading (more of the library: one line says so) or research (the
 * Research run gathers first: its steps are shown as they happen, then the make). The chat stream sends `level`
 * and `step` events (static/app.js apiStream passes them on as rb:stream-level and rb:stream-step); they are kept
 * on the answer being written (makeLevel, makeSteps) and drawn above it, also once it is finished.
 *
 * Depends on window.__rb (app.js) and window.__rbResearch.trail (static/research.js).
 */
(function () {
  'use strict';
  const rb = () => window.__rb || {};
  const style = document.createElement('style');
  style.textContent = `
  .msg-level { margin: 0 0 6px; font: 400 12px/1.4 var(--sans); color: var(--ink-2); }
  .msg-level + .rs-trail { margin-top: -2px; }
  `;
  document.head.appendChild(style);

  function pending() {
    const S = rb().S;
    const m = S && S.chat && S.chat[S.chat.length - 1];
    return m && m.role === 'assistant' && m.pending ? m : null;
  }
  window.addEventListener('rb:stream-level', (e) => {
    const m = pending();
    if (!m || !e.detail || !e.detail.line) return;
    m.makeLevel = { level: String(e.detail.level || ''), line: String(e.detail.line).slice(0, 240) };
    if (rb().renderChat) rb().renderChat();
  });
  window.addEventListener('rb:stream-step', (e) => {
    const m = pending();
    const d = e.detail;
    if (!m || !d || !d.id) return;
    const steps = m.makeSteps || (m.makeSteps = []);
    const i = steps.findIndex((s) => s.id === d.id);
    if (i === -1) steps.push(d); else steps[i] = d;
    if (d.id === 'make' && m.start) m.makeGathered = Date.now() - m.start;  // how long it researched
    if (!m.live && rb().renderChat) rb().renderChat();
  });

  /** The level line and, after research, its steps (the same trail as a Research answer), or null for quick. */
  function head(m) {
    const h = rb().h;
    if (!h || !m || !m.makeLevel || !m.makeLevel.line) return null;
    const line = h('div', { class: 'msg-level', 'data-level': m.makeLevel.level, text: m.makeLevel.line });
    const steps = m.makeSteps || [];
    const R = window.__rbResearch;
    if (!steps.length || !R || !R.trail) return line;
    const gathering = !!m.pending && !m.live;
    const t = R.trail({ steps, pending: gathering, start: m.start, trailOpen: !!m.trailOpen, elapsed: m.makeGathered || 0 });
    t.addEventListener('toggle', () => { m.trailOpen = t.open; });
    return h('div', { class: 'msg-level-wrap' }, line, t);
  }
  window.__rbMakeLevel = { head };
}());
