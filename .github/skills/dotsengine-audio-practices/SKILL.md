---
name: dotsengine-audio-practices
description: "Use when writing or reviewing the browser adapter of DotsEngine: the Web Audio graph (media element source, band-pass reference graph, analysers, monitor path), AudioWorklet created from a Blob, AudioContext autoplay policy, file loading and drag-and-drop, Canvas 2D rendering from Frames, blending band layers, canvas sizing and the render loop, and UI status and error messages. If a browser API behavior is not certain, mark it unverified and give the owner a one-line test instead of relying on memory."
---

# DotsEngine Audio and Canvas Practices (browser adapter)

The browser adapter feeds audio to the engine and draws its Frames. Rules and numbers belong to the core and the guide; this skill covers the browser side.

## Web Audio graph (guide Section 2)
- `createMediaElementSource(audioPlayer)` once per element; a new track changes `audioPlayer.src`. Keep one source node for the page's life.
- Load files with `URL.createObjectURL(file)` and `URL.revokeObjectURL` the previous URL. Remote audio without CORS yields silence once routed.
- `audioContext.resume()` inside a click or play handler, never on page load. Read `audioContext.sampleRate`; never assume a rate.
- The monitor path always reaches `destination`. Per-band analysers are never connected to `destination` directly. If a browser does not pull data through an analyser without a path to `destination`, route it through a `GainNode` with `gain = 0`; the guide's verification note says to test Chrome, Firefox and Safari.
- Set filter parameters with `setTargetAtTime` (`FILTER_RAMP_SECONDS`) to avoid clicks. Clamp frequencies to the allowed range and below Nyquist.
- For `FILTER_ORDER` 4 the reference graph uses two `BiquadFilterNode`s in series per band and retunes both together.
- Use `getFloatTimeDomainData` for measurement, never the byte version. Analyser windows overlap between reads; they are not a continuous stream.
- Rebuilding the bank (band count or source change) disconnects the old nodes first.

## AudioWorklet from a Blob (Task P.3)
- The core is one self-contained function; serialize it with `Function.prototype.toString()` into the worklet source. It can see no outer variables, so everything arrives through `config`.
- The worklet posts Frames at `FRAME_RATE_HZ`; keep messages small and reuse buffers where possible.
- A worklet that is not connected toward `destination` may not be processed in every browser: route its output through a zero-gain node and test it.
- If AudioWorklet is unavailable or fails, fall back to the reference graph with a visible status message (guide Section 15); the parity test is skipped with a message.

## Canvas and render loop (Directive 7)
- Size with `devicePixelRatio`: `canvas.width = cssWidth * dpr`, then `ctx.scale(dpr, dpr)`; redo on a debounced `resize`.
- `requestAnimationFrame`; pause when `document.hidden`, resume on `visibilitychange`.
- Allocate typed arrays once. No object or array creation inside `draw()`.
- Draw from Frames only. Blend the band layers with additive compositing (`globalCompositeOperation = 'lighter'`) when the owner-approved render mode calls for blended parts; keep a switch for it. One color per band from `BAND_PALETTE`.
- Display gain and smoothing are visual and applied in the mapping layer; bands below `NORM_FLOOR` draw as a calm flat line.
- Glow (`shadowBlur`) is optional and disableable; respect `prefers-reduced-motion`; no flashing faster than 3 per second.

## UI and errors (guide Sections 13 and 15)
- Required controls and layout are in Section 13; do not add controls the guide does not list (OWNER).
- Every failure in the Section 15 matrix shows a short message in the status line. Never fail silently; never stop the render loop on an error.
- Insert file names and any user text with `textContent`, never `innerHTML`.
- The page must stay usable if the CDN styles fail.
