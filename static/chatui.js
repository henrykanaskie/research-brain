/* research_brain — the chat's layout (the side window's "Ask" panel), arranged after the other chat scripts have
 * added their controls (app.js, research.js, voice.js, latex-editor.js):
 *   header    the title, then one row of matching icon buttons: Past chats, New chat, Memory, Continue on
 *             your phone, Close (each keeps its id, title and what it does)
 *   composer  one rounded box: the question on top; under it what the chat asks about (static/chatscope.js),
 *             attach, Symbols, Research's faster model and Make on the left (a narrow chat folds attach and
 *             Symbols behind "+"), and the answer mode (one button with a menu: Quick, Research, Novelty, with
 *             Research's notice under them), mic, voice mode and a round send button on the right
 * Only moves and dresses existing elements; their handlers stay where they were written. Styles: style.css,
 * "Chat makeover".
 */
(() => {
  'use strict';
  const $ = (sel, root = document) => root.querySelector(sel);
  const chat = $('#chat');
  if (!chat) return;
  const svg = (paths, w = 18) => `<svg width="${w}" height="${w}" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
  const small = (icon) => icon.replace('width="18" height="18"', 'width="16" height="16"');  // the same drawing in a menu row
  const ICON = {
    history: svg('<path d="M3.5 10a6.5 6.5 0 1 0 1.9-4.6"/><path d="M3.2 3.6v2.7h2.7"/><path d="M10 6.5V10l2.4 1.6"/>'),
    newchat: svg('<path d="M10.5 3.5H5a1.5 1.5 0 0 0-1.5 1.5v10A1.5 1.5 0 0 0 5 16.5h10a1.5 1.5 0 0 0 1.5-1.5V9.5"/><path d="M14.6 2.9a1.5 1.5 0 0 1 2.1 2.1L10.5 11.2l-2.8.7.7-2.8z"/>'),
    memory: svg('<path d="M7.2 3.8A2.6 2.6 0 0 0 4.6 6.4a2.6 2.6 0 0 0-1.1 4.2 2.7 2.7 0 0 0 2.4 4.1A2.4 2.4 0 0 0 10 16V5a2.3 2.3 0 0 0-2.8-1.2z"/><path d="M12.8 3.8A2.6 2.6 0 0 1 15.4 6.4a2.6 2.6 0 0 1 1.1 4.2 2.7 2.7 0 0 1-2.4 4.1A2.4 2.4 0 0 1 10 16"/>'),
    phone: svg('<rect x="6" y="2.5" width="8" height="15" rx="1.8"/><path d="M9 14.8h2"/>'),
    send: svg('<path d="M10 15.5V4.5"/><path d="M5.5 9 10 4.5 14.5 9"/>', 18),
    close: svg('<path d="M5.5 5.5l9 9M14.5 5.5l-9 9"/>'),
    sigma: svg('<path d="M14.5 6.2V4.5h-9l5 5.5-5 5.5h9v-1.7"/>'),
    clip: svg('<path d="M15.5 9.6 9.9 15.2a3.6 3.6 0 0 1-5.1-5.1l6.4-6.4a2.4 2.4 0 0 1 3.4 3.4L8.2 13.5a1.2 1.2 0 0 1-1.7-1.7l5.6-5.6"/>'),
  };
  function dress(btn, icon, label) {
    if (!btn) return;
    btn.classList.remove('btn-text', 'btn-sm');
    btn.classList.add('btn-icon', 'ch-icon');
    btn.innerHTML = icon;
    btn.setAttribute('aria-label', label);
    if (!btn.title) btn.title = label;
  }

  // ---- header: title, then the icon buttons in one row
  const head = $('.chat-head', chat);
  if (head) {
    dress($('#btn-chat-history'), ICON.history, 'Past chats');
    dress($('#btn-chat-clear'), ICON.newchat, 'New chat');
    dress($('#btn-memory'), ICON.memory, $('#btn-memory') && $('#btn-memory').dataset.n ? `Memory, ${$('#btn-memory').dataset.n} waiting for your approval` : 'Memory');
    const ho = $('#btn-chat-handoff');
    if (ho) { ho.classList.add('ch-icon'); ho.innerHTML = ICON.phone; }
    const close = $('#btn-chat-close'); if (close) { close.classList.add('ch-icon'); close.innerHTML = ICON.close; }  // drawn like its neighbours
    const tools = document.createElement('div');
    tools.className = 'ch-tools';
    for (const id of ['#btn-chat-history', '#btn-chat-clear', '#btn-memory', '#btn-chat-handoff', '#btn-chat-close']) {
      const b = $(id, head) || $(id); if (b) tools.appendChild(b);
    }
    const sp = $('.spacer', head); if (sp) sp.remove();
    head.appendChild(tools);
  }

  // ---- composer: one rounded box around the question and its controls
  const form = $('#chat-form'), row = $('.chat-row', form || chat), ta = $('#chat-input');
  if (form && row && ta) {
    const box = document.createElement('div');
    box.className = 'composer';
    const bar = document.createElement('div');
    bar.className = 'cmp-bar';
    const left = document.createElement('div'); left.className = 'cmp-left';
    const right = document.createElement('div'); right.className = 'cmp-right';
    const mode = $('.rs-mode', form);
    const seg = mode && $('.rs-seg', mode);
    // attach and Symbols sit together; a narrow chat folds them behind one "+" (fitBar below)
    const plus = document.createElement('span'); plus.className = 'cmp-plus';
    left.appendChild(plus);
    const symbols = $('.le-tools', row); if (symbols) plus.appendChild(symbols);
    // Symbols as an icon (it was squeezed to "S…" once the paperclip joined the bar); its name stays for screen readers
    const symBtn = symbols && $('.le-sym-btn', symbols);
    if (symBtn) { symBtn.classList.add('cmp-sym'); symBtn.innerHTML = ICON.sigma; symBtn.setAttribute('aria-label', 'Symbols'); if (!symBtn.title) symBtn.title = 'Symbols: Greek letters, operators and math'; }
    // Research's faster-model toggle sits with the other icons (shown only in Research: static/research.js)
    const fast = mode && $('#btn-chat-fast', mode);
    if (fast) { fast.classList.add('ch-icon', 'cmp-fast'); left.appendChild(fast); }
    const modeWrap = seg && document.createElement('span');
    if (seg) { modeWrap.className = 'cmp-mode-wrap'; right.appendChild(modeWrap); }
    for (const id of ['#btn-chat-mic', '#btn-chat-voice', '#btn-chat-send']) { const b = $(id, form); if (b) right.appendChild(b); }
    const send = $('#btn-chat-send', right);
    if (send) {
      send.classList.add('cmp-send');
      send.setAttribute('aria-label', 'Ask');
      if (!send.title) send.title = 'Ask (Enter)';
      send.innerHTML = ICON.send;
    }
    bar.append(left, right);
    if (seg) dressMode(seg, modeWrap);
    dressPlus(plus, symBtn);
    fitBar(bar, left, right);
    const preview = $('#chat-preview', form);
    box.append(ta, bar);
    row.replaceWith(box);
    if (preview) form.insertBefore(preview, box);
    // nothing is left above the box: Research's notice goes in the mode menu, under the modes
    const notice = mode && $('.rs-notice', mode);
    const modeMenu = modeWrap && $('.cmp-mode-menu', modeWrap);
    if (notice && modeMenu) { notice.classList.add('cmp-mode-note'); modeMenu.appendChild(notice); }
    if (mode) mode.remove();
    // the box shows focus as a whole
    ta.addEventListener('focus', () => box.classList.add('focus'));
    ta.addEventListener('blur', () => box.classList.remove('focus'));
    box.addEventListener('mousedown', (e) => { if (e.target === box || e.target === bar || e.target === left || e.target === right) { e.preventDefault(); ta.focus(); } });
  }
  chat.classList.add('chat-v2');

  // ---- small menus that open above the bar (the mode and the "+"), with arrow keys, Esc and click-away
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
      for (const m of document.querySelectorAll('.cmp-pop')) if (m !== menu && !m.hidden) m.__close();
      menu.hidden = false; btn.setAttribute('aria-expanded', 'true');
      const list = items();
      const on = list.find((b) => b.getAttribute('aria-pressed') === 'true') || list[0];
      if (on) on.focus({ preventScroll: true });
    };
    menu.__close = close; menu.__btn = btn;
    btn.addEventListener('mousedown', (e) => e.preventDefault());  // keep the question focused
    btn.addEventListener('click', () => (open() ? close() : show()));
    btn.addEventListener('keydown', (e) => { if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { e.preventDefault(); show(); } });
    menu.addEventListener('keydown', (e) => {
      const list = items(), i = list.indexOf(document.activeElement), n = list.length;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        list[i < 0 ? 0 : (i + (e.key === 'ArrowDown' ? 1 : n - 1)) % n].focus();
      } else if (e.key === 'Home' || e.key === 'End') { e.preventDefault(); list[e.key === 'Home' ? 0 : n - 1].focus(); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(true); }
      else if (e.key === 'Tab') close();
    });
    document.addEventListener('pointerdown', (e) => { if (open() && !menu.contains(e.target) && !btn.contains(e.target)) close(); }, true);
    const C = window.RB && window.RB.commands;
    if (C && C.layer) C.layer({ id: `composer-${menu.dataset.menu}`, order: 91, isOpen: open, close: () => close(true) });
    return { close };
  }

  // the answer mode (Quick / Research / Novelty, static/research.js) as one button showing the current mode; its
  // menu is the original row of buttons (same handlers, aria-pressed), each with a line about what it does
  function dressMode(seg, wrap) {
    const btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'cmp-mode'; btn.id = 'btn-chat-mode';
    btn.innerHTML = '<span class="cmp-mode-lbl"></span><svg class="cmp-chev" width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2.5 6.2 5 3.7l2.5 2.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    const menu = document.createElement('div');
    menu.className = 'cmp-pop cmp-mode-menu'; menu.dataset.menu = 'mode';
    const head = document.createElement('div'); head.className = 'cmp-pop-h'; head.textContent = 'Answer mode';
    menu.append(head, seg);
    wrap.append(btn, menu);
    const ABOUT = { Quick: 'One answer from the most relevant passages', Research: 'Searches your library, opens pages, follows citations', Novelty: 'Checks an idea against published work', 'Deep research': 'Every paper index, every abstract screened, a cited report' };
    for (const b of seg.querySelectorAll('button')) {
      const name = b.textContent.trim();
      b.classList.add('cmp-mode-item');
      if (ABOUT[name]) { const a = document.createElement('span'); a.className = 'cmp-mode-about'; a.setAttribute('aria-hidden', 'true'); a.textContent = ABOUT[name]; b.appendChild(a); }
    }
    const items = () => [...seg.querySelectorAll('button')];
    const { close } = popMenu(btn, menu, items);
    seg.addEventListener('click', (e) => { if (e.target.closest('button')) close(true); });
    const paint = () => {
      const on = items().find((b) => b.getAttribute('aria-pressed') === 'true') || items()[0];
      const name = on ? on.firstChild.textContent.trim() : 'Quick';
      btn.querySelector('.cmp-mode-lbl').textContent = name;
      btn.setAttribute('aria-label', `Answer mode: ${name}`);
      btn.title = on && on.title ? `${name}: ${on.title}` : 'Answer mode';
      btn.classList.toggle('alt', name !== 'Quick');
    };
    new MutationObserver(paint).observe(seg, { attributes: true, subtree: true, attributeFilter: ['aria-pressed'] });
    paint();
  }

  // "+": a narrow chat's attach and Symbols, as a two-item menu (the real buttons stay in place, invisible, so
  // the Symbols palette still opens beside them)
  function dressPlus(plus, symBtn) {
    const btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'btn btn-icon cmp-plus-btn'; btn.id = 'btn-chat-plus';
    btn.setAttribute('aria-label', 'Add images or symbols'); btn.title = 'Add images or symbols';
    btn.innerHTML = svg('<path d="M10 4.5v11M4.5 10h11"/>');
    const menu = document.createElement('div');
    menu.className = 'cmp-pop cmp-plus-menu'; menu.dataset.menu = 'plus'; menu.setAttribute('role', 'menu');
    const item = (label, icon, run) => {
      const it = document.createElement('button');
      it.type = 'button'; it.className = 'cmp-pop-item'; it.setAttribute('role', 'menuitem');
      it.innerHTML = `${icon}<span></span>`; it.lastChild.textContent = label;
      it.addEventListener('mousedown', (e) => e.preventDefault());
      it.addEventListener('click', () => { close(); run(); });
      menu.appendChild(it);
    };
    item('Add images', small(ICON.clip),
      () => { const c = document.getElementById('btn-chat-image'); if (c) c.click(); });
    if (symBtn) item('Symbols', small(ICON.sigma), () => symBtn.click());
    plus.append(btn, menu);
    // the narrowest chat (.cmp-min, fitBar): web search, the faster model, Make and the model picker fold in here
    // too, as items that work the real buttons (rebuilt on each opening, so they show what is on and only what applies)
    const FOLD = ['#btn-chat-web', '#btn-chat-fast', '#btn-chat-make', '#btn-chat-model'];
    btn.addEventListener('click', () => {
      if (!menu.hidden) return;  // closing
      for (const it of menu.querySelectorAll('.cmp-min-item')) it.remove();
      const bar = plus.closest('.cmp-bar');
      if (!bar || !bar.classList.contains('cmp-min')) return;
      for (const sel of FOLD) {
        const real = bar.querySelector(sel);
        if (!real || real.hidden) continue;
        const it = document.createElement('button');
        it.type = 'button'; it.className = 'cmp-pop-item cmp-min-item';
        const toggle = real.hasAttribute('aria-pressed');
        it.setAttribute('role', toggle ? 'menuitemcheckbox' : 'menuitem');
        if (toggle) it.setAttribute('aria-checked', real.getAttribute('aria-pressed') === 'true' ? 'true' : 'false');
        const icon = real.querySelector('svg');
        it.innerHTML = icon ? icon.outerHTML : '';
        const t = document.createElement('span');
        const lbl = real.querySelector('.mk-lbl');
        t.textContent = lbl ? (lbl.textContent.trim() === 'Make' ? 'Make…' : `Making: ${lbl.textContent.trim()}`) : (real.getAttribute('aria-label') || real.title);
        it.appendChild(t);
        if (real.title) it.title = real.title;
        it.addEventListener('mousedown', (e) => e.preventDefault());
        it.addEventListener('click', () => { close(); real.click(); });
        menu.appendChild(it);
      }
    });
    const { close } = popMenu(btn, menu, () => [...menu.querySelectorAll('.cmp-pop-item')]);
  }

  // fit the bar to the chat's width without cutting anything short: Make's label and the model's name too when there
  // is room; then without them; then the buttons tighten (the chat's own width, 420 px, keeps attach and Symbols
  // in the bar this way); then attach and Symbols fold behind "+"; then the scope and the faster model are their
  // icons alone (their names stay in the tooltip and aria-label); then web search, the faster model, Make and the
  // model picker fold behind "+" too. Tried in that order after each width change.
  function fitBar(bar, left, right) {
    const LEVELS = ['cmp-roomy', '', 'cmp-tight', 'cmp-fold cmp-tight', 'cmp-fold cmp-tight cmp-bare', 'cmp-fold cmp-tight cmp-bare cmp-min'];
    let level = -1, raf = 0, lastW = -1;
    // each group's natural width: its controls at their content widths plus the gaps. A group's own scrollWidth isn't
    // enough: WebKit on Linux squeezed a control below its label (flex shrink) and reported a fit while they overlapped
    const need = (g) => {
      const cs = getComputedStyle(g), gap = parseFloat(cs.columnGap) || 0;
      let w = 0, n = 0;
      for (const c of g.children) {
        const s = getComputedStyle(c);
        if (s.display === 'none' || s.position === 'absolute' || s.position === 'fixed') continue;
        w += Math.max(c.scrollWidth, c.getBoundingClientRect().width) + (parseFloat(s.marginLeft) || 0) + (parseFloat(s.marginRight) || 0);
        n++;
      }
      return Math.max(g.scrollWidth, w + gap * Math.max(0, n - 1) + (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.paddingRight) || 0));
    };
    const fits = () => {
      const gap = parseFloat(getComputedStyle(bar).columnGap) || 0;
      return need(left) + need(right) + gap <= bar.clientWidth + 0.5;
    };
    const set = (k) => { if (k === level) return; level = k; bar.classList.remove('cmp-roomy', 'cmp-fold', 'cmp-tight', 'cmp-bare', 'cmp-min'); if (LEVELS[k]) bar.classList.add(...LEVELS[k].split(' ')); };
    const fit = () => {
      raf = 0;
      if (!bar.isConnected || !bar.clientWidth) return;
      const before = level;
      let k = 0;
      for (; k < LEVELS.length - 1; k++) { set(k); if (fits()) break; }
      set(k);
      bar.dataset.fit = String(k);
      bar.dataset.fitW = String(bar.clientWidth);  // the width this fit was made for (tests wait on it)
      bar.dataset.fitN = String((+bar.dataset.fitN || 0) + 1);  // and how many fits ran (a repaint's refit)
      // a refit closes only a menu whose control was folded away (a label change refits a frame later, which closed a
      // menu just opened from the keyboard on a slower machine)
      if (k !== before) for (const m of bar.querySelectorAll('.cmp-pop')) if (!m.hidden && m.__close && !((m.__btn || m.parentElement || {}).offsetParent)) m.__close();
    };
    const later = () => { if (!raf) raf = requestAnimationFrame(fit); };
    // the bar's width changed, or a control's text did (Make's label, the mode's name), or one came or went (hidden)
    // fitted in the observer's own callback (after layout, before paint): waiting a frame showed one frame of the old
    // fit at the new width, and on a busy machine longer (labels drawn over icons)
    new ResizeObserver((ents) => { const w = Math.round(ents[ents.length - 1].contentRect.width); if (w !== lastW) { lastW = w; if (raf) { cancelAnimationFrame(raf); raf = 0; } fit(); } }).observe(bar);
    // a control came or went or changed its text: fit now, in the observer's callback (before the frame is drawn);
    // waiting a frame drew one frame of the old fit, web search's globe over the mode button when General was picked
    new MutationObserver((recs) => { if (recs.some((r) => r.type !== 'attributes' || !r.target.closest('.cmp-pop'))) { if (raf) { cancelAnimationFrame(raf); raf = 0; } fit(); } })
      .observe(bar, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['hidden'] });
    later();
    // a web font that arrives after the first fit widens the labels without changing the bar's width or its
    // contents, so nothing above refits: do it when fonts finish loading (a fresh Linux WebKit drew "General",
    // web search and Make over the mode button at 320 px, fitted with the fallback font)
    if (document.fonts) {
      document.fonts.ready.then(later).catch(() => {});
      if (document.fonts.addEventListener) document.fonts.addEventListener('loadingdone', later);
    }
  }
})();
