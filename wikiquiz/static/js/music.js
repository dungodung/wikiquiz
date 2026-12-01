/* Quiet background music for the host (projector) screen.
 *
 * Tracks are freely licensed files on Wikimedia Commons, streamed from
 * upload.wikimedia.org (a Wikimedia domain, so fine under the Toolforge
 * privacy policy). Attribution for the playing track is shown on screen.
 */
(function () {
  'use strict';
  const { el } = WQ;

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
      const t = TRACKS[idx];
      creditEl.replaceChildren(prefs.on ? el('span', {}, '♪ ',
        el('a', { href: t.page, target: '_blank', rel: 'noopener' }, `“${t.title}”`),
        ` by ${ARTIST}, ${LICENSE}`) : '');
    }

    function setTrack(i) {
      idx = (i + TRACKS.length) % TRACKS.length;
      audio.src = TRACKS[idx].src;
      showCredit();
    }

    function play() {
      if (!prefs.on) return;
      if (!audio.src) setTrack(idx);
      audio.volume = 0;
      audio.play().then(() => { failures = 0; fadeTo(targetVolume(), 1500); }).catch(err => {
        // Autoplay blocked until the quizmaster interacts with the page.
        if (err && err.name === 'NotAllowedError') waitForGesture();
      });
    }

    function waitForGesture() {
      const go = () => {
        document.removeEventListener('pointerdown', go, true);
        document.removeEventListener('keydown', go, true);
        play();
      };
      document.addEventListener('pointerdown', go, true);
      document.addEventListener('keydown', go, true);
    }

    audio.addEventListener('ended', () => { setTrack(idx + 1); play(); });
    audio.addEventListener('error', () => {
      if (!prefs.on || ++failures > TRACKS.length) return; // give up if nothing loads
      setTrack(idx + 1); play();
    });

    function updateButton() {
      toggleBtn.setAttribute('aria-pressed', String(prefs.on));
      toggleBtn.textContent = prefs.on ? '♪ Music on' : '♪ Music off';
      toggleBtn.title = prefs.on ? 'Turn background music off' : 'Turn background music on';
      volumeInput.hidden = !prefs.on;
    }

    toggleBtn.addEventListener('click', () => {
      prefs.on = !prefs.on;
      save(prefs);
      updateButton();
      showCredit();
      if (prefs.on) play();
      else fadeTo(0, 400, () => audio.pause());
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
