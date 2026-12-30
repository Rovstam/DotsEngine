## 24. Arbitrary Instrument Isolation Plan (any-instrument/, text-queried)

> **Status:** The owner archived the working 4-stem app in `Dump/4 stem separation Hdemucs/` on 2026-11-03. The active app is **`any-instrument/`**; skill `dotsengine-any-instrument` is the rule set and `dotsengine-desktop` is marked archived. Phase 1 (provider boundary, query-keyed cache, threaded job runner, CLI) is **implemented and now exercised end to end**: 19 headless tests pass, and the CLI ran the real separator, published a cache entry, and returned a cache hit on a normalized repeat query. There is no UI. **Phase 0 ran on 2026-11-10** on the owner machine: AudioSep on CPU took about 58 to 61 s per 30 s query and peaked at 6.9 GB RAM, inside the preferred gate. The audio quality is **not judged**; the owner must listen, and a `bass` query returned a non-bass spectrum, which is an open question. AudioSep's output is mono. Owner goal: isolate **arbitrary instruments** from a song, not a fixed set of stems. The earlier six-stem plan is demoted to an optional fast fallback and is not a prerequisite. As of 2026-12-30, `desktop/` is also active with DeFormer (12-stem default `deformer_s`) and optional selectable Demucs (`htdemucs` / `htdemucs_6s`), governed by skill `dotsengine-desktop` (while `any-instrument/` remains the text-queried app and `Dump/4 stem separation Hdemucs/` remains the archived 4-stem baseline).

### 24.0 Archived 4-stem baseline (owner-confirmed 2026-11-01)

The archived app in `Dump/4 stem separation Hdemucs/` is a working 4-stem Demucs separator, not a plan:

