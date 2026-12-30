"""Owner-run AudioSep spike: isolate one text-queried instrument from one clip.

This file is not imported by `any-instrument/`. It expects a separate Python 3.11/3.12
environment with AudioSep and its checkpoint already installed. See separator/README.md.

The output contract is:
  target.flac    the queried sound, resampled to the source rate
  residual.flac  mix - target, same length and rate as the source
  meta.json      query, model, sample rates, timings, peak RAM, source hash
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import tempfile
import time
import traceback
from math import gcd
from pathlib import Path

import numpy as np
import soundfile as sf

MODEL_SR = 32000
CLAP_CHECKPOINT_NAME = "music_speech_audioset_epoch_15_esc_89.98.pt"


def emit(stage, **fields):
    """One JSON line per stage, so a future desktop worker can parse it."""
    print(json.dumps({"stage": stage, **fields}, ensure_ascii=False), flush=True)


def sha256_file(path, chunk=1 << 20):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def resample(audio, src_sr, dst_sr):
    """Resample (frames, channels) float32 audio. Keeps the channel layout."""
    if src_sr == dst_sr:
        return audio
    try:
        from scipy.signal import resample_poly
    except ImportError as exc:
        raise SystemExit("scipy is required for resampling: pip install scipy") from exc
    g = gcd(src_sr, dst_sr)
    up, down = dst_sr // g, src_sr // g
    out = resample_poly(audio, up, down, axis=0)
    return np.ascontiguousarray(out, dtype=np.float32)


def read_audio(path, target_sr=None):
    """Read as stereo float32, optionally resampled. Returns (audio, original_sr)."""
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    if target_sr is not None and sr != target_sr:
        data = resample(data, sr, target_sr)
    return np.ascontiguousarray(data, dtype=np.float32), int(sr)


def align(audio, frames):
    """Trim or zero-pad to exactly `frames`, without changing the channel count."""
    if audio.shape[0] >= frames:
        return np.ascontiguousarray(audio[:frames])
    pad = np.zeros((frames - audio.shape[0], audio.shape[1]), np.float32)
    return np.ascontiguousarray(np.vstack([audio, pad]))


def peak_rss_mb():
    try:
        import psutil
        info = psutil.Process(os.getpid()).memory_info()
        rss = getattr(info, "peak_wset", None) or info.rss
        return round(rss / (1024 * 1024), 1)
    except Exception:
        return None


def parse_args():
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Run AudioSep on one clip and one text query.")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--query", required=True, help='for example "saxophone" or "electric guitar"')
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--audiosep-dir", type=Path,
                        default=Path(os.environ.get("AUDIOSEP_DIR", root / "AudioSep")))
    parser.add_argument("--checkpoint", type=Path,
                        default=Path(os.environ.get("AUDIOSEP_CHECKPOINT",
                                                       root / "AudioSep" / "checkpoint"
                                                       / "audiosep_base_4M_steps.ckpt")))
    parser.add_argument("--config", default="config/audiosep_base.yaml")
    parser.add_argument("--device", default=None, help="cuda, cpu, or auto (default)")
    return parser.parse_args()


def main():
    args = parse_args()
    started = time.perf_counter()

    # Resolve everything before the chdir below, so relative arguments keep
    # meaning what the caller intended.
    args.input = args.input.resolve()
    args.out = args.out.resolve()
    args.audiosep_dir = args.audiosep_dir.resolve()
    args.checkpoint = args.checkpoint.resolve()

    if not args.input.is_file():
        raise SystemExit(f"input not found: {args.input}")
    if not args.audiosep_dir.is_dir():
        raise SystemExit(
            f"AudioSep folder not found: {args.audiosep_dir}\n"
            "Clone https://github.com/Audio-AGI/AudioSep there, or pass --audiosep-dir."
        )
    if not args.checkpoint.is_file():
        raise SystemExit(
            f"checkpoint not found: {args.checkpoint}\n"
            "Download audiosep_base_4M_steps.ckpt and pass --checkpoint."
        )
    clap_checkpoint = args.audiosep_dir / "checkpoint" / CLAP_CHECKPOINT_NAME
    if not clap_checkpoint.is_file():
        raise SystemExit(
            f"CLAP checkpoint not found: {clap_checkpoint}\n"
            "AudioSep's query encoder needs this file next to the AudioSep "
            "checkpoint; see separator/README.md."
        )

    # AudioSep's CLAP_Encoder hardcodes 'checkpoint/<clap file>' relative to
    # the working directory, so the process must run from its checkout.
    os.chdir(args.audiosep_dir)
    sys.path.insert(0, str(args.audiosep_dir))

    # AudioSep's checkpoints are old-style pickles. PyTorch 2.6+ refuses them
    # under the new weights_only default. The files are verified against the
    # published Hugging Face SHA-256 (see separator/README.md), so load them.
    os.environ.setdefault("TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD", "1")
    try:
        import torch
        from pipeline import build_audiosep
        try:
            from pipeline import inference as run_inference
        except ImportError:
            # AudioSep renamed inference() to separate_audio().
            from pipeline import separate_audio as run_inference
    except Exception as exc:
        raise SystemExit(f"could not import AudioSep from {args.audiosep_dir}: {exc}") from exc

    if args.device in (None, "auto"):
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    else:
        device = torch.device(args.device)

    config_path = Path(args.config)
    if not config_path.is_absolute():
        config_path = args.audiosep_dir / config_path
    if not config_path.is_file():
        raise SystemExit(f"AudioSep config not found: {config_path}")

    args.out.mkdir(parents=True, exist_ok=True)
    target_path = args.out / "target.flac"
    residual_path = args.out / "residual.flac"
    meta_path = args.out / "meta.json"

    emit("loading_model", device=str(device), checkpoint=str(args.checkpoint))
    load_started = time.perf_counter()
    model = build_audiosep(config_yaml=str(config_path),
                           checkpoint_path=str(args.checkpoint),
                           device=device)
    load_seconds = time.perf_counter() - load_started

    mix, source_sr = read_audio(args.input)
    duration_s = mix.shape[0] / source_sr

    with tempfile.TemporaryDirectory(prefix="audiosep-") as temp_dir:
        raw_target = Path(temp_dir) / "target.wav"
        emit("separating", query=args.query, source_sr=source_sr,
             duration_s=round(duration_s, 3))
        inference_started = time.perf_counter()
        run_inference(model, str(args.input), args.query, str(raw_target), device)
        inference_seconds = time.perf_counter() - inference_started
        if not raw_target.is_file():
            raise SystemExit(f"AudioSep did not write {raw_target}")
        target, target_raw_sr = read_audio(raw_target)

    post_started = time.perf_counter()
    if target_raw_sr != source_sr:
        target = resample(target, target_raw_sr, source_sr)
    target = align(target, mix.shape[0])
    residual = np.ascontiguousarray(mix - target, dtype=np.float32)
    reconstruction_max_abs = float(np.max(np.abs(mix - (target + residual)))) if mix.size else 0.0
    emit("aligned", frames=int(mix.shape[0]), source_sr=int(source_sr),
         reconstruction_max_abs=round(reconstruction_max_abs, 9))

    peak = float(max(np.max(np.abs(target)), np.max(np.abs(residual))))
    if peak > 1.0:
        emit("clipping_warning", peak=round(peak, 4),
             note="24-bit FLAC will clip; inspect the result and the level")
        target = np.clip(target, -1.0, 1.0)
        residual = np.clip(residual, -1.0, 1.0)

    sf.write(str(target_path), target, source_sr, format="FLAC", subtype="PCM_24")
    sf.write(str(residual_path), residual, source_sr, format="FLAC", subtype="PCM_24")

    wall_seconds = time.perf_counter() - started
    meta = {
        "source": str(args.input.resolve()),
        "source_sha256": sha256_file(args.input),
        "query": args.query,
        "model": "audiosep_base",
        "checkpoint": str(args.checkpoint),
        "clap_checkpoint": str(clap_checkpoint),
        "audiosep_dir": str(args.audiosep_dir.resolve()),
        "device": str(device),
        "source_sr": int(source_sr),
        "target_raw_sr": int(target_raw_sr),
        "model_sr": MODEL_SR,
        "target_sr": int(source_sr),
        "frames": int(mix.shape[0]),
        "reconstruction_max_abs": round(reconstruction_max_abs, 9),
        "duration_s": round(duration_s, 3),
        "model_load_seconds": round(load_seconds, 2),
        "inference_seconds": round(inference_seconds, 2),
        "post_seconds": round(time.perf_counter() - post_started, 2),
        "wall_seconds": round(wall_seconds, 2),
        "peak_rss_mb": peak_rss_mb(),
        "created_at": dt.datetime.now().isoformat(timespec="seconds"),
        "target_file": target_path.name,
        "residual_file": residual_path.name,
        "python": sys.version.split()[0],
        "torch": getattr(torch, "__version__", None),
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    emit("done", **meta)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
