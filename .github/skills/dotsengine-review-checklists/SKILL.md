---
name: dotsengine-review-checklists
description: "Use when reviewing or auditing DotsEngine for bugs: read-only review, full audit, 'find bugs', 'check everything', spec review of the guide, or checking a change against a task's acceptance criteria. Category checklists for guide alignment, core purity, the Frame contract, DSP correctness, band allocation, the Web Audio graph and worklet, rendering and mapping, single-file integrity, offline and security, and the self-tests. Apply only the categories that fit."
---

# DotsEngine Review Checklists

Apply only categories that fit the code and phase; never pad a report. Prove each finding from the code or drop it. Classify each finding AUTO or OWNER (`dotsengine-workflow`).

## Guide alignment
Does the change belong to the current phase and task? Scope jumps? Does the code claim acceptance criteria it does not meet? Boxes ticked without owner evidence? Guide text that contradicts the code or itself (units, symbols, numbers that do not follow from their formulas, duplicated numbering, broken links)? Recalculate numeric claims.

## Core purity and config (`dotsengine-core-architecture`)
Browser APIs, clocks, `Math.random`, outer-variable references or recursion inside CORE; allocation per block; constants used by the core that do not arrive through `config`; core that cannot be serialized into a worklet; state not resettable by `reset()`.

## Frame contract
Missing or renamed fields; `bands` not ascending; non-finite numbers; `level` without `RMS_EPS`; `wave` display-normalized; Frames timed by a host clock instead of audio time; renderer reading analysers instead of Frames.

## DSP correctness
RBJ band-pass coefficients (`b2 = -b0`, `a0` normalization); transposed direct form II states; both stages of a cascade processed and retuned; filter state kept across retunes; coefficient interpolation including `b2`; `Q` clamps and last-band rule; ms versus seconds in time constants and wave windows; sample-rate assumptions (44.1 vs 48 vs 96 kHz) and Nyquist clamps; envelope constants computed from audio time; onset refractory in audio time; silence and denormal handling; NaN that can poison a filter forever.

## Band allocation
Peak selection rules, spacing, floor thresholds; defaults fill and silence case; hysteresis and interval; `FMAX` computed by the host and passed in; band count changes rebuilding state; centers sorted; bins converted with the right FFT size.

## Web Audio graph and worklet (`dotsengine-audio-practices`)
Second `createMediaElementSource`; analysers wired to `destination`; context never resumed on a gesture; object URLs leaked; nodes not disconnected on rebuild; click-causing direct parameter sets; byte analyser data used for measurement; worklet reading outer variables; worklet not connected so it never runs; fallback missing when AudioWorklet fails.

## Mapping and rendering
More than one smoothing stage; display gain inside the engine or audio path; per-frame allocations; canvas not dpr-aware or not resized; loop running in hidden tabs; listeners duplicated after file swap; blending or per-band controls added that the guide does not list.

## Host boundary and portability (`dotsengine-host-boundary`)
Engine logic inside an adapter; adapter logic inside CORE; a second host or sender built early; a renderer needing a value the Frame does not expose; assumptions that only hold in a browser.

## Single-file integrity and offline (`dotsengine-offline-security`)
External `.js` or `.css`; extra CDN scripts; any `fetch`, `XMLHttpRequest`, `WebSocket` outside Task P.6 (default off, user-entered address); hardcoded keys or paths; user audio leaving the page; `innerHTML` with user text; core layout depending only on the CDN.

## Self-tests and numbers (guide Section 14)
Leakage test measured on the default bands as worst pair; reported values consistent with the stated method; parity test using a per-sample reference meter; reference signals exactly as specified (seeded noise, `t` since burst onset); tolerances applied as written; failures shown, not hidden.

## Plan adherence and holds
Changes outside the Reviewer's plan (a quiet cleanup, an extra feature, a rename); a HOLD block that leaves the page unable to load, is syntactically broken, or is still called by live code; a HOLD with no id or no reason; holds open longer than 3 rounds; deleted code that should have been commented out; delicate findings (secrets, network calls, suspicious code, corrupted or conflicting state) that were edited instead of reported with a Purger suggestion.

## Other
Anything that would need deletion: `[REMOVAL CANDIDATE]`, never delete. Command-only checks (open the page, run the self-test): evidence gaps for the owner.

See [dsp-edge-cases.md](./references/dsp-edge-cases.md).
