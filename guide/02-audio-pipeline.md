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

