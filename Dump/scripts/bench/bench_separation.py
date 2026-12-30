"""Benchmark DeFormer (default) and optional demucs-onnx music source separation.

Usage:
    python Dump/scripts/bench/bench_separation.py "path/to/song.mp3"
    python Dump/scripts/bench/bench_separation.py "path/to/song.mp3" --backend all
    python Dump/scripts/bench/bench_separation.py "path/to/song.mp3" --models deformer_s --runs 1

Writes bench/clip.wav, bench/out/<config>_<run>_<timestamp>/ (stems),
bench/results_<timestamp>.txt and bench/results_<timestamp>.csv.
Nothing is deleted.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import importlib.metadata
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent
REPO_ROOT = BENCH_DIR.parents[2]
DESKTOP_DIR = REPO_ROOT / "desktop"
DEFORMER_DIR = DESKTOP_DIR / "DeFormer"

CLIP_SECONDS = 30
SONG_SECONDS = {"3 min": 180, "4 min": 240}
MB = 1024 ** 2

DEFORMER_CONFIGS = [
    {
        "name": "a_cpu_2threads_deformer_s",
        "backend": "deformer",
        "model": "deformer_s",
        "threads": 2,
        "overlap": 0.5,
    },
    {
        "name": "b_cpu_4threads_deformer_s",
        "backend": "deformer",
        "model": "deformer_s",
        "threads": 4,
        "overlap": 0.5,
    },
    {
        "name": "c_cpu_4threads_deformer_s_ov25",
        "backend": "deformer",
        "model": "deformer_s",
        "threads": 4,
        "overlap": 0.25,
    },
    {
        "name": "d_cpu_4threads_deformer_m",
        "backend": "deformer",
        "model": "deformer_m",
        "threads": 4,
        "overlap": 0.5,
    },
]

DEMUCS_CONFIGS = [
    {
        "name": "e_cpu_4threads_htdemucs",
        "backend": "demucs",
        "model": "htdemucs",
        "provider": "cpu",
        "threads": 4,
    },
    {
        "name": "f_cpu_4threads_htdemucs_6s",
        "backend": "demucs",
        "model": "htdemucs_6s",
        "provider": "cpu",
        "threads": 4,
    },
]

ALL_CONFIGS = DEFORMER_CONFIGS + DEMUCS_CONFIGS

ROW_KEYS = [
    "config",
    "backend",
    "run",
    "status",
    "wall_s",
    "rtf",
    "min_3min",
    "min_4min",
    "peak_ram_mb",
    "threads",
    "stems",
    "error",
]

NOTES = [
    "Timed runs execute after one unrecorded warm-up per config. The first run for a model "
    "may download weights (needs internet once), so its warm-up is not representative.",
    "DeFormer thread control uses torch.set_num_threads(n). Model loading and Separator "
    "creation happen in the warm-up and are reused across timed runs.",
    "Demucs (optional) thread control replaces demucs_onnx.inference._make_session "
    "(SessionOptions.intra_op_num_threads); the value read back from the session is recorded.",
    "Peak RAM = max sum of RSS over this process and its child processes, sampled every 0.2 s.",
    "Wall time covers audio load, inference, and writing stems (PCM_24 FLAC for DeFormer).",
    "RTF = wall seconds / clip seconds. Est. minutes = RTF x song length / 60.",
]


def _pkg_version(dist_name: str, module_name: str | None = None) -> str:
    try:
        return importlib.metadata.version(dist_name)
    except importlib.metadata.PackageNotFoundError:
        pass
    if module_name:
        try:
            mod = __import__(module_name)
            return str(getattr(mod, "__version__", "installed"))
        except Exception:
            pass
    return "not installed"


def _import_deformer():
    try:
        import deformer
        return deformer
    except ImportError:
        if DEFORMER_DIR.exists():
            deformer_str = str(DEFORMER_DIR)
            if deformer_str not in sys.path:
                sys.path.insert(0, deformer_str)
            import deformer
            return deformer
        raise


def _import_desktop_config():
    desktop_str = str(DESKTOP_DIR)
    if DESKTOP_DIR.exists() and desktop_str not in sys.path:
        sys.path.insert(0, desktop_str)
    import config as desktop_config
    return desktop_config


def _resolve_torch_device(device: str, torch_mod) -> str:
    cleaned = (device or "cpu").strip().lower()
    if cleaned == "auto":
        return "cuda" if torch_mod.cuda.is_available() else "cpu"
    return cleaned


def _resolve_demucs_provider(device: str, default_provider: str) -> str:
    cleaned = (device or "cpu").strip().lower()
    if cleaned in ("", "auto"):
        return default_provider
    return cleaned


def _select_checkpoint(cfg_model: str, explicit_checkpoint: str | None, unique_deformer_models: set[str]) -> str:
    if explicit_checkpoint:
        if len(unique_deformer_models) == 1:
            return explicit_checkpoint
        lower_ckpt = explicit_checkpoint.lower()
        if cfg_model.lower() in lower_ckpt:
            return explicit_checkpoint
    desktop_config = _import_desktop_config()
    return desktop_config.resolve_checkpoint(cfg_model)


def cpu_name() -> str:
    if platform.system() == "Windows":
        try:
            out = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "(Get-CimInstance Win32_Processor | Select-Object -First 1).Name",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            ).stdout.strip()
            if out:
                return out
        except (OSError, subprocess.SubprocessError):
            pass
    return platform.processor() or "unknown"


def machine_info(psutil_mod) -> dict:
    ort_providers = "not installed"
    try:
        import onnxruntime as ort
        ort_ver = getattr(ort, "__version__", _pkg_version("onnxruntime"))
        ort_providers = ";".join(ort.get_available_providers())
    except ImportError:
        ort_ver = "not installed"

    deformer_ver = _pkg_version("deformer")
    if deformer_ver == "not installed":
        try:
            dmod = _import_deformer()
            deformer_ver = str(getattr(dmod, "__version__", "installed"))
        except ImportError:
            deformer_ver = "not installed"

    return {
        "cpu_name": cpu_name(),
        "physical_cores": psutil_mod.cpu_count(logical=False),
        "logical_cores": psutil_mod.cpu_count(logical=True),
        "ram_total_gb": round(psutil_mod.virtual_memory().total / 1024 ** 3, 1),
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "torch": _pkg_version("torch", "torch"),
        "deformer": deformer_ver,
        "onnxruntime": ort_ver,
        "ort_providers": ort_providers,
        "demucs_onnx": _pkg_version("demucs-onnx"),
    }


def make_clip(song: Path, clip: Path, np_mod, sf_mod) -> tuple[str, float]:
    """Cut a 30 s clip from the middle. Returns (backend, start_seconds)."""
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg and ffprobe:
        dur = float(
            subprocess.run(
                [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(song)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        )
        start = max(0.0, dur / 2 - CLIP_SECONDS / 2)
        subprocess.run(
            [
                ffmpeg, "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(song),
                "-t", str(CLIP_SECONDS), "-ac", "2", "-ar", "44100", str(clip),
            ],
            check=True,
        )
        return "ffmpeg", start

    info = sf_mod.info(str(song))
    want = CLIP_SECONDS * info.samplerate
    frames = min(int(want), info.frames)
    start_frame = max(0, info.frames // 2 - frames // 2)
    data, sr = sf_mod.read(str(song), start=start_frame, frames=frames, dtype="float32", always_2d=True)
    data = np_mod.repeat(data, 2, axis=1) if data.shape[1] == 1 else data[:, :2]
    sf_mod.write(str(clip), data, sr, subtype="PCM_16")
    return "soundfile (ffmpeg not found on PATH)", start_frame / sr


class PeakRam:
    """Samples RSS of this process plus its children and keeps the peak."""

    def __init__(self, psutil_mod):
        self._psutil = psutil_mod
        self.peak = 0
        self._me = psutil_mod.Process(os.getpid())
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _sample(self):
        total = 0
        try:
            for p in [self._me, *self._me.children(recursive=True)]:
                try:
                    total += p.memory_info().rss
                except self._psutil.Error:
                    pass
        except self._psutil.Error:
            pass
        self.peak = max(self.peak, total)

    def _loop(self):
        while not self._stop.is_set():
            self._sample()
            self._stop.wait(0.2)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join()
        self._sample()


def make_row(
    name: str,
    backend: str,
    run: int,
    status: str,
    wall: float | None = None,
    clip_seconds: float | None = None,
    peak: float | None = None,
    threads: str = "",
    stems: int | str = "",
    error: str = "",
) -> dict:
    row = {
        "config": name,
        "backend": backend,
        "run": str(run),
        "status": status,
        "wall_s": "",
        "rtf": "",
        "min_3min": "",
        "min_4min": "",
        "peak_ram_mb": "",
        "threads": threads,
        "stems": str(stems),
        "error": error.replace("\n", " | ").strip(),
    }
    if wall is not None and clip_seconds:
        rtf = wall / clip_seconds
        row.update({
            "wall_s": f"{wall:.2f}",
            "rtf": f"{rtf:.3f}",
            "min_3min": f"{rtf * SONG_SECONDS['3 min'] / 60:.2f}",
            "min_4min": f"{rtf * SONG_SECONDS['4 min'] / 60:.2f}",
            "peak_ram_mb": f"{(peak or 0.0):.0f}",
        })
    return row


def row_text(r: dict) -> str:
    return (
        f"{r['config']:<32}{r['backend']:<10}{r['run']:<5}{r['status']:<15}"
        f"{r['wall_s']:>9}{r['rtf']:>8}{r['min_3min']:>10}{r['min_4min']:>10}"
        f"{r['peak_ram_mb']:>10}  {r['threads']:<28}{r['stems']:>6}  {r['error']}"
    )


HEADER_TEXT = (
    f"{'config':<32}{'backend':<10}{'run':<5}{'status':<15}"
    f"{'wall_s':>9}{'rtf':>8}{'min@3min':>10}{'min@4min':>10}"
    f"{'peakMB':>10}  {'threads':<28}{'stems':>6}  error"
)


class Recorder:
    def __init__(self, song, clip, clip_backend, clip_start, clip_seconds, ts, info, out_dir):
        self.song = str(song)
        self.clip = clip
        self.clip_backend = clip_backend
        self.clip_start = clip_start
        self.clip_seconds = clip_seconds
        self.ts = ts
        self.info = info
        self.out_dir = out_dir
        self.rows: list[dict] = []
        self.txt_path = BENCH_DIR / f"results_{ts}.txt"
        self.csv_path = BENCH_DIR / f"results_{ts}.csv"

    def record(self, row: dict) -> None:
        self.rows.append(row)
        print(row_text(row), flush=True)
        self.save()

    def save(self) -> None:
        head = [
            f"DotsEngine separation benchmark  {self.ts}",
            f"Song: {self.song}",
            f"Clip: bench/clip.wav, {self.clip_seconds:.2f} s, start {self.clip_start:.2f} s, "
            f"cut with {self.clip_backend}",
            "Machine: " + "; ".join(f"{k}={v}" for k, v in self.info.items()),
            "",
            *[f"NOTE: {n}" for n in NOTES],
            "",
            HEADER_TEXT,
            *[row_text(r) for r in self.rows],
        ]
        self.txt_path.write_text("\n".join(head) + "\n", encoding="utf-8")

        extra = {
            **self.info,
            "song": self.song,
            "clip_backend": self.clip_backend,
            "clip_start_s": f"{self.clip_start:.2f}",
            "clip_seconds": f"{self.clip_seconds:.2f}",
            "timestamp": self.ts,
        }
        fields = ROW_KEYS + list(extra)
        with self.csv_path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for r in self.rows:
                w.writerow({**r, **extra})


def _write_stems_flac(stems_map, sr: int, out_dir: Path, np_mod, sf_mod) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, raw in stems_map.items():
        if hasattr(raw, "detach"):
            arr = raw.detach().float().cpu().numpy()
        else:
            arr = np_mod.asarray(raw, dtype=np_mod.float32)
        if arr.ndim == 1:
            arr = arr[np_mod.newaxis, :]
        audio = arr.T.astype(np_mod.float32, copy=False)
        audio = np_mod.ascontiguousarray(np_mod.clip(audio, -1.0, 1.0), dtype=np_mod.float32)
        sf_mod.write(str(out_dir / f"{name}.flac"), audio, int(sr), format="FLAC", subtype="PCM_24")
    return len(stems_map)


def _timed_run_deformer(deformer, separator, clip: Path, out_dir: Path, psutil_mod, np_mod, sf_mod):
    out_dir.mkdir(parents=True, exist_ok=True)
    mon = PeakRam(psutil_mod)
    mon.start()
    t0 = time.perf_counter()
    try:
        wav, sr = deformer.read_audio(str(clip))
        sr = int(sr)
        if wav.ndim == 2 and wav.shape[0] > 2:
            wav = wav[:2]
        stems = separator.separate(wav, sr)
        n_stems = _write_stems_flac(stems, sr, out_dir, np_mod, sf_mod)
        wall = time.perf_counter() - t0
    finally:
        mon.stop()
    return wall, n_stems, mon.peak / MB


def run_deformer_config(cfg, rec, runs, device, explicit_checkpoint, unique_deformer_models, psutil_mod, np_mod, sf_mod):
    name = cfg["name"]
    backend = cfg["backend"]
    try:
        import torch
        deformer = _import_deformer()
    except ImportError as exc:
        reason = f"not available: DeFormer backend requires torch and deformer ({exc})"
        for run in range(1, runs + 1):
            rec.record(make_row(name, backend, run, "not available", error=reason))
        return

    resolved_device = _resolve_torch_device(device, torch)
    if resolved_device == "cuda" and not torch.cuda.is_available():
        reason = "not available: CUDA requested but torch.cuda.is_available() is False"
        for run in range(1, runs + 1):
            rec.record(make_row(name, backend, run, "not available", error=reason))
        return

    threads = int(cfg["threads"])
    torch.set_num_threads(threads)
    threads_label = f"{torch.get_num_threads()} (torch, ov={cfg['overlap']})"

    try:
        checkpoint = _select_checkpoint(cfg["model"], explicit_checkpoint, unique_deformer_models)
    except Exception as exc:
        reason = f"checkpoint resolution failed: {type(exc).__name__}: {exc}"
        for run in range(1, runs + 1):
            rec.record(make_row(name, backend, run, "failed", threads=threads_label, error=reason))
        return

    clip, clip_seconds = rec.clip, rec.clip_seconds
    warm_err = ""
    separator = None
    try:
        model = deformer.load_model(checkpoint, device=resolved_device)
        separator = deformer.Separator(model, overlap=cfg["overlap"], batch_size=1)
        _timed_run_deformer(
            deformer,
            separator,
            clip,
            rec.out_dir / f"{name}_warmup_{rec.ts}",
            psutil_mod,
            np_mod,
            sf_mod,
        )
    except Exception as exc:
        warm_err = f"warm-up failed: {type(exc).__name__}: {exc}"

    for run in range(1, runs + 1):
        if warm_err or separator is None:
            rec.record(make_row(name, backend, run, "failed", threads=threads_label, error=warm_err))
            continue
        try:
            wall, stems, peak = _timed_run_deformer(
                deformer,
                separator,
                clip,
                rec.out_dir / f"{name}_{run}_{rec.ts}",
                psutil_mod,
                np_mod,
                sf_mod,
            )
            rec.record(
                make_row(
                    name, backend, run, "ok",
                    wall=wall, clip_seconds=clip_seconds,
                    peak=peak, threads=threads_label, stems=stems,
                )
            )
        except Exception as exc:
            rec.record(
                make_row(
                    name, backend, run, "failed",
                    threads=threads_label, error=f"{type(exc).__name__}: {exc}",
                )
            )


def _timed_run_demucs(separate_fn, cfg, provider, clip: Path, out_dir: Path, psutil_mod):
    out_dir.mkdir(parents=True, exist_ok=True)
    mon = PeakRam(psutil_mod)
    mon.start()
    t0 = time.perf_counter()
    try:
        stems = separate_fn(
            clip,
            out_dir,
            model=cfg["model"],
            providers=provider,
            progress=False,
            verbose=False,
        )
        wall = time.perf_counter() - t0
    finally:
        mon.stop()
    return wall, len(stems), mon.peak / MB


def run_demucs_config(cfg, rec, runs, device, psutil_mod):
    name = cfg["name"]
    backend = cfg["backend"]
    try:
        import onnxruntime as ort
        import demucs_onnx
        import demucs_onnx.inference as dinf
        from demucs_onnx import separate
    except ImportError as exc:
        reason = (
            f"not available: Demucs backend requires optional demucs-onnx and onnxruntime ({exc})"
        )
        for run in range(1, runs + 1):
            rec.record(make_row(name, backend, run, "not available", error=reason))
        return

    provider = _resolve_demucs_provider(device, cfg["provider"])
    avail = ort.get_available_providers()
    if provider == "dml" and "DmlExecutionProvider" not in avail:
        reason = (
            f"not available: DmlExecutionProvider not in onnxruntime {ort.__version__} "
            f"providers ({', '.join(avail)})"
        )
        for run in range(1, runs + 1):
            rec.record(make_row(name, backend, run, "not available", error=reason))
        return
    if cfg["model"] not in dinf.MODEL_REGISTRY:
        reason = (
            f"not available: demucs-onnx {demucs_onnx.__version__} does not expose {cfg['model']}"
        )
        for run in range(1, runs + 1):
            rec.record(make_row(name, backend, run, "not available", error=reason))
        return

    session_log = []

    def make_threaded_session(n_threads):
        def make_session(onnx_path, providers):
            so = ort.SessionOptions()
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            so.intra_op_num_threads = n_threads
            so.inter_op_num_threads = 1
            sess = ort.InferenceSession(str(onnx_path), sess_options=so, providers=list(providers))
            session_log.append(sess)
            return sess
        return make_session

    threads_label = "ORT default (not set)"
    original = None
    if cfg["threads"] is not None:
        if hasattr(dinf, "_make_session"):
            original = dinf._make_session
            dinf._make_session = make_threaded_session(cfg["threads"])
            threads_label = f"requested {cfg['threads']}"
        else:
            threads_label = "not controllable"

    dinf.session_pool().clear()
    clip, clip_seconds = rec.clip, rec.clip_seconds
    try:
        warm_err = ""
        try:
            _timed_run_demucs(separate, cfg, provider, clip, rec.out_dir / f"{name}_warmup_{rec.ts}", psutil_mod)
        except Exception as exc:
            warm_err = f"warm-up failed: {type(exc).__name__}: {exc}"
        if session_log:
            threads_label = (
                f"{session_log[-1].get_session_options().intra_op_num_threads} (read from session)"
            )

        for run in range(1, runs + 1):
            if warm_err:
                rec.record(make_row(name, backend, run, "failed", threads=threads_label, error=warm_err))
                continue
            try:
                wall, stems, peak = _timed_run_demucs(
                    separate, cfg, provider, clip, rec.out_dir / f"{name}_{run}_{rec.ts}", psutil_mod
                )
                rec.record(
                    make_row(
                        name, backend, run, "ok",
                        wall=wall, clip_seconds=clip_seconds,
                        peak=peak, threads=threads_label, stems=stems,
                    )
                )
            except Exception as exc:
                rec.record(
                    make_row(
                        name, backend, run, "failed",
                        threads=threads_label, error=f"{type(exc).__name__}: {exc}",
                    )
                )
    finally:
        if original is not None:
            dinf._make_session = original
        dinf.session_pool().clear()


def select_configs(backend: str, models_arg: str | None) -> list[dict]:
    if backend == "deformer":
        configs = list(DEFORMER_CONFIGS)
    elif backend == "demucs":
        configs = list(DEMUCS_CONFIGS)
    else:
        configs = list(ALL_CONFIGS)

    if models_arg:
        wanted = {m.strip() for m in models_arg.split(",") if m.strip()}
        configs = [c for c in configs if c["model"] in wanted]
    return configs


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="Benchmark DeFormer (default) and optional demucs-onnx separation on this machine."
    )
    ap.add_argument("song", help="Path to the song (mp3, wav, flac, ...)")
    ap.add_argument(
        "--backend",
        choices=("deformer", "demucs", "all"),
        default="deformer",
        help="Backend suite to benchmark (default: deformer)",
    )
    ap.add_argument(
        "--device",
        choices=("cpu", "cuda", "auto"),
        default="cpu",
        help="Device to run on (default: cpu)",
    )
    ap.add_argument(
        "--models",
        default=None,
        help="Optional comma-separated filter of model names (e.g. deformer_s,deformer_m,htdemucs,htdemucs_6s)",
    )
    ap.add_argument(
        "--runs",
        type=int,
        default=2,
        help="Number of timed runs per config after warm-up (default: 2)",
    )
    ap.add_argument(
        "--checkpoint",
        default=None,
        help="Optional explicit local path or URL for a DeFormer checkpoint",
    )
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.runs < 1:
        sys.exit("--runs must be >= 1")

    song = Path(args.song).expanduser().resolve()
    if not song.is_file():
        sys.exit(f"File not found: {song}")

    configs = select_configs(args.backend, args.models)
    if not configs:
        sys.exit(
            f"No benchmark configs matched --backend={args.backend!r} and --models={args.models!r}"
        )

    try:
        import numpy as np
        import psutil
        import soundfile as sf
    except ImportError as exc:
        sys.exit(
            f"Missing core dependency: {exc}. Install with: python -m pip install numpy psutil soundfile"
        )

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = BENCH_DIR / "out"
    out_dir.mkdir(exist_ok=True)

    clip = BENCH_DIR / "clip.wav"
    clip_backend, clip_start = make_clip(song, clip, np, sf)
    ci = sf.info(str(clip))
    clip_seconds = ci.frames / ci.samplerate

    info = machine_info(psutil)
    rec = Recorder(song, clip, clip_backend, clip_start, clip_seconds, ts, info, out_dir)
    unique_deformer_models = {c["model"] for c in configs if c["backend"] == "deformer"}

    print(f"Song: {song}")
    print(f"Clip: {clip} ({clip_seconds:.2f} s, start {clip_start:.2f} s, cut with {clip_backend})")
    print("Machine: " + "; ".join(f"{k}={v}" for k, v in info.items()))
    for n in NOTES:
        print(f"NOTE: {n}")
    print()
    print(HEADER_TEXT, flush=True)

    for cfg in configs:
        try:
            if cfg["backend"] == "deformer":
                run_deformer_config(
                    cfg, rec, args.runs, args.device, args.checkpoint,
                    unique_deformer_models, psutil, np, sf,
                )
            else:
                run_demucs_config(cfg, rec, args.runs, args.device, psutil)
        except Exception as exc:
            for run in range(1, args.runs + 1):
                rec.record(
                    make_row(
                        cfg["name"], cfg["backend"], run, "failed",
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )

    print()
    print(f"Results: {rec.txt_path}")
    print(f"Results: {rec.csv_path}")
    print(f"Stems:   {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
