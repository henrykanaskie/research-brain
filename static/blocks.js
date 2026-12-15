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
 *     label: 'chart',                           // "Writing a chart (12 lines so far). It is drawn when the answer is finished."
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
  const inflight = new Set();  // repairs being asked for: the chat's Stop ends them (stopRepairs)
  function repair(lang, src, error, where) {
    // an answer you stopped isn't repaired: what it has is what was written before the stop
    if (where && where.closest && where.closest('.msg.stopped')) return Promise.resolve('');
    const key = norm(lang) + '\u0000' + src;
    if (asked.has(key)) return asked.get(key);
    const ctl = window.AbortController ? new AbortController() : null;
    const p = (async () => {
      try {
        const opt = { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lang: norm(lang), src: String(src).slice(0, 60000), error: String(error || '').slice(0, 2000) }) };
        // (static/slow.js names the request: aborting it, here or with its own Stop, stops the AI on the server too)
        if (ctl) { opt.signal = ctl.signal; inflight.add(ctl); }
        const r = await fetch('/api/blocks/repair', opt);
        if (!r.ok) return '';
        const d = await r.json();
        if (d && d.stopped) { asked.delete(key); return ''; }
        const fixed = String((d && d.src) || '').trim();
        return fixed && fixed !== String(src).trim() ? fixed : '';
      } catch { if (ctl && ctl.signal.aborted) asked.delete(key); return ''; }
      finally { if (ctl) inflight.delete(ctl); }
    })();
    asked.set(key, p);
    return p;
  }
  /** Stop every repair being asked for (the chat's Stop): the server stops the AI's work on it (app/cancel.py). */
  function stopRepairs() { for (const c of [...inflight]) c.abort(); inflight.clear(); }
  /** `where`: the element the change came from (or a message index). An edit you made (Edit figure, Style, a slide)
   *  changes that answer only; without it (the AI fixed a block that couldn't be drawn) every copy gets the fix. */
  function repaired(lang, before, after, where) {
    let mi;
    if (typeof where === 'number') mi = where;
    else if (where && where.closest) { const m = where.closest('[data-mi]'); if (m) mi = Number(m.dataset.mi); }
    const detail = { lang: norm(lang), before, after };
    if (Number.isInteger(mi)) detail.mi = mi;
    try { window.dispatchEvent(new CustomEvent('rb:block-repaired', { detail })); } catch { /* old browser */ }
  }

  /** Save a file the page made (a figure, a chart's data, a page, slides) the same way in every window: the
   *  bytes go to POST /api/save-file and the returned link is opened, so the Mac window (pywebview), the
   *  Windows window (WebView2) and browsers all save it as a normal download (asking where, in the windows).
   *  data: a string (saved as UTF-8 text) or a Blob. Resolves true when the download started. */
  /** Whether the download really started: a window can block it without a word (WebView2 after one blocked
   *  "Download multiple files" prompt; a browser's download settings), and then a save did nothing at all. The
   *  server knows when the link was fetched; if it wasn't within a few seconds, say so. */
  function startedCheck(url, name) {
    const say = (msg) => { const t = window.__rb && window.__rb.toast; if (t) t(msg, 'error'); else console.warn(msg); };
    setTimeout(async () => {
      try {
        const r = await fetch(url + '/status');
        if (!r.ok) return;
        const st = await r.json();
        if (!st.fetched) say(`"${name}" wasn't saved: the window didn't start the download. If it asked whether to allow downloads, choose Allow, then save again.`);
      } catch { /* the check itself failing says nothing about the download */ }
    }, 5000);
  }

  async function saveFile(name, mime, data) {
    try {
      let body;
      if (typeof data === 'string') body = { name, mime, text: data };
      else {
        const buf = new Uint8Array(await data.arrayBuffer());
        let bin = '';
        for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
        body = { name, mime, data: btoa(bin) };
      }
      const r = await fetch('/api/save-file', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || 'Could not save');
      const { url } = await r.json();
      const a = document.createElement('a');
      a.href = url; a.download = name; a.rel = 'noopener'; a.style.display = 'none';
      document.body.appendChild(a); a.click(); a.remove();
      startedCheck(url, name);
      return true;
    } catch (e) {
      // no server (a page opened as a file): a plain browser download
      try {
        const blob = typeof data === 'string' ? new Blob([data], { type: mime }) : data;
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 4000);
        return true;
      } catch { return false; }
    }
  }

  window.RBBlocks = { register, get, langs, repair, repaired, saveFile, stopRepairs };
})();
