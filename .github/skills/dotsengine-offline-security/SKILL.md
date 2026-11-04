---
name: dotsengine-offline-security
description: "Use when DotsEngine work touches network access, external scripts or fonts, keys or secrets, user audio and files, saved presets, exports and streams, test signals or licenses: anything that could break the offline, run-anywhere goal."
---

# DotsEngine Offline, Privacy and Licensing Guardrails

## Offline by design
- The engine (core, mapping, renderer, exports) works with zero network access. Network AI (Gemini or any other) is out of scope. A future, LOW-priority option is AI that runs locally on the owner's machine; it is never required, never networked, and adding it is an OWNER change.
- Allowed external loads: the CDN assets the guide names (Tailwind styles, Inter font), and the two local Cast scripts `dotsengine-engine.js` and `dotsengine-app.js` (guide revision note 5.1). The page must stay fully usable if the CDN assets fail (no layout that depends only on them, system-font fallback). Adding any other script, style, font, image or request is an OWNER change; never add one yourself.
- No `fetch`, `XMLHttpRequest`, beacons, analytics or telemetry. The one allowed network feature is the optional WebSocket sender of Task P.6: default off, only to an address the owner types, sends Frames only, never audio.

## Desktop app exceptions (archived 4-stem, any-instrument/, separator/)
- The archived 4-stem app may download the htdemucs model once, through demucs-onnx, during a scan. That is its only network use. Any other request, telemetry or cloud service is an OWNER change.
- `any-instrument/` has no network code. It starts `separator/run.py` as a subprocess; the owner installs AudioSep and downloads the checkpoint once, outside the app. The separator has no network code either.
- Audio never leaves the machine and is never uploaded. Logs record file paths, sizes, timings and errors, never audio contents.

## User data
- User audio never leaves the page: no uploads, no logging of file contents. Files are read through object URLs or `decodeAudioData` locally.
- Saved presets (Task 4.1) use `localStorage` only for settings, wrapped in try/catch with an in-memory fallback. No audio, no personal data.
- Never put keys, tokens or machine-specific absolute paths in files.

## Input safety
- File names and any text shown in the page use `textContent`, never `innerHTML`. No `eval`, no `new Function` on user data. The only allowed `Function.prototype.toString()` use is serializing the project's own core into the worklet source.
- Validate file type and handle decode failure with a visible message. Bound anything sized by user input (band count within `MIN_BANDS` to `MAX_BANDS`, buffers sized once).
- Exports (bake, conformance) are generated locally and downloaded; they contain Frames and config, not audio.

## Licensing
- Test signals are generated in code (guide Section 14). Do not bundle copyrighted audio.
- Record any third-party library or font you add (name, version, source, license) in the guide's changelog row; adding one is an OWNER change.
- The name DotsEngine is the owner's; do not rename it or present third-party names as project names.
