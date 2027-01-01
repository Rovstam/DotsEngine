"""Standalone CLI worker for Stage-2 Banquet (query-bandit) instrument extraction.

Emits JSON progress lines on stdout:
    {"stage": "...", "fraction": 0.0..1.0}

Writes target.flac, residual.flac, and meta.json into --out.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

STAGE2_CACHE_VERSION = 1


def _emit(stage: str, fraction: float) -> None:
    print(json.dumps({"stage": stage, "fraction": round(float(fraction), 4)}), flush=True)


def _to_stereo(arr: np.ndarray) -> np.ndarray:
    data = np.asarray(arr, dtype=np.float32)
    if data.ndim == 1:
        return np.stack([data, data], axis=1)
    if data.shape[1] == 1:
        return np.repeat(data, 2, axis=1)
    if data.shape[1] > 2:
        return data[:, :2]
    return data


def _resample_stereo(arr: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Band-limited stereo resampling with scipy -> torchaudio -> linear fallback."""
    if src_sr == dst_sr or arr.shape[0] == 0:
        return np.ascontiguousarray(arr, dtype=np.float32)

    n_out = max(1, int(round(arr.shape[0] * (float(dst_sr) / float(src_sr)))))
    g = math.gcd(int(src_sr), int(dst_sr))
    up = int(dst_sr) // g
    down = int(src_sr) // g

    out: np.ndarray | None = None
    if max(up, down) <= 2000:
        try:
            from scipy.signal import resample_poly

            out = resample_poly(arr.astype(np.float32, copy=False), up, down, axis=0)
        except ImportError:
            out = None

    if out is None:
        try:
            import torch
            import torchaudio

            t = torch.from_numpy(np.ascontiguousarray(arr.T, dtype=np.float32))
            t_out = torchaudio.functional.resample(t, int(src_sr), int(dst_sr))
            out = t_out.numpy().T
        except ImportError:
            out = _linear_resample_stereo(arr, src_sr, dst_sr)

    out = np.asarray(out, dtype=np.float32)
    if out.shape[0] > n_out:
        out = out[:n_out]
    elif out.shape[0] < n_out:
        pad = np.zeros((n_out - out.shape[0], out.shape[1]), dtype=np.float32)
        out = np.concatenate([out, pad], axis=0)
    return np.ascontiguousarray(out, dtype=np.float32)


