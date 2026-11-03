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

// Visual tunables for the Cast view. Browser adapter only: the engine is untouched.
const VIS = {
  WAVE_CYCLES_MIN: 6,        // visible wave cycles across the window at WAVE_HZ_MIN
  WAVE_CYCLES_MAX: 22,       // visible wave cycles across the window at WAVE_HZ_MAX
  WAVE_HZ_MIN: 200,
  WAVE_HZ_MAX: 8000,
  WAVE_SAMPLE_PX: 3,         // horizontal spacing of wave sample points (CSS px)
  MIN_PTS_PER_CYCLE: 8,      // lower bound on samples per wave cycle at any width
  PULSE_TAU_MS: 150,         // onset pulse decay time constant
  PULSE_BOOST: 0.25,         // onset pulse amplitude boost (fraction)
  PULSE_BRIGHT: 0.6,         // onset pulse white overlay alpha at full pulse
  NORM_FLOOR: 0.15,          // lanes whose running peak is below this draw as a calm flat line
  NORM_POWER: 1.3,           // display curve exponent
  NORM_RELEASE_S: 2,         // running peak release time constant
  DPR_CAP: 2,
  CLOCK_RESYNC_S: 0.05,      // song clock snaps to the player when it drifts further than this
  CLOCK_NUDGE: 0.1,          // gentle correction per player time update when drift is small
  TAPER_FRAC: 0.03,          // wave fades to zero over this fraction of the width at each end
  LANE_HALF_FRAC: 0.4,       // wave half-height as a fraction of lane height
  LINE_MIN_PX: 1.5,
  LINE_MAX_PX: 3,
  GLOW_WIDTH_MULT: 2,
  GLOW_ALPHA: 0.15,
  CENTER_ALPHA: 0.1,
  BOTH_ENV_ALPHA: 0.35,      // envelope alpha under the wave in Both mode
  ROUGH_MIN: 0.1,            // wave roughness range, scaled by each source's flatness relative to the others
  ROUGH_MAX: 0.9,
  NOISE_LEN: 1024,
  NOISE_PER_CYCLE: 4,
  ONSET_SCAN_STEP_S: 0.01,   // onset scan step between two drawn frames
  ONSET_SCAN_MAX_S: 0.25,
  JUMP_RESET_S: 0.5,         // a time jump larger than this (a seek) clears the pulses
  DT_MAX_S: 0.1,
  SCOPE_CYCLES_MIN: 3,       // Scope mode: cycles shown across the width at WAVE_HZ_MIN
  SCOPE_CYCLES_MAX: 16,      // ... and at WAVE_HZ_MAX
  SCOPE_DRIFT_PER_HZ: 0.001, // pattern travel speed in cycles/second per Hz of the source's centroid (slowed down to be visible)
  SCOPE_DRIFT_MIN_HZ: 0.15,  // slowest travel speed, so low sources still visibly move
  SCOPE_DRIFT_MAX_HZ: 8,     // fastest travel speed, kept well below the frame rate to avoid strobing
  SCOPE_DIR: 1,              // 1 = pattern travels left to right, -1 = right to left
  SCOPE_ATTACK_MS: 25,       // live level smoothing
  SCOPE_RELEASE_MS: 140,
  SCOPE_HARMONIC: 0.12,      // second harmonic mixed into tonal waves so they are not pure sines
  SCOPE_JITTER_HZ: 2.5       // slow shimmer of the noise on rough sources
};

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
const viewModeEl = document.getElementById('viewMode');

let currentFile = null;
let currentUrl = null;
let analysis = null;
let busy = false;
let cast = null;
let castFrame = null;
let viewMode = 'scope';
let dirty = true;
let lastDrawnT = -1;
let lastFrameWall = 0;
let lastT = -1;
let clockMedia = 0;
let clockWall = 0;
let clockSeen = -1;
let clockStep = 0;
let lanesCast = null;
let envLevels = null;
let waveLevels = null;
let lanePeak = null;
let laneFade = null;
let lanePulse = null;
let laneNoise = null;
let laneCycles = null;
let lanePhase0 = null;
let laneRough = null;
let laneLine = null;
let laneLive = null;
let laneScopeCycles = null;
let laneDrift = null;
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
  const dpr = Math.min(window.devicePixelRatio || 1, VIS.DPR_CAP);
  viewW = canvas.clientWidth;
  viewH = canvas.clientHeight;
  canvas.width = Math.round(viewW * dpr);
  canvas.height = Math.round(viewH * dpr);
  ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx2d.font = '12px Inter, system-ui, sans-serif';
  ctx2d.textAlign = 'center';
  dirty = true;
}

