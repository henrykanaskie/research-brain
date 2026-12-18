/* research_brain: choose what the AI makes for the next question (the composer's "Make" control).
 *
 * Answer (the default) leaves it to the question: a normal reply, or whatever app/intent.py reads from it. Picking
 * Chart, Figure, Diagram, Interactive page, Slides or Python sends `make` with the question, so the server tells the AI that
 * format whichever agent you use (app/intent.py forced(): the strongest hint, a filled template for local models),
 * and if the answer still comes back as prose the matching "Make a chart" / "Show as ..." chip is highlighted
 * (static/harness.js reads the answer's intent).
 *   - the button in the composer's left bar opens a small menu (arrow keys, Enter, Esc); a choice shows as
 *     "Making: Chart" with an x to go back to a normal answer;
 *   - typing /chart, /figure, /diagram, /page, /slides or /python at the start of the question picks it (a slash menu lists
 *     them as you type "/");
 *   - after a question is sent it goes back to Answer, unless "Keep for the next questions" is ticked;
 *   - the command palette has "Make a chart" and the others;
 *   - per model: where the chosen AI's model was checked (Settings, AI agent) and makes a choice in a simpler form,
 *     the choice says so in a few words, with why on hover; a model not checked yet gets one quiet line with a link
 *     to Settings. Nothing is hidden or turned off (app/capability.py make_menu).
 * static/app.js sendChat calls window.__rbMake.take(); Research and Novelty write reports, so a picked format is
 * answered in Quick mode (sendChat says so).
 */
