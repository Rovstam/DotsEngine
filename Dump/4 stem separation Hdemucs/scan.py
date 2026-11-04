"""Separation in a worker process, plus the parent-side job that publishes or discards its output."""
import datetime as dt
import json
import logging
import multiprocessing as mp
import os
import queue
import time
import traceback
from pathlib import Path

import cache
import config

log = logging.getLogger("dotsengine.scan")


def scan_worker(src, temp_dir, sha, out_queue):
    """Runs in a child process. Reports ('stage' | 'done' | 'error', payload) on out_queue."""
    t0 = time.perf_counter()
    try:
        import numpy as np
        import onnxruntime as ort
        import psutil
        import soundfile as sf

        import demucs_onnx
        import demucs_onnx.inference as dinf
        from demucs_onnx import separate

        if hasattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS"):
            psutil.Process(os.getpid()).nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)

        def make_session(onnx_path, providers):
            so = ort.SessionOptions()
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            so.intra_op_num_threads = config.SCAN_THREADS
            so.inter_op_num_threads = 1
            return ort.InferenceSession(str(onnx_path), sess_options=so, providers=list(providers))

        dinf._make_session = make_session

        info = sf.info(src)
        out_queue.put(("stage", "Separating"))
        stems = separate(src, None, model=config.MODEL_NAME, providers=config.SCAN_PROVIDER,
                         progress=False, verbose=False)

        out_queue.put(("stage", "Writing stems"))
        temp = Path(temp_dir)
        temp.mkdir(parents=True, exist_ok=False)
        for name in config.STEM_NAMES:
            audio = np.ascontiguousarray(stems[name].T)
            sf.write(str(temp / f"{name}.flac"), audio, info.samplerate,
                     format="FLAC", subtype=config.FLAC_SUBTYPE)

        meta = {
            "title": Path(src).stem,
            "original_path": src,
            "sha256": sha,
            "duration_s": info.frames / info.samplerate,
            "sample_rate": info.samplerate,
            "stems": list(config.STEM_NAMES),
            "file_format": "FLAC",
            "sample_format": config.FLAC_SUBTYPE,
            "model_name": config.MODEL_NAME,
            "model_version": f"demucs-onnx {demucs_onnx.__version__}",
            "providers": config.SCAN_PROVIDER,
            "threads": config.SCAN_THREADS,
            "scan_seconds": round(time.perf_counter() - t0, 2),
            "scanned_at": dt.datetime.now().isoformat(timespec="seconds"),
        }
        (temp / config.META_FILE).write_text(json.dumps(meta, indent=2), encoding="utf-8")
        out_queue.put(("done", meta))
    except Exception:
        out_queue.put(("error", traceback.format_exc()))


class ScanJob:
    """Parent side of one scan: owns the worker process and its temporary folder."""

    def __init__(self, src, sha, duration):
        self.src = str(src)
        self.sha = sha
        self.duration = float(duration)
        self.temp_dir = cache.new_temp_dir(sha)
        ctx = mp.get_context("spawn")
        self._queue = ctx.Queue()
        self._proc = ctx.Process(target=scan_worker,
                                 args=(self.src, str(self.temp_dir), sha, self._queue),
                                 daemon=True, name="dotsengine-scan")
        self._t0 = None
        self.stage = "Starting"

    def start(self):
        self._t0 = time.perf_counter()
        self._proc.start()
        log.info("scan started: %s (sha256 %s) into %s", self.src, self.sha, self.temp_dir)

    def elapsed(self):
        return time.perf_counter() - self._t0 if self._t0 is not None else 0.0

    def estimate_s(self):
        return config.SCAN_ESTIMATE_FACTOR * self.duration

    def fraction(self):
        return min(0.99, self.elapsed() / max(self.estimate_s(), 1e-6))

    def progress_text(self):
        return (f"{self.stage} (estimate, not measured): {self.elapsed():.0f} s elapsed, "
                f"about {self.estimate_s():.0f} s expected")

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
            elif result is None:
                result = (kind, payload)
        if result is None and not alive:
            result = ("error", f"scan process ended without a result (exit code {self._proc.exitcode})")
        return result

    def finish(self):
        self._proc.join(30)
        if self._proc.is_alive():
            self._proc.terminate()
            self._proc.join(10)

    def cancel(self):
        """Stop the worker and remove only this scan's temporary folder. Returns True if it is gone."""
        if self._proc.is_alive():
            self._proc.terminate()
            self._proc.join(10)
        removed = cache.discard_temp(self.temp_dir)
        log.info("scan cancelled: %s (temporary folder removed: %s)", self.src, removed)
        return removed
