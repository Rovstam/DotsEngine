"""Threaded job runner for one query on one source.

The job hashes the source, checks the query-keyed cache, runs the provider into a
temporary folder, then publishes with one rename. Errors and cancels remove only
the job's own temporary folder.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path

from . import cache
from .providers import CliProvider, ProviderCancelled, ProviderError

log = logging.getLogger("dotsengine.any.jobs")


@dataclass(frozen=True)
class JobSnapshot:
    state: str
    stage: str
    message: str
    cached: bool
    error: str | None
    result: cache.CachedSeparation | None
    key: str | None


def _describe(payload):
    stage = str(payload.get("stage", "running"))
    if stage == "loading_model":
        return f"loading model on {payload.get('device', 'unknown')}"
    if stage == "separating":
        bits = []
        if payload.get("duration_s") is not None:
            bits.append(f"{payload['duration_s']} s")
        if payload.get("source_sr") is not None:
            bits.append(f"{payload['source_sr']} Hz")
        suffix = f" ({', '.join(bits)})" if bits else ""
        return f"separating {payload.get('query', '')!r}{suffix}"
    if stage == "aligned":
        return (f"aligned {payload.get('frames', '?')} frames; "
                f"reconstruction max {payload.get('reconstruction_max_abs', '?')}")
    if stage == "clipping_warning":
        return "warning: output exceeded 0 dBFS and was clipped"
    if stage == "done":
        return "writing the cache entry"
    return stage.replace("_", " ")


class SeparationJob:
    """One separation. Start it, poll `snapshot()`, or call `wait()`."""

    def __init__(self, source, query, provider=None, extra_params=None):
        self.source = Path(source)
        self.query = str(query)
        self.provider = provider or CliProvider()
        self.extra_params = dict(extra_params or {})
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread = None
        self._state = "queued"
        self._stage = "queued"
        self._message = ""
        self._cached = False
        self._error = None
        self._result = None
        self._key = None

    def start(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise RuntimeError("job already running")
            self._state = "running"
            self._stage = "queued"
            self._message = "waiting to start"
            self._thread = threading.Thread(
                target=self._run,
                name=f"separate-{self.source.name}",
                daemon=True,
            )
        self._thread.start()
        return self

    def cancel(self):
        self._cancel.set()

    def wait(self, timeout=None):
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    def snapshot(self):
        with self._lock:
            return JobSnapshot(
                state=self._state,
                stage=self._stage,
                message=self._message,
                cached=self._cached,
                error=self._error,
                result=self._result,
                key=self._key,
            )

    def _update(self, **fields):
        with self._lock:
            for key, value in fields.items():
                setattr(self, f"_{key}", value)

    def _on_stage(self, payload):
        stage = str(payload.get("stage", "running"))
        self._update(stage=stage, message=_describe(payload))
        log.info("stage %s: %s", stage, _describe(payload))

    def _run(self):
        temp_dir = None
        try:
            self._update(stage="hashing", message=f"hashing {self.source.name}")
            source_sha = cache.file_sha256(self.source)
            params = dict(self.provider.cache_params())
            params.update(self.extra_params)
            key = cache.cache_key(source_sha, self.query, params)
            self._update(key=key)

            existing = cache.read(key)
            if existing is not None:
                self._update(state="done", stage="cached", message="cache hit",
                             cached=True, result=existing)
                log.info("cache hit: %s", existing.folder)
                return

            if self._cancel.is_set():
                raise ProviderCancelled("cancelled before starting the separator")

            temp_dir = cache.new_temp_dir(key)
            self._update(stage="starting", message="starting the separator")
            self.provider.run(
                self.source,
                self.query,
                temp_dir,
                on_stage=self._on_stage,
                cancel=self._cancel,
            )

            payload = cache.key_payload(source_sha, self.query, params)
            try:
                cache.publish(temp_dir, key, payload=payload)
            except FileExistsError:
                existing = cache.read(key)
                if existing is None:
                    raise
                self._update(state="done", stage="cached", message="cache hit",
                             cached=True, result=existing)
                return
            temp_dir = None

            published = cache.read(key)
            if published is None:
                raise ProviderError(f"published cache entry is incomplete: {cache.cache_dir(key)}")
            self._update(state="done", stage="done", message="separation finished",
                         cached=False, result=published)
            log.info("published: %s", published.folder)
        except ProviderCancelled as exc:
            self._update(state="cancelled", stage="cancelled", message="cancelled",
                         error=str(exc) or "cancelled")
            log.info("job cancelled: %s [%s]", self.source, self.query)
        except Exception as exc:
            self._update(state="error", stage="error", message="separation failed",
                         error=str(exc) or exc.__class__.__name__)
            log.exception("job failed: %s [%s]", self.source, self.query)
        finally:
            if temp_dir is not None:
                try:
                    cache.discard_temp(temp_dir)
                except Exception:
                    log.warning("could not remove temporary folder: %s", temp_dir, exc_info=True)
