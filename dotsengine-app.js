// DotsEngine browser adapter: file loading, decoding, the analysis loop, playback and the Cast view.
// The engine is reached only through DotsEngine.discover and the entity Frame helpers.

const DISC = {
  sr: 22050,
  fft: 2048,
  hop: 512,
  gamma: 0.5,
  fmin: 40,
  fmax: 10000,
  binsPerOct: 12,
  hpss: true,
  hpssKernel: 17,
  kTonal: 24,
  kPerc: 8,
  iters: 40,
  tol: 1e-4,
  seed: 12345,
  mergeDist: 2.0,
  featureWeights: [1, 1, 1, 1, 1],
  minEnergyDb: -40,
  maxSources: 8,
  birthLevel: 0.1,
  minActiveMs: 300,
  onsetRatio: 1.5,
  onsetSlowTauMs: 200,
  onsetRefractoryMs: 80,
  rmsEps: 1e-9,
  dbRange: 50
};

const WINDOW_S = 8;
const FRAME_BUDGET_MS = 12;
const BAND_PALETTE = ['#ff6b6b', '#ffd166', '#06d6a0', '#4cc9f0', '#b388ff', '#f78fb3', '#90be6d', '#f9844a', '#577590', '#e5e5e5'];
const MSG_UNSUPPORTED = 'Could not play this file. Try MP3, WAV, OGG or M4A.';
const MSG_ANALYZE_FAIL = 'Could not analyze this file.';
const MSG_TOO_LONG = 'This song is too long to analyze here.';
const MSG_NONE = 'No distinct sources found. Use dotsengine.html for Band mode.';
const MSG_CANCEL = 'Analysis cancelled.';

const dropZone = document.getElementById('dropZone');
const chooseBtn = document.getElementById('chooseBtn');
const fileInput = document.getElementById('fileInput');
const fileNameEl = document.getElementById('fileName');
const analyzeBtn = document.getElementById('analyzeBtn');
const cancelBtn = document.getElementById('cancelBtn');
const progressEl = document.getElementById('progress');
const progressText = document.getElementById('progressText');
const legendEl = document.getElementById('legend');
const statusEl = document.getElementById('status');
const canvas = document.getElementById('cast');
const ctx2d = canvas.getContext('2d');
const player = document.getElementById('player');
const playBtn = document.getElementById('playBtn');
const seekEl = document.getElementById('seek');
const timeLabelEl = document.getElementById('timeLabel');
const volumeEl = document.getElementById('volume');

let currentFile = null;
let currentUrl = null;
let analysis = null;
let busy = false;
let cast = null;
let castFrame = null;
let laneLevels = null;
let viewW = 0;
let viewH = 0;
let running = false;
let resizeTimer = 0;

function setStatus(text) {
  statusEl.textContent = text;
}

function refreshButtons() {
  analyzeBtn.disabled = !currentFile || busy;
  cancelBtn.disabled = !analysis || analysis.cancelled;
}

function setProgress(p, stage) {
  progressEl.value = p;
  progressText.textContent = stage + ' ' + Math.round(p * 100) + '%';
}

function resizeCanvas() {
  const dpr = window.devicePixelRatio || 1;
  viewW = canvas.clientWidth;
  viewH = canvas.clientHeight;
  canvas.width = Math.round(viewW * dpr);
  canvas.height = Math.round(viewH * dpr);
  ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx2d.font = '12px Inter, system-ui, sans-serif';
  ctx2d.textAlign = 'center';
}

// One lane per source. Each lane is a filled envelope of that source's level over the last WINDOW_S seconds.
function ensureLanes(n) {
  const cols = Math.max(2, Math.floor(viewW / 2));
  if (!laneLevels || laneLevels.length !== n || laneLevels[0].length !== cols) {
    laneLevels = [];
    for (let s = 0; s < n; s++) {
      laneLevels.push(new Float32Array(cols));
    }
  }
}

