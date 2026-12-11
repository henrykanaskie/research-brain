/* The app's own tooltip, in place of the computer's plain one: any element with a title (or data-tip) shows its
 * words in a small card in the app's looks, light or dark, after a short rest of the mouse or when you reach it with
 * the keyboard. One listener on the page, so elements added later have it too, inside dialogs and menus as well.
 *
 * How the plain tooltip is kept away without losing anything:
 * - while the mouse is on the element, its title attribute (and a titled parent's) is taken off (the plain tooltip
 *   shows only for an element that has one) and put back when you leave or press; keyboard focus shows the card
 *   and leaves the title alone (the plain tooltip never shows for focus);
 * - meanwhile the element's own title, getAttribute('title'), setAttribute('title') and removeAttribute('title') read
 *   and write the words kept here, so code that changes a title on the fly (a button that becomes "Stop") works as
 *   before and the shown card follows it;
 * - screen readers lose nothing: an element named only by its title gets that name as aria-label meanwhile;
 *   one with a name of its own gets the words as its description (aria-describedby the card).
 * Hidden on scroll, on a press and on Escape (Escape is not swallowed: the menu or dialog under it closes as before).
 * Touch does nothing (no hover there). It never reaches inside the sealed page frames (another document) and leaves
 * canvases, iframes and anything marked data-notip alone. Placed under the element, above it when there is no room,
 * and always inside the window. */
