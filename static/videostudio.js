/* research brain: Agent Video Studio modal (opt-in CLI video rendering in a scratch folder, sandboxed where the
 * system can: status.sandboxed is false for Claude Code on Windows, and the panel then says so).
 *
 * Lets the user explicitly run their active CLI agent (Claude Code, Antigravity, or Codex)
 * inside a temporary scratch folder to generate a local MP4 video with local tools
 * (Python, matplotlib, Pillow, Manim, ffmpeg, etc.).
 */
(() => {
  'use strict';

  // The opt-in's words: what is true where the agent runs in a sandbox, and what is true where it does not.
  const OPT_SANDBOXED = ['Allow CLI tools in a sandboxed scratch folder',
    'Runs your CLI agent inside a sandbox held to one temporary folder: it cannot read your library or your other files. The folder is deleted after the MP4 is saved.'];
  const OPT_OPEN = ['Allow CLI tools in a scratch folder (not sandboxed on Windows)',
    'On Windows, Claude Code has no sandbox. The agent starts in a temporary folder but is not held to it: it can read your files and reach the internet, the same as running Claude yourself. Antigravity has a sandbox of its own there.'];
  const OPT_CODEX = ['Allow CLI tools: Codex can read all your files',
    'Codex’s own sandbox stops it from changing your files and keeps its commands off the internet, but not from reading: it can read your whole library, private notes too, and what it reads goes to OpenAI. The text of a paper could make it do so. With Claude Code on a Mac or Linux the agent can’t read them.'];

  const CSS = `
  .vs-backdrop { position: fixed; inset: 0; z-index: 950; background: color-mix(in srgb, #000 48%, transparent);
    display: flex; align-items: center; justify-content: center; padding: 20px; }
  .vs-backdrop[hidden] { display: none; }
  .vs-sheet { width: min(680px, 100%); max-height: calc(100vh - 40px); overflow-y: auto;
    background: var(--sheet); color: var(--ink); border: 1px solid var(--rule); border-radius: 14px;
    box-shadow: 0 24px 64px -16px color-mix(in srgb, #000 42%, transparent);
    padding: 18px 20px 20px; font: 13.5px/1.45 var(--sans); display: flex; flex-direction: column; gap: 14px; }
  .vs-head { display: flex; align-items: center; gap: 10px; }
  .vs-title { font: 600 16px/1.2 var(--sans); margin: 0; }
  .vs-badge { font: 500 11.5px/1 var(--sans); color: var(--ink-2); background: var(--ground);
    border: 1px solid var(--rule); border-radius: 999px; padding: 4px 9px; }
  .vs-close { margin-left: auto; border: 0; background: none; color: var(--ink-2); cursor: pointer;
    width: 28px; height: 28px; border-radius: 7px; font-size: 18px; line-height: 1; display: grid; place-items: center; }
  .vs-close:hover { background: var(--ground); color: var(--ink); }
  .vs-optin { display: flex; align-items: flex-start; gap: 10px; padding: 10px 12px;
    border: 1px solid var(--rule); border-radius: 10px; background: var(--ground); }
  .vs-optin input[type="checkbox"] { margin-top: 2px; width: 15px; height: 15px; accent-color: var(--ochre, var(--red)); cursor: pointer; }
  .vs-optin-title { font-weight: 600; font-size: 13px; color: var(--ink); display: block; cursor: pointer; }
  .vs-optin-sub { font-size: 12.5px; color: var(--ink-2); margin-top: 2px; }
  .vs-label { font: 600 12px/1.2 var(--sans); color: var(--ink-2); margin-bottom: 5px; display: block; }
  .vs-ta { width: 100%; box-sizing: border-box; min-height: 92px; resize: vertical; padding: 10px 12px;
    border: 1px solid var(--rule); border-radius: 10px; background: var(--ground); color: var(--ink);
    font: 13.5px/1.45 var(--sans); }
  .vs-ta:focus { outline: 2px solid color-mix(in srgb, var(--ochre, var(--red)) 45%, transparent); border-color: var(--ochre, var(--red)); }
  .vs-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .vs-btn { border: 1px solid var(--rule); background: var(--ground); color: var(--ink); border-radius: 8px;
    padding: 7px 14px; font: 500 13px/1.2 var(--sans); cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 6px; }
  .vs-btn:hover:not(:disabled) { background: color-mix(in srgb, var(--ink) 8%, var(--ground)); }
  .vs-btn:disabled { opacity: .48; cursor: not-allowed; }
  .vs-btn-primary { background: var(--ink); color: var(--sheet); border-color: var(--ink); }
  .vs-btn-primary:hover:not(:disabled) { opacity: .9; background: var(--ink); }
  .vs-status { font-size: 12.5px; color: var(--ink-2); margin-left: auto; }
  .vs-err { color: var(--red, #c53030); font-size: 12.5px; padding: 8px 10px; border-radius: 8px;
    background: color-mix(in srgb, var(--red, #c53030) 10%, transparent); }
  .vs-log { max-height: 150px; overflow-y: auto; padding: 8px 10px; border-radius: 8px;
    background: var(--ground); border: 1px solid var(--rule); font: 11.5px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace;
    color: var(--ink-2); white-space: pre-wrap; word-break: break-word; }
  .vs-video-wrap { display: flex; flex-direction: column; gap: 8px; }
  .vs-bar { height: 3px; border-radius: 2px; background: color-mix(in srgb, var(--ink) 12%, transparent); overflow: hidden; }
  .vs-bar > i { display: block; height: 100%; background: var(--ink); border-radius: 2px; transition: width .4s ease; }
  .vs-bar.vs-unknown > i { width: 30%; animation: vsSlide 1.6s ease-in-out infinite; }
  @keyframes vsSlide { from { transform: translateX(-100%); } to { transform: translateX(340%); } }
  @media (prefers-reduced-motion: reduce) { .vs-bar.vs-unknown > i { animation: none; width: 100%; opacity: .35; } }
  .vs-chip { position: fixed; right: 16px; bottom: 16px; z-index: 85; display: grid; gap: 6px; width: 260px; text-align: left;
    padding: 9px 12px; background: var(--sheet); color: var(--ink); border: 1px solid var(--rule); border-radius: 10px;
    box-shadow: 0 6px 22px rgba(0, 0, 0, .16); cursor: pointer; font: 12.5px/1.35 var(--sans); }
  .vs-chip:hover { border-color: var(--ink-2); }
  .vs-chip-top { display: flex; gap: 8px; align-items: baseline; }
  .vs-chip-top b { font-weight: 600; }
  .vs-chip-time { margin-left: auto; color: var(--ink-2); font-variant-numeric: tabular-nums; }
  .vs-chip-what { color: var(--ink-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .vs-video { width: 100%; max-height: 360px; border-radius: 10px; background: #090d16; border: 1px solid var(--rule); }
  .mk-studio-item { all: unset; box-sizing: border-box; display: flex; align-items: flex-start; gap: 10px; width: 100%;
    padding: 7px 8px; border-radius: 7px; cursor: pointer; margin-top: 4px; border-top: 1px solid var(--rule); padding-top: 9px; }
  .mk-studio-item svg { margin-top: 1px; flex: none; color: var(--ink-2); }
  .mk-studio-item:hover, .mk-studio-item:focus-visible { background: var(--ground); outline: none; }
  `;
  const st = document.createElement('style');
  st.textContent = CSS;
  document.head.appendChild(st);

  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === 'class') n.className = v;
      else if (k === 'text') n.textContent = v;
      else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? '' : String(v));
    }
    for (const c of kids.flat()) if (c != null) n.append(c);
    return n;
  };

  async function api(method, path, body) {
    const r = await fetch(path, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(d.detail || `HTTP ${r.status}`), { status: r.status });
    return d;
  }

  const toast = (m, k, o) => (window.__rb && window.__rb.toast ? window.__rb.toast(m, k, o) : null);

  let backdrop = null, badge = null, optChk = null, ta = null, runBtn = null, cancelBtn = null, bgBtn = null, recheckBtn = null, locateBtn = null;
  let optTitle = null, optSub = null;
  let wasRunning = false;
  let paperRow = null, paperChk = null, paperName = null, curPaper = null;
  const PAPER_PROMPT = 'Explain what this paper is about: the problem, the key idea, how the method works, and the main results. Make it an intricate, advanced video.';
  let statusEl = null, errEl = null, logEl = null, videoWrap = null, videoEl = null, dlLink = null;
  let pollTimer = null;
  let chip = null, barEl = null;
  let curContext = '';
  let state = null;

  function ensureDom() {
    if (backdrop) return;
    badge = el('span', { class: 'vs-badge', text: 'CLI agent' });
    const closeBtn = el('button', {
      type: 'button', class: 'vs-close', 'aria-label': 'Close Agent Video Studio',
      text: '×', onclick: close,
    });
    const head = el('div', { class: 'vs-head' },
      el('h2', { class: 'vs-title', text: 'Agent Video Studio' }),
      badge,
      closeBtn);

    optChk = el('input', {
      type: 'checkbox', id: 'vs-optin-chk',
      onchange: async () => {
        try {
          state = await api('PUT', '/api/video/studio/settings', { enabled: optChk.checked, agent: state.active_agent || '' });
          window.dispatchEvent(new CustomEvent('rb:video-studio', { detail: state }));   // Settings, Permissions (static/aimode.js)
          renderState();
        } catch (e) {
          optChk.checked = !optChk.checked;
          if (e.status === 409) { state = await api('GET', '/api/video/studio/status').catch(() => state); renderState(); }
          showError(e.message);
        }
      },
    });
    const optin = el('div', { class: 'vs-optin' },
      optChk,
      el('div', {},
        optTitle = el('label', { class: 'vs-optin-title', for: 'vs-optin-chk', text: OPT_SANDBOXED[0] }),
        optSub = el('div', { class: 'vs-optin-sub', text: OPT_SANDBOXED[1] })));

    paperChk = el('input', {
      type: 'checkbox', id: 'vs-paper-chk',
      onchange: () => {
        if (paperChk.checked && !ta.value.trim()) ta.value = PAPER_PROMPT;
        else if (!paperChk.checked && ta.value === PAPER_PROMPT) ta.value = '';
      },
    });
    paperName = el('label', { class: 'vs-optin-title', for: 'vs-paper-chk' });
    paperRow = el('div', { class: 'vs-optin', hidden: true },
      paperChk,
      el('div', {},
        paperName,
        el('div', { class: 'vs-optin-sub', text: 'The agent gets a copy of this paper\'s text, nothing else from your library, and builds a longer video scene by scene. This can take 10 to 25 minutes: run it in the background.' })));

    ta = el('textarea', {
      class: 'vs-ta', id: 'vs-prompt',
      placeholder: 'Describe the video (e.g., "Animate a single ion trajectory entering a crystal lattice, triggering a damage cascade, and ending with a sputtered atom exiting the surface")...',
    });

    runBtn = el('button', { type: 'button', class: 'vs-btn vs-btn-primary', text: 'Generate video', onclick: startRender });
    cancelBtn = el('button', { type: 'button', class: 'vs-btn', text: 'Cancel', hidden: true, onclick: cancelRender });
    bgBtn = el('button', { type: 'button', class: 'vs-btn', text: 'Run in background', hidden: true, onclick: runInBackground });
    statusEl = el('span', { class: 'vs-status' });
    // what is installed is looked up again on every status request: this asks now, after you installed something
    recheckBtn = el('button', { type: 'button', class: 'vs-btn', id: 'vs-recheck', text: 'Check again', hidden: true,
      onclick: async () => { recheckBtn.disabled = true; await refresh(); recheckBtn.disabled = false; } });
    // or point at the sandbox runtime yourself (static/setupcheck.js; kept for every later start)
    locateBtn = el('button', { type: 'button', class: 'vs-btn', id: 'vs-locate', text: 'Locate…', hidden: true,
      onclick: async () => {
        const S = window.__rbSetup;
        const got = S ? await S.locate('srt', (m, bad) => (bad ? showError(m) : null)) : undefined;
        if (got === undefined) statusEl.textContent = 'Point at it in Settings › Checks › Setup check.';
        else if (got) refresh();
      } });
    const actions = el('div', { class: 'vs-actions' }, runBtn, bgBtn, cancelBtn, recheckBtn, locateBtn, statusEl);

    barEl = el('div', { hidden: true });
    errEl = el('div', { class: 'vs-err', hidden: true });
    logEl = el('div', { class: 'vs-log', hidden: true });

    videoEl = el('video', { class: 'vs-video', controls: true, loop: true, playsinline: true });
    dlLink = el('a', { class: 'vs-btn', download: 'agent-video.mp4', text: 'Download MP4' });
    videoWrap = el('div', { class: 'vs-video-wrap', hidden: true }, videoEl, el('div', { class: 'vs-actions' }, dlLink));

    const sheet = el('div', { class: 'vs-sheet', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Agent Video Studio' },
      head,
      optin,
      paperRow,
      el('div', {}, el('label', { class: 'vs-label', for: 'vs-prompt', text: 'Video prompt' }), ta),
      actions,
      barEl,
      errEl,
      logEl,
      videoWrap);

    backdrop = el('div', {
      class: 'vs-backdrop', hidden: true,
      onclick: (e) => { if (e.target === backdrop) close(); },
    }, sheet);
    document.body.appendChild(backdrop);

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && backdrop && !backdrop.hidden) {
        e.stopPropagation();
        close();
      }
    });
  }

  function showError(msg) {
    if (!errEl) return;
    if (msg) {
      errEl.textContent = msg;
      errEl.hidden = false;
    } else {
      errEl.textContent = '';
      errEl.hidden = true;
    }
  }

  const clock = (s) => { const n = Math.max(0, Math.floor(s || 0)); return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`; };

  /** How far a running render is, from what the agent has made in its folder (job.made, app/agent_video.py):
   *  { text, part } with part 0..1, or null when nothing countable is there yet (no storyboard with numbered
   *  scenes: a short video of one scene). The agent's own report (job.stage) is only the tool it is using. */
  function progress(job) {
    const m = job.made || {};
    const n = m.planned || 0, k = n ? Math.min(m.clips || 0, n) : (m.clips || 0);
    if (m.joined) return { text: 'Scenes joined. Checking the video', part: 0.95 };
    if (k) return { text: n ? `${k} of ${n} scenes rendered` : `${k} ${k === 1 ? 'clip' : 'clips'} rendered`, part: n ? 0.1 + 0.8 * (k / n) : null };
    if (m.storyboard) return { text: n ? `Storyboard written: ${n} scenes to render` : 'Storyboard written', part: n ? 0.1 : null };
    return { text: job.stage || 'Working...', part: null };
  }

  function bar(part) {
    const fill = el('i');
    const b = el('div', { class: 'vs-bar' + (part == null ? ' vs-unknown' : ''), role: 'progressbar', 'aria-label': 'Video progress' }, fill);
    if (part != null) { fill.style.width = `${Math.round(part * 100)}%`; b.setAttribute('aria-valuenow', String(Math.round(part * 100))); }
    return b;
  }

  /** With the Studio's window closed, a render that is running shows in the corner of the page: what has been
   *  made, how long it has run, and a click away from the window itself. */
  function showChip(job) {
    const show = !!job.running && (!backdrop || backdrop.hidden);
    if (!show) { if (chip) { chip.remove(); chip = null; } return; }
    if (!chip) {
      chip = el('button', { type: 'button', class: 'vs-chip', id: 'vs-chip', title: 'Open Agent Video Studio', onclick: () => open() });
      document.body.appendChild(chip);
    }
    const p = progress(job);
    chip.replaceChildren(
      el('div', { class: 'vs-chip-top' }, el('b', { text: 'Making your video' }), el('span', { class: 'vs-chip-time', text: clock(job.elapsed) })),
      el('div', { class: 'vs-chip-what', text: p.text }),
      bar(p.part));
  }

  /** The render runs on the server, so it goes on with this window closed. The page keeps asking how it is going
   *  for as long as it runs, and says so when it ends while the window is closed. */
  function watch() {
    const job = (state && state.job) || {};
    const running = !!job.running;
    if (running && !pollTimer) {
      pollTimer = setInterval(refresh, 1500);
    } else if (!running && pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    if (wasRunning && !running && job.done && (!backdrop || backdrop.hidden)) {
      if (job.url) toast('Your video is ready.', 'ok', { ms: 15000, action: { label: 'Open', fn: () => open() } });
      else if (job.error) toast(`The video was not made: ${job.error}`, 'error', { action: { label: 'Open', fn: () => open() } });
    }
    wasRunning = running;
    showChip(job);
  }

  function renderState() {
    watch();
    if (!state || !backdrop) return;
    const name = state.active_name || state.active_agent || 'No CLI';
    badge.textContent = state.model ? `${name} · ${state.model}` : name;
    optChk.checked = !!state.enabled;
    const opt = state.reads_everything ? OPT_CODEX : state.sandboxed === false ? OPT_OPEN : OPT_SANDBOXED;   // Claude Code on Windows: no sandbox
    optTitle.textContent = opt[0];
    optSub.textContent = opt[1];
    const missing = Array.isArray(state.sandbox_missing) ? state.sandbox_missing : [];
    const blocked = state.sandbox_blocked || '';   // installed, and this Linux does not let it start

    const job = state.job || {};
    const running = !!job.running;
    runBtn.disabled = running || !state.enabled || !state.supported || missing.length > 0 || !!blocked;
    runBtn.textContent = running ? 'Rendering...' : 'Generate video';
    cancelBtn.hidden = !running;
    bgBtn.hidden = !running;
    recheckBtn.hidden = running || (state.supported && !missing.length && !blocked);
    locateBtn.hidden = running || !missing.some((m) => /sandbox runtime/.test(m));

    if (!state.supported) {
      statusEl.textContent = 'Switch to Claude Code, Antigravity, or Codex CLI in the top bar.';
    } else if (missing.length && !running) {
      statusEl.textContent = `Claude Code runs here only inside a sandbox. Install ${missing.join(' and ')}, then press Check again. Installed already? Locate points at it.`;
    } else if (blocked && !running) {
      statusEl.textContent = `Claude Code runs here only inside a sandbox. ${blocked}`;
    } else if (running) {
      statusEl.textContent = `${progress(job).text} (${clock(job.elapsed)})`;
    } else if (job.done && job.url) {
      statusEl.textContent = `Done in ${clock(job.elapsed)}`;
    } else {
      statusEl.textContent = '';
    }

    barEl.replaceChildren(...(running ? [bar(progress(job).part)] : []));
    barEl.hidden = !running;
    showError(job.error || '');

    if (Array.isArray(job.log) && job.log.length) {
      logEl.hidden = false;
      logEl.textContent = job.log.join('\n');
      logEl.scrollTop = logEl.scrollHeight;
    } else {
      logEl.hidden = true;
    }

    if (job.url) {
      videoWrap.hidden = false;
      if (videoEl.getAttribute('src') !== job.url) {
        videoEl.setAttribute('src', job.url);
        videoEl.load();
      }
      dlLink.setAttribute('href', job.url);
      dlLink.setAttribute('download', `research-brain-${job.vid || 'video'}.mp4`);
    } else {
      videoWrap.hidden = true;
    }
  }

  async function refresh() {
    try {
      state = await api('GET', '/api/video/studio/status');
      renderState();
    } catch (e) {
      if (backdrop && !backdrop.hidden) showError(e.message);
    }
  }

  function runInBackground() {
    close();
    toast('The video is rendering in the background. Its progress is in the corner of the page.', 'info');
  }

  async function startRender() {
    const prompt = (ta.value || '').trim();
    if (!prompt) {
      showError('Enter a video prompt first.');
      ta.focus();
      return;
    }
    showError('');
    try {
      const paper = curPaper && paperChk.checked ? curPaper.id : '';
      state = await api('POST', '/api/video/studio/render', { prompt, context: curContext, paper });
      renderState();
    } catch (e) {
      showError(e.message);
    }
  }

  async function cancelRender() {
    try {
      state = await api('POST', '/api/video/studio/cancel', {});
      renderState();
    } catch (e) {
      showError(e.message);
    }
  }

  function open(prefill = '', context = '') {
    ensureDom();
    curContext = context || '';
    // the paper open in the panel: the video can be about it
    const cur = window.__rb && window.__rb.S && window.__rb.S.cur;
    const paper = cur && cur.type === 'paper' ? { id: cur.id, title: cur.title || 'Untitled paper' } : null;
    if ((paper && paper.id) !== (curPaper && curPaper.id)) {
      if (ta.value === PAPER_PROMPT) ta.value = '';
      paperChk.checked = !!paper && !prefill;
    }
    curPaper = paper;
    paperRow.hidden = !paper;
    if (paper) paperName.textContent = `Make it about this paper: ${paper.title}`;
    if (prefill) {
      ta.value = prefill;
    } else if (!ta.value.trim()) {
      const chatInp = document.getElementById('chat-input');
      if (chatInp && chatInp.value.trim()) ta.value = chatInp.value.trim();
      else if (paper && paperChk.checked) ta.value = PAPER_PROMPT;
    }
    backdrop.hidden = false;
    showChip({});
    refresh();
    setTimeout(() => ta.focus(), 20);
  }

  function close() {
    if (backdrop) backdrop.hidden = true;  // a render in progress carries on, and watch() keeps following it
    showChip((state && state.job) || {});
  }

  refresh();  // a render started before this page was loaded is followed too

  window.__rbVideoStudio = { open, close };
})();
