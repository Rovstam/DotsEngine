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

