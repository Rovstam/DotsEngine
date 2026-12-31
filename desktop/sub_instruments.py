"""Pure-NumPy Sub-Instrument Discovery & Cross-Box Isolation DSP backend.

No Qt imports so it stays decoupled from the UI and easy to test headlessly.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

import config
import dynamic
import stage2

_EPS = 1e-10
_DONOR_SKIP_BASES = frozenset({"drums", "bass", "vocals", "sfx", "pitched_perc"})
_DONOR_STRIP_SUFFIXES = ("_left", "_center", "_right", "_harm", "_residual", "_low", "_high")


class SubInstrumentCancelled(Exception):
    """Raised when sub-instrument discovery or isolation is cooperatively cancelled."""


@dataclass
class SubInstrumentCandidate:
    """One discovered sub-instrument component with preview snippet and metadata."""

    index: int
    suggested_name: str
    description: str
    energy_share: float
    centroid_hz: float
    attack_sharpness: float
    flatness: float
    preview_start_s: float
    preview_end_s: float
    preview_stereo: np.ndarray  # (frames, 2) float32
    default_selected: bool = True


@dataclass
class DiscoveryResult:
    """Output of pure-NumPy NMF sub-instrument discovery on a source stem."""

    source_stem: str
    sr: int
    n_fft: int
    hop: int
    frames: int
    W: np.ndarray       # (n_bins, K) float32 normalized spectral templates
    H_pool: np.ndarray  # (K, T_pool) float32
    pool_factor: int
    candidates: list[SubInstrumentCandidate]


@dataclass
class CrossBoxExtractionResult:
    """Output of cross-box isolation for one selected sub-instrument."""

    instrument_name: str
    stem_key: str
    source_stem: str
    donor_stems: tuple[str, ...]
    target_stereo: np.ndarray    # (frames, 2) float32
    residual_stereo: np.ndarray  # (frames, 2) float32
    donor_pulled: dict[str, np.ndarray]
    sr: int
    backend: str


def _coerce_stereo(audio: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        return np.ascontiguousarray(np.stack([arr, arr], axis=1), dtype=np.float32)
    if arr.ndim == 2:
        if arr.shape[1] == 1:
            return np.ascontiguousarray(np.repeat(arr, 2, axis=1), dtype=np.float32)
        if arr.shape[1] > 2:
            return np.ascontiguousarray(arr[:, :2], dtype=np.float32)
        return np.ascontiguousarray(arr, dtype=np.float32)
    raise ValueError(f"Expected 1D or 2D audio array, got shape {arr.shape}")


def _strip_donor_suffixes(stem: str) -> str:
    base = stem
    changed = True
    while changed:
        changed = False
        for suffix in _DONOR_STRIP_SUFFIXES:
            if base.endswith(suffix) and len(base) > len(suffix):
                base = base[: -len(suffix)]
                changed = True
                break
    return base


def default_donor_stems(all_stems: Sequence[str], source_stem: str) -> list[str]:
    """Select default donor stems for cross-box isolation, preserving stem order."""
    allowed_bases = frozenset(config.SUBINST_DEFAULT_DONOR_BASES)
    donors: list[str] = []
    seen: set[str] = set()
    for stem in all_stems:
        if stem in seen:
            continue
        if stem == source_stem:
            donors.append(stem)
            seen.add(stem)
            continue
        if stem.endswith("_perc"):
            continue
        base = _strip_donor_suffixes(stem)
        if base in _DONOR_SKIP_BASES:
            continue
        if base in allowed_bases:
            donors.append(stem)
            seen.add(stem)
    return donors


def _wola_framing(n_samples: int, n_fft: int, hop: int) -> tuple[int, int, int, int]:
    """Return (left_pad, right_pad, padded_len, n_frames) matching dynamic.py."""
    left_pad = n_fft // 2
    min_padded = n_samples + n_fft
    rem = (min_padded - n_fft) % hop
    extra = (hop - rem) % hop
    padded_len = min_padded + extra
    right_pad = padded_len - left_pad - n_samples
    n_frames = (padded_len - n_fft) // hop + 1
    return left_pad, right_pad, padded_len, n_frames


def _pad_stereo(stereo: np.ndarray, left_pad: int, right_pad: int) -> tuple[np.ndarray, np.ndarray]:
    padded = np.pad(stereo, ((left_pad, right_pad), (0, 0)), mode="constant")
    return np.ascontiguousarray(padded[:, 0]), np.ascontiguousarray(padded[:, 1])


def _stft_chunk(
    padded_l: np.ndarray,
    padded_r: np.ndarray,
    win: np.ndarray,
    start_frame: int,
    end_frame: int,
    n_fft: int,
    hop: int,
) -> tuple[np.ndarray, np.ndarray]:
    s0 = start_frame * hop
    s1 = (end_frame - 1) * hop + n_fft
    fl = sliding_window_view(padded_l[s0:s1], n_fft)[::hop]
    fr = sliding_window_view(padded_r[s0:s1], n_fft)[::hop]
    xl = np.fft.rfft(fl * win, axis=-1).astype(np.complex64, copy=False)
    xr = np.fft.rfft(fr * win, axis=-1).astype(np.complex64, copy=False)
    return xl, xr


def _power_mag(xl: np.ndarray, xr: np.ndarray) -> np.ndarray:
    return np.sqrt(
        (xl.real * xl.real + xl.imag * xl.imag) + (xr.real * xr.real + xr.imag * xr.imag)
    ).astype(np.float32, copy=False)


def _compute_pooled_magnitude(
    stereo: np.ndarray,
    n_fft: int,
    hop: int,
    max_frames: int,
    *,
    chunk_frames: int = 256,
    on_progress: Callable[[float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[np.ndarray, int]:
    """Compute phase-safe mono STFT magnitude (n_bins, T_pool) pooled to <= max_frames."""
    n_samples = int(stereo.shape[0])
    win = dynamic._hann_periodic(n_fft)
    left_pad, right_pad, _padded_len, n_frames = _wola_framing(n_samples, n_fft, hop)
    padded_l, padded_r = _pad_stereo(stereo, left_pad, right_pad)
    n_bins = n_fft // 2 + 1
    pool_factor = max(1, math.ceil(n_frames / max(1, max_frames)))
    t_pool = math.ceil(n_frames / pool_factor)
    v_pool = np.zeros((n_bins, t_pool), dtype=np.float32)
    counts = np.zeros(t_pool, dtype=np.float32)

    for start in range(0, n_frames, chunk_frames):
        if cancel_check is not None and cancel_check():
            raise SubInstrumentCancelled()
        end = min(n_frames, start + chunk_frames)
        xl, xr = _stft_chunk(padded_l, padded_r, win, start, end, n_fft, hop)
        mag = _power_mag(xl, xr)  # (T_c, n_bins)
        p_indices = np.arange(start, end, dtype=np.intp) // pool_factor
        np.add.at(v_pool.T, p_indices, mag)
        np.add.at(counts, p_indices, 1.0)
        if on_progress is not None:
            on_progress(end / n_frames)

    inv_counts = 1.0 / np.maximum(counts, 1.0)
    v_pool *= inv_counts[None, :]
    return v_pool, pool_factor


def _init_band_templates(
    n_bins: int,
    k_init: int,
    freqs: np.ndarray,
    rng: np.random.Generator,
) -> np.ndarray:
    """Create deterministic band-biased spectral templates (n_bins, k_init)."""
    sr_nyq = max(float(freqs[-1]), 1.0)
    bands = (
        (20.0, 200.0),          # sub-bass / low
        (180.0, 700.0),         # low-mid
        (600.0, 2200.0),        # mid
        (1800.0, 6000.0),       # high-mid
        (4500.0, sr_nyq),       # high
        (100.0, sr_nyq),        # broad / transient
    )
    W = np.empty((n_bins, k_init), dtype=np.float32)
    log_f = np.log2(np.maximum(freqs, 20.0))
    for k in range(k_init):
        lo, hi = bands[k % len(bands)]
        lo_log = math.log2(max(20.0, lo))
        hi_log = math.log2(max(lo + 1.0, hi))
        if k == 5:
            # Broad template for percussive / transient energy
            profile = np.ones(n_bins, dtype=np.float32) * 0.6
        else:
            center = 0.5 * (lo_log + hi_log)
            sigma = max(0.35, 0.45 * (hi_log - lo_log))
            profile = np.exp(-0.5 * np.square((log_f - center) / sigma)).astype(np.float32)
        noise = rng.uniform(0.0, 0.08, size=n_bins).astype(np.float32)
        col = profile + 0.05 + noise
        col /= float(col.sum()) + _EPS
        W[:, k] = col
    return W


def _kl_nmf_update(
    V: np.ndarray,
    W: np.ndarray,
    H: np.ndarray,
    iters: int,
    *,
    update_w: bool = True,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Run deterministic KL-divergence NMF multiplicative updates."""
    for _ in range(iters):
        if cancel_check is not None and cancel_check():
            raise SubInstrumentCancelled()
        wh = W @ H + _EPS
        ratio = V / wh
        w_sum = W.sum(axis=0, keepdims=True).T + _EPS
        H *= (W.T @ ratio) / w_sum
        np.maximum(H, 0.0, out=H)

        if update_w:
            wh = W @ H + _EPS
            ratio = V / wh
            h_sum = H.sum(axis=1, keepdims=True).T + _EPS
            W *= (ratio @ H.T) / h_sum
            np.maximum(W, 0.0, out=W)
            col_norm = W.sum(axis=0, keepdims=True) + _EPS
            W /= col_norm
            H *= col_norm.T
    return W, H


