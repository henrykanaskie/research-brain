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
 *     ready: (src) => Promise                 // optional: fetches what draw needs before it begins (ctx.got)
 *     save: [{ label: 'Save SVG', run(src, figEl) }] // optional buttons under it, besides Show code
 *   });
 *
 * static/visuals.js draws every registered block inside the same box as diagrams (Show code, the buttons, a
 * placeholder while the answer is being written); static/latex-editor.js leaves registered blocks alone (not
 * shown as code); static/codeblocks.js doesn't add its code header to them.
 *
 * Repair: when draw() fails, the block's source and the error go to POST /api/blocks/repair, which asks the user's
 * AI agent for a corrected block; if that draws, it replaces the block in the answer (the event rb:block-repaired
 * {lang, before, after} lets the chat save the fixed answer). By itself that happens only for a block of an answer that
 * was just written in this window (wrote), and once: never for the corrected block, and never because a chat was
 * opened, which may be a long one or have come with someone's library. Every other block shows its error and a Fix it
 * button. Nothing is sent when no AI is connected.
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

  // the answers written in this window since it was opened (static/app.js apiStream and the other places an answer
  // comes in), and what the AI made of their blocks when it fixed them by itself
  const written = [], mended = new Set();
  const flat = (s) => String(s || '').replace(/\r\n?/g, '\n').replace(/^[ \t]+/gm, '').trim();
  function wrote(text) { if (/```|~~~/.test(text || '')) { written.push(flat(text)); if (written.length > 40) written.shift(); } }
  /** Whether this block is of an answer that was just written here: only then may the app ask the AI about it without
   *  a click. {mended: true}: also what came of such a block when it was fixed. */
  function justWrote(src, opts) {
    const s = flat(src);
    return !!s && (written.some((t) => t.includes('\n' + s)) || !!(opts && opts.mended && mended.has(s)));
  }

  // ---- a drawing that hangs. Everything is drawn in the app's own thread, so one that never ends stops the whole app, and
  // did again each time its chat was opened. No code here can run while it does, so it is told by what is left behind: a
  // mark in the browser's storage from before anything is done with a text or a block until it is on the screen. A mark
  // that is still there the next time means it never got that far: it then waits for a click. What comes from outside
  // passes one of three places, and each makes the mark first: a text (render in static/latex-editor.js), a title
  // (static/textitle.js) and a block (static/visuals.js). Pages, which run on after they are drawn, use the same marks
  // with a watch of their own as well (static/pages.js).
  // Each mark is an entry of its own (rbmark.<hash of what is drawn>: when that began): two windows with one list between
  // them wrote back marks that the other had just taken away.
  const MARK = 'rbmark.';
  const hashOf = (s) => {  // (cyrb53: tells pages apart, guards nothing)
    let a = 0xdeadbeef, b = 0x41c6ce57;
    for (let i = 0; i < s.length; i++) { const c = s.charCodeAt(i); a = Math.imul(a ^ c, 2654435761); b = Math.imul(b ^ c, 1597334677); }
    a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
    b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
    return ((b >>> 0) * 0x200000 + (a >>> 11)).toString(36);
  };
  const mark = (h, on) => { try { if (on) localStorage.setItem(MARK + h, String(Date.now())); else localStorage.removeItem(MARK + h); } catch { /* storage blocked: everything is drawn */ } };
  // Of all a window has marked, only what it was at when it stopped is to blame: that is in an entry of the window's own
  // (rbnow.<window>: when, and which). None: all of them are. So a mark is made once and taken away once, and a
  // conversation of 200 answers doesn't write those of all the others again for each.
  const NOW = 'rbnow.', ME = Math.random().toString(36).slice(2);
  const ageOf = (h) => {
    try {
      const [at, by] = (localStorage.getItem(MARK + h) || '').split(' ');
      if (!Number(at)) return 0;
      const [then, ...which] = ((by && localStorage.getItem(NOW + by)) || '').split(' ');
      return which.length && !which.includes(h) ? 0 : Math.abs(Date.now() - Math.max(Number(at), Number(then)));
    } catch { return 0; }
  };
  try {  // (the newest are kept: a mark that is left behind stays until what it stands for is drawn)
    for (const [kind, n] of [[MARK, 200], [NOW, 20]]) {
      const old = Object.keys(localStorage).filter((k) => k.startsWith(kind)).sort((a, b) => parseInt(localStorage[b], 10) - parseInt(localStorage[a], 10)).slice(n);
      for (const k of old) localStorage.removeItem(k);
    }
  } catch { /* storage blocked */ }
  const keyOf = (lang, src) => hashOf(norm(lang) + '\u0000' + src);
  const inside = [], drawing = new Map(), showing = new Set();  // worked on this very moment; drawn over several tasks (how many of each); done, and not painted yet
  const allowed = new Set();  // those you pressed Draw it for
  let painting = false;  // a frame has begun with some of showing in it
  const mine = new Set();  // the marks this window has made
  let said = '', saidAt = 0;  // what the entry of this window says, and since when
  /** The mark of h as it should be now, and what is to blame if this moment never ends: what is worked on, else what is
   *  being drawn, and what was put in the page once the browser paints it (or while nothing is being drawn). */
  function put(h) {
    const on = inside.includes(h) || drawing.has(h) || showing.has(h);
    const at = inside.length ? inside.slice(-1) : painting ? [] : [...drawing.keys()];
    try {
      if (on && !mine.has(h)) { mine.add(h); localStorage.setItem(MARK + h, `${Date.now()} ${ME}`); }
      if (!on && mine.delete(h)) mark(h, false);
      const say = at.join(' ');
      if (say === said && Date.now() - saidAt < 500) return;
      said = say; saidAt = Date.now();
      if (say) localStorage.setItem(NOW + ME, `${saidAt} ${say}`); else localStorage.removeItem(NOW + ME);
    } catch { /* storage blocked */ }
  }
  /** Whether its last drawing never ended. (A mark of the last two seconds is another window's, at it right now.) */
  const held = (h) => !allowed.has(h) && !inside.includes(h) && !drawing.has(h) && !showing.has(h) && ageOf(h) > 2000;
  /** Done with it but for the painting of what was just put in the page (in a window out of sight, a moment later). */
  function show(h) {
    showing.add(h);
    let over = false;
    const done = () => { if (over) return; over = true; showing.delete(h); if (!showing.size) painting = false; put(h); };
    requestAnimationFrame(() => { if (!over) { painting = true; put(h); } requestAnimationFrame(() => setTimeout(done, 0)); });
    setTimeout(done, 1500);
  }
  /** fn(), marked while it runs and until what it made is painted (a page is not: static/pages.js watches it from there). */
  function run(h, fn, paints = true) {
    inside.push(h); put(h);
    try { const r = fn(); if (paints) show(h); return r; } finally { inside.pop(); put(h); }
  }
  /** The same for a drawing that takes several tasks: the function this gives back says it is over, and with `true` that
   *  it is in the page and has to be painted. */
  function begin(h) {
    drawing.set(h, (drawing.get(h) || 0) + 1); put(h);
    let over = false;
    return (shown) => {
      if (over) return;
      over = true;
      const n = drawing.get(h) - 1;
      if (n > 0) drawing.set(h, n); else drawing.delete(h);
      if (shown) show(h);
      put(h);
    };
  }
  // a window that closes while it draws was not stuck
  window.addEventListener('pagehide', () => { for (const h of mine) mark(h, false); try { localStorage.removeItem(NOW + ME); } catch { /* storage blocked */ } });
  const hang = { hashOf, mark, ageOf, keyOf, held, run, begin, allow: (h) => { allowed.add(h); } };

  const asked = new Map();  // lang + source -> Promise<fixed source | ''>
  const inflight = new Set();  // repairs being asked for: the chat's Stop ends them (stopRepairs)
  /** A corrected block from the user's AI agent: '' when it was asked and has none, null when it was not asked (then
   *  the block offers Fix it). byYou: you pressed Fix it. Asked at most once per source. */
  function repair(lang, src, error, where, byYou) {
    // an answer you stopped isn't repaired: what it has is what was written before the stop
    if (!byYou && (!justWrote(src) || (where && where.closest && where.closest('.msg.stopped')))) return Promise.resolve(null);
    const key = norm(lang) + '\u0000' + src;
    if (asked.has(key)) return asked.get(key);
    const ctl = window.AbortController ? new AbortController() : null;
    const p = (async () => {
      try {
        const opt = { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lang: norm(lang), src: String(src).slice(0, 60000), error: String(error || '').slice(0, 2000), asked: !!byYou }) };
        // (static/slow.js names the request: aborting it, here or with its own Stop, stops the AI on the server too)
        if (ctl) { opt.signal = ctl.signal; inflight.add(ctl); }
        const r = await fetch('/api/blocks/repair', opt);
        if (!r.ok) return '';
        const d = await r.json();
        if (d && (d.stopped || d.held)) { asked.delete(key); return null; }  // (held: too many by themselves lately)
        const fixed = String((d && d.src) || '').trim();
        if (!fixed || fixed === String(src).trim()) return '';
        if (!byYou) mended.add(flat(fixed));
        return fixed;
      } catch { if (ctl && ctl.signal.aborted) { asked.delete(key); return null; } return ''; }
      finally { if (ctl) inflight.delete(ctl); }
    })();
    asked.set(key, p);
    return p;
  }
  /** Stop every repair being asked for (the chat's Stop): the server stops the AI's work on it (app/cancel.py). */
  function stopRepairs() { for (const c of [...inflight]) c.abort(); inflight.clear(); }
  /** `where`: what the change came from, an element of the answer or the message itself. An edit you made (Edit figure, Style,
   *  a slide) changes that answer only, also when it was drawn again or moved meanwhile (static/app.js knows which message an
   *  element was drawn for). Without it (the AI fixed a block that couldn't be drawn) every copy gets the fix. `to`: the kind
   *  of block it is now, when that is another. False when the answer could not take it (static/chatkeep.js says why). */
  function repaired(lang, before, after, where, to) {
    const detail = { lang: norm(lang), before, after };
    if (where) detail.of = where.closest ? where.closest('[data-mi]') : where;
    if (to) detail.to = norm(to);
    try { window.dispatchEvent(new CustomEvent('rb:block-repaired', { detail })); } catch { /* old browser */ }
    return detail.kept !== false;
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

  window.RBBlocks = { register, get, langs, wrote, justWrote, repair, repaired, saveFile, stopRepairs, hang };
})();
