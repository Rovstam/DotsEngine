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

