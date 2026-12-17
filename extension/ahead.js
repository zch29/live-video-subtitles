// Runs in Chrome's isolated content-script world. The page never receives a media URL.
(() => {
  const overlay = globalThis.movieSubtitleOverlay;
  if (overlay.stopAhead) {
    overlay.stopAhead();
    return;
  }
  const player = document.querySelector('#movie_player');
  const video = player?.querySelector('video.html5-main-video');
  const id = () => new URL(location.href).searchParams.get('v');
  const videoId = id();
  if (!video || !Number.isFinite(video.duration) || video.duration <= 0 ||
      video.ended || player.classList.contains('ad-showing') ||
      document.querySelector('.ytp-live-badge:not([disabled])')?.offsetWidth) {
    overlay.status('请等广告结束，打开已加载的 YouTube 点播视频后重试');
    return;
  }
  const port = chrome.runtime.connect({name: 'ahead'});
  let cues = [];
  let generation = 0;
  let until = video.currentTime;
  let complete = false;
  let failure = '';
  let holding = false;
  let resume = false;
  let timer;
  let stopped = false;
  let ready = false;
  let lastReport = -Infinity;
  let lastStatus = '';

  function status(text) {
    if (text !== lastStatus) {
      lastStatus = text;
      overlay.status(text);
    }
  }

  function release() {
    holding = false;
    if (resume && !video.ended && video.isConnected && id() === videoId) {
      video.play().catch(() => overlay.status('请点击播放继续'));
    }
    resume = false;
  }

  function stop(message = '') {
    if (stopped) return;
    stopped = true;
    clearInterval(timer);
    video.removeEventListener('seeking', seeking);
    video.removeEventListener('seeked', restart);
    window.removeEventListener('pagehide', stopOnLeave);
    delete overlay.stopAhead;
    port.disconnect();
    overlay.caption('');
    status(message);
    release();
  }

  function stopOnLeave() {
    resume = false;
    stop();
  }

  function hold() {
    holding = true;
    if (!video.paused) {
      resume = true;
      video.pause();
    }
    status('正在预读日语音轨并翻译…');
  }

  function seeking() {
    generation++;
    cues = [];
    complete = false;
    failure = '';
    until = video.currentTime;
    overlay.caption('');
    if (!video.ended) hold();
  }

  function restart() {
    if (video.ended || video.currentTime >= video.duration) return;
    seeking();
    if (!ready) return;
    port.postMessage({type: 'start', generation, videoId, duration: video.duration,
                      position: video.currentTime});
  }

  function tick() {
    if (stopped) return;
    if (id() !== videoId || !video.isConnected || player.classList.contains('ad-showing')) {
      stop('视频或广告已切换，正片开始后请重新开启字幕');
      return;
    }
    if (video.seeking || video.ended) {
      overlay.caption('');
      if (video.ended) stop();
      return;
    }
    const now = video.currentTime;
    if (failure && now >= until) {
      stop(failure);
      return;
    }
    if (ready && performance.now() - lastReport >= 500) {
      lastReport = performance.now();
      port.postMessage({type: 'position', generation, position: now});
    }
    if (!complete && !failure && now >= until - 0.15) hold();
    if (holding && (complete || failure || until - now >= 8)) {
      status('');
      release();
    }
    while (cues.length && cues[0].end <= now) cues.shift();
    overlay.caption(cues.length && cues[0].start <= now ? cues[0].text : '');
  }

  port.onDisconnect.addListener(() => stop('预读连接中断，请运行 start.cmd 后重试'));
  port.onMessage.addListener(event => {
    if (stopped) return;
    if (event.type === 'ready') {
      ready = true;
      if (!video.seeking) restart();
      timer = setInterval(tick, 50);
      return;
    }
    if (event.generation !== generation) return;
    if (event.type === 'failed') {
      // The failed segment may be well ahead of the current video position.
      failure = event.text;
      tick();
      return;
    }
    if (event.type === 'cue') cues.push(event);
    if (event.type === 'buffer' || event.type === 'complete') {
      until = event.until;
      complete = event.type === 'complete';
      tick();
    }
  });
  overlay.stopAhead = stop;
  window.addEventListener('pagehide', stopOnLeave);
  video.addEventListener('seeking', seeking);
  video.addEventListener('seeked', restart);
  hold();
})();
