# DotsEngine: AI Agent Architecture & Planning Guide

Welcome to **DotsEngine**, a portable engine that listens to a song, discovers the distinct sound sources inside it, and turns each one into data that any visual can use. Its first host is a single-file, browser-based Web Audio app. This document serves as the master specification, architecture diagram, operational context, and roadmap for autonomous AI agents and human contributors extending this system.

## Contents

- [0. Project Status, Goal & How to Read This Guide](#0-project-status-goal--how-to-read-this-guide)
- [1. Project Identity & Core Vision](#1-project-identity--core-vision)
- [2. Audio Pipeline & Technical Architecture](#2-audio-pipeline--technical-architecture)
- [3. Dynamic Spectral Peak Detection](#3-dynamic-spectral-peak-detection)
- [4. Technical Stack & Configuration Constants](#4-technical-stack--configuration-constants)
- [5. Development Directives & Rules for Agents](#5-development-directives--rules-for-agents)
- [6. Master Roadmap & Backlog for Autonomous Agents](#6-master-roadmap--backlog-for-autonomous-agents)
- [7. Quickstart for Autonomous Agents](#7-quickstart-for-autonomous-agents)
- [8. Portable Engine Architecture](#8-portable-engine-architecture)
- [9. Frame Contract (engine output)](#9-frame-contract-engine-output)
- [10. Core DSP Specification](#10-core-dsp-specification)
- [11. Mapping Layer (turns numbers into expression)](#11-mapping-layer-turns-numbers-into-expression)
- [12. Hosts and Capture Models](#12-hosts-and-capture-models)
- [13. UI Specification (browser adapter)](#13-ui-specification-browser-adapter)
- [14. Verification and Conformance Plan](#14-verification-and-conformance-plan)
- [15. Error Handling Matrix](#15-error-handling-matrix)
- [16. Code Organization Inside the Single File](#16-code-organization-inside-the-single-file)
- [17. Changelog](#17-changelog)
- [18. Hand-off Instructions for the Building AI](#18-hand-off-instructions-for-the-building-ai)
- [19. Source Discovery: Vision and Scope](#19-source-discovery-vision-and-scope)
- [20. Sources, Providers and the Entity Frame](#20-sources-providers-and-the-entity-frame)
- [21. Discovery Core Specification](#21-discovery-core-specification)
- [22. Evaluation Harness, Lab and Gates](#22-evaluation-harness-lab-and-gates)
- [23. Owner Decision Log](#23-owner-decision-log)

## 0. Project Status, Goal & How to Read This Guide

> **Status:** Task 0.1 is built in `dotsengine.html` (implemented, not run; awaiting owner test). Function names in this guide are planned names; the file uses its own, for example `buildGraph()`, `frameFromAnalysers()` and `draw()`.
>
> **Product goal (owner's decision):** DotsEngine is an **engine that can be ported anywhere**. The **browser app is the first host**, not the whole product. The product is a host-independent **analysis core** that turns audio into a stream of per-band numbers ("Frames"), plus thin **adapters** per host. Everything in this guide that is specific to the browser (Web Audio nodes, Canvas, Tailwind) belongs to the browser adapter, not the core.
>
> **Network AI:** not used. Gemini and any other network AI service are out of scope. A **future, LOW-priority** option is optional AI that runs **locally** on the owner's machine (no network). It must never be required: the engine always works fully without it, and with zero network access (CDN assets excepted, see Section 1, Principle 3). See Task 3.1.
>
> **What you do with the output (owner's goal):** The engine's job ends at the Frames. The owner takes whatever the separation produces and drives anything with it: visuals, waves, 2D or 3D scenes, or any output that can become video. Each band's data is independent, so any separated part can be mapped to anything. The built-in browser renderer is only the first example of such an output.
>
> **Pivot (owner's decision, current product direction):** DotsEngine's default mode is **Source Discovery**. It listens to the whole song, finds the distinct sound sources that recur in it (its "cast"), and gives each one a persistent identity, called an **entity**, with its own level, timbre, rhythm and activity over time. Each entity is data that any visual, wave, 2D or 3D scene, or video can use. The **Band mode** (fixed frequency bands, Sections 1 to 3 and 10) stays as a **fallback**. Details are in Sections 19 to 23. New work follows **Phase D** (Section 6). Tasks P.2 to P.6 and all of Phase 1 are **frozen** until the owner decides the order (Section 23).
>
> **What is promised and what is not:** The engine discovers and separates the sound sources it can find in a song. It does not guarantee to find every instrument: overlapping sounds, chords and reverb can merge or split sources. Names such as "guitar-like" are optional, carry a confidence, and are never required. Never describe the output as true instrument separation.
>
> **Reading order and precedence for Phase D work:** read Sections 19 to 23 after Section 18. For Source Discovery, Sections 19 to 23 rank with Sections 8 to 12 in the precedence order, and Directive 14 applies.
>

> **Reading order for the building AI:** Section 18 (hand-off instructions) first, then Sections 0 to 7 in order, then Sections 8 to 17. Read the entire file before writing code.
>
> **Precedence when text conflicts:** A revision note overrides the exact text it refers to. Otherwise, Directives (Section 5, including added ones) > Sections 8 to 12 (engine architecture) > Additions > original body text.
>
> **Revision policy:** Blocks labelled **Revision note** or **Addition** were added on top of the owner's original text. Original text was replaced only where the owner approved it (each case is logged in Section 17). Removal of anything else requires the owner's explicit authorization each time (Directive 5).
>
> **Revision note 0.1: Opening paragraph.** The first paragraph of this file describes the original browser-only scope ("client-side, zero-dependency Web Audio API visualization engine"). This Section 0 defines the current product goal and takes precedence. **Resolved with the owner's approval (2026-10-30):** the opening sentence now reads "Welcome to **DotsEngine**, a portable multi-band audio analysis engine whose first host is a single-file, browser-based Web Audio visualizer." The earlier proposed wording is superseded.

> **Revision note 0.2: Opening sentence, second change.** The pivot made the 2026-10-30 sentence ("a portable multi-band audio analysis engine whose first host is a single-file, browser-based Web Audio visualizer") describe only the fallback mode. It was replaced, with the owner's request to implement the new plan, by the sentence that now opens this file. Revision note 0.1 above keeps the earlier wordings.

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

## 2. Audio Pipeline & Technical Architecture

The core of DotsEngine is a parallel audio routing network designed using the browser Web Audio API.

```
                         ┌───► [ BiquadFilterNode 1 ] ──► [ AnalyserNode 1 ] ──► Canvas Channel 1
                         │     (Bandpass fc_1)            (size: Rev 2.2)
                         │
                         ├───► [ BiquadFilterNode 2 ] ──► [ AnalyserNode 2 ] ──► Canvas Channel 2
[ <audio> Element ]      │     (Bandpass fc_2)            (size: Rev 2.2)
        │                │
        ▼                ├───► [ BiquadFilterNode N ] ──► [ AnalyserNode N ] ──► Canvas Channel N
[ MediaElementSource ] ──┤     (Bandpass fc_N)            (size: Rev 2.2)
        │                │
        │                └───► [ Main AnalyserNode ] ──► [ AudioContext Destination ]
        │                      (FFT_SIZE 512)            (Physical Speakers Output)
        └─────────────────────────────────────────────┘

```

### Signal Path Breakdown

1. **Source Node (`mainSourceNode`):** Instantiated via `audioContext.createMediaElementSource(audioPlayer)`.

2. **Main Monitor Path:** Connects `mainSourceNode` to `mainAnalyserNode` ($FFT\_SIZE = 512$), which routes directly to `audioContext.destination`. This ensures clean audio output to the user's speakers and provides a broad spectrum for peak discovery.

3. **Isolated Bandpass Bank:**

   * Audio is routed in parallel into $N$ `BiquadFilterNode` instances (`type = 'bandpass'`).

   * Each filter is tuned to a center frequency $f_c$ with Quality Factor $Q$, where $\Delta f$ is the filter's -3 dB bandwidth in Hz:
     

     $$
     Q = \frac{f_c}{\Delta f}
     $$

   * Output from each filter routes **only** to its dedicated per-band `AnalyserNode` ($FFT\_SIZE = 256$).

   * **Crucial:** Per-band analysers are **never** connected to `audioContext.destination`, avoiding phase cancellation or filter artifacts in speaker output.

   * **Verification:** Some browsers may not pull data through analysers that have no path to `destination`. Test in Chrome, Firefox, and Safari. If a band analyser stays silent, route it through a zero-gain `GainNode` into `destination`. This keeps it active without audible output.

   * **CORS:** Remote audio sources must send CORS headers. Otherwise `createMediaElementSource` outputs silence.

### Addition: Role of the Web Audio Graph in This Guide

The Web Audio node graph above is the **browser reference graph**. It is built first (Task 0.1) because it works immediately. It is **not** portable: `BiquadFilterNode` and `AnalyserNode` do not exist outside browsers. In Phase P (Section 6) the same band splitting is re-implemented as plain code in the portable core (Section 10), and the node graph is kept as the **parity reference** that the core must match (Section 14). The monitor path to `audioContext.destination` is always kept, since it is how the user hears the track.

### Revision notes for Section 2

> **Revision note 2.1: Honest isolation claim.** Bandpass filters attenuate neighboring content, they do not eliminate it. Filters have skirts, and a kick drum has energy in several bands. "Must not bleed" means **measured leakage must meet the targets in Section 14** (`LEAKAGE_ADJ_DB` and `LEAKAGE_FAR_DB`), not that leakage is zero.
>
> **Revision note 2.2: Window length and trigger for waveform display.** Each band's `wave` (Section 9) spans $\text{WAVE\_PERIODS}/f_c$ seconds, about three cycles of the band center, with no fixed minimum, so high bands are not aliased and low bands show several cycles. The window starts at the latest rising zero crossing that leaves a full window after it (if none is found in the last two windows of audio, the newest window is used). The per-band analyser holds two windows, so it is sized to the smallest power of two at least $2 \cdot \text{sampleRate} \cdot \text{WAVE\_PERIODS} / f_c$, clamped to $[32,\ 32768]$. Time-domain data is not affected by `smoothingTimeConstant`; set it to $0$ anyway.
>
> **Revision note 2.3: Q definition.** For a biquad bandpass, $\Delta f$ is the $-3\text{ dB}$ bandwidth. The Web Audio `bandpass` and the portable core use the same transfer function (Section 10), which is why parity testing is possible.

### Addition: Web Audio Gotchas (these cause silent failures)

1. **One source per element:** `createMediaElementSource(audioPlayer)` may be called **only once** per `<audio>` element. Create it once and reuse it. A new track means changing `audioPlayer.src`, never creating a new source node.
2. **Local files:** Load user files with `URL.createObjectURL(file)`, and call `URL.revokeObjectURL` on the previous URL when a new file loads.
3. **Resume on user gesture:** Call `audioContext.resume()` inside the click or play handler (Directive 3).
4. **Sample rate:** Read `audioContext.sampleRate` (commonly 44100 or 48000). Never assume a value.
5. **Filter limits:** Clamp every center frequency to $[20,\ 0.45 \times f_{\text{sample}}]$. Change filter parameters with `setTargetAtTime` (time constant `FILTER_RAMP_SECONDS`) to avoid audible clicks.
6. **Quiet bandpass output:** Narrow filters remove most energy, so raw band waveforms look flat. Display gain is a **visual** step only (Directive 6).

## 3. Dynamic Spectral Peak Detection

Before or during playback, DotsEngine executes a short broad spectrum scan using the `mainAnalyserNode` to determine where energy is centered:

1. **Sampling:** Collects frequency bin data over an analysis window ($\tau = 3000\text{ ms}$). This window is superseded by Revision note 3.4 (`ANALYSIS_DURATION_MS`).

2. **Smoothing:** Applies a moving window average across bins:
   

   $$
   S[i] = \frac{1}{2k+1} \sum_{j=i-k}^{i+k} A[j]
   $$

   
   where $k = 2$ (5-bin window).

3. **Local Maxima Detection:** Identifies peaks where $S[i] > S[i-1]$ and $S[i] > S[i+1]$ above the thresholds in Revision note 3.3 (the noise floor $\epsilon = 10$ is superseded by `PEAK_FLOOR_DB` and `PEAK_REL_DB`).

4. **Bin-to-Hertz Conversion:** Converts bin index $i$ to center frequency $f_c$:
   

   $$
   f_c = i \times \frac{f_{\text{Nyquist}}}{N_{\text{bins}}} = i \times \frac{f_{\text{sample}} / 2}{\text{MAIN\_ANALYSER\_FFT\_SIZE} / 2}
   $$

5. **Re-tuning:** Reconfigures $N$ parallel `BiquadFilterNode` instances to these center frequencies.

### Revision notes for Section 3

> **Revision note 3.1: Scan resolution.** With $\text{FFT\_SIZE} = 512$ each bin is about $86\text{ Hz}$ wide at $44.1\text{ kHz}$, too coarse for bass. The peak scan must use $\text{CORE\_FFT\_SIZE} = 4096$ (about $10.8\text{ Hz}$ per bin), on a **separate** analyser or the core's own FFT.
>
> **Revision note 3.2: Simpler conversion.** Equivalent to step 4 for any FFT size $N$ (where $N$ is the size of the analyser or core that produced the spectrum):
>
> $$
> f_c = i \times \frac{f_{\text{sample}}}{N}
> $$
>
> **Revision note 3.3: Peak count rules.** Let $P$ be the number of accepted peaks and $N$ the band count.
> * Candidates are local maxima of the smoothed spectrum within $[\text{FMIN},\ \text{FMAX}]$.
> * Sort candidates by magnitude (strongest first). Accept a candidate only if it is at least `MIN_PEAK_SPACING_OCT` octaves away from every accepted peak, and above both `PEAK_FLOOR_DB` (absolute) and `PEAK_REL_DB` (relative to the strongest peak). Stop at $N$ accepted peaks.
> * If $P < N$: fill remaining bands from `DEFAULT_BAND_FREQS` (those not already within `MIN_PEAK_SPACING_OCT` of an accepted peak). If $P = 0$ (silence): use all defaults.
> * Sort final centers ascending.
>
> **Revision note 3.4: Live and streaming input.** A one-time 3-second scan needs audio in advance and does not suit live input (Task 1.2) or hosts that stream audio. The core therefore maintains a **rolling** magnitude spectrum (exponential average with time constant `ANALYSIS_DURATION_MS`) and re-allocates bands no more often than every `REALLOC_INTERVAL_MS`, with hysteresis (a band moves only if its new center differs by more than `REALLOC_HYSTERESIS_OCT`) and smooth coefficient changes. See Section 10.
>
> **Revision note 3.5: Known limitation.** A short window at the start of a track may not represent the whole track. The rolling estimate and the optional offline full-track scan (Task P.4) address this.

## 4. Technical Stack & Configuration Constants

| Parameter | Value | Description | 
| ----- | ----- | ----- | 
| **Frameworks** | Tailwind CSS (CDN), Inter Font | CDN-loaded styling and typography; no build step | 
| **Audio API** | Web Audio API (`AudioContext`, `BiquadFilterNode`) | Native high-performance audio processing | 
| **Render Engine** | HTML5 Canvas 2D Context (WebGL only for 3D modes) | High-frame-rate oscilloscope line renderer | 
| `TARGET_NUM_BANDS` | `5` | Default number of frequency isolation bands |
| `MIN_BANDS` | `2` | Lower bound for band count |
| `MAX_BANDS` | `10` | Upper bound for band count | 
| `ANALYSIS_DURATION_MS` | `3000` | Audio sampling window for peak discovery | 
| `FFT_SIZE` | `256` (superseded) | Not used for per-band analysers since Revision note 2.2, which sizes each band's analyser from its center frequency |
| `MAIN_ANALYSER_FFT_SIZE` | `512` | Broad spectrum FFT size for overall track scan | 

### Addition: Engine Constants

All constants live in one constants block (Directive 9). Values are defaults and tunable.

| Parameter | Value | Description |
| ----- | ----- | ----- |
| `FRAME_RATE_HZ` | `60` | Rate at which the core emits Frames (Section 9) |
| `WAVE_POINTS` | `64` | Samples in each band's `wave` snippet |
| `WAVE_PERIODS` | `3` | Wave window per band, in cycles: $\text{WAVE\_PERIODS}/f_c$ seconds, starting at a rising zero crossing (Section 9, Revision note 2.2) |
| `WAVE_MIN_MS` | `20` | Not used since Revision note 2.2 (no fixed minimum window). Kept for now; `[REMOVAL CANDIDATE]` |
| `RIBBON_COL_PX` | `3` | Horizontal pixels per column of the envelope ribbon display mode (Section 13) |
| `CORE_FFT_SIZE` | `4096` | FFT size for the core's spectrum estimate (power of two) |
| `CORE_HOP` | `1024` | Samples between spectrum updates |
| `FMIN` / `FMAX` | `20` / `min(16000, 0.45 * sampleRate)` | Allowed range for band centers (Hz) |
| `DEFAULT_BAND_FREQS` | `[60, 250, 1000, 4000, 12000]` | Fallback centers for $N = 5$; for other $N$, use log-spaced values over $[\text{FMIN}, \text{FMAX}]$ |
| `MIN_PEAK_SPACING_OCT` | `1/3` | Minimum octave distance between accepted peaks |
| `PEAK_FLOOR_DB` / `PEAK_REL_DB` | `-90` / `-40` | Absolute and relative peak thresholds (dBFS, dB) |
| `REALLOC_INTERVAL_MS` | `1000` | Minimum time between band re-allocations |
| `REALLOC_HYSTERESIS_OCT` | `1/6` | Minimum center change that triggers a retune |
| `FILTER_RAMP_SECONDS` | `0.05` | Retune smoothing time |
| `Q_MIN` / `Q_MAX` | `1` / `15` | Clamp range for filter $Q$ |
| `FILTER_ORDER` | `4` | `4` = two cascaded biquads per band (default, needed for the leakage targets, Revision note 14.1). `2` = one biquad per band (cheaper, fails the adjacent target at default settings) |
| `ENV_TAU_MIN_MS` / `ENV_TAU_PERIODS` | `10` / `4` | Envelope time constant, in seconds: $\tau_{\text{env}} = \max(\text{ENV\_TAU\_MIN\_MS}/1000,\ \text{ENV\_TAU\_PERIODS}/f_c)$ |
| `DB_RANGE` | `50` | Level mapping range in dB (Section 9) |
| `RMS_EPS` | `1e-9` | Floor applied to `rms` before the logarithm, so silence maps to level 0 instead of an undefined value |
| `ONSET_RATIO` / `ONSET_SLOW_TAU_MS` / `ONSET_REFRACTORY_MS` | `1.5` / `200` / `80` | Onset detection parameters |
| `ONSET_PULSE_MS` | `80` | Decay time constant of the onset pulse (Section 11) |
| `ATTACK_MS` / `RELEASE_MS` | `5` / `120` | Default mapping-layer smoothing (Section 11) |
| `PEAK_RELEASE_MS` | `3000` | Release time of the display peak follower (Section 11): fast attack (`ATTACK_MS`), slow release |
| `MAX_FRAME_DT_S` | `0.1` | Upper clamp on the audio time between two Frames used by the smoothing (Section 11), in seconds |
| `NORM_FLOOR` | `0.02` | Below this normalized level a band is treated as silent (no auto-gain) |
| `DISPLAY_GAIN_MAX` | `20` | Upper limit of visual auto-gain |
| `LEAKAGE_ADJ_DB` / `LEAKAGE_FAR_DB` | `12` / `24` | Required attenuation at adjacent / two-bands-away centers (Section 14) |
| `LATENCY_TARGET_MS` | `30` | Maximum audio-to-Frame latency in the browser, excluding output device latency |
| `BAND_PALETTE` | Fixed default list | One color per band, length at least `MAX_BANDS` (used by renderers, Directive 7) |

## 5. Development Directives & Rules for Agents

When generating, modifying, or refactoring code within DotsEngine, agents **must** comply with the following instructions:

1. **Single-File Integrity:** Do NOT create external `.js` or `.css` files. All Tailwind configurations, inline scripts, canvas shaders/render loops, and HTML markup MUST stay inside one single `.html` document.

> **Revision note 5.1: Page and engine split (owner request, 2026-10-31).** The owner asked that the HTML hold only the page. The Cast build is `dotsengine_2.html` (markup, CSS and two script tags). Its code is in `dotsengine-engine.js` (the discovery core, pure, no browser API) and `dotsengine-app.js` (the browser adapter). These two `.js` files are an owner-authorized exception to Directive 1. The Phase 0 band build `dotsengine.html` is kept unchanged as the fallback reference and remains a single file.

2. **LaTeX Mathematical Formats:** All mathematical formulas in documentation or explanations must use LaTeX notation ($f_c$, $Q$, $\text{FFT\_SIZE}$).

> **Clarification for agents (owner preference):** LaTeX is a plain-text markup for math. Wrapping a formula in dollar signs and backslashes tells a renderer to typeset it as an equation. Keep LaTeX inside this file, where it is rendered and read by code-writing agents. Replies to the owner in chat must use plain text with no LaTeX, no dollar signs, and no Unicode math symbols, for example Q_min = 1 or 2^32. Copying rendered math into chat produces garbled text, so do not paste LaTeX source into chat.

3. **Browser Audio Policy Handling:** `AudioContext` instances start in a `'suspended'` state in modern browsers. Always attach `audioContext.resume()` handlers to direct user input events (`click`, `play`).

### Addition: Further Directives

4. **Core Purity (portability rule):** The code inside the `CORE` section (Section 16) must use **only** typed arrays, plain numbers, loops and `Math`. It must not reference `window`, `document`, `AudioContext`, `Date`, `performance`, `fetch`, closures over outer variables, or any browser API. Time comes from a sample counter, never a clock. Buffers are allocated once at initialization. No recursion. The core must be callable as `process(blockL, blockR)` with `Float32Array` inputs and must produce identical results in any environment. Everything host-specific lives in adapters.

5. **No Deletion on Your Own Judgment (owner rule):** Do not delete, overwrite, or remove any file, folder, function, feature, comment, section of this guide, or user content on your own judgment, even if it seems obsolete or harmful. Do not stop the work to ask either: **comment it out** as a HOLD block (Directive 13) so nothing is lost, report it, and let the Reviewer investigate. Removing anything for real, including a commented-out block, requires the owner's explicit authorization in the current request, naming exactly what is removed; approval for one removal never covers another. Prefer additive changes. If a build would replace an existing file, save the new build under a new name (for example `dotsengine_2.html`). In this guide the building AI edits only the checkboxes in Section 6, the changelog in Section 17 and the Section 0 status line. Mechanical fixes (typos, numbering, unit consistency, broken links) are planned by the Reviewer and may be applied by the Implementer. Semantic changes (numbers, behavior, contract, directives) need the owner.

6. **Display Gain Is Visual Only:** Adaptive normalization for drawing is applied in the renderer or mapping layer, never in the core's output and never in the audio path. Bands below `NORM_FLOOR` are drawn as a calm flat line, not amplified noise. Raw core output stays untouched for testing.

7. **Canvas Hygiene:** Size the canvas with `devicePixelRatio` (`canvas.width = cssWidth * dpr`, then `ctx.scale(dpr, dpr)`) and re-run on a debounced `resize`. Use `requestAnimationFrame`. Pause the loop when `document.hidden` is true. Allocate typed arrays once, never inside `draw()`. Draw on a dark background, one color per band from `BAND_PALETTE` (Section 4). Optional glow can be disabled for performance.

8. **Visible Errors:** Every failure in Section 15 shows a short human-readable message in the status area. Never fail silently. Errors must not stop the render loop.

9. **Constants and Structure:** All tunable values live in one constants block. Follow the code order in Section 16.

10. **Report Honestly:** When finished, report which acceptance criteria passed and failed, with specifics. Never claim a test passed without running it. If something could not be tested, say so.

11. **Cleanup on Rebuild:** When the band count or source changes, disconnect old audio nodes before creating new ones (this concerns the app's own nodes, not user files).

12. **All Core Constants Pass Through `config`:** The core is serialized into the AudioWorklet and may be copied to other projects, so it can see **no outer variables** (Directive 4). Every tunable value the core uses (for example `FRAME_RATE_HZ`, `WAVE_POINTS`, `WAVE_PERIODS` (`WAVE_MIN_MS` is not used since Revision note 2.2), `CORE_FFT_SIZE`, `CORE_HOP`, `FMIN`, `FMAX`, `DEFAULT_BAND_FREQS`, `MIN_PEAK_SPACING_OCT`, `PEAK_FLOOR_DB`, `PEAK_REL_DB`, `REALLOC_INTERVAL_MS`, `REALLOC_HYSTERESIS_OCT`, `FILTER_RAMP_SECONDS`, `Q_MIN`, `Q_MAX`, `FILTER_ORDER`, `ENV_TAU_MIN_MS`, `ENV_TAU_PERIODS`, `DB_RANGE`, `RMS_EPS`, `ONSET_RATIO`, `ONSET_SLOW_TAU_MS`, `ONSET_REFRACTORY_MS`, `ANALYSIS_DURATION_MS`, `TARGET_NUM_BANDS`) must arrive **only** through the `config` argument of `create(sampleRate, config)`. `config` must be plain, JSON-serializable data. The conformance export (Task P.5) must include the exact `config` used, so a port can reproduce the run.

13. **Review Loop, Holds and Delicate Findings (owner rule):**
    * The **Reviewer plans.** It reads the code and the guide, finds problems, and writes the plan. It never edits.
    * The **Implementer implements only what a Reviewer plan lists** (or an exact, small change the owner names). It adds nothing on its own judgment.
    * If something **new or unexpected** appears (for example, something that seems to need deleting, or a problem outside the plan), the Implementer does not decide it. When the thing can be disabled safely, it **comments it out** with a HOLD marker (`// [HOLD H-001] reason`, closed by `// [/HOLD H-001]`; `<!-- ... -->` in HTML and `/* ... */` in CSS) so the page still loads and nothing is lost. If it cannot be commented out safely (live code depends on it), it leaves it untouched and records it as a NEW item. Either way it finishes the rest of the plan and hands the HOLD and NEW items back to the Reviewer.
    * The Reviewer investigates each HOLD and NEW item (grep `[HOLD` to find them) and plans the next step: restore, keep disabled, fix, or list as `[REMOVAL CANDIDATE]`. Then the Implementer runs again. Repeat until no HOLD or NEW item remains open. If the same item is still open after 3 rounds, stop and put it in the owner report.
    * Commented-out blocks are removed only with the owner's explicit authorization (Directive 5).
    * **Very delicate findings** stop the loop for that area: leave it untouched and say `Suggest running the Purger agent: <one-line reason>`. Delicate means: a key, token or personal data in the code; code that sends data anywhere or any network call (the engine is offline); unexplained or suspicious code; corrupted, duplicated or conflicting files or git state; the guide and the code disagreeing in a way that suggests lost work; anything that would need a destructive command.
    * Decisions that belong to the owner (OWNER items: Frame contract or DSP-number changes, audio topology, new features, restructuring, removals) are collected in the report. Nobody stops the loop to ask.

14. **Source Discovery Rules (owner rule):**
    * Never claim to find or separate every instrument. Say "sources" or "entities".
    * Labels are optional, always carry a confidence, and are shown only when the owner-set threshold is met. The engine works fully without labels.
    * The discovery core is deterministic (seeded) and obeys Directives 4 and 12. Every discovery constant from Section 21 passes through `config`.
    * No ML model, model file, network call or third-party library enters the core or the app. External separators (stem separators, text-queried separators such as AudioSep) are **offline judges or providers**: the app only imports their output as audio files plus a manifest (Section 20). Agents never download models or install tools.
    * Every change to the discovery algorithm or its default numbers is logged in Section 17 with the Gate A metrics before and after (Section 22).
    * Do not tune constants by listening alone. Use the harness numbers.

## 6. Master Roadmap & Backlog for Autonomous Agents

Agents taking on feature developments should select from these prioritized modules:

### Phase 0: Baseline MVP (do this first)

- [ ] **Task 0.1: Single-file baseline**
  * *Objective:* Build the one `.html` file implementing Sections 2 to 4 with the **Web Audio reference graph**: file loading, playback, the bandpass bank, per-band analysers, and the oscilloscope renderer.
  * *Audio input:* File picker plus drag-and-drop for local audio files.
  * *Frame-based rendering (important):* The renderer must draw **only from Frame objects** (Section 9), never directly from `AnalyserNode`s. In this task a function `frameFromAnalysers()` builds each Frame from the analyser data. In Task P.3 the Frame source changes to the portable core, with no change to the renderer.
  * *Acceptance criteria:*
    1. Loading a local MP3 and pressing play produces sound with no console errors.
    2. $N = 5$ separate lines are visible and respond to different frequency content.
    3. `audioContext.resume()` is triggered by user input.
    4. Peak detection (Revision notes 3.1 to 3.3) runs, filters retune smoothly, and the default-frequency fallback works.
    5. Everything lives in one `.html` file.
    6. The renderer reads only Frames, and the Frame fields match Section 9.
    7. The isolation self-test (Section 14) exists and reports measured leakage in dB for every band.
    8. The UI contains every required control in Section 13 and works at desktop and phone widths.
    9. Each failure case in Section 15 shows a visible message.
    10. The code follows the section order in Section 16, and the changelog (Section 17) has an entry.

### Phase P: Portable Engine (before Phase 1)

Phase P turns the baseline into an engine. Do Tasks P.1 to P.3 **before** Phase 1, because Phase 1 DSP logic (for example Task 1.1) belongs in the core.

- [ ] **Task P.1: Frame contract and mapping layer**
  * *Objective:* Implement the Frame structure (Section 9) and the mapping layer (Section 11) as separate code sections, used by the baseline renderer.

- [ ] **Task P.2: Portable core**
  * *Objective:* Implement Section 10 as pure code that follows Directive 4: biquad bank, envelope followers, onset detector, wave snippets, rolling spectrum, band allocation. Add the **parity test** (Section 14): the core and the Web Audio reference graph must agree within tolerance on the reference signals.

- [ ] **Task P.3: AudioWorklet input adapter**
  * *Objective:* Run the core on live audio in the browser through an `AudioWorkletNode`. Create the worklet from a `Blob` URL so the file stays single-file. The core source is defined once as a self-contained function and serialized with `Function.prototype.toString()` into the worklet code, which Directive 4 makes possible. The worklet posts Frames at `FRAME_RATE_HZ`. The monitor path to the speakers is unchanged. Keep the Web Audio reference graph available behind a developer toggle for parity testing.

- [ ] **Task P.4: Offline bake (host-independent export)**
  * *Objective:* "Export bake" button: decode a loaded audio file, run the core faster than real time (no playback), and download Frames at a fixed rate as JSON Lines and as CSV (one column per band level). This is the portability path for hosts that cannot capture live audio (Section 12). Optionally run a full-track spectrum scan first for better band allocation.

- [ ] **Task P.5: Conformance export**
  * *Objective:* "Export conformance data" button that generates the reference signals from Section 14 and downloads their expected core output as JSON, so a port to another language can be verified against it.

- [ ] **Task P.6: Live data stream adapter (optional)**
  * *Objective:* Optional WebSocket sender that streams Frames as JSON to a user-entered `ws://` address (default off). Browsers cannot send UDP or OSC directly, so a small external relay would be needed for OSC hosts. Document this limitation in the UI help text.

### Definition of Done (applies to every task)

* Works with a local audio file in current Chrome, Firefox and Safari.
* About $60\text{ fps}$ rendering at the maximum band count on a typical laptop.
* No console errors, and still a single `.html` file.
* Directives 1 to 11 respected.
* The checkbox in Section 6 is ticked and a changelog entry is added.

### Phase D: Source Discovery (current priority after Task 0.1)

> Tasks P.2 to P.6 and all of Phase 1 are **frozen** until the owner decides the order (Section 23). Task P.1 (Frame contract and mapping layer) stays valid. The Reviewer plans every Phase D task before the Implementer builds it.

- [x] **Task D.0: Record the pivot**
  * *Objective:* Product direction, honest scope, provider model, evaluation gates and owner decisions are recorded in Sections 0, 1, 5, 19 to 23. Done by this guide update.

- [ ] **Task D.1: Lab file and evaluation harness**
  * *Objective:* Build `dotsengine_lab.html` (Section 22): the synthetic instrument library, mixtures M1 to M4, the metrics, and a results table with JSON export. Build the harness **before** the algorithm.
  * *Acceptance criteria:* (1) M1 to M4 render deterministically (same output on every run). (2) The metrics of Section 22.3 compute for any `SourceSet`, tested first with ground-truth sources (expected: perfect scores). (3) A deliberately wrong `SourceSet` (shuffled sources) scores poorly. (4) No network, no external files.

- [ ] **Task D.2: Discovery core v1**
  * *Objective:* Implement Section 21 as pure code (Directives 4, 12, 14), first in the Lab, then copied unchanged into the CORE section of the app after Gate A passes.
  * *Acceptance criteria:* (1) Gate A (Section 22.4) reported per mixture with all metrics. (2) Two runs with the same `config` and seed give identical output. (3) The core contains no browser API. (4) Each tuning iteration is logged in Section 17.

- [ ] **Task D.3: Entity Frame and source providers**
  * *Objective:* Section 20: the entity Frame, `SourceSet`, timeline lookup `frameAt(t)`, and the file-and-manifest provider (covers stems and the output of external tools).
  * *Acceptance criteria:* (1) Loading 4 to 6 audio files plus a manifest creates named entities. (2) `frameAt(t)` is deterministic and monotonic in `t`. (3) Seeking and pausing keep entities in sync with the mix within one Frame.

- [ ] **Task D.4: Analysis pass in the app**
  * *Objective:* Browser adapter: resample the song to `DISC_SR`, run the discovery core in work-unit steps (worker created from a Blob, or a yielded main-thread loop), show progress and a cancel button, apply Section 22.7 errors, then play the mix while entities follow the timeline.
  * *Acceptance criteria:* (1) The UI stays responsive during analysis (no frame gap above 100 ms). (2) Cancel works at any time. (3) A 4-minute song finishes within the owner's time budget (Section 22.4).

- [ ] **Task D.5: "The Cast" renderer**
  * *Objective:* Section 19.3. A mode switch Cast / Bands. Draws from Frames only.
  * *Acceptance criteria:* (1) On M3, each entity appears within $0.5\text{ s}$ of its true entry. (2) Labels appear only when provided with a confidence. (3) Band mode still works unchanged.

- [ ] **Task D.6 (research, optional): Vocabulary sweep**
  * *Objective:* Section 22.6. Decide whether a text-queried separator is worth a provider. Out of the core path.

- [ ] **Task D.7 (future, LOW priority): Local naming layer**
  * *Objective:* Optional labels for entities from a model that runs on the owner's machine, outside the core. Never required. Not started before Gate B passes and the owner asks.

### Phase 1: Engine Core & Audio Processing

- [ ] **Task 1.1: Automatic Dynamic** $Q$ **Bandwidth Tuning**

  * *Objective:* Compute filter quality factor $Q$ dynamically from adjacent peak spacing. Spacing $s_i$ sets the target bandwidth $\Delta f_i$, scaled by an overlap factor $\beta$ (default $0.5$, tunable):
    

    $$
    s_i = f_{c, i+1} - f_{c, i}, \quad \Delta f_i = \beta \cdot s_i, \quad Q_i = \frac{f_{c,i}}{\Delta f_i}
    $$

- [ ] **Task 1.2: Real-Time Microphone Input Stream**

  * *Objective:* Add toggle for `navigator.mediaDevices.getUserMedia({ audio: true })` to process live microphone inputs through the bandpass filter graph.

  * *Routing:* Mic input must not reach `audioContext.destination` by default, to prevent feedback. Mic mode either bypasses the monitor path or requires headphones.

- [ ] **Task 1.3: Dynamic Band Count Slider**

  * *Objective:* Allow users to adjust channel count $N \in [2, 10]$ in real-time with automatic node reconstruction.

> **Revision note 1.1: Robust $Q$.** Compute $Q_i$ from the formula above, then clamp:
>
> $$
> Q_i \leftarrow \min\left(Q_{\max},\ \max\left(Q_{\min},\ Q_i\right)\right)
> $$
>
> The last band has no next peak, so it **reuses the previous band's $Q$**. Implement this in the core (Section 10), not only in the node graph.
>
> **Revision note 1.2: Microphone.** Handle denied permission (Section 15) and never route mic input to the speakers by default. In mic mode the core receives audio through a `MediaStreamAudioSourceNode` into the worklet.
>
> **Revision note 1.3: Band count changes.** Changing $N$ rebuilds the filter bank (Directive 11) and re-runs band allocation (Revision note 3.3).

### Phase 2: Canvas Rendering & Shader Extensions

- [ ] **Task 2.1: Multi-Mode Render Engine**

  * *Objective:* Introduce visual mode selector:

    1. *Oscilloscope Lines* (Baseline)

    2. *Circular Dynamic Radial Ring*

    3. *Dot-Matrix Particle Burst* (Particles emitted when channel energy exceeds threshold)

    4. *3D Waveform Mesh* (WebGL; separate render path from the Canvas 2D modes)

- [ ] **Task 2.2: Transient Smoothing (Section 11 only)**

  * *Objective:* Smooth sudden transients with the attack/release stage of the mapping layer (Section 11, `ATTACK_MS` and `RELEASE_MS`). There is no separate LERP stage (Revision note 2.6).
    

> **Revision note 2.4: Where smoothing lives.** Task 2.2 smoothing belongs in the **mapping layer** (Section 11) so that every host gets it, and it is applied only to values used for display, never to the core's raw output or to test data.
>
> **Revision note 2.5: Renderers are adapters.** Every render mode in Task 2.1 consumes Frames only. The WebGL mode must fall back to a Canvas 2D mode if WebGL is unavailable.
>
> **Revision note 2.6: Smoothing is applied once.** Section 11 (attack/release) is the only smoothing stage in the mapping layer. Task 2.2 is met by setting Section 11's parameters, not by adding a second LERP. Do not chain both, because the lag would stack.

### Phase 3: Advanced AI Capabilities

> **Future, LOW priority, local only.** Nothing in this phase uses a network. Do not start it before Phase P and Phase 1 are done and the owner asks.

- [ ] **Task 3.1: Local Canvas Effects (optional local AI later)**

  * *Objective:* Audio-driven canvas effects (blend modes, glow intensity, hue) computed **locally** from Frame data such as loudness, spectral centroid and onset density, using plain rules. Later, an optional AI that runs on the owner's machine (no network) may suggest the same parameters. The engine must work fully without it.

### Phase 4: Persistence & Exporting

- [ ] **Task 4.1: Custom Preset Storage**

  * *Objective:* Save/load custom EQ curves, channel definitions, and color themes in `localStorage`.

- [ ] **Task 4.2: Canvas Video Recorder**

  * *Objective:* Capture the canvas with `canvas.captureStream()` and record with `MediaRecorder` to WebM. Recorded audio must come from a `MediaStreamAudioDestinationNode` tapped from the graph, not from the speaker output.

## 7. Quickstart for Autonomous Agents

To start working on DotsEngine:

1. Locate the single visualizer file in the workspace.

2. Review the audio node graph setup inside `initAudioContext()` and `setupBandFiltersAndAnalysers()`.

3. Check the `draw()` loop for canvas rendering.

4. Pick a task from **Section 6: Master Roadmap** and implement changes while keeping the code completely contained within the single `.html` structure.

> **Revision note 7: Starting point.** If no visualizer file exists, start with **Task 0.1** instead of looking for one. Then continue with Phase P.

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

## 9. Frame Contract (engine output)

The core emits one Frame every $1/\text{FRAME\_RATE\_HZ}$ seconds of **audio time**. A Frame is plain data, so it can be serialized as JSON, CSV, OSC messages or shared memory. The example below is illustrative: its `//` comments are annotations, not valid JSON.

```
{
  "t": 12.3456,                  // audio time in seconds since the start of the stream
  "sr": 48000,                   // sample rate in Hz
  "analysis": "default",         // "default" before bands are tuned, "tuned" after
  "global": {
    "rms": 0.21,                 // full-band RMS (linear, 0..1)
    "centroid": 1840.0           // spectral centroid in Hz (from the core FFT)
  },
  "bands": [
    {
      "fc": 60.0,                // center frequency, Hz
      "q": 1.0,                  // quality factor
      "rms": 0.083,              // band RMS, linear amplitude (envelope follower output)
      "level": 0.57,             // 0..1, from rms: clamp((20*log10(max(rms, RMS_EPS)) + DB_RANGE) / DB_RANGE, 0, 1)
      "onset": 0,                // 1 on the Frame where an onset is detected, else 0
      "wave": [ ... ]            // WAVE_POINTS samples in -1..1 (band-limited signal, raw scale,
                                 // not display-normalized), spanning $\text{WAVE\_PERIODS}/f_c$ seconds, starting at a rising zero crossing
    }
  ]
}
```

**Rules:** `bands` is sorted by ascending `fc`. `level` is deterministic and unsmoothed (smoothing is the mapping layer's job). `wave` is optional for bake exports (to save space) but required for live rendering. Field names and meanings must not change without owner approval, because ports depend on them.

### Addition: Entities (Source Discovery)

In **Cast mode** a Frame also carries `entities[]` (Section 20.3). `bands[]` keeps its meaning and is used in Band mode. A Frame states which one drives the display with the field `mode`.

## 10. Core DSP Specification

The core is specified algorithmically so it can be re-implemented in any language. All arithmetic is double precision unless a port documents otherwise.

**10.1 Band-pass biquad.** For center frequency $f_c$, quality factor $Q$ and sample rate $f_s$:

$$
\omega_0 = \frac{2\pi f_c}{f_s}, \qquad \alpha = \frac{\sin\omega_0}{2Q}
$$

$$
b_0 = \frac{\alpha}{1+\alpha},\quad b_1 = 0,\quad b_2 = \frac{-\alpha}{1+\alpha},\quad a_1 = \frac{-2\cos\omega_0}{1+\alpha},\quad a_2 = \frac{1-\alpha}{1+\alpha}
$$

This is the same transfer function as the Web Audio `bandpass` filter. Process each sample with the **transposed direct form II**:

$$
y = b_0 x + z_1,\qquad z_1 \leftarrow b_1 x - a_1 y + z_2,\qquad z_2 \leftarrow b_2 x - a_2 y
$$

With `FILTER_ORDER = 4`, cascade two identical biquads (output of the first feeds the second).

> **Revision note 10.1: Order-4 consequences.** At `FILTER_ORDER = 4`, the band response is the square of the single-biquad magnitude response. For two identical stages at $Q = 1$, the effective $Q$ of the cascade is about $1.55$, so the combined band is narrower than one biquad. Expected leakage at the default layout (worst pair, Revision note 14.1) is about $22\text{ dB}$ adjacent and $47\text{ dB}$ two bands away. Consequences: (1) the Web Audio reference graph must also use two `BiquadFilterNode`s in series, or the parity test compares different filters; (2) on retune, both stages take the same new coefficients at the same time, so the cascade never mixes old and new values (Section 10.2).

**10.2 Retuning.** When a band's $f_c$ or $Q$ changes, move the coefficients toward the new values over `FILTER_RAMP_SECONDS` (linear interpolation of $b_0$, $b_2$, $a_1$, $a_2$ per block; for a bandpass $b_2 = -b_0$, so both must move), keeping the filter state $z_1, z_2$. Never reset state mid-stream. The Web Audio reference uses `setTargetAtTime` (Gotcha 5), which differs from this ramp. The parity test runs with fixed band settings, so this difference does not affect it.

**10.3 Envelope follower (band RMS).** For each band, with the filtered sample $y$:

$$
m[n] = m[n-1] + \kappa\,(y[n]^2 - m[n-1]),\qquad \kappa = 1 - e^{-1/(f_s\,\tau_{\text{env}})},\qquad \text{rms} = \sqrt{m[n]}
$$

where $\tau_{\text{env}} = \max(\text{ENV\_TAU\_MIN\_MS}/1000,\ \text{ENV\_TAU\_PERIODS}/f_c)$ seconds, so low bands average over several periods. Read `rms` at each Frame time.

**10.4 Onset detection.** Keep a slow follower of `rms` with time constant `ONSET_SLOW_TAU_MS`. Emit `onset = 1` when $\text{rms} > \text{ONSET\_RATIO} \times \text{slow}$ and the band's last onset was more than `ONSET_REFRACTORY_MS` ago (measured in audio time).

**10.5 Wave snippet.** Keep a ring buffer per band of the filtered samples, long enough for two wave windows (the trigger looks back at most one window). At each Frame, let $W = \text{round}(f_s \cdot \text{WAVE\_PERIODS} / f_c)$ samples. Search backwards from the start index $n - W$ down to $n - 2W$ for the latest rising zero crossing ($x[s-1] < 0 \le x[s]$) and start the window there; if none is found, start at $n - W$. Resample the $W$ samples to `WAVE_POINTS` points by Catmull-Rom cubic interpolation, clamping indices at the buffer edges. The browser adapter applies the same rule to its analyser window (Revision note 2.2).

**10.6 Rolling spectrum and allocation.**
1. Maintain a mono mix ring buffer. Every `CORE_HOP` samples, compute a magnitude spectrum with a Hann window of `CORE_FFT_SIZE` using a radix-2 FFT implemented in the core (no library).
2. Update an exponentially averaged spectrum with time constant `ANALYSIS_DURATION_MS`.
3. At most every `REALLOC_INTERVAL_MS`, run the selection rules of Revision note 3.3 on the smoothed spectrum (moving average, $k = 2$) to get target centers.
4. Compute $Q_i$ from the target centers (Task 1.1 plus Revision note 1.1). Apply a retune (10.2) only to bands whose center moves by more than `REALLOC_HYSTERESIS_OCT`.
5. Until the first allocation completes, use `DEFAULT_BAND_FREQS` and set `analysis = "default"`.
6. `global.centroid` is $\sum_k f_k |X_k| / \sum_k |X_k|$ over the smoothed spectrum.

**10.7 API (language-neutral).**
* `create(sampleRate, config) -> engine`
* `engine.process(left, right_or_null)`: consumes one block (typically 128 samples; any length must work) and advances audio time by the block length.
* `engine.nextFrame() -> Frame | null`: returns a Frame whenever a Frame time has been reached (call repeatedly until `null`).
* `engine.setBandCount(n)`, `engine.reset()`.

> **Revision note 10.2: `config` argument.** `create(sampleRate, config)` receives every constant the core uses (Directive 12). The core has no defaults hidden inside its own code: the host (or a shared `defaultConfig()` helper outside the CORE section) supplies them. For `FMAX`, the host computes $\min(16000,\ 0.45 \times \text{sampleRate})$ and passes the number.

**10.8 Porting rules.** Ports must reproduce 10.1 to 10.6. Floating-point differences are acceptable within the conformance tolerances (Section 14). Ports may add host optimizations (SIMD, fixed point) only if conformance still passes.

## 11. Mapping Layer (turns numbers into expression)

The core says **how much energy** is in each band. The mapping layer decides **how that moves things**. It is deliberately separate, host-independent, and tunable.

**Defaults (per band, evaluated per Frame, with $\Delta t$ = audio time since the previous Frame, from the audio clock, clamped to `MAX_FRAME_DT_S`; $\Delta t = 0$ on the first Frame and after a tab switch, so no smoothing step runs):**

1. **Attack/release smoothing** on `level` $x$ to produce $y$:

$$
y \leftarrow y + \alpha\,(x - y),\qquad \alpha = 1 - e^{-\Delta t/\tau},\quad \tau = \begin{cases} \text{ATTACK\_MS}/1000 & x > y \\ \text{RELEASE\_MS}/1000 & x \le y \end{cases}
$$

2. **Normalization (display only).** Two gains are applied after step 1. Neither changes the Frame or the audio path. (a) Per band, for the triggered scope: a peak follower of $y$ with attack `ATTACK_MS` and release `PEAK_RELEASE_MS`; output $y / \max(\text{peak},\ \text{NORM\_FLOOR})$, clamped to $[0, 1]$, gain limited to `DISPLAY_GAIN_MAX`. (b) Shared, for the envelope ribbon: one peak follower of $\max_b y_b$ with the same time constants; output $y_b \cdot \min(1 / \max(\text{sharedPeak},\ \text{NORM\_FLOOR}),\ \text{DISPLAY\_GAIN\_MAX})$, clamped to $[0, 1]$. Bands below `NORM_FLOOR` output 0. The shared gain keeps band balance visible; a per-band gain would pin every sustained band near full height.
3. **Onset pulse:** when `onset = 1`, add an impulse that decays with time constant `ONSET_PULSE_MS`, used for flashes, particles or kicks.
4. **Visual parameters (oscilloscope baseline):** line amplitude $\propto$ normalized level; the waveform shape comes from `wave`; color from the band palette; brightness/glow from the onset pulse.

Other render modes and hosts choose their own parameters (scale, emission rate, position, color) from the same four inputs: smoothed level, normalized level, onset pulse and `wave`. This mapping is where the "feel" of the product is tuned, so keep every constant adjustable.

## 12. Hosts and Capture Models

Audio capture is the main obstacle for non-browser hosts. Choose the capture model **per host before building an adapter**, and **verify the host's actual audio API** first (this table is guidance, not a verified claim).

| Model | Description | Fits | Limits |
| ----- | ----- | ----- | ----- |
| **A. In-process stream** | The host gives audio blocks to code running inside it. | Browser (AudioWorklet); native or game engines that expose an audio callback or mixer tap (to be verified per engine) | Needs an exposed audio tap |
| **B. Offline bake** | Run the core faster than real time on an audio file and export Frames (Task P.4) as JSON, CSV or keyframes. | Hosts that animate from files or timelines (for example 3D animation tools, video tools) | Not live; but exact and repeatable |
| **C. System loopback + protocol** | A companion native app captures system audio, runs the core, and sends Frames over a network or local protocol (WebSocket, OSC, shared memory). Hosts become visual clients. | Any source and any host that can receive data | OS-specific capture; needs a relay for OSC; not a single HTML file |
| **D. Event metadata only** | Host exposes sound *events* but not waveforms. | Some games | **Cannot** deliver "fine movement of the sound". The engine can only react to event timing and type; do not promise band analysis here |

**Recommended order:** (1) Browser app (Model A) as the reference, (2) Offline bake (Model B), which also serves 3D animation tools by turning Frames into keyframes, (3) a standalone companion app (Model C) when live capture in other hosts is needed, (4) Model D hosts last, and only with reduced expectations.

**Host timing:** Hosts with fixed ticks or frame steps consume Frames by timestamp and interpolate. Do not tie analysis or rendering to the host tick.

**Maintenance:** Every new host adds API and version churn. Add **one host at a time**, each behind the Frame contract, and record it in the changelog.

### Addition: Providers and Offline Pre-Pass

Source Discovery uses capture **Model B** (offline pre-pass, Section 20.5): the whole song is analyzed first, then played back while entities follow a precomputed timeline. Live input (microphone, streams) is not supported in Cast mode and falls back to Band mode.

## 13. UI Specification (browser adapter)

**Layout:** header, a large canvas, and a control panel below it. At widths under about $640\text{ px}$ the controls stack and the canvas keeps at least 40% of the viewport height.

**Style:** dark theme (near-black background such as `#0b0d12`), light text, one accent color, rounded corners, minimal chrome. Font Inter with a system-font fallback. The page must remain usable if the CDN fails (core layout must not depend only on Tailwind classes).

**Required controls (Phase 0):**

| Control | Behavior |
| ----- | ----- |
| Audio file picker + drag-and-drop zone | Accepts `audio/*`, shows the file name |
| Play / Pause | Resumes `AudioContext` on first click (Directive 3) |
| Seek bar and time display | Current and total time (`m:ss`) |
| Volume slider | Sets `audioPlayer.volume` |
| Status line | Shows "Analyzing…", "Bands tuned", and all error messages |
| Band labels | Color swatch and center frequency per band (for example `~250 Hz`) |
| Self-test button | Runs the isolation test and shows pass/fail and leakage in dB per band |
| Display mode selector | Switches between "Envelope ribbon" (default) and "Triggered scope". Ribbon: a scrolling filled envelope per band, drawn only from the mapping output (Frame levels). Triggered scope: the band `wave` from Frames (Section 9, Revision note 2.2), with round joins and caps. Added by owner decision (2026-10-31) to Phase 0; it does not add a render mode beyond these two |

**Added by Phase P:** Export bake, Export conformance data, optional stream address field, a developer toggle for the reference graph. **Later phases:** band count slider (1.3), microphone toggle (1.2), further render modes beyond the two in the Phase 0 selector (2.1), record button (4.2), preset save/load (4.1). Reserve space but do not build them early.

**Accessibility:** keyboard-operable controls with visible focus and `aria-label`s, respect `prefers-reduced-motion`, avoid flashing faster than 3 flashes per second.

## 14. Verification and Conformance Plan

**Success criteria (what "working" means):**
1. Leakage targets are met and reported (below).
2. A kick-like signal visibly drives the low band while hi-hat-like noise drives the high band, with onsets detected within $\pm 1$ Frame ($\pm 17\text{ ms}$) of the true onset time.
3. Audio-to-Frame latency is at most `LATENCY_TARGET_MS` in the browser (excluding output device latency).
4. The core output is identical across hosts within the conformance tolerances.

**Leakage test (built into the app).** For each band $i$ with center $f_{c,i}$: play a sine at $f_{c,i}$ through the engine, measure each band's steady-state `rms`, and compute

$$
L_{i \to j} = 20\log_{10}\frac{\text{rms}_i}{\text{rms}_j}\ \text{dB}
$$

$L_{i \to j}$ is the attenuation of band $j$ relative to band $i$, the band tuned to the sine. It is positive when band $j$ is quieter.

Required: $L_{i \to i\pm1} \ge \text{LEAKAGE\_ADJ\_DB}$ and $L_{i \to i\pm2} \ge \text{LEAKAGE\_FAR\_DB}$. Report all values. Measure at the default `FILTER_ORDER = 4` and also report the `FILTER_ORDER = 2` values, so the effect of the order is visible. Do not hide failures.

> **Revision note 14.1: Expected results at default settings.** Computed with the digital biquad response at 48 kHz (Section 10.1), default bands ($60, 250, 1000, 4000, 12000\text{ Hz}$), $\beta = 0.5$. Every default band is clamped to $Q = 1$ by $Q_{\min}$. The table gives the worst case over all band pairs, not one pair:
>
> | Pair | `FILTER_ORDER = 2` | `FILTER_ORDER = 4` | Target |
> | ----- | ----- | ----- | ----- |
> | Worst adjacent pair (sine at 4 kHz, measured in the 12 kHz band) | $11.1\text{ dB}$ (fails) | $22.3\text{ dB}$ | $12\text{ dB}$ |
> | Worst two-away pair (sine at 1 kHz, measured in the 12 kHz band) | $23.7\text{ dB}$ (fails) | $47.3\text{ dB}$ | $24\text{ dB}$ |
>
> Order 4 is therefore the default. A port or test that gets order 2 results far from these numbers should check its filter coefficients first (Section 10.1).

**Reference signals (generated in code, no copyrighted audio).** Use $f_s = 48000$, mono.

| ID | Signal | Duration |
| ----- | ----- | ----- |
| S1 | Sine at $100\text{ Hz}$, amplitude $0.5$ | $2\text{ s}$ |
| S2 | Sines at $100, 1000, 8000\text{ Hz}$ played one after another, $1\text{ s}$ each, amplitude $0.5$ | $3\text{ s}$ |
| S3 | Kick train: $60\text{ Hz}$ sine bursts, amplitude $0.8\,e^{-t/0.08}$, repeated every $0.5\text{ s}$ | $4\text{ s}$ |
| S4 | Hat train: seeded noise times $0.5\,e^{-t/0.02}$, first-difference filtered ($y[n] = x[n] - x[n-1]$), repeated every $0.25\text{ s}$ | $4\text{ s}$ |
| S5 | S3 + S4 + a $1000\text{ Hz}$ sine at amplitude $0.1$ | $4\text{ s}$ |

In S3 and S4, the envelope time $t$ is measured from the start of each burst.

Seeded noise: xorshift32 with seed $12345$ (`x ^= x << 13; x ^= x >>> 17; x ^= x << 5`, as unsigned 32-bit; in JavaScript, apply `>>> 0` after each step). Advance the state once before each sample. Each sample is $2x/2^{32} - 1$, where $x$ is the new unsigned state, giving a value in $[-1, 1)$. The first sample uses the first advanced state. Each signal S1 to S5 starts from seed $12345$. Within a signal the state advances once per output sample across the whole duration, including samples between bursts, and is never reseeded at a burst. The first-difference filter in S4 uses $x[-1] = 0$.

**Parity test (Task P.2).** Run S1 to S5 through the Web Audio reference graph and through the core with identical band settings. Per band, the steady-state `rms` must agree within $\pm 1\text{ dB}$ (S1, S2) and the onset times within $\pm 1$ Frame (S3 to S5). Report any larger differences.

> **Revision note 14.2: Defining the reference rms.** The reference graph's band `rms` must use the same method as the core, or the $\pm 1\text{ dB}$ test is meaningless. Measure each reference band output with a small AudioWorklet meter placed after the band's last `BiquadFilterNode`. The meter runs the Section 10.3 follower once per sample, so every sample is counted once. Analyser reads are not used for `rms`, because they are overlapping windows and cannot feed a recursive follower. This is the builder's assumption: it is the simplest option that gives sample-exact parity, and the filter bank is still the only part under test. With `FILTER_ORDER = 4`, the reference graph uses two identical `BiquadFilterNode`s in series. Onsets in S3 to S5 use the detector of Section 10.4 on the reference `rms`.

**Conformance tolerances for ports.** Against the exported data (Task P.5): `fc` and `q` exact to $10^{-6}$; `rms` within $\pm 0.5\text{ dB}$ where $\text{rms} > 0.001$; `onset` within $\pm 1$ Frame; `level` derived from `rms`.

**Manual checks:** loading a second file works (single-source rule); retuning produces no audible clicks; tab switching and returning resumes drawing; no console errors in a 2-minute session; the offline bake of a file matches the live Frames within tolerance.

## 15. Error Handling Matrix

| Situation | Required behavior |
| ----- | ----- |
| Unsupported or corrupt audio file | "Could not play this file. Try MP3, WAV, OGG or M4A." Keep the previous state. |
| `AudioContext` suspended or blocked | "Click Play to enable audio." Retry on the next gesture. |
| `AudioWorklet` unsupported or fails to load | Show "Live engine unavailable, using reference graph." Fall back to the Web Audio reference graph so the app still works. |
| Fewer than $N$ peaks or none | Apply Revision note 3.3, no error shown. |
| Microphone permission denied (Task 1.2) | "Microphone access was denied." Toggle returns to off. |
| Bake export fails or file cannot be decoded | "Could not decode this file for export." |
| WebSocket stream connection fails (Task P.6) | "Stream not connected." Rendering and audio continue. |
| WebGL unsupported | Fall back to a Canvas 2D mode. |
| `localStorage` unavailable (Task 4.1) | Continue in memory, show "Saving unavailable." |
| Self-test or parity test fails | Show FAIL with the measured values. |

## 16. Code Organization Inside the Single File

The `<script>` section order, each part under a banner comment such as `// ===== 3. CORE =====`:

1. **CONSTANTS**: every value from Section 4 and the Engine Constants table.
2. **STATE**: host and UI state only (never core state).
3. **CORE**: the portable engine (Section 10). Obeys Directive 4. Defined as a self-contained function so it can be serialized into the worklet and copied into other projects. It receives every constant through its `config` argument and never reads the CONSTANTS block.
4. **FRAME + MAPPING**: Frame helpers (Section 9) and the mapping layer (Section 11).
5. **BROWSER INPUT ADAPTER**: audio element, Web Audio reference graph, AudioWorklet loader, `frameFromAnalysers()`.
6. **RENDER ADAPTER**: canvas sizing, render modes, `draw()` (Frames only).
7. **EXPORT ADAPTERS**: offline bake, conformance export, optional WebSocket stream.
8. **UI**: event handlers, status messages, file loading.
9. **SELF-TEST**: reference signals, leakage test, parity test.
10. **BOOT**: wiring and initialization.

Comment the *why* for anything related to Web Audio gotchas and for every place where the core avoids browser APIs.

## 17. Changelog

The building AI appends one entry per work session. Do not edit earlier entries.

| Date | Author | Change | Acceptance criteria status |
| ----- | ----- | ----- | ----- |
| (initial) | Guide author | Guide created | n/a |
| 2026-10-30 | AI assistant (owner-requested review) | Fixed ms/seconds units (Sections 4, 9, 10.5), precedence rule, Section 3 superseded text, Revision note 3.2 variable, FMIN to 20 Hz, Task 2.2 smoothing (Section 11 only), constants (ONSET_PULSE_MS, BAND_PALETTE), 10.2 coefficients, S3 to S5 envelope time, duplicate Phase 2 note numbers, Task 3.2 to 3.1, Section 6 checkboxes, added Contents | n/a (guide edit only) |
| 2026-10-30 | AI assistant (owner-requested edit) | New intro sentence (Revision note 0.1 resolved); network AI marked out of scope with a future LOW-priority local-only option (Section 0, Task 3.1); added the owner's output goal (Section 0, Section 8 addition); Directive 5 rewritten (comment out instead of stopping; removal needs the owner); added Directive 12 (config passthrough) and Directive 13 (review loop, holds, delicate findings, Purger suggestion); Section 18 steps 2, 4, 7, 8 aligned with the loop. Needs owner: none. Docs only, not run | n/a |
| 2026-10-31 | AI assistant (Implementer, owner-approved plan) | Task 0.1 built in `dotsengine.html` (plan steps P-001 to P-007, P-010, P-011). Owner decisions: R-001 leakage L is positive attenuation (signs corrected in Revision note 10.1 and the Section 14 table; one sentence added under the L formula); R-002 band rms from the newest analyser window; R-003 onset 0 and centroid from a 4096 scan analyser; R-004 Q fixed at Q_MIN (1); R-005 peak scan during playback (scan analyser built now for the centroid, peak scan in P-008); R-006 self-test pauses playback and disconnects the music from the bank during the test, then restores the graph (built after the owner's test, P-009); R-007 per-band analyser size from the wave window, so Section 2 and Section 4 FFT_SIZE 256 no longer apply (numbers not yet edited). Approximations: Frames paced by requestAnimationFrame, not exactly 60 Hz; the peak follower reuses ATTACK_MS and RELEASE_MS; NORM_FLOOR is tested on the smoothed level; no Tailwind load (inline CSS). Open HOLD ids: none. Not built yet: criterion 4 (P-008), criterion 7 (P-009). Implemented, not run; Task 0.1 checkbox left unticked, awaiting owner test | Built, not run: 1, 2, 3, 5, 6, 8, 9 (partly), 10. Not built: 4, 7 |
| 2026-10-31 | AI assistant (Implementer, owner-approved fix) | Display smoothing fixed in `dotsengine.html`. Owner decisions: smoothing alphas computed from real audio time between Frames (`alphaFor(dt, tauMs)`, dt from the audio clock, clamped to `MAX_FRAME_DT_S` = 0.1 s, dt = 0 on the first Frame and after a tab switch); fixed per-frame constants (`ATTACK_A`, `RELEASE_A`, `SCAN_AVG_A`, `FRAME_DT`) removed; new `PEAK_RELEASE_MS` = 3000 for the display peak follower (fast attack, slow release); draw keeps the unit-shape wave times the `out` array (no change to draw). Guide: Section 4 rows added for `PEAK_RELEASE_MS` and `MAX_FRAME_DT_S`; Section 11 Δt and peak-follower wording. `FRAME_RATE_HZ` is no longer used in code and is kept in the guide. Open HOLD ids: none. Implemented, not run; Task 0.1 checkbox left unticked, awaiting owner test | Built, not run. Not built: 4, 7 |
| 2026-10-31 | AI assistant (Implementer, owner-approved plan P-013 to P-015) | Wave display fixed in `dotsengine.html` after an owner report of aliasing at 4 kHz and 12 kHz with no trigger. Owner decisions: (P-013) each band's `wave` window is `WAVE_PERIODS / fc` (about 3 cycles), with no 20 ms minimum; the window starts at the latest rising zero crossing within the last two windows (newest window if none); cubic (Catmull-Rom) interpolation; round line joins and caps; the per-band analyser is sized to hold two windows (`computeFftSize`); Revision note 2.2 and Section 10.5 updated; the Section 2 diagram labels no longer show FFT_SIZE 256; Section 4 rows for `WAVE_PERIODS`, `FFT_SIZE` (superseded) and `WAVE_MIN_MS` (unused, `[REMOVAL CANDIDATE]`). (P-015) Display mode selector in Phase 0 with two modes: "Envelope ribbon" (default, scrolling filled envelope per band, drawn from the mapping output `out`, one column per `RIBBON_COL_PX` = 3 px) and "Triggered scope". Section 13 controls row added; Section 13 later-phases list now names only the further render modes (2.1). Directive 12 notes `WAVE_MIN_MS` is unused. Skill `dotsengine-core-architecture` (SKILL.md line 23) updated to the new wave rule, by owner authorization. Known risks, not yet verified in a browser: (a) the ribbon advances one column per rendered frame, so its scroll speed depends on the display refresh rate (a 120 Hz screen scrolls twice as fast); a fix needs a column-time constant (for example `RIBBON_COL_MS`), an OWNER choice; (b) the triggered scope needs a rising zero crossing; a band with no crossing in two windows (for example a constant offset) falls back to the newest window; (c) the trigger looks back up to one window, so low-band waves can lag by up to about one window (about 50 ms at 60 Hz). Open HOLD ids: none. Implemented, not run; Task 0.1 checkbox left unticked, awaiting owner test | Built, not run. Not built: 4, 7 |
| 2026-10-31 | AI assistant (Implementer, owner-approved fix) | Solid-block ribbon fixed in `dotsengine.html`. Owner decision (option 1 plus shared gain): the envelope ribbon uses the dB-mapped level divided by one shared slow peak (max across bands, `ATTACK_MS` up, `PEAK_RELEASE_MS` down), clamped to 0 to 1, so band balance stays visible; the triggered scope keeps per-band normalization. Section 11 step 2 rewritten to describe both. Also: status text "Loaded. Press Play." or "Click Play to enable audio." is cleared on play (error text kept); time label fixed width, no wrapping; `ribbonOut` allocated once. Expectation set by owner: sustained bands look steady; only pulsing material moves much. `DB_RANGE` (50) is the lever if it looks too calm; not changed (guide number, owner decision). Open HOLD ids: none. Implemented, not run; Task 0.1 checkbox left unticked, awaiting owner test | Built, not run. Not built: 4, 7 |
| 2026-10-31 | AI assistant (owner-requested plan) | Product pivot to Source Discovery recorded: new opening sentence (Revision note 0.2), pivot and promise blocks in Section 0, principles 4 to 7, Directive 14, Phase D (Tasks D.0 to D.7), Frame `entities`, Sections 19 to 23 (vision, providers and entity Frame, discovery core spec, evaluation harness and gates, owner decision log). Phases P.2 to P.6 and 1 frozen pending owner order. Assumption made from the request to implement the plan: a separate Lab file is allowed (Section 23). Docs only, not run | n/a |
| 2026-10-31 | AI assistant (Implementer, owner request) | First working Cast build, implemented, not run. Files: `dotsengine_2.html` (page), `dotsengine-engine.js` (pure discovery core: Hann STFT, radix-2 FFT, log filterbank with 12 bins per octave from 40 Hz to 10 kHz, gamma 0.5 compression, median HPSS, KL non-negative factorization with seeded xorshift32 (tonal K=24, percussive K=8), component features (centroid, bandwidth, flatness, harmonicity, sustain), average-linkage grouping, source activity, onsets, births, entity Frame helpers), `dotsengine-app.js` (decode and resample with the browser, sliced analysis loop with progress and cancel, playback from the `audio` element, Cast drawing from Frames only). Section 21.3 formula fixed: the median along time is the harmonic term and the median along frequency is the percussive term (the earlier text had the two swapped); Directive 1 exception in Revision note 5.1. Not built: the Lab (Task D.1), the Files provider and manifest (Section 20.2), the Bands toggle on this page, labels. Known gaps: level is relative to the loudest source frame (calibration is still Finding 1 of the plan review); `active` has no hysteresis; `mergeDist` 2.0, `iters` 40 and the other DISC values are untuned starting values; time and separation quality are unmeasured. Gate A, Gate B and the time budget (Section 22.4) are untested. Open HOLD ids: none. Owner test pending | Implemented, not run. Gates not measured |
| 2026-10-31 | AI assistant (Implementer, owner request) | Cast view changed to one lane per source, as in the Phase 0 band view (owner request, screenshot review): each lane is a filled envelope of that source's `level` over the last 8 s, newest at the right edge, with a white tick on onsets and a label with the source number and centroid. The swarm drawing is removed. In `dotsengine-engine.js` the local `varSum` is renamed to `spreadSum` (a name only; the file has no `var` keyword). Page subtitle and canvas label updated. Implemented, not run; owner test pending | Implemented, not run. Gates not measured |

## 18. Hand-off Instructions for the Building AI

You are the Reviewer or the Implementer in the DotsEngine workflow (Directive 13). The Reviewer plans, the Implementer builds only what was planned, and they hand work back and forth. The owner is not asked mid-task. Follow these steps:

1. Read this entire file before writing code. Follow the precedence rules in Section 0.
2. Plan and then build **Task 0.1** first (the Reviewer plans, the Implementer builds). Then Tasks P.1 to P.3, each planned first. Stop there unless the owner asks for more. Do not start later phases.
3. Output a single file named `dotsengine.html` in the same folder as this guide. No other `.js` or `.css` files (Directive 1).
4. Obey Directive 5: never delete or overwrite anything on your own. If something seems to need removal, comment it out as a HOLD block, report it, and let the Reviewer investigate. If `dotsengine.html` already exists, save your build under a new name (for example `dotsengine_2.html`) and tell the owner.
5. Obey Directive 4 strictly in the CORE section, because portability depends on it.
6. Run the self-test, the leakage test and the parity test, and the manual checks in Section 14. If you cannot run a browser, say so and list exactly which checks remain untested.
7. Tick the finished checkboxes in Section 6 and add a changelog entry in Section 17. Mechanical guide fixes planned by the Reviewer may also be applied; semantic changes to the guide need the owner.
8. If something is ambiguous or new (not in the plan), do not decide it yourself: record it as a NEW item (or a HOLD, see Directive 13) and hand it back to the Reviewer. Do not ask the owner mid-task; list OWNER decisions in the final report. For anything very delicate, say `Suggest running the Purger agent: <reason>` and leave that area untouched.
9. Final report: what was built, which acceptance criteria passed or failed (with measured leakage values), known issues, and the suggested next task.

> **Revision note 18.1: Pivot.** Step 2 is amended: after Task 0.1, continue with **Phase D** (Section 6), not with P.2 to P.6 or Phase 1 (frozen). Step 3 has one exception: the Lab file `dotsengine_lab.html` of Task D.1 (Section 22.1). Read Sections 19 to 23 before any Phase D work. Directive 14 applies to every Phase D task.

## 19. Source Discovery: Vision and Scope

### 19.1 What the user experiences
1. The owner loads a song and presses **Analyze**. A progress bar runs while the engine listens to the whole song once.
2. The **cast** appears: one entity per discovered sound source. Each has an id, a color, a position that reflects its timbre, and (only when available) a label with a confidence.
3. The owner presses Play. The original mix plays. Entities pulse with their own loudness and rhythm, are **born** when their source first enters the song, and fade when it leaves.
4. Nothing is hand-configured per song. A different song produces a different cast.

### 19.2 Promised and not promised
| Promised | Not promised |
| ----- | ----- |
| Finds distinct recurring sound sources in this song, with no fixed list | Finding every instrument, or exactly one entity per physical instrument |
| Each source has its own activity over time and measurable timbre | Clean audio separation (overlapping harmonics, chords and reverb can merge or split sources) |
| Works offline and runs the same way in any host | Real-time analysis of live input in Cast mode |
| Reports measured quality (Section 22) | Names for every source |

### 19.3 "The Cast" visual language (mapping layer, Section 11 rules apply)
These are defaults, tunable, and live in the mapping layer and the renderer, never in the core.
* **Entity = a swarm of dots.** Count and radius follow the entity's normalized level (the shared slow peak of Section 11 applies across entities).
* **Position:** horizontal from the spectral centroid on a log scale (low sources left, bright sources right); vertical from sustain versus percussiveness (sustained sources high, percussive low).
* **Color:** hue from the centroid; saturation from spectral flatness (noisy sources desaturate).
* **Motion:** an onset sends a pulse through the swarm and nudges the dots outward, then they relax.
* **Birth:** dots emerge from the swarm center over about $300\text{ ms}$ when the entity is born. **Death:** the swarm fades over about $600\text{ ms}$ after the entity has been inactive for `DISC_DEATH_MS`.
* **Blending:** swarms composite additively where they overlap, so the cast reads as one picture made of parts.
* **Labels:** shown only when the entity has a label above the owner-set confidence threshold.
* **Other outputs:** the same entities may drive 3D scenes, waves or video. Nothing here is specific to Canvas 2D.

### 19.4 UI additions (Phase D)
**Analyze** button, progress bar with percentage, **Cancel**, a mode switch **Cast / Bands**, and a status line for the Section 22.7 messages. No per-entity controls are required.

## 20. Sources, Providers and the Entity Frame

### 20.1 The Source
A **Source** has: `id` (stable integer), `label` (string or null), `labelConfidence` (0..1 or null), `features` (`centroidHz`, `bandwidthHz`, `flatness`, `harmonicity`, `sustain`, all measured), `level[]` (activity at `FRAME_RATE_HZ`, 0..1, as in Section 9), `rms[]`, `onsets[]` (audio times in seconds), `provider` (string), and optionally `audio` (mono samples at `DISC_SR`). A **SourceSet** is `{ sr, duration, frameRate, sources[] }`.

### 20.2 Providers
A provider is a function `analyze(input, config, onProgress, isCancelled) -> SourceSet`. Providers are interchangeable, so the renderer and the harness do not care where sources came from.
| Provider | Input | Notes |
| ----- | ----- | ----- |
| **Discovery** (built in, Section 21) | one mix | The product's default. No model files, no network. |
| **Files** | several audio files plus an optional manifest | Covers stems and the output of external tools. Each file becomes one source; names come from the manifest or the file names. Entities from this provider have `label` set by the manifest, with confidence 1 only if the manifest says so. |
| **Companion tools** (external, optional) | none inside the app | A separate tool the owner runs (a stem separator, a text-queried separator such as AudioSep) writes audio files and a manifest; the app imports them through the Files provider. The tools are never part of the app. |

**Manifest** (JSON, optional): `{ "sources": [ { "name": "drums", "file": "drums.wav", "confidence": 1 } ] }`.

### 20.3 The Entity Frame
A Frame (Section 9) gains these fields in Cast mode:
```
{
  "mode": "cast",                // "bands" or "cast"
  "entities": [
    {
      "id": 3,                   // stable for the whole song
      "label": null,             // string or null
      "labelConfidence": null,   // 0..1 or null
      "born": 12.4,              // audio time of first activity, seconds
      "active": 1,               // 1 while the source is playing (hysteresis), else 0
      "rms": 0.083,              // linear
      "level": 0.57,             // 0..1, same formula as Section 9
      "onset": 0,                // 1 on the Frame of an onset, else 0
      "timbre": { "centroidHz": 1840.0, "flatness": 0.12, "sustain": 0.7 }
    }
  ]
}
```
`entities` are sorted by `id`. In Cast mode `bands` may be empty. Field names and meanings follow the same stability rule as Section 9.

### 20.4 Timeline playback
The analysis pass stores each source's `level[]`, `rms[]` and onsets. During playback the renderer asks `frameAt(t)` with the mix element's audio time `t`. Values are linearly interpolated between stored frames. `frameAt` is a pure function of `t` and the stored `SourceSet`, so seeking, pausing and offline export behave identically.

### 20.5 Capture model
Source Discovery uses **Model B (offline pre-pass)** from Section 12. It cannot run on live input. The Files provider is also offline.

## 21. Discovery Core Specification

The discovery core obeys Directive 4 (pure code, no browser API, time from sample counters) and Directive 12 (all constants through `config`). The adapter resamples the mix to `DISC_SR` mono before calling the core.

### 21.1 Spectrogram
Short-time Fourier transform with a Hann window $w$ of length $N = \text{DISC\_FFT}$ and hop $H = \text{DISC\_HOP}$:

$$
X[f,t] = \sum_{n=0}^{N-1} w[n]\, x[n + tH]\, e^{-j 2\pi f n / N}
$$

Magnitude $S[f,t] = |X[f,t]|$. The core uses its own radix-2 FFT (no library).

### 21.2 Log-frequency mapping
Triangular filters spaced `DISC_BINS_PER_OCT` per octave from `DISC_FMIN` to `DISC_FMAX` give the matrix $A$, and

$$
V[k,t] = \left(\sum_f A[k,f]\, S[f,t]\right)^{\gamma}, \qquad \gamma = \text{DISC\_GAMMA}
$$

Log spacing makes the harmonics of a note land on a fixed pattern of bins and shrinks the data.

### 21.3 Harmonic/percussive layers (on by default)
With a median kernel of $2L+1$ frames and bins ($L = \lfloor \text{DISC\_HPSS\_KERNEL}/2 \rfloor$):

$$
M_t[k,t] = \operatorname{median}\{V[k,t-L], \dots, V[k,t+L]\}, \qquad M_f[k,t] = \operatorname{median}\{V[k-L,t], \dots, V[k+L,t]\}
$$

$$
M_{\text{harm}} = \frac{M_t^2}{M_t^2 + M_f^2 + \epsilon}, \qquad M_{\text{perc}} = 1 - M_{\text{harm}}
$$

The tonal layer is $V \odot M_{\text{harm}}$ and the percussive layer $V \odot M_{\text{perc}}$. Each layer is decomposed separately, so drums and tonal sources do not mix.

### 21.4 Non-negative factorization
For each layer, $V \in \mathbb{R}_{\ge 0}^{K_b \times T}$ is factored as $V \approx W H$ with $W \in \mathbb{R}_{\ge 0}^{K_b \times K}$, $H \in \mathbb{R}_{\ge 0}^{K \times T}$ using multiplicative updates for the Kullback-Leibler divergence:

$$
H \leftarrow H \odot \frac{W^{\top}\left(V / (WH)\right)}{W^{\top}\mathbf{1}}, \qquad W \leftarrow W \odot \frac{\left(V / (WH)\right) H^{\top}}{\mathbf{1} H^{\top}}
$$

Initialization is seeded: xorshift32 (Section 14) with `DISC_SEED`, values in $(0.1, 1.1]$. $K$ is `DISC_K_TONAL` for the tonal layer and `DISC_K_PERC` for the percussive layer. Stop after `DISC_ITERS` iterations or when the relative change of the divergence falls below `DISC_TOL`. After each update, scale the columns of $W$ to unit sum and move the scale into $H$. Add $\epsilon$ in divisions.

### 21.5 Component features
For each component $k$: spectral centroid, bandwidth and flatness of $W_{:,k}$ (computed in Hz from the bin centers); **harmonicity** (best match of $W_{:,k}$ to a harmonic comb over candidate fundamentals); and from $H_{k,:}$: **sustain** (low sparsity, long activity) versus **percussiveness** (high sparsity, sharp attacks), and onset density. Features are z-scored over all components of the song.

### 21.6 Grouping into sources
Components of one physical source play different notes, so their raw spectra differ. Grouping therefore uses **envelope features** (centroid, bandwidth, flatness, harmonicity, sustain), not raw spectra. Agglomerative clustering (average linkage) on the weighted feature distance merges components until the distance exceeds `DISC_MERGE_DIST`. Clusters with energy more than `DISC_MIN_ENERGY_DB` below the strongest cluster are dropped. Co-activation terms (components that always start together, or never overlap) are **experimental** and enter only through a logged Gate A iteration.

### 21.7 Activity and lifecycle
For a source $s$ with components $C_s$:

$$
a_s[t] = \sum_{k \in C_s} \lVert W_{:,k} \rVert_1\, H[k,t]
$$

Convert $a_s$ to `rms` and `level` with the Section 9 formula (including `RMS_EPS` and `DB_RANGE`); the core applies no smoothing. Onsets use the Section 10.4 rule on each source's `rms`. An entity is **born** when its level stays above `DISC_BIRTH_LEVEL` for `DISC_MIN_ACTIVE_MS`; `active` follows a hysteresis around that level; it is marked inactive after `DISC_DEATH_MS` below it.

### 21.8 Optional audio reconstruction
Off by default. For source $s$, map component spectra back to linear bins, $\hat V_k[f,t] = (A^{\top} W_{:,k})[f]\, H[k,t]$, and form the mask

$$
M_s[f,t] = \frac{\sum_{k \in C_s} \hat V_k[f,t]}{\sum_{k} \hat V_k[f,t] + \epsilon}
$$

Apply it to the complex mix spectrogram and invert with overlap-add. Used for the reconstruction check (Section 22.3) and optional solo playback.

### 21.9 Work units, progress and cancel
The core cannot read a clock (Directive 4), so work is measured in **units**: one unit is one STFT frame, one median pass or one NMF iteration. API (language-neutral): `discoverCreate(sampleRate, config)`, `feed(samples)`, `finishInput()`, `step(units) -> { done, progress }`, `result() -> SourceSet`. The adapter calls `step` repeatedly, yields to the browser between calls, and stops calling to cancel.

### 21.10 Cost estimate (to be measured, not promised)
For $F \approx 95$ log bins, $T \approx 10^4$ frames (a 4-minute song at the default settings), $K = 24$ and 60 iterations, each iteration costs on the order of $4 \cdot F \cdot T \cdot K \approx 10^8$ operations, so about $6 \cdot 10^9$ for the tonal layer. That suggests seconds to tens of seconds in plain JavaScript. The Lab (Section 22) measures the real time.

### 21.11 Constants (starting values, tuned in the Lab)
| Parameter | Value | Description |
| ----- | ----- | ----- |
| `DISC_SR` | `22050` | Analysis sample rate (Hz) |
| `DISC_FFT` / `DISC_HOP` | `2048` / `512` | STFT size and hop |
| `DISC_GAMMA` | `0.5` | Magnitude compression exponent |
| `DISC_FMIN` / `DISC_FMAX` | `40` / `10000` | Log-frequency range (Hz) |
| `DISC_BINS_PER_OCT` | `12` | Log bins per octave |
| `DISC_HPSS_ON` / `DISC_HPSS_KERNEL` | `true` / `17` | Harmonic/percussive split and median kernel size |
| `DISC_K_TONAL` / `DISC_K_PERC` | `24` / `8` | Components per layer |
| `DISC_ITERS` / `DISC_TOL` | `60` / `1e-4` | NMF iteration limit and stopping tolerance |
| `DISC_SEED` | `12345` | xorshift32 seed |
| `DISC_MERGE_DIST` | `tuned` | Clustering distance threshold (set by Gate A) |
| `DISC_FEATURE_WEIGHTS` | `tuned` | Weights of the five envelope features |
| `DISC_MIN_ENERGY_DB` | `-40` | Drop sources this far below the strongest |
| `DISC_BIRTH_LEVEL` | `0.1` | Level for birth and activity |
| `DISC_MIN_ACTIVE_MS` | `300` | Time above birth level before birth |
| `DISC_DEATH_MS` | `2000` | Time below birth level before inactive |

Changing a default after Gate A has passed is an OWNER change (Directive 14).

## 22. Evaluation Harness, Lab and Gates

### 22.1 The Lab file
`dotsengine_lab.html` is a **separate** single file (inline CSS and JavaScript, no network) used only for experiments and never shipped. It is the one exception to the one-file rule of Directive 1. The Lab contains the discovery core copied **unchanged** from the CORE section banner of the app (or from the Lab first, then copied to the app after Gate A). Divergence between the two copies is a finding for the Purger.

### 22.2 Synthetic instruments (deterministic)
Mono, $f_s = \text{DISC\_SR}$, tempo $120\text{ BPM}$ (one beat is $0.5\text{ s}$), 4 beats per bar. Noise uses the seeded xorshift32 of Section 14.
| Instrument | Definition |
| ----- | ----- |
| **Kick** | $60\text{ Hz}$ sine burst, amplitude $0.8\,e^{-t/0.08}$ ($t$ since onset), every beat |
| **Hat** | Seeded noise times $0.5\,e^{-t/0.02}$, first-difference filtered, every $0.25\text{ s}$ |
| **Bass** | First 8 harmonics with amplitudes $1/h$; notes $55, 82.41, 55, 98\text{ Hz}$ on beats 1 to 4; envelope attack $5\text{ ms}$, decay $150\text{ ms}$ to sustain $0.6$, release $100\text{ ms}$ |
| **Pad** | Four sines per note detuned by $\pm 3$ cents; chord A minor ($220, 261.63, 329.63\text{ Hz}$) for one bar, then F ($174.61, 220, 261.63\text{ Hz}$) for one bar, alternating; attack $400\text{ ms}$, release $800\text{ ms}$ |
| **Pluck** | Harmonics 1 to 12 with amplitudes $1/h^{1.5}$ and decay $e^{-t/0.3}$; eighth-note arpeggio $440, 523.25, 659.25, 523.25\text{ Hz}$; **enters at bar 3, leaves after bar 6** |
| **Lead** | FM: carrier $f$, modulator $2f$, index $2.0$; vibrato $5.5\text{ Hz}$, depth $0.3$ semitone; half notes $659.25, 587.33, 523.25, 587.33\text{ Hz}$; **enters at bar 5** |

Mixtures (16 bars, $32\text{ s}$): **M1** kick + bass (2 sources); **M2** kick + hat + bass (3); **M3** M2 + pad + pluck (5); **M4** M3 + lead (6). Gains: kick $0.8$, hat $0.3$, bass $0.5$, pad $0.25$, pluck $0.3$, lead $0.3$; the mix is scaled so its peak is $0.9$. Ground truth: each instrument's own `rms` envelope in $50\text{ ms}$ windows, mapped to `level` with the Section 9 formula.

### 22.3 Metrics
* **Count error:** $\lvert K_{\text{found}} - K_{\text{true}} \rvert$, counting sources above `DISC_MIN_ENERGY_DB`.
* **Match correlation:** one-to-one matching of true and found sources maximizing the Pearson correlation $\rho$ of their `level` envelopes at $50\text{ ms}$ resolution; report $\rho$ per true source, the median, and **coverage** (fraction of true sources with $\rho \ge 0.6$).
* **Birth timing:** for sources that enter late, $\lvert t_{\text{found}} - t_{\text{true}} \rvert$.
* **Reconstruction residual** (if audio reconstruction is on): $20\log_{10}\left(\lVert x - \sum_s \hat{x}_s \rVert / \lVert x \rVert\right)$.
* **Runtime and memory** for the $32\text{ s}$ mixtures, and the extrapolation to 4 minutes.

### 22.4 Gates (starting thresholds; the owner may adjust)
* **Gate A (synthetic):** M1 and M2: count error 0 and every $\rho \ge 0.8$. M3: count error $\le 1$, median $\rho \ge 0.7$, coverage $\ge 0.8$, birth timing $\le 0.5\text{ s}$. M4: count error $\le 2$, median $\rho \ge 0.6$.
* **Gate B (real songs, judged offline):** at least 3 owner-chosen songs. The owner supplies stems made by an external separator in a `judge/` folder; the Lab compares discovered sources with them. Starting threshold: median best-match $\rho \ge 0.5$ for the drums, bass and vocals stems, **and** the owner's visual approval ("it looks like the song").
* **Time budget:** a 4-minute song analyzed within 60 seconds on the owner's machine (starting value).
* **Stop rule:** if Gate A is not met after **5 documented iterations** (each logged in Section 17 with its metrics), stop Stage 2 work on the discovery algorithm and ask the owner to move the default to the Files provider with external tools.

### 22.5 Judges (offline, never shipped)
Stem separators and text-queried separators (for example AudioSep, MIT-licensed code in a Python environment; verify the **weights'** license before any use) are run by the owner outside the app. Their output is the judge's ground truth for Gate B and the input of the Files provider. Agents do not download models or run these tools.

### 22.6 Vocabulary sweep (research task D.6)
With a text-queried separator run offline by the owner, query a list of about 50 instrument names against a song. For each query compute the separated energy ratio and **exclusivity** (how little the result overlaps the other queries). Keep names above thresholds and produce a table. Decision gate: does the table identify the song's real cast better than discovery alone? If not, drop it. This task produces knowledge, not product code.

### 22.7 Error handling for discovery
| Situation | Required behavior |
| ----- | ----- |
| Audio cannot be decoded for analysis | "Could not analyze this file." Return to Band mode. |
| Out of memory while allocating analysis buffers | "This song is too long to analyze here." Return to Band mode. |
| Analysis cancelled | "Analysis cancelled." Keep the previous state. |
| No distinct sources found | "No distinct sources found. Showing Band mode." |
| Worker unsupported | Run in yielded steps on the main thread; the UI must stay responsive. |
| Manifest invalid or a file missing | Show which entry failed; import the rest. |

## 23. Owner Decision Log

| Date | Decision | Source |
| ----- | ----- | ----- |
| 2026-10-31 | Default mode is Source Discovery (the cast of a song); Band mode is a fallback | Owner request to invent a system that finds the instruments of any song |
| 2026-10-31 | Honest scope: sources and entities, not a guarantee of every instrument; labels optional | Plan accepted by the owner's request to implement it |
| 2026-10-31 | Sources come from providers behind one interface; Discovery is built in | Plan accepted |
| 2026-10-31 | Core and app stay free of models, libraries and network; external separators are offline judges or providers | Plan accepted |
| 2026-10-31 | Tasks P.2 to P.6 and Phase 1 are frozen; Task 0.1 and P.1 stay | Plan accepted (the owner has not yet chosen the later order) |
| 2026-10-31 | **Assumed from the request to implement the plan:** a separate Lab file is allowed (Section 22.1). The owner may revoke this | Assumption |
| 2026-10-31 | AudioSep: judge or optional provider only; verify the weights' license first | Plan accepted |
| 2026-10-31 | Owner request: the page holds only markup; the engine is in `dotsengine-engine.js` and the browser adapter in `dotsengine-app.js`; Cast build is `dotsengine_2.html`; `dotsengine.html` (Band build) kept unchanged. Directive 1 exception recorded in Revision note 5.1 | Owner request |
| 2026-10-31 | Owner request: "just work", a functional Fourier-based discovery pass now. The Lab (Task D.1) and Gate A were not built first; the gates are unmeasured | Owner request |

**Open decisions:** the order of work after Gate A; whether the heavy provider or the naming layer is built; the default visual choices of Section 19.3.
