/* Quiet background music for the host (projector) screen.
 *
 * Tracks are freely licensed files on Wikimedia Commons, streamed from
 * upload.wikimedia.org (a Wikimedia domain, so fine under the Toolforge
 * privacy policy). Attribution for the playing track is shown on screen.
 */
(function () {
  'use strict';
  const { el, t } = WQ;

  const UPLOAD = 'https://upload.wikimedia.org/wikipedia/commons/';
  const ARTIST = 'Kevin MacLeod (incompetech.com)';
  const LICENSE = 'CC BY 3.0';
  const TRACKS = [
    ['Thinking Music', 'a/a2/Thinking_Music_(ISRC_USUAN1600060).mp3'],
    ['Lobby Time', 'e/e9/Lobby_Time_(ISRC_USUAN1600054).mp3'],
    ['Bossa Antigua', '6/60/Bossa_Antigua_(ISRC_USUAN1700069).mp3'],
    ['Easy Lemon', '0/0c/Easy_Lemon_(ISRC_USUAN1200076).mp3'],
    ['Local Forecast – Elevator', '9/9f/Local_Forecast_-_Elevator_(ISRC_USUAN1300012).mp3'],
    ['Daily Beetle', 'c/c0/Daily_Beetle_(ISRC_USUAN1500025).mp3'],
  ].map(([title, path]) => {
    const file = path.split('/').pop();
    return {
      title,
      src: UPLOAD + path.split('/').map(encodeURIComponent).join('/'),
      page: 'https://commons.wikimedia.org/wiki/File:' + encodeURIComponent(file),
    };
  });

  const KEY = 'wikiquiz.music';
  function load() {
    try { return Object.assign({ on: true, volume: 0.25 }, JSON.parse(localStorage.getItem(KEY) || '{}')); }
    catch (e) { return { on: true, volume: 0.25 }; }
  }
  function save(prefs) {
    try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch (e) { /* private mode */ }
  }

  /* Wire up the player. toggleBtn: on/off button; volumeInput: range 0..1; creditEl: attribution line. */
  function init(toggleBtn, volumeInput, creditEl) {
    const prefs = load();
    const audio = new Audio();
    audio.preload = 'auto';
    let idx = Math.floor(Math.random() * TRACKS.length);
    let ducked = false;
    let fadeTimer = null;
    let failures = 0;

    const targetVolume = () => prefs.volume * (ducked ? 0.5 : 1);

    function fadeTo(vol, ms, then) {
      clearInterval(fadeTimer);
      const from = audio.volume, steps = Math.max(1, Math.round(ms / 50));
      let i = 0;
      fadeTimer = setInterval(() => {
        i++;
        audio.volume = Math.min(1, Math.max(0, from + (vol - from) * i / steps));
        if (i >= steps) { clearInterval(fadeTimer); if (then) then(); }
      }, 50);
    }

    function showCredit() {
      const track = TRACKS[idx];
      creditEl.replaceChildren(prefs.on ? el('span', {}, '♪ ',
        el('a', { href: track.page, target: '_blank', rel: 'noopener' }, `“${track.title}”`),
        ` · ${ARTIST} · ${LICENSE}`) : '');
      creditEl.title = prefs.on
        ? t('“{title}” by {artist}, {license}, via Wikimedia Commons', { title: track.title, artist: ARTIST, license: LICENSE })
        : '';
    }

    function setTrack(i) {
      idx = (i + TRACKS.length) % TRACKS.length;
      audio.src = TRACKS[idx].src;
      showCredit();
    }

    let pending = false; // a play() call is in flight

    /* Try to start playback. Browsers only allow sound after the user has interacted
     * with the page, so a refusal just leaves the button saying "Start music" and we try
     * again on the next click or key press anywhere on the page. */
    function play() {
      if (!prefs.on || pending || !audio.paused) return;
      if (!audio.src) setTrack(idx);
      pending = true;
      audio.volume = 0;
      let p;
      try { p = audio.play(); } catch (e) { p = Promise.reject(e); }
      Promise.resolve(p).then(() => {
        pending = false;
        failures = 0;
        if (!prefs.on) { audio.pause(); return; } // switched off while starting
        fadeTo(targetVolume(), 1500);
      }, () => { pending = false; updateButton(); });
    }

    // Any interaction counts as permission to play; keep listening until it's playing.
    // The music button handles its own clicks: if pressing it already started the music,
    // its click would otherwise see "on" and switch it straight off again.
    for (const type of ['pointerdown', 'pointerup', 'click', 'keydown', 'keyup', 'touchend']) {
      document.addEventListener(type, e => {
        if (toggleBtn.contains(e.target)) return;
        if (prefs.on && audio.paused) play();
      }, true);
    }

    audio.addEventListener('ended', () => { setTrack(idx + 1); play(); });
    audio.addEventListener('error', () => {
      pending = false;
      if (!prefs.on || ++failures > TRACKS.length) return; // give up if nothing loads
      setTrack(idx + 1); play();
    });
    audio.addEventListener('playing', () => updateButton());
    audio.addEventListener('pause', () => updateButton());

    function updateButton() {
      const playing = !audio.paused;
      toggleBtn.setAttribute('aria-pressed', String(prefs.on && playing));
      if (!prefs.on) {
        toggleBtn.textContent = '♪ ' + t('Music off');
        toggleBtn.title = t('Turn background music on');
      } else if (playing) {
        toggleBtn.textContent = '♪ ' + t('Music on');
        toggleBtn.title = t('Turn background music off');
      } else {
        toggleBtn.textContent = '▶ ' + t('Start music');
        toggleBtn.title = t('The browser is waiting for a click before it plays sound');
      }
      volumeInput.hidden = !prefs.on;
    }

    toggleBtn.addEventListener('click', () => {
      // "Start music" (on but not yet allowed to play) just starts it; otherwise toggle.
      if (prefs.on && audio.paused) { play(); return; }
      prefs.on = !prefs.on;
      save(prefs);
      showCredit();
      if (prefs.on) play();
      else { clearInterval(fadeTimer); fadeTo(0, 400, () => audio.pause()); }
      updateButton();
    });

    volumeInput.value = prefs.volume;
    volumeInput.addEventListener('input', () => {
      prefs.volume = parseFloat(volumeInput.value) || 0;
      save(prefs);
      clearInterval(fadeTimer);
      audio.volume = targetVolume();
    });

    updateButton();
    showCredit();
    play();

    return {
      /* Quieter while a question is on screen, so people can think. */
      duck(on) {
        if (on === ducked) return;
        ducked = on;
        if (prefs.on && !audio.paused) fadeTo(targetVolume(), 800);
      },
    };
  }

  WQ.music = { init, TRACKS };
})();
