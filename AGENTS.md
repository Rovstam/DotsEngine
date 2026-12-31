# DotsEngine — Agent Orientation (`AGENTS.md`)

Concise repo resume for fast session orientation. Read this first; open only the files needed for your task.

## 1. What DotsEngine Is & Target Hardware
- **Purpose:** Portable, offline-first audio analysis and stem separation engine.
- **Target machine:** Windows 10, Intel i3-10110U (2 physical / 4 logical cores, CPU-only), 23.8 GB RAM.
- **Offline-first privacy:** User audio is never uploaded anywhere. No network AI. (The optional CLI/local Ollama AI Director sends compact numeric metadata only, never raw audio.)

## 2. Repo Map (Active vs Archived)

### Active
- **`desktop/`** — PySide6 desktop stem player & real-time oscilloscope grid (`Python 3.12` in `desktop/.venv`).
  - **Stage-1 separation (`scan.py`):** default `htdemucs_6s` (6 stems: `drums, bass, other, vocals, guitar, piano`, ~1.2x realtime CPU via `demucs-onnx` + `onnxruntime`), `htdemucs` (4 stems, ~1.3x), optional `DeFormer` 12-stem (`deformer_s`, >20x realtime CPU).
  - **DSP & discovery:** `dynamic.py` (pure-NumPy additive Dynamic Stems up to 12 stems, live toggle), `sub_instruments.py` + `sub_instruments_ui.py` (pure-NumPy NMF sub-instrument discovery, 3s snippets, cross-box bleed recovery, optional handoff to Stage-2 Banquet).
  - **Stage-2 Banquet & PaSST tagger (`stage2.py`, `stage2_ui.py`, `tagger.py`, `tagger_ui.py`):** invokes `separator/banquet_run.py` and `tag_instruments.py` in `separator/.venv-banquet` for PaSST instrument detection and query-by-example extraction.
  - **Visuals & Director:** `scope.py`, `box_options.py`, `chromesthesia.py`, `visual_dynamics.py`, `llm_director.py` + `llm_ui.py` (CLI-first AI Director / optional local Ollama; compact numeric metadata only).
  - **Projects & Start Screen (`projects.py`, `projects_ui.py`, `start_ui.py`):** engine-decoupled project store (`%LOCALAPPDATA%\DotsEngine\projects\`), two-column Start Screen (square box grid + extensible right settings/details/tools panel), fast generic Projects UI (create, filter, load, rename, save state, and per-project local cache deletion).
  - **Cache & DB (`cache.py`, `db.py`, `config.py`):** `%LOCALAPPDATA%\DotsEngine\cache-deformer\<model>\<sha256>\` (`<stem>.flac` + `meta.json`), atomic `.tmp-` publish, quarantine incomplete folders (never delete). SQLite index at `dotsengine.sqlite3`.
  - **Audio (`player.py`):** `sounddevice` N-stem mixer with Windows default audio endpoint hot-switching.
- **`separator/`** — Active worker scripts & isolated ML venvs:
  - `banquet_run.py`: Stage-2 Banquet (`query-bandit`) worker, checkpoint `separator/checkpoints/ev-pre-aug.ckpt`, venv `separator/.venv-banquet` (`Python 3.12.10`, `torch 2.16.0+cpu`, `torchaudio 2.11.1+cpu`, `hear21passt 0.0.26`, `soundfile 0.14.0` w/ MP3, `numpy 2.5.5`, `pytorch-lightning 2.6.6`, `librosa 1.0.1`). OpenMIC PaSST weights (`openmic-passt-s-f128-10sec-p16-s10-ap.85.pt`) are cached in `~/.cache/torch/hub/checkpoints/`.
  - `run.py`: AudioSep text-queried worker (venv `separator/.venv`, checkpoints in `separator/AudioSep/checkpoint/`).
  - Docs: `separator/README.md`, `separator/README_BANQUET.md`.
- **`tag_instruments.py`** (repo root, standalone prototype) — PaSST OpenMIC-2018 20-class instrument tagger using `separator/.venv-banquet` (bypasses `hear21passt.openmic2008` upstream bug by calling `get_model(arch="openmic", n_classes=20)`). Supports direct audio files or DotsEngine cached stems (`--stem other`).
- **`training/`** — Active plan & data prep for Stage-2 `other`-Splitter (`SCNet` via MSST -> ONNX, 6 buckets: `synth_lead, synth_pad, bell_pluck, strings, brass, other_residual`). See `training/GPU_FINETUNE_PLAN.md` and `training/prepare_slakh_other_dataset.py`.
- **`any-instrument/`** — Active Phase 1 (stdlib-only Python 3.14): CLI/cache/job harness wrapping `separator/run.py` (no UI yet).
- **`guide/` + `dotsengine_portable_engine_guide.md`** — Master spec & roadmap. Read Section 0 and only the guide files relevant to the task per `.github/skills/dotsengine-workflow/references/guide-map.md`.
- **`.github/`** — `copilot-instructions.md` and task-specific skills (`dotsengine-desktop`, `dotsengine-any-instrument`, `dotsengine-workflow`, `dotsengine-verification`, `dotsengine-offline-security`).

### Archived (do not edit unless owner asks)
- **`Dump/Browser stuff/`** — Cast & Band browser builds.
- **`Dump/4 stem separation Hdemucs/`** — 4-stem baseline.
- **`Dump/scripts/bench/`** — CPU separation benchmark logs.

## 3. Key Rules & Guardrails
- **No deletions/moves/renames** without explicit owner authorization in the current request. Prefer additive edits or `HOLD` blocks.
- **No unprompted downloads, installs, or real-audio separation:** Agents may run headless unit tests, never download model checkpoints or install packages unprompted.
- **Plain-text chat rule:** In chat replies to the owner, use plain text (no LaTeX, no `$`, no Unicode math symbols).
- **Honest framing & reporting:** Never claim tests passed without running them. Never market outputs as perfect or true instrument isolation.
- **Commits:** Whenever doing large scale edits, create and do git commits to track your progress as an Agent. Put an appropiate name to it, do not push, just commit. The threshold for unstaged files is 10, after that, you have to do a git commit (to prevent rewriting the same thing).

### Fast Orientation Pointers
Open only what your task touches:
- **Desktop UI / playback / cache:** `desktop/config.py`, `desktop/cache.py`, `desktop/db.py`, `desktop/player.py`, `desktop/scan.py`
- **Desktop DSP / visuals / director:** `desktop/dynamic.py`, `desktop/sub_instruments.py`, `desktop/scope.py`, `desktop/llm_director.py`
- **Stage-2 Banquet & tagger:** `desktop/stage2.py`, `separator/banquet_run.py`, `tag_instruments.py`, `separator/README_BANQUET.md`
- **Training / data prep:** `training/GPU_FINETUNE_PLAN.md`, `training/prepare_slakh_other_dataset.py`
- **Any-instrument harness:** `any-instrument/` and `.github/skills/dotsengine-any-instrument/`
- **Spec / roadmap:** `dotsengine_portable_engine_guide.md` (Section 0) and `.github/skills/dotsengine-workflow/references/guide-map.md`

## 4. Headless Test Commands (Windows PowerShell)
- **Desktop (139 tests):**
  `$env:QT_QPA_PLATFORM="offscreen"; desktop\.venv\Scripts\python.exe -m unittest discover -s desktop/tests -v`
- **Any-instrument (19 tests):**
  `python -m unittest discover -s any-instrument/tests -v`
- **Training data prep:**
  `desktop\.venv\Scripts\python.exe -m unittest training/test_prepare_dataset.py -v`
