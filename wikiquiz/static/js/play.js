/* Player (phone) screen. */
(function () {
  'use strict';
  const { el, commonsFigure, t, tn } = WQ;
  const L = WQ.live;

  const root = document.getElementById('play');
  const stage = document.getElementById('stage');
  const scoreEl = document.getElementById('me-score');
  const gameId = parseInt(root.dataset.gameId, 10);
  const contentLang = root.dataset.contentLang;

  let renderedKey = null;
  let stopTimer = () => {};
  let pendingOption = null; // optimistic choice while the server confirms
  let lastError = null;
  let lastState = null; // kept so local changes (pending answer, errors) can re-render

  const socket = L.connect({ role: 'player', game_id: gameId }, onState);

  function onState(s) {
    const sameQuestion = lastState && s.state === 'question' && lastState.state === 'question' &&
      s.question && lastState.question && s.question.id === lastState.question.id;
    if (!sameQuestion) { pendingOption = null; lastError = null; }
    lastState = s;
    render(s);
  }

  function center(...children) { return el('div', { class: 'center stack' }, children); }

  function render(s) {
    if (s.state === 'kicked') {
      socket.disconnect();
      stage.replaceChildren(center(el('h1', {}, t('Removed')), el('p', {}, t('The quizmaster removed you from this game.'))));
      return;
    }
    if (s.me) scoreEl.textContent = tn('{n} pt', '{n} pts', s.me.score);
    const answeredKey = s.my_answer ? 'a' + s.my_answer.option_id : (pendingOption ? 'p' + pendingOption : '');
    const key = [s.state, s.section && s.section.number, s.question && s.question.id, answeredKey, lastError].join('|');
    if (key === renderedKey) return;
    renderedKey = key;
    stopTimer();
    stopTimer = () => {};
    const view = VIEWS[s.state];
    stage.replaceChildren(...(view ? view(s) : []).filter(Boolean));
  }

  const rankLine = s => s.me && s.me.rank
    ? el('p', { class: 'lead' }, tn('You are #{rank} of {players} with {n} point', 'You are #{rank} of {players} with {n} points', s.me.score, { rank: s.me.rank, players: s.me.players }))
    : null;

  const VIEWS = {
    lobby: s => [center(
      el('h1', {}, t("You're in!")),
      el('p', { class: 'lead', lang: contentLang, dir: 'auto' }, s.quiz.title),
      el('p', { class: 'muted' }, t('Waiting for the quizmaster to start…')))],

    section_intro: s => [center(
      el('div', { class: 'muted' }, t('Section {n} of {total}', { n: s.section.number, total: s.section_count })),
      el('h1', { lang: contentLang, dir: 'auto' }, s.section.title),
      commonsFigure(s.section.image, s.section.title),
      s.section.description ? el('p', { lang: contentLang, dir: 'auto' }, s.section.description) : null,
      el('p', { class: 'muted' }, t('Get ready!')))],

    question: s => {
      const q = s.question;
      const chosen = s.my_answer ? s.my_answer.option_id : pendingOption;
      const timerText = el('span', { class: 'timer' });
      const bar = L.timerBar();
      stopTimer = L.countdown(q.started_ms, q.deadline_ms, timerText, bar);
      return [
        el('div', { class: 'play-top muted' }, el('span', {}, t('Question {n} of {total}', { n: q.number, total: s.question_total })), timerText),
        bar,
        el('p', { class: 'question-text', lang: contentLang, dir: 'auto' }, q.text),
        commonsFigure(q.image, ''),
        el('div', { class: 'answer-grid', lang: contentLang }, q.options.map((o, i) => L.answerTile(o, i, {
          button: true,
          disabled: chosen !== null && chosen !== undefined,
          chosen: o.id === chosen,
          dim: chosen && o.id !== chosen,
          onClick: () => answer(q.id, o.id),
        }))),
        chosen ? el('p', { class: 'muted center' }, t('Answer locked in. Waiting for the others…')) : null,
        lastError ? el('p', { class: 'flash flash-error' }, lastError) : null,
      ];
    },

    reveal: s => {
      const q = s.question;
      const mine = s.my_answer;
      const fb = !mine
        ? el('div', { class: 'feedback bad' }, el('div', { class: 'big' }, t("Time's up")), el('div', {}, t('No answer this time.')))
        : mine.correct
          ? el('div', { class: 'feedback good' }, el('div', { class: 'big' }, t('Correct!')), el('div', {}, tn('+{n} point', '+{n} points', mine.points)))
          : el('div', { class: 'feedback bad' }, el('div', { class: 'big' }, t('Not quite')), el('div', {}, tn('+{n} point', '+{n} points', 0)));
      return [
        fb,
        el('p', { class: 'question-text', lang: contentLang, dir: 'auto' }, q.text),
        el('div', { class: 'answer-grid', lang: contentLang }, q.options.map((o, i) => L.answerTile(o, i, {
          correct: o.id === s.reveal.correct_option_id,
          chosen: mine && o.id === mine.option_id,
          dim: o.id !== s.reveal.correct_option_id,
        }))),
      ];
    },

    leaderboard: s => [
      center(el('div', { class: 'muted' }, t('After section {n}: {title}', { n: s.section.number, title: s.section.title })), rankLine(s)),
      L.leaderboard(s.leaderboard, s.me && s.me.name),
    ],

    finished: s => [
      center(el('h1', {}, t('Final results')), rankLine(s)),
      L.leaderboard(s.leaderboard, s.me && s.me.name),
      center(el('p', { class: 'muted' }, t('Thanks for playing!'))),
    ],
  };

  function answer(questionId, optionId) {
    if (pendingOption) return;
    pendingOption = optionId;
    lastError = null;
    renderedKey = null;
    socket.timeout(8000).emit('player:answer', { question_id: questionId, option_id: optionId }, (err, res) => {
      if (err || !res || !res.ok) {
        lastError = err ? t('No response from the server. Try again.') : (res && res.error) || t('Something went wrong.');
        if (!res || res.code !== 'already_answered') pendingOption = null;
        renderedKey = null;
        if (lastState) render(lastState);
      }
    });
    if (lastState) render(lastState);
  }
})();
