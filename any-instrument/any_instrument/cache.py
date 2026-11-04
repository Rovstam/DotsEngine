"""Query-keyed cache for target/residual separations.

A cache entry is complete only when target.flac, residual.flac and meta.json exist.
Publishing uses a temporary folder and one rename. An incomplete final folder is
renamed aside, never deleted.
"""
import datetime as dt
import hashlib
import json
import logging
import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import config

log = logging.getLogger("dotsengine.any.cache")


@dataclass(frozen=True)
class CachedSeparation:
    key: str
    folder: Path
    target: Path
    residual: Path
    meta: dict


def file_sha256(path, chunk=1 << 20):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def normalize_query(text):
    return " ".join(str(text).strip().lower().split())


def key_payload(source_sha, query, params=None):
    return {
        "source_sha256": str(source_sha),
        "query": normalize_query(query),
        "params": dict(params or {}),
    }


def cache_key(source_sha, query, params=None):
    payload = key_payload(source_sha, query, params)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def cache_dir(key):
    return config.CACHE_ROOT / key


def new_temp_dir(key):
    config.CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    return config.CACHE_ROOT / f"{config.TEMP_PREFIX}{key[:16]}-{uuid.uuid4().hex[:8]}"


def is_complete(key):
    folder = cache_dir(key)
    return (folder.is_dir()
            and (folder / config.TARGET_FILE).is_file()
            and (folder / config.RESIDUAL_FILE).is_file()
            and (folder / config.META_FILE).is_file())


def read(key):
    if not is_complete(key):
        return None
    folder = cache_dir(key)
    meta = json.loads((folder / config.META_FILE).read_text(encoding="utf-8"))
    return CachedSeparation(
        key=key,
        folder=folder,
        target=folder / config.TARGET_FILE,
        residual=folder / config.RESIDUAL_FILE,
        meta=meta,
    )


def quarantine_incomplete(key):
    """Move an incomplete final folder aside without deleting it. Returns the new path, or None."""
    folder = cache_dir(key)
    if not folder.exists():
        return None
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = config.CACHE_ROOT / f"{key}.incomplete-{stamp}"
    n = 1
    while target.exists():
        target = config.CACHE_ROOT / f"{key}.incomplete-{stamp}-{n}"
        n += 1
    os.replace(folder, target)
    log.warning("quarantined incomplete cache folder: %s -> %s", folder, target)
    return target


def publish(temp_dir, key, payload=None):
    temp_dir = Path(temp_dir)
    missing = [name for name in (config.TARGET_FILE, config.RESIDUAL_FILE, config.META_FILE)
               if not (temp_dir / name).is_file()]
    if missing:
        raise FileNotFoundError(f"cannot publish {temp_dir}; missing: {', '.join(missing)}")

    final = cache_dir(key)
    if final.exists():
        if is_complete(key):
            raise FileExistsError(f"cache folder already exists: {final}")
        quarantine_incomplete(key)

    meta_path = temp_dir / config.META_FILE
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["cache_key"] = key
    if payload is not None:
        meta["key_payload"] = payload
        meta["query_normalized"] = payload["query"]
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    os.replace(temp_dir, final)
    return final


def discard_temp(temp_dir):
    """Remove one temporary folder created by a job. Refuses any path without the temp prefix."""
    temp_dir = Path(temp_dir)
    if not temp_dir.name.startswith(config.TEMP_PREFIX):
        raise ValueError(f"refusing to remove a non-temporary folder: {temp_dir}")
    if temp_dir.exists():
        shutil.rmtree(temp_dir, ignore_errors=True)
    return not temp_dir.exists()
