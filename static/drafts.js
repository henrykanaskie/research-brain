/* research brain: words that are nowhere else yet, kept in this browser (static/app.js, static/viewer.html).
 *
 * What is being typed is kept at every keystroke, so that closing the app, a crash or an update never loses it: the question
 * in the chat box ('chat') or about a paper beside its PDF ('ask.<paper>'), text of a note ('note.<id>'), a note on a piece of
 * evidence ('ev.<question>:<evidence>') and a note on a highlight in the PDF window ('hl.<paper>:<highlight>', ':new' for one
 * that is not saved yet), until it is saved. Each is kept as <what it is>@<window>, so no window writes over the text of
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
      if (names.some(open)) {  // one that closed just now can count as open for a moment
        await new Promise((r) => setTimeout(r, 400));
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
    open(lib) {
      Drafts.lib = lib;
      opened();
    },

  };
  // held for as long as this window is there, also when it goes without a word
  try { navigator.locks.request('rb.window.' + Drafts.win, () => new Promise(() => {})).catch(() => {}); } catch { /* not at this address */ }
  window.RBDrafts = Drafts;
})();
