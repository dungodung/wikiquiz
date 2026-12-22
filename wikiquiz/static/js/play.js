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
  const isPoll = root.dataset.kind === 'poll';

  let renderedKey = null;
  let stopTimer = () => {};
  let pending = null; // optimistic answer while the server confirms
  let draft = {}; // what the player has entered but not sent yet (kept across re-renders)
  let lastError = null;
  let lastState = null; // kept so local changes (pending answer, errors) can re-render

  const socket = L.connect({ role: 'player', game_id: gameId }, onState);

  function onState(s) {
    const sameQuestion = lastState && s.state === 'question' && lastState.state === 'question' &&
      s.question && lastState.question && s.question.id === lastState.question.id;
    if (!sameQuestion) { pending = null; lastError = null; draft = {}; }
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
    if (s.me && !isPoll) scoreEl.textContent = tn('{n} pt', '{n} pts', s.me.score);
    const answered = s.my_answer ? 'a' : (pending ? 'p' : '');
    const key = [s.state, s.section && s.section.number, s.question && s.question.id, answered, lastError].join('|');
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

  const submitBtn = (enabled, onClick) =>
    el('button', { class: 'btn btn-primary btn-big', type: 'button', disabled: !enabled, onclick: onClick }, t('Submit'));

  // ---- answer inputs, one per question input kind ------------------------------------------
  const INPUTS = {
    choice(q) {
      if (!q.multiple) {
        return el('div', { class: 'answer-grid', lang: contentLang }, q.options.map((o, i) => L.answerTile(o, i, {
          button: true, onClick: () => send(q, { options: [o.id] }),
        })));
      }
      draft.options = draft.options || [];
      const btn = submitBtn(draft.options.length > 0, () => send(q, { options: draft.options }));
      const tiles = q.options.map((o, i) => {
        const tile = L.answerTile(o, i, {
          button: true, chosen: draft.options.includes(o.id),
          onClick: () => {
            const k = draft.options.indexOf(o.id);
            if (k >= 0) draft.options.splice(k, 1); else draft.options.push(o.id);
            tile.classList.toggle('chosen', k < 0);
            tile.setAttribute('aria-pressed', k < 0 ? 'true' : 'false');
            btn.disabled = draft.options.length === 0;
          },
        });
        tile.setAttribute('aria-pressed', draft.options.includes(o.id) ? 'true' : 'false');
        return tile;
      });
      return [el('p', { class: 'muted' }, t('Pick all that apply.')),
        el('div', { class: 'answer-grid multi', lang: contentLang }, tiles), btn];
    },

    text(q) { return textInput(q, false); },
    longtext(q) { return textInput(q, true); },

    words(q) {
      const n = q.settings.entries || 1;
      draft.words = draft.words || Array(n).fill('');
      const btn = submitBtn(draft.words.some(w => w.trim()), () => send(q, { words: draft.words.filter(w => w.trim()) }));
      const inputs = draft.words.map((w, i) => el('input', {
        type: 'text', maxlength: 25, value: w, lang: contentLang, autocomplete: 'off', enterkeyhint: i + 1 < n ? 'next' : 'send',
        placeholder: n > 1 ? t('Word or short phrase {n}', { n: i + 1 }) : t('Word or short phrase'),
        'aria-label': n > 1 ? t('Word or short phrase {n}', { n: i + 1 }) : t('Word or short phrase'),
        oninput: e => { draft.words[i] = e.target.value; btn.disabled = !draft.words.some(x => x.trim()); },
        onkeydown: e => {
          if (e.key !== 'Enter') return;
          e.preventDefault();
          if (inputs[i + 1]) inputs[i + 1].focus(); else if (!btn.disabled) btn.click();
        },
      }));
      return [el('div', { class: 'stack' }, inputs), btn];
    },

    number(q) {
      const unit = q.settings.unit;
      const btn = submitBtn(draft.number !== undefined && draft.number !== '', () => send(q, { number: parseFloat(draft.number) }));
      const input = el('input', {
        type: 'number', inputmode: 'decimal', step: 'any', value: draft.number || '', 'aria-label': t('Your answer'),
        placeholder: t('Your answer'),
        oninput: e => { draft.number = e.target.value; btn.disabled = e.target.value === '' || !isFinite(parseFloat(e.target.value)); },
        onkeydown: e => { if (e.key === 'Enter' && !btn.disabled) btn.click(); },
      });
      return [el('div', { class: 'number-input' }, input, unit ? el('span', { class: 'unit' }, unit) : null), btn];
    },

    slider(q) {
      const s = q.settings;
      if (draft.number === undefined) draft.number = Math.round((s.min + s.max) / 2);
      const out = el('output', { class: 'slider-value' }, L.fmt(draft.number));
      return [
        el('div', { class: 'slider-box' },
          out,
          el('input', {
            type: 'range', min: s.min, max: s.max, step: 1, value: draft.number, 'aria-label': t('Your answer'),
            oninput: e => { draft.number = parseInt(e.target.value, 10); out.textContent = L.fmt(draft.number); },
          }),
          el('div', { class: 'scale-labels' },
            el('span', {}, s.min_label ? `${L.fmt(s.min)} · ${s.min_label}` : L.fmt(s.min)),
            el('span', {}, s.max_label ? `${s.max_label} · ${L.fmt(s.max)}` : L.fmt(s.max)))),
        submitBtn(true, () => send(q, { number: draft.number })),
      ];
    },

    order(q) {
      draft.order = draft.order || q.options.map(o => o.id);
      const byId = Object.fromEntries(q.options.map(o => [o.id, o]));
      const list = el('ol', { class: 'order-input', lang: contentLang });
      function move(i, d) {
        const j = i + d;
        if (j < 0 || j >= draft.order.length) return;
        [draft.order[i], draft.order[j]] = [draft.order[j], draft.order[i]];
        draw(j, d);
      }
      function draw(focusIdx, dir) {
        list.replaceChildren(...draft.order.map((id, i) => el('li', {},
          el('span', { class: 'text', dir: 'auto' }, byId[id].text),
          el('button', { type: 'button', class: 'icon-btn up', disabled: i === 0, 'aria-label': t('Move up'), title: t('Move up'), onclick: () => move(i, -1) }, '▲'),
          el('button', { type: 'button', class: 'icon-btn down', disabled: i === draft.order.length - 1, 'aria-label': t('Move down'), title: t('Move down'), onclick: () => move(i, 1) }, '▼'))));
        if (focusIdx !== undefined) {
          const li = list.children[focusIdx];
          const b = li && (li.querySelector(dir < 0 ? '.up:not(:disabled)' : '.down:not(:disabled)') || li.querySelector('button:not(:disabled)'));
          if (b) b.focus();
        }
      }
      draw();
      const hint = q.type === 'ranking' ? t('Put your favourite first.') : t('Put them in the right order.');
      return [el('p', { class: 'muted' }, hint), list, submitBtn(true, () => send(q, { order: draft.order }))];
    },

    map(q) {
      const btn = submitBtn(!!draft.pin, () => send(q, draft.pin));
      const map = WQ.map.create({
        zoom: true, pin: draft.pin,
        onPick: (lat, lon) => { draft.pin = { lat, lon }; btn.disabled = false; },
      });
      return [el('p', { class: 'muted' }, t('Tap the map to place your pin. Zoom in to be more precise.')), map.node, btn];
    },
  };

  function textInput(q, long) {
    const btn = submitBtn(!!(draft.text || '').trim(), () => send(q, { text: draft.text }));
    const input = el(long ? 'textarea' : 'input', {
      type: long ? undefined : 'text', maxlength: long ? 500 : 60, rows: long ? 4 : undefined, value: draft.text || '',
      lang: contentLang, dir: 'auto', autocomplete: 'off', 'aria-label': t('Your answer'), placeholder: t('Your answer'),
      oninput: e => { draft.text = e.target.value; btn.disabled = !e.target.value.trim(); },
      onkeydown: e => { if (!long && e.key === 'Enter' && !btn.disabled) btn.click(); },
    });
    return [input, btn];
  }

  // ---- views --------------------------------------------------------------------------------
  function header(s) {
    const q = s.question;
    const timerText = el('span', { class: 'timer' });
    const bar = L.timerBar();
    stopTimer = L.countdown(q.started_ms, q.deadline_ms, timerText, bar);
    return [
      el('div', { class: 'play-top muted' }, el('span', {}, t('Question {n} of {total}', { n: q.number, total: s.question_total })), timerText),
      bar,
      el('p', { class: 'question-text', lang: contentLang, dir: 'auto' }, q.text),
      commonsFigure(q.image, ''),
    ];
  }

  function lockedIn(q, value) {
    const parts = [];
    if (q.input === 'choice') {
      const picked = value.options || [];
      parts.push(el('div', { class: 'answer-grid', lang: contentLang }, q.options.map((o, i) => L.answerTile(o, i, {
        chosen: picked.includes(o.id), dim: !picked.includes(o.id),
      }))));
    } else if (q.input === 'map') {
      parts.push(WQ.map.create({ pin: value }).node);
    } else {
      parts.push(el('div', { class: 'my-answer', lang: contentLang, dir: 'auto' }, L.describeAnswer(q, value)));
    }
    parts.push(el('p', { class: 'muted center' }, isPoll || !q.scored
      ? t('Answer sent. Look at the screen for the results.')
      : t('Answer locked in. Waiting for the others…')));
    return parts;
  }

  const VIEWS = {
    lobby: s => [center(
      el('h1', {}, t("You're in!")),
      el('p', { class: 'lead', lang: contentLang, dir: 'auto' }, s.quiz.title),
      el('p', { class: 'muted' }, isPoll ? t('Waiting for the first question…') : t('Waiting for the quizmaster to start…')))],

    section_intro: s => [center(
      el('div', { class: 'muted' }, t('Section {n} of {total}', { n: s.section.number, total: s.section_count })),
      el('h1', { lang: contentLang, dir: 'auto' }, s.section.title),
      commonsFigure(s.section.image, s.section.title),
      s.section.description ? el('p', { lang: contentLang, dir: 'auto' }, s.section.description) : null,
      el('p', { class: 'muted' }, t('Get ready!')))],

    question: s => {
      const q = s.question;
      const value = s.my_answer ? s.my_answer.value : pending;
      const input = INPUTS[q.input];
      return [
        ...header(s),
        value ? lockedIn(q, value) : (input ? input(q) : null),
        lastError ? el('p', { class: 'flash flash-error' }, lastError) : null,
      ].flat();
    },

    reveal: s => {
      const q = s.question;
      const mine = s.my_answer;
      const value = mine && mine.value;
      let fb;
      if (!q.scored) {
        fb = el('div', { class: 'feedback neutral' },
          el('div', { class: 'big' }, mine ? t('Thanks!') : t('Voting closed')),
          el('div', {}, t('The results are on the screen.')));
      } else if (!mine) {
        fb = el('div', { class: 'feedback bad' }, el('div', { class: 'big' }, t("Time's up")), el('div', {}, t('No answer this time.')));
      } else if (mine.correct) {
        fb = el('div', { class: 'feedback good' }, el('div', { class: 'big' }, t('Correct!')), el('div', {}, tn('+{n} point', '+{n} points', mine.points)));
      } else if (mine.points > 0) {
        fb = el('div', { class: 'feedback close' }, el('div', { class: 'big' }, t('Close!')), el('div', {}, tn('+{n} point', '+{n} points', mine.points)));
      } else {
        fb = el('div', { class: 'feedback bad' }, el('div', { class: 'big' }, t('Not quite')), el('div', {}, tn('+{n} point', '+{n} points', 0)));
      }
      const key = s.reveal.key || {};
      let detail = null;
      if (q.input === 'choice') {
        detail = L.results(q, s.reveal.results, { key, mine: value, lang: contentLang });
      } else if (q.input === 'map' && q.scored) {
        const km = value && key.lat !== null && key.lat !== undefined ? WQ.map.distanceKm(value.lat, value.lon, key.lat, key.lon) : null;
        detail = [WQ.map.create({ target: key, pin: value }).node,
          km !== null ? el('p', { class: 'muted center' }, t('Your pin was {km} km away.', { km: L.fmt(Math.round(km)) })) : null];
      } else if (q.scored) {
        detail = [
          value ? el('p', {}, t('Your answer: {answer}', { answer: L.describeAnswer(q, value) })) : null,
          L.results(q, s.reveal.results, { key, mine: value, lang: contentLang }),
        ];
      } else if (value) {
        detail = el('p', { class: 'muted center', dir: 'auto' }, t('Your answer: {answer}', { answer: L.describeAnswer(q, value) }));
      }
      return [fb, el('p', { class: 'question-text', lang: contentLang, dir: 'auto' }, q.text), detail].flat();
    },

    leaderboard: s => [
      center(el('div', { class: 'muted' }, t('After section {n}: {title}', { n: s.section.number, title: s.section.title })), rankLine(s)),
      L.leaderboard(s.leaderboard, s.me && s.me.name),
    ],

    finished: s => isPoll
      ? [center(el('h1', {}, t('Thank you!')), el('p', { class: 'muted' }, t('The poll is over.')))]
      : [
        center(el('h1', {}, t('Final results')), rankLine(s)),
        L.leaderboard(s.leaderboard, s.me && s.me.name),
        center(el('p', { class: 'muted' }, t('Thanks for playing!'))),
      ],
  };

  function send(q, value) {
    if (pending) return;
    pending = value;
    lastError = null;
    renderedKey = null;
    socket.timeout(8000).emit('player:answer', { question_id: q.id, answer: value }, (err, res) => {
      if (err || !res || !res.ok) {
        lastError = err ? t('No response from the server. Try again.') : (res && res.error) || t('Something went wrong.');
        if (!res || res.code !== 'already_answered') pending = null;
        renderedKey = null;
        if (lastState) render(lastState);
      }
    });
    if (lastState) render(lastState);
  }
})();
