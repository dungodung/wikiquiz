/* Quizmaster page of a self-paced link: everyone's progress, refreshed every 15 seconds. */
(function () {
  'use strict';
  const { el, t, tn } = WQ;
  const root = document.getElementById('self-host');
  const list = document.getElementById('self-players');
  const summary = document.getElementById('self-summary');
  const isPoll = root.dataset.kind === 'poll';
  let timer = null;

  document.getElementById('copy-link').addEventListener('click', e => {
    const input = document.getElementById('join-link');
    input.select();
    navigator.clipboard.writeText(input.value).then(() => { e.target.textContent = t('Copied'); }, () => {});
  });

  function remove(p) {
    if (!confirm(t('Remove {name} from the game?', { name: p.name }))) return;
    WQ.api('POST', root.dataset.removeUrl.replace(/\/0$/, '/' + p.id)).then(load, err => alert(err.message));
  }

  function render(d) {
    if (d.state === 'finished') { location.reload(); return; }
    summary.textContent = '· ' + tn('{n} finished', '{n} finished', d.finished) + ' / ' + d.players.length;
    if (!d.players.length) {
      list.replaceChildren(el('p', { class: 'muted' }, t('Nobody has joined yet.')));
      return;
    }
    const rows = d.players.map(p => el('tr', {},
      isPoll ? null : el('td', { class: 'num' }, p.rank),
      isPoll ? null : el('td', {}, p.name),
      el('td', {}, p.done ? t('Finished') : t('Question {n} of {total}', { n: p.position + 1, total: d.question_total })),
      isPoll ? null : el('td', { class: 'num' }, p.score),
      isPoll ? null : el('td', {}, el('button', { type: 'button', class: 'icon-btn', title: t('Remove {name}', { name: p.name }),
        'aria-label': t('Remove {name}', { name: p.name }), onclick: () => remove(p) }, '×'))));
    list.replaceChildren(el('table', { class: 'self-table' },
      el('thead', {}, el('tr', {},
        isPoll ? null : el('th', {}, '#'),
        isPoll ? null : el('th', {}, t('Name')),
        el('th', {}, t('Progress')),
        isPoll ? null : el('th', { class: 'num' }, t('Score')),
        isPoll ? null : el('th', {}))),
      el('tbody', {}, rows)));
  }

  function load() {
    clearTimeout(timer);
    WQ.api('GET', root.dataset.progressUrl).then(render, () => {}).finally(() => { timer = setTimeout(load, 15000); });
  }
  load();
})();