(function () {
  'use strict';
  const SKIP = 'iframe, canvas, option, [data-notip]';
  const GAP = 8, EDGE = 6, DELAY = 950, WARM = 320, WARM_FOR = 350;

  const css = document.createElement('style');
  css.textContent = `
  #rb-tip { position: fixed; left: 0; top: 0; z-index: 2147483000; max-width: min(320px, calc(100vw - 12px)); box-sizing: border-box;
    padding: 6px 10px; border-radius: var(--r-md, 10px); background: var(--sheet, #F7F7F4); color: var(--ink, #15181B);
    border: 1px solid color-mix(in srgb, var(--ink, #15181B) 12%, var(--rule, #D5D7D1));
    font: 12px/1.45 var(--sans, -apple-system, sans-serif); letter-spacing: .005em; white-space: pre-line; overflow-wrap: anywhere;
    box-shadow: var(--elev-shadow, 0 8px 24px rgba(0, 0, 0, .10), 0 1px 3px rgba(0, 0, 0, .06));
    pointer-events: none; opacity: 0; transition: opacity .15s ease-out; }
  #rb-tip.on { opacity: 1; }
  #rb-tip[hidden] { display: none; }
  @media (prefers-reduced-motion: reduce) { #rb-tip { transition: none; } }`;
  document.head.appendChild(css);

  const tip = document.createElement('div');
  tip.id = 'rb-tip'; tip.setAttribute('role', 'tooltip'); tip.hidden = true;
  const mount = () => { if (!tip.isConnected && document.body) document.body.appendChild(tip); };
  mount();

  let cur = null;        // the armed element
  let text = '';         // its words
  let how = '';          // 'pointer' | 'focus'
  let setLabel = false, setDesc = false, quiet = false;
  let timer = 0, lastShown = 0;

  const wordsOf = (el) => (el.hasAttribute('title') ? el.getAttribute('title') : el.getAttribute('data-tip')) || '';  // an armed one answers from `kept`
  const target = (node) => {
    const el = node && node.closest ? node.closest('[title], [data-tip]') : null;
    if (!el || el === document.documentElement || el === document.body) return null;
    if (el.closest(SKIP) || el.id === 'rb-tip') return null;
    return wordsOf(el).trim() ? el : null;
  };
  /** Named by something other than its title: aria-label(ledby), its text, an <img alt>, or a <label>. */
  function named(el) {
    if (el.getAttribute('aria-label') || el.getAttribute('aria-labelledby')) return true;
    if (el.labels && el.labels.length) return true;
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) return !!el.getAttribute('placeholder');
    if ((el.textContent || '').trim()) return true;
    return !!el.querySelector('img[alt]:not([alt=""])');
  }
  function paint() {
    tip.textContent = text;
    if (setLabel && cur) P.setAttribute.call(cur, 'aria-label', text);
    if (!tip.hidden) place();
  }

  // titles taken off while armed: the element and its titled ancestors (the plain tooltip would show an
  // ancestor's title otherwise). Each one's title, getAttribute/hasAttribute/setAttribute/removeAttribute('title')
  // read and write the words kept here, so code that reads or changes a title meanwhile sees no difference.
  const kept = new Map();
  const P = HTMLElement.prototype;
  const isT = (n) => String(n).toLowerCase() === 'title';
  function strip(el) {
    const words = P.getAttribute.call(el, 'title');
    if (words === null || kept.has(el)) return;
    kept.set(el, words);
    P.removeAttribute.call(el, 'title');
    const put = (v) => { kept.set(el, v); if (el === cur) { text = v || ''; if (!text) hide(); paint(); } };
    Object.defineProperties(el, {
      title: { configurable: true, get: () => kept.get(el) || '', set: (v) => put(String(v)) },
      getAttribute: { configurable: true, value(n) { return isT(n) ? kept.get(el) : P.getAttribute.call(this, n); } },
      hasAttribute: { configurable: true, value(n) { return isT(n) ? kept.get(el) !== null : P.hasAttribute.call(this, n); } },
      setAttribute: { configurable: true, value(n, v) { if (isT(n)) put(String(v)); else P.setAttribute.call(this, n, v); } },
      removeAttribute: { configurable: true, value(n) { if (isT(n)) put(null); else P.removeAttribute.call(this, n); } },
    });
  }
  function unstrip() {
    for (const [el, words] of kept) {
      for (const k of ['title', 'getAttribute', 'hasAttribute', 'setAttribute', 'removeAttribute']) delete el[k];
      if (words !== null && !el.hasAttribute('title')) el.setAttribute('title', words);
    }
    kept.clear();
  }

  /** The mouse is on it: the plain tooltip would show, so the titles go (kept here), and the name stays. Not for
   *  keyboard focus: the plain tooltip never shows for focus, so a focused element keeps its title as it is. */
  function takeTitles(el) {
    for (let a = el; a && a !== document.body && a !== document.documentElement; a = a.parentElement) {
      if (P.hasAttribute.call(a, 'title')) strip(a);
    }
    if (!kept.has(el)) return;
    setLabel = !named(el);
    if (setLabel) P.setAttribute.call(el, 'aria-label', text);
    else {
      const d = (P.getAttribute.call(el, 'aria-describedby') || '').split(/\s+/).filter(Boolean);
      setDesc = !d.includes(tip.id);
      if (setDesc) P.setAttribute.call(el, 'aria-describedby', d.concat(tip.id).join(' '));
    }
  }

  function arm(el, why) {
    if (cur === el) {
      if (why === 'pointer' && how === 'focus') { how = 'pointer'; takeTitles(el); }
      return;
    }
    disarm();
    mount();
    cur = el; how = why; quiet = false;
    text = wordsOf(el);
    tip.textContent = text;
    if (why === 'pointer') takeTitles(el);
    clearTimeout(timer);
    timer = setTimeout(show, Date.now() - lastShown < WARM_FOR ? WARM : DELAY);
  }

  function disarm() {
    clearTimeout(timer);
    hide();
    const el = cur;
    unstrip();
    if (!el) return;
    cur = null;
    if (setLabel) el.removeAttribute('aria-label');
    if (setDesc) {
      const d = (el.getAttribute('aria-describedby') || '').split(/\s+/).filter((x) => x && x !== tip.id);
      if (d.length) el.setAttribute('aria-describedby', d.join(' ')); else el.removeAttribute('aria-describedby');
    }
    setLabel = setDesc = false;
  }

  function place() {
    if (!cur) return;
    const r = cur.getBoundingClientRect();
    const vw = document.documentElement.clientWidth || window.innerWidth, vh = document.documentElement.clientHeight || window.innerHeight;
    tip.style.left = '0px'; tip.style.top = '0px';
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    let top = r.bottom + GAP;
    if (top + th > vh - EDGE) top = r.top - GAP - th;                  // no room below: above
    top = Math.max(EDGE, Math.min(top, vh - EDGE - th));
    let left = r.left + r.width / 2 - tw / 2;
    left = Math.max(EDGE, Math.min(left, vw - EDGE - tw));
    tip.style.left = `${Math.round(left)}px`; tip.style.top = `${Math.round(top)}px`;
  }

  function show() {
    if (cur && !kept.has(cur)) text = wordsOf(cur);  // focus: the title as it is now
    if (!cur || quiet || !text.trim()) return;
    if (!cur.isConnected) { disarm(); return; }
    const r = cur.getBoundingClientRect();
    if (!r.width && !r.height) return;
    tip.textContent = text;
    tip.hidden = false;
    place();
    void tip.offsetWidth;
    tip.classList.add('on');
    lastShown = Date.now();
  }
  function hide() {
    clearTimeout(timer);
    if (!tip.hidden) lastShown = Date.now();
    tip.classList.remove('on');
    tip.hidden = true;
  }
  /** Out of sight until the element is left and reached again (a press, Escape, a scroll). */
  function hush() { quiet = true; hide(); }

  // ---- the mouse (and pen); touch has no hover, so nothing happens there
  document.addEventListener('pointerover', (e) => {
    if (e.pointerType === 'touch') return;
    // only a mouse that moves arms an element (pointermove below): the page moving under a resting mouse (a panel
    // sliding in) does not, so a title is not taken off an element nobody pointed at
    const el = target(e.target);
    if (cur && how === 'pointer' && el !== cur) disarm();
  }, true);
  document.addEventListener('pointerout', (e) => {
    if (!cur || how !== 'pointer' || e.pointerType === 'touch') return;
    const to = e.relatedTarget;
    if (!to || !cur.contains(to)) { if (!to || !target(to)) disarm(); }
  }, true);
  // the mouse moving onto a titled element (or on it again after a press) arms it;
  // moving while still waiting resets the timer so popups only appear once the cursor rests
  document.addEventListener('pointermove', (e) => {
    if (e.pointerType === 'touch') return;
    const el = target(e.target);
    if (el && el !== cur) { arm(el, 'pointer'); }
    else if (el && el === cur && how === 'pointer' && tip.hidden && !quiet) {
      clearTimeout(timer);
      timer = setTimeout(show, Date.now() - lastShown < WARM_FOR ? WARM : DELAY);
    }
  }, { capture: true, passive: true });
  // a press: the card goes and the title is given back at once (code that changes a button's title as it is pressed,
  // "Stop (Esc)", then sets the real one); moving on the element again takes it away again
  document.addEventListener('pointerdown', () => disarm(), true);

  // ---- the keyboard
  const visibleFocus = (el) => { try { return el.matches(':focus-visible'); } catch { return true; } };
  document.addEventListener('focusin', (e) => {
    const el = target(e.target);
    if (!el || el !== e.target || !visibleFocus(el)) return;
    arm(el, 'focus');
  }, true);
  document.addEventListener('focusout', (e) => {
    if (cur && how === 'focus' && e.target === cur) disarm();
  }, true);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && cur) hush(); }, true);

  // ---- anything that moves the page under it
  document.addEventListener('scroll', () => { if (cur) hush(); }, { capture: true, passive: true });
  window.addEventListener('wheel', () => { if (cur) hush(); }, { capture: true, passive: true });
  window.addEventListener('resize', () => { if (cur) hush(); });
  window.addEventListener('blur', () => disarm());
  document.addEventListener('visibilitychange', () => { if (document.hidden) disarm(); });

  window.__rbTooltip = { hide: hush, release: disarm, get el() { return cur; }, node: tip };
})();
