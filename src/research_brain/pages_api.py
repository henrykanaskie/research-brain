"""The sealed frame interactive pages run in (static/pages.js). Installed by app/server.py.

    GET /pageframe      a tiny shell page that receives one HTML document from the app by postMessage and runs it

A ```page block in an answer is a whole HTML document the AI wrote (an explainer, a simulation, a calculator).
It runs here, never in the app's own page, sealed off by three independent locks:

  1. The iframe has sandbox="allow-scripts" and nothing else (static/pages.js): the page's origin is opaque, so it
     can't read the app's page, cookies or storage, can't open windows, submit forms or navigate the app.
  2. This response's own Content-Security-Policy (below, not the app's): no network at all (connect-src, img-src
     and font-src allow only data: and blob:), no plugins, no forms, no frames inside it, and a `sandbox`
     directive, so even opening /pageframe directly gives an opaque, scripts-only document. (The owner can open
     this one lock, and only to https, with "Pages may use the internet": NET_CSP below.)
     What the policy cannot say is "no WebRTC": RTCPeerConnection sends to any address, connect-src or not, and
     Chrome and WebKit ignore the policy's own word for it (webrtc 'block'). LOCK below takes it away before the
     page's code runs, and with it frames inside the page (frame-src does not cover srcdoc), where a new one is.
  3. The server refuses requests from an opaque origin (Origin: null, app/security.py), so a page that slipped
     past the policy still couldn't reach the API.

Why a route and not srcdoc or a blob: URL: documents made from srcdoc, blob: and data: inherit the embedding
page's policy, and the app's policy (rightly) allows no inline scripts, so a page's own <script> wouldn't run.
This route gives the page a policy of its own instead of loosening the app's.

The shell accepts exactly one message, from its parent, then replaces itself with the page (document.write keeps
the same document, so the policy stays). The message also carries the page kit (static/pagekit/: a design system,
components and helpers, and only the libraries the page uses: D3, Three.js, Chart.js, KaTeX, preact with htm),
as inline code: so a page gets all of that while this frame still loads nothing from anywhere.
GET /api/pagekit/katex.css is KaTeX's stylesheet with its fonts inside it, for that kit. The page reports its height, and any error, back to the parent with
the token the parent gave it; the parent checks both the frame and the token (static/pages.js).
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

router = APIRouter()

PAGE_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
            "media-src data: blob:; font-src data:; connect-src 'none'; frame-src 'none'; worker-src 'none'; "
            "object-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'; sandbox allow-scripts; "
            "trusted-types default; require-trusted-types-for 'script'")

# "Pages may use the internet" (Settings, Permissions; off unless the owner switches it on, kept in the app's own
# settings.json, never inside a library). The owner, 2026-12-15, on pages falling short of a Claude artifact: "there
# should be a part of the user customization that is like do you want this to have full features, and assume the
# same risk". With it on, a page may load libraries and data over https, as an artifact does (React with JSX,
# Tailwind, Plotly, live data). Locks 1 and 3 above stay: the frame is still sandbox="allow-scripts" with an opaque
# origin, so the page cannot read the app, its storage or its cookies, and the server still refuses it. Only https
# is allowed, so nothing on this computer or the local network (http://127.0.0.1, a router) can be reached. What it
# costs: a page could send what is written in it (which may quote your library) to a server on the internet.
SETTING_NET = "page_internet"
NET_CSP = ("default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' https: blob:; style-src 'unsafe-inline' https:; "
           "img-src data: blob: https:; media-src data: blob: https:; font-src data: https:; connect-src https:; "
           "frame-src 'none'; worker-src blob:; object-src 'none'; form-action 'none'; base-uri 'none'; "
           "frame-ancestors 'self'; sandbox allow-scripts; trusted-types default; require-trusted-types-for 'script'")


def net_setting() -> bool:
    """The owner's choice, "Pages may use the internet"."""
    try:
        from . import paths
        return paths.load_settings().get(SETTING_NET) is True
    except Exception:
        return False


