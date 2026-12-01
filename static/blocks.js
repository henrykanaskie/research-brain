/* research_brain — the kinds of block an AI answer can hold that the app turns into something (window.RBBlocks).
 *
 * The AI only writes a fenced block (```chart, ```page, ```slides, …) with a description: data, a spec, an
 * outline. The app draws it, checks it, and lets you save, edit or export it. That's what makes these features work
 * with any AI agent: the model never runs anything, and a weaker model's mistakes are caught and sent back to it to
 * fix (repair, below), so "it didn't draw" is rare.
 *
 * A feature registers its block type in its own file:
 *
 *   RBBlocks.register('chart', {
 *     label: 'chart',                           // "A chart, drawn when the answer is finished"
 *     draw(src, ctx) -> Element | Promise<Element>   // throws (or rejects) with a readable message when src is wrong
 *     save: [{ label: 'Save SVG', run(src, figEl) }] // optional buttons under it, besides Show code
 *   });
 *
 * static/visuals.js draws every registered block inside the same box as diagrams (Show code, the buttons, a
 * placeholder while the answer is being written); static/latex-editor.js leaves registered blocks alone (not
 * shown as code); static/codeblocks.js doesn't add its code header to them.
 *
 * Repair: when draw() fails, the block's source and the error go once to POST /api/blocks/repair, which asks
 * the user's AI agent for a corrected block; if that draws, it replaces the block in the answer (the event
 * rb:block-repaired {lang, before, after} lets the chat save the fixed answer). Nothing is sent when no AI is
 * connected, and a repair is never asked twice for the same source.
 */
(() => {
  'use strict';
  const reg = new Map();
  const norm = (lang) => String(lang || '').trim().toLowerCase();
  function register(lang, spec) {
    const k = norm(lang);
    if (!k || !spec || typeof spec.draw !== 'function') throw new Error('RBBlocks.register(lang, {draw})');
    reg.set(k, { label: k, ...spec, lang: k });
  }
  const get = (lang) => reg.get(norm(lang)) || null;
  const langs = () => [...reg.keys()];

  const asked = new Map();  // lang + source -> Promise<fixed source | ''>
  /** A corrected block from the user's AI agent ('' when it can't be had). Asked at most once per source. */
  function repair(lang, src, error) {
    const key = norm(lang) + '\u0000' + src;
    if (asked.has(key)) return asked.get(key);
    const p = (async () => {
      try {
        const r = await fetch('/api/blocks/repair', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lang: norm(lang), src: String(src).slice(0, 60000), error: String(error || '').slice(0, 2000) }) });
        if (!r.ok) return '';
        const d = await r.json();
        const fixed = String((d && d.src) || '').trim();
        return fixed && fixed !== String(src).trim() ? fixed : '';
      } catch { return ''; }
    })();
    asked.set(key, p);
    return p;
  }
  function repaired(lang, before, after) {
    try { window.dispatchEvent(new CustomEvent('rb:block-repaired', { detail: { lang: norm(lang), before, after } })); } catch { /* old browser */ }
  }

  window.RBBlocks = { register, get, langs, repair, repaired };
})();
