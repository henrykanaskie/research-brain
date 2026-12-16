/* research_brain: the look of everything the app makes from an AI's blocks (window.RBLooks).
 *
 * One app-owned style for charts, diagrams, mermaid, interactive pages, slides and Python plots, the same whichever
 * AI wrote them (app/looks.py has the list and the chat phrases):
 *
 *   Presentation  clean and professional: restrained colour, flat shapes, no glows, gradients or decorative icons
 *                 (the default)
 *   Paper         journal-like: white, thin rules, colour-blind-safe colours, serif text in pages
 *   Minimal       no chrome: no axis lines, ticks or gridlines, light type, grey hairline diagrams
 *   Expressive    the earlier, livelier look: tinted cards, shadows, icons, gradient washes
 *
 * The journal a figure is for (a venue and a column: AIAA, AGU, Nature, Science, IEEE or none) is kept here too, beside
 * the look and picked in the same places (Settings > Creations, Style under a chart or diagram, Edit figure's Size).
 * Figures are then drawn at the column's true width, with no text under the venue's smallest and no taller than
 * it allows, and saved at 600 DPI at that size (static/figures.js VENUES has the numbers and does the work). It
 * is kept in this browser's storage, as the look is ("rb.figTarget"); the server's settings have no place for it.
 *
 * The series' colours are the same in every look (static/figures.js PAL: one tested colour-blind-safe palette).
 *
 * The project style: one record for the whole library (a library is one body of work: its figures and decks come
 * from chats that range over all its regions, so nothing smaller owns a figure): the look, the journal and the
 * slide theme of new decks, kept with the library ("projStyle" in its state/ui.json, PUT /api/ui-state) so it is
 * the same on every device. Locked, it is the look and the journal everywhere here (current(), target()), the theme
 * of new decks and what the AI is told (app/looks.py project()); a figure with a style of its own keeps it and
 * says "Differs from the project style", with one click to follow the project. Unlocked, the record is kept and
 * nothing is enforced: each device's default and each figure's own choice, as before.
 *
 * Where it is set:
 *   Settings > Creations       the default for everything (PUT /api/settings {look})
 *   Style, under a creation    that one only, kept in its block: "rbStyle": {"look"} in a chart or diagram (with
 *                              the Edit figure style, static/figedit.js), a "%% rbStyle" line in mermaid, a comment
 *                              in a page, "look" in a slides outline. "Use for everything" makes it the default.
 *   Saying so in the chat      "make it look more professional", "paper style from now on": POST /api/looks/detect
 *                              (no AI), and the last answer's creations (or the default) restyle in place.
 *
 * Diagrams in Paper and Minimal also get the scientific anatomy (static/figures.js SCI: journal practice for
 * schematics); Presentation and Expressive keep the coloured one (tinted cards, a colour for each group). What each look does: figures get a base style the Edit figure style builds on (drawStyle: a figure's own edits
 * win over it), pages get CSS after the page kit (pageCSS), Python plots get matplotlib settings (mplLook), slides a
 * theme within the look (the server: app/slides_design.py theme_for).
 */
