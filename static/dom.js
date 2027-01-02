/* research_brain: the element builder, style sheet and request helpers that the scripts here share (window.RBDom).
 * Loaded first, in the app, the PDF viewer and the presenter's window. It fetches and draws nothing by itself.
 */
(() => {
  'use strict';
  /** An element. In `attrs`, text and html are its content, on* functions are listeners, true is an attribute without
   *  a value, and false or null is left out; so is a child (an element, text, or lists of them) that is false or null. */
  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'text') e.textContent = v;
      else if (k === 'html') e.innerHTML = v;
      else if (k.startsWith('on') && typeof v === 'function') e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    e.append(...kids.flat(Infinity).filter((c) => c != null && c !== false));
    return e;
  }
  /** Adds a style sheet to the page. */
  const addCSS = (text, id) => document.head.append(el('style', { text, id }));
  /** A notice at the edge of the app's window; the PDF viewer has none. */
  const toast = (msg, kind, opts) => { const rb = window.__rb; return rb && rb.toast ? rb.toast(msg, kind, opts) : null; };
  const say = (msg, kind = 'ok') => toast(msg, kind);
  /** The JSON of an answer of the server (null when it is none). Its error says why, and has the status and the data.
   *  `more`: what else fetch is told. */
  async function call(method, path, body, more) {
    const json = body != null && !(body instanceof FormData);
    const r = await fetch(path, { method, headers: json ? { 'Content-Type': 'application/json' } : {}, body: json ? JSON.stringify(body) : body, ...more });
    const data = await r.json().catch(() => null);
    if (r.ok) return data;
    const { errText } = window.__rb || {}, why = data && data.detail;
    throw Object.assign(new Error(errText ? errText(data, r.status) : (typeof why === 'string' && why) || `Request failed (HTTP ${r.status})`), { status: r.status, data });
  }
  window.RBDom = { el, addCSS, toast, say, call };
})();
