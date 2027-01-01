"""Stage-2 complementary instrument extractor (Banquet query-by-example) cache & job runner.

Pure Python + NumPy + soundfile module with NO Qt imports so it stays decoupled from
the UI and easy to test headlessly.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re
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

log = logging.getLogger("dotsengine.stage2")

_AUDIO_EXTS = {".wav", ".flac", ".mp3", ".ogg", ".aif", ".aiff"}
_SLUG_RE = re.compile(r"[^a-z0-9]+")


@dataclass
class Stage2Extraction:
    """Loaded Stage-2 query-by-example extraction result."""

    key: str
    instrument_name: str
    stem_key: str
    source_stem: str
    query_path: str
    query_sha: str
    backend: str
    target_stereo: np.ndarray   # (frames, 2) float32
    residual_stereo: np.ndarray # (frames, 2) float32
    sr: int
    donor_stems: tuple[str, ...] = ()
    donor_pulled: dict[str, np.ndarray] | None = None
    base_mode: str = "raw"


def slugify_instrument(name: str) -> str:
    """Convert an arbitrary instrument name to a safe lowercase [a-z0-9_] slug."""
    cleaned = _SLUG_RE.sub("_", (name or "").strip().lower()).strip("_")
    return cleaned or "instrument"


def list_reference_clips() -> list[Path]:
    """List saved audio reference clips in config.INSTRUMENTS_DIR sorted by name."""
    folder = Path(config.INSTRUMENTS_DIR)
    if not folder.is_dir():
        return []
    clips = [
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in _AUDIO_EXTS
    ]
    return sorted(clips, key=lambda p: p.name.lower())


def _slice_query_clip(
    stereo: np.ndarray,
    sr: int,
    start_s: float,
    end_s: float,
) -> tuple[np.ndarray, int]:
    """Validate and slice [start_s, end_s] from stereo audio as contiguous float32."""
    arr = np.asarray(stereo, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=1)
    elif arr.ndim == 2 and arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    elif arr.ndim != 2 or arr.shape[0] == 0:
        raise ValueError("Reference audio must be a non-empty 1D or 2D array.")
    if arr.shape[1] > 2:
        arr = arr[:, :2]

    rate = int(sr)
    if rate <= 0:
        raise ValueError(f"Invalid sample rate: {sr}")
    duration_s = arr.shape[0] / float(rate)
    s0 = max(0.0, min(float(start_s), duration_s))
    s1 = max(0.0, min(float(end_s), duration_s))
    if s1 <= s0:
        raise ValueError(f"End time ({end_s:.2f}s) must be greater than start time ({start_s:.2f}s).")
    if (s1 - s0) < 0.25:
        raise ValueError("Reference clip must be at least 0.25 seconds long.")

    i0 = int(round(s0 * rate))
    i1 = min(arr.shape[0], int(round(s1 * rate)))
    if i1 <= i0:
        raise ValueError("Reference clip range is empty.")

    clip = np.ascontiguousarray(np.clip(arr[i0:i1], -1.0, 1.0), dtype=np.float32)
    return clip, rate


def find_reference_clip(instrument_name: str, raw_name: str = "") -> Path | None:
    """Find a clean reference clip in config.INSTRUMENTS_DIR matching name/raw_name."""
    candidates = {slugify_instrument(instrument_name)}
    if raw_name:
        candidates.add(slugify_instrument(raw_name))
    for clip in list_reference_clips():
        stem_slug = slugify_instrument(clip.stem)
        if stem_slug.endswith("_query"):
            continue
        if stem_slug in candidates:
            return clip
    return None


def save_reference_clip(
    stereo: np.ndarray,
    sr: int,
    start_s: float,
    end_s: float,
    name: str,
) -> Path:
    """Save [start_s, end_s] from stereo audio into config.INSTRUMENTS_DIR as 24-bit WAV."""
    clip, rate = _slice_query_clip(stereo, sr, start_s, end_s)
    slug = slugify_instrument(name)
    out_dir = Path(config.INSTRUMENTS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{slug}.wav"
    sf.write(str(out_path), clip, rate, format="WAV", subtype="PCM_24")
    return out_path


def save_temp_query_clip(
    sha: str,
    model: str | None,
    stereo: np.ndarray,
    sr: int,
    start_s: float,
    end_s: float,
    name: str,
) -> Path:
    """Save an auto-sliced temporary query clip under the song's Stage-2 cache."""
    clip, rate = _slice_query_clip(stereo, sr, start_s, end_s)
    slug = slugify_instrument(name)
    digest = hashlib.sha256(clip.tobytes()).hexdigest()[:10]
    out_dir = stage2_root(sha, model) / "_queries"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{slug}-{digest}.wav"
    sf.write(str(out_path), clip, rate, format="WAV", subtype="PCM_24")
    return out_path


