"""Display-side audio dynamics analysis: phase-safe mono, FFT bands, pitch keys, hit ripples.

Pure NumPy/math module with no Qt imports so it stays decoupled from the UI and
cheap to test headlessly.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math

import numpy as np

import config

_EPS = 1e-12
_N_FFT = 2048
_BLOCK_SIZE = 512


@dataclass
class HitRipple:
    """Expanding shockwave ring triggered by a detected transient onset."""

    age: float
    strength: float
    rgb: tuple[int, int, int]


def phase_safe_display_mono(stereo: np.ndarray, stem_name: str = "") -> np.ndarray:
    """Convert stereo float audio to energy-preserving 1D float32 display mono.

    Unlike a naive ``0.5 * (L + R)`` downmix, anti-phase stereo effects
    (``L ~= -R``) do not cancel out to silence.
    """
    arr = np.asarray(stereo, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[0] == 0:
        return np.ascontiguousarray(arr.reshape(-1), dtype=np.float32)
    if arr.shape[1] == 1:
        return np.ascontiguousarray(arr[:, 0], dtype=np.float32)

    name = (stem_name or "").strip().lower()
    if name.endswith("_left") or name.endswith(" l"):
        return np.ascontiguousarray(arr[:, 0], dtype=np.float32)
    if name.endswith("_right") or name.endswith(" r"):
        return np.ascontiguousarray(arr[:, 1], dtype=np.float32)

    left = arr[:, 0]
    right = arr[:, 1]
    n = arr.shape[0]
    B = _BLOCK_SIZE
    n_blocks = (n + B - 1) // B

    # Pad only if needed to reshape cleanly into (n_blocks, B).
    pad = n_blocks * B - n
    if pad:
        l_pad = np.pad(left, (0, pad), mode="constant")
        r_pad = np.pad(right, (0, pad), mode="constant")
    else:
        l_pad = left
        r_pad = right

    l_blk = l_pad.reshape(n_blocks, B)
    r_blk = r_pad.reshape(n_blocks, B)

    e_l = np.mean(l_blk * l_blk, axis=1)
    e_r = np.mean(r_blk * r_blk, axis=1)
    cross = np.mean(l_blk * r_blk, axis=1)
    corr = cross / (np.sqrt(e_l * e_r) + _EPS)

    # Smooth polarity sign: corr >= 0 -> +1.0, corr <= -0.40 -> -1.0.
    s_blk = np.clip((corr + 0.20) / 0.20, -1.0, 1.0).astype(np.float32)
    if n_blocks >= 3:
        s_smooth = s_blk.copy()
        s_smooth[1:-1] = 0.25 * s_blk[:-2] + 0.50 * s_blk[1:-1] + 0.25 * s_blk[2:]
        s_smooth[0] = 0.75 * s_blk[0] + 0.25 * s_blk[1]
        s_smooth[-1] = 0.25 * s_blk[-2] + 0.75 * s_blk[-1]
        s_blk = s_smooth
    elif n_blocks == 2:
        s_smooth = np.empty_like(s_blk)
        s_smooth[0] = 0.75 * s_blk[0] + 0.25 * s_blk[1]
        s_smooth[1] = 0.25 * s_blk[0] + 0.75 * s_blk[1]
        s_blk = s_smooth

    centers = (np.arange(n_blocks, dtype=np.float32) + 0.5) * B
    sample_idx = np.arange(n, dtype=np.float32)
    s_interp = np.interp(sample_idx, centers, s_blk).astype(np.float32)

    use_r_dom_blk = (e_r > e_l)
    use_r_dom = np.repeat(use_r_dom_blk, B)[:n]

    dom = np.where(use_r_dom, right, left)
    sec = np.where(use_r_dom, left, right)
    out = 0.5 * (dom + s_interp * sec)
    return np.ascontiguousarray(out, dtype=np.float32)


@lru_cache(maxsize=8)
def _hann_window(n_fft: int) -> np.ndarray:
    return np.hanning(n_fft).astype(np.float32)


@lru_cache(maxsize=16)
def _spectrum_bins(sr: int, n_fft: int, n_bands: int) -> tuple[tuple[int, int], ...]:
    nyquist_bins = n_fft // 2 + 1
    lo_hz = 40.0
    hi_hz = min(12000.0, max(lo_hz + 1.0, sr * 0.45))
    edges_hz = np.geomspace(lo_hz, hi_hz, n_bands + 1)
    bin_hz = sr / float(n_fft)
    bins: list[tuple[int, int]] = []
    for i in range(n_bands):
        b0 = int(math.floor(edges_hz[i] / bin_hz))
        b1 = int(math.ceil(edges_hz[i + 1] / bin_hz))
        b0 = max(1, min(nyquist_bins - 1, b0))
        b1 = max(b0 + 1, min(nyquist_bins, b1))
        bins.append((b0, b1))
    return tuple(bins)


@lru_cache(maxsize=16)
def _piano_key_bins(sr: int, n_fft: int, midi_min: int, n_keys: int) -> tuple[tuple[int, int], ...]:
    nyquist_bins = n_fft // 2 + 1
    bin_hz = sr / float(n_fft)
    bins: list[tuple[int, int]] = []
    for k in range(n_keys):
        midi = midi_min + k
        f_center = 440.0 * (2.0 ** ((midi - 69.0) / 12.0))
        f_lo = f_center * (2.0 ** (-0.5 / 12.0))
        f_hi = f_center * (2.0 ** (0.5 / 12.0))
        b0 = int(math.floor(f_lo / bin_hz))
        b1 = int(math.ceil(f_hi / bin_hz))
        center_bin = int(round(f_center / bin_hz))
        b0 = max(1, min(nyquist_bins - 1, min(b0, center_bin)))
        b1 = max(b0 + 1, min(nyquist_bins, max(b1, center_bin + 1)))
        bins.append((b0, b1))
    return tuple(bins)


def _extract_centered_window(mono: np.ndarray, playhead: int, n_fft: int) -> np.ndarray:
    out = np.zeros(n_fft, dtype=np.float32)
    half = n_fft // 2
    start = int(playhead) - half
    src_len = mono.shape[0]
    a = max(start, 0)
    b = min(start + n_fft, src_len)
    if b > a:
        out[a - start:b - start] = mono[a:b]
    return out


class StemDynamicsTracker:
    """Shared 2048-pt Hann FFT tracker for spectrum bands, piano keys, and hit ripples."""

    def __init__(self, phase_offset_s: float = 0.0):
        self.n_bands = int(config.SPECTRUM_BANDS)
        self.n_keys = int(config.PIANO_KEY_COUNT)
        self.midi_min = int(config.PIANO_KEY_MIDI_MIN)
        self.bands = np.zeros(self.n_bands, dtype=np.float32)
        self.band_peaks = np.zeros(self.n_bands, dtype=np.float32)
        self.key_levels = np.zeros(self.n_keys, dtype=np.float32)
        self.hit_level = 0.0
        self.hit_rgb: tuple[int, int, int] = config.LINE_COLOR
        self.ripples: list[HitRipple] = []
        self.last_flux = 0.0

        self._phase_offset_s = float(phase_offset_s)
        self._elapsed = config.DYNAMICS_UPDATE_S - self._phase_offset_s
        self._since_hit = 1.0
        self._prev_spec: np.ndarray | None = None
        self._flux_avg = 0.0
        self._rms_avg = 0.0

    def reset(self) -> None:
        self.bands.fill(0.0)
        self.band_peaks.fill(0.0)
        self.key_levels.fill(0.0)
        self.hit_level = 0.0
        self.hit_rgb = config.LINE_COLOR
        self.ripples.clear()
        self.last_flux = 0.0
        self._elapsed = config.DYNAMICS_UPDATE_S - self._phase_offset_s
        self._since_hit = 1.0
        self._prev_spec = None
        self._flux_avg = 0.0
        self._rms_avg = 0.0

    def update(
        self,
        mono: np.ndarray,
        playhead: int,
        sr: int,
        dt: float,
        *,
        rel_loudness: float,
        decay_s: float,
        active_rgb: tuple[int, int, int],
        update_interval_s: float | None = None,
        max_ripples: int | None = None,
    ) -> None:
        dt_val = max(0.0, float(dt))
        interval = (
            config.DYNAMICS_UPDATE_S
            if update_interval_s is None
            else max(0.0, float(update_interval_s))
        )
        ripple_cap = config.MAX_HIT_RIPPLES if max_ripples is None else max(0, int(max_ripples))
        decay = max(0.08, float(decay_s))
        decay_factor = math.exp(-dt_val / decay)

        self.hit_level *= decay_factor
        self.key_levels *= decay_factor
        peak_decay = math.exp(-dt_val / max(0.4, decay * 1.3))
        np.maximum(self.bands, self.band_peaks * peak_decay, out=self.band_peaks)

        ripple_life = max(0.22, min(1.0, decay * 0.85))
        if self.ripples:
            step = dt_val / ripple_life
            kept: list[HitRipple] = []
            for r in self.ripples:
                r.age += step
                if r.age < 1.0:
                    kept.append(r)
            self.ripples = kept

        self._since_hit += dt_val
        self._elapsed += dt_val
        if self._elapsed < interval:
            return
        self._elapsed = 0.0

        if mono.size == 0 or sr <= 0:
            self.bands *= 0.65
            self._prev_spec = None
            return

        win = _extract_centered_window(mono, playhead, _N_FFT)
        rms = float(np.sqrt(np.mean(win * win)))
        if rms < config.GAIN_FLOOR:
            self.bands *= 0.65
            self._prev_spec = None
            self.last_flux = 0.0
            self._rms_avg *= 0.85
            return

        windowed = win * _hann_window(_N_FFT)
        spec = np.abs(np.fft.rfft(windowed)) / (_N_FFT * 0.25)

        # Spectral flux onset detection (entering from silence counts as positive flux)
        log_m = np.log1p(spec * 12.0)
        if self._prev_spec is not None:
            flux = float(np.sum(np.maximum(0.0, log_m - self._prev_spec)))
        else:
            flux = float(np.sum(log_m))
        self._prev_spec = log_m
        self.last_flux = flux

        flux_threshold = max(1.8, self._flux_avg * 1.45)
        rms_threshold = max(0.015, self._rms_avg * 1.65)
        self._flux_avg = 0.82 * self._flux_avg + 0.18 * flux
        prev_rms_avg = self._rms_avg
        self._rms_avg = 0.82 * self._rms_avg + 0.18 * rms

        rel = max(0.0, float(rel_loudness))
        is_onset = (
            rel >= 0.14
            and (flux > flux_threshold or rms > max(0.015, prev_rms_avg * 1.65))
            and self._since_hit >= 0.075
        )
        if is_onset:
            flux_term = (flux / (self._flux_avg + 1.0) - 0.9) * 0.45
            strength = min(
                1.0,
                max(0.28, flux_term) * min(1.15, 0.35 + rel * 0.85),
            )
            rgb = (int(active_rgb[0]), int(active_rgb[1]), int(active_rgb[2]))
            if strength >= self.hit_level:
                self.hit_level = strength
            self.hit_rgb = rgb
            self._since_hit = 0.0
            if ripple_cap > 0:
                self.ripples.append(HitRipple(age=0.0, strength=strength, rgb=rgb))
                if len(self.ripples) > ripple_cap:
                    self.ripples = self.ripples[-ripple_cap:]

        # 32 log-spaced spectrum bands (fast attack / smooth release)
        rel_scale = min(1.15, 0.35 + rel * 0.80)
        band_bins = _spectrum_bins(int(sr), _N_FFT, self.n_bands)
        for i, (b0, b1) in enumerate(band_bins):
            bmax = float(np.max(spec[b0:b1]))
            val = min(1.0, (math.log1p(bmax * 18.0) / 3.2) * rel_scale)
            cur = float(self.bands[i])
            if val > cur:
                self.bands[i] = cur + (val - cur) * 0.68
            else:
                self.bands[i] = cur * 0.72 + val * 0.28
        np.maximum(self.bands, self.band_peaks, out=self.band_peaks)

        # 36 semitone piano pitch keys (C3..B5) with local contrast
        key_bins = _piano_key_bins(int(sr), _N_FFT, self.midi_min, self.n_keys)
        raw_keys = np.empty(self.n_keys, dtype=np.float32)
        for k, (b0, b1) in enumerate(key_bins):
            raw_keys[k] = float(np.max(spec[b0:b1]))

        key_scale = min(1.2, 0.25 + rel * 0.90)
        instant_keys = np.zeros(self.n_keys, dtype=np.float32)
        for k in range(self.n_keys):
            lo = max(0, k - 3)
            hi = min(self.n_keys, k + 4)
            local_med = float(np.median(raw_keys[lo:hi]))
            contrast = max(0.0, float(raw_keys[k]) - local_med * 1.15)
            # Small floor boost for strong isolated pure tones
            energy = max(contrast, float(raw_keys[k]) * 0.45 if raw_keys[k] > local_med * 1.4 else 0.0)
            if energy > 0.008:
                val = min(1.0, (math.log1p(energy * 26.0) / 3.0) * key_scale)
                instant_keys[k] = val

        np.maximum(self.key_levels, instant_keys, out=self.key_levels)
