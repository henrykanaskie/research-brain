/* research_brain — Reference Explorer: missing foundations, in-paper citation context, and multi-hop lineage.
 *
 * Loaded after app.js. Exposes window.__rbRefExplorer ({ openFoundations, openLineage, close }).
 * Endpoints: GET /api/references/foundations, GET /api/references/lineage, POST /api/notes/{nid}/citation-context.
 */
(() => {
  'use strict';
  const rb = () => window.__rb || null;
  const C = () => (window.RB && window.RB.commands) || null;

  const CSS = `
  .rx-ov { position: fixed; inset: var(--topbar-h) 0 0 0; z-index: 46; background: var(--sheet); overflow-y: auto;
    animation: rxIn .14s ease-out; color: var(--ink); font: 13.5px/1.5 var(--sans); }
  @keyframes rxIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
  .rx-wrap { max-width: 920px; margin: 0 auto; padding: 24px 28px 64px; }
  .rx-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding-bottom: 14px; border-bottom: 1px solid var(--rule); }
  .rx-title { font: 600 21px/1.2 var(--display, var(--serif)); margin: 0; letter-spacing: -.01em; }
  .rx-sub { font-size: 12.5px; color: var(--ink-2); margin: 4px 0 0; }
  .rx-tabs { display: flex; gap: 6px; margin-left: auto; }
  .rx-tab { all: unset; cursor: pointer; padding: 6px 12px; border-radius: var(--r-sm, 6px); font: 500 13px var(--sans);
    color: var(--ink-2); border: 1px solid transparent; transition: background .12s, color .12s, border-color .12s; }
  .rx-tab:hover { color: var(--ink); background: var(--ground); }
  .rx-tab.on { color: var(--ink); background: var(--ground); border-color: var(--rule); font-weight: 600; }
  .rx-bar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin: 16px 0 14px; }
  .rx-select { height: 32px; padding: 0 10px; border-radius: var(--r-sm, 6px); border: 1px solid var(--rule);
    background: var(--sheet); color: var(--ink); font: 13px var(--sans); }
  .rx-chips { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .rx-chip { all: unset; cursor: pointer; padding: 4px 10px; border-radius: 999px; font: 500 12px var(--sans);
    color: var(--ink-2); border: 1px solid var(--rule); background: var(--sheet); transition: all .12s; }
  .rx-chip:hover { color: var(--ink); border-color: var(--ink-2); }
  .rx-chip.on { color: var(--sheet); background: var(--ink); border-color: var(--ink); }
  .rx-crumbs { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin: 14px 0 10px; font-size: 12.5px; color: var(--ink-2); }
  .rx-crumb { all: unset; cursor: pointer; color: var(--ink-2); max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .rx-crumb:hover { color: var(--red); text-decoration: underline; }
  .rx-crumb.cur { color: var(--ink); font-weight: 600; cursor: default; text-decoration: none; }
  .rx-list { display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }
  .rx-card { border: 1px solid var(--rule); border-radius: var(--r-md, 10px); padding: 13px 15px; background: var(--sheet);
    transition: border-color .12s; }
  .rx-card:hover { border-color: color-mix(in srgb, var(--ink) 26%, var(--rule)); }
  .rx-card-top { display: flex; align-items: flex-start; gap: 12px; }
  .rx-card-main { flex: 1; min-width: 0; }
  .rx-card-title { font: 600 14.5px/1.35 var(--sans); color: var(--ink); margin: 0; }
  .rx-card-meta { font-size: 12px; color: var(--ink-2); margin-top: 3px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .rx-badge { display: inline-flex; align-items: center; padding: 1px 7px; border-radius: 999px; font: 600 11px/1.5 var(--sans);
    background: color-mix(in srgb, var(--red) 11%, transparent); color: var(--red); }
  .rx-badge.ok { background: color-mix(in srgb, var(--moss, #4F7A55) 14%, transparent); color: var(--moss, #4F7A55); }
  .rx-badge.muted { background: var(--ground); color: var(--ink-2); font-weight: 500; }
  .rx-acts { display: flex; gap: 6px; flex-wrap: wrap; flex: none; align-items: center; }
  .rx-citers { display: flex; gap: 5px; flex-wrap: wrap; margin-top: 8px; align-items: center; font-size: 11.5px; color: var(--ink-3); }
  .rx-citer { all: unset; cursor: pointer; padding: 2px 7px; border-radius: var(--r-sm, 6px); background: var(--ground);
    color: var(--ink-2); max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .rx-citer:hover { color: var(--ink); background: color-mix(in srgb, var(--ink) 9%, var(--ground)); }
  .rx-ctx { margin-top: 10px; padding: 9px 12px; border-radius: var(--r-sm, 6px); background: var(--ground);
    border-left: 2.5px solid var(--red); font-size: 12.5px; color: var(--ink); display: flex; flex-direction: column; gap: 6px; }
  .rx-ctx-row { display: flex; gap: 8px; align-items: baseline; }
  .rx-ctx-pg { flex: none; font: 600 11.5px var(--sans); color: var(--red); text-decoration: none; white-space: nowrap; }
  .rx-ctx-pg:hover { text-decoration: underline; }
  .rx-empty { padding: 28px 16px; text-align: center; color: var(--ink-2); font-size: 13px; border: 1px dashed var(--rule); border-radius: var(--r-md, 10px); }
  .rx-fold { margin-top: 22px; }
  .rx-fold > summary { cursor: pointer; font: 600 13px var(--sans); color: var(--ink-2); padding: 6px 0; }
  .rx-pick-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; margin-top: 20px; }
  .rx-pick-card { border: 1px solid var(--rule); border-radius: var(--r-md, 10px); padding: 16px 18px; background: var(--sheet);
    display: flex; flex-direction: column; gap: 10px; }
  .rx-pick-h { font: 600 15.5px/1.3 var(--sans); margin: 0; color: var(--ink); }
  .rx-pick-sub { font-size: 12.5px; color: var(--ink-2); margin: 0; }
  .rx-pick-search { height: 32px; padding: 0 10px; border-radius: var(--r-sm, 6px); border: 1px solid var(--rule);
    background: var(--ground); color: var(--ink); font: 13px var(--sans); width: 100%; box-sizing: border-box; }
  .rx-pick-search:focus { outline: none; border-color: var(--ink-2); background: var(--sheet); }
  .rx-pick-list { display: flex; flex-direction: column; gap: 4px; max-height: 360px; overflow-y: auto; margin-top: 2px; }
  .rx-pick-item { all: unset; cursor: pointer; display: flex; align-items: baseline; justify-content: space-between; gap: 10px;
    padding: 8px 10px; border-radius: var(--r-sm, 6px); border: 1px solid transparent; transition: background .1s, border-color .1s; }
  .rx-pick-item:hover { background: var(--ground); border-color: var(--rule); }
  .rx-pick-item-t { font: 500 13px/1.35 var(--sans); color: var(--ink); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .rx-pick-item-m { flex: none; font: 500 11.5px var(--sans); color: var(--ink-3); }
  `;
  const stEl = document.createElement('style');
  stEl.textContent = CSS;
  document.head.appendChild(stEl);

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
  const api = async (method, path, body) => {
    const app = rb();
    if (app && app.api) return app.api(method, path, body);
    const r = await fetch(path, { method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || `HTTP ${r.status}`);
    return d;
  };
  const toast = (m, k, opts) => (rb() && rb().toast ? rb().toast(m, k, opts) : null);
  const fmtAuthors = (a) => {
    const xs = Array.isArray(a) ? a.filter(Boolean) : [];
    if (!xs.length) return '';
    return xs.length <= 2 ? xs.join(', ') : `${xs[0]} et al.`;
  };
  const allNodes = () => {
    const n = rb() && rb().S && rb().S.nodes;
    if (!n) return [];
    if (Array.isArray(n)) return n;
    if (typeof n.values === 'function') return Array.from(n.values());
    return Object.values(n);
  };
  const trunc = (s, n = 64) => (s && s.length > n ? s.slice(0, n - 1) + '…' : (s || ''));

  let ov = null;
  const state = {
    tab: 'pick',            // 'pick' | 'foundations' | 'lineage'
    region: '',
    regions: [],            // [{ slug, name, count }]
    pickQuery: '',
    foundData: null,
    foundBusy: false,
    foundErr: '',
    trail: [],              // [{ seed, data }]
    dir: 'references',      // 'references' | 'citations'
    filter: 'all',          // 'all' | 'missing' | 'in_library' | 'impact' | 'recent'
    linBusy: false,
    linErr: '',
    ctxCache: new Map(),    // key -> { loading, hits, has_text, pdf, err }
  };

  async function ensureRegions() {
    try {
      const list = await api('GET', '/api/topics');
      if (Array.isArray(list)) state.regions = list;
    } catch { /* ignore */ }
  }

  function close() {
    if (!ov) return;
    ov.remove();
    ov = null;
  }

  function ensureOpen() {
    if (ov) return;
    ov = el('div', { class: 'rx-ov', role: 'dialog', 'aria-label': 'Reference Explorer' });
    document.body.appendChild(ov);
  }

  async function addCandidate(c, linkTo) {
    const q = c.doi || (c.arxiv ? 'arXiv:' + c.arxiv : '');
    if (!c.s2_id && !q) {
      toast("This paper has no DOI, arXiv id, or Semantic Scholar id to import directly.", 'error');
      return;
    }
    try {
      const note = c.s2_id
        ? await api('POST', '/api/import/s2', { s2_id: c.s2_id, ...(linkTo ? { link_to: linkTo } : {}) })
        : await api('POST', '/api/import/lookup', { query: q, ...(linkTo ? { link_to: linkTo } : {}) });
      c.in_library = note.id;
      toast(note.duplicate ? 'Already in your library.' : `Added “${trunc(note.title || note.id, 55)}”`, 'ok',
        { action: { label: 'Open', fn: () => { close(); rb() && rb().openNote && rb().openNote(note.id, { center: true }); } } });
      if (rb() && rb().refreshGraph) rb().refreshGraph().catch(() => {});
      render();
    } catch (e) {
      toast(`Could not add paper: ${e.message || e}`, 'error');
    }
  }

  async function loadFoundations(region = state.region) {
    state.tab = 'foundations';
    state.region = region || '';
    state.foundBusy = true;
    state.foundErr = '';
    render();
    try {
      const qs = state.region ? `?region=${encodeURIComponent(state.region)}` : '';
      state.foundData = await api('GET', `/api/references/foundations${qs}`);
    } catch (e) {
      state.foundErr = e.message || String(e);
    } finally {
      state.foundBusy = false;
      render();
    }
  }

  async function loadLineage(seed, { reset = false } = {}) {
    state.tab = 'lineage';
    state.linBusy = true;
    state.linErr = '';
    if (reset) state.trail = [];
    render();
    try {
      const params = new URLSearchParams();
      if (seed.nid) params.set('nid', seed.nid);
      if (seed.doi) params.set('doi', seed.doi);
      if (seed.arxiv) params.set('arxiv', seed.arxiv);
      if (seed.s2_id) params.set('s2_id', seed.s2_id);
      if (seed.openalex) params.set('openalex', seed.openalex);
      if (seed.title) params.set('title', seed.title);
      const data = await api('GET', `/api/references/lineage?${params.toString()}`);
      state.trail.push({ seed, data });
      state.dir = (data.references || []).length ? 'references' : 'citations';
      state.filter = 'all';
    } catch (e) {
      state.linErr = e.message || String(e);
    } finally {
      state.linBusy = false;
      render();
    }
  }

  async function loadContext(nid, ref) {
    const key = `${nid}|${ref.doi || ref.s2_id || ref.openalex || ref.title}`;
    const existing = state.ctxCache.get(key);
    if (existing && !existing.loading) {
      state.ctxCache.delete(key); // toggle closed on second click
      render();
      return;
    }
    state.ctxCache.set(key, { loading: true });
    render();
    try {
      const res = await api('POST', `/api/notes/${encodeURIComponent(nid)}/citation-context`, {
        authors: ref.authors || [],
        year: ref.year || null,
        title: ref.title || '',
        doi: ref.doi || '',
      });
      state.ctxCache.set(key, { loading: false, ...res });
    } catch (e) {
      state.ctxCache.set(key, { loading: false, err: e.message || String(e), hits: [] });
    }
    render();
  }

  function renderCard(c, { linkTo = '', contextNid = '' } = {}) {
    const meta = [];
    if (c.library_count) meta.push(el('span', { class: 'rx-badge', text: `Cited by ${c.library_count} of your paper${c.library_count === 1 ? '' : 's'}` }));
    if (c.in_library) meta.push(el('span', { class: 'rx-badge ok', text: 'In library' }));
    if (c.year) meta.push(el('span', { text: String(c.year) }));
    const auth = fmtAuthors(c.authors);
    if (auth) meta.push(el('span', { text: auth }));
    if (c.citationCount) meta.push(el('span', { class: 'rx-badge muted', text: `${Number(c.citationCount).toLocaleString()} citations` }));
    if (c.access === 'open' || c.oa_pdf) meta.push(el('span', { class: 'rx-badge muted', text: 'Open access' }));

    const acts = [];
    const ctxKey = contextNid ? `${contextNid}|${c.doi || c.s2_id || c.openalex || c.title}` : '';
    const ctx = ctxKey ? state.ctxCache.get(ctxKey) : null;
    if (contextNid) {
      acts.push(el('button', {
        type: 'button', class: 'btn btn-sm btn-text',
        title: 'Show the exact sentence(s) in this PDF where this reference was cited',
        text: ctx && !ctx.loading ? 'Hide context' : 'Why cited?',
        onclick: () => loadContext(contextNid, c),
      }));
    }
    if (c.doi || c.arxiv || c.s2_id || c.openalex) {
      acts.push(el('button', {
        type: 'button', class: 'btn btn-sm btn-text',
        title: 'Inspect what this paper cites and what cites it',
        text: 'Explore lineage',
        onclick: () => loadLineage({
          nid: c.in_library || '',
          doi: c.doi || '',
          arxiv: c.arxiv || '',
          s2_id: c.s2_id || '',
          openalex: c.openalex || '',
          title: c.title || '',
        }),
      }));
    }
    if (c.in_library) {
      acts.push(el('button', {
        type: 'button', class: 'btn btn-sm', text: 'Open',
        onclick: () => { close(); rb() && rb().openNote && rb().openNote(c.in_library, { center: true }); },
      }));
    } else {
      acts.push(el('button', {
        type: 'button', class: 'btn btn-sm', text: 'Add',
        onclick: (e) => { e.currentTarget.disabled = true; addCandidate(c, linkTo); },
      }));
    }

    const cardKids = [
      el('div', { class: 'rx-card-top' },
        el('div', { class: 'rx-card-main' },
          el('div', { class: 'rx-card-title', text: c.title || 'Untitled paper' }),
          el('div', { class: 'rx-card-meta' }, meta)),
        el('div', { class: 'rx-acts' }, acts)),
    ];

    if (Array.isArray(c.cited_by_library) && c.cited_by_library.length) {
      cardKids.push(el('div', { class: 'rx-citers' },
        el('span', { text: 'Cited by:' }),
        ...c.cited_by_library.slice(0, 6).map((p) => el('button', {
          type: 'button', class: 'rx-citer', title: p.title, text: trunc(p.title, 42),
          onclick: () => { close(); rb() && rb().openNote && rb().openNote(p.id, { center: true }); },
        })),
        c.cited_by_library.length > 6 ? el('span', { text: `+${c.cited_by_library.length - 6} more` }) : null));
    }

    if (ctx) {
      if (ctx.loading) {
        cardKids.push(el('div', { class: 'rx-ctx', text: 'Searching the PDF for citation context…' }));
      } else if (ctx.err) {
        cardKids.push(el('div', { class: 'rx-ctx', text: `Couldn't read citation context: ${ctx.err}` }));
      } else if (!ctx.has_text) {
        cardKids.push(el('div', { class: 'rx-ctx', text: 'No PDF text is stored for this paper yet. Attach the PDF to see where this reference is cited.' }));
      } else if (!(ctx.hits || []).length) {
        cardKids.push(el('div', { class: 'rx-ctx', text: 'No in-text mention matched automatically in the PDF body.' }));
      } else {
        cardKids.push(el('div', { class: 'rx-ctx' }, ...ctx.hits.map((h) => el('div', { class: 'rx-ctx-row' },
          el('a', {
            class: 'rx-ctx-pg', href: `/viewer/${encodeURIComponent(ctx.pdf)}#page=${h.page}`,
            target: '_blank', rel: 'noopener', text: `p. ${h.page}`,
          }),
          el('span', { text: h.snippet })))));
      }
    }
    return el('div', { class: 'rx-card' }, ...cardKids);
  }

  function renderFoundations() {
    const out = [];
    const d = state.foundData;
    const regions = (d && d.regions) || [];
    const sel = el('select', { class: 'rx-select', 'aria-label': 'Scope', onchange: (e) => loadFoundations(e.target.value) },
      el('option', { value: '', text: 'Whole library', selected: !state.region }),
      ...regions.map((r) => el('option', { value: r.slug, text: `${r.name} (${r.count})`, selected: state.region === r.slug })));
    out.push(el('div', { class: 'rx-bar' },
      sel,
      el('button', { type: 'button', class: 'btn btn-sm btn-text', text: 'Refresh', onclick: () => loadFoundations(state.region) }),
      d ? el('span', { class: 'rx-sub', text: `Scanned ${d.scanned} of ${d.total_papers} papers with identifiers.` }) : null));

    if (state.foundBusy) {
      out.push(el('div', { class: 'rx-empty', text: 'Scanning references across your papers…' }));
      return out;
    }
    if (state.foundErr) {
      out.push(el('div', { class: 'rx-empty', text: `Couldn't scan foundations: ${state.foundErr}` }));
      return out;
    }
    if (!d) return out;

    const missing = d.missing || [];
    if (!missing.length) {
      out.push(el('div', { class: 'rx-empty', text: 'No external references found for this scope yet. Make sure your papers have DOIs or arXiv IDs.' }));
    } else {
      out.push(el('div', { class: 'rx-list' }, ...missing.map((c) => renderCard(c))));
    }

    if ((d.in_library || []).length) {
      out.push(el('details', { class: 'rx-fold' },
        el('summary', { text: `Foundations already in your library (${d.in_library.length})` }),
        el('div', { class: 'rx-list' }, ...d.in_library.map((c) => renderCard(c)))));
    }
    return out;
  }

  function renderLineage() {
    const out = [];
    if (state.trail.length) {
      const crumbs = [];
      state.trail.forEach((step, idx) => {
        if (idx > 0) crumbs.push(el('span', { text: '›' }));
        const isCur = idx === state.trail.length - 1;
        const label = (step.data && step.data.paper && step.data.paper.title) || step.seed.title || step.seed.doi || 'Paper';
        crumbs.push(el('button', {
          type: 'button',
          class: 'rx-crumb' + (isCur ? ' cur' : ''),
          title: label,
          text: trunc(label, 38),
          onclick: isCur ? null : () => { state.trail = state.trail.slice(0, idx + 1); render(); },
        }));
      });
      out.push(el('div', { class: 'rx-crumbs' }, ...crumbs));
    }

    if (state.linBusy) {
      out.push(el('div', { class: 'rx-empty', text: 'Loading references and citing papers…' }));
      return out;
    }
    if (state.linErr) {
      out.push(el('div', { class: 'rx-empty', text: `Couldn't load lineage: ${state.linErr}` }));
      return out;
    }
    const cur = state.trail[state.trail.length - 1];
    if (!cur) {
      const papers = allNodes()
        .filter((n) => n.type === 'paper')
        .sort((a, b) => (a.title || '').localeCompare(b.title || ''));
      if (papers.length) {
        const picker = el('select', {
          class: 'rx-select', 'aria-label': 'Pick a paper to trace',
          onchange: (e) => {
            const p = papers.find((x) => x.id === e.target.value);
            if (p) loadLineage({ nid: p.id, title: p.title }, { reset: true });
          },
        }, el('option', { value: '', text: 'Choose a paper from your library…' }),
          ...papers.map((p) => el('option', { value: p.id, text: `${trunc(p.title || p.id, 72)}${p.year ? ` (${p.year})` : ''}` })));
        out.push(el('div', { class: 'rx-bar' }, el('span', { class: 'rx-muted', text: 'Start from a paper:' }), picker));
      }
      out.push(el('div', { class: 'rx-empty', text: 'Pick a paper above, or click "Explore lineage" on any foundation to trace its roots and follow-on work.' }));
      return out;
    }

    const d = cur.data;
    const refs = d.references || [];
    const cites = d.citations || [];
    const dirBar = el('div', { class: 'rx-bar' },
      el('div', { class: 'rx-chips' },
        el('button', {
          type: 'button', class: 'rx-chip' + (state.dir === 'references' ? ' on' : ''),
          text: `← Roots (${refs.length})`,
          onclick: () => { state.dir = 'references'; render(); },
        }),
        el('button', {
          type: 'button', class: 'rx-chip' + (state.dir === 'citations' ? ' on' : ''),
          text: `Built on this (${cites.length}) →`,
          onclick: () => { state.dir = 'citations'; render(); },
        })),
      el('div', { class: 'rx-chips', style: 'margin-left:auto' },
        ...[['all', 'All'], ['missing', 'Not in library'], ['in_library', 'In library'], ['impact', 'High impact'], ['recent', 'Recent']].map(([k, lbl]) =>
          el('button', {
            type: 'button', class: 'rx-chip' + (state.filter === k ? ' on' : ''), text: lbl,
            onclick: () => { state.filter = k; render(); },
          }))));
    out.push(dirBar);

    let items = (state.dir === 'references' ? refs : cites).slice();
    if (state.filter === 'missing') items = items.filter((x) => !x.in_library);
    else if (state.filter === 'in_library') items = items.filter((x) => !!x.in_library);
    else if (state.filter === 'impact') items.sort((a, b) => (b.citationCount || 0) - (a.citationCount || 0));
    else if (state.filter === 'recent') items.sort((a, b) => (b.year || 0) - (a.year || 0));

    const ctxNid = state.dir === 'references' && d.in_library ? d.in_library : '';
    if (!items.length) {
      out.push(el('div', { class: 'rx-empty', text: 'No papers match this filter.' }));
    } else {
      out.push(el('div', { class: 'rx-list' }, ...items.map((c) => renderCard(c, { linkTo: d.in_library || '', contextNid: ctxNid }))));
    }
    return out;
  }

  function renderPicker() {
    const curNode = rb() && rb().S && rb().S.cur;
    const allPapers = allNodes().filter((n) => n.type === 'paper');
    const q = (state.pickQuery || '').trim().toLowerCase();
    let papers = q
      ? allPapers.filter((p) => (p.title || '').toLowerCase().includes(q)
          || (Array.isArray(p.authors) ? p.authors.join(' ') : String(p.authors || '')).toLowerCase().includes(q)
          || String(p.year || '').includes(q))
      : allPapers.slice();
    papers.sort((a, b) => {
      if (curNode && a.id === curNode.id) return -1;
      if (curNode && b.id === curNode.id) return 1;
      return (a.title || '').localeCompare(b.title || '');
    });

    const paperList = el('div', { class: 'rx-pick-list' });
    const fillPapers = (items) => {
      if (!items.length) {
        paperList.replaceChildren(el('div', { class: 'rx-empty',
          text: allPapers.length ? 'No matching papers.' : 'No papers with a DOI or arXiv ID in your library yet.' }));
        return;
      }
      paperList.replaceChildren(...items.slice(0, 80).map((p) => {
        const isCur = curNode && p.id === curNode.id;
        return el('button', {
          type: 'button', class: 'rx-pick-item', title: p.title || p.id,
          onclick: () => loadLineage({ nid: p.id, title: p.title }, { reset: true }),
        },
          el('span', { class: 'rx-pick-item-t', text: p.title || p.id }),
          el('span', { class: 'rx-pick-item-m', text: isCur ? 'Open now' : (p.year ? String(p.year) : '') }));
      }));
    };
    fillPapers(papers);

    const searchIn = el('input', {
      type: 'search', class: 'rx-pick-search', placeholder: 'Filter your papers…',
      'aria-label': 'Filter papers', value: state.pickQuery,
      oninput: (e) => {
        state.pickQuery = e.target.value;
        const term = state.pickQuery.trim().toLowerCase();
        const filtered = term
          ? allPapers.filter((p) => (p.title || '').toLowerCase().includes(term)
              || (Array.isArray(p.authors) ? p.authors.join(' ') : String(p.authors || '')).toLowerCase().includes(term)
              || String(p.year || '').includes(term))
          : allPapers.slice();
        filtered.sort((a, b) => {
          if (curNode && a.id === curNode.id) return -1;
          if (curNode && b.id === curNode.id) return 1;
          return (a.title || '').localeCompare(b.title || '');
        });
        fillPapers(filtered);
      },
    });

    const paperCard = el('div', { class: 'rx-pick-card' },
      el('h3', { class: 'rx-pick-h', text: 'Pick a paper' }),
      el('p', { class: 'rx-pick-sub', text: 'See every paper it cites, why it cited each one, and what built on it.' }),
      searchIn,
      paperList);

    const activeRegion = (rb() && rb().views && rb().views.filter && rb().views.filter.topic) || '';
    const regs = (state.regions || []).filter((r) => (r.count || 0) > 0);
    const regionItems = [
      el('button', {
        type: 'button', class: 'rx-pick-item',
        onclick: () => loadFoundations(''),
      },
        el('span', { class: 'rx-pick-item-t', text: 'Whole library' }),
        el('span', { class: 'rx-pick-item-m', text: `${allPapers.length} paper${allPapers.length === 1 ? '' : 's'}` })),
      ...regs.map((r) => el('button', {
        type: 'button', class: 'rx-pick-item',
        onclick: () => loadFoundations(r.slug),
      },
        el('span', { class: 'rx-pick-item-t', text: r.name }),
        el('span', { class: 'rx-pick-item-m', text: activeRegion === r.slug ? `${r.count} · active` : String(r.count) }))),
    ];

    const regionCard = el('div', { class: 'rx-pick-card' },
      el('h3', { class: 'rx-pick-h', text: 'Pick a region' }),
      el('p', { class: 'rx-pick-sub', text: 'Find the foundational external papers cited most often across a region or your whole library.' }),
      el('div', { class: 'rx-pick-list' }, ...regionItems));

    return [el('div', { class: 'rx-pick-grid' }, paperCard, regionCard)];
  }

  function render() {
    if (!ov) return;
    const head = el('div', { class: 'rx-head' },
      el('div', {},
        el('h2', { class: 'rx-title', text: 'Reference Explorer' }),
        el('div', { class: 'rx-sub', text: 'Find foundational papers your library cites most, see why a paper cited them, and trace backward or forward.' })),
      el('div', { class: 'rx-tabs', role: 'tablist' },
        el('button', {
          type: 'button', role: 'tab', class: 'rx-tab' + (state.tab === 'pick' ? ' on' : ''),
          text: 'Choose',
          onclick: () => { state.tab = 'pick'; render(); ensureRegions().then(() => { if (ov && state.tab === 'pick') render(); }); },
        }),
        el('button', {
          type: 'button', role: 'tab', class: 'rx-tab' + (state.tab === 'foundations' ? ' on' : ''),
          text: 'Missing foundations',
          onclick: () => { state.tab = 'foundations'; if (!state.foundData) loadFoundations(state.region); else render(); },
        }),
        el('button', {
          type: 'button', role: 'tab', class: 'rx-tab' + (state.tab === 'lineage' ? ' on' : ''),
          text: 'Lineage',
          onclick: () => {
            state.tab = 'lineage';
            const cur = rb() && rb().S && rb().S.cur;
            if (!state.trail.length && cur && cur.type === 'paper' && (cur.doi || cur.arxiv || cur.s2_id)) {
              loadLineage({ nid: cur.id, title: cur.title }, { reset: true });
            } else {
              render();
            }
          },
        })),
      el('button', { type: 'button', class: 'btn btn-sm btn-text', text: 'Close', onclick: close }));

    const body = state.tab === 'pick' ? renderPicker()
      : state.tab === 'foundations' ? renderFoundations()
      : renderLineage();
    ov.replaceChildren(el('div', { class: 'rx-wrap' }, head, ...body));
  }

  function openPicker() {
    ensureOpen();
    state.tab = 'pick';
    state.pickQuery = '';
    render();
    ensureRegions().then(() => { if (ov && state.tab === 'pick') render(); });
  }

  function openFoundations(regionSlug = '') {
    ensureOpen();
    loadFoundations(regionSlug);
  }

  function openLineage(seed) {
    ensureOpen();
    loadLineage(seed, { reset: true });
  }

  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && ov) { e.stopPropagation(); close(); } });
  // the picker lists the library's papers: opened before the library has loaded (or while a paper is being added),
  // it is drawn again when the papers come, unless you are typing in its filter
  window.addEventListener('rb:graph', () => { if (ov && state.tab === 'pick' && !state.pickQuery) render(); });
  const cmd = C();
  if (cmd && cmd.layer) cmd.layer({ id: 'ref-explorer', order: 65, isOpen: () => !!ov, close });
  if (cmd && cmd.register) {
    cmd.register({
      id: 'references.foundations', title: 'Reference Explorer: Missing foundations', group: 'Research',
      description: 'Find the foundational external papers cited most across a region or your whole library.',
      aliases: ['references', 'foundations', 'citations', 'explorer', 'missing papers', 'lineage'],
      run: () => openFoundations(''),
    });
    cmd.register({
      id: 'references.lineage', title: 'Explore references for open paper', group: 'Research',
      description: 'Trace backward references, in-paper citation context, and forward citations for the open paper.',
      aliases: ['lineage', 'why cited', 'roots', 'cited by'],
      when: () => !!(rb() && rb().S && rb().S.cur && (rb().S.cur.doi || rb().S.cur.arxiv || rb().S.cur.s2_id)),
      run: () => {
        const cur = rb().S.cur;
        openLineage({ nid: cur.id, title: cur.title });
      },
    });
  }

  const topBtn = el('button', {
    id: 'btn-references', class: 'btn btn-text', type: 'button',
    title: 'Find references: pick a paper or region to trace citations and missing foundations',
    text: 'Find references',
    onclick: () => openPicker(),
  });
  const anchor = document.querySelector('#btn-finder') || document.querySelector('#btn-questions') || document.querySelector('#btn-topics');
  if (anchor) anchor.after(topBtn);
  else {
    const fallback = document.querySelector('#btn-review') || document.querySelector('#btn-chat');
    if (fallback) fallback.before(topBtn);
  }
  if (cmd && cmd.tooltip) cmd.tooltip(topBtn, 'references.foundations', 'Pick a paper or region to explore references');

  window.__rbRefExplorer = { openPicker, openFoundations, openLineage, close };
})();
