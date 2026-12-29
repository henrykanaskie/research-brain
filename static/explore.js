/* Physics-native interactive explainers (```explore JSON blocks).
 *
 * A compact, validated JSON spec (~15-25 lines, cheap in tokens and safe for weaker models) that renders a live
 * interactive SVG plot with parameter sliders and real-time numerical integrals/readouts — 100% local in the browser,
 * using a strict recursive-descent math parser (no eval, no new Function).
 */
(function () {
  'use strict';

  const CONSTS = {
    pi: Math.PI, PI: Math.PI, e: Math.E, E_CONST: Math.E,
    kB: 1.380649e-23, q_e: 1.602176634e-19, m_e: 9.1093837e-31,
    c: 2.99792458e8, h: 6.62607015e-34, hbar: 1.054571817e-34,
  };
  const erf = (x) => {
    const s = x < 0 ? -1 : 1, a = Math.abs(x), t = 1 / (1 + 0.3275911 * a);
    const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-a * a);
    return s * y;
  };
  const FUNCS = {
    exp: Math.exp, log: Math.log, ln: Math.log, log10: Math.log10, sqrt: Math.sqrt,
    abs: Math.abs, sin: Math.sin, cos: Math.cos, tan: Math.tan,
    asin: Math.asin, acos: Math.acos, atan: Math.atan, sinh: Math.sinh, cosh: Math.cosh, tanh: Math.tanh,
    pow: Math.pow, min: Math.min, max: Math.max, floor: Math.floor, ceil: Math.ceil,
    step: (x) => (x >= 0 ? 1 : 0), erf, clamp: (x, lo, hi) => Math.max(lo, Math.min(hi, x)),
  };

  function tokenize(src) {
    const out = [];
    const s = String(src || '');
    let i = 0;
    while (i < s.length) {
      const ch = s[i];
      if (/\s/.test(ch)) { i++; continue; }
      if (/[0-9.]/.test(ch)) {
        const m = s.slice(i).match(/^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/);
        if (!m) throw new Error(`Invalid number at "${s.slice(i, i + 12)}"`);
        out.push({ t: 'num', v: parseFloat(m[0]) });
        i += m[0].length;
        continue;
      }
      if (/[A-Za-z_]/.test(ch)) {
        const m = s.slice(i).match(/^[A-Za-z_][A-Za-z0-9_]*/);
        out.push({ t: 'id', v: m[0] });
        i += m[0].length;
        continue;
      }
      if (ch === '*' && s[i + 1] === '*') { out.push({ t: 'op', v: '^' }); i += 2; continue; }
      if ('+-*/^(),'.includes(ch)) { out.push({ t: 'op', v: ch }); i++; continue; }
      throw new Error(`Unsupported character "${ch}" in expression`);
    }
    return out;
  }

  /** Compile a math expression string into a safe AST evaluator `(scope) => number`. */
  function compile(src) {
    const toks = tokenize(src);
    if (!toks.length) throw new Error('Empty expression');
    let p = 0;
    const peek = () => toks[p];
    const take = (v) => { const tk = toks[p]; if (!tk || (v && tk.v !== v)) throw new Error(`Expected "${v || 'token'}"`); p++; return tk; };
    function parseAdd() {
      let left = parseMul();
      while (peek() && (peek().v === '+' || peek().v === '-')) {
        const op = take().v, right = parseMul();
        const L = left, R = right;
        left = op === '+' ? (s) => L(s) + R(s) : (s) => L(s) - R(s);
      }
      return left;
    }
    function parseMul() {
      let left = parsePow();
      while (peek() && (peek().v === '*' || peek().v === '/')) {
        const op = take().v, right = parsePow();
        const L = left, R = right;
        left = op === '*' ? (s) => L(s) * R(s) : (s) => L(s) / R(s);
      }
      return left;
    }
    function parsePow() {
      let base = parseUnary();
      if (peek() && peek().v === '^') {
        take('^');
        const exp = parsePow();
        const B = base, E = exp;
        return (s) => Math.pow(B(s), E(s));
      }
      return base;
    }
    function parseUnary() {
      if (peek() && peek().v === '-') { take('-'); const f = parseUnary(); return (s) => -f(s); }
      if (peek() && peek().v === '+') { take('+'); return parseUnary(); }
      return parsePrimary();
    }
    function parsePrimary() {
      const tk = peek();
      if (!tk) throw new Error('Unexpected end of expression');
      if (tk.t === 'num') { take(); const v = tk.v; return () => v; }
      if (tk.v === '(') { take('('); const f = parseAdd(); take(')'); return f; }
      if (tk.t === 'id') {
        take();
        if (peek() && peek().v === '(') {
          const fn = FUNCS[tk.v];
          if (!fn) throw new Error(`Unknown function "${tk.v}"`);
          take('(');
          const args = [];
          if (!peek() || peek().v !== ')') {
            args.push(parseAdd());
            while (peek() && peek().v === ',') { take(','); args.push(parseAdd()); }
          }
          take(')');
          return (s) => fn(...args.map((a) => a(s)));
        }
        const name = tk.v;
        return (s) => (name in s ? s[name] : (name in CONSTS ? CONSTS[name] : NaN));
      }
      throw new Error(`Unexpected "${tk.v}"`);
    }
    const fn = parseAdd();
    if (p < toks.length) throw new Error(`Unexpected "${toks[p].v}"`);
    return fn;
  }

  function validate(raw) {
    let spec;
    try { spec = JSON.parse(raw); } catch (e) { throw new Error(`Invalid JSON: ${e.message}`); }
    if (!spec || typeof spec !== 'object' || Array.isArray(spec)) throw new Error('Spec must be a JSON object');
    const params = Array.isArray(spec.params) ? spec.params : [];
    const cleanParams = params.slice(0, 8).map((pr, idx) => {
      const id = String(pr.id || pr.name || `p${idx + 1}`).trim();
      const min = Number(pr.min), max = Number(pr.max);
      if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(id) || !Number.isFinite(min) || !Number.isFinite(max) || max <= min) {
        throw new Error(`Invalid parameter "${id}" bounds`);
      }
      const val = Number.isFinite(Number(pr.value)) ? Number(pr.value) : (min + max) / 2;
      const step = Number.isFinite(Number(pr.step)) && Number(pr.step) > 0 ? Number(pr.step) : (max - min) / 100;
      return { id, label: String(pr.label || id), min, max, step, value: Math.max(min, Math.min(max, val)), unit: String(pr.unit || '') };
    });
    const xRaw = spec.x && typeof spec.x === 'object' ? spec.x : {};
    const xId = String(xRaw.id || 'x').trim();
    const xMin = Number(xRaw.min ?? 0), xMax = Number(xRaw.max ?? 10);
    if (!Number.isFinite(xMin) || !Number.isFinite(xMax) || xMax <= xMin) throw new Error('Invalid x range');
    const n = Math.max(24, Math.min(360, Math.round(Number(xRaw.n) || 160)));
    const x = { id: xId, label: String(xRaw.label || xId), min: xMin, max: xMax, n, log: !!xRaw.log };

    const rawCurves = Array.isArray(spec.curves) ? spec.curves : [];
    if (!rawCurves.length) throw new Error('At least one curve is required');
    const palette = ['#4A6487', '#BD3A2C', '#4F7A55', '#6B5A93', '#A9761F'];
    const curves = rawCurves.slice(0, 8).map((c, idx) => ({
      label: String(c.label || `Curve ${idx + 1}`),
      fn: compile(c.expr),
      color: typeof c.color === 'string' && /^#[0-9a-fA-F]{3,8}$/.test(c.color) ? c.color : palette[idx % palette.length],
      fill: !!c.fill,
      dash: !!c.dash,
      source: c.source ? String(c.source) : '',
    }));

    const readouts = (Array.isArray(spec.readout) ? spec.readout : []).slice(0, 6).map((r, idx) => ({
      label: String(r.label || `Value ${idx + 1}`),
      exprFn: r.expr ? compile(r.expr) : null,
      intFn: r.integral ? compile(r.integral) : null,
      unit: String(r.unit || ''),
    }));

    return { title: String(spec.title || ''), equation: String(spec.equation || ''), yLabel: String(spec.yLabel || ''), params: cleanParams, x, curves, readouts };
  }

  function fmtVal(v) {
    if (!Number.isFinite(v)) return '—';
    const a = Math.abs(v);
    if (a === 0) return '0';
    if (a >= 1e4 || a < 1e-2) return v.toExponential(2);
    return Number(v.toPrecision(4)).toString();
  }

  const CSS = `
  .rb-exp { border: 1px solid var(--rule); border-radius: var(--r-md, 10px); background: var(--sheet); padding: 12px 14px; margin: 10px 0; font: 13px/1.45 var(--sans); }
  .rb-exp-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 6px 12px; margin-bottom: 6px; }
  .rb-exp-title { font-weight: 600; color: var(--ink); font-size: 13.5px; }
  .rb-exp-eq { font-size: 12.5px; color: var(--ink-2); }
  .rb-exp-svg { display: block; width: 100%; height: auto; margin: 4px 0 8px; }
  .rb-exp-leg { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 11.5px; color: var(--ink-2); margin-bottom: 8px; }
  .rb-exp-leg-item { display: inline-flex; align-items: center; gap: 5px; }
  .rb-exp-sw { width: 12px; height: 2.5px; border-radius: 2px; display: inline-block; }
  .rb-exp-ctrls { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 8px 14px; padding-top: 8px; border-top: 1px solid var(--rule); }
  .rb-exp-param { display: flex; flex-direction: column; gap: 3px; }
  .rb-exp-param-top { display: flex; justify-content: space-between; font-size: 12px; color: var(--ink-2); font-variant-numeric: tabular-nums; }
  .rb-exp-param-top b { color: var(--ink); font-weight: 600; }
  .rb-exp-param input[type=range] { width: 100%; accent-color: var(--red); }
  .rb-exp-readouts { display: flex; flex-wrap: wrap; gap: 8px 16px; margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--rule); }
  .rb-exp-ro { display: inline-flex; align-items: baseline; gap: 6px; font-size: 12px; color: var(--ink-2); font-variant-numeric: tabular-nums; }
  .rb-exp-ro b { font-size: 14px; color: var(--ink); }
  `;
  let cssAdded = false;

  function draw(src, host) {
    if (!cssAdded) { const st = document.createElement('style'); st.id = 'rb-explore-css'; st.textContent = CSS; document.head.appendChild(st); cssAdded = true; }
    const spec = validate(src);
    const state = Object.fromEntries(spec.params.map((p) => [p.id, p.value]));

    const wrap = document.createElement('div');
    wrap.className = 'rb-exp';
    if (spec.title || spec.equation) {
      const hd = document.createElement('div'); hd.className = 'rb-exp-head';
      if (spec.title) { const t = document.createElement('span'); t.className = 'rb-exp-title'; t.textContent = spec.title; hd.append(t); }
      if (spec.equation) {
        const eq = document.createElement('span'); eq.className = 'rb-exp-eq';
        if (window.katex && window.katex.render) {
          try { window.katex.render(spec.equation, eq, { throwOnError: false, maxExpand: window.LatexEditor ? window.LatexEditor.maxExpand(spec.equation) : 100 }); } catch { eq.textContent = spec.equation; }
        } else eq.textContent = spec.equation;
        hd.append(eq);
      }
      wrap.append(hd);
    }

    const W = 540, H = 220, pad = { l: 48, r: 16, t: 12, b: 32 };
    const pw = W - pad.l - pad.r, ph = H - pad.t - pad.b;
    const svgNS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('class', 'rb-exp-svg');
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', spec.title || 'Interactive physics explorer');
    wrap.append(svg);

    const leg = document.createElement('div'); leg.className = 'rb-exp-leg';
    for (const c of spec.curves) {
      const it = document.createElement('span'); it.className = 'rb-exp-leg-item';
      const sw = document.createElement('span'); sw.className = 'rb-exp-sw'; sw.style.background = c.color;
      it.append(sw, document.createTextNode(c.label));
      leg.append(it);
    }
    wrap.append(leg);

    const roEls = [];
    if (spec.readouts.length) {
      const roBox = document.createElement('div'); roBox.className = 'rb-exp-readouts';
      for (const r of spec.readouts) {
        const item = document.createElement('span'); item.className = 'rb-exp-ro';
        const lb = document.createElement('span'); lb.textContent = r.label + ':';
        const val = document.createElement('b'); val.textContent = '—';
        item.append(lb, val);
        if (r.unit) { const u = document.createElement('span'); u.textContent = r.unit; item.append(u); }
        roBox.append(item);
        roEls.push({ r, val });
      }
      wrap.append(roBox);
    }

    const xs = [];
    for (let i = 0; i < spec.x.n; i++) {
      const t = i / (spec.x.n - 1);
      xs.push(spec.x.log && spec.x.min > 0 ? spec.x.min * Math.pow(spec.x.max / spec.x.min, t) : spec.x.min + t * (spec.x.max - spec.x.min));
    }

    function render() {
      const series = spec.curves.map((c) => {
        const pts = [];
        for (const xv of xs) {
          const yv = c.fn({ ...state, [spec.x.id]: xv });
          pts.push([xv, Number.isFinite(yv) ? yv : NaN]);
        }
        return { c, pts };
      });
      let yMin = Infinity, yMax = -Infinity;
      for (const s of series) for (const [, y] of s.pts) if (Number.isFinite(y)) { if (y < yMin) yMin = y; if (y > yMax) yMax = y; }
      if (!Number.isFinite(yMin)) { yMin = 0; yMax = 1; }
      if (yMin > 0 && yMin < yMax * 0.25) yMin = 0;
      if (Math.abs(yMax - yMin) < 1e-12) { yMin -= 0.5; yMax += 0.5; }
      const yPad = (yMax - yMin) * 0.08;
      yMax += yPad;
      if (yMin < 0) yMin -= yPad;

      const sx = (xv) => pad.l + (spec.x.log && spec.x.min > 0
        ? (Math.log(xv / spec.x.min) / Math.log(spec.x.max / spec.x.min))
        : ((xv - spec.x.min) / (spec.x.max - spec.x.min))) * pw;
      const sy = (yv) => pad.t + (1 - (yv - yMin) / (yMax - yMin)) * ph;

      const parts = [];
      // Subtle grid + axes
      for (let k = 0; k <= 4; k++) {
        const gy = pad.t + (ph * k) / 4;
        const gv = yMax - ((yMax - yMin) * k) / 4;
        parts.push(`<line x1="${pad.l}" y1="${gy.toFixed(1)}" x2="${W - pad.r}" y2="${gy.toFixed(1)}" stroke="var(--rule)" stroke-opacity=".55" stroke-width="0.7"/>`);
        parts.push(`<text x="${pad.l - 6}" y="${(gy + 3).toFixed(1)}" text-anchor="end" fill="var(--ink-3)" font-size="10">${fmtVal(gv)}</text>`);
      }
      for (let k = 0; k <= 4; k++) {
        const gx = pad.l + (pw * k) / 4;
        const xv = spec.x.log && spec.x.min > 0 ? spec.x.min * Math.pow(spec.x.max / spec.x.min, k / 4) : spec.x.min + ((spec.x.max - spec.x.min) * k) / 4;
        parts.push(`<text x="${gx.toFixed(1)}" y="${H - 16}" text-anchor="middle" fill="var(--ink-3)" font-size="10">${fmtVal(xv)}</text>`);
      }
      parts.push(`<line x1="${pad.l}" y1="${pad.t + ph}" x2="${W - pad.r}" y2="${pad.t + ph}" stroke="var(--ink-3)" stroke-width="1"/>`);
      parts.push(`<line x1="${pad.l}" y1="${pad.t}" x2="${pad.l}" y2="${pad.t + ph}" stroke="var(--ink-3)" stroke-width="1"/>`);
      parts.push(`<text x="${pad.l + pw / 2}" y="${H - 2}" text-anchor="middle" fill="var(--ink-2)" font-size="11">${spec.x.label.replace(/</g, '&lt;')}</text>`);
      if (spec.yLabel) {
        parts.push(`<text x="12" y="${pad.t + ph / 2}" text-anchor="middle" fill="var(--ink-2)" font-size="10.5" transform="rotate(-90 12 ${pad.t + ph / 2})">${spec.yLabel.replace(/</g, '&lt;')}</text>`);
      }

      const y0 = sy(Math.max(yMin, Math.min(yMax, 0)));
      for (const { c, pts } of series) {
        const segs = [];
        let cur = [];
        for (const [xv, yv] of pts) {
          if (Number.isFinite(yv)) cur.push(`${sx(xv).toFixed(1)},${sy(yv).toFixed(1)}`);
          else if (cur.length) { segs.push(cur); cur = []; }
        }
        if (cur.length) segs.push(cur);
        for (const seg of segs) {
          if (seg.length < 2) continue;
          const d = 'M' + seg.join('L');
          if (c.fill) {
            const firstX = seg[0].split(',')[0], lastX = seg[seg.length - 1].split(',')[0];
            parts.push(`<path d="${d}L${lastX},${y0.toFixed(1)}L${firstX},${y0.toFixed(1)}Z" fill="${c.color}" fill-opacity="0.18"/>`);
          }
          parts.push(`<path d="${d}" fill="none" stroke="${c.color}" stroke-width="2"${c.dash ? ' stroke-dasharray="5 3"' : ''} stroke-linejoin="round"/>`);
        }
      }
      svg.innerHTML = parts.join('');

      // Readouts (direct expressions or trapezoidal numerical integrals over x)
      for (const { r, val } of roEls) {
        let out = NaN;
        if (r.intFn) {
          let sum = 0;
          let prevX = xs[0], prevY = r.intFn({ ...state, [spec.x.id]: prevX });
          if (!Number.isFinite(prevY)) prevY = 0;
          for (let i = 1; i < xs.length; i++) {
            const xv = xs[i];
            let yv = r.intFn({ ...state, [spec.x.id]: xv });
            if (!Number.isFinite(yv)) yv = 0;
            sum += 0.5 * (prevY + yv) * (xv - prevX);
            prevX = xv; prevY = yv;
          }
          out = sum;
        } else if (r.exprFn) {
          out = r.exprFn(state);
        }
        val.textContent = fmtVal(out);
      }
    }

    if (spec.params.length) {
      const ctrls = document.createElement('div'); ctrls.className = 'rb-exp-ctrls';
      for (const pr of spec.params) {
        const box = document.createElement('label'); box.className = 'rb-exp-param';
        const top = document.createElement('div'); top.className = 'rb-exp-param-top';
        const nm = document.createElement('span'); nm.textContent = pr.label;
        const valEl = document.createElement('b'); valEl.textContent = `${fmtVal(pr.value)}${pr.unit ? ' ' + pr.unit : ''}`;
        top.append(nm, valEl);
        const inp = document.createElement('input');
        inp.type = 'range'; inp.min = String(pr.min); inp.max = String(pr.max); inp.step = String(pr.step); inp.value = String(pr.value);
        inp.addEventListener('input', () => {
          const v = parseFloat(inp.value);
          state[pr.id] = v;
          valEl.textContent = `${fmtVal(v)}${pr.unit ? ' ' + pr.unit : ''}`;
          render();
        });
        box.append(top, inp);
        ctrls.append(box);
      }
      wrap.append(ctrls);
    }

    render();
    host.replaceChildren(wrap);
  }

  if (window.RBBlocks && window.RBBlocks.register) {
    window.RBBlocks.register('explore', { label: 'interactive explorer',
      draw: (src) => { const box = document.createElement('div'); draw(src, box); return box; } });
  }
  window.RBExplore = { compile, validate, draw };
})();
