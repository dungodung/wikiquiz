/* Player (phone) screen. */
(function () {
  'use strict';
  const { el, commonsFigure } = WQ;
  const L = WQ.live;

  const root = document.getElementById('play');
  const stage = document.getElementById('stage');
  const scoreEl = document.getElementById('me-score');
  const gameId = parseInt(root.dataset.gameId, 10);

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
      stage.replaceChildren(center(el('h1', {}, 'Removed'), el('p', {}, 'The quizmaster removed you from this game.')));
      return;
    }
    if (s.me) scoreEl.textContent = `${s.me.score} pts`;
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
    ? el('p', { class: 'lead' }, `You are #${s.me.rank} of ${s.me.players} with ${s.me.score} points`)
    : null;

  const VIEWS = {
    lobby: s => [center(
      el('h1', {}, "You're in!"),
      el('p', { class: 'lead' }, s.quiz.title),
      el('p', { class: 'muted' }, 'Waiting for the quizmaster to start…'))],

    section_intro: s => [center(
      el('div', { class: 'muted' }, `Section ${s.section.number} of ${s.section_count}`),
      el('h1', {}, s.section.title),
      commonsFigure(s.section.image, s.section.title),
      s.section.description ? el('p', {}, s.section.description) : null,
      el('p', { class: 'muted' }, 'Get ready!'))],

    question: s => {
      const q = s.question;
      const chosen = s.my_answer ? s.my_answer.option_id : pendingOption;
      const timerText = el('span', { class: 'timer' });
      const bar = L.timerBar();
      stopTimer = L.countdown(q.started_ms, q.deadline_ms, timerText, bar);
      return [
        el('div', { class: 'play-top muted' }, el('span', {}, `Question ${q.number} of ${s.question_total}`), timerText),
        bar,
        el('p', { class: 'question-text' }, q.text),
        commonsFigure(q.image, ''),
        el('div', { class: 'answer-grid' }, q.options.map((o, i) => L.answerTile(o, i, {
          button: true,
          disabled: chosen !== null && chosen !== undefined,
          chosen: o.id === chosen,
          dim: chosen && o.id !== chosen,
          onClick: () => answer(q.id, o.id),
        }))),
        chosen ? el('p', { class: 'muted center' }, 'Answer locked in. Waiting for the others…') : null,
        lastError ? el('p', { class: 'flash flash-error' }, lastError) : null,
      ];
    },

    reveal: s => {
      const q = s.question;
      const mine = s.my_answer;
      const fb = !mine
        ? el('div', { class: 'feedback bad' }, el('div', { class: 'big' }, "Time's up"), el('div', {}, 'No answer this time.'))
        : mine.correct
          ? el('div', { class: 'feedback good' }, el('div', { class: 'big' }, 'Correct!'), el('div', {}, `+${mine.points} points`))
          : el('div', { class: 'feedback bad' }, el('div', { class: 'big' }, 'Not quite'), el('div', {}, '+0 points'));
      return [
        fb,
        el('p', { class: 'question-text' }, q.text),
        el('div', { class: 'answer-grid' }, q.options.map((o, i) => L.answerTile(o, i, {
          correct: o.id === s.reveal.correct_option_id,
          chosen: mine && o.id === mine.option_id,
          dim: o.id !== s.reveal.correct_option_id,
        }))),
      ];
    },

    leaderboard: s => [
      center(el('div', { class: 'muted' }, `After section ${s.section.number}: ${s.section.title}`), rankLine(s)),
      L.leaderboard(s.leaderboard, s.me && s.me.name),
    ],

    finished: s => [
      center(el('h1', {}, 'Final results'), rankLine(s)),
      L.leaderboard(s.leaderboard, s.me && s.me.name),
      center(el('p', { class: 'muted' }, 'Thanks for playing!')),
    ],
  };

  function answer(questionId, optionId) {
    if (pendingOption) return;
    pendingOption = optionId;
    lastError = null;
    renderedKey = null;
    socket.timeout(8000).emit('player:answer', { question_id: questionId, option_id: optionId }, (err, res) => {
      if (err || !res || !res.ok) {
        lastError = err ? 'No response from the server. Try again.' : (res && res.error) || 'Something went wrong.';
        if (!res || res.error !== 'You already answered.') pendingOption = null;
        renderedKey = null;
        if (lastState) render(lastState);
      }
    });
    if (lastState) render(lastState);
  }
})();
