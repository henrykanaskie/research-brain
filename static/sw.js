/* research brain service worker: makes the app installable and opens its shell quickly.
 *
 * It caches the app shell only: the page, scripts, styles, fonts and icons under /static/. It never caches
 * /api/, /pdf/, /attachments/ or anything else, so stopping the app leaves no readable copy of your library
 * in the browser. When research brain isn't running, the page still opens and says so.
 */
'use strict';
const VERSION = 'rb-shell-v1';
const SHELL = /^\/static\/(?!.*\.(pdf|map)$)[\w./-]+$/;   // static files only

self.addEventListener('install', (e) => { self.skipWaiting(); });
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

function cacheable(url, req) {
  if (req.method !== 'GET' || url.origin !== self.location.origin) return false;
  return SHELL.test(url.pathname);
}

self.addEventListener('fetch', (e) => {
  const req = e.request;
  const url = new URL(req.url);
  if (cacheable(url, req)) {
    // network first so updates arrive at once; the cached copy is only a fallback when offline
    e.respondWith(fetch(req).then((res) => {
      if (res.ok && res.type === 'basic') { const copy = res.clone(); caches.open(VERSION).then((c) => c.put(req, copy)); }
      return res;
    }).catch(() => caches.match(req).then((hit) => hit || Response.error())));
    return;
  }
  if (req.mode === 'navigate' && url.pathname === '/') {
    // the page itself is never stored; offline, show a plain notice instead of the browser's error page
    e.respondWith(fetch(req).catch(() => new Response(OFFLINE, { headers: { 'Content-Type': 'text/html; charset=utf-8' } })));
  }
  // everything else (/api/, /pdf/, /attachments/, ...) goes straight to the network, uncached
});

const OFFLINE = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>research brain</title><link rel="stylesheet" href="/static/vendor/fonts/fonts.css">
<body style="margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#EEEFEB;color:#15181B;font:16px/1.55 Archivo,sans-serif;padding:24px">
<main style="max-width:420px"><h1 style="font:italic 500 32px/1.1 'Newsreader',Georgia,serif;margin:0 0 12px">research brain isn't running</h1>
<p style="color:#61676C;border-left:2px solid #BD3A2C;padding-left:14px">It usually starts again by itself in a few seconds. If this stays, close this window and open research brain again.</p></main></body>`;
