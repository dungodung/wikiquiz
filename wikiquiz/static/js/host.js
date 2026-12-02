/* Quizmaster (projector) screen. */
(function () {
  'use strict';
  const { el, commonsFigure, t, tn } = WQ;
  const L = WQ.live;

  const root = document.getElementById('host');
  const stage = document.getElementById('stage');
  const info = document.getElementById('info');
  const nextBtn = document.getElementById('next-btn');
  const endBtn = document.getElementById('end-btn');
  const gameId = parseInt(root.dataset.gameId, 10);
  const joinUrl = root.dataset.joinUrl;
  const contentLang = root.dataset.contentLang;

  let current = null;
  let renderedKey = null;
  let stopTimer = () => {};
  let busy = false;
  // Short pause after every step so a double click / double key press can't skip a screen
  // (e.g. jump past the answer reveal).
  const COOLDOWN_MS = 900;
  let coolUntil = 0;
  const qrBtn = document.getElementById('qr-btn');
  const qrDialog = document.getElementById('qr-dialog');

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
      if (err) alert(t('No response from the server. Check your connection.'));
      else if (res && !res.ok) alert(res.error);
    });
  }

  nextBtn.addEventListener('click', () => {
    if (current && Date.now() >= coolUntil) act('host:next', { from: current.state });
  });
  qrBtn.addEventListener('click', () => qrDialog.showModal());
  qrDialog.addEventListener('click', e => { if (e.target === qrDialog) qrDialog.close(); }); // backdrop
  endBtn.addEventListener('click', () => {
    if (confirm(t('End the quiz now? Final results will be shown.'))) act('host:end');
  });
  document.getElementById('fullscreen-btn').addEventListener('click', () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else document.documentElement.requestFullscreen().catch(() => {});
  });
  // Presentation clickers send PageDown/ArrowRight/Space. While players are answering
  // they do nothing: ending the answer time early takes a deliberate click on the button.
  document.addEventListener('keydown', e => {
    if (!['PageDown', 'ArrowRight', ' '].includes(e.key)) return;
    if (e.target.closest('input, textarea, select') || qrDialog.open) return;
    e.preventDefault(); // also stops Space from "clicking" a focused button
    if (e.repeat || !current || current.state === 'question') return;
    if (current.next_label && !nextBtn.disabled) nextBtn.click();
  });

  function updateControls(s) {
    const online = (s.players || []).filter(p => p.online).length;
    const total = (s.players || []).length;
    info.textContent = tn('{n} player ({online} online)', '{n} players ({online} online)', total, { online }) + ' · ' + t('code {code}', { code: s.code });
    if (s.state === 'finished') {
      nextBtn.classList.add('hidden');
      endBtn.classList.add('hidden');
      qrBtn.classList.add('hidden');
      return;
    }
    nextBtn.textContent = s.next_label || '…';
    nextBtn.disabled = busy || !s.next_label || Date.now() < coolUntil;
    qrBtn.classList.toggle('hidden', s.state === 'lobby');
  }

  function sectionLabel(s) {
    return s.section ? t('Section {n} of {total}', { n: s.section.number, total: s.section_count }) + ' · ' + s.section.title : '';
  }

  function render(s) {
    const key = [s.state, s.section && s.section.number, s.question && s.question.id].join('|');
    if (key !== renderedKey && renderedKey !== null) {
      coolUntil = Date.now() + COOLDOWN_MS;
      setTimeout(() => current && updateControls(current), COOLDOWN_MS + 20);
    }
    updateControls(s);
    music.duck(s.state === 'question');
    if (key === renderedKey) { updateDynamic(s); return; }
    renderedKey = key;
    stopTimer();
    stopTimer = () => {};
    const view = VIEWS[s.state] || (() => []);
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
            type: 'button', title: t('Remove {name}', { name: p.name }), 'aria-label': t('Remove {name}', { name: p.name }),
            onclick: () => { if (confirm(t('Remove {name} from the game?', { name: p.name }))) act('host:kick', { player_id: p.id }); },
          }, '×'))));
      const count = document.getElementById('player-count');
      if (count) count.textContent = (s.players || []).length;
    }
    const answered = document.getElementById('answered');
    if (answered && typeof s.answered === 'number') {
      const online = (s.players || []).filter(p => p.online).length;
      answered.textContent = t('{answered} / {online} answered', { answered: s.answered, online });
    }
  }

  const VIEWS = {
    lobby: s => [
      el('h1', { class: 'big', lang: contentLang, dir: 'auto' }, s.quiz.title),
      el('div', { class: 'lobby' },
        el('div', { class: 'qr' }, el('img', { src: root.dataset.qrUrl, alt: t('QR code for {url}', { url: joinUrl }) })),
        el('div', { class: 'join-info' },
          el('div', { class: 'eyebrow' }, t('Join at')),
          el('div', { class: 'url' }, joinUrl),
          el('div', { class: 'eyebrow', style: 'margin-top:12px' }, t('or enter the code')),
          el('div', { class: 'code' }, s.code),
          el('div', { class: 'eyebrow', style: 'margin-top:16px' }, t('Players:') + ' ', el('span', { id: 'player-count' }, '0')),
          el('div', { class: 'player-chips', id: 'player-chips' }))),
    ],

    section_intro: s => [
      el('div', { class: 'eyebrow', style: 'text-align:center' }, t('Section {n} of {total}', { n: s.section.number, total: s.section_count })),
      el('h1', { class: 'big', lang: contentLang, dir: 'auto' }, s.section.title),
      commonsFigure(s.section.image, s.section.title),
      s.section.description ? el('p', { class: 'lead', style: 'text-align:center', lang: contentLang, dir: 'auto' }, s.section.description) : null,
      el('p', { class: 'muted', style: 'text-align:center' }, tn('{n} question', '{n} questions', s.section.question_count)),
    ],

    question: s => questionView(s, false),
    reveal: s => questionView(s, true),

    leaderboard: s => [
      el('div', { class: 'eyebrow', style: 'text-align:center' }, t('After section {n}: {title}', { n: s.section.number, title: s.section.title })),
      el('h1', { class: 'big' }, t('Top scorers')),
      L.leaderboard(s.leaderboard),
    ],

    finished: s => {
      const top = s.leaderboard || [];
      const medal = ['🥇', '🥈', '🥉'];
      const step = (r, i) => r ? el('div', { class: `step p${i + 1}` },
        el('div', { class: 'medal' }, medal[i]), el('div', { class: 'name' }, r.name), el('div', { class: 'score' }, r.score)) : null;
      return [
        el('h1', { class: 'big' }, t('Final results')),
        el('div', { class: 'eyebrow', style: 'text-align:center' }, s.quiz.title),
        el('div', { class: 'podium' }, step(top[1], 1), step(top[0], 0), step(top[2], 2)),
        top.length > 3 ? L.leaderboard(top.slice(3)) : null,
        el('p', { style: 'text-align:center' }, el('a', { class: 'btn', href: root.dataset.doneUrl }, t('Done'))),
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
    const figure = commonsFigure(q.image, '');
    return [
      el('div', { class: 'q-top' },
        el('div', { class: 'eyebrow' }, t('Question {n} of {total}', { n: q.number, total: s.question_total }) + ' · ' + sectionLabel(s)),
        reveal ? el('div', { class: 'eyebrow' }, t('Answers')) : timerText),
      reveal ? null : bar,
      el('p', { class: 'question-text', lang: contentLang, dir: 'auto' }, q.text),
      el('div', { class: 'q-body' + (figure ? ' has-image' : '') },
        figure,
        el('div', { class: 'answer-grid', lang: contentLang }, q.options.map((o, i) => L.answerTile(o, i, reveal ? {
          count: counts[o.id] || 0, total,
          correct: o.id === s.reveal.correct_option_id,
          dim: o.id !== s.reveal.correct_option_id,
        } : {})))),
      el('p', { class: 'muted', style: 'text-align:center', id: 'answered' }),
    ];
  }
})();