def stage2_root(sha: str, model: str | None = None) -> Path:
    """Return the cache root directory for Stage-2 extractions of (sha, model)."""
    return cache.cache_dir(sha, model) / config.STAGE2_CACHE_DIRNAME


def format_spans_arg(
    spans: tuple[tuple[float, float], ...] | list[tuple[float, float]] | None,
) -> str:
    """Format (start_s, end_s) spans as '90.000-110.000,180.000-190.000', or '' if empty."""
    if not spans:
        return ""
    parts: list[str] = []
    for item in spans:
        a, b = float(item[0]), float(item[1])
        if b > a:
            parts.append(f"{max(0.0, a):.3f}-{b:.3f}")
    return ",".join(parts)


def extraction_key(
    instrument_name: str,
    source_stem: str,
    query_sha: str,
    backend: str = "banquet",
    donor_stems: tuple[str, ...] | list[str] | None = None,
    active_spans: tuple[tuple[float, float], ...] | list[tuple[float, float]] | None = None,
) -> str:
    """Deterministic safe cache folder name '<slug>-<sha256[:10]>'."""
    slug = slugify_instrument(instrument_name)
    base = f"{slug}|{source_stem}|{query_sha}|{backend}"
    if donor_stems is not None:
        base += "|" + ",".join(sorted(donor_stems))
    spans_str = format_spans_arg(active_spans)
    if spans_str:
        base += f"|spans:{spans_str}"
    payload = base.encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()[:10]
    return f"{slug}-{digest}"


def _is_safe_key(key: object) -> bool:
    return (
        isinstance(key, str)
        and bool(key)
        and "/" not in key
        and "\\" not in key
        and ".." not in key
        and not key.startswith(config.TEMP_PREFIX)
        and Path(key).name == key
    )


def _extraction_dir(sha: str, key: str, model: str | None = None) -> Path:
    if not _is_safe_key(key):
        raise ValueError(f"Unsafe Stage-2 extraction key: {key!r}")
    return stage2_root(sha, model) / key


def _quarantine_stage2_incomplete(folder: Path) -> Path | None:
    if not folder.exists():
        return None
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = folder.parent / f"{folder.name}.incomplete-{stamp}"
    n = 1
    while target.exists():
        target = folder.parent / f"{folder.name}.incomplete-{stamp}-{n}"
        n += 1
    os.replace(folder, target)
    log.warning("quarantined incomplete Stage-2 cache folder: %s -> %s", folder, target)
    return target


def new_stage2_temp_dir(sha: str, key: str, model: str | None = None) -> Path:
    """Create a unique .tmp- staging directory for a Stage-2 extraction."""
    root = stage2_root(sha, model)
    root.mkdir(parents=True, exist_ok=True)
    slug = slugify_instrument(key)[:24]
    return root / f"{config.TEMP_PREFIX}s2-{slug}-{uuid.uuid4().hex[:8]}"


def is_stage2_complete(sha: str, key: str, model: str | None = None) -> bool:
    """Verify meta.json (version == STAGE2_CACHE_VERSION), target.flac, and residual.flac."""
    if not _is_safe_key(key):
        return False
    folder = stage2_root(sha, model) / key
    meta_path = folder / config.META_FILE
    if (
        not folder.is_dir()
        or not meta_path.is_file()
        or not (folder / "target.flac").is_file()
        or not (folder / "residual.flac").is_file()
    ):
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict) or meta.get("version") != config.STAGE2_CACHE_VERSION:
            return False
        pulled_files = meta.get("pulled_files")
        if pulled_files is not None:
            if not isinstance(pulled_files, dict):
                return False
            for donor_name, fname in pulled_files.items():
                if not isinstance(donor_name, str) or not _is_safe_key(fname):
                    return False
                if not (folder / fname).is_file():
                    return False
        return True
    except (OSError, ValueError, TypeError):
        return False


