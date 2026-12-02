// The browser tab icon follows the app's theme. static/favicon.svg is dark ink on a light browser theme and
// white on a dark one (its own prefers-color-scheme rule). When the app's theme is set to Light or Dark
// (<html data-theme>), that choice wins: the icon becomes a data: URL of the same SVG with the media query
// forced on or off. System (no data-theme) uses the file itself. Loaded by index.html and viewer.html.
(function () {
  'use strict';
  const root = document.documentElement;
  const link = document.querySelector('link[rel="icon"][type="image/svg+xml"]');
  if (!link) return;
  const fileHref = link.getAttribute('href');
  const DARK_RULE = '@media (prefers-color-scheme: dark)';
  let svgText = null;
  let loading = null;

  function load() {
    if (svgText !== null) return Promise.resolve(svgText);
    if (!loading) {
      loading = fetch(fileHref, { cache: 'force-cache' })
        .then((r) => (r.ok ? r.text() : Promise.reject(new Error('favicon ' + r.status))))
        .then((t) => { svgText = t; return t; })
        .catch(() => { loading = null; return null; });
    }
    return loading;
  }

  function variant(theme) {  // 'light' | 'dark' | null (follow the browser)
    if (theme !== 'light' && theme !== 'dark') return Promise.resolve(fileHref);
    return load().then((t) => {
      if (!t || !t.includes(DARK_RULE)) return fileHref;
      const forced = t.replace(DARK_RULE, theme === 'dark' ? '@media all' : '@media not all');
      return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(forced);
    });
  }

  let seq = 0;
  function apply() {
    const theme = root.dataset.theme || null;
    const mine = ++seq;
    variant(theme).then((href) => {
      if (mine !== seq) return;  // the theme changed again while the SVG was loading
      link.dataset.variant = theme || 'system';
      if (link.getAttribute('href') !== href) link.setAttribute('href', href);
    });
  }

  apply();
  new MutationObserver(apply).observe(root, { attributes: true, attributeFilter: ['data-theme'] });
})();