// Smooth song clock. player.currentTime updates in coarse steps, so the view is driven by an estimate that
// advances with the wall clock between updates. It snaps to the player after a seek or a large drift and is
// frozen to the player while paused. `now` is the requestAnimationFrame timestamp.
function songTime(now) {
  const ct = player.currentTime;
  if (player.paused || player.seeking || player.ended) {
    clockMedia = ct;
    clockWall = now;
    clockSeen = ct;
    return ct;
  }
  if (ct !== clockSeen) {
    const step = ct - clockSeen;
    clockStep = clockSeen >= 0 && step > 0 && step < 0.5 ? step : clockStep;
    clockSeen = ct;
    const err = ct - (clockMedia + (now - clockWall) / 1000);
    // ct is never ahead of the true time but can lag it by one update step, so an estimate that is ahead
    // of ct by up to that step is normal. Snap only when it is clearly wrong.
    if (err > VIS.CLOCK_RESYNC_S || err < -Math.max(VIS.CLOCK_RESYNC_S, clockStep * 1.5)) {
      clockMedia = ct;
      clockWall = now;
    } else if (err > 0) {
      clockMedia += err * VIS.CLOCK_NUDGE;
    }
  }
  let t = clockMedia + (now - clockWall) / 1000;
  const d = player.duration;
  if (isFinite(d) && t > d) t = d;
  return t < 0 ? 0 : t;
}

function makeNoise(table, offset, len, seed) {
  let x = (Math.imul(seed, 2654435761) + 12345) >>> 0;
  if (x === 0) x = 1;
  for (let i = 0; i < len; i++) {
    x ^= x << 13; x >>>= 0;
    x ^= x >>> 17;
    x ^= x << 5; x >>>= 0;
    table[offset + i] = (x / 4294967295) * 2 - 1;
  }
}

