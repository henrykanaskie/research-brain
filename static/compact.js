/* research_brain: compacting a long conversation, only when it nears what the AI can hold, and only after you review
 * it (app/compaction.py). window.__rbCompact.
 *
 * Long chats stay fast on their own (a live session and the prompt cache: app/chat_session.py). What a conversation
 * does run into is the model's context window:
 *   Notice    past the soft limit (Settings › AI usage › Long conversations, default 75% of the window) a quiet
 *             notice above the question offers to compact; Not now waits until the conversation is 25% bigger.
 *   Required  past the hard limit (90%) the question isn't sent until you choose: review and compact (then it is
 *             sent), start a new chat (this one is kept in Past chats), or send anyway (the oldest messages are
 *             then left out of what the AI sees).
 *   Review    the AI drafts a summary of the older messages (decisions, numbers, equations, citations, open
 *             questions); you edit it and tick messages to keep word for word; the last 3 exchanges always stay.
 *   After     a divider marks where the summary for the AI starts. Every message stays on screen. Undo until the
 *             next message is sent.
 * Needs window.__rb (static/app.js).
 */
(() => {
  'use strict';
  const rb = window.__rb;
  if (!rb) return;
  const { S, api, toast } = rb;
  const $ = (sel, root = document) => root.querySelector(sel);
  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'text') n.textContent = v;
      else if (k === 'class') n.className = v;
      else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids.flat()) if (c != null && c !== false) n.append(c.nodeType ? c : document.createTextNode(String(c)));
    return n;
  };
  const kTok = (n) => (n >= 10000 ? `${Math.round(n / 1000)}k` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n));
  const LS = {
    get(k) { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window */ } },
  };
  const AI = () => (window.RB && window.RB.AIName ? window.RB.AIName() : 'The AI');

  // ---------------------------------------------------------------- where the summary starts (the divider)
  // state for the open conversation: how many leading messages (of what the agent is sent) are summarised
  let st = { key: '', len: -1, upto: 0, pinned: [], canUndo: false, canCompact: false }, locating = null;
  function locate(force) {
    const key = rb.chatKey(), history = rb.chatHistory();
    if (!force && st.key === key && st.len === history.length) return;
    st = { ...st, key, len: history.length };
    if (!history.length) { st.canCompact = false; meter(null); if (st.upto) { st.upto = 0; rb.renderChat(); } return; }
    if (history.length < 8 && st.upto) { st.upto = 0; rb.renderChat(); }  // too short to have been compacted
    const want = key;
    locating = api('POST', `/api/chats/${encodeURIComponent(key)}/compact/locate`, { history })
      .then((d) => {
        if (rb.chatKey() !== want) return;
        const upto = history.length < 8 ? 0 : d.compacted || 0;
        const changed = upto !== st.upto || d.can_undo !== st.canUndo;
        st = { ...st, upto, pinned: d.pinned || [], canUndo: !!d.can_undo, canCompact: !!d.can_compact, keep: d.keep || 3 };
        meter(d.status || null);
        if (changed) { rb.renderChat(); showUndo(); }
      })
      .catch(() => {});
  }

  // ---------------------------------------------------------------- Compact, any time (the chat header)
  // One icon button in the header row: compacting is always within reach, not only near the limit. A thin bar along
  // its bottom edge shows how much of what the AI can hold the conversation uses; its tooltip says the numbers.
  const ICON = '<svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    + '<path d="M4 4.5h12M4 15.5h12"/><path d="M10 6.5v3M8 8l2 2 2-2"/><path d="M10 13.5v-3M8 12l2-2 2 2"/></svg>';
  let btn = null, fill = null, size = null;
  function button() {
    if (btn && btn.isConnected) return btn;
    const tools = $('#chat .ch-tools') || $('#chat .chat-head');
    if (!tools) return null;
    btn = el('button', { type: 'button', id: 'btn-chat-compact', class: 'btn btn-icon ch-icon cmp-btn', 'aria-label': 'Compact this conversation' });
    btn.innerHTML = ICON;
    fill = el('span', { class: 'cmp-fill', 'aria-hidden': 'true' });
    btn.append(el('span', { class: 'cmp-meter', 'aria-hidden': 'true' }, fill));
    btn.addEventListener('click', () => {
      if (!st.canCompact) { toast(why(), 'info'); return; }
      review({});
    });
    const before = $('#btn-memory', tools) || $('#btn-chat-handoff', tools) || $('#btn-chat-close', tools);
    if (before && before.parentElement === tools) tools.insertBefore(btn, before); else tools.append(btn);
    paintButton();
    return btn;
  }
  function why() {
    const keep = st.keep || 3;
    return `Nothing to compact yet: the last ${keep} exchanges always stay in full, so there is something to compact after about ${keep + 1}.`;
  }
  function paintButton() {
    if (!button()) return;
    btn.classList.toggle('off', !st.canCompact);
    btn.setAttribute('aria-disabled', String(!st.canCompact));
    const s = size;
    const pct = s && s.window ? Math.min(100, Math.round((100 * s.tokens) / s.window)) : 0;
    fill.style.width = `${pct}%`;
    btn.classList.toggle('warm', !!(s && s.over_soft));
    const used = s && s.window ? `${pct}% of what ${AI()} can hold (about ${kTok(s.tokens)} of ${kTok(s.window)} tokens).` : '';
    btn.title = st.canCompact
      ? `Compact this conversation${used ? `: it uses ${used}` : '.'} Older messages become a summary you review first; every message stays here.`
      : `${used ? `This conversation uses ${used} ` : ''}${why()}`;
  }
  /** The conversation's size against the AI's context (from locate, or the stream's `conversation` event). */
  function meter(s) { size = s; paintButton(); }
  /** The index in S.chat before which the divider goes (-1: none). */
  function dividerAt() {
    setTimeout(() => locate(false), 0);
    if (!st.upto || st.key !== rb.chatKey()) return -1;
    const { msgs } = rb.chatHistory(true);
    if (st.upto >= msgs.length) return -1;
    return S.chat.indexOf(msgs[st.upto]);
  }
  function divider() {
    return el('div', { class: 'cmp-divider', role: 'separator' },
      el('span', { text: `Earlier messages are summarised for ${AI()}. They stay here for you.` }),
      el('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'See the summary', onclick: showSummary }));
  }
  async function showSummary() {
    try {
      const d = await api('POST', `/api/chats/${encodeURIComponent(rb.chatKey())}/compact/locate`, { history: rb.chatHistory() });
      const card = sheet('The summary the AI is sent', [
        el('p', { class: 'cmp-p', text: 'Instead of the earlier messages, the AI is sent this summary, the messages kept word for word, and everything after the divider.' }),
        el('pre', { class: 'cmp-summary-view', text: d.summary || '(none)' }),
        d.pinned && d.pinned.length ? el('p', { class: 'cmp-p', text: `${d.pinned.length} earlier message${d.pinned.length === 1 ? ' is' : 's are'} also kept word for word.` }) : null,
      ], [el('button', { type: 'button', class: 'btn', text: 'Close', onclick: () => closeSheet() })]);
      card.querySelector('.btn').focus();
    } catch (e) { toast(e.message, 'error'); }
  }

  // ---------------------------------------------------------------- the notice above the question
  const snoozeKey = (key) => `rb.compactSnooze.${key}`;
  let last = null;  // the latest conversation report for the open chat
  function notice() {
    const form = $('#chat-form');
    if (!form) return null;
    let n = $('.cmp-notice', form);
    if (!n) {
      n = el('div', { class: 'cmp-notice', role: 'status', hidden: true });
      const box = $('.composer', form) || $('#chat-input', form);
      form.insertBefore(n, box && box.parentElement === form ? box : form.firstChild);
    }
    return n;
  }
  function showNotice(d) {
    const n = notice();
    if (!n) return;
    const key = rb.chatKey();
    const snooze = LS.get(snoozeKey(key));
    if (!d || !d.over_soft || d.level === 'off' || (snooze && d.tokens < snooze)) { if (!n.dataset.undo) n.hidden = true; return; }
    n.dataset.undo = '';
    n.replaceChildren(
      el('span', { class: 'cmp-notice-t', text: `This conversation is getting long: about ${kTok(d.tokens)} of the ${kTok(d.window)} tokens the AI can hold. Compact it so it can keep going? You review what's kept first.` }),
      el('span', { class: 'cmp-notice-b' },
        el('button', { type: 'button', class: 'btn btn-sm', text: 'Review and compact', onclick: () => review({}) }),
        el('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Not now', onclick: () => { LS.set(snoozeKey(key), Math.round(d.tokens * 1.25)); n.hidden = true; } })));
    n.hidden = false;
  }
  function showUndo() {
    const n = notice();
    if (!n) return;
    if (!st.canUndo) { if (n.dataset.undo) { n.dataset.undo = ''; n.hidden = true; } return; }
    n.dataset.undo = '1';
    n.replaceChildren(
      el('span', { class: 'cmp-notice-t', text: 'Earlier messages are now summarised for the AI. They stay here for you.' }),
      el('span', { class: 'cmp-notice-b' },
        el('button', { type: 'button', class: 'btn btn-text btn-sm', text: 'Undo', onclick: undo })));
    n.hidden = false;
  }
  async function undo() {
    try {
      await api('POST', `/api/chats/${encodeURIComponent(rb.chatKey())}/compact/undo`, {});
      st.canUndo = false;
      locate(true);
      toast('Back as it was: the AI is sent the whole conversation again.', 'ok');
    } catch (e) { toast(e.message, 'error'); }
  }
  window.addEventListener('rb:conversation', (e) => {
    const d = e.detail || {};
    last = d;
    // a message went out: from now on the compaction can't be undone; the divider follows what the server used
    if (st.canUndo && !d.can_undo) { st.canUndo = false; showUndo(); }
    if (typeof d.compacted === 'number' && d.compacted !== st.upto) { st.upto = d.compacted; st.key = rb.chatKey(); }
    if (d.window) meter(d);
    showNotice(d);
  });

  // ---------------------------------------------------------------- the review sheet
  let open = null;
  function closeSheet(result) {
    if (!open) return;
    const o = open; open = null;
    o.wrap.remove();
    document.removeEventListener('keydown', o.onKey, true);
    if (o.done) o.done(result);
  }
  function sheet(title, body, actions, done) {
    closeSheet();
    const card = el('div', { class: 'modal-card cmp-card', role: 'dialog', 'aria-modal': 'true', 'aria-label': title },
      el('h3', { class: 'cmp-h', text: title }), body, el('div', { class: 'cmp-actions' }, actions));
    const wrap = el('div', { class: 'modal cmp-modal' }, card);
    wrap.addEventListener('mousedown', (ev) => { if (ev.target === wrap) closeSheet(); });
    const onKey = (ev) => { if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closeSheet(); } };
    document.addEventListener('keydown', onKey, true);
    document.body.appendChild(wrap);
    open = { wrap, onKey, done };
    return card;
  }

  /** Review and compact. With {question, opts}, the question that was held back is sent afterwards. */
  async function review({ question = '', opts = {}, required = null } = {}) {
    if (rb.chatBusy()) { toast(`Wait for ${AI()} to finish first.`, 'info'); return; }
    const key = rb.chatKey(), { history, msgs: shown } = rb.chatHistory(true);
    const putBack = () => { if (question) { const ta = $('#chat-input'); if (ta && !ta.value.trim()) { ta.value = question; ta.dispatchEvent(new Event('input')); } } };
    const status = el('p', { class: 'cmp-p cmp-status', text: `${AI()} is drafting a summary of the older messages…` });
    const intro = required
      ? el('p', { class: 'cmp-p', text: `This conversation is about ${kTok(required.tokens)} tokens, close to the ${kTok(required.window)} ${AI()} can hold. Your question isn't sent yet. Compact the conversation first (you review it below), start a new chat, or send anyway.` })
      : el('p', { class: 'cmp-p', text: `${AI()} will be sent this summary instead of the older messages, plus any you keep word for word, plus the last 3 exchanges. Every message stays on screen.` });
    const ta = el('textarea', { class: 'cmp-summary', rows: '12', 'aria-label': 'Summary', disabled: true });
    const list = el('div', { class: 'cmp-list' });
    const size = el('p', { class: 'cmp-p cmp-size' });
    const go = el('button', { type: 'button', class: 'btn', text: question ? 'Compact and send' : 'Compact', disabled: true });
    const extra = required ? [
      el('button', { type: 'button', class: 'btn btn-text', text: 'Start a new chat', onclick: () => {
        closeSheet('new');
        const clear = $('#btn-chat-clear');
        if (clear) clear.click();
        setTimeout(() => rb.sendChat(question, opts), 300);
      } }),
      el('button', { type: 'button', class: 'btn btn-text', text: 'Send anyway', title: 'The oldest messages are left out of what the AI sees',
        onclick: () => { closeSheet('anyway'); rb.sendChat(question, { ...opts, longOk: true }); } }),
    ] : [];
    sheet(required ? 'This conversation is nearly as long as the AI can hold' : 'Compact this conversation',
      [intro, status, ta, size, list],
      [go, ...extra, el('button', { type: 'button', class: 'btn btn-text', text: 'Cancel', onclick: () => closeSheet('cancel') })],
      (result) => { if (result === 'cancel' || result === undefined) putBack(); });
    let draft = null;
    try {
      draft = await api('POST', `/api/chats/${encodeURIComponent(key)}/compact/draft`, { history });
    } catch (e) {
      status.textContent = e.message;
      if (e.status === 400) return;  // nothing older to compact yet
      draft = { summary: '', covers: 0 };  // the AI couldn't: you can write it yourself
    }
    if (!open) return;
    ta.disabled = false;
    ta.value = draft.summary || '';
    status.textContent = draft.summary ? 'Edit anything below. What isn’t in the summary (or kept word for word) is no longer sent.' : status.textContent;
    const picks = new Set();
    const msgs = draft.messages || [];
    if (msgs.length) {
      list.append(el('div', { class: 'cmp-list-h', text: `The ${msgs.length} older message${msgs.length === 1 ? '' : 's'} it replaces (tick one to keep it word for word)` }));
      for (const m of msgs) {
        const id = `cmp-pin-${m.i}`;
        const cb = el('input', { type: 'checkbox', id });
        // a message with a part you pinned in the chat is one you come back to: kept word for word unless you untick it
        const mine = !!(shown[m.i] && shown[m.i].pin);
        if (mine) { cb.checked = true; picks.add(m.i); }
        cb.addEventListener('change', () => { if (cb.checked) picks.add(m.i); else picks.delete(m.i); paintSize(); });
        list.append(el('label', { class: 'cmp-msg', for: id }, cb,
          el('span', { class: 'cmp-role', text: (m.role === 'user' ? 'You' : AI()) + (mine ? ' · pinned' : '') }), el('span', { class: 'cmp-prev', text: m.preview })));
      }
    }
    function paintSize() {
      if (!draft.before_tokens) { size.textContent = ''; return; }
      const pinned = msgs.filter((m) => picks.has(m.i)).reduce((a, m) => a + Math.round(m.chars / 4), 0);
      const after = Math.max(0, draft.after_tokens - Math.round((draft.summary || '').length / 4) + Math.round(ta.value.length / 4) + pinned);
      size.textContent = `About ${kTok(draft.before_tokens)} tokens of conversation becomes about ${kTok(after)}.`;
    }
    ta.addEventListener('input', () => { go.disabled = !ta.value.trim() || !draft.covers; paintSize(); });
    paintSize();
    go.disabled = !ta.value.trim() || !draft.covers;
    if (!draft.covers) return;
    ta.focus();
    go.addEventListener('click', async () => {
      go.disabled = true;
      try {
        const r = await api('POST', `/api/chats/${encodeURIComponent(key)}/compact`, { history, summary: ta.value, covers: draft.covers, pinned: [...picks] });
        st = { ...st, key, len: history.length, upto: r.compacted || 0, canUndo: !!r.can_undo };
        closeSheet('done');
        LS.set(snoozeKey(key), null);
        rb.renderChat();
        showUndo();
        locate(true);  // the header's size bar and button follow
        if (question) rb.sendChat(question, opts);
        else toast('Compacted. Every message stays here; the AI is sent the summary from now on.', 'ok');
      } catch (e) { go.disabled = false; status.textContent = e.message; }
    });
  }

  /** The server held a question back: the conversation is nearly as long as the AI can hold. */
  function required(question, opts, data) { review({ question, opts, required: data || {} }); }

  // ---------------------------------------------------------------- Settings › AI usage › Long conversations
  function settingsRow(say) {
    const sel = el('select', { id: 'ls-compact-level', class: 'ls-select', 'aria-label': 'Long conversations' },
      ...[['off', 'Never suggest it'], ['earlier', 'At 60% of what the AI holds'], ['default', 'At 75% (recommended)'], ['later', 'At 85%']]
        .map(([v, t]) => el('option', { value: v, text: t })));
    api('GET', '/api/compact-settings').then((d) => { sel.value = d.level; }).catch(() => {});
    sel.addEventListener('change', async () => {
      try { await api('PUT', '/api/compact-settings', { level: sel.value }); if (say) say('Saved.'); }
      catch (e) { if (say) say(e.message, true); }
    });
    return el('div', { class: 'ls-row cmp-setting' },
      el('label', { class: 'ls-p', for: 'ls-compact-level' }, el('b', { text: 'Long conversations ' }),
        'Long chats stay fast. You can compact one any time with the Compact button in the chat\u2019s header (its thin bar shows how much of what the AI can hold the chat uses). Near the limit, suggest it here (you review it first; at 90% it always asks).'),
      sel);
  }

  // the header button, and Compact in the command palette
  button();
  const CMD = window.RB && window.RB.commands;
  if (CMD) CMD.register({ id: 'chat.compact', title: 'Compact this conversation…', group: 'Research',
    when: () => !!(st.canCompact && $('#chat') && !$('#chat').hidden),
    aliases: ['compact', 'compress', 'summarise conversation', 'summarize chat', 'shorten chat', 'context', 'long chat'],
    description: 'Older messages become a summary you review (keep any word for word); the AI is sent that instead. Every message stays on screen, and you can undo it until the next message.',
    run: () => review({}) });

  window.__rbCompact = { dividerAt, divider, review, required, settingsRow, locate: () => locate(true), button, get size() { return size; }, get state() { return { ...st }; }, get last() { return last; } };
})();
