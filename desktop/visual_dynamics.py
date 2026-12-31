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
_FAST_FFT = 512
_SPARK_SLOTS = 24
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
def _spectrum_bins(sr: int, n_fft: int, n_bands: int, lo_hz: float = 60.0) -> tuple[tuple[int, int], ...]:
    nyquist_bins = n_fft // 2 + 1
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
    """Dual-rate FFT tracker: 60 FPS fast 512-pt bands/sparks + 2048-pt piano keys & flux."""

    def __init__(self, phase_offset_s: float = 0.0):
        self.n_bands = int(config.SPECTRUM_BANDS)
        self.n_keys = int(config.PIANO_KEY_COUNT)
        self.midi_min = int(config.PIANO_KEY_MIDI_MIN)
        self.bands = np.zeros(self.n_bands, dtype=np.float32)
        self.band_peaks = np.zeros(self.n_bands, dtype=np.float32)
        self.key_levels = np.zeros(self.n_keys, dtype=np.float32)
        self.spark_energy = 0.0
        self.spark_profile = np.zeros(_SPARK_SLOTS, dtype=np.float32)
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
        self._hp_avg = 0.0
        self._spec_ref = -26.0
        self._raw_bands = np.zeros(self.n_bands, dtype=np.float32)
        self._smooth_bands = np.zeros(self.n_bands, dtype=np.float32)

    def reset(self) -> None:
        self.bands.fill(0.0)
        self.band_peaks.fill(0.0)
        self.key_levels.fill(0.0)
        self.spark_energy = 0.0
        self.spark_profile.fill(0.0)
        self.hit_level = 0.0
        self.hit_rgb = config.LINE_COLOR
        self.ripples.clear()
        self.last_flux = 0.0
        self._elapsed = config.DYNAMICS_UPDATE_S - self._phase_offset_s
        self._since_hit = 1.0
        self._prev_spec = None
        self._flux_avg = 0.0
        self._rms_avg = 0.0
        self._hp_avg = 0.0
        self._spec_ref = -26.0
        self._raw_bands.fill(0.0)
        self._smooth_bands.fill(0.0)

    def _update_fast_frame(
        self,
        mono: np.ndarray,
        playhead: int,
        sr: int,
        dt_val: float,
        *,
        rel: float,
        decay: float,
        rgb: tuple[int, int, int],
        ripple_cap: int,
    ) -> None:
        """Per-frame 60 FPS fast 512-pt FFT spectrum + 8ms sample-level spark transient detector."""
        spark_decay = math.exp(-dt_val / max(0.08, min(0.28, decay * 0.7)))
        self.spark_energy *= spark_decay
        self.spark_profile *= spark_decay

        if mono.size == 0 or sr <= 0:
            self.bands *= 0.72
            self._hp_avg *= 0.85
            return

        # 1) Fast 512-pt Hann FFT for responsive 60 FPS Spectral Flow & spark profile
        win_fast = _extract_centered_window(mono, playhead, _FAST_FFT)
        fast_rms = float(np.sqrt(np.mean(win_fast * win_fast)))
        if fast_rms < config.GAIN_FLOOR:
            rel_dec = math.exp(-dt_val / 0.058)
            self.bands *= rel_dec
            self._hp_avg *= 0.85
            return

        fast_spec = np.abs(np.fft.rfft(win_fast * _hann_window(_FAST_FFT))) / (_FAST_FFT * 0.25)
        band_bins = _spectrum_bins(int(sr), _FAST_FFT, self.n_bands, 60.0)
        raw = self._raw_bands
        max_bmax = 0.0
        for i, (b0, b1) in enumerate(band_bins):
            bmax = float(np.max(fast_spec[b0:b1]))
            if bmax > max_bmax:
                max_bmax = bmax
            raw[i] = bmax

        # Smoothed per-stem peak-following dB reference (fast attack, 1.5s release, -26 dB floor)
        frame_peak_db = 20.0 * math.log10(max_bmax + 1e-6)
        if frame_peak_db > self._spec_ref:
            ref_attack = 1.0 - math.exp(-dt_val / 0.03)
            self._spec_ref += (frame_peak_db - self._spec_ref) * ref_attack
        else:
            ref_release = math.exp(-dt_val / 1.5)
            self._spec_ref = max(-26.0, frame_peak_db, self._spec_ref * ref_release + (-26.0) * (1.0 - ref_release))
        self._spec_ref = max(-26.0, self._spec_ref)

        boost_db = max(0.0, (-6.0 - self._spec_ref) * 0.65)
        rel_scale = min(1.15, 0.25 + rel * 0.85)
        smooth = self._smooth_bands
        for i in range(self.n_bands):
            db = 20.0 * math.log10(float(raw[i]) + 1e-6)
            norm_db = (db + boost_db + 54.0) / 48.0
            if norm_db <= 0.0:
                smooth[i] = 0.0
            elif norm_db >= 1.0:
                smooth[i] = min(1.0, rel_scale)
            else:
                smooth[i] = min(1.0, norm_db * rel_scale)

        # Light 3-tap spatial smoothing [0.18, 0.64, 0.18]
        attack_alpha = 1.0 - math.pow(1.0 - 0.55, max(0.1, dt_val / 0.016))
        release_alpha = 1.0 - math.pow(1.0 - 0.24, max(0.1, dt_val / 0.016))
        n = self.n_bands
        for i in range(n):
            left_v = float(smooth[i - 1]) if i > 0 else float(smooth[i])
            mid_v = float(smooth[i])
            right_v = float(smooth[i + 1]) if i + 1 < n else float(smooth[i])
            target = 0.18 * left_v + 0.64 * mid_v + 0.18 * right_v
            cur = float(self.bands[i])
            if target > cur:
                self.bands[i] = cur + (target - cur) * attack_alpha
            else:
                self.bands[i] = cur + (target - cur) * release_alpha
        np.maximum(self.bands, self.band_peaks, out=self.band_peaks)

        # 2) Fast 8ms sample-level percussion transient detector (high-pass diff RMS)
        n_win = max(64, int(round(sr * 0.008)))
        win8 = _extract_centered_window(mono, playhead, n_win)
        if win8.size >= 4:
            hp_diff = np.diff(win8)
            hp_rms = float(np.sqrt(np.mean(hp_diff * hp_diff)))
        else:
            hp_rms = 0.0

        prev_hp_avg = self._hp_avg
        hp_alpha = 1.0 - math.exp(-dt_val / 0.060)
        self._hp_avg = prev_hp_avg + (hp_rms - prev_hp_avg) * hp_alpha

        if rel >= 0.12 and hp_rms > max(0.004, prev_hp_avg * 1.35):
            ratio = hp_rms / max(0.004, prev_hp_avg)
            raw_strength = min(1.0, max(0.45, 0.35 + (ratio - 1.35) * 0.45))
            strength = min(1.0, max(0.45, raw_strength) * min(1.15, 0.45 + rel * 0.70))
            if strength >= self.spark_energy:
                self.spark_energy = strength
            if strength >= self.hit_level:
                self.hit_level = strength
            self.hit_rgb = rgb

            # Update 24-slot spark profile from mid/high 512-pt spectrum scaled into 0.3..1.0
            spark_bins = _spectrum_bins(int(sr), _FAST_FFT, _SPARK_SLOTS, 250.0)
            smax = 0.0
            tmp = np.empty(_SPARK_SLOTS, dtype=np.float32)
            for s_idx, (b0, b1) in enumerate(spark_bins):
                v = float(np.max(fast_spec[b0:b1]))
                tmp[s_idx] = v
                if v > smax:
                    smax = v
            if smax > 1e-6:
                for s_idx in range(_SPARK_SLOTS):
                    val = (float(tmp[s_idx]) / smax) ** 0.55
                    scaled = (0.30 + 0.70 * val) * min(1.0, 0.55 + strength * 0.55)
                    if scaled > self.spark_profile[s_idx]:
                        self.spark_profile[s_idx] = scaled
            else:
                self.spark_profile.fill(max(0.3, strength))

            if self._since_hit >= 0.055:
                self._since_hit = 0.0
                if ripple_cap > 0:
                    self.ripples.append(HitRipple(age=0.0, strength=strength, rgb=rgb))
                    if len(self.ripples) > ripple_cap:
                        self.ripples = self.ripples[-ripple_cap:]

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
        # Keep 2048-pt FFT at >= ~22 Hz even in Low quality so Piano Keys stay responsive
        interval = min(interval, 0.045)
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

        rel = max(0.0, float(rel_loudness))
        rgb = (int(active_rgb[0]), int(active_rgb[1]), int(active_rgb[2]))
        self._since_hit += dt_val

        # Fast 60 FPS path (runs EVERY frame, never throttled to 0.11s)
        self._update_fast_frame(
            mono,
            playhead,
            sr,
            dt_val,
            rel=rel,
            decay=decay,
            rgb=rgb,
            ripple_cap=ripple_cap,
        )

        # Throttled 2048-pt FFT path strictly for piano keys & pitched spectral flux
        self._elapsed += dt_val
        if self._elapsed < interval:
            return
        self._elapsed = 0.0

        if mono.size == 0 or sr <= 0:
            self._prev_spec = None
            return

        win = _extract_centered_window(mono, playhead, _N_FFT)
        rms = float(np.sqrt(np.mean(win * win)))
        if rms < config.GAIN_FLOOR:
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
        self._flux_avg = 0.82 * self._flux_avg + 0.18 * flux
        prev_rms_avg = self._rms_avg
        self._rms_avg = 0.82 * self._rms_avg + 0.18 * rms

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
            if strength >= self.hit_level:
                self.hit_level = strength
            self.hit_rgb = rgb
            self._since_hit = 0.0
            if ripple_cap > 0:
                self.ripples.append(HitRipple(age=0.0, strength=strength, rgb=rgb))
                if len(self.ripples) > ripple_cap:
                    self.ripples = self.ripples[-ripple_cap:]

        # 48 semitone piano pitch keys (C3..B6) with local contrast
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
            energy = max(contrast, float(raw_keys[k]) * 0.45 if raw_keys[k] > local_med * 1.4 else 0.0)
            if energy > 0.008:
                val = min(1.0, (math.log1p(energy * 26.0) / 3.0) * key_scale)
                instant_keys[k] = val

        np.maximum(self.key_levels, instant_keys, out=self.key_levels)
