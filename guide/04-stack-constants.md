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

