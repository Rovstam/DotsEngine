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

