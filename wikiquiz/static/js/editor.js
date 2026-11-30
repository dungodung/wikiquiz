/* Quiz editor: client-side state, rendered with plain DOM, saved as a whole via PUT /api/quiz/<id>. */
(function () {
  'use strict';
  const { el, api, commonsFigure } = window.WQ;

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

  const blankOption = () => keyed({ id: null, text: '', correct: false });
  const blankQuestion = () => keyed({
    id: null, type: 'single_choice', text: '', image: '', time_limit: null, points: 1000,
    options: [blankOption(), blankOption(), blankOption()],
  });
  const blankSection = (n) => keyed({ id: null, title: 'Section ' + n, description: '', image: '', questions: [blankQuestion()] });

  // ---- saving --------------------------------------------------------------
  let dirty = false, saving = false, saveTimer = null, lastProblems = [];

  function setStatus(text, cls) {
    statusEl.textContent = text;
    statusEl.className = 'save-status' + (cls ? ' ' + cls : '');
  }

  function changed() {
    dirty = true;
    setStatus('Unsaved changes', 'dirty');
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
      title: state.title, description: state.description, default_time_limit: state.default_time_limit,
      sections: state.sections.map(s => Object.assign(strip(s, ['title', 'description', 'image']), {
        questions: s.questions.map(q => Object.assign(strip(q, ['type', 'text', 'image', 'time_limit', 'points']), {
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
    setStatus('Saving…');
    try {
      const res = await api('PUT', `/api/quiz/${quizId}`, payload());
      for (const [tmp, id] of Object.entries(res.id_map || {})) {
        const obj = byKey.get(tmp);
        if (obj) obj.id = id;
      }
      lastProblems = res.problems || [];
      showProblems();
      if (!dirty) setStatus('All changes saved');
    } catch (e) {
      dirty = true;
      setStatus('Not saved: ' + e.message, 'error');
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
      el('summary', {}, `⚠ ${n} problem${n === 1 ? '' : 's'} to fix before hosting`),
      el('ul', {}, lastProblems.slice(0, 30).map(p => el('li', {}, p.text))),
      el('div', {}, n > 30 ? `…and ${n - 30} more.` : ''),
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
    return el('input', Object.assign({
      type: 'number', inputmode: 'numeric',
      value: obj[field] === null || obj[field] === undefined ? '' : obj[field],
      oninput: e => { const v = e.target.value.trim(); obj[field] = v === '' ? null : parseInt(v, 10); changed(); },
    }, attrs || {}));
  }

  function imageField(obj, label) {
    const preview = el('div', { class: 'image-preview' });
    let timer;
    async function lookup() {
      const v = (obj.image || '').trim();
      if (!v) { preview.replaceChildren(); return; }
      preview.textContent = 'Looking up…';
      try {
        const res = await api('GET', '/api/commons?file=' + encodeURIComponent(v));
        if (res.image) {
          preview.replaceChildren(el('a', { href: res.image.page, target: '_blank', rel: 'noopener', title: res.image.file },
            el('img', { src: res.image.thumb, alt: '', referrerpolicy: 'no-referrer' })));
        } else {
          preview.textContent = 'Not found on Commons';
        }
      } catch (e) { preview.textContent = 'Lookup failed'; }
    }
    const input = el('input', {
      type: 'text', value: obj.image || '', placeholder: 'File:Example.jpg or Commons URL',
      oninput: e => { obj.image = e.target.value; changed(); clearTimeout(timer); timer = setTimeout(lookup, 600); },
    });
    if (obj.image) setTimeout(lookup, 0);
    return el('div', { class: 'image-field' },
      el('label', { class: 'grow' }, label, input,
        el('span', { class: 'muted small' }, 'Images come from Wikimedia Commons; attribution is shown automatically.')),
      preview);
  }

  // ---- rendering -------------------------------------------------------------
  function render() {
    let qn = 0;
    const meta = el('section', { class: 'card quiz-meta' },
      el('label', {}, 'Quiz title', textInput(state, 'title', { maxlength: 255, placeholder: 'e.g. Wiki Loves Trivia 2026' })),
      el('label', {}, 'Description (optional)', textInput(state, 'description', { multiline: true, rows: 2 })),
      el('div', { class: 'grid-2' },
        el('label', {}, 'Default time per question (seconds)',
          numberInput(state, 'default_time_limit', { min: 5, max: 600, placeholder: '20' }))));

    const sectionsBox = el('div', { id: 'sections' }, state.sections.map((s, si) => {
      const qlist = el('div', { class: 'question-list', dataset: { k: s._k } }, s.questions.map((q, qi) => {
        qn += 1;
        return renderQuestion(s, q, qn);
      }));
      return el('section', { class: 'card section-card', dataset: { k: s._k } },
        el('div', { class: 'section-head' },
          el('span', { class: 'drag section-drag', title: 'Drag to reorder', 'aria-hidden': 'true' }, '⠿'),
          el('label', { class: 'grow' }, `Section ${si + 1} title`, textInput(s, 'title', { maxlength: 255 })),
          el('button', {
            class: 'icon-btn', type: 'button', title: 'Delete section', 'aria-label': 'Delete section',
            onclick: () => {
              if (s.questions.length && !confirm(`Delete section “${s.title || si + 1}” and its ${s.questions.length} question(s)?`)) return;
              state.sections.splice(si, 1); changed(); render();
            },
          }, '🗑')),
        el('details', { class: 'more', open: !!(s.description || s.image) || undefined },
          el('summary', {}, 'Section description & image'),
          el('div', { class: 'stack' },
            el('label', {}, 'Description', textInput(s, 'description', { multiline: true, rows: 2 })),
            imageField(s, 'Section image'))),
        qlist,
        el('button', {
          class: 'btn btn-small', type: 'button',
          onclick: () => { s.questions.push(blankQuestion()); changed(); render(); focusLast(s); },
        }, '+ Add question'));
    }));

    const addSection = el('button', {
      class: 'btn', type: 'button',
      onclick: () => { state.sections.push(blankSection(state.sections.length + 1)); changed(); render(); },
    }, '+ Add section');

    root.replaceChildren(meta, sectionsBox, addSection);
    setupSortables();
    showProblems();
  }

  function focusLast(section) {
    const q = section.questions[section.questions.length - 1];
    const node = q && root.querySelector(`.question-card[data-k="${q._k}"] textarea`);
    if (node) node.focus();
  }

  function renderQuestion(section, q, number) {
    const radioName = 'correct-' + q._k;
    const options = el('div', { class: 'options' }, q.options.map((o, oi) =>
      el('div', { class: 'option-row' + (o.correct ? ' correct' : ''), dataset: { k: o._k } },
        el('span', { class: 'drag option-drag', title: 'Drag to reorder', 'aria-hidden': 'true' }, '⠿'),
        el('input', {
          type: 'radio', name: radioName, checked: o.correct, title: 'Correct answer',
          'aria-label': `Mark answer ${oi + 1} as correct`,
          onchange: () => { q.options.forEach(x => { x.correct = x === o; }); changed(); render(); },
        }),
        textInput(o, 'text', { maxlength: 500, placeholder: `Answer ${WQ.LETTERS[oi]}`, 'aria-label': `Answer ${oi + 1}` }),
        el('button', {
          class: 'icon-btn', type: 'button', title: 'Remove answer', 'aria-label': `Remove answer ${oi + 1}`,
          onclick: () => { q.options.splice(oi, 1); changed(); render(); },
        }, '✕'))));

    return el('div', { class: 'question-card', dataset: { k: q._k } },
      el('div', { class: 'question-head' },
        el('span', { class: 'drag question-drag', title: 'Drag to reorder (also between sections)', 'aria-hidden': 'true' }, '⠿'),
        el('span', { class: 'qnum' }, 'Q' + number),
        el('label', { class: 'grow' }, el('span', { class: 'sr-only' }, `Question ${number}`),
          textInput(q, 'text', { multiline: true, rows: 2, placeholder: 'Question text' })),
        el('button', {
          class: 'icon-btn', type: 'button', title: 'Duplicate question', 'aria-label': 'Duplicate question',
          onclick: () => {
            const copy = keyed(Object.assign({}, q, { id: null, _k: null, options: q.options.map(o => keyed(Object.assign({}, o, { id: null, _k: null }))) }));
            section.questions.splice(section.questions.indexOf(q) + 1, 0, copy); changed(); render();
          },
        }, '⧉'),
        el('button', {
          class: 'icon-btn', type: 'button', title: 'Delete question', 'aria-label': 'Delete question',
          onclick: () => { section.questions.splice(section.questions.indexOf(q), 1); changed(); render(); },
        }, '🗑')),
      options,
      q.options.length < MAX_OPTIONS ? el('button', {
        class: 'btn btn-small', type: 'button', style: 'margin-top:6px',
        onclick: () => { q.options.push(blankOption()); changed(); render(); },
      }, '+ Add answer') : null,
      el('details', { class: 'more', open: !!(q.image || q.time_limit || (q.points !== 1000 && q.points !== null)) || undefined },
        el('summary', {}, 'Image, time & points'),
        el('div', { class: 'stack' },
          imageField(q, 'Question image'),
          el('div', { class: 'question-settings' },
            el('label', {}, 'Time limit (s)', numberInput(q, 'time_limit', { min: 5, max: 600, placeholder: `default (${state.default_time_limit || 20})` })),
            el('label', {}, 'Points', numberInput(q, 'points', { min: 0, max: 100000, placeholder: '1000' }))))));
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
