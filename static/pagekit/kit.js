/* research_brain page kit: helpers and components inside an interactive page's sealed frame (window.rb).
 * static/pages.js puts this (and kit.css, and the libraries a page uses) in the frame before the page's own code,
 * so the AI only has to describe what it wants and the kit does the craft:
 *
 *   <rb-slider name="T" label="Electron temperature" min="1" max="50" value="5" unit="eV"></rb-slider>
 *   <rb-stat label="Debye length" id="ld" unit="µm"></rb-stat>      rb.set('ld', 12.3)
 *   <rb-tabs><section data-tab="Thrust">…</section><section data-tab="Isp">…</section></rb-tabs>
 *   <rb-toggle name="efield" label="Electric field"></rb-toggle>
 *   <rb-eq>\lambda_D = \sqrt{\varepsilon_0 k T_e / n e^2}</rb-eq>   (needs KaTeX: pages that use math get it)
 *   <rb-select name="grid" label="Grid" options="26:26 x 11, 51:51 x 21" value="51" resets></rb-select>
 *   <rb-stat id="pe" label="Cell Peclet" ok="0,2" hint="central differences wiggle above 2"></rb-stat>   red when out of range
 *   <div class="controls">…</div>  controls three across;  <div class="stats">…</div>  stat tiles in a row
 *   rb.params()            every slider, select and toggle value by name; rb.on(fn) calls fn(params) now and on every change
 *   rb.run({reset, step, draw})   a model that steps in time: Play/Pause, Reset and One step buttons (<rb-transport>)
 *   rb.field(el, opts)     a heat map of a 2D array: colour maps, colour bar, ticks, labels around the frame
 *   rb.grid(nx, ny)        a 2D array on a Float64Array: get(i, j), set(i, j, v), a[j * nx + i]
 *   rb.chart(el, config)   Chart.js with the app's look (fonts, colours, gridlines, tooltips)
 *   rb.stage(el)           a Three.js scene sized to el: {scene, camera, renderer, three, add(), start(fn)} + orbit controls
 *   rb.loop(fn)            an animation loop fn(dt, t); returns stop()
 *   rb.fmt(x, unit)        3 significant figures with an SI prefix: rb.fmt(2.3e-5, 'm') = "23 µm"
 *   rb.color(i), rb.palette  the page's colours; rb.const  physical constants (SI)
 * Nothing here reaches the network: the frame allows none.
 */