function relativeRange(values) {
  let lo = Infinity;
  let hi = -Infinity;
  for (const v of values) {
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  return function (v) {
    return hi - lo > 1e-9 ? (v - lo) / (hi - lo) : 0.5;
  };
}

// Allocates everything the draw loop reuses. Rebuilt only for a new cast or a new canvas size.
function ensureLanes() {
  const n = cast.sources.length;
  const envCols = Math.max(2, Math.floor(viewW / 2));
  const waveCols = Math.max(Math.ceil(viewW / VIS.WAVE_SAMPLE_PX), VIS.WAVE_CYCLES_MAX * VIS.MIN_PTS_PER_CYCLE + 1);
  if (lanesCast === cast && envLevels && envLevels[0].length === envCols && waveLevels[0].length === waveCols) return;
  envLevels = [];
  waveLevels = [];
  for (let s = 0; s < n; s++) {
    envLevels.push(new Float32Array(envCols));
    waveLevels.push(new Float32Array(waveCols));
  }
  if (lanesCast !== cast) {
    lanesCast = cast;
    lanePeak = new Float32Array(n);
    laneFade = new Float32Array(n);
    lanePulse = new Float32Array(n);
    laneNoise = new Float32Array(n * VIS.NOISE_LEN);
    laneCycles = new Float32Array(n);
    lanePhase0 = new Float32Array(n);
    laneRough = new Float32Array(n);
    laneLine = new Float32Array(n);
    laneLive = new Float32Array(n);
    laneScopeCycles = new Float32Array(n);
    laneDrift = new Float32Array(n);
    const relFlat = relativeRange(cast.sources.map(function (src) { return src.features.flatness; }));
    const relSust = relativeRange(cast.sources.map(function (src) { return src.features.sustain; }));
    const logLo = Math.log(VIS.WAVE_HZ_MIN);
    const logHi = Math.log(VIS.WAVE_HZ_MAX);
    for (let s = 0; s < n; s++) {
      const src = cast.sources[s];
      const hz = Math.min(Math.max(src.features.centroidHz, VIS.WAVE_HZ_MIN), VIS.WAVE_HZ_MAX);
      const k = (Math.log(hz) - logLo) / (logHi - logLo);
      laneCycles[s] = VIS.WAVE_CYCLES_MIN + (VIS.WAVE_CYCLES_MAX - VIS.WAVE_CYCLES_MIN) * k;
      laneScopeCycles[s] = VIS.SCOPE_CYCLES_MIN + (VIS.SCOPE_CYCLES_MAX - VIS.SCOPE_CYCLES_MIN) * k;
      laneDrift[s] = Math.min(Math.max(src.features.centroidHz * VIS.SCOPE_DRIFT_PER_HZ, VIS.SCOPE_DRIFT_MIN_HZ), VIS.SCOPE_DRIFT_MAX_HZ);
      lanePhase0[s] = 2 * Math.PI * ((src.id * 0.6180339887) % 1);
      laneRough[s] = VIS.ROUGH_MIN + (VIS.ROUGH_MAX - VIS.ROUGH_MIN) * relFlat(src.features.flatness);
      laneLine[s] = VIS.LINE_MIN_PX + (VIS.LINE_MAX_PX - VIS.LINE_MIN_PX) * relSust(src.features.sustain);
      makeNoise(laneNoise, s * VIS.NOISE_LEN, VIS.NOISE_LEN, src.id);
    }
  }
}

// Fills grid[s][c] with each source's level at the song time shown in column c of the last WINDOW_S seconds.
function fillGrid(grid, t) {
  const n = grid.length;
  const cols = grid[0].length;
  for (let c = 0; c < cols; c++) {
    DotsEngine.fillEntityFrame(cast, t - WINDOW_S * (1 - c / (cols - 1)), castFrame);
    for (let s = 0; s < n; s++) {
      grid[s][c] = castFrame.entities[s].level;
    }
  }
}

// Onsets are one analysis frame long, so a slow frame could step over one. Scan the time since the last draw.
function scanOnsets(from, to) {
  for (let tt = from + VIS.ONSET_SCAN_STEP_S; tt < to; tt += VIS.ONSET_SCAN_STEP_S) {
    DotsEngine.fillEntityFrame(cast, tt, castFrame);
    for (let s = 0; s < castFrame.entities.length; s++) {
      if (castFrame.entities[s].onset) lanePulse[s] = 1;
    }
  }
}

// Display normalization (visual only). Running peak per lane: instant attack, slow release, frozen while paused.
function updatePeaks(grid, dt) {
  const release = 1 - Math.exp(-dt / VIS.NORM_RELEASE_S);
  const lo = VIS.NORM_FLOOR * 0.6;
  for (let s = 0; s < grid.length; s++) {
    const g = grid[s];
    let m = 0;
    for (let c = 0; c < g.length; c++) {
      if (g[c] > m) m = g[c];
    }
    if (m >= lanePeak[s]) {
      lanePeak[s] = m;
    } else if (dt > 0) {
      lanePeak[s] += (m - lanePeak[s]) * release;
    }
    let f = (lanePeak[s] - lo) / (VIS.NORM_FLOOR - lo);
    f = f < 0 ? 0 : (f > 1 ? 1 : f);
    laneFade[s] = f * f * (3 - 2 * f);
  }
}

function dispLevel(s, lv) {
  if (laneFade[s] <= 0) return 0;
  const pk = lanePeak[s] > VIS.NORM_FLOOR ? lanePeak[s] : VIS.NORM_FLOOR;
  let v = lv / pk;
  v = v < 0 ? 0 : (v > 1 ? 1 : v);
  return Math.pow(v, VIS.NORM_POWER) * laneFade[s];
}

// Envelope: a filled shape per lane. With normalize=false this is the original drawing.
function drawEnvelope(grid, laneH, half, normalize, alpha) {
  const n = grid.length;
  const cols = grid[0].length;
  const stepX = viewW / (cols - 1);
  for (let s = 0; s < n; s++) {
    const cy = (s + 0.5) * laneH;
    const lv = grid[s];
    ctx2d.beginPath();
    for (let c = 0; c < cols; c++) {
      const x = c * stepX;
      const y = cy - half * (normalize ? dispLevel(s, lv[c]) : lv[c]);
      if (c === 0) {
        ctx2d.moveTo(x, y);
      } else {
        ctx2d.lineTo(x, y);
      }
    }
    for (let c = cols - 1; c >= 0; c--) {
      ctx2d.lineTo(c * stepX, cy + half * (normalize ? dispLevel(s, lv[c]) : lv[c]));
    }
    ctx2d.closePath();
    ctx2d.fillStyle = BAND_PALETTE[s % BAND_PALETTE.length];
    ctx2d.globalAlpha = alpha;
    ctx2d.fill();
    if (lanePulse[s] > 0.02) {
      ctx2d.fillStyle = '#ffffff';
      ctx2d.globalAlpha = VIS.PULSE_BRIGHT * 0.6 * lanePulse[s] * alpha;
      ctx2d.fill();
    }
    ctx2d.globalAlpha = 1;
    // [HOLD H-001] The white onset bar at the right edge flickered because onsets last one analysis frame.
    // Replaced by the per-lane pulse (VIS.PULSE_*). Kept disabled; removal needs the owner's authorization.
    // if (castFrame.entities[s].onset) {
    //   ctx2d.fillStyle = '#ffffff';
    //   ctx2d.fillRect(viewW - 4, cy - half, 4, 2 * half);
    // }
    // [/HOLD H-001]
  }
}

// Wave: a scrolling oscilloscope-style line per lane. The phase depends only on song time, so the wave
// scrolls with the music, freezes on pause and lands in the right place after a seek.
function drawWaves(t, laneH) {
  const n = waveLevels.length;
  const cols = waveLevels[0].length;
  const half = laneH * VIS.LANE_HALF_FRAC;
  const twoPi = Math.PI * 2;
  const tp = VIS.TAPER_FRAC;
  const L = VIS.NOISE_LEN;
  const dur = cast.duration;
  ctx2d.lineJoin = 'round';
  ctx2d.lineCap = 'round';
  for (let s = 0; s < n; s++) {
    const color = BAND_PALETTE[s % BAND_PALETTE.length];
    const cy = (s + 0.5) * laneH;
    const lv = waveLevels[s];
    const fHz = laneCycles[s] / WINDOW_S;
    const nHz = fHz * VIS.NOISE_PER_CYCLE;
    const rough = laneRough[s];
    const ph0 = lanePhase0[s];
    const nb = s * L;
    const pulse = lanePulse[s];
    const boost = 1 + VIS.PULSE_BOOST * pulse;
    const lw = laneLine[s];

    ctx2d.strokeStyle = color;
    ctx2d.globalAlpha = VIS.CENTER_ALPHA;
    ctx2d.lineWidth = 1;
    ctx2d.beginPath();
    ctx2d.moveTo(0, cy);
    ctx2d.lineTo(viewW, cy);
    ctx2d.stroke();

    ctx2d.beginPath();
    for (let c = 0; c < cols; c++) {
      const xn = c / (cols - 1);
      const tc = t - WINDOW_S * (1 - xn);
      let edge = 1;
      if (xn < tp) {
        edge = xn / tp;
      } else if (1 - xn < tp) {
        edge = (1 - xn) / tp;
      }
      edge = edge * edge * (3 - 2 * edge);
      const inSong = tc >= 0 && tc <= dur;
      const amp = inSong ? dispLevel(s, lv[c]) * half * boost * edge : 0;
      const ph = twoPi * fHz * tc + ph0;
      let w = Math.sin(ph);
      if (rough > 0) {
        const np = tc * nHz;
        const i0 = Math.floor(np);
        const fr = np - i0;
        const a = nb + (((i0 % L) + L) % L);
        const b = nb + ((((i0 + 1) % L) + L) % L);
        const nz = laneNoise[a] + (laneNoise[b] - laneNoise[a]) * fr;
        w = (1 - rough) * w + rough * (0.55 * w + 0.25 * Math.sin(2.7 * ph + 1.3) + 0.5 * nz);
        w = w < -1 ? -1 : (w > 1 ? 1 : w);
      }
      const x = xn * viewW;
      const y = cy - amp * w;
      if (c === 0) {
        ctx2d.moveTo(x, y);
      } else {
        ctx2d.lineTo(x, y);
      }
    }
    ctx2d.globalAlpha = Math.min(1, VIS.GLOW_ALPHA * (1 + 2 * pulse));
    ctx2d.lineWidth = lw * VIS.GLOW_WIDTH_MULT;
    ctx2d.stroke();
    ctx2d.globalAlpha = 0.95;
    ctx2d.lineWidth = lw;
    ctx2d.stroke();
    if (pulse > 0.02) {
      ctx2d.strokeStyle = '#ffffff';
      ctx2d.globalAlpha = VIS.PULSE_BRIGHT * pulse;
      ctx2d.stroke();
    }
    ctx2d.globalAlpha = 1;
  }
}

// Scope mode helpers. The level shown is the live level at the current song time, lightly smoothed.
function updateLive(dt) {
  const a = 1 - Math.exp(-dt / (VIS.SCOPE_ATTACK_MS / 1000));
  const r = 1 - Math.exp(-dt / (VIS.SCOPE_RELEASE_MS / 1000));
  for (let s = 0; s < laneLive.length; s++) {
    const lv = castFrame.entities[s].level;
    if (dt <= 0) {
      laneLive[s] = lv;
    } else {
      laneLive[s] += (lv - laneLive[s]) * (lv > laneLive[s] ? a : r);
    }
  }
}

// Same running-peak normalization as updatePeaks, fed by the live level instead of a window of levels.
function updatePeaksLive(dt) {
  const release = 1 - Math.exp(-dt / VIS.NORM_RELEASE_S);
  const lo = VIS.NORM_FLOOR * 0.6;
  for (let s = 0; s < laneLive.length; s++) {
    const m = laneLive[s];
    if (m >= lanePeak[s]) {
      lanePeak[s] = m;
    } else if (dt > 0) {
      lanePeak[s] += (m - lanePeak[s]) * release;
    }
    let f = (lanePeak[s] - lo) / (VIS.NORM_FLOOR - lo);
    f = f < 0 ? 0 : (f > 1 ? 1 : f);
    laneFade[s] = f * f * (3 - 2 * f);
  }
}

function noiseAt(nb, pos) {
  const L = VIS.NOISE_LEN;
  const i0 = Math.floor(pos);
  const fr = pos - i0;
  const a = nb + (((i0 % L) + L) % L);
  const b = nb + ((((i0 + 1) % L) + L) % L);
  return laneNoise[a] + (laneNoise[b] - laneNoise[a]) * fr;
}

// Scope: a short, fixed window per lane that shows the live signal, like an oscilloscope. The number of cycles
// on screen follows the source's frequency, the pattern travels at a speed proportional to that frequency,
// and the height is the current level. The phase depends only on song time, so it freezes on pause.
function drawScopes(t, laneH) {
  const n = laneLive.length;
  const cols = Math.max(Math.ceil(viewW / VIS.WAVE_SAMPLE_PX), VIS.SCOPE_CYCLES_MAX * VIS.MIN_PTS_PER_CYCLE + 1);
  const half = laneH * VIS.LANE_HALF_FRAC;
  const twoPi = Math.PI * 2;
  const tp = VIS.TAPER_FRAC;
  const inSong = t >= 0 && t <= cast.duration;
  ctx2d.lineJoin = 'round';
  ctx2d.lineCap = 'round';
  for (let s = 0; s < n; s++) {
    const color = BAND_PALETTE[s % BAND_PALETTE.length];
    const cy = (s + 0.5) * laneH;
    const cyc = laneScopeCycles[s];
    const travel = laneDrift[s] * VIS.SCOPE_DIR * t;
    const rough = laneRough[s];
    const ph0 = lanePhase0[s] / twoPi;
    const nb = s * VIS.NOISE_LEN;
    const pulse = lanePulse[s];
    const amp0 = inSong ? dispLevel(s, laneLive[s]) * half * (1 + VIS.PULSE_BOOST * pulse) : 0;
    const lw = laneLine[s];

    ctx2d.strokeStyle = color;
    ctx2d.globalAlpha = VIS.CENTER_ALPHA;
    ctx2d.lineWidth = 1;
    ctx2d.beginPath();
    ctx2d.moveTo(0, cy);
    ctx2d.lineTo(viewW, cy);
    ctx2d.stroke();

    ctx2d.beginPath();
    for (let c = 0; c < cols; c++) {
      const xn = c / (cols - 1);
      const pc = cyc * xn - travel + ph0;
      const ph = twoPi * pc;
      let edge = 1;
      if (xn < tp) {
        edge = xn / tp;
      } else if (1 - xn < tp) {
        edge = (1 - xn) / tp;
      }
      edge = edge * edge * (3 - 2 * edge);
      let w = (Math.sin(ph) + VIS.SCOPE_HARMONIC * Math.sin(2 * ph + 0.7)) / (1 + VIS.SCOPE_HARMONIC);
      if (rough > 0) {
        const np = pc * VIS.NOISE_PER_CYCLE;
        const nz = 0.65 * noiseAt(nb, np) + 0.35 * noiseAt(nb, np * 0.37 + t * VIS.SCOPE_JITTER_HZ + 313);
        w = (1 - rough) * w + rough * (0.55 * w + 0.25 * Math.sin(2.7 * ph + 1.3) + 0.5 * nz);
        w = w < -1 ? -1 : (w > 1 ? 1 : w);
      }
      const x = xn * viewW;
      const y = cy - amp0 * edge * w;
      if (c === 0) {
        ctx2d.moveTo(x, y);
      } else {
        ctx2d.lineTo(x, y);
      }
    }
    ctx2d.globalAlpha = Math.min(1, VIS.GLOW_ALPHA * (1 + 2 * pulse));
    ctx2d.lineWidth = lw * VIS.GLOW_WIDTH_MULT;
    ctx2d.stroke();
    ctx2d.globalAlpha = 0.95;
    ctx2d.lineWidth = lw;
    ctx2d.stroke();
    if (pulse > 0.02) {
      ctx2d.strokeStyle = '#ffffff';
      ctx2d.globalAlpha = VIS.PULSE_BRIGHT * pulse;
      ctx2d.stroke();
    }
    ctx2d.globalAlpha = 1;
  }
}

function drawLabels(laneH) {
  ctx2d.textAlign = 'left';
  ctx2d.fillStyle = '#e6e8ee';
  for (let s = 0; s < cast.sources.length; s++) {
    ctx2d.fillText('#' + cast.sources[s].id + '  ~' + Math.round(cast.sources[s].features.centroidHz) + ' Hz', 8, s * laneH + 14);
  }
  ctx2d.textAlign = 'center';
}

function drawCast(t, dt, playing) {
  ctx2d.fillStyle = '#0b0d12';
  ctx2d.fillRect(0, 0, viewW, viewH);
  if (!cast) return;
  ensureLanes();
  const n = cast.sources.length;
  const laneH = viewH / n;

  // Onset pulses: decay with real elapsed time, trigger from entity Frames, cleared by a seek.
  if (lastT < 0 || Math.abs(t - lastT) > VIS.JUMP_RESET_S) lanePulse.fill(0);
  const decay = Math.exp(-dt / (VIS.PULSE_TAU_MS / 1000));
  for (let s = 0; s < n; s++) lanePulse[s] *= decay;
  if (playing && t > lastT && t - lastT < VIS.ONSET_SCAN_MAX_S) scanOnsets(lastT, t);
  DotsEngine.fillEntityFrame(cast, t, castFrame);
  if (playing) {
    for (let s = 0; s < n; s++) {
      if (castFrame.entities[s].onset) lanePulse[s] = 1;
    }
  }
  lastT = t;

  if (viewMode === 'scope') {
    updateLive(dt);
    updatePeaksLive(dt);
    drawScopes(t, laneH);
  } else if (viewMode === 'envelope') {
    fillGrid(envLevels, t);
    drawEnvelope(envLevels, laneH, laneH * 0.45, false, 0.8);
  } else {
    fillGrid(waveLevels, t);
    updatePeaks(waveLevels, dt);
    if (viewMode === 'both') drawEnvelope(waveLevels, laneH, laneH * VIS.LANE_HALF_FRAC, true, VIS.BOTH_ENV_ALPHA);
    drawWaves(t, laneH);
  }
  drawLabels(laneH);
}

function tick(now) {
  if (document.hidden) {
    running = false;
    return;
  }
  const t = songTime(now);
  const playing = !player.paused && !player.ended;
  if (playing || dirty || t !== lastDrawnT) {
    const dt = playing ? Math.min(Math.max((now - lastFrameWall) / 1000, 0), VIS.DT_MAX_S) : 0;
    drawCast(t, dt, playing);
    lastDrawnT = t;
    dirty = false;
  }
  lastFrameWall = now;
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
  lanesCast = null;
  lastT = -1;
  dirty = true;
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
  dirty = true;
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
player.addEventListener('play', function () { playBtn.textContent = 'Pause'; clockSeen = -1; dirty = true; });
player.addEventListener('pause', function () { playBtn.textContent = 'Play'; dirty = true; });
player.addEventListener('seeking', function () { dirty = true; });
player.addEventListener('seeked', function () { dirty = true; });
seekEl.addEventListener('input', function () {
  player.currentTime = Number(seekEl.value);
  updateTime();
});
volumeEl.addEventListener('input', function () {
  player.volume = Number(volumeEl.value);
});
viewModeEl.addEventListener('change', function () {
  viewMode = viewModeEl.value;
  dirty = true;
});

window.addEventListener('resize', function () {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(resizeCanvas, 150);
});
document.addEventListener('visibilitychange', function () {
  if (!document.hidden) {
    dirty = true;
    lastFrameWall = performance.now();
    startLoop();
  }
});

resizeCanvas();
setStatus('Choose an audio file to start.');
refreshButtons();
startLoop();