- Python 3.14, PySide6, CPU only, Windows; source files now in `Dump/4 stem separation Hdemucs/`.
- `demucs-onnx 0.3.4` runs `htdemucs` and writes `drums`, `bass`, `other` and `vocals` as 24-bit FLAC plus `meta.json`.
- Separation runs in a spawned worker process; results are published from a `.tmp-` folder with `os.replace`.
- Cache: `%LOCALAPPDATA%\DotsEngine\cache\<sha256>\`. The database is an index only; the cache is the source of truth.
- Playback sums the four stems; the scope grid shows one lane per stem.
- Owner result, 2026-11-01: install, start, scan progress, playback and the scope grid all worked.
- Known limits: each song is held fully in RAM (about 640 MB for 5 minutes, about 1.3 GB for 10 minutes); stems keep the source sample rate; the scan bar is an estimate, not a measured percentage.

### 24.1 Goal and honest scope

The app must let the owner name an instrument or sound and isolate it from the mix:

- "saxophone"
- "electric guitar"
- "piano"
- "female vocal"
- "cello"
- any other text description the model accepts

This is **language-queried audio source separation** (open-vocabulary separation), not fixed stem separation. The model is asked for a target described in words and returns the target plus the residual.

What is promised:

- Arbitrary text queries, not a fixed instrument list.
- An isolated target file, a residual file, and playback controls.
- The query is cached, so reopening the same song and query is instant.
- Offline after the one-time weight download; audio is never uploaded.

What is not promised:

- Perfect isolation. Similar instruments, heavy overlap, chords, reverb and orchestra-like mixes remain hard.
- One query per physical instrument. A query returns the content the model associates with the description, which can include bleed.
- Real-time processing on this machine. The first job is to measure the real cost.

The fixed 4-stem and 6-stem Demucs paths are **fallbacks for speed**, not the product goal.

### 24.2 Candidate models (checked 2026-11-03)

| Candidate | What it gives | Cost and constraints | Role |
| --- | --- | --- | --- |
| **AudioSep** ("Separate Anything You Describe") | Open-domain language-queried separation; its demo includes saxophone, flute, guitar, cello, violin, trumpet and more. | PyTorch; 32 kHz; chunked inference supported. Code is MIT; the demo weights checked are Apache-2.0. The official checkpoint's license must be confirmed. CPU is plausible but unmeasured. | **First candidate.** Test it before the UI or any quality claim. |
| **SAM Audio** (Meta, 2025) | Text, visual and span prompts; state-of-the-art general and musical-instrument separation. | Weights are gated on Hugging Face; SAM License; Python >= 3.11; CUDA recommended. Likely too heavy for this i3 CPU. | **Quality reference / later option** if access and hardware allow. |
| CodecSep, FlowSep2, OmniSep, ZeroSep | Lighter or newer research directions for text-queried separation. | Not yet a safe production baseline; check code, weights and license first. | Watch list only. |

The machine is an Intel i3-10110U, 2 cores / 4 threads, no usable GPU, 24 GB RAM, Python 3.14. PyTorch may not support Python 3.14; assume a **separate Python 3.11 or 3.12 environment** for the separator.

### 24.3 Phase 0: feasibility spike (the model gate)

Phase 0 remains the gate for the model choice, the UI and every quality claim. The owner authorized the Phase 1 provider/cache/job/CLI work before the spike result, so that code exists; it does **not** claim AudioSep works or is fast enough.

1. Create a separate environment outside `any-instrument/` for the separator, for example `separator/` with Python 3.11 or 3.12 and PyTorch. The scaffold is already there (`separator/README.md`, `separator/run.py`, `separator/requirements.txt`); install into `separator/.venv`. Do not put PyTorch into the any-instrument app's Python 3.14 environment.
2. Prepare three or four 15 to 30 second clips: one with saxophone, one with electric or acoustic guitar, one with piano, one dense mix.
3. Run AudioSep with several text queries per clip. Use short noun phrases: "saxophone", "electric guitar", "piano", "female vocal".
4. Measure:
   - wall time per clip and per query;
   - peak RAM;
   - quality by ear: target audible, bleed, artifacts, residual;
   - model load time and disk size;
   - the exact license of the checkpoint.
5. If access is available, run the same test with `sam-audio-small` or `sam-audio-base` and compare. Do not start with `sam-audio-large` on CPU.
6. Decision gate (numeric, pinned now):
   - **Preferred pass:** one 30 s clip and one query in **60 s or less** (2x realtime), peak RAM **8 GB or less**, and the named instrument is clearly audible with acceptable bleed.
   - **Conditional pass:** 30 s clip and one query in **150 s or less** (5x realtime), peak RAM **12 GB or less**, and the owner accepts the quality. Continue to Phase 1, but show the measured time in the UI and warn that long songs are slow.
   - **Fail:** more than **300 s** (10x realtime), peak RAM above **20 GB**, or the target is not recognizable. Do not build a slow UI. Stop and decide between a GPU machine, an external provider, or a lighter future model.
   - Record the exact wall time, peak RAM and clip length in this section after the spike. A claim without a number is not a pass.

**Result (2026-11-10):** AudioSep was installed and run on CPU with Python 3.12.10 and torch 2.15.0+cpu. Five queries on one 30 s, 44.1 kHz stereo clip (`Dump/scripts/bench/clip.wav`) took 57.9 to 88.1 s wall each, peaked at 6.9 GB RAM, and reconstructed the mix to 6e-08. That is inside the **preferred** time and RAM band. Quality is **not** passed: only the owner can judge it, and the `bass` query returned a target with 46.9% of its energy above 4 kHz, which is not a bass instrument. Two structural facts: AudioSep's output is mono, and the model is built twice per process. The full table, compatibility patches and caveats are in `separator/README.md`. Do not start Phase 2 until the owner listens to `separator/out/*`.

### 24.4 Phase 1: external separator provider (implemented and exercised)

The app stays on Python 3.14. The separator is a separate process in `separator/` with its own Python 3.11/3.12 environment. It is never imported by `any-instrument/`.

- `separator/run.py` is the CLI contract: `--input`, `--query`, `--out`, `--audiosep-dir`, `--checkpoint`, `--config`, `--device`. It prints one JSON stage object per line and writes `target.flac`, `residual.flac` and `meta.json`.
- `any-instrument/any_instrument/providers.py` is the provider boundary. `CliProvider` starts the separator with `config.SEPARATOR_PYTHON` (never the app's Python 3.14 interpreter), parses stage lines, drains stderr in a thread, supports cancel and timeout, and verifies all three output files. `ProviderError` and `ProviderCancelled` are the error contract.
- `any-instrument/any_instrument/cache.py`: query-keyed cache, atomic publish, incomplete-folder quarantine.
- `any-instrument/any_instrument/jobs.py`: one `SeparationJob` per query. It hashes the source, checks the cache, runs the provider into a `.tmp-` folder, publishes with one rename, and removes only its own temp folder on error or cancel.
- `any-instrument/any_instrument/cli.py` and `any-instrument/cli.py`: `--check` for paths and a one-shot `--input`/`--query` run.
- Cache key: `(source_sha, model, normalized_query, parameters)`. `parameters` includes provider, model, checkpoint and AudioSep config; device is excluded. Never overwrite a complete cache folder.
- A provider boundary keeps the app independent of the model: AudioSep first, SAM Audio later if it becomes practical.
- **Sample-rate contract:** AudioSep infers at 32 kHz. Resample `target` and `residual` back to the source rate before writing them, and keep them sample-aligned and the same length. A quick check must confirm `target + residual` reconstructs the mix closely; otherwise playback and the scopes drift against the original.
- No PyTorch or model code inside `any-instrument/`. The separator environment and weights stay in `separator/`.

### 24.5 Phase 2: query UI (not built)

Target location: `any-instrument/any_instrument/ui.py` (not created). Do not start it before the Phase 0 result or an explicit owner override.

- A text field: "Instrument or sound to isolate", with examples.
- An "Isolate" button, a progress bar with cancel, and the measured time once finished.
- The result appears as two sources: **Target** and **Residual**, with mute, solo and scopes.
- The owner can queue more queries; each becomes another target/residual pair.
- Free text is always allowed. No fixed instrument dropdown is required.
- Cached queries load instantly and show the stored model and query.
- Errors are visible: model missing, download needed, out of memory, unsupported query, subprocess failure.

### 24.6 Phase 3: automatic instrument discovery (optional)

If the owner wants the app to suggest instruments instead of typing them:

- Run a **vocabulary sweep** on a short excerpt, not the full song.
- The vocabulary is a configurable list of common instrument names plus free text; it is a convenience, not a limit.
- For each query, measure target energy and exclusivity against the other queries.
- Show the candidates above a threshold with a confidence.
- Run full-song isolation only for the instruments the owner selects.
- Be honest: this is a ranked prompt sweep, not proof that the instrument is present or cleanly separable.

### 24.7 Phase 4: multiple instruments from one song

- Run queries sequentially on the residual: isolate A, then isolate B from what remains, and so on.
- Store each target and the final residual.
- Let the owner choose the order; order changes the result.
- Warn when two queries isolate overlapping content.
- Cache each step by source, model, query and step index.

### 24.8 Evaluation

Agents do not run the archived app or the separator; headless `any-instrument/tests/` are allowed and use a fake separator. The owner evaluates real audio.

- Target: the named instrument is clearly audible and the residual removes most of it.
- Bleed: other instruments or vocals are not dominant in the target.
- Artifacts: no obvious holes, pumping, metallic noise or severe level loss.
- Prompt sensitivity: "saxophone" and "alto saxophone" should behave predictably.
- Cost: record wall time, peak RAM and disk size per query.
- If ground-truth stems exist, report SI-SDR or a similar metric; otherwise owner listening is the evidence.
- Status stays `implemented, not run` until the owner reports a result.

### 24.9 Decisions

1. **Model order:** test AudioSep first because it is the realistic CPU candidate; test SAM Audio only if access and hardware allow.
2. **Runtime:** separate Python 3.11/3.12 environment and a subprocess CLI; no PyTorch in `any-instrument/`.
3. **Product scope:** text-queried arbitrary instrument isolation. The vocabulary sweep is optional; the fixed Demucs stems are fallbacks.
4. **Cache:** keyed by source, model, normalized query and parameters; profile-specific folders, no deletion.
5. **UI:** target plus residual per query, with free-text input and cached results. The active app is `any-instrument/`; the UI is Phase 2 and not built.

### 24.10 Non-goals

- No claim of perfect or true instrument separation.
- No fixed six-stem path as a prerequisite.
- No network call at runtime and no audio upload.
- No new dependency in `any-instrument/requirements.txt` for this plan; the separator environment is separate.
- **Existing documented exception:** the archived 4-stem app already uses `demucs-onnx` and downloads `htdemucs` weights once. Directive 14 is written for the web core/app; `dotsengine-desktop` and `.github/copilot-instructions.md` exempt the archived app from it. Do not "fix" the working app by removing the model. New model runtimes still stay outside `any-instrument/`.

### 24.11 Files (Phase 1 implemented)

- `separator/`: **scaffold exists** (`README.md`, `run.py`, `requirements.txt`, `.gitignore`). It is owner-run, not imported by `any-instrument/`; its environment and checkpoint license stay here. The CLI writes `target.flac`, `residual.flac` and `meta.json`.
- `any-instrument/any_instrument/config.py`: separator path, model, cache root, timeout.
- `any-instrument/any_instrument/providers.py`: provider protocol and `CliProvider`.
- `any-instrument/any_instrument/cache.py`: query-keyed cache, publish, quarantine.
- `any-instrument/any_instrument/jobs.py`: `SeparationJob`.
- `any-instrument/any_instrument/cli.py` and `any-instrument/cli.py`: CLI harness and launcher.
- `any-instrument/tests/`: headless `unittest` with a fake separator.
- `any-instrument/README.md`, `any-instrument/requirements.txt`.
- Future: `any-instrument/any_instrument/ui.py` (Phase 2, not created).
- `guide/24-desktop-stem-expansion.md`: this plan; update after the spike with measured numbers.

### 24.12 Known archived-app issues (review, 2026-11-03)

These apply to the archived 4-stem app in `Dump/4 stem separation Hdemucs/`, not to `any-instrument/`.

Safe fixes applied before it moved: seek is no longer overwritten by the audio callback; held keys do not auto-repeat; the scope keeps at most `SCOPE_MAX_CANDIDATES` crossings nearest the playhead; the database uses `ON CONFLICT DO UPDATE` instead of `INSERT OR REPLACE`; the log lives under `%LOCALAPPDATA%\DotsEngine`; the close wait is 30 s and postpones the close instead of crashing; `psutil` priority is guarded; mute/solo use an 8 ms gain ramp and output is clamped to ±1.0.

**Directive 5 note:** `cache.discard_temp` is the one app-level removal. It refuses any path without the `.tmp-` prefix and removes only the job's own temporary folder. It is a guarded app action, not an agent deletion; finished cache folders are never removed.

**Incomplete-cache quarantine (owner-authorized 2026-11-03):** if `<sha>` exists but `is_complete()` is false, `publish()` renames it to `<sha>.incomplete-<timestamp>` and then publishes the new scan. Nothing is deleted; the old folder stays inspectable until the owner removes it.

Owner decisions still open:

1. **Real limiter.** The ±1.0 clamp prevents out-of-range output but is hard clipping, not a limiter. A lookahead limiter is a later quality change.
2. **48 kHz test.** `demucs-onnx` already resamples the output back to the source rate, so the earlier "48 kHz is mislabeled" concern is **not a bug** in this version. One 48 kHz file should still be opened once to confirm playback speed.
3. **Database is write-only.** It records scans but nothing reads it; `library_entries` is unused scaffolding. Keep or remove later.
4. **Packaging.** The archived folder contains `dotsengine.log` and `__pycache__/`. A zip built from the folder (rather than `git archive`) can include them; exclude both when packaging.
5. **Tests.** The archived app has none. `cache.is_complete`/`publish` and the scope trigger math are headless-testable; add tests before changing those areas again. `any-instrument/` now has its own headless tests.
