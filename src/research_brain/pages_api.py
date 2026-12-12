"""The sealed frame interactive pages run in (static/pages.js). Installed by app/server.py.

    GET /pageframe      a tiny shell page that receives one HTML document from the app by postMessage and runs it

A ```page block in an answer is a whole HTML document the AI wrote (an explainer, a simulation, a calculator).
It runs here, never in the app's own page, sealed off by three independent locks:

  1. The iframe has sandbox="allow-scripts" and nothing else (static/pages.js): the page's origin is opaque, so it
     can't read the app's page, cookies or storage, can't open windows, submit forms or navigate the app.
  2. This response's own Content-Security-Policy (below, not the app's): no network at all (connect-src, img-src
     and font-src allow only data: and blob:), no plugins, no forms, no frames inside it, and a `sandbox`
     directive, so even opening /pageframe directly gives an opaque, scripts-only document.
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

router = APIRouter()

PAGE_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
            "media-src data: blob:; font-src data:; connect-src 'none'; frame-src 'none'; worker-src 'none'; "
            "object-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'; sandbox allow-scripts")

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
  window.addEventListener('message', function (e) {
    if (e.source !== window.parent || !e.data || e.data.token !== T) return;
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

SHELL = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>page</title></head>
<body><script>
(function () {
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
    var head = REPORTER.replace('%TOKEN%', JSON.stringify(d.token)) + (typeof d.theme === 'string' ? d.theme : '') + (d.kit || '');
    var html = d.html, m = /<head[^>]*>/i.exec(html);
    // the reporter and the theme go first, so they're there before any of the page's own scripts run
    html = m ? html.slice(0, m.index + m[0].length) + head + html.slice(m.index + m[0].length)
             : (/<html[^>]*>/i.test(html) ? html.replace(/<html[^>]*>/i, function (t) { return t + '<head>' + head + '</head>'; })
                                          : '<!doctype html><html><head><meta charset="utf-8">' + head + '</head><body>' + html + '</body></html>');
    document.open(); document.write(html); document.close();
  });
  window.parent.postMessage({ type: 'rb-page-shell' }, '*');
})();
</script></body></html>"""


def shell_html() -> str:
    import json
    # "</" escaped: the reporter's own </script> would otherwise end the shell's script early
    return SHELL.replace("%REPORTER%", json.dumps(REPORTER).replace("</", "<\\/"))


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
def pageframe():
    return HTMLResponse(shell_html(), headers={"Content-Security-Policy": PAGE_CSP, "Cache-Control": "no-store",
                                               "X-Frame-Options": "SAMEORIGIN"})


def install(app) -> None:
    app.include_router(router)
