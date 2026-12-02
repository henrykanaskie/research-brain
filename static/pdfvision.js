/* research brain: the AI seeing a library paper's pages and figures (app/pdfvision.py does the server side).
 *
 *   own(question)  "How well does your chart reproduce Fig. 2?": the figure drawn in one of the last answers, as a
 *                  PNG (static/figexport.js, exactly as shown, on paper), to go with the question as image 1. The
 *                  server attaches the paper's figure after it. [] when the question isn't a comparison.
 *   footer(m)      under an answer: which pages and figures were shown to the AI (each picture costs usage), and
 *                  for an AI that can't see images, that it worked from their text.
 */
(function () {
  const FIG = /\b(?:fig(?:ure)?s?\.?|table)\s*\d/i;
  const CMP = /\b(?:reproduc|replicat|recreat|compar|match|looks? like|same as|differ|faithful|accurate|how close|how well)/i;
  const DRAWN = '.md-visual-chart svg, .md-visual-diagram svg, .md-visual-mermaid svg';

  function b64(blob) {
    return new Promise((ok, no) => {
      const r = new FileReader();
      r.onload = () => ok(String(r.result).split(',')[1] || '');
      r.onerror = () => no(r.error);
      r.readAsDataURL(blob);
    });
  }

  async function own(question) {
    const q = String(question || '');
    if (!FIG.test(q) || !CMP.test(q) || !window.RBFigExport) return [];
    const msgs = [...document.querySelectorAll('#chat-log > .msg.assistant')];
    for (let i = msgs.length - 1; i >= 0 && i >= msgs.length - 3; i--) {
      const svg = msgs[i].querySelector(DRAWN);
      if (!svg) continue;
      try {
        const text = window.RBFigExport.standalone(svg, {});
        let blob = await window.RBFigExport.png(text, 2);
        if (blob && blob.size > 4.5e6) blob = await window.RBFigExport.png(text, 1);
        if (!blob) return [];
        const data = await b64(blob);
        return data ? [{ media_type: 'image/png', data, thumb: 'data:image/png;base64,' + data }] : [];
      } catch (e) {
        console.warn('the figure could not be pictured for the comparison:', e);
        return [];
      }
    }
    return [];
  }

  /** What the footer lists: {label, items: [{text, title, href}]}, or null when nothing was shown. */
  function items(m) {
    const vs = (m && m.views) || [];
    if (!vs.length) return null;
    const label = vs.every((v) => v.text) ? 'Read from the paper (this AI can’t be shown pictures)' : 'Shown to the AI';
    const out = [], seen = new Set();
    for (const v of vs) {
      const what = v.crop ? v.label : (/^page /.test(v.label) ? `p. ${v.page}` : `p. ${v.page} (${v.label})`);
      const key = v.paper + '|' + what;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ text: `${what} · ${v.title || v.paper}`, title: `Open “${v.title || v.paper}” at p. ${v.page}`,
        href: `/viewer/${encodeURIComponent(v.paper)}#page=${encodeURIComponent(v.page)}` });
    }
    return { label, items: out };
  }

  function footer(m) {
    const f = items(m);
    if (!f) return null;
    const box = document.createElement('div');
    box.className = 'vision-views';
    const lbl = document.createElement('span');
    lbl.className = 'lbl';
    lbl.textContent = f.label;
    box.append(lbl);
    for (const it of f.items) {
      const a = document.createElement('a');  // like a citation: the paper opens at that page in the viewer
      a.className = 'vision-view';
      a.href = it.href;
      a.target = '_blank';
      a.rel = 'noopener';
      a.textContent = it.text;
      a.title = it.title;
      box.append(a);
    }
    return box;
  }

  /** The same footer as HTML, for pages that build their log from strings (the PDF viewer's Ask). */
  function footerHTML(m) {
    const f = items(m);
    if (!f) return '';
    const e = (x) => String(x).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    return `<div class="vision-views"><span class="lbl">${e(f.label)}</span>` + f.items.map((it) =>
      `<a class="vision-view" href="${e(it.href)}" target="_blank" rel="noopener" title="${e(it.title)}">${e(it.text)}</a>`).join('') + '</div>';
  }

  window.__rbVision = { own, footer, footerHTML };
})();
