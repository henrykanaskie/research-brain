/* research_brain: Run on Python code blocks (the app and the PDF viewer).
 *
 * A Python block in an answer or a note gets a Run button beside Copy. The code runs in this browser, in Pyodide
 * (Python compiled to WebAssembly), inside a hidden sandbox frame and a worker (static/runcode/, served by
 * app/pyrun.py): an opaque origin with no access to the app's API, the library, storage or the network. numpy,
 * pandas, scipy and matplotlib are there (each is fetched once, the first time code imports it, and kept).
 * What it prints, its figures (plt.show() or any figure left open), a pandas table it ends with, the value of
 * its last line, and errors (the traceback from the code itself) show under the block. Stop ends a run at once
 * (the sandbox is thrown away); a run stops on its own after LIMITS.run of running (getting ready has LIMITS.load). When a run fails, "Ask the AI to fix
 * it" sends the code and the error to the chat, whichever AI is connected.
 * The first Run fetches Python itself (about 13 MB, once, checked against pinned checksums).
 */
(() => {
  'use strict';
  const LIMITS = { run: 120000, load: 600000 };  // ms: the code itself; getting Python and its libraries ready
  // Getting ready is not running: Python is started and the libraries the code imports are loaded first (SciPy is
  // tens of megabytes, compiled by the browser). That time was counted against the run, so on a slow computer the
  // code was "stopped: it ran longer than 120 s" before its first line. The run's limit starts when the sandbox
  // says Running; getting ready has its own, longer one.
  const FRAME_URL = '/api/pyodide/files/sandbox.html';
  const isPython = (code) => !!code && /(?:^|\s)language-(python|py|python3)(?:\s|$)/i.test(code.className);
  const h = (tag, attrs = {}, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === 'text') e.textContent = v;
      else if (k === 'class') e.className = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids.flat()) if (c != null) e.append(c);
    return e;
  };

  // ---------------------------------------------------------------- the sandbox frame
  let frame = null, frameReady = null, current = null;  // current: {id, block, out, timer}
  function sandbox() {
    if (frame && frame.isConnected) return frameReady;
    frame = h('iframe', { src: FRAME_URL, title: 'Python sandbox', 'aria-hidden': 'true', tabindex: '-1',
      sandbox: 'allow-scripts', class: 'rc-frame' });
    frameReady = new Promise((resolve, reject) => {
      const t = setTimeout(() => reject(new Error('Python’s sandbox didn’t open')), 20000);
      frame.__ready = () => { clearTimeout(t); resolve(frame); };
    });
    document.body.appendChild(frame);
    return frameReady;
  }
  function killSandbox() {
    if (frame) frame.remove();
    frame = null; frameReady = null;
  }
  window.addEventListener('message', (e) => {
    if (!frame || e.source !== frame.contentWindow) return;  // only our sandbox
    const d = e.data || {};
    if (!d.rbRun) return;
    if (d.type === 'frame-ready') { if (frame.__ready) frame.__ready(); return; }
    if (!current || (d.id && d.id !== current.id)) return;
    show(current, d);
  });

  // ---------------------------------------------------------------- setting Python up the first time
  async function api(method, path) {
    const r = await fetch(path, { method, headers: { 'Content-Type': 'application/json' } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || `Request failed (${r.status})`);
    return d;
  }
  async function ensurePython(run) {
    let st = await api('GET', '/api/pyrun');
    if (st.state === 'ready') return;
    if (st.state !== 'installing') st = await api('POST', '/api/pyrun/install');
    while (st.state === 'installing') {
      if (run.stopped) throw new Error('Stopped');
      status(run, `Setting up Python on this computer, once (${st.size_mb || 13} MB): ${Math.round((st.progress || 0) * 100)}%`);
      await new Promise((r) => setTimeout(r, 600));
      st = await api('GET', '/api/pyrun');
    }
    if (st.state !== 'ready') throw new Error(st.error || 'Python couldn’t be set up. Check the internet connection and try again.');
  }

  // ---------------------------------------------------------------- output under a block
  function outBox(block) {
    let box = block.nextElementSibling;
    if (!box || !box.classList.contains('rc-out')) {
      box = h('div', { class: 'rc-out', role: 'status', 'aria-live': 'polite' });
      block.after(box);
    }
    box.replaceChildren();
    return box;
  }
  function status(run, text) {
    let s = run.out.querySelector('.rc-status');
    if (!s) { s = h('div', { class: 'rc-status' }); run.out.prepend(s); }
    s.textContent = text;
  }
  function stream(run, kind, text) {
    const last = run.out.lastElementChild;
    if (last && last.classList.contains('rc-' + kind)) { last.textContent += text; return; }
    run.out.append(h('pre', { class: 'rc-' + kind, text }));
  }
  /** Warnings from the libraries (deprecations and the like): counted, shown only on request, so the output is
   *  the user's own. */
  function warningsNote(list) {
    const pre = h('pre', { class: 'rc-err rc-warn', hidden: true, text: list.join('\n') });
    const btn = h('button', { type: 'button', class: 'btn btn-text btn-sm rc-warn-btn', text: `Show warnings (${list.length})`,
      onclick: () => { pre.hidden = !pre.hidden; btn.textContent = pre.hidden ? `Show warnings (${list.length})` : 'Hide warnings'; } });
    return h('div', { class: 'rc-warnings' }, btn, pre);
  }
  function table(t) {
    const head = h('tr', {}, h('th', {}), t.columns.map((c) => h('th', { text: c })));
    const rows = t.rows.map((r, i) => h('tr', {}, h('th', { text: t.index[i] }), r.map((v) => h('td', { text: v }))));
    const note = t.shape[0] > t.rows.length ? h('div', { class: 'rc-note', text: `${t.rows.length} of ${t.shape[0]} rows, ${t.shape[1]} columns` }) : null;
    return h('div', { class: 'rc-table' }, h('table', {}, h('thead', {}, head), h('tbody', {}, rows)), note);
  }
  function image(png) {
    const src = 'data:image/png;base64,' + png;
    const save = h('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Save image', onclick: () => {
      // through the app's own download (static/blocks.js saveFile): a data: link saves nothing in the Mac window
      const B = window.RBBlocks;
      if (B && B.saveFile) { B.saveFile('figure.png', 'image/png', new Blob([Uint8Array.from(atob(png), (c) => c.charCodeAt(0))], { type: 'image/png' })); return; }
      const a = h('a', { href: src, download: 'figure.png' }); document.body.appendChild(a); a.click(); a.remove();
    } });
    return h('figure', { class: 'rc-fig' }, h('img', { src, alt: 'Figure from the code' }), save);
  }
  function show(run, d) {
    if (d.type === 'status') {
      status(run, d.text);
      if (d.running === true && !run.running) {  // the libraries are in: the code starts now, and so does its limit
        run.running = true;
        run.t0 = performance.now();
        clearTimeout(run.timer);
        run.timer = setTimeout(() => stop(`Stopped: it ran longer than ${LIMITS.run / 1000} s.`), LIMITS.run);
      }
    }
    else if (d.type === 'stdout' || d.type === 'stderr') stream(run, d.type, d.text);
    else if (d.type === 'image' && /^[A-Za-z0-9+/=]+$/.test(d.png || '')) run.out.append(image(d.png));
    else if (d.type === 'table' && d.table && Array.isArray(d.table.rows)) run.out.append(table(d.table));
    else if (d.type === 'value') run.out.append(h('pre', { class: 'rc-value', text: d.text }));
    else if (d.type === 'warnings' && Array.isArray(d.list) && d.list.length) run.out.append(warningsNote(d.list));
    else if (d.type === 'done') finish(run, d.ok, d.error, true, typeof d.detail === 'string' ? d.detail : '');
    else if (d.type === 'fatal') { killSandbox(); finish(run, false, d.text); }
  }
  function finish(run, ok, error, fromCode = false, detail = '') {
    if (run.finished) return;
    run.finished = true;
    clearTimeout(run.timer);
    if (current === run) current = null;
    const s = run.out.querySelector('.rc-status'); if (s) s.remove();
    setButton(run.block, false);
    if (!ok && error) {
      run.out.append(h('pre', { class: 'rc-error', text: error }));
      // the whole traceback, library frames and all, folded away under the short one
      if (detail) run.out.append(h('details', { class: 'rc-full' }, h('summary', { text: 'Show full traceback' }), h('pre', { class: 'rc-error rc-error-full', text: detail })));
      const fix = fromCode ? fixButton(run.code, detail || error, run.block) : null;
      if (fix) run.out.append(h('div', { class: 'rc-actions' }, fix));
    } else if (ok && !run.out.childElementCount) {
      run.out.append(h('div', { class: 'rc-note', text: 'Ran without output.' }));
    }
    const secs = ((performance.now() - run.t0) / 1000).toFixed(1);
    run.out.append(h('div', { class: 'rc-note rc-time', text: ok ? `Ran in ${secs} s` : fromCode ? `Failed after ${secs} s` : `Stopped after ${secs} s` }));
  }
  /** Ask the AI to fix code that failed: the code and the error go to the chat as your next message. */
  function fixButton(code, error, block) {
    const rb = window.__rb;
    if (!rb || !block.closest('#chat')) return null;
    return h('button', { type: 'button', class: 'btn btn-sm', text: 'Ask the AI to fix it', onclick: () => {
      const ta = document.getElementById('chat-input'), form = document.getElementById('chat-form');
      if (!ta || !form) return;
      const tail = String(error).split('\n').slice(-25).join('\n');
      ta.value = `This Python code failed when I ran it in research brain. Please fix it and give me the whole corrected code.\n\n\`\`\`python\n${code}\n\`\`\`\n\nThe error:\n\`\`\`\n${tail}\n\`\`\``;
      ta.dispatchEvent(new Event('input'));
      form.requestSubmit();
    } });
  }

  // ---------------------------------------------------------------- Run and Stop
  function setButton(block, running) {
    const b = block.querySelector('.code-run');
    if (!b) return;
    b.classList.toggle('on', running);
    b.querySelector('span').textContent = running ? 'Stop' : 'Run';
    b.title = running ? 'Stop the run' : 'Run this Python here (sandboxed: no network, no access to your library)';
  }
  function stop(reason) {
    const run = current;
    if (!run) return;
    run.stopped = true;
    killSandbox();  // the only sure way to stop running Python: throw its worker away
    finish(run, false, reason || 'Stopped.');
  }
  async function runBlock(block) {
    if (current && current.block === block) { stop(); return; }
    if (current) stop('Stopped: another block was run.');
    const code = window.RBCopy ? window.RBCopy.codeOf(block) : (block.querySelector('pre > code') || {}).textContent || '';
    if (!code.trim()) return;
    const run = { id: Math.random().toString(36).slice(2), block, code, out: outBox(block), t0: performance.now() };
    current = run;
    setButton(block, true);
    status(run, 'Starting Python');
    try {
      await ensurePython(run);
      if (run.stopped) return;
      const f = await sandbox();
      if (run.stopped) return;
      run.t0 = performance.now();
      run.timer = setTimeout(() => stop(`Stopped: Python and the libraries this code uses did not load in ${LIMITS.load / 60000} minutes.`), LIMITS.load);
      // the default style of what the app makes (static/looks.js): matplotlib settings for this run's plots
      const look = window.RBLooks ? window.RBLooks.mplLook() : null;
      f.contentWindow.postMessage({ type: 'run', id: run.id, code, ...(look ? { look } : {}) }, '*');
    } catch (e) {
      if (!run.stopped) finish(run, false, (e && e.message) || String(e));
    }
  }

  // ---------------------------------------------------------------- the button on each Python block
  function addButtons(root) {
    for (const block of (root.querySelectorAll ? root.querySelectorAll('.code-block') : [])) {
      if (block.querySelector('.code-run')) continue;
      if (!isPython(block.querySelector('pre > code'))) continue;
      if (block.closest('.chat-live, .rs-live, .streaming')) continue;  // still being written: Run once it's whole
      const head = block.querySelector('.code-head');
      const copy = head && head.querySelector('.code-copy');
      if (!head) continue;
      const b = h('button', { type: 'button', class: 'code-run', title: 'Run this Python here (sandboxed: no network, no access to your library)',
        'aria-label': 'Run this code' }, h('span', { text: 'Run' }));
      b.addEventListener('mousedown', (e) => e.preventDefault());
      b.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); runBlock(block); });
      head.insertBefore(b, copy || null);
    }
  }
  const mo = new MutationObserver((list) => {
    for (const m of list) for (const n of m.addedNodes) if (n.nodeType === 1) {
      if (n.classList && n.classList.contains('code-block')) addButtons(n.parentElement || n);
      else if (n.querySelector && n.querySelector('.code-block')) addButtons(n);
    }
  });
  const go = () => { addButtons(document); mo.observe(document.body, { childList: true, subtree: true }); };
  if (document.body) go(); else document.addEventListener('DOMContentLoaded', go);

  window.RBRunCode = { run: runBlock, stop, isRunning: () => !!current, limits: LIMITS };
})();
