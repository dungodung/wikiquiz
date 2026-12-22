/* Results page: every question with its answers. Uses the renderers of live.js. */
(function () {
  'use strict';
  const { el, t, tn } = WQ;
  const box = document.getElementById('question-results');
  const lang = box.dataset.contentLang;
  const items = JSON.parse(document.getElementById('results-data').textContent);
  box.replaceChildren(...items.map(({ question: q, results: r, key }) =>
    el('section', { class: 'card result-card' },
      el('h3', { lang, dir: 'auto' }, el('span', { class: 'qnum' }, 'Q' + q.number), ' ', q.text),
      el('p', { class: 'muted small' }, tn('{n} answer', '{n} answers', r.total)),
      WQ.live.results(q, r, { key, lang }))));
  if (!items.length) box.append(el('p', { class: 'muted' }, t('No answers.')));
})();
