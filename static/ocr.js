/* research_brain: text recognition for scanned PDFs, in the page (app/ocr.py, app/ocr_api.py).
 * 1. A paper's page: window.__rbOcr.slot(n) is a line under the paper's buttons. A PDF whose pages have no text
 *    (a scan) says so, with "Recognise text"; while it runs, the page it is on and "Stop"; afterwards, which pages
 *    were recognised (they may contain errors) and which of those the recogniser was unsure of.
 * 2. After an import: window.__rbOcr.imported(note) offers to recognise a scan that was just added (or says it
 *    has started, when the setting is on).
 * 3. Settings > Adding papers > Scanned PDFs: window.__rbOcr.settingsSection(say): "Recognise text in scanned
 *    PDFs on this computer" (off unless you turn it on), the languages, and what does the recognising. With no
 *    recogniser on the computer the section says why and the switch is off.
 * Everything is done on this computer: nothing is sent to the internet or to an AI.
 * GET/PUT /api/ocr, GET/POST/DELETE /api/ocr/paper/{id}.
 */
(() => {
  'use strict';
  const rb = () => window.__rb || null;

  const style = document.createElement('style');
  style.textContent = `
  .ocr-line { display: flex; gap: 4px 10px; align-items: center; flex-wrap: wrap; margin: 8px 0 2px; font: 12.5px/1.5 var(--sans); color: var(--ink-2); }
  .ocr-line[hidden] { display: none; }
  .ocr-line b { color: var(--ink); font-weight: 600; }
  .ocr-line .ocr-say { flex: 1 1 280px; min-width: 0; overflow-wrap: anywhere; }
  .ocr-line .btn { flex: none; }
  .ocr-line .ocr-low { color: var(--red); }
  .ocr-line progress { width: 120px; height: 6px; accent-color: var(--ink); flex: none; }
  .ocr-langs { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 8px 0 2px; font: 13px/1.45 var(--sans); color: var(--ink); }
  .ocr-langs input { width: 220px; max-width: 100%; height: 32px; padding: 0 9px; box-sizing: border-box; font: 13px var(--sans); color: var(--ink); background: var(--sheet); border: 1px solid var(--rule); border-radius: 0; }
  .ocr-langs .ocr-hint { font: 12.5px/1.5 var(--sans); color: var(--ink-2); }
  .ocr-langs[hidden] { display: none; }
  .ocr-langs input:focus-visible { outline: 2px solid color-mix(in srgb, var(--ink) 35%, transparent); outline-offset: 1px; }
  `;
  document.head.appendChild(style);

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === 'text') e.textContent = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (v === true) e.setAttribute(k, '');
      else if (v !== false && v != null) e.setAttribute(k, v);
    }
    for (const c of kids.flat(Infinity)) if (c != null) e.append(c);
    return e;
  }
  async function call(method, path, body) {
    const res = await fetch(path, { method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined });
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new Error((data && typeof data.detail === 'string' && data.detail) || `Request failed (HTTP ${res.status})`);
    return data;
  }
  const url = (id) => `/api/ocr/paper/${encodeURIComponent(id)}`;
  const busy = (st) => !!(st.job && (st.job.state === 'queued' || st.job.state === 'running'));

  /** "p. 3", "pp. 2, 3 and 7", "pp. 1 to 12" */
  function pages(list) {
    const a = [...list].sort((x, y) => x - y);
    if (!a.length) return '';
    if (a.length === 1) return `p. ${a[0]}`;
    if (a[a.length - 1] - a[0] === a.length - 1) return `pp. ${a[0]} to ${a[a.length - 1]}`;
    const shown = a.slice(0, 12).join(', ');
    return a.length > 12 ? `pp. ${shown} and ${a.length - 12} more` : `pp. ${shown.replace(/, (\d+)$/, ' and $1')}`;
  }

  // ---------------------------------------------------------------- a paper's page
  // what each paper's line last said: a page drawn again (the note changed, static/live.js) shows it at once
  // and not after the next answer from the server (the line went away and came back as recognition finished)
  const known = new Map();
  function slot(n) {
    const line = el('div', { class: 'ocr-line', id: 'ocr-line', hidden: true, 'data-paper': n.id });
    if (!n || n.type !== 'paper' || !n.has_pdf) return line;
    let timer = null, was = false;
    const again = (ms) => { clearTimeout(timer); timer = setTimeout(load, ms); };
    async function load() {
      if (!line.isConnected) return;
      try {
        const st = await call('GET', url(n.id));
        await window.RB.pressEnd();  // (this comes round every 700 ms while it runs, and Stop is on the line)
        paint(st);
      } catch { if (was) again(3000); /* the line stays as it is, and it asks again while text is read */ }
    }
    async function act(method, btn) {
      btn.disabled = true;
      try { paint(await call(method, url(n.id))); } catch (e) { btn.disabled = false; const r = rb(); if (r) r.toast(e.message, 'error'); }
    }
    function paint(st) {
      known.set(n.id, st);
      const kids = [];
      const say = (...parts) => el('span', { class: 'ocr-say', role: 'status' }, parts);
      const read = st.recognised || [], miss = st.missing || [], low = st.low || [];
      line.dataset.state = busy(st) ? 'running' : read.length ? 'recognised' : (miss.length || st.unread) ? 'scan' : 'text';
      if (busy(st)) {
        const j = st.job;
        kids.push(say(el('b', { text: 'Recognising text on this computer. ' }),
          j.state === 'queued' ? 'Waiting for another paper to finish.' : j.total ? `Page ${Math.min(j.done + 1, j.total)} of ${j.total}.` : 'Starting.'));
        if (j.total) kids.push(el('progress', { max: j.total, value: j.done, 'aria-label': 'Pages recognised' }));
        kids.push(el('button', { type: 'button', class: 'btn btn-text', 'data-act': 'ocr-stop', title: 'Stop. The pages already recognised are kept, and it carries on from there next time.', text: 'Stop',
          onclick: (e) => act('DELETE', e.currentTarget) }));
        was = true;
        again(700);
      } else {
        const left = miss.length || st.unread;
        const failed = st.job && st.job.state === 'error' ? ` It stopped: ${st.job.error}.${left && st.engine ? ' You can try again.' : ''}` : '';
        if (read.length) {
          kids.push(say(el('b', { text: 'Recognised text. ' }),
            `The text of ${pages(read)} was read from the scanned page${read.length === 1 ? '' : 's'} on this computer and may contain errors.`,
            low.length ? el('span', { class: 'ocr-low', text: ` Low confidence: ${pages(low)}.` }) : null,
            left && miss.length ? ` ${miss.length === 1 ? 'One page still has' : `${miss.length} pages still have`} no text.` : null, failed || null));
        } else if (left) {
          const what = st.unread ? 'research brain has not read any text from this PDF (it tries when the PDF is opened)'
            : miss.length >= st.pages ? 'This PDF is a scan: its pages have no text'
              : `${miss.length} of this PDF’s ${st.pages} pages ${miss.length === 1 ? 'has' : 'have'} no text (scanned)`;
          kids.push(say(el('b', { text: 'No text. ' }), `${what}, so search and the AI can’t read ${st.unread || miss.length >= st.pages ? 'it' : 'them'}.`,
            st.engine ? null : ` ${st.why}`, failed || null));
        }
        if (left && st.engine) {
          kids.push(el('button', { type: 'button', class: 'btn', 'data-act': 'ocr-start',
            title: `Read the text of the scanned pages with ${st.engine_name}. It is done on this computer: nothing is sent to the internet or to an AI. The PDF itself is not changed.`,
            text: read.length ? 'Recognise the rest' : 'Recognise text', onclick: (e) => act('POST', e.currentTarget) }));
        }
        if (was) {  // it just finished: the paper has text now (search, Ask about this paper)
          was = false;
          const r = rb();
          if (r && r.S && r.S.cur && r.S.cur.id === n.id) r.S.cur.has_text = true;
          if (r && r.refreshGraph) r.refreshGraph().catch(() => {});
        }
      }
      line.replaceChildren(...kids);
      line.hidden = !kids.length;
    }
    if (known.has(n.id)) paint(known.get(n.id));
    setTimeout(load, 0);  // and what it says now
    return line;
  }

  // ---------------------------------------------------------------- a PDF that was just added
  async function imported(note) {
    const r = rb();
    if (!r || !note || note.duplicate || note.type !== 'paper' || !note.has_pdf) return;
    let st;
    try { st = await call('GET', url(note.id)); } catch { return; }
    if (!st.scan && !st.unread) return;
    const title = r.truncate ? r.truncate(note.title || 'This PDF', 50) : (note.title || 'This PDF');
    if (busy(st) || (st.auto && st.engine)) { r.toast(`“${title}” is a scan: its text is being recognised on this computer.`, 'info', { ms: 7000 }); return; }
    if (!st.engine) return;  // the paper's page says why there is nothing to recognise it with
    r.toast(`“${title}” is a scan with no text, so it can’t be searched. Recognise its text on this computer?`, 'info', { ms: 15000,
      action: { label: 'Recognise text', fn: async () => {
        try { await call('POST', url(note.id)); const line = document.querySelector(`#ocr-line[data-paper="${CSS.escape(note.id)}"]`); if (line && r.reloadCur) r.reloadCur(); }
        catch (e) { r.toast(e.message, 'error'); }
      } } });
  }

  // ---------------------------------------------------------------- Settings
  function settingsSection(say) {
    const sw = el('input', { type: 'checkbox', id: 'ocr-auto' });
    const state = el('span', { id: 'ocr-state' });
    const how = el('p', { class: 'ls-p', id: 'ocr-how' });
    const langs = el('input', { type: 'text', id: 'ocr-langs', spellcheck: false, autocomplete: 'off', placeholder: 'The system’s languages', 'aria-label': 'Languages of your scanned papers' });
    const langRow = el('label', { class: 'ocr-langs' }, el('span', { text: 'Languages' }), langs,
      el('span', { class: 'ocr-hint', text: 'For example: en, de. Empty: the languages of this computer.' }));
    const sec = el('section', { class: 'ls-sec', id: 'ls-ocr' },
      el('div', { class: 'ls-h', text: 'Scanned PDFs' }),
      el('p', { class: 'ls-p', text: 'A scanned paper is pictures of pages: it has no text to search, quote or send to the AI. Its text can be recognised on this computer. Nothing is sent to the internet or to an AI, the PDF itself is not changed, and recognised text is marked as such because it may contain errors.' }),
      el('label', { class: 'ls-check' }, sw, el('span', {}, 'Recognise text in scanned PDFs on this computer. ', state)),
      how, langRow);
    function paint(s) {
      sw.checked = !!s.auto && !!s.engine;
      sw.disabled = !s.engine;
      state.textContent = !s.engine ? 'Not available.' : s.auto ? 'On: scans are recognised when you add them, in the background.' : 'Off: a scan’s page offers “Recognise text”.';
      how.textContent = s.engine ? `Done by ${s.engine_name}.` : s.why;
      langRow.hidden = !s.engine;
      if (document.activeElement !== langs) langs.value = (s.languages || []).join(', ');
    }
    // Only the answer to the latest request is shown: an earlier one's answer that arrives later (the languages'
    // save, when the switch is pressed right after it) describes what was, and would put the switch back.
    let asked = 0;
    const ask = async (method, body) => { const mine = ++asked; const s = await call(method, '/api/ocr', body); if (mine === asked) paint(s); return s; };
    sw.addEventListener('change', async () => {
      try {
        const s = await ask('PUT', { auto: sw.checked });
        say(s.auto ? 'Scanned PDFs are recognised on this computer from now on, the ones already in your library too.' : 'Scanned PDFs are no longer recognised by themselves.');
      } catch (e) { sw.checked = !sw.checked; say(e.message, true); }
    });
    langs.addEventListener('change', async () => {
      try { const s = await ask('PUT', { languages: langs.value }); langs.blur(); say(s.languages.length ? `Scans are read as ${s.languages.join(', ')}.` : 'Scans are read in the languages of this computer.'); }
      catch (e) { say(e.message, true); }
    });
    langs.addEventListener('keydown', (e) => { if (e.key === 'Enter') langs.blur(); });  // Enter saves (WebKit saves a text field only when it is left)
    ask('GET').catch(() => { how.textContent = 'Text recognition could not be asked about just now.'; sw.disabled = true; });
    return sec;
  }

  window.__rbOcr = { slot, imported, settingsSection, pages };
})();
