/* research_brain: the backup in the page (app/snapshots.py, app/backup_api.py).
 * 1. The question, once: when the library has something in it and no backup folder was chosen, a dialog asks for
 *    one (recommending another drive), with "Not now" (asked again in a week, not at every start) and "Don't back
 *    up" (a visible state in Settings, never asked again). It waits for the first-run tour and for any open dialog.
 * 2. Settings > Library > Backup: window.__rbBackup.settingsSection(say): the folder, the last backup (when, how
 *    much, how much was new), the next one, "Back up now", "Restore" (into a new folder, every file checked) and
 *    turning backups off.
 * GET/PUT /api/backup, POST /api/backup/run, GET /api/backup/snapshots, POST /api/backup/restore,
 * POST /api/backup/open-restored.
 * Loaded after notesafe.js (whose dialog styles it shares).
 */
(() => {
  'use strict';
  const rb = () => window.__rb || null;

  const style = document.createElement('style');
  style.textContent = `
  .bk-card { width: min(560px, 100%); }
  .bk-path { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 4px 0 2px; }
  .bk-path input { flex: 1; min-width: 200px; height: 32px; padding: 0 9px; box-sizing: border-box; font: 13px var(--sans); color: var(--ink); background: var(--sheet); border: 1px solid var(--rule); border-radius: 0; }
  .bk-path input:focus-visible { outline: 2px solid color-mix(in srgb, var(--ink) 35%, transparent); outline-offset: 1px; }
  .bk-msg { font: 12.5px/1.5 var(--sans); color: var(--ink-2); margin: 10px 0 0; min-height: 1.5em; overflow-wrap: anywhere; }
  .bk-msg.bad { color: var(--red); }
  .bk-facts { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 4px 14px; margin: 8px 0; font: 12.5px/1.5 var(--sans); color: var(--ink-2); }
  .bk-facts dt { color: var(--ink-3); }
  .bk-facts dd { margin: 0; color: var(--ink); overflow-wrap: anywhere; }
  .bk-warn { color: var(--red); }
  .bk-snaps { list-style: none; margin: 0 0 10px; padding: 0; max-height: 34vh; overflow: auto; border: 1px solid var(--rule); }
  .bk-snaps li { border-top: 1px solid var(--rule); }
  .bk-snaps li:first-child { border-top: 0; }
  .bk-snaps .bk-other { padding: 8px 10px 2px; font: 12.5px/1.4 var(--sans); color: var(--ink-2); overflow-wrap: anywhere; }
  .bk-snaps .bk-other + li { border-top: 0; }
  .bk-snaps label { display: flex; gap: 10px; align-items: baseline; padding: 8px 10px; font: 13px/1.4 var(--sans); color: var(--ink); cursor: pointer; }
  .bk-snaps small { color: var(--ink-3); margin-left: auto; font-variant-numeric: tabular-nums; }
  .bk-report { border: 1px solid var(--rule); padding: 10px 12px; margin-top: 12px; font: 12.5px/1.55 var(--sans); color: var(--ink); overflow-wrap: anywhere; }
  .bk-report b { font-weight: 600; }
  .bk-report ul { margin: 6px 0 0; padding-left: 18px; color: var(--red); max-height: 20vh; overflow: auto; }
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
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function size(n) {
    n = Math.max(0, Number(n) || 0);
    for (const [u, s] of [['GB', 2 ** 30], ['MB', 2 ** 20], ['KB', 2 ** 10]]) if (n >= s) return `${n < 10 * s ? (n / s).toFixed(1) : Math.round(n / s)} ${u}`;
    return `${n} bytes`;
  }
  const LOST = { cards: 'idea cards', memory: 'the AI’s memory', text: 'the text of your papers', versions: 'earlier versions of notes', attachments: 'attachments',
    '.rb/manim': 'videos', '.rb': 'the app’s other files (.rb)', '.index': 'research directions and connections an AI found', slides: 'slides', 'state/chats': 'chats', 'state/questions': 'what was found for your questions', 'state/weeks': 'your weeks',
    'state/ai-summaries': 'the AI’s summaries' };
  const count = (n, one, many) => `${Number(n).toLocaleString()} ${n === 1 ? one : many || one + 's'}`;
  function when(iso) {
    const d = new Date(iso);
    if (isNaN(d)) return String(iso || '');
    const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const diff = Math.round((day(d) - day(new Date())) / 86400000);
    const t = d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
    if (diff === 0) return `today at ${t}`;
    if (diff === -1) return `yesterday at ${t}`;
    if (diff === 1) return `tomorrow at ${t}`;
    return `${d.toLocaleDateString(undefined, { dateStyle: 'medium' })} at ${t}`;
  }

  /** A dialog (.ns-back / .ns-card of notesafe.js). build(done) returns the card's children; Esc answers `esc`
   *  unless `locked()` says a job is running. */
  function dialog(label, build, esc = null, locked = null) {
    return new Promise((resolve) => {
      const back = el('div', { class: 'ns-back bk-back' });
      const prev = document.activeElement;
      const done = (v) => { back.remove(); document.removeEventListener('keydown', onKey, true); if (prev && prev.focus) prev.focus(); resolve(v); };
      const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); if (!locked || !locked()) done(esc); } };
      const card = el('div', { class: 'ns-card bk-card', role: 'dialog', 'aria-modal': 'true', 'aria-label': label });
      card.append(...build(done).filter(Boolean));
      back.append(card);
      document.addEventListener('keydown', onKey, true);
      document.body.append(back);
      const first = card.querySelector('[data-first]') || card.querySelector('button');
      if (first) setTimeout(() => first.focus(), 0);
    });
  }

  /** A box for a folder's path, with "Choose folder" (this computer's own chooser; a page can't learn a path). */
  function folderField(id, prompt, placeholder, msg) {
    const input = el('input', { type: 'text', id, spellcheck: false, autocomplete: 'off', placeholder, 'aria-label': prompt });
    const pick = el('button', { type: 'button', class: 'btn', text: 'Choose folder…', onclick: async () => {
      pick.disabled = true;
      try {
        const r = await call('POST', '/api/pick-folder', { prompt });
        if (r && r.path) { input.value = r.path; input.dispatchEvent(new Event('input')); }
      } catch (e) { msg(`${e.message} You can paste the folder’s path into the box.`, true); }
      finally { pick.disabled = false; }
    } });
    return { input, row: el('div', { class: 'bk-path' }, input, pick) };
  }

  // ---------------------------------------------------------------- the question
  let asking = false;
  async function ask() {
    if (asking) return null;
    asking = true;
    try {
      return await dialog('Back up your library', (done) => {
        const HINT = 'You can change the folder, or turn backups off, at any time in Settings, Library, Backup.';
        const msg = el('p', { class: 'bk-msg', role: 'status', text: HINT });
        const say = (t, bad) => { msg.textContent = t || HINT; msg.classList.toggle('bad', !!bad && !!t); };
        const f = folderField('bk-ask-path', 'Choose a folder for backups of your library', 'For example /Volumes/Backup or E:\\Backups', say);
        const use = el('button', { type: 'button', class: 'btn btn-primary', id: 'bk-ask-use', text: 'Back up to this folder', onclick: async () => {
          const path = f.input.value.trim();
          if (!path) { say('Choose a folder first, or paste its path into the box.', true); f.input.focus(); return; }
          use.disabled = true;
          try {
            const st = await call('PUT', '/api/backup', { destination: path });
            call('POST', '/api/backup/run').catch(() => {});
            const r = rb();
            if (r && r.toast) r.toast(st.warning ? `Backing up to ${st.destination} now, then every day. ${st.warning}` : `Backing up to ${st.destination} now, then every day while research brain is open.`, st.warning ? 'info' : 'ok', { ms: 9000 });
            done('set');
          } catch (e) { say(e.message, true); use.disabled = false; }
        } });
        const choose = async (choice) => {
          try { await call('PUT', '/api/backup', { choice }); } catch { /* asked again next time */ }
          done(choice);
        };
        return [
          el('h2', { class: 'ns-title', 'data-first': true, tabindex: -1, text: 'Back up your library' }),  // (it opens by itself: notesafe.js dialog)
          el('p', { class: 'ns-text', text: 'Your papers, notes and PDFs are only on this computer. Choose a folder, and research brain copies the whole library there once a day while it is open, and can restore it from there.' }),
          el('p', { class: 'ns-text', text: 'A folder on another drive is best: an external drive, or a folder that a sync service keeps a copy of. A backup on the same drive as the library is lost with it.' }),
          f.row, msg,
          el('div', { class: 'ns-actions' },
            el('button', { type: 'button', class: 'btn btn-text', id: 'bk-ask-off', title: 'Nothing is copied anywhere. You can turn backups on in Settings, Library, Backup.', text: 'Don’t back up', onclick: () => choose('off') }),
            el('button', { type: 'button', class: 'btn', id: 'bk-ask-later', title: 'Ask again in a week', text: 'Not now', onclick: () => choose('later') }),
            use),
        ];
      }, 'later');
    } finally { asking = false; }
  }
  /** Esc on the question is "not now": it must not come back at the next start. */
  async function askAndRecord() {
    const v = await ask();
    if (v === 'later') call('PUT', '/api/backup', { choice: 'later' }).catch(() => {});
    return v;
  }
  const busyElsewhere = () => !!document.querySelector('.rbk-ov:not([hidden]), .modal:not([hidden]), .ns-back, .ls-back:not([hidden]), .rbk-tour:not([hidden])');
  let tries = 0;
  async function maybeAsk() {
    let st;
    try { st = await call('GET', '/api/backup'); } catch { return; }
    if (!st || !st.ask) return;
    if (navigator.webdriver && !st.ask_in_tests) return;      // a driven browser (tests) is asked only on request
    let tourDone = true;
    try { tourDone = JSON.parse(localStorage.getItem('rb.tour.done') || 'false') === true; } catch { /* storage blocked */ }
    if ((!tourDone && !navigator.webdriver) || busyElsewhere() || document.visibilityState === 'hidden') {
      if (++tries < 40) setTimeout(maybeAsk, 45000);            // the tour or a dialog first: try again a little later
      return;
    }
    askAndRecord();
  }
  setTimeout(maybeAsk, 2500);

  // ---------------------------------------------------------------- Restore
  async function openRestore() {
    let data;
    try { data = await call('GET', '/api/backup/snapshots'); }
    catch (e) { const r = rb(); if (r && r.toast) r.toast(e.message, 'error'); return; }
    let running = false;
    await dialog('Restore from a backup', (done) => {
      const msg = el('p', { class: 'bk-msg', role: 'status' });
      const say = (t, bad) => { msg.textContent = t || ''; msg.classList.toggle('bad', !!bad); };
      const out = el('div', { id: 'bk-restore-report' });
      const close = el('button', { type: 'button', class: 'btn', text: 'Close', onclick: () => { if (!running) done(null); } });
      const others = data.others || [];
      if (!data.snapshots.length && !others.length) {
        return [el('h2', { class: 'ns-title', text: 'Restore from a backup' }),
          el('p', { class: 'ns-text', text: data.reachable ? 'There are no backups in the backup folder yet. Make one with Back up now.' : 'The backup folder can’t be reached right now. Connect the drive it is on, then try again.' }),
          el('div', { class: 'ns-actions' }, close)];
      }
      const whole = [data, ...others].flatMap((o) => o.snapshots).find((s) => !s.damaged);
      const rows = (snaps, store) => snaps.map((s) => el('li', {}, el('label', {},
        el('input', { type: 'radio', name: 'bk-snap', value: s.id, 'data-store': store, checked: s === whole, disabled: !!s.damaged }),
        el('span', { text: s.damaged ? `${s.id} (damaged: its list of files can’t be trusted, so it can’t be restored)` : when(s.at).replace(/^./, (c) => c.toUpperCase()) }),
        el('small', { text: s.damaged ? '' : `${store ? `${count(s.notes, 'paper or note', 'papers and notes')}, ${count(s.pdfs, 'PDF')}` : count(s.files, 'file')}, ${size(s.bytes)}` }))));
      const list = el('ul', { class: 'bk-snaps' }, rows(data.snapshots, ''),
        others.map((o) => [el('li', { class: 'bk-other', text: `Another library, “${o.library}”${o.folder ? `, which was in ${o.folder}` : ''}` }), rows(o.snapshots, o.store)]));
      const f = folderField('bk-restore-into', 'Choose a new, empty folder to restore into', 'A new, empty folder', say);
      const go = el('button', { type: 'button', class: 'btn btn-primary', id: 'bk-restore-go', text: 'Restore into this folder', onclick: async () => {
        const picked = list.querySelector('input:checked');
        const into = f.input.value.trim();
        if (!into) { say('Choose a new, empty folder first, or paste its path into the box.', true); f.input.focus(); return; }
        if (!picked) { say('None of these backups can be restored: their lists of files are damaged.', true); return; }
        go.disabled = true; running = true; out.replaceChildren();
        try {
          await call('POST', '/api/backup/restore', { snapshot: picked.value, store: picked.dataset.store || '', into });
          let job;
          for (;;) {
            job = (await call('GET', '/api/backup')).job || {};
            if (!job.running) break;
            say(job.of ? `Restoring: ${Number(job.files || 0).toLocaleString()} of ${Number(job.of).toLocaleString()} files…` : 'Restoring…');
            await sleep(500);
          }
          if (job.error) throw new Error(job.error);
          say('');
          out.replaceChildren(report(job.report));
          go.hidden = true;                      // done: that folder now has the library in it
          close.classList.add('btn-primary');
          close.focus();
        } catch (e) { say(e.message, true); }
        finally { go.disabled = false; running = false; }
      } });
      return [
        el('h2', { class: 'ns-title', text: 'Restore from a backup' }),
        el('p', { class: 'ns-text', text: 'A backup is restored into a new folder, never over the library you are using, so nothing can be overwritten. Afterwards every restored file is read again and compared with the backup’s checksum.' }),
        list, f.row, msg, out,
        el('div', { class: 'ns-actions' }, close, go),
      ];
    }, null, () => running);
  }
  function report(r) {
    const kids = [];
    if (r.ok) {
      kids.push(el('div', {}, el('b', { text: 'Restored and checked. ' }),
        `All ${count(r.files, 'file')} (${size(r.bytes)}) from the backup of ${when(r.at)} are in ${r.into}, and every one matches the backup’s checksum.`));
    } else {
      kids.push(el('div', {}, el('b', { text: 'Restored, with problems. ' }),
        `${Number(r.verified).toLocaleString()} of ${count(r.files, 'file')} match the backup’s checksum. ${count(r.failed_count, 'file')} could not be restored correctly:`),
        el('ul', {}, r.failed.map((x) => el('li', { text: `${x.file}: ${x.why}` }))));
    }
    if (r.renamed_count) {
      kids.push(el('div', { style: 'margin-top:6px', text: `${count(r.renamed_count, 'file')} had a name this computer doesn’t allow, or takes for the name of another file, and ${r.renamed_count === 1 ? 'has' : 'have'} a new one:` }),
        el('ul', { style: 'color:inherit' }, r.renamed.map((x) => el('li', { text: `${x.file} is now ${x.as}` }))));
    }
    kids.push(el('div', { style: 'margin-top:6px', text: `The restored library is the folder ${r.library}. Your current library was not changed, and the restored one makes no backups until you choose a folder for it. You can go back to your current one under Settings, Library, Profiles.` }));
    const said = el('p', { class: 'bk-msg', role: 'status' });
    const go = el('button', { type: 'button', class: 'btn', id: 'bk-open-restored', text: 'Open the restored library', onclick: async () => {
      go.disabled = true;
      said.classList.remove('bad');
      try {
        const o = await call('POST', '/api/backup/open-restored');
        said.textContent = o.restarting ? `Opening it as the profile “${o.name}”…` : o.restart_required ? `It is the profile “${o.name}” now, and opens the next time research brain starts.` : 'It is open already.';
        if (o.restarting) window.__rbSettings.waitForRestart(said);
      } catch (e) { said.textContent = e.message; said.classList.add('bad'); go.disabled = false; }
    } });
    kids.push(el('div', { style: 'margin-top:8px' }, go), said);
    return el('div', { class: `bk-report ${r.ok ? 'ok' : 'bad'}`, 'data-ok': String(!!r.ok) }, kids);
  }

  // ---------------------------------------------------------------- Settings
  function settingsSection(say) {
    const body = el('div', { id: 'bk-body' });
    const sec = el('section', { class: 'ls-sec', id: 'ls-backup' }, el('div', { class: 'ls-h', text: 'Backup' }), body);
    let timer = null;
    const poll = () => { clearTimeout(timer); timer = setTimeout(async () => { if (!sec.isConnected) return; try { paint(await call('GET', '/api/backup'), true); } catch { /* next time */ } }, 1000); };

    function chooser(label, st) {
      const local = el('p', { class: 'bk-msg', role: 'status' });
      const tell = (t, bad) => { local.textContent = t || ''; local.classList.toggle('bad', !!bad); };
      const f = folderField('bk-path', 'Choose a folder for backups of your library', 'For example /Volumes/Backup or E:\\Backups', tell);
      if (st.destination) f.input.value = st.destination;
      const use = el('button', { type: 'button', class: 'btn btn-primary', id: 'bk-use', text: label, onclick: async () => {
        const path = f.input.value.trim();
        if (!path) { tell('Choose a folder first, or paste its path into the box.', true); return; }
        use.disabled = true;
        try {
          const now = await call('PUT', '/api/backup', { destination: path });
          paint(now);
          say(now.warning ? `Backups go to ${now.destination}. ${now.warning}` : `Backups go to ${now.destination}, once a day while research brain is open.`);
        } catch (e) { tell(e.message, true); use.disabled = false; }
      } });
      f.row.append(use);
      return [f.row, local];
    }

    let shown = '', more = null;  // the state that is drawn; the open "Change folder…"
    /** going: drawn because a backup goes on or is over, not for something you did: a folder being chosen meanwhile stays. */
    function paint(st, going) {
      clearTimeout(timer);
      shown = JSON.stringify(st);
      const kids = [];
      const p = (text, cls) => el('p', { class: 'ls-p' + (cls ? ' ' + cls : ''), text });
      if (st.choice !== 'set') {
        kids.push(el('p', { class: 'ls-p', id: 'bk-state' }, el('b', { text: st.choice === 'off' ? 'Backups are off. ' : 'No backup folder yet. ' }),
          st.choice === 'off' ? 'Nothing is copied anywhere: your library exists only in its folders on this computer. Choose a folder to turn backups on.'
            : 'Choose a folder and research brain copies your whole library there once a day: papers, notes, PDFs, your settings for this library and the earlier versions of your notes. A folder on another drive is best. To get a library back from a backup made on another computer, choose the folder that backup is in: Restore then lists it.'));
        kids.push(...chooser('Back up to this folder', st));
        if (st.choice !== 'off') kids.push(el('div', { class: 'ls-row' }, el('button', { type: 'button', class: 'btn btn-text', id: 'bk-off', text: 'Don’t back up', onclick: async () => { try { paint(await call('PUT', '/api/backup', { choice: 'off' })); say('Backups are off.'); } catch (e) { say(e.message, true); } } })));
        body.replaceChildren(...kids);
        return;
      }
      const last = st.last, run = st.running;
      kids.push(el('p', { class: 'ls-p', id: 'bk-state' }, el('b', { text: 'Backups are on. ' }),
        'Once a day while research brain is open, and soon after it starts when a day was missed, your whole library is copied to the folder below: papers, notes, PDFs, your settings for this library and the earlier versions of your notes. Only what changed is copied again. PDFs in your own folders of papers stay where they are and are not copied, and neither are your slide templates, which belong to this computer, and websites you exported.'));
      const facts = el('dl', { class: 'bk-facts' });
      const fact = (k, v, id) => facts.append(el('dt', { text: k }), el('dd', { id }, v));
      fact('Folder', st.destination, 'bk-dest');
      fact('Last backup', last ? `${when(last.at).replace(/^./, (c) => c.toUpperCase())}: ${count(last.files, 'file')}, ${size(last.bytes)} (${size(last.copied_bytes)} new or changed). Every copied file was read back and checked${last.checked_files ? `, and ${count(last.checked_files, 'file')} from earlier backups (${size(last.checked_bytes)}) read again` : ''}.${last.verified === false && !(last.damaged || []).length ? ' Not all that this backup lists was read this time: the rest has its turn in the next ones.' : ''}` : 'None yet.', 'bk-last');
      if (last) fact('Kept', `${count(last.snapshots, 'backup')}, ${size(last.store_bytes)} in the folder: one a day for a week, one a week for a month, one a month after that.`, 'bk-kept');
      fact('Next backup', run ? `Running now: ${Number(run.files || 0).toLocaleString()} files read, ${size(run.copied_bytes)} copied…`
        : st.reachable === false ? 'When the folder can be reached again.' : st.due ? 'Within the next minute or so.' : `${when(st.next).replace(/^./, (c) => c.toUpperCase())}, if research brain is open then; otherwise soon after it next starts.`, 'bk-next');
      kids.push(facts);
      if (st.reachable === false) kids.push(el('p', { class: `ls-p${st.overdue ? ' bk-warn' : ''}`, id: 'bk-skip', text: `The folder can’t be reached right now (is the drive connected?). ${st.overdue ? `${st.last ? `The newest backup is from ${when(st.last.at)}` : 'There is no backup yet'}: connect the drive, or choose another folder. A backup is made as soon as this one is back.` : 'The backup is made when it is back.'}${st.skipped ? ` Last tried ${when(st.skipped.at)}.` : ''}` }));
      if (st.error && st.reachable !== false) kids.push(el('p', { class: 'ls-p bk-warn', id: 'bk-error', text: `The last backup (${when(st.error.at)}) was not made. ${st.error.why}` }));
      if (st.same_volume) kids.push(p('This folder is on the same drive as your library. If that drive fails, both are lost. A folder on another drive is safer.', 'bk-warn'));
      const out = (last && last.left_out) || {};
      if (out.links || out.temporary || out.online_only || out.unreadable) {
        kids.push(p([out.links ? `${count(out.links, 'link')} in your folders ${out.links === 1 ? 'was' : 'were'} not followed${(last.links || []).length ? ` (${last.links.slice(0, 5).join(', ')}${out.links > 5 ? ` and ${out.links - 5} more` : ''})` : ''}: what a link points at is somewhere else and is not in the backup.` : '',
          (last.links || []).includes('.trash') ? 'The trash of your library (.trash) is such a link, so what you deleted is not in the backup. To have it there, keep the folder itself in the library, not a link to it.' : '',
          out.temporary ? `${count(out.temporary, 'file')} with a name ending in .tmp, .lock or .partial ${out.temporary === 1 ? 'was' : 'were'} not copied.` : '',last.left_out.online_only ? `${count(last.left_out.online_only, 'file')} only in the cloud (not downloaded) ${last.left_out.online_only === 1 ? 'was' : 'were'} not copied.` : '',
          last.left_out.unreadable ? `${count(last.left_out.unreadable, 'file or folder', 'files or folders')} could not be read and ${last.left_out.unreadable === 1 ? 'was' : 'were'} not copied.` : '',
          out.kept ? `Of what was not copied, the backup still has ${count(out.kept, 'file')} as last copied.` : ''].filter(Boolean).join(' '), last.left_out.unreadable ? 'bk-warn' : ''));
      }
      if (last && (last.away || []).length) kids.push(el('p', { class: 'ls-p bk-warn', id: 'bk-away', text: `${last.away.length === 1 ? 'This folder was' : 'These folders were'} not there at the last backup: ${last.away.join(', ')}. What earlier backups here have of ${last.away.length === 1 ? 'it' : 'them'} stays in the backup as it was last copied. Put ${last.away.length === 1 ? 'it' : 'them'} back; or, to go on without what was in ${last.away.length === 1 ? 'it' : 'them'}, make a new folder of that name there.` }));
      const lost = Object.entries((last && last.lost) || {}).map(([k, n]) => `${LOST[k] || k} (${count(n, 'file')})`);
      if (lost.length) {
        kids.push(el('p', { class: 'ls-p bk-warn', id: 'bk-lost', text: `Gone from your library with the folder they were in: ${lost.join(', ')}. The backup keeps them as last copied. Restore gets them back, into a new folder.` }),
          el('button', { type: 'button', class: 'btn', id: 'bk-let-go', text: 'Go on without them', disabled: !!run || st.reachable === false, onclick: async (e) => {
            e.target.disabled = true;
            try { await call('POST', '/api/backup/let-go'); await sleep(150); paint(await call('GET', '/api/backup'), true); watch(st.last ? st.last.id : null); }
            catch (err) { e.target.disabled = false; const r = rb(); if (r && r.toast) r.toast(err.message, 'error'); }
          } }));
      }
      if (last && (last.torn || []).length) kids.push(el('p', { class: 'ls-p bk-warn', id: 'bk-torn', text: `Empty or cut short in your library: ${last.torn.slice(0, 5).join(', ')}${last.torn.length > 5 ? ` and ${last.torn.length - 5} more` : ''}. The backup keeps ${last.torn.length === 1 ? 'it' : 'each'} as last copied before that: Restore gets ${last.torn.length === 1 ? 'it' : 'them'} back, into a new folder.` }));
      const some = (files) => files.slice(0, 5).map((f) => f.replace(/^[^/]*\//, '')).join(', ') + (files.length > 5 ? ` and ${files.length - 5} more` : '');
      if (last && (last.mended || []).length) kids.push(p(`Some of what the backup held had gone bad or was missing, and was copied again from your library: ${some(last.mended)}. The drive may be failing.`, 'bk-warn'));
      if (last && (last.damaged || []).length) kids.push(p(`The backup has no good copy left of: ${some(last.damaged)}. The drive may be failing: choose a folder on another one.`, 'bk-warn'));
      if (last && (last.damaged_lists || []).length) kids.push(p(`The list of files of ${count(last.damaged_lists.length, 'earlier backup')} is damaged (${last.damaged_lists.join(', ')}). Nothing stored is deleted while it is there. If you don’t need it, delete its folder in ${st.store}, snapshots.`, 'bk-warn'));
      if (last && (last.damaged_version || []).length) kids.push(p(`Of some files one version in the backup is lost, and another one is good: ${some(last.damaged_version)}. The drive may be failing.`, 'bk-warn'));
      const now = el('button', { type: 'button', class: 'btn btn-primary', id: 'bk-now', text: run ? 'Backing up…' : 'Back up now', disabled: !!run || st.reachable === false, onclick: async () => {
        now.disabled = true; now.textContent = 'Backing up…';
        try { await call('POST', '/api/backup/run'); await sleep(150); paint(await call('GET', '/api/backup'), true); watch(st.last ? st.last.id : null); }
        catch (e) { say(e.message, true); now.disabled = false; now.textContent = 'Back up now'; }
      } });
      const restore = el('button', { type: 'button', class: 'btn', id: 'bk-restore', text: 'Restore…', onclick: openRestore });
      const change = el('button', { type: 'button', class: 'btn', id: 'bk-change', text: 'Change folder…', onclick: () => { more.hidden = !more.hidden; } });
      const off = el('button', { type: 'button', class: 'btn btn-text', id: 'bk-off', text: 'Turn backups off', onclick: async () => {
        const r = rb();
        const ok = r && r.confirmDialog ? await r.confirmDialog('Turn backups off?', 'No more backups are made. The ones already in the folder stay there.', 'Turn off') : false;
        if (!ok) return;
        try { paint(await call('PUT', '/api/backup', { choice: 'off' })); say('Backups are off. The ones already made stay in the folder.'); } catch (e) { say(e.message, true); }
      } });
      const typing = document.activeElement, choosing = going && more && !more.hidden;
      if (!choosing) more = el('div', { hidden: true }, p('Backups already made stay in the old folder; the new folder starts with a full copy.'), ...chooser('Use this folder', st));
      kids.push(el('div', { class: 'ls-row' }, now, restore, change, off), more);
      body.replaceChildren(...kids);
      if (choosing && more.contains(typing)) typing.focus({ preventScroll: true });
      if (run) poll();
    }
    /** After "Back up now": say how it went once it is over. */
    async function watch(before) {
      for (let i = 0; i < 7200; i++) {
        await sleep(500);
        if (!sec.isConnected) return;
        let st;
        try { st = await call('GET', '/api/backup'); } catch { continue; }
        if (st.running) continue;
        if (JSON.stringify(st) !== shown) paint(st, true);  // (drawn again for nothing, it took a button away under a click)
        if (st.last && st.last.id !== before) say(`Backed up ${count(st.last.files, 'file')} (${size(st.last.bytes)}): ${size(st.last.copied_bytes)} new or changed, every copied file checked.`);
        else if (st.reachable === false) say('The backup folder can’t be reached right now. Nothing was backed up.', true);
        else if (st.error) say(st.error.why, true);
        return;
      }
    }
    call('GET', '/api/backup').then(paint).catch(() => { body.replaceChildren(el('p', { class: 'ls-p', text: 'The backup settings couldn’t be loaded.' })); });
    return sec;
  }

  window.__rbBackup = { settingsSection, ask: askAndRecord, openRestore };
})();
