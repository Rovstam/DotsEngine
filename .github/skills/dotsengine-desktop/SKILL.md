---
name: dotsengine-desktop
description: "Use when DotsEngine work touches the desktop app in desktop/ (Python 3.14, PySide6, CPU only): the separation scanner and htdemucs model, the stem cache and SQLite index, the stem player, the scope grid, settings, logging, requirements. Not for the web engine or the browser build."
---

# DotsEngine Desktop App

## Scope
- `desktop/` is a separate Windows Python app. It stays in `desktop/` (owner decision, 2026-11-01). Do not move it.
- The web rules (guide, Directives 1 to 14, Frame contract, Cast, Band and Lab files) do not apply inside `desktop/`. No browser technology there: no HTML, JavaScript, Web Audio, Canvas or Electron.
- Target: Windows 10, Intel i3-10110U (2 cores, 4 threads), 24 GB RAM, no usable GPU, Python 3.14. Everything runs on the CPU.
- Pinned in `desktop/requirements.txt`: PySide6 6.12.0, numpy 2.5.3, soundfile 0.14.0, sounddevice 0.5.6, psutil 7.2.2, demucs-onnx 0.3.4, onnxruntime 1.31.1. Changing a pin or adding a package is an OWNER change.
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
- `README.txt`: at most 10 lines. Generated and git-ignored: `dotsengine.log`, `__pycache__/`.

## Cache and database
- Folder: `%LOCALAPPDATA%\DotsEngine\cache\<sha256 of the file bytes>\` with `drums.flac`, `bass.flac`, `other.flac`, `vocals.flac` and `meta.json`.
- A cache hit needs all four stems and `meta.json` (`cache.is_complete`). A hit loads without running the model.
- Publish only by renaming a complete `.tmp-` folder into place (`os.replace`). Never write a final folder directly.
- Only `.tmp-` folders may be removed, and only the scan's own. `cache.discard_temp` refuses any other name. A finished cache folder is never deleted without owner authorization.
- Schema version 1: `schema_version`, `songs`, `stems`, `library_entries`. `library_entries` is created but unused in this phase. A version mismatch raises an error; it is never migrated silently.
- Changing the cache layout, FLAC format, sample rate or schema version changes existing user data: OWNER change.

## Scanner
- Separation runs in a spawned worker process (`multiprocessing`, spawn context), never a thread, so the window never freezes.
- Model: htdemucs through demucs-onnx, provider `cpu`, 4 intra-op threads set through the `_make_session` patch, 1 inter-op thread. The worker sets BELOW_NORMAL priority. The patch is the one that ran in `scripts/bench/bench_separation.py`.
- `separate()` has no progress callback. The UI shows elapsed time and an estimate of 1.3 x song length, labelled "estimate, not measured". Never present it as a measured percentage.
- Stems are written as 24-bit FLAC at the source sample rate (see Open decisions).
- Cancel terminates the worker and removes only its own temporary folder.
- Every error goes to the status bar and to `dotsengine.log`. Never fail silently.
- Network: the only network use in `desktop/` is the one-time htdemucs weight download by demucs-onnx. Audio is never uploaded.

## Player and scopes
- Playhead = frames written minus output latency (`OutputStream.latency`, seconds), so the visuals follow what is heard.
- All stems stay in RAM as float32: stereo for playback, mono mix for scopes.
- Playback is the sum of audible stems. Keys: Space play/pause, 1-4 mute, Shift+1-4 solo.
- Trigger: rising zero crossings after DC removal. The candidate whose following window best matches the averaged reference (normalized correlation) wins. The search runs on a 4x decimated copy. With no candidate, draw from the playhead untriggered.
- Centering: the period comes from the autocorrelation peak. The display centers on one cycle boundary when enabled.
- Auto gain: fast attack, about 2 s release. Below `GAIN_FLOOR` draw a flat line, never amplified noise. A noisy drums stem is expected and is not special-cased.
- At most 800 points per stem. Redraw at 60 fps; skip the redraw when paused and nothing changed. The trigger and gain path allocates arrays once. The paint path creates point objects per redraw, a known cost.
- Settings are JSON in `%LOCALAPPDATA%\DotsEngine\settings.json`. Values are clamped on load. Changing the window length or centering rebuilds the scopes; columns and colors do not.

## Rules for changes
- Tunables go in `config.py`. Keep functions small. No frameworks beyond the pinned dependencies.
- Log file paths, sizes, timings and errors only. Never log audio contents.
- Not in this phase, do not build: scan queue, library matching, stems beyond the four, any browser output.

## Open decisions (owner)
- Sample rate of stems. Plan item 1 asked for 44.1 kHz stereo. The build keeps the source rate, because demucs-onnx already resamples internally to 44.1 kHz for the model. Forcing 44.1 kHz needs a resampler: soxr or scipy (a new dependency, OWNER) or a private demucs-onnx function. Existing cache folders would need a re-scan.
