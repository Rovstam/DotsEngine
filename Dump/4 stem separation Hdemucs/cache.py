"""Cache folders: sha256-named stem sets, temporary folders and in-RAM song data."""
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
    stereo: list  # per stem, (frames, 2) float32, order = config.STEM_NAMES
    mono: list  # per stem, (frames,) float32, for the scopes


def file_sha256(path, chunk=1 << 20):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def source_duration(path):
    info = sf.info(str(path))
    return info.frames / info.samplerate


def cache_dir(sha):
    return config.CACHE_ROOT / sha


def is_complete(sha):
    folder = cache_dir(sha)
    return (folder.is_dir() and (folder / config.META_FILE).is_file()
            and all((folder / f"{name}.flac").is_file() for name in config.STEM_NAMES))


def new_temp_dir(sha):
    config.CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    return config.CACHE_ROOT / f"{config.TEMP_PREFIX}{sha[:16]}-{uuid.uuid4().hex[:8]}"


def quarantine_incomplete(sha):
    """Move an incomplete final folder aside without deleting it. Returns the new path, or None."""
    folder = cache_dir(sha)
    if not folder.exists():
        return None
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = config.CACHE_ROOT / f"{sha}.incomplete-{stamp}"
    n = 1
    while target.exists():
        target = config.CACHE_ROOT / f"{sha}.incomplete-{stamp}-{n}"
        n += 1
    os.replace(folder, target)
    log.warning("quarantined incomplete cache folder: %s -> %s", folder, target)
    return target


def publish(temp_dir, sha):
    final = cache_dir(sha)
    if final.exists():
        if is_complete(sha):
            raise FileExistsError(f"cache folder already exists: {final}")
        quarantine_incomplete(sha)
    os.replace(temp_dir, final)


def discard_temp(temp_dir):
    """Remove one temporary folder created by a scan. Refuses any path without the temp prefix."""
    temp_dir = Path(temp_dir)
    if not temp_dir.name.startswith(config.TEMP_PREFIX):
        raise ValueError(f"refusing to remove a non-temporary folder: {temp_dir}")
    if temp_dir.exists():
        shutil.rmtree(temp_dir, ignore_errors=True)
    return not temp_dir.exists()


def read_meta(sha):
    with open(cache_dir(sha) / config.META_FILE, encoding="utf-8") as f:
        return json.load(f)


def load_song(sha, path):
    folder = cache_dir(sha)
    stereo = []
    sr = None
    for name in config.STEM_NAMES:
        data, rate = sf.read(str(folder / f"{name}.flac"), dtype="float32", always_2d=True)
        if sr is None:
            sr = rate
        elif rate != sr:
            raise ValueError(f"stem {name} has sample rate {rate}, expected {sr}")
        if data.shape[1] == 1:
            data = np.repeat(data, 2, axis=1)
        stereo.append(data)
    frames = min(s.shape[0] for s in stereo)
    stereo = [np.ascontiguousarray(s[:frames]) for s in stereo]
    mono = [s.mean(axis=1, dtype=np.float32) for s in stereo]
    meta = read_meta(sha)
    return Song(sha=sha, path=str(path), title=meta.get("title", Path(path).stem),
                duration=frames / sr, sr=sr, stereo=stereo, mono=mono)