def net_allowed() -> bool:
    """True only when the owner switched "Pages may use the internet" on and Offline is off (app/netgate.py)."""
    from . import netgate
    return net_setting() and netgate.allowed()


def set_net(on: bool) -> bool:
    from . import paths
    paths.save_settings({SETTING_NET: True if on else None})
    return net_setting()


# What runs before the page itself: errors and size go to the parent (with its token), nothing else
REPORTER = r"""<script>(function () {
  var T = %TOKEN%, P = window.parent, last = 0;
  function post(m) { try { m.token = T; P.postMessage(m, '*'); } catch (e) {} }
  window.addEventListener('error', function (e) {
    var st = e && e.error && e.error.stack ? ' — ' + String(e.error.stack).split('\n')[0].slice(0, 140) : '';
    post({ type: 'rb-page-error', message: String((e && e.message) || 'error') + (e && e.lineno ? ' (line ' + e.lineno + ')' : '') + st });
  });
  // Esc inside the page (focus is in the frame after a click) still closes the app's big view of it
  window.addEventListener('keydown', function (e) { if (e.key === 'Escape') post({ type: 'rb-page-escape' }); });
  window.addEventListener('unhandledrejection', function (e) {
    post({ type: 'rb-page-error', message: 'Unhandled promise rejection: ' + String(e && e.reason && (e.reason.message || e.reason)) });
  });
  function size() {
    var d = document.documentElement, b = document.body;
    var h = Math.ceil(Math.max(d ? d.scrollHeight : 0, b ? b.scrollHeight : 0));
    if (h && Math.abs(h - last) > 1) { last = h; post({ type: 'rb-page-height', height: h }); }
  }
  window.addEventListener('load', function () {
    size(); post({ type: 'rb-page-ready' });
    if (window.ResizeObserver) new ResizeObserver(size).observe(document.documentElement);
    setInterval(size, 500);
  });
  // ---- a look at the page as it is drawn (only in the hidden copy the app makes for this: static/pages.js look()).
  // What a person would see at a glance and an AI writing blind cannot: nothing drawn on a canvas, "NaN" where a
  // number belongs, a page wider than its frame, a slider that changes nothing, an error it logged. The list goes
  // back to the app, which asks the AI once to fix those things.
  var LOOK = %INSPECT%, said = [];
  if (LOOK) {
    try {
      var ce = console.error;
      console.error = function () {
        try { if (said.length < 3) said.push(Array.prototype.slice.call(arguments).map(String).join(' ').slice(0, 160)); } catch (e) {}
        return ce.apply(console, arguments);
      };
    } catch (e) {}
  }
  function seen(el) {
    var r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    var cs = getComputedStyle(el);
    return cs.visibility !== 'hidden' && cs.display !== 'none' && +cs.opacity !== 0;
  }
  function hash(t) { var h = 5381; for (var i = 0; i < t.length; i++) h = ((h << 5) + h + t.charCodeAt(i)) | 0; return h >>> 0; }
  function named(el) {
    var t = el.tagName.toLowerCase();
    if (el.id) return '<' + t + ' id="' + el.id + '">';
    var c = typeof el.className === 'string' && el.className.trim() ? ' class="' + el.className.trim().slice(0, 40) + '"' : '';
    return '<' + t + c + '>';
  }
  // a 2D canvas read at 8 rows: {blank, sum}; null for one that cannot be read (WebGL) or has no drawing surface yet
  function canvasSig(c) {
    try {
      if (!c.width || !c.height || c.__rbNo2d) return null;
      var x = c.getContext('2d');
      if (!x) { c.__rbNo2d = true; return null; }
      var w = c.width, h = c.height, first = null, same = true, sum = 0, step = 4 * Math.max(1, Math.floor(w / 64));
      for (var i = 0; i < 8; i++) {
        var d = x.getImageData(0, Math.min(h - 1, Math.floor((i + 0.5) * h / 8)), w, 1).data;
        for (var k = 0; k < d.length; k += step) {
          var v = ((d[k] << 24) | (d[k + 1] << 16) | (d[k + 2] << 8) | d[k + 3]) >>> 0;
          if (first === null) first = v; else if (v !== first) same = false;
          sum = (sum * 31 + v) >>> 0;
        }
      }
      return { blank: same, sum: sum };
    } catch (e) { return null; }
  }
  function drawn() {
    var a = [], cs = document.querySelectorAll('canvas'), sv = document.querySelectorAll('svg');
    for (var i = 0; i < cs.length; i++) { var g = canvasSig(cs[i]); a.push(g ? g.sum : 'x'); }
    for (var j = 0; j < sv.length; j++) a.push(hash(sv[j].innerHTML));
    return a.join(',');
  }
  // the text the page shows, without what is inside `skip` (a control's own label and value)
  function words(skip) {
    var out = '', w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, null), n;
    while ((n = w.nextNode())) {
      var p = n.parentNode;
      if (!p || /^(SCRIPT|STYLE|TEMPLATE|NOSCRIPT)$/.test(p.nodeName) || (skip && skip.contains(p))) continue;
      out += n.nodeValue;
      if (out.length > 40000) break;
    }
    return out;
  }
  // after ms and the next two frames (or 120 ms more, where a frame out of sight gets none)
  function wait(ms, fn) {
    setTimeout(function () {
      var went = false;
      function go() { if (!went) { went = true; fn(); } }
      requestAnimationFrame(function () { requestAnimationFrame(go); });
      setTimeout(go, 120);
    }, ms);
  }
  function look() {
    var out = [], d = document.documentElement, b = document.body;
    function done() { post({ type: 'rb-page-inspect', findings: out.slice(0, 8) }); }
    if (!b) return done();
    try {
      // wider than the room it has
      var vw = window.innerWidth;
      if (d.scrollWidth > vw + 6) {
        var all = b.querySelectorAll('*'), worst = null, far = vw + 6;
        for (var i = 0; i < all.length && i < 3000; i++) {
          var r = all[i].getBoundingClientRect();
          if (r.width > 1 && r.right > far && !all[i].querySelector('*')) { far = r.right; worst = all[i]; }
        }
        out.push('the page is wider than the room it is shown in (' + d.scrollWidth + ' px wide in ' + vw + ' px), so it scrolls sideways'
          + (worst ? ': ' + named(worst) + ' reaches ' + Math.round(far) + ' px and does not shrink or wrap' : ''));
      }
      // a value that is not one
      var w = document.createTreeWalker(b, NodeFilter.SHOW_TEXT, null), n, bad = 0;
      while ((n = w.nextNode()) && bad < 3) {
        var p = n.parentElement;
        if (!p || /^(SCRIPT|STYLE|TEMPLATE|NOSCRIPT|CODE|PRE|TEXTAREA)$/.test(p.nodeName) || p.closest('code, pre, details:not([open])')) continue;
        var m = /(^|[^A-Za-z])(NaN|undefined|-?Infinity)(?![A-Za-z])|\[object Object\]/.exec(n.nodeValue);
        if (!m || !seen(p)) continue;
        bad++;
        // (with the words around it: "Half-life: NaN s", not a bare "NaN")
        var near = p;
        for (var up = 0; up < 3 && near.parentElement && near !== b && (near.textContent || '').trim().length < 16; up++) near = near.parentElement;
        if (near === b) near = p;
        out.push('the page shows "' + (m[2] || '[object Object]') + '" where a value belongs: "' + (near.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 90) + '"');
      }
      // a canvas with nothing on it
      var cs = document.querySelectorAll('canvas'), blank = 0;
      for (var c = 0; c < cs.length && blank < 2; c++) {
        var box = cs[c].getBoundingClientRect();
        if (box.width < 40 || box.height < 40 || !seen(cs[c])) continue;
        var g = canvasSig(cs[c]);
        if (g && g.blank) { blank++; out.push('a canvas has nothing drawn on it: ' + named(cs[c]) + ', ' + Math.round(box.width) + ' by ' + Math.round(box.height) + ' px'); }
      }
      if ((b.innerText || '').replace(/\s+/g, '').length < 30 && !b.querySelector('canvas, svg, img')) out.push('the page shows almost nothing');
      for (var e = 0; e < said.length; e++) out.push('it logged an error: ' + said[e]);
    } catch (err) {}
    // a slider that changes nothing. Not tried where the page moves by itself (nothing could be told apart), nor
    // where it runs on Play, Step or Reset (a slider may rightly wait for the next run).
    var ranges = [];
    try {
      var rs = document.querySelectorAll('input[type=range]'), bs = document.querySelectorAll('button, [role=button]'), runs = false;
      for (var q = 0; q < bs.length; q++) if (/\b(play|pause|run|start|step|reset|restart|go)\b/i.test(bs[q].textContent || bs[q].getAttribute('aria-label') || '')) runs = true;
      if (!runs) for (var k = 0; k < rs.length && ranges.length < 6; k++) if (seen(rs[k]) && !rs[k].disabled) ranges.push(rs[k]);
    } catch (err) {}
    if (!ranges.length) return done();
    var before = drawn();
    wait(260, function () {
      if (drawn() !== before) return done();   // it animates
      var i = 0;
      function fire(r) { r.dispatchEvent(new Event('input', { bubbles: true })); r.dispatchEvent(new Event('change', { bubbles: true })); }
      function next() {
        if (i >= ranges.length) return done();
        var r = ranges[i++], holder = r.closest('rb-slider, label, .ctl, .control, .field') || r.parentElement || r;
        var lo = parseFloat(r.min), hi = parseFloat(r.max), old = r.value;
        if (!isFinite(lo)) lo = 0; if (!isFinite(hi)) hi = 100;
        if (!(hi > lo)) return next();
        var pic = drawn(), txt = hash(words(holder));
        var at = (parseFloat(old) - lo) / (hi - lo);
        r.value = String(lo + (hi - lo) * (at > 0.5 ? 0.15 : 0.85));
        if (r.value === old) return next();
        fire(r);
        wait(280, function () {
          var dead = drawn() === pic && hash(words(holder)) === txt;
          r.value = old; fire(r);
          if (dead) {
            var name = (r.getAttribute('aria-label') || (holder.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 50) || named(r));
            out.push('moving the slider "' + name + '" changes nothing the page shows (no drawing and no number changed)');
          }
          wait(40, next);
        });
      }
      next();
    });
  }
  if (LOOK) window.addEventListener('load', function () { setTimeout(look, 1500); });
  var rec = null, recChunks = [], recMime = '';
  function bestCanvas() {
    var cs = Array.prototype.slice.call(document.querySelectorAll('canvas'));
    var best = null, area = 0;
    for (var i = 0; i < cs.length; i++) {
      var r = cs[i].getBoundingClientRect();
      var a = r.width * r.height;
      if (a > area) { area = a; best = cs[i]; }
    }
    return best;
  }
  // ---- a picture of the page as it stands, for Polish (static/harness.js): the app cannot picture a sealed frame
  // from outside, so the page draws itself. A copy of the document (its style sheets, each canvas as the image it
  // shows now, each control at its present value, no scripts) is laid into an SVG and painted on a canvas. Checked
  // in Chromium and WebKit: a data: SVG leaves the canvas readable. Pictures from the internet are left out.
  function shoot() {
    function fail(m) { post({ type: 'rb-page-picture', image: '', message: String(m).slice(0, 200) }); }
    try {
      var d = document.documentElement, b = document.body;
      var w = Math.max(320, Math.min(d.clientWidth || window.innerWidth, 1400));
      var h = Math.max(200, Math.min(Math.max(d.scrollHeight, b ? b.scrollHeight : 0), 2600));
      var copy = d.cloneNode(true);
      var from = d.querySelectorAll('canvas, input, textarea, select, img'), to = copy.querySelectorAll('canvas, input, textarea, select, img');
      for (var i = 0; i < from.length && i < to.length; i++) {
        var a = from[i], c = to[i], tag = a.tagName;
        if (tag === 'CANVAS') {
          var im = document.createElement('img'), box = a.getBoundingClientRect();
          try { im.setAttribute('src', a.toDataURL('image/png')); } catch (e) {}
          for (var k = 0; k < a.attributes.length; k++) if (/^(id|class|style)$/.test(a.attributes[k].name)) im.setAttribute(a.attributes[k].name, a.attributes[k].value);
          im.style.width = box.width + 'px'; im.style.height = box.height + 'px';
          c.parentNode.replaceChild(im, c);
        } else if (tag === 'IMG') {
          if (!/^data:/i.test(a.getAttribute('src') || '')) c.removeAttribute('src');
          c.removeAttribute('srcset');
        } else if (tag === 'TEXTAREA') { c.textContent = a.value;
        } else if (tag === 'SELECT') {
          for (var o = 0; o < c.options.length; o++) { if (o === a.selectedIndex) c.options[o].setAttribute('selected', ''); else c.options[o].removeAttribute('selected'); }
        } else if (a.type === 'checkbox' || a.type === 'radio') { if (a.checked) c.setAttribute('checked', ''); else c.removeAttribute('checked');
        } else if (a.type !== 'file' && a.type !== 'password') c.setAttribute('value', a.value);
      }
      var drop = copy.querySelectorAll('script, template, noscript, link, iframe, video, audio, object, embed, base, meta');
      for (var j = 0; j < drop.length; j++) drop[j].parentNode.removeChild(drop[j]);
      var css = copy.querySelectorAll('style');   // (a style sheet may not fetch anything either)
      for (var q = 0; q < css.length; q++) css[q].textContent = css[q].textContent.replace(/@import[^;]*;/gi, '').replace(/url\(\s*(['"]?)(?!data:)[^)]*\1\s*\)/gi, 'none');
      var bg = getComputedStyle(b).backgroundColor, bg2 = getComputedStyle(d).backgroundColor, clear = /^(transparent|rgba\(0, 0, 0, 0\))$/;
      var paper = !clear.test(bg) ? bg : !clear.test(bg2) ? bg2 : '#FFFFFF';
      var xml = new XMLSerializer().serializeToString(copy);
      var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="' + w + '" height="' + h + '"><foreignObject x="0" y="0" width="' + w + '" height="' + h + '">' + xml + '</foreignObject></svg>';
      var img = new Image();
      img.onerror = function () { fail('the page could not be drawn as a picture'); };
      img.onload = function () {
        try {
          var k = Math.min(1.5, 1600 / w), cv = document.createElement('canvas');
          cv.width = Math.round(w * k); cv.height = Math.round(h * k);
          var g = cv.getContext('2d');
          g.fillStyle = paper; g.fillRect(0, 0, cv.width, cv.height);
          g.drawImage(img, 0, 0, cv.width, cv.height);
          post({ type: 'rb-page-picture', image: cv.toDataURL('image/png'), w: w, h: h });
        } catch (e) { fail(e && e.message || e); }
      };
      img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
    } catch (e) { fail(e && e.message || e); }
  }
  window.addEventListener('message', function (e) {
    if (e.source !== window.parent || !e.data || e.data.token !== T) return;
    if (e.data.type === 'rb-page-shoot') { shoot(); return; }
    if (e.data.type === 'rb-page-ping') { post({ type: 'rb-page-alive' }); return; }  // (it is not stuck: static/pages.js)
    if (e.data.type === 'rb-page-rec-start') {
      if (rec && rec.state === 'recording') return;
      var c = bestCanvas();
      if (!c || typeof c.captureStream !== 'function' || typeof window.MediaRecorder !== 'function') {
        post({ type: 'rb-page-rec-err', message: 'No recordable <canvas> animation found in this page.' });
        return;
      }
      var mimes = ['video/mp4;codecs=avc1', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'];
      recMime = '';
      for (var i = 0; i < mimes.length; i++) {
        if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(mimes[i])) { recMime = mimes[i]; break; }
      }
      try {
        var stream = c.captureStream(30);
        recChunks = [];
        rec = recMime ? new MediaRecorder(stream, { mimeType: recMime, videoBitsPerSecond: 6000000 }) : new MediaRecorder(stream);
        rec.ondataavailable = function (ev) { if (ev.data && ev.data.size > 0) recChunks.push(ev.data); };
        rec.onstop = function () {
          var mime = recMime || (rec && rec.mimeType) || 'video/webm';
          var blob = new Blob(recChunks, { type: mime });
          recChunks = [];
          blob.arrayBuffer().then(function (buf) {
            try { window.parent.postMessage({ type: 'rb-page-rec-done', token: T, buf: buf, mime: mime }, '*', [buf]); }
            catch (_) { post({ type: 'rb-page-rec-err', message: 'Could not transfer recorded video.' }); }
          });
        };
        rec.start(250);
        post({ type: 'rb-page-rec-state', recording: true, mime: recMime || 'video/webm' });
      } catch (err) {
        post({ type: 'rb-page-rec-err', message: String(err && err.message || err) });
      }
    } else if (e.data.type === 'rb-page-rec-stop') {
      if (rec && rec.state === 'recording') {
        try { rec.stop(); } catch (_) {}
      }
    }
  });
})();</script>"""

