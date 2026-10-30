# DotsEngine: AI Agent Architecture & Planning Guide

Welcome to **DotsEngine**, a client-side, zero-dependency Web Audio API visualization engine. This document serves as the master specification, architecture diagram, operational context, and roadmap for autonomous AI agents and human contributors extending this system.

## 1. Project Identity & Core Vision

**DotsEngine** is an isolated multi-band audio visualizer engine built to deliver content-aware, highly focused visual responses to sound. Unlike standard visualizers that pass a full frequency spectrum into a single visual buffer, DotsEngine splits incoming audio signals into distinct, bandpass-filtered audio paths. Each visual channel (or "dot stream / band line") operates on its own dedicated audio node topology.

### Core Architecture Principles

1. **Frequency Isolation:** Sounds in low-frequency bands (e.g., kick drum) must not bleed into mid- or high-frequency visual channels. Every channel runs its own `BiquadFilterNode` bandpass filter and independent `AnalyserNode`.

2. **Data-Driven Peak Allocation:** The engine dynamically analyzes audio tracks prior to playback to locate dominant spectral energy peaks ($f_c$) and automatically configures filter channels around those peaks.

3. **AI Color Intelligence:** Integrated with Google Gemini via structured JSON schema outputs to automatically curate color palettes tailored to the track's band layout.

4. **Zero-Build Single-File Portability:** All application logic (HTML5 Structure, Tailwind CSS styling, Web Audio API graph, Canvas 2D render loop, and Gemini API connectors) resides inside a single standalone executable `.html` file. No build step is required. External runtime dependencies are limited to CDN assets (Tailwind CSS, Inter font) and the Gemini API.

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

## 3. Dynamic Spectral Peak Detection

Before or during playback, DotsEngine executes a short broad spectrum scan using the `mainAnalyserNode` to determine where energy is centered:

1. **Sampling:** Collects frequency bin data over an analysis window ($\tau = 3000\text{ ms}$).

2. **Smoothing:** Applies a moving window average across bins:
   

   $$
   S[i] = \frac{1}{2k+1} \sum_{j=i-k}^{i+k} A[j]
   $$

   
   where $k = 2$ (5-bin window).

3. **Local Maxima Detection:** Identifies peaks where $S[i] > S[i-1]$ and $S[i] > S[i+1]$ above noise floor threshold ($\epsilon = 10$).

4. **Bin-to-Hertz Conversion:** Converts bin index $i$ to center frequency $f_c$:
   

   $$
   f_c = i \times \frac{f_{\text{Nyquist}}}{N_{\text{bins}}} = i \times \frac{f_{\text{sample}} / 2}{\text{MAIN\_ANALYSER\_FFT\_SIZE} / 2}
   $$

5. **Re-tuning:** Reconfigures $N$ parallel `BiquadFilterNode` instances to these center frequencies.

## 4. Technical Stack & Configuration Constants

| Parameter | Value | Description | 
| ----- | ----- | ----- | 
| **Frameworks** | Tailwind CSS (CDN), Inter Font | CDN-loaded styling and typography; no build step | 
| **Audio API** | Web Audio API (`AudioContext`, `BiquadFilterNode`) | Native high-performance audio processing | 
| **Render Engine** | HTML5 Canvas 2D Context (WebGL only for 3D modes) | High-frame-rate oscilloscope line renderer | 
| **AI Model** | Gemini API | Generates structured JSON color palettes | 
| `TARGET_NUM_BANDS` | `5` | Default number of frequency isolation bands |
| `MIN_BANDS` | `2` | Lower bound for band count |
| `MAX_BANDS` | `10` | Upper bound for band count | 
| `ANALYSIS_DURATION_MS` | `3000` | Audio sampling window for peak discovery | 
| `FFT_SIZE` | `256` | FFT size for per-band isolator analysers | 
| `MAIN_ANALYSER_FFT_SIZE` | `512` | Broad spectrum FFT size for overall track scan | 

## 5. Gemini API Data Model & Schema

DotsEngine communicates with the Gemini API to request palettes matching the band count.

### Request Configuration

* **Model:** Gemini API (JSON output mode, see schema below)

* **MIME Type:** `application/json`

* **JSON Schema Enforcement** (generated at runtime, where $N$ is the current band count clamped to `MIN_BANDS`–`MAX_BANDS`):

```
{
  "type": "ARRAY",
  "items": { "type": "STRING" },
  "minItems": N,
  "maxItems": N
}

```

### Prompt Template

```
Generate a JSON array of exactly {N} distinct hex color codes suitable for a vibrant music visualization. Ensure each string is a valid hex color code starting with '#'.

```

### Response Validation

Each returned string must match `/^#[0-9A-Fa-f]{6}$/`, and the array length must equal $N$. If either check fails, discard the response and use `bandColorsGlobal` (Rule 5). Do not rely on the schema alone.

