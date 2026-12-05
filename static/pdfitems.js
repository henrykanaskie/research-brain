/* research_brain: a paper's tables and equations, read from its PDF (app/pdfitems.py, app/pdfitems_api.py).
 * 1. A paper's page: window.__rbPdfItems.slot(n) is the "Tables and equations" section. Opening it reads the
 *    PDF once (on this computer, kept beside the paper's text afterwards) and lists each table and each
 *    displayed equation with its page.
 *      - a table: its caption, its rows, and Copy as CSV, Copy as markdown, Save CSV, Make a chart (the chart is
 *        drawn from the CSV by the figures code: RBFigures.parseTable, guessMap, tableChart, tableBlock) and a
 *        jump to its page in the viewer. A table whose columns could not be told with confidence is shown as
 *        the picture of it from the page, with no numbers: wrong numbers are worse than none.
 *      - an equation: the picture of it cropped from the page, its number, and the jump to its page.
 *    Pages with no text layer (scans) are not searched; the section says which.
 * 2. In an answer: an anchor like [Eq. (7), p. 4] or [Table 2, p. 5] (the paper's text holds the first kind in
 *    place of each displayed equation) becomes a link; clicking it shows the item under the line, with the
 *    jump to its page. The paper is the one cited nearest to the anchor, or the paper the chat is about.
 * Nothing here calls an AI or the internet.
 */
