/* Shared helpers for the live host and player screens. */
(function () {
  'use strict';
  const { el, t, tn } = window.WQ;
  let clockOffset = 0; // serverNow - Date.now()

  function serverNow() { return Date.now() + clockOffset; }
  function syncClock(serverMs) { if (typeof serverMs === 'number') clockOffset = serverMs - Date.now(); }

  function connect(auth, onState) {
    const banner = document.getElementById('conn');
    const socket = io({ auth, reconnectionDelayMax: 4000 });
    socket.on('connect', () => banner && banner.classList.add('hidden'));
    socket.on('disconnect', () => banner && banner.classList.remove('hidden'));
    socket.on('connect_error', () => {
      if (banner) banner.classList.remove('hidden');
      // Rejected by the server (not a network error): our seat is gone; reload to rejoin.
      if (!socket.active) setTimeout(() => location.reload(), 2000);
    });
    socket.on('state', s => {
      if (typeof s.server_now === 'number') clockOffset = s.server_now - Date.now();
      onState(s);
    });
    return socket;
  }

  /* Countdown: fills `textEl` with seconds left and shrinks `barEl`'s inner div. Returns a stop function. */
  function countdown(startedMs, deadlineMs, textEl, barEl) {
    if (deadlineMs === null || deadlineMs === undefined) {
      // No time limit: the quizmaster closes the question.
      if (textEl) textEl.textContent = '';
      if (barEl) barEl.classList.add('hidden');
      return () => {};
    }
    const total = Math.max(1, deadlineMs - startedMs);
    let stopped = false;
    function tick() {
      if (stopped) return;
      const left = Math.max(0, deadlineMs - serverNow());
      if (textEl) textEl.textContent = Math.ceil(left / 1000);
      if (barEl) {
        barEl.firstChild.style.width = (100 * left / total) + '%';
        barEl.classList.toggle('low', left < 5000);
      }
      if (left > 0) setTimeout(tick, 200);
    }
    tick();
    return () => { stopped = true; };
  }

  function timerBar() { return el('div', { class: 'timer-bar' }, el('div', { style: 'width:100%' })); }

  function leaderboard(rows, highlightName) {
    if (!rows || !rows.length) return el('p', { class: 'muted center' }, t('No scores yet.'));
    return el('ol', { class: 'leaderboard' }, rows.map(r =>
      el('li', { class: `top-${r.rank}` + (r.name === highlightName ? ' me' : '') },
        el('span', { class: 'rank' }, r.rank),
        el('span', { class: 'name' }, r.name),
        el('span', { class: 'score' }, r.score))));
  }

  /* One answer tile (div or button). opts: {button, onClick, count, total, correct, chosen, dim} */
  /* Team standings: rank, colour dot, name, players, score. */
  function teamBoard(rows, highlightId, scoring) {
    if (!rows || !rows.length) return null;
    return el('ol', { class: 'leaderboard team-board' }, rows.map(r =>
      el('li', { class: `top-${r.rank} team-c${r.color}` + (r.id === highlightId ? ' me' : '') },
        el('span', { class: 'rank' }, r.rank),
        el('span', { class: 'team-dot' }),
        el('span', { class: 'name' }, r.name),
        el('span', { class: 'members muted' }, tn('{n} player', '{n} players', r.members)),
        el('span', { class: 'score', title: scoring === 'sum' ? t('Total of all players') : t('Average per player') }, r.score))));
  }

  function teamTag(team) {
    return team ? el('span', { class: `team-tag team-c${team.color}` }, team.name) : null;
  }

  function answerTile(option, idx, opts) {
    opts = opts || {};
    const cls = ['answer', 'opt-' + (idx % 8)];
    if (opts.correct) cls.push('is-correct');
    if (opts.chosen) cls.push('chosen');
    if (opts.dim) cls.push('dim');
    const children = [
      el('span', { class: 'letter' }, WQ.LETTERS[idx]),
      el('span', { class: 'text' }, option.text),
    ];
    if (typeof opts.count === 'number') {
      children.push(el('span', { class: 'count' }, opts.count));
      const pct = opts.total ? Math.round(100 * opts.count / opts.total) : 0;
      children.push(el('span', { class: 'bar', style: `width:${pct}%` }));
    }
    if (opts.button) {
      return el('button', { class: cls.join(' '), type: 'button', disabled: opts.disabled, onclick: opts.onClick }, children);
    }
    return el('div', { class: cls.join(' ') }, children);
  }

  // ---- results of a question (projector, phones and the results page) ------------------

  const fmt = n => (n === null || n === undefined) ? '–' : new Intl.NumberFormat(WQ.lang, { maximumFractionDigits: 2 }).format(n);
  const withUnit = (n, unit) => unit ? `${fmt(n)} ${unit}` : fmt(n);

  function hash(text) {
    let h = 0;
    for (const ch of text) h = (h * 31 + ch.codePointAt(0)) | 0;
    return Math.abs(h);
  }

  /* A removable entry on the projector (opts.onHide given) or a plain one. */
  function hideable(node, onHide) {
    if (!onHide) return node;
    node.classList.add('hideable');
    node.append(el('button', {
      type: 'button', class: 'hide-btn', title: t('Hide from the screen'), 'aria-label': t('Hide from the screen'),
      onclick: e => { e.stopPropagation(); onHide(); },
    }, '×'));
    return node;
  }

  function wordCloud(words, onHide) {
    if (!words.length) return el('p', { class: 'muted center' }, t('No answers yet.'));
    const max = Math.max(...words.map(w => w[1]));
    // Biggest words in the middle, smaller ones towards both ends; stable between updates.
    const ordered = [];
    words.forEach((w, i) => (i % 2 ? ordered.push(w) : ordered.unshift(w)));
    return el('div', { class: 'word-cloud' }, ordered.map(([word, count]) => hideable(
      el('span', {
        class: 'word opt-' + (hash(word) % 8),
        style: `--s:${max > 1 ? (count - 1) / (max - 1) : 1}`,
        title: tn('{n} person', '{n} people', count),
      }, word),
      onHide && (() => onHide('w:' + word)))));
  }

  function textWall(texts, onHide) {
    if (!texts.length) return el('p', { class: 'muted center' }, t('No answers yet.'));
    return el('div', { class: 'text-wall' }, texts.map(x =>
      hideable(el('div', { class: 'text-card', dir: 'auto' }, x.text), onHide && (() => onHide('r:' + x.id)))));
  }

  function histogram(r, opts) {
    const bins = r.bins || [];
    const max = Math.max(1, ...bins.map(b => b.count));
    const unit = opts.unit || '';
    const key = opts.key;
    const label = b => b.lo === b.hi ? fmt(b.lo) : `${fmt(b.lo)}–${fmt(b.hi)}`;
    const stats = r.total ? el('p', { class: 'stats' },
      t('Average: {value}', { value: withUnit(r.mean, unit) }), ' · ',
      t('Median: {value}', { value: withUnit(r.median, unit) }), ' · ',
      t('Range: {min} to {max}', { min: fmt(r.min), max: fmt(r.max) })) : el('p', { class: 'muted center' }, t('No answers yet.'));
    const isKey = b => key && key.number !== null && key.number !== undefined && key.number >= b.lo &&
      (key.number < b.hi || (b.lo === b.hi ? key.number === b.lo : b === bins[bins.length - 1]));
    return el('div', { class: 'histogram-box' },
      opts.labels ? el('div', { class: 'scale-labels' }, el('span', {}, opts.labels[0] || ''), el('span', {}, opts.labels[1] || '')) : null,
      el('div', { class: 'histogram' }, bins.map(b =>
        el('div', { class: 'hbar' + (isKey(b) ? ' is-key' : ''), title: tn('{n} person', '{n} people', b.count) },
          el('span', { class: 'hcount' }, b.count || ''),
          el('span', { class: 'hfill', style: `height:${100 * b.count / max}%` }),
          el('span', { class: 'hlabel' }, label(b))))),
      stats);
  }

  function orderList(q, r, key) {
    const byId = Object.fromEntries(q.options.map(o => [o.id, o]));
    if (key && key.order) {
      return el('div', { class: 'stack' },
        el('ol', { class: 'order-list' }, key.order.map(id => el('li', { class: 'is-correct' }, byId[id] ? byId[id].text : ''))),
        el('p', { class: 'muted center' }, tn('{n} player got the whole order right', '{n} players got the whole order right', r.all_right || 0)));
    }
    return el('ol', { class: 'order-list' }, (r.ranking || []).map(x =>
      el('li', {}, el('span', { class: 'text' }, byId[x.id] ? byId[x.id].text : ''),
        x.avg !== null ? el('span', { class: 'muted' }, t('average place {n}', { n: fmt(x.avg) })) : null)));
  }

  /* Results for question q (a snapshot's question), r = questiontypes.summarize(), opts: {key, mine, onHide}. */
  function results(q, r, opts) {
    opts = opts || {};
    const key = opts.key || {};
    const s = q.settings || {};
    switch (r.input) {
      case 'choice': {
        const right = key.options || [];
        return el('div', { class: 'answer-grid', lang: opts.lang }, q.options.map((o, i) => answerTile(o, i, {
          count: r.counts[o.id] || 0, total: r.total,
          correct: right.includes(o.id),
          dim: right.length > 0 && !right.includes(o.id),
          chosen: opts.mine && (opts.mine.options || []).includes(o.id),
        })));
      }
      case 'text':
        return el('div', { class: 'stack' },
          key.texts ? el('p', { class: 'key-line' }, t('Accepted answers: {answers}', { answers: key.texts.join(' · ') })) : null,
          r.answers.length ? el('ul', { class: 'answer-counts' }, r.answers.map(a =>
            el('li', { class: a.correct ? 'is-correct' : (a.correct === false ? 'is-wrong' : '') },
              el('span', { class: 'text', dir: 'auto' }, a.text), el('span', { class: 'count' }, a.count))))
            : el('p', { class: 'muted center' }, t('No answers yet.')));
      case 'words':
        return wordCloud(r.words, opts.onHide);
      case 'longtext':
        return textWall(r.texts, opts.onHide);
      case 'slider':
        return histogram(r, { labels: [s.min_label, s.max_label] });
      case 'number':
        return el('div', { class: 'stack' },
          key.number !== undefined ? el('p', { class: 'key-line' }, key.tolerance
            ? t('Correct answer: {value} (±{tolerance})', { value: withUnit(key.number, key.unit), tolerance: fmt(key.tolerance) })
            : t('Correct answer: {value}', { value: withUnit(key.number, key.unit) })) : null,
          histogram(r, { unit: s.unit || key.unit, key }));
      case 'order':
        return orderList(q, r, key.order ? key : null);
      case 'map':
        return el('div', { class: 'stack' },
          WQ.map.create({ points: r.points, target: key.lat !== undefined ? key : null, pin: opts.mine && opts.mine.lat !== undefined ? opts.mine : null }).node,
          el('p', { class: 'muted center' }, tn('{n} pin', '{n} pins', r.points.length)));
    }
    return el('div');
  }

  /* One line describing a player's own answer. */
  function describeAnswer(q, v) {
    if (!v) return '';
    const byId = Object.fromEntries(q.options.map(o => [o.id, o.text]));
    if (v.options) return v.options.map(id => byId[id]).join(', ');
    if (v.words) return v.words.join(', ');
    if (v.texts) return v.texts.map(x => x.text).join(' · ');
    if (v.text !== undefined) return v.text;
    if (v.number !== undefined) return withUnit(v.number, (q.settings || {}).unit);
    if (v.order) return v.order.map(id => byId[id]).join(' → ');
    if (v.lat !== undefined) return `${fmt(v.lat)}°, ${fmt(v.lon)}°`;
    return '';
  }

  WQ.live = { connect, serverNow, syncClock, countdown, timerBar, leaderboard, teamBoard, teamTag, answerTile, results, describeAnswer, fmt };
})();
