"""Benchmark demucs-onnx music source separation on this machine.

Usage:
    python bench_separation.py "path/to/song.mp3"

Writes bench/clip.wav, bench/out/<config>_<run>_<timestamp>/ (stems),
bench/results_<timestamp>.txt and bench/results_<timestamp>.csv.
Nothing is deleted.
"""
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

try:
    import numpy as np
    import onnxruntime as ort
    import psutil
    import soundfile as sf
    import demucs_onnx
    import demucs_onnx.inference as dinf
    from demucs_onnx import separate
except ImportError as exc:
    sys.exit(f"Missing dependency: {exc}. Install with: python -m pip install demucs-onnx psutil")

BENCH_DIR = Path(__file__).resolve().parent
CLIP_SECONDS = 30
SONG_SECONDS = {"3 min": 180, "4 min": 240}
MB = 1024 ** 2

CONFIGS = [
    {"name": "a_cpu_2threads_htdemucs", "model": "htdemucs", "provider": "cpu", "threads": 2},
    {"name": "b_cpu_4threads_htdemucs", "model": "htdemucs", "provider": "cpu", "threads": 4},
    {"name": "c_dml_htdemucs", "model": "htdemucs", "provider": "dml", "threads": None},
    {"name": "d_cpu_4threads_htdemucs_6s", "model": "htdemucs_6s", "provider": "cpu", "threads": 4},
]

ROW_KEYS = ["config", "run", "status", "wall_s", "rtf", "min_3min", "min_4min",
            "peak_ram_mb", "threads", "stems", "error"]

NOTES = [
    "Run 1 and run 2 are timed after one unrecorded warm-up per config. The first config downloads "
    "model weights (needs internet once), so its warm-up is not representative.",
    "Thread control: demucs-onnx exposes no thread option. Threads are set by replacing "
    "demucs_onnx.inference._make_session (SessionOptions.intra_op_num_threads); the value read back "
    "from the session is recorded.",
    "Peak RAM = max sum of RSS over this process and its child processes, sampled every 0.2 s.",
    "Wall time covers audio load, resampling, ONNX inference and writing stems. Session creation "
    "happens in the warm-up.",
    "RTF = wall seconds / clip seconds. Est. minutes = RTF x song length / 60.",
]


def cpu_name():
    if platform.system() == "Windows":
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-CimInstance Win32_Processor | Select-Object -First 1).Name"],
                capture_output=True, text=True, timeout=30,
            ).stdout.strip()
            if out:
                return out
        except (OSError, subprocess.SubprocessError):
            pass
    return platform.processor() or "unknown"


def machine_info():
    return {
        "cpu_name": cpu_name(),
        "physical_cores": psutil.cpu_count(logical=False),
        "logical_cores": psutil.cpu_count(logical=True),
        "ram_total_gb": round(psutil.virtual_memory().total / 1024 ** 3, 1),
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "onnxruntime": ort.__version__,
        "ort_providers": ";".join(ort.get_available_providers()),
        "demucs_onnx": importlib.metadata.version("demucs-onnx"),
    }


