/* research_brain: an old slide deck to mimic, given with a question in the chat. Drop a PowerPoint file (.pptx or
 * .potx) on the question box, or pick it with the paperclip (static/chatimg.js hands it here), or give its link in
 * OneDrive or SharePoint (drop the link on the question box, or paste it there: giveLink, downloaded by research
 * brain's own window with your OneDrive sign-in, app/cloudfetch.py): it is added to your
 * slide templates (never made the default), read on this computer (app/slides_mimic.py), and shown as a chip
 * "Mimic: name" above the question. Make switches to Slides. The next question carries the deck's id (static/app.js
 * sendChat, `mimic`): the AI is told the kinds of its slides and their order, and the new deck is drawn in its look.
 * The chip's menu says what was read and holds the one choice, per deck, off by default: also share its slide
 * titles and table headings with the AI. The × takes the deck off the question (it stays in your templates).
 * Loads after static/chatimg.js and static/makepicker.js.
 */
(() => {
  'use strict';
  const rb = window.__rb;
  if (!rb) return;
  const { toast, api } = rb;
  const $ = (sel, root = document) => root.querySelector(sel);
  const form = $('#chat-form'), ta = $('#chat-input');
  if (!form || !ta) return;
  const box = $('.composer', form) || form;
  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === 'text') n.textContent = v; else if (k === 'class') n.className = v; else n.setAttribute(k, v);
    }
    n.append(...kids.filter(Boolean));
    return n;
  };

  let deck = null;  // { id, name, info (what was read: counts), share, file } or { pending: true, name }
  let seq = 0;

  const row = el('div', { class: 'cmp-mimic', hidden: '' });
  const name = el('button', { type: 'button', class: 'cmp-mimic-name', 'aria-haspopup': 'true', 'aria-expanded': 'false' });
  const readBtn = el('button', { type: 'button', class: 'cmp-mimic-read', text: 'Read slides, figures & notes',
    title: 'Attach this PowerPoint to ask about its slide text, embedded figures, and speaker notes instead of mimicking its layout' });
  const x = el('button', { type: 'button', class: 'cmp-mimic-x', text: '×' });
  const what = el('p', { class: 'cmp-mimic-what' });
  const share = el('input', { type: 'checkbox', id: 'cmp-mimic-share' });
  const menu = el('div', { class: 'cmp-mimic-menu', role: 'group', 'aria-label': 'The deck to mimic', hidden: '' }, what,
    el('label', { class: 'cmp-mimic-share', for: 'cmp-mimic-share' }, share, el('span', { text: 'Also share its slide titles and table headings' })),
    el('p', { class: 'cmp-mimic-note', text: 'Off: the AI is told only the kinds of slide and their order. The file stays on this computer, with your slide templates.' }));
  row.append(el('span', { class: 'cmp-mimic-chip' }, name, readBtn, x), menu);
  box.insertBefore(row, box.firstChild);

  const SAY = { title: 'title', outline: 'outline', section: 'section', bullets: 'slide of points', 'two-column': 'two-column slide',
    figure: 'figure', table: 'table', chart: 'chart', gantt: 'gantt chart', priority: 'priority table', quote: 'quote', closing: 'closing slide',
    backup: 'backup divider' };
  const many = (n, word) => `${n} ${word}${n === 1 ? '' : word.endsWith('s') ? '' : 's'}`;
  function described(info) {
    if (!info) return '';
    const kinds = info.kinds || {};
    const parts = ['gantt', 'priority', 'table', 'chart', 'figure', 'section', 'bullets', 'two-column']
      .filter((k) => kinds[k]).map((k) => (k === 'bullets' ? many(kinds[k], 'slide') + ' of points' : many(kinds[k], SAY[k])));
    const look = [info.table_style ? 'its table style' : '', info.logo ? 'its logo' : ''].filter(Boolean);
    return `Read on this computer: ${many(info.slides || 0, 'slide')}${parts.length ? ' (' + parts.join(', ') + ')' : ''}. `
      + `The new deck follows their order and keeps its look${look.length ? ', ' + look.join(' and ') : ''}.`;
  }

  function closeMenu() { menu.hidden = true; name.setAttribute('aria-expanded', 'false'); }
  function paint() {
    row.hidden = !deck;
    box.classList.toggle('has-mimic', !!deck);
    if (!deck) { closeMenu(); return; }
    row.classList.toggle('pending', !!deck.pending);
    name.textContent = deck.pending ? `Reading ${deck.name}…` : `Mimic: ${deck.name}`;
    name.title = deck.pending ? 'Reading the deck on this computer' : 'What was read from this deck, and what the AI is told';
    name.disabled = !!deck.pending;
    readBtn.hidden = !!deck.pending || !deck.file;
    x.title = 'Do not mimic this deck';
    x.setAttribute('aria-label', `Do not mimic ${deck.name}`);
    what.textContent = described(deck.info);
    share.checked = !!deck.share;
  }

  name.addEventListener('mousedown', (e) => e.preventDefault());
  name.addEventListener('click', () => {
    if (!deck || deck.pending) return;
    menu.hidden = !menu.hidden;
    name.setAttribute('aria-expanded', String(!menu.hidden));
  });
  x.addEventListener('mousedown', (e) => e.preventDefault());
  x.addEventListener('click', () => { clear(); ta.focus(); });
  readBtn.addEventListener('mousedown', (e) => e.preventDefault());
  readBtn.addEventListener('click', () => {
    const f = deck && deck.file;
    if (!f || !window.__rbChatFiles || !window.__rbChatFiles.add) return;
    clear();
    if (window.__rbMake && window.__rbMake.get && window.__rbMake.get() === 'slides') window.__rbMake.set('');
    window.__rbChatFiles.add([f]);
    ta.focus();
  });
  // Esc closes what the chip opened, and only that (not the chat behind it)
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || menu.hidden) return;
    e.preventDefault(); e.stopPropagation();
    closeMenu(); name.focus();
  }, true);
  document.addEventListener('mousedown', (e) => { if (!menu.hidden && !row.contains(e.target)) closeMenu(); });
  share.addEventListener('change', async () => {
    if (!deck || deck.pending) return;
    const on = share.checked, d = deck;
    try {
      const r = await api('PUT', `/api/slides/templates/${encodeURIComponent(d.id)}/share`, { on });
      d.share = !!r.share;
      toast(d.share ? `The AI will also be told the slide titles and table headings of “${d.name}”.` : `The AI is told only the kinds of slide in “${d.name}” and their order.`, 'ok');
    } catch (e) { toast(e.message || 'That could not be saved', 'error'); }
    if (deck === d) paint();
  });

  const isDeck = (f) => !!f && /\.(pptx|potx)$/i.test(f.name || '');

  /** A PowerPoint file given with the next question: added to your templates (not as the default) and read. */
  async function give(file) {
    if (!isDeck(file)) { toast('An old deck to mimic has to be a PowerPoint file (.pptx or .potx).', 'error'); return; }
    const mine = ++seq;
    deck = { pending: true, name: (file.name || 'the deck').replace(/\.(pptx|potx)$/i, '') };
    paint();
    try {
      const fd = new FormData(); fd.append('file', file, file.name);
      const res = await fetch('/api/slides/templates?mimic=1', { method: 'POST', body: fd });
      let t = null;
      try { t = await res.json(); } catch { t = null; }
      if (!res.ok || !t) throw new Error((t && typeof t.detail === 'string' && t.detail) || 'That deck could not be read');
      if (mine !== seq) return;  // removed, or another deck given, while this one was read
      deck = { id: t.id, name: t.name, info: t.mimic || null, share: !!(t.mimic && t.mimic.share), file };
      if (window.__rbMake && window.__rbMake.set) window.__rbMake.set('slides');  // giving a deck counts as picking Slides
      toast(`“${t.name}” will be mimicked by the next slides you ask for.`, 'ok');
    } catch (e) {
      if (mine !== seq) return;
      deck = null;
      toast(e.message || 'That deck could not be read', 'error');
    }
    paint();
    ta.focus();
  }

  /** Whether a link is to a PowerPoint file in OneDrive or SharePoint: by the file's name, or a sharing link made
   *  for one (/:p:/). The same test as app/cloudfetch.py is_deck. */
  function isDeckLink(url) {
    let u;
    try { u = new URL(String(url || '').trim()); } catch { return false; }
    if (u.protocol !== 'https:' || !/\.sharepoint(-mil)?\.(com|us|cn|de)$/i.test(u.hostname)) return false;
    if (/^\/:p:\/[a-z]\//i.test(u.pathname)) return true;
    let path = u.pathname;
    try { path = decodeURIComponent(path); } catch { /* as it is */ }
    return [path, u.searchParams.get('file') || '', u.searchParams.get('id') || ''].some((s) => /\.(pptx|potx)$/i.test(s));
  }
  /** A PowerPoint file in OneDrive, by its link: downloaded with your OneDrive sign-in in research brain's own
   *  window (the first time it asks you to sign in), then as if you had dropped the file. */
  async function giveLink(url) {
    const live = window.__rbLive;
    if (!live || !live.cloudFetch) {
      toast('A deck in OneDrive can be fetched from its link only in the research brain app. Here, download it from OneDrive and drop the file.', 'info', { ms: 9000 });
      return;
    }
    const mine = ++seq;
    let named = '';
    try { const u = new URL(url); named = (u.searchParams.get('file') || decodeURIComponent(u.pathname).split('/').pop() || ''); } catch { named = ''; }
    deck = { pending: true, name: /\.(pptx|potx)$/i.test(named) ? named.replace(/\.(pptx|potx)$/i, '') : 'the deck from OneDrive' };
    paint();
    try {
      const t = await live.cloudFetch(url, () => { if (mine === seq) toast('Sign in to OneDrive in the window that opened.', 'info', { ms: 9000 }); }, 'deck');
      if (!t || !t.id) throw new Error('That deck could not be downloaded from OneDrive');
      if (mine !== seq) return;
      deck = { id: t.id, name: t.name, info: t.mimic || null, share: !!(t.mimic && t.mimic.share), file };
      if (window.__rbMake && window.__rbMake.set) window.__rbMake.set('slides');
      toast(`“${t.name}” will be mimicked by the next slides you ask for.`, 'ok');
    } catch (e) {
      if (mine !== seq) return;
      deck = null;
      toast(e.message || 'That deck could not be downloaded from OneDrive', 'error', { ms: 9000 });
    }
    paint();
    ta.focus();
  }

  /** A deck already in your templates (by id), as the one to mimic. */
  async function use(id) {
    const mine = ++seq;
    try {
      const info = await api('GET', `/api/slides/templates/${encodeURIComponent(id)}/profile`);
      if (mine !== seq) return;
      deck = { id, name: info.name || id, info, share: !!info.share };
      if (window.__rbMake && window.__rbMake.set) window.__rbMake.set('slides');
    } catch (e) { toast(e.message || 'That deck is not here any more', 'error'); }
    paint();
  }

  function clear() { seq++; deck = null; paint(); }

  window.__rbMimic = {
    isDeck, give, use, clear, isDeckLink, giveLink,
    busy: () => !!(deck && deck.pending),
    get: () => (deck && !deck.pending ? { id: deck.id, name: deck.name, share: !!deck.share } : null),
    /** The id of the deck the question being sent mimics ('' for none); the chip goes, and Make is Slides. */
    take() {
      if (!deck || deck.pending) return '';
      const id = deck.id;
      if (window.__rbMake && window.__rbMake.set && window.__rbMake.get() !== 'slides') window.__rbMake.set('slides');
      deck = null;
      paint();
      return id;
    },
  };
})();