(() => {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const svg = (d) => `<svg width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const KINDS = [
    { id: '', label: 'Answer', about: 'A normal reply, in whatever form fits the question', art: 'an answer',
      icon: svg('<path d="M4 5.5h12M4 9.5h12M4 13.5h7"/>') },
    { id: 'chart', label: 'Chart', about: 'A chart of data, to save as SVG or PNG', art: 'a chart',
      icon: svg('<path d="M3.5 16.5h13"/><path d="M6 13.5v-4M10 13.5v-8M14 13.5v-6"/>') },
    { id: 'figure', label: 'Figure', about: 'A drawing of the thing itself: an apparatus, a mechanism, a geometry', art: 'a figure',
      icon: svg('<circle cx="8" cy="9" r="4.5"/><path d="M11.2 12.2 16.5 16.5"/><path d="M3 16.5h6"/>') },
    { id: 'diagram', label: 'Diagram', about: 'A flowchart, pipeline or mechanism the app lays out', art: 'a diagram',
      icon: svg('<rect x="3" y="3.5" width="5.5" height="4" rx="1"/><rect x="11.5" y="12.5" width="5.5" height="4" rx="1"/><path d="M5.75 7.5v4.5a1 1 0 0 0 1 1h4.75"/>') },
    { id: 'page', label: 'Interactive page', short: 'Page', about: 'An explainer, simulation or small tool with controls', art: 'an interactive page',
      icon: svg('<rect x="3" y="3.5" width="14" height="13" rx="2"/><path d="M6 9.5h8"/><circle cx="9" cy="9.5" r="1.4" fill="currentColor"/><path d="M6 13h5"/>') },
    { id: 'slides', label: 'Slides', about: 'A slide deck in a theme or your PowerPoint template', art: 'slides',
      icon: svg('<rect x="3" y="4" width="14" height="9.5" rx="1.5"/><path d="M10 13.5v3M7.5 16.5h5"/>') },
    { id: 'python', label: 'Python', about: 'Code you can run here, with its plots', art: 'Python code',
      icon: svg('<path d="M7.5 6.5 4 10l3.5 3.5M12.5 6.5 16 10l-3.5 3.5"/>') },
    { id: 'manim', label: 'Video (Manim)', short: 'Video', about: 'A 3Blue1Brown-style animated video rendered locally', art: 'a Manim video',
      icon: svg('<rect x="3" y="4.5" width="14" height="11" rx="2"/><path d="M8.5 7.8 13 10l-4.5 2.2z" fill="currentColor" stroke="none"/>') },
  ];
  const ALIAS = { chart: 'chart', plot: 'chart', graph: 'chart', diagram: 'diagram', flow: 'diagram', flowchart: 'diagram',
    figure: 'figure', drawing: 'figure', illustration: 'figure', svg: 'figure',
    page: 'page', interactive: 'page', explainer: 'page', slides: 'slides', deck: 'slides', slide: 'slides',
    python: 'python', py: 'python', code: 'python', manim: 'manim', video: 'manim', animation: 'manim' };
  const SLASH = ['chart', 'figure', 'diagram', 'page', 'slides', 'python', 'manim'];
  const MAKE_ICON = svg('<path d="M10 3v3M10 14v3M3 10h3M14 10h3M5.2 5.2l2 2M12.8 12.8l2 2M5.2 14.8l2-2M12.8 7.2l2-2"/>');
  const kindOf = (id) => KINDS.find((k) => k.id === id) || KINDS[0];
  const LS = { get(k, d) { try { const v = localStorage.getItem('rb.make.' + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem('rb.make.' + k, JSON.stringify(v)); } catch { /* private window */ } } };

  let cur = '';
  let keep = !!LS.get('keep', false);  // the choice itself is never remembered across loads; only "keep" is
  let btn = null, chip = null, clear = null, menu = null, slash = null, ta = null;

  // What the chosen AI's model does with each choice (app/capability.py make_menu, from the saved record of its check:
  // the same facts its instructions are chosen from). Read from GET /api/agents/capability, which only reads the
  // record: it never starts a check or asks the AI anything. Read again when the menu opens and when the AI or model
  // changes (app.js loadStatus says which in rb:status).
  let cap = null, capAgent = null, capSeq = 0;
  function loadCap() {
    const n = ++capSeq;
    return fetch('/api/agents/capability').then((r) => (r.ok ? r.json() : null)).catch(() => null).then((v) => {
      if (n !== capSeq) return;  // an older answer, for the AI chosen before
      const next = v && v.make ? v.make : null;
      if (JSON.stringify(next) === JSON.stringify(cap)) return;  // nothing new: the open menu is left as it is
      cap = next;
      if (menu && !menu.hidden) fillMenu(true);
    });
  }
  window.addEventListener('rb:status', (e) => {
    const a = (e.detail && e.detail.agent) || '';
    if (a === capAgent) return;
    capAgent = a;
    loadCap();
  });

  function set(id, { focus = false } = {}) {
    cur = kindOf(id).id;
    paint();
    if (focus && ta) ta.focus();
    try { window.dispatchEvent(new CustomEvent('rb:make', { detail: { make: cur } })); } catch { /* old browser */ }
  }
  /** What the next question asks for ('' = a normal answer); goes back to Answer unless kept. */
  function take() {
    const k = cur;
    if (!keep && k) set('');
    return k;
  }

  // ---------------------------------------------------------------- the button and its menu
  function paint() {
    if (!btn) return;
    const k = kindOf(cur);
    btn.classList.toggle('on', !!cur);
    btn.innerHTML = cur ? `${k.icon}<span class="mk-lbl">${k.short || k.label}</span>` : `${MAKE_ICON}<span class="mk-lbl">Make</span>`;
    btn.title = cur ? `Making ${k.art} with the next question (click to choose another)` : 'Choose what the AI makes: an answer, a chart, a figure, a diagram, a page, slides or Python';
    btn.setAttribute('aria-label', cur ? `Making ${k.art}. Choose what to make` : 'Choose what the AI makes');
    if (chip) {  // above the question: what the next answer will be, with an x back to a normal answer
      chip.hidden = !cur;
      chip.querySelector('.mk-chip-lbl').innerHTML = cur ? `${k.icon}<span>Making: <b></b></span>` : '';
      if (cur) chip.querySelector('b').textContent = k.label;
    }
    if (menu && !menu.hidden) fillMenu();
  }
  function fillMenu(again = false) {
    const had = again && menu.contains(document.activeElement) ? document.activeElement.dataset.make : null;
    menu.replaceChildren();
    for (const k of KINDS) {
      const it = document.createElement('button');
      it.type = 'button'; it.className = 'mk-item'; it.setAttribute('role', 'menuitemradio');
      it.setAttribute('aria-checked', String(k.id === cur)); it.dataset.make = k.id;
      it.innerHTML = `${k.icon}<span class="mk-txt"><span class="mk-name"></span><span class="mk-about"></span></span>`;
      it.querySelector('.mk-name').textContent = k.label + (k.id ? `  /${k.id}` : '');
      it.querySelector('.mk-about').textContent = k.about;
      const c = cap && cap.choices && cap.choices[k.id];
      if (c && c.state === 'simpler' && c.note) {  // it works with this model, in a simpler form: say how, and why on hover
        it.dataset.state = 'simpler';
        const note = document.createElement('span');
        note.className = 'mk-note'; note.textContent = c.note;
        it.querySelector('.mk-txt').appendChild(note);
        if (c.tip) it.dataset.tip = c.tip;  // the app's own tooltip (static/tooltip.js), never the plain one
      }
      it.addEventListener('click', () => { set(k.id, { focus: true }); closeMenu(); });
      menu.appendChild(it);
    }
    for (const l of (cap && cap.lines) || []) {
      const line = document.createElement('div');
      line.className = 'mk-line'; line.dataset.line = l.key;
      line.textContent = l.text;
      if (l.key === 'unchecked' && window.__rbSettings) {  // the check runs in Settings, on its button, never from here
        const go = document.createElement('button');
        go.type = 'button'; go.className = 'mk-go'; go.textContent = 'Check it in Settings';
        go.addEventListener('click', () => { closeMenu(); window.__rbSettings.open('agent'); });
        line.append(' ', go);
      }
      menu.appendChild(line);
    }
    const lab = document.createElement('label');
    lab.className = 'mk-keep';
    const cb = document.createElement('input');
    cb.type = 'checkbox'; cb.checked = keep;
    if (window.__rbVideoStudio) {
      const studioBtn = document.createElement('button');
      studioBtn.type = 'button';
      studioBtn.className = 'mk-go mk-studio-item';
      studioBtn.setAttribute('role', 'menuitem');
      studioBtn.innerHTML = `<span class="mk-ic">${svg('<rect x="3" y="4.5" width="14" height="11" rx="2"/><path d="M7.5 8.5l2.5 1.5-2.5 1.5z" fill="currentColor" stroke="none"/><path d="M12.5 8.5v3M14 10h-3"/>')}</span>`
        + '<span class="mk-body"><span class="mk-t">Agent Video Studio...</span><span class="mk-d">Run Claude, Antigravity, or Codex tools in a scratch folder to render an MP4</span></span>';
      studioBtn.addEventListener('click', () => { closeMenu(); window.__rbVideoStudio.open(); });
      menu.appendChild(studioBtn);
    }
    cb.addEventListener('change', () => { keep = cb.checked; LS.set('keep', keep); });
    lab.append(cb, document.createTextNode(' Keep for the next questions'));
    menu.appendChild(lab);
    if (again) {  // the model's answer came while the menu was open: it may have grown, and keeps the focused choice
      place();
      const back = had != null && menu.querySelector(`.mk-item[data-make="${had}"]`);
      if (back) back.focus({ preventScroll: true });
    }
  }
  function place() {
    const r = btn.getBoundingClientRect(), mh = menu.offsetHeight, mw = menu.offsetWidth;
    const left = Math.max(8, Math.min(window.innerWidth - mw - 8, r.left));
    const top = r.top - mh - 6 >= 8 ? r.top - mh - 6 : Math.min(window.innerHeight - mh - 8, r.bottom + 6);
    menu.style.left = `${Math.round(left)}px`; menu.style.top = `${Math.round(top)}px`;
  }
  function openMenu() {
    if (!menu) {
      menu = document.createElement('div');
      menu.className = 'mk-menu menu';
      menu.setAttribute('role', 'menu');
      menu.setAttribute('aria-label', 'What to make');
      menu.hidden = true;
      menu.addEventListener('keydown', (e) => {
        const items = [...menu.querySelectorAll('.mk-item, .mk-go')];
        const i = items.indexOf(document.activeElement);
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          const n = items.length, j = i < 0 ? 0 : (i + (e.key === 'ArrowDown' ? 1 : n - 1)) % n;
          items[j].focus();
        } else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeMenu(true); }
        else if (e.key === 'Tab') closeMenu();
      });
      document.body.appendChild(menu);
      document.addEventListener('pointerdown', (e) => { if (!menu.hidden && !menu.contains(e.target) && e.target !== btn && !btn.contains(e.target)) closeMenu(); }, true);
    }
    fillMenu();
    menu.hidden = false;
    btn.setAttribute('aria-expanded', 'true');
    place();
    loadCap();  // a check finished in Settings since: the menu follows (it shows what it knew meanwhile)
    const on = menu.querySelector('.mk-item[aria-checked="true"]') || menu.querySelector('.mk-item');
    if (on) on.focus({ preventScroll: true });
  }
  function closeMenu(refocus) {
    if (!menu || menu.hidden) return;
    menu.hidden = true;
    btn.setAttribute('aria-expanded', 'false');
    if (refocus) btn.focus();
  }

  // ---------------------------------------------------------------- /chart, /diagram, ... in the question
  function slashMatches(word) {
    const w = word.toLowerCase();
    return SLASH.filter((id) => id.startsWith(w) || Object.entries(ALIAS).some(([a, k]) => k === id && a.startsWith(w) && w));
  }
  function showSlash(list) {
    if (!slash) {
      slash = document.createElement('div');
      slash.className = 'mk-slash menu';
      slash.setAttribute('role', 'listbox');
      slash.setAttribute('aria-label', 'Make');
      document.body.appendChild(slash);
    }
    slash.replaceChildren();
    list.forEach((id, i) => {
      const k = kindOf(id);
      const it = document.createElement('div');
      it.className = 'mk-sl' + (i === 0 ? ' sel' : ''); it.setAttribute('role', 'option'); it.dataset.make = id;
      it.innerHTML = `${k.icon}<span class="mk-name"></span><span class="mk-about"></span>`;
      it.querySelector('.mk-name').textContent = `/${id}`;
      it.querySelector('.mk-about').textContent = k.label;
      it.addEventListener('mousedown', (e) => { e.preventDefault(); applySlash(id); });
      slash.appendChild(it);
    });
    slash.hidden = !list.length;
    if (!list.length) return;
    const box = ta.closest('.composer') || ta, r = box.getBoundingClientRect();
    slash.style.left = `${Math.round(r.left)}px`;
    slash.style.top = `${Math.round(Math.max(8, r.top - slash.offsetHeight - 6))}px`;
  }
  const hideSlash = () => { if (slash) slash.hidden = true; };
  const slashOpen = () => !!slash && !slash.hidden;
  function applySlash(id, rest = '') {
    ta.value = rest;
    ta.dispatchEvent(new Event('input'));
    hideSlash();
    set(id, { focus: true });
  }
  function onInput() {
    const v = ta.value;
    const m = /^\/([a-z]+)\s([\s\S]*)$/i.exec(v);  // "/chart the yields": picked, the rest stays the question
    if (m && ALIAS[m[1].toLowerCase()]) { applySlash(ALIAS[m[1].toLowerCase()], m[2]); return; }
    const w = /^\/([a-z]*)$/i.exec(v);
    if (w) showSlash(slashMatches(w[1])); else hideSlash();
  }
  function onKey(e) {
    if (e.target !== ta) return;
    if (slashOpen()) {
      const items = [...slash.querySelectorAll('.mk-sl')];
      const i = items.findIndex((x) => x.classList.contains('sel'));
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault(); e.stopImmediatePropagation();
        const j = (i + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length;
        items.forEach((x, k) => x.classList.toggle('sel', k === j));
        return;
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault(); e.stopImmediatePropagation();
        applySlash(items[Math.max(0, i)].dataset.make);
        return;
      }
      if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); hideSlash(); return; }
    }
    if (e.key === 'Enter' && !e.shiftKey) {  // "/chart" alone, or "/chart ..." typed fast: picked before it's sent
      const m = /^\/([a-z]+)(?:\s([\s\S]*))?$/i.exec(ta.value.trim());
      if (m && ALIAS[m[1].toLowerCase()]) {
        const rest = (m[2] || '').trim();
        applySlash(ALIAS[m[1].toLowerCase()], rest);
        if (!rest) { e.preventDefault(); e.stopImmediatePropagation(); }  // nothing to send yet
      }
    }
  }

  // ---------------------------------------------------------------- mount
  function mount() {
    const form = $('#chat-form'), left = form && $('.cmp-left', form);
    ta = $('#chat-input');
    if (!left || !ta || $('.mk-wrap', left)) return !!(left && ta);
    const wrap = document.createElement('span');
    wrap.className = 'mk-wrap';
    btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'mk-btn'; btn.id = 'btn-chat-make';
    btn.setAttribute('aria-haspopup', 'menu'); btn.setAttribute('aria-expanded', 'false');
    btn.addEventListener('mousedown', (e) => e.preventDefault());  // keep the question focused
    btn.addEventListener('click', () => (menu && !menu.hidden ? closeMenu() : openMenu()));
    wrap.append(btn);
    chip = document.createElement('div');
    chip.className = 'mk-chip'; chip.hidden = true;
    const lbl = document.createElement('button');
    lbl.type = 'button'; lbl.className = 'mk-chip-lbl'; lbl.title = 'Choose another format';
    lbl.addEventListener('mousedown', (e) => e.preventDefault());
    lbl.addEventListener('click', () => openMenu());
    clear = document.createElement('button');
    clear.type = 'button'; clear.className = 'mk-clear';
    clear.title = 'Back to a normal answer'; clear.setAttribute('aria-label', 'Back to a normal answer');
    clear.innerHTML = '<svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 2l6 6M8 2l-6 6" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>';
    clear.addEventListener('mousedown', (e) => e.preventDefault());
    clear.addEventListener('click', () => set('', { focus: true }));
    chip.append(lbl, clear);
    const box = $('.composer', form) || form;
    box.insertBefore(chip, ta.parentElement === box ? ta : box.firstChild);
    const clip = $('.cmp-clip', left);
    if (clip && clip.parentElement === left) clip.after(wrap); else left.appendChild(wrap);
    ta.addEventListener('input', onInput);
    window.addEventListener('keydown', onKey, true);  // before the question's own Enter (send)
    ta.addEventListener('blur', () => setTimeout(hideSlash, 120));
    paint();
    return true;
  }
  if (!mount()) {  // the composer is dressed by static/chatui.js; try again once the page is ready
    document.addEventListener('DOMContentLoaded', mount);
    window.addEventListener('load', mount);
  }

  const C = window.RB && window.RB.commands;
  if (C && C.layer) {
    C.layer({ id: 'make-menu', order: 92, isOpen: () => !!menu && !menu.hidden, close: () => closeMenu(true) });
    C.layer({ id: 'make-slash', order: 93, isOpen: () => slashOpen(), close: () => hideSlash() });
  }
  if (C && C.register) {
    for (const k of KINDS.filter((x) => x.id)) {
      C.register({ id: `chat.make.${k.id}`, title: `Make ${k.art}`, group: 'General',
        description: `Ask the AI for ${k.art} with the next question (${k.about.toLowerCase()}).`,
        aliases: ['make', k.id, k.label.toLowerCase()],
        run: () => { const rb = window.__rb; if (rb && rb.openChat && $('#chat') && $('#chat').hidden) rb.openChat(); mount(); set(k.id, { focus: true }); } });
    }
  }
  // Asking outright, in words, for a format counts as picking it ("make a chart of the yields", "build me an
  // interactive explainer", "make slides for my talk"); talking about one does not. The patterns are
  // static/asked.json, the list app/intent.py asked() reads, so the chat and the server make the same choice.
  let RULES = null;
  fetch('/static/asked.json').then((r) => r.json()).then((d) => {
    RULES = { order: d.order, max: d.max, start: new RegExp(d.question_start), ok: new RegExp(d.question_ok),
      neg: Object.fromEntries(Object.entries(d.neg).map(([k, v]) => [k, new RegExp(v)])),
      kinds: Object.fromEntries(Object.entries(d.kinds).map(([k, v]) => [k, v.map((p) => new RegExp(p))])) };
  }).catch(() => { /* without the list a question is only what was picked */ });
  /** The format a question asks for outright in words ('' when it asks for none). */
  function asked(question) {
    const raw = String(question || '');
    if (!RULES || !raw.trim() || raw.split(/\s+/).filter(Boolean).join(' ').length > RULES.max) return '';
    let best = null;
    raw.split(/(?<=[.!?;:])\s+|\n+/).forEach((sent, n) => {
      const s = sent.split(/\s+/).filter(Boolean).join(' ').toLowerCase();
      if (!s || (RULES.start.test(s) && !RULES.ok.test(s))) return;
      RULES.order.forEach((kind, o) => {
        if (RULES.neg[kind].test(s)) return;
        for (const pat of RULES.kinds[kind]) {
          const m = pat.exec(s);
          if (m && (!best || n < best[0] || (n === best[0] && (m.index < best[1] || (m.index === best[1] && o < best[2]))))) best = [n, m.index, o, kind];
        }
      });
    });
    return best ? best[3] : '';
  }
  window.__rbMake = { get: () => cur, set: (id) => set(id), take, asked, kinds: KINDS.map((k) => k.id).filter(Boolean),
    name: (id) => { const l = kindOf(id).art; return l.charAt(0).toUpperCase() + l.slice(1); },
    article: (id) => kindOf(id).art };
})();
