/* research_brain: what the chat asks about, quietly, in the question box (no band under the header or above the box).
 *   scope     the first icon in the box's bar: the library's icon alone for the whole library, and the icon with a
 *             short word otherwise ("General", "Region", "2 regions", "Paper"; the full name is its tooltip and
 *             aria-label, and the menu's "About" line). It opens a menu: the original Library / Regions… / General
 *             buttons (static/app.js keeps their handlers and their .on state), and for a paper or regions the
 *             original #chat-scope controls (Whole library, Also use similar papers)
 *   attached  General's attached papers and notes (#cs-chips) as small chips at the top of the box
 *   web       a globe in the box's bar that turns web search on and off (#cs-web keeps the state): in General
 *             always (dimmed while Settings have web search off), and in a library, region or paper chat when
 *             Settings allow it and the answer mode is Quick (the other modes run their own searches)
 *   attach    the paperclip, in General, opens a two-item menu: Add images, Add papers or notes; the narrow
 *             chat's "+" menu gets the same item
 * Only moves and dresses existing elements, like static/chatui.js. Styles: style.css, "Scope by the question".
 */
(() => {
  'use strict';
  const $ = (sel, root = document) => root.querySelector(sel);
  const chat = $('#chat'), form = $('#chat-form');
  const box = form && $('.composer', form), bar = form && $('.cmp-bar', form), left = bar && $('.cmp-left', bar);
  const modes = chat && $('.chat-modes', chat), scope = $('#chat-scope'), gen = $('#chat-general');
  if (!chat || !form || !box || !bar || !left || !modes) return;
  const svg = (paths, w = 15) => `<svg width="${w}" height="${w}" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
  const ICON = {
    library: svg('<path d="M4 3.5v13M7.5 3.5v13"/><path d="m11 4.2 3.4-.9 2.6 12.4-3.4.8z"/>'),
    topics: svg('<circle cx="7" cy="8" r="3.5"/><circle cx="13" cy="12" r="3.5"/>'),
    paper: svg('<path d="M5.5 2.5h6l3 3v12h-9z"/><path d="M11.5 2.5v3h3M8 10h4.5M8 13h4.5"/>'),
    general: svg('<path d="M10 3.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13z"/><path d="M7.2 8.2c.4-1.4 1.5-2.2 2.9-2.2 1.6 0 2.8 1 2.8 2.4 0 1.9-2.6 2-2.6 3.8"/><path d="M10.3 14.4v.1"/>'),
    globe: svg('<circle cx="10" cy="10" r="6.75"/><path d="M3.3 10h13.4M10 3.3c1.9 1.9 2.8 4.1 2.8 6.7s-.9 4.8-2.8 6.7c-1.9-1.9-2.8-4.1-2.8-6.7s.9-4.8 2.8-6.7z"/>', 17),
    papers: svg('<path d="M5.5 2.5h6l3 3v12h-9z"/><path d="M11.5 2.5v3h3M8 10h4.5M8 13h4.5"/>', 16),
    image: svg('<rect x="3" y="4" width="14" height="12" rx="1.5"/><circle cx="7.5" cy="8.5" r="1.3"/><path d="m4 15 4.2-4 3 2.8 2.1-1.8L17 15"/>', 16),
  };

  // ---- a small menu that opens above its button: arrow keys, Esc, click-away (as static/chatui.js's)
  function popMenu(btn, menu, items) {
    btn.setAttribute('aria-haspopup', 'true');
    btn.setAttribute('aria-expanded', 'false');
    menu.hidden = true;
    const open = () => !menu.hidden;
    const close = (refocus) => {
      if (menu.hidden) return;
      menu.hidden = true; btn.setAttribute('aria-expanded', 'false');
      if (refocus) btn.focus();
    };
    const show = () => {
      for (const m of document.querySelectorAll('.cmp-pop')) if (m !== menu && !m.hidden && m.__close) m.__close();
      menu.hidden = false; btn.setAttribute('aria-expanded', 'true');
      const list = items();
      const on = list.find((b) => b.classList.contains('on') || b.getAttribute('aria-pressed') === 'true') || list[0];
      if (on) on.focus({ preventScroll: true });
    };
    menu.__close = close; menu.__btn = btn;
    btn.addEventListener('mousedown', (e) => e.preventDefault());
    btn.addEventListener('keydown', (e) => { if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { e.preventDefault(); show(); } });
    menu.addEventListener('keydown', (e) => {
      const list = items(), i = list.indexOf(document.activeElement), n = list.length;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (n) list[i < 0 ? 0 : (i + (e.key === 'ArrowDown' ? 1 : n - 1)) % n].focus();
      } else if (e.key === 'Home' || e.key === 'End') { e.preventDefault(); if (n) list[e.key === 'Home' ? 0 : n - 1].focus(); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(true); }
      else if (e.key === 'Tab') close();
    });
    document.addEventListener('pointerdown', (e) => { if (open() && !menu.contains(e.target) && !btn.contains(e.target)) close(); }, true);
    const C = window.RB && window.RB.commands;
    if (C && C.layer) C.layer({ id: `composer-${menu.dataset.menu}`, order: 91, isOpen: open, close: () => close(true) });
    return { open, show, close };
  }

  // ---- the scope, first in the box's bar; the attached items at the top of the box
  const ctx = document.createElement('div');
  ctx.className = 'cmp-context';
  const wrap = document.createElement('span');
  wrap.className = 'cmp-scope-wrap';
  const btn = document.createElement('button');
  btn.type = 'button'; btn.id = 'btn-chat-scope'; btn.className = 'btn btn-icon ch-icon cmp-scope';
  btn.innerHTML = '<span class="cmp-scope-ic"></span><span class="cmp-scope-lbl"></span>';
  const menu = document.createElement('div');
  menu.className = 'cmp-pop cmp-scope-menu'; menu.dataset.menu = 'scope';
  menu.setAttribute('role', 'dialog'); menu.setAttribute('aria-label', 'What to ask about');
  const head = document.createElement('div'); head.className = 'cmp-pop-h'; head.textContent = 'Ask about';
  const ABOUT = { library: 'Your papers and notes', topics: 'The papers in one or more regions', general: 'Anything; your library isn’t sent unless you attach it' };
  for (const b of modes.querySelectorAll('button')) {
    b.classList.add('cmp-scope-item');
    const ic = document.createElement('span'); ic.className = 'cmp-scope-item-ic'; ic.innerHTML = ICON[b.dataset.mode] || '';
    b.insertBefore(ic, b.firstChild);
    const a = document.createElement('span'); a.className = 'cmp-mode-about'; a.setAttribute('aria-hidden', 'true'); a.textContent = ABOUT[b.dataset.mode] || '';
    b.appendChild(a);
  }
  menu.append(head, modes);
  if (scope) menu.appendChild(scope);  // "About <paper or regions>", Whole library, Also use similar papers
  wrap.append(btn, menu);
  const chips = $('#cs-chips');
  left.insertBefore(wrap, left.firstChild);
  if (chips) { chips.classList.add('cmp-attached'); ctx.appendChild(chips); }
  const ta0 = $('#chat-input', box);
  box.insertBefore(ctx, ta0 && ta0.parentElement === box ? ta0 : box.firstChild);
  const items = () => [...menu.querySelectorAll('button:not([hidden]), input:not([hidden])')].filter((b) => b.offsetParent !== null);
  const sm = popMenu(btn, menu, items);
  btn.addEventListener('click', () => (sm.open() ? sm.close() : sm.show()));
  // a choice closes the menu (Regions… then opens its own picker)
  modes.addEventListener('click', (e) => { if (e.target.closest('button')) sm.close(); });
  if (scope) scope.addEventListener('click', (e) => { if (e.target.closest('#cs-clear, #cs-open')) sm.close(); });

  // ---- web search: a globe in the bar, in every scope
  const cb = $('#cs-web');
  const web = document.createElement('button');
  web.type = 'button'; web.id = 'btn-chat-web'; web.className = 'btn btn-icon ch-icon cmp-web';
  web.innerHTML = ICON.globe; web.setAttribute('aria-pressed', 'false'); web.hidden = true;
  web.addEventListener('mousedown', (e) => e.preventDefault());
  web.addEventListener('click', async () => {
    if (!cb) return;
    if (cb.disabled) {
      // web search is off: ask here, once, instead of sending you to Settings (static/aimode.js). A yes switches
      // it on (the page hears rb:privacy-settings and frees the switch) and turns the globe on for this question.
      const ask = window.__rbAiMode && window.__rbAiMode.askWeb;
      if (!ask || !(await ask()) || cb.disabled) return;
    }
    cb.checked = !cb.checked;
    cb.dispatchEvent(new Event('change', { bubbles: true }));
    paint();
  });
  const mk = $('.mk-wrap', left);
  left.insertBefore(web, mk || null);

  // ---- attaching papers or notes (General): the paperclip opens a menu; "+" gets the item too
  const attachBtn = $('#cs-attach');
  const clip = $('#btn-chat-image'), filePick = $('#chat-image-file');
  const plusHost = $('.cmp-plus', left);
  const am = document.createElement('div');
  am.className = 'cmp-pop cmp-attach-menu'; am.dataset.menu = 'attach'; am.setAttribute('role', 'menu');
  const amItem = (label, icon, run) => {
    const it = document.createElement('button');
    it.type = 'button'; it.className = 'cmp-pop-item'; it.setAttribute('role', 'menuitem');
    it.innerHTML = `${icon}<span></span>`; it.lastChild.textContent = label;
    it.addEventListener('mousedown', (e) => e.preventDefault());
    it.addEventListener('click', () => { am.__close(); run(); });
    am.appendChild(it);
    return it;
  };
  const addImages = () => { if (filePick) filePick.click(); };
  const addPapers = () => { if (attachBtn) attachBtn.click(); };
  amItem('Add images', ICON.image, addImages);
  amItem('Add papers or notes', ICON.papers, addPapers);
  let amCtl = null;
  if (clip && plusHost) {
    plusHost.appendChild(am);
    amCtl = popMenu(clip, am, () => [...am.querySelectorAll('.cmp-pop-item')]);
    // in General the paperclip asks which; elsewhere it adds images straight away (static/chatimg.js)
    document.addEventListener('click', (e) => {
      if (!e.target.closest || e.target.closest('#btn-chat-image') !== clip || mode() !== 'general') return;
      e.preventDefault(); e.stopImmediatePropagation();
      if (amCtl.open()) amCtl.close(); else amCtl.show();
    }, true);
    clip.title = 'Add images (or paste or drop them here)';
  }
  const plusMenu = $('.cmp-plus-menu', left);
  let plusPapers = null;
  if (plusMenu) {
    plusPapers = document.createElement('button');
    plusPapers.type = 'button'; plusPapers.className = 'cmp-pop-item'; plusPapers.setAttribute('role', 'menuitem');
    plusPapers.innerHTML = `${ICON.papers}<span>Add papers or notes</span>`;
    plusPapers.addEventListener('mousedown', (e) => e.preventDefault());
    plusPapers.addEventListener('click', () => { if (plusMenu.__close) plusMenu.__close(); addPapers(); });
  }

  // ---- what the chip says, and what shows, follows static/app.js renderChatScope
  function mode() {
    const on = modes.querySelector('button.on');
    if (on) return on.dataset.mode;
    return scope && !scope.hidden ? 'paper' : 'library';
  }
  // a chip's title truncates on its own, so its × always shows (static/app.js renderAttachChips writes plain text)
  function tidyChips() {
    if (!chips) return;
    for (const c of chips.querySelectorAll('.cs-chip')) {
      for (const node of [...c.childNodes]) {
        if (node.nodeType === 3 && node.textContent.trim()) {
          const t = document.createElement('span'); t.className = 'cs-chip-t'; t.textContent = node.textContent;
          node.replaceWith(t);
        }
      }
    }
  }
  function paint() {
    tidyChips();
    const m = mode();
    const t = scope && $('.cs-title', scope);
    const what = (t && t.textContent.trim()) || '';
    const n = what ? what.split(', ').length : 0;
    const label = m === 'general' ? 'General' : m === 'topics' ? `${n > 1 ? 'Regions' : 'Region'}: ${what || 'choose'}`
      : m === 'paper' ? `Paper: ${what}` : 'Library';
    // in the bar: a short word, and none for the whole library (the default)
    const short = m === 'general' ? 'General' : m === 'topics' ? (n > 1 ? `${n} regions` : 'Region') : m === 'paper' ? 'Paper' : '';
    const lbl = $('.cmp-scope-lbl', btn);
    if (lbl.textContent !== short) lbl.textContent = short;
    lbl.hidden = !short;
    const ic = ICON[m] || ICON.library;
    if (btn.dataset.mode !== m) $('.cmp-scope-ic', btn).innerHTML = ic;
    btn.title = `Asking about: ${label}. Change what the chat asks about`;
    btn.setAttribute('aria-label', `Ask about: ${label}`);
    btn.classList.toggle('alt', m !== 'library');
    btn.dataset.mode = m;
    const g = m === 'general';
    // elsewhere: only when Settings allow it, and in Quick answers (Research, Novelty and Deep research don't use it)
    const R = window.__rbResearch;
    const w = g || !!(cb && !cb.disabled && (!R || !R.mode || R.mode === 'quick'));
    if (web.hidden === w) {  // shown or hidden: put it back in place, which makes static/chatui.js fit the bar again
      web.hidden = !w;
      const next = web.nextSibling;
      web.remove(); left.insertBefore(web, next);
    }
    const onW = !!(w && cb && cb.checked && !cb.disabled);
    web.setAttribute('aria-pressed', String(onW));
    web.classList.toggle('on', onW);
    web.classList.toggle('off', !!(cb && cb.disabled));
    web.setAttribute('aria-label', 'Search the web');
    web.title = cb && cb.disabled ? 'Web search is off: turn it on in Settings › Library settings › Permissions'
      : onW ? (g ? 'Searching the web: on (only your question and this conversation go along). Click to turn off'
        : `Searching the web: on, along with ${m === 'paper' ? 'this paper' : m === 'topics' ? 'these regions' : 'your library'} (private items never go). Click to turn off`)
        : g ? 'Search the web for this answer' : `Also search the web for this answer (${m === 'paper' ? 'this paper' : m === 'topics' ? 'these regions' : 'your library'} is still used first)`;
    if (clip) { clip.title = g ? 'Add images, papers or notes' : 'Add images (or paste or drop them here)'; clip.setAttribute('aria-label', g ? 'Attach' : 'Add images'); }
    // in the menu only in General (removed, not hidden: the menu's arrow keys walk every item in it)
    if (plusPapers && plusMenu) { if (g && !plusPapers.isConnected) plusMenu.appendChild(plusPapers); else if (!g && plusPapers.isConnected) plusPapers.remove(); }
    if (!g && amCtl) amCtl.close();
    if (chips) chips.hidden = !g || !chips.children.length;
    ctx.hidden = !chips || chips.hidden;
  }
  let raf = 0;
  const later = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; paint(); }); };
  const mo = new MutationObserver(later);
  mo.observe(modes, { attributes: true, subtree: true, attributeFilter: ['class'] });
  if (scope) mo.observe(scope, { attributes: true, attributeFilter: ['hidden'], childList: true, subtree: true, characterData: true });
  const title = $('.chat-title', chat); if (title) mo.observe(title, { childList: true, characterData: true, subtree: true });
  // the title's full text as its tooltip (a narrow chat clamps a long one after two lines: style.css)
  if (title) {
    const tip = () => { const t = title.textContent.trim(); if (title.title !== t) title.title = t; };
    tip();
    new MutationObserver(tip).observe(title, { childList: true, characterData: true, subtree: true });
  }
  const ta = $('#chat-input'); if (ta) mo.observe(ta, { attributes: true, attributeFilter: ['placeholder'] });
  if (chips) mo.observe(chips, { childList: true });
  if (cb) { cb.addEventListener('change', later); mo.observe(cb, { attributes: true, attributeFilter: ['disabled'] }); }
  // the answer mode (static/research.js): the globe shows in Quick answers
  const seg = $('.rs-seg', chat); if (seg) mo.observe(seg, { attributes: true, subtree: true, attributeFilter: ['aria-pressed'] });
  paint();

  // ---- the region picker and the attach sheet open just above the question box, not under the header
  function place(sheet) {
    if (chat.hidden) return;
    const c = chat.getBoundingClientRect(), r = box.getBoundingClientRect();
    if (!c.width || !r.height) return;
    const w = Math.min(sheet.classList.contains('ca-sheet') ? 420 : 340, c.width - 24);
    sheet.style.top = 'auto';
    sheet.style.right = 'auto';
    sheet.style.left = `${Math.max(8, Math.round(c.left + 12))}px`;
    sheet.style.width = `${Math.round(w)}px`;
    sheet.style.bottom = `${Math.max(8, Math.round(window.innerHeight - r.top + 6))}px`;
    // as tall as the room above the box, under the top bar: the list inside grows into it and scrolls only past it
    const bar = document.getElementById('topbar'), top = bar && !bar.hidden ? bar.getBoundingClientRect().bottom : 0;
    sheet.style.maxHeight = `${Math.max(200, Math.round(r.top - top - 14))}px`;
    sheet.style.overflow = 'auto';
  }
  new MutationObserver((recs) => {
    for (const rec of recs) for (const n of rec.addedNodes) {
      if (n.nodeType === 1 && (n.classList.contains('tp-sheet') || n.classList.contains('ca-sheet'))) place(n);
    }
  }).observe(document.body, { childList: true });

  window.__rbChatScope = { paint, mode, open: () => sm.show(), close: () => sm.close() };
})();