def _component_features(
    w_col: np.ndarray,
    h_row: np.ndarray,
    freqs: np.ndarray,
    total_energy: float,
) -> tuple[float, float, float, float]:
    """Return (centroid_hz, flatness, attack_sharpness, energy_share)."""
    w_prob = w_col / (float(w_col.sum()) + _EPS)
    centroid_hz = float(np.sum(freqs * w_prob))

    w_max = float(w_col.max())
    active = w_col > (1e-4 * w_max + _EPS)
    vals = w_col[active] if np.any(active) else w_col
    geom = math.exp(float(np.mean(np.log(np.maximum(vals, _EPS)))))
    arith = float(np.mean(vals)) + _EPS
    flatness = max(0.0, min(1.0, geom / arith))

    if h_row.size > 1:
        pos_flux = np.maximum(0.0, np.diff(h_row))
        attack_sharpness = float(pos_flux.mean() / (float(h_row.mean()) + _EPS))
    else:
        attack_sharpness = 0.0

    comp_energy = float(h_row.sum())
    energy_share = comp_energy / (total_energy + _EPS)
    return centroid_hz, flatness, attack_sharpness, energy_share


def _merge_similar_components(
    W: np.ndarray,
    H: np.ndarray,
    k_max: int,
    sim_threshold: float = 0.85,
) -> tuple[np.ndarray, np.ndarray]:
    """Iteratively merge overly similar components (cosine sim > threshold) until <= k_max."""
    while W.shape[1] > 1:
        norms = np.linalg.norm(W, axis=0, keepdims=True) + _EPS
        wn = W / norms
        sim = wn.T @ wn
        np.fill_diagonal(sim, -1.0)
        flat_idx = int(np.argmax(sim))
        i, j = divmod(flat_idx, sim.shape[1])
        if i > j:
            i, j = j, i
        max_sim = float(sim[i, j])
        if max_sim <= sim_threshold and W.shape[1] <= k_max:
            break

        ei = float(H[i].sum()) + _EPS
        ej = float(H[j].sum()) + _EPS
        w_new = (ei * W[:, i] + ej * W[:, j]) / (ei + ej)
        w_new /= float(w_new.sum()) + _EPS
        h_new = H[i] + H[j]

        keep = [idx for idx in range(W.shape[1]) if idx != j]
        W = W[:, keep].copy()
        H = H[keep, :].copy()
        W[:, i] = w_new
        H[i, :] = h_new
    return W, H


