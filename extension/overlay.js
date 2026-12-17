(() => {
  if (globalThis.movieSubtitleOverlay) {
    globalThis.movieSubtitleOverlay.reportPlayback();
    return;
  }

  const host = document.createElement('div');
  host.translate = false;
  const shadow = host.attachShadow({ mode: 'closed' });
  const style = document.createElement('style');
  style.textContent = `
    :host { all: initial; position: fixed; z-index: 2147483647; pointer-events: none;
      inset: auto 5% 10% 5%; text-align: center; }
    .line { display: table; margin: .2em auto; padding: .17em .64em; border-radius: .25em;
      background: rgb(12 13 15 / 86%); color: #fff; white-space: pre-line;
      font: 500 clamp(15px, 2.4vw, 32px)/1.3 system-ui, sans-serif; overflow-wrap: anywhere; }
    .status { color: #ffe3a9; font-size: 14px; }
    .line[hidden] { display: none; }
  `;
  const lines = ['status', 'zh'].map(name => {
    const line = document.createElement('div');
    line.className = 'line ' + name;
    line.hidden = true;
    return line;
  });
  const [status, zh] = lines;
  shadow.append(style, ...lines);

  let statusTimer;
  let translated = 0;
  let primaryVideo;
  let paused = false;
  let pendingTranslation;

  function setLine(line, text = '') {
    if (line.textContent === text) return;
    line.textContent = text;
    line.hidden = !text;
  }

  function mount() {
    const fullscreen = document.fullscreenElement;
    const player = document.querySelector('#movie_player');
    if (!fullscreen && player?.querySelector('video')) {
      host.style.position = 'absolute';
      player.append(host);
      return;
    }
    host.style.position = 'fixed';
    (fullscreen && !(fullscreen instanceof HTMLVideoElement) ? fullscreen : document.documentElement).append(host);
  }

  function reportPlayback(event) {
    if (event && !(event.target instanceof HTMLVideoElement)) return;
    const youtubeVideo = document.querySelector('#movie_player video.html5-main-video');
    const videos = [...document.querySelectorAll('video')];
    const visibleArea = video => video.clientWidth * video.clientHeight;
    const largest = list => list.reduce((best, video) =>
      !best || visibleArea(video) > visibleArea(best) ? video : best, undefined);
    const video = youtubeVideo ?? largest(videos.filter(item => !item.paused && !item.ended))
      ?? (primaryVideo?.isConnected ? primaryVideo : largest(videos));
    if (event && event.target !== video) return;
    if (event?.type === 'pause' && video.ended) return;
    const changed = primaryVideo && primaryVideo !== video;
    primaryVideo = video;
    const state = event?.type ?? (video?.seeking ? 'seeking' : video?.paused ? 'pause' : 'playing');
    paused = state === 'pause' || state === 'seeking';
    if (state === 'seeking' || state === 'seeked' || changed) {
      clearCaptions();
    } else if (state === 'playing') {
      if (pendingTranslation) displayTranslation(pendingTranslation);
      pendingTranslation = undefined;
    }
    if (globalThis.movieSubtitleOverlay?.stopAhead) return;
    chrome.runtime.sendMessage({ target: 'playback', event: changed && state === 'playing' ? 'seeked' : state }).catch(() => {});
  }

  function clearCaptions() {

    translated = 0;
    pendingTranslation = undefined;
    setLine(zh);
  }

  function displayTranslation(event) {
    if (event.id < translated) return;
    if (paused) {
      pendingTranslation = event;
      return;
    }
    translated = event.id;
    setLine(zh, event.text);
  }

  document.addEventListener('fullscreenchange', mount);
  for (const event of ['playing', 'pause', 'seeking', 'seeked', 'ended', 'emptied']) {
    document.addEventListener(event, e => reportPlayback(e.type === 'seeked'
      ? { target: e.target, type: e.target.paused ? 'pause' : 'seeked' }
      : e.type === 'emptied' ? { target: e.target, type: 'pause' } : e), true);
  }
  chrome.runtime.onMessage.addListener(event => {
    if (event.type === 'reset' || event.type === 'clear') {
      clearCaptions();
      if (event.type === 'clear') {
        clearTimeout(statusTimer);
        setLine(status);
      }
    } else if (event.type === 'status') {
      clearTimeout(statusTimer);
      setLine(status, event.text);
      if (event.transient) statusTimer = setTimeout(() => setLine(status), 1800);
    } else if (event.type === 'translation') {
      displayTranslation(event);
    }
  });
  globalThis.movieSubtitleOverlay = {
    reportPlayback,
    caption: text => setLine(zh, text),
    status(text) {
      clearTimeout(statusTimer);
      setLine(status, text);
      if (text && !text.includes('正在预读')) statusTimer = setTimeout(() => setLine(status), 6000);
    },
  };
  mount();
  reportPlayback();
})();