def _linear_resample_stereo(arr: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or arr.shape[0] == 0:
        return arr
    n_out = max(1, int(round(arr.shape[0] * (float(dst_sr) / float(src_sr)))))
    x_old = np.linspace(0.0, 1.0, arr.shape[0], dtype=np.float64)
    x_new = np.linspace(0.0, 1.0, n_out, dtype=np.float64)
    out = np.empty((n_out, arr.shape[1]), dtype=np.float32)
    for ch in range(arr.shape[1]):
        out[:, ch] = np.interp(x_new, x_old, arr[:, ch]).astype(np.float32)
    return out


def _parse_spans(spec: str) -> list[tuple[float, float]]:
    """Parse '90.0-110.0,180.0-190.0' into sorted, merged (start_s, end_s) spans."""
    raw: list[tuple[float, float]] = []
    for part in (spec or "").split(","):
        item = part.strip()
        if not item or "-" not in item:
            continue
        pieces = item.split("-", 1)
        try:
            a = float(pieces[0].strip())
            b = float(pieces[1].strip())
        except ValueError:
            continue
        if not (math.isfinite(a) and math.isfinite(b)):
            continue
        a = max(0.0, a)
        if b <= a:
            continue
        raw.append((a, b))
    raw.sort()
    merged: list[tuple[float, float]] = []
    for a, b in raw:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def _chunk_overlaps_spans(
    chunk_start_s: float,
    chunk_end_s: float,
    spans: list[tuple[float, float]],
    margin_s: float = 2.0,
) -> bool:
    """Return True if spans is empty or chunk overlaps any span expanded by margin_s."""
    if not spans:
        return True
    m = max(0.0, float(margin_s))
    return any(chunk_end_s >= (a - m) and chunk_start_s <= (b + m) for a, b in spans)


def _build_span_envelope(
    n_samples: int,
    sr: int,
    spans: list[tuple[float, float]],
    fade_s: float = 1.5,
) -> np.ndarray:
    """Return float32 (n_samples,) envelope: 1.0 inside spans, raised-cosine fade outside."""
    if n_samples <= 0:
        return np.ones((max(0, n_samples),), dtype=np.float32)
    if not spans or sr <= 0:
        return np.ones((n_samples,), dtype=np.float32)

    env = np.zeros((n_samples,), dtype=np.float32)
    fade = max(0.0, float(fade_s))
    fade_n = int(round(fade * sr)) if fade > 0.0 else 0
    sr_f = float(sr)

    for start_s, end_s in spans:
        i0 = max(0, min(n_samples, int(round(start_s * sr_f))))
        i1 = max(0, min(n_samples, int(round(end_s * sr_f))))
        if i1 > i0:
            env[i0:i1] = 1.0
        if fade_n > 0:
            l0 = max(0, i0 - fade_n)
            if l0 < i0:
                idx = np.arange(l0, i0, dtype=np.float64)
                d = np.clip(start_s - idx / sr_f, 0.0, fade)
                ramp = (0.5 * (1.0 + np.cos(np.pi * d / fade))).astype(np.float32)
                np.maximum(env[l0:i0], ramp, out=env[l0:i0])
            r1 = min(n_samples, i1 + fade_n)
            if i1 < r1:
                idx = np.arange(i1, r1, dtype=np.float64)
                d = np.clip(idx / sr_f - end_s, 0.0, fade)
                ramp = (0.5 * (1.0 + np.cos(np.pi * d / fade))).astype(np.float32)
                np.maximum(env[i1:r1], ramp, out=env[i1:r1])
    return env


def _run_banquet_inference(
    input_stereo: np.ndarray,
    input_sr: int,
    query_stereo: np.ndarray,
    query_sr: int,
    banquet_dir: Path,
    checkpoint: Path,
    device: str,
    active_spans: list[tuple[float, float]] | None = None,
    span_fade_s: float = 1.5,
) -> tuple[np.ndarray, int]:
    """Load kwatcharasupat/query-bandit and separate target stem from input using query."""
    import torch
    import torch.nn.functional as F

    threads_env = os.environ.get("BANQUET_THREADS", "").strip()
    if threads_env:
        try:
            n_threads = int(threads_env)
        except ValueError:
            n_threads = 0
        if n_threads > 0:
            torch.set_num_threads(n_threads)

    if not banquet_dir.is_dir():
        raise FileNotFoundError(f"query-bandit repo not found: {banquet_dir}")
    if not checkpoint.is_file():
        raise FileNotFoundError(f"Banquet checkpoint not found: {checkpoint}")

    repo_str = str(banquet_dir.resolve())
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)

    _emit("Loading Banquet model", 0.15)
    # PyTorch 2.16+ removed torch.jit.script, which maskestim.py calls on two nn.Sequential blocks.
    if not hasattr(torch.jit, "script"):
        torch.jit.script = lambda obj, *args, **kwargs: obj  # type: ignore[attr-defined]
    from core.models.e2e.bandit.bandit import PasstFiLMConditionedBandit  # type: ignore

    default_kwargs: dict[str, object] = {
        "in_channel": 2,
        "band_type": "musical",
        "n_bands": 64,
        "additive_film": True,
        "multiplicative_film": True,
        "film_depth": 2,
        "n_sqm_modules": 8,
        "emb_dim": 128,
        "rnn_dim": 256,
        "bidirectional": True,
        "rnn_type": "GRU",
        "mlp_dim": 512,
        "hidden_activation": "Tanh",
        "hidden_activation_kwargs": None,
        "complex_mask": True,
        "use_freq_weights": True,
        "n_fft": 2048,
        "win_length": 2048,
        "hop_length": 512,
        "window_fn": "hann_window",
        "wkwargs": None,
        "power": None,
        "center": True,
        "normalized": True,
        "pad_mode": "reflect",
        "onesided": True,
        "fs": 44100,
    }

    kwargs = dict(default_kwargs)
    cfg_path = banquet_dir / "config" / "models" / "bandit-query.yml"
    if cfg_path.is_file():
        try:
            import yaml  # type: ignore

            loaded_cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded_cfg, dict) and isinstance(loaded_cfg.get("kwargs"), dict):
                kwargs = dict(loaded_cfg["kwargs"])
        except ImportError:
            pass

    dev = torch.device(device if device != "auto" else ("cuda" if torch.cuda.is_available() else "cpu"))
    # Redirect hear21passt's verbose architecture printout so stdout stays clean JSON progress lines.
    with contextlib.redirect_stdout(sys.stderr):
        model = PasstFiLMConditionedBandit(**kwargs)

    try:
        ckpt = torch.load(str(checkpoint), map_location=dev, weights_only=False)
    except TypeError:
        ckpt = torch.load(str(checkpoint), map_location=dev)
    state = ckpt.get("state_dict", ckpt) if isinstance(ckpt, dict) else ckpt
    if not isinstance(state, dict):
        raise RuntimeError(f"Unexpected checkpoint format: {type(state).__name__}")

    cleaned = {}
    for k, v in state.items():
        if k.startswith("loss.") or k.startswith("metrics."):
            continue
        cleaned[k[6:] if k.startswith("model.") else k] = v

    res = model.load_state_dict(cleaned, strict=False)
    critical_keys = ("band_split", "tf_model", "mask_estim", "film")
    missing_critical = [k for k in res.missing_keys if any(ck in k for ck in critical_keys)]
    if missing_critical:
        raise RuntimeError(f"Checkpoint missing critical model weights: {missing_critical[:10]}")

    model.to(dev)
    model.eval()

    target_sr = int(kwargs.get("fs", 44100))
    mix_arr = _resample_stereo(input_stereo, input_sr, target_sr)
    qry_arr = _resample_stereo(query_stereo, query_sr, target_sr)

    # Match query-bandit/train.py:inference_byoq (fixed 10s query)
    query_len = int(round(10.0 * target_sr))
    q_frames = qry_arr.shape[0]
    if q_frames == 0:
        raise ValueError("Query audio is empty")
    if q_frames > query_len:
        qry_arr = qry_arr[:query_len]
    elif q_frames < query_len:
        reps = query_len // q_frames + 1
        qry_arr = np.tile(qry_arr, (reps, 1))[:query_len]

    qry_t = torch.from_numpy(np.ascontiguousarray(qry_arr.T)).unsqueeze(0).to(dev)  # (1, 2, Q)

    _emit("Encoding query instrument (PaSST)", 0.25)
    with contextlib.redirect_stdout(sys.stderr), torch.inference_mode():
        w = model.query_encoder(qry_t)

    # Memory-efficient Hann overlap-add chunked inference matching core/models/ebase.py
    mix_t = torch.from_numpy(np.ascontiguousarray(mix_arr.T)).unsqueeze(0)  # (1, 2, T)
    n_samples = mix_t.shape[-1]

    chunk_size_s = 6.0
    chunk_size = int(round(chunk_size_s * target_sr))
    hop_size_s = float(os.environ.get("BANQUET_HOP_S") or "4.0")
    hop_size_s = max(0.25, min(hop_size_s, chunk_size_s - 1.5))
    hop_size = int(round(hop_size_s * target_sr))
    overlap = chunk_size - hop_size

    pad_left = overlap
    n_chunks = max(1, int(math.ceil((n_samples + overlap) / float(hop_size))))
    padded_len = (n_chunks - 1) * hop_size + chunk_size
    tail_pad = max(0, padded_len - (pad_left + n_samples + overlap))
    pad_right = overlap + tail_pad

    pad_mode = "reflect" if n_samples > max(pad_left, pad_right) else "constant"
    padded = F.pad(mix_t, (pad_left, pad_right), mode=pad_mode)

    window_cpu = torch.hann_window(chunk_size, periodic=True, dtype=torch.float32)
    window_dev = window_cpu.to(dev)
    out_acc = torch.zeros((2, padded_len), dtype=torch.float32)
    norm_acc = torch.zeros((padded_len,), dtype=torch.float32)

    spans_list = list(active_spans) if active_spans else []
    overlap_margin_s = max(2.0, float(span_fade_s) + 0.5)
    chunk_active = [
        _chunk_overlaps_spans(
            (i * hop_size - pad_left) / float(target_sr),
            (i * hop_size + chunk_size - pad_left) / float(target_sr),
            spans_list,
            margin_s=overlap_margin_s,
        )
        for i in range(n_chunks)
    ]
    active_total = max(1, sum(1 for flag in chunk_active if flag))
    active_done = 0

    with torch.inference_mode():
        for i in range(n_chunks):
            start = i * hop_size
            end = start + chunk_size
            if not chunk_active[i]:
                norm_acc[start:end] += window_cpu
                continue
            active_done += 1
            _emit(
                f"Running Banquet ({active_done}/{active_total})",
                0.25 + 0.60 * (active_done / float(active_total)),
            )
            chunk_t = padded[:, :, start:end].to(dev)
            x = model.stft(chunk_t)
            z = model.band_split(x)
            q = model.tf_model(z)
            q = torch.permute(q, (0, 3, 1, 2))
            q = model.film(q, w)
            q = torch.permute(q, (0, 2, 3, 1))
            m = model.mask_estim(q)
            s = model.mask(x, m).reshape(x.shape)
            est_chunk = model.istft(s, chunk_size)
            est_weighted = (est_chunk.squeeze(0).float() * window_dev).cpu()
            out_acc[:, start:end] += est_weighted
            norm_acc[start:end] += window_cpu

    out_slice = out_acc[:, pad_left : pad_left + n_samples]
    norm_slice = norm_acc[pad_left : pad_left + n_samples].clamp(min=1e-8)
    est_np = (out_slice / norm_slice).numpy().T
    est_stereo = _to_stereo(est_np)
    return est_stereo, target_sr


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DotsEngine Stage-2 Banquet worker")
    parser.add_argument("--input", required=True, help="Source stem FLAC/WAV path")
    parser.add_argument("--query", required=True, help="Reference query audio path")
    parser.add_argument("--out", required=True, help="Output staging directory")
    parser.add_argument("--banquet-dir", required=True, help="Path to cloned query-bandit repo")
    parser.add_argument("--checkpoint", required=True, help="Path to ev-pre-aug.ckpt")
    parser.add_argument("--device", default="cpu", help="Torch device (cpu/cuda)")
    parser.add_argument("--instrument-name", default="Instrument")
    parser.add_argument("--stem-key", default="s2_instrument")
    parser.add_argument("--source-stem", default="other")
    parser.add_argument("--query-sha", default="")
    parser.add_argument("--key", default="")
    parser.add_argument(
        "--spans",
        default="",
        help="Optional comma-separated active time spans in seconds, e.g. '90.0-110.0,180.0-190.0'",
    )
    parser.add_argument(
        "--span-fade-s",
        type=float,
        default=1.5,
        help="Raised-cosine fade duration outside active spans in seconds (default: 1.5)",
    )
    args = parser.parse_args(argv)

    active_spans = _parse_spans(args.spans)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    _emit("Reading source and query audio", 0.05)
    inp_raw, inp_sr = sf.read(args.input, dtype="float32", always_2d=True)
    qry_raw, qry_sr = sf.read(args.query, dtype="float32", always_2d=True)
    inp_stereo = _to_stereo(inp_raw)
    qry_stereo = _to_stereo(qry_raw)
    inp_sr = int(inp_sr)
    qry_sr = int(qry_sr)

    target_est, est_sr = _run_banquet_inference(
        inp_stereo,
        inp_sr,
        qry_stereo,
        qry_sr,
        Path(args.banquet_dir),
        Path(args.checkpoint),
        args.device,
        active_spans=active_spans or None,
        span_fade_s=args.span_fade_s,
    )

    _emit("Aligning and writing stems", 0.85)
    target_aligned = _resample_stereo(target_est, est_sr, inp_sr)
    frames = inp_stereo.shape[0]
    if target_aligned.shape[0] >= frames:
        target_aligned = target_aligned[:frames]
    else:
        pad = np.zeros((frames - target_aligned.shape[0], 2), dtype=np.float32)
        target_aligned = np.concatenate([target_aligned, pad], axis=0)

    if active_spans:
        env = _build_span_envelope(frames, inp_sr, active_spans, fade_s=args.span_fade_s)
        target_aligned = target_aligned * env[:, np.newaxis]

    residual = inp_stereo - target_aligned
    target_out = np.ascontiguousarray(np.clip(target_aligned, -1.0, 1.0), dtype=np.float32)
    residual_out = np.ascontiguousarray(np.clip(residual, -1.0, 1.0), dtype=np.float32)

    sf.write(str(out_dir / "target.flac"), target_out, inp_sr, format="FLAC", subtype="PCM_24")
    sf.write(str(out_dir / "residual.flac"), residual_out, inp_sr, format="FLAC", subtype="PCM_24")

    meta = {
        "version": STAGE2_CACHE_VERSION,
        "key": args.key or args.stem_key,
        "instrument_name": args.instrument_name,
        "stem_key": args.stem_key,
        "source_stem": args.source_stem,
        "query_path": str(args.query),
        "query_sha": args.query_sha,
        "backend": "banquet",
        "sample_rate": inp_sr,
        "frames": frames,
        "duration_s": frames / float(inp_sr) if inp_sr else 0.0,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    if active_spans:
        meta["active_spans"] = [[round(a, 3), round(b, 3)] for a, b in active_spans]
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    _emit("Done", 1.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
