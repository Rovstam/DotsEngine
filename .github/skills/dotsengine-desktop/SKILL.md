---
name: dotsengine-desktop
description: "Use for the active DotsEngine desktop app in desktop/ (Python 3.12, PySide6, CPU-only Windows target): Demucs htdemucs_6s 6-stem fast CPU default (htdemucs 4-stem and optional DeFormer 12-stem), pure-NumPy additive Dynamic Stems DSP with live toggle, automatic Windows audio output hot-switching, model-scoped cache and SQLite index, spawned scanner worker, dynamic N-stem player, scope grid, Windows launchers, and 106 headless tests."
---

# DotsEngine Desktop App (`desktop/`)

Active Python desktop stem player and real-time oscilloscope grid. Uses **`Demucs htdemucs_6s`** (6 stereo stems, fast CPU ~1.2x realtime) as the default separation model, with **`htdemucs`** (4 stems, ~1.3x realtime) and optional **`facebookresearch/DeFormer`** (`deformer_s`, `deformer_m`, `deformer_paper`, `deformer_paper_adv`, 12 stems, CC-BY-NC 4.0, slow on CPU) selectable in the app or via `--model`. Includes pure-NumPy additive **Dynamic Stems** (`desktop/dynamic.py`, enabled by default) and automatic Windows audio output hot-switching.

> Earlier 4-stem baseline lives in `Dump/4 stem separation Hdemucs/` (archived; do not edit unless the owner asks). Arbitrary text-queried isolation lives in `any-instrument/` (`dotsengine-any-instrument`).

## Scope & Target
- Path: `desktop/` (Python 3.12 in `desktop/.venv`, PySide6, CPU-only Windows target: Intel i3-10110U, 24 GB RAM).
- Web rules (guide Directives 1–14, Frame contract, Cast/Band/Lab files) do not apply inside `desktop/`. No browser technology here.
- Memory note: 12 stereo float32 stems + mono scope buffers for a 5-minute song use roughly 1.9 GB of RAM.

## Models & Backends
- **`htdemucs_6s`** (default, fast CPU): 6 stereo stems (`drums`, `bass`, `other`, `vocals`, `guitar`, `piano`), `estimate_factor = 1.2`.
- **`htdemucs`** (fast CPU): 4 stereo stems (`drums`, `bass`, `other`, `vocals`), `estimate_factor = 1.3`.
- Demucs backend is lazily imported via `demucs-onnx` + `onnxruntime`.
- Optional DeFormer models (all 12 stereo stems matching `deformer.model.deformer.SLOT_NAMES`: `drums`, `bass`, `vocals`, `piano`, `ac_guitar`, `e_guitar`, `wind`, `pitched_perc`, `keys`, `sitar`, `sfx`, `strings`; slow on CPU):
  - `deformer_s` (46.0M params, CC-BY-NC 4.0, `estimate_factor = 22.0`)
  - `deformer_m`, `deformer_paper`, `deformer_paper_adv` (`estimate_factor = 65.0`)
- Default model precedence: `--model` CLI flag > `DOTSENGINE_MODEL` > `DEFORMER_MODEL` > `htdemucs_6s`.
- Checkpoint resolution (`config.resolve_checkpoint`): explicit `DEFORMER_CHECKPOINT` override, local `desktop/checkpoints/<file>` or `%LOCALAPPDATA%\DotsEngine\checkpoints\<file>`, or HuggingFace URL (`https://huggingface.co/facebook/DeFormer/resolve/main/<file>`).

