---
name: dotsengine-desktop
description: "ARCHIVED 2026-11-03. Use only for the archived 4-stem app in Dump/4 stem separation Hdemucs/ (Python 3.14, PySide6, CPU only): the separation scanner and htdemucs model, the stem cache and SQLite index, the stem player, the scope grid, settings, logging, requirements. New work goes to any-instrument/ and skill dotsengine-any-instrument."
---

# DotsEngine Desktop App (archived)

> **Archived 2026-11-03.** The working 4-stem app was moved by the owner to
> `Dump/4 stem separation Hdemucs/` and is kept as the speed fallback, not the
> active app. New arbitrary-instrument work lives in `any-instrument/`; use skill
> `dotsengine-any-instrument`. Do not edit this archive unless the owner asks.

## Scope
- The 4-stem app is archived at `Dump/4 stem separation Hdemucs/`; it is not the active app. Its live code was originally in `desktop/` (owner decision, 2026-11-01).
- The web rules (guide, Directives 1 to 14, Frame contract, Cast, Band and Lab files) do not apply inside the archived app. No browser technology there: no HTML, JavaScript, Web Audio, Canvas or Electron.
- Target: Windows 10, Intel i3-10110U (2 cores, 4 threads), 24 GB RAM, no usable GPU, Python 3.14. Everything runs on the CPU.
- Pinned in `Dump/4 stem separation Hdemucs/requirements.txt`: PySide6 6.12.0, numpy 2.5.3, soundfile 0.14.0, sounddevice 0.5.6, psutil 7.2.2, demucs-onnx 0.3.4, onnxruntime 1.31.1. Changing a pin or adding a package is an OWNER change.
- Owner runs the app. Agents never run, install or test it.

## Files
- `main.py`: entry point, logging setup, uncaught-exception hook.
- `config.py`: every tunable. No magic numbers in other modules.
- `ui.py`: main window, settings dialog, load thread, transport, keys, drag and drop.
- `scan.py`: worker process (separation and FLAC writing) and the parent-side `ScanJob`.
- `cache.py`: sha256, cache folders, temporary folders, `load_song`.
- `db.py`: SQLite schema, version 1.
- `player.py`: sounddevice output stream and the playhead.
- `scope.py`: `StemTracer` (trigger, period, gain) and the `ScopeGrid` widget.
- `README.txt`: at most 10 lines. Generated and git-ignored: `dotsengine.log`, `__pycache__/`. The live log is `%LOCALAPPDATA%\DotsEngine\dotsengine.log`.

## Cache and database
- Folder: `%LOCALAPPDATA%\DotsEngine\cache\<sha256 of the file bytes>\` with `drums.flac`, `bass.flac`, `other.flac`, `vocals.flac` and `meta.json`.
- A cache hit needs all four stems and `meta.json` (`cache.is_complete`). A hit loads without running the model.
- Publish only by renaming a complete `.tmp-` folder into place (`os.replace`). Never write a final folder directly. If the final folder exists but is incomplete, `publish()` renames it to `<sha>.incomplete-<timestamp>` first; owner-authorized, and it never deletes the old folder.
- Only `.tmp-` folders may be removed, and only the scan's own. `cache.discard_temp` refuses any other name. A finished cache folder is never deleted without owner authorization.
- Schema version 1: `schema_version`, `songs`, `stems`, `library_entries`. `library_entries` is created but unused in this phase. A version mismatch raises an error; it is never migrated silently. Write with `ON CONFLICT DO UPDATE`, never `INSERT OR REPLACE` (foreign keys make REPLACE a hidden delete).
- Changing the cache layout, FLAC format, sample rate or schema version changes existing user data: OWNER change.

## Scanner
- Separation runs in a spawned worker process (`multiprocessing`, spawn context), never a thread, so the window never freezes.
- Model: htdemucs through demucs-onnx, provider `cpu`, 4 intra-op threads set through the `_make_session` patch, 1 inter-op thread. The worker sets BELOW_NORMAL priority. The patch is the one that ran in `scripts/bench/bench_separation.py`.
- `separate()` has no progress callback. The UI shows elapsed time and an estimate of 1.3 x song length, labelled "estimate, not measured". Never present it as a measured percentage.
- Stems are written as 24-bit FLAC at the source sample rate (see Open decisions).
- Cancel terminates the worker and removes only its own temporary folder.
- Every error goes to the status bar and to `dotsengine.log`. Never fail silently.
- Network: the only network use in the archived app is the one-time htdemucs weight download by demucs-onnx. Audio is never uploaded.

## Player and scopes
- Playhead = frames written minus output latency (`OutputStream.latency`, seconds), so the visuals follow what is heard.
- All stems stay in RAM as float32: stereo for playback, mono mix for scopes.
- Playback is the sum of audible stems. Keys: Space play/pause, 1-4 mute, Shift+1-4 solo. Mute/solo ramps over `GAIN_RAMP_MS`; held keys must not auto-repeat. Output is clamped to ±1.0 as a safety guard, not a limiter.
- Trigger: rising zero crossings after DC removal. The candidate whose following window best matches the averaged reference (normalized correlation) wins. The search runs on a 4x decimated copy. With no candidate, draw from the playhead untriggered.
- Centering: the period comes from the autocorrelation peak. The display centers on one cycle boundary when enabled.
- Auto gain: fast attack, about 2 s release. Below `GAIN_FLOOR` draw a flat line, never amplified noise. A noisy drums stem is expected and is not special-cased.
- At most 800 points per stem. Redraw at 60 fps; skip the redraw when paused and nothing changed. The trigger keeps at most `SCOPE_MAX_CANDIDATES` crossings nearest the playhead before building windows. The trigger and gain path allocates arrays once. The paint path creates point objects per redraw, a known cost.
- Settings are JSON in `%LOCALAPPDATA%\DotsEngine\settings.json`. Values are clamped on load. Changing the window length or centering rebuilds the scopes; columns and colors do not.

## Rules for changes
- Tunables go in `config.py`. Keep functions small. No frameworks beyond the pinned dependencies.
- Log file paths, sizes, timings and errors only. Never log audio contents.
- Not in this phase, do not build: scan queue, library matching, stems beyond the four, any browser output.

## Open decisions (owner)
- Sample rate of stems. Plan item 1 asked for 44.1 kHz stereo. The build keeps the source rate, because demucs-onnx resamples to 44.1 kHz for the model **and back to the source rate on output** (`inference.py`, `_audio.py`). Forcing 44.1 kHz needs a resampler: soxr or scipy (a new dependency, OWNER) or a private demucs-onnx function. Existing cache folders would need a re-scan.
- A real lookahead limiter is not built; the current ±1.0 clamp is hard clipping. Owner decision.
- The database is write-only and `library_entries` is unused scaffolding. Keep or remove later.
