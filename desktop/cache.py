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
    return (
        folder.is_dir()
        and (folder / config.META_FILE).is_file()
        and all((folder / f"{name}.flac").is_file() for name in stems)
    )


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