function drawCast() {
  ctx2d.fillStyle = '#0b0d12';
  ctx2d.fillRect(0, 0, viewW, viewH);
  if (!cast) return;
  const n = cast.sources.length;
  ensureLanes(n);
  const cols = laneLevels[0].length;
  const now = player.currentTime;
  for (let c = 0; c < cols; c++) {
    DotsEngine.fillEntityFrame(cast, now - WINDOW_S * (1 - c / (cols - 1)), castFrame);
    for (let s = 0; s < n; s++) {
      laneLevels[s][c] = castFrame.entities[s].level;
    }
  }
  DotsEngine.fillEntityFrame(cast, now, castFrame);
  const laneH = viewH / n;
  const half = laneH * 0.45;
  const stepX = viewW / (cols - 1);
  for (let s = 0; s < n; s++) {
    const cy = (s + 0.5) * laneH;
    const lv = laneLevels[s];
    ctx2d.beginPath();
    for (let c = 0; c < cols; c++) {
      const x = c * stepX;
      const y = cy - half * lv[c];
      if (c === 0) {
        ctx2d.moveTo(x, y);
      } else {
        ctx2d.lineTo(x, y);
      }
    }
    for (let c = cols - 1; c >= 0; c--) {
      ctx2d.lineTo(c * stepX, cy + half * lv[c]);
    }
    ctx2d.closePath();
    ctx2d.fillStyle = BAND_PALETTE[s % BAND_PALETTE.length];
    ctx2d.globalAlpha = 0.8;
    ctx2d.fill();
    ctx2d.globalAlpha = 1;
    if (castFrame.entities[s].onset) {
      ctx2d.fillStyle = '#ffffff';
      ctx2d.fillRect(viewW - 4, cy - half, 4, 2 * half);
    }
    ctx2d.textAlign = 'left';
    ctx2d.fillStyle = '#e6e8ee';
    ctx2d.fillText('#' + cast.sources[s].id + '  ~' + Math.round(cast.sources[s].features.centroidHz) + ' Hz', 8, s * laneH + 14);
    ctx2d.textAlign = 'center';
  }
}

function tick() {
  if (document.hidden) {
    running = false;
    return;
  }
  drawCast();
  requestAnimationFrame(tick);
}

function startLoop() {
  if (!running) {
    running = true;
    requestAnimationFrame(tick);
  }
}

function renderLegend() {
  legendEl.textContent = '';
  cast.sources.forEach(function (src, s) {
    const item = document.createElement('span');
    item.className = 'band';
    const swatch = document.createElement('span');
    swatch.className = 'swatch';
    swatch.style.background = BAND_PALETTE[s % BAND_PALETTE.length];
    item.appendChild(swatch);
    item.appendChild(document.createTextNode('#' + src.id + '  ~' + Math.round(src.features.centroidHz) + ' Hz'));
    legendEl.appendChild(item);
  });
}

// Resamples the song to DISC.sr mono with the browser's own decoder and resampler.
async function decodeToMono(file) {
  const bytes = await file.arrayBuffer();
  const decodeCtx = new (window.AudioContext || window.webkitAudioContext)();
  let decoded;
  try {
    decoded = await decodeCtx.decodeAudioData(bytes);
  } finally {
    decodeCtx.close();
  }
  const frames = Math.ceil(decoded.duration * DISC.sr);
  const off = new OfflineAudioContext(1, frames, DISC.sr);
  const src = off.createBufferSource();
  src.buffer = decoded;
  src.connect(off.destination);
  src.start();
  const rendered = await off.startRendering();
  return rendered.getChannelData(0);
}

function finishAnalysis(result, message) {
  analysis = null;
  busy = false;
  progressEl.value = 0;
  progressText.textContent = '';
  if (message) {
    setStatus(message);
    refreshButtons();
    return;
  }
  if (!result || result.sources.length === 0) {
    setStatus(MSG_NONE);
    refreshButtons();
    return;
  }
  cast = result;
  castFrame = DotsEngine.createEntityFrame(cast);
  laneLevels = null;
  renderLegend();
  setStatus('Found ' + cast.sources.length + ' sources. Press Play.');
  refreshButtons();
}

