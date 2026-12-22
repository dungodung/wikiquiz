/* Quiz editor: client-side state, rendered with plain DOM, saved as a whole via PUT /api/quiz/<id>. */
(function () {
  'use strict';
  const { el, api, t, tn } = window.WQ;

  const root = document.getElementById('editor');
  const quizId = root.dataset.quizId;
  const statusEl = document.getElementById('save-status');
  const problemsEl = document.getElementById('problems');
  const saveBtn = document.getElementById('save-btn');
  const MAX_OPTIONS = 8;

  let keySeq = 0;
  const newKey = () => 'k' + (++keySeq);

  // ---- state ---------------------------------------------------------------
  const state = JSON.parse(document.getElementById('quiz-data').textContent);
  const byKey = new Map();
  function keyed(obj) { obj._k = obj._k || newKey(); byKey.set(obj._k, obj); return obj; }
  state.sections.forEach(s => { keyed(s); s.questions.forEach(q => { keyed(q); q.options.forEach(keyed); }); });

  // {type: {input, scored, options, fixed_options, multiple}} (questiontypes.TYPES)
  const TYPES = JSON.parse(document.getElementById('question-types').textContent);
  const isPoll = state.kind === 'poll';
  state.sections.forEach(s => s.questions.forEach(q => { q.settings = q.settings || {}; }));

  const blankOption = (text, correct) => keyed({ id: null, text: text || '', correct: !!correct });
  const blankQuestion = () => keyed({
    id: null, type: isPoll ? 'poll_choice' : 'single_choice', text: '', image: '', time_limit: null, points: 1000,
    settings: {}, options: [blankOption(), blankOption(), blankOption()],
  });

  const TYPE_LABELS = {
    single_choice: t('Single choice'),
    multi_select: t('Multiple select'),
    true_false: t('True or false'),
    type_answer: t('Type the answer'),
    ordering: t('Put in order'),
    number_guess: t('Guess the number'),
    map_pin: t('Find on the map'),
    poll_choice: t('Multiple choice'),
    yes_no: t('Yes or no'),
    word_cloud: t('Word cloud'),
    open_text: t('Open answers'),
    scale: t('Scale'),
    ranking: t('Ranking'),
    map: t('Pins on a map'),
    number: t('Number'),
  };

  /* Change a question's type, keeping what still makes sense. */
  function setType(q, type) {
    const spec = TYPES[type];
    q.type = type;
    if (spec.fixed_options && q.options.length !== spec.fixed_options) {
      q.options = type === 'true_false'
        ? [blankOption(t('True'), true), blankOption(t('False'))]
        : [blankOption(t('Yes')), blankOption(t('No'))];
    }
    if (spec.options && !q.options.length) {
      q.options = spec.input === 'text' ? [blankOption()] : [blankOption(), blankOption(), blankOption()];
    }
    if (spec.scored && spec.input === 'choice' && !spec.multiple) {
      let seen = false;
      q.options.forEach(o => { if (o.correct && seen) o.correct = false; seen = seen || o.correct; });
    }
    if (type === 'scale') q.settings = Object.assign({ min: 1, max: 10 }, q.settings);
    if (type === 'word_cloud' && !q.settings.entries) q.settings.entries = 3;
  }
  const blankSection = (n) => keyed({ id: null, title: t('Section {n}', { n }), description: '', image: '', questions: [blankQuestion()] });

  // ---- saving --------------------------------------------------------------
  let dirty = false, saving = false, saveTimer = null, lastProblems = [];

  function setStatus(text, cls) {
    statusEl.textContent = text;
    statusEl.className = 'save-status' + (cls ? ' ' + cls : '');
  }

  function changed() {
    dirty = true;
    setStatus(t('Unsaved changes'), 'dirty');
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 1500);
  }

  function payload() {
    const strip = (o, fields) => {
      const out = { id: o.id, tmp: o.id ? undefined : o._k };
      fields.forEach(f => { out[f] = o[f]; });
      return out;
    };
    return {
      title: state.title, description: state.description, language: state.language, kind: state.kind,
      default_time_limit: state.default_time_limit,
      sections: state.sections.map(s => Object.assign(strip(s, ['title', 'description', 'image']), {
        questions: s.questions.map(q => Object.assign(strip(q, ['type', 'text', 'image', 'time_limit', 'points', 'settings']), {
          options: q.options.map(o => strip(o, ['text', 'correct'])),
        })),
      })),
    };
  }

  async function save() {
    clearTimeout(saveTimer);
    if (saving) { saveTimer = setTimeout(save, 500); return; }
    if (!dirty) return;
    saving = true;
    dirty = false;
    setStatus(t('Saving…'));
    try {
      const res = await api('PUT', `/api/quiz/${quizId}`, payload());
      for (const [tmp, id] of Object.entries(res.id_map || {})) {
        const obj = byKey.get(tmp);
        if (obj) obj.id = id;
      }
      lastProblems = res.problems || [];
      showProblems();
      if (!dirty) setStatus(t('All changes saved'));
    } catch (e) {
      dirty = true;
      setStatus(t('Not saved: {error}', { error: e.message }), 'error');
      if (e.status !== 409 && e.status !== 400) saveTimer = setTimeout(save, 5000);
    } finally {
      saving = false;
    }
  }

  function showProblems() {
    document.querySelectorAll('.question-card.has-problem').forEach(n => n.classList.remove('has-problem'));
    if (!lastProblems.length) { problemsEl.classList.add('hidden'); return; }
    problemsEl.classList.remove('hidden');
    const n = lastProblems.length;
    problemsEl.replaceChildren(
      el('summary', {}, '⚠ ' + tn('{n} problem to fix before hosting', '{n} problems to fix before hosting', n)),
      el('ul', {}, lastProblems.slice(0, 30).map(p => el('li', {}, p.text))),
      el('div', {}, n > 30 ? t('…and {n} more.', { n: n - 30 }) : ''),
    );
    for (const p of lastProblems) {
      if (p.section === null || p.question === null) continue;
      const s = state.sections[p.section];
      const q = s && s.questions[p.question];
      const node = q && root.querySelector(`.question-card[data-k="${q._k}"]`);
      if (node) node.classList.add('has-problem');
    }
  }

  saveBtn.addEventListener('click', () => { dirty = true; save(); });
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key === 's') { e.preventDefault(); dirty = true; save(); }
  });
  window.addEventListener('beforeunload', e => { if (dirty || saving) { e.preventDefault(); e.returnValue = ''; } });

  // ---- inputs ----------------------------------------------------------------
  function textInput(obj, field, attrs) {
    return el(attrs && attrs.multiline ? 'textarea' : 'input', Object.assign({
      type: attrs && attrs.multiline ? undefined : 'text',
      value: obj[field] || '',
      oninput: e => { obj[field] = e.target.value; changed(); },
    }, attrs || {}, { multiline: undefined }));
  }

  function numberInput(obj, field, attrs) {
    const decimal = attrs && attrs.decimal;
    return el('input', Object.assign({
      type: 'number', inputmode: decimal ? 'decimal' : 'numeric', step: decimal ? 'any' : undefined,
      value: obj[field] === null || obj[field] === undefined ? '' : obj[field],
      oninput: e => {
        const v = e.target.value.trim();
        obj[field] = v === '' ? null : (decimal ? parseFloat(v) : parseInt(v, 10));
        if (attrs && attrs.onchanged) attrs.onchanged();
        changed();
      },
    }, attrs || {}, { decimal: undefined, onchanged: undefined }));
  }

  function imageField(obj, label) {
    const preview = el('div', { class: 'image-preview' });
    let timer;
    async function lookup() {
      const v = (obj.image || '').trim();
      if (!v) { preview.replaceChildren(); return; }
      preview.textContent = t('Looking up…');
      try {
        const res = await api('GET', '/api/commons?file=' + encodeURIComponent(v));
        if (res.image) {
          preview.replaceChildren(el('a', { href: res.image.page, target: '_blank', rel: 'noopener', title: res.image.file },
            el('img', { src: res.image.thumb, alt: '', referrerpolicy: 'no-referrer' })));
        } else {
          preview.textContent = t('Not found on Commons');
        }
      } catch (e) { preview.textContent = t('Lookup failed'); }
    }
    const input = el('input', {
      type: 'text', value: obj.image || '', placeholder: t('File:Example.jpg or Commons URL'),
      oninput: e => { obj.image = e.target.value; changed(); clearTimeout(timer); timer = setTimeout(lookup, 600); },
    });
    if (obj.image) setTimeout(lookup, 0);
    return el('div', { class: 'image-field' },
      el('label', { class: 'grow' }, label, input,
        el('span', { class: 'muted small' }, t('Images come from Wikimedia Commons; attribution is shown automatically.'))),
      preview);
  }

  // ---- quiz language -------------------------------------------------------------
  const LANGS = JSON.parse(document.getElementById('quiz-languages').textContent); // [code, name, translated]

  function languageField() {
    const hint = el('span', { class: 'muted small' });
    const update = () => {
      const lang = LANGS.find(l => l[0] === state.language);
      hint.textContent = lang && lang[2]
        ? t('Players and the projector screen see WikiQuiz in this language.')
        : t('WikiQuiz is not translated into this language yet, so players see it in English.');
    };
    const option = ([code, name]) => el('option', { value: code, selected: code === state.language, lang: code }, name);
    const select = el('select', {
      onchange: e => { state.language = e.target.value; update(); changed(); },
    },
      el('optgroup', { label: t('WikiQuiz is translated') }, LANGS.filter(l => l[2]).map(option)),
      el('optgroup', { label: t('Other languages (WikiQuiz in English)') }, LANGS.filter(l => !l[2]).map(option)));
    update();
    return el('label', {}, t('Quiz language'), select, hint);
  }

  // ---- rendering -------------------------------------------------------------
  function render() {
    let qn = 0;
    const meta = el('section', { class: 'card quiz-meta' },
      el('label', {}, isPoll ? t('Poll title') : t('Quiz title'), textInput(state, 'title', { maxlength: 255, placeholder: t('e.g. {example}', { example: 'Wiki Loves Trivia 2026' }) })),
      el('label', {}, t('Description (optional)'), textInput(state, 'description', { multiline: true, rows: 2 })),
      el('div', { class: 'grid-2' },
        languageField(),
        el('label', {}, t('Default time per question (seconds)'),
          numberInput(state, 'default_time_limit', { min: 0, max: 600, placeholder: isPoll ? '0' : '20' }),
          el('span', { class: 'muted small' }, t('0 = no time limit: answering stays open until you close it.')))),
      isPoll ? el('p', { class: 'muted small', style: 'margin:0' },
        t('This is a poll: answers are anonymous, nobody scores points, and the results appear live on the screen.')) : null);

    // Polls have no sections to speak of (no section intros or leaderboards): one plain list.
    const flat = isPoll && state.sections.length === 1;
    const sectionsBox = el('div', { id: 'sections' }, state.sections.map((s, si) => {
      const qlist = el('div', { class: 'question-list', dataset: { k: s._k } }, s.questions.map((q, qi) => {
        qn += 1;
        return renderQuestion(s, q, qn);
      }));
      if (flat) {
        return el('section', { class: 'card section-card flat', dataset: { k: s._k } }, qlist,
          el('button', {
            class: 'btn btn-small', type: 'button',
            onclick: () => { s.questions.push(blankQuestion()); changed(); render(); focusLast(s); },
          }, '+ ' + t('Add question')));
      }
      return el('section', { class: 'card section-card', dataset: { k: s._k } },
        el('div', { class: 'section-head' },
          el('span', { class: 'drag section-drag', title: t('Drag to reorder'), 'aria-hidden': 'true' }, '⠿'),
          el('label', { class: 'grow' }, t('Section {n} title', { n: si + 1 }), textInput(s, 'title', { maxlength: 255 })),
          el('button', {
            class: 'icon-btn', type: 'button', title: t('Delete section'), 'aria-label': t('Delete section'),
            onclick: () => {
              if (s.questions.length && !confirm(tn('Delete section “{title}” and its {n} question?', 'Delete section “{title}” and its {n} questions?', s.questions.length, { title: s.title || si + 1 }))) return;
              state.sections.splice(si, 1); changed(); render();
            },
          }, '🗑')),
        el('details', { class: 'more', open: !!(s.description || s.image) || undefined },
          el('summary', {}, t('Section description & image')),
          el('div', { class: 'stack' },
            el('label', {}, t('Description'), textInput(s, 'description', { multiline: true, rows: 2 })),
            imageField(s, t('Section image')))),
        qlist,
        el('button', {
          class: 'btn btn-small', type: 'button',
          onclick: () => { s.questions.push(blankQuestion()); changed(); render(); focusLast(s); },
        }, '+ ' + t('Add question')));
    }));

    const addSection = el('button', {
      class: 'btn', type: 'button',
      onclick: () => { state.sections.push(blankSection(state.sections.length + 1)); changed(); render(); },
    }, '+ ' + t('Add section'));

    root.replaceChildren(...[meta, sectionsBox, flat ? null : addSection].filter(Boolean));
    setupSortables();
    showProblems();
  }

  function focusLast(section) {
    const q = section.questions[section.questions.length - 1];
    const node = q && root.querySelector(`.question-card[data-k="${q._k}"] textarea`);
    if (node) node.focus();
  }

  function typeSelect(q) {
    const option = type => el('option', { value: type, selected: type === q.type }, TYPE_LABELS[type] || type);
    const types = Object.keys(TYPES);
    const quiz = types.filter(k => TYPES[k].scored), poll = types.filter(k => !TYPES[k].scored);
    return el('select', {
      class: 'type-select', 'aria-label': t('Question type'), title: t('Question type'),
      onchange: e => { setType(q, e.target.value); changed(); render(); },
    }, isPoll
      ? poll.map(option)
      : [el('optgroup', { label: t('Quiz questions (scored)') }, quiz.map(option)),
        el('optgroup', { label: t('Opinion questions (no points)') }, poll.map(option))]);
  }

  function optionRows(q) {
    const spec = TYPES[q.type];
    const radioName = 'correct-' + q._k;
    const scoredChoice = spec.scored && spec.input === 'choice';
    const placeholder = oi => spec.input === 'text' ? t('Accepted answer')
      : spec.input === 'order' ? t('Item {n}', { n: oi + 1 }) : t('Answer {letter}', { letter: WQ.LETTERS[oi] });
    const marker = (o, oi) => {
      if (scoredChoice && spec.multiple) {
        return el('input', {
          type: 'checkbox', checked: o.correct, title: t('Correct answer'), 'aria-label': t('Mark answer {n} as correct', { n: oi + 1 }),
          onchange: e => { o.correct = e.target.checked; changed(); render(); },
        });
      }
      if (scoredChoice) {
        return el('input', {
          type: 'radio', name: radioName, checked: o.correct, title: t('Correct answer'),
          'aria-label': t('Mark answer {n} as correct', { n: oi + 1 }),
          onchange: () => { q.options.forEach(x => { x.correct = x === o; }); changed(); render(); },
        });
      }
      return el('span', { class: 'option-mark' }, spec.input === 'order' ? (oi + 1) + '.' : spec.input === 'text' ? '✓' : WQ.LETTERS[oi]);
    };
    return el('div', { class: 'options' }, q.options.map((o, oi) =>
      el('div', { class: 'option-row' + (scoredChoice && o.correct ? ' correct' : ''), dataset: { k: o._k } },
        el('span', { class: 'drag option-drag', title: t('Drag to reorder'), 'aria-hidden': 'true' }, '⠿'),
        marker(o, oi),
        textInput(o, 'text', { maxlength: 500, placeholder: placeholder(oi), 'aria-label': placeholder(oi) }),
        spec.fixed_options ? null : el('button', {
          class: 'icon-btn', type: 'button', title: t('Remove answer'), 'aria-label': t('Remove answer {letter}', { letter: WQ.LETTERS[oi] }),
          onclick: () => { q.options.splice(oi, 1); changed(); render(); },
        }, '✕'))));
  }

  /* Hint and type-specific fields under the question text. */
  function typeFields(q) {
    const spec = TYPES[q.type];
    const st = q.settings;
    const hint = text => el('p', { class: 'muted small type-hint' }, text);
    const parts = [];
    const field = (label, input, cls) => el('label', { class: cls }, label, input);
    // How many answers one person may send (one at a time); empty means no limit.
    const entriesField = () => el('div', { class: 'question-settings' },
      field(t('Answers per person'), numberInput(st, 'entries', { min: 1, max: 100, placeholder: t('No limit') }), 'entries-field'),
      hint(t('Leave empty for no limit.')));
    switch (q.type) {
      case 'multi_select': parts.push(hint(t('Players pick every answer they think is right; they score only if they pick exactly the right ones.'))); break;
      case 'type_answer': parts.push(hint(t('Players type their answer. Case, accents and punctuation are ignored. Add other spellings as extra accepted answers.'))); break;
      case 'ordering': parts.push(hint(t('Enter the items in the right order; players see them shuffled. Points are shared out by how many items are in the right place.'))); break;
      case 'ranking': parts.push(hint(t('Participants put the items in their own order; the screen shows the average ranking.'))); break;
      case 'poll_choice':
        parts.push(el('label', { class: 'radio' },
          el('input', { type: 'checkbox', checked: !!st.multiple, onchange: e => { st.multiple = e.target.checked; changed(); } }),
          t('Participants can pick several answers')));
        break;
      case 'word_cloud':
        parts.push(hint(t('Short answers appear as a word cloud; words given more often are bigger.')), entriesField());
        break;
      case 'open_text':
        parts.push(hint(t('Longer answers appear on the screen as a list of cards, newest first.')), entriesField());
        break;
      case 'scale':
        parts.push(el('div', { class: 'question-settings' },
          field(t('Lowest value'), numberInput(st, 'min', { min: -1000, max: 1000, placeholder: '1' })),
          field(t('Highest value'), numberInput(st, 'max', { min: -1000, max: 1000, placeholder: '10' })),
          field(t('Label for the lowest value'), textInput(st, 'min_label', { maxlength: 60, placeholder: t('e.g. {example}', { example: t('Not at all') }) })),
          field(t('Label for the highest value'), textInput(st, 'max_label', { maxlength: 60, placeholder: t('e.g. {example}', { example: t('Completely') }) }))));
        break;
      case 'number_guess':
        parts.push(hint(t('Full points within the tolerance, fewer points up to three times as far, nothing beyond.')),
          el('div', { class: 'question-settings' },
            field(t('Correct number'), numberInput(st, 'answer', { decimal: true })),
            field(t('Tolerance (±)'), numberInput(st, 'tolerance', { decimal: true, min: 0, placeholder: '0' })),
            field(t('Unit (optional)'), textInput(st, 'unit', { maxlength: 20, placeholder: t('e.g. {example}', { example: 'km' }) }))));
        break;
      case 'number':
        parts.push(hint(t('Participants enter a number; the screen shows the spread, average and median.')),
          el('div', { class: 'question-settings' },
            field(t('Unit (optional)'), textInput(st, 'unit', { maxlength: 20, placeholder: t('e.g. {example}', { example: 'km' }) }))));
        break;
      case 'map_pin': {
        const latIn = numberInput(st, 'lat', { decimal: true, min: -90, max: 90, onchanged: () => map.setTarget(target()) });
        const lonIn = numberInput(st, 'lon', { decimal: true, min: -180, max: 180, onchanged: () => map.setTarget(target()) });
        const target = () => ({ lat: st.lat, lon: st.lon, radius_km: st.radius_km || 500 });
        const map = WQ.map.create({
          zoom: true, target: target(),
          onPick: (lat, lon) => {
            st.lat = lat; st.lon = lon; latIn.value = lat; lonIn.value = lon;
            map.setPin(null); map.setTarget(target()); changed();
          },
        });
        parts.push(hint(t('Click the map to set the right place. Full points within the radius, fewer points up to three times as far.')),
          map.node,
          el('div', { class: 'question-settings' },
            field(t('Latitude'), latIn), field(t('Longitude'), lonIn),
            field(t('Radius (km)'), numberInput(st, 'radius_km', { min: 1, max: 20000, placeholder: '500', onchanged: () => map.setTarget(target()) }))));
        break;
      }
      case 'map': parts.push(hint(t('Participants place a pin on a world map; the screen shows all the pins.'))); break;
    }
    if (spec.options) {
      parts.push(optionRows(q));
      if (!spec.fixed_options && q.options.length < MAX_OPTIONS) {
        parts.push(el('button', {
          class: 'btn btn-small', type: 'button', style: 'margin-top:6px',
          onclick: () => { q.options.push(blankOption('', spec.input === 'text')); changed(); render(); },
        }, '+ ' + (spec.input === 'text' ? t('Add accepted answer') : spec.input === 'order' ? t('Add item') : t('Add answer'))));
      }
    }
    return parts;
  }

  function renderQuestion(section, q, number) {
    const spec = TYPES[q.type] || TYPES.single_choice;
    const scored = spec.scored && !isPoll;
    return el('div', { class: 'question-card', dataset: { k: q._k } },
      el('div', { class: 'question-head' },
        el('span', { class: 'drag question-drag', title: t('Drag to reorder (also between sections)'), 'aria-hidden': 'true' }, '⠿'),
        el('span', { class: 'qnum' }, 'Q' + number),
        el('label', { class: 'grow' }, el('span', { class: 'sr-only' }, t('Question {n}', { n: number })),
          textInput(q, 'text', { multiline: true, rows: 2, placeholder: t('Question text') })),
        el('button', {
          class: 'icon-btn', type: 'button', title: t('Duplicate question'), 'aria-label': t('Duplicate question'),
          onclick: () => {
            const copy = keyed(Object.assign({}, q, {
              id: null, _k: null, settings: Object.assign({}, q.settings),
              options: q.options.map(o => keyed(Object.assign({}, o, { id: null, _k: null }))),
            }));
            section.questions.splice(section.questions.indexOf(q) + 1, 0, copy); changed(); render();
          },
        }, '⧉'),
        el('button', {
          class: 'icon-btn', type: 'button', title: t('Delete question'), 'aria-label': t('Delete question'),
          onclick: () => { section.questions.splice(section.questions.indexOf(q), 1); changed(); render(); },
        }, '🗑')),
      el('div', { class: 'type-row' }, typeSelect(q), !spec.scored && !isPoll ? el('span', { class: 'muted small' }, t('no points')) : null),
      typeFields(q),
      el('details', { class: 'more', open: !!(q.image || q.time_limit !== null || (scored && q.points !== 1000 && q.points !== null)) || undefined },
        el('summary', {}, scored ? t('Image, time & points') : t('Image & time')),
        el('div', { class: 'stack' },
          imageField(q, t('Question image')),
          el('div', { class: 'question-settings' },
            el('label', {}, t('Time limit (s)'), numberInput(q, 'time_limit', { min: 0, max: 600, placeholder: t('default ({n})', { n: state.default_time_limit === null || state.default_time_limit === undefined ? 20 : state.default_time_limit }) })),
            scored ? el('label', {}, t('Points'), numberInput(q, 'points', { min: 0, max: 100000, placeholder: '1000' })) : null))));
  }

  // ---- drag & drop -----------------------------------------------------------
  let sortables = [];
  function setupSortables() {
    sortables.forEach(s => s.destroy());
    sortables = [];
    if (!window.Sortable) return;
    const opts = { animation: 150, ghostClass: 'dragging' };
    sortables.push(Sortable.create(document.getElementById('sections'), Object.assign({}, opts, {
      handle: '.section-drag', draggable: '.section-card', onEnd: syncFromDom,
    })));
    root.querySelectorAll('.question-list').forEach(list => {
      sortables.push(Sortable.create(list, Object.assign({}, opts, {
        group: 'questions', handle: '.question-drag', draggable: '.question-card', onEnd: syncFromDom,
      })));
    });
    root.querySelectorAll('.options').forEach(list => {
      sortables.push(Sortable.create(list, Object.assign({}, opts, {
        handle: '.option-drag', draggable: '.option-row', onEnd: syncFromDom,
      })));
    });
  }

  function syncFromDom() {
    state.sections = [...document.querySelectorAll('#sections > .section-card')].map(sn => {
      const s = byKey.get(sn.dataset.k);
      s.questions = [...sn.querySelectorAll(':scope > .question-list > .question-card')].map(qn => {
        const q = byKey.get(qn.dataset.k);
        q.options = [...qn.querySelectorAll(':scope > .options > .option-row')].map(on => byKey.get(on.dataset.k));
        return q;
      });
      return s;
    });
    changed();
    render();
  }

  render();
  // Show current problems on load.
  api('GET', `/api/quiz/${quizId}`).then(res => { lastProblems = res.problems || []; showProblems(); }).catch(() => {});
})();
