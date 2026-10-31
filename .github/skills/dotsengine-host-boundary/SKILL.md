---
name: dotsengine-host-boundary
description: "Use when a DotsEngine change touches the line between the portable engine (core and Frames) and a host adapter (browser audio input, Canvas rendering, bake and conformance exports, streams): adding or changing render modes, input sources, export formats, or anything a host must read from the engine. Keeps the engine host-neutral so new hosts (offline bake for animation tools, companion apps, game or engine plugins) are added as adapters, not rewrites. Not for building those hosts early."
---

# DotsEngine Host Boundary (portability)

Owner goal: the engine runs anywhere. The browser app is host number one, not the product. This skill keeps other hosts possible without building any of them early.

## Do not build early
No second host, no OSC or WebSocket sender before Task P.6, no native app, no plugin code, no stem separation. Do not abstract speculatively. Those are OWNER changes.

## Rules for every change
1. The core never calls the host. The host calls `process(...)` with audio blocks and reads Frames.
2. The Frame is the only interface. A new host needs a new input adapter and a new output adapter, never changes to the core.
3. Renderers read Frames only: levels, onsets, `wave`, `fc`, `global`. If a renderer would have to guess a value, the engine should expose it; adding a Frame field is an OWNER change.
4. View-only things (glow, trails, particles, colors, blending, camera, HUD) live in the renderer and no rule may depend on them. Their durations and shapes are renderer constants.
5. Every band's data is independent, so any output can map each separated part to anything: visuals, waves, 2D or 3D scenes, video. That mapping lives in the mapping layer and the output adapter, never in the core. Built-in controls for it (solo, mute, gain) are not required; add them only if the guide lists them.
6. Input leaves the browser as audio blocks (file, microphone, later others). A new source must produce the same blocks and the same `sampleRate` handling.
7. Timing follows audio time. Hosts with fixed ticks (20 per second, frame steps) read the latest Frame or interpolate by `t`.

## Capture models (guide Section 12)
A in-process stream (browser worklet, engine audio callbacks); B offline bake (file to JSON or CSV Frames, also the path for animation tools); C system loopback through a companion app and a protocol; D event metadata only (cannot deliver band analysis; never promise it). Verify a host's real audio API before committing to an adapter, and add one host at a time.

## Known gap
Phase 0 builds Frames from analyser nodes (`frameFromAnalysers()`); Task P.3 swaps the Frame source to the core running in an AudioWorklet. The renderer must not change when that swap happens. Check that no renderer code reads analysers directly.

## Reviewing
Use the "Host boundary and portability" checklist in `dotsengine-review-checklists`.