# Runs in the shell before the page is written into it. No WebRTC in this window; and none in a frame of the page's
# own, because no such frame stays: HTML passes a Trusted Types policy that renames the tags (PAGE_CSP makes the
# browser use it for every way HTML gets in), and a frame made in any other way is removed as it is inserted, before
# anything in it runs. Shadow trees are watched like the page itself.
LOCK = r"""
  ['RTCPeerConnection', 'webkitRTCPeerConnection', 'RTCIceTransport', 'XSLTProcessor'].forEach(function (n) {
    try { delete window[n]; } catch (e) {}
    try { Object.defineProperty(window, n, { value: undefined }); } catch (e) {}
  });
  // The page can replace every built-in (String.prototype.replace, Element.prototype.remove, ...), so what runs after
  // it has started uses only what is saved here, own properties and indexes: nothing it could have changed.
  var call = Reflect.apply, Str = String, bare = Object.create, sliceOf = Str.prototype.slice, find = Str.prototype.indexOf;
  var all = Document.prototype.querySelectorAll, allIn = DocumentFragment.prototype.querySelectorAll, drop = Element.prototype.remove;
  var Watcher = MutationObserver, observe = Watcher.prototype.observe, shadow = Element.prototype.attachShadow;
  var write = Document.prototype.write;
  var FRAMES = 'iframe,frame,object,embed,fencedframe', LOWER = bare(null), BAD = bare(null), k;
  for (k = 0; k < 26; k++) LOWER['ABCDEFGHIJKLMNOPQRSTUVWXYZ'[k]] = 'abcdefghijklmnopqrstuvwxyz'[k];
  FRAMES.split(',').concat('!entity').forEach(function (n) { BAD[n] = true; });
  function lower(c) { return LOWER[c] || c; }
  function space(c) { return c === ' ' || c === '\n' || c === '\t' || c === '\r' || c === '\f'; }
  // The HTML with every frame's tag renamed (<iframe> to <x-iframe>, also <h:iframe> in XML), entities that could
  // hold one, and shadow roots written as HTML. Only a whole tag name counts: i<frame; in a script stays as it is.
  function noFrames(s) {
    s = '' + s;
    var out = '', from = 0, i = call(find, s, ['<']), templates = false, j, c, name;
    for (; i >= 0; i = call(find, s, ['<', i + 1])) {
      j = i + (s[i + 1] === '/' ? 2 : 1); name = '';
      for (var e = j; e < s.length && !space(c = s[e]) && c !== '/' && c !== '>' && c !== '<'; e++) name = c === ':' ? '' : name + lower(c);
      if (BAD[name]) { out += call(sliceOf, s, [from, j]) + 'x-'; from = j; }
      if (name === 'template') templates = true;
    }
    s = out + call(sliceOf, s, [from]);
    if (!templates) return s;
    var WORD = 'shadowrootmode';
    for (out = '', from = 0, i = 0, j = 0; i < s.length; i++) {
      j = lower(s[i]) === WORD[j] ? j + 1 : (lower(s[i]) === 's' ? 1 : 0);
      if (j === WORD.length) {
        j = 0; c = s[i - WORD.length];
        if (space(c) || c === '/' || c === '"' || c === "'") { out += call(sliceOf, s, [from, i - WORD.length + 1]) + 'x-'; from = i - WORD.length + 1; }
      }
    }
    return out + call(sliceOf, s, [from]);
  }
  if (window.trustedTypes) {
    try {
      trustedTypes.createPolicy('default', {
        createHTML: function (s, type, sink) { return sink === 'HTMLIFrameElement srcdoc' ? '' : noFrames(s); },
        createScript: function (s) { return s; }, createScriptURL: function (s) { return s; }
      });
      // Nobody else gets a policy, whose HTML would pass unread. A library that makes one (lit, DOMPurify) gets its
      // own functions back: they return text, which the policy above then reads.
      var F = TrustedTypePolicyFactory.prototype;
      Object.defineProperty(F, 'defaultPolicy', { value: null });
      Object.defineProperty(F, 'createPolicy', { value: function (name, rules) {
        rules = rules || {};
        function rule(n) { return function () { return call(rules[n], null, arguments); }; }
        return { name: name, createHTML: rule('createHTML'), createScript: rule('createScript'), createScriptURL: rule('createScriptURL') };
      } });
    } catch (e) {}
  }
  // frames made in any other way (createElement) are removed as they are inserted, in the page and its shadow trees
  function watch(root, query) {
    function sweep() { for (var found = call(query, root, [FRAMES]), n = 0; found[n]; n++) call(drop, found[n], []); }
    var how = bare(null); how.childList = how.subtree = true;
    call(observe, new Watcher(sweep), [root, how]);
  }
  watch(document, all);
  Element.prototype.attachShadow = function (o) {
    var how = bare(null); how.mode = o.mode;   // (never clonable: a copy would be a tree nobody watches)
    if (o.delegatesFocus) how.delegatesFocus = true;
    if (o.slotAssignment) how.slotAssignment = o.slotAssignment;
    var r = call(shadow, this, [how]); watch(r, allIn); return r;
  };
  // a tag written in two halves reaches the policy whole
  var half = '';
  function whole(doc, parts, end) {
    var s = half, i, n;
    for (i = 0; i < parts.length; i++) s += parts[i];
    s += end; half = '';
    for (i = -1, n = call(find, s, ['<']); n >= 0; n = call(find, s, ['<', n + 1])) i = n;
    var c = i < 0 ? '>' : lower(s[i + 1] || 'a');   // (a < b is text: no tag starts there)
    if ((c >= 'a' && c <= 'z' || c === '/' || c === '!') && call(find, s, ['>', i]) < 0) { half = s; return; }
    call(write, doc, [noFrames(s)]);
  }
  Document.prototype.write = function () { whole(this, arguments, ''); };
  Document.prototype.writeln = function () { whole(this, arguments, '\n'); };
"""

