"""Standalone synesthetic (note-to-color) analysis module.

Decoupled from Qt and from the audio/separation engine.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

import config

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

PALETTES: dict[str, tuple[str, tuple[tuple[int, int, int], ...]]] = {
    "scriabin": (
        "Scriabin (Circle of Fifths)",
        (
            (235, 45, 45),   # C
            (148, 70, 210),  # C#
            (250, 224, 52),  # D
            (125, 155, 195), # D#
            (120, 210, 255), # E
            (195, 35, 55),   # F
            (65, 105, 255),  # F#
            (255, 145, 42),  # G
            (196, 82, 235),  # G#
            (78, 214, 108),  # A
            (215, 130, 155), # A#
            (95, 165, 255),  # B
        ),
    ),
    "newton": (
        "Newton (Chromatic Rainbow)",
        (
            (240, 52, 52),   # C  - Red
            (250, 108, 42),  # C# - Red-Orange
            (255, 162, 36),  # D  - Orange
            (250, 214, 48),  # D# - Amber-Yellow
            (216, 238, 62),  # E  - Yellow-Green
            (116, 224, 84),  # F  - Green
            (52, 212, 164),  # F# - Teal
            (48, 192, 240),  # G  - Cyan
            (64, 132, 250),  # G# - Blue
            (108, 86, 245),  # A  - Indigo
            (168, 72, 238),  # A# - Purple
            (226, 68, 196),  # B  - Violet
        ),
    ),
    "neon": (
        "Neon Synesthesia",
        (
            (255, 48, 102),  # C  - Hot Crimson
            (255, 98, 24),   # C# - Electric Coral
            (255, 222, 28),  # D  - Laser Yellow
            (182, 255, 40),  # D# - Acid Lime
            (48, 255, 128),  # E  - Neon Mint
            (20, 248, 224),  # F  - Aqua Pulse
            (32, 192, 255),  # F# - Cyber Sky
            (72, 118, 255),  # G  - Cobalt Glow
            (148, 72, 255),  # G# - Ultraviolet
            (216, 56, 255),  # A  - Electric Orchid
            (255, 58, 204),  # A# - Magenta Spark
            (255, 120, 168), # B  - Neon Rose
        ),
    ),
}

_NEUTRAL_DIM_RGB = (135, 135, 145)
_HANN_CACHE: dict[int, np.ndarray] = {}


@dataclass(frozen=True)
class NoteEstimate:
    freq_hz: float
    midi: float
    pitch_class: int
    octave: int
    note_name: str
    confidence: float


SILENT_NOTE = NoteEstimate(0.0, 0.0, -1, 0, "", 0.0)


def _hann_window(n: int) -> np.ndarray:
    win = _HANN_CACHE.get(n)
    if win is None:
        win = np.hanning(n).astype(np.float32)
        _HANN_CACHE[n] = win
    return win


def freq_to_note(freq_hz: float) -> NoteEstimate:
    """Convert a frequency in Hz to the nearest equal-temperament note estimate."""
    if not math.isfinite(freq_hz) or freq_hz <= 0.0:
        return SILENT_NOTE
    midi = 69.0 + 12.0 * math.log2(freq_hz / 440.0)
    nearest = int(round(midi))
    pitch_class = nearest % 12
    octave = nearest // 12 - 1
    note_name = f"{NOTE_NAMES[pitch_class]}{octave}"
    return NoteEstimate(
        freq_hz=float(freq_hz),
        midi=float(midi),
        pitch_class=pitch_class,
        octave=octave,
        note_name=note_name,
        confidence=1.0,
    )


def note_to_rgb(pitch_class: int, octave: int = 4, palette: str = "scriabin") -> tuple[int, int, int]:
    """Map a pitch class and octave to an RGB color tuple using the requested palette."""
    if pitch_class < 0:
        return config.LINE_COLOR
    entry = PALETTES.get(palette, PALETTES["scriabin"])
    colors = entry[1]
    r, g, b = (float(c) for c in colors[pitch_class % 12])

    delta = max(-2, min(3, int(octave) - 4))
    if delta < 0:
        factor = 1.0 + 0.09 * delta
        r *= factor
        g *= factor
        b *= factor
    elif delta > 0:
        blend = 0.08 * delta
        r += (255.0 - r) * blend
        g += (255.0 - g) * blend
        b += (255.0 - b) * blend

    return (
        max(0, min(255, int(round(r)))),
        max(0, min(255, int(round(g)))),
        max(0, min(255, int(round(b)))),
    )


def _extract_centered_window(mono: np.ndarray, playhead: int, size: int) -> np.ndarray:
    buf = np.zeros(size, dtype=np.float32)
    n = int(mono.shape[0])
    if n <= 0 or size <= 0:
        return buf
    start = int(playhead) - size // 2
    a = max(start, 0)
    b = min(start + size, n)
    if b > a:
        buf[a - start:b - start] = mono[a:b]
    return buf


def _refine_peak_bin(log_spec: np.ndarray, idx: int) -> float:
    if idx <= 0 or idx >= log_spec.shape[0] - 1:
        return float(idx)
    y0 = float(log_spec[idx - 1])
    y1 = float(log_spec[idx])
    y2 = float(log_spec[idx + 1])
    denom = y0 - 2.0 * y1 + y2
    if abs(denom) < 1e-12:
        return float(idx)
    delta = 0.5 * (y0 - y2) / denom
    delta = max(-0.5, min(0.5, delta))
    return float(idx) + delta


def estimate_note(
    mono: np.ndarray,
    playhead: int,
    sr: int,
    period_samples: int = 0,
) -> NoteEstimate:
    """Estimate the dominant musical note around playhead using a windowed FFT."""
    if sr <= 0 or mono.size == 0:
        return SILENT_NOTE

    n_fft = config.CHROMESTHESIA_FFT_SIZE
    frame = _extract_centered_window(mono, playhead, n_fft)
    rms = float(np.sqrt(np.mean(frame * frame)))
    if rms < config.CHROMESTHESIA_MIN_RMS:
        return SILENT_NOTE

    windowed = frame * _hann_window(n_fft)
    spec = np.abs(np.fft.rfft(windowed))
    bin_hz = float(sr) / float(n_fft)

    lo = max(1, int(math.ceil(config.CHROMESTHESIA_MIN_HZ / bin_hz)))
    hi = min(spec.shape[0] - 1, int(math.floor(config.CHROMESTHESIA_MAX_HZ / bin_hz)))
    if hi <= lo:
        return SILENT_NOTE

    band = spec[lo:hi + 1]
    peak_offset = int(np.argmax(band))
    peak_bin = lo + peak_offset
    peak_mag = float(spec[peak_bin])
    if peak_mag <= 1e-12:
        return SILENT_NOTE

    # Check sub-harmonics to avoid locking onto the 2nd or 3rd harmonic.
    win_bin = peak_bin
    for div in (2, 3):
        sub_center = int(round(peak_bin / div))
        sub_lo = max(lo, sub_center - 1)
        sub_hi = min(hi, sub_center + 1)
        if sub_lo <= sub_hi:
            local_rel = int(np.argmax(spec[sub_lo:sub_hi + 1]))
            cand_bin = sub_lo + local_rel
            if cand_bin >= lo and float(spec[cand_bin]) >= 0.40 * peak_mag:
                win_bin = cand_bin
                break

    log_spec = np.log(spec + 1e-12)
    refined_bin = _refine_peak_bin(log_spec, win_bin)
    freq_hz = refined_bin * bin_hz

    # Prefer StemTracer's autocorrelation period frequency if the FFT peak is its 2x/3x harmonic.
    if period_samples > 0:
        p_freq = float(sr) / float(period_samples)
        if config.CHROMESTHESIA_MIN_HZ <= p_freq <= config.CHROMESTHESIA_MAX_HZ:
            ratio = freq_hz / p_freq
            for mult in (2, 3):
                if abs(ratio - mult) <= 0.08:
                    p_bin = int(round(p_freq / bin_hz))
                    p_lo = max(lo, p_bin - 2)
                    p_hi = min(hi, p_bin + 2)
                    if p_lo <= p_hi and float(np.max(spec[p_lo:p_hi + 1])) >= 0.15 * peak_mag:
                        freq_hz = p_freq
                        break

    median_mag = float(np.median(band))
    confidence = max(0.0, min(1.0, (peak_mag / (median_mag + 1e-12)) / 12.0))
    if confidence < 0.15:
        return SILENT_NOTE

    base = freq_to_note(freq_hz)
    if base.pitch_class < 0:
        return SILENT_NOTE
    return NoteEstimate(
        freq_hz=base.freq_hz,
        midi=base.midi,
        pitch_class=base.pitch_class,
        octave=base.octave,
        note_name=base.note_name,
        confidence=confidence,
    )


class ChromesthesiaTracker:
    """Tracks one stem's live note estimate and smoothly blended RGB color."""

    def __init__(self) -> None:
        self.note: NoteEstimate = SILENT_NOTE
        self._rgb: list[float] = [float(c) for c in config.LINE_COLOR]
        self._elapsed: float = config.CHROMESTHESIA_UPDATE_S
        self._initialized: bool = False

    def reset(self) -> None:
        self.note = SILENT_NOTE
        self._rgb = [float(c) for c in config.LINE_COLOR]
        self._elapsed = config.CHROMESTHESIA_UPDATE_S
        self._initialized = False

    def update(
        self,
        mono: np.ndarray,
        playhead: int,
        sr: int,
        period_samples: int,
        dt: float,
        palette: str = "scriabin",
        snap: bool = False,
        update_interval_s: float | None = None,
    ) -> tuple[int, int, int]:
        dt_val = max(float(dt), 0.0)
        interval = (
            config.CHROMESTHESIA_UPDATE_S
            if update_interval_s is None
            else max(0.0, float(update_interval_s))
        )
        self._elapsed += dt_val
        if snap or (not self._initialized) or self._elapsed >= interval:
            self._elapsed = 0.0
            self._initialized = True
            self.note = estimate_note(mono, playhead, sr, period_samples)

        if self.note.pitch_class >= 0:
            target = note_to_rgb(self.note.pitch_class, self.note.octave, palette)
        else:
            target = _NEUTRAL_DIM_RGB

        if snap:
            self._rgb = [float(c) for c in target]
        else:
            alpha = 1.0 - math.exp(-max(dt_val, 1e-3) / config.CHROMESTHESIA_SMOOTH_S)
            for ch in range(3):
                self._rgb[ch] += (float(target[ch]) - self._rgb[ch]) * alpha
        return self.current_rgb()

    def snap_palette(self, palette: str) -> tuple[int, int, int]:
        """Immediately snap current RGB to the active note in palette."""
        if self.note.pitch_class >= 0:
            target = note_to_rgb(self.note.pitch_class, self.note.octave, palette)
        else:
            target = _NEUTRAL_DIM_RGB
        self._rgb = [float(c) for c in target]
        return self.current_rgb()

    def current_rgb(self) -> tuple[int, int, int]:
        return (
            max(0, min(255, int(round(self._rgb[0])))),
            max(0, min(255, int(round(self._rgb[1])))),
            max(0, min(255, int(round(self._rgb[2])))),
        )

    def note_label(self) -> str:
        if self.note.pitch_class >= 0 and self.note.note_name:
            return f"{self.note.note_name} · {int(round(self.note.freq_hz))} Hz"
        return "—"
