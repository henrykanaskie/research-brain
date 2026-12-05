/* research brain: the presenter view's own window (static/present.html), opened from a set of slides
 * (static/slides.js, Presenter view).
 *
 * This window is for the speaker: the current slide, the next one, the speaker notes, a timer and the time left of
 * the talk. The window it was opened from shows the slides and follows. The deck comes from that window and the two
 * stay in step over a BroadcastChannel named in this page's address (after the #), or through the window handle
 * where there is no BroadcastChannel: nothing goes over the network, and this page asks the server for nothing but
 * its own files and fonts.
 */
(() => {
  'use strict';
  const wait = document.getElementById('pv-wait');
  const S = window.RBSlides;
  const id = (location.hash || '').slice(1);
  const tell = (t) => { if (wait) wait.textContent = t; };
  if (!S || !S.presenterUI || !/^[a-z0-9]{6,40}$/i.test(id)) {
    tell('Open the presenter view from a set of slides in research brain (Presenter view, above the slides).');
    return;
  }
  const bus = S.presentBus(id, () => window.opener);
  let ui = null, asked = 0;
  const leaveNote = () => {
    document.title = 'Presenter view (ended)';
    document.body.append(Object.assign(document.createElement('p'), { id: 'pv-wait', textContent: 'The presentation has ended. You can close this window.' }));
  };
  bus.on(async (m) => {
    if (!m || m.t !== 'deck' || ui) return;
    ui = 'starting';
    try { await S.ready(m.deck.view && m.deck.view.prims); } catch (e) { /* the stand-in fonts */ }
    if (wait) wait.remove();
    document.title = `Presenter view: ${m.deck.title || 'slides'}`;
    ui = S.presenterUI(document.body, m.deck, { bus, state: m.state, onLeave: () => { window.close(); leaveNote(); } });
    window.__rbPresenter = ui;
    // keys reach the view wherever the focus is in this window
    document.addEventListener('keydown', (e) => { if (!ui.el.contains(e.target) && ui.el.isConnected) { ui.el.focus({ preventScroll: true }); ui.el.dispatchEvent(new KeyboardEvent('keydown', e)); e.preventDefault(); } });
  });
  // ask for the deck until it comes (the other window starts listening as this one opens)
  const ask = () => {
    if (ui) return;
    if (++asked > 40) { tell('The window with the slides isn’t answering. Close this window and choose Presenter view again.'); return; }
    bus.post({ t: 'hello' });
    setTimeout(ask, 250);
  };
  ask();
  window.addEventListener('pagehide', () => { if (ui && ui.state) bus.post({ t: 'bye' }); });
})();
