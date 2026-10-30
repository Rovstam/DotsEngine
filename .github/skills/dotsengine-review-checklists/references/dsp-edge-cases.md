# DSP and audio edge cases to check

For each, find the code path that handles it. No handler, or a handler that works only by accident, is a candidate finding (prove it first).

## Input
- Silence, digital zero, and a file that starts with silence: bands tune to defaults, `level = 0`, no `NaN`.
- Mono and stereo files; left and right mixed to mono for the spectrum; the filter bank fed consistently.
- Very short files (shorter than the scan window), very long files, files at 44.1, 48 and 96 kHz.
- Clipping, DC offset and very loud inputs: finite values, no runaway filter state.
- Swapping files while playing: no second media source, old URL revoked, state reset, no duplicate listeners.
- Seeking, pausing and resuming: audio time versus media time, scan timing counts only while playing.
- Microphone permission denied or revoked; no routing of the microphone to the speakers.

## Filters and retuning
- Band count 2 and 10; centers close together; a center near `FMAX`; `Q` at both clamps.
- Retune during loud passages: no clicks, state kept, both cascade stages updated.
- Allocation changing while a band is mid-onset: no stuck onset, no double onset.
- High sample rates: `FMAX` follows `0.45 * sampleRate` as passed in config.

## Timing
- Block lengths that are not 128 and do not divide the Frame interval; tiny blocks; Frame emission catching up after a stall.
- Hidden tab and returning: no burst of stale Frames drawn at once.
- Hosts that tick slower than the Frame rate: interpolation by `t`.

## Numbers
- ms versus seconds in every time constant; `level` for `rms = 0`; `log10` of tiny values; division by band `rms` in leakage ratios.
- Worst-case pair, not a convenient pair, when quoting leakage; digital response near Nyquist differs from analog.
- Reference signals: seeded noise advances once per sample for the whole signal and is never reseeded at a burst.

## Rendering
- `wave` snippet shorter than the drawn width; band with `level` below `NORM_FLOOR`; palette shorter than the band count.
- Resize and dpr change while playing; very small and very large windows.
