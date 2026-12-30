/* research_brain — math in titles, for showing them. A title keeps the LaTeX it came with ("Cross-field transport by
 * $\vec E \times \vec B$ drift"); where it's shown:
 *   RBTitle.text(t)  plain text with the math as Unicode ("E⃗ × B⃗"): the map (a canvas), menus, lists, tooltips
 *   RBTitle.html(t)  HTML with the math typeset by KaTeX (window.katex), the rest escaped: the paper's panel, the
 *                    viewer, Next to read. Falls back to text() without KaTeX.
 * Only $...$ and \( ... \) are math; a title without them comes back as it is. Results are remembered.
 * A title can come with somebody's library zip, and the lists that show it open with the app: one of more than MOST
 * characters is shown as written, and a long one is marked while it is worked on, like a drawing (hang in
 * static/blocks.js), so one that never ended is shown as written the next time.
 */
(() => {
  'use strict';
  const GREEK = {
    alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', varepsilon: 'ε', zeta: 'ζ', eta: 'η', theta: 'θ',
    vartheta: 'ϑ', iota: 'ι', kappa: 'κ', lambda: 'λ', mu: 'μ', nu: 'ν', xi: 'ξ', pi: 'π', varpi: 'ϖ', rho: 'ρ',
    varrho: 'ϱ', sigma: 'σ', varsigma: 'ς', tau: 'τ', upsilon: 'υ', phi: 'φ', varphi: 'φ', chi: 'χ', psi: 'ψ', omega: 'ω',
    Gamma: 'Γ', Delta: 'Δ', Theta: 'Θ', Lambda: 'Λ', Xi: 'Ξ', Pi: 'Π', Sigma: 'Σ', Upsilon: 'Υ', Phi: 'Φ', Psi: 'Ψ', Omega: 'Ω',
  };
  const SYM = {
    times: '×', cdot: '·', pm: '±', mp: '∓', leq: '≤', le: '≤', geq: '≥', ge: '≥', neq: '≠', ne: '≠', approx: '≈',
    sim: '∼', simeq: '≃', propto: '∝', infty: '∞', partial: '∂', nabla: '∇', rightarrow: '→', to: '→', leftarrow: '←',
    leftrightarrow: '↔', Rightarrow: '⇒', degree: '°', circ: '∘', ell: 'ℓ', hbar: 'ℏ', AA: 'Å', prime: '′',
    parallel: '∥', perp: '⊥', langle: '⟨', rangle: '⟩', ldots: '…', dots: '…', cdots: '⋯', sum: 'Σ', int: '∫',
    in: '∈', cap: '∩', cup: '∪', equiv: '≡', ll: '≪', gg: '≫', star: '⋆', ast: '∗', odot: '⊙', otimes: '⊗', oplus: '⊕',
    div: '÷', lt: '<', gt: '>', Leftarrow: '⇐', Leftrightarrow: '⇔', longrightarrow: '⟶', Longrightarrow: '⟹', mapsto: '↦',
    uparrow: '↑', downarrow: '↓', iint: '∬', iiint: '∭', oint: '∮', prod: '∏', notin: '∉', subset: '⊂', supset: '⊃',
    subseteq: '⊆', supseteq: '⊇', forall: '∀', exists: '∃', emptyset: '∅', varnothing: '∅', angle: '∠', dagger: '†',
    ddagger: '‡', neg: '¬', lnot: '¬', land: '∧', lor: '∨', wedge: '∧', vee: '∨', vert: '|', lvert: '|', rvert: '|', mid: '|',
    Vert: '‖', lVert: '‖', rVert: '‖', lbrace: '{', rbrace: '}', lfloor: '⌊', rfloor: '⌋', lceil: '⌈', rceil: '⌉', Re: 'ℜ',
    Im: 'ℑ', aleph: 'ℵ', therefore: '∴', because: '∵', bullet: '•', setminus: '∖', cdotp: '·', colon: ':', iff: '⇔',
    implies: '⇒', gtrsim: '≳', lesssim: '≲', gtrapprox: '⪆', lessapprox: '⪅', nless: '≮', ngtr: '≯', leqslant: '≤',
    geqslant: '≥', triangle: '△', square: '□', checkmark: '✓', AA: 'Å', textdegree: '°', textmu: 'µ', micro: 'µ',
    epsilon: 'ε', complement: '∁', S: '§', P: '¶', copyright: '©', pounds: '£', euro: '€', ohm: 'Ω', hslash: 'ℏ',
  };
  // operator names, written as words (\sin x reads "sin x")
  const FUNC = new Set(['sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'sinh', 'cosh', 'tanh', 'coth', 'arcsin', 'arccos', 'arctan',
    'exp', 'log', 'ln', 'lg', 'max', 'min', 'sup', 'inf', 'lim', 'liminf', 'limsup', 'det', 'arg', 'deg', 'dim', 'gcd', 'ker',
    'Pr', 'hom', 'mod', 'bmod', 'pmod', 'tr', 'Tr', 'erf', 'sgn', 'sign']);
  // sizing and style commands with nothing to show
  const NOTHING = new Set(['left', 'right', 'big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr', 'Bigl', 'Bigr', 'biggl', 'biggr', 'Biggl',
    'Biggr', 'middle', 'displaystyle', 'textstyle', 'scriptstyle', 'scriptscriptstyle', 'limits', 'nolimits', 'nonumber',
    'notag', 'label', 'tag', 'hline', 'centering', 'small', 'large', 'Large', 'normalsize', 'phantom', 'hphantom', 'vphantom',
    'mathstrut', 'strut', 'allowbreak', 'relax', 'qquad_', 'color', 'textcolor']);
  const TAKES_ARG = new Set(['label', 'tag', 'phantom', 'hphantom', 'vphantom', 'color']);
  const ACCENT = { vec: '⃗', hat: '̂', bar: '̄', overline: '̅', tilde: '̃', dot: '̇', ddot: '̈' };
  const TEXT = new Set(['text', 'textrm', 'textit', 'textbf', 'textsf', 'texttt', 'mbox', 'emph', 'textnormal']);
  const FONT = new Set(['mathrm', 'text', 'textrm', 'mathbf', 'mathit', 'mathcal', 'mathsf', 'mathbb', 'textit', 'textbf',
    'operatorname', 'rm', 'bf', 'it', 'boldsymbol', 'bm', 'mbox', 'emph']);
  const SUP = { 0: '⁰', 1: '¹', 2: '²', 3: '³', 4: '⁴', 5: '⁵', 6: '⁶', 7: '⁷', 8: '⁸', 9: '⁹', '+': '⁺', '-': '⁻', '−': '⁻', '=': '⁼',
    '(': '⁽', ')': '⁾', n: 'ⁿ', i: 'ⁱ', a: 'ᵃ', b: 'ᵇ', c: 'ᶜ', d: 'ᵈ', e: 'ᵉ', f: 'ᶠ', g: 'ᵍ', h: 'ʰ', j: 'ʲ', k: 'ᵏ', l: 'ˡ',
    m: 'ᵐ', o: 'ᵒ', p: 'ᵖ', r: 'ʳ', s: 'ˢ', t: 'ᵗ', u: 'ᵘ', v: 'ᵛ', w: 'ʷ', x: 'ˣ', y: 'ʸ', z: 'ᶻ', '*': '*', '′': '′',
    A: 'ᴬ', B: 'ᴮ', D: 'ᴰ', E: 'ᴱ', G: 'ᴳ', H: 'ᴴ', I: 'ᴵ', J: 'ᴶ', K: 'ᴷ', L: 'ᴸ', M: 'ᴹ', N: 'ᴺ', O: 'ᴼ', P: 'ᴾ', R: 'ᴿ',
    T: 'ᵀ', U: 'ᵁ', V: 'ⱽ', W: 'ᵂ', 'α': 'ᵅ', 'β': 'ᵝ', 'γ': 'ᵞ', 'δ': 'ᵟ', 'ε': 'ᵋ', 'θ': 'ᶿ', 'φ': 'ᵠ', 'χ': 'ᵡ',
    ',': ',', '†': '†', '‡': '‡' };
  const SUB = { 0: '₀', 1: '₁', 2: '₂', 3: '₃', 4: '₄', 5: '₅', 6: '₆', 7: '₇', 8: '₈', 9: '₉', '+': '₊', '-': '₋', '−': '₋', '=': '₌',
    '(': '₍', ')': '₎', a: 'ₐ', e: 'ₑ', h: 'ₕ', i: 'ᵢ', j: 'ⱼ', k: 'ₖ', l: 'ₗ', m: 'ₘ', n: 'ₙ', o: 'ₒ', p: 'ₚ', r: 'ᵣ', s: 'ₛ',
    t: 'ₜ', u: 'ᵤ', v: 'ᵥ', x: 'ₓ', 'β': 'ᵦ', 'γ': 'ᵧ', 'ρ': 'ᵨ', 'φ': 'ᵩ', 'χ': 'ᵪ', ',': ',' };

  /** {group} or one token at s[i]: [text, next index] */
  function arg(s, i) {
    while (s[i] === ' ') i++;
    if (s[i] === '{') {
      let depth = 1, j = i + 1;
      while (j < s.length && depth) { if (s[j] === '{') depth++; else if (s[j] === '}') depth--; j++; }
      return [s.slice(i + 1, j - 1), j];
    }
    if (s[i] === '\\') { const m = /^\\([A-Za-z]+|.)/.exec(s.slice(i)); return [m[0], i + m[0].length]; }
    return [s[i] || '', i + 1];
  }
  function script(t, map, mark) {
    t = t.replace(/\s+/g, '');
    if (!t) return '';
    if (mark === '^' && (t === '∘' || t === '°')) return '°';  // ^\circ: degrees
    if (mark === '^' && (t === "'" || t === '′' || t === '′′')) return t.replace(/'/g, '′');
    // a word (three letters or more: "max", "out") reads better as x_max than in small letters
    const word = /[A-Za-z]{3,}/.test(t);
    const out = [...t].map((ch) => map[ch]);
    if (!word && out.every((x) => x !== undefined)) return out.join('');
    return /^[A-Za-z0-9α-ωΑ-Ω]+$/.test(t) ? mark + t : `${mark}(${t})`;
  }
  /** One piece of LaTeX math as Unicode. */
  function mathText(src) {
    let s = String(src), out = '', i = 0;
    while (i < s.length) {
      const ch = s[i];
      if (ch === '\\') {
        const m = /^\\([A-Za-z]+|.)/.exec(s.slice(i));
        const name = m[1];
        i += m[0].length;
        if (GREEK[name] || SYM[name]) { out += GREEK[name] || SYM[name]; if (s[i] === ' ' && /[A-Za-z]/.test(s[i + 1] || '')) i++; }  // the space ends the command
        else if (FUNC.has(name)) { if (out && !/[\s(\[{⟨|/−+=]$/.test(out)) out += ' '; out += name; if (/^\s*[A-Za-z0-9\\α-ω]/.test(s.slice(i))) out += ' '; }
        else if (ACCENT[name]) { const [a, j] = arg(s, i); i = j; const t = mathText(a); out += [...t].length === 1 ? t + ACCENT[name] : t + ACCENT[name]; }
        else if (TEXT.has(name)) { const [a, j] = arg(s, i); i = j; out += a.replace(/\\([%&$#_{}])/g, '$1').replace(/[{}]/g, ''); }  // words, as written
        else if (FONT.has(name)) { const [a, j] = arg(s, i); i = j; out += mathText(a); }
        else if (name === 'frac' || name === 'dfrac' || name === 'tfrac' || name === 'cfrac') {
          const [a, j] = arg(s, i); const [b, k] = arg(s, j); i = k;
          const x = mathText(a), y = mathText(b);
          const f = (simple(x) ? x : `(${x})`) + '/' + (simple(y) ? y : `(${y})`);
          // a fraction followed by another factor ("N_j/N_0 dσ/dΩ") read as one long division: bracketed, then "·"
          const gap = /^(?:\s|~|\\[,;:! ]|\\q?quad\b)*/.exec(s.slice(i))[0];
          if (factorNext(s.slice(i + gap.length))) { out += `(${f})·`; i += gap.length; } else out += f;
        } else if (name === 'sqrt') {
          let n = '';
          const o = /^\s*\[([^\]]*)\]/.exec(s.slice(i));
          if (o) { n = mathText(o[1]); i += o[0].length; }
          const [a, j] = arg(s, i); i = j; const t = mathText(a);
          const root = n === '3' ? '∛' : n === '4' ? '∜' : (n ? script(n, SUP, '^') : '') + '√';
          out += root + (simple(t) ? t : `(${t})`);
        } else if (name === 'begin' || name === 'end') { const [, j] = arg(s, i); i = j; if (name === 'end') out += ' '; }
        else if (NOTHING.has(name)) {
          if (TAKES_ARG.has(name)) { const [, j] = arg(s, i); i = j; }
          if ((name === 'left' || name === 'right' || name === 'middle' || /^[bB]ig/.test(name)) && s[i] === '.') i++;  // \left. : no bracket
        }
        else if (name === '\\') out += '\n';  // a line break in an aligned equation
        else if (name === ',' || name === ':' || name === ';' || name === '>') out += '\u2009';  // thin space
        else if (name === '!') { /* negative space: nothing */ }
        else if (name === ' ' || name === 'quad' || name === 'qquad' || name === 'enspace' || name === 'space') out += ' ';
        else if (name === '|') out += '‖';
        else if (/^[{}$%&#_]$/.test(name)) out += name;
        else if (/^[A-Za-z]+$/.test(name)) out += name;  // an unknown command: its name reads better than nothing
        // any other escaped character: the character, never a backslash
      } else if (ch === '^' || ch === '_') {
        const [a, j] = arg(s, i + 1); i = j;
        const sc = script(mathText(a), ch === '^' ? SUP : SUB, ch);
        out += sc;
        if (/[\^_]/.test(sc) && /^[A-Za-z0-9\\α-ω]/.test(s.slice(i))) out += ' ';  // x^(…) then more: keep them apart
      } else if (ch === '{' || ch === '}') i++;
      else if (ch === '~') { out += ' '; i++; }
      else if (ch === '&') { out += ' '; i++; }  // alignment in an aligned equation
      else if (ch === "'") { out += '′'; i++; }  // a prime
      else if (ch === '-') { out += '−'; i++; }  // a minus sign, not a hyphen
      else { out += ch; i++; }
    }
    return out.replace(/[ \t]*([×·±∓≤≥≠≈→⇒⇔=])[ \t]*/g, ' $1 ').replace(/([(\[⟨]) +/g, '$1').replace(/ +([)\]⟩])/g, '$1')
      .replace(/ {2,}/g, ' ').replace(/ *\n */g, '\n').trim();
  }
  /** What comes next starts another factor (a letter, a digit, a symbol, another fraction), not an operator,
   *  a relation, a bracket or the end. */
  const OPS = /[×·±∓≤≥≠≈→⇒⇔=<>+−∼≡∝⟨⟩|,;:]/;
  function factorNext(rest) {
    if (/^[A-Za-z0-9]/.test(rest)) return true;
    const m = /^\\([A-Za-z]+)/.exec(rest);
    if (!m) return false;
    const n = m[1];
    if (NOTHING.has(n) || n === 'begin' || n === 'end') return false;
    const v = SYM[n];
    return !(v && OPS.test(v));
  }
  /** Needs no brackets around it in a/b or √x: one term (no spaces or operators in it). */
  const simple = (t) => !!t && !/[\s+−\-*/=,·×±∓<>≤≥≈]/.test(t);

  const MATH = /\$\$([\s\S]+?)\$\$|\$(?!\s)([^$]+?)(?<!\s)\$(?!\d)|\\\(([\s\S]+?)\\\)/g;  // Pandoc's rule: \"$5 and $10\" isn't math
  const MOST = 5000;  // characters; a title of thousands is no title
  const memoT = new Map(), memoH = new Map();
  const remember = (memo, k, v) => { if (memo.size > 4000) memo.clear(); memo.set(k, v); return v; };

  /** make(s), remembered; plain(s), the title as written, for one that is too long or never ended the last time. */
  function safely(memo, s, make, plain) {
    if (s.length > MOST) return plain(s);
    if (memo.has(s)) return memo.get(s);
    const H = window.LatexEditor && window.LatexEditor.heavy(s) && window.RBBlocks && window.RBBlocks.hang;
    if (!H) return remember(memo, s, make(s));
    const h = H.keyOf('title', s);
    return remember(memo, s, H.held(h) ? plain(s) : H.run(h, () => make(s)));
  }
  function text(t) {
    const s = String(t ?? '');
    if (!/[$\\]/.test(s)) return s;
    return safely(memoT, s, (x) => x.replace(MATH, (m, a, b, c) => mathText(a || b || c)).replace(/\s{2,}/g, ' '), String);
  }
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  function html(t) {
    const s = String(t ?? '');
    if (!/[$\\]/.test(s) || !window.katex) return esc(text(s));
    return safely(memoH, s, typeset, esc);
  }
  function typeset(s) {
    let out = '', last = 0;
    s.replace(MATH, (m, a, b, c, at) => {
      out += esc(s.slice(last, at));
      try {
        out += window.katex.renderToString(a || b || c, { displayMode: false, throwOnError: true, strict: 'ignore', trust: false, output: 'html', maxExpand: window.LatexEditor ? window.LatexEditor.maxExpand(a || b || c) : 100 });
      } catch { out += esc(mathText(a || b || c)); }
      last = at + m.length;
      return m;
    });
    out += esc(s.slice(last));
    return out;
  }
  window.RBTitle = { text, html, mathText };
})();
