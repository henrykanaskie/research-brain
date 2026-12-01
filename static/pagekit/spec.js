/* research_brain page specs (window.RBSpec): a ```page block can be a short JSON description instead of a whole
 * HTML document, and the app builds the page from it: a titled explainer with sliders, live results, equations,
 * charts that follow the sliders (with a "you are here" marker), a simulation, a data table and takeaways, all
 * in the page kit's design (static/pagekit/kit.css, kit.js). A small model only has to get the physics and the
 * numbers right; the app does the design and the engineering.
 *
 * Loaded twice: in the app, to check a spec before it runs (readable errors go back to the AI to fix, see
 * static/blocks.js repair), and inside the sealed frame, to build the page. Expressions are parsed here, never
 * eval'd (the frame allows no eval): numbers, + - * / ^ %, comparisons, && ||, a ? b : c, functions (sin, exp,
 * sqrt, log, …), the page's parameters, constants and earlier outputs, and physical constants (kB, e, me, …).
 */
(function () {
  'use strict';
  var FUNCS = {
    sin: Math.sin, cos: Math.cos, tan: Math.tan, asin: Math.asin, acos: Math.acos, atan: Math.atan, atan2: Math.atan2,
    sinh: Math.sinh, cosh: Math.cosh, tanh: Math.tanh, exp: Math.exp, log: Math.log, ln: Math.log, log10: Math.log10,
    log2: Math.log2, sqrt: Math.sqrt, cbrt: Math.cbrt, abs: Math.abs, min: Math.min, max: Math.max, pow: Math.pow,
    floor: Math.floor, ceil: Math.ceil, round: Math.round, sign: Math.sign, hypot: Math.hypot,
    clamp: function (x, a, b) { return Math.min(b, Math.max(a, x)); },
    // what small models reach for (a page used hex(255*I) for a colour, and lost its whole result)
    hex: function (x) { return Math.max(0, Math.min(255, Math.round(x))); },
    rgb: function (r) { return Math.max(0, Math.min(255, Math.round(r))); },  // a colour as a number: its first channel
    lerp: function (a, b, t) { return a + (b - a) * t; }, mix: function (a, b, t) { return a + (b - a) * t; },
    mean: function () { var a = [].slice.call(arguments); return a.length ? a.reduce(function (s, x) { return s + x; }, 0) / a.length : NaN; },
    avg: function () { var a = [].slice.call(arguments); return a.length ? a.reduce(function (s, x) { return s + x; }, 0) / a.length : NaN; },
    sum: function () { return [].slice.call(arguments).reduce(function (s, x) { return s + x; }, 0); },
    sq: function (x) { return x * x; }, cube: function (x) { return x * x * x; },
    deg: function (r) { return r * 180 / Math.PI; }, rad: function (d) { return d * Math.PI / 180; },
    degrees: function (r) { return r * 180 / Math.PI; }, radians: function (d) { return d * Math.PI / 180; },
    mod: function (a, b) { return ((a % b) + b) % b; }, pow10: function (x) { return Math.pow(10, x); },
    step: function (x) { return x >= 0 ? 1 : 0; }, heaviside: function (x) { return x >= 0 ? 1 : 0; },
    sigmoid: function (x) { return 1 / (1 + Math.exp(-x)); }, gauss: function (x, mu, s) { s = s || 1; mu = mu || 0; return Math.exp(-0.5 * Math.pow((x - mu) / s, 2)); },
    erf: function (x) { // Abramowitz and Stegun 7.1.26
      var t = 1 / (1 + 0.3275911 * Math.abs(x)), y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x);
      return x >= 0 ? y : -y;
    },
  };
  // Greek letters as names (models write λ, π, ω): read as lambda, pi, omega everywhere, ids and expressions alike
  var GREEK = { 'α': 'alpha', 'β': 'beta', 'γ': 'gamma', 'δ': 'delta', 'ε': 'epsilon', 'ζ': 'zeta', 'η': 'eta', 'θ': 'theta',
    'ι': 'iota', 'κ': 'kappa', 'λ': 'lambda', 'μ': 'mu', 'ν': 'nu', 'ξ': 'xi', 'π': 'pi', 'ρ': 'rho', 'σ': 'sigma', 'τ': 'tau',
    'υ': 'upsilon', 'φ': 'phi', 'χ': 'chi', 'ψ': 'psi', 'ω': 'omega', 'Γ': 'Gamma', 'Δ': 'Delta', 'Θ': 'Theta', 'Λ': 'Lambda',
    'Ξ': 'Xi', 'Π': 'Pi', 'Σ': 'Sigma', 'Φ': 'Phi', 'Ψ': 'Psi', 'Ω': 'Omega', 'µ': 'mu' };
  function degreek(s) { return String(s).replace(/[α-ωΓ-Ωµ]/g, function (c) { return GREEK[c] || c; }); }
  var CONSTS = { pi: Math.PI, PI: Math.PI, tau: 2 * Math.PI, e_num: Math.E, inf: Infinity,
    c: 299792458, e: 1.602176634e-19, qe: 1.602176634e-19, me: 9.1093837015e-31, mp: 1.67262192369e-27,
    amu: 1.66053906660e-27, kB: 1.380649e-23, eps0: 8.8541878128e-12, mu0: 1.25663706212e-6, h: 6.62607015e-34,
    hbar: 1.054571817e-34, NA: 6.02214076e23, G: 6.67430e-11, g0: 9.80665, sigma_sb: 5.670374419e-8, R_gas: 8.314462618 };

  // the ways people (and small models) write the constants: k_B, m_e, epsilon_0, q_e ...
  var ALIAS = { k_b: 'kB', kb: 'kB', k_boltzmann: 'kB', boltzmann: 'kB', m_e: 'me', m_el: 'me', m_electron: 'me',
    m_p: 'mp', m_proton: 'mp', m_i: 'mp', q: 'e', q_e: 'e', e_charge: 'e', echarge: 'e', elementary_charge: 'e',
    epsilon_0: 'eps0', epsilon0: 'eps0', eps_0: 'eps0', e0: 'eps0', mu_0: 'mu0', mu0_: 'mu0', h_bar: 'hbar',
    speed_of_light: 'c', c0: 'c', n_a: 'NA', avogadro: 'NA', g: 'g0', amu_kg: 'amu', u: 'amu', pi_: 'pi', euler: 'e_num' };
  function resolve(name, names) {
    if (names && name in names) return name;
    if (name in CONSTS) return name;
    var k = name.toLowerCase();
    if (ALIAS[k] && (!names || !(ALIAS[k] in names))) return ALIAS[k];
    if (k === 'pi' || k === 'tau') return k;  // Pi, PI, Tau
    if (names) {  // Te for te, n_e for ne: a near-miss of one of the page's own names
      var flat = k.replace(/_/g, '');
      for (var n in names) if (n.toLowerCase().replace(/_/g, '') === flat) return n;
    }
    return null;
  }

  // ---------- expressions: tokens, then a precedence-climbing parser into closures
  function tokenize(s) {
    var out = [], i = 0, m;
    var re = /\s*(?:(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)|([A-Za-z_][A-Za-z_0-9]*)|(\*\*|<=|>=|==|!=|&&|\|\||[-+*/^%(),?:<>!\[\].]))/y;
    while (i < s.length) {
      if (/^\s*$/.test(s.slice(i))) break;
      re.lastIndex = i;
      m = re.exec(s);
      if (!m) throw new Error('can\'t read "' + s.slice(i).trim().slice(0, 12) + '" in "' + s + '"');
      i = re.lastIndex;
      if (m[1] != null) out.push({ t: 'n', v: parseFloat(m[1]) });
      else if (m[2] != null) out.push({ t: 'id', v: m[2] });
      else out.push({ t: 'op', v: m[3] === '**' ? '^' : m[3] });
    }
    return out;
  }
  var BIN = { '||': 1, '&&': 2, '==': 3, '!=': 3, '<': 4, '>': 4, '<=': 4, '>=': 4, '+': 5, '-': 5, '*': 6, '/': 6, '%': 6, '^': 8 };
  /** Compile an expression; `names` is the set of variables it may use. Returns fn(vars), with .vars (used names). */
  function compile(src, names) {
    var s = degreek(String(src == null ? '' : src)).replace(/×|·/g, '*').replace(/−/g, '-');
    var toks = tokenize(s), p = 0, used = {};
    function peek() { return toks[p]; }
    function take(v) { var t = toks[p]; if (!t || (v && t.v !== v)) throw new Error('expected "' + v + '" in "' + s + '"'); p++; return t; }
    function primary() {
      var t = toks[p++];
      if (!t) throw new Error('"' + s + '" ends too soon');
      if (t.t === 'n') { var n = t.v; return function () { return n; }; }
      if (t.t === 'op' && t.v === '(') { var e = ternary(); take(')'); return e; }
      if (t.t === 'op' && (t.v === '-' || t.v === '+' || t.v === '!')) {
        var a = unary(), op = t.v;
        return op === '-' ? function (v) { return -a(v); } : op === '!' ? function (v) { return a(v) ? 0 : 1; } : a;
      }
      if (t.t === 'id') {
        var name = t.v;
        var own = names && !FUNCS[name] && peek() && peek().v === '(' ? resolve(name, names) : null;
        if (own) {  // S(t), I(t): a result written as a function of time is the result itself
          p++;
          var depth = 1;
          while (p < toks.length && depth) { if (toks[p].v === '(') depth++; else if (toks[p].v === ')') depth--; p++; }
          used[own] = true;
          return function (v) { var x = v[own]; return typeof x === 'boolean' ? (x ? 1 : 0) : x; };
        }
        var fpow = null;  // sin^2(x), as textbooks write it: (sin(x))^2
        if ((FUNCS[name] || FUNCS[name.toLowerCase()]) && peek() && peek().v === '^' && toks[p + 1] && toks[p + 1].t === 'n'
            && toks[p + 2] && toks[p + 2].v === '(') { fpow = toks[p + 1].v; p += 2; }
        if (peek() && peek().v === '(') {
          var f = FUNCS[name] || FUNCS[name.toLowerCase()];
          if (!f) throw new Error('unknown function "' + name + '" in "' + s + '" (use sin, cos, exp, log, sqrt, abs, min, max, pow, ...)');
          p++;
          var args = [];
          if (!(peek() && peek().v === ')')) { args.push(ternary()); while (peek() && peek().v === ',') { p++; args.push(ternary()); } }
          take(')');
          if (fpow != null) { var pw = fpow; return function (v) { return Math.pow(f.apply(null, args.map(function (g) { return g(v); })), pw); }; }
          return function (v) { return f.apply(null, args.map(function (g) { return g(v); })); };
        }
        if (names) {
          var r = resolve(name, names);
          if (!r) throw new Error('"' + name + '" in "' + s + '" isn\'t a parameter, constant or earlier output');
          name = r;
        }
        used[name] = true;
        if (!(names && name in names) && name in CONSTS) { var k = CONSTS[name]; return function () { return k; }; }
        return postfix(function (v) { var x = v[name]; return typeof x === 'boolean' ? (x ? 1 : 0) : x; });
      }
      throw new Error('unexpected "' + t.v + '" in "' + s + '"');
    }
    /** data.Elbe[x-1], Elbe[i], series[k].value: a column or list read by position (rounded, kept in range) or a
     *  field read by name. Small models index the page's data table this way. */
    function postfix(f) {
      while (peek() && (peek().v === '[' || peek().v === '.')) {
        if (take().v === '.') {
          var mem = take();
          if (mem.t !== 'id') throw new Error('expected a name after "." in "' + s + '"');
          f = (function (g, m) {
            return function (v) {
              var o = g(v);
              if (o == null) return NaN;
              if (m in o) return o[m];
              var want = m.toLowerCase().replace(/_/g, '');  // data.elbe, data.Elbe_River
              for (var key in o) if (key.toLowerCase().replace(/[^a-z0-9]/g, '') === want) return o[key];
              return NaN;
            };
          })(f, mem.v);
        } else {
          var idx = ternary();
          take(']');
          f = (function (g, ix) {
            return function (v) {
              var o = g(v), i = Math.round(ix(v));
              if (o == null || !isFinite(i)) return NaN;
              if (Array.isArray(o)) { if (!o.length) return NaN; i = Math.max(0, Math.min(o.length - 1, i)); var x = o[i]; return typeof x === 'string' && x.trim() !== '' && !isNaN(+x) ? +x : x; }
              return o[i];
            };
          })(f, idx);
        }
      }
      return f;
    }
    function unary() {
      var t = peek();
      if (t && t.t === 'op' && (t.v === '-' || t.v === '+' || t.v === '!')) { p++; var a = unary(), op = t.v; return op === '-' ? function (v) { return -a(v); } : op === '!' ? function (v) { return a(v) ? 0 : 1; } : a; }
      var base = primary();
      if (peek() && peek().v === '^') { p++; var ex = unary(); return function (v) { return Math.pow(base(v), ex(v)); }; }  // right-assoc, binds tighter than unary minus on its left
      return base;
    }
    function binary(minPrec) {
      var left = unary();
      for (;;) {
        var t = peek();
        if (!t || t.t !== 'op' || !(t.v in BIN) || t.v === '^' || BIN[t.v] < minPrec) return left;
        p++;
        var op = t.v, right = binary(BIN[op] + 1), l = left;
        left = (function (l, r, op) {
          switch (op) {
            case '+': return function (v) { return l(v) + r(v); }; case '-': return function (v) { return l(v) - r(v); };
            case '*': return function (v) { return l(v) * r(v); }; case '/': return function (v) { return l(v) / r(v); };
            case '%': return function (v) { return l(v) % r(v); };
            case '<': return function (v) { return +(l(v) < r(v)); }; case '>': return function (v) { return +(l(v) > r(v)); };
            case '<=': return function (v) { return +(l(v) <= r(v)); }; case '>=': return function (v) { return +(l(v) >= r(v)); };
            case '==': return function (v) { return +(l(v) === r(v)); }; case '!=': return function (v) { return +(l(v) !== r(v)); };
            case '&&': return function (v) { return +(l(v) && r(v)); }; default: return function (v) { return +(l(v) || r(v)); };
          }
        })(l, right, op);
      }
    }
    function ternary() {
      var c = binary(1);
      if (peek() && peek().v === '?') { p++; var a = ternary(); take(':'); var b = ternary(); return function (v) { return c(v) ? a(v) : b(v); }; }
      return c;
    }
    if (!toks.length) throw new Error('an expression is empty');
    var fn = ternary();
    if (p < toks.length) throw new Error('unexpected "' + toks[p].v + '" in "' + s + '"');
    fn.vars = Object.keys(used);
    return fn;
  }

  // ---------- a spec: read leniently, checked strictly, with messages an AI can act on
  /** JSON as models write it: LaTeX backslashes that aren't JSON escapes (\lambda, \*), comments, trailing commas. */
  /** Backslashes made valid JSON, reading escape pairs left to right (\\ stays \\): one that isn't a JSON escape is
   *  doubled; with `words`, \f \t \n \r \b before a letter are taken as LaTeX (\frac, \theta, \nabla, \rho, \beta). */
  function fixEscapes(s, words) {
    return s.replace(/\\([\s\S])/g, function (m, c, i) {
      if (c === '\\' || c === '"' || c === '/') return m;
      if (c === 'u') return /^[0-9a-fA-F]{4}$/.test(s.substr(i + 2, 4)) ? m : '\\\\' + c;
      if ('bfnrt'.indexOf(c) >= 0 && !(words && /[a-zA-Z]/.test(s.charAt(i + 2)))) return m;
      return '\\\\' + c;
    });
  }
  /** TeX that went through JSON written with single backslashes: \frac became a form feed + "rac", \theta a tab,
   *  \nabla a newline, \rho a carriage return, \beta a backspace. Put the commands back. */
  var CTRL = { '\f': '\\f', '\t': '\\t', '\n': '\\n', '\r': '\\r', '\b': '\\b' };
  function untex(t) { return String(t == null ? '' : t).replace(/[\f\t\n\r\b](?=[a-zA-Z])/g, function (c) { return CTRL[c]; }); }
  /** The same inside $...$ in prose (a newline outside maths is a real paragraph break). */
  function untexProse(t) {
    return String(t == null ? '' : t).replace(/\$\$[\s\S]+?\$\$|\$[^$]+\$/g, untex).replace(/[\f\b]/g, function (c) { return CTRL[c]; });
  }
  // line and block comments outside strings removed (models annotate their JSON: "eps0": 8.85e-12,  // F/m)
  function stripComments(s) {
    var out = '', i = 0, inStr = false;
    while (i < s.length) {
      var c = s[i];
      if (inStr) { out += c; if (c === '\\') { out += s[i + 1] || ''; i += 2; continue; } if (c === '"') inStr = false; i++; continue; }
      if (c === '"') { inStr = true; out += c; i++; continue; }
      if (c === '/' && s[i + 1] === '/') { while (i < s.length && s[i] !== '\n') i++; continue; }
      if (c === '/' && s[i + 1] === '*') { var j = s.indexOf('*/', i + 2); i = j < 0 ? s.length : j + 2; continue; }
      out += c; i++;
    }
    return out;
  }
  function readJSON(s) {
    s = s.replace(/[“”]/g, '"').replace(/,\s*([}\]])/g, '$1');
    try { return JSON.parse(s); } catch (e1) {
      var t = stripComments(s).replace(/,\s*([}\]])/g, '$1');
      try { return JSON.parse(fixEscapes(t, false)); } catch (e2) {
        try { return JSON.parse(fixEscapes(t, true)); } catch (e3) { throw new Error('the page spec is not valid JSON (' + e1.message + ')'); }
      }
    }
  }
  /** opts.lenient: build what can be built, list what couldn't in spec.issues (the page still shows, and the AI is
   *  asked to fix the rest); otherwise the first problem throws, with a message the AI can act on. */
  function parse(text, opts) {
    var s = String(text || '').trim().replace(/^```[a-z]*\s*/i, '').replace(/```\s*$/, '');
    var spec = readJSON(s);
    if (!spec || typeof spec !== 'object' || Array.isArray(spec)) throw new Error('the page spec must be a JSON object with "title"');
    return validate(spec, opts);
  }
  var arr = function (x) { return x == null ? [] : Array.isArray(x) ? x : [x]; };
  function ident(x) { var s = degreek(String(x == null ? '' : x)).trim().replace(/[^A-Za-z0-9_]+/g, '_').replace(/^_+|_+$/g, ''); return /^\d/.test(s) ? '_' + s : s; }
  /** Ids written with spaces or symbols ("drive freq") become identifiers, in the expressions that use them too. */
  function tidyIds(spec) {
    var ren = {};
    ['params', 'outputs', 'results'].forEach(function (k) {
      arr(spec[k]).forEach(function (q) {
        if (!q || typeof q !== 'object') return;
        var raw = q.id != null ? q.id : q.name != null ? q.name : q.label;
        if (raw == null) return;
        var id = ident(raw);
        if (id && id !== String(raw)) ren[String(raw)] = id;
        q.id = id;
      });
    });
    var keys = Object.keys(ren).sort(function (a, b) { return b.length - a.length; });
    if (!keys.length) return;
    var fix = function (e) {
      if (typeof e !== 'string') return e;
      keys.forEach(function (k) { e = e.split(k).join(ren[k]); });
      return e;
    };
    arr(spec.outputs || spec.results).forEach(function (o) { if (o) o.expr = fix(o.expr); });
    arr(spec.charts).forEach(function (c) {
      if (!c) return;
      if (c.x) { if (c.x.id) c.x.id = ident(fix(c.x.id)); c.x.from = fix(c.x.from); c.x.to = fix(c.x.to); }
      if (c.marker) c.marker = ident(fix(c.marker));
      arr(c.series).forEach(function (q) { if (q) q.expr = fix(q.expr); });
      if (c.expr) c.expr = fix(c.expr);
    });
    if (spec.simulate) {
      var sm = spec.simulate;
      ['init', 'deriv', 'derivatives', 'rates', 'state'].forEach(function (k) { if (sm[k]) Object.keys(sm[k]).forEach(function (v) { sm[k][v] = fix(sm[k][v]); }); });
    }
  }
  // ---------- populations written as recurrences: W(t) = W(t-1) + ...
  // A small model often writes a population as a result that refers to its own previous value (W(t-1), M[t-1],
  // W_prev) and charts W(t) against time, with no simulation. Those results are the simulation's variables: each
  // becomes a state whose rate is the step it describes (new value minus old), its start value comes from the spec
  // when given, the time charts are drawn by the simulation and a chart of one population against the other becomes
  // its phase portrait. Whether the equations make sense is checked afterwards (knownModel), like a simulation the
  // model declared itself.
  function prevRe(id) {
    var q = id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    return new RegExp('(^|[^A-Za-z0-9_])(?:' + q + '\\s*[([]\\s*(?:t|n|k|i|step)\\s*-\\s*1\\s*[)\\]]|' + q + '_(?:prev|old|last)|(?:prev|old|last)_' + q + ')(?![A-Za-z0-9_])', 'g');
  }
  function nowRe(id) {
    var q = id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    return new RegExp('(^|[^A-Za-z0-9_])' + q + '\\s*[([]\\s*(?:t|n|k|i|step)\\s*[)\\]]', 'g');
  }
  function recurrencesToSim(spec) {
    if (spec.simulate && simStates(spec.simulate).length) return;
    var outs = arr(spec.outputs || spec.results).filter(function (o) { return o && (o.id || o.name) && typeof o.expr === 'string'; });
    var ids = outs.map(function (o) { return String(o.id || o.name); });
    var rec = outs.filter(function (o) { var id = String(o.id || o.name); prevRe(id).lastIndex = 0; return prevRe(id).test(o.expr); });
    if (!rec.length) return;
    var states = rec.map(function (o) { return String(o.id || o.name); });
    var plain = function (e) {  // W(t-1), W[t-1], W_prev, W(t) -> W
      e = String(e == null ? '' : e);
      ids.forEach(function (id) { e = e.replace(prevRe(id), '$1' + id).replace(nowRe(id), '$1' + id); });
      return e;
    };
    var given = Object.assign({}, spec.initial || {}, spec.init || {}, spec.start || {});
    var paramIds = arr(spec.params).map(function (q) { return q && (q.id || q.name); }).filter(Boolean);
    var init = {}, der = {}, labels = {};
    rec.forEach(function (o) {
      var id = String(o.id || o.name);
      var start = given[id] != null ? given[id] : null;
      if (start == null) paramIds.forEach(function (q) { if (start == null && new RegExp('^(?:' + id + '_?0|' + id + '_?init|init_?' + id + '|initial_?' + id + ')$', 'i').test(q)) start = q; });
      init[id] = start != null ? String(start) : '10';
      der[id] = '(' + plain(o.expr) + ')-(' + id + ')';
      labels[id] = String(o.label || id).replace(/\s*population\s*$/i, '') || id;
    });
    spec.outputs = arr(spec.outputs || spec.results).filter(function (o) { return !(o && states.indexOf(String(o.id || o.name)) >= 0); });
    delete spec.results;
    var tEnd = 40, title = '', phase = null;
    spec.charts = arr(spec.charts).filter(function (c) {
      if (!c) return false;
      var cx = c.x && (c.x.id || c.x.var), cy = c.y && (c.y.id || c.y.var);
      if (cx && cy && states.indexOf(String(cx)) >= 0 && states.indexOf(String(cy)) >= 0) { phase = [String(cx), String(cy)]; return false; }
      if (cx && /^(t|time|days?|years?|yrs?|hours?|s|steps?|generations?|n)$/i.test(String(cx))) {
        if (isFinite(+(c.x.to != null ? c.x.to : c.x.max))) tEnd = +(c.x.to != null ? c.x.to : c.x.max);
        if (!title && c.title) title = c.title;
        // the simulation draws the populations; a series that only rewrites them, or a term of them, goes with it
        arr(c.series).forEach(function (q) { if (q) q.expr = plain(q.expr); });
        return !arr(c.series).every(function (q) { return q && states.some(function (k) { return refs(q.expr, k); }); });
      }
      return true;
    });
    spec.simulate = { title: title || 'Simulation', init: init, deriv: der, t: { to: tEnd }, plot: states, labels: labels,
      phase: phase, fromRecurrence: true };
  }
  /** A simulation the app built from recurrences, run once with the sliders where they start: true when it goes
   *  nowhere sensible (a population below zero, numbers that blow up or aren't numbers, nothing changing). */
  function recurrenceBroken(spec, names) {
    var sim = spec.simulate;
    if (!sim || !sim.fromRecurrence) return false;
    try {
      var env = { t: 0 }, sn = { t: true };
      Object.keys(names).forEach(function (k) { sn[k] = true; });
      arr(spec.params).forEach(function (q) { var id = q && (q.id || q.name); if (id) env[id] = q.value != null ? +q.value : (+q.min + +q.max) / 2; });
      var cs = spec.constants || {};
      Object.keys(cs).forEach(function (k) { env[k] = typeof cs[k] === 'number' ? cs[k] : +(cs[k] && cs[k].value != null ? cs[k].value : cs[k]); });
      var vs = Object.keys(sim.init);
      vs.forEach(function (k) { sn[k] = true; });
      var der = vs.map(function (k) { return compile(String(sim.deriv[k]), sn); });
      var y = vs.map(function (k) { return compile(String(sim.init[k]), sn)(env); });
      var tEnd = +((sim.t && sim.t.to) || 40), n = 400, dt = tEnd / n, y0 = y.slice(), moved = 0;
      for (var i = 0; i < n; i++) {
        vs.forEach(function (k, j) { env[k] = y[j]; });
        env.t = i * dt;
        var d = der.map(function (f) { return f(env); });
        y = y.map(function (v, j) { return v + dt * d[j]; });
        if (y.some(function (v) { return !isFinite(v) || v < -1e-9 || Math.abs(v) > 1e9; })) return true;
        y.forEach(function (v, j) { moved = Math.max(moved, Math.abs(v - y0[j]) / (Math.abs(y0[j]) + 1e-9)); });
      }
      return moved < 1e-3;
    } catch (e) { return true; }
  }

  // ---------- simulations a small model names but writes wrong: the app knows the standard equations
  function simStates(sim) {
    var der = sim.deriv || sim.derivatives || sim.rates || {}, init = sim.init || sim.state || {};
    var ks = Object.keys(der).filter(function (k) { return k !== 't'; });
    return ks.length ? ks : Object.keys(init);
  }
  function refs(expr, name) { return new RegExp('(^|[^A-Za-z0-9_])' + name + '([^A-Za-z0-9_]|$)').test(String(expr == null ? '' : expr)); }
  /** {vars, init, deriv, note} with expressions as text, or null when no known model fits. `has(name)`: a slider or
   *  constant of the page. */
  function knownModel(spec, has, all) {
    var sim = spec.simulate || {}, der = sim.deriv || sim.derivatives || sim.rates || {};
    var broken = recurrenceBroken(spec, (all || []).reduce(function (m, k) { m[k] = true; return m; }, {}));
    var states = simStates(sim), low = {}, text = [spec.title, spec.intro, sim.title].join(' ').toLowerCase();
    states.forEach(function (k) { low[k.toLowerCase()] = k; });
    var pick = function () { for (var i = 0; i < arguments.length; i++) if (has(arguments[i])) return arguments[i]; return null; };
    var wrong = function (k, needs) { var e = der[k]; return broken || e == null || !needs.every(function (n) { return refs(e, n); }); };
    /** A slider named for a role and one population: birthM, prey_birth, deathW. */
    var named = function (words, key) {
      var low = (all || []).map(function (n) { return [n, n.toLowerCase()]; });
      var hit = low.filter(function (p) { return words.some(function (w) { return p[1].indexOf(w) >= 0; }) && key && (p[0].slice(-key.length) === key || p[0].slice(0, key.length) === key); })[0];
      return hit ? hit[0] : null;
    };
    var outIds = {};
    arr(spec.outputs || spec.results).forEach(function (o) { if (o && (o.id || o.name)) outIds[String(o.id || o.name).toLowerCase()] = String(o.id || o.name); });
    var epi = /\b(sir|sird|seir|epidemic|outbreak|infect\w*|vaccinat\w*)\b/.test(text);
    if ((low.s && low.i && low.r) || epi && ((low.s && low.i) || (outIds.s && outIds.i))) {
      // S, I, R written as formulas, with no simulation of them: the app builds it
      if (!(low.s && low.i)) { low.s = outIds.s; low.i = outIds.i; low.r = outIds.r || 'R'; der = {}; }
      var S = low.s || 'S', I = low.i || 'I', R = low.r || 'R';
      if (!(wrong(S, [S, I]) || wrong(I, [S, I]) || (low.r && wrong(R, [I])))) return null;
      var gammaE = pick('gamma') || (pick('recovery_days', 'T_rec', 'Trec', 'D') ? '1/' + pick('recovery_days', 'T_rec', 'Trec', 'D') : '0.1');
      var R0 = pick('R0', 'R_0', 'r0');
      var betaE = R0 ? '(' + R0 + ')*(' + gammaE + ')' : pick('beta') || '(2.5)*(' + gammaE + ')';
      var NE = pick('N', 'population', 'N0');
      var vE = pick('v', 'vacc', 'vaccination', 'vaccinated', 'p_vacc', 'coverage') || '0';
      // no population size: everything in fractions of the population (an I0 of 10 people means nothing then)
      var I0E = NE ? pick('I0', 'I_0', 'i0') || '(0.001*' + NE + ')' : '0.001';
      NE = NE || '1';
      return { vars: [S, I, R], init: { S: '(1-' + vE + ')*(' + NE + '-' + I0E + ')', I: I0E, R: '(' + vE + ')*(' + NE + ')' },
        deriv: { S: '-(' + betaE + ')*' + S + '*' + I + '/(' + NE + ')', I: '(' + betaE + ')*' + S + '*' + I + '/(' + NE + ')-(' + gammaE + ')*' + I,
          R: '(' + gammaE + ')*' + I }, names: { S: S, I: I, R: R },
        // what decides the curve: an outbreak only when the effective R is above 1
        extra: R0 ? [{ id: 'R_eff', label: 'Effective reproduction number', expr: '(' + R0 + ')*(1-(' + vE + '))',
                       note: 'Above 1 the infection spreads; at or below 1 it dies out' },
                     { id: 'herd', label: 'Vaccination needed for herd immunity', expr: 'max(0, 1-1/(' + R0 + '))*100', unit: '%' }] : [],
        tEnd: 200, note: 'the simulation uses the standard SIR equations (the ones in the answer didn\'t hold together)' };
    }
    if (low.x && (low.v || low.xdot || low.p) && /oscillat|spring|pendulum|harmonic|damp/.test(text)) {
      var X = low.x, V = low.v || low.xdot || low.p;
      if (!(wrong(X, [V]) || wrong(V, [X]))) return null;
      var w = pick('omega', 'w0', 'omega0') ? pick('omega', 'w0', 'omega0') : pick('k') && pick('m') ? 'sqrt(k/m)' : '1';
      var zeta = pick('zeta', 'damping') ? pick('zeta', 'damping') : pick('c', 'b') && pick('m') && pick('k') ? '(' + pick('c', 'b') + ')/(2*sqrt(k*m))' : '0.1';
      return { vars: [X, V], init: { x: pick('x0', 'A', 'amplitude') || '1', v: pick('v0') || '0' },
        deriv: { x: V, v: '-2*(' + zeta + ')*(' + w + ')*' + V + '-(' + w + ')^2*' + X }, names: { x: X, v: V },
        tEnd: 40, note: 'the simulation uses the standard damped oscillator (the equations in the answer didn\'t hold together)' };
    }
    // predator and prey (Lotka-Volterra): two populations, one eating the other
    if (states.length === 2 && /\b(predat\w*|prey|lotka|volterra|wol(?:f|ves)|moose|fox(?:es)?|rabbits?|hares?|lynx|sharks?|fish|owls?|mice|deer|elk|cats?|birds?)\b/.test(text)) {
      // told apart by what they are called: "Wolves population" (W) is the predator, "Moose" (M) the prey
      var PREY_RE = /prey|moose|rabbit|hare|deer|elk|mice|mouse|fish|sheep|caribou|zebra|^x$|^n1$|^h$/i;
      var PRED_RE = /predat|wol(?:f|ves)|fox|lynx|shark|owl|cats?$|lion|^y$|^p$|^n2$/i;
      var labelOf = function (k) { return String((sim.labels || {})[k] || k); };
      var preyK = states.filter(function (k) { return PREY_RE.test(labelOf(k)) || PREY_RE.test(k); })[0]
        || states.filter(function (k) { return !(PRED_RE.test(labelOf(k)) || PRED_RE.test(k)); })[0] || states[0];
      var predK = states.filter(function (k) { return k !== preyK; })[0];
      if (!(wrong(preyK, [preyK, predK]) || wrong(predK, [preyK, predK]))) return null;
      var al = pick('alpha', 'prey_birth', 'birth', 'birth_rate', 'a', 'r') || named(['birth', 'growth'], preyK) || '1';
      var be = pick('beta', 'predation', 'predation_rate', 'attack', 'b') || named(['pred', 'attack', 'kill', 'hunt'], predK) || named(['pred', 'attack'], preyK) || '0.1';
      var de = pick('delta', 'efficiency', 'conversion', 'growth', 'predator_growth', 'c') || named(['conv', 'effic', 'birth', 'growth'], predK) || '0.075';
      var ga = pick('gamma', 'death', 'death_rate', 'predator_death', 'mortality', 'd', 'm') || named(['death', 'mort'], predK) || '1.5';
      // a predator's "birth" slider set as a per-capita rate is far too big for the conversion term: kept in scale
      if (de !== '0.075' && named(['birth', 'growth'], predK) === de) de = '(' + de + ')/20';
      var init = {};
      init[preyK] = pick(preyK + '0', preyK + '_0', 'prey0', 'x0') || '10';
      init[predK] = pick(predK + '0', predK + '_0', 'predator0', 'y0') || '5';
      var der2 = {};
      der2[preyK] = '(' + al + ')*' + preyK + '-(' + be + ')*' + preyK + '*' + predK;
      der2[predK] = '(' + de + ')*' + preyK + '*' + predK + '-(' + ga + ')*' + predK;
      var nm = {}; nm[preyK] = preyK; nm[predK] = predK;
      return { vars: [preyK, predK], init: init, deriv: der2, names: nm,
        // where the two populations would stay put: the centre the cycles go round
        extra: [{ id: 'prey_eq', label: 'Prey at balance', expr: '(' + ga + ')/(' + de + ')' },
                { id: 'pred_eq', label: 'Predators at balance', expr: '(' + al + ')/(' + be + ')' }],
        tEnd: 40, note: 'the simulation uses the standard predator-prey (Lotka-Volterra) equations (the ones in the answer didn\'t hold together)' };
    }
    if (states.length === 1 && /logistic|carrying capacity/.test(text)) {
      var P = states[0];
      if (!wrong(P, [P])) return null;
      return { vars: [P], init: { p: pick('N0', 'P0', 'n0') || '10' }, deriv: { p: '(' + (pick('r', 'growth') || '0.5') + ')*' + P + '*(1-' + P + '/(' + (pick('K', 'capacity') || '1000') + '))' },
        names: { p: P }, tEnd: 30, note: 'the simulation uses the logistic growth equation (the one in the answer didn\'t hold together)' };
    }
    if (states.length === 1 && /decay|half-?life|radioactiv/.test(text)) {
      var Q = states[0];
      if (!wrong(Q, [Q])) return null;
      var lam = pick('lambda', 'k_decay') || (pick('half_life', 't_half', 'T_half') ? 'log(2)/' + pick('half_life', 't_half', 'T_half') : '0.1');
      return { vars: [Q], init: { q: pick('N0', 'n0') || '1000' }, deriv: { q: '-(' + lam + ')*' + Q }, names: { q: Q }, tEnd: 50,
        note: 'the simulation uses the standard decay equation (the one in the answer didn\'t hold together)' };
    }
    return null;
  }
  /** A name an answer uses but never defines, that is plainly a scale factor (A, A0, I0, amplitude): taken as 1,
   *  and said so on the page. */
  var ASSUMABLE = /^(A|A0|A_0|B|C|K|I0|I_0|E0|E_0|amp|amplitude|scale|norm|N0|P0)$/;

  function validate(spec, opts) {
    var lenient = !!(opts && opts.lenient), issues = [];
    // in lenient mode a piece that can't be built is left out and noted, instead of stopping the whole page
    var attempt = function (what, fn) { if (!lenient) return fn(); try { return fn(); } catch (e) { issues.push(what + ': ' + e.message); return undefined; } };
    if (!spec.title || typeof spec.title !== 'string') {
      if (!lenient) throw new Error('the page spec needs a "title"');
      spec.title = 'Interactive page';
    }
    tidyIds(spec);
    recurrencesToSim(spec);
    var names = {}, out = { title: spec.title, kicker: spec.kicker || '', intro: untexProse(spec.intro || spec.subtitle || ''), constants: {}, params: [], toggles: [],
      outputs: [], equations: [], charts: [], simulate: null, data: null, tables: {}, sections: [], takeaways: arr(spec.takeaways).map(untexProse) };
    out.notes = [];
    // the simulation's numbers (N, beta, gamma, a starting value called "init") are the page's constants too: a small
    // model used them in its results and lost them
    if (spec.simulate && (spec.simulate.init || spec.simulate.state)) {
      var sinit = spec.simulate.init || spec.simulate.state, sstates = simStates(spec.simulate);
      Object.keys(sinit).forEach(function (k) {
        var v = +sinit[k];
        if (sstates.indexOf(k) < 0 && /^[A-Za-z_]\w*$/.test(k) && isFinite(v) && !(spec.constants && k in spec.constants)) {
          spec.constants = spec.constants || {};
          spec.constants[k] = v;
        }
      });
    }
    var consts = spec.constants || {};
    Object.keys(consts).forEach(function (k) { attempt('constant "' + k + '"', function () {
      if (!/^[A-Za-z_]\w*$/.test(k)) throw new Error('constant name "' + k + '" must be a plain identifier');
      var v = typeof consts[k] === 'number' ? consts[k] : typeof consts[k] === 'object' && consts[k] ? consts[k].value : parseFloat(consts[k]);
      if (!isFinite(v)) throw new Error('constant "' + k + '" must be a number');
      out.constants[k] = v; names[k] = true;
    }); });
    arr(spec.params).forEach(function (q, i) { attempt('param ' + (i + 1), function () {
      var id = q && (q.id || q.name);
      if (!id || !/^[A-Za-z_]\w*$/.test(id)) throw new Error('params[' + i + '] needs an "id" that is a plain identifier (like "Te")');
      if (q.type === 'toggle' || q.type === 'bool' || typeof q.value === 'boolean') { out.toggles.push({ id: id, label: q.label || id, value: !!q.value }); names[id] = true; return; }
      var min = +q.min, max = +q.max, v = q.value != null ? +q.value : (min + max) / 2;
      if (!isFinite(min) || !isFinite(max) || !(max > min)) throw new Error('param "' + id + '" needs numbers "min" < "max"');
      if (!isFinite(v)) v = (min + max) / 2;
      var log = !!q.log && min > 0;  // a log scale can't start at 0: it's shown on a plain scale instead
      out.params.push({ id: id, label: q.label || id, min: min, max: max, value: Math.min(max, Math.max(min, v)), step: q.step, unit: q.unit || '', log: log, hint: q.hint || '' });
      names[id] = true;
    }); });
    var data = spec.data;
    if (data) attempt('the data table', function () {
      var cols = arr(data.columns), rows = arr(data.rows);
      if (!cols.length || !rows.length) throw new Error('"data" needs "columns" (names) and "rows" (lists of values)');
      rows.forEach(function (r, i) { if (!Array.isArray(r) || r.length !== cols.length) throw new Error('data row ' + (i + 1) + ' has ' + (Array.isArray(r) ? r.length : 0) + ' values, but there are ' + cols.length + ' columns'); });
      out.data = { columns: cols.map(String), rows: rows, caption: data.caption || '' };
      var tab = {};
      cols.forEach(function (c, j) {
        var col = rows.map(function (r) { var x = r[j]; return typeof x === 'string' && x.trim() !== '' && !isNaN(+x) ? +x : x; });
        tab[String(c)] = col;
        var id = ident(c);
        if (id && !names[id]) { out.tables[id] = col; names[id] = true; }
      });
      out.tables.data = tab; names.data = true;
    });
    var km = knownModel(spec, function (n) { return !!names[n]; }, Object.keys(names));
    if (km && !spec.simulate) spec.simulate = {};
    arr(spec.outputs || spec.results).forEach(function (o, i) { attempt('result "' + ((o && (o.label || o.id)) || i + 1) + '"', function () {
      var id = o && (o.id || o.name);
      if (km && km.vars.indexOf(id) >= 0) return;  // a result named like the model's variable, made up: the simulation shows it
      if (!id || !/^[A-Za-z_]\w*$/.test(id)) throw new Error('outputs[' + i + '] needs an "id" that is a plain identifier');
      if (o.expr == null) throw new Error('output "' + id + '" needs an "expr"');
      var fn;
      for (var tries = 0; ; tries++) {
        try { fn = compile(o.expr, names); break; } catch (e) {
          var m = /"([A-Za-z_]\w*)" in "[^"]*" isn't a parameter/.exec(e.message);
          if (!m || tries > 3 || !ASSUMABLE.test(m[1]) || !lenient) throw e;
          out.constants[m[1]] = 1; names[m[1]] = true;
          out.notes.push('"' + m[1] + '" isn\'t given in the answer, so it is taken as 1');
        }
      }
      out.outputs.push({ id: id, label: o.label || id, unit: o.unit || '', fn: fn, expr: o.expr, note: o.note || '', tex: o.tex || '', hidden: !!o.hidden });
      names[id] = true;
    }); });
    if (km && km.extra) km.extra.forEach(function (o) { attempt('result "' + o.label + '"', function () {
      out.outputs.push({ id: o.id, label: o.label, unit: o.unit || '', fn: compile(o.expr, names), expr: o.expr, note: o.note || '', tex: '', hidden: false });
      names[o.id] = true;
    }); });
    arr(spec.equations).forEach(function (q) {
      if (!q) return;
      out.equations.push(typeof q === 'string' ? { tex: untex(q), label: '' } : { tex: untex(q.tex || q.equation || ''), label: q.label || '' });
    });
    var simVars = km ? km.vars : spec.simulate ? simStates(spec.simulate) : [];
    arr(spec.charts).forEach(function (c, i) { attempt('chart "' + ((c && c.title) || i + 1) + '"', function () {
      if (!c) return;
      var cx = c.x && (c.x.id || c.x.var);
      if (simVars.length && cx && /^(t|time|days?|years?|hours?|s)$/i.test(String(cx))
          && arr(c.series).length && arr(c.series).every(function (q) { return q && simVars.some(function (k) { return refs(q.expr, k); }); })) {
        spec.simulate = spec.simulate || {};
        spec.simulate.plot = arr(spec.simulate.plot).length ? spec.simulate.plot : arr(c.series).map(function (q) {
          return simVars.filter(function (k) { return refs(q.expr, k); })[0]; });
        if (!spec.simulate.title && c.title) spec.simulate.title = c.title;
        return;  // the simulation draws it
      }
      var type = c.type || (c.x && c.x.id ? 'line' : 'bar');
      var ch = { title: c.title || '', type: type, ylabel: (c.y && c.y.label) || c.ylabel || '', ylog: !!(c.y && c.y.log) || !!c.ylog, note: c.note || '' };
      if (c.x && (c.x.id || c.x.var)) {
        var xid = c.x.id || c.x.var, sc = Object.assign({}, names); sc[xid] = true;
        var from = c.x.from != null ? c.x.from : c.x.min, to = c.x.to != null ? c.x.to : c.x.max;
        var slider = out.params.filter(function (q) { return q.id === xid; })[0];
        if (slider && from == null) from = slider.min;  // plotted against a slider: its own range when none is given
        if (slider && to == null) to = slider.max;
        ch.x = { id: xid, label: c.x.label || xid, log: !!c.x.log, n: Math.min(2000, Math.max(10, +(c.x.n || c.x.steps) || 200)) };
        ch.x.from = typeof from === 'string' ? compile(from, names) : (function (k) { return function () { return k; }; })(+from);
        ch.x.to = typeof to === 'string' ? compile(to, names) : (function (k) { return function () { return k; }; })(+to);
        if (from == null || to == null) throw new Error('chart ' + (i + 1) + ' needs "x": {"id", "from", "to"}');
        ch.series = arr(c.series || c.y && c.y.series || (c.expr ? [{ expr: c.expr, label: c.label }] : [])).map(function (s, j) {
          if (!s || s.expr == null) throw new Error('chart ' + (i + 1) + ' series ' + (j + 1) + ' needs an "expr"');
          return { label: s.label || 'series ' + (j + 1), fn: compile(s.expr, sc) };
        });
        if (!ch.series.length) throw new Error('chart ' + (i + 1) + ' needs "series": [{"label", "expr"}]');
        ch.marker = c.marker && names[c.marker] ? c.marker : null;
        // the x-axis is one of the sliders: the chart sweeps it, recomputing every result at each point (plotting
        // "Debye length" against the density slider drew a flat line before), on the slider's own scale
        var swept = out.params.filter(function (q) { return q.id === xid; })[0];
        if (swept) { ch.sweeps = true; if (!c.x.log && swept.log) ch.x.log = true; if (!ch.marker) ch.marker = xid; }
      } else if (c.labels || c.series) {  // a bar chart of given numbers
        ch.labels = arr(c.labels).map(String);
        ch.series = arr(c.series).map(function (s, j) { return { label: s.label || 'series ' + (j + 1), values: arr(s.values).map(Number) }; });
        if (!ch.labels.length || !ch.series.length) throw new Error('chart ' + (i + 1) + ' needs "labels" and "series": [{"label", "values"}]');
      } else if (c.from === 'data' || c.column || c.columns) {
        if (!out.data) throw new Error('chart ' + (i + 1) + ' uses "data", but the spec has no "data" table');
        var cs = arr(c.columns || c.column || c.y);
        cs.forEach(function (n) { if (out.data.columns.indexOf(n) < 0) throw new Error('chart ' + (i + 1) + ': there is no data column "' + n + '" (columns are: ' + out.data.columns.join(', ') + ')'); });
        ch.dataColumns = cs.length ? cs : out.data.columns.slice(1);
        ch.switchable = c.switchable !== false && ch.dataColumns.length > 1;
      } else throw new Error('chart ' + (i + 1) + ' needs either "x" with "series" (a curve), "labels" with "series" (bars), or "columns" from "data"');
      out.charts.push(ch);
    }); });
    if (spec.simulate) {  // a model the app knows, when the answer's equations don't hold together
      if (km) {
        var oldPlot = arr(spec.simulate.plot);
        var ini = {}, der0 = {};
        Object.keys(km.names).forEach(function (k) { ini[km.names[k]] = km.init[k]; der0[km.names[k]] = km.deriv[k]; });
        spec.simulate = { title: spec.simulate.title || 'Simulation', init: ini, deriv: der0,
          t: { to: (spec.simulate.t && (spec.simulate.t.to || spec.simulate.t.end)) || km.tEnd },
          plot: oldPlot.filter(function (k) { return k in ini; }).length ? oldPlot : km.vars, labels: spec.simulate.labels,
          tlabel: spec.simulate.tlabel, ylabel: spec.simulate.ylabel,
          phase: (spec.simulate.phase || []).every(function (k) { return k in ini; }) ? spec.simulate.phase : null };
        out.notes.push(km.note);
      }
    }
    if (spec.simulate) attempt('the simulation', function () {
      var sim = spec.simulate, init = sim.init || sim.state, der = sim.deriv || sim.derivatives || sim.rates;
      if (!init || !der) throw new Error('"simulate" needs "init" (start values) and "deriv" (d/dt of each variable)');
      var vs = Object.keys(init), sn = Object.assign({ t: true }, names);
      vs.forEach(function (k) { sn[k] = true; });
      var tEnd = sim.t && (sim.t.to != null ? sim.t.to : sim.t.end) != null ? (sim.t.to != null ? sim.t.to : sim.t.end) : sim.tEnd;
      if (tEnd == null) throw new Error('"simulate" needs "t": {"to": end time}');
      out.simulate = { title: sim.title || 'Simulation', vars: vs, init: vs.map(function (k) { return compile(String(init[k]), names); }),
        deriv: vs.map(function (k) { if (der[k] == null) throw new Error('"simulate" has no "deriv" for "' + k + '"'); return compile(String(der[k]), sn); }),
        tEnd: typeof tEnd === 'string' ? compile(tEnd, names) : (function (k) { return function () { return k; }; })(+tEnd),
        n: Math.min(20000, Math.max(50, +(sim.t && sim.t.n || sim.steps) || 1500)),
        plot: arr(sim.plot).filter(function (k) { return vs.indexOf(k) >= 0; }), labels: sim.labels || {}, tlabel: sim.tlabel || 't',
        ylabel: sim.ylabel || '', phase: Array.isArray(sim.phase) && sim.phase.length === 2 ? sim.phase : null };
      if (!out.simulate.plot.length) out.simulate.plot = vs.slice(0, 3);
    });
    arr(spec.sections).forEach(function (s) { if (s) out.sections.push(typeof s === 'string' ? { heading: '', text: untexProse(s) } : { heading: s.heading || s.title || '', text: untexProse(s.text || s.body || '') }); });
    if (!out.params.length && !out.outputs.length && !out.charts.length && !out.simulate && !out.data && !out.sections.length
        && !(lenient && (out.takeaways.length || out.equations.length || out.intro)))
      throw new Error('the page spec has nothing to show: add "params" and "outputs", "charts", "simulate", "data" or "sections"');
    out.names = names;
    out.issues = issues;
    return out;
  }

  // ---------- text: a little Markdown, with $math$ left for KaTeX
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function inline(s) {
    var math = [];
    s = String(s).replace(/\$\$[\s\S]+?\$\$|\$[^$\n]+\$|\\\([\s\S]+?\\\)/g, function (m) { math.push(m); return '\u0000' + (math.length - 1) + '\u0000'; });
    s = esc(s).replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>').replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
      .replace(/`([^`]+)`/g, '<code>$1</code>');
    return s.replace(/\u0000(\d+)\u0000/g, function (_, i) { return esc(math[+i]); });
  }
  function md(text) {
    return String(text || '').split(/\n\s*\n/).map(function (b) {
      var lines = b.split('\n');
      if (lines.every(function (l) { return /^\s*[-*] /.test(l); })) return '<ul>' + lines.map(function (l) { return '<li>' + inline(l.replace(/^\s*[-*] /, '')) + '</li>'; }).join('') + '</ul>';
      return '<p>' + inline(b) + '</p>';
    }).join('');
  }

  // ---------- building the page (inside the frame)
  function h(tag, cls, html) { var n = document.createElement(tag); if (cls) n.className = cls; if (html != null) n.innerHTML = html; return n; }
  function render(spec, root) {
    var rb = window.rb;
    root = root || document.body;
    var main = h('main', 'page');
    var hero = h('header', 'hero reveal');
    hero.append(h('div', 'kicker', esc(spec.kicker || (spec.params.length ? 'Interactive explainer' : 'Overview'))), h('h1', '', esc(spec.title)));
    if (spec.intro) hero.append(h('div', 'lede', md(spec.intro)));
    main.append(hero);

    var vals = {};
    Object.keys(spec.constants).forEach(function (k) { vals[k] = spec.constants[k]; });
    Object.keys(spec.tables || {}).forEach(function (k) { vals[k] = spec.tables[k]; });  // data.Elbe[x-1] in a formula
    var controls = null, outBox = h('div', 'stack');
    if (spec.params.length || spec.toggles.length) {
      controls = h('aside', 'card');
      controls.append(h('h4', '', 'Adjust'));
      spec.params.forEach(function (q) {
        var s = document.createElement('rb-slider');
        s.setAttribute('name', q.id); s.setAttribute('label', esc(q.label)); s.setAttribute('min', q.min); s.setAttribute('max', q.max);
        s.setAttribute('value', q.value); if (q.step) s.setAttribute('step', q.step); if (q.unit) s.setAttribute('unit', q.unit);
        if (q.log) s.setAttribute('log', ''); if (q.hint) s.setAttribute('hint', q.hint);
        controls.append(s);
      });
      spec.toggles.forEach(function (q) {
        var t = document.createElement('rb-toggle');
        t.setAttribute('name', q.id); t.setAttribute('label', esc(q.label)); if (q.value) t.setAttribute('checked', '');
        var w = h('div'); w.style.margin = '6px 0 10px'; w.append(t); controls.append(w);
      });
    }
    var shown = spec.outputs.filter(function (o) { return !o.hidden; });
    var stats = shown.length ? h('div', 'grid-3') : null;
    var statEls = {};
    shown.forEach(function (o) {
      var s = document.createElement('rb-stat');
      s.setAttribute('label', esc(o.label)); if (o.unit) s.setAttribute('unit', o.unit); if (o.note) s.setAttribute('sub', o.note);
      statEls[o.id] = s; stats.append(s);
    });
    if (stats) outBox.append(stats);

    var charts = [];
    function chartCard(title, note) {
      var card = h('div', 'chart reveal');
      if (title) card.append(h('div', 'title', esc(title)));
      var cv = document.createElement('canvas'); card.append(cv);
      if (note) card.append(h('div', 'muted', md(note)));
      outBox.append(card);
      return cv;
    }
    spec.charts.forEach(function (c) {
      if (!window.Chart) return;
      if (c.dataColumns) {
        var cv0 = chartCard(c.title, c.note), col = c.dataColumns[0];
        var bar = null;
        if (c.switchable) {
          bar = h('div', 'seg');
          c.dataColumns.forEach(function (n, i) {
            var b = h('button', '', esc(n)); b.type = 'button'; b.setAttribute('aria-pressed', String(i === 0));
            b.addEventListener('click', function () { [].forEach.call(bar.children, function (x) { x.setAttribute('aria-pressed', String(x === b)); }); col = n; draw(); });
            bar.append(b);
          });
          cv0.parentElement.insertBefore(bar, cv0); bar.style.marginBottom = '12px';
        }
        var ci = spec.data.columns.indexOf.bind(spec.data.columns);
        var ch0 = rb.chart(cv0, { type: c.type === 'line' ? 'line' : 'bar', data: { labels: [], datasets: [{ label: col, data: [] }] },
          options: { plugins: { legend: { display: false } }, scales: { x: {}, y: { beginAtZero: true, title: { text: col } } } } });
        var draw = function () {
          var j = ci(col);
          ch0.data.labels = spec.data.rows.map(function (r) { return String(r[0]); });
          ch0.data.datasets[0].data = spec.data.rows.map(function (r) { return +r[j]; });
          ch0.data.datasets[0].label = col;
          ch0.data.datasets[0].backgroundColor = spec.data.rows.map(function (_, i) { return rb.alpha(rb.color(i), 0.85); });
          ch0.data.datasets[0].borderColor = spec.data.rows.map(function (_, i) { return rb.color(i); });
          ch0.options.scales.y.title.text = col;
          ch0.update();
        };
        draw();
        return;
      }
      if (c.labels) {
        var cv1 = chartCard(c.title, c.note);
        rb.chart(cv1, { type: c.type === 'line' ? 'line' : 'bar', data: { labels: c.labels, datasets: c.series.map(function (s) { return { label: s.label, data: s.values }; }) },
          options: { plugins: { legend: { display: c.series.length > 1 } }, scales: { x: {}, y: { beginAtZero: !c.ylog, type: c.ylog ? 'logarithmic' : 'linear', title: { text: c.ylabel } } } } });
        return;
      }
      var cv = chartCard(c.title, c.note);
      var ds = c.series.map(function (s) { return { label: s.label, data: [], type: c.type === 'scatter' ? 'scatter' : 'line', showLine: true }; });
      if (c.marker) ds.push({ label: 'now', data: [], type: 'scatter', pointRadius: 7, pointHoverRadius: 8, borderWidth: 3, color: rb.tokens().fg.length === 7 ? rb.tokens().fg : '#15181B', backgroundColor: rb.tokens().bg, showLine: false });
      var chart = rb.chart(cv, { type: 'line', data: { datasets: ds },
        options: { parsing: false, normalized: true, plugins: { legend: { display: c.series.length > 1, labels: { filter: function (it) { return it.text !== 'now'; } } } },
          scales: { x: { type: c.x.log ? 'logarithmic' : 'linear', title: { text: c.x.label } }, y: { type: c.ylog ? 'logarithmic' : 'linear', title: { text: c.ylabel } } } } });
      charts.push({ spec: c, chart: chart });
    });

    var sim = spec.simulate, simChart = null, phaseChart = null;
    if (sim && window.Chart) {
      var scv = chartCard(sim.title, '');
      simChart = rb.chart(scv, { type: 'line', data: { datasets: sim.plot.map(function (k) { return { label: sim.labels[k] || k, data: [] }; }) },
        options: { parsing: false, normalized: true, animation: false, scales: { x: { type: 'linear', title: { text: sim.tlabel } }, y: { title: { text: sim.ylabel } } } } });
      if (sim.phase) {
        var pcv = chartCard('Phase portrait: ' + sim.phase.join(' vs '), '');
        phaseChart = rb.chart(pcv, { type: 'scatter', data: { datasets: [{ label: sim.phase.join(' vs '), data: [], showLine: true, pointRadius: 0, borderWidth: 2 }] },
          options: { parsing: false, animation: false, plugins: { legend: { display: false } }, scales: { x: { type: 'linear', title: { text: sim.labels[sim.phase[0]] || sim.phase[0] } }, y: { title: { text: sim.labels[sim.phase[1]] || sim.phase[1] } } } } });
      }
    }

    if (controls && outBox.children.length) { var split = h('div', 'split'); split.append(controls, outBox); main.append(split); }
    else if (controls) { controls.style.maxWidth = '460px'; main.append(controls); }  // nothing beside it: no empty column
    else main.append(outBox);

    if (spec.equations.length) {
      main.append(h('h2', '', 'The equations'));
      var eg = h('div', 'grid-2');
      spec.equations.forEach(function (q) {
        var card = h('div', 'card');
        if (q.label) card.append(h('h4', '', esc(q.label)));
        var e = document.createElement('rb-eq'); e.textContent = q.tex; card.append(e);
        eg.append(card);
      });
      main.append(eg);
    }
    if (spec.data) {
      main.append(h('h2', '', 'The numbers'));
      var tb = '<thead><tr>' + spec.data.columns.map(function (c, i) { return '<th' + (i ? ' class="num"' : '') + '>' + esc(c) + '</th>'; }).join('') + '</tr></thead><tbody>'
        + spec.data.rows.map(function (r) { return '<tr>' + r.map(function (v, i) { return '<td' + (i ? ' class="num"' : '') + '>' + esc(typeof v === 'number' ? rb.sig(v, 4) : v) + '</td>'; }).join('') + '</tr>'; }).join('') + '</tbody>';
      main.append(h('table', '', tb));
      if (spec.data.caption) main.append(h('p', 'muted', md(spec.data.caption)));
    }
    spec.sections.forEach(function (s) {
      var sec = h('section', 'reveal');
      if (s.heading) sec.append(h('h2', '', esc(s.heading)));
      sec.append(h('div', '', md(s.text)));
      main.append(sec);
    });
    if (spec.takeaways.length) {
      main.append(h('h2', '', 'Takeaways'));
      var tg = h('div', 'grid-2');
      spec.takeaways.forEach(function (t) { tg.append(h('div', 'callout', md(t))); });
      main.append(tg);
    }
    // what the app filled in, and what it couldn't build: one quiet line, the details folded away (a list of
    // parser errors read like a broken page)
    var said = (spec.notes || []).concat(spec.issues || []);
    if (said.length) {
      var note = h('details', 'quiet-note');
      var lead = spec.issues && spec.issues.length ? (spec.issues.length === 1 ? 'One part of this page couldn\'t be built' : 'Some parts of this page couldn\'t be built')
        : 'The app filled in a detail';
      note.append(h('summary', '', lead + ' (details)'), h('ul', '', said.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('')));
      main.append(note);
    }
    root.append(main);

    function update(p) {
      Object.keys(p).forEach(function (k) { if (k in spec.names) vals[k] = p[k]; });
      spec.outputs.forEach(function (o) {
        var v; try { v = o.fn(vals); } catch (e) { v = NaN; }
        vals[o.id] = v;
        if (statEls[o.id]) statEls[o.id].value = v;
      });
      charts.forEach(function (c) {
        var s = c.spec, a = s.x.from(vals), b = s.x.to(vals), n = s.x.n, v = Object.assign({}, vals);
        c.chart.data.datasets.forEach(function (d, j) {
          if (j >= s.series.length) return;
          var pts = [];
          for (var i = 0; i <= n; i++) {
            var x = s.x.log ? a * Math.pow(b / a, i / n) : a + (b - a) * i / n;
            v[s.x.id] = x;
            if (s.sweeps) spec.outputs.forEach(function (o) { try { v[o.id] = o.fn(v); } catch (e) { v[o.id] = NaN; } });
            var y; try { y = s.series[j].fn(v); } catch (e) { y = NaN; }
            if (isFinite(y) && (!s.ylog || y > 0)) pts.push({ x: x, y: y });
          }
          d.data = pts;
        });
        if (s.marker) {
          var mx = vals[s.marker], mv = Object.assign({}, vals); mv[s.x.id] = mx;
          if (s.sweeps) spec.outputs.forEach(function (o) { try { mv[o.id] = o.fn(mv); } catch (e) { mv[o.id] = NaN; } });
          var my; try { my = s.series[0].fn(mv); } catch (e) { my = NaN; }
          c.chart.data.datasets[s.series.length].data = isFinite(my) ? [{ x: mx, y: my }] : [];
        }
        c.chart.update('none');
      });
      if (simChart) {
        var y = sim.init.map(function (f) { return f(vals); }), T = sim.tEnd(vals), N = sim.n, dt = T / N, t = 0, every = Math.max(1, Math.floor(N / 800));
        var series = sim.plot.map(function () { return []; }), ph = [], st = Object.assign({}, vals);
        var f = function (tt, yy) { st.t = tt; sim.vars.forEach(function (k, i) { st[k] = yy[i]; }); return sim.deriv.map(function (g) { return g(st); }); };
        for (var i = 0; i <= N; i++) {
          if (i % every === 0) {
            sim.plot.forEach(function (k, j) { series[j].push({ x: t, y: y[sim.vars.indexOf(k)] }); });
            if (sim.phase) ph.push({ x: y[sim.vars.indexOf(sim.phase[0])], y: y[sim.vars.indexOf(sim.phase[1])] });
          }
          var k1 = f(t, y), k2 = f(t + dt / 2, y.map(function (q, j) { return q + dt / 2 * k1[j]; }));
          var k3 = f(t + dt / 2, y.map(function (q, j) { return q + dt / 2 * k2[j]; })), k4 = f(t + dt, y.map(function (q, j) { return q + dt * k3[j]; }));
          y = y.map(function (q, j) { return q + dt / 6 * (k1[j] + 2 * k2[j] + 2 * k3[j] + k4[j]); });
          t += dt;
          if (!y.every(isFinite)) break;
        }
        simChart.data.datasets.forEach(function (d, j) { d.data = series[j]; });
        simChart.update('none');
        if (phaseChart) { phaseChart.data.datasets[0].data = ph; phaseChart.update('none'); }
      }
    }
    rb.on(update);
    rb.math(main);
  }

  window.RBSpec = { compile: compile, parse: parse, validate: validate, render: render, FUNCS: FUNCS, CONSTS: CONSTS };
})();