// Runs the engine in short slices so the page stays responsive. Cancel stops between slices.
function analysisStep() {
  if (!analysis) return;
  const began = performance.now();
  try {
    while (performance.now() - began < FRAME_BUDGET_MS) {
      if (analysis.cancelled) {
        analysis.it.return();
        finishAnalysis(null, MSG_CANCEL);
        return;
      }
      const r = analysis.it.next();
      if (r.done) {
        finishAnalysis(r.value, null);
        return;
      }
      setProgress(r.value.progress, r.value.stage);
    }
  } catch (err) {
    finishAnalysis(null, err instanceof RangeError ? MSG_TOO_LONG : MSG_ANALYZE_FAIL);
    return;
  }
  requestAnimationFrame(analysisStep);
}

async function startAnalysis() {
  if (!currentFile || busy) return;
  busy = true;
  setStatus('Decoding audio...');
  refreshButtons();
  let samples;
  try {
    samples = await decodeToMono(currentFile);
  } catch (err) {
    finishAnalysis(null, MSG_ANALYZE_FAIL);
    return;
  }
  analysis = { it: DotsEngine.discover(samples, DISC), cancelled: false };
  setStatus('Analyzing...');
  refreshButtons();
  analysisStep();
}

function loadFile(file) {
  if (!file) return;
  if (busy) {
    setStatus('Cancel the analysis first.');
    return;
  }
  currentFile = file;
  cast = null;
  castFrame = null;
  legendEl.textContent = '';
  if (currentUrl) URL.revokeObjectURL(currentUrl);
  currentUrl = URL.createObjectURL(file);
  player.src = currentUrl;
  fileNameEl.textContent = file.name;
  setStatus('Loaded. Press Analyze.');
  refreshButtons();
}

function formatTime(sec) {
  const s = isFinite(sec) && sec > 0 ? sec : 0;
  const m = Math.floor(s / 60);
  const r = Math.floor(s % 60);
  return m + ':' + (r < 10 ? '0' : '') + r;
}

function updateTime() {
  timeLabelEl.textContent = formatTime(player.currentTime) + ' / ' + formatTime(player.duration);
  if (document.activeElement !== seekEl) {
    seekEl.value = player.currentTime;
  }
}

async function togglePlay() {
  if (!currentUrl) {
    setStatus('Choose an audio file first.');
    return;
  }
  if (!player.paused) {
    player.pause();
    return;
  }
  try {
    await player.play();
  } catch (err) {
    if (err.name !== 'AbortError') setStatus(MSG_UNSUPPORTED);
  }
}

analyzeBtn.addEventListener('click', startAnalysis);
cancelBtn.addEventListener('click', function () {
  if (analysis) analysis.cancelled = true;
  refreshButtons();
});
playBtn.addEventListener('click', togglePlay);
chooseBtn.addEventListener('click', function () { fileInput.click(); });
fileInput.addEventListener('change', function () {
  loadFile(fileInput.files[0]);
  fileInput.value = '';
});

dropZone.addEventListener('dragover', function (e) {
  e.preventDefault();
  dropZone.classList.add('over');
});
dropZone.addEventListener('dragleave', function () {
  dropZone.classList.remove('over');
});
dropZone.addEventListener('drop', function (e) {
  e.preventDefault();
  dropZone.classList.remove('over');
  loadFile(e.dataTransfer.files[0]);
});
window.addEventListener('dragover', function (e) { e.preventDefault(); });
window.addEventListener('drop', function (e) { e.preventDefault(); });

player.addEventListener('loadedmetadata', function () {
  seekEl.max = isFinite(player.duration) ? player.duration : 0;
  updateTime();
});
player.addEventListener('error', function () {
  setStatus(MSG_UNSUPPORTED);
});
player.addEventListener('timeupdate', updateTime);
player.addEventListener('play', function () { playBtn.textContent = 'Pause'; });
player.addEventListener('pause', function () { playBtn.textContent = 'Play'; });
seekEl.addEventListener('input', function () {
  player.currentTime = Number(seekEl.value);
  updateTime();
});
volumeEl.addEventListener('input', function () {
  player.volume = Number(volumeEl.value);
});

window.addEventListener('resize', function () {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(resizeCanvas, 150);
});
document.addEventListener('visibilitychange', function () {
  if (!document.hidden) startLoop();
});

resizeCanvas();
setStatus('Choose an audio file to start.');
refreshButtons();
startLoop();
