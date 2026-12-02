/* Shared helpers for the live host and player screens. */
(function () {
  'use strict';
  const { el, t } = window.WQ;
  let clockOffset = 0; // serverNow - Date.now()

  function serverNow() { return Date.now() + clockOffset; }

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

  WQ.live = { connect, serverNow, countdown, timerBar, leaderboard, answerTile };
})();