(function () {
  'use strict';
  var rb = window.rb = window.rb || {};
  var css = function (name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); };

  // ---------- light or dark: from the app's background colour
  function lum(c) {
    var m = /#([0-9a-f]{6})/i.exec(c || '');
    if (!m) return 1;
    var n = parseInt(m[1], 16);
    return (0.2126 * ((n >> 16) & 255) + 0.7152 * ((n >> 8) & 255) + 0.0722 * (n & 255)) / 255;
  }
  rb.dark = lum(css('--rb-bg')) < 0.45;
  if (rb.dark) document.documentElement.setAttribute('data-kit-dark', '');

  rb.palette = ['--c1', '--c2', '--c3', '--c4', '--c5', '--c6', '--c7', '--c8'].map(function (v, i) {
    return css(v) || ['#3b6bb5', '#d9622b', '#2a9d8f', '#c2416b', '#8a6bd1', '#b8901d', '#4f8f3a', '#6b7280'][i];
  });
  rb.color = function (i) { return rb.palette[((i % 8) + 8) % 8]; };
  rb.alpha = function (c, a) {
    var m = /#([0-9a-f]{6})/i.exec(c);
    if (!m) return c;
    var n = parseInt(m[1], 16);
    return 'rgba(' + ((n >> 16) & 255) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + a + ')';
  };
  rb.tokens = function () {
    return { fg: css('--kit-fg') || css('--rb-fg'), muted: css('--rb-muted') || '#61676C', rule: css('--rb-rule') || '#D5D7D1',
      accent: css('--rb-accent') || '#4A6487', bg: css('--rb-bg') || '#F7F7F4' };
  };

  // ---------- physical constants (SI, CODATA 2018)
  rb.const = { c: 299792458, e: 1.602176634e-19, qe: 1.602176634e-19, me: 9.1093837015e-31, mp: 1.67262192369e-27,
    amu: 1.66053906660e-27, kB: 1.380649e-23, eps0: 8.8541878128e-12, mu0: 1.25663706212e-6, h: 6.62607015e-34,
    hbar: 1.054571817e-34, NA: 6.02214076e23, G: 6.67430e-11, g: 9.80665, sigma: 5.670374419e-8, R: 8.314462618 };

  // ---------- numbers people can read
  var PRE = [[1e24, 'Y'], [1e21, 'Z'], [1e18, 'E'], [1e15, 'P'], [1e12, 'T'], [1e9, 'G'], [1e6, 'M'], [1e3, 'k'], [1, ''],
    [1e-3, 'm'], [1e-6, 'µ'], [1e-9, 'n'], [1e-12, 'p'], [1e-15, 'f'], [1e-18, 'a']];
  rb.sig = function (x, d) {
    d = d || 3;
    if (!isFinite(x)) return x > 0 ? '∞' : x < 0 ? '-∞' : 'n/a';
    if (x === 0) return '0';
    var a = Math.abs(x);
    if (a >= 1e5 || a < 1e-3) return rb.sci(x, d);
    var s = Number(x.toPrecision(d));
    return s.toLocaleString(undefined, { maximumFractionDigits: Math.max(0, d - 1 - Math.floor(Math.log10(a))) });
  };
  rb.sci = function (x, d) {
    if (!isFinite(x) || x === 0) return rb.sig(x, d);
    var p = Math.floor(Math.log10(Math.abs(x))), m = x / Math.pow(10, p);
    m = Number(m.toPrecision(d || 3));
    if (Math.abs(m) >= 10) { m /= 10; p += 1; }
    var sup = String(p).replace(/[-0-9]/g, function (c) { return '⁻⁰¹²³⁴⁵⁶⁷⁸⁹'['-0123456789'.indexOf(c)]; });
    return m + '×10' + sup;
  };
  /** A unit written plainly made typographic: m^-3 is m⁻³, m^2/s is m²/s. */
  rb.unit = function (u) {
    if (/^\s*(1|-|none|dimensionless|unitless)\s*$/i.test(String(u || ''))) return '';  // a pure number has no unit to show
    return String(u || '').replace(/\^\{?(-?\d+)\}?/g, function (_, n) { return n.replace(/[-0-9]/g, function (c) { return '⁻⁰¹²³⁴⁵⁶⁷⁸⁹'['-0123456789'.indexOf(c)]; }); })
      .replace(/\*/g, '·');
  };
  // units an SI prefix belongs on (a prefix on m⁻³ or m/s would change what it means)
  var PREFIXABLE = /^(m|s|g|Hz|V|A|W|J|N|Pa|T|F|H|Ω|C|eV|Wb|S|L|mol|bar)$/;  // not rad/s: 1.78×10¹⁰ rad/s, never Grad/s
  var DOWN_ONLY = /^(s)$/;  // 2140 s, 3 ms: never 2.14 ks
  /** 3 significant figures, with an SI prefix where the unit takes one: rb.fmt(2.3e-5, 'm') = "23 µm",
   *  rb.fmt(1e17, 'm^-3') = "1×10¹⁷ m⁻³". */
  rb.fmt = function (x, unit, d) {
    unit = rb.unit(unit);
    if (!unit || !PREFIXABLE.test(unit) || !isFinite(x) || x === 0) return rb.sig(x, d) + (unit ? ' ' + unit : '');
    var a = Math.abs(x);
    for (var i = 0; i < PRE.length; i++) {
      if (DOWN_ONLY.test(unit) && PRE[i][0] > 1) continue;
      if (a >= PRE[i][0] * 0.9995) return (DOWN_ONLY.test(unit) && PRE[i][0] === 1 ? rb.sig(x, Math.max(d || 3, Math.floor(Math.log10(a)) + 1)) : rb.sig(x / PRE[i][0], d)) + ' ' + PRE[i][1] + unit;
    }
    return rb.sci(x, d) + ' ' + unit;
  };

  /** A label as people write them, made typographic: $…$ typeset (with KaTeX there), λ_D and n_{e0} as subscripts,
   *  m^-3 and T^2 as superscripts. Returns HTML (the page's own text: the frame is sealed). */
  rb.label = function (t) {
    t = String(t == null ? '' : t);
    if (/\$[^$]+\$/.test(t) && window.katex) {
      return t.replace(/\$([^$]+)\$/g, function (_, m) {
        try { return window.katex.renderToString(m, { throwOnError: false, strict: 'ignore' }); } catch (e) { return m; }
      });
    }
    if (/<[a-z]/i.test(t)) return t;  // already HTML (T<sub>e</sub>)
    return t.replace(/([A-Za-z\u0370-\u03ff\u0300-\u036f'])_\{([^}]{1,12})\}|([A-Za-z\u0370-\u03ff'])_([A-Za-z0-9]{1,6})/g, function (m, a, b, c, d) {
      return (a || c) + '<sub>' + (b || d) + '</sub>';
    }).replace(/\^\{?(-?[0-9]{1,3})\}?/g, '<sup>$1</sup>');
  };

  // ---------- params: every slider and toggle by name, and one place to react to them
  var listeners = [];
  rb.params = function () {
    var out = {};
    document.querySelectorAll('rb-slider[name], rb-toggle[name], rb-select[name], input[name], select[name]').forEach(function (el) {
      var n = el.getAttribute('name');
      if (el.tagName === 'RB-SLIDER' || el.tagName === 'RB-SELECT') out[n] = el.value;
      else if (el.tagName === 'RB-TOGGLE') out[n] = el.checked;
      else if (el.type === 'checkbox') out[n] = el.checked;
      else if (el.type === 'range' || el.type === 'number') out[n] = parseFloat(el.value);
      else out[n] = el.value;
    });
    return out;
  };
  var pending = false;
  function changed() {
    if (pending) return;
    pending = true;
    requestAnimationFrame(function () {
      pending = false;
      var p = rb.params();
      listeners.forEach(function (fn) { try { fn(p); } catch (e) { setTimeout(function () { throw e; }); } });
    });
  }
  rb.on = function (fn) { listeners.push(fn); if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { fn(rb.params()); }); else fn(rb.params()); };
  document.addEventListener('input', changed, true);
  document.addEventListener('change', changed, true);
  /** Show a value in an <rb-stat id> or any element by id (numbers get rb.fmt with the element's unit). The third
   *  argument is a unit, or {unit, state: 'ok' | 'warn' | 'bad' | '', hint}: a stat tile shows the state in colour
   *  (a stat with ok="lo,hi" works its state out itself). A value may be words ("yes"). */
  rb.set = function (id, value, unit) {
    var el = typeof id === 'string' ? document.getElementById(id) : id;
    if (!el) return;
    var o = unit && typeof unit === 'object' ? unit : null;
    if (o) unit = o.unit;
    if (el.tagName === 'RB-STAT') {
      if (unit != null) el.setAttribute('unit', unit);
      if (o && o.hint != null) el.setAttribute('hint', o.hint);
      if (o && o.state !== undefined) { el._state = o.state || ''; }
      el.value = value;
      return;
    }
    var txt = typeof value === 'number' ? rb.fmt(value, unit || el.getAttribute('data-unit') || '') : value;
    if (el.textContent !== String(txt)) { el.textContent = txt; rb.pulse(el); }
  };
  /** A brief glow on something that just changed (a result under a slider): you see what moved. */
  rb.pulse = function (el) {
    if (!el || !el.classList) return;
    el.classList.remove('kit-pulse'); void el.offsetWidth; el.classList.add('kit-pulse');
  };

  // ---------- range inputs show how far along they are (kit.css paints the filled part)
  function fill(r) {
    var min = parseFloat(r.min) || 0, max = parseFloat(r.max), v = parseFloat(r.value);
    if (!isFinite(max)) max = 100;
    r.style.setProperty('--kit-fill', (100 * (v - min) / ((max - min) || 1)) + '%');
  }
  document.addEventListener('input', function (e) { if (e.target && e.target.type === 'range') fill(e.target); }, true);

  // ---------- components
  function define(name, cls) { if (!customElements.get(name)) customElements.define(name, cls); }
  function attr(el, n, d) { var v = el.getAttribute(n); return v == null ? d : v; }

  // a control marked "resets" starts the model again when it changes (rb.run), and says so beside its name
  function resetsMark(el) { return el.hasAttribute('resets') && !/reset/i.test(attr(el, 'label', '')) ? ' <span class="resets">(resets)</span>' : ''; }
  function inRange(v, spec) {  // "0,2", ",2" or "0.5," (an open end has no limit)
    var p = String(spec).split(','), lo = parseFloat(p[0]), hi = parseFloat(p[1]);
    return !(isFinite(lo) && v < lo) && !(isFinite(hi) && v > hi);
  }

  define('rb-slider', class extends HTMLElement {
    connectedCallback() {
      if (this._r) return;
      var self = this, log = this.hasAttribute('log');
      var min = parseFloat(attr(this, 'min', '0')), max = parseFloat(attr(this, 'max', '100'));
      var v0 = parseFloat(attr(this, 'value', String((min + max) / 2)));
      var r = this._r = document.createElement('input');
      r.type = 'range';
      if (log) { r.min = Math.log10(min); r.max = Math.log10(max); r.step = 'any'; r.value = Math.log10(v0); }
      else { r.min = min; r.max = max; r.step = attr(this, 'step', 'any'); r.value = v0; }
      r.setAttribute('aria-label', attr(this, 'label', attr(this, 'name', 'value')));
      var top = document.createElement('div'); top.className = 'top';
      var nm = document.createElement('span'); nm.className = 'name'; nm.innerHTML = rb.label(attr(this, 'label', attr(this, 'name', ''))) + resetsMark(this);
      var val = this._v = document.createElement('span'); val.className = 'val';
      top.append(nm, val);
      var hint = this.getAttribute('hint');
      this.replaceChildren(top, r);
      if (hint) { var h = document.createElement('div'); h.className = 'hint'; h.textContent = hint; this.append(h); }
      r.addEventListener('input', function () { self._show(); });
      this._log = log;
      this._show();
      fill(r);
    }
    get value() { if (!this._r) return parseFloat(attr(this, 'value', '0')); var v = parseFloat(this._r.value); return this._log ? Math.pow(10, v) : v; }
    set value(v) { if (!this._r) { this.setAttribute('value', v); return; } this._r.value = this._log ? Math.log10(v) : v; this._show(); fill(this._r); }
    _show() {
      var u = attr(this, 'unit', ''), v = this.value, d = this.getAttribute('digits');
      this._v.textContent = this.hasAttribute('raw') ? String(v) + (u ? ' ' + u : '') : (d ? Number(v).toFixed(+d) + (u ? ' ' + u : '') : rb.fmt(v, u));
    }
  });

  define('rb-toggle', class extends HTMLElement {
    connectedCallback() {
      if (this._c) return;
      var c = this._c = document.createElement('input');
      c.type = 'checkbox'; c.className = 'switch'; c.checked = this.hasAttribute('checked');
      var l = document.createElement('span'); l.innerHTML = rb.label(attr(this, 'label', ''));
      this.replaceChildren(c, l);
      this.addEventListener('click', function (e) { if (e.target !== c) { c.checked = !c.checked; c.dispatchEvent(new Event('input', { bubbles: true })); } });
    }
    get checked() { return this._c ? this._c.checked : this.hasAttribute('checked'); }
    set checked(v) { if (this._c) this._c.checked = !!v; }
  });

  define('rb-stat', class extends HTMLElement {
    static get observedAttributes() { return ['value', 'unit', 'label', 'sub', 'hint', 'state', 'ok', 'warn']; }
    connectedCallback() { this._draw(); }
    attributeChangedCallback() { if (this.isConnected) this._draw(); }
    get value() { return this._val; }
    set value(v) {
      var was = this._val, now = performance.now(), quick = this._at && now - this._at < 600;
      this._val = v; this._draw();
      // the glow marks a change you made; a value that changes all the time (a model running) would only flicker
      if (was !== undefined && was !== v) { this._at = now; if (!quick) rb.pulse(this.querySelector('.value') || this); }
    }
    _draw() {
      if (!this._built) {
        this._built = true;
        this.innerHTML = '<span class="label"></span><span class="value"></span><span class="sub"></span>';
      }
      var v = this._val != null ? this._val : this.getAttribute('value');
      var u = attr(this, 'unit', ''), num = typeof v === 'number' ? v : parseFloat(v);
      this.querySelector('.label').innerHTML = rb.label(attr(this, 'label', ''));
      var out = this.querySelector('.value');
      if (typeof v === 'number' || (v != null && v !== '' && isFinite(num) && String(num) === String(v).trim())) {
        var s = rb.fmt(num, u), sp = s.lastIndexOf(' ');
        out.innerHTML = '';
        out.append(document.createTextNode(sp > 0 && u ? s.slice(0, sp) : s));
        if (sp > 0 && u) { var us = document.createElement('span'); us.className = 'unit'; us.textContent = s.slice(sp + 1); out.append(us); }
        out.classList.remove('words');
      } else {
        // words ("yes", "n/a (no refill)"): typeset like a label, and smaller when they are long
        var w = v == null ? 'n/a' : String(v);
        out.innerHTML = rb.label(w.replace(/&/g, '&amp;').replace(/</g, '&lt;'));
        out.classList.toggle('words', w.length > 6 && /[A-Za-z]{2}/.test(w));
      }
      var sub = this.querySelector('.sub'), ht = attr(this, 'hint', attr(this, 'sub', ''));
      if (sub._t !== ht) { sub._t = ht; sub.innerHTML = rb.label(ht.replace(/&/g, '&amp;').replace(/</g, '&lt;')); }
      sub.hidden = !ht;
      // its state, in colour: said outright (state="bad", rb.set(id, v, {state})), or from the range it should stay
      // in (ok="0,2": green inside, red outside; with warn="0,5" amber between the two)
      var st = this._state != null ? this._state : attr(this, 'state', ''), okR = this.getAttribute('ok'), warnR = this.getAttribute('warn');
      if (this._state == null && !this.hasAttribute('state') && (okR != null || warnR != null) && isFinite(num)) {
        st = okR != null ? (inRange(num, okR) ? 'ok' : warnR != null && inRange(num, warnR) ? 'warn' : 'bad') : (inRange(num, warnR) ? '' : 'warn');
      }
      st = { good: 'ok', yes: 'ok', error: 'bad', danger: 'bad', warning: 'warn' }[st] || st;
      if (st === 'ok' || st === 'warn' || st === 'bad') this.setAttribute('data-state', st); else this.removeAttribute('data-state');
    }
  });

  // An element written in the page's HTML is made as soon as its opening tag is read, before its children exist:
  // one that is built from its children (the tabs' sections, a select's options) waits until the page is read.
  // (Tabs built at once found no sections: no tab bar, and every section shown one under the other.)
  function whenParsed(fn) { if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn); else fn(); }

  define('rb-tabs', class extends HTMLElement {
    connectedCallback() { var self = this; whenParsed(function () { if (self.isConnected) self._build(); }); }
    _build() {
      if (this._bar) return;
      var self = this, secs = [].slice.call(this.children).filter(function (c) { return c.hasAttribute('data-tab'); });
      var bar = this._bar = document.createElement('div'); bar.className = 'tabbar'; bar.setAttribute('role', 'tablist');
      secs.forEach(function (s, i) {
        var b = document.createElement('button'); b.type = 'button'; b.setAttribute('role', 'tab'); b.textContent = s.getAttribute('data-tab');
        b.addEventListener('click', function () { self.select(i); });
        bar.append(b);
      });
      this.prepend(bar);
      this._secs = secs;
      this.select(0);
    }
    select(i) {
      if (!this._bar) this._build();
      var bs = this._bar.children;
      this._secs.forEach(function (s, j) { s.hidden = j !== i; bs[j].setAttribute('aria-selected', String(j === i)); });
      this.dispatchEvent(new CustomEvent('tab', { detail: i, bubbles: true }));
      window.dispatchEvent(new Event('resize'));  // charts in a newly shown tab size themselves
    }
  });

  define('rb-legend', class extends HTMLElement {
    connectedCallback() {
      var items = attr(this, 'items', '').split(',').map(function (x) { return x.trim(); }).filter(Boolean);
      var self = this;
      if (!items.length) return;
      this.replaceChildren();
      items.forEach(function (it, i) {
        var p = it.split(':'), s = document.createElement('span'), sw = document.createElement('i');
        sw.className = 'sw'; sw.style.background = p[1] ? p.slice(1).join(':') : rb.color(i);
        s.append(sw, document.createTextNode(p[0]));
        self.append(s);
      });
    }
  });

  // <rb-eq>TeX</rb-eq> (or tex="..."): typeset, and typeset again whenever its text is set later (pages often
  // create the element first and fill it in after: it showed raw TeX)
  define('rb-eq', class extends HTMLElement {
    connectedCallback() {
      var self = this;
      this._draw();
      if (!this._mo && window.MutationObserver) {
        this._mo = new MutationObserver(function () { if (!self._busy) self._draw(); });
        this._mo.observe(this, { childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ['tex'] });
      }
      if (!this._tex) requestAnimationFrame(function () { self._draw(); });
    }
    get tex() { return this._tex || ''; }
    set tex(v) { this.setAttribute('tex', v); }
    _draw() {
      var tex = this.getAttribute('tex') || (this.querySelector('.katex') ? this._tex : this.textContent) || '';
      tex = tex.trim().replace(/^\$\$?|\$\$?$/g, '');
      if (!tex || (tex === this._tex && this.querySelector('.katex'))) return;
      this._tex = tex;
      if (!window.katex) return;
      this._busy = true;
      try { window.katex.render(tex, this, { displayMode: !this.hasAttribute('inline'), throwOnError: false, strict: 'ignore', trust: false }); }
      catch (e) { this.textContent = tex; }
      var self = this; Promise.resolve().then(function () { self._busy = false; });
      requestAnimationFrame(function () { rb.fitMath(self); });
    }
  });

  /** A display equation wider than its box is scaled down to fit (to 60% at least), then scrolls: never cut off. */
  rb.fitMath = function (root) {
    var boxes = root.matches && root.matches('rb-eq, .katex-display') ? [root] : [].slice.call((root || document).querySelectorAll('rb-eq, .katex-display'));
    boxes.forEach(function (b) {
      var k = b.querySelector('.katex');
      if (!k) return;
      k.style.fontSize = '';
      var avail = b.clientWidth - 8, need = k.scrollWidth;
      if (avail > 0 && need > avail) k.style.fontSize = Math.max(0.6, avail / need) + 'em';
    });
  };
  window.addEventListener('resize', function () { rb.fitMath(document); });

  // ---------- maths written as $…$, $$…$$, \(…\) and \[…\] anywhere in the page is typeset
  rb.math = function (root) {
    if (!window.renderMathInElement) return;
    try {
      window.renderMathInElement(root || document.body, {
        delimiters: [{ left: '$$', right: '$$', display: true }, { left: '\\[', right: '\\]', display: true },
          { left: '$', right: '$', display: false }, { left: '\\(', right: '\\)', display: false }],
        throwOnError: false, strict: 'ignore', ignoredTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code', 'rb-eq', 'option'],
      });
    } catch (e) { /* the text stays as written */ }
  };

  // ---------- an animation loop: fn(dt seconds, t seconds); returns stop(). Pauses when the page is hidden.
  rb.loop = function (fn) {
    var on = true, last = performance.now(), t = 0;
    function tick(now) {
      if (!on) return;
      var dt = Math.min(0.05, (now - last) / 1000); last = now; t += dt;
      try { fn(dt, t); } catch (e) { on = false; throw e; }
      requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
    return function () { on = false; };
  };
  rb.ease = { out: function (x) { return 1 - Math.pow(1 - x, 3); }, inOut: function (x) { return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; } };
  /** Animate a number from a to b over ms: fn(value); returns a promise. */
  rb.tween = function (a, b, ms, fn, ease) {
    return new Promise(function (res) {
      var t0 = performance.now(), e = ease || rb.ease.inOut;
      (function step(now) {
        var k = Math.min(1, (now - t0) / (ms || 400));
        fn(a + (b - a) * e(k));
        if (k < 1) requestAnimationFrame(step); else res();
      })(t0);
    });
  };
  /** A canvas that fills its box at the screen's resolution: {canvas, ctx, w, h}; redrawn on resize via onResize.
   *  Safe to call every time you draw (many pages do, inside their draw()): the canvas is kept, and it is only set
   *  to a new size when its box really changed (a call from the page itself gives it back empty). A watcher that set the size again a moment after
   *  the page had drawn left the drawing blank. Resized with no onResize, the page hears a window "resize". */
  var canvases = typeof WeakMap === 'function' ? new WeakMap() : null;
  rb.canvas = function (el, onResize) {
    var c = el.tagName === 'CANVAS' ? el : (el.querySelector('canvas') || el.appendChild(document.createElement('canvas')));
    var out = canvases && canvases.get(c);
    if (out) {
      if (onResize) out.onResize = onResize;
      out.size(false);
      // asked for again, to draw again: an empty canvas at the screen's scale, as the first time
      var d = window.devicePixelRatio || 1;
      out.ctx.setTransform(1, 0, 0, 1, 0, 0); out.ctx.clearRect(0, 0, c.width, c.height); out.ctx.setTransform(d, 0, 0, d, 0, 0);
      return out;
    }
    out = { canvas: c, ctx: c.getContext('2d'), w: 0, h: 0, onResize: onResize || null };
    out.size = function (watching) {
      var r = c.getBoundingClientRect(), d = window.devicePixelRatio || 1;
      var w = r.width, h = r.height || r.width * 0.56, pw = Math.round(w * d), ph = Math.round(h * d);
      out.w = w; out.h = h;
      if (c.width === pw && c.height === ph) return;  // the same size: the drawing stays
      c.width = pw; c.height = ph;
      if (!c.style.height) c.style.height = h + 'px';
      out.ctx.setTransform(d, 0, 0, d, 0, 0);
      if (!watching) return;
      if (out.onResize) out.onResize(out);
      else { try { window.dispatchEvent(new Event('resize')); } catch (e) { /* an old browser: the page redraws on its next change */ } }
    };
    c.style.width = '100%'; c.style.display = 'block';
    out.size(false);
    // the context's scale is set again on every call (a page may have changed it), the size only when it differs
    out.ctx.setTransform(window.devicePixelRatio || 1, 0, 0, window.devicePixelRatio || 1, 0, 0);
    if (onResize) onResize(out);
    if (canvases) canvases.set(c, out);
    if (window.ResizeObserver) new ResizeObserver(function () { out.size(true); }).observe(c.parentElement || c);
    return out;
  };

  /** A label for text drawn on a canvas (a chart's legend, an axis title), where there is no markup: n_i and
   *  10^-3 written with the small letters and digits Unicode has (nᵢ, 10⁻³); left as written when it has none. */
  var SUBS = { 0: '₀', 1: '₁', 2: '₂', 3: '₃', 4: '₄', 5: '₅', 6: '₆', 7: '₇', 8: '₈', 9: '₉', a: 'ₐ', e: 'ₑ', h: 'ₕ', i: 'ᵢ', j: 'ⱼ', k: 'ₖ', l: 'ₗ', m: 'ₘ',
    n: 'ₙ', o: 'ₒ', p: 'ₚ', r: 'ᵣ', s: 'ₛ', t: 'ₜ', u: 'ᵤ', v: 'ᵥ', x: 'ₓ', '+': '₊', '-': '₋' };
  rb.plain = function (t) {
    if (typeof t !== 'string' || t.indexOf('$') >= 0) return t;
    return t.replace(/([A-Za-z\u0370-\u03ff])_\{([^}]{1,8})\}|([A-Za-z\u0370-\u03ff])_([A-Za-z0-9]{1,4})(?![A-Za-z0-9_])/g, function (m, a, b, c, d) {
      var sub = b || d, out = '';
      for (var i = 0; i < sub.length; i++) { if (!SUBS[sub[i]]) return m; out += SUBS[sub[i]]; }
      return (a || c) + out;
    }).replace(/\^\{?(-?[0-9]{1,3})\}?/g, function (_, n) { return n.replace(/[-0-9]/g, function (ch) { return '⁻⁰¹²³⁴⁵⁶⁷⁸⁹'['-0123456789'.indexOf(ch)]; }); });
  };

  // ---------- Chart.js with the app's look
  rb.chart = function (el, config) {
    if (!window.Chart) throw new Error('Chart.js is not loaded: use new Chart(...) or rb.chart in a page that mentions Chart');
    var t = rb.tokens(), C = window.Chart;
    C.defaults.font.family = getComputedStyle(document.body).fontFamily;
    C.defaults.font.size = 12.5;
    C.defaults.color = t.muted;
    C.defaults.borderColor = rb.alpha(t.rule.length === 7 ? t.rule : '#D5D7D1', 0.7);
    var canvas = el.tagName === 'CANVAS' ? el : (el.querySelector('canvas') || el.appendChild(document.createElement('canvas')));
    config = config || {};
    config.options = config.options || {};
    var o = config.options;
    if (o.responsive == null) o.responsive = true;
    if (o.maintainAspectRatio == null) o.maintainAspectRatio = false;
    // Chart.js sizes to its parent: a canvas whose box has no height gets a box of its own (a card's title stays put)
    if (canvas.parentElement.getBoundingClientRect().height < 80 || canvas.parentElement.children.length > 1) {
      var box = document.createElement('div');
      box.style.position = 'relative'; box.style.height = (config.height || 300) + 'px';
      canvas.parentElement.insertBefore(box, canvas); box.appendChild(canvas);
    }
    o.interaction = o.interaction || { mode: 'index', intersect: false };
    o.animation = o.animation == null ? { duration: 450, easing: 'easeOutCubic' } : o.animation;
    o.plugins = o.plugins || {};
    var lg = o.plugins.legend || {};
    o.plugins.legend = Object.assign({}, lg, { labels: Object.assign({ usePointStyle: true, pointStyle: 'rectRounded', boxWidth: 10, boxHeight: 10, padding: 14 }, lg.labels || {}) });
    o.plugins.tooltip = Object.assign({ backgroundColor: rb.alpha(t.fg.length === 7 ? t.fg : '#15181B', 0.92), titleColor: t.bg, bodyColor: t.bg,
      padding: 10, cornerRadius: 8, boxPadding: 4, usePointStyle: true }, o.plugins.tooltip || {});
    (config.data && config.data.datasets || []).forEach(function (ds, i) {
      var col = ds.color || rb.color(i);
      if (typeof ds.label === 'string') ds.label = rb.plain(ds.label);
      if (ds.borderColor == null) ds.borderColor = col;
      if (ds.backgroundColor == null) ds.backgroundColor = config.type === 'line' || ds.type === 'line' ? rb.alpha(col, 0.12) : rb.alpha(col, 0.8);
      if (config.type === 'line' || ds.type === 'line') {
        if (ds.borderWidth == null) ds.borderWidth = 2.5;
        if (ds.pointRadius == null) ds.pointRadius = !(ds.data || []).length || ds.data.length > 40 ? 0 : 3;  // a curve, not dots
        if (ds.tension == null) ds.tension = 0.25;
      }
      if (config.type === 'bar' && ds.borderRadius == null) ds.borderRadius = 6;
    });
    o.scales = o.scales || {};
    Object.keys(o.scales).forEach(function (k) {
      var s = o.scales[k];
      s.grid = Object.assign({ color: rb.alpha('#888888', 0.15), drawTicks: false }, s.grid || {});
      s.border = Object.assign({ display: false }, s.border || {});
      s.ticks = Object.assign({ padding: 8 }, s.ticks || {});
      // an axis titled with a unit, "r (m)", reads 50 µm rather than 0.00005
      var um = s.title && s.title.text && /\(([^()]+)\)\s*$/.exec(s.title.text);
      if (um && !s.ticks.callback && s.type !== 'category' && PREFIXABLE.test(rb.unit(um[1]).trim())) {
        var u = rb.unit(um[1]).trim();
        s.title.text = s.title.text.replace(/\s*\([^()]+\)\s*$/, '');
        s.ticks.callback = function (v) { return rb.fmt(+v, u, 3); };
      }
      // numbers people read: 1×10¹⁹ not 1E19, and on a log axis only the powers of ten, not 10,000,000,000.00000
      var numeric = s.type === 'linear' || s.type === 'logarithmic' || (s.type == null && /^y/.test(k) && (o.indexAxis || 'x') === 'x')
        || (s.type == null && /^x/.test(k) && o.indexAxis === 'y') || (s.type == null && /^x/.test(k) && /^(scatter|bubble)$/.test(config.type));
      if (!s.ticks.callback && numeric) {
        s.ticks.callback = s.type === 'logarithmic'
          ? function (v) { var l = Math.log10(Math.abs(+v)); return Math.abs(l - Math.round(l)) < 1e-9 ? rb.sig(+v, 2) : ''; }
          : function (v) { return typeof v === 'number' ? rb.sig(v, 3) : v; };
      }
      if (s.title && typeof s.title.text === 'string') s.title.text = rb.plain(s.title.text);
      if (s.title && s.title.text && s.title.display == null) s.title.display = true;
    });
    return new C(canvas, config);
  };

  // ---------- Three.js: a scene in a box, lit, with drag to orbit and scroll to zoom
  /** rb.stage(el, {background, camera: [x, y, z], target: [x, y, z]}) returns {scene, camera, renderer, three, start(fn), add(obj)}. */
  rb.stage = function (el, opts) {
    var T = window.THREE;
    if (!T) throw new Error('Three.js is not loaded: a page that mentions THREE gets it');
    opts = opts || {};
    if (!el.style.height && el.getBoundingClientRect().height < 50) el.style.height = '440px';
    el.classList.add('stage');
    var renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    el.appendChild(renderer.domElement);
    renderer.domElement.style.display = 'block';
    var scene = new T.Scene();
    if (opts.background !== false) scene.background = new T.Color(opts.background || (rb.dark ? '#0f1317' : '#f4f5f2'));
    var camera = new T.PerspectiveCamera(45, 1, 0.01, 1000);
    var p = opts.camera || [6, 4, 8]; camera.position.set(p[0], p[1], p[2]);
    var target = new T.Vector3().fromArray(opts.target || [0, 0, 0]);
    scene.add(new T.HemisphereLight(0xffffff, rb.dark ? 0x202530 : 0xb8c0cc, 1.1));
    var sun = new T.DirectionalLight(0xffffff, 1.4); sun.position.set(5, 10, 7); scene.add(sun);
    if (opts.grid !== false) {
      var grid = new T.GridHelper(opts.gridSize || 10, opts.gridSize || 10, rb.dark ? 0x3a434c : 0xc5cac3, rb.dark ? 0x262d33 : 0xdfe2dc);
      grid.position.y = opts.gridY || 0; scene.add(grid);
    }
    function size() {
      var r = el.getBoundingClientRect();
      renderer.setSize(r.width, r.height, false);
      renderer.domElement.style.width = '100%'; renderer.domElement.style.height = '100%';
      camera.aspect = r.width / (r.height || 1); camera.updateProjectionMatrix();
    }
    size();
    if (window.ResizeObserver) new ResizeObserver(size).observe(el);
    var orbit = rb.orbit(camera, renderer.domElement, target, opts.autoRotate);
    var fns = [];
    // Frame the subject: once things are in the scene (and again a moment later, when animations have drawn their
    // first trails), the camera looks at what was made from a distance that fills the view. Helpers (the grid, lights)
    // and backdrop objects far bigger than the rest (long field lines) don't count. Never after you have moved it.
    function frame() {
      // only when the page left the camera to the kit (opts.camera unset) or asked (fit: true): an author's own view stays
      if (opts.fit === false || (opts.camera && opts.fit !== true) || orbit.touched) return;
      // the subject: solid things (a particle, a body, arrows) and the lines near them of their own scale (its
      // trail); long backdrop lines (field lines, axes) and helpers don't count. A scene of lines only: all of them.
      var solid = new T.Box3(), lines = [], marks = new T.Box3();
      var inHelper = function (o) { for (var q = o; q; q = q.parent) if (/Helper$/.test(q.type)) return true; return false; };
      scene.traverse(function (o) {
        if (o === scene || o.isLight || !o.visible || !o.geometry) return;
        var b = new T.Box3().setFromObject(o);
        if (b.isEmpty() || !isFinite(b.min.x)) return;
        if (inHelper(o) || o.isPoints) { marks.union(b); return; }  // arrows, grids, point clouds: annotation, not subject
        if (o.isMesh) solid.union(b); else if (o.isLine) lines.push(b);
      });
      var box = solid.clone();
      if (box.isEmpty()) lines.forEach(function (b) { box.union(b); });
      if (box.isEmpty()) box = marks;
      else {
        var near = solid.clone().expandByScalar(solid.getSize(new T.Vector3()).length() * 1.5 + 1e-9), scale = solid.getSize(new T.Vector3()).length();
        lines.forEach(function (b) { if (b.intersectsBox(near) && b.getSize(new T.Vector3()).length() <= scale * 4) box.union(b); });
      }
      if (box.isEmpty()) return;
      var c = box.getCenter(new T.Vector3()), r = box.getBoundingSphere(new T.Sphere()).radius || 1;
      var fov = camera.fov * Math.PI / 180, fit = Math.min(fov, 2 * Math.atan(Math.tan(fov / 2) * camera.aspect));
      // a little room around it: the subject fills about half the view, its surroundings stay readable
      orbit.frame(c, Math.max(0.05, (r / Math.sin(fit / 2)) * (solid.isEmpty() ? 1.1 : 1.8)));
    }
    setTimeout(frame, 60); setTimeout(frame, 900);
    rb.loop(function (dt, t) { fns.forEach(function (f) { f(dt, t); }); orbit.update(dt); renderer.render(scene, camera); });
    return { scene: scene, camera: camera, renderer: renderer, three: T, orbit: orbit, frame: frame,
      start: function (fn) { fns.push(fn); }, add: function (o) { scene.add(o); return o; } };
  };
  /** Orbit controls: drag to rotate, scroll or pinch to zoom, right-drag or two fingers to pan. */
  rb.orbit = function (camera, dom, target, auto) {
    var T = window.THREE, off = new T.Vector3().subVectors(camera.position, target);
    var sph = new T.Spherical().setFromVector3(off), drag = null, vel = { t: 0, p: 0 };
    dom.style.touchAction = 'none'; dom.style.cursor = 'grab';
    var api;
    dom.addEventListener('pointerdown', function (e) { api.touched = true; drag = { x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey }; dom.setPointerCapture(e.pointerId); dom.style.cursor = 'grabbing'; });
    dom.addEventListener('pointermove', function (e) {
      if (!drag) return;
      var dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.x = e.clientX; drag.y = e.clientY;
      if (drag.pan) {
        var r = sph.radius * 0.0015, right = new T.Vector3().setFromMatrixColumn(camera.matrix, 0), up = new T.Vector3().setFromMatrixColumn(camera.matrix, 1);
        target.addScaledVector(right, -dx * r).addScaledVector(up, dy * r);
      } else { vel.t = -dx * 0.006; vel.p = -dy * 0.006; sph.theta += vel.t; sph.phi += vel.p; }
    });
    dom.addEventListener('pointerup', function () { drag = null; dom.style.cursor = 'grab'; });
    dom.addEventListener('contextmenu', function (e) { e.preventDefault(); });
    dom.addEventListener('wheel', function (e) { e.preventDefault(); api.touched = true; sph.radius *= Math.exp(e.deltaY * 0.0012); }, { passive: false });
    var goal = null;  // framing glides there over a few frames
    api = {
      target: target, autoRotate: !!auto, touched: false,
      frame: function (center, radius) { goal = { c: center.clone(), r: radius }; },
      update: function (dt) {
        if (!drag) { sph.theta += vel.t; sph.phi += vel.p; vel.t *= 0.9; vel.p *= 0.9; if (this.autoRotate) sph.theta += dt * 0.25; }
        if (goal && !drag) {
          target.lerp(goal.c, 0.18); sph.radius += (goal.r - sph.radius) * 0.18;
          if (target.distanceTo(goal.c) < 1e-3 * goal.r && Math.abs(goal.r - sph.radius) < 1e-3 * goal.r) goal = null;
        }
        sph.phi = Math.max(0.05, Math.min(Math.PI - 0.05, sph.phi));
        sph.radius = Math.max(0.2, Math.min(500, sph.radius));
        off.setFromSpherical(sph); camera.position.copy(target).add(off); camera.lookAt(target);
      },
    };
    return api;
  };
  /** A line through points (THREE.Vector3 or [x, y, z]) in a colour, for paths and trails. */
  rb.line3 = function (points, color, width) {
    var T = window.THREE, g = new T.BufferGeometry().setFromPoints(points.map(function (p) { return p.isVector3 ? p : new T.Vector3(p[0], p[1], p[2]); }));
    return new T.Line(g, new T.LineBasicMaterial({ color: color || rb.color(0), linewidth: width || 2 }));
  };
  rb.arrow3 = function (dir, origin, length, color) {
    var T = window.THREE;
    return new T.ArrowHelper(new T.Vector3().fromArray(dir).normalize(), new T.Vector3().fromArray(origin || [0, 0, 0]), length || 1, color || rb.color(1), (length || 1) * 0.2, (length || 1) * 0.1);
  };

  // ---------- a choice from a list: <rb-select name="grid" label="Grid" options="26:26 x 11, 51:51 x 21" value="51">
  // (or <option> children). Its value is a number when it reads as one. In rb.params and rb.on like a slider.
  define('rb-select', class extends HTMLElement {
    connectedCallback() {
      var self = this;
      if (this.hasAttribute('options')) this._build(); else whenParsed(function () { if (self.isConnected) self._build(); });
    }
    _build() {
      if (this._s) return;
      var self = this, s = this._s = document.createElement('select');
      var own = [].slice.call(this.querySelectorAll('option'));
      if (own.length) own.forEach(function (o) { s.append(o); });
      else attr(this, 'options', '').split(/\s*[,;|]\s*/).filter(Boolean).forEach(function (it) {
        var k = it.indexOf(':'), o = document.createElement('option');
        o.value = (k > 0 ? it.slice(0, k) : it).trim(); o.textContent = (k > 0 ? it.slice(k + 1) : it).trim();
        s.append(o);
      });
      var v0 = this.getAttribute('value');
      if (v0 != null) { s.value = v0; if (s.selectedIndex < 0) s.selectedIndex = 0; }
      s.setAttribute('aria-label', attr(this, 'label', attr(this, 'name', 'choice')));
      var nm = document.createElement('span'); nm.className = 'name'; nm.innerHTML = rb.label(attr(this, 'label', attr(this, 'name', ''))) + resetsMark(this);
      this.replaceChildren(nm, s);
      var hint = this.getAttribute('hint');
      if (hint) { var h = document.createElement('div'); h.className = 'hint'; h.textContent = hint; this.append(h); }
      s.addEventListener('change', function () { self.dispatchEvent(new CustomEvent('rb-change', { bubbles: true })); });
    }
    get text() { var o = this._s && this._s.options[this._s.selectedIndex]; return o ? o.textContent : ''; }
    get value() {
      var v = this._s ? this._s.value : attr(this, 'value', ''), n = Number(v);
      return v !== '' && isFinite(n) && String(v).trim() !== '' ? n : v;
    }
    set value(v) { if (!this._s) { this.setAttribute('value', v); return; } this._s.value = String(v); }
  });

  // ---------- a small 2D array for a solver: values at (i, j), i across (0..nx-1), j up (0..ny-1), kept in one
  // Float64Array (g.a[j * nx + i]) so a sweep over it is fast
  rb.grid = function (nx, ny, fill) {
    nx = Math.max(1, nx | 0); ny = Math.max(1, ny | 0);
    var a = new Float64Array(nx * ny), g = { nx: nx, ny: ny, a: a };
    if (fill) a.fill(fill);
    g.get = function (i, j) { return a[j * nx + i]; };
    g.set = function (i, j, v) { a[j * nx + i] = v; return g; };
    g.fill = function (v) { if (typeof v === 'function') { for (var j = 0; j < ny; j++) for (var i = 0; i < nx; i++) a[j * nx + i] = v(i, j); } else a.fill(v); return g; };
    g.copy = function () { var c = rb.grid(nx, ny); c.a.set(a); return c; };
    g.min = function () { var m = Infinity; for (var k = 0; k < a.length; k++) if (a[k] < m) m = a[k]; return m; };
    g.max = function () { var m = -Infinity; for (var k = 0; k < a.length; k++) if (a[k] > m) m = a[k]; return m; };
    g.sum = function () { var t = 0; for (var k = 0; k < a.length; k++) t += a[k]; return t; };
    return g;
  };

  // ---------- colour maps for fields: perceptually even ones (inferno, viridis, magma, plasma), one that diverges
  // from a middle (diverging: blue, white, red) and gray. rb.colormap(name)(t) gives [r, g, b] for t in 0..1.
  var MAPS = {
    inferno: '000004 1b0c41 4a0c6b 781c6d a52c60 cf4446 ed6925 fb9b06 f7d13d fcffa4',
    viridis: '440154 482878 3e4989 31688e 26828e 1f9e89 35b779 6ece58 b5de2b fde725',
    magma: '000004 180f3d 440f76 721f81 9e2f7f cd4071 f1605d fd9668 feca8d fcfdbf',
    plasma: '0d0887 46039f 7201a8 9c179e bd3786 d8576b ed7953 fb9f3a fdca26 f0f921',
    diverging: '2166ac 4393c3 92c5de d1e5f0 f7f7f7 fddbc7 f4a582 d6604d b2182b',
    gray: '000000 ffffff',
  };
  var MAP_ALIAS = { rdbu: 'diverging', coolwarm: 'diverging', bwr: 'diverging', grey: 'gray', greys: 'gray', grays: 'gray', heat: 'inferno', hot: 'inferno' };
  var luts = {};
  function lut(name) {
    name = String(name || 'inferno').toLowerCase(); name = MAPS[name] ? name : (MAP_ALIAS[name] || 'inferno');
    if (luts[name]) return luts[name];
    var stops = MAPS[name].split(' ').map(function (h) { var n = parseInt(h, 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; });
    var out = new Uint8Array(256 * 3);
    for (var k = 0; k < 256; k++) {
      var x = k / 255 * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(x)), f = x - i;
      for (var c = 0; c < 3; c++) out[k * 3 + c] = Math.round(stops[i][c] + (stops[i + 1][c] - stops[i][c]) * f);
    }
    return (luts[name] = out);
  }
  rb.maps = Object.keys(MAPS);
  rb.colormap = function (name) {
    var L = lut(name);
    return function (t) { var k = Math.max(0, Math.min(255, Math.round((+t || 0) * 255))) * 3; return [L[k], L[k + 1], L[k + 2]]; };
  };
  function rgbOf(c) {  // a colour as [r, g, b]: #rgb, #rrggbb, or anything a canvas understands
    var m = /^#([0-9a-f]{6})$/i.exec(c || '');
    if (m) { var n = parseInt(m[1], 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
    try { var x = document.createElement('canvas').getContext('2d'); x.fillStyle = c; x.fillRect(0, 0, 1, 1); var d = x.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2]]; }
    catch (e) { return [34, 211, 238]; }
  }
  /** Round tick values from lo to hi, about n of them: 0, 2, 4, 6, 8, 10. */
  rb.ticks = function (lo, hi, n) {
    if (!(hi > lo) || !isFinite(lo) || !isFinite(hi)) return [lo];
    var raw = (hi - lo) / Math.max(1, n || 5), p = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / p;
    var step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * p, out = [];
    for (var v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : Number(v.toPrecision(12)));
    return out;
  };

  // ---------- a field (heat map) of a 2D array, drawn as a figure: the colour map, a colour bar, x and y ticks,
  // and words around the frame (the boundary conditions, the time).
  //   var f = rb.field('#map', {x: [0, 10], y: [-1, 1], map: 'inferno', range: [0, 1], flag: true, bar: 'T',
  //     xlabel: 'x', ylabel: 'y', labels: {top: 'top wall: insulated', topRight: 'outlet', bottom: 'bottom wall: T = 0'}});
  //   f.draw(T)                      T: an rb.grid, rows of numbers, or a flat array with {nx, ny}
  //   f.label('bottomRight', 't = 5.25')
  // range fixed, or left out to follow the data. flag: values outside the range (and NaN) in a colour of their own
  // (true: cyan), so an unphysical result is seen; draw() returns how many were flagged. smooth: false shows cells.
  rb.field = function (el, o) {
    el = typeof el === 'string' ? document.querySelector(el) : el;
    if (!el) throw new Error('rb.field: no element to draw in');
    o = Object.assign({ map: 'inferno', smooth: true, bar: true, labels: {} }, o || {});
    o.labels = Object.assign({}, o.labels);
    var mk = function (tag, cls, parent) { var n = document.createElement(tag); if (cls) n.className = cls; if (parent) parent.append(n); return n; };
    var root = el.tagName === 'CANVAS' ? mk('div', '') : el;
    if (el.tagName === 'CANVAS') { el.replaceWith(root); if (el.id) root.id = el.id; }
    root.classList.add('rb-field'); root.replaceChildren();
    var top = mk('div', 'rb-field-row top', root), mid = mk('div', 'rb-field-mid', root);
    var yl = mk('div', 'rb-field-side left', mid), yax = mk('div', 'rb-field-y', mid), box = mk('div', 'rb-field-box', mid);
    var cv = mk('canvas', '', box), tip = mk('div', 'rb-tip', box); tip.hidden = true;
    var yr = mk('div', 'rb-field-side right', mid), bar = mk('div', 'rb-field-bar', mid);
    var bot = mk('div', 'rb-field-row bottom', root), xax = mk('div', 'rb-field-x', root), xl = mk('div', 'rb-field-xl', root);
    var spans = { top: mk('span', '', top), topRight: mk('span', '', top), bottom: mk('span', '', bot), bottomRight: mk('span', '', bot), left: mk('span', '', yl), right: mk('span', '', yr) };
    var bt = mk('span', 'rb-field-bt', bar), bhi = mk('span', '', bar), bcv = mk('canvas', '', bar), blo = mk('span', '', bar);
    var off = document.createElement('canvas'), ctx = cv.getContext('2d'), last = null, lo = 0, hi = 1, flagged = 0;
    var api = { el: root, canvas: cv, opts: o };

    function words() {
      var L = o.labels, alias = { topLeft: 'top', bottomLeft: 'bottom', time: 'bottomRight', corner: 'bottomRight' };
      Object.keys(alias).forEach(function (k) { if (L[k] != null && L[alias[k]] == null) L[alias[k]] = L[k]; });
      Object.keys(spans).forEach(function (k) { var t = L[k] == null ? '' : String(L[k]); if (spans[k].textContent !== t) spans[k].innerHTML = rb.label(t); });
      top.hidden = !(L.top || L.topRight); bot.hidden = !(L.bottom || L.bottomRight);
      yl.hidden = !L.left; yr.hidden = !L.right;
      xl.textContent = ''; xl.hidden = true;
    }
    function axes() {
      xax.replaceChildren(); yax.replaceChildren();
      var X = o.x, Y = o.y;
      xax.hidden = !X; yax.hidden = !Y;
      var bw = box.clientWidth || 600, bh = box.clientHeight || 240;  // fewer ticks in a small frame: they never run together
      if (X) rb.ticks(X[0], X[1], Math.max(2, Math.min(6, Math.floor(bw / 110)))).forEach(function (v, i, all) {
        var s = mk('span', '', xax), f = (v - X[0]) / (X[1] - X[0]);
        s.textContent = (i === 0 && o.xlabel ? o.xlabel + ' = ' : '') + rb.sig(v, 3);
        s.style.left = (100 * f) + '%';
        s.style.transform = f < 0.04 ? 'none' : f > 0.96 ? 'translateX(-100%)' : 'translateX(-50%)';
      });
      if (Y) rb.ticks(Y[0], Y[1], Math.max(1, Math.min(5, Math.floor(bh / 64)))).forEach(function (v, i, all) {
        var s = mk('span', '', yax), f = (v - Y[0]) / (Y[1] - Y[0]);
        s.textContent = (i === all.length - 1 && o.ylabel ? o.ylabel + ' = ' : '') + rb.sig(v, 3);
        s.style.top = (100 * (1 - f)) + '%';
        s.style.transform = f < 0.06 ? 'translateY(-100%)' : f > 0.94 ? 'none' : 'translateY(-50%)';
      });
    }
    function size() {
      // in a narrow frame (the chat column) the picture keeps the width: the colour bar lies under it and the
      // words for the left and right sides go below, instead of standing in gutters beside it
      var nar = (root.clientWidth || 600) < 520;
      if (nar !== root.classList.contains('rb-narrow')) { root.classList.toggle('rb-narrow', nar); paintBar(); }
      var w = box.clientWidth, d = window.devicePixelRatio || 1;
      if (!w) return false;
      var asp = o.aspect || (o.x && o.y ? Math.abs((o.y[1] - o.y[0]) / (o.x[1] - o.x[0])) : last ? last.ny / last.nx : 0.4);
      var h = o.height || Math.round(Math.max(150, Math.min(460, w * asp)));
      box.style.height = h + 'px';
      if (box._w !== w || box._h !== h) { box._w = w; box._h = h; axes(); }
      var pw = Math.round(w * d), ph = Math.round(h * d);
      if (cv.width !== pw || cv.height !== ph) { cv.width = pw; cv.height = ph; return true; }
      return false;
    }
    function paintBar() {
      bar.hidden = !o.bar;
      if (!o.bar) return;
      bt.innerHTML = typeof o.bar === 'string' ? rb.label(o.bar) : ''; bt.hidden = !bt.textContent;
      bhi.textContent = rb.sig(hi, 3); blo.textContent = rb.sig(lo, 3);
      var L = lut(o.map);
      var flat = root.classList.contains('rb-narrow'), key = o.map + (flat ? '-' : '|');
      if (bcv._map === key) return;
      bcv._map = key; bcv.width = flat ? 128 : 1; bcv.height = flat ? 1 : 128;
      var c = bcv.getContext('2d'), im = c.createImageData(bcv.width, bcv.height);
      for (var k = 0; k < 128; k++) { var q = Math.round((flat ? k / 127 : 1 - k / 127) * 255) * 3; im.data[k * 4] = L[q]; im.data[k * 4 + 1] = L[q + 1]; im.data[k * 4 + 2] = L[q + 2]; im.data[k * 4 + 3] = 255; }
      c.putImageData(im, 0, 0);
    }
    function shape(data, extra) {
      var nx, ny, a;
      if (data && data.a && data.nx) { nx = data.nx; ny = data.ny; a = data.a; }
      else if (data && data.length && (Array.isArray(data[0]) || ArrayBuffer.isView(data[0]))) {
        ny = data.length; nx = data[0].length; a = new Float64Array(nx * ny);
        for (var j = 0; j < ny; j++) for (var i = 0; i < nx; i++) a[j * nx + i] = data[j][i];
      } else if (data && data.length) {
        nx = (extra && extra.nx) || o.nx; ny = (extra && extra.ny) || o.ny; a = data;
        if (!nx || !ny || nx * ny !== a.length) throw new Error('rb.field: a flat array needs nx and ny with nx * ny = its length (' + a.length + ')');
      } else throw new Error('rb.field: nothing to draw (give an rb.grid, rows of numbers, or a flat array with nx and ny)');
      return { nx: nx, ny: ny, a: a };
    }
    function paint() {
      if (!last) return;
      size();
      var nx = last.nx, ny = last.ny, a = last.a, k, v;
      if (o.range) { lo = +o.range[0]; hi = +o.range[1]; }
      else {
        lo = Infinity; hi = -Infinity;
        for (k = 0; k < a.length; k++) { v = a[k]; if (v === v && v !== Infinity && v !== -Infinity) { if (v < lo) lo = v; if (v > hi) hi = v; } }
        if (!(lo <= hi)) { lo = 0; hi = 1; }
        if (o.symmetric || MAP_ALIAS[String(o.map).toLowerCase()] === 'diverging' || o.map === 'diverging') { var m = Math.max(Math.abs(lo), Math.abs(hi)) || 1; if (lo < 0) { lo = -m; hi = m; } }
        if (hi === lo) hi = lo + (Math.abs(lo) || 1) * 1e-9 + 1e-300;
      }
      if (off.width !== nx || off.height !== ny) { off.width = nx; off.height = ny; }
      var oc = off.getContext('2d'), im = oc.createImageData(nx, ny), d = im.data, L = lut(o.map), span = (hi - lo) || 1;
      var fl = o.flag ? rgbOf(o.flag === true ? '#22d3ee' : o.flag) : null, tol = (o.tol != null ? o.tol : 1e-6) * span;
      flagged = 0;
      for (var j = 0; j < ny; j++) {
        var row = (ny - 1 - j) * nx * 4;  // j = 0 is the bottom row
        for (var i = 0; i < nx; i++) {
          v = a[j * nx + i]; var q = row + i * 4, bad = !(v === v) || v < lo - tol || v > hi + tol;
          if (bad) flagged++;
          if (bad && fl) { d[q] = fl[0]; d[q + 1] = fl[1]; d[q + 2] = fl[2]; }
          else { var t = (v - lo) / span; k = (t <= 0 || !(t === t) ? 0 : t >= 1 ? 255 : Math.round(t * 255)) * 3; d[q] = L[k]; d[q + 1] = L[k + 1]; d[q + 2] = L[k + 2]; }
          d[q + 3] = 255;
        }
      }
      oc.putImageData(im, 0, 0);
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.imageSmoothingEnabled = !!o.smooth; ctx.imageSmoothingQuality = 'high';
      // smoothed, the values sit at the grid's nodes and the first and last are on the frame; as cells, each fills its box
      if (o.smooth && nx > 1 && ny > 1) ctx.drawImage(off, 0.5, 0.5, nx - 1, ny - 1, 0, 0, cv.width, cv.height);
      else ctx.drawImage(off, 0, 0, nx, ny, 0, 0, cv.width, cv.height);
      paintBar();
    }
    /** Draw the array. extra: {nx, ny} for a flat array, and any option to change (range, map, flag, labels). */
    api.draw = function (data, extra) {
      if (extra) api.set(extra, true);
      if (data != null) last = shape(data, extra);
      paint();
      return flagged;
    };
    api.set = function (more, quiet) {
      if (!more) return api;
      if (more.labels) Object.assign(o.labels, more.labels);
      Object.keys(more).forEach(function (k) { if (k !== 'labels' && k !== 'nx' && k !== 'ny') o[k] = more[k]; });
      if (more.nx) o.nx = more.nx; if (more.ny) o.ny = more.ny;
      words(); if (more.x || more.y || more.xlabel || more.ylabel) axes();
      if (!quiet) paint();
      return api;
    };
    api.label = function (where, text) { o.labels[where] = text; words(); return api; };
    api.range = function () { return [lo, hi]; };
    Object.defineProperty(api, 'flagged', { get: function () { return flagged; } });
    // the value under the pointer
    box.addEventListener('pointermove', function (e) {
      if (!last) return;
      var r = box.getBoundingClientRect(), fx = (e.clientX - r.left) / r.width, fy = 1 - (e.clientY - r.top) / r.height;
      if (fx < 0 || fx > 1 || fy < 0 || fy > 1) { tip.hidden = true; return; }
      var i = Math.min(last.nx - 1, Math.round(fx * (last.nx - 1))), j = Math.min(last.ny - 1, Math.round(fy * (last.ny - 1)));
      var at = (o.x ? (o.xlabel || 'x') + ' = ' + rb.sig(o.x[0] + fx * (o.x[1] - o.x[0]), 3) + ', ' : '') + (o.y ? (o.ylabel || 'y') + ' = ' + rb.sig(o.y[0] + fy * (o.y[1] - o.y[0]), 3) + ': ' : '');
      tip.textContent = at + rb.sig(last.a[j * last.nx + i], 3) + (o.unit ? ' ' + rb.unit(o.unit) : '');
      tip.hidden = false;
      tip.style.left = Math.max(4, Math.min(r.width - tip.offsetWidth - 4, e.clientX - r.left + 12)) + 'px';
      tip.style.top = Math.max(4, e.clientY - r.top - tip.offsetHeight - 8) + 'px';
    });
    box.addEventListener('pointerleave', function () { tip.hidden = true; });
    words(); axes(); size(); paintBar();
    requestAnimationFrame(function () { if (size()) paint(); });  // its box has its real width once the page is laid out
    if (window.ResizeObserver) new ResizeObserver(function () { if (size()) paint(); }).observe(box);
    return api;
  };

  // ---------- a model that steps in time, with its buttons: Play (Pause while it runs), Reset, One step.
  //   var run = rb.run({ reset(p) { ...start again... }, step(p) { ...one time step... }, draw(p) { ...show it... } });
  // p is rb.params(). reset then draw run at once; Play calls step (perFrame times) then draw on every frame; a
  // control change draws again, and one marked "resets" (<rb-select resets>, <rb-slider resets>) starts again first.
  // The buttons go in the page's <rb-transport> (one is added after the controls when the page has none).
  define('rb-transport', class extends HTMLElement {
    connectedCallback() {
      if (this._b) return;
      var self = this, b = this._b = {};
      [['play', 'Play'], ['reset', 'Reset'], ['step', 'One step']].forEach(function (x) {
        var n = b[x[0]] = document.createElement('button'); n.type = 'button'; n.textContent = x[1]; n.setAttribute('data-act', x[0]);
        if (x[0] === 'play') n.className = 'primary';
        n.addEventListener('click', function () { if (self._run) self._run[x[0] === 'play' ? 'toggle' : x[0] === 'step' ? 'stepOnce' : 'reset'](); });
        self.append(n);
      });
      var st = this._st = document.createElement('span'); st.className = 'status'; this.append(st);
    }
  });
  rb.run = function (o) {
    o = o || {};
    var api = { playing: false, steps: 0, t: 0, perFrame: o.perFrame || o.stepsPerFrame || 1 }, stop = null, started = false;
    var host = null;
    function bar() {
      if (host) return host;
      host = (o.transport && (typeof o.transport === 'string' ? document.querySelector(o.transport) : o.transport)) || document.querySelector('rb-transport');
      if (!host) {
        host = document.createElement('rb-transport');
        var all = document.querySelectorAll('.controls'), after = all.length ? all[all.length - 1] : null;
        if (after) after.after(host); else (document.querySelector('main') || document.body).append(host);
      }
      host._run = api;
      return host;
    }
    function sync() {
      var h = bar();
      if (!h._b) return;
      h._b.play.textContent = api.playing ? 'Pause' : 'Play';
      h._b.play.setAttribute('aria-pressed', String(api.playing));
      h._b.step.hidden = !o.step; h._b.play.hidden = !o.step;
      if (o.status) { try { h._st.textContent = String(o.status(rb.params(), api) || ''); } catch (e) { h._st.textContent = ''; } }
    }
    function draw() { if (o.draw) o.draw(rb.params(), api); if (o.status) sync(); }
    function advance(n) {
      var p = rb.params();
      for (var i = 0; i < n; i++) { var dt = o.step(p, api); api.steps++; if (typeof dt === 'number' && isFinite(dt)) api.t += dt; }
    }
    api.draw = draw;
    api.pause = function () { if (stop) stop(); stop = null; api.playing = false; sync(); };
    api.play = function () {
      if (api.playing || !o.step) return;
      api.playing = true; sync();
      stop = rb.loop(function () {
        var n = typeof api.perFrame === 'function' ? api.perFrame(rb.params()) : api.perFrame;
        try { advance(Math.max(1, Math.round(n) || 1)); draw(); } catch (e) { api.pause(); throw e; }  // a step that fails stops the run and is reported
      });
    };
    api.toggle = function () { if (api.playing) api.pause(); else api.play(); };
    api.stepOnce = function () { if (!o.step) return; api.pause(); advance(1); draw(); };
    api.reset = function () { api.steps = 0; api.t = 0; if (o.reset) o.reset(rb.params(), api); draw(); sync(); };
    // a control changed: a new start when it says it resets, and the picture drawn again either way
    var want = 0, queued = false;
    function onChange(e) {
      if (!started) return;
      var t = e.target;
      if (t && t.closest && t.closest('rb-transport')) return;
      want = Math.max(want, t && t.closest && t.closest('[resets]') ? 2 : 1);
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () { queued = false; var w = want; want = 0; if (w === 2) api.reset(); else if (!api.playing) draw(); });
    }
    document.addEventListener('input', onChange, true);
    document.addEventListener('change', onChange, true);
    function start() { started = true; bar(); api.reset(); if (o.autoplay) api.play(); }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
    return api;
  };

  // ---------- staged animated explainer (<rb-stages> + rb.stages): Play/Pause, Prev/Next, scrubber, stage pills,
  //            and synchronized narration + KaTeX equation, driving a canvas/SVG draw(state, params) callback.
  define('rb-stages', class extends HTMLElement {
    connectedCallback() {
      if (this._built) return;
      this._built = true;
      this.innerHTML =
        '<div class="rb-st-pills" role="tablist" aria-label="Stages"></div>' +
        '<div class="rb-st-card">' +
          '<div class="rb-st-head"><span class="rb-st-num"></span><span class="rb-st-title"></span></div>' +
          '<p class="rb-st-text"></p>' +
          '<div class="rb-st-eq" hidden></div>' +
        '</div>' +
        '<div class="rb-st-bar">' +
          '<button type="button" class="primary" data-st="play" aria-pressed="false">Play</button>' +
          '<button type="button" data-st="prev" aria-label="Previous stage">Prev</button>' +
          '<button type="button" data-st="next" aria-label="Next stage">Next</button>' +
          '<input type="range" class="rb-st-scrub" min="0" max="1" step="0.001" value="0" aria-label="Timeline progress">' +
          '<button type="button" class="rb-st-speed" data-st="speed" title="Playback speed">1x</button>' +
        '</div>';
    }
  });
  rb.stages = function (o) {
    o = o || {};
    var stages = Array.isArray(o.stages) && o.stages.length ? o.stages : [{ title: 'Overview', text: '', duration: 4 }];
    var durs = stages.map(function (s) { return Math.max(0.5, Number(s && s.duration) || 4); });
    var starts = [], total = 0;
    for (var i = 0; i < durs.length; i++) { starts.push(total); total += durs[i]; }
    var SPEEDS = [0.5, 1, 1.5, 2], speedIdx = 1;
    var reduced = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
    var api = { playing: false, t: 0, total: total, index: 0, u: 0, progress: 0, stage: stages[0], speed: 1 };
    var stop = null, host = null, lastIdx = -1, loop = o.loop !== false;

    function getHost() {
      if (host) return host;
      host = (o.el && (typeof o.el === 'string' ? document.querySelector(o.el) : o.el)) || document.querySelector('rb-stages');
      if (!host) {
        host = document.createElement('rb-stages');
        (document.querySelector('main') || document.body).append(host);
      }
      if (!host._built && host.connectedCallback) host.connectedCallback();
      return host;
    }
    function stateAt(t) {
      t = Math.max(0, Math.min(total, t));
      var idx = stages.length - 1;
      for (var k = 0; k < stages.length; k++) {
        if (t < starts[k] + durs[k] || k === stages.length - 1) { idx = k; break; }
      }
      var u = Math.max(0, Math.min(1, (t - starts[idx]) / durs[idx]));
      api.t = t; api.index = idx; api.u = u; api.progress = total ? t / total : 0; api.stage = stages[idx];
      return api;
    }
    function renderMeta() {
      var h = getHost();
      var playBtn = h.querySelector('[data-st="play"]');
      var prevBtn = h.querySelector('[data-st="prev"]');
      var nextBtn = h.querySelector('[data-st="next"]');
      var scrub = h.querySelector('.rb-st-scrub');
      var spdBtn = h.querySelector('[data-st="speed"]');
      if (playBtn) { playBtn.textContent = api.playing ? 'Pause' : 'Play'; playBtn.setAttribute('aria-pressed', String(api.playing)); }
      if (prevBtn) prevBtn.disabled = api.index <= 0 && api.u < 0.05;
      if (nextBtn) nextBtn.disabled = !loop && api.index >= stages.length - 1;
      if (scrub) { scrub.value = String(api.progress); fill(scrub); }
      if (spdBtn) spdBtn.textContent = api.speed + 'x';
      if (api.index !== lastIdx) {
        lastIdx = api.index;
        var pills = h.querySelectorAll('.rb-st-pills button');
        pills.forEach(function (b, j) { b.setAttribute('aria-selected', String(j === api.index)); });
        var st = api.stage || {};
        var numEl = h.querySelector('.rb-st-num');
        var titEl = h.querySelector('.rb-st-title');
        var txtEl = h.querySelector('.rb-st-text');
        var eqEl = h.querySelector('.rb-st-eq');
        if (numEl) numEl.textContent = 'Step ' + (api.index + 1) + ' of ' + stages.length;
        if (titEl) titEl.innerHTML = rb.label(st.title || ('Stage ' + (api.index + 1)));
        if (txtEl) { txtEl.textContent = st.text || ''; txtEl.hidden = !st.text; rb.math(txtEl); }
        if (eqEl) {
          if (st.eq) {
            eqEl.hidden = false;
            if (window.katex) {
              try { eqEl.innerHTML = window.katex.renderToString(String(st.eq), { displayMode: true, throwOnError: false, strict: 'ignore' }); }
              catch (e) { eqEl.textContent = String(st.eq); }
            } else { eqEl.textContent = String(st.eq); }
          } else { eqEl.hidden = true; eqEl.textContent = ''; }
        }
      }
    }
    function draw() {
      renderMeta();
      if (o.draw) o.draw(api, rb.params());
    }
    api.pause = function () { if (stop) stop(); stop = null; api.playing = false; renderMeta(); };
    api.play = function () {
      if (api.playing) return;
      if (api.t >= total - 1e-4) stateAt(0);
      api.playing = true; renderMeta();
      stop = rb.loop(function (dt) {
        var nextT = api.t + Math.min(dt, 0.1) * api.speed;
        if (nextT >= total) {
          if (loop) nextT = nextT % total;
          else { stateAt(total); draw(); api.pause(); return; }
        }
        stateAt(nextT);
        draw();
      });
    };
    api.toggle = function () { if (api.playing) api.pause(); else api.play(); };
    api.go = function (idx) {
      var k = Math.max(0, Math.min(stages.length - 1, Math.round(idx)));
      stateAt(starts[k]); draw();
    };
    api.next = function () { api.go(api.index < stages.length - 1 ? api.index + 1 : (loop ? 0 : stages.length - 1)); };
    api.prev = function () { api.go(api.u > 0.25 ? api.index : Math.max(0, api.index - 1)); };
    api.seek = function (p) { stateAt(Math.max(0, Math.min(1, Number(p) || 0)) * total); draw(); };

    function wire() {
      var h = getHost();
      var pills = h.querySelector('.rb-st-pills');
      if (pills) {
        pills.replaceChildren();
        stages.forEach(function (st, k) {
          var b = document.createElement('button');
          b.type = 'button'; b.setAttribute('role', 'tab'); b.setAttribute('aria-selected', String(k === 0));
          b.innerHTML = '<span class="rb-st-k">' + (k + 1) + '</span><span>' + rb.label(st.title || ('Stage ' + (k + 1))) + '</span>';
          b.addEventListener('click', function () { api.go(k); });
          pills.append(b);
        });
      }
      var playBtn = h.querySelector('[data-st="play"]');
      var prevBtn = h.querySelector('[data-st="prev"]');
      var nextBtn = h.querySelector('[data-st="next"]');
      var scrub = h.querySelector('.rb-st-scrub');
      var spdBtn = h.querySelector('[data-st="speed"]');
      if (playBtn) playBtn.addEventListener('click', function () { api.toggle(); });
      if (prevBtn) prevBtn.addEventListener('click', function () { api.pause(); api.prev(); });
      if (nextBtn) nextBtn.addEventListener('click', function () { api.pause(); api.next(); });
      if (scrub) scrub.addEventListener('input', function () { api.pause(); api.seek(parseFloat(scrub.value)); });
      if (spdBtn) spdBtn.addEventListener('click', function () { speedIdx = (speedIdx + 1) % SPEEDS.length; api.speed = SPEEDS[speedIdx]; renderMeta(); });
      h.addEventListener('keydown', function (e) {
        if (e.target && /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName) && e.target !== scrub) return;
        if (e.key === 'ArrowRight') { e.preventDefault(); api.pause(); api.next(); }
        else if (e.key === 'ArrowLeft') { e.preventDefault(); api.pause(); api.prev(); }
        else if (e.key === ' ' && e.target !== playBtn) { e.preventDefault(); api.toggle(); }
      });
      rb.on(function () { if (!api.playing) draw(); });
      stateAt(reduced && o.autoplay ? starts[0] + durs[0] * 0.5 : 0);
      draw();
      if (o.autoplay && !reduced) api.play();
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wire); else wire();
    return api;
  };

  // ---------- narrow frames: the page reflows instead of being cut off on the right
  // A page is often written for a wide window (a 320 px sidebar beside the content, four stat cards in a row, a wide
  // table), then shown in the chat column, about 360 px wide, where its right side was clipped. When the page is
  // wider than its frame, whatever makes it wider is reflowed, by measuring, so the page's own CSS (which outranks
  // the kit's) can't keep it wide: grids with several columns become one, rows of boxes wrap, fixed widths and
  // minimum widths give way, wide tables and code scroll inside their box, and media fit their column. A frame
  // wide enough for the page (Open larger) is left as the page drew it.
  var NARROW = 680;
  // past the frame's right edge and not inside something that scrolls sideways (a page that hides its overflow is
  // as cut off as one that scrolls, so the scroll width alone doesn't tell)
  function scrolls(el) { var o = getComputedStyle(el).overflowX; return o === 'auto' || o === 'scroll'; }
  function clipped(el, W) {
    var r = el.getBoundingClientRect();
    if (!r.width || r.right <= W + 2) return false;
    for (var a = el.parentElement; a && a !== document.body; a = a.parentElement) if (scrolls(a)) return false;
    var cs = getComputedStyle(el);
    return cs.position !== 'fixed' && cs.visibility !== 'hidden';
  }
  function wide() {
    var W = document.documentElement.clientWidth;
    if (document.documentElement.scrollWidth > W + 1) return true;
    var all = document.body ? document.body.querySelectorAll('*') : [];
    for (var i = 0; i < all.length; i++) if (clipped(all[i], W)) return true;
    return false;
  }
  function px(v) { var n = parseFloat(v); return isFinite(n) ? n : 0; }
  function setI(el, prop, val) { el.style.setProperty(prop, val, 'important'); }
  rb.fitWidth = function () {
    var root = document.documentElement, W = root.clientWidth;
    if (!document.body || W > NARROW || !wide()) return false;
    for (var pass = 0; pass < 4 && wide(); pass++) {
      var all = document.body.querySelectorAll('*');
      for (var i = 0; i < all.length; i++) {
        var el = all[i];
        if (el.closest('svg') && el.tagName.toLowerCase() !== 'svg') continue;
        if (!clipped(el, W) && el.scrollWidth <= el.clientWidth + 1) continue;
        var cs = getComputedStyle(el), tag = el.tagName.toLowerCase();
        if (cs.position === 'fixed' || cs.position === 'absolute') continue;
        var ncols = /grid/.test(cs.display) ? cs.gridTemplateColumns.split(' ').filter(Boolean).length : 0;
        if (ncols >= 5) {  // a row of data (twelve months, a heat row): it keeps its columns and scrolls in its box
          setI(el, 'overflow-x', 'auto'); setI(el, 'max-width', '100%');
          continue;
        }
        if (ncols > 1) {  // a layout (a sidebar beside the content, cards side by side): one column
          setI(el, 'grid-template-columns', 'minmax(0, 1fr)');
          if (cs.gridTemplateAreas && cs.gridTemplateAreas !== 'none') setI(el, 'grid-template-areas', 'none');
          for (var c = el.firstElementChild; c; c = c.nextElementSibling) { setI(c, 'grid-column', 'auto'); setI(c, 'grid-row', 'auto'); }
        } else if (/flex/.test(cs.display) && /^row/.test(cs.flexDirection) && cs.flexWrap === 'nowrap') {
          setI(el, 'flex-wrap', 'wrap');
          for (var k = el.firstElementChild; k; k = k.nextElementSibling) if (px(getComputedStyle(k).minWidth) > W * 0.5) setI(k, 'min-width', '0');
        }
        if (tag === 'table') { setI(el, 'display', 'block'); setI(el, 'overflow-x', 'auto'); setI(el, 'max-width', '100%'); continue; }
        if (tag === 'pre' || tag === 'code') { setI(el, 'overflow-x', 'auto'); setI(el, 'max-width', '100%'); continue; }
        if (/^(canvas|svg|img|video|iframe)$/.test(tag)) { setI(el, 'max-width', '100%'); if (tag !== 'canvas') setI(el, 'height', 'auto'); continue; }
        if (px(cs.width) > W || px(cs.minWidth) > W * 0.6) { setI(el, 'max-width', '100%'); setI(el, 'min-width', '0'); }
        if (px(cs.width) > W && !/(inline|table)/.test(cs.display)) setI(el, 'width', 'auto');
      }
    }
    if (wide()) setI(root, 'overflow-x', 'auto');  // still wider: it scrolls sideways rather than being cut off
    return true;
  };
  var fitT = 0;
  function fitSoon() { clearTimeout(fitT); fitT = setTimeout(function () { rb.fitWidth(); }, 60); }

  // ---------- on load: maths typeset, sliders filled, the page fitted to its frame
  function ready() {
    // words on the accent colour (a filled button) are dark on a light accent and white on a dark one
    try {
      var probe = document.createElement('i'); probe.style.color = 'var(--kit-accent)'; document.body.append(probe);
      var pm = /(\d+)[, ]+(\d+)[, ]+(\d+)/.exec(getComputedStyle(probe).color); probe.remove();
      if (pm && (0.2126 * pm[1] + 0.7152 * pm[2] + 0.0722 * pm[3]) / 255 > 0.6) document.documentElement.style.setProperty('--kit-on-accent', '#14181c');
    } catch (e) { /* white stays */ }
    rb.math(document.body);
    requestAnimationFrame(function () { rb.fitMath(document); rb.fitWidth(); });
    document.querySelectorAll('input[type="range"]').forEach(fill);
    // "(resets)" marks the odd control that starts the model again; when most of them do, the mark says nothing
    var marks = document.querySelectorAll('rb-slider .resets, rb-select .resets');
    if (marks.length > 2) marks.forEach(function (m) { m.remove(); });
    // charts, 3D stages and late content change the width after load
    [300, 1200, 2500].forEach(function (ms) { setTimeout(function () { rb.fitWidth(); }, ms); });
    if (window.ResizeObserver) new ResizeObserver(fitSoon).observe(document.body);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ready); else ready();
})();
