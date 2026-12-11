/* global Hls */
const logEl = document.getElementById('log');
const vid = document.getElementById('video');

function log(msg) {
  const ts = new Date().toISOString();
  logEl.textContent += `[${ts}] ${msg}\n`;
  logEl.scrollTop = logEl.scrollHeight;
}

async function startAndPlay() {
  const id = document.getElementById('streamId').value.trim();
  const tmpl = document.getElementById('tmpl').value.trim();

  const url = `/tv/live/hls/${encodeURIComponent(id)}?tmpl=${encodeURIComponent(tmpl)}`;
  log(`Starting restream: ${url}`);

  const res = await fetch(url, { cache: 'no-store' });
  const json = await res.json();

  if (!json.ok) {
    log(`ERROR: ${json.message || 'start failed'}`);
    return;
  }

  const playlist = json.playlistURL;
  log(`Playlist: ${playlist}`);
  playHls(playlist);
}

function playHls(playlistUrl) {
  if (vid.canPlayType('application/vnd.apple.mpegurl')) {
    vid.src = playlistUrl;
    vid.play().catch(err => log(`play() error: ${err}`));
    return;
  }

  if (!window.Hls) {
    log('ERROR: hls.js not loaded');
    return;
  }

  if (!Hls.isSupported()) {
    log('ERROR: HLS not supported in this browser');
    return;
  }

  const hls = new Hls({ lowLatencyMode: true, backBufferLength: 30 });
  hls.on(Hls.Events.ERROR, (_, data) => {
    log(`hls.js error: ${data.type} - ${data.details} fatal=${data.fatal}`);
  });

  hls.loadSource(playlistUrl);
  hls.attachMedia(vid);
  hls.on(Hls.Events.MANIFEST_PARSED, () => {
    vid.play().catch(err => log(`play() error: ${err}`));
  });
}

async function stop() {
  vid.pause();
  vid.removeAttribute('src');
  vid.load();
  log('Stopped local playback (server restream may still be running).');
}

document.getElementById('btnStart').addEventListener('click', () => startAndPlay().catch(e => log(`ERROR: ${e}`)));
document.getElementById('btnStop').addEventListener('click', () => stop().catch(e => log(`ERROR: ${e}`)));
