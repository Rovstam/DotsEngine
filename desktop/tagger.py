"""PaSST OpenMIC instrument tagger cache, snippet selector & background job runner.

Pure Python + NumPy + soundfile module with NO Qt imports so it stays decoupled from
the UI and easy to test headlessly.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

import cache
import config
import stage2

log = logging.getLogger("dotsengine.tagger")


@dataclass(frozen=True)
class DetectedInstrument:
    """One OpenMIC instrument class detected (or sparse) in a stem or mix."""

    instrument: str
    peak: float
    mean: float
    windows: int
    spans: tuple[tuple[float, float], ...]
    best_window: tuple[float, float]
    best_isolation: float
    is_sparse: bool = False


@dataclass(frozen=True)
class TagResult:
    """Structured PaSST OpenMIC tagging summary for a single stem or mix."""

    source_stem: str
    model: str
    duration_s: float
    elapsed_s: float
    threshold: float
    hop_s: float
    min_windows: int
    windows_analyzed: int
    windows_total: int
    detected: tuple[DetectedInstrument, ...]
    sparse: tuple[DetectedInstrument, ...]
    below_threshold: tuple[tuple[str, float, float], ...]


def display_instrument_name(raw_name: str) -> str:
    """Convert raw OpenMIC label like 'mallet_percussion' to 'Mallet Percussion'."""
    parts = [p for p in str(raw_name or "").replace("-", "_").split("_") if p]
    return " ".join(p.capitalize() for p in parts) if parts else "Instrument"


def check_tagger_ready() -> tuple[bool, str]:
    """Read-only check whether the PaSST OpenMIC tagger script and venv exist."""
    missing: list[str] = []
    if not Path(config.BANQUET_PYTHON).is_file():
        missing.append(f"Python venv ({config.BANQUET_PYTHON})")
    if not Path(config.TAGGER_SCRIPT).is_file():
        missing.append(f"tagger script ({config.TAGGER_SCRIPT})")
    if missing:
        return (
            False,
            "Instrument tagger not set up yet — missing: "
            + ", ".join(missing)
            + ". See separator/README_BANQUET.md for setup instructions.",
        )
    return True, "Ready (PaSST OpenMIC tagger installed)"


def tag_cache_path(
    sha: str,
    stem_name: str,
    model: str | None = None,
    base_mode: str = "raw",
) -> Path:
    """Return cache JSON path under `<cache>/<model>/<sha>/tags/<base_mode>__<slug>.json`."""
    mode_slug = stage2.slugify_instrument(base_mode or "raw")
    stem_slug = stage2.slugify_instrument(stem_name)
    return cache.cache_dir(sha, model) / config.TAGGER_CACHE_DIRNAME / f"{mode_slug}__{stem_slug}.json"


def _serialize_detected(item: DetectedInstrument) -> dict[str, Any]:
    return {
        "instrument": item.instrument,
        "peak": round(float(item.peak), 4),
        "mean": round(float(item.mean), 4),
        "windows": int(item.windows),
        "spans": [[round(float(a), 3), round(float(b), 3)] for a, b in item.spans],
        "best_window": [round(float(item.best_window[0]), 3), round(float(item.best_window[1]), 3)],
        "best_isolation": round(float(item.best_isolation), 4),
        "is_sparse": bool(item.is_sparse),
    }


def _parse_detected_item(raw: Any, *, is_sparse: bool = False) -> DetectedInstrument | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("instrument") or "").strip()
    if not name:
        return None
    raw_spans = raw.get("spans") or []
    spans: list[tuple[float, float]] = []
    if isinstance(raw_spans, list):
        for pair in raw_spans:
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                try:
                    spans.append((float(pair[0]), float(pair[1])))
                except (TypeError, ValueError):
                    continue
    raw_best = raw.get("best_window")
    if isinstance(raw_best, (list, tuple)) and len(raw_best) == 2:
        try:
            best_window = (float(raw_best[0]), float(raw_best[1]))
        except (TypeError, ValueError):
            best_window = spans[0] if spans else (0.0, 0.0)
    else:
        best_window = spans[0] if spans else (0.0, 0.0)
    return DetectedInstrument(
        instrument=name,
        peak=float(raw.get("peak") or 0.0),
        mean=float(raw.get("mean") or 0.0),
        windows=int(raw.get("windows") or 0),
        spans=tuple(spans),
        best_window=best_window,
        best_isolation=float(raw.get("best_isolation") or 0.0),
        is_sparse=bool(raw.get("is_sparse", is_sparse)),
    )


def tag_result_from_record(
    record: dict[str, Any],
    *,
    source_stem: str,
    model: str,
) -> TagResult:
    """Parse one JSON record produced by `tag_instruments.py --json` into a TagResult."""
    detected: list[DetectedInstrument] = []
    for raw in record.get("detected") or []:
        parsed = _parse_detected_item(raw, is_sparse=False)
        if parsed is not None:
            detected.append(parsed)

    sparse: list[DetectedInstrument] = []
    for raw in record.get("sparse") or []:
        parsed = _parse_detected_item(raw, is_sparse=True)
        if parsed is not None:
            sparse.append(parsed)

    below: list[tuple[str, float, float]] = []
    for raw in record.get("below_threshold") or []:
        if isinstance(raw, dict):
            name = str(raw.get("instrument") or "").strip()
            if name:
                below.append((name, float(raw.get("peak") or 0.0), float(raw.get("mean") or 0.0)))
        elif isinstance(raw, (list, tuple)) and len(raw) >= 2:
            name = str(raw[0]).strip()
            if name:
                mean = float(raw[2]) if len(raw) >= 3 else 0.0
                below.append((name, float(raw[1]), mean))

    return TagResult(
        source_stem=str(source_stem),
        model=str(model),
        duration_s=float(record.get("duration_s") or 0.0),
        elapsed_s=float(record.get("elapsed_s") or 0.0),
        threshold=float(record.get("threshold") or config.TAGGER_DEFAULT_THRESHOLD),
        hop_s=float(record.get("hop_s") or config.TAGGER_DEFAULT_HOP_S),
        min_windows=int(record.get("min_windows") or config.TAGGER_DEFAULT_MIN_WINDOWS),
        windows_analyzed=int(record.get("windows_analyzed") or 0),
        windows_total=int(record.get("windows_total") or 0),
        detected=tuple(detected),
        sparse=tuple(sparse),
        below_threshold=tuple(below),
    )


def save_tag_result(
    sha: str,
    result: TagResult,
    model: str | None = None,
    base_mode: str = "raw",
) -> Path:
    """Atomically write a TagResult to the per-song tags cache directory."""
    dest = tag_cache_path(sha, result.source_stem, model=model, base_mode=base_mode)
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "version": config.TAGGER_CACHE_VERSION,
        "source_stem": result.source_stem,
        "model": result.model,
        "base_mode": str(base_mode or "raw"),
        "duration_s": round(float(result.duration_s), 3),
        "elapsed_s": round(float(result.elapsed_s), 3),
        "threshold": float(result.threshold),
        "hop_s": float(result.hop_s),
        "min_windows": int(result.min_windows),
        "windows_analyzed": int(result.windows_analyzed),
        "windows_total": int(result.windows_total),
        "detected": [_serialize_detected(item) for item in result.detected],
        "sparse": [_serialize_detected(item) for item in result.sparse],
        "below_threshold": [
            {"instrument": name, "peak": round(float(peak), 4), "mean": round(float(mean), 4)}
            for name, peak, mean in result.below_threshold
        ],
    }
    tmp = dest.parent / f"{config.TEMP_PREFIX}{dest.stem}-{uuid.uuid4().hex[:8]}.json"
    try:
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, dest)
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
    return dest


def load_tag_result(
    sha: str,
    stem_name: str,
    model: str | None = None,
    base_mode: str = "raw",
) -> TagResult | None:
    """Load a cached TagResult, or return None if missing, invalid, or wrong version."""
    path = tag_cache_path(sha, stem_name, model=model, base_mode=base_mode)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != config.TAGGER_CACHE_VERSION:
        return None
    try:
        return tag_result_from_record(
            data,
            source_stem=str(data.get("source_stem") or stem_name),
            model=str(data.get("model") or model or config.MODEL_NAME),
        )
    except (TypeError, ValueError):
        return None


def extract_best_query_clip(
    stereo: np.ndarray,
    sr: int,
    best_window: tuple[float, float],
    *,
    clip_s: float = 6.0,
) -> tuple[float, float]:
    """Find the highest-RMS contiguous sub-segment of length clip_s inside best_window."""
    arr = np.asarray(stereo, dtype=np.float32)
    rate = int(sr)
    if arr.size == 0 or rate <= 0:
        return (0.0, 0.0)
    frames = arr.shape[0]
    duration_s = frames / float(rate)
    if duration_s <= 0.0:
        return (0.0, 0.0)

    w0 = max(0.0, min(float(best_window[0]), duration_s))
    w1 = max(0.0, min(float(best_window[1]), duration_s))
    if w1 <= w0:
        w0, w1 = 0.0, duration_s

    target_len_s = max(0.5, float(clip_s))
    span_len_s = w1 - w0
    if span_len_s <= target_len_s:
        if span_len_s >= 0.5:
            return (round(w0, 3), round(w1, 3))
        end = min(duration_s, w0 + 0.5)
        start = max(0.0, end - 0.5)
        return (round(start, 3), round(end, 3))

    mono = arr.mean(axis=1, dtype=np.float32) if arr.ndim == 2 else arr
    win_n = min(frames, max(1, int(round(target_len_s * rate))))
    step_n = max(1, int(round(0.5 * rate)))
    i0 = max(0, min(frames, int(round(w0 * rate))))
    i1 = max(i0, min(frames, int(round(w1 * rate))))
    if (i1 - i0) <= win_n:
        return (round(i0 / float(rate), 3), round(i1 / float(rate), 3))

    sq = np.square(mono[i0:i1], dtype=np.float64)
    csum = np.empty(sq.shape[0] + 1, dtype=np.float64)
    csum[0] = 0.0
    np.cumsum(sq, out=csum[1:])

    best_start = i0
    best_energy = -1.0
    max_off = (i1 - i0) - win_n
    offsets = list(range(0, max_off + 1, step_n))
    if offsets[-1] != max_off:
        offsets.append(max_off)
    for off in offsets:
        energy = float(csum[off + win_n] - csum[off])
        if energy > best_energy:
            best_energy = energy
            best_start = i0 + off

    return (round(best_start / float(rate), 3), round((best_start + win_n) / float(rate), 3))


class TaggerJob:
    """Background subprocess runner for PaSST OpenMIC instrument tagging."""

    def __init__(
        self,
        *,
        sha: str,
        model_name: str,
        source_stem: str,
        input_path: Path | None = None,
        stereo: np.ndarray | None = None,
        sr: int = 0,
        threshold: float = config.TAGGER_DEFAULT_THRESHOLD,
        hop_s: float = config.TAGGER_DEFAULT_HOP_S,
        min_windows: int = config.TAGGER_DEFAULT_MIN_WINDOWS,
        base_mode: str = "raw",
        python_exe: str | os.PathLike | None = None,
        script_path: str | os.PathLike | None = None,
        timeout_s: float | None = None,
    ):
        self.sha = sha
        self.model_name = model_name
        self.source_stem = source_stem
        self.input_path = Path(input_path) if input_path else None
        self.stereo = stereo
        self.sr = int(sr)
        self.threshold = float(threshold)
        self.hop_s = float(hop_s)
        self.min_windows = max(1, int(min_windows))
        self.base_mode = str(base_mode or "raw")
        self.python_exe = Path(python_exe or config.BANQUET_PYTHON)
        self.script_path = Path(script_path or config.TAGGER_SCRIPT)
        self.timeout_s = float(config.TAGGER_TIMEOUT_S if timeout_s is None else timeout_s)

        slug = stage2.slugify_instrument(source_stem)[:24]
        tags_root = cache.cache_dir(sha, model_name) / config.TAGGER_CACHE_DIRNAME
        self.temp_dir = tags_root / f"{config.TEMP_PREFIX}tag-{slug}-{uuid.uuid4().hex[:8]}"
        self._json_path = self.temp_dir / "tags.json"

        self._proc: subprocess.Popen[str] | None = None
        self._reader: threading.Thread | None = None
        self._lock = threading.Lock()
        self._stage = "Starting tagger"
        self._fraction = 0.0
        self._tail: list[str] = []
        self._t0: float | None = None
        self._cancelled = False
        self._finished = False
        self._error: str | None = None

    def start(self) -> None:
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        if self.input_path is not None and self.input_path.is_file():
            audio_path = self.input_path
        elif self.stereo is not None and self.sr > 0:
            audio_path = self.temp_dir / "input.flac"
            arr = np.asarray(self.stereo, dtype=np.float32)
            if arr.ndim == 1:
                arr = np.stack([arr, arr], axis=1)
            elif arr.ndim == 2 and arr.shape[1] == 1:
                arr = np.repeat(arr, 2, axis=1)
            elif arr.ndim == 2 and arr.shape[1] > 2:
                arr = arr[:, :2]
            sf.write(
                str(audio_path),
                np.ascontiguousarray(np.clip(arr, -1.0, 1.0), dtype=np.float32),
                self.sr,
                format="FLAC",
                subtype=config.FLAC_SUBTYPE,
            )
        else:
            raise ValueError("TaggerJob requires either an existing input_path or (stereo, sr).")

        cmd = [
            str(self.python_exe),
            str(self.script_path),
            str(audio_path),
            "--threshold",
            str(self.threshold),
            "--hop",
            str(self.hop_s),
            "--min-windows",
            str(self.min_windows),
            "--json",
            str(self._json_path),
            "--progress-json",
        ]
        self._t0 = time.perf_counter()
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
        )
        self._reader = threading.Thread(target=self._read_stdout, daemon=True)
        self._reader.start()

    def _read_stdout(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                if line.startswith("{"):
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        msg = None
                    if isinstance(msg, dict) and ("stage" in msg or "fraction" in msg or "error" in msg):
                        with self._lock:
                            if "stage" in msg and msg["stage"]:
                                self._stage = str(msg["stage"])
                            if "fraction" in msg and msg["fraction"] is not None:
                                try:
                                    self._fraction = max(0.0, min(1.0, float(msg["fraction"])))
                                except (TypeError, ValueError):
                                    pass
                            if "error" in msg and msg["error"]:
                                self._error = str(msg["error"])
                        continue
                with self._lock:
                    self._tail.append(line)
                    if len(self._tail) > 40:
                        self._tail = self._tail[-40:]
        except Exception as exc:
            with self._lock:
                self._tail.append(f"[reader error] {exc}")
        finally:
            try:
                proc.stdout.close()
            except Exception:
                pass

    def progress_text(self) -> str:
        with self._lock:
            pct = int(round(self._fraction * 100.0))
            return f"{self._stage} ({pct}%)"

    def fraction(self) -> float:
        with self._lock:
            return self._fraction

    def poll(self) -> tuple[str, Any] | None:
        """Returns ('done', TagResult), ('error', msg), ('cancelled', 'Cancelled'), or None."""
        if self._proc is None:
            return ("error", "Tagger job was not started.")
        if self._cancelled:
            return ("cancelled", "Cancelled")

        rc = self._proc.poll()
        if rc is None:
            if self._t0 is not None and (time.perf_counter() - self._t0) > self.timeout_s:
                self.cancel()
                return ("error", f"Tagger timed out after {int(self.timeout_s)}s.")
            return None

        if self._reader is not None:
            self._reader.join(timeout=2.0)

        with self._lock:
            err = self._error
            tail = "\n".join(self._tail[-12:])

        if rc != 0:
            cache.discard_temp(self.temp_dir)
            detail = err or tail or f"Tagger exited with code {rc}"
            return ("error", detail)

        if not self._json_path.is_file():
            cache.discard_temp(self.temp_dir)
            return ("error", tail or "Tagger finished without writing tags.json.")
        try:
            records = json.loads(self._json_path.read_text(encoding="utf-8"))
            if not isinstance(records, list) or not records or not isinstance(records[0], dict):
                raise ValueError("Expected non-empty JSON list of tag records.")
            result = tag_result_from_record(
                records[0],
                source_stem=self.source_stem,
                model=self.model_name,
            )
            save_tag_result(self.sha, result, model=self.model_name, base_mode=self.base_mode)
        except (OSError, ValueError, TypeError) as exc:
            cache.discard_temp(self.temp_dir)
            return ("error", f"Could not parse tagger output: {exc}")

        cache.discard_temp(self.temp_dir)
        self._finished = True
        return ("done", result)

    def finish(self) -> None:
        if self._reader is not None:
            self._reader.join(timeout=2.0)
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        cache.discard_temp(self.temp_dir)

    def cancel(self) -> bool:
        """Terminate subprocess and discard ONLY this job's .tmp- directory."""
        self._cancelled = True
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        if self._reader is not None:
            self._reader.join(timeout=2.0)
        return cache.discard_temp(self.temp_dir)
