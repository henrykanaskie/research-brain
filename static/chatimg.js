/* research_brain: images in the chat, like Claude: paste one (a screenshot, an image you copied), drop it on the
 * question box, or pick files with the paperclip. They show as thumbnails above the question, each with a ×, and
 * go along with the next question you send (static/app.js sendChat → /api/chat/stream or /api/general/stream,
 * where the agent reads them: app/agents stream_images). Big images are made smaller here first (the longest side
 * at most 1568 px, which is as much as the model looks at), as JPEG unless they have transparent parts.
 * The log shows small copies; the images themselves aren't kept with the conversation, only how many there were.
 * Loads after static/chatui.js, which builds the composer.
 */
(() => {
  'use strict';
  const rb = window.__rb;
  if (!rb) return;
  const { toast } = rb;
  const $ = (sel, root = document) => root.querySelector(sel);
  const form = $('#chat-form'), ta = $('#chat-input');
  if (!form || !ta) return;
  const box = $('.composer', form) || form;
  const left = $('.cmp-left', form);

  const MAX = 5, LONG = 1568, THUMB = 240, MAX_BYTES = 5 * 1024 * 1024;
  const TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/webp'];
  let items = [];   // { id, media_type, data (base64), thumb (data URL), name } or { id, pending: true, name }
  let seq = 0;

  // ---- the tray of thumbnails, above the question
  const tray = document.createElement('div');
  tray.className = 'cmp-images';
  tray.hidden = true;
  tray.setAttribute('aria-label', 'Images to send with your question');
  box.insertBefore(tray, box.firstChild);

  // ---- the paperclip
  const pick = document.createElement('input');
  pick.type = 'file'; pick.accept = TYPES.join(',') + ',.pptx,.potx'; pick.multiple = true; pick.hidden = true;
  pick.id = 'chat-image-file';
  const clip = document.createElement('button');
  clip.type = 'button';
  clip.id = 'btn-chat-image';
  clip.className = 'btn btn-icon ch-icon cmp-clip';
  clip.title = 'Add images, or an old slide deck (.pptx) to mimic (or paste or drop them here)';
  clip.setAttribute('aria-label', 'Add images or a slide deck to mimic');
  clip.innerHTML = '<svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15.5 9.6 9.9 15.2a3.6 3.6 0 0 1-5.1-5.1l6.4-6.4a2.4 2.4 0 0 1 3.4 3.4L8.2 13.5a1.2 1.2 0 0 1-1.7-1.7l5.6-5.6"/></svg>';
  clip.addEventListener('mousedown', (e) => e.preventDefault());  // keep the question focused
  clip.addEventListener('click', () => pick.click());
  pick.addEventListener('change', () => { add([...pick.files]); pick.value = ''; });
  const host = $('.cmp-plus', form) || left;  // with Symbols, behind the bar's "+" in a narrow chat (static/chatui.js)
  if (host) host.insertBefore(clip, host.firstChild); else box.appendChild(clip);
  form.appendChild(pick);

  function paint() {
    tray.replaceChildren();
    for (const it of items) {
      const cell = document.createElement('div');
      cell.className = 'cmp-img' + (it.pending ? ' pending' : '');
      if (it.pending) {
        cell.textContent = '…';
        cell.title = `Preparing ${it.name || 'the image'}`;
      } else {
        const img = document.createElement('img');
        img.src = it.thumb; img.alt = it.name || 'Image to send';
        cell.appendChild(img);
        cell.title = it.name || 'Image to send';
      }
      const x = document.createElement('button');
      x.type = 'button'; x.className = 'cmp-img-x'; x.textContent = '×';
      x.title = 'Remove this image'; x.setAttribute('aria-label', `Remove ${it.name || 'this image'}`);
      x.addEventListener('mousedown', (e) => e.preventDefault());
      x.addEventListener('click', () => { items = items.filter((y) => y !== it); paint(); ta.focus(); });
      cell.appendChild(x);
      tray.appendChild(cell);
    }
    tray.hidden = !items.length;
    box.classList.toggle('has-images', items.length > 0);
  }

  // ---- making an image ready to send
  const loadImage = (url) => new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error('That image couldn’t be read'));
    img.src = url;
  });
  const readAsDataURL = (blob) => new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(new Error('That image couldn’t be read'));
    r.readAsDataURL(blob);
  });
  const b64 = (dataUrl) => dataUrl.slice(dataUrl.indexOf(',') + 1);
  function hasAlpha(img) {
    const c = document.createElement('canvas');
    const s = Math.min(1, 64 / Math.max(img.naturalWidth, img.naturalHeight));
    c.width = Math.max(1, Math.round(img.naturalWidth * s)); c.height = Math.max(1, Math.round(img.naturalHeight * s));
    const g = c.getContext('2d');
    g.drawImage(img, 0, 0, c.width, c.height);
    try {
      const d = g.getImageData(0, 0, c.width, c.height).data;
      for (let i = 3; i < d.length; i += 4) if (d[i] < 250) return true;
    } catch { /* tainted: can't tell */ }
    return false;
  }
  function draw(img, longest, type, quality, white) {
    const s = Math.min(1, longest / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement('canvas');
    c.width = Math.max(1, Math.round(img.naturalWidth * s)); c.height = Math.max(1, Math.round(img.naturalHeight * s));
    const g = c.getContext('2d');
    if (white) { g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height); }
    g.imageSmoothingQuality = 'high';
    g.drawImage(img, 0, 0, c.width, c.height);
    return c.toDataURL(type, quality);
  }
  async function prepare(file) {
    const original = await readAsDataURL(file);
    const img = await loadImage(original);
    const big = Math.max(img.naturalWidth, img.naturalHeight) > LONG;
    const alpha = file.type !== 'image/jpeg' && hasAlpha(img);
    let media_type = file.type, data = b64(original);
    // as it is when it's already small enough (no quality lost); a GIF stays a GIF unless it must shrink
    if (big || file.size > MAX_BYTES * 0.7) {
      media_type = alpha ? 'image/png' : 'image/jpeg';
      data = b64(draw(img, LONG, media_type, 0.9, !alpha));
      if (media_type === 'image/png' && data.length * 0.75 > MAX_BYTES) { media_type = 'image/jpeg'; data = b64(draw(img, LONG, media_type, 0.9, true)); }
    }
    if (data.length * 0.75 > MAX_BYTES) throw new Error('That image is too large, even made smaller');
    return { media_type, data, thumb: draw(img, THUMB, 'image/jpeg', 0.75, true) };
  }

  async function add(files) {
    // an old slide deck (.pptx, .potx) is given to be mimicked: its chip, not a thumbnail (static/mimic.js)
    const M = window.__rbMimic;
    const decks = M ? files.filter((f) => f && M.isDeck(f)) : [];
    if (decks.length) {
      M.give(decks[0]);
      files = files.filter((f) => !decks.includes(f));
      if (!files.length) return;
    }
    const imgs = files.filter((f) => f && TYPES.includes(f.type));
    if (files.length && !imgs.length) { toast('Only images can go with a question (PNG, JPEG, GIF or WebP).', 'error'); return; }
    if (files.length > imgs.length) toast('Only the images were added (PNG, JPEG, GIF or WebP).', 'info');
    const room = MAX - items.length;
    if (room <= 0) { toast(`At most ${MAX} images with one question.`, 'info'); return; }
    if (imgs.length > room) toast(`At most ${MAX} images with one question: the first ${room} were added.`, 'info');
    const todo = imgs.slice(0, room).map((f) => ({ id: ++seq, pending: true, name: f.name || 'Pasted image', file: f }));
    items.push(...todo);
    paint();
    await Promise.all(todo.map(async (it) => {
      try {
        Object.assign(it, await prepare(it.file), { pending: false });
      } catch (e) {
        items = items.filter((y) => y !== it);
        toast(e.message || 'That image couldn’t be read', 'error');
      }
      delete it.file;
    }));
    paint();
  }

  // ---- paste: an image on the clipboard (a screenshot, a copied image); text pastes as usual
  function fromClipboard(e) {
    const dt = e.clipboardData;
    if (!dt) return;
    const files = [...(dt.items || [])].filter((i) => i.kind === 'file' && TYPES.includes(i.type)).map((i) => i.getAsFile()).filter(Boolean);
    if (!files.length && dt.files && dt.files.length) files.push(...[...dt.files].filter((f) => TYPES.includes(f.type)));
    if (!files.length) return;
    e.preventDefault();
    const named = files.map((f, k) => (f.name && f.name !== 'image.png' ? f : new File([f], `Pasted image${files.length > 1 ? ' ' + (k + 1) : ''}.${(f.type.split('/')[1] || 'png').replace('jpeg', 'jpg')}`, { type: f.type })));
    add(named);
  }
  ta.addEventListener('paste', fromClipboard);

  // ---- drop: onto the question box (or anywhere in the chat's form)
  const hasFiles = (e) => e.dataTransfer && [...(e.dataTransfer.types || [])].includes('Files');
  let depth = 0;
  // (the map's "drop PDFs here" overlay is for the map: not shown while you're over the question box)
  const overlay = () => document.getElementById('drop-overlay');
  form.addEventListener('dragenter', (e) => { if (!hasFiles(e)) return; e.preventDefault(); e.stopPropagation(); depth++; box.classList.add('drop'); });
  form.addEventListener('dragover', (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = 'copy';
    const o = overlay(); if (o) o.hidden = true;
  });
  form.addEventListener('dragleave', (e) => { if (!hasFiles(e)) return; e.stopPropagation(); if (--depth <= 0) { depth = 0; box.classList.remove('drop'); } });
  form.addEventListener('drop', (e) => {
    depth = 0; box.classList.remove('drop');
    if (!hasFiles(e)) return;
    e.preventDefault();
    e.stopPropagation();  // not the map's "import these PDFs" drop
    add([...e.dataTransfer.files]);
    ta.focus();
  });

  window.__rbChatImages = {
    count: () => items.length,
    busy: () => items.some((it) => it.pending),
    /** The images ready to send ({media_type, data, thumb}), and the tray emptied. */
    take() {
      const out = items.filter((it) => !it.pending).map(({ media_type, data, thumb }) => ({ media_type, data, thumb }));
      items = [];
      paint();
      return out;
    },
    add,
    /** Empty the tray (New chat). */
    clear() { items = []; paint(); },
  };
})();
