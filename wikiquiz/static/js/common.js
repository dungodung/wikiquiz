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

  /* Translations: the page embeds the messages this script needs (see i18n.js_catalog). */
  const I18N = (() => {
    try { return JSON.parse(document.getElementById('wq-i18n').textContent); }
    catch (e) { return { lang: 'en', messages: {} }; }
  })();

  function fill(text, params) {
    return params ? text.replace(/\{(\w+)\}/g, (m, k) => (k in params ? params[k] : m)) : text;
  }

  /* Same rules as i18n.plural_index. */
  function pluralIndex(lang, n) {
    n = Math.abs(n);
    if (lang.startsWith('sr')) {
      if (n % 10 === 1 && n % 100 !== 11) return 0;
      if (n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14)) return 1;
      return 2;
    }
    if (lang === 'fr') return n <= 1 ? 0 : 1;
    return n === 1 ? 0 : 1;
  }

  function t(msg, params) {
    const tr = I18N.messages[msg];
    return fill(Array.isArray(tr) ? tr[0] : (tr || msg), params);
  }

  function tn(singular, plural, n, params) {
    const forms = I18N.messages[singular];
    let text = n === 1 ? singular : plural;
    if (Array.isArray(forms) && forms.length) text = forms[Math.min(pluralIndex(I18N.lang, n), forms.length - 1)];
    return fill(text, Object.assign({ n }, params));
  }

  global.WQ = { el, api, csrfToken, commonsFigure, LETTERS, t, tn, lang: I18N.lang };
})(window);
