/* research brain: a conversation that is open in several windows (static/app.js, the Ask tab of static/viewer.html).
 *
 * The library has the one copy that is kept (app/chats.py); a window has what it shows. Every message has an `id`, given here
 * when it is first kept, and never another one. An answer whose text was edited (its slides, a figure) also has `v`: for each
 * window that edited it, when it last did. So it is known which of two texts was made from the other, and that one counts;
 * only when neither was are both kept, one under the other. What is saved, seen or taken out follows from these two.
 * What the library does not have yet stays in this browser until it does (Drafts), and the other windows are told of every
 * change (chat-changed).
 */
(() => {
  'use strict';
  const Drafts = window.RBDrafts, win = Drafts.win;
  let made = 0;
  const texts = new WeakMap();  // a message -> its text, and what was done to it, as last seen here
  const saved = new WeakMap();  // a message -> the revision of it that the library has
  const known = new WeakMap();  // a conversation -> the ids of its messages that the library can have
  const earlier = new WeakMap();  // a message -> its texts here before another window's: {content, v}, the last first
  const open = new WeakSet();   // conversations that were read from the library
  const begun = new WeakSet();  // ... that New chat began
  const other = new WeakSet();  // ... that are not the current one in the library any more
  const apart = new WeakSet();  // ... that go on in Past chats: another window began a new one
  const deleted = new WeakMap();  // (-> whether the library did it, once that is known) ... that were deleted here: what was still to be saved of them is not
  const told = new WeakSet();   // ... of which it was said that they went on elsewhere
  const later = (n) => Math.max(Date.now(), (n || 0) + 1);
  const done = (m) => JSON.stringify([m.pin || 0, m.regionEdit || 0]);
  const rev = (m) => JSON.stringify([Object.entries(m.v || {}).sort(), m.did || 0]);
  const covers = (a, b) => Object.entries(b.v || {}).every(([w, n]) => ((a.v || {})[w] || 0) >= n);
  // a novelty check (static/novelty.js) is kept once it has started: its run id brings the report back. A question is kept
  // from the moment it is asked, with or without an answer
  const isKept = (m) => !m.pending && !m.error && m.mode !== 'research' && !(m.mode === 'novelty' && !m.novelty);
  const FIELDS = ['id', 'v', 'did', 'role', 'content', 'sel', 'sources', 'views', 'given', 'novelty', 'intent', 'make', 'deep', 'citecheck',
    'regionEdit', 'withheld', 'sent', 'left_out', 'week', 'weeks'];
  const strip = (m) => ({ ...Object.fromEntries(FIELDS.filter((k) => m[k]).map((k) => [k, m[k]])), content: m.content,
    ...(m.pin ? { pin: { b: m.pin.b | 0 } } : {}), ...(m.cut ? { cut: true } : {}), ...(m.stopped ? { stopped: true } : {}),
    ...((m.notes || []).length ? { notes: m.notes } : {}),
    ...((m.images || []).length || m.imagesDropped ? { imagesDropped: (m.images || []).length || m.imagesDropped } : {}) });  // images: only how many
  /** Gives a message its id, and notices that it was changed here since it was last looked at. */
  function stamp(m) {
    const was = texts.get(m);
    if (!m.id) m.id = `${win}.${++made}`;
    else if (was && was[0] !== m.content) m.v = { ...m.v, [win]: later((m.v || {})[win]) };
    if (done(m) !== (was ? was[1] : '[0,0]')) m.did = later(m.did);
    texts.set(m, [m.content, done(m)]);
    return m;
  }
  /** Whether messages with these ids (Sets) are of one conversation, as app/chats.py _has says it: an id made of the words of an
   *  old message ("t:...") is not of one alone, as two can begin with the same question. */
  function sameOne(a, b) {
    const old = (s) => [...s].filter((id) => String(id).startsWith('t:')).length, both = [...a].filter((id) => b.has(id));
    const [t, x, y] = [old(both), old(a), old(b)];
    return both.length > 0 && (t < both.length || t === x || t === y);
  }
  /** It is as the library has it. */
  function asSaved(m) { texts.set(m, [m.content, done(m)]); saved.set(m, rev(m)); return m; }
  const keepable = (thread) => thread.filter(isKept).map((m) => strip(stamp(m)));

  /** `page`: {threads: {key: messages}, key(): the one on the screen, title(key), busy(): an answer is being written in it,
   *  log: where it is shown, show(): draws it, part(): the message, as drawn, with the text box you are in, of(element): the
   *  message that was drawn so, api(method, path, body), save(key): save() with what the page says of it, drafts(): what is
   *  typed is kept again, say(text), went(key): it went on in another window} */
  window.RBChat = (page) => {
    const { threads } = page;
    let chain = Promise.resolve(), loading = Promise.resolve();
    const before = {};           // the conversation that was here last under a key: a letter may still be typed in it
    const waiting = new Map();  // the message you are in a box of -> what another window made of it meanwhile
    const remove = (t) => call('DELETE', path(t.key, `?updated=${t.updated || 0}`));  // (that one as it was then, or none)
    const path = (key, more = '') => `/api/chats/${encodeURIComponent(key)}${more}`;
    const call = page.api;
    const isSaved = (m) => saved.get(stamp(m)) === rev(m);
    /** What this window took out, and the library may still have. */
    const gone = (thread) => { const here = new Set(thread.map((m) => m.id)); return [...(known.get(thread) || [])].filter((id) => !here.has(id)); };
    const unsaved = (thread) => thread.some((m) => isKept(m) && !isSaved(m)) || gone(thread).length > 0;

    // ---------------------------------------------------------------- until it is saved
    /** The answers that are not saved as they are now, each with its question, in this browser: the window can be closed the
     *  moment an answer is there, or a letter is typed in its slides. now: [message, fields], one that is still being shown. */
    const listed = new WeakSet();
    function journal(key, now = []) {
      const old = before[key], list = [], thread = [...(old && unsaved(old) ? old : []), ...(threads[key] || [])];
      let q = null;
      for (const m of thread) {
        if (m.role === 'user') { q = m; continue; }
        const a = m === now[0] ? { ...strip({ ...stamp(m), ...now[1], role: 'assistant' }), ...(saved.has(m) ? { v: { ...m.v, [win]: later((m.v || {})[win]) } } : {}) }
          : isKept(m) && !isSaved(m) ? strip(m) : null;
        if (a && q && (a.content || '').trim()) { list.push({ question: strip(stamp(q)), answer: a, fresh: !saved.has(q), title: page.title(key) }); listed.add(q); }
      }
      Drafts.set('answer.' + key, list.length ? { list } : null);
      if (list.length && !Drafts.get(Drafts.own('answer.' + key))) for (const x of thread) listed.delete(x);  // (no room for it)
      page.drafts();
    }
    /** Questions that are nowhere else yet: they stay with what is being typed. */
    const asked = () => [...new Set(Object.values(threads))].flat().filter((m) => m.role === 'user' && isKept(m) && !saved.has(m) && !listed.has(m)).map(stamp);
    /** What closed windows left of a conversation goes into it, each answer under its question (app/chats.py add_answer). */
    async function left(key) {
      await Drafts.ready;
      if (key.startsWith('paper-')) Drafts.moved(key.slice(6));
      const own = 'answer.' + key;
      for (const [name, d] of await Drafts.left(own)) {
        if (name === Drafts.own(own)) continue;
        try {
          for (const x of d.list) await call('POST', path(key, '/answer'), x);
          Drafts.drop(name);
        } catch (e) { console.warn('could not save an answer of a closed window', e); }  // (the next time)
      }
    }

    // ---------------------------------------------------------------- saving, and what comes back
    const next = (fn) => { const p = chain.then(() => loading).then(fn); chain = p.catch(() => {}); return p; };
    const again = new WeakMap();  // a conversation that could not be saved -> {n: how often it was tried again, t: the next time}
    /** Saves a conversation: one after the other, each as it is by then. One that can't be saved just now is tried again. */
    const save = (key, title = page.title(key), thread = threads[key]) => {
      const p = next(async () => {
        if (await deleted.get(thread)) return null;  // (not deleted after all: it is saved as ever)
        open.add(thread);
        const messages = keepable(thread), revs = thread.filter(isKept).map((m) => [m, rev(m)]);
        const d = await call('PUT', path(key), { messages, title, gone: gone(thread), begun: other.has(thread) || (begun.has(thread) && !known.has(thread)), by: win, library: Drafts.lib });
        if (await deleted.get(thread)) {  // (it was on its way as you did; when it was used elsewhere since, it stays)
          const there = new Set(d.messages.map((m) => m.id));
          if (messages.length && messages.every((m) => there.has(d.names[m.id] || m.id))) await remove(d).catch((e) => console.warn('could not delete it again', e));
          return null;
        }
        for (const [id, now] of Object.entries(d.names)) {  // (an earlier save got there without its reply, and came back as a message of its own)
          const twin = thread.findIndex((m) => m.id === now), m = thread.find((x) => x.id === id);
          if (m && twin >= 0) thread.splice(twin, 1);
          if (m) m.id = now;
        }
        for (const [m, r] of revs) saved.set(m, r);
        known.set(thread, new Set([...(known.get(thread) || []), ...messages.map((m) => m.id)].filter((id) => !(id in d.names)).concat(Object.values(d.names))));
        take(key, thread, d);
        journal(key);
        if (threads[key] === thread && thread.some((m) => isKept(m) && saved.has(m) && !isSaved(m)) && !editing.has(thread)) page.save(key);  // (edited meanwhile)
        return d;
      });
      p.then(() => { clearTimeout((again.get(thread) || {}).t); again.delete(thread); }, (e) => {
        if (e.status && e.status < 500) return;
        const x = again.get(thread) || { n: 0 };
        clearTimeout(x.t);
        x.t = setTimeout(() => { x.n++; if (unsaved(thread)) keep(key, thread); }, Math.min(60000, 3000 * 2 ** x.n));
        again.set(thread, x);
      });
      return p;
    };
    /** Another window has this conversation as `d`: here it is the same now. What is newer here stays, and so does a message
     *  you are in a box of, until you leave it. */
    function take(key, thread, d, join = false) {
      const ids = new Set([...d.messages.map((m) => m.id), ...d.gone, ...d.folded]);
      const had = known.get(thread); let more = false, twice = null, changed = false;
      const shared = join || sameOne(new Set(thread.map((m) => m.id).filter(Boolean)), ids), on = threads[key] === thread && key === page.key();
      if (!shared && thread.length) {  // another one is there by now. This one stays here, and goes on when you do something in it
        if (had && had.size) other.add(thread);
        return;
      }
      if (d.key === key) other.delete(thread);
      if (d.key !== key && !apart.has(thread)) { apart.add(thread); page.say('A new conversation was begun in another window. This one is kept in Past chats.'); }
      const out = new Set(had ? gone(thread) : []), box = on && page.part() ? page.of(page.part()) : null, mine = new Map(thread.map((m) => [m.id, m]));
      const all = d.messages.filter((x) => !out.has(x.id)).map((x) => {
        const m = mine.get(x.id);
        if (!m) {
          more = changed = true;
          const y = thread.find((t) => t.id && (t.id.startsWith(x.id + '.') || x.id.startsWith(t.id + '.')));
          if (y) twice = [y, x.id];
          return asSaved({ ...x, passages: [] });
        }
        if (m.pending) return m;
        stamp(m);
        if (m.content === x.content) m.v = x.v;
        if (!covers(m, x) && covers(x, m)) {
          if (m === box && (document.hasFocus() || !adopt(x))) { waiting.set(m, x); return m; }
          put(m, x); changed = true;
        } else if ((x.did || 0) > (m.did || 0)) { did(m, x); changed = true; }
        if (rev(m) === rev(x)) asSaved(m);
        return m;
      });
      // what the library does not have: taken out elsewhere, in its summary, or not saved yet
      const gives = new Set(all), dead = new Set(d.gone), folded = new Set(d.folded);
      thread.forEach((m, i) => {
        if (gives.has(m)) return;
        if (!m.pending && m !== box && dead.has(m.id)) { changed = true; return; }
        if (isKept(m) && !folded.has(m.id) && !dead.has(m.id)) saved.delete(m);
        let at = i || !join ? all.indexOf(thread[i - 1]) + 1 : all.length;  // (asked before what the library has was here)
        if (at && m.role === 'user') while (at < all.length && all[at].role === 'assistant') at++;  // (after the answers there, which may have just come)
        all.splice(at, 0, m);
      });
      const now = all.findIndex((m) => m.pending);
      if (now > 0) all.push(...all.splice(now - 1, 2));  // being answered: last, under its question
      changed = changed || all.some((m, i) => m !== thread[i]);
      thread.splice(0, thread.length, ...all);
      known.set(thread, new Set([...d.messages.map((m) => m.id), ...[...out].filter((id) => !dead.has(id))]));
      if (waiting.size) window.RB.later(page.log, () => { waiting.clear(); refresh(key); });
      if (!changed || !on) return;
      page.show(d);
      if (twice) page.say('This answer was changed in another window too. Both versions are here now, one under the other.' + (!(twice[0].v || {})[win] ? '' : ` Yours is the ${thread.indexOf(twice[0]) < thread.findIndex((m) => m.id === twice[1]) ? 'first' : 'second'}.`));
      else if (more && shared && !join && !told.has(thread)) { told.add(thread); if (page.went) page.went(key); }
    }
    function did(m, x) { for (const k of ['pin', 'regionEdit', 'did']) if (x[k]) m[k] = x[k]; else delete m[k]; }
    function put(m, x) {
      if (m.content !== x.content) earlier.set(m, [{ content: m.content, v: m.v }, ...(earlier.get(m) || [])].slice(0, 20));
      const keep = (m.did || 0) > (x.did || 0) ? { ...m } : x; Object.assign(m, x); did(m, keep); asSaved(m);
    }
    /** The library's copy is read again: another window changed it, or may have. */
    const refresh = (key) => next(async () => {
      const thread = threads[key];
      if (!thread || !open.has(thread) || (key === page.key() && page.busy())) return;  // (it comes with the answer, as that is saved)
      if (unsaved(thread)) { page.save(key); return; }
      const d = await call('GET', path(key));
      if (threads[key] !== thread) return;
      take(key, thread, d);
      if (unsaved(thread)) page.save(key);  // (the library has an older copy by now: what it lacks is here)
    }).catch((e) => console.warn('could not read the conversation again', e));
    const all = () => { for (const key of Object.keys(threads)) refresh(key); };

    // ---------------------------------------------------------------- the cursor rests in slides that changed elsewhere
    /** The slides in the message you are in are as the other window has them, and the box you are in stays. */
    function adopt(x) {
      const part = page.part(), decks = part ? [...part.querySelectorAll('.sl-box')] : [];
      const texts = [...x.content.matchAll(/```[ \t]*slides[^\n]*\n([\s\S]*?)\n?```/g)].map((t) => t[1]);
      return decks.length > 0 && decks.length === texts.length && decks.every((b, i) => b.fits(texts[i])) && (decks.forEach((b, i) => b.adopt(texts[i])), true);
    }
    /** You come back to this window: what waits is put in before you type on. */
    function back() {
      for (const [m, x] of waiting) if (isSaved(m) && covers(x, m) && adopt(x)) { put(m, x); waiting.delete(m); }
    }
    page.log.addEventListener('pointerdown', back, true);
    window.addEventListener('focus', () => { back(); all(); });
    Drafts.ready.then(() => {
      window.RBEvents.on('chat-changed', (e) => {
        let d; try { d = JSON.parse(e.data); } catch { return; }
        if (d.by !== win && threads[d.key]) refresh(d.key);
      });
      window.RBEvents.on('hello', all);  // (research brain was away: something may have been missed)
    });

    // ---------------------------------------------------------------- an edit of an answer
    const editing = new Map();  // a conversation that is typed in -> the timer
    const keep = (key, thread) => (threads[key] === thread ? page.save(key) : leave(key, thread).catch((e) => console.warn('could not save an edit', e)));
    /** A conversation is saved as it is and goes to Past chats. false: it is not there, as it was deleted in another window. */
    async function leave(key, thread) {
      if (unsaved(thread)) await save(key, page.title(key), thread);
      const d = await next(() => call('POST', path(key, '/put-away'), { ids: thread.map((m) => m.id).filter(Boolean), by: win }));
      return !!d.key || d.past !== false;
    }
    /** Another conversation is here from now on. What was typed in the last one meanwhile is saved with it. */
    function turnTo(key, thread, list) {
      before[key] = thread;
      threads[key] = list;
      if (thread) { apart.add(thread); if (unsaved(thread)) keep(key, thread); }
    }
    /** An answer was edited: it is kept in this browser at once, and saved at once too, or, when letters follow one another,
     *  when the typing pauses. */
    function edited(key, thread = threads[key]) {
      journal(key);
      const typing = editing.get(thread);
      clearTimeout(typing);
      if (!typing) keep(key, thread);
      editing.set(thread, setTimeout(() => { editing.delete(thread); if (typing) keep(key, thread); }, 450));
    }
    // a block the AI fixed after it couldn't be drawn, or you edited (static/blocks.js repaired): the answer has the new
    // version at once, so it is drawn with it whenever that is, and the new block is what's copied and saved
    window.addEventListener('rb:block-repaired', (e) => {
      const { lang, before, after, to, of } = (e && e.detail) || {};
      if (!lang || !before || !after) return;
      const opens = new RegExp('```[ \\t]*' + lang.replace(/[^a-z0-9_+-]/g, '') + '[^\\n]*\\n', 'g');
      // a polished block may come back as another kind (a mermaid flowchart redone as a ```diagram, static/harness.js)
      const head = to && to !== lang ? '```' + to.replace(/[^a-z0-9_+-]/g, '') + '\n' : null;
      const changed = (src) => {
        opens.lastIndex = 0;
        for (let o; (o = opens.exec(src)); opens.lastIndex = o.index + 3) {  // (looked for as text: a large deck is too long for a pattern)
          const from = o.index + o[0].length, end = from + before.length;
          if (!src.startsWith(before, from) || !/^\n?```/.test(src.slice(end, end + 4))) continue;
          return src.slice(0, o.index) + (head || o[0]) + after + src.slice(end);
        }
        return null;
      };
      const change = (m) => {
        if (!m || m.role !== 'assistant' || typeof m.content !== 'string') return false;
        // (made from a text that another window has changed since: it is a second version of the answer, see app/chats.py merge)
        const from = [m, ...(of === undefined ? [] : earlier.get(m) || [])].find((x) => x.content.includes(before) && changed(x.content) !== null);
        if (!from || (from !== m && !isSaved(m))) return false;
        const text = changed(from.content);
        stamp(m);
        if (from === m && text === m.content) return false;
        if (from !== m) m.v = { ...from.v };
        m.content = text;
        return true;
      };
      if (of === undefined) { if ((threads[page.key()] || []).filter(change).length) edited(page.key()); return; }
      // an edit you made changes the answer it was made in only, whichever conversation is open by now
      const m = page.of(of) || of, off = of instanceof Node && !of.isConnected, [key, thread] = [...Object.entries(threads), ...Object.entries(before)].find(([, t]) => t && t.includes(m)) || [];
      e.detail.kept = key !== undefined && change(m);
      if (e.detail.kept) {
        edited(key, thread);
        if (off) page.show();  // it was drawn again since: what is on the screen has it too
      } else if (off) page.say('That edit wasn’t kept: this answer was changed or taken away meanwhile. Make it again where it is now.');
    });

    return {
      /** The conversation is this one from here on: what it does not have was taken out. */
      replace(key, list) {  // (what is on its way to the library by now too)
        const was = threads[key];
        if (was) known.set(list, new Set([...(known.get(was) || []), ...was.map((m) => m.id).filter(Boolean)]));
        threads[key] = list;
      },
      keepable, save, journal, asked, take, unsaved, edited,
      saved: () => chain,
      /** The library's copy, for a conversation that is shown for the first time. Saves wait for what then() does with it. */
      load(key, then) {
        const p = left(key).then(() => call('GET', path(key))).then(then).finally(() => open.add(threads[key]));
        loading = Promise.all([loading, p.catch(() => {})]);
        return p;
      },
      /** New chat: the conversation is saved as it is, goes to Past chats (see leave), and an empty one is there. */
      async begin(key) {
        const thread = threads[key], there = !thread.some(isKept) || await leave(key, thread);
        turnTo(key, thread, []);
        begun.add(threads[key]);
        journal(key);
        return there;
      },
      /** Which of `rows` (GET /api/chats) is the conversation that this window has for `key`: the current one there may be
       *  another by now, begun in another window. */
      shown(key, rows) {
        const here = new Set((threads[key] || []).map((m) => m.id)), has = (t) => (t.ids || []).filter((id) => here.has(id)).length;
        return rows.filter((t) => t.key.split('~')[0] === key && (has(t) && has(t) === t.ids.length || (t.ids || []).some((id) => here.has(id) && !id.startsWith('t:')))).sort((a, b) => has(b) - has(a) || a.key.length - b.key.length)[0];
      },
      /** One of Past chats, or the one that is current in the library, is the conversation here, and this one goes there. */
      async reopen(key, t) {
        const thread = threads[key] || [];
        let at = t.key;
        if (unsaved(thread)) {  // (saving it can make it the current one, and the one picked goes to Past chats then)
          await save(key);
          at = ((await call('GET', '/api/chats')).find((x) => x.key.split('~')[0] === key && x.updated === t.updated) || t).key;
        }
        const d = await next(() => (at === key ? call('GET', path(key)) : call('POST', path(at, '/reopen'))));
        turnTo(key, thread, []);
        open.add(threads[key]);
        take(key, threads[key], d);
        journal(key);
      },
      /** A conversation of Past chats is deleted, with what was typed in it last.
       *  `key`: where this window shows it, if it does. */
      async forget(t, key) {
        const thread = key && threads[key], none = [];  // (none: what is here from now on)
        const gone = remove(t);
        if (thread) { deleted.set(thread, gone.then(() => true, () => false)); begun.add(threads[key] = none); }  // (what you ask next, before the answer too, is none of another one there)
        try { await gone; }
        catch (e) { if (thread) { deleted.delete(thread); if (threads[key] === none && !none.length) threads[key] = thread; } throw e; }
        if (!thread) return;
        if (t.key === key) open.add(none);  // (else the current one in the library is another by now, and stays that)
        journal(key);
      },
      /** A question that nothing follows, or null while that is not known: null, or what is said of it. */
      noAnswer: (key, m) => ({ true: 'It is being answered in another window.', false: 'No answer was saved.' })[Drafts.elsewhere(key, stamp(m).id, async (over) => {
        if (over) { await left(key); await refresh(key); }  // (its window may have been closed)
        page.show();
      })] || null,
      answering: (key, m) => Drafts.answering(key, stamp(m).id),
      isElsewhere: (key, m) => Drafts.isElsewhere(key, stamp(m).id),
    };
  };
})();
