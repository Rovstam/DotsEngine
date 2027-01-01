"""Fast, pure-NumPy, additive Dynamic Stems DSP engine."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

import cache
import config


class DynamicCancelled(Exception):
    """Raised when dynamic stem generation is cooperatively cancelled."""


@dataclass
class DynamicResult:
    song: cache.Song
    pruned: list[str]
    expanded: dict[str, list[str]]
    from_cache: bool = False
    saved_to_cache: bool = False

    def summary(self) -> str:
        n_stems = len(self.song.stems)
        if not self.pruned and not self.expanded:
            return f"{n_stems} stems from {self.song.model} (no pruning or splits needed)"
        parts = []
        if self.pruned:
            parts.append(f"pruned {len(self.pruned)} silent")
        if self.expanded:
            parts.append(f"split {', '.join(self.expanded)}")
        return f"{n_stems} dynamic stems from {self.song.model} ({'; '.join(parts)})"


def save_dynamic_cache(result: DynamicResult, *, replace_existing: bool = True) -> Path:
    """Persist a DynamicResult into the model-scoped dynamic stem cache."""
    final = cache.save_dynamic_stems(
        result.song,
        result.pruned,
        result.expanded,
        replace_existing=replace_existing,
    )
    result.saved_to_cache = True
    return final


def load_dynamic_cache(raw_song: cache.Song) -> DynamicResult | None:
    """Load cached dynamic stems for raw_song if complete, else return None."""
    if not cache.is_dynamic_complete(raw_song.sha, model=raw_song.model):
        return None
    song, pruned, expanded = cache.load_dynamic_stems(
        raw_song.sha,
        raw_song.path,
        model=raw_song.model,
        raw_song=raw_song,
    )
    return DynamicResult(
        song=song,
        pruned=pruned,
        expanded=expanded,
        from_cache=True,
        saved_to_cache=True,
    )


def _rms(audio: np.ndarray) -> float:
    if audio.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))


def _loudest_rms(audio: np.ndarray, sr: int) -> float:
    n = max(1, int(sr))
    return max((_rms(audio[i : i + n]) for i in range(0, len(audio), n)), default=0.0)


def _hann_periodic(n_fft: int) -> np.ndarray:
    return np.hanning(n_fft + 1)[:-1].astype(np.float32)


def _overlap_add_into(
    buf: np.ndarray,
    frames: np.ndarray,
    start_sample: int,
    hop: int,
    n_fft: int,
) -> None:
    """Overlap-add frames into buf starting at start_sample."""
    n_frames = frames.shape[0]
    if n_fft % hop == 0:
        step = n_fft // hop
        for j in range(step):
            seg = frames[:, j * hop : (j + 1) * hop]
            s = start_sample + j * hop
            e = s + n_frames * hop
            if buf.ndim == 1:
                buf[s:e] += seg.reshape(-1)
            else:
                buf[s:e] += seg.reshape(n_frames * hop, buf.shape[1])
    else:
        for i in range(n_frames):
            s = start_sample + i * hop
            buf[s : s + n_fft] += frames[i]


def _stft_apply_masks(
    stereo: np.ndarray,
    mask_fn,
    n_masks: int,
    *,
    n_fft: int | None = None,
    hop: int | None = None,
    chunk_frames: int = 256,
    halo_frames: int = 0,
    on_progress: Callable[[float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[np.ndarray]:
    """Apply complementary STFT masks to stereo audio with exact WOLA normalization.

    `mask_fn(xl, xr, core_start, core_end)` receives complex STFT frames for the extended
    window `[ext_start, ext_end)` and must return a sequence of `n_masks` real mask arrays
    of shape `(core_len, n_bins)` covering `xl[core_start:core_end]`.
    """
    n_fft = int(config.DYNAMIC_STFT_NFFT if n_fft is None else n_fft)
    hop = int(config.DYNAMIC_STFT_HOP if hop is None else hop)
    n_samples = int(stereo.shape[0])
    if n_samples == 0:
        return [np.zeros((0, 2), dtype=np.float32) for _ in range(n_masks)]

    win = _hann_periodic(n_fft)
    win_sq = (win * win).astype(np.float32)
    left_pad = n_fft // 2

    min_padded = n_samples + n_fft
    rem = (min_padded - n_fft) % hop
    extra = (hop - rem) % hop
    padded_len = min_padded + extra
    right_pad = padded_len - left_pad - n_samples
    n_frames = (padded_len - n_fft) // hop + 1

    padded = np.pad(stereo.astype(np.float32, copy=False), ((left_pad, right_pad), (0, 0)), mode="constant")
    padded_l = np.ascontiguousarray(padded[:, 0])
    padded_r = np.ascontiguousarray(padded[:, 1])

    outputs = [np.zeros((padded_len, 2), dtype=np.float32) for _ in range(n_masks)]
    norm = np.zeros(padded_len, dtype=np.float32)

    for start in range(0, n_frames, chunk_frames):
        if cancel_check is not None and cancel_check():
            raise DynamicCancelled()
        end = min(n_frames, start + chunk_frames)
        core_len = end - start
        ext_start = max(0, start - halo_frames)
        ext_end = min(n_frames, end + halo_frames)

        sample_start = ext_start * hop
        sample_end = (ext_end - 1) * hop + n_fft
        fl = sliding_window_view(padded_l[sample_start:sample_end], n_fft)[::hop]
        fr = sliding_window_view(padded_r[sample_start:sample_end], n_fft)[::hop]

        xl = np.fft.rfft(fl * win, axis=-1).astype(np.complex64, copy=False)
        xr = np.fft.rfft(fr * win, axis=-1).astype(np.complex64, copy=False)

        c0 = start - ext_start
        c1 = c0 + core_len
        masks = mask_fn(xl, xr, c0, c1)

        xl_core = xl[c0:c1]
        xr_core = xr[c0:c1]
        out_sample_start = start * hop

        for i in range(n_masks):
            m = masks[i]
            yl = np.fft.irfft(xl_core * m, n=n_fft, axis=-1).astype(np.float32, copy=False) * win
            yr = np.fft.irfft(xr_core * m, n=n_fft, axis=-1).astype(np.float32, copy=False) * win
            y = np.stack((yl, yr), axis=-1)
            _overlap_add_into(outputs[i], y, out_sample_start, hop, n_fft)

        _overlap_add_into(norm, np.broadcast_to(win_sq, (core_len, n_fft)), out_sample_start, hop, n_fft)
        if on_progress is not None:
            on_progress(end / n_frames)

    inv_norm = (1.0 / np.maximum(norm[left_pad : left_pad + n_samples], 1e-8))[:, None]
    result = []
    for out in outputs:
        sliced = out[left_pad : left_pad + n_samples]
        sliced *= inv_norm
        result.append(np.ascontiguousarray(sliced, dtype=np.float32))
    return result


def _split_drums_low_high(
    stereo: np.ndarray,
    sr: int,
    min_ratio: float,
    *,
    on_progress: Callable[[float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[tuple[str, np.ndarray]] | None:
    if cancel_check is not None and cancel_check():
        raise DynamicCancelled()
    parent_rms = _rms(stereo)
    if parent_rms <= 0.0:
        return None

    n_fft = int(config.DYNAMIC_STFT_NFFT)
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sr)).astype(np.float32)
    fc = float(config.DYNAMIC_DRUMS_CROSSOVER_HZ)
    lo = fc * 0.72
    hi = fc * 1.35

    m_low = np.ones_like(freqs, dtype=np.float32)
    band = (freqs >= lo) & (freqs <= hi)
    m_low[band] = (0.5 * (1.0 + np.cos(np.pi * (freqs[band] - lo) / (hi - lo)))).astype(np.float32)
    m_low[freqs > hi] = 0.0
    m_high = (1.0 - m_low).astype(np.float32)

    def mask_fn(_xl, _xr, c0, c1):
        core_len = c1 - c0
        return (
            np.broadcast_to(m_low, (core_len, m_low.shape[0])),
            np.broadcast_to(m_high, (core_len, m_high.shape[0])),
        )

    low, high = _stft_apply_masks(
        stereo,
        mask_fn,
        2,
        n_fft=n_fft,
        chunk_frames=512,
        halo_frames=0,
        on_progress=on_progress,
        cancel_check=cancel_check,
    )
    if _rms(low) < min_ratio * parent_rms or _rms(high) < min_ratio * parent_rms:
        return None
    return [("drums_low", low), ("drums_high", high)]


def _split_hpss(
    stereo: np.ndarray,
    sr: int,
    base_name: str,
    min_ratio: float,
    *,
    on_progress: Callable[[float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[tuple[str, np.ndarray]] | None:
    del sr
    if cancel_check is not None and cancel_check():
        raise DynamicCancelled()
    parent_rms = _rms(stereo)
    if parent_rms <= 0.0:
        return None

    kernel = int(config.DYNAMIC_HPSS_KERNEL)
    if kernel % 2 == 0:
        kernel += 1
    half = kernel // 2

    def mask_fn(xl, xr, c0, c1):
        mag = np.sqrt(
            (xl.real * xl.real + xl.imag * xl.imag) + (xr.real * xr.real + xr.imag * xr.imag)
        ).astype(np.float32, copy=False)
        core_len = c1 - c0

        pad_top = max(0, half - c0)
        pad_bot = max(0, (c1 + half) - mag.shape[0])
        t_start = max(0, c0 - half)
        t_end = min(mag.shape[0], c1 + half)
        mag_t = mag[t_start:t_end]
        if pad_top or pad_bot:
            mag_t = np.pad(mag_t, ((pad_top, pad_bot), (0, 0)), mode="edge")
        win_t = sliding_window_view(mag_t, kernel, axis=0)
        harm = np.partition(win_t, half, axis=-1)[..., half]

        mag_core = mag[c0:c1]
        mag_f = np.pad(mag_core, ((0, 0), (half, half)), mode="edge")
        win_f = sliding_window_view(mag_f, kernel, axis=1)
        perc = np.partition(win_f, half, axis=-1)[..., half]

        # Guard shape in case of rounding/padding edge case
        harm = harm[:core_len]
        h2 = harm * harm
        p2 = perc * perc
        m_harm = (h2 / (h2 + p2 + 1e-12)).astype(np.float32, copy=False)
        m_perc = (1.0 - m_harm).astype(np.float32, copy=False)
        return (m_harm, m_perc)

    harm, perc = _stft_apply_masks(
        stereo,
        mask_fn,
        2,
        chunk_frames=256,
        halo_frames=half,
        on_progress=on_progress,
        cancel_check=cancel_check,
    )
    if _rms(harm) < min_ratio * parent_rms or _rms(perc) < min_ratio * parent_rms:
        return None
    return [(f"{base_name}_harm", harm), (f"{base_name}_perc", perc)]


def _split_stereo_pan(
    stereo: np.ndarray,
    sr: int,
    base_name: str,
    min_ratio: float,
    side_ratio: float,
    *,
    on_progress: Callable[[float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[tuple[str, np.ndarray]] | None:
    del sr
    if cancel_check is not None and cancel_check():
        raise DynamicCancelled()
    parent_rms = _rms(stereo)
    if parent_rms <= 0.0:
        return None

    mid = 0.5 * (stereo[:, 0] + stereo[:, 1])
    side = 0.5 * (stereo[:, 0] - stereo[:, 1])
    if _rms(side) < side_ratio * max(_rms(mid), 1e-12):
        return None

    def mask_fn(xl, xr, c0, c1):
        al = np.abs(xl[c0:c1])
        ar = np.abs(xr[c0:c1])
        pan = (ar - al) / (al + ar + 1e-12)
        m_left = np.square(np.clip((-pan - 0.15) / 0.5, 0.0, 1.0)).astype(np.float32, copy=False)
        m_right = np.square(np.clip((pan - 0.15) / 0.5, 0.0, 1.0)).astype(np.float32, copy=False)
        m_center = (1.0 - m_left - m_right).astype(np.float32, copy=False)
        return (m_left, m_center, m_right)

    left, center, right = _stft_apply_masks(
        stereo,
        mask_fn,
        3,
        chunk_frames=512,
        halo_frames=0,
        on_progress=on_progress,
        cancel_check=cancel_check,
    )
    candidates = [
        (f"{base_name}_left", left),
        (f"{base_name}_center", center),
        (f"{base_name}_right", right),
    ]
    threshold = min_ratio * parent_rms
    active = [(name, audio) for name, audio in candidates if _rms(audio) >= threshold]
    if len(active) < 2:
        return None

    if len(active) == 2:
        active_names = {name for name, _ in active}
        dropped = next(audio for name, audio in candidates if name not in active_names)
        share = (dropped * 0.5).astype(np.float32, copy=False)
        active = [
            (name, np.ascontiguousarray(audio + share, dtype=np.float32))
            for name, audio in active
        ]

    return active


def _replace_stem_inplace(
    entries: list[tuple[str, np.ndarray]],
    target_name: str,
    replacement: list[tuple[str, np.ndarray]],
) -> None:
    for idx, (name, _) in enumerate(entries):
        if name == target_name:
            entries[idx : idx + 1] = replacement
            return


def build_dynamic_stems(
    song: cache.Song,
    *,
    max_stems: int | None = None,
    on_progress: Callable[[float, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> DynamicResult:
    """Prune silent stems and adaptively sub-split active stems within max_stems.

    Guaranteed additive: summing all resulting stems reconstructs the kept stems'
    sum to within float32 rounding error (atol < 1e-4).
    """
    def _emit(frac: float, stage: str) -> None:
        if on_progress is not None:
            on_progress(min(max(float(frac), 0.0), 1.0), stage)

    def _check_cancel() -> None:
        if cancel_check is not None and cancel_check():
            raise DynamicCancelled()

    max_stems = int(config.DYNAMIC_MAX_STEMS if max_stems is None else max_stems)
    min_ratio = float(config.DYNAMIC_SPLIT_MIN_RATIO)
    side_ratio = float(config.DYNAMIC_STEREO_SIDE_RATIO)

    _emit(0.02, "Checking silent stems...")

    # Step 1: Auto-prune silent stems
    if song.stereo:
        mix = np.zeros_like(song.stereo[0], dtype=np.float32)
        for arr in song.stereo:
            mix += arr
        mix_rms = _rms(mix)
    else:
        mix_rms = 0.0

    prune_thresh = max(float(config.DYNAMIC_MIN_RMS), mix_rms * float(config.DYNAMIC_REL_RATIO))
    kept: list[tuple[str, np.ndarray]] = []
    pruned: list[str] = []
    for name, arr in zip(song.stems, song.stereo):
        if _loudest_rms(arr, song.sr) >= prune_thresh:
            kept.append((name, arr))
        else:
            pruned.append(name)

    # Safety: never prune every stem
    if not kept:
        kept = list(zip(song.stems, song.stereo))
        pruned = []

    _check_cancel()

    # Step 2: Adaptive sub-splitting within slot budget
    slots_left = max(0, max_stems - len(kept))
    expanded: dict[str, list[str]] = {}
    entries = list(kept)

    def lookup(stem_name: str) -> np.ndarray | None:
        for name, arr in entries:
            if name == stem_name:
                return arr
        return None

    stage_units: dict[str, int] = {}
    unit_cursor = 0
    for candidate, weight in (("drums", 1), ("other", 2), ("guitar", 1), ("piano", 1)):
        if lookup(candidate) is not None:
            stage_units[candidate] = unit_cursor
            unit_cursor += weight
    total_units = max(1, unit_cursor)

    def _stage_progress(unit_idx: int, label: str) -> Callable[[float], None]:
        return lambda p, u0=unit_idx, stage=label: _emit(0.05 + 0.91 * (u0 + p) / total_units, stage)

    # 1. drums -> drums_low / drums_high (+1 slot)
    if slots_left >= 1:
        drums_audio = lookup("drums")
        if drums_audio is not None:
            parts = _split_drums_low_high(
                drums_audio,
                song.sr,
                min_ratio,
                on_progress=_stage_progress(stage_units["drums"], "Splitting Drums (Low / High)..."),
                cancel_check=cancel_check,
            )
            if parts is not None and len(parts) - 1 <= slots_left:
                _replace_stem_inplace(entries, "drums", parts)
                expanded["drums"] = [p[0] for p in parts]
                slots_left -= len(parts) - 1

    # 2. other -> HPSS (+1 slot), then stereo pan on other_harm (or other if HPSS didn't split)
    if slots_left >= 1:
        other_audio = lookup("other")
        if other_audio is not None:
            other_unit = stage_units["other"]
            other_hpss = _split_hpss(
                other_audio,
                song.sr,
                "other",
                min_ratio,
                on_progress=_stage_progress(other_unit, "Splitting Other (Harm / Perc)..."),
                cancel_check=cancel_check,
            )
            if other_hpss is not None and len(other_hpss) - 1 <= slots_left:
                _replace_stem_inplace(entries, "other", other_hpss)
                expanded["other"] = [p[0] for p in other_hpss]
                slots_left -= len(other_hpss) - 1

                if slots_left >= 1:
                    harm_name, harm_audio = other_hpss[0]
                    harm_pan = _split_stereo_pan(
                        harm_audio,
                        song.sr,
                        harm_name,
                        min_ratio,
                        side_ratio,
                        on_progress=_stage_progress(other_unit + 1, "Splitting Other Harm (L / C / R)..."),
                        cancel_check=cancel_check,
                    )
                    if harm_pan is not None and len(harm_pan) - 1 <= slots_left:
                        _replace_stem_inplace(entries, harm_name, harm_pan)
                        new_other = []
                        for sub in expanded["other"]:
                            if sub == harm_name:
                                new_other.extend(p[0] for p in harm_pan)
                            else:
                                new_other.append(sub)
                        expanded["other"] = new_other
                        slots_left -= len(harm_pan) - 1
            else:
                other_pan = _split_stereo_pan(
                    other_audio,
                    song.sr,
                    "other",
                    min_ratio,
                    side_ratio,
                    on_progress=_stage_progress(other_unit + 1, "Splitting Other (L / C / R)..."),
                    cancel_check=cancel_check,
                )
                if other_pan is not None and len(other_pan) - 1 <= slots_left:
                    _replace_stem_inplace(entries, "other", other_pan)
                    expanded["other"] = [p[0] for p in other_pan]
                    slots_left -= len(other_pan) - 1

    # 3. guitar -> stereo pan
    if slots_left >= 1:
        guitar_audio = lookup("guitar")
        if guitar_audio is not None:
            parts = _split_stereo_pan(
                guitar_audio,
                song.sr,
                "guitar",
                min_ratio,
                side_ratio,
                on_progress=_stage_progress(stage_units["guitar"], "Splitting Guitar (L / C / R)..."),
                cancel_check=cancel_check,
            )
            if parts is not None and len(parts) - 1 <= slots_left:
                _replace_stem_inplace(entries, "guitar", parts)
                expanded["guitar"] = [p[0] for p in parts]
                slots_left -= len(parts) - 1

    # 4. piano -> stereo pan
    if slots_left >= 1:
        piano_audio = lookup("piano")
        if piano_audio is not None:
            parts = _split_stereo_pan(
                piano_audio,
                song.sr,
                "piano",
                min_ratio,
                side_ratio,
                on_progress=_stage_progress(stage_units["piano"], "Splitting Piano (L / C / R)..."),
                cancel_check=cancel_check,
            )
            if parts is not None and len(parts) - 1 <= slots_left:
                _replace_stem_inplace(entries, "piano", parts)
                expanded["piano"] = [p[0] for p in parts]
                slots_left -= len(parts) - 1

    _emit(0.98, "Finalizing dynamic stems...")
    stems = tuple(name for name, _ in entries)
    stereo_out = [np.ascontiguousarray(arr, dtype=np.float32) for _, arr in entries]
    mono_out = [np.ascontiguousarray(arr.mean(axis=1, dtype=np.float32), dtype=np.float32) for arr in stereo_out]
    frames = stereo_out[0].shape[0] if stereo_out else 0
    new_song = cache.Song(
        sha=song.sha,
        path=song.path,
        title=song.title,
        duration=frames / song.sr if song.sr else song.duration,
        sr=song.sr,
        stereo=stereo_out,
        mono=mono_out,
        model=song.model,
        stems=stems,
    )
    _emit(1.0, "Done")
    return DynamicResult(song=new_song, pruned=pruned, expanded=expanded)
