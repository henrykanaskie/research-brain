/* research_brain — Manim video block renderer (```manim Python Scene blocks).
 *
 * Registers 'manim' with window.RBBlocks. Never auto-runs code: renders only when the user clicks "Render video".
 * Includes a 1-click on-demand Manim + FFmpeg installer (stored in user_data_dir/manim-venv, survives app updates),
 * inline <video> playback, quality selector, inline script editor, and 1-click "Fix with AI" repair on render errors.
 */
(() => {
  'use strict';

  const CSS = `
  .mn-card { border: 1px solid var(--rule); border-radius: var(--r-md, 10px); background: var(--sheet);
    overflow: hidden; font: 13px/1.45 var(--sans); color: var(--ink); margin: 4px 0; }
  .mn-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 10px 13px;
    background: var(--ground); border-bottom: 1px solid var(--rule); }
  .mn-title { font: 600 13.5px/1.2 var(--sans); color: var(--ink); display: inline-flex; align-items: center; gap: 6px; }
  .mn-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--red); flex: none; }
  .mn-spacer { flex: 1; }
  .mn-qual { height: 28px; padding: 0 8px; border-radius: var(--r-sm, 6px); border: 1px solid var(--rule);
    background: var(--sheet); color: var(--ink); font: 12px var(--sans); }
  .mn-body { padding: 12px 14px; display: flex; flex-direction: column; gap: 10px; }
  .mn-setup { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 10px 12px;
    border-radius: var(--r-sm, 6px); background: var(--ground); border: 1px solid var(--rule); font-size: 12.5px; }
  .mn-setup-text { flex: 1; min-width: 200px; color: var(--ink-2); }
  .mn-setup-log { width: 100%; font: 11px/1.4 var(--mono); color: var(--ink-3); white-space: nowrap;
    overflow: hidden; text-overflow: ellipsis; }
  .mn-stage { background: #0B0F14; border-radius: var(--r-sm, 8px); overflow: hidden; border: 1px solid var(--rule); }
  .mn-video { display: block; width: 100%; max-height: 460px; background: #0B0F14; }
  .mn-meta { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 12px; color: var(--ink-2); }
  .mn-err { padding: 10px 12px; border-radius: var(--r-sm, 6px);
    background: color-mix(in srgb, var(--red) 8%, var(--sheet));
    border: 1px solid color-mix(in srgb, var(--red) 30%, var(--rule));
    color: var(--ink); font-size: 12.5px; display: flex; flex-direction: column; gap: 8px; }
  .mn-err pre { margin: 0; font: 11.5px/1.4 var(--mono); white-space: pre-wrap; word-break: break-word;
    max-height: 180px; overflow-y: auto; color: var(--ink-2); }
  .mn-ver { padding: 10px 12px; border-radius: var(--r-sm, 6px); font-size: 12.5px; display: flex; flex-direction: column; gap: 6px;
    border: 1px solid var(--rule); background: var(--ground); color: var(--ink); }
  .mn-ver.ok { border-color: color-mix(in srgb, var(--moss, #4F7A55) 40%, var(--rule));
    background: color-mix(in srgb, var(--moss, #4F7A55) 8%, var(--sheet)); }
  .mn-ver.warn { border-color: color-mix(in srgb, var(--red) 40%, var(--rule));
    background: color-mix(in srgb, var(--red) 7%, var(--sheet)); }
  .mn-ver ul { margin: 0; padding-left: 18px; color: var(--ink-2); font-size: 12px; }
  .mn-editor { width: 100%; min-height: 200px; max-height: 360px; box-sizing: border-box; resize: vertical;
    padding: 10px 12px; border-radius: var(--r-sm, 6px); border: 1px solid var(--rule);
    background: var(--ground); color: var(--ink); font: 12px/1.45 var(--mono); tab-size: 4; }
  .mn-idle { padding: 18px 14px; text-align: center; color: var(--ink-2); font-size: 12.5px;
    border: 1px dashed var(--rule); border-radius: var(--r-sm, 8px); }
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

  const parseSceneName = (src) => {
    const m = String(src || '').match(/^\s*class\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(\s*[A-Za-z0-9_.]*Scene\s*\)/m);
    return m ? m[1] : 'PaperExplainer';
  };

  const fmtBytes = (b) => {
    if (!b || b < 1024) return `${b || 0} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(0)} KB`;
    return `${(b / (1024 * 1024)).toFixed(1)} MB`;
  };

  async function apiJson(method, url, body) {
    const app = window.__rb;
    if (app && app.api) return app.api(method, url, body);
    const r = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || d.error || `HTTP ${r.status}`);
    return d;
  }

  const scripts = new Map();  // a script of an answer -> what you made of it, when the answer is drawn again
  const TYPED_ON = 'You changed the script meanwhile, so the AI’s version was not put in its place. Try again with yours.';
  function drawManim(initialSrc) {
    const src = String(initialSrc || '').trim();
    let code = scripts.get(src) || src;
    let quality = 'low';
    let rendering = false;
    let elevating = false;
    let verifying = false;
    let verifyRes = null;
    let showEditor = false;
    let status = null;
    let pollTimer = null;
    let result = null;
    let errObj = null;

    const body = el('div', { class: 'mn-body' });
    const card = el('div', { class: 'mn-card' }, body);
    const editor = el('textarea', {
      class: 'mn-editor', spellcheck: 'false', 'aria-label': 'Manim Python script',
      oninput: (e) => { code = e.target.value; scripts.set(src, code); },
    });

    const stopPoll = () => { if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; } };

    async function refreshStatus() {
      try {
        status = await apiJson('GET', '/api/manim/status');
      } catch (e) {
        status = { ready: false, installing: false, install_error: e.message || String(e) };
      }
      render();
      if (status && (status.installing || status.installing_latex) && card.isConnected) {
        stopPoll();
        pollTimer = setTimeout(refreshStatus, 1500);
      } else {
        stopPoll();
      }
    }

    async function installManim() {
      try {
        status = await apiJson('POST', '/api/manim/install', {});
        render();
        stopPoll();
        pollTimer = setTimeout(refreshStatus, 1500);
      } catch (e) {
        errObj = { error: e.message || String(e) };
        render();
      }
    }

    async function installLatex() {
      try {
        status = await apiJson('POST', '/api/manim/install-latex', {});
        render();
        stopPoll();
        pollTimer = setTimeout(refreshStatus, 1500);
      } catch (e) {
        errObj = { error: e.message || String(e) };
        render();
      }
    }

    async function runRender({ force = false } = {}) {
      if (rendering) return;
      rendering = true;
      errObj = null;
      render();
      try {
        const res = await apiJson('POST', '/api/manim/render', { code, quality, force });
        if (res && res.ok) {
          result = res;
          errObj = null;
        } else {
          if (res && res.not_installed) refreshStatus();
          errObj = { error: (res && res.error) || 'Render failed.', latex_hint: (res && res.latex_hint) || '' };
        }
      } catch (e) {
        errObj = { error: e.message || String(e), latex_hint: '' };
      } finally {
        rendering = false;
        render();
      }
    }

    async function verifyPhysics() {
      if (rendering || elevating || verifying) return;
      verifying = true;
      verifyRes = null;
      render();
      try {
        const res = await apiJson('POST', '/api/manim/verify', { code });
        verifyRes = res;
      } catch (e) {
        verifyRes = { ok: false, error: e.message || String(e) };
      } finally {
        verifying = false;
        render();
      }
    }

    async function applyVerifiedFix() {
      if (!verifyRes || !verifyRes.fixed_code) return;
      const before = code;
      code = verifyRes.fixed_code;
      verifyRes = { ok: true, verified: true, summary: 'Applied verified equation fix.' };
      if (window.RBBlocks && window.RBBlocks.repaired) {
        window.RBBlocks.repaired('manim', before, code, card);
      }
      render();
      if (status && status.ready) await runRender({ force: true });
    }

    async function elevateWithAI() {
      if (rendering || elevating) return;
      const before = code;
      elevating = true;
      errObj = null;
      render();
      try {
        const res = await apiJson('POST', '/api/manim/elevate', {
          code: before,
          vid: (result && result.id) || '',
        });
        if (res && res.ok && res.code && res.code !== before) {
          if (code !== before) { errObj = { error: TYPED_ON, latex_hint: '' }; return; }
          code = res.code;
          if (window.RBBlocks && window.RBBlocks.repaired) {
            window.RBBlocks.repaired('manim', before, code, card);
          }
          elevating = false;
          await runRender({ force: true });
          return;
        }
        errObj = { error: (res && res.error) || 'Could not elevate script.', latex_hint: '' };
      } catch (e) {
        errObj = { error: e.message || String(e), latex_hint: '' };
      } finally {
        elevating = false;
        render();
      }
    }

    async function fixWithAI() {
      if (!window.RBBlocks || !window.RBBlocks.repair || !errObj) return;
      const before = code;
      const msg = [errObj.latex_hint, errObj.error].filter(Boolean).join('\n\n');
      rendering = true;
      render();
      try {
        const fixed = await window.RBBlocks.repair('manim', before, msg, card, true);
        if (fixed && fixed !== before) {
          if (code !== before) { errObj = { error: TYPED_ON, latex_hint: '' }; return; }
          code = fixed;
          window.RBBlocks.repaired('manim', before, fixed, card);
          rendering = false;
          await runRender({ force: true });
          return;
        }
        errObj = { error: 'Could not automatically fix this script. Open "Edit script" to adjust it directly.', latex_hint: '' };
      } finally {
        rendering = false;
        render();
      }
    }

    function render() {
      const sceneName = parseSceneName(code);
      const ready = !!(status && status.ready);
      const installing = !!(status && status.installing);
      const hasLatex = !!(status && status.has_latex);
      const installingLatex = !!(status && status.installing_latex);
      const qualSel = el('select', {
        class: 'mn-qual', 'aria-label': 'Video quality',
        disabled: rendering,
        onchange: (e) => { quality = e.target.value; },
      },
        el('option', { value: 'low', text: 'Preview (480p)', selected: quality === 'low' }),
        el('option', { value: 'medium', text: 'HD (720p)', selected: quality === 'medium' }),
        el('option', { value: 'high', text: 'Full HD (1080p)', selected: quality === 'high' }));

      const renderBtn = el('button', {
        type: 'button', class: 'btn btn-sm btn-primary',
        disabled: rendering || elevating || installing || (status !== null && !ready),
        text: elevating ? 'Elevating…' : (rendering ? 'Rendering…' : (result ? 'Re-render' : 'Render video')),
        onclick: () => runRender({ force: !!result }),
      });

      const editBtn = el('button', {
        type: 'button', class: 'btn btn-sm btn-text',
        text: showEditor ? 'Hide script' : 'Edit script',
        onclick: () => { showEditor = !showEditor; render(); },
      });

      const verifyBtn = el('button', {
        type: 'button', class: 'btn btn-sm btn-text',
        disabled: rendering || elevating || verifying,
        title: 'Run an independent fresh-context dimensional analysis and physics check on every equation in this script',
        text: verifying ? 'Verifying…' : 'Verify physics',
        onclick: verifyPhysics,
      });

      const head = el('div', { class: 'mn-head' },
        el('span', { class: 'mn-title' }, el('span', { class: 'mn-dot', 'aria-hidden': 'true' }), `Manim video: ${sceneName}`),
        el('span', { class: 'mn-spacer' }),
        qualSel,
        verifyBtn,
        editBtn,
        renderBtn);

      const bodyKids = [];

      if (status && !ready) {
        const logLine = (status.install_log && status.install_log.length)
          ? status.install_log[status.install_log.length - 1]
          : '';
        bodyKids.push(el('div', { class: 'mn-setup' },
          el('div', { class: 'mn-setup-text', text: installing
            ? (status.install_stage || 'Installing Manim…')
            : (status.install_error
              ? `Install failed: ${status.install_error}`
              : 'Manim is not installed yet (~250 MB one-time local install, includes FFmpeg, survives app updates).') }),
          installing ? null : el('button', {
            type: 'button', class: 'btn btn-sm btn-primary', text: 'Install Manim',
            onclick: installManim,
          }),
          installing ? null : el('button', {
            type: 'button', class: 'btn btn-sm btn-text', text: 'Check again',
            onclick: refreshStatus,
          }),
          logLine ? el('div', { class: 'mn-setup-log', text: logLine, title: logLine }) : null));
      }

      if (status && !hasLatex) {
        const lLog = (status.latex_install_log && status.latex_install_log.length)
          ? status.latex_install_log[status.latex_install_log.length - 1]
          : '';
        bodyKids.push(el('div', { class: 'mn-setup' },
          el('div', { class: 'mn-setup-text', text: installingLatex
            ? (status.latex_install_stage || 'Installing TinyTeX…')
            : (status.latex_install_error
              ? `LaTeX install failed: ${status.latex_install_error}`
              : 'Optional: install LaTeX (TinyTeX, ~150 MB) for full MathTex equations. Without it, animations use Unicode math.') }),
          installingLatex ? null : el('button', {
            type: 'button', class: 'btn btn-sm btn-text', text: 'Install LaTeX',
            onclick: installLatex,
          }),
          lLog ? el('div', { class: 'mn-setup-log', text: lLog, title: lLog }) : null));
      }

      if (ready && status.sandbox_note) bodyKids.push(el('div', { class: 'mn-setup' }, el('div', { class: 'mn-setup-text', text: status.sandbox_note }),
        el('button', { type: 'button', class: 'btn btn-sm btn-text', text: 'Check again', onclick: refreshStatus })));

      if (verifyRes) {
        if (verifyRes.ok && verifyRes.verified) {
          bodyKids.push(el('div', { class: 'mn-ver ok' },
            el('div', { text: `Physics verified: ${verifyRes.summary}` })));
        } else if (verifyRes.ok) {
          bodyKids.push(el('div', { class: 'mn-ver warn' },
            el('div', { text: `Equation check flagged issues: ${verifyRes.summary}` }),
            (verifyRes.issues && verifyRes.issues.length)
              ? el('ul', {}, ...verifyRes.issues.map((it) => el('li', { text: it })))
              : null,
            verifyRes.fixed_code ? el('div', { style: 'display:flex;gap:8px;align-items:center' },
              el('button', {
                type: 'button', class: 'btn btn-sm btn-primary', disabled: rendering,
                text: 'Apply verified fix & render', onclick: applyVerifiedFix,
              })) : null));
        } else {
          bodyKids.push(el('div', { class: 'mn-ver warn' },
            el('div', { text: verifyRes.error || 'Could not verify equations.' })));
        }
      }

      if (errObj) {
        bodyKids.push(el('div', { class: 'mn-err' },
          el('div', { text: errObj.latex_hint || 'Manim could not render this scene.' }),
          el('pre', { text: errObj.error }),
          el('div', { style: 'display:flex;gap:8px;align-items:center;flex-wrap:wrap' },
            window.RBBlocks && window.RBBlocks.repair ? el('button', {
              type: 'button', class: 'btn btn-sm btn-primary', disabled: rendering,
              text: 'Fix with AI', onclick: fixWithAI,
            }) : null,
            (errObj.latex_hint && !hasLatex && !installingLatex) ? el('button', {
              type: 'button', class: 'btn btn-sm btn-text', text: 'Install LaTeX',
              onclick: installLatex,
            }) : null,
            el('button', {
              type: 'button', class: 'btn btn-sm btn-text', text: 'Edit script',
              onclick: () => { showEditor = true; render(); },
            }),
            window.__rbVideoStudio ? el('button', {
              type: 'button', class: 'btn btn-sm btn-text', text: 'Render with agent',
              title: 'Open Agent Video Studio to render this video using your CLI agent tools in a scratch folder',
              onclick: () => window.__rbVideoStudio.open(`Create a high-craft animated MP4 video for scene "${sceneName}"`, code),
            }) : null)));
      }

      if (result && result.url) {
        const qLabel = quality === 'high' ? '1080p' : quality === 'medium' ? '720p' : '480p';
        const srcUrl = `${result.url}?v=${encodeURIComponent(result.id + '-' + Date.now())}`;
        bodyKids.push(
          el('div', { class: 'mn-stage' },
            el('video', { class: 'mn-video', controls: true, playsinline: true, preload: 'metadata', src: srcUrl })),
          el('div', { class: 'mn-meta' },
            el('span', { text: `${qLabel} · ${fmtBytes(result.size_bytes)}${result.cached ? ' · cached' : ` · rendered in ${result.duration_s}s`}` }),
            el('span', { class: 'mn-spacer' }),
            el('button', {
              type: 'button', class: 'btn btn-sm btn-text',
              disabled: rendering || elevating,
              title: 'Inspect rendered frames with AI and upgrade choreography, glow, MathTex, and visual depth to 3Blue1Brown style',
              text: elevating ? 'Elevating…' : 'Elevate (3B1B)',
              onclick: elevateWithAI,
            }),
            window.__rbVideoStudio ? el('button', {
              type: 'button', class: 'btn btn-sm btn-text',
              title: 'Render an upgraded MP4 using your CLI agent tools in a scratch folder',
              text: 'Render with agent',
              onclick: () => window.__rbVideoStudio.open(`Render a high-craft animated MP4 video based on scene "${sceneName}"`, code),
            }) : null,
            el('a', { class: 'btn btn-sm btn-text', href: result.url, download: `${sceneName}.mp4`, text: 'Download .mp4' })));
      } else if (!rendering && !elevating && (!status || ready)) {
        const lineCount = code.split('\n').length;
        bodyKids.push(el('div', { class: 'mn-idle',
          text: `${sceneName} (${lineCount} lines of Manim Python). Click "Render video" to render locally as an .mp4.` }));
      } else if (elevating) {
        bodyKids.push(el('div', { class: 'mn-idle', text: `Inspecting keyframes and elevating ${sceneName} to 3Blue1Brown style…` }));
      } else if (rendering) {
        bodyKids.push(el('div', { class: 'mn-idle', text: `Rendering ${sceneName} locally with Manim…` }));
      }

      if (showEditor) {
        if (editor.value !== code) editor.value = code;
        bodyKids.push(editor);
      }

      // (the script stays where it is while what is above it changes: you may be typing in it)
      window.RB.reconcileKids(body, bodyKids);
      window.RB.reconcileKids(card, [head, body]);
    }

    render();
    refreshStatus();
    return card;
  }

  if (window.RBBlocks && window.RBBlocks.register) {
    window.RBBlocks.register('manim', {
      label: 'Manim video',
      draw(src) { return drawManim(src); },
    });
  }
})();
