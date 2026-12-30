---
name: dotsengine-any-instrument
description: "Use when DotsEngine work touches any-instrument/ (Phase 1, Python 3.14): the text-query provider boundary, query-keyed cache, threaded job runner and CLI. Not for the archived 4-stem app or the web engine."
---

# DotsEngine Any Instrument (Phase 1)

## Scope
- Active app: `any-instrument/`. The active 12-stem/optional-Demucs desktop player lives separately in `desktop/` (see skill `dotsengine-desktop`). The archived 4-stem baseline is `Dump/4 stem separation Hdemucs/` and is not modified.
- Goal: isolate **arbitrary text-queried instruments**, not fixed stems. The model is AudioSep first; the provider boundary keeps it replaceable.
- App runtime: Python 3.14, standard library only. The separator runs in its own Python 3.11 or 3.12 environment (`separator/.venv`) and is never imported.
- Phase 1 is provider + cache + job + CLI. There is no UI yet.
- Phase 0 measured (2026-11-10): 58–61 s wall time and 6.9 GB peak RAM per 30 s query on CPU, mono output; listening quality review pending.
- Agents never run, install or test `separator/` or AudioSep. Headless tests in `any-instrument/tests/` (19 tests, fake separator) are allowed.

## Files
- `any_instrument/config.py`: every path, model name, timeout and cache rule.
- `any_instrument/providers.py`: `Provider` protocol, `ProviderResult`, `ProviderError`, `ProviderCancelled`, `CliProvider`.
- `any_instrument/cache.py`: query-keyed cache, publish, quarantine, `CachedSeparation`.
- `any_instrument/jobs.py`: `SeparationJob` and `JobSnapshot`.
- `any_instrument/cli.py`: argparse harness; `cli.py` is the launcher.
- `tests/`: standard-library `unittest`; fake provider and fake separator script. No model.

## Provider contract
- `CliProvider` runs `<separator python> separator/run.py --input <song> --query <text> --out <temp> ...`.
- It parses one JSON object per stdout line with a `stage` field; non-JSON lines are ignored.
- It drains stderr in a thread, so a full pipe cannot deadlock.
- Cancel sets a `threading.Event`; the provider terminates the process tree (`taskkill /T /F` on Windows). Timeout does the same.
- Success requires `target.flac`, `residual.flac` and a JSON-object `meta.json` in the output folder. Missing files are an error.
- `ProviderError` carries the exit code and the last stderr lines. `ProviderCancelled` is a subclass.
- `cache_params()` must include provider, model, checkpoint, `AUDIOSEP_CLAP_CHECKPOINT`, and AudioSep config. Device is excluded so CPU/GPU results share a cache entry.
- `AUDIOSEP_CLAP_CHECKPOINT` is tracked in `any_instrument/config.py`, `CliProvider.cache_params()`, and `--check`.

## Cache contract
- Root: `%LOCALAPPDATA%\DotsEngine\any-instrument\cache\` on Windows.
- Key: `sha256(canonical JSON of {source_sha256, normalized query, params})`. Normalization is trim, lowercase, collapse whitespace.
- Complete means `target.flac`, `residual.flac` and `meta.json` exist.
- Publish writes `cache_key` and `key_payload` into `meta.json`, then moves the `.tmp-` folder with one `os.replace`.
- A complete final folder is never overwritten (`FileExistsError`). An incomplete one is renamed to `<key>.incomplete-<timestamp>` first; nothing is deleted.
- `discard_temp` refuses any path without the `.tmp-` prefix and removes only the job's own temporary folder.

## Job lifecycle
- `start()` runs a daemon thread: hash source, compute key, cache read, provider run, publish.
- `snapshot()` states: `queued`, `running`, `done`, `error`, `cancelled`. `cached` is true on a hit.
- A cache hit does not start the provider.
- Errors and cancels always discard the job's temp folder. A finished cache folder is never removed.
- `cancel()` and `wait()` are safe from the caller's thread.

## Rules for changes
- No PyTorch, model weights, network code or audio upload in `any-instrument/`.
- No new dependency in the app. Keep it standard library.
- Tunables go in `config.py`; no magic paths or timings elsewhere.
- Log paths, sizes, timings and errors only. Never log audio contents.
- Do not test against real user audio; use the synthetic fake in `tests/`.
- Do not add the UI, vocabulary sweep or multi-instrument flow without the owner.

## Not built yet
- Phase 2 query UI.
- Phase 3 vocabulary sweep.
- Phase 4 sequential isolation on the residual.
- Any real model run beyond the Phase 0 measurement (2026-11-10, 58–61 s wall / 6.9 GB peak RAM per 30 s query, mono output, listening quality pending). See `separator/README.md`.