(() => {
  'use strict';
  const IDS = ['presentation', 'paper', 'minimal', 'expressive'];
  const DEFAULT = 'presentation';
  const LOOKS = {
    presentation: { name: 'Presentation', about: 'For a talk: large type, a bold key line, light gridlines',
      fig: { flat: true, icons: false, radius: 6, emph: 'quiet' } },
    paper: { name: 'Paper', about: 'Journal figure: column width, small type, ticks out, thin lines',
      fig: { flat: true, icons: false, radius: 0, emph: 'quiet', palette: 'print', grid: 'none', frame: 'L', fillMode: 'outline', anatomy: 'paper' } },
    minimal: { name: 'Minimal', about: 'No chrome: no axis lines or gridlines, light type',
      fig: { flat: true, icons: false, radius: 0, emph: 'quiet', palette: 'accent', ramp: 'greys', grid: 'none', fillMode: 'outline', anatomy: 'minimal' } },
    expressive: { name: 'Expressive', about: 'Bold colour, heavy type, gradients and rounded shapes', fig: {} },
  };
  const valid = (x) => (IDS.includes(x) ? x : null);
  const say = (msg, kind = 'ok') => { const rb = window.__rb; if (rb && rb.toast) rb.toast(msg, kind); };

  // ------------------------------------------------------------------ the default look (Settings > Creations)
  let cur = (() => { try { return valid(JSON.parse(localStorage.getItem('rb.look') || 'null')); } catch { return null; } })() || DEFAULT;
  const changed = () => { try { window.dispatchEvent(new CustomEvent('rb:look-changed', { detail: { look: current() } })); } catch { /* old browser */ } };
  function remember(l) { try { localStorage.setItem('rb.look', JSON.stringify(l)); } catch { /* private window */ } }
  // the saved choice (another window or device may have changed it): a redraw only if it differs from the cached one
  fetch('/api/settings').then((r) => (r.ok ? r.json() : null)).then((d) => {
    const l = d && valid(d.look);
    if (l && l !== cur) { cur = l; remember(l); changed(); }
  }).catch(() => {});
  /** The look in force: the project's when one is locked for this library, else this device's default. */
  const current = () => { const p = locked(); return p ? p.look : cur; };

  // ------------------------------------------------------------------ the project style (one for the library)
  // the built-in slide themes (app/slides_design.py THEMES; tests/test_looks.py keeps the two lists the same)
  const THEMES = { lab: 'Lab', conference: 'Conference', minimal: 'Minimal', paper: 'Paper', blueprint: 'Blueprint', nature: 'Nature', gradient: 'Gradient', chalk: 'Chalk' };
  const hasOwn = (o, k) => typeof k === 'string' && Object.prototype.hasOwnProperty.call(o, k);
  const cleanProject = (x) => {
    if (!x || typeof x !== 'object' || !valid(x.look)) return null;
    const t = x.target && typeof x.target === 'object' && typeof x.target.venue === 'string' && typeof x.target.col === 'string'
      ? { venue: x.target.venue.slice(0, 20), col: x.target.col.slice(0, 20) } : null;
    return { look: x.look, target: t, theme: hasOwn(THEMES, x.theme) ? x.theme : null, locked: x.locked === true };
  };
  let proj = (() => { try { return cleanProject(JSON.parse(localStorage.getItem('rb.projStyle') || 'null')); } catch { return null; } })();
  /** The project style as kept: { look, target, theme, locked }, or null when none was ever set. */
  const project = () => (proj ? { ...proj, target: proj.target ? { ...proj.target } : null } : null);
  const locked = () => (proj && proj.locked ? proj : null);
  const projectChanged = () => {
    try { window.dispatchEvent(new CustomEvent('rb:project-style-changed', { detail: { project: project() } })); } catch { /* old browser */ }
    try { window.dispatchEvent(new CustomEvent('rb:target-changed', { detail: { target: target() } })); } catch { /* old browser */ }
    changed();
  };
  const keepProject = () => { try { if (proj) localStorage.setItem('rb.projStyle', JSON.stringify(proj)); else localStorage.removeItem('rb.projStyle'); } catch { /* private window: for this session */ } };
  /** Keeps the project style here and in the library (before anything is drawn again: the server picks a deck's
   *  theme from it), then draws everything again. */
  async function setProject(next) {
    next = cleanProject(next);
    if (!next || JSON.stringify(next) === JSON.stringify(proj)) return !!next;
    proj = next; keepProject();
    try { const sent = proj, r = await fetch('/api/ui-state', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ state: { projStyle: sent } }) }); if (r.ok) libraryHas(sent); }
    catch { /* offline: it is kept here, and sent with the rest of this browser's state (static/settings.js) */ }
    projectChanged();
    return true;
  }
  // What the library is known to hold, said to the mirror of this browser's state (static/settings.js). The mirror
  // sends what differs from what it last saw there, and it saw the style of when the page opened: three seconds
  // after a change made here, or after one taken from the library, it sent this window's style once more, and a
  // change another window had saved in between was put back to the old one.
  const libraryHas = (p) => { try { window.dispatchEvent(new CustomEvent('rb:ui-state-known', { detail: { key: 'projStyle', value: p } })); } catch { /* old browser */ } };
  // the library's copy (another device may have locked, changed or unlocked it): at the start and when the window
  // comes back. A library with none keeps this browser's (and is given it).
  let pulling = false;
  function pullProject() {
    if (pulling) return;
    pulling = true;
    fetch('/api/ui-state').then((r) => (r.ok ? r.json() : null)).then((d) => {
      if (!d || !d.state) return;
      const theirs = cleanProject(d.state.projStyle);
      if (!theirs) {
        const ours = proj;
        if (ours) fetch('/api/ui-state', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ state: { projStyle: ours } }) }).then((r) => { if (r.ok) libraryHas(ours); }).catch(() => {});
        return;
      }
      libraryHas(theirs);
      if (JSON.stringify(theirs) !== JSON.stringify(proj)) { proj = theirs; keepProject(); projectChanged(); }
    }).catch(() => {}).finally(() => { pulling = false; });
  }
  pullProject();
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') pullProject(); });
  /** "Paper style, Nature 1 column (89 mm), Nature slides": the project style in words. */
  function projectText(p) {
    p = p || proj;
    if (!p) return '';
    const P = FG(), T = validTarget(p.target);
    return [`${LOOKS[p.look].name} style`, T && P ? `${P.VENUES[T.venue].name} ${P.COL_NAMES[T.col]} (${P.VENUES[T.venue].says[T.col]})` : 'no journal',
      p.theme ? `${THEMES[p.theme]} slides` : 'slide theme chosen by the style'].join(', ');
  }
  /** Locks a style for the project: this look (or the one in force), the journal chosen and the slide theme. */
  const useForProject = (look) => setProject({ look: valid(look) || current(), target: target(), theme: proj ? proj.theme : null, locked: true });
  /** Unlocks it: the record stays (one click locks it again), and nothing is enforced. */
  const unlockProject = () => (proj ? setProject({ ...proj, locked: false }) : Promise.resolve(false));
  /** The slide theme of the project's new decks (a built-in theme's key, or null: chosen by the style). */
  const setProjectTheme = (theme) => setProject({ ...(proj || { look: current(), target: target(), locked: false }), theme: hasOwn(THEMES, theme) ? theme : null });
  // what in a figure's own style (Edit figure, Style) departs from the project's: its look, type, colours, lines,
  // frame and size. Its words, legend, direction and markers are the figure's content and stay.
  const STYLE_KEYS = ['look', 'font', 'labelPt', 'titlePt', 'headPt', 'fk', 'ink', 'bg', 'bgAlpha', 'palette', 'ramp', 'colors', 'lineW', 'lineK',
    'markerSize', 'opacity', 'grid', 'frame', 'size', 'dpi', 'fillMode', 'flat', 'icons', 'radius', 'emph'];
  /** True when a project style is locked and this figure's own style (an "rbStyle") departs from it. */
  function differs(st) {
    const p = locked();
    if (!p || !st || typeof st !== 'object') return false;
    return STYLE_KEYS.some((k) => st[k] !== undefined && (k !== 'look' || st.look !== p.look));
  }
  /** The figure's own style with what departs from the project's taken out (null when nothing is left). */
  function projectOnly(st) {
    const o = { ...(st || {}) };
    for (const k of STYLE_KEYS) delete o[k];
    return Object.keys(o).length ? o : null;
  }

  // ------------------------------------------------------------------ the journal figures are for
  const FG = () => window.RBFigures || null;
  const NO_TARGET = { venue: 'none', col: 'single' };
  const validTarget = (x) => {
    const P = FG();
    if (!x || typeof x !== 'object' || !P || !P.VENUE_IDS.includes(x.venue) || x.venue === 'none') return null;
    return { venue: x.venue, col: Object.prototype.hasOwnProperty.call(P.VENUES[x.venue].cols, x.col) ? x.col : 'single' };
  };
  let tgt = null, tgtRead = false;
  /** The journal target in the settings: { venue, col }, or null for none. */
  function target() {
    const p = locked();
    if (p) return validTarget(p.target);
    if (!tgtRead) { tgtRead = true; try { tgt = validTarget(JSON.parse(localStorage.getItem('rb.figTarget') || 'null')); } catch { tgt = null; } }
    return tgt;
  }
  /** Sets it ({ venue, col }; "none" or null clears it) and draws the figures again. */
  function setTarget(x) {
    const next = validTarget(x), was = target();
    if (JSON.stringify(next) === JSON.stringify(was)) return true;
    if (locked()) { setProject({ ...proj, target: next }); return true; }  // a locked project: its journal, for the whole project
    tgt = next;
    try { if (next) localStorage.setItem('rb.figTarget', JSON.stringify(next)); else localStorage.removeItem('rb.figTarget'); } catch { /* private window: for this session */ }
    try { window.dispatchEvent(new CustomEvent('rb:target-changed', { detail: { target: next } })); } catch { /* old browser */ }
    changed();
    return true;
  }
  /** What the target is, in words: "Nature, 1 column (89 mm): text from 5 pt, up to 170 mm tall, 600 DPI". */
  function targetText(x) {
    const P = FG(), T = P && x ? P.venueTarget(x.venue, x.col) : null;
    if (!T) return 'No journal: figures fit where they are shown';
    return `${T.name} (${P.VENUES[T.venue].says[T.col]}): text from ${T.minPt} pt, up to ${T.maxHmm} mm tall, ${T.dpi} DPI`;
  }
  /** The control that picks it: a venue and a column (the same one in Settings, Style and Edit figure). */
  function targetControl(onChange) {
    const P = FG();
    const wrap = el('span', { class: 'lk-target' });
    if (!P) return wrap;
    const venue = el('select', { 'aria-label': 'Journal', 'data-name': 'venue' });
    const col = el('select', { 'aria-label': 'Column', 'data-name': 'column' });
    const fill = () => {
      const now = target() || NO_TARGET;
      venue.replaceChildren(...P.VENUE_IDS.map((id) => el('option', { value: id, text: id === 'none' ? 'No journal' : P.VENUES[id].name, selected: id === now.venue })));
      const cols = Object.keys(P.VENUES[now.venue].cols || {});
      col.replaceChildren(...cols.map((c) => el('option', { value: c, text: `${P.COL_NAMES[c]} (${P.VENUES[now.venue].says[c]})`, selected: c === now.col })));
      col.hidden = !cols.length;
      venue.value = now.venue; if (cols.length) col.value = now.col;
      wrap.title = targetText(target());
    };
    const pick = () => { setTarget({ venue: venue.value, col: col.value }); fill(); if (onChange) onChange(target()); };
    venue.addEventListener('change', pick); col.addEventListener('change', pick);
    for (const s of [venue, col]) for (const ev of ['mousedown', 'click', 'keydown']) s.addEventListener(ev, (e) => e.stopPropagation());
    wrap.append(venue, col);
    fill();
    const sync = () => { if (wrap.isConnected) fill(); else window.removeEventListener('rb:target-changed', sync); };
    window.addEventListener('rb:target-changed', sync);
    return wrap;
  }
  async function setDefault(l) {
    l = valid(l);
    if (!l) return false;
    if (locked()) return setProject({ ...proj, look: l });  // a locked project: its look, for the whole project
    try {
      const r = await fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ look: l }) });
      if (!r.ok) throw new Error('not saved');
    } catch { say('The style could not be saved.', 'error'); return false; }
    cur = l; remember(l); changed();
    return true;
  }

  // ------------------------------------------------------------------ a creation's own look, kept in its block
  const FE = () => window.RBFigEdit || null;
  const FIGS = new Set(['chart', 'diagram', 'mermaid', 'svg']);
  const PAGE_NOTE = /<!--\s*rbStyle\s+(\{[\s\S]*?\})\s*-->/;
  const parse = (s) => { try { return JSON.parse(s); } catch { return null; } };
  const isObj = (x) => x && typeof x === 'object' && !Array.isArray(x);
  const jsonOf = (src) => { const P = window.RBFigures; try { return P ? P.parseJSON(src, 'block') : JSON.parse(src); } catch { return null; } };
  /** The look kept in a block, or null (it follows the default). */
  function ownLook(lang, src) {
    src = String(src || '');
    if (FIGS.has(lang)) { const st = FE() ? FE().styleIn(lang === 'mermaid' ? src : src, lang === 'mermaid' ? 'mermaid' : undefined) : null; return st ? valid(st.look) : null; }
    if (lang === 'page') {
      const m = PAGE_NOTE.exec(src);
      if (m) { const o = parse(m[1]); return o ? valid(o.look) : null; }
      if (/^\s*\{/.test(src) && src.includes('rbStyle')) { const o = jsonOf(src); return isObj(o) && isObj(o.rbStyle) ? valid(o.rbStyle.look) : null; }
      return null;
    }
    if (lang === 'slides') {
      if (!/"(look|rbStyle)"/.test(src)) return null;
      const o = jsonOf(src);
      return isObj(o) ? valid(o.look) || (isObj(o.rbStyle) ? valid(o.rbStyle.look) : null) : null;
    }
    return null;
  }
  const lookOf = (lang, src) => ownLook(lang, src) || current();
  /** The block's text with this look kept in it (null: it follows the default again). */
  function withLook(lang, src, look) {
    src = String(src || '');
    look = valid(look);
    if (FIGS.has(lang)) {
      const F = FE();
      if (!F) return src;
      const ml = lang === 'mermaid' ? 'mermaid' : undefined;
      const st = { ...(F.styleIn(src, ml) || {}) };
      delete st.look;
      if (look) st.look = look;
      return F.withStyle(lang, src, Object.keys(st).length ? st : null);
    }
    if (lang === 'page') {
      if (/^\s*\{/.test(src)) {  // a page spec (JSON)
        const o = jsonOf(src);
        if (!isObj(o)) return src;
        const rs = { ...(isObj(o.rbStyle) ? o.rbStyle : {}) };
        delete rs.look;
        if (look) rs.look = look;
        delete o.rbStyle;
        if (Object.keys(rs).length) o.rbStyle = rs;
        return JSON.stringify(o, null, src.includes('\n') ? 2 : 0);
      }
      const bare = src.replace(/\s*<!--\s*rbStyle\s+\{[\s\S]*?\}\s*-->/, '');
      if (!look) return bare;
      const note = `<!-- rbStyle ${JSON.stringify({ look })} -->`;
      const i = bare.search(/<\/html\s*>/i);
      return i < 0 ? bare + '\n' + note : bare.slice(0, i) + note + '\n' + bare.slice(i);
    }
    if (lang === 'slides') {
      const o = jsonOf(src);
      if (!isObj(o)) return src;
      delete o.look;
      if (isObj(o.rbStyle)) { delete o.rbStyle.look; if (!Object.keys(o.rbStyle).length) delete o.rbStyle; }
      if (look) o.look = look;
      return JSON.stringify(o, null, src.includes('\n') ? 2 : 0);
    }
    return src;
  }

  // ------------------------------------------------------------------ what each look does
  /** A figure's style for drawing: its look's base, then its own edits (Edit figure) over it; null when neither
   *  changes anything (Expressive with no edits draws as before). */
  function drawStyle(own) {
    const l = (own && valid(own.look)) || current();
    const base = LOOKS[l].fig;
    if (!own && !Object.keys(base).length) return null;
    const st = { ...base, ...(own || {}) };
    if (base.palette && own && own.palette === undefined && own.colors) st.palette = base.palette;
    st.look = l;
    return st;
  }
  /** CSS put after the page kit (and after the page's own styles) in a page's sealed frame: unmistakable look tokens. */
  function pageCSS(l) {
    l = valid(l) || current();
    if (l === 'expressive') {
      return ':root{--kit-r:14px;--kit-r-sm:10px;--kit-r-lg:16px;--kit-accent:#5B4CE6;--kit-bg:#F6F4FF;--kit-card:#FFFFFF;--kit-surface:#EFEBFD;--kit-rule:#DCD6F7;--kit-shadow:0 10px 28px -12px rgba(55,40,140,.22)}'
        + ':root[data-kit-dark],:root:where(.dark){--kit-bg:#151324;--kit-card:#1E1A33;--kit-surface:#272242;--kit-rule:#37305C;--kit-accent:#9B8CFF}'
        + 'html,body{background:var(--kit-bg)!important;font-family:"Avenir Next",Avenir,"Segoe UI",system-ui,sans-serif}'
        + 'h1,h2,h3{font-weight:800;letter-spacing:-.02em}'
        + '.card,.stat,rb-stat,.figure,.chart,.panel{border-radius:14px!important;box-shadow:var(--kit-shadow)!important;border-color:var(--kit-rule)!important}'
        + 'button,.btn{border-radius:10px}';
    }
    const plain = ':root{--kit-shadow:none;--kit-shadow-lg:0 1px 2px rgba(15,20,25,.10);--kit-ease:ease}'
      // the hero is a plain heading block, the kicker a quiet label (no gradient wash, no tracked capitals)
      + '.hero{background:none!important;background-image:none!important;border:0;border-bottom:1px solid var(--kit-rule);border-radius:0!important;padding:0 0 var(--s4)!important;box-shadow:none!important}'
      + '.kicker,.eyebrow{text-transform:none!important;letter-spacing:0!important;font-weight:500!important;font-size:13px!important;color:var(--kit-muted)!important}'
      + 'h1{font-weight:650;letter-spacing:-.01em}'
      + '.card,.stat,rb-stat,.figure,.chart{box-shadow:none!important;animation:none!important}'
      + '.card:hover,.stat:hover,rb-stat:hover{transform:none!important;box-shadow:none!important}'
      + '*,*::before,*::after{text-shadow:none!important}'
      + 'body{background-image:none!important}'
      + '[class*="glow"],[class*="neon"]{box-shadow:none!important;filter:none!important}'
      + 'button,.btn{border-radius:6px}';
    const tok = {
      presentation: ':root{--kit-r:10px;--kit-r-sm:6px;--kit-r-lg:12px;--kit-accent:#215CBE;--kit-bg:#FAFBF9;--kit-card:#FFFFFF;--kit-rule:#D9DDD7}'
        + ':root[data-kit-dark],:root:where(.dark){--kit-bg:#14181E;--kit-card:#1B212A;--kit-rule:#2D3644;--kit-accent:#6CA0F2}'
        + 'html,body{background:var(--kit-bg)!important;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}'
        + '.card,.stat,rb-stat,.figure,.chart,.panel{border-radius:10px!important;border-color:var(--kit-rule)!important}',
      paper: ':root{--kit-r:2px;--kit-r-sm:2px;--kit-r-lg:2px;--kit-bg:#FFFFFF;--kit-fg:#111111;--kit-card:#FFFFFF;--kit-surface:#F7F7F7;--kit-surface-2:#EFEFEF;--kit-rule:#BDBDBD;'
        + '--kit-tint:#F4F4F4;--kit-accent:#1F4E79;--kit-font:"Iowan Old Style","Palatino Linotype",Palatino,"Book Antiqua",Georgia,serif;'
        + '--c1:#0072B2;--c2:#D55E00;--c3:#009E73;--c4:#CC79A7;--c5:#E69F00;--c6:#56B4E9;--c7:#000000;--c8:#7F7F7F}'
        + ':root[data-kit-dark],:root:where(.dark){--kit-bg:#FFFFFF;--kit-fg:#111111;--kit-card:#FFFFFF;--kit-rule:#BDBDBD}'
        + 'html,body{background:#FFFFFF!important;color:#111111!important;font-family:var(--kit-font)!important}'
        + '.card,.stat,rb-stat,.figure,.chart,.panel{border-radius:2px!important;background:#FFFFFF!important;border:1px solid #BDBDBD!important}'
        + 'h1,h2,h3{font-family:var(--kit-font)!important;font-weight:600;color:#111111!important}',
      minimal: ':root{--kit-r:3px;--kit-r-sm:3px;--kit-r-lg:3px;--kit-bg:#F5F5F3;--kit-card:#FAFAF8;--kit-rule:#E2E2DD;--kit-accent:#334155;'
        + '--c1:#1F4E79;--c2:#4D4D4D;--c3:#8C8C8C;--c4:#BDBDBD;--c5:#262626;--c6:#A6A6A6;--c7:#595959;--c8:#D0D0D0}'
        + ':root[data-kit-dark],:root:where(.dark){--kit-bg:#141413;--kit-card:#1B1B19;--kit-rule:#2D2D2A;--kit-accent:#94A3B8;'
        + '--c1:#8DB3DA;--c2:#C8C8C8;--c3:#8C8C8C;--c4:#5E5E5E;--c5:#E6E6E6;--c6:#707070;--c7:#B0B0B0;--c8:#404040}'
        + 'html,body{background:var(--kit-bg)!important;font-weight:400}'
        + 'h1,h2,h3{font-weight:500!important;letter-spacing:-.01em}'
        + '.card,.stat,rb-stat,.figure,.chart,.panel{border-radius:3px!important;background:var(--kit-card)!important;border-color:var(--kit-rule)!important}',
    };
    return plain + tok[l];
  }
  /** matplotlib settings for Python plots in a look (static/runcode.js sends them with each run; the worker,
   *  static/runcode/worker.js, sets the ones it knows before the code runs, and the code's own settings win).
   *
   *  Every look draws its series in the charts' one tested palette (static/figures.js PAL), Expressive and Minimal
   *  too (Expressive kept matplotlib's own colours and Minimal a row of greys, where its charts have the palette);
   *  a Minimal picture of values (imshow) is grey, as its heatmaps are. The type and line weights follow the look's
   *  charts: large with a bold key line for a talk, small and thin for a journal, light for Minimal, heavy for
   *  Expressive. The face is the sandbox's own sans (DejaVu Sans, the only family it has: no font of this computer
   *  reaches it), in Paper too, whose charts are set in a sans (Paper plots were in a serif).
   *
   *  With a journal chosen (target()), no text is set under the venue's smallest size: font.size, which the tick
   *  labels, axis titles and legend follow, is raised to it. The figure's size in inches (the column's width), the
   *  resolution of the picture and a dash per series are sent as well ("figure.figsize", "savefig.dpi", "dashes"):
   *  the worker takes only the settings on its own list, which has none of these yet, so until it does a plot keeps
   *  matplotlib's 6.4 x 4.8 in at 144 DPI and tells its series apart by colour alone. */
  function mplLook(l) {
    l = valid(l) || current();
    // the charts' tested colour-blind-safe palette (static/figures.js PAL; tests/test_figure_palette.py keeps them the same)
    const cycle = ['#215CBE', '#B4861C', '#86091A', '#478456', '#703E72', '#018ECC', '#6F6E0F', '#1E3E41'];
    const base = { 'axes.spines.top': false, 'axes.spines.right': false, 'axes.grid': false, 'legend.frameon': false,
      'figure.facecolor': 'white', 'axes.facecolor': 'white', 'savefig.facecolor': 'white', 'font.family': 'sans-serif' };
    const type = {
      presentation: { 'font.size': 12, 'axes.titlesize': 14, 'axes.titleweight': 'bold', 'lines.linewidth': 2.4, 'axes.linewidth': 1 },
      paper: { 'font.size': 8, 'axes.titlesize': 9, 'axes.titleweight': 'normal', 'lines.linewidth': 1, 'axes.linewidth': 0.8 },
      minimal: { 'font.size': 10, 'axes.titlesize': 11, 'axes.titleweight': 'normal', 'lines.linewidth': 1.4, 'axes.linewidth': 0.6, 'image.cmap': 'Greys' },
      expressive: { 'font.size': 11, 'axes.titlesize': 15, 'axes.titleweight': 'bold', 'lines.linewidth': 2.8, 'axes.linewidth': 1.2 },
    }[l];
    const out = { ...base, ...type, cycle, look: l };
    const P = FG(), now = target(), T = P && now ? P.venueTarget(now.venue, now.col) : null;
    if (T) {
      // the venue's text floor (points are points in matplotlib: at the figure's own size in inches)
      out['font.size'] = Math.max(out['font.size'], T.minPt);
      out['axes.titlesize'] = Math.max(out['axes.titlesize'], T.minPt);
      // for the worker's list (see above): the column's width in inches, 4 : 3, and the venue's resolution
      const w = +(T.mm / 25.4).toFixed(3);
      out['figure.figsize'] = [w, +Math.min(w * 0.75, T.maxHmm / 25.4).toFixed(3)];
      out['savefig.dpi'] = T.dpi;
      out.target = { venue: T.venue, col: T.col, mm: T.mm, minPt: T.minPt, dpi: T.dpi };
    }
    // a dash for each series, as the charts have (static/figures.js seriesDashes), for the worker's list
    out.dashes = ['-', '--', ':', '-.', '-', '--', ':', '-.'];
    return out;
  }

  // ------------------------------------------------------------------ redrawing in place
  const RESTYLABLE = new Set(['chart', 'diagram', 'mermaid', 'svg', 'page', 'slides']);
  /** Keep a creation's new text in the answer (static/app.js on rb:block-repaired) and draw it again in place. */
  function replaceBlock(box, lang, src, next) {
    if (next === src) return;
    if (window.RBBlocks) window.RBBlocks.repaired(lang, src, next, box);
    const pre = document.createElement('pre'), c = document.createElement('code');
    c.className = 'language-' + lang; c.textContent = next; pre.append(c);
    const parent = box.parentElement;
    box.replaceWith(pre);
    if (window.RBVisuals && parent) window.RBVisuals.draw(parent);
  }
  /** The block a box shows: {lang, src} (a mermaid flowchart the app drew as a diagram: the mermaid it came from). */
  function blockOf(box, kind) {
    const orig = box._rbOrig;
    if (orig) return { lang: orig.lang, src: orig.src };
    const code = box.querySelector('.md-visual-code code');
    return { lang: kind, src: code ? code.textContent.trim() : '' };
  }

  // ------------------------------------------------------------------ Style, under each creation
  let menu = null;
  function closeMenu() { if (menu) { menu.remove(); menu = null; document.removeEventListener('mousedown', outside, true); document.removeEventListener('keydown', onKey, true); } }
  function outside(e) { if (menu && !menu.contains(e.target) && !(e.target.closest && e.target.closest('.lk-btn'))) closeMenu(); }
  function onKey(e) {
    if (!menu) return;
    if (e.key !== 'Escape' && e.target && e.target.tagName === 'SELECT') return;  // (the journal's pickers use the arrows themselves)
    const items = [...menu.querySelectorAll('[role="menuitemradio"],[role="menuitem"]')];
    const i = items.indexOf(document.activeElement);
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); const b = menu._btn; closeMenu(); if (b) b.focus(); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length].focus(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
  }
  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'text') n.textContent = v;
      else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids) if (c != null) n.append(c);
    return n;
  }
  /** What a creation's block keeps of its own that a project style would set: a figure's "rbStyle", else its look. */
  function ownStyle(lang, src) {
    if (FIGS.has(lang)) return FE() ? FE().styleIn(src, lang === 'mermaid' ? 'mermaid' : undefined) : null;
    const l = ownLook(lang, src);
    return l ? { look: l } : null;
  }
  /** The block following the project style: what departs from it taken out of its own style. */
  function asProject(lang, src) {
    if (FIGS.has(lang) && FE()) return FE().withStyle(lang, src, projectOnly(ownStyle(lang, src)));
    return withLook(lang, src, null);
  }
  function openMenu(btn, box, kind, changing) {
    if (menu && menu._btn === btn && !changing) { closeMenu(); return; }
    closeMenu();
    injectCSS();
    const { lang, src } = blockOf(box, kind);
    const own = ownLook(lang, src), now = current(), lp = locked();
    const fixed = !!lp && !changing;  // a locked project: this one's style is the project's
    const mark = (l) => (lp ? (changing ? l === lp.look : (own || lp.look) === l) : (own || null) === l);
    const pick = (l) => {
      closeMenu();
      if (changing) { setProject({ ...proj, look: l }).then(() => say(`The project style is now ${projectText()}: everything in this library is drawn in it`)); return; }
      replaceBlock(box, lang, src, withLook(lang, src, l)); say(l ? `This one is in the ${LOOKS[l].name} style` : `This one follows your default style (${LOOKS[now].name})`);
    };
    const item = (l) => el('button', { type: 'button', role: 'menuitemradio', class: 'lk-item', 'aria-checked': String(mark(l)), 'data-look': l || 'default',
      'aria-disabled': fixed ? 'true' : null, onclick: () => { if (!fixed) pick(l); } },
    el('span', { class: 'lk-check', 'aria-hidden': 'true', text: mark(l) ? '✓' : '' }),
    el('span', { class: 'lk-txt' }, el('b', { text: l ? LOOKS[l].name : `Default (${LOOKS[now].name})` }), el('small', { text: l ? LOOKS[l].about : 'Follows Settings › Creations' })));
    const act = (cls, title, sub, fn) => el('button', { type: 'button', role: 'menuitem', class: 'lk-item ' + cls, onclick: fn },
      el('span', { class: 'lk-check', 'aria-hidden': 'true' }), el('span', { class: 'lk-txt' }, el('b', { text: title }), el('small', { text: sub })));
    menu = el('div', { class: 'lk-menu', role: 'menu', 'aria-label': lp ? 'Style of this project' : 'Style of this creation' });
    if (lp) {
      const head = el('div', { class: 'lk-proj-head' });
      head.innerHTML = LOCK;
      head.append(el('span', { class: 'lk-txt' }, el('b', { text: changing ? 'Choose the style for the whole project' : `Project style: ${projectText()}` }),
        el('small', { text: changing ? 'Every figure and new deck in this library is drawn in it at once.' : 'Locked: every figure and new deck in this library uses it.' })));
      menu.append(head);
      if (!changing && differs(ownStyle(lang, src))) {
        menu.append(act('lk-use-proj', 'Use project style', 'This one has a style of its own: take it back to the project’s', () => {
          closeMenu(); replaceBlock(box, lang, src, asProject(lang, src)); say('This one follows the project style now'); }));
      }
      menu.append(el('div', { class: 'lk-sep', role: 'separator' }), ...IDS.map(item), el('div', { class: 'lk-sep', role: 'separator' }));
      if (!changing) menu.append(act('lk-proj-change', 'Change the style for the whole project', 'Pick another: everything in this library is restyled', () => openMenu(btn, box, kind, true)));
      menu.append(act('lk-proj-unlock', 'Unlock the project style', 'Each figure and deck can have its own style again', () => {
        closeMenu(); unlockProject().then(() => say('The project style is unlocked: each figure and deck can have its own style'));
      }));
    } else {
      menu.append(item(null), ...IDS.map(item),
        el('div', { class: 'lk-sep', role: 'separator' }),
        act('lk-all', 'Use this style for everything', 'Makes it the default in Settings › Creations', async () => {
          const l = own || now;
          closeMenu();
          if (await setDefault(l)) say(`${LOOKS[l].name} is now the style for everything the app makes`);
        }),
        act('lk-proj-use', 'Use for this project', 'Locks this style, the journal and the slide theme for this library, on every device', async () => {
          closeMenu();
          if (!(await useForProject(own || now))) return;
          say(`Locked for this project: ${projectText()}`);
          if (own) { const b = blockOf(box, kind); replaceBlock(box, b.lang, b.src, withLook(b.lang, b.src, null)); }  // it follows the project from here on
        }));
    }
    if ((lang === 'chart' || lang === 'diagram') && FG() && !fixed) {
      const note = el('small', { class: 'lk-target-note', text: targetText(target()) });
      menu.append(el('div', { class: 'lk-sep', role: 'separator' }),
        el('div', { class: 'lk-target-row' }, el('b', { text: lp ? 'Journal, for the whole project' : 'Journal, for every figure' }), targetControl((t) => { closeMenu(); say(t ? `Figures are now for ${targetText(t)}` : 'Figures are for no journal now: they fit where they are shown'); }), note));
    }
    menu._btn = btn;
    document.body.append(menu);
    const r = btn.getBoundingClientRect(), mw = Math.min(300, window.innerWidth - 16);
    menu.style.width = mw + 'px';
    menu.style.left = Math.max(8, Math.min(window.innerWidth - mw - 8, r.right - mw)) + 'px';
    const h = menu.offsetHeight;
    menu.style.top = (r.bottom + 4 + h > window.innerHeight - 8 ? Math.max(8, r.top - 4 - h) : r.bottom + 4) + 'px';
    document.addEventListener('mousedown', outside, true);
    document.addEventListener('keydown', onKey, true);
    const first = menu.querySelector(fixed ? '.lk-use-proj, .lk-proj-change' : '[aria-checked="true"]') || menu.querySelector('.lk-item');
    if (first) first.focus();
  }
  /** A Style button for a creation's box (static/visuals.js visualBox). */
  function attach(box, kind) {
    if (!RESTYLABLE.has(kind) || !box || box.querySelector('.lk-btn')) return;
    const tools = box.querySelector('.md-visual-tools');
    if (!tools) return;
    const btn = el('button', { type: 'button', class: 'btn btn-text btn-sm lk-btn', text: 'Style', 'aria-haspopup': 'menu',
      title: 'The look of this creation: Presentation, Paper, Minimal or Expressive (or set the default for everything)' });
    btn.addEventListener('click', () => openMenu(btn, box, kind));
    tools.insertBefore(btn, tools.firstChild);
    if (locked()) setTimeout(() => differsNote(box, kind), 0);  // (once the box knows the block it was drawn from)
  }
  /** Under a creation with a style of its own while a project style is locked: that it differs, and one click to
   *  bring it to the project's. */
  function differsNote(box, kind) {
    const lp = locked();
    if (!lp || !box.isConnected || box.querySelector(':scope > .lk-differs')) return;
    const { lang, src } = blockOf(box, kind);
    if (!src || !differs(ownStyle(lang, src))) return;
    injectCSS();
    const tools = box.querySelector('.md-visual-tools');
    const note = el('div', { class: 'lk-differs', role: 'note' },
      el('span', { text: `Differs from the project style (${LOOKS[lp.look].name}): this one has a style of its own.` }),
      el('button', { type: 'button', class: 'btn btn-text btn-sm lk-differs-use', text: 'Use project style', title: `Take this one back to the project style: ${projectText()}`,
        onclick: () => { const b = blockOf(box, kind); replaceBlock(box, b.lang, b.src, asProject(b.lang, b.src)); say('This one follows the project style now'); } }));
    if (tools) tools.after(note); else box.append(note);
  }

  // ------------------------------------------------------------------ saying so in the chat
  // a cheap check first, so an ordinary question never waits for the server
  const MAYBE = /\b(professional|subtle|subtler|flashy|futuristic|journal|paper|publication|print|presentation|talk|minimal|monochrome|black|gr[ae]yscale|colou?rful|colou?rs?|vibrant|expressive|playful|style|look|plain|clean|cleaner|sober|restrained|understated|tone|neon|glow|gradients?|ai|fancy|busy|elegant|polished|corporate|thesis|manuscript|camera)\b/i;
  const FENCE = /```[ \t]*([\w.+-]+)[^\n]*\n([\s\S]*?)\n```/g;
  function lastCreations() {
    const S = window.__rb && window.__rb.S;
    const chat = (S && S.chat) || [];
    for (let i = chat.length - 1; i >= 0; i--) {
      const m = chat[i];
      if (m.role !== 'assistant' || typeof m.content !== 'string' || m.pending) continue;
      const blocks = [];
      for (const x of m.content.matchAll(FENCE)) if (RESTYLABLE.has(x[1].toLowerCase())) blocks.push({ lang: x[1].toLowerCase(), src: x[2] });
      if (blocks.length) { for (const b of blocks) b.mi = i; return blocks; }
    }
    return [];
  }
  /** "make it look more professional": true when the message only asked for a look and it was applied here (no
   *  AI). The creations in the last answer that has some take it, or everything ("from now on"). */
  async function fromChat(text) {
    if (!MAYBE.test(text || '')) return false;
    let ask = null;
    try {
      const r = await fetch('/api/looks/detect', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: String(text).slice(0, 400) }) });
      ask = r.ok ? await r.json() : null;
    } catch { return false; }
    const l = ask && valid(ask.look);
    if (!l) return false;
    if (ask.scope === 'all') {
      if (!(await setDefault(l))) return false;
      say(locked() ? `Done: the project style is now ${projectText()} (no AI needed). Change or unlock it in Settings › Creations.`
        : `Done: everything the app makes now uses the ${LOOKS[l].name} style (no AI needed). Change it in Settings › Creations.`);
      return true;
    }
    const blocks = lastCreations();
    if (!blocks.length) return false;  // nothing made yet: the AI hears it (and the style line it is given)
    for (const b of blocks) {
      const next = withLook(b.lang, b.src, l);
      if (next !== b.src && window.RBBlocks) window.RBBlocks.repaired(b.lang, b.src, next, b.mi);
    }
    changed();  // the chat draws the answer again with the blocks' new text
    const what = blocks.length === 1 ? 'it' : `the ${blocks.length} things in the last answer`;
    say(`Restyled ${what} in the ${LOOKS[l].name} style (no AI needed). Use Style under a creation to change one, or say “from now on” to make it the default.`);
    return true;
  }

  // ------------------------------------------------------------------ Settings › Creations
  function settingsSection(sayIt) {
    injectCSS();
    const sec = el('section', { class: 'ls-sec', id: 'ls-creations' },
      el('div', { class: 'ls-h', text: 'Style of what the app makes' }),
      el('p', { class: 'ls-p', text: 'Charts, diagrams, interactive pages, slides and Python plots use this style, whichever AI made them. Style under any of them changes that one; you can also just say “make it look more professional” or “paper style from now on” in the chat.' }));
    // the project style: one for this library, locked here (and changed here, for the whole project)
    const prow = el('div', { class: 'lk-proj-row' }), pnote = el('p', { class: 'ls-p lk-proj-note', role: 'status' });
    const pbtn = (cls, text, title, fn) => el('button', { type: 'button', class: 'lk-pbtn ' + cls, title, text, onclick: fn });
    // the lock itself: pressed while the project style is locked
    const lockBtn = (on, title, fn) => { const b = el('button', { type: 'button', class: 'lk-pbtn lk-proj-lock', title, 'aria-label': title, 'aria-pressed': String(on), onclick: fn }); b.innerHTML = on ? LOCK : UNLOCK; return b; };
    const theme = el('select', { class: 'lk-theme', 'aria-label': 'Slide theme of new decks' },
      el('option', { value: '', text: 'Chosen by the style and the kind of talk' }), ...Object.keys(THEMES).map((k) => el('option', { value: k, text: THEMES[k] })));
    theme.addEventListener('change', async () => { await setProjectTheme(theme.value || null); if (sayIt) sayIt(locked() ? `Saved for the project: ${projectText()}` : 'Saved: used once the project style is locked'); });
    const paintProject = () => {
      const lp = locked();
      prow.replaceChildren();
      if (lp) {
        const off = async () => { await unlockProject(); if (sayIt) sayIt('Unlocked'); };
        prow.append(lockBtn(true, 'Unlock the project style', off), el('span', { class: 'lk-proj-on', text: 'Locked for this project' }),
          pbtn('lk-proj-unlock', 'Unlock', 'Each figure and deck can have its own style again; this device’s default is used', off));
        pnote.textContent = `${projectText()}. Every figure and new deck in this library uses it, on every device, and your AI is told so. Choosing another style, journal or slide theme below changes the whole project at once.`;
      } else {
        const use = async () => { if (await useForProject()) { if (sayIt) sayIt(`Locked: ${projectText()}`); } };
        // the lock: the project style as it was before it was unlocked, when there is one; else the choices below
        const again = proj ? async () => { if (await setProject({ ...proj, locked: true })) { if (sayIt) sayIt(`Locked: ${projectText()}`); } } : use;
        prow.append(lockBtn(false, proj ? `Lock the project style again: ${projectText()}` : 'Lock the style below for this project', again),
          pbtn('lk-proj-use', 'Use for this project', 'Lock the style, journal and slide theme below for every figure and new deck in this library, on every device', use));
        pnote.textContent = 'One style for the whole library: the style, the journal and the slide theme below, locked for every figure and new deck on every device. Not locked: each device has its default and each figure can have its own.';
      }
      theme.value = (proj && proj.theme) || '';
    };
    sec.append(el('div', { class: 'ls-h lk-proj-h', text: 'Project style' }), prow, pnote);
    const list = el('div', { class: 'lk-cards', role: 'radiogroup', 'aria-label': 'Style of what the app makes' });
    const paint = () => { for (const b of list.children) b.setAttribute('aria-checked', String(b.dataset.look === current())); paintProject(); };
    for (const l of IDS) {
      list.append(el('button', { type: 'button', role: 'radio', class: 'lk-card', 'data-look': l, 'aria-checked': String(l === current()),
        onclick: async () => { if (await setDefault(l)) { paint(); if (sayIt) sayIt(locked() ? `Saved for the project: ${LOOKS[l].name}` : `Saved: ${LOOKS[l].name}`); } } },
      swatch(l), el('b', { text: LOOKS[l].name + (l === DEFAULT ? ' (recommended)' : '') }), el('small', { text: LOOKS[l].about })));
    }
    sec.append(list);
    if (FG()) {
      const note = el('p', { class: 'ls-p lk-target-note', text: targetText(target()) });
      sec.append(el('div', { class: 'ls-h lk-target-h', text: 'Journal the figures are for' }),
        el('p', { class: 'ls-p', text: 'Charts and diagrams are drawn at the journal’s column width, with no text smaller than it accepts and no taller than it allows, and saved at that size at 600 DPI. A figure given its own size in Edit figure keeps it.' }),
        el('div', { class: 'lk-target-row' }, targetControl((t) => { note.textContent = targetText(t); if (sayIt) sayIt(t ? `Saved: ${targetText(t).split(':')[0]}` : 'Saved: no journal'); })), note);
    }
    sec.append(el('div', { class: 'ls-h lk-target-h', text: 'Slide theme of new decks' }),
      el('p', { class: 'ls-p', text: 'With the project style locked, new decks are made in this theme, and a chart or diagram on a slide is drawn in the theme’s colours and type face. A deck given its own look keeps it.' }),
      el('div', { class: 'lk-target-row' }, el('span', { class: 'lk-target' }, theme)));
    paintProject();
    window.addEventListener('rb:look-changed', paint);
    return sec;
  }
  /** A tiny picture of the look: three bars and a line in its colours and corners. */
  function swatch(l) {
    const c = { presentation: ['#215CBE', '#B4861C', '#86091A'], paper: ['#215CBE', '#B4861C', '#86091A'], minimal: ['#215CBE', '#8C8C8C', '#BDBDBD'], expressive: ['#215CBE', '#B4861C', '#86091A'] }[l];
    const r = { presentation: 2, paper: 0, minimal: 0, expressive: 4 }[l];
    const bg = l === 'expressive' ? 'url(#lkg)' : '#FFFFFF';
    const svg = `<svg viewBox="0 0 96 48" width="96" height="48" aria-hidden="true"><defs><linearGradient id="lkg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#EEF2FB"/><stop offset="1" stop-color="#FBEFE6"/></linearGradient></defs>`
      + `<rect x=".5" y=".5" width="95" height="47" rx="${l === 'expressive' ? 8 : 2}" fill="${bg}" stroke="#D5D7D1"/>`
      + c.map((col, i) => `<rect x="${14 + i * 24}" y="${36 - (i + 1) * 8}" width="16" height="${(i + 1) * 8}" rx="${r}" fill="${col}"/>`).join('')
      + `<path d="M10 14 L36 20 L60 10 L86 16" fill="none" stroke="${l === 'minimal' ? '#262626' : c[0]}" stroke-width="1.4"/></svg>`;
    const s = el('span', { class: 'lk-sw' });
    s.innerHTML = svg;
    return s;
  }

  // drawn icons: 18 px, 1.5 stroke (the app's icon standard)
  const svgIcon = (d) => `<svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const LOCK = svgIcon('<rect x="4.5" y="9" width="11" height="8" rx="1.5"/><path d="M7 9V6.5a3 3 0 0 1 6 0V9"/>');
  const UNLOCK = svgIcon('<rect x="4.5" y="9" width="11" height="8" rx="1.5"/><path d="M7 9V6.5a3 3 0 0 1 5.7-1.3"/>');

  let cssDone = false;
  function injectCSS() {
    if (cssDone) return;
    cssDone = true;
    const s = document.createElement('style');
    s.textContent = `
