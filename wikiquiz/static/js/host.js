/* Quizmaster (projector) screen. */
(function () {
  'use strict';
  const { el, commonsFigure } = WQ;
  const L = WQ.live;

  const root = document.getElementById('host');
  const stage = document.getElementById('stage');
  const info = document.getElementById('info');
  const nextBtn = document.getElementById('next-btn');
  const endBtn = document.getElementById('end-btn');
  const gameId = parseInt(root.dataset.gameId, 10);
  const joinUrl = root.dataset.joinUrl;

  let current = null;
  let renderedKey = null;
  let stopTimer = () => {};
  let busy = false;

  const music = WQ.music.init(document.getElementById('music-btn'),
    document.getElementById('music-volume'), document.getElementById('music-credit'));

  const socket = L.connect({ role: 'host', game_id: gameId }, s => { current = s; render(s); });

  function act(event, data) {
    if (busy) return;
    busy = true;
    nextBtn.disabled = true;
    socket.timeout(8000).emit(event, data || {}, (err, res) => {
      busy = false;
      if (current) updateControls(current);
      if (err) alert('No response from the server. Check your connection.');
      else if (res && !res.ok) alert(res.error);
    });
  }

  nextBtn.addEventListener('click', () => current && act('host:next', { from: current.state }));
  endBtn.addEventListener('click', () => {
    if (confirm('End the quiz now? Final results will be shown.')) act('host:end');
  });
  document.getElementById('fullscreen-btn').addEventListener('click', () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else document.documentElement.requestFullscreen().catch(() => {});
  });
  // Presentation clickers send PageDown/ArrowRight/Space.
  document.addEventListener('keydown', e => {
    if (e.target.closest('input, textarea, button')) return;
    if (['PageDown', 'ArrowRight', ' '].includes(e.key) && current && current.next_label && !nextBtn.disabled) {
      e.preventDefault();
      nextBtn.click();
    }
  });

  function updateControls(s) {
    const online = (s.players || []).filter(p => p.online).length;
    const total = (s.players || []).length;
    info.textContent = `${total} player${total === 1 ? '' : 's'} (${online} online) · code ${s.code}`;
    if (s.state === 'finished') {
      nextBtn.classList.add('hidden');
      endBtn.classList.add('hidden');
      return;
    }
    nextBtn.textContent = s.next_label || '…';
    nextBtn.disabled = busy || !s.next_label;
  }

  function sectionLabel(s) {
    return s.section ? `Section ${s.section.number} of ${s.section_count} · ${s.section.title}` : '';
  }

  function render(s) {
    updateControls(s);
    music.duck(s.state === 'question');
    const key = [s.state, s.section && s.section.number, s.question && s.question.id].join('|');
    if (key === renderedKey) { updateDynamic(s); return; }
    renderedKey = key;
    stopTimer();
    stopTimer = () => {};
    const view = VIEWS[s.state] || (() => [el('p', {}, 'Unknown state')]);
    stage.replaceChildren(...view(s).filter(Boolean));
    updateDynamic(s);
  }

  /* Parts that change without a state change (players joining, answers coming in). */
  function updateDynamic(s) {
    const chips = document.getElementById('player-chips');
    if (chips) {
      chips.replaceChildren(...(s.players || []).map(p =>
        el('span', { class: 'chip' + (p.online ? '' : ' offline') }, p.name,
          el('button', {
            type: 'button', title: `Remove ${p.name}`, 'aria-label': `Remove ${p.name}`,
            onclick: () => { if (confirm(`Remove ${p.name} from the game?`)) act('host:kick', { player_id: p.id }); },
          }, '×'))));
      const count = document.getElementById('player-count');
      if (count) count.textContent = (s.players || []).length;
    }
    const answered = document.getElementById('answered');
    if (answered && typeof s.answered === 'number') {
      const online = (s.players || []).filter(p => p.online).length;
      answered.textContent = `${s.answered} / ${online} answered`;
    }
  }

  const VIEWS = {
    lobby: s => [
      el('h1', { class: 'big' }, s.quiz.title),
      el('div', { class: 'lobby' },
        el('div', { class: 'qr' }, el('img', { src: root.dataset.qrUrl, alt: 'QR code for ' + joinUrl })),
        el('div', { class: 'join-info' },
          el('div', { class: 'eyebrow' }, 'Join at'),
          el('div', { class: 'url' }, joinUrl),
          el('div', { class: 'eyebrow', style: 'margin-top:12px' }, 'or enter the code'),
          el('div', { class: 'code' }, s.code),
          el('div', { class: 'eyebrow', style: 'margin-top:16px' }, 'Players: ', el('span', { id: 'player-count' }, '0')),
          el('div', { class: 'player-chips', id: 'player-chips' }))),
    ],

    section_intro: s => [
      el('div', { class: 'eyebrow', style: 'text-align:center' }, `Section ${s.section.number} of ${s.section_count}`),
      el('h1', { class: 'big' }, s.section.title),
      commonsFigure(s.section.image, s.section.title),
      s.section.description ? el('p', { class: 'lead', style: 'text-align:center' }, s.section.description) : null,
      el('p', { class: 'muted', style: 'text-align:center' }, `${s.section.question_count} questions`),
    ],

    question: s => questionView(s, false),
    reveal: s => questionView(s, true),

    leaderboard: s => [
      el('div', { class: 'eyebrow', style: 'text-align:center' }, `After section ${s.section.number}: ${s.section.title}`),
      el('h1', { class: 'big' }, 'Top scorers'),
      L.leaderboard(s.leaderboard),
    ],

    finished: s => {
      const top = s.leaderboard || [];
      const medal = ['🥇', '🥈', '🥉'];
      const step = (r, i) => r ? el('div', { class: `step p${i + 1}` },
        el('div', { class: 'medal' }, medal[i]), el('div', { class: 'name' }, r.name), el('div', { class: 'score' }, r.score)) : null;
      return [
        el('h1', { class: 'big' }, 'Final results'),
        el('div', { class: 'eyebrow', style: 'text-align:center' }, s.quiz.title),
        el('div', { class: 'podium' }, step(top[1], 1), step(top[0], 0), step(top[2], 2)),
        top.length > 3 ? L.leaderboard(top.slice(3)) : null,
        el('p', { style: 'text-align:center' }, el('a', { class: 'btn', href: root.dataset.doneUrl }, 'Done')),
      ];
    },
  };

  function questionView(s, reveal) {
    const q = s.question;
    const timerText = el('div', { class: 'timer' });
    const bar = L.timerBar();
    if (!reveal) stopTimer = L.countdown(q.started_ms, q.deadline_ms, timerText, bar);
    const counts = reveal ? s.reveal.counts : null;
    const total = counts ? Object.values(counts).reduce((a, b) => a + b, 0) : 0;
    return [
      el('div', { class: 'q-top' },
        el('div', { class: 'eyebrow' }, `Question ${q.number} of ${s.question_total} · ${sectionLabel(s)}`),
        reveal ? el('div', { class: 'eyebrow' }, 'Answers') : timerText),
      reveal ? null : bar,
      el('p', { class: 'question-text' }, q.text),
      commonsFigure(q.image, ''),
      el('div', { class: 'answer-grid' }, q.options.map((o, i) => L.answerTile(o, i, reveal ? {
        count: counts[o.id] || 0, total,
        correct: o.id === s.reveal.correct_option_id,
        dim: o.id !== s.reveal.correct_option_id,
      } : {}))),
      el('p', { class: 'muted', style: 'text-align:center', id: 'answered' }),
    ];
  }
})();