## Files
- `config.py`: single source of truth for paths, model registry (`MODELS`, `htdemucs_6s` default), stem tuples/labels (with dynamic suffix labels `_left`/`_center`/`_right`/`_harm`/`_perc`/`_low`/`_high`), colors (`STEM_COLORS`, 12 distinct entries), audio & scope tunables, Dynamic Stems DSP constants, `SCAN_OVERLAP` (default `0.25`), and env var overrides.
- `cache.py`: `sha256` hashing, model-scoped cache paths, `is_complete`, atomic `publish`, non-destructive quarantine, `discard_temp`, `load_song`.
- `db.py`: SQLite index (`dotsengine.sqlite3`, schema v1) with composite primary keys.
- `dynamic.py`: pure-NumPy, additive Dynamic Stems DSP engine (`build_dynamic_stems`, `DynamicResult`). Auto-prunes silent stems (with all-silent safety fallback) and adaptively splits active stems (`drums_low`/`drums_high`, `other_harm`/`other_perc`, wide stereo L/C/R or L/R) up to `DYNAMIC_MAX_STEMS = 12` with float32 additivity (`atol < 1e-4`).
- `scan.py`: spawned worker process (`mp.get_context("spawn")`), testable `separate_file()` core, DeFormer & lazy Demucs backend dispatch, parent-side `ScanJob`.
- `player.py`: `sounddevice` output stream, dynamic N-stem mixing with stereo gain ramping, latency-compensated playhead, `reopen(refresh=True)`, `refresh_audio_backend()`, and Windows `default_output_endpoint_id()` for automatic output hot-switching.
- `scope.py`: `StemTracer` (trigger, period, auto-gain) and `ScopeGrid` widget (4-column default, 12 distinct colors with safe modulo indexing).
- `ui.py`: `MainWindow`, model selector dropdown (auto-loads if cached; `Scan with model` / `R` if uncached; `Rescan...` confirmation button to atomically replace cached stems), live activity progress bar with cooperative cancel (loading, scanning, and Dynamic Stems), live `Dynamic stems` checkbox (`DynamicThread`, caches `DynamicResult`, preserves playhead/playing state on toggle), automatic Windows audio output device hot-switching (Speakers ↔ Bluetooth), dynamic stem mute/solo grid, `SettingsDialog` (grid/scope options plus DeFormer overlap & CPU threads; preserves `model_name` and `dynamic_stems`), transport, drag-and-drop.
- `box_options.py`: per-box render options and settings dialog for individual/multi-selected scope boxes.
- `chromesthesia.py`: pitch/note estimation and chromesthesia color palettes.
- `visual_dynamics.py`: visual dynamics tracker (onsets, ripples, loudness/background modes, stem presets).
- `stage2.py`, `stage2_ui.py`: Stage-2 Banquet extraction core, cache, job runner, and UI dialog.
- `sub_instruments.py`, `sub_instruments_ui.py`: NMF sub-instrument discovery, cross-box bleed pulling, and UI dialog.
- `llm_director.py`, `llm_ui.py`: optional AI Director provider integration and UI.
- `main.py`: entry point, logging setup, uncaught-exception hook, `--model` handling.
- `requirements.txt`: Python dependencies (PyTorch/torchaudio CPU wheels installed separately; `demucs-onnx` + `onnxruntime` for default Demucs backend).
- `README.txt`: setup, launch, Dynamic stems, audio hot-switching, cache paths, env vars, shortcuts, test command.
- Windows launchers: `make_shortcut.cmd` (double-click to create `.lnk` in the script's folder; forwards CLI args to `make_shortcut.ps1`), `launch.vbs` (no console flash), `launch.bat`, `make_shortcut.ps1` (creates `.lnk` in the script's folder by default; optional `-Desktop`, `-OutDir`, `-Model`).
- `tests/`: 106 headless unit tests (mocked backends/audio, runnable with `QT_QPA_PLATFORM=offscreen`), including `test_dynamic.py`.
- Git-ignored generated/local items: `desktop/.venv/`, `desktop/DeFormer/`, `desktop/checkpoints/`, `desktop/dotsengine.log`.

