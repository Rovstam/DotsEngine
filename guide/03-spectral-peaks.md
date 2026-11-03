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