def publish_stage2(
    temp_dir: str | os.PathLike,
    sha: str,
    key: str,
    model: str | None = None,
    *,
    replace_existing: bool = True,
) -> Path:
    """Atomically publish a completed Stage-2 extraction folder from temp_dir."""
    temp = Path(temp_dir)
    required = (config.META_FILE, "target.flac", "residual.flac")
    missing = [name for name in required if not (temp / name).is_file()]
    if missing:
        raise FileNotFoundError(
            f"Stage-2 temp folder {temp} is missing required files: {', '.join(missing)}"
        )

    final = _extraction_dir(sha, key, model)
    final.parent.mkdir(parents=True, exist_ok=True)

    if is_stage2_complete(sha, key, model):
        if not replace_existing:
            raise FileExistsError(f"Stage-2 extraction already exists: {final}")
        backup = final.parent / f"{config.TEMP_PREFIX}old-s2-{uuid.uuid4().hex[:8]}"
        os.replace(final, backup)
        try:
            os.replace(temp, final)
        except Exception:
            os.replace(backup, final)
            raise
        cache.discard_temp(backup)
        return final

    if final.exists():
        _quarantine_stage2_incomplete(final)

    os.replace(temp, final)
    return final


def list_stage2_extractions(sha: str, model: str | None = None) -> list[dict[str, Any]]:
    """Return metadata dicts for all complete cached Stage-2 extractions ordered by created_at."""
    root = stage2_root(sha, model)
    if not root.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for entry in root.iterdir():
        if not entry.is_dir():
            continue
        name = entry.name
        if name == "_queries" or name.startswith(config.TEMP_PREFIX) or ".incomplete-" in name:
            continue
        if not is_stage2_complete(sha, name, model):
            continue
        try:
            meta = json.loads((entry / config.META_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        meta = dict(meta)
        meta.setdefault("key", name)
        items.append(meta)
    items.sort(key=lambda m: (str(m.get("created_at") or ""), str(m.get("key") or "")))
    return items


def load_stage2_extraction(sha: str, key: str, model: str | None = None) -> Stage2Extraction:
    """Load a complete cached Stage-2 extraction into memory."""
    folder = _extraction_dir(sha, key, model)
    if not is_stage2_complete(sha, key, model):
        raise FileNotFoundError(f"Incomplete or missing Stage-2 extraction: {folder}")
    meta = json.loads((folder / config.META_FILE).read_text(encoding="utf-8"))
    target, sr_t = sf.read(str(folder / "target.flac"), dtype="float32", always_2d=True)
    residual, sr_r = sf.read(str(folder / "residual.flac"), dtype="float32", always_2d=True)
    sr = int(sr_t)
    if int(sr_r) != sr:
        raise ValueError(f"Stage-2 residual sample rate {sr_r} != target sample rate {sr}")

    def _to_stereo(arr: np.ndarray) -> np.ndarray:
        if arr.shape[1] == 1:
            return np.repeat(arr, 2, axis=1)
        if arr.shape[1] > 2:
            return arr[:, :2]
        return arr

    target = _to_stereo(target)
    residual = _to_stereo(residual)

    donor_pulled: dict[str, np.ndarray] | None = None
    pulled_files = meta.get("pulled_files")
    if isinstance(pulled_files, dict) and pulled_files:
        donor_pulled = {}
        for donor_name, fname in pulled_files.items():
            p_arr, sr_p = sf.read(str(folder / fname), dtype="float32", always_2d=True)
            if int(sr_p) != sr:
                raise ValueError(
                    f"Stage-2 pulled stem {donor_name!r} sample rate {sr_p} != target sample rate {sr}"
                )
            donor_pulled[str(donor_name)] = _to_stereo(p_arr)

    frame_counts = [target.shape[0], residual.shape[0]]
    if donor_pulled:
        frame_counts.extend(arr.shape[0] for arr in donor_pulled.values())
    frames = min(frame_counts)
    target = np.ascontiguousarray(target[:frames], dtype=np.float32)
    residual = np.ascontiguousarray(residual[:frames], dtype=np.float32)
    if donor_pulled is not None:
        donor_pulled = {
            k: np.ascontiguousarray(v[:frames], dtype=np.float32)
            for k, v in donor_pulled.items()
        }

    raw_donors = meta.get("donor_stems")
    if isinstance(raw_donors, list) and raw_donors:
        donor_stems = tuple(str(d) for d in raw_donors)
    elif donor_pulled:
        donor_stems = tuple(donor_pulled.keys())
    else:
        donor_stems = ()

    instrument_name = str(meta.get("instrument_name") or key)
    stem_key = str(meta.get("stem_key") or f"s2_{slugify_instrument(instrument_name)}")
    return Stage2Extraction(
        key=str(meta.get("key") or key),
        instrument_name=instrument_name,
        stem_key=stem_key,
        source_stem=str(meta.get("source_stem") or "other"),
        query_path=str(meta.get("query_path") or ""),
        query_sha=str(meta.get("query_sha") or ""),
        backend=str(meta.get("backend") or "banquet"),
        target_stereo=target,
        residual_stereo=residual,
        sr=sr,
        donor_stems=donor_stems,
        donor_pulled=donor_pulled,
        base_mode=str(meta.get("base_mode") or "raw"),
    )


def save_crossbox_extraction(
    sha: str,
    model_name: str,
    result: Any,
    *,
    query_path: str = "",
    query_sha: str = "",
    base_mode: str = "raw",
    replace_existing: bool = True,
) -> str:
    """Persist a CrossBoxExtractionResult atomically into the Stage-2 cache and return its key."""
    donor_stems = tuple(result.donor_stems)
    key = extraction_key(
        result.instrument_name,
        result.source_stem,
        query_sha,
        backend=result.backend,
        donor_stems=donor_stems,
    )
    temp_dir = new_stage2_temp_dir(sha, key, model=model_name)
    try:
        temp_dir.mkdir(parents=True, exist_ok=True)
        sr = int(result.sr)
        target = np.ascontiguousarray(np.clip(result.target_stereo, -1.0, 1.0), dtype=np.float32)
        residual = np.ascontiguousarray(np.clip(result.residual_stereo, -1.0, 1.0), dtype=np.float32)
        sf.write(str(temp_dir / "target.flac"), target, sr, format="FLAC", subtype=config.FLAC_SUBTYPE)
        sf.write(str(temp_dir / "residual.flac"), residual, sr, format="FLAC", subtype=config.FLAC_SUBTYPE)

        pulled_files: dict[str, str] = {}
        used_fnames: set[str] = set()
        for donor_name, arr in result.donor_pulled.items():
            d_slug = slugify_instrument(donor_name)
            fname = f"pulled_{d_slug}.flac"
            suffix = 2
            while fname in used_fnames:
                fname = f"pulled_{d_slug}_{suffix}.flac"
                suffix += 1
            used_fnames.add(fname)
            sf.write(
                str(temp_dir / fname),
                np.ascontiguousarray(np.clip(arr, -1.0, 1.0), dtype=np.float32),
                sr,
                format="FLAC",
                subtype=config.FLAC_SUBTYPE,
            )
            pulled_files[donor_name] = fname

        frames = int(target.shape[0])
        meta = {
            "version": config.STAGE2_CACHE_VERSION,
            "key": key,
            "instrument_name": result.instrument_name,
            "stem_key": result.stem_key,
            "source_stem": result.source_stem,
            "donor_stems": list(donor_stems),
            "pulled_files": pulled_files,
            "query_path": str(query_path),
            "query_sha": str(query_sha),
            "backend": result.backend,
            "base_mode": str(base_mode),
            "sample_rate": sr,
            "frames": frames,
            "duration_s": frames / float(sr) if sr > 0 else 0.0,
            "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        }
        (temp_dir / config.META_FILE).write_text(json.dumps(meta, indent=2), encoding="utf-8")
        publish_stage2(temp_dir, sha, key, model=model_name, replace_existing=replace_existing)
        return key
    except Exception:
        cache.discard_temp(temp_dir)
        raise


def apply_stage2_to_song(
    raw_song: cache.Song,
    extractions: list[Stage2Extraction],
) -> cache.Song:
    """Apply Stage-2 extractions cleanly to raw_song preserving exact additivity.

    For each source_stem (e.g. 'other') with 1+ extractions, replaces that stem
    with each extracted instrument stem (e.g. 's2_lead_synth') plus '<source>_residual'
    computed as source - sum(targets) so summing all stems reconstructs raw_song's mix.
    """
    if not extractions:
        return raw_song

    if any(ext.donor_pulled is not None for ext in extractions):
        raw_frames = min((s.shape[0] for s in raw_song.stereo), default=0)
        entries: list[list[Any]] = [
            [stem_name, np.ascontiguousarray(raw_song.stereo[idx][:raw_frames], dtype=np.float32).copy()]
            for idx, stem_name in enumerate(raw_song.stems)
        ]
        used_keys: set[str] = {entry[0] for entry in entries}

        def _find_idx(stem_name: str) -> int | None:
            for i, (name, _arr) in enumerate(entries):
                if name == stem_name:
                    return i
            res_name = f"{stem_name}_residual"
            for i, (name, _arr) in enumerate(entries):
                if name == res_name:
                    return i
            return None

        changed = False
        for ext in extractions:
            src_idx = _find_idx(ext.source_stem)
            if src_idx is None:
                continue
            changed = True

            if ext.donor_pulled is not None:
                t_arr = np.zeros((raw_frames, 2), dtype=np.float32)
                matched_any = False
                for donor_name, pulled_arr in ext.donor_pulled.items():
                    d_idx = _find_idx(donor_name)
                    if d_idx is None:
                        continue
                    n = min(raw_frames, pulled_arr.shape[0])
                    if n > 0:
                        slice_arr = pulled_arr[:n]
                        entries[d_idx][1][:n] -= slice_arr
                        t_arr[:n] += slice_arr
                        matched_any = True
                if not matched_any:
                    n = min(raw_frames, ext.target_stereo.shape[0])
                    if n > 0:
                        t_arr[:n] = ext.target_stereo[:n]
            else:
                t_arr = np.zeros((raw_frames, 2), dtype=np.float32)
                n = min(raw_frames, ext.target_stereo.shape[0])
                if n > 0:
                    t_arr[:n] = ext.target_stereo[:n]
                entries[src_idx][1] -= t_arr

            cur_src_name = entries[src_idx][0]
            if not cur_src_name.endswith("_residual"):
                res_name = f"{ext.source_stem}_residual"
                entries[src_idx][0] = res_name
                used_keys.add(res_name)

            base_key = ext.stem_key or f"s2_{slugify_instrument(ext.instrument_name)}"
            out_key = base_key
            suffix = 2
            while out_key in used_keys:
                out_key = f"{base_key}_{suffix}"
                suffix += 1
            used_keys.add(out_key)
            entries.insert(src_idx, [out_key, np.ascontiguousarray(t_arr, dtype=np.float32)])

        if not changed:
            return raw_song

        new_stems_cb = tuple(name for name, _ in entries)
        new_stereo_cb = [np.ascontiguousarray(arr, dtype=np.float32) for _, arr in entries]
        new_mono_cb = [
            np.ascontiguousarray(arr.mean(axis=1, dtype=np.float32), dtype=np.float32)
            for arr in new_stereo_cb
        ]
        return cache.Song(
            sha=raw_song.sha,
            path=raw_song.path,
            title=raw_song.title,
            duration=raw_frames / float(raw_song.sr) if raw_song.sr else raw_song.duration,
            sr=int(raw_song.sr),
            stereo=new_stereo_cb,
            mono=new_mono_cb,
            model=raw_song.model,
            stems=new_stems_cb,
        )

    by_source: dict[str, list[Stage2Extraction]] = {}
    for ext in extractions:
        if ext.source_stem in raw_song.stems:
            by_source.setdefault(ext.source_stem, []).append(ext)

    if not by_source:
        return raw_song

    # Determine common frame length across raw_song and all matching targets
    raw_frames = min((s.shape[0] for s in raw_song.stereo), default=0)
    new_stems: list[str] = []
    new_stereo: list[np.ndarray] = []
    new_mono: list[np.ndarray] = []
    used_keys: set[str] = set()

    for idx, stem_name in enumerate(raw_song.stems):
        if stem_name not in by_source:
            st = np.ascontiguousarray(raw_song.stereo[idx][:raw_frames], dtype=np.float32)
            mo = np.ascontiguousarray(raw_song.mono[idx][:raw_frames], dtype=np.float32)
            new_stems.append(stem_name)
            new_stereo.append(st)
            new_mono.append(mo)
            used_keys.add(stem_name)
            continue

        src_arr = np.ascontiguousarray(raw_song.stereo[idx][:raw_frames], dtype=np.float32)
        target_sum = np.zeros_like(src_arr, dtype=np.float32)
        for ext in by_source[stem_name]:
            t_arr = np.zeros_like(src_arr, dtype=np.float32)
            n = min(raw_frames, ext.target_stereo.shape[0])
            if n > 0:
                t_arr[:n] = ext.target_stereo[:n]
            target_sum += t_arr

            base_key = ext.stem_key or f"s2_{slugify_instrument(ext.instrument_name)}"
            out_key = base_key
            suffix = 2
            while out_key in used_keys:
                out_key = f"{base_key}_{suffix}"
                suffix += 1
            used_keys.add(out_key)

            new_stems.append(out_key)
            new_stereo.append(np.ascontiguousarray(t_arr, dtype=np.float32))
            new_mono.append(np.ascontiguousarray(t_arr.mean(axis=1, dtype=np.float32), dtype=np.float32))

        residual_arr = np.ascontiguousarray(src_arr - target_sum, dtype=np.float32)
        res_key = f"{stem_name}_residual"
        used_keys.add(res_key)
        new_stems.append(res_key)
        new_stereo.append(residual_arr)
        new_mono.append(np.ascontiguousarray(residual_arr.mean(axis=1, dtype=np.float32), dtype=np.float32))

    return cache.Song(
        sha=raw_song.sha,
        path=raw_song.path,
        title=raw_song.title,
        duration=raw_frames / float(raw_song.sr) if raw_song.sr else raw_song.duration,
        sr=int(raw_song.sr),
        stereo=new_stereo,
        mono=new_mono,
        model=raw_song.model,
        stems=tuple(new_stems),
    )


def check_banquet_ready() -> tuple[bool, str]:
    """Read-only check whether the optional Banquet worker environment is installed."""
    missing: list[str] = []
    if not Path(config.BANQUET_PYTHON).is_file():
        missing.append(f"Python venv ({config.BANQUET_PYTHON})")
    if not Path(config.BANQUET_WORKER).is_file():
        missing.append(f"worker script ({config.BANQUET_WORKER})")
    if not Path(config.BANQUET_DIR).is_dir():
        missing.append(f"query-bandit repo ({config.BANQUET_DIR})")
    if not Path(config.BANQUET_CHECKPOINT).is_file():
        missing.append(f"checkpoint ({config.BANQUET_CHECKPOINT})")
    if missing:
        return (
            False,
            "Banquet not set up yet — missing: "
            + ", ".join(missing)
            + ". See separator/README_BANQUET.md for setup instructions.",
        )
    return True, "Ready (Banquet query-by-example installed)"


class BanquetJob:
    """Background subprocess runner for Stage-2 Banquet instrument extraction."""

    def __init__(
        self,
        *,
        sha: str,
        model_name: str,
        source_stem: str,
        input_path: str | os.PathLike,
        query_path: str | os.PathLike,
        query_sha: str,
        instrument_name: str,
        key: str | None = None,
        python_exe: str | os.PathLike | None = None,
        worker_script: str | os.PathLike | None = None,
        banquet_dir: str | os.PathLike | None = None,
        checkpoint: str | os.PathLike | None = None,
        device: str | None = None,
        timeout_s: float | None = None,
        active_spans: tuple[tuple[float, float], ...] | list[tuple[float, float]] | None = None,
    ):
        self.sha = sha
        self.model_name = model_name
        self.source_stem = source_stem
        self.input_path = Path(input_path)
        self.query_path = Path(query_path)
        self.query_sha = query_sha
        self.instrument_name = instrument_name
        self.stem_key = f"s2_{slugify_instrument(instrument_name)}"
        self.active_spans: tuple[tuple[float, float], ...] = (
            tuple((float(a), float(b)) for a, b in active_spans) if active_spans else ()
        )
        self.key = key or extraction_key(
            instrument_name,
            source_stem,
            query_sha,
            backend="banquet",
            active_spans=self.active_spans or None,
        )
        self.python_exe = Path(python_exe or config.BANQUET_PYTHON)
        self.worker_script = Path(worker_script or config.BANQUET_WORKER)
        self.banquet_dir = Path(banquet_dir or config.BANQUET_DIR)
        self.checkpoint = Path(checkpoint or config.BANQUET_CHECKPOINT)
        self.device = str(device or config.BANQUET_DEVICE)
        self.timeout_s = float(config.BANQUET_TIMEOUT_S if timeout_s is None else timeout_s)
        self.temp_dir = new_stage2_temp_dir(sha, self.key, model=model_name)

        self._proc: subprocess.Popen[str] | None = None
        self._reader: threading.Thread | None = None
        self._lock = threading.Lock()
        self._stage = "Starting Banquet"
        self._fraction = 0.0
        self._tail: list[str] = []
        self._t0: float | None = None
        self._cancelled = False
        self._finished = False
        self._error: str | None = None

    def start(self) -> None:
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(self.python_exe),
            str(self.worker_script),
            "--input",
            str(self.input_path),
            "--query",
            str(self.query_path),
            "--out",
            str(self.temp_dir),
            "--banquet-dir",
            str(self.banquet_dir),
            "--checkpoint",
            str(self.checkpoint),
            "--device",
            self.device,
            "--instrument-name",
            self.instrument_name,
            "--stem-key",
            self.stem_key,
            "--source-stem",
            self.source_stem,
            "--query-sha",
            self.query_sha,
            "--key",
            self.key,
        ]
        spans_str = format_spans_arg(self.active_spans)
        if spans_str:
            cmd.extend(["--spans", spans_str])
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
        """Returns ('done', meta) or ('error', msg) when finished, else None."""
        if self._proc is None:
            return ("error", "Banquet job was not started.")
        if self._cancelled:
            return ("cancelled", "Cancelled")

        rc = self._proc.poll()
        if rc is None:
            if self._t0 is not None and (time.perf_counter() - self._t0) > self.timeout_s:
                self.cancel()
                return ("error", f"Banquet timed out after {int(self.timeout_s)}s.")
            return None

        if self._reader is not None:
            self._reader.join(timeout=2.0)

        with self._lock:
            err = self._error
            tail = "\n".join(self._tail[-12:])

        if rc != 0:
            detail = err or tail or f"Banquet worker exited with code {rc}"
            return ("error", detail)

        meta_path = self.temp_dir / config.META_FILE
        if not meta_path.is_file():
            return ("error", tail or "Banquet finished without writing meta.json.")
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return ("error", f"Could not read Stage-2 meta.json: {exc}")

        self._finished = True
        return ("done", meta)

    def finish(self) -> None:
        if self._reader is not None:
            self._reader.join(timeout=2.0)
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()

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


class CrossBoxBanquetJob(BanquetJob):
    """Banquet job that runs on the sum of donor stems and partitions target back across them."""

    def __init__(
        self,
        *,
        sha: str,
        model_name: str,
        source_stem: str,
        donor_stereos: dict[str, np.ndarray],
        sr: int,
        query_path: str | os.PathLike,
        query_sha: str,
        instrument_name: str,
        base_mode: str = "raw",
        key: str | None = None,
        python_exe: str | os.PathLike | None = None,
        worker_script: str | os.PathLike | None = None,
        banquet_dir: str | os.PathLike | None = None,
        checkpoint: str | os.PathLike | None = None,
        device: str | None = None,
        timeout_s: float | None = None,
        active_spans: tuple[tuple[float, float], ...] | list[tuple[float, float]] | None = None,
    ):
        self.donor_stereos = dict(donor_stereos)
        self.donor_stems = tuple(self.donor_stereos.keys())
        self.sr = int(sr)
        self.base_mode = str(base_mode)
        resolved_spans = (
            tuple((float(a), float(b)) for a, b in active_spans) if active_spans else None
        )
        resolved_key = key or extraction_key(
            instrument_name,
            source_stem,
            query_sha,
            backend="banquet_crossbox",
            donor_stems=self.donor_stems,
            active_spans=resolved_spans,
        )
        super().__init__(
            sha=sha,
            model_name=model_name,
            source_stem=source_stem,
            input_path="",
            query_path=query_path,
            query_sha=query_sha,
            instrument_name=instrument_name,
            key=resolved_key,
            python_exe=python_exe,
            worker_script=worker_script,
            banquet_dir=banquet_dir,
            checkpoint=checkpoint,
            device=device,
            timeout_s=timeout_s,
            active_spans=resolved_spans,
        )
        self.input_path = self.temp_dir / "donor_mix.flac"

    def start(self) -> None:
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        arrays = [np.asarray(arr, dtype=np.float32) for arr in self.donor_stereos.values()]
        frames = min((a.shape[0] for a in arrays), default=0)
        mix = np.zeros((frames, 2), dtype=np.float32)
        for a in arrays:
            if a.ndim == 1:
                mix += np.stack([a[:frames], a[:frames]], axis=1)
            elif a.shape[1] == 1:
                mix += np.repeat(a[:frames], 2, axis=1)
            else:
                mix += a[:frames, :2]
        sf.write(
            str(self.input_path),
            np.ascontiguousarray(np.clip(mix, -1.0, 1.0), dtype=np.float32),
            self.sr,
            format="FLAC",
            subtype=config.FLAC_SUBTYPE,
        )
        super().start()

    def finalize_crossbox(self) -> dict[str, Any]:
        """Split Banquet target across donors, write pulled_*.flac & residual.flac, update meta.json."""
        import sub_instruments

        target, sr_t = sf.read(str(self.temp_dir / "target.flac"), dtype="float32", always_2d=True)
        sr = int(sr_t)
        if target.shape[1] == 1:
            target = np.repeat(target, 2, axis=1)
        elif target.shape[1] > 2:
            target = target[:, :2]
        target = np.ascontiguousarray(target, dtype=np.float32)

        donor_pulled = sub_instruments.split_target_across_donors(target, self.donor_stereos)
        pulled_files: dict[str, str] = {}
        used_fnames: set[str] = set()
        for donor_name, arr in donor_pulled.items():
            d_slug = slugify_instrument(donor_name)
            fname = f"pulled_{d_slug}.flac"
            suffix = 2
            while fname in used_fnames:
                fname = f"pulled_{d_slug}_{suffix}.flac"
                suffix += 1
            used_fnames.add(fname)
            sf.write(
                str(self.temp_dir / fname),
                np.ascontiguousarray(np.clip(arr, -1.0, 1.0), dtype=np.float32),
                sr,
                format="FLAC",
                subtype=config.FLAC_SUBTYPE,
            )
            pulled_files[donor_name] = fname

        src_arr = np.asarray(self.donor_stereos[self.source_stem], dtype=np.float32)
        if src_arr.ndim == 1:
            src_arr = np.stack([src_arr, src_arr], axis=1)
        elif src_arr.shape[1] == 1:
            src_arr = np.repeat(src_arr, 2, axis=1)
        elif src_arr.shape[1] > 2:
            src_arr = src_arr[:, :2]
        pulled_src = donor_pulled[self.source_stem]
        n = min(src_arr.shape[0], pulled_src.shape[0])
        residual = np.ascontiguousarray(np.clip(src_arr[:n] - pulled_src[:n], -1.0, 1.0), dtype=np.float32)
        sf.write(str(self.temp_dir / "residual.flac"), residual, sr, format="FLAC", subtype=config.FLAC_SUBTYPE)

        meta_path = self.temp_dir / config.META_FILE
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["backend"] = "banquet_crossbox"
        meta["donor_stems"] = list(self.donor_stems)
        meta["pulled_files"] = pulled_files
        meta["base_mode"] = self.base_mode
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

        if self.input_path.exists():
            try:
                self.input_path.unlink()
            except OSError:
                pass
        return meta
