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

