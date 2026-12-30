DotsEngine Separation Benchmark
================================

Benchmarks DeFormer (default) and optionally demucs-onnx side-by-side on a 30 s
clip cut from the middle of a song (ffmpeg if on PATH, otherwise soundfile).

Run (default DeFormer configs):
  desktop\.venv\Scripts\python.exe Dump\scripts\bench\bench_separation.py "C:\path\to\song.mp3"

Optional flags:
  --backend deformer|demucs|all   Default: deformer (use "all" or "demucs" if demucs-onnx + onnxruntime are installed)
  --device cpu|cuda|auto          Default: cpu
  --models deformer_s,htdemucs    Comma-separated filter of model names
  --runs N                        Timed runs per config after warm-up (default: 2)
  --checkpoint PATH_OR_URL        Explicit local path or URL for a DeFormer checkpoint

Optional Demucs fallback install (only needed for --backend demucs or --backend all):
  desktop\.venv\Scripts\python.exe -m pip install demucs-onnx onnxruntime

Outputs:
  Dump\scripts\bench\clip.wav                        30 s clip (overwritten each run)
  Dump\scripts\bench\results_<timestamp>.txt         Summary table + machine info (new each run)
  Dump\scripts\bench\results_<timestamp>.csv         CSV results + machine info (new each run)
  Dump\scripts\bench\out\<config>_<run>_<timestamp>\ Separated stems and warm-up output

Notes:
  - First run for a model downloads weights once (internet needed once).
  - Each config runs one unrecorded warm-up before the timed runs.
  - Missing backend packages are recorded as "not available" instead of crashing.
  - Dump\scripts\bench\out is never deleted automatically; delete it manually when finished.
