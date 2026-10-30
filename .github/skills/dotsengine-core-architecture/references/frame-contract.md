# Frame contract: field list and invariants

Field names and meanings are stable; ports depend on them. The guide's Section 9 is authoritative.

## Frame
- `t`: audio time in seconds since the start of the stream.
- `sr`: sample rate in Hz.
- `analysis`: `"default"` before bands are tuned, `"tuned"` after.
- `global.rms`: full-band RMS, linear.
- `global.centroid`: spectral centroid in Hz.
- `bands[]`, sorted by ascending `fc`:
  - `fc` Hz, `q`, `rms` (linear), `level` (0..1), `onset` (0 or 1),
  - `wave` (`WAVE_POINTS` values in -1..1, raw scale, optional in bake exports).

## Invariants to check
- `bands` is sorted ascending by `fc`; length equals the current band count.
- Every number is finite. `rms >= 0`. `level` is in 0..1 and uses `max(rms, RMS_EPS)` inside the logarithm.
- `wave` is not display-normalized; display gain happens in the renderer or mapping layer.
- Frames are emitted every `1/FRAME_RATE_HZ` seconds of **audio time**, independent of any host clock; `t` is strictly increasing.
- A renderer reads only Frames, never the analyser nodes directly (after Task P.1).
- The same input and `config` produce identical Frames across hosts within the guide's conformance tolerances.
- `onset` is 1 on the Frame where it is detected, then 0 until the refractory time has passed.
- Silence produces finite values: `level = 0`, no `-Infinity`, no `NaN`.
