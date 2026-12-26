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
  const isPoll = root.dataset.kind === 'poll';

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
    if (confirm(isPoll ? t('End the poll now?') : t('End the quiz now? Final results will be shown.'))) act('host:end');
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
    info.textContent = (isPoll
      ? tn('{n} participant ({online} online)', '{n} participants ({online} online)', total, { online })
      : tn('{n} player ({online} online)', '{n} players ({online} online)', total, { online })) + ' · ' + t('code {code}', { code: s.code });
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

  function teamColor(s, teamId) {
    const team = (s.teams || []).find(x => x.id === teamId);
    return team ? team.color : 0;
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
    const participants = document.getElementById('participant-count');
    if (participants) participants.textContent = (s.players || []).length;
    const chips = document.getElementById('player-chips');
    if (chips) {
      const chip = p =>
        el('span', { class: 'chip' + (p.online ? '' : ' offline') + (s.teams ? ' team-c' + teamColor(s, p.team_id) : '') }, p.name,
          el('button', {
            type: 'button', title: t('Remove {name}', { name: p.name }), 'aria-label': t('Remove {name}', { name: p.name }),
            onclick: () => { if (confirm(t('Remove {name} from the game?', { name: p.name }))) act('host:kick', { player_id: p.id }); },
          }, '×'));
      const players = s.players || [];
      if (s.teams) {
        // One column per team, so everyone can check they are in the right one.
        chips.classList.add('team-columns');
        chips.replaceChildren(...s.teams.map(team => {
          const members = players.filter(p => p.team_id === team.id);
          return el('div', { class: 'team-column team-c' + team.color },
            el('div', { class: 'team-head' }, el('span', { class: 'team-dot' }), team.name, el('span', { class: 'muted' }, ' · ' + members.length)),
            el('div', { class: 'player-chips' }, members.map(chip)));
        }));
      } else {
        chips.replaceChildren(...players.map(chip));
      }
      const count = document.getElementById('player-count');
      if (count) count.textContent = (s.players || []).length;
    }
    const answered = document.getElementById('answered');
    if (answered && typeof s.answered === 'number') {
      const online = (s.players || []).filter(p => p.online).length;
      answered.textContent = t('{answered} / {online} answered', { answered: s.answered, online });
    }
    const live = document.getElementById('live-results');
    if (live && s.live_results && s.question) {
      const json = JSON.stringify(s.live_results);
      if (live.dataset.json !== json) {
        live.dataset.json = json;
        live.replaceChildren(L.results(s.question, s.live_results, { onHide: hider(s.question), lang: contentLang }));
      }
    }
  }

  /* Lets the quizmaster remove a word or text (e.g. something rude) from the screen. */
  function hider(q) {
    return ['words', 'longtext'].includes(q.input) ? (key => act('host:hide', { question_id: q.id, key })) : null;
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
          isPoll
            ? el('div', { class: 'eyebrow', style: 'margin-top:16px' }, t('Participants:') + ' ', el('span', { id: 'participant-count' }, '0'))
            : [el('div', { class: 'eyebrow', style: 'margin-top:16px' }, t('Players:') + ' ', el('span', { id: 'player-count' }, '0')),
              el('div', { class: 'player-chips', id: 'player-chips' })])),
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
      s.team_board ? [el('h1', { class: 'big' }, t('Teams')), L.teamBoard(s.team_board, null, s.team_scoring),
        el('h2', { style: 'text-align:center' }, t('Top scorers'))] : el('h1', { class: 'big' }, t('Top scorers')),
      L.leaderboard(s.leaderboard),
    ].flat(),

    finished: s => isPoll ? [
      el('h1', { class: 'big' }, t('Thank you!')),
      el('div', { class: 'eyebrow', style: 'text-align:center' }, s.quiz.title),
      el('p', { class: 'lead', style: 'text-align:center' }, tn('{n} participant', '{n} participants', (s.players || []).length)),
      el('p', { style: 'text-align:center' }, el('a', { class: 'btn', href: root.dataset.doneUrl }, t('Done'))),
    ] : (() => {
      const top = s.leaderboard || [];
      const medal = ['🥇', '🥈', '🥉'];
      const step = (r, i) => r ? el('div', { class: `step p${i + 1}` },
        el('div', { class: 'medal' }, medal[i]), el('div', { class: 'name' }, r.name), el('div', { class: 'score' }, r.score)) : null;
      const teams = s.team_board || [];
      const winners = teams.filter(r => r.rank === 1);
      return [
        el('h1', { class: 'big' }, t('Final results')),
        el('div', { class: 'eyebrow', style: 'text-align:center' }, s.quiz.title),
        winners.length ? el('p', { class: 'team-winner' }, winners.length > 1
          ? t('Tie for first place: {teams}', { teams: winners.map(r => r.name).join(', ') })
          : t('Winning team: {team}', { team: winners[0].name })) : null,
        teams.length ? L.teamBoard(teams, null, s.team_scoring) : null,
        el('div', { class: 'podium' }, step(top[1], 1), step(top[0], 0), step(top[2], 2)),
        top.length > 3 ? L.leaderboard(top.slice(3)) : null,
        el('p', { style: 'text-align:center' }, el('a', { class: 'btn', href: root.dataset.doneUrl }, t('Done'))),
      ];
    })(),
  };

  /* What the screen shows while players answer a scored question. */
  function prompt(q) {
    const hint = text => el('p', { class: 'lead', style: 'text-align:center' }, text);
    switch (q.input) {
      case 'choice':
        return el('div', { class: 'answer-grid', lang: contentLang }, q.options.map((o, i) => L.answerTile(o, i, {})));
      case 'text':
        return hint(t('Type your answer on your phone.'));
      case 'order':
        return el('div', { class: 'stack' }, hint(t('Put these in the right order on your phone.')),
          el('ul', { class: 'order-list', lang: contentLang }, q.options.map(o => el('li', {}, o.text))));
      case 'number':
        return hint(q.settings.unit ? t('Guess the number ({unit}) on your phone.', { unit: q.settings.unit }) : t('Guess the number on your phone.'));
      case 'map':
        return el('div', { class: 'stack' }, WQ.map.create({}).node, hint(t('Place your pin on the map on your phone.')));
    }
    return null;
  }

  function questionView(s, reveal) {
    const q = s.question;
    const timerText = el('div', { class: 'timer' });
    const bar = L.timerBar();
    if (!reveal) stopTimer = L.countdown(q.started_ms, q.deadline_ms, timerText, bar);
    const figure = commonsFigure(q.image, '');
    let body;
    if (reveal) body = L.results(q, s.reveal.results, { key: s.reveal.key, onHide: hider(q), lang: contentLang });
    else if (!q.scored) body = el('div', { id: 'live-results', lang: contentLang });
    else body = prompt(q);
    const position = isPoll
      ? t('Question {n} of {total}', { n: q.number, total: s.question_total })
      : t('Question {n} of {total}', { n: q.number, total: s.question_total }) + ' · ' + sectionLabel(s);
    return [
      el('div', { class: 'q-top' },
        el('div', { class: 'eyebrow' }, position),
        reveal ? el('div', { class: 'eyebrow' }, q.scored ? t('Answers') : t('Results')) : timerText),
      reveal ? null : bar,
      el('p', { class: 'question-text', lang: contentLang, dir: 'auto' }, q.text),
      el('div', { class: 'q-body input-' + q.input + (figure ? ' has-image' : '') }, figure, body),
      el('p', { class: 'muted', style: 'text-align:center', id: 'answered' }),
    ];
  }
})();
