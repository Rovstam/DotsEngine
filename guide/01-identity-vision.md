## 1. Project Identity & Core Vision

**DotsEngine** is an isolated multi-band audio visualizer engine built to deliver content-aware, highly focused visual responses to sound. Unlike standard visualizers that pass a full frequency spectrum into a single visual buffer, DotsEngine splits incoming audio signals into distinct, bandpass-filtered audio paths. Each visual channel (or "dot stream / band line") operates on its own dedicated audio node topology.

### Core Architecture Principles

1. **Frequency Isolation:** Sounds in low-frequency bands (e.g., kick drum) must not bleed into mid- or high-frequency visual channels. Every channel runs its own `BiquadFilterNode` bandpass filter and independent `AnalyserNode`.

2. **Data-Driven Peak Allocation:** The engine dynamically analyzes audio tracks prior to playback to locate dominant spectral energy peaks ($f_c$) and automatically configures filter channels around those peaks.

3. **Zero-Build Single-File Portability:** All application logic (HTML5 Structure, Tailwind CSS styling, Web Audio API graph, and Canvas 2D render loop) resides inside a single standalone executable `.html` file. No build step is required. External runtime dependencies are limited to CDN assets (Tailwind CSS, Inter font).

### Addition: Principles for Source Discovery

Principles 1 and 2 above describe **Band mode** (the fallback). They remain true for it. Source Discovery adds:

4. **Discover, do not presume.** The engine does not start from a fixed instrument list. It finds the sound sources that actually recur in this song.
5. **Entities are data.** Every discovered source is a stable `entity` with an id and measurable features. Any output (2D, 3D, waves, video) may use it; none is built into the engine.
6. **Honest claims.** Say "sources" or "entities", never "every instrument". Labels are optional and carry a confidence.
7. **Deterministic and measurable.** Discovery is seeded and reproducible, and its quality is measured by the harness in Section 22, not judged by ear alone.

