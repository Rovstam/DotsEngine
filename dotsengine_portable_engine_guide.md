# DotsEngine: AI Agent Architecture & Planning Guide

Welcome to **DotsEngine**, a portable multi-band audio analysis engine whose first host is a single-file, browser-based Web Audio visualizer. This document serves as the master specification, architecture diagram, operational context, and roadmap for autonomous AI agents and human contributors extending this system.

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

## 0. Project Status, Goal & How to Read This Guide

> **Status:** No source code exists yet. Function names in this guide (`initAudioContext()`, `setupBandFiltersAndAnalysers()`, `draw()`) are **planned** names, not references to an existing file.
>
> **Product goal (owner's decision):** DotsEngine is an **engine that can be ported anywhere**. The **browser app is the first host**, not the whole product. The product is a host-independent **analysis core** that turns audio into a stream of per-band numbers ("Frames"), plus thin **adapters** per host. Everything in this guide that is specific to the browser (Web Audio nodes, Canvas, Tailwind) belongs to the browser adapter, not the core.
>
> **Network AI:** not used. Gemini and any other network AI service are out of scope. A **future, LOW-priority** option is optional AI that runs **locally** on the owner's machine (no network). It must never be required: the engine always works fully without it, and with zero network access (CDN assets excepted, see Section 1, Principle 3). See Task 3.1.
>
> **What you do with the output (owner's goal):** The engine's job ends at the Frames. The owner takes whatever the separation produces and drives anything with it: visuals, waves, 2D or 3D scenes, or any output that can become video. Each band's data is independent, so any separated part can be mapped to anything. The built-in browser renderer is only the first example of such an output.
>
> **Reading order for the building AI:** Section 18 (hand-off instructions) first, then Sections 0 to 7 in order, then Sections 8 to 17. Read the entire file before writing code.
>
> **Precedence when text conflicts:** A revision note overrides the exact text it refers to. Otherwise, Directives (Section 5, including added ones) > Sections 8 to 12 (engine architecture) > Additions > original body text.
>
> **Revision policy:** Blocks labelled **Revision note** or **Addition** were added on top of the owner's original text. Original text was replaced only where the owner approved it (each case is logged in Section 17). Removal of anything else requires the owner's explicit authorization each time (Directive 5).
>
> **Revision note 0.1: Opening paragraph.** The first paragraph of this file describes the original browser-only scope ("client-side, zero-dependency Web Audio API visualization engine"). This Section 0 defines the current product goal and takes precedence. **Resolved with the owner's approval (2026-10-30):** the opening sentence now reads "Welcome to **DotsEngine**, a portable multi-band audio analysis engine whose first host is a single-file, browser-based Web Audio visualizer." The earlier proposed wording is superseded.

## 1. Project Identity & Core Vision

**DotsEngine** is an isolated multi-band audio visualizer engine built to deliver content-aware, highly focused visual responses to sound. Unlike standard visualizers that pass a full frequency spectrum into a single visual buffer, DotsEngine splits incoming audio signals into distinct, bandpass-filtered audio paths. Each visual channel (or "dot stream / band line") operates on its own dedicated audio node topology.

### Core Architecture Principles

1. **Frequency Isolation:** Sounds in low-frequency bands (e.g., kick drum) must not bleed into mid- or high-frequency visual channels. Every channel runs its own `BiquadFilterNode` bandpass filter and independent `AnalyserNode`.

2. **Data-Driven Peak Allocation:** The engine dynamically analyzes audio tracks prior to playback to locate dominant spectral energy peaks ($f_c$) and automatically configures filter channels around those peaks.

3. **Zero-Build Single-File Portability:** All application logic (HTML5 Structure, Tailwind CSS styling, Web Audio API graph, and Canvas 2D render loop) resides inside a single standalone executable `.html` file. No build step is required. External runtime dependencies are limited to CDN assets (Tailwind CSS, Inter font).

## 2. Audio Pipeline & Technical Architecture

The core of DotsEngine is a parallel audio routing network designed using the browser Web Audio API.

```
                         ┌───► [ BiquadFilterNode 1 ] ──► [ AnalyserNode 1 ] ──► Canvas Channel 1
                         │     (Bandpass fc_1)            (FFT_SIZE 256)
                         │
                         ├───► [ BiquadFilterNode 2 ] ──► [ AnalyserNode 2 ] ──► Canvas Channel 2
[ <audio> Element ]      │     (Bandpass fc_2)            (FFT_SIZE 256)
        │                │
        ▼                ├───► [ BiquadFilterNode N ] ──► [ AnalyserNode N ] ──► Canvas Channel N
[ MediaElementSource ] ──┤     (Bandpass fc_N)            (FFT_SIZE 256)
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
> **Revision note 2.2: Window length for waveform display.** An `AnalyserNode` with $\text{FFT\_SIZE} = 256$ shows only $256 / f_{\text{sample}}$ seconds, about $5.3\text{ ms}$ at $48\text{ kHz}$. A $60\text{ Hz}$ wave has a period of $16.7\text{ ms}$, so low bands would show only a third of one cycle. For bands whose center is below about $400\text{ Hz}$, use a larger per-band analyser (for example $2048$) or the core's `wave` output, which spans $\max(20\text{ ms},\ 3/f_c)$ per band (Section 9). Time-domain data is not affected by `smoothingTimeConstant`; set it to $0$ anyway.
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
| `FFT_SIZE` | `256` | FFT size for per-band isolator analysers | 
| `MAIN_ANALYSER_FFT_SIZE` | `512` | Broad spectrum FFT size for overall track scan | 

### Addition: Engine Constants

All constants live in one constants block (Directive 9). Values are defaults and tunable.

| Parameter | Value | Description |
| ----- | ----- | ----- |
| `FRAME_RATE_HZ` | `60` | Rate at which the core emits Frames (Section 9) |
| `WAVE_POINTS` | `64` | Samples in each band's `wave` snippet |
| `WAVE_MIN_MS` / `WAVE_PERIODS` | `20` / `3` | Wave window per band, in seconds: $\max(\text{WAVE\_MIN\_MS}/1000,\ \text{WAVE\_PERIODS}/f_c)$ |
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
| `NORM_FLOOR` | `0.02` | Below this normalized level a band is treated as silent (no auto-gain) |
| `DISPLAY_GAIN_MAX` | `20` | Upper limit of visual auto-gain |
| `LEAKAGE_ADJ_DB` / `LEAKAGE_FAR_DB` | `12` / `24` | Required attenuation at adjacent / two-bands-away centers (Section 14) |
| `LATENCY_TARGET_MS` | `30` | Maximum audio-to-Frame latency in the browser, excluding output device latency |
| `BAND_PALETTE` | Fixed default list | One color per band, length at least `MAX_BANDS` (used by renderers, Directive 7) |

## 5. Development Directives & Rules for Agents

When generating, modifying, or refactoring code within DotsEngine, agents **must** comply with the following instructions:

1. **Single-File Integrity:** Do NOT create external `.js` or `.css` files. All Tailwind configurations, inline scripts, canvas shaders/render loops, and HTML markup MUST stay inside one single `.html` document.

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

12. **All Core Constants Pass Through `config`:** The core is serialized into the AudioWorklet and may be copied to other projects, so it can see **no outer variables** (Directive 4). Every tunable value the core uses (for example `FRAME_RATE_HZ`, `WAVE_POINTS`, `WAVE_MIN_MS`, `WAVE_PERIODS`, `CORE_FFT_SIZE`, `CORE_HOP`, `FMIN`, `FMAX`, `DEFAULT_BAND_FREQS`, `MIN_PEAK_SPACING_OCT`, `PEAK_FLOOR_DB`, `PEAK_REL_DB`, `REALLOC_INTERVAL_MS`, `REALLOC_HYSTERESIS_OCT`, `FILTER_RAMP_SECONDS`, `Q_MIN`, `Q_MAX`, `FILTER_ORDER`, `ENV_TAU_MIN_MS`, `ENV_TAU_PERIODS`, `DB_RANGE`, `RMS_EPS`, `ONSET_RATIO`, `ONSET_SLOW_TAU_MS`, `ONSET_REFRACTORY_MS`, `ANALYSIS_DURATION_MS`, `TARGET_NUM_BANDS`) must arrive **only** through the `config` argument of `create(sampleRate, config)`. `config` must be plain, JSON-serializable data. The conformance export (Task P.5) must include the exact `config` used, so a port can reproduce the run.

13. **Review Loop, Holds and Delicate Findings (owner rule):**
    * The **Reviewer plans.** It reads the code and the guide, finds problems, and writes the plan. It never edits.
    * The **Implementer implements only what a Reviewer plan lists** (or an exact, small change the owner names). It adds nothing on its own judgment.
    * If something **new or unexpected** appears (for example, something that seems to need deleting, or a problem outside the plan), the Implementer does not decide it. When the thing can be disabled safely, it **comments it out** with a HOLD marker (`// [HOLD H-001] reason`, closed by `// [/HOLD H-001]`; `<!-- ... -->` in HTML and `/* ... */` in CSS) so the page still loads and nothing is lost. If it cannot be commented out safely (live code depends on it), it leaves it untouched and records it as a NEW item. Either way it finishes the rest of the plan and hands the HOLD and NEW items back to the Reviewer.
    * The Reviewer investigates each HOLD and NEW item (grep `[HOLD` to find them) and plans the next step: restore, keep disabled, fix, or list as `[REMOVAL CANDIDATE]`. Then the Implementer runs again. Repeat until no HOLD or NEW item remains open. If the same item is still open after 3 rounds, stop and put it in the owner report.
    * Commented-out blocks are removed only with the owner's explicit authorization (Directive 5).
    * **Very delicate findings** stop the loop for that area: leave it untouched and say `Suggest running the Purger agent: <one-line reason>`. Delicate means: a key, token or personal data in the code; code that sends data anywhere or any network call (the engine is offline); unexplained or suspicious code; corrupted, duplicated or conflicting files or git state; the guide and the code disagreeing in a way that suggests lost work; anything that would need a destructive command.
    * Decisions that belong to the owner (OWNER items: Frame contract or DSP-number changes, audio topology, new features, restructuring, removals) are collected in the report. Nobody stops the loop to ask.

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
                                 // not display-normalized), spanning max(WAVE_MIN_MS/1000, WAVE_PERIODS/fc) seconds
    }
  ]
}
```

**Rules:** `bands` is sorted by ascending `fc`. `level` is deterministic and unsmoothed (smoothing is the mapping layer's job). `wave` is optional for bake exports (to save space) but required for live rendering. Field names and meanings must not change without owner approval, because ports depend on them.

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

> **Revision note 10.1: Order-4 consequences.** At `FILTER_ORDER = 4`, the band response is the square of the single-biquad magnitude response. For two identical stages at $Q = 1$, the effective $Q$ of the cascade is about $1.55$, so the combined band is narrower than one biquad. Expected leakage at the default layout (worst pair, Revision note 14.1) is about $-22\text{ dB}$ adjacent and $-47\text{ dB}$ two bands away. Consequences: (1) the Web Audio reference graph must also use two `BiquadFilterNode`s in series, or the parity test compares different filters; (2) on retune, both stages take the same new coefficients at the same time, so the cascade never mixes old and new values (Section 10.2).

**10.2 Retuning.** When a band's $f_c$ or $Q$ changes, move the coefficients toward the new values over `FILTER_RAMP_SECONDS` (linear interpolation of $b_0$, $b_2$, $a_1$, $a_2$ per block; for a bandpass $b_2 = -b_0$, so both must move), keeping the filter state $z_1, z_2$. Never reset state mid-stream. The Web Audio reference uses `setTargetAtTime` (Gotcha 5), which differs from this ramp. The parity test runs with fixed band settings, so this difference does not affect it.

**10.3 Envelope follower (band RMS).** For each band, with the filtered sample $y$:

$$
m[n] = m[n-1] + \kappa\,(y[n]^2 - m[n-1]),\qquad \kappa = 1 - e^{-1/(f_s\,\tau_{\text{env}})},\qquad \text{rms} = \sqrt{m[n]}
$$

where $\tau_{\text{env}} = \max(\text{ENV\_TAU\_MIN\_MS}/1000,\ \text{ENV\_TAU\_PERIODS}/f_c)$ seconds, so low bands average over several periods. Read `rms` at each Frame time.

**10.4 Onset detection.** Keep a slow follower of `rms` with time constant `ONSET_SLOW_TAU_MS`. Emit `onset = 1` when $\text{rms} > \text{ONSET\_RATIO} \times \text{slow}$ and the band's last onset was more than `ONSET_REFRACTORY_MS` ago (measured in audio time).

**10.5 Wave snippet.** Keep a ring buffer per band of the filtered samples (length covering the longest wave window). At each Frame, resample the last $\max(\text{WAVE\_MIN\_MS}/1000,\ \text{WAVE\_PERIODS}/f_c)$ seconds of signal to `WAVE_POINTS` points by linear interpolation.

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

**Defaults (per band, evaluated per Frame, $\Delta t = 1/\text{FRAME\_RATE\_HZ}$):**

1. **Attack/release smoothing** on `level` $x$ to produce $y$:

$$
y \leftarrow y + \alpha\,(x - y),\qquad \alpha = 1 - e^{-\Delta t/\tau},\quad \tau = \begin{cases} \text{ATTACK\_MS}/1000 & x > y \\ \text{RELEASE\_MS}/1000 & x \le y \end{cases}
$$

2. **Adaptive normalization (display only):** track a slow peak follower of $y$; output $y / \max(\text{peak},\ \text{NORM\_FLOOR})$ clamped to $[0, 1]$, with the gain limited to `DISPLAY_GAIN_MAX`.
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

**Added by Phase P:** Export bake, Export conformance data, optional stream address field, a developer toggle for the reference graph. **Later phases:** band count slider (1.3), microphone toggle (1.2), render mode selector (2.1), record button (4.2), preset save/load (4.1). Reserve space but do not build them early.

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

Required: $L_{i \to i\pm1} \ge \text{LEAKAGE\_ADJ\_DB}$ and $L_{i \to i\pm2} \ge \text{LEAKAGE\_FAR\_DB}$. Report all values. Measure at the default `FILTER_ORDER = 4` and also report the `FILTER_ORDER = 2` values, so the effect of the order is visible. Do not hide failures.

> **Revision note 14.1: Expected results at default settings.** Computed with the digital biquad response at 48 kHz (Section 10.1), default bands ($60, 250, 1000, 4000, 12000\text{ Hz}$), $\beta = 0.5$. Every default band is clamped to $Q = 1$ by $Q_{\min}$. The table gives the worst case over all band pairs, not one pair:
>
> | Pair | `FILTER_ORDER = 2` | `FILTER_ORDER = 4` | Target |
> | ----- | ----- | ----- | ----- |
> | Worst adjacent pair (sine at 4 kHz, measured in the 12 kHz band) | $-11.1\text{ dB}$ (fails) | $-22.3\text{ dB}$ | $12\text{ dB}$ |
> | Worst two-away pair (sine at 1 kHz, measured in the 12 kHz band) | $-23.7\text{ dB}$ (fails) | $-47.3\text{ dB}$ | $24\text{ dB}$ |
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
