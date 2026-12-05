/* research brain: the page a browser on this computer sees when it has no access cookie (app/localauth.py).
 * The button asks the server to open research brain in the owner's default browser; nothing secret comes back. */
(() => {
  'use strict';
  // A link from another site or from the browser extension arrives without the cookie (SameSite=Strict) even in a
  // signed-in browser. A navigation that starts here does carry it: go through /enter, which sends a signed-in
  // browser on to the page and shows this page again otherwise. Once, so a browser with no cookie stays here.
  try {
    const k = 'rb-locked-retry', last = Number(sessionStorage.getItem(k) || 0);
    if (location.pathname !== '/enter' && Date.now() - last > 10000) {
      sessionStorage.setItem(k, String(Date.now()));
      location.replace('/enter?next=' + encodeURIComponent(location.pathname + location.search + location.hash));
      return;
    }
  } catch (e) { /* no storage: stay here */ }
  // the page that was asked for (after the hop through /enter above, it is in ?next=)
  const here = location.pathname === '/enter' ? (new URLSearchParams(location.search).get('next') || '/') : location.pathname + location.search + location.hash;
  const go = document.getElementById('go');
  const msg = document.getElementById('msg');
  const say = (t, err) => { msg.textContent = t; msg.className = err ? 'err' : ''; };
  const ownWindow = /[?&]app=(mac|win)\b/.test(location.search + ' ' + here)
    || !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.rb)
    || !!(window.chrome && window.chrome.webview);
  if (ownWindow) {  // research brain's own window, opened by an older version
    document.getElementById('win').hidden = false;
    document.getElementById('how').hidden = true;
    document.getElementById('more').hidden = true;
    go.hidden = true;
    return;
  }
  go.addEventListener('click', async () => {
    go.disabled = true; say('Opening research brain in your browser…');
    try {
      const r = await fetch('/api/local/unlock', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ next: here }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) { say(d.detail || `That didn't work (HTTP ${r.status}).`, true); go.disabled = false; return; }
      say('research brain opened in your default browser. If that is this browser, you can close this tab.');
      setTimeout(() => { go.disabled = false; }, 6000);
    } catch (e) { go.disabled = false; say('Could not reach research brain. Is it still running?', true); }
  });
})();
