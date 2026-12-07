/* research_brain page kit: helpers and components inside an interactive page's sealed frame (window.rb).
 * static/pages.js puts this (and kit.css, and the libraries a page uses) in the frame before the page's own code,
 * so the AI only has to describe what it wants and the kit does the craft:
 *
 *   <rb-slider name="T" label="Electron temperature" min="1" max="50" value="5" unit="eV"></rb-slider>
 *   <rb-stat label="Debye length" id="ld" unit="µm"></rb-stat>      rb.set('ld', 12.3)
 *   <rb-tabs><section data-tab="Thrust">…</section><section data-tab="Isp">…</section></rb-tabs>
 *   <rb-toggle name="efield" label="Electric field"></rb-toggle>
 *   <rb-eq>\lambda_D = \sqrt{\varepsilon_0 k T_e / n e^2}</rb-eq>   (needs KaTeX: pages that use math get it)
 *   rb.params()            every slider and toggle value by name; rb.on(fn) calls fn(params) now and on every change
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
    document.querySelectorAll('rb-slider[name], rb-toggle[name], input[name], select[name]').forEach(function (el) {
      var n = el.getAttribute('name');
      if (el.tagName === 'RB-SLIDER') out[n] = el.value;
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
  /** Show a value in an <rb-stat id> or any element by id (numbers get rb.fmt with the element's unit). */
  rb.set = function (id, value, unit) {
    var el = typeof id === 'string' ? document.getElementById(id) : id;
    if (!el) return;
    if (el.tagName === 'RB-STAT') { el.value = value; if (unit != null) el.setAttribute('unit', unit); return; }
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
      var nm = document.createElement('span'); nm.className = 'name'; nm.innerHTML = rb.label(attr(this, 'label', attr(this, 'name', '')));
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
    static get observedAttributes() { return ['value', 'unit', 'label', 'sub']; }
    connectedCallback() { this._draw(); }
    attributeChangedCallback() { if (this.isConnected) this._draw(); }
    get value() { return this._val; }
    set value(v) { var was = this._val; this._val = v; this._draw(); if (was !== undefined && was !== v) rb.pulse(this.querySelector('.value') || this); }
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
      } else out.textContent = v == null ? 'n/a' : String(v);
      var sub = this.querySelector('.sub'); sub.textContent = attr(this, 'sub', ''); sub.hidden = !sub.textContent;
    }
  });

  define('rb-tabs', class extends HTMLElement {
    connectedCallback() {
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
    rb.math(document.body);
    requestAnimationFrame(function () { rb.fitMath(document); rb.fitWidth(); });
    document.querySelectorAll('input[type="range"]').forEach(fill);
    // charts, 3D stages and late content change the width after load
    [300, 1200, 2500].forEach(function (ms) { setTimeout(function () { rb.fitWidth(); }, ms); });
    if (window.ResizeObserver) new ResizeObserver(fitSoon).observe(document.body);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ready); else ready();
})();