SHELL = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>page</title></head>
<body><script>
(function () {
%LOCK%
  var done = false;
  var REPORTER = %REPORTER%;
  window.addEventListener('message', function (e) {
    if (done || e.source !== window.parent || !e.data || e.data.type !== 'rb-page-load') return;
    var d = e.data;
    if (typeof d.html !== 'string' || typeof d.token !== 'string' || d.html.length > 2000000) return;
    if (d.kit != null && (typeof d.kit !== 'string' || d.kit.length > 8000000)) return;
    done = true;
    // the page kit (design system, components, the libraries this page uses: static/pages.js) goes in after the theme
    // and before the page's own code; it arrives inline, so this frame's policy still allows no network at all
    var head = REPORTER.replace('%TOKEN%', JSON.stringify(d.token)).replace('%INSPECT%', d.inspect === true ? 'true' : 'false') + (typeof d.theme === 'string' ? d.theme : '') + (d.kit || '');
    var html = d.html, m = /<head[^>]*>/i.exec(html);
    // the reporter and the theme go first, so they're there before any of the page's own scripts run
    html = m ? html.slice(0, m.index + m[0].length) + head + html.slice(m.index + m[0].length)
             : (/<html[^>]*>/i.test(html) ? html.replace(/<html[^>]*>/i, function (t) { return t + '<head>' + head + '</head>'; })
                                          : '<!doctype html><html><head><meta charset="utf-8">' + head + '</head><body>' + html + '</body></html>');
    document.open(); call(write, document, [html]); document.close();
  });
  window.parent.postMessage({ type: 'rb-page-shell' }, '*');
})();
</script></body></html>"""


def shell_html() -> str:
    import json
    # "</" escaped: the reporter's own </script> would otherwise end the shell's script early
    return SHELL.replace("%LOCK%", LOCK).replace("%REPORTER%", json.dumps(REPORTER).replace("</", "<\\/"))


_katex_css: list = []


@router.get("/api/pagekit/katex.css")
def pagekit_katex_css():
    """KaTeX's stylesheet with its fonts inside it (data: URLs), for pages that show maths: the sealed frame can't
    load font files (font-src data: only), so static/pages.js hands it this, inline, with the page kit."""
    import base64
    import re
    from fastapi.responses import Response
    from . import paths
    if not _katex_css:
        d = paths.static_dir() / "vendor" / "katex"
        css = (d / "katex.min.css").read_text(encoding="utf-8")

        def font(m):
            f = d / m.group(1)
            if not f.is_file() or f.suffix != ".woff2" or d not in f.resolve().parents:
                return "url(data:,)"
            return "url(data:font/woff2;base64," + base64.b64encode(f.read_bytes()).decode("ascii") + ")"
        _katex_css.append(re.sub(r"url\((fonts/[A-Za-z0-9_.-]+)\)", font, css))
    return Response(_katex_css[0], media_type="text/css", headers={"Cache-Control": "max-age=86400"})


@router.get("/pageframe")
def pageframe(net: int = 0):
    # the open policy only when the owner's setting is on: asking for it (?net=1) is never enough
    csp = NET_CSP if net and net_allowed() else PAGE_CSP
    return HTMLResponse(shell_html(), headers={"Content-Security-Policy": csp, "Cache-Control": "no-store",
                                               "X-Frame-Options": "SAMEORIGIN"})


class PageSettingsIn(BaseModel):
    internet: bool


@router.get("/api/pages/settings")
def page_settings():
    return {"internet": net_setting()}


@router.put("/api/pages/settings")
def put_page_settings(body: PageSettingsIn):
    return {"internet": set_net(body.internet)}


def install(app) -> None:
    app.include_router(router)