def _suggest_name(centroid_hz: float, flatness: float, attack_sharpness: float) -> str:
    if flatness > 0.55:
        return "Shimmer / Air Synth" if centroid_hz >= 4500.0 else "Noise / Atmosphere"
    if attack_sharpness > 0.45 and flatness > 0.35:
        return "Percussive / Transient"
    if attack_sharpness > 0.35:
        if centroid_hz >= 3500.0:
            return "High Bell / Pluck"
        if centroid_hz >= 1500.0:
            return "Bright Pluck / Keys"
        if centroid_hz >= 450.0:
            return "Mid Pluck / Strum"
        return "Low Perc / Sub Hit"
    if attack_sharpness > 0.18:
        if centroid_hz >= 3500.0:
            return "High Lead Synth"
        if centroid_hz >= 1500.0:
            return "Bright Lead Synth"
        if centroid_hz >= 450.0:
            return "Mid Keys / Guitar"
        return "Low Warm Pad"
    if centroid_hz >= 4500.0:
        return "Shimmer / Air Synth"
    if centroid_hz >= 1500.0:
        return "Bright Pad / Strings"
    if centroid_hz >= 450.0:
        return "Warm Pad / Synth"
    return "Low Warm Pad"


def _format_description(
    centroid_hz: float,
    attack_sharpness: float,
    energy_share: float,
    preview_start_s: float,
) -> str:
    if centroid_hz >= 1000.0:
        freq_str = f"~{centroid_hz / 1000.0:.1f} kHz"
    else:
        freq_str = f"~{int(round(centroid_hz))} Hz"

    if attack_sharpness > 0.45:
        char_str = "Percussive"
    elif attack_sharpness > 0.30:
        char_str = "Plucky"
    elif attack_sharpness > 0.16:
        char_str = "Dynamic"
    else:
        char_str = "Sustained"

    pct = int(round(max(0.0, min(1.0, energy_share)) * 100.0))
    total_s = max(0, int(round(preview_start_s)))
    mm, ss = divmod(total_s, 60)
    return f"{freq_str} · {char_str} · {pct}% energy · Best @ {mm:02d}:{ss:02d}"


