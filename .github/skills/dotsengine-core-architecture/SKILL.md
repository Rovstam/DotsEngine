---
name: dotsengine-core-architecture
description: "Use when designing, implementing or reviewing the DotsEngine analysis core and everything it produces: the pure-code CORE section, the band-pass biquad bank and filter order, envelope followers, onset detection, wave snippets, the rolling spectrum and band allocation, the Frame contract, the config argument, the mapping layer and its single smoothing stage, and the leakage and parity targets. Use whenever DSP numbers, Frame fields or core code change, not for pure visuals."
---

# DotsEngine Core Architecture

Goal: the engine is plain, deterministic code that turns audio blocks into Frames, so it can be unit-checked, ported line by line and run in any host. The browser only supplies audio and draws Frames. The guide holds the exact numbers; if this skill and the guide differ, the guide wins and the difference is reported.

## Principles (guide Sections 8 to 11)
- **Four layers:** input adapter -> CORE -> mapping -> output adapter. Only the core and the mapping layer are portable. The Frame is the only interface between the engine and any output.
- **Core purity (Directive 4):** only typed arrays, numbers, loops and `Math`. No `window`, `document`, `AudioContext`, `Date`, `performance`, `fetch`, closures over outer variables, recursion or per-block allocation. Time comes from a sample counter. It must run identically in a worklet, on the main thread and in a port.
- **Config passthrough (Directive 12):** every tunable the core uses arrives through `create(sampleRate, config)`. `config` is plain JSON-serializable data. The core has no hidden defaults; a host helper outside CORE supplies them. This is what makes serializing the core into an AudioWorklet possible.
- **Audio-time clock:** Frames are timestamped in seconds of audio time. Hosts that tick slower interpolate by `t`; they never drive the engine at tick rate.
- **No network, ever,** in the core or the mapping layer.

## What the core computes (details in the guide's Section 10)
- Band-pass biquads (RBJ, same response as the Web Audio `bandpass`), transposed direct form II, `FILTER_ORDER` 4 by default = two identical biquads in series. `Q` applies to each biquad; the cascade is narrower.
- Retune: interpolate `b0`, `b2`, `a1`, `a2` together (for a band-pass `b2 = -b0`), keep the filter state, never reset mid-stream.
- Envelope follower per band: one-pole on squared samples, time constant in **seconds** (`max(ENV_TAU_MIN_MS/1000, ENV_TAU_PERIODS/fc)`). `rms` = square root.
- `level` from `rms` through `RMS_EPS` and `DB_RANGE`; deterministic and not smoothed further by the core.
- Onset: fast `rms` against a slow follower with ratio and refractory time, in audio time.
- `wave`: `WAVE_POINTS` samples spanning `WAVE_PERIODS/fc` seconds (about 3 cycles), starting at the latest rising zero crossing (triggered); no fixed minimum window.
- Rolling spectrum and allocation: own radix-2 FFT, exponential average, re-allocation no more often than the interval, hysteresis, spacing rules, defaults fill; `analysis` flag `default` until the first allocation.
- `Q` from spacing with `beta`, clamped to `[Q_MIN, Q_MAX]`; the last band reuses the previous band's `Q`.

## Mapping layer
- One smoothing stage only: attack/release on `level`. Never add a second LERP on top. The core's envelope is a measurement window, not display smoothing.
- Adaptive normalization and display gain are visual only: never in the Frame, never in the audio path, never in test data.
- Onset pulse and visual parameters are tunable constants, not core logic.

## Targets and tests (guide Section 14)
- Leakage targets apply to `DEFAULT_BAND_FREQS`, measured as the worst pair with the digital biquad. Tuned band sets report measured and theoretical values, not pass/fail.
- Parity: core versus the Web Audio reference graph, same band settings, reference `rms` from a per-sample meter, not from analyser windows.
- The conformance export includes the exact `config` used.

## Do not change without the owner
Frame fields and units, the core API, any default number in the guide, filter order, formulas, targets. Those are OWNER changes (`dotsengine-workflow`). Fixing a place where code disagrees with them is AUTO.

See [frame-contract.md](./references/frame-contract.md) for the field list and invariants.
