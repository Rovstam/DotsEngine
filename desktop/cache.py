"""Model-scoped stem cache folders, temporary folders, quarantine, and in-RAM song data."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

import config

log = logging.getLogger("dotsengine.cache")


@dataclass
class Song:
    sha: str
    path: str
    title: str
    duration: float
    sr: int
    stereo: list  # per-stem arrays, (frames, 2) float32, in stems order
    mono: list    # per-stem arrays, (frames,) float32, for the scopes
    model: str
    stems: tuple[str, ...]


def file_sha256(path: str | os.PathLike, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def source_duration(path: str | os.PathLike) -> float:
    info = sf.info(str(path))
    return info.frames / info.samplerate


def cache_dir(sha: str, model: str | None = None) -> Path:
    return config.CACHE_ROOT / (model or config.MODEL_NAME) / sha


def is_complete(sha: str, model: str | None = None) -> bool:
    stems = config.model_stems(model)
    folder = cache_dir(sha, model)
    meta_path = folder / config.META_FILE
    if not folder.is_dir() or not meta_path.is_file():
        return False
    try:
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        if not isinstance(meta, dict):
            return False
        for name in stems:
            stem_path = folder / f"{name}.flac"
            if not stem_path.is_file() or stem_path.stat().st_size <= 0:
                return False
        return True
    except (OSError, ValueError, TypeError):
        return False


def new_temp_dir(sha: str, model: str | None = None) -> Path:
    parent = cache_dir(sha, model).parent
    parent.mkdir(parents=True, exist_ok=True)
    return parent / f"{config.TEMP_PREFIX}{sha[:16]}-{uuid.uuid4().hex[:8]}"


def quarantine_incomplete(sha: str, model: str | None = None) -> Path | None:
    """Move an incomplete final folder aside without deleting it. Returns the new path, or None."""
    folder = cache_dir(sha, model)
    if not folder.exists():
        return None
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    parent = folder.parent
    target = parent / f"{sha}.incomplete-{stamp}"
    n = 1
    while target.exists():
        target = parent / f"{sha}.incomplete-{stamp}-{n}"
        n += 1
    os.replace(folder, target)
    log.warning("quarantined incomplete cache folder: %s -> %s", folder, target)
    return target


def publish(
    temp_dir: str | os.PathLike,
    sha: str,
    model: str | None = None,
    *,
    replace_existing: bool = False,
) -> Path:
    stems = config.model_stems(model)
    temp = Path(temp_dir)
    expected = [config.META_FILE, *(f"{name}.flac" for name in stems)]
    missing = [rel for rel in expected if not (temp / rel).is_file()]
    if missing:
        raise FileNotFoundError(
            f"temporary cache folder {temp} is missing required files: {', '.join(missing)}"
        )

    final = cache_dir(sha, model)
    if is_complete(sha, model):
        if not replace_existing:
            raise FileExistsError(f"cache folder already exists: {final}")
        backup = final.parent / f"{config.TEMP_PREFIX}old-{sha[:16]}-{uuid.uuid4().hex[:8]}"
        os.replace(final, backup)
        try:
            os.replace(temp, final)
        except Exception:
            os.replace(backup, final)
            raise
        discard_temp(backup)
        return final

    if final.exists():
        quarantine_incomplete(sha, model)

    final.parent.mkdir(parents=True, exist_ok=True)
    os.replace(temp, final)
    return final


def discard_temp(temp_dir: str | os.PathLike) -> bool:
    """Remove one temporary folder created by a scan. Refuses any path without the temp prefix."""
    temp = Path(temp_dir)
    if not temp.name.startswith(config.TEMP_PREFIX):
        raise ValueError(f"refusing to remove a non-temporary folder: {temp}")
    if temp.exists():
        shutil.rmtree(temp, ignore_errors=True)
    return not temp.exists()


def read_meta(sha: str, model: str | None = None) -> dict:
    with open(cache_dir(sha, model) / config.META_FILE, encoding="utf-8") as f:
        return json.load(f)


def load_song(sha: str, path: str | os.PathLike, model: str | None = None) -> Song:
    model_used = model or config.MODEL_NAME
    stems = config.model_stems(model_used)
    folder = cache_dir(sha, model_used)
    stereo = []
    sr = None
    for name in stems:
        data, rate = sf.read(str(folder / f"{name}.flac"), dtype="float32", always_2d=True)
        if sr is None:
            sr = int(rate)
        elif int(rate) != sr:
            raise ValueError(f"stem {name} has sample rate {rate}, expected {sr}")
        if data.shape[1] == 1:
            data = np.repeat(data, 2, axis=1)
        elif data.shape[1] > 2:
            data = data[:, :2]
        stereo.append(data)
    frames = min(s.shape[0] for s in stereo)
    stereo = [np.ascontiguousarray(s[:frames], dtype=np.float32) for s in stereo]
    mono = [np.ascontiguousarray(s.mean(axis=1, dtype=np.float32), dtype=np.float32) for s in stereo]
    meta = read_meta(sha, model_used)
    return Song(
        sha=sha,
        path=str(path),
        title=meta.get("title", Path(path).stem),
        duration=frames / sr,
        sr=sr,
        stereo=stereo,
        mono=mono,
        model=model_used,
        stems=stems,
    )


def dynamic_cache_dir(sha: str, model: str | None = None) -> Path:
    return cache_dir(sha, model) / config.DYNAMIC_CACHE_DIRNAME


def _is_safe_stem_name(name: object) -> bool:
    return (
        isinstance(name, str)
        and bool(name)
        and "/" not in name
        and "\\" not in name
        and ".." not in name
        and Path(name).name == name
    )


def is_dynamic_complete(sha: str, model: str | None = None) -> bool:
    model_used = model or config.MODEL_NAME
    folder = dynamic_cache_dir(sha, model_used)
    meta_path = folder / config.META_FILE
    if not folder.is_dir() or not meta_path.is_file():
        return False
    try:
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        if not isinstance(meta, dict):
            return False
        if meta.get("version") != config.DYNAMIC_CACHE_VERSION:
            return False
        if meta.get("model") != model_used:
            return False
        stems = meta.get("stems")
        if not isinstance(stems, list) or not stems or not all(_is_safe_stem_name(s) for s in stems):
            return False
        raw_reuse = meta.get("reuse_raw") or []
        if not isinstance(raw_reuse, list) or not all(_is_safe_stem_name(s) for s in raw_reuse):
            return False
        reuse_raw = set(raw_reuse)
        raw_dir = cache_dir(sha, model_used)
        for name in stems:
            target = (raw_dir / f"{name}.flac") if name in reuse_raw else (folder / f"{name}.flac")
            if not target.is_file():
                return False
        return True
    except (OSError, ValueError, TypeError):
        return False


def _quarantine_dynamic_incomplete(folder: Path) -> Path | None:
    """Move an incomplete dynamic cache folder aside without deleting it."""
    if not folder.exists():
        return None
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    parent = folder.parent
    target = parent / f"{folder.name}.incomplete-{stamp}"
    n = 1
    while target.exists():
        target = parent / f"{folder.name}.incomplete-{stamp}-{n}"
        n += 1
    os.replace(folder, target)
    log.warning("quarantined incomplete dynamic cache folder: %s -> %s", folder, target)
    return target


def save_dynamic_stems(
    song: Song,
    pruned: list[str],
    expanded: dict[str, list[str]],
    *,
    replace_existing: bool = True,
) -> Path:
    model_used = song.model or config.MODEL_NAME
    expanded_outputs = {sub for subs in expanded.values() for sub in subs}
    raw_dir = cache_dir(song.sha, model_used)
    raw_stems = set(config.model_stems(model_used))
    raw_dir.mkdir(parents=True, exist_ok=True)
    temp = raw_dir / f"{config.TEMP_PREFIX}dyn-{song.sha[:16]}-{uuid.uuid4().hex[:8]}"
    temp.mkdir(parents=True, exist_ok=True)
    try:
        reuse_raw: list[str] = []
        for name, arr in zip(song.stems, song.stereo):
            if not _is_safe_stem_name(name):
                raise ValueError(f"unsafe dynamic stem name: {name!r}")
            if (
                name not in expanded_outputs
                and name in raw_stems
                and (raw_dir / f"{name}.flac").is_file()
            ):
                reuse_raw.append(name)
            else:
                clipped = np.clip(arr, -1.0, 1.0)
                sf.write(
                    str(temp / f"{name}.flac"),
                    clipped,
                    song.sr,
                    format="FLAC",
                    subtype=config.FLAC_SUBTYPE,
                )

        meta = {
            "version": config.DYNAMIC_CACHE_VERSION,
            "model": model_used,
            "title": song.title,
            "sample_rate": int(song.sr),
            "duration_s": float(song.duration),
            "stems": list(song.stems),
            "reuse_raw": reuse_raw,
            "pruned": list(pruned),
            "expanded": {k: list(v) for k, v in expanded.items()},
            "max_stems": int(config.DYNAMIC_MAX_STEMS),
            "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        }
        (temp / config.META_FILE).write_text(json.dumps(meta, indent=2), encoding="utf-8")

        final = dynamic_cache_dir(song.sha, model_used)
        if is_dynamic_complete(song.sha, model_used):
            if not replace_existing:
                raise FileExistsError(f"dynamic cache folder already exists: {final}")
            backup = final.parent / f"{config.TEMP_PREFIX}old-dyn-{song.sha[:16]}-{uuid.uuid4().hex[:8]}"
            os.replace(final, backup)
            try:
                os.replace(temp, final)
            except Exception:
                os.replace(backup, final)
                raise
            discard_temp(backup)
        else:
            if final.exists():
                _quarantine_dynamic_incomplete(final)
            os.replace(temp, final)
        return final
    except Exception:
        discard_temp(temp)
        raise


def load_dynamic_stems(
    sha: str,
    path: str | os.PathLike,
    model: str | None = None,
    *,
    raw_song: Song | None = None,
) -> tuple[Song, list[str], dict[str, list[str]]]:
    model_used = model or config.MODEL_NAME
    raw_dir = cache_dir(sha, model_used)
    dyn_dir = dynamic_cache_dir(sha, model_used)
    with open(dyn_dir / config.META_FILE, encoding="utf-8") as f:
        meta = json.load(f)

    if not isinstance(meta, dict):
        raise ValueError("dynamic cache metadata is not a JSON object")
    if meta.get("version") != config.DYNAMIC_CACHE_VERSION:
        raise ValueError(f"unsupported dynamic cache version: {meta.get('version')!r}")
    if meta.get("model") != model_used:
        raise ValueError(f"dynamic cache model mismatch: {meta.get('model')!r}, expected {model_used!r}")
    stems = meta.get("stems")
    if not isinstance(stems, list) or not stems or not all(_is_safe_stem_name(s) for s in stems):
        raise ValueError("dynamic cache metadata has invalid stems list")
    raw_reuse = meta.get("reuse_raw") or []
    if not isinstance(raw_reuse, list) or not all(_is_safe_stem_name(s) for s in raw_reuse):
        raise ValueError("dynamic cache metadata has invalid reuse_raw list")
    reuse_raw = set(raw_reuse)

    raw_map: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    sr: int | None = None
    if raw_song is not None and raw_song.sha == sha and raw_song.model == model_used:
        raw_map = {
            name: (st, mo)
            for name, st, mo in zip(raw_song.stems, raw_song.stereo, raw_song.mono)
        }
        sr = int(raw_song.sr)

    stereo_raw: list[np.ndarray] = []
    mono_raw: list[np.ndarray | None] = []
    for name in stems:
        if name in reuse_raw and name in raw_map:
            st, mo = raw_map[name]
            stereo_raw.append(st)
            mono_raw.append(mo)
            continue
        flac_path = (raw_dir / f"{name}.flac") if name in reuse_raw else (dyn_dir / f"{name}.flac")
        data, rate = sf.read(str(flac_path), dtype="float32", always_2d=True)
        if sr is None:
            sr = int(rate)
        elif int(rate) != sr:
            raise ValueError(f"dynamic stem {name} has sample rate {rate}, expected {sr}")
        if data.shape[1] == 1:
            data = np.repeat(data, 2, axis=1)
        elif data.shape[1] > 2:
            data = data[:, :2]
        stereo_raw.append(data)
        mono_raw.append(None)

    assert sr is not None
    frames = min(s.shape[0] for s in stereo_raw)
    stereo = [np.ascontiguousarray(s[:frames], dtype=np.float32) for s in stereo_raw]
    mono = [
        np.ascontiguousarray(m[:frames], dtype=np.float32)
        if m is not None
        else np.ascontiguousarray(s.mean(axis=1, dtype=np.float32), dtype=np.float32)
        for s, m in zip(stereo, mono_raw)
    ]
    song = Song(
        sha=sha,
        path=str(path),
        title=meta.get("title", Path(path).stem),
        duration=frames / sr if sr else 0.0,
        sr=sr,
        stereo=stereo,
        mono=mono,
        model=model_used,
        stems=tuple(stems),
    )
    pruned = list(meta.get("pruned") or [])
    expanded = {k: list(v) for k, v in (meta.get("expanded") or {}).items()}
    return song, pruned, expanded
