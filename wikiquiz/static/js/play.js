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
  // Self-paced: no quizmaster; the player moves on by themselves and talks to the server over HTTP.
  const selfMode = root.dataset.mode === 'self';

  let renderedKey = null;
  let stopTimer = () => {};
  let pending = null; // optimistic answer while the server confirms
  let draft = {}; // what the player has entered but not sent yet (kept across re-renders)
  let lastError = null;
  let lastState = null; // kept so local changes (pending answer, errors) can re-render
  let sentValue = null; // the server's reply to our last answer (may be newer than the last state)

  // Word clouds and open answers take several answers per person, sent one at a time.
  const MULTI = ['words', 'longtext'];
  const entriesOf = v => !v ? [] : v.words ? v.words : v.texts ? v.texts.map(x => x.text) : v.text ? [v.text] : [];

  const socket = selfMode ? selfTransport(root.dataset.selfUrl) : L.connect({ role: 'player', game_id: gameId }, onState);

  /* The few socket calls play.js makes, done over HTTP; the state is fetched again after each one,
     and when the current question's time runs out. */
  function selfTransport(base) {
    const banner = document.getElementById('conn');
    let timer = null;
    const tr = {
      timeout() { return tr; },
      disconnect() { clearTimeout(timer); },
      emit(event, data, cb) {
        const path = { 'player:answer': '/answer', 'player:next': '/next' }[event];
        WQ.api('POST', base + path, data).then(
          res => { if (cb) cb(null, res); if (res && res.ok) refresh(); },
          err => { if (cb) cb(err); });
      },
    };
    function refresh() {
      clearTimeout(timer);
      fetch(base + '/state', { credentials: 'same-origin', cache: 'no-store' })
        .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
        .then(s => {
          banner.classList.add('hidden');
          L.syncClock(s.server_now);
          onState(s);
          const q = s.question;
          if (s.state === 'question' && q && q.deadline_ms) {
            timer = setTimeout(refresh, Math.max(0, q.deadline_ms - L.serverNow()) + 900);
          }
        })
        .catch(() => { banner.classList.remove('hidden'); timer = setTimeout(refresh, 3000); });
    }
    refresh();
    return tr;
  }

  function nextButton(s) {
    const last = s.question.number >= s.question_total;
    return el('button', {
      type: 'button', class: 'btn btn-primary btn-big',
      onclick: e => {
        e.target.disabled = true;
        socket.emit('player:next', { question_id: s.question.id }, err => {
          if (err) { e.target.disabled = false; alert(t('No response from the server. Try again.')); }
        });
      },
    }, last ? t('See my results') : t('Next question'));
  }

  function onState(s) {
    const sameQuestion = lastState && s.state === 'question' && lastState.state === 'question' &&
      s.question && lastState.question && s.question.id === lastState.question.id;
    if (!sameQuestion) { pending = null; lastError = null; draft = {}; sentValue = null; }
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
    const nameEl = document.getElementById('me-name');
    if (nameEl && s.me) nameEl.replaceChildren(s.me.name, s.me.team ? ' ' : '', L.teamTag(s.me.team) || '');
    const answered = (s.my_answer ? 'a' : '') + entriesOf(myValue(s)).length + (pending ? 'p' : '');
    const team = s.me && s.me.team ? s.me.team.id : '';
    const key = [s.state, s.section && s.section.number, s.question && s.question.id, answered, lastError, team].join('|');
    if (key === renderedKey) return;
    renderedKey = key;
    stopTimer();
    stopTimer = () => {};
    const view = VIEWS[s.state];
    stage.replaceChildren(...(view ? view(s) : []).filter(Boolean));
  }

  // The player's own answer: from the state, or from the server's reply if that is newer.
  function myValue(s) {
    const v = s.my_answer && s.my_answer.value;
    return sentValue && entriesOf(sentValue).length > entriesOf(v).length ? sentValue : v;
  }

  const teamLine = s => {
    const team = s.me && s.me.team;
    if (!team || !team.rank) return null;
    return el('p', { class: 'lead' }, t('Your team {team} is #{rank} of {teams}.', { team: team.name, rank: team.rank, teams: team.teams }));
  };

  /* In the lobby, players who chose their team can still switch. */
  function teamPicker(s) {
    const team = s.me && s.me.team;
    if (!team) return null;
    const parts = [el('p', {}, t('Your team:') + ' ', L.teamTag(team))];
    if (s.team_join === 'choose' && s.teams.length > 1) {
      parts.push(el('div', { class: 'team-switch' }, s.teams.filter(x => x.id !== team.id).map(x =>
        el('button', { type: 'button', class: 'btn team-c' + x.color,
          onclick: () => socket.timeout(8000).emit('player:team', { team_id: x.id }, (err, res) => {
            if (err || !res || !res.ok) alert(err ? t('No response from the server. Try again.') : res.error);
          }) }, t('Switch to {team}', { team: x.name })))));
    }
    return parts;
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
    longtext(q, s) { return multiInput(q, s); },
    words(q, s) { return multiInput(q, s); },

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
      // Drag an item to its place (on touch screens: press briefly, then drag), or use the arrows.
      if (window.Sortable) {
        Sortable.create(list, {
          animation: 150, ghostClass: 'dragging', delay: 150, delayOnTouchOnly: true,
          filter: 'button', preventOnFilter: false,
          onEnd: () => { draft.order = [...list.children].map(li => parseInt(li.dataset.id, 10)); draw(); },
        });
      }
      function move(i, d) {
        const j = i + d;
        if (j < 0 || j >= draft.order.length) return;
        [draft.order[i], draft.order[j]] = [draft.order[j], draft.order[i]];
        draw(j, d);
      }
      function draw(focusIdx, dir) {
        list.replaceChildren(...draft.order.map((id, i) => el('li', { 'data-id': id },
          el('span', { class: 'grip', 'aria-hidden': 'true' }, '⠿'),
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
      const hint = (q.type === 'ranking' ? t('Put your favourite first.') : t('Put them in the right order.')) +
        ' ' + t('Drag the items, or move them with the arrows.');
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

  /* Word cloud or open answers: the answers sent so far, and a box for one more while allowed. */
  function multiInput(q, s) {
    const long = q.input === 'longtext';
    const limit = q.settings.entries || null;
    const sent = entriesOf(myValue(s));
    const parts = [];
    if (sent.length) {
      parts.push(el('ul', { class: 'my-entries', lang: contentLang }, sent.map(x => el('li', { dir: 'auto' }, x))));
    }
    if (limit !== null && sent.length >= limit) {
      parts.push(el('p', { class: 'muted center' }, t('Answer sent. Look at the screen for the results.')));
      return parts;
    }
    const key = long ? 'text' : 'word';
    const busy = !!pending;
    const btn = el('button', {
      class: 'btn btn-primary btn-big', type: 'button', disabled: busy || !(draft[key] || '').trim(),
      onclick: () => send(q, long ? { text: draft[key] } : { words: [draft[key]] }),
    }, sent.length ? t('Send another') : t('Submit'));
    const label = long ? t('Your answer') : t('Word or short phrase');
    const input = el(long ? 'textarea' : 'input', {
      type: long ? undefined : 'text', maxlength: long ? 500 : 25, rows: long ? 4 : undefined, value: draft[key] || '',
      lang: contentLang, dir: 'auto', autocomplete: 'off', enterkeyhint: long ? undefined : 'send',
      'aria-label': label, placeholder: label, disabled: busy,
      oninput: e => { draft[key] = e.target.value; btn.disabled = !e.target.value.trim(); },
      onkeydown: e => { if (!long && e.key === 'Enter' && !btn.disabled) { e.preventDefault(); btn.click(); } },
    });
    let note;
    if (limit === null) note = t('You can send as many answers as you like.');
    else if (sent.length) note = tn('You can send {n} more answer.', 'You can send {n} more answers.', limit - sent.length);
    else if (limit > 1) note = tn('You can send up to {n} answer.', 'You can send up to {n} answers.', limit);
    if (sent.length) parts.push(el('p', { class: 'muted center' }, t('Answer sent. Look at the screen for the results.')));
    parts.push(input, btn, note ? el('p', { class: 'muted small center' }, note) : null);
    if (sent.length && !busy) setTimeout(() => input.focus(), 0);
    return parts;
  }

  // ---- views --------------------------------------------------------------------------------
  function header(s) {
    const q = s.question;
    const timerText = el('span', { class: 'timer' });
    const bar = L.timerBar();
    stopTimer = L.countdown(q.started_ms, q.deadline_ms, timerText, bar);
    return [
      el('div', { class: 'play-top muted' }, el('span', {}, t('Question {n} of {total}', { n: q.number, total: s.question_total })), timerText),
      selfMode && s.section_count > 1 && s.section.title
        ? el('div', { class: 'muted small', lang: contentLang, dir: 'auto' }, t('Section {n} of {total}', { n: s.section.number, total: s.section_count }) + ' · ' + s.section.title)
        : null,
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
      teamPicker(s),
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
      let body;
      if (MULTI.includes(q.input)) body = [...[].concat(input(q, s)), selfMode ? nextButton(s) : null];
      else body = value ? lockedIn(q, value) : (input ? input(q, s) : null);
      return [
        ...header(s),
        body,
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
          selfMode ? null : el('div', {}, t('The results are on the screen.')));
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
      } else if (selfMode) {
        // No projector: show the results so far on the phone.
        detail = L.results(q, s.reveal.results, { mine: value, lang: contentLang });
      } else if (value) {
        detail = el('p', { class: 'muted center', dir: 'auto' }, t('Your answer: {answer}', { answer: L.describeAnswer(q, value) }));
      }
      return [fb, el('p', { class: 'question-text', lang: contentLang, dir: 'auto' }, q.text), detail,
        selfMode ? nextButton(s) : null].flat();
    },

    leaderboard: s => [
      center(el('div', { class: 'muted' }, t('After section {n}: {title}', { n: s.section.number, title: s.section.title })), teamLine(s), rankLine(s)),
      s.team_board ? L.teamBoard(s.team_board, s.me.team && s.me.team.id, s.team_scoring) : null,
      L.leaderboard(s.leaderboard, s.me && s.me.name),
    ],

    finished: s => selfMode && !s.self.closed ? selfDone(s) : isPoll
      ? [center(el('h1', {}, t('Thank you!')), el('p', { class: 'muted' }, t('The poll is over.')))]
      : [
        center(el('h1', {}, t('Final results')), teamLine(s), rankLine(s)),
        s.team_board ? L.teamBoard(s.team_board, s.me.team && s.me.team.id, s.team_scoring) : null,
        L.leaderboard(s.leaderboard, s.me && s.me.name),
        center(el('p', { class: 'muted' }, t('Thanks for playing!'))),
      ],
  };

  /* Self-paced, after the last question, while the link is still open. */
  function selfDone(s) {
    const until = s.self.closes_at
      ? t('Open until {date}.', { date: new Date(s.self.closes_at).toLocaleString(WQ.lang, { dateStyle: 'medium', timeStyle: 'short' }) })
      : '';
    if (isPoll) {
      return [center(el('h1', {}, t('Thank you!')), el('p', { class: 'muted' }, t('Your answers were sent.')))];
    }
    return [
      center(el('h1', {}, t("You're done!")), rankLine(s),
        el('p', { class: 'muted' }, (t('Others can still play, so the leaderboard may change.') + ' ' + until).trim())),
      L.leaderboard(s.leaderboard, s.me && s.me.name),
      center(el('p', { class: 'muted' }, t('Come back to this page later to see the final results.'))),
    ];
  }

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
      } else if (MULTI.includes(q.input)) {
        // Ready for the next answer.
        pending = null;
        sentValue = res.value;
        delete draft.text; delete draft.word;
        renderedKey = null;
        if (lastState) render(lastState);
      }
    });
    if (lastState) render(lastState);
  }
})();