(() => {
  'use strict';
  const rb = () => window.__rb || null;

  const style = document.createElement('style');
  style.textContent = `
  .pi-sec { margin-top: 14px; }
  .pi-body { margin-top: 8px; display: grid; gap: 14px; }
  .pi-say { font: 12.5px/1.5 var(--sans); color: var(--ink-2); margin: 0; overflow-wrap: anywhere; }
  .pi-say b { color: var(--ink); font-weight: 600; }
  .pi-item { border-top: 1px solid var(--rule); padding-top: 8px; min-width: 0; }
  .pi-head { display: flex; align-items: center; gap: 8px; min-width: 0; }
  .pi-head .pi-label { font: 600 13px/1.4 var(--sans); color: var(--ink); flex: none; }
  .pi-head .pi-page { font: 12.5px/1.4 var(--sans); color: var(--ink-2); flex: none; font-variant-numeric: tabular-nums; }
  .pi-head .pi-low { font: 500 11.5px/1.4 var(--sans); color: var(--red); border: 1px solid currentColor; padding: 0 6px; border-radius: 9px; flex: none; }
  .pi-tools { display: flex; align-items: center; gap: 2px; margin-left: auto; flex: none; }
  .pi-tools .btn-icon { height: 32px; width: 32px; flex: none; display: inline-flex; align-items: center; }
  .pi-tools .btn-icon svg { display: block; }
  .pi-cap { font: 12.5px/1.5 var(--sans); color: var(--ink-2); margin: 2px 0 6px; overflow-wrap: anywhere; }
  .pi-table { max-width: 100%; max-height: 300px; overflow: auto; border: 1px solid var(--rule); background: var(--sheet); }
  .pi-table table { border-collapse: collapse; font: 12.5px/1.4 var(--sans); color: var(--ink); font-variant-numeric: tabular-nums; }
  .pi-table th, .pi-table td { padding: 4px 9px; text-align: left; white-space: nowrap; border-bottom: 1px solid var(--rule); user-select: text; -webkit-user-select: text; }
  .pi-table th { font-weight: 600; position: sticky; top: 0; background: var(--sheet); }
  .pi-table tr:last-child td { border-bottom: 0; }
  .pi-img { display: block; max-width: 100%; height: auto; background: #fff; border: 1px solid var(--rule); border-radius: 2px; }
  .pi-eq .pi-img { max-height: 160px; width: auto; }
  .pi-chart { margin-top: 8px; }
  a.pi-anchor { color: inherit; text-decoration: underline dotted; text-underline-offset: 2px; cursor: pointer; }
  a.pi-anchor:hover { text-decoration-style: solid; }
  .pi-pop { display: block; margin: 6px 0 8px; padding: 8px 10px; border: 1px solid var(--rule); background: var(--sheet); border-radius: var(--r, 3px); max-width: 100%; box-sizing: border-box; }
  .pi-pop .pi-item { border-top: 0; padding-top: 0; }
  `;
  document.head.appendChild(style);

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === 'text') e.textContent = v;
      else if (k === 'html') e.innerHTML = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (v === true) e.setAttribute(k, '');
      else if (v !== false && v != null) e.setAttribute(k, v);
    }
    for (const c of kids.flat(Infinity)) if (c != null) e.append(c);
    return e;
  }
  async function call(path) {
    const res = await fetch(path);
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new Error((data && typeof data.detail === 'string' && data.detail) || `Request failed (HTTP ${res.status})`);
    return data;
  }
  const say = (msg, kind) => { const r = rb(); if (r && r.toast) r.toast(msg, kind || 'info'); };
  const icon = (d) => `<svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const ICONS = {
    csv: icon('<rect x="6.5" y="6.5" width="10" height="10" rx="1.5"/><path d="M13.5 6.5V5a1.5 1.5 0 0 0-1.5-1.5H5A1.5 1.5 0 0 0 3.5 5v7A1.5 1.5 0 0 0 5 13.5h1.5"/>'),
    md: icon('<rect x="3" y="4.5" width="14" height="11" rx="1.5"/><path d="M3 8.5h14M8 8.5v7M12.5 8.5v7"/>'),
    save: icon('<path d="M10 3.5v9M6.5 9l3.5 3.5L13.5 9"/><path d="M4 16.5h12"/>'),
    chart: icon('<path d="M3.5 16.5h13"/><path d="M6 13.5v-4M10 13.5v-8M14 13.5v-6"/>'),
    page: icon('<path d="M11.5 3.5h5v5"/><path d="M16.5 3.5 9.5 10.5"/><path d="M14.5 11.5v3.5a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 15V7A1.5 1.5 0 0 1 5 5.5h3.5"/>'),
  };
  const viewerHref = (id, page) => `/viewer/${encodeURIComponent(id)}#page=${page}`;
  const fileStem = (s) => String(s || 'table').replace(/[^\w.-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'table';

  async function copy(text, what) {
    let ok = false;
    try {
      if (window.RBCopy && window.RBCopy.copy) ok = await window.RBCopy.copy(text);
      else { await navigator.clipboard.writeText(text); ok = true; }
    } catch { ok = false; }
    say(ok !== false ? `${what} copied` : 'Could not copy', ok !== false ? 'info' : 'error');
  }

  /** A chart drawn from the table's CSV, through the figures code's own path for a pasted table. */
  function chartOf(it) {
    const P = window.RBFigures, r = rb();
    if (!P || !P.parseTable || !r || !r.mdEl) throw new Error('Charts are not available here');
    const tb = P.parseTable(it.csv, { name: it.label, header: true });
    const map = P.guessMap(tb);
    const drawn = P.tableChart(tb, map);
    if (it.caption && !drawn.spec.caption) drawn.spec.caption = it.caption;
    return r.mdEl('```chart\n' + P.tableBlock(drawn.spec) + '\n```', 'md pi-chart');
  }
  const draw = (root) => { if (window.RBVisuals && window.RBVisuals.draw) window.RBVisuals.draw(root); };

  function tool(act, label, svg, fn) {
    return el('button', { type: 'button', class: 'btn btn-icon', 'data-act': act, title: label, 'aria-label': label, html: svg, onclick: fn });
  }

  function itemEl(paper, it) {
    const jump = el('a', { class: 'btn btn-icon', 'data-act': 'pi-page', href: viewerHref(paper, it.page), target: '_blank', rel: 'noopener',
      title: `Open page ${it.page} in the viewer`, 'aria-label': `Open page ${it.page} in the viewer`, html: ICONS.page });
    const head = el('div', { class: 'pi-head' },
      el('span', { class: 'pi-label', text: it.label }),
      el('span', { class: 'pi-page', text: `p. ${it.page}` }));
    const box = el('div', { class: `pi-item pi-${it.kind}`, 'data-item': it.id, 'data-kind': it.kind, 'data-page': it.page }, head);
    const tools = el('div', { class: 'pi-tools' });
    if (it.kind === 'table') {
      const low = it.confidence !== 'high' || !(it.rows || []).length;
      box.dataset.confidence = low ? 'low' : 'high';
      if (low) head.append(el('span', { class: 'pi-low', text: 'Low confidence', title: (it.why || []).join('; ') }));
      if (!low) {
        tools.append(
          tool('pi-copy-csv', 'Copy as CSV', ICONS.csv, () => copy(it.csv, 'CSV')),
          tool('pi-copy-md', 'Copy as markdown', ICONS.md, () => copy(it.markdown, 'Markdown table')),
          tool('pi-save-csv', 'Save CSV', ICONS.save, () => {
            const B = window.RBBlocks;
            if (B && B.saveFile) B.saveFile(`${fileStem(it.label)}.csv`, 'text/csv', it.csv);
          }),
          tool('pi-chart', 'Make a chart from this table', ICONS.chart, () => {
            const old = box.querySelector('.pi-chart');
            if (old) { old.remove(); return; }
            try { const c = chartOf(it); box.append(c); draw(c); } catch (e) { say(`No chart could be made from this table. ${e.message}`, 'error'); }
          }));
      }
      tools.append(jump);
      head.append(tools);
      if (it.caption) box.append(el('p', { class: 'pi-cap', text: it.caption }));
      if (low) {
        box.append(el('p', { class: 'pi-say', text: 'The columns of this table could not be read with confidence'
          + ((it.why || []).length ? ` (${it.why.join('; ')})` : '') + ', so its numbers are not given here. This is the table as it is on the page.' }));
        if (it.image) box.append(el('img', { class: 'pi-img', src: it.image, alt: `${it.label} on page ${it.page}`, loading: 'lazy' }));
      } else {
        const t = el('table', null,
          el('thead', null, el('tr', null, it.rows[0].map((c) => el('th', { text: c })))),
          el('tbody', null, it.rows.slice(1).map((r) => el('tr', null, r.map((c) => el('td', { text: c }))))));
        box.append(el('div', { class: 'pi-table', tabindex: '0', role: 'region', 'aria-label': it.label }, t));
      }
    } else {
      tools.append(jump);
      head.append(tools);
      if (it.image) box.append(el('img', { class: 'pi-img', src: it.image, alt: `${it.label} on page ${it.page}`, loading: 'lazy' }));
    }
    return box;
  }

  function pagesText(list) {
    const O = window.__rbOcr;
    return O && O.pages ? O.pages(list) : `p. ${list.join(', ')}`;
  }

  // ---------------------------------------------------------------- a paper's page
  function slot(n) {
    const count = el('span', { class: 'n' });
    const body = el('div', { class: 'pi-body' });
    const det = el('details', { class: 'disclose section pi-sec', id: 'pi-sec', 'data-paper': n && n.id, 'data-state': 'closed' },
      el('summary', null, el('span', { class: 'sec-title' }, 'Tables and equations', count)), body);
    if (!n || n.type !== 'paper' || !n.has_pdf) { det.hidden = true; return det; }
    let loaded = false, busy = false, wanted = false;
    function paint(st) {
      const kids = [];
      if (st.state === 'ready') {
        loaded = true;
        count.textContent = st.items.length ? String(st.items.length) : '';
        det.dataset.state = 'ready';
        det.dataset.tables = st.tables;
        det.dataset.equations = st.equations;
        const scans = st.no_text || [];
        if (!st.items.length) {
          kids.push(el('p', { class: 'pi-say', role: 'status', text: scans.length && scans.length >= st.pages
            ? 'This PDF is a scan: its pages have no text layer, so tables and equations can’t be found in it. Recognised text has no positions on the page.'
            : 'No table or displayed equation was found in this PDF.' }));
        }
        for (const it of st.items) kids.push(itemEl(n.id, it));
        if (st.items.length || scans.length < st.pages) {
          if (scans.length) kids.push(el('p', { class: 'pi-say pi-scans', text: `Not searched: ${pagesText(scans)} (scanned, no text layer).` }));
          if (st.items.length) kids.push(el('p', { class: 'pi-say', text: 'Read from the PDF on this computer. Check a number against the page before you rely on it.' }));
        }
      } else if (st.state === 'no_pdf') {
        det.dataset.state = 'no_pdf';
        kids.push(el('p', { class: 'pi-say', text: 'The PDF is not on this computer, so it can’t be read for tables and equations.' }));
      }
      body.replaceChildren(...kids);
    }
    async function load(build) {
      if (loaded) return;
      if (busy) { wanted = wanted || build; return; }   // opened while the first look is still out: read it after
      busy = true;
      if (build) {
        det.dataset.state = 'reading';
        body.replaceChildren(el('p', { class: 'pi-say', role: 'status', text: 'Reading the PDF…' }));
      }
      try {
        const st = await call(`/api/pdfitems/${encodeURIComponent(n.id)}${build ? '?build=1' : ''}`);
        if (st.state !== 'none') paint(st);
      } catch (e) {
        if (build) { det.dataset.state = 'error'; body.replaceChildren(el('p', { class: 'pi-say', role: 'alert', text: e.message })); }
      } finally {
        busy = false;
        if (wanted && !loaded) { wanted = false; load(true); }
      }
    }
    det.addEventListener('toggle', () => { if (det.open && !loaded) load(true); });
    load(false);   // what is already kept shows its count at once; nothing is read until the section is opened
    return det;
  }

  // ---------------------------------------------------------------- anchors in an answer
  const ANCHOR = /\[((?:Eq\.|Equation)\s*(?:\([A-Za-z]?\.?\d{1,3}(?:[.\-]\d{1,3})?[a-z]?\)|#\d{1,3})|Table\s+[A-Z]?\.?\d{1,3}),\s*p\.[\s ]*(\d{1,4})\]/g;

  function paperOf(node) {
    const body = node.closest('.msg-body, .md');
    const cites = body ? [...body.querySelectorAll('a.cite[data-cid], a[href^="/viewer/"]')].filter((a) => !a.classList.contains('pi-anchor')) : [];
    const idOf = (a) => a.dataset.cid || decodeURIComponent((/^\/viewer\/([^#?/]+)/.exec(a.getAttribute('href') || '') || [])[1] || '');
    let before = null, after = null;
    for (const a of cites) {
      const pos = node.compareDocumentPosition(a);
      if (pos & Node.DOCUMENT_POSITION_PRECEDING) before = a;
      else if (!after && (pos & Node.DOCUMENT_POSITION_FOLLOWING)) after = a;
    }
    // "…[Eq. (7), p. 4] [[paper]]": the citation right after it in the sentence, else the one before
    const pick = after && (!before || after.parentNode === node.parentNode) ? after : before || after;
    const r = rb();
    return (pick && idOf(pick)) || (r && r.S && r.S.chatPaper) || '';
  }

  function linkify(root) {
    if (!root || !root.querySelectorAll) return;
    const bodies = root.matches && root.matches('.msg.assistant .msg-body') ? [root] : [...root.querySelectorAll('.msg.assistant .msg-body')];
    for (const body of bodies) {
      const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT, {
        acceptNode: (t) => (t.nodeValue.indexOf('[') >= 0 && !t.parentNode.closest('a, code, pre, button, .pi-pop, .katex, svg')
          ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT) });
      const hits = [];
      while (walker.nextNode()) { ANCHOR.lastIndex = 0; if (ANCHOR.test(walker.currentNode.nodeValue)) hits.push(walker.currentNode); }
      for (const t of hits) {
        const frag = document.createDocumentFragment();
        let at = 0, m;
        ANCHOR.lastIndex = 0;
        const s = t.nodeValue;
        while ((m = ANCHOR.exec(s))) {
          if (m.index > at) frag.append(s.slice(at, m.index));
          frag.append(el('a', { class: 'pi-anchor', href: '#', role: 'button', 'data-label': m[1], 'data-page': m[2],
            title: `Show ${m[1]} from page ${m[2]} of the paper`, text: m[0] }));
          at = m.index + m[0].length;
        }
        if (at < s.length) frag.append(s.slice(at));
        t.parentNode.replaceChild(frag, t);
      }
    }
  }

  async function openAnchor(a) {
    const next = a.nextElementSibling;
    if (next && next.classList.contains('pi-pop')) { next.remove(); return; }
    const paper = paperOf(a);
    const pop = el('span', { class: 'pi-pop', 'data-label': a.dataset.label });
    a.insertAdjacentElement('afterend', pop);
    if (!paper) { pop.append(el('span', { class: 'pi-say', text: 'This anchor is not beside a citation, so the paper it means is not known.' })); return; }
    pop.append(el('span', { class: 'pi-say', role: 'status', text: 'Reading the PDF…' }));
    try {
      const it = await call(`/api/pdfitems/${encodeURIComponent(paper)}/find?label=${encodeURIComponent(a.dataset.label)}&page=${encodeURIComponent(a.dataset.page)}`);
      pop.replaceChildren(itemEl(paper, it));
    } catch (e) {
      pop.replaceChildren(el('span', { class: 'pi-say', text: e.message + '. ' }),
        el('a', { href: viewerHref(paper, a.dataset.page), target: '_blank', rel: 'noopener', text: `Open page ${a.dataset.page}` }));
    }
  }

  document.addEventListener('click', (e) => {
    const a = e.target && e.target.closest && e.target.closest('a.pi-anchor');
    if (!a) return;
    e.preventDefault();
    openAnchor(a);
  });

  let pending = null;
  function watch() {
    const log = document.getElementById('chat-log');
    if (!log) return false;
    new MutationObserver(() => {
      if (pending) return;
      pending = setTimeout(() => { pending = null; linkify(log); }, 120);
    }).observe(log, { childList: true, subtree: true, characterData: true });
    linkify(log);
    return true;
  }
  if (!watch()) document.addEventListener('DOMContentLoaded', watch, { once: true });

  window.__rbPdfItems = { slot, linkify, itemEl, chartOf };
})();
