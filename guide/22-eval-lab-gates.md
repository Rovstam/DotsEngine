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

