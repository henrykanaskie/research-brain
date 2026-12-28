/* Citations the app could not confirm, marked in a finished answer (app/citecheck.py checks them on this
 * computer once the answer is written: no AI).
 *   - "[[paper]] p. 9" whose page was not among the passages read, and whose text does not say it:
 *     the citation gets a dotted line under it, and says "page unverified" and why when pointed at;
 *   - a page that a passage the AI did read clearly says instead: the citation is moved to that page (dotted
 *     underline, the page it said in the tooltip);
 *   - a quotation that is not in the cited paper word for word: the same on the citation, and the quoted words
 *     underlined. Clicking the underlined words (or Enter on them) says why, and offers the paper.
 * The marks are classes and attributes, so they are never part of the answer's text: copying an answer, or
 * reading the sentence before a citation (static/app.js pinCitations), is unchanged.
 *
 * The server sends only the citations that are not simply fine: {id, page, n, status, to?, why, quote?,
 * quote_text?}. A citation is found again here by the paper it means, its page, and which such citation it is (n).
 * Used by the chat (below) and by the PDF viewer's Ask panel (static/viewer.html calls RBCiteCheck.mark).
 */
(function () {
  'use strict';
  const NBSP = ' ';

  /** Say on the citation itself what could not be confirmed: a dotted line under it (CSS, by class), and the
   *  reason when it is pointed at or read aloud. Nothing is added beside it, and nothing to the answer's text. */
  function note(el, text, why) {
    el.dataset.ccNote = el.dataset.ccNote ? `${el.dataset.ccNote}, ${text}` : text;
    el.title = el.title ? `${el.title} ${why}` : why;
    el.setAttribute('aria-description', el.title);
  }

  /** {id, page} of a rendered citation: the paper whose pages it means, and the page it names ('' if none). */
  function keyOf(el, opts) {
    const root = (id) => (opts.root ? opts.root(id) : id);
    if (el.classList.contains('unresolved')) return null;
    const href = el.getAttribute('href') || '';
    let m = /^\/viewer\/([^#?]+)(?:#page=(\d+))?/.exec(href);
    if (m) return { id: root(decodeURIComponent(m[1])), page: m[2] || '' };
    m = /^\/#note=([^&]+)/.exec(href);
    if (m) return { id: root(decodeURIComponent(m[1])), page: '' };
    if (el.dataset.cid) return { id: root(el.dataset.cid), page: el.dataset.cpage || '' };
    if (el.dataset.open) return { id: root(el.dataset.open), page: el.dataset.cpage || '' };
    if (opts.self && el.dataset.page) return { id: opts.self, page: el.dataset.page };
    if (opts.self && el.tagName === 'SPAN') return { id: opts.self, page: '' };  // "this paper" in the viewer
    return null;
  }

  function move(el, from, to, why) {
    const said = `The answer said p. ${from}; ${why || 'the passage it read is on that page'}: p. ${to}.`;
    el.classList.add('cite-moved', 'cite-snapped');
    const href = el.getAttribute('href') || '';
    if (/^\/viewer\/[^#]+#page=\d+$/.test(href)) el.setAttribute('href', href.replace(/#page=\d+$/, `#page=${to}`));
    const pg = el.querySelector('.cite-page');
    if (pg && /^p\./.test(pg.textContent)) { pg.textContent = `p.${NBSP}${to}`; pg.title = said; return; }
    if (el.dataset.page) { el.dataset.page = String(to); el.textContent = `p.${NBSP}${to}`; el.title = said; return; }
    const last = el.lastChild;
    if (last && last.nodeType === 3 && /p\.[\s ]\d+\s*$/.test(last.nodeValue)) { last.nodeValue = last.nodeValue.replace(/p\.[\s ]\d+\s*$/, `p.${NBSP}${to}`); el.title = said; return; }
    flag(el, `see p. ${to}`, said, 'moved');
  }

  /** the quoted words, underlined where they stand in the citation's paragraph (when they are plain text there) */
  function underline(el, quote, why) {
    const block = el.closest('p, li, td, blockquote') || el.parentNode;
    if (!block || !quote) return;
    const w = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) {
      const node = w.currentNode, at = node.nodeValue.indexOf(quote);
      if (at < 0 || node.parentElement.closest('a, button, code, pre, .cite, .katex')) continue;
      const mid = node.splitText(at);
      mid.splitText(quote.length);
      const s = document.createElement('span');
      s.className = 'quote-unverified';
      s.title = why;
      s.tabIndex = 0;
      s.setAttribute('role', 'button');
      s.setAttribute('aria-haspopup', 'dialog');
      cites.set(s, el);
      mid.replaceWith(s);
      s.appendChild(mid);
      return;
    }
  }

  // ---- the underlined words answer a click: why they are underlined, and the paper they are cited from.
  // (They show a question mark when pointed at; the reason was only in a tooltip, which a click never opened.)
  const cites = new WeakMap();  // underlined words -> their citation
  let pop = null, popFor = null;
  function closeWhy(refocus) {
    if (!pop) return;
    pop.remove();
    if (refocus && popFor && popFor.isConnected) popFor.focus();
    pop = popFor = null;
  }
  /** Under the words, or over them when there is no room for it under them in the log: never on the question box. */
  function place() {
    const r = popFor.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
    const log = popFor.closest('#chat-log, #askLog'), end = log ? log.getBoundingClientRect().bottom : window.innerHeight - 8;
    const left = Math.max(8, Math.min(r.left, window.innerWidth - w - 8));
    const top = r.bottom + 6 + h > end && r.top - 6 - h > 8 ? Math.min(r.top, end) - 6 - h : r.bottom + 6;
    pop.style.left = `${left}px`;
    pop.style.top = `${top}px`;
  }
  function openWhy(s) {
    if (popFor === s) { closeWhy(); return; }
    closeWhy();
    if (!document.getElementById('cc-pop-style')) {
      const st = document.createElement('style');
      st.id = 'cc-pop-style';
      st.textContent = '.cc-pop{position:fixed;z-index:10000;box-sizing:border-box;max-width:min(340px,calc(100vw - 16px));padding:10px 12px;'
        + 'background:var(--sheet,#F7F7F4);color:var(--ink,#15181B);border:1px solid var(--rule,#D5D7D1);border-radius:8px;'
        + 'box-shadow:0 10px 30px -8px rgba(0,0,0,.28);font:13px/1.45 var(--sans,system-ui,sans-serif);-webkit-app-region:no-drag}'
        + '.cc-pop p{margin:0}'
        + '.cc-pop button{margin-top:8px;padding:3px 10px;font:inherit;color:inherit;background:none;border:1px solid var(--rule,#D5D7D1);border-radius:6px;cursor:pointer}'
        + '.cc-pop button:hover{border-color:currentColor}'
        + '.quote-unverified:focus-visible{outline:2px solid var(--warn,#c9781f);outline-offset:2px;border-radius:2px}';
      document.head.appendChild(st);
    }
    pop = document.createElement('div');
    pop.className = 'cc-pop';
    pop.setAttribute('role', 'dialog');
    pop.setAttribute('aria-label', 'Quote unverified');
    const p = document.createElement('p');
    p.textContent = s.title;
    pop.appendChild(p);
    const cite = cites.get(s);
    if (cite && cite.isConnected) {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = 'Open the paper';
      b.addEventListener('click', () => { closeWhy(); cite.click(); });
      pop.appendChild(b);
    }
    popFor = s;
    document.body.appendChild(pop);
    place();
  }
  document.addEventListener('click', (e) => {
    const s = e.target.closest && e.target.closest('.quote-unverified');
    if (s) {
      const sel = window.getSelection();
      if (sel && !sel.isCollapsed && String(sel).trim()) return;  // selecting the words to copy them is not a click
      openWhy(s);
    } else if (pop && !pop.contains(e.target)) closeWhy();
  });
  document.addEventListener('keydown', (e) => {
    if (pop && e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeWhy(true); return; }
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('.quote-unverified')) { e.preventDefault(); openWhy(e.target); }
  }, true);
  window.addEventListener('scroll', () => { if (pop) { if (popFor.isConnected) place(); else closeWhy(); } }, true);
  window.addEventListener('resize', () => closeWhy());

  /** Mark what `check` (an answer's citecheck) could not confirm among the citations inside `body`. Once. */
  function mark(body, check, opts) {
    if (!body || body.dataset.ccDone) return 0;
    body.dataset.ccDone = '1';
    const items = (check && check.cites) || [];
    if (!items.length) return 0;
    opts = opts || {};
    const want = new Map(items.map((c) => [`${c.id}|${c.page || ''}|${c.n || 0}`, c]));
    const seen = new Map();
    let n = 0;
    for (const el of body.querySelectorAll('.cite')) {
      const k = keyOf(el, opts);
      if (!k) continue;
      const key = `${k.id}|${k.page}`, i = seen.get(key) || 0;
      seen.set(key, i + 1);
      const c = want.get(`${key}|${i}`);
      if (!c) continue;
      n++;
      el.dataset.cc = c.status;
      if (c.status === 'moved' && c.to) move(el, c.page, c.to, c.why);
      else if (c.status === 'unverified') {
        el.classList.add('cite-unverified');
        note(el, 'page unverified', `Page ${c.page} could not be confirmed: ${c.why || 'it was not among the passages read'}.${scanned(c)} Check it in the paper.`);
      }
      if (c.quote === 'unverified') {
        const why = `These quoted words were not found word for word in the cited paper.${scanned(c)} Check the paper before using them as a quotation.`;
        el.classList.add('cite-quote-unverified');
        note(el, 'quote unverified', why);
        underline(el, c.quote_text, why);
      }
    }
    return n;
  }

  /** The text it was checked against was recognised from a scan (app/ocr.py): the difference may be a recognition
   *  error in that text, not a mistake of the answer's. */
  function scanned(c) {
    if (c.ocr === 'low') return ' The text of this paper’s scanned pages was recognised on this computer with low confidence, so the difference may well be an error in the recognised text and not in the answer.';
    if (c.ocr === 'yes') return ' The text of this paper’s scanned pages was recognised on this computer and may contain errors.';
    return '';
  }

  window.RBCiteCheck = { mark };

  // ---- the chat: every finished answer drawn in #chat-log, as soon as it is drawn (before pinCitations reads it)
  function scan() {
    const rb = window.__rb, log = document.getElementById('chat-log');
    if (!rb || !rb.S || !log) return;
    const root = (id) => { const x = rb.S.nodes && rb.S.nodes.get(id); return x && x.type === 'fragment' && x.parent ? x.parent : id; };
    for (const el of log.querySelectorAll('[data-mi]:not([data-cc-seen])')) {
      const m = (rb.S.chat || [])[+el.dataset.mi];
      if (!m || m.pending || m.role !== 'assistant') continue;
      el.dataset.ccSeen = '1';
      if (m.citecheck) mark(el.querySelector('.msg-body.md'), m.citecheck, { root });
    }
  }
  if (document.getElementById('chat-log')) {
    new MutationObserver(scan).observe(document.getElementById('chat-log'), { childList: true, subtree: true });
    scan();
  }
})();