.lk-menu{position:fixed;z-index:3200;background:var(--sheet,#F7F7F4);color:var(--ink,#15181B);border:1px solid var(--rule,#D5D7D1);border-radius:8px;box-shadow:0 8px 28px rgba(0,0,0,.16);padding:4px;font:13px/1.35 var(--sans,system-ui,sans-serif)}
.lk-item{all:unset;box-sizing:border-box;display:flex;gap:8px;align-items:flex-start;width:100%;padding:7px 8px;border-radius:5px;cursor:pointer}
.lk-item:hover,.lk-item:focus-visible{background:color-mix(in srgb,var(--ink,#15181B) 7%,transparent)}
.lk-check{width:14px;flex:none;color:var(--ink-2,#61676C)}
.lk-txt{display:flex;flex-direction:column;min-width:0}
.lk-txt small{color:var(--ink-2,#61676C);font-size:12px}
.lk-sep{height:1px;background:var(--rule,#D5D7D1);margin:4px 2px}
.lk-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin-top:8px}
.lk-card{all:unset;box-sizing:border-box;display:flex;flex-direction:column;gap:4px;padding:10px;border:1px solid var(--rule,#D5D7D1);border-radius:6px;cursor:pointer;font:13px/1.35 var(--sans,system-ui,sans-serif);color:var(--ink,#15181B)}
.lk-card small{color:var(--ink-2,#61676C);font-size:12px}
.lk-card[aria-checked="true"]{border-color:var(--ink,#15181B);box-shadow:inset 0 0 0 1px var(--ink,#15181B)}
.lk-card:focus-visible{outline:2px solid color-mix(in srgb,var(--ink,#15181B) 40%,transparent);outline-offset:2px}
.lk-sw svg{display:block}
.lk-target{display:inline-flex;gap:6px;flex-wrap:wrap}
.lk-target select{font:13px/1.35 var(--sans,system-ui,sans-serif);padding:3px 6px;border:1px solid var(--rule,#D5D7D1);border-radius:5px;background:var(--sheet,#F7F7F4);color:var(--ink,#15181B);max-width:100%}
.lk-target-row{display:flex;flex-direction:column;gap:5px;padding:7px 8px}
.lk-target-row small,.lk-target-note{color:var(--ink-2,#61676C);font-size:12px}
.lk-target-h{margin-top:16px}
.ls-sec .lk-target-row{padding:6px 0}
.lk-item[aria-disabled="true"]{cursor:default;opacity:.55}
.lk-item[aria-disabled="true"]:hover{background:none}
.lk-proj-head{display:flex;gap:8px;align-items:flex-start;padding:7px 8px}
.lk-proj-head svg{flex:none;margin-left:-2px}
.lk-proj-row{display:flex;flex-wrap:nowrap;align-items:center;gap:8px;margin-top:8px}
.lk-pbtn{all:unset;box-sizing:border-box;display:inline-flex;align-items:center;gap:6px;height:32px;padding:0 10px;border:1px solid var(--rule,#D5D7D1);border-radius:6px;cursor:pointer;white-space:nowrap;flex:none;font:13px/1 var(--sans,system-ui,sans-serif);color:var(--ink,#15181B)}
.lk-pbtn:hover{background:color-mix(in srgb,var(--ink,#15181B) 6%,transparent)}
.lk-pbtn:focus-visible{outline:2px solid color-mix(in srgb,var(--ink,#15181B) 40%,transparent);outline-offset:2px}
.lk-pbtn svg{flex:none;display:block}
.lk-pbtn.lk-proj-lock{width:32px;padding:0;justify-content:center}
.lk-pbtn.lk-proj-lock[aria-pressed="true"]{background:var(--ink,#15181B);color:var(--sheet,#F7F7F4);border-color:var(--ink,#15181B)}
.lk-proj-on{white-space:nowrap;font:600 13px/1 var(--sans,system-ui,sans-serif);color:var(--ink,#15181B)}
.lk-proj-note{margin-top:6px}
.lk-proj-h+.lk-proj-row{margin-top:8px}
.lk-cards{margin-top:14px}
.lk-differs{display:flex;flex-wrap:wrap;align-items:center;gap:4px 10px;margin:6px 0 0;padding:6px 10px;border:1px solid var(--rule,#D5D7D1);border-radius:6px;font:12.5px/1.4 var(--sans,system-ui,sans-serif);color:var(--ink-2,#61676C);user-select:text;-webkit-user-select:text}
.lk-differs .lk-differs-use{flex:none}`;
    document.head.appendChild(s);
  }

  window.RBLooks = { IDS, LOOKS, DEFAULT, current, setDefault, ownLook, lookOf, withLook, drawStyle, pageCSS, mplLook,
    attach, fromChat, settingsSection, lastCreations, target, setTarget, targetText, targetControl,
    THEMES, project, setProject, useForProject, unlockProject, setProjectTheme, projectText, differs, projectOnly };
})();
