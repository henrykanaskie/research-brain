/* research brain: words that are nowhere else yet, kept in this browser (static/app.js, static/viewer.html).
 *
 * What is being typed is kept at every keystroke, so that closing the app, a crash or an update never loses it: the question
 * in the chat box ('chat') or about a paper beside its PDF ('ask.<paper>'), text of a note ('note.<id>'), a note on a piece of
 * evidence ('ev.<question>:<evidence>'), an answer that is shown and not saved yet ('answer.<conversation>', static/app.js) and a note on a highlight in the PDF window ('hl.<paper>:<highlight>', ':new' for one
 * that is not saved yet), and what is typed in a form (typing), until it is saved. Each is kept as <what it is>@<window>, so no window writes over the text of
 * another, and belongs to the library this window opened: with another one it is not shown, and it is there again when its own
 * is opened. So does everything else here that holds words or names of a library (at).
 */
(() => {
  'use strict';
  const read = (k) => { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch { return null; } };
  const write = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage full or off */ } };
  const remove = (k) => { try { localStorage.removeItem(k); } catch { /* storage off */ } };
  const held = async () => { try { return (await navigator.locks.query()).held.filter((l) => l.mode === 'exclusive').map((l) => l.name); } catch { return []; } };  // (not known at this address)
  const same = (a, b) => a.role === b.role && String(a.content || '').trim() === String(b.content || '').trim();
  let opened = () => {};
  // a question being answered is a lock that its window holds: another one can see it, and learns when it is over
  const lockOf = (thread, question) => `rb.answering.${Drafts.lib}/${thread}/${String(question).trim()}`;
  const mine = new Map(), others = new Map(), looking = new Set();
  const known = new Map();  // a paper's conversation as this window last read or wrote it (others)
  const Drafts = {
    lib: '',
    ready: new Promise((r) => { opened = r; }),  // once the library is known
    win: Date.now().toString(36) + Math.random().toString(36).slice(2, 10),
    /** The key of something of this library that is no text being typed: a paper's conversation, saved views. */
    at: (name) => `rb.in.${encodeURIComponent(Drafts.lib)}/${name}`,
    key: (name) => `rb.draft.in.${encodeURIComponent(Drafts.lib)}/${name}`,
    own: (what) => `${what}@${Drafts.win}`,
    all: () => { try { const at = Drafts.key(''); return Drafts.lib ? Object.keys(localStorage).filter((k) => k.startsWith(at)).map((k) => k.slice(at.length)) : []; } catch { return []; } },
    set(what, v) {
      if (!Drafts.lib) return;
      if (v) write(Drafts.key(Drafts.own(what)), { ...v, at: Date.now() }); else Drafts.drop(Drafts.own(what));
    },
    drop(name) { remove(Drafts.key(name)); },
    get: (name) => (Drafts.lib ? read(Drafts.key(name)) : null),
    /** Marks what this window keeps of it with the id that the request it sends as it closes carries (kept_as). */
    sent(what) {
      const d = Drafts.get(Drafts.own(what)), id = Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
      if (d) Drafts.set(what, { ...d, sent: id });
      return id;
    },
    /** What windows that are closed left of it, oldest first: [[name, kept]]. `what` ends in "." or ":" for all that start
     *  so. Not what an open window is still at, nor what a closing one sent and research brain has saved. */
    async left(what) {
      const of = () => Drafts.all().filter((n) => { const w = n.split('@')[0]; return w === what || (/[.:]$/.test(what) && w.startsWith(what)); });
      const isOpen = async () => { const there = await held(); return (n) => !n.endsWith('@' + Drafts.win) && there.includes('rb.window.' + n.split('@')[1]); };
      let names = of();
      if (!names.length) return [];
      let open = await isOpen();
      for (let i = 0; i < 10 && names.some(open); i++) {  // one that closed just now can count as open for a moment
        await new Promise((r) => setTimeout(r, 200));
        open = await isOpen(); names = of();
      }
      const out = [];
      for (const name of names.filter((n) => !open(n))) {
        const d = Drafts.get(name);
        if (d && d.sent && (await fetch(`/api/kept/${d.sent}`).then((r) => r.json()).catch(() => ({}))).saved) Drafts.drop(name);
        else if (d) out.push([name, d]);
      }
      return out.sort((a, b) => (a[1].at || 0) - (b[1].at || 0));
    },
    /** The boxes of a form ({name: input}, as they are when it opens) are kept under `what` from here on, and what was typed
     *  in them and never saved is there again. about(): what else is kept with it; back(kept): it is there again. Returns
     *  what to call once it was saved or given up. */
    typing(what, boxes, about = () => ({}), back = () => {}) {
      const els = Object.entries(boxes), prop = (el) => (el.type === 'checkbox' ? 'checked' : 'value');
      const now = () => Object.fromEntries(els.map(([k, el]) => [k, el[prop(el)]])), first = now();
      const typed = () => els.some(([k, el]) => el.type !== 'checkbox' && el.tagName !== 'SELECT' && el.value !== first[k]);
      const keep = () => Drafts.set(what, typed() ? { ...about(), boxes: now() } : null);
      const put = (d) => {
        for (const [k, el] of els) if (k in d.boxes) el[prop(el)] = d.boxes[k];
        back(d);
        for (const [, el] of els) el.dispatchEvent(new Event(el.type === 'checkbox' || el.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }));
        keep();
      };
      const own = Drafts.get(Drafts.own(what));
      if (own) put(own);  // the form was drawn again
      else Drafts.ready.then(() => Drafts.left(what)).then((left) => {
        const [name, d] = left.pop() || [];
        if (!d || typed() || !els.some(([, el]) => el.isConnected)) return;  // (you typed on, or the form was drawn again: the next time)
        put(d);
        if (name !== Drafts.own(what)) Drafts.drop(name);
      });
      for (const [, el] of els) { el.addEventListener('input', keep); el.addEventListener('change', keep); }
      return () => Drafts.set(what, null);
    },
    /** With each request that changes something: the library this window opened. Another one may be open by now (server.py
     *  _of_this_library). Not with what is the app's own: opening a library, stopping, updating, the voice, the PDF windows. */
    says: (method, path) => (Drafts.lib && !/^(GET|HEAD)$/i.test(method || 'GET') && /^\/api\/(?!(profiles|quit|update|local|viewers|stream|voice)\b)/.test(path)
      ? { 'X-RB-Library': encodeURIComponent(Drafts.lib) } : {}),
    open(lib) {
      Drafts.lib = lib;
      opened();
    },

    /** This window has a question answered: held until the function it returns is called, or the window is gone. */
    answering(thread, question) {
      const name = lockOf(thread, question);
      let over;
      const until = new Promise((r) => { over = r; });
      mine.set(name, (mine.get(name) || 0) + 1);
      const gone = () => { if (mine.get(name) > 1) mine.set(name, mine.get(name) - 1); else mine.delete(name); };
      let lock = until;
      try { lock = navigator.locks.request(name, () => until); } catch { /* not at this address */ }
      lock = lock.catch(() => {}).then(gone);
      return () => { over(); return lock; };
    },
    isElsewhere: async (thread, question) => { const name = lockOf(thread, question); return !mine.has(name) && (await held()).includes(name); },
    /** Whether a question without an answer is being answered in another window: undefined until that is known. changed(over)
     *  is called when it is another by then; `over`: the other window is done with it. */
    elsewhere(thread, question, changed) {
      const name = lockOf(thread, question);
      if (mine.has(name)) return undefined;
      if (!looking.has(name)) {
        looking.add(name);
        Drafts.isElsewhere(thread, question).then((now) => {
          looking.delete(name);
          if (others.get(name) === now) return;
          others.set(name, now);
          changed(false);
          if (now) navigator.locks.request(name, { mode: 'shared' }, () => {}).then(() => { others.set(name, false); changed(true); }).catch(() => {});
        });
      }
      return others.get(name);
    },

    /** A paper's conversation, which the app and its PDF window each keep a copy of while they are open. thread() reads what
     *  is kept (null: nothing). Before keepThread() writes this window's copy, others() puts into it what another window has
     *  added since this one last read or wrote: two questions asked at once are both kept, each with its answer. An answer
     *  that was changed there takes the place of the one here, unless that was changed too. null: it is `inUse` here, so this copy is not
     *  to be written yet. */
    thread(paper) {
      const t = read(Drafts.at(`paperChat.${paper}`)), msgs = Array.isArray(t) ? t : null;
      if (msgs) known.set(Drafts.at(`paperChat.${paper}`), msgs);
      return msgs;
    },
    others(paper, live, inUse) {
      const key = Drafts.at(`paperChat.${paper}`), was = known.get(key), there = read(key);
      if (!was || !live.length || !Array.isArray(there)) return false;
      const times = (list, m) => list.filter((x) => same(x, m)).length;
      let added = false, wait = false;
      there.forEach((m, i) => {
        const nth = times(there.slice(0, i + 1), m);  // (the same words can be asked twice)
        if (nth <= times(was, m) || nth <= times(live, m)) return;
        const before = there[i - 1];
        let at = live.length;
        if (before) {
          let n = times(there.slice(0, i), before);
          const found = live.findIndex((x) => same(x, before) && !--n);
          if (found >= 0) at = found + 1;
        } else at = 0;
        while (m.role === 'user' && live[at] && live[at].role !== 'user') at++;  // not between a question and its answer
        const old = live[at], older = m.role === 'assistant' && at && old && old.role === 'assistant' && times(was, old) && !times(there, old);
        if (older && old === inUse) { wait = true; return; }
        live.splice(at, older ? 1 : 0, { ...m });
        added = true;
      });
      return wait ? null : added;
    },
    keepThread(paper, msgs) {
      const key = Drafts.at(`paperChat.${paper}`);
      if (!Drafts.lib) return;
      write(key, msgs);
      known.set(key, msgs);
    },

    /** What an earlier version kept of a paper here without saying of which library: its conversation, and a question being
     *  typed beside its PDF. {chat, more: what this library's own conversation does not have, ask}, or null when there is
     *  nothing, or it was settled here. Only you can say whose it is. */
    async before(paper) {
      const chat = read(`rb.paperChat.${paper}`) || [];
      let ask = '';
      try { ask = localStorage.getItem(`rb.draft.ask.${paper}`) || ''; } catch { /* storage off */ }
      if (!Drafts.lib || read(Drafts.at(`settled.${paper}`)) || (!ask.trim() && !(Array.isArray(chat) && chat.length))) return null;
      const r = await fetch(`/api/chats/${encodeURIComponent(`paper-${paper}`)}`).catch(() => null);
      if (!r || !r.ok) return null;  // not known now: asked the next time
      const here = (await r.json()).messages, more = chat.filter((m) => !here.some((x) => same(x, m)));
      if (!more.length && !ask.trim()) { Drafts.settle(paper); return null; }
      return { chat, more, ask: ask.trim() };
    },
    /** It is not of this library: not asked here again, and kept for its own. */
    settle(paper) { write(Drafts.at(`settled.${paper}`), 1); },
    /** It is of this library: `now` with it, and a question being typed goes to the paper's PDF window ('ask.'). */
    take(paper, b, now) {
      if (b.ask) write(Drafts.key(`ask.${paper}@before`), { text: b.ask, at: Date.now() });
      remove(`rb.paperChat.${paper}`); remove(`rb.draft.ask.${paper}`);
      Drafts.settle(paper);
      return b.more.length ? [...b.chat, ...now.filter((m) => !b.chat.some((x) => same(x, m)))] : now;
    },
    /** What is asked about it. */
    whose(b) {
      const short = (t) => { t = String(t).replace(/\s+/g, ' ').trim(); return `“${t.length > 80 ? t.slice(0, 79) + '…' : t}”`; };
      const what = [b.more.length ? `a conversation about this paper (${short(b.more[0].content)})` : '', b.ask ? `a question you had begun to type about it (${short(b.ask)})` : ''].filter(Boolean).join(' and ');
      return `An earlier version kept ${what} in this browser without saying of which library.`;
    },
  };
  // held for as long as this window is there, also when it goes without a word
  try { navigator.locks.request('rb.window.' + Drafts.win, () => new Promise(() => {})).catch(() => {}); } catch { /* not at this address */ }
  window.RBDrafts = Drafts;
  // every request of the page goes through here, whichever script sends it. A save with the library in it says it itself
  const real = window.fetch.bind(window);
  window.fetch = (url, opt) => {
    const says = opt && typeof url === 'string' && !(typeof opt.body === 'string' && opt.body.includes('"library":')) ? Object.entries(Drafts.says(opt.method, url)) : [];
    if (!says.length) return real(url, opt);
    const headers = new Headers(opt.headers || {});
    for (const [k, v] of says) headers.set(k, v);
    return real(url, { ...opt, headers });
  };
})();