def _best_preview_window(
    H_pool: np.ndarray,
    comp_idx: int,
    sr: int,
    hop: int,
    pool_factor: int,
    duration_s: float,
    preview_s: float,
) -> tuple[float, float]:
    win_s = min(max(0.25, preview_s), duration_s)
    if duration_s <= 0.0:
        return 0.0, 0.0
    t_pool = H_pool.shape[1]
    if t_pool == 0:
        return 0.0, win_s

    step_s = (hop * pool_factor) / float(sr)
    win_t = max(1, min(t_pool, int(round(win_s / max(step_s, 1e-6)))))

    e_k = H_pool[comp_idx].astype(np.float64)
    e_total = H_pool.sum(axis=0).astype(np.float64)
    exclusivity = e_k / (e_total + 1e-12)
    score = e_k * np.power(exclusivity, 1.5)

    cs = np.empty(t_pool + 1, dtype=np.float64)
    cs[0] = 0.0
    np.cumsum(score, out=cs[1:])
    win_scores = cs[win_t:] - cs[:-win_t]
    best_t = int(np.argmax(win_scores)) if win_scores.size > 0 else 0

    start_s = min(max(0.0, best_t * step_s), max(0.0, duration_s - win_s))
    end_s = min(duration_s, start_s + win_s)
    return start_s, end_s


def _render_preview_snippet(
    snippet: np.ndarray,
    W: np.ndarray,
    comp_idx: int,
    n_fft: int,
    hop: int,
) -> np.ndarray:
    """Isolate component comp_idx in a short stereo snippet via Wiener NMF masking."""
    if snippet.shape[0] == 0 or W.shape[1] == 0:
        return np.zeros((snippet.shape[0], 2), dtype=np.float32)

    k_count = W.shape[1]

    def mask_fn(xl: np.ndarray, xr: np.ndarray, c0: int, c1: int):
        v = _power_mag(xl[c0:c1], xr[c0:c1]).T  # (n_bins, T_c)
        mean_v = float(v.mean()) if v.size else 1.0
        h = np.full((k_count, v.shape[1]), max(mean_v, _EPS), dtype=np.float32)
        _kl_nmf_update(v, W, h, iters=8, update_w=False)
        denom = np.zeros_like(v, dtype=np.float32)
        target_p = None
        for k in range(k_count):
            p = np.square(W[:, k : k + 1] * h[k : k + 1, :])
            denom += p
            if k == comp_idx:
                target_p = p
        mask = (target_p / (denom + 1e-12)).T.astype(np.float32, copy=False)
        return (mask,)

    (out,) = dynamic._stft_apply_masks(
        snippet,
        mask_fn,
        1,
        n_fft=n_fft,
        hop=hop,
        chunk_frames=512,
        halo_frames=0,
    )
    return out


