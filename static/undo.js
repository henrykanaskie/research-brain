/* research_brain: one undo list for the main window.
 *
 * Cmd+Z (Ctrl+Z on Windows and Linux) takes back your last action on the map or in the library and says so in a
 * message with a Redo button; Cmd+Shift+Z (also Ctrl+Y on Windows and Linux) does it again. The list holds your
 * last 50 actions, in memory, for this window: a reload, a restart or another library starts it empty.
 *
 *   RB.undo.push({ label, undo, redo })   label: what you did, as it reads after "Undid: " ("moved “Title”").
 *       undo and redo may be async. One that returns false was called off (a question answered No): the entry
 *       stays where it was. One that throws can't be done any more (the note is gone, or was changed
 *       elsewhere): the entry is dropped, and the message says so. An entry without redo can't be redone.
 *       Returns the entry. A new action empties what could be redone.
 *   RB.undo.undo() / redo()               what the two keys do (commands general.undo, general.redo)
 *   RB.undo.take(entry)                   an action's own Undo button: undoes that entry if it is still on the
 *       list (and it can then be redone), does nothing if Cmd+Z already took it back
 *   RB.undo.clear() / size()
 *
 * Never while typing: with the cursor in a text field, Cmd+Z is the field's own (static/commands.js keeps keys
 * without allowInInput away from fields). The figure editor has its own undo while it is open (it takes the key
 * first). What goes on the list is pushed from static/app.js, where each action is.
 *
 * research brain's Mac window (app/macwindow.py, pywebview): the page gets Cmd+Z first, and a key the page leaves
 * alone goes on to the window's own handler, which undoes typing but, given Cmd+Shift+Z, undoes once more instead of
 * redoing. So in a text field there this file asks WebKit for the undo or the redo of the typing itself and keeps
 * the key (checked in the real window: typing undone and redone in a field, a text box and an editable area).
 */
(() => {
  'use strict';
  const RB = (window.RB = window.RB || {});
  if (RB.undo) return;
  const MAX = 50;
  let done = [], undone = [], busy = false, shown = null;
  const isMac = /Mac|iPhone|iPad|iPod/.test(navigator.platform || navigator.userAgent || '');

  function say(msg, opts) {
    const rb = window.__rb;
    if (!rb || !rb.toast) return;
    // one message at a time: pressing the key five times doesn't stack five of them
    if (shown && shown.isConnected) shown.remove();
    shown = rb.toast(msg, opts && opts.kind ? opts.kind : 'ok', opts || {});
  }

  function push(entry) {
    if (!entry || typeof entry.undo !== 'function') return null;
    done.push(entry);
    while (done.length > MAX) done.shift();
    undone = [];
    return entry;
  }

  /** One step: back (the newest of `done`) or forward again (the newest of `undone`). */
  async function step(back, only) {
    if (busy) return false;
    const from = back ? done : undone, to = back ? undone : done;
    const e = only || from[from.length - 1];
    if (!e) { say(back ? 'Nothing to undo' : 'Nothing to redo', { kind: 'info', ms: 2500 }); return false; }
    const i = from.lastIndexOf(e);
    if (i < 0) return false;
    busy = true;
    try {
      const r = await (back ? e.undo : e.redo)();
      if (r === false) return false;  // called off: it stays where it was
      from.splice(i, 1);
      if (back ? typeof e.redo === 'function' : true) { to.push(e); while (to.length > MAX) to.shift(); }
      if (!only) {
        const again = back ? (typeof e.redo === 'function' ? { label: 'Redo', fn: () => step(false) } : null) : { label: 'Undo', fn: () => step(true) };
        say(`${back ? 'Undid' : 'Redid'}: ${e.label}`, { ms: 7000, action: again });
      }
      return true;
    } catch (err) {
      from.splice(i, 1);
      if (!only || back) say(back ? 'That can’t be undone any more' : 'That can’t be redone any more', { kind: 'info' });
      try { console.warn('undo:', err); } catch { /* no console */ }
      return false;
    } finally { busy = false; }
  }

  RB.undo = {
    push,
    undo: () => step(true),
    redo: () => step(false),
    take: (entry) => (entry && done.includes(entry) ? step(true, entry) : Promise.resolve(false)),
    clear() { done = []; undone = []; },
    size: () => ({ undo: done.length, redo: undone.length }),
    labels: () => ({ undo: done.map((e) => e.label), redo: undone.map((e) => e.label) }),
  };

  if (RB.commands) {
    const what = 'a dot or a region you dragged, Clean up, Let every dot move freely, a paper moved to another region, a link made or removed, a new note, a deleted note, paper or fragment';
    RB.commands.register({ id: 'general.undo', title: 'Undo', group: 'General', keys: 'Mod+Z', noRecent: true,
      aliases: ['undo', 'take back', 'revert', 'go back', 'oops'],
      description: `Takes back your last action: ${what}. Your last 50 actions in this window; in a text field it undoes typing instead.`,
      run: () => { RB.undo.undo(); } });
    RB.commands.register({ id: 'general.redo', title: 'Redo', group: 'General', keys: isMac ? 'Mod+Shift+Z' : ['Mod+Shift+Z', 'Mod+Y'], noRecent: true,
      aliases: ['redo', 'do again'],
      description: 'Does again what Undo just took back. A new action clears it.',
      run: () => { RB.undo.redo(); } });
  }

  // ---- research brain's Mac window: typing is undone and redone here (see the top of the file)
  const macWindow = () => !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.rb);
  const NON_TEXT = new Set(['checkbox', 'radio', 'range', 'button', 'submit', 'reset', 'color', 'file', 'image']);
  const typing = (t) => !!t && ((t.tagName === 'INPUT' && !NON_TEXT.has((t.type || '').toLowerCase())) || t.tagName === 'TEXTAREA' || t.isContentEditable);
  document.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || !e.metaKey || e.ctrlKey || e.altKey || (e.key !== 'z' && e.key !== 'Z')) return;
    if (!macWindow() || !typing(e.target)) return;
    e.preventDefault();
    try { document.execCommand(e.shiftKey ? 'redo' : 'undo'); } catch { /* nothing to undo */ }
  });
})();
