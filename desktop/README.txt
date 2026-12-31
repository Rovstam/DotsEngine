DotsEngine Desktop
==================

Desktop stem player and real-time oscilloscope grid supporting:
  - Demucs htdemucs_6s (default): 6 stereo stems, fast CPU (~1.2x realtime)
    (drums, bass, other, vocals, guitar, piano)
  - Demucs htdemucs: 4 stereo stems, fast CPU (~1.3x realtime)
    (drums, bass, other, vocals)
  - Optional DeFormer: 12 stereo stems (deformer_s, deformer_m, deformer_paper,
    deformer_paper_adv; slow on CPU)
    (drums, bass, vocals, piano, ac_guitar, e_guitar, wind, pitched_perc,
     keys, sitar, sfx, strings)
  Selectable in the app or via --model.

Dynamic stems (enabled by default)
----------------------------------
desktop\dynamic.py provides a pure-NumPy, additive DSP post-processing pass
controlled by the live "Dynamic stems" checkbox in the toolbar. Without
re-running model separation, it:
  - Auto-prunes silent stems (keeping a safety fallback if all stems are silent)
  - Adaptively splits active stems up to 12 stems total:
      * drums -> drums_low / drums_high (180 Hz crossover)
      * other -> other_harm / other_perc (median HPSS), plus wide stereo pan
      * guitar / piano (and other_harm) -> L/C/R (or L/R) when stereo is wide
  - Preserves exact additivity (sum reconstructs kept raw stems within float32
    rounding, atol < 1e-4)
Toggle it live at any time while preserving the playhead position and playing
state; cached dynamic results are reused immediately on re-enable.

Scan Sub-Instruments (right-click any box)
------------------------------------------
Right-click a single oscilloscope box and click "Scan Sub-Instruments..." to
split mixed stems into individual instruments without extra installs:
  - Runs pure-NumPy NMF timbre discovery on the selected stem to find 2-4
    distinct sub-instruments (configurable max components)
  - Generates a 3-second isolated audio preview snippet for each candidate
    with inline rename controls
  - Supports cross-box bleed recovery across donor boxes (defaults to
    Other/Guitar/Piano family) with 100% additive subtraction so summing all
    stems still reconstructs the mix
  - Caches extractions automatically under cache/stage2/ and reapplies them on
    reload (scoped cleanly to raw vs. dynamic base modes)
  - Optionally hands off selected 3-second snippets to Stage-2 Neural Banquet
    mode when installed, chaining sequential extractions on cleaned residuals

AI Director (Ctrl+K)
--------------------
Click "AI Director..." in the toolbar or press Ctrl+K to open the floating
AI Director dialog. It uses CLI-first integration with OpenCode, Junie CLI,
Gemini CLI, Claude Code CLI, Codex CLI, or any custom CLI command, plus an
optional OpenAI-compatible HTTP API (e.g. local Ollama).

Only compact numerical song metadata (stem names, RMS/peak levels, coarse
spectral centroid, section energy, and current playhead/style state — never
raw audio) is sent to the selected provider.

Key capabilities:
  - Live per-stem or global oscilloscope styling (render mode, palette, glow,
    trails, beat background intensity, grid columns, box ordering)
  - Mix and transport control (mute/solo stems, seek to timestamps)
  - Timed visual cue sheets that automatically switch styles across song
    sections during playback (with one-click Clear Cues)
  - Optional Stage-2 Banquet instrument extraction launch when installed

Audio output hot-switching (Windows)
------------------------------------
desktop\player.py and desktop\ui.py poll the Windows default audio output
endpoint (e.g. Speakers <-> Bluetooth headphones) and automatically reopen the
output stream on the new device while preserving playhead, volume, stem gains,
and playing state.

Hardware note
-------------
On a 2-core CPU (i3-10110U / 24 GB RAM), Demucs htdemucs_6s / htdemucs are
recommended for fast everyday CPU scans (~1.2-1.3x realtime; require:
pip install demucs-onnx onnxruntime). DeFormer-S (46.0M params, CC-BY-NC 4.0)
is slow on CPU (>20x realtime at 0.50 overlap); DeFormer scans display live
chunk progress and measured ETA.

Setup (Python 3.12, Windows PowerShell)
---------------------------------------
  py -3.12 -m venv desktop\.venv
  desktop\.venv\Scripts\python.exe -m pip install --upgrade pip
  desktop\.venv\Scripts\python.exe -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
  desktop\.venv\Scripts\python.exe -m pip install -r desktop\requirements.txt
  desktop\.venv\Scripts\python.exe -m pip install demucs-onnx onnxruntime

Optional DeFormer backend:
  desktop\.venv\Scripts\python.exe -m pip install -e desktop\DeFormer --no-deps

Run
---
  desktop\.venv\Scripts\python.exe desktop\main.py
  desktop\.venv\Scripts\python.exe desktop\main.py --model htdemucs_6s "C:\path\to\song.mp3"
  desktop\.venv\Scripts\python.exe desktop\main.py --model htdemucs "C:\path\to\song.mp3"
  desktop\.venv\Scripts\python.exe desktop\main.py --model deformer_s "C:\path\to\song.mp3"

Quick launch (Windows)
----------------------
  Double-click desktop\make_shortcut.cmd to generate DotsEngine.lnk in the
  desktop\ folder (the folder the script is in; no shell needed), or
  double-click desktop\launch.vbs (no console flash) or desktop\launch.bat
  directly. You can also drag and drop an audio file onto either launcher.

  Optional PowerShell command (e.g. to place on Desktop or pin a -Model):
    powershell -ExecutionPolicy Bypass -File desktop\make_shortcut.ps1 -Desktop -Model htdemucs

Cache, logs, and settings
-------------------------
  Cache:    %LOCALAPPDATA%\DotsEngine\cache-deformer\<model>\<sha256>
  Log:      %LOCALAPPDATA%\DotsEngine\dotsengine-deformer.log
  Settings: %LOCALAPPDATA%\DotsEngine\settings-deformer.json

Settings... includes DeFormer overlap (0.50 / 0.25 default / 0.00 fastest) and
CPU threads. Results are scoped per model so DeFormer and Demucs caches coexist
cleanly. Interrupted or failed scans are quarantined as .incomplete-<timestamp>
rather than silently deleted.

Keyboard shortcuts
------------------
  Space           Play / pause
  1-9, 0, -, =    Mute stems 1-12
  Shift+1..=      Solo stems 1-12
  R               Scan current song with selected model
  F               Toggle fullscreen

Environment variables
---------------------
  DOTSENGINE_MODEL       Default model name (takes precedence over DEFORMER_MODEL; default: htdemucs_6s)
  DEFORMER_MODEL         Fallback model override when DOTSENGINE_MODEL is unset
  DEFORMER_CHECKPOINT    Explicit local path or URL for a DeFormer checkpoint
  DEFORMER_DEVICE        Device override: cpu, cuda, or auto (default: cpu)
  DEFORMER_THREADS       PyTorch / ONNX CPU thread count (default: 4)
  DEFORMER_OVERLAP       DeFormer chunk overlap ratio (default: 0.25)
  DEFORMER_BATCH_SIZE    DeFormer batch size (default: 1)
  DEMUCS_PROVIDER        ONNX provider for Demucs backend (default: cpu)

Tests (headless)
----------------
  $env:QT_QPA_PLATFORM="offscreen"; desktop\.venv\Scripts\python.exe -m unittest discover -s desktop/tests -v

Memory note
-----------
12 stereo float32 stems plus mono scope buffers for a 5-minute song use roughly
1.9 GB of RAM.
