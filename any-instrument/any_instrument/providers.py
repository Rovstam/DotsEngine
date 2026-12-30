"""Provider boundary: run one external separator and verify its output.

The app never imports PyTorch or the model. A provider starts the separator
CLI in its own Python environment and parses JSON stage lines from stdout.
"""
from __future__ import annotations

import collections
import json
import logging
import os
import queue
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from . import config

log = logging.getLogger("dotsengine.any.providers")

StageCallback = Callable[[dict], None]


class ProviderError(RuntimeError):
    """The separator could not produce a valid result."""


class ProviderCancelled(ProviderError):
    """The job was cancelled while the separator was running."""


@dataclass(frozen=True)
class ProviderResult:
    target: Path
    residual: Path
    meta: dict


class Provider(Protocol):
    name: str
    model: str

    def cache_params(self) -> dict:
        """Parameters that change the output and therefore belong in the cache key."""

    def run(self, source, query, out_dir, on_stage=None, cancel=None) -> ProviderResult:
        """Separate one query from one source into out_dir."""


def _pump(stream, sink):
    """Forward one pipe to sink(line) until EOF, then close the pipe."""
    try:
        for line in iter(stream.readline, ""):
            sink(line.rstrip("\r\n"))
    except Exception:
        log.debug("pipe reader stopped", exc_info=True)
    finally:
        try:
            stream.close()
        except Exception:
            pass


def _terminate(process):
    """Stop the separator and any child processes it started."""
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
                check=False,
            )
        else:
            process.terminate()
    except Exception:
        log.debug("terminate failed; trying kill", exc_info=True)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
            process.wait(timeout=5)
        except Exception:
            log.debug("kill failed", exc_info=True)


class CliProvider:
    """Run `separator/run.py` in the separator's own Python interpreter."""

    def __init__(self, *, python=None, separator_run=None, audiosep_dir=None,
                 checkpoint=None, clap_checkpoint=None, config_yaml=None,
                 device=None, timeout_s=None, model=None, name=None):
        self.python = Path(python or config.SEPARATOR_PYTHON)
        self.separator_run = Path(separator_run or config.SEPARATOR_RUN)
        self.audiosep_dir = Path(audiosep_dir or config.AUDIOSEP_DIR)
        self.checkpoint = Path(checkpoint or config.AUDIOSEP_CHECKPOINT)
        self.clap_checkpoint = Path(clap_checkpoint or config.AUDIOSEP_CLAP_CHECKPOINT)
        self.config_yaml = str(config_yaml or config.AUDIOSEP_CONFIG)
        self.device = str(device if device is not None else config.DEVICE)
        self.timeout_s = float(timeout_s if timeout_s is not None else config.PROVIDER_TIMEOUT_S)
        self.model = str(model or config.MODEL_NAME)
        self.name = str(name or config.PROVIDER_NAME)

    def cache_params(self):
        return {
            "schema": 1,
            "provider": self.name,
            "model": self.model,
            "checkpoint": str(self.checkpoint),
            "clap_checkpoint": str(self.clap_checkpoint),
            "config": self.config_yaml,
        }

    def check_paths(self):
        return [
            ("python", self.python, self.python.is_file()),
            ("separator", self.separator_run, self.separator_run.is_file()),
            ("AudioSep", self.audiosep_dir, self.audiosep_dir.is_dir()),
            ("checkpoint", self.checkpoint, self.checkpoint.is_file()),
            ("clap-checkpoint", self.clap_checkpoint, self.clap_checkpoint.is_file()),
        ]

    def command(self, source, query, out_dir):
        command = [
            str(self.python),
            str(self.separator_run),
            "--input", str(source),
            "--query", str(query),
            "--out", str(out_dir),
            "--audiosep-dir", str(self.audiosep_dir),
            "--checkpoint", str(self.checkpoint),
            "--config", self.config_yaml,
        ]
        if self.device:
            command += ["--device", self.device]
        return command

    def run(self, source, query, out_dir, on_stage=None, cancel=None):
        source = Path(source)
        out_dir = Path(out_dir)
        if not source.is_file():
            raise ProviderError(f"source not found: {source}")
        if not self.python.is_file():
            raise ProviderError(
                f"separator Python not found: {self.python}\n"
                "Create separator/.venv (see separator/README.md) or pass --python."
            )
        if not self.separator_run.is_file():
            raise ProviderError(f"separator script not found: {self.separator_run}")
        if cancel is not None and cancel.is_set():
            raise ProviderCancelled("cancelled before start")

        out_dir.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

        log.info("starting separator: %s", self.command(source, query, out_dir))
        process = subprocess.Popen(
            self.command(source, query, out_dir),
            cwd=str(config.REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            creationflags=creationflags,
        )

        lines: queue.Queue[str] = queue.Queue()
        errors: collections.deque[str] = collections.deque(maxlen=200)
        stdout_thread = threading.Thread(target=_pump, args=(process.stdout, lines.put),
                                         name="separator-stdout", daemon=True)
        stderr_thread = threading.Thread(target=_pump, args=(process.stderr, errors.append),
                                         name="separator-stderr", daemon=True)
        stdout_thread.start()
        stderr_thread.start()

        deadline = time.monotonic() + self.timeout_s
        stages = []

        def handle(line):
            if not line.strip():
                return
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                log.debug("separator output is not JSON: %s", line)
                return
            if not isinstance(payload, dict) or "stage" not in payload:
                return
            stages.append(payload["stage"])
            if on_stage is not None:
                try:
                    on_stage(payload)
                except Exception:
                    log.warning("stage callback failed", exc_info=True)

        try:
            while True:
                if cancel is not None and cancel.is_set():
                    _terminate(process)
                    raise ProviderCancelled("cancelled while separating")
                try:
                    handle(lines.get(timeout=config.POLL_INTERVAL_S))
                    continue
                except queue.Empty:
                    pass
                if process.poll() is not None:
                    stdout_thread.join(timeout=2)
                    while True:
                        try:
                            handle(lines.get_nowait())
                        except queue.Empty:
                            break
                    break
                if time.monotonic() > deadline:
                    _terminate(process)
                    raise ProviderError(
                        f"separator timed out after {self.timeout_s:.0f} s"
                    )
        finally:
            stderr_thread.join(timeout=2)

        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _terminate(process)

        if process.returncode != 0:
            tail = "\n".join(list(errors)[-20:]).strip()
            message = f"separator exited with code {process.returncode}"
            if tail:
                message += f"\n{tail}"
            raise ProviderError(message)

        target = out_dir / config.TARGET_FILE
        residual = out_dir / config.RESIDUAL_FILE
        meta_path = out_dir / config.META_FILE
        missing = [str(p) for p in (target, residual, meta_path) if not p.is_file()]
        if missing:
            raise ProviderError("separator did not write: " + ", ".join(missing))
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProviderError(f"could not read {meta_path}: {exc}") from exc
        if not isinstance(meta, dict):
            raise ProviderError(f"{meta_path} is not a JSON object")

        log.info("separator finished: stages=%s", ",".join(stages) or "none")
        return ProviderResult(target=target, residual=residual, meta=meta)