## 6. Development Directives & Rules for Agents

When generating, modifying, or refactoring code within DotsEngine, agents **must** comply with the following instructions:

1. **Single-File Integrity:** Do NOT create external `.js` or `.css` files. All Tailwind configurations, inline scripts, canvas shaders/render loops, and HTML markup MUST stay inside one single `.html` document.

2. **LaTeX Mathematical Formats:** All mathematical formulas in documentation or explanations must use LaTeX notation ($f_c$, $Q$, $\text{FFT\_SIZE}$).

3. **Browser Audio Policy Handling:** `AudioContext` instances start in a `'suspended'` state in modern browsers. Always attach `audioContext.resume()` handlers to direct user input events (`click`, `play`).

4. **Non-Blocking API Calls:** Gemini API requests must execute asynchronously (`async/await`) without blocking the main canvas rendering thread or audio playback.

5. **Graceful Fallbacks:** If the Gemini API call fails, times out, or lacks an API key, fallback immediately to default color palettes (`bandColorsGlobal`) without disrupting playback.

## 7. Master Roadmap & Backlog for Autonomous Agents

Agents taking on feature developments should select from these prioritized modules:

### Phase 1: Engine Core & Audio Processing

* \[ \] **Task 1.1: Automatic Dynamic** $Q$ **Bandwidth Tuning**

  * *Objective:* Compute filter quality factor $Q$ dynamically from adjacent peak spacing. Spacing $s_i$ sets the target bandwidth $\Delta f_i$, scaled by an overlap factor $\beta$ (default $0.5$, tunable):
    

    $$
    s_i = f_{c, i+1} - f_{c, i}, \quad \Delta f_i = \beta \cdot s_i, \quad Q_i = \frac{f_{c,i}}{\Delta f_i}
    $$

* \[ \] **Task 1.2: Real-Time Microphone Input Stream**

  * *Objective:* Add toggle for `navigator.mediaDevices.getUserMedia({ audio: true })` to process live microphone inputs through the bandpass filter graph.

  * *Routing:* Mic input must not reach `audioContext.destination` by default, to prevent feedback. Mic mode either bypasses the monitor path or requires headphones.

* \[ \] **Task 1.3: Dynamic Band Count Slider**

  * *Objective:* Allow users to adjust channel count $N \in [2, 10]$ in real-time with automatic node reconstruction.

### Phase 2: Canvas Rendering & Shader Extensions

* \[ \] **Task 2.1: Multi-Mode Render Engine**

  * *Objective:* Introduce visual mode selector:

    1. *Oscilloscope Lines* (Baseline)

    2. *Circular Dynamic Radial Ring*

    3. *Dot-Matrix Particle Burst* (Particles emitted when channel energy exceeds threshold)

    4. *3D Waveform Mesh* (WebGL; separate render path from the Canvas 2D modes)

* \[ \] **Task 2.2: Transient Smoothing (LERP Interpolation)**

  * *Objective:* Apply frame-rate-independent linear interpolation to smooth sudden transients, with $\alpha = 1 - e^{-\Delta t / \tau}$, frame time $\Delta t$, and time constant $\tau = 50\text{ ms}$ (default):
    

    $$
    Y_{\text{rendered}} = Y_{\text{prev}} + \alpha \cdot (Y_{\text{target}} - Y_{\text{prev}})
    $$

### Phase 3: Advanced AI Capabilities

* \[ \] **Task 3.1: Audio Genre & Mood Classification via Gemini**

  * *Objective:* Send spectral telemetry (peak distribution, centroid) to Gemini to detect song genre and adapt canvas background shaders (e.g., Cyberpunk, Lo-Fi Neon, Pastel).

* \[ \] **Task 3.2: AI-Generated Canvas Shader Effects**

  * *Objective:* Request canvas overlay blend modes and glow intensities tailored to audio characteristics.

### Phase 4: Persistence & Exporting

* \[ \] **Task 4.1: Custom Preset Storage**

  * *Objective:* Save/load custom EQ curves, channel definitions, and color themes in `localStorage`.

* \[ \] **Task 4.2: Canvas Video Recorder**

  * *Objective:* Capture the canvas with `canvas.captureStream()` and record with `MediaRecorder` to WebM. Recorded audio must come from a `MediaStreamAudioDestinationNode` tapped from the graph, not from the speaker output.

## 8. Quickstart for Autonomous Agents

To start working on DotsEngine:

1. Locate the single visualizer file in the workspace.

2. Review the audio node graph setup inside `initAudioContext()` and `setupBandFiltersAndAnalysers()`.

3. Check the `draw()` loop for canvas rendering and `generateAiColorPalette()` for AI interaction.

4. Pick a task from **Section 7: Master Roadmap** and implement changes while keeping the code completely contained within the single `.html` structure.