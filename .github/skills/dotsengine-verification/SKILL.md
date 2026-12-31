---
name: dotsengine-verification
description: "Use before claiming any DotsEngine work is fixed, working, done or verified: which headless tests agents may run, what requires owner verification, allowed claim wording, and report format."
---

# DotsEngine Verification

Honesty first: never claim a feature, audio quality result, CPU timing, or live run succeeded unless it was actually verified. Safety (validation, bounds, no secrets, no regressions) is never traded for brevity.

## 1. Headless tests agents may run
Agents **may** run the repo's headless unit tests (they use mocked backends/audio or a fake separator and require no model weights):

- **`desktop/` (106 tests, PySide6 offscreen):**
  ```powershell
  $env:QT_QPA_PLATFORM="offscreen"; desktop\.venv\Scripts\python.exe -m unittest discover -s desktop/tests -v
  ```
- **`any-instrument/` (19 tests, stdlib unittest with fake separator):**
  ```powershell
  python -m unittest discover -s any-instrument/tests -v
  ```

Agents **must never**:
- Download model checkpoints/weights (`.pt`, `.onnx`, AudioSep checkpoints) unprompted.
- Run separation on real user audio unprompted.
- Install packages or modify `desktop/.venv` / `separator/.venv` unless explicitly asked.

## 2. What requires owner verification
The following cannot be proven by headless unit tests and must be verified by the owner:
- Live audio playback, clicks/clipping, mute/solo ramps, and latency-compensated playhead alignment.
- Listening quality of separated stems (DeFormer, Demucs, AudioSep).
- Real CPU wall time and peak RAM on the owner's hardware (i3-10110U / 24 GB RAM).
- Windows launcher double-click / drag-and-drop / shortcut creation (`launch.vbs`, `launch.bat`, `make_shortcut.ps1`).
- Any archived browser build in `Dump/Browser stuff/` (manual browser open + built-in self-test).

When owner verification is needed, give 3 to 5 short numbered steps (`For you to try:`): what to do, the expected result, and what failure looks like.

## 3. Claims
- **`headless tests pass`**: allowed only after running the exact command in this session and quoting the test count and result.
- **`implemented, not run`**: for anything not covered by headless tests or not executed.
- **`owner-verified`**: only when the owner reports it, recording what they checked.
- Distinguish clearly between `headless tests pass` and `owner-verified`. Never claim "works on real audio", "sounds clean", or "fast on CPU" without owner measurement.
- Note: AudioSep Phase 0 (2026-11-10) is owner-measured at 58–61 s wall / 6.9 GB peak RAM per 30 s query (mono output); listening quality is still pending.

## 4. Report shape
Short and factual:
- Files changed.
- Verification commands run and exact outcomes (or `not run`).
- `For you to try:` steps when owner verification is needed.
- Remaining risks or needs-owner items.
