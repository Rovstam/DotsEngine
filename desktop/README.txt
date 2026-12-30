DotsEngine Desktop
==================

Desktop stem player and real-time oscilloscope grid supporting:
  - DeFormer (default): 12 stereo stems via deformer_s.pt
    (drums, bass, vocals, piano, ac_guitar, e_guitar, wind, pitched_perc,
     keys, sitar, sfx, strings)
  - Optional Demucs fallback: htdemucs (4 stems) and htdemucs_6s (6 stems)
    selectable in the app or via --model

Hardware note
-------------
On a 2-core CPU (i3-10110U / 24 GB RAM), DeFormer-S (46.0M params, CC-BY-NC 4.0)
is slow (>20x realtime at 0.50 overlap), so Demucs htdemucs_6s / htdemucs are
recommended for fast everyday CPU scans (~1.2-1.3x realtime; require:
pip install demucs-onnx onnxruntime). DeFormer scans display live chunk progress
and measured ETA.

Setup (Python 3.12, Windows PowerShell)
---------------------------------------
  py -3.12 -m venv desktop\.venv
  desktop\.venv\Scripts\python.exe -m pip install --upgrade pip
  desktop\.venv\Scripts\python.exe -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
  desktop\.venv\Scripts\python.exe -m pip install -r desktop\requirements.txt
  desktop\.venv\Scripts\python.exe -m pip install -e desktop\DeFormer --no-deps

Optional Demucs fallback:
  desktop\.venv\Scripts\python.exe -m pip install demucs-onnx onnxruntime

Run
---
  desktop\.venv\Scripts\python.exe desktop\main.py
  desktop\.venv\Scripts\python.exe desktop\main.py --model deformer_s "C:\path\to\song.mp3"
  desktop\.venv\Scripts\python.exe desktop\main.py --model htdemucs "C:\path\to\song.mp3"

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
  DOTSENGINE_MODEL       Default model name (takes precedence over DEFORMER_MODEL)
  DEFORMER_MODEL         Default DeFormer model (default: deformer_s)
  DEFORMER_CHECKPOINT    Explicit local path or URL for a DeFormer checkpoint
  DEFORMER_DEVICE        Device override: cpu, cuda, or auto (default: cpu)
  DEFORMER_THREADS       PyTorch / ONNX CPU thread count (default: 4)
  DEFORMER_OVERLAP       DeFormer chunk overlap ratio (default: 0.25)
  DEFORMER_BATCH_SIZE    DeFormer batch size (default: 1)
  DEMUCS_PROVIDER        ONNX provider for optional Demucs backend (default: cpu)

Tests (headless)
----------------
  $env:QT_QPA_PLATFORM="offscreen"; desktop\.venv\Scripts\python.exe -m unittest discover -s desktop/tests -v

Memory note
-----------
12 stereo float32 stems plus mono scope buffers for a 5-minute song use roughly
1.9 GB of RAM.
