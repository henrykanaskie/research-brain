/* Chat dictation: the mic button beside the chat composer.
 * Uses local Whisper (static/voice.js) when set up, else macOS/Windows native dictation in the app window,
 * else the browser's SpeechRecognition API. Extracted from static/app.js.
 */
(() => {
  'use strict';
  const $ = (sel, root = document) => root.querySelector(sel);
  const toast = (...a) => window.__rb && window.__rb.toast && window.__rb.toast(...a);

  const mic = $('#btn-chat-mic'), ta = $('#chat-input');
  if (!mic || !ta) return;

  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const live = () => window.__rbLive || null;
  const isMac = () => { const l = live(); if (l) return l.app === 'mac'; try { return sessionStorage.getItem('rb.appWindow') === 'mac' || new URLSearchParams(location.search).get('app') === 'mac'; } catch { return false; } };
  const isWin = () => { const l = live(); if (l) return l.app === 'win'; try { return sessionStorage.getItem('rb.appWindow') === 'win' || new URLSearchParams(location.search).get('app') === 'win'; } catch { return false; } };
  const native = () => isMac() || isWin();

  let on = false, rec = null, base = '', stopT = 0, whisper = false;
  const wv = () => (window.__rbVoice && window.__rbVoice.dictate) || null;
  const idleTitle = () => (wv() && wv().level ? `Dictate your question (Whisper ${wv().setup.model || (wv().level === 'accurate' ? 'small.en' : 'base.en')}, on this computer)` : 'Dictate your question');
  const setOn = (v) => { on = v; mic.classList.toggle('on', v); mic.setAttribute('aria-pressed', String(v)); mic.title = v ? 'Stop dictating (Esc)' : idleTitle(); };
  const fit = () => ta.dispatchEvent(new Event('input'));

  let lastEnd = -1;
  function insert(text) {
    const v = ta.value;
    let at = document.activeElement === ta || lastEnd < 0 ? ta.selectionEnd : lastEnd;
    if (at == null || at > v.length) at = v.length;
    let head = v.slice(0, at);
    const tail = v.slice(at);
    if (lastEnd === at && /^[a-z]/.test(text) && /[.]$/.test(head)) head = head.slice(0, -1);
    const sep = head && !/\s$/.test(head) ? ' ' : '';
    const after = tail && !/^\s/.test(tail) ? ' ' : '';
    ta.value = head + sep + text + after + tail;
    lastEnd = (head + sep + text).length;
    ta.setSelectionRange(lastEnd, lastEnd);
    fit();
  }

  async function startWhisper() {
    whisper = true; lastEnd = -1;
    setOn(true);
    mic.classList.add('rec');
    const err = await wv().start({
      before: () => ta.value.slice(0, lastEnd >= 0 ? lastEnd : ta.selectionEnd ?? ta.value.length),
      onText: insert,
      onLevel: (l) => mic.style.setProperty('--lvl', l.toFixed(3)),
      onState: (st) => { mic.dataset.state = st; },
      onError: (e) => toast(`Dictation: ${e.message}`, 'error'),
    });
    if (!err) return true;
    whisper = false; mic.classList.remove('rec'); setOn(false);
    if (err === 'denied') toast('Dictation needs the microphone: allow it for research brain (System Settings › Privacy & Security › Microphone, or your browser’s site settings).', 'error', { ms: 9000 });
    else if (err === 'busy') toast('Voice mode is on: end it to dictate.', 'info');
    return err === 'denied' || err === 'busy';
  }

  async function stopWhisper() {
    setOn(false);
    mic.classList.remove('rec'); mic.classList.add('writing'); mic.style.removeProperty('--lvl');
    await wv().stop();
    mic.classList.remove('writing'); delete mic.dataset.state;
    whisper = false;
    ta.focus();
  }

  function offerAccurate() {
    const d = wv();
    if (!d || d.setup.state === 'installing') return;
    try { if (sessionStorage.getItem('rb.dictateOffer') === '1') return; sessionStorage.setItem('rb.dictateOffer', '1'); } catch { /* ok */ }
    // set up already: said once, since nothing else on the screen shows it (the owner, 2026-12-18, with the larger
    // model installed and in use: "i still don't see where i can get the better dictation")
    if (d.level === 'accurate') { toast(`Accurate dictation is on: Whisper ${d.setup.model || 'small.en'}, run on this computer.`, 'info', { ms: 6000 }); return; }
    toast(d.level ? 'Dictation makes fewer mistakes with the larger Whisper model, run on this computer.'
      : 'For accurate dictation (Whisper, run on this computer: nothing you say leaves it), set it up once.', 'info',
    { ms: 12000, action: { label: `Set up accurate dictation (${d.setup.size_mb || 600} MB)`, fn: () => d.install(() => { mic.title = idleTitle(); }) } });
  }

  async function start() {
    ta.focus();
    // the accurate model is offered until it is set up: with voice mode's base.en already there too (it was offered
    // only with no Whisper at all, so a computer that had the natural voice never got the larger model)
    offerAccurate();
    if (wv() && wv().level && await startWhisper()) return;
    if (native()) {
      if (!live() || !live().native({ dictate: true })) return;
      setOn(true);
      if (isMac()) toast('Speak now. Click the mic again, or press Esc, when you’re done. (If nothing happens, turn on Dictation in System Settings › Keyboard.)', 'info', { ms: 5000 });
      else toast('Speak now. Click the mic again when you’re done. (Windows voice typing; if nothing happens, press Win+H yourself.)', 'info', { ms: 5000 });
      clearTimeout(stopT);
      return;
    }
    if (!SR) { if (!wv()) toast('Dictation isn’t available in this browser.', 'info'); return; }
    rec = new SR();
    rec.continuous = true; rec.interimResults = true; rec.lang = navigator.language || 'en-US';
    base = ta.value && !/\s$/.test(ta.value) ? ta.value + ' ' : ta.value;
    rec.onresult = (e) => {
      let fin = '', tmp = '';
      for (let i = 0; i < e.results.length; i++) (e.results[i].isFinal ? (fin += e.results[i][0].transcript) : (tmp += e.results[i][0].transcript));
      ta.value = base + fin + tmp; fit();
    };
    rec.onerror = (e) => { if (e.error === 'not-allowed' || e.error === 'service-not-allowed') toast('Dictation needs the microphone: allow it for this page in your browser.', 'error'); };
    rec.onend = () => { setOn(false); rec = null; ta.focus(); };
    try { rec.start(); setOn(true); } catch { setOn(false); }
  }

  function stop() {
    if (whisper) { stopWhisper(); return; }
    if (native()) { if (live() && isMac()) live().native({ dictate: false }); setOn(false); ta.focus(); return; }
    if (rec) rec.stop();
    setOn(false);
  }

  if (native() || SR || (navigator.mediaDevices && navigator.mediaDevices.getUserMedia)) {
    mic.hidden = false;
    if (!native() && SR) mic.title = 'Dictate your question (your browser’s speech recognition; in Chrome, Google’s service hears it)';
    mic.addEventListener('mouseenter', () => { if (!on && wv() && wv().level) mic.title = idleTitle(); });
    mic.addEventListener('mousedown', (e) => e.preventDefault());
    mic.addEventListener('click', () => (on ? stop() : start()));
    ta.addEventListener('blur', () => { if (native() && on && !whisper) stopT = setTimeout(() => setOn(false), 300); });
    ta.addEventListener('keydown', (e) => { if (e.key === 'Escape' && on) { e.preventDefault(); e.stopPropagation(); stop(); } });
    let finishing = false;
    document.addEventListener('submit', (e) => {
      if (e.target !== $('#chat-form')) return;
      if (finishing) { e.preventDefault(); e.stopImmediatePropagation(); return; }
      if (!on || !whisper) return;
      e.preventDefault(); e.stopImmediatePropagation();
      finishing = true;
      const giveUp = new Promise((r) => setTimeout(r, 15000));
      Promise.race([stopWhisper(), giveUp]).finally(() => {
        finishing = false;
        if (ta.value.trim()) $('#chat-form').requestSubmit();
      });
    }, true);
    $('#chat-form') && $('#chat-form').addEventListener('submit', () => { if (on) stop(); });
  }
})();
