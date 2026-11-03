## 8. Portable Engine Architecture

DotsEngine is four layers. Only layers 2 and 3 are the "engine" and must be portable.

```
 HOST                                                                   HOST
 ┌────────────────┐   audio blocks    ┌───────────────┐  Frames   ┌──────────────┐  Frames  ┌──────────────┐
 │ 1. INPUT       │ ────────────────► │ 2. CORE (DSP) │ ────────► │ 3. MAPPING   │ ───────► │ 4. OUTPUT    │
 │ adapter        │  Float32 blocks   │ pure, no I/O  │  60 Hz    │ smoothing,   │          │ adapter      │
 │ (host-specific)│  + sampleRate     │ deterministic │           │ normalization│          │ (host-spec.) │
 └────────────────┘                   └───────────────┘           └──────────────┘          └──────────────┘
  browser: AudioWorklet                 same code or                optional shared           browser: Canvas/WebGL
  file: decoded buffer                  ported line by line                                    bake: JSON/CSV/keyframes
  native: loopback / audio callback                                                            stream: WebSocket/OSC
```

**Rules**
1. The core never calls the host. The host calls the core with audio blocks and reads Frames.
2. The Frame (Section 9) is the **only** interface between the engine and any output. A new host needs a new input adapter and a new output adapter, never changes to the core.
3. Audio capture differs per host. See Section 12 for the capture models and which hosts they fit.
4. Timing is driven by audio time (sample count), not by any host clock. Hosts that tick slower than the Frame rate (for example a 20 ticks per second game loop) read the latest Frame or interpolate between two Frames using `t`. They must not poll the engine at tick rate.
5. The core must run with no network access.

### Addition: What an Output Can Be

An output is anything that consumes Frames: the built-in Canvas renderer, a waveform display, another 2D or 3D renderer, a video renderer or capture, an exported data file (Task P.4) that a separate tool turns into video. Each band's values are independent, so every separated part can drive its own visual, wave or object. Adding an output is an adapter, never a core change (Section 12).