## Cache and Database
- Cache root: `%LOCALAPPDATA%\DotsEngine\cache-deformer\<model>\<sha256>\` containing the model's `<stem>.flac` files and `meta.json`.
- Live log: `%LOCALAPPDATA%\DotsEngine\dotsengine-deformer.log`. Settings: `%LOCALAPPDATA%\DotsEngine\settings-deformer.json`.
- Results are scoped per model so DeFormer and Demucs caches coexist cleanly.
- Publish is atomic: write into a `.tmp-` folder, then `os.replace` into place. Never write a final cache folder directly.
- Incomplete final folders are never deleted; `publish()` quarantines them to `<sha>.incomplete-<timestamp>` first.
- `cache.discard_temp` refuses any path without the `.tmp-` prefix and deletes only the scan's own temp folder. Finished caches are never deleted.
- SQLite schema v1 uses composite primary keys: `songs(hash, model)` and `stems(song_hash, model, name)` with `ON CONFLICT DO UPDATE` (never `INSERT OR REPLACE`) and `ON DELETE CASCADE`.

## Scanner
- Separation runs in a spawned worker process (`mp.get_context("spawn")`), never a UI thread, so the window stays responsive.
- `separate_file()` is the testable core function.
- DeFormer path: calls `load_model` / `Separator`, applies `torch.set_num_threads(SCAN_THREADS)`, slices >2-channel inputs to stereo, clips outputs to `[-1.0, 1.0]`, writes 24-bit FLAC (`PCM_24`).
- Optional Demucs path: lazily imports `demucs-onnx` / `onnxruntime`, applies the `_make_session` thread patch, and restores `_make_session` in a `finally` block.
- Network use: only the one-time checkpoint download (`huggingface.co/facebook/DeFormer` or optional `demucs-onnx`). User audio is never uploaded.
- Progress: DeFormer emits real per-chunk progress (`("progress", (done, total))`) with live measured ETA (falls back to elapsed time and `model_estimate_factor(model)` × song length, labelled as an estimate).
- Cancel terminates the worker and discards only its own `.tmp-` folder. Errors go to both status bar and log.

## Player, Scopes & UI
- Dynamic N-stem `Player` (`num_stems`): `gain_buf[:, np.newaxis]` stereo ramp over `GAIN_RAMP_MS`, output clamped to `[-1.0, 1.0]`, playhead = frames written minus `OutputStream.latency`.
- Automatic Windows audio output hot-switching: `MainWindow._check_audio_device()` polls `default_output_endpoint_id()` every `AUDIO_DEVICE_POLL_S` and calls `player.reopen(refresh=True)` on change (e.g. Speakers ↔ Bluetooth), preserving playhead, volume, stem gains, and playing state with retry handling on busy devices.
- Live **Dynamic stems** toggle (`DYNAMIC_STEMS_DEFAULT = True`): runs `dynamic.build_dynamic_stems()` off the UI thread via `DynamicThread`, caches `DynamicResult` for instant re-toggle, rebuilds mute/solo buttons and scopes, and preserves playhead and playing state.
- `ScopeGrid`: 4-column default (`SCOPE_COLUMNS_MIN=1`, `SCOPE_COLUMNS_MAX=6`), 12 distinct colors in `STEM_COLORS` with safe modulo indexing, 60 fps redraw (skipped when paused and unchanged), up to 800 points per stem.
- `MainWindow`: model dropdown auto-loads immediately if cached for the current song, otherwise offers `Scan with model` / `R`.
- Keyboard shortcuts: `Space` play/pause, `1-9, 0, -, =` mute stems 1–12, `Shift+1..=` solo stems 1–12, `R` scan current song with selected model, `F` toggle fullscreen.

## Benchmark & Verification
- Benchmark script: `Dump/scripts/bench/bench_separation.py` (DeFormer default + `--backend all` / `--backend demucs`).
- Headless tests (agents may run):
  ```powershell
  $env:QT_QPA_PLATFORM="offscreen"; desktop\.venv\Scripts\python.exe -m unittest discover -s desktop/tests -v
  ```
  (106 tests using mocked backends/audio; never download weights or run real audio unprompted.)

## Rules for Changes
- Put tunables in `config.py`. Keep functions small and well-typed.
- Log file paths, sizes, timings, and errors only — never audio contents.
- Never hardcode user-specific absolute paths or tokens in tracked files.
- Never download model weights or run real separation unless explicitly requested by the owner.
