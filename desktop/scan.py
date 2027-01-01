"""Stem separation worker process (DeFormer default + optional Demucs) and parent-side ScanJob."""
from __future__ import annotations

import datetime as dt
import json
import logging
import multiprocessing as mp
import os
import queue
import sys
import time
import traceback
import warnings
from pathlib import Path

import cache
import config

log = logging.getLogger("dotsengine.scan")

# demucs-onnx always uses a fixed quarter-segment overlap and ignores custom overlap values.
DEMUCS_FIXED_OVERLAP = 0.25


def _ensure_stdio() -> None:
    """Under pythonw.exe on Windows, sys.stdout/sys.stderr can be None; bind them to os.devnull."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _import_deformer():
    """Import the deformer package, falling back to config.DEFORMER_DIR on sys.path."""
    try:
        import deformer
        return deformer
    except ModuleNotFoundError:
        deformer_dir = Path(config.DEFORMER_DIR)
        if deformer_dir.exists():
            deformer_str = str(deformer_dir)
            if deformer_str not in sys.path:
                sys.path.insert(0, deformer_str)
            import deformer
            return deformer
        raise


def _resolve_device(device, torch_mod) -> str:
    """Resolve explicit device or 'auto'/empty into a concrete torch device string."""
    cleaned = device.strip() if isinstance(device, str) else device
    if cleaned in (None, "", "auto"):
        return "cuda" if torch_mod.cuda.is_available() else "cpu"
    return str(cleaned)


def _resolve_demucs_provider(device) -> str:
    """Resolve explicit provider/device or 'auto'/empty into a Demucs ONNX provider string."""
    cleaned = device.strip() if isinstance(device, str) else device
    if cleaned in (None, "", "auto"):
        return config.DEMUCS_PROVIDER
    return str(cleaned)


def _emit(out_queue, kind: str, payload) -> None:
    if out_queue is not None:
        out_queue.put((kind, payload))


def _fmt_duration(seconds: float) -> str:
    """Format a duration in seconds as 'Xs', 'Xm YYs', or 'Xh YYm'."""
    total = max(0, int(round(seconds)))
    if total < 60:
        return f"{total} s"
    if total < 3600:
        m, s = divmod(total, 60)
        return f"{m}m {s:02d}s"
    h, rem = divmod(total, 3600)
    m = rem // 60
    return f"{h}h {m:02d}m"


def _clamp_overlap(overlap: float | None) -> float:
    """Resolve and clamp overlap fraction into [0.0, 0.99)."""
    val = config.SCAN_OVERLAP if overlap is None else float(overlap)
    if val < 0.0:
        return 0.0
    if val >= 0.99:
        return 0.9899
    return val


def _clamp_threads(threads: int | None) -> int:
    """Resolve and clamp CPU thread count to at least 1."""
    val = config.SCAN_THREADS if threads is None else int(threads)
    return max(1, val)


def _separate_deformer_with_progress(separator, wav, sample_rate: int, stem_names, on_progress=None):
    """Run DeFormer overlap-add separation with per-batch progress callbacks.

    Falls back to separator.separate(...) if the separator does not expose
    DeFormer's internal _window_starts/cfg/model attributes (e.g. test fakes).
    """
    if not (
        hasattr(separator, "_window_starts")
        and hasattr(separator, "cfg")
        and hasattr(separator, "model")
    ):
        return separator.separate(wav, sample_rate, stems=stem_names)

    import torch
    import torchaudio

    cfg = separator.cfg
    sample_rate = int(sample_rate or cfg.sample_rate)
    wav = wav.float().reshape(-1, wav.shape[-1])
    if wav.shape[0] == 1 and cfg.audio_channels == 2:
        warnings.warn("mono input duplicated to stereo; the model was trained on stereo")
        wav = wav.repeat(2, 1)
    n_in = wav.shape[-1]
    if sample_rate != cfg.sample_rate:
        wav = torchaudio.functional.resample(wav, sample_rate, cfg.sample_rate)

    with torch.no_grad():
        seg = cfg.segment_samples
        n = wav.shape[-1]
        wav = torch.nn.functional.pad(wav.float().cpu(), (0, max(0, seg - n)))
        starts = separator._window_starts(wav.shape[-1])
        total = len(starts)
        if on_progress is not None:
            on_progress(0, total)
        weight = torch.hann_window(seg, periodic=True).clamp_min(1e-2)
        acc = torch.zeros(len(cfg.sources), wav.shape[0], wav.shape[-1])
        norm = torch.zeros(wav.shape[-1])
        batch_size = max(1, int(getattr(separator, "batch_size", 1)))
        device = separator.device
        for i in range(0, total, batch_size):
            batch = starts[i:i + batch_size]
            chunks = torch.stack([wav[:, s:s + seg] for s in batch]).to(device)
            out = separator.model(chunks).float().cpu()
            for s, stems in zip(batch, out):
                acc[..., s:s + seg] += stems * weight
                norm[s:s + seg] += weight
            del chunks, out
            if on_progress is not None:
                on_progress(min(total, i + len(batch)), total)
        separated = (acc / norm.clamp_min(1e-8))[..., :n]

    names = list(stem_names or cfg.sources)
    result = {}
    for name in names:
        sig = separated[cfg.sources.index(name)]
        if sample_rate != cfg.sample_rate:
            sig = torchaudio.functional.resample(sig, cfg.sample_rate, sample_rate)
        result[name] = sig[..., :n_in].contiguous()
    return result


def _write_stems(stems_map, stem_names, sr: int, temp_dir: str | os.PathLike) -> float:
    """Validate, clip, and write stems as 24-bit FLAC files into temp_dir. Returns max peak."""
    import numpy as np
    import soundfile as sf

    temp = Path(temp_dir)
    temp.mkdir(parents=True, exist_ok=False)

    max_peak = 0.0
    for name in stem_names:
        if name not in stems_map:
            raise KeyError(f"missing stem from separation output: {name}")
        raw = stems_map[name]
        if hasattr(raw, "detach"):
            arr = raw.detach().float().cpu().numpy()
        else:
            arr = np.asarray(raw, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr[np.newaxis, :]
        audio = arr.T.astype(np.float32, copy=False)
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        if peak > max_peak:
            max_peak = peak
        audio = np.ascontiguousarray(np.clip(audio, -1.0, 1.0), dtype=np.float32)
        sf.write(
            str(temp / f"{name}.flac"),
            audio,
            int(sr),
            format="FLAC",
            subtype=config.FLAC_SUBTYPE,
        )
    return max_peak


def _separate_deformer(
    src: str | os.PathLike,
    temp_dir: str | os.PathLike,
    sha: str,
    model_name: str | None,
    model_used: str,
    device: str | None,
    out_queue,
    overlap: float | None = None,
    threads: int | None = None,
) -> dict:
    """Run DeFormer separation for one audio file into temp_dir and return meta dict."""
    t0 = time.perf_counter()
    src_str = str(src)
    stem_names = config.model_stems(model_used)
    resolved_overlap = _clamp_overlap(overlap)
    resolved_threads = _clamp_threads(threads)

    _emit(out_queue, "stage", "Loading model")
    import torch

    deformer = _import_deformer()

    torch.set_num_threads(resolved_threads)
    try:
        torch.set_num_interop_threads(1)
    except RuntimeError:
        pass

    checkpoint = config.resolve_checkpoint(model_name)
    resolved_device = _resolve_device(device or config.SCAN_DEVICE, torch)
    model = deformer.load_model(checkpoint, device=resolved_device)

    _emit(out_queue, "stage", "Reading audio")
    wav, sr = deformer.read_audio(src_str)
    sr = int(sr)
    if wav.ndim == 2 and wav.shape[0] > 2:
        wav = wav[:2]
    n_frames = int(wav.shape[-1])
    duration_s = n_frames / sr

    _emit(out_queue, "stage", "Separating")
    separator = deformer.Separator(
        model,
        overlap=resolved_overlap,
        batch_size=config.SCAN_BATCH_SIZE,
    )
    stems = _separate_deformer_with_progress(
        separator,
        wav,
        sr,
        stem_names,
        on_progress=lambda done, total: _emit(out_queue, "progress", (done, total)),
    )

    _emit(out_queue, "stage", "Writing stems")
    max_peak = _write_stems(stems, stem_names, sr, temp_dir)

    meta = {
        "title": Path(src_str).stem,
        "original_path": src_str,
        "sha256": sha,
        "duration_s": duration_s,
        "sample_rate": sr,
        "stems": list(stem_names),
        "file_format": "FLAC",
        "sample_format": config.FLAC_SUBTYPE,
        "backend": "deformer",
        "model_name": model_used,
        "model_version": f"deformer {getattr(deformer, '__version__', 'unknown')}",
        "checkpoint": str(checkpoint),
        "device": resolved_device,
        "threads": resolved_threads,
        "overlap": resolved_overlap,
        "batch_size": config.SCAN_BATCH_SIZE,
        "max_peak": max_peak,
        "scan_seconds": round(time.perf_counter() - t0, 2),
        "scanned_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    (Path(temp_dir) / config.META_FILE).write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def _separate_demucs(
    src: str | os.PathLike,
    temp_dir: str | os.PathLike,
    sha: str,
    model_used: str,
    device: str | None,
    out_queue,
    overlap: float | None = None,
    threads: int | None = None,
) -> dict:
    """Run optional Demucs ONNX separation for one audio file into temp_dir and return meta dict."""
    t0 = time.perf_counter()
    src_str = str(src)
    stem_names = config.model_stems(model_used)
    resolved_threads = _clamp_threads(threads)

    _emit(out_queue, "stage", "Loading model")
    try:
        import onnxruntime as ort
        import demucs_onnx
        import demucs_onnx.inference as dinf
        from demucs_onnx import separate
    except (ImportError, ModuleNotFoundError) as exc:
        raise RuntimeError(
            "Demucs backend requires optional packages 'demucs-onnx' and 'onnxruntime'. "
            "Install them with: pip install demucs-onnx onnxruntime, or select a DeFormer model."
        ) from exc

    import soundfile as sf

    provider = _resolve_demucs_provider(device)

    _emit(out_queue, "stage", "Reading audio")
    info = sf.info(src_str)
    sr = int(info.samplerate)
    duration_s = info.frames / sr

    def make_session(onnx_path, providers):
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.intra_op_num_threads = resolved_threads
        so.inter_op_num_threads = 1
        return ort.InferenceSession(str(onnx_path), sess_options=so, providers=list(providers))

    has_orig = hasattr(dinf, "_make_session")
    orig_make_session = getattr(dinf, "_make_session", None)
    dinf._make_session = make_session
    try:
        _emit(out_queue, "stage", "Separating")
        stems = separate(
            src_str,
            None,
            model=model_used,
            providers=provider,
            progress=False,
            verbose=False,
        )
    finally:
        if has_orig:
            dinf._make_session = orig_make_session
        elif hasattr(dinf, "_make_session"):
            delattr(dinf, "_make_session")

    _emit(out_queue, "stage", "Writing stems")
    max_peak = _write_stems(stems, stem_names, sr, temp_dir)

    meta = {
        "title": Path(src_str).stem,
        "original_path": src_str,
        "sha256": sha,
        "duration_s": duration_s,
        "sample_rate": sr,
        "stems": list(stem_names),
        "file_format": "FLAC",
        "sample_format": config.FLAC_SUBTYPE,
        "backend": "demucs",
        "model_name": model_used,
        "model_version": f"demucs-onnx {getattr(demucs_onnx, '__version__', 'unknown')}",
        "providers": provider,
        "device": provider,
        "threads": resolved_threads,
        "overlap": DEMUCS_FIXED_OVERLAP,
        "max_peak": max_peak,
        "scan_seconds": round(time.perf_counter() - t0, 2),
        "scanned_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    (Path(temp_dir) / config.META_FILE).write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def separate_file(
    src: str | os.PathLike,
    temp_dir: str | os.PathLike,
    sha: str,
    model_name: str | None = None,
    device: str | None = None,
    out_queue=None,
    overlap: float | None = None,
    threads: int | None = None,
) -> dict:
    """Run stem separation for one audio file into temp_dir and return meta dict."""
    _ensure_stdio()
    model_used = model_name or config.MODEL_NAME
    backend = config.model_backend(model_used)
    if backend == "deformer":
        return _separate_deformer(
            src,
            temp_dir,
            sha,
            model_name=model_name,
            model_used=model_used,
            device=device,
            out_queue=out_queue,
            overlap=overlap,
            threads=threads,
        )
    if backend == "demucs":
        return _separate_demucs(
            src,
            temp_dir,
            sha,
            model_used=model_used,
            device=device,
            out_queue=out_queue,
            overlap=overlap,
            threads=threads,
        )
    raise ValueError(f"Unsupported backend {backend!r} for model {model_used!r}")


def scan_worker(
    src,
    temp_dir,
    sha,
    out_queue,
    model_name=None,
    device=None,
    overlap=None,
    threads=None,
) -> None:
    """Runs in a child process. Reports ('stage' | 'progress' | 'done' | 'error', payload) on out_queue."""
    _ensure_stdio()
    try:
        try:
            import psutil

            if hasattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS"):
                psutil.Process(os.getpid()).nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        except Exception:
            pass

        meta = separate_file(
            src,
            temp_dir,
            sha,
            model_name=model_name,
            device=device,
            out_queue=out_queue,
            overlap=overlap,
            threads=threads,
        )
        out_queue.put(("done", meta))
    except Exception:
        out_queue.put(("error", traceback.format_exc()))


class ScanJob:
    """Parent side of one scan: owns the worker process and its temporary folder."""

    def __init__(self, src, sha, duration, model_name=None, device=None, overlap=None, threads=None):
        self.src = str(src)
        self.sha = sha
        self.duration = float(duration)
        self._requested_model = model_name
        self.model_name = model_name or config.MODEL_NAME
        self.device = device
        self.overlap = _clamp_overlap(overlap)
        self.threads = _clamp_threads(threads)
        self.temp_dir = cache.new_temp_dir(sha, model=self.model_name)
        ctx = mp.get_context("spawn")
        self._queue = ctx.Queue()
        self._proc = ctx.Process(
            target=scan_worker,
            args=(
                self.src,
                str(self.temp_dir),
                self.sha,
                self._queue,
                self._requested_model,
                self.device,
                self.overlap,
                self.threads,
            ),
            daemon=True,
            name="dotsengine-scan",
        )
        self._t0 = None
        self.stage = "Starting"
        self.done_chunks = 0
        self.total_chunks = 0
        self._sep_t0 = None

    def start(self) -> None:
        self._t0 = time.perf_counter()
        self._proc.start()
        log.info(
            "scan started: %s (sha256 %s, model %s) into %s",
            self.src,
            self.sha,
            self.model_name,
            self.temp_dir,
        )

    def elapsed(self) -> float:
        return time.perf_counter() - self._t0 if self._t0 is not None else 0.0

    def estimate_s(self) -> float:
        return config.model_estimate_factor(self.model_name) * self.duration

    def fraction(self) -> float:
        if self.total_chunks > 0:
            return min(0.99, self.done_chunks / self.total_chunks)
        return min(0.99, self.elapsed() / max(self.estimate_s(), 1e-6))

    def progress_text(self) -> str:
        if self.total_chunks > 0:
            if self.done_chunks > 0 and self._sep_t0 is not None:
                sep_elapsed = max(1e-6, time.perf_counter() - self._sep_t0)
                sec_per_chunk = sep_elapsed / self.done_chunks
                remaining = sec_per_chunk * max(0, self.total_chunks - self.done_chunks)
                pct = int(round(100.0 * self.done_chunks / self.total_chunks))
                return (
                    f"{self.stage} chunk {self.done_chunks}/{self.total_chunks} ({pct}%): "
                    f"{_fmt_duration(self.elapsed())} elapsed, "
                    f"~{_fmt_duration(remaining)} left ({sec_per_chunk:.1f} s/chunk)"
                )
            return (
                f"{self.stage} chunk 0/{self.total_chunks}: "
                f"{_fmt_duration(self.elapsed())} elapsed (measuring speed...)"
            )
        return (
            f"{self.stage} (estimate, not measured): "
            f"{_fmt_duration(self.elapsed())} elapsed, "
            f"about {_fmt_duration(self.estimate_s())} expected"
        )

    def poll(self):
        """Returns ('done', meta) or ('error', text) once the worker has finished, else None."""
        alive = self._proc.is_alive()
        result = None
        while True:
            try:
                kind, payload = self._queue.get_nowait()
            except queue.Empty:
                break
            if kind == "stage":
                self.stage = payload
            elif kind == "progress":
                done, total = payload
                self.done_chunks = int(done)
                self.total_chunks = int(total)
                if self._sep_t0 is None:
                    self._sep_t0 = time.perf_counter()
            elif result is None:
                result = (kind, payload)
        if result is None and not alive:
            result = (
                "error",
                f"scan process ended without a result (exit code {self._proc.exitcode})",
            )
        return result

    def finish(self) -> None:
        self._proc.join(30)
        if self._proc.is_alive():
            self._proc.terminate()
            self._proc.join(10)

    def cancel(self) -> bool:
        """Stop the worker and remove only this scan's temporary folder. Returns True if it is gone."""
        if self._proc.is_alive():
            self._proc.terminate()
            self._proc.join(10)
        removed = cache.discard_temp(self.temp_dir)
        log.info("scan cancelled: %s (temporary folder removed: %s)", self.src, removed)
        return removed