def discover_sub_instruments(
    stereo: np.ndarray,
    sr: int,
    source_stem: str,
    *,
    max_components: int | None = None,
    preview_seconds: float | None = None,
    on_progress: Callable[[float, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> DiscoveryResult:
    """Discover distinct sub-instruments inside a stereo stem using pure-NumPy NMF."""
    def _emit(frac: float, stage: str) -> None:
        if on_progress is not None:
            on_progress(min(max(float(frac), 0.0), 1.0), stage)

    def _check_cancel() -> None:
        if cancel_check is not None and cancel_check():
            raise SubInstrumentCancelled()

    arr = _coerce_stereo(stereo)
    rate = int(sr)
    if rate <= 0:
        raise ValueError(f"Invalid sample rate: {sr}")
    n_fft = int(config.SUBINST_NMF_NFFT)
    hop = int(config.SUBINST_NMF_HOP)
    n_bins = n_fft // 2 + 1
    n_samples = int(arr.shape[0])

    def _empty_result() -> DiscoveryResult:
        return DiscoveryResult(
            source_stem=source_stem,
            sr=rate,
            n_fft=n_fft,
            hop=hop,
            frames=n_samples,
            W=np.zeros((n_bins, 0), dtype=np.float32),
            H_pool=np.zeros((0, 0), dtype=np.float32),
            pool_factor=1,
            candidates=[],
        )

    if n_samples == 0 or dynamic._rms(arr) < 1e-6:
        _emit(1.0, "Source stem is silent")
        return _empty_result()

    _emit(0.05, "Analyzing spectrum...")
    v_pool, pool_factor = _compute_pooled_magnitude(
        arr,
        n_fft,
        hop,
        int(config.SUBINST_NMF_MAX_FRAMES),
        on_progress=lambda p: _emit(0.05 + 0.35 * p, "Analyzing spectrum..."),
        cancel_check=cancel_check,
    )
    total_v = float(v_pool.sum())
    if total_v < 1e-7 or v_pool.shape[1] == 0:
        _emit(1.0, "Source stem is silent")
        return _empty_result()

    _check_cancel()
    _emit(0.45, "Discovering sub-instruments...")

    k_max = max(2, min(int(config.SUBINST_MAX_COMPONENTS if max_components is None else max_components), 4))
    k_init = min(6, k_max + 2)
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(rate)).astype(np.float32)

    rng = np.random.default_rng(42)
    W = _init_band_templates(n_bins, k_init, freqs, rng)
    mean_v = max(float(v_pool.mean()), _EPS)
    H = (rng.uniform(0.1, 1.0, size=(k_init, v_pool.shape[1])).astype(np.float32)) * mean_v

    W, H = _kl_nmf_update(
        v_pool,
        W,
        H,
        int(config.SUBINST_NMF_ITERS),
        update_w=True,
        cancel_check=cancel_check,
    )

    _emit(0.70, "Merging & ranking components...")
    W, H = _merge_similar_components(W, H, k_max=k_max, sim_threshold=0.85)

    # Prune tiny components below SUBINST_MIN_ENERGY_SHARE
    energies = H.sum(axis=1)
    total_energy = float(energies.sum())
    if total_energy <= _EPS:
        _emit(1.0, "No components found")
        return _empty_result()

    shares = energies / total_energy
    min_share = float(config.SUBINST_MIN_ENERGY_SHARE)
    order = np.argsort(-shares)
    keep = [int(i) for i in order if float(shares[i]) >= min_share]
    min_keep = 2 if W.shape[1] >= 2 else 1
    if len(keep) < min_keep:
        keep = [int(i) for i in order[:min_keep]]

    W = np.ascontiguousarray(W[:, keep], dtype=np.float32)
    H = np.ascontiguousarray(H[keep, :], dtype=np.float32)

    # Fast refinement pass on final K components
    W, H = _kl_nmf_update(
        v_pool,
        W,
        H,
        8,
        update_w=True,
        cancel_check=cancel_check,
    )

    # Sort final components by energy_share descending
    energies = H.sum(axis=1)
    total_energy = float(energies.sum()) + _EPS
    sort_idx = np.argsort(-energies)
    W = np.ascontiguousarray(W[:, sort_idx], dtype=np.float32)
    H = np.ascontiguousarray(H[sort_idx, :], dtype=np.float32)

    k_final = W.shape[1]
    duration_s = n_samples / float(rate)
    preview_s = float(config.SUBINST_PREVIEW_SECONDS if preview_seconds is None else preview_seconds)

    _emit(0.80, "Rendering preview snippets...")
    name_counts: dict[str, int] = {}
    candidates: list[SubInstrumentCandidate] = []
    for k in range(k_final):
        _check_cancel()
        centroid_hz, flatness, attack_sharpness, energy_share = _component_features(
            W[:, k], H[k], freqs, total_energy
        )
        base_name = _suggest_name(centroid_hz, flatness, attack_sharpness)
        count = name_counts.get(base_name, 0) + 1
        name_counts[base_name] = count
        suggested_name = base_name if count == 1 else f"{base_name} #{count}"

        p_start, p_end = _best_preview_window(H, k, rate, hop, pool_factor, duration_s, preview_s)
        i0 = int(round(p_start * rate))
        i1 = min(n_samples, max(i0 + 1, int(round(p_end * rate))))
        preview_audio = _render_preview_snippet(arr[i0:i1], W, k, n_fft, hop)
        desc = _format_description(centroid_hz, attack_sharpness, energy_share, p_start)
        candidates.append(
            SubInstrumentCandidate(
                index=k,
                suggested_name=suggested_name,
                description=desc,
                energy_share=energy_share,
                centroid_hz=centroid_hz,
                attack_sharpness=attack_sharpness,
                flatness=flatness,
                preview_start_s=p_start,
                preview_end_s=p_end,
                preview_stereo=preview_audio,
                default_selected=True,
            )
        )
        _emit(0.80 + 0.19 * (k + 1) / max(1, k_final), "Rendering preview snippets...")

    _emit(1.0, "Done")
    return DiscoveryResult(
        source_stem=source_stem,
        sr=rate,
        n_fft=n_fft,
        hop=hop,
        frames=n_samples,
        W=W,
        H_pool=H,
        pool_factor=pool_factor,
        candidates=candidates,
    )


def isolate_cross_box_nmf(
    discovery: DiscoveryResult,
    stem_stereos: dict[str, np.ndarray],
    selected: Sequence[tuple[int, str]],
    donor_stems: Sequence[str],
    *,
    on_progress: Callable[[float, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[CrossBoxExtractionResult]:
    """Isolate selected sub-instruments across source and donor stems using phase-aware masking."""
    def _emit(frac: float, stage: str) -> None:
        if on_progress is not None:
            on_progress(min(max(float(frac), 0.0), 1.0), stage)

    def _check_cancel() -> None:
        if cancel_check is not None and cancel_check():
            raise SubInstrumentCancelled()

    if not selected:
        raise ValueError("No sub-instruments selected for isolation.")
    W = np.asarray(discovery.W, dtype=np.float32)
    k_count = W.shape[1]
    if k_count == 0:
        raise ValueError("Discovery result has no spectral templates.")

    selected_list: list[tuple[int, str]] = []
    for cand_idx, inst_name in selected:
        idx = int(cand_idx)
        if idx < 0 or idx >= k_count:
            raise ValueError(f"Invalid candidate index {idx} (expected 0..{k_count - 1}).")
        selected_list.append((idx, str(inst_name)))

    src_name = discovery.source_stem
    ordered_donors: list[str] = []
    if src_name not in donor_stems:
        ordered_donors.append(src_name)
    for d in donor_stems:
        if d not in ordered_donors:
            ordered_donors.append(d)

    missing = [d for d in ordered_donors if d not in stem_stereos]
    if missing:
        raise ValueError(f"Missing donor stem audio for: {', '.join(missing)}")

    coerced = {d: _coerce_stereo(stem_stereos[d]) for d in ordered_donors}
    n_samples = min(arr.shape[0] for arr in coerced.values())
    other_donors = [d for d in ordered_donors if d != src_name]
    n_sel = len(selected_list)

    if n_samples == 0:
        results: list[CrossBoxExtractionResult] = []
        empty = np.zeros((0, 2), dtype=np.float32)
        for _cand_idx, inst_name in selected_list:
            results.append(
                CrossBoxExtractionResult(
                    instrument_name=inst_name,
                    stem_key=f"s2_{stage2.slugify_instrument(inst_name)}",
                    source_stem=src_name,
                    donor_stems=tuple(ordered_donors),
                    target_stereo=empty.copy(),
                    residual_stereo=empty.copy(),
                    donor_pulled={d: empty.copy() for d in ordered_donors},
                    sr=int(discovery.sr),
                    backend="nmf_crossbox",
                )
            )
        return results

    n_fft = int(discovery.n_fft)
    hop = int(discovery.hop)
    win = dynamic._hann_periodic(n_fft)
    win_sq = (win * win).astype(np.float32)
    left_pad, right_pad, padded_len, n_frames = _wola_framing(n_samples, n_fft, hop)

    padded_donors = {d: _pad_stereo(coerced[d][:n_samples], left_pad, right_pad) for d in ordered_donors}
    out_bufs: dict[str, list[np.ndarray]] = {
        d: [np.zeros((padded_len, 2), dtype=np.float32) for _ in range(n_sel)]
        for d in ordered_donors
    }
    norm = np.zeros(padded_len, dtype=np.float32)

    chunk_frames = 256
    src_pl, src_pr = padded_donors[src_name]
    _emit(0.02, "Isolating across stems...")

    for start in range(0, n_frames, chunk_frames):
        _check_cancel()
        end = min(n_frames, start + chunk_frames)
        core_len = end - start
        out_sample_start = start * hop

        x_src_l, x_src_r = _stft_chunk(src_pl, src_pr, win, start, end, n_fft, hop)
        v_src = _power_mag(x_src_l, x_src_r).T  # (n_bins, T_c)
        mean_v = max(float(v_src.mean()) if v_src.size else 0.0, _EPS)
        h_c = np.full((k_count, core_len), mean_v, dtype=np.float32)
        _kl_nmf_update(v_src, W, h_c, iters=10, update_w=False, cancel_check=cancel_check)

        # Complementary Wiener masks on source stem
        p_all = [np.square(W[:, k : k + 1] * h_c[k : k + 1, :]) for k in range(k_count)]
        denom_src = np.zeros_like(v_src, dtype=np.float32)
        for p in p_all:
            denom_src += p
        denom_src += 1e-12

        src_masks: list[np.ndarray] = []
        for s_i, (cand_idx, _name) in enumerate(selected_list):
            m_src_s = (p_all[cand_idx] / denom_src).T.astype(np.float32, copy=False)
            src_masks.append(m_src_s)
            yl = np.fft.irfft(x_src_l * m_src_s, n=n_fft, axis=-1).astype(np.float32, copy=False) * win
            yr = np.fft.irfft(x_src_r * m_src_s, n=n_fft, axis=-1).astype(np.float32, copy=False) * win
            dynamic._overlap_add_into(out_bufs[src_name][s_i], np.stack((yl, yr), axis=-1), out_sample_start, hop, n_fft)

        # Cross-box bleed recovery on each other donor stem
        if other_donors:
            src_s_l_list = [x_src_l * m for m in src_masks]
            src_s_r_list = [x_src_r * m for m in src_masks]
            v_src_s_list = [_power_mag(xl, xr) for xl, xr in zip(src_s_l_list, src_s_r_list)]
            sqrt_m_list = [np.sqrt(np.maximum(m, 0.0)).astype(np.float32, copy=False) for m in src_masks]

            for d in other_donors:
                d_pl, d_pr = padded_donors[d]
                x_d_l, x_d_r = _stft_chunk(d_pl, d_pr, win, start, end, n_fft, hop)
                v_d = _power_mag(x_d_l, x_d_r)

                b_list: list[np.ndarray] = []
                b_total = np.zeros_like(v_d, dtype=np.float32)
                b_sq_sum = np.zeros_like(v_d, dtype=np.float32)

                for s_i in range(n_sel):
                    x_sl = src_s_l_list[s_i]
                    x_sr = src_s_r_list[s_i]
                    v_ss = v_src_s_list[s_i]
                    dot = (
                        x_d_l.real * x_sl.real
                        + x_d_l.imag * x_sl.imag
                        + x_d_r.real * x_sr.real
                        + x_d_r.imag * x_sr.imag
                    )
                    cos_phi = np.clip(dot / (v_d * v_ss + 1e-12), 0.0, 1.0).astype(np.float32, copy=False)
                    phase_w = 0.15 + 0.85 * np.power(cos_phi, 1.2)
                    cap_mult = 0.5 + 2.0 * cos_phi
                    b_s = (phase_w * np.minimum(v_d, cap_mult * v_ss) * sqrt_m_list[s_i]).astype(
                        np.float32, copy=False
                    )
                    b_list.append(b_s)
                    b_total += b_s
                    b_sq_sum += b_s * b_s

                d_own = np.maximum(0.0, v_d - b_total)
                denom_d = d_own * d_own + b_sq_sum + 1e-12

                for s_i in range(n_sel):
                    m_d_s = ((b_list[s_i] * b_list[s_i]) / denom_d).astype(np.float32, copy=False)
                    yl = np.fft.irfft(x_d_l * m_d_s, n=n_fft, axis=-1).astype(np.float32, copy=False) * win
                    yr = np.fft.irfft(x_d_r * m_d_s, n=n_fft, axis=-1).astype(np.float32, copy=False) * win
                    dynamic._overlap_add_into(
                        out_bufs[d][s_i], np.stack((yl, yr), axis=-1), out_sample_start, hop, n_fft
                    )

        dynamic._overlap_add_into(norm, np.broadcast_to(win_sq, (core_len, n_fft)), out_sample_start, hop, n_fft)
        _emit(0.02 + 0.94 * (end / n_frames), "Isolating across stems...")

    inv_norm = (1.0 / np.maximum(norm[left_pad : left_pad + n_samples], 1e-8))[:, None]
    pulled_map: dict[str, list[np.ndarray]] = {}
    for d in ordered_donors:
        pulled_map[d] = []
        for s_i in range(n_sel):
            sliced = out_bufs[d][s_i][left_pad : left_pad + n_samples]
            sliced *= inv_norm
            pulled_map[d].append(np.ascontiguousarray(sliced, dtype=np.float32))

    src_audio = coerced[src_name][:n_samples]
    results = []
    for s_i, (_cand_idx, inst_name) in enumerate(selected_list):
        donor_pulled = {d: pulled_map[d][s_i] for d in ordered_donors}
        target_stereo = np.zeros_like(src_audio, dtype=np.float32)
        for d in ordered_donors:
            target_stereo += donor_pulled[d]
        residual_stereo = np.ascontiguousarray(src_audio - donor_pulled[src_name], dtype=np.float32)
        results.append(
            CrossBoxExtractionResult(
                instrument_name=inst_name,
                stem_key=f"s2_{stage2.slugify_instrument(inst_name)}",
                source_stem=src_name,
                donor_stems=tuple(ordered_donors),
                target_stereo=np.ascontiguousarray(target_stereo, dtype=np.float32),
                residual_stereo=residual_stereo,
                donor_pulled=donor_pulled,
                sr=int(discovery.sr),
                backend="nmf_crossbox",
            )
        )
    _emit(1.0, "Done")
    return results


def split_target_across_donors(
    target_stereo: np.ndarray,
    donor_stereos: dict[str, np.ndarray],
    *,
    n_fft: int | None = None,
    hop: int | None = None,
    on_progress: Callable[[float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, np.ndarray]:
    """Partition target_stereo proportionally across donor_stereos with exact STFT additivity."""
    if not donor_stereos:
        return {}
    donor_names = list(donor_stereos.keys())
    target = _coerce_stereo(target_stereo)
    coerced = {name: _coerce_stereo(donor_stereos[name]) for name in donor_names}
    n_samples = min(target.shape[0], *(arr.shape[0] for arr in coerced.values()))
    target = target[:n_samples]

    if n_samples == 0:
        return {name: np.zeros((0, 2), dtype=np.float32) for name in donor_names}
    if len(donor_names) == 1:
        return {donor_names[0]: np.ascontiguousarray(target, dtype=np.float32)}

    n_fft = int(config.SUBINST_NMF_NFFT if n_fft is None else n_fft)
    hop = int(config.SUBINST_NMF_HOP if hop is None else hop)
    win = dynamic._hann_periodic(n_fft)
    win_sq = (win * win).astype(np.float32)
    left_pad, right_pad, padded_len, n_frames = _wola_framing(n_samples, n_fft, hop)

    t_pl, t_pr = _pad_stereo(target, left_pad, right_pad)
    padded_donors = {name: _pad_stereo(coerced[name][:n_samples], left_pad, right_pad) for name in donor_names}
    out_bufs = {name: np.zeros((padded_len, 2), dtype=np.float32) for name in donor_names}
    norm = np.zeros(padded_len, dtype=np.float32)
    equal_share = np.float32(1.0 / len(donor_names))

    chunk_frames = 256
    for start in range(0, n_frames, chunk_frames):
        if cancel_check is not None and cancel_check():
            raise SubInstrumentCancelled()
        end = min(n_frames, start + chunk_frames)
        core_len = end - start
        out_sample_start = start * hop

        x_t_l, x_t_r = _stft_chunk(t_pl, t_pr, win, start, end, n_fft, hop)
        powers: list[np.ndarray] = []
        p_total = np.zeros(x_t_l.shape, dtype=np.float32)
        for name in donor_names:
            d_pl, d_pr = padded_donors[name]
            xd_l, xd_r = _stft_chunk(d_pl, d_pr, win, start, end, n_fft, hop)
            p_d = ((xd_l.real * xd_l.real + xd_l.imag * xd_l.imag) + (xd_r.real * xd_r.real + xd_r.imag * xd_r.imag)).astype(
                np.float32, copy=False
            )
            powers.append(p_d)
            p_total += p_d

        silent = p_total <= 1e-12
        safe_total = np.where(silent, np.float32(1.0), p_total)
        for name, p_d in zip(donor_names, powers):
            mask = np.where(silent, equal_share, p_d / safe_total).astype(np.float32, copy=False)
            yl = np.fft.irfft(x_t_l * mask, n=n_fft, axis=-1).astype(np.float32, copy=False) * win
            yr = np.fft.irfft(x_t_r * mask, n=n_fft, axis=-1).astype(np.float32, copy=False) * win
            dynamic._overlap_add_into(out_bufs[name], np.stack((yl, yr), axis=-1), out_sample_start, hop, n_fft)

        dynamic._overlap_add_into(norm, np.broadcast_to(win_sq, (core_len, n_fft)), out_sample_start, hop, n_fft)
        if on_progress is not None:
            on_progress(end / n_frames)

    inv_norm = (1.0 / np.maximum(norm[left_pad : left_pad + n_samples], 1e-8))[:, None]
    result: dict[str, np.ndarray] = {}
    for name in donor_names:
        sliced = out_bufs[name][left_pad : left_pad + n_samples]
        sliced *= inv_norm
        result[name] = np.ascontiguousarray(sliced, dtype=np.float32)
    return result
