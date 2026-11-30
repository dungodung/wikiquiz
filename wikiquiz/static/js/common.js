/* Small shared helpers (no framework). */
(function (global) {
  'use strict';

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'class') node.className = v;
      else if (k === 'dataset') Object.assign(node.dataset, v);
      else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2), v);
      else if (k === 'value') node.value = v;
      else if (k === 'checked' || k === 'disabled' || k === 'selected') node[k] = !!v;
      else node.setAttribute(k, v === true ? '' : v);
    }
    for (const c of children.flat(Infinity)) {
      if (c === null || c === undefined || c === false) continue;
      node.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return node;
  }

  function csrfToken() {
    const m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.content : '';
  }

  async function api(method, url, body) {
    const opts = { method, headers: { 'X-CSRF-Token': csrfToken() }, credentials: 'same-origin' };
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(url, opts);
    let data = null;
    try { data = await resp.json(); } catch (e) { /* not JSON */ }
    if (!resp.ok) {
      const err = new Error((data && data.error) || ('HTTP ' + resp.status));
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  /* <figure> for a Commons image info dict (see commons.get_image). */
  function commonsFigure(img, alt) {
    if (!img || !img.thumb) return null;
    const credit = [img.artist, img.license].filter(Boolean).join(', ');
    return el('figure', { class: 'illustration' },
      el('img', { src: img.thumb, alt: alt || '', loading: 'lazy', referrerpolicy: 'no-referrer' }),
      el('figcaption', {},
        el('a', { href: img.page, target: '_blank', rel: 'noopener' }, credit || img.file),
        ' · Wikimedia Commons'));
  }

  const LETTERS = 'ABCDEFGH';

  global.WQ = { el, api, csrfToken, commonsFigure, LETTERS };
})(window);
