/* research_brain: the sandbox page's script (static/runcode/sandbox.html). It sits between the app and the worker
 * that runs Python: messages from the app (only from the page that framed it) start runs, and what the worker
 * reports goes back to the app. The worker is made from a blob: URL (this page has an opaque origin, so it
 * can't start a worker from a server URL), and it inherits this page's policy: no network, no app API.
 */
(() => {
  'use strict';
  const base = new URL('./', location.href).href;  // .../api/pyodide/files/: where Pyodide's files are
  const up = (msg) => { try { parent.postMessage(Object.assign({ rbRun: 1 }, msg), '*'); } catch { /* the app went away */ } };
  let worker = null;
  const queue = [];

  async function start() {
    try {
      const src = await (await fetch(base + 'worker.js')).text();
      worker = new Worker(URL.createObjectURL(new Blob([src], { type: 'text/javascript' })));
      worker.onmessage = (e) => up(e.data || {});
      worker.onerror = (e) => { up({ type: 'fatal', text: (e && e.message) || 'Python stopped' }); };
      worker.postMessage({ type: 'init', base });
      while (queue.length) worker.postMessage(queue.shift());
    } catch (e) {
      up({ type: 'fatal', text: 'Python could not start: ' + ((e && e.message) || e) });
    }
  }

  window.addEventListener('message', (e) => {
    if (e.source !== parent) return;  // only the app that framed this page
    const d = e.data || {};
    if (d.type !== 'run' || typeof d.code !== 'string' || typeof d.id !== 'string') return;
    const msg = { type: 'run', id: d.id, code: d.code.slice(0, 200000) };
    if (d.look && typeof d.look === 'object') { try { msg.look = JSON.parse(JSON.stringify(d.look).slice(0, 4000)); } catch { /* none */ } }
    if (worker) worker.postMessage(msg); else queue.push(msg);
  });

  start();
  up({ type: 'frame-ready' });
})();
