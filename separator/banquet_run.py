"""Standalone CLI worker for Stage-2 Banquet (query-bandit) instrument extraction.

Emits JSON progress lines on stdout:
    {"stage": "...", "fraction": 0.0..1.0}

Writes target.flac, residual.flac, and meta.json into --out.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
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


def _run_banquet_inference(
    input_stereo: np.ndarray,
    input_sr: int,
    query_stereo: np.ndarray,
    query_sr: int,
    banquet_dir: Path,
    checkpoint: Path,
    device: str,
) -> tuple[np.ndarray, int]:
    """Load kwatcharasupat/query-bandit and separate target stem from input using query."""
    import torch

    if not banquet_dir.is_dir():
        raise FileNotFoundError(f"query-bandit repo not found: {banquet_dir}")
    if not checkpoint.is_file():
        raise FileNotFoundError(f"Banquet checkpoint not found: {checkpoint}")

    repo_str = str(banquet_dir.resolve())
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)

    _emit("Loading Banquet model", 0.15)
    # Import Banquet / query-bandit modules dynamically from cloned repo
    from src.models.query_bandit import QueryBandit  # type: ignore

    dev = torch.device(device if device != "auto" else ("cuda" if torch.cuda.is_available() else "cpu"))
    ckpt = torch.load(str(checkpoint), map_location=dev)
    state = ckpt.get("state_dict", ckpt) if isinstance(ckpt, dict) else ckpt

    model = QueryBandit.load_from_checkpoint(str(checkpoint), map_location=dev) if hasattr(QueryBandit, "load_from_checkpoint") else QueryBandit()
    if not hasattr(QueryBandit, "load_from_checkpoint") and isinstance(state, dict):
        cleaned = {k.removeprefix("model."): v for k, v in state.items()}
        model.load_state_dict(cleaned, strict=False)
    model.to(dev)
    model.eval()

    target_sr = int(getattr(model, "fs", input_sr))
    mix_arr = _linear_resample_stereo(input_stereo, input_sr, target_sr)
    qry_arr = _linear_resample_stereo(query_stereo, query_sr, target_sr)

    _emit("Running Banquet separation", 0.40)
    mix_t = torch.from_numpy(mix_arr.T).unsqueeze(0).to(dev)  # (1, 2, T)
    qry_t = torch.from_numpy(qry_arr.T).unsqueeze(0).to(dev)  # (1, 2, Q)

    with torch.no_grad():
        if hasattr(model, "separate"):
            est = model.separate(mix_t, qry_t)
        else:
            batch = {"mixture": {"audio": mix_t}, "query": {"audio": qry_t}}
            out = model(batch)
            est = out["estimates"]["target"]["audio"] if isinstance(out, dict) else out

    if isinstance(est, (tuple, list)):
        est = est[0]
    est_np = est.squeeze(0).detach().float().cpu().numpy().T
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
    args = parser.parse_args(argv)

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
    )

    _emit("Aligning and writing stems", 0.85)
    target_aligned = _linear_resample_stereo(target_est, est_sr, inp_sr)
    frames = inp_stereo.shape[0]
    if target_aligned.shape[0] >= frames:
        target_aligned = target_aligned[:frames]
    else:
        pad = np.zeros((frames - target_aligned.shape[0], 2), dtype=np.float32)
        target_aligned = np.concatenate([target_aligned, pad], axis=0)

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
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    _emit("Done", 1.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