def make_clip(song, clip):
    """Cut a 30 s clip from the middle. Returns (backend, start_seconds)."""
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg and ffprobe:
        dur = float(subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(song)],
            capture_output=True, text=True, check=True).stdout.strip())
        start = max(0.0, dur / 2 - CLIP_SECONDS / 2)
        subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(song),
             "-t", str(CLIP_SECONDS), "-ac", "2", "-ar", "44100", str(clip)],
            check=True)
        return "ffmpeg", start
    info = sf.info(str(song))
    want = CLIP_SECONDS * info.samplerate
    frames = min(int(want), info.frames)
    start_frame = max(0, info.frames // 2 - frames // 2)
    data, sr = sf.read(str(song), start=start_frame, frames=frames, dtype="float32", always_2d=True)
    data = np.repeat(data, 2, axis=1) if data.shape[1] == 1 else data[:, :2]
    sf.write(str(clip), data, sr, subtype="PCM_16")
    return "soundfile (ffmpeg not found on PATH)", start_frame / sr


class PeakRam:
    """Samples RSS of this process plus its children and keeps the peak."""

    def __init__(self):
        self.peak = 0
        self._me = psutil.Process(os.getpid())
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _sample(self):
        total = 0
        try:
            for p in [self._me, *self._me.children(recursive=True)]:
                try:
                    total += p.memory_info().rss
                except psutil.Error:
                    pass
        except psutil.Error:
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


_session_log = []


def make_threaded_session(n_threads):
    def make_session(onnx_path, providers):
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.intra_op_num_threads = n_threads
        so.inter_op_num_threads = 1
        sess = ort.InferenceSession(str(onnx_path), sess_options=so, providers=list(providers))
        _session_log.append(sess)
        return sess
    return make_session


def make_row(name, run, status, wall=None, clip_seconds=None, peak=None,
             threads="", stems="", error=""):
    row = {"config": name, "run": str(run), "status": status, "wall_s": "", "rtf": "",
           "min_3min": "", "min_4min": "", "peak_ram_mb": "", "threads": threads,
           "stems": str(stems), "error": error.replace("\n", " | ").strip()}
    if wall is not None:
        rtf = wall / clip_seconds
        row.update({
            "wall_s": f"{wall:.2f}",
            "rtf": f"{rtf:.3f}",
            "min_3min": f"{rtf * SONG_SECONDS['3 min'] / 60:.2f}",
            "min_4min": f"{rtf * SONG_SECONDS['4 min'] / 60:.2f}",
            "peak_ram_mb": f"{peak:.0f}",
        })
    return row


def row_text(r):
    return (f"{r['config']:<28}{r['run']:<5}{r['status']:<14}{r['wall_s']:>9}{r['rtf']:>8}"
            f"{r['min_3min']:>10}{r['min_4min']:>10}{r['peak_ram_mb']:>10}  "
            f"{r['threads']:<30}{r['stems']:>6}  {r['error']}")


HEADER_TEXT = (f"{'config':<28}{'run':<5}{'status':<14}{'wall_s':>9}{'rtf':>8}"
               f"{'min@3min':>10}{'min@4min':>10}{'peakMB':>10}  "
               f"{'threads':<30}{'stems':>6}  error")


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
        self.rows = []
        self.txt_path = BENCH_DIR / f"results_{ts}.txt"
        self.csv_path = BENCH_DIR / f"results_{ts}.csv"

    def record(self, row):
        self.rows.append(row)
        print(row_text(row), flush=True)
        self.save()

    def save(self):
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

        extra = {**self.info, "song": self.song, "clip_backend": self.clip_backend,
                 "clip_start_s": f"{self.clip_start:.2f}", "clip_seconds": f"{self.clip_seconds:.2f}",
                 "timestamp": self.ts}
        fields = ROW_KEYS + list(extra)
        with self.csv_path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for r in self.rows:
                w.writerow({**r, **extra})


def timed_run(cfg, clip, clip_seconds, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    mon = PeakRam()
    mon.start()
    t0 = time.perf_counter()
    try:
        stems = separate(clip, out_dir, model=cfg["model"], providers=cfg["provider"],
                         progress=False, verbose=False)
        wall = time.perf_counter() - t0
    finally:
        mon.stop()
    return wall, len(stems), mon.peak / MB


def run_config(cfg, rec):
    name = cfg["name"]
    avail = ort.get_available_providers()
    if cfg["provider"] == "dml" and "DmlExecutionProvider" not in avail:
        reason = (f"not available: DmlExecutionProvider not in onnxruntime {ort.__version__} "
                  f"providers ({', '.join(avail)})")
        for run in (1, 2):
            rec.record(make_row(name, run, "not available", error=reason))
        return
    if cfg["model"] not in dinf.MODEL_REGISTRY:
        reason = f"not available: demucs-onnx {demucs_onnx.__version__} does not expose {cfg['model']}"
        for run in (1, 2):
            rec.record(make_row(name, run, "not available", error=reason))
        return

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
    _session_log.clear()
    clip, clip_seconds = rec.clip, rec.clip_seconds
    try:
        warm_err = ""
        try:
            timed_run(cfg, clip, clip_seconds, rec.out_dir / f"{name}_warmup_{rec.ts}")
        except Exception as exc:
            warm_err = f"warm-up failed: {type(exc).__name__}: {exc}"
        if _session_log:
            threads_label = f"{_session_log[-1].get_session_options().intra_op_num_threads} (read from session)"

        for run in (1, 2):
            if warm_err:
                rec.record(make_row(name, run, "failed", threads=threads_label, error=warm_err))
                continue
            try:
                wall, stems, peak = timed_run(cfg, clip, clip_seconds,
                                              rec.out_dir / f"{name}_{run}_{rec.ts}")
                rec.record(make_row(name, run, "ok", wall=wall, clip_seconds=clip_seconds,
                                    peak=peak, threads=threads_label, stems=stems))
            except Exception as exc:
                rec.record(make_row(name, run, "failed", threads=threads_label,
                                    error=f"{type(exc).__name__}: {exc}"))
    finally:
        if original is not None:
            dinf._make_session = original
        dinf.session_pool().clear()
        _session_log.clear()


def main():
    ap = argparse.ArgumentParser(description="Benchmark demucs-onnx separation on this machine.")
    ap.add_argument("song", help="Path to the song (mp3, wav, flac, ...)")
    args = ap.parse_args()

    song = Path(args.song).expanduser().resolve()
    if not song.is_file():
        sys.exit(f"File not found: {song}")

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = BENCH_DIR / "out"
    out_dir.mkdir(exist_ok=True)

    clip = BENCH_DIR / "clip.wav"
    clip_backend, clip_start = make_clip(song, clip)
    ci = sf.info(str(clip))
    clip_seconds = ci.frames / ci.samplerate

    info = machine_info()
    rec = Recorder(song, clip, clip_backend, clip_start, clip_seconds, ts, info, out_dir)

    print(f"Song: {song}")
    print(f"Clip: {clip} ({clip_seconds:.2f} s, start {clip_start:.2f} s, cut with {clip_backend})")
    print("Machine: " + "; ".join(f"{k}={v}" for k, v in info.items()))
    for n in NOTES:
        print(f"NOTE: {n}")
    print()
    print(HEADER_TEXT, flush=True)

    for cfg in CONFIGS:
        try:
            run_config(cfg, rec)
        except Exception as exc:
            for run in (1, 2):
                rec.record(make_row(cfg["name"], run, "failed",
                                    error=f"{type(exc).__name__}: {exc}"))

    print()
    print(f"Results: {rec.txt_path}")
    print(f"Results: {rec.csv_path}")
    print(f"Stems:   {out_dir}")


if __name__ == "__main__":
    main()
