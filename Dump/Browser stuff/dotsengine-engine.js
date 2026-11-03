// DotsEngine discovery core. Pure code: no browser API, no clock, no outer state.
// Every tunable value arrives through the cfg argument (guide Directive 12).
const DotsEngine = (function () {
  'use strict';

  function clamp(v, lo, hi) {
    return v < lo ? lo : (v > hi ? hi : v);
  }

  function makeFftTables(n) {
    const bits = Math.round(Math.log2(n));
    const rev = new Uint32Array(n);
    for (let i = 0; i < n; i++) {
      let r = 0;
      for (let b = 0; b < bits; b++) {
        r |= ((i >> b) & 1) << (bits - 1 - b);
      }
      rev[i] = r;
    }
    const cosT = new Float64Array(n / 2);
    const sinT = new Float64Array(n / 2);
    for (let i = 0; i < n / 2; i++) {
      cosT[i] = Math.cos(-2 * Math.PI * i / n);
      sinT[i] = Math.sin(-2 * Math.PI * i / n);
    }
    return { n: n, rev: rev, cosT: cosT, sinT: sinT };
  }

  function fftInPlace(re, im, tb) {
    const n = tb.n;
    for (let i = 0; i < n; i++) {
      const j = tb.rev[i];
      if (j > i) {
        const tr = re[i]; re[i] = re[j]; re[j] = tr;
        const ti = im[i]; im[i] = im[j]; im[j] = ti;
      }
    }
    for (let size = 2; size <= n; size *= 2) {
      const half = size / 2;
      const step = n / size;
      for (let start = 0; start < n; start += size) {
        for (let k = 0; k < half; k++) {
          const wr = tb.cosT[k * step];
          const wi = tb.sinT[k * step];
          const a = start + k;
          const b = a + half;
          const xr = re[b] * wr - im[b] * wi;
          const xi = re[b] * wi + im[b] * wr;
          re[b] = re[a] - xr;
          im[b] = im[a] - xi;
          re[a] += xr;
          im[a] += xi;
        }
      }
    }
  }

  // Triangular filters, one per log-spaced center. Each filter is at least one FFT bin wide,
  // so low centers still pick up energy.
  function makeFilterbank(cfg) {
    const bins = cfg.fft / 2 + 1;
    const binHz = cfg.sr / cfg.fft;
    const K = Math.floor(Math.log2(cfg.fmax / cfg.fmin) * cfg.binsPerOct) + 1;
    const ratio = Math.pow(2, 1 / cfg.binsPerOct);
    const centers = new Float64Array(K);
    const starts = new Uint32Array(K + 1);
    const idx = [];
    const wts = [];
    for (let k = 0; k < K; k++) {
      const fc = cfg.fmin * Math.pow(2, k / cfg.binsPerOct);
      const hw = Math.max(fc * (ratio - 1), binHz);
      centers[k] = fc;
      starts[k] = idx.length;
      const lo = Math.max(0, Math.floor((fc - hw) / binHz));
      const hi = Math.min(bins - 1, Math.ceil((fc + hw) / binHz));
      for (let i = lo; i <= hi; i++) {
        const w = 1 - Math.abs(i * binHz - fc) / hw;
        if (w > 0) {
          idx.push(i);
          wts.push(w);
        }
      }
    }
    starts[K] = idx.length;
    return {
      K: K, bins: bins, binHz: binHz, centers: centers, starts: starts,
      idx: Uint32Array.from(idx), w: Float32Array.from(wts)
    };
  }

  function medianOfWindow(buf, len) {
    for (let i = 1; i < len; i++) {
      const v = buf[i];
      let j = i - 1;
      while (j >= 0 && buf[j] > v) {
        buf[j + 1] = buf[j];
        j--;
      }
      buf[j + 1] = v;
    }
    return buf[len >> 1];
  }

  // Hann-windowed STFT, then log-frequency filtering and compression. V is row-major: V[k * T + t].
  function* spectrogram(x, cfg, fb, base, span) {
    const N = cfg.fft;
    const H = cfg.hop;
    const n = x.length;
    const T = Math.max(1, 1 + Math.floor(Math.max(0, n - N) / H));
    const tb = makeFftTables(N);
    const win = new Float64Array(N);
    for (let i = 0; i < N; i++) {
      win[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / N);
    }
    const re = new Float64Array(N);
    const im = new Float64Array(N);
    const mag = new Float64Array(fb.bins);
    const V = new Float32Array(fb.K * T);
    for (let t = 0; t < T; t++) {
      const off = t * H;
      for (let i = 0; i < N; i++) {
        const s = off + i;
        re[i] = s < n ? x[s] * win[i] : 0;
        im[i] = 0;
      }
      fftInPlace(re, im, tb);
      for (let i = 0; i < fb.bins; i++) {
        mag[i] = Math.sqrt(re[i] * re[i] + im[i] * im[i]);
      }
      for (let k = 0; k < fb.K; k++) {
        let sum = 0;
        for (let j = fb.starts[k]; j < fb.starts[k + 1]; j++) {
          sum += fb.w[j] * mag[fb.idx[j]];
        }
        V[k * T + t] = Math.pow(sum, cfg.gamma);
      }
      if (t % 256 === 255) {
        yield { stage: 'Analyzing spectrum', progress: base + span * (t + 1) / T };
      }
    }
    return { V: V, T: T };
  }

  // Harmonic sounds are steady over time (median along time); percussive sounds are broadband
  // within a frame (median along frequency). The soft mask splits V into two layers.
  function* harmonicPercussive(V, K, T, cfg, base, span) {
    const L = Math.floor(cfg.hpssKernel / 2);
    const buf = new Float32Array(2 * L + 1);
    const medT = new Float32Array(K * T);
    const medF = new Float32Array(K * T);
    for (let k = 0; k < K; k++) {
      for (let t = 0; t < T; t++) {
        let c = 0;
        for (let d = -L; d <= L; d++) {
          buf[c++] = V[k * T + clamp(t + d, 0, T - 1)];
        }
        medT[k * T + t] = medianOfWindow(buf, c);
      }
      yield { stage: 'Separating harmonic and percussive', progress: base + span * 0.5 * (k + 1) / K };
    }
    for (let t = 0; t < T; t++) {
      for (let k = 0; k < K; k++) {
        let c = 0;
        for (let d = -L; d <= L; d++) {
          buf[c++] = V[clamp(k + d, 0, K - 1) * T + t];
        }
        medF[k * T + t] = medianOfWindow(buf, c);
      }
      if (t % 512 === 511) {
        yield { stage: 'Separating harmonic and percussive', progress: base + span * (0.5 + 0.5 * (t + 1) / T) };
      }
    }
    const tonal = new Float32Array(K * T);
    const perc = new Float32Array(K * T);
    for (let i = 0; i < K * T; i++) {
      const a = medT[i] * medT[i];
      const b = medF[i] * medF[i];
      const mh = a / (a + b + 1e-12);
      tonal[i] = V[i] * mh;
      perc[i] = V[i] * (1 - mh);
    }
    return { tonal: tonal, perc: perc };
  }

  function multiply(W, H, rows, K, T, out) {
    out.fill(0);
    for (let f = 0; f < rows; f++) {
      const oo = f * T;
      for (let k = 0; k < K; k++) {
        const w = W[f * K + k];
        if (w === 0) continue;
        const ho = k * T;
        for (let t = 0; t < T; t++) {
          out[oo + t] += w * H[ho + t];
        }
      }
    }
  }

  // Non-negative factorization V ~ W H with KL-divergence multiplicative updates.
  function* factorize(V, rows, T, K, cfg, seed, base, span) {
    const W = new Float64Array(rows * K);
    const H = new Float64Array(K * T);
    let s = (seed >>> 0) || 1;
    const rand = function () {
      s ^= s << 13; s >>>= 0;
      s ^= s >>> 17; s >>>= 0;
      s ^= s << 5; s >>>= 0;
      return s / 4294967296;
    };
    for (let i = 0; i < W.length; i++) W[i] = 0.1 + rand();
    for (let i = 0; i < H.length; i++) H[i] = 0.1 + rand();
    const WH = new Float64Array(rows * T);
    const R = new Float64Array(rows * T);
    const acc = new Float64Array(T);
    const colSum = new Float64Array(K);
    const rowSum = new Float64Array(K);
    const eps = 1e-9;
    let prevDiv = -1;
    for (let it = 0; it < cfg.iters; it++) {
      multiply(W, H, rows, K, T, WH);
      for (let i = 0; i < R.length; i++) R[i] = V[i] / (WH[i] + eps);
      for (let k = 0; k < K; k++) {
        let cs = eps;
        for (let f = 0; f < rows; f++) cs += W[f * K + k];
        colSum[k] = cs;
        acc.fill(0);
        for (let f = 0; f < rows; f++) {
          const w = W[f * K + k];
          if (w === 0) continue;
          const ro = f * T;
          for (let t = 0; t < T; t++) acc[t] += w * R[ro + t];
        }
        const ho = k * T;
        for (let t = 0; t < T; t++) H[ho + t] *= acc[t] / cs;
        yield { stage: 'Factoring sources', progress: base + span * (it + (k + 1) / K) / cfg.iters };
      }
      multiply(W, H, rows, K, T, WH);
      for (let i = 0; i < R.length; i++) R[i] = V[i] / (WH[i] + eps);
      for (let k = 0; k < K; k++) {
        let sum = eps;
        for (let t = 0; t < T; t++) sum += H[k * T + t];
        rowSum[k] = sum;
      }
      for (let f = 0; f < rows; f++) {
        const ro = f * T;
        for (let k = 0; k < K; k++) {
          const ho = k * T;
          let num = 0;
          for (let t = 0; t < T; t++) num += R[ro + t] * H[ho + t];
          W[f * K + k] *= num / rowSum[k];
        }
        if (f % 8 === 7) {
          yield { stage: 'Factoring sources', progress: base + span * (it + (f + 1) / rows) / cfg.iters };
        }
      }
      for (let k = 0; k < K; k++) {
        let c = eps;
        for (let f = 0; f < rows; f++) c += W[f * K + k];
        for (let f = 0; f < rows; f++) W[f * K + k] /= c;
        const ho = k * T;
        for (let t = 0; t < T; t++) H[ho + t] *= c;
      }
      if (it % 5 === 4 || it === cfg.iters - 1) {
        multiply(W, H, rows, K, T, WH);
        let div = 0;
        for (let i = 0; i < WH.length; i++) {
          const m = WH[i] + eps;
          const v = V[i];
          div += (v > 0 ? v * Math.log((v + eps) / m) : 0) - v + m;
        }
        if (prevDiv >= 0 && Math.abs(prevDiv - div) <= cfg.tol * Math.abs(div)) break;
        prevDiv = div;
      }
    }
    return { W: W, H: H, K: K, rows: rows, T: T };
  }

  // Per-component features: spectral shape from W, and sustain from H.
  function layerComponents(L, fb, cfg) {
    const W = L.W;
    const H = L.H;
    const K = L.K;
    const rows = L.rows;
    const T = L.T;
    const notes = [];
    for (let j = 0; j <= 30; j++) notes.push(55 * Math.pow(2, j / 12));
    const comps = [];
    for (let k = 0; k < K; k++) {
      let sum = 0;
      for (let f = 0; f < rows; f++) sum += W[f * K + k];
      sum = sum || 1;
      let cen = 0;
      let logSum = 0;
      for (let f = 0; f < rows; f++) {
        const p = W[f * K + k] / sum;
        cen += p * fb.centers[f];
        logSum += Math.log(p + 1e-12);
      }
      let spreadSum = 0;
      for (let f = 0; f < rows; f++) {
        const p = W[f * K + k] / sum;
        const d = fb.centers[f] - cen;
        spreadSum += p * d * d;
      }
      const bw = Math.sqrt(spreadSum);
      const flat = Math.exp(logSum / rows) * rows;
      let harm = 0;
      for (const f0 of notes) {
        let s = 0;
        for (let h = 1; h <= 6; h++) {
          const bi = Math.round(Math.log2(h * f0 / cfg.fmin) * cfg.binsPerOct);
          if (bi >= 0 && bi < rows) s += W[bi * K + k] / sum;
        }
        if (s > harm) harm = s;
      }
      harm = clamp(harm, 0, 1);
      let hSum = 0;
      let hMax = 0;
      for (let t = 0; t < T; t++) {
        const v = H[k * T + t];
        hSum += v;
        if (v > hMax) hMax = v;
      }
      const sustain = hMax > 0 ? (hSum / T) / hMax : 0;
      comps.push({
        layer: L.name,
        centroidHz: cen,
        bandwidthHz: bw,
        flatness: flat,
        harmonicity: harm,
        sustain: sustain,
        energy: hSum,
        feat: [Math.log2(cen), Math.log2(bw + 1), flat, harm, sustain],
        act: H.subarray(k * T, k * T + T)
      });
    }
    return comps;
  }

  // Average-linkage clustering on z-scored, weighted features, merged until mergeDist.
  function groupComponents(comps, cfg) {
    const n = comps.length;
    const F = n ? comps[0].feat.length : 5;
    const mean = new Float64Array(F);
    const sd = new Float64Array(F);
    for (let j = 0; j < F; j++) {
      let m = 0;
      for (const c of comps) m += c.feat[j];
      m = n ? m / n : 0;
      let v = 0;
      for (const c of comps) v += (c.feat[j] - m) * (c.feat[j] - m);
      mean[j] = m;
      sd[j] = Math.sqrt(n ? v / n : 0) + 1e-9;
    }
    const Z = comps.map(function (c) {
      return c.feat.map(function (x, j) { return (x - mean[j]) / sd[j]; });
    });
    const D = [];
    for (let a = 0; a < n; a++) {
      D.push(new Float64Array(n));
      for (let b = 0; b < n; b++) {
        let s = 0;
        for (let j = 0; j < F; j++) {
          const d = Z[a][j] - Z[b][j];
          s += cfg.featureWeights[j] * d * d;
        }
        D[a][b] = Math.sqrt(s);
      }
    }
    const clusters = [];
    for (let i = 0; i < n; i++) clusters.push([i]);
    while (clusters.length > 1) {
      let best = Infinity;
      let bi = -1;
      let bj = -1;
      for (let a = 0; a < clusters.length; a++) {
        for (let b = a + 1; b < clusters.length; b++) {
          let s = 0;
          let cnt = 0;
          for (const x of clusters[a]) {
            for (const y of clusters[b]) {
              s += D[x][y];
              cnt++;
            }
          }
          const avg = s / cnt;
          if (avg < best) {
            best = avg;
            bi = a;
            bj = b;
          }
        }
      }
      if (best > cfg.mergeDist) break;
      clusters[bi] = clusters[bi].concat(clusters[bj]);
      clusters.splice(bj, 1);
    }
    return clusters;
  }

  function onsetFrames(level, amp, T, frameDt, cfg) {
    const out = new Uint8Array(T);
    const alpha = 1 - Math.exp(-frameDt / (cfg.onsetSlowTauMs / 1000));
    const refr = Math.ceil(cfg.onsetRefractoryMs / 1000 / frameDt);
    let slow = amp[0];
    let last = -refr - 1;
    for (let t = 0; t < T; t++) {
      slow += alpha * (amp[t] - slow);
      if (level[t] > cfg.birthLevel && amp[t] > cfg.onsetRatio * slow && t - last > refr) {
        out[t] = 1;
        last = t;
      }
    }
    return out;
  }

  function bornTime(level, T, frameDt, times, cfg) {
    const need = Math.max(1, Math.ceil(cfg.minActiveMs / 1000 / frameDt));
    let run = 0;
    for (let t = 0; t < T; t++) {
      if (level[t] > cfg.birthLevel) {
        run++;
        if (run >= need) return times[t - need + 1];
      } else {
        run = 0;
      }
    }
    return null;
  }

  function buildSources(comps, clusters, T, frameDt, times, cfg) {
    const ranked = clusters.map(function (members) {
      let energy = 0;
      for (const i of members) energy += comps[i].energy;
      return { members: members, energy: energy };
    }).sort(function (x, y) { return y.energy - x.energy; });
    if (ranked.length === 0 || ranked[0].energy <= 0) return [];
    const floor = ranked[0].energy * Math.pow(10, cfg.minEnergyDb / 20);
    const kept = ranked
      .filter(function (c) { return c.energy > 0 && c.energy >= floor; })
      .slice(0, cfg.maxSources);
    const acts = kept.map(function (c) {
      const a = new Float64Array(T);
      for (const i of c.members) {
        const h = comps[i].act;
        for (let t = 0; t < T; t++) a[t] += h[t];
      }
      return a;
    });
    let aMax = 1e-12;
    for (const a of acts) {
      for (let t = 0; t < T; t++) {
        if (a[t] > aMax) aMax = a[t];
      }
    }
    const sources = kept.map(function (c, s) {
      const a = acts[s];
      const amp = new Float32Array(T);
      const level = new Float32Array(T);
      for (let t = 0; t < T; t++) {
        amp[t] = a[t] / aMax;
        level[t] = clamp((20 * Math.log10(Math.max(amp[t], cfg.rmsEps)) + cfg.dbRange) / cfg.dbRange, 0, 1);
      }
      let wsum = 0;
      let cen = 0;
      let bw = 0;
      let fl = 0;
      let ha = 0;
      let su = 0;
      for (const i of c.members) {
        const comp = comps[i];
        const w = comp.energy;
        wsum += w;
        cen += w * comp.centroidHz;
        bw += w * comp.bandwidthHz;
        fl += w * comp.flatness;
        ha += w * comp.harmonicity;
        su += w * comp.sustain;
      }
      wsum = wsum || 1;
      return {
        label: null,
        labelConfidence: null,
        provider: 'discovery',
        features: {
          centroidHz: cen / wsum,
          bandwidthHz: bw / wsum,
          flatness: fl / wsum,
          harmonicity: ha / wsum,
          sustain: su / wsum
        },
        level: level,
        rms: amp,
        onsetFrame: onsetFrames(level, amp, T, frameDt, cfg),
        born: bornTime(level, T, frameDt, times, cfg)
      };
    });
    sources.sort(function (x, y) { return x.features.centroidHz - y.features.centroidHz; });
    sources.forEach(function (src, i) { src.id = i + 1; });
    return sources;
  }

  // Runs the whole pass. Yields {stage, progress} and returns the SourceSet.
  function* discover(x, cfg) {
    const fb = makeFilterbank(cfg);
    const sp = yield* spectrogram(x, cfg, fb, 0, 0.3);
    const T = sp.T;
    const layers = [];
    let percV = null;
    let tonalV = sp.V;
    if (cfg.hpss) {
      const sep = yield* harmonicPercussive(sp.V, fb.K, T, cfg, 0.3, 0.1);
      tonalV = sep.tonal;
      percV = sep.perc;
    }
    const tonal = yield* factorize(tonalV, fb.K, T, cfg.kTonal, cfg, cfg.seed, 0.4, 0.4);
    tonal.name = 'tonal';
    layers.push(tonal);
    if (percV) {
      const perc = yield* factorize(percV, fb.K, T, cfg.kPerc, cfg, cfg.seed + 1, 0.8, 0.12);
      perc.name = 'perc';
      layers.push(perc);
    }
    const comps = [];
    for (const L of layers) {
      for (const c of layerComponents(L, fb, cfg)) comps.push(c);
    }
    const clusters = groupComponents(comps, cfg);
    yield { stage: 'Grouping sources', progress: 0.97 };
    const frameDt = cfg.hop / cfg.sr;
    const times = new Float64Array(T);
    for (let t = 0; t < T; t++) {
      times[t] = t * frameDt + cfg.fft / (2 * cfg.sr);
    }
    const sources = buildSources(comps, clusters, T, frameDt, times, cfg);
    yield { stage: 'Done', progress: 1 };
    return {
      sr: cfg.sr,
      hop: cfg.hop,
      fft: cfg.fft,
      duration: x.length / cfg.sr,
      frameRate: cfg.sr / cfg.hop,
      birthLevel: cfg.birthLevel,
      times: times,
      sources: sources,
      provider: 'discovery'
    };
  }

  // Entity Frame (guide Section 20.3). createEntityFrame allocates once; fillEntityFrame reuses it.
  function createEntityFrame(set) {
    return {
      mode: 'cast',
      t: 0,
      sr: set.sr,
      entities: set.sources.map(function (s) {
        return {
          id: s.id,
          label: s.label,
          labelConfidence: s.labelConfidence,
          born: s.born,
          active: 0,
          rms: 0,
          level: 0,
          onset: 0,
          timbre: {
            centroidHz: s.features.centroidHz,
            flatness: s.features.flatness,
            sustain: s.features.sustain
          }
        };
      })
    };
  }

  function fillEntityFrame(set, t, out) {
    const n = set.times.length;
    const pos = clamp(t * set.frameRate, 0, n - 1);
    const i0 = Math.floor(pos);
    const i1 = Math.min(i0 + 1, n - 1);
    const f = pos - i0;
    const near = Math.round(pos);
    out.t = t;
    for (let s = 0; s < set.sources.length; s++) {
      const src = set.sources[s];
      const e = out.entities[s];
      e.level = src.level[i0] * (1 - f) + src.level[i1] * f;
      e.rms = src.rms[i0] * (1 - f) + src.rms[i1] * f;
      e.active = e.level > set.birthLevel ? 1 : 0;
      e.onset = src.onsetFrame[near];
      e.born = src.born;
    }
    return out;
  }

  return {
    discover: discover,
    createEntityFrame: createEntityFrame,
    fillEntityFrame: fillEntityFrame
  };
})();
