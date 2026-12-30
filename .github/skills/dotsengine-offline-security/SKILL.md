---
name: dotsengine-offline-security
description: "Use when DotsEngine work touches network access, model checkpoint downloads, keys or secrets, user audio and files, cache deletion safety, logs, or licensing: anything that could break the offline, local-only privacy goal."
---

# DotsEngine Offline, Privacy and Licensing Guardrails

## Offline by design
- All DotsEngine audio processing runs locally on the owner's machine. Network AI (Gemini or any other cloud service) is out of scope.
- User audio never leaves the machine: no uploads, no telemetry, no analytics, no beacons.
- Logs record file paths, sizes, timings, and errors only — never audio contents or secrets.

## Documented weight-download exceptions (desktop apps)
- **`desktop/` (active):** may download model checkpoints on demand when the user runs a scan without a local file:
  - DeFormer checkpoints from `https://huggingface.co/facebook/DeFormer/resolve/main/<file>` (CC-BY-NC 4.0).
  - Optional Demucs weights via `demucs-onnx` (only if the owner installs `demucs-onnx` + `onnxruntime` and selects `htdemucs` / `htdemucs_6s`).
  - Any other network request, telemetry, or cloud service is an OWNER change.
- **`any-instrument/` + `separator/`:** `any-instrument/` has no network code. It runs `separator/run.py` as a subprocess; AudioSep checkpoints (including `AUDIOSEP_CLAP_CHECKPOINT`) are downloaded/installed once by the owner outside the app.
- **Agents never download model checkpoints/weights** (`.pt`, `.onnx`, etc.) or run separation on real audio unless the owner explicitly asks.

## Cache deletion safety
- Both `desktop/cache.py` and `any-instrument/any_instrument/cache.py` enforce:
  - `discard_temp` removes **only** folders starting with the `.tmp-` prefix (`TEMP_PREFIX`).
  - Finished cache folders are never deleted without explicit owner authorization.
  - Incomplete final folders are quarantined as `<sha>.incomplete-<timestamp>` rather than deleted.
- Always publish atomically via `os.replace` from a completed `.tmp-` folder.

## Secrets, paths, and input safety
- Never put API keys, tokens, `.env` values, or machine-specific absolute user paths (e.g. `C:\Users\<name>\...`) in tracked files.
- Resolve user data directories via environment variables (`LOCALAPPDATA` / `XDG_DATA_HOME`) with safe `Path.home()` fallbacks.
- In archived browser builds (`Dump/Browser stuff/`), user text uses `textContent` (never `innerHTML`), no `eval`/`new Function` on user data, and CDN assets (Tailwind, Inter) are optional fallbacks only.

## Licensing
- DeFormer (`deformer_s.pt` and sibling checkpoints) is **CC-BY-NC 4.0** (non-commercial).
- Do not bundle copyrighted audio; tests use synthetic buffers or mocks.
- Record any third-party library added (name, version, source, license); adding a new dependency is an OWNER change.
- The name DotsEngine is the owner's; do not rename it or present third-party names as project names.
