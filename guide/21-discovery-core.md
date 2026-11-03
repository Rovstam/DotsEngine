## 21. Discovery Core Specification

The discovery core obeys Directive 4 (pure code, no browser API, time from sample counters) and Directive 12 (all constants through `config`). The adapter resamples the mix to `DISC_SR` mono before calling the core.

### 21.1 Spectrogram
Short-time Fourier transform with a Hann window $w$ of length $N = \text{DISC\_FFT}$ and hop $H = \text{DISC\_HOP}$:

$$
X[f,t] = \sum_{n=0}^{N-1} w[n]\, x[n + tH]\, e^{-j 2\pi f n / N}
$$

Magnitude $S[f,t] = |X[f,t]|$. The core uses its own radix-2 FFT (no library).

### 21.2 Log-frequency mapping
Triangular filters spaced `DISC_BINS_PER_OCT` per octave from `DISC_FMIN` to `DISC_FMAX` give the matrix $A$, and

$$
V[k,t] = \left(\sum_f A[k,f]\, S[f,t]\right)^{\gamma}, \qquad \gamma = \text{DISC\_GAMMA}
$$

Log spacing makes the harmonics of a note land on a fixed pattern of bins and shrinks the data.

### 21.3 Harmonic/percussive layers (on by default)
With a median kernel of $2L+1$ frames and bins ($L = \lfloor \text{DISC\_HPSS\_KERNEL}/2 \rfloor$):

$$
M_t[k,t] = \operatorname{median}\{V[k,t-L], \dots, V[k,t+L]\}, \qquad M_f[k,t] = \operatorname{median}\{V[k-L,t], \dots, V[k+L,t]\}
$$

$$
M_{\text{harm}} = \frac{M_t^2}{M_t^2 + M_f^2 + \epsilon}, \qquad M_{\text{perc}} = 1 - M_{\text{harm}}
$$

The tonal layer is $V \odot M_{\text{harm}}$ and the percussive layer $V \odot M_{\text{perc}}$. Each layer is decomposed separately, so drums and tonal sources do not mix.

### 21.4 Non-negative factorization
For each layer, $V \in \mathbb{R}_{\ge 0}^{K_b \times T}$ is factored as $V \approx W H$ with $W \in \mathbb{R}_{\ge 0}^{K_b \times K}$, $H \in \mathbb{R}_{\ge 0}^{K \times T}$ using multiplicative updates for the Kullback-Leibler divergence:

$$
H \leftarrow H \odot \frac{W^{\top}\left(V / (WH)\right)}{W^{\top}\mathbf{1}}, \qquad W \leftarrow W \odot \frac{\left(V / (WH)\right) H^{\top}}{\mathbf{1} H^{\top}}
$$

Initialization is seeded: xorshift32 (Section 14) with `DISC_SEED`, values in $(0.1, 1.1]$. $K$ is `DISC_K_TONAL` for the tonal layer and `DISC_K_PERC` for the percussive layer. Stop after `DISC_ITERS` iterations or when the relative change of the divergence falls below `DISC_TOL`. After each update, scale the columns of $W$ to unit sum and move the scale into $H$. Add $\epsilon$ in divisions.

### 21.5 Component features
For each component $k$: spectral centroid, bandwidth and flatness of $W_{:,k}$ (computed in Hz from the bin centers); **harmonicity** (best match of $W_{:,k}$ to a harmonic comb over candidate fundamentals); and from $H_{k,:}$: **sustain** (low sparsity, long activity) versus **percussiveness** (high sparsity, sharp attacks), and onset density. Features are z-scored over all components of the song.

### 21.6 Grouping into sources
Components of one physical source play different notes, so their raw spectra differ. Grouping therefore uses **envelope features** (centroid, bandwidth, flatness, harmonicity, sustain), not raw spectra. Agglomerative clustering (average linkage) on the weighted feature distance merges components until the distance exceeds `DISC_MERGE_DIST`. Clusters with energy more than `DISC_MIN_ENERGY_DB` below the strongest cluster are dropped. Co-activation terms (components that always start together, or never overlap) are **experimental** and enter only through a logged Gate A iteration.

### 21.7 Activity and lifecycle
For a source $s$ with components $C_s$:

$$
a_s[t] = \sum_{k \in C_s} \lVert W_{:,k} \rVert_1\, H[k,t]
$$

Convert $a_s$ to `rms` and `level` with the Section 9 formula (including `RMS_EPS` and `DB_RANGE`); the core applies no smoothing. Onsets use the Section 10.4 rule on each source's `rms`. An entity is **born** when its level stays above `DISC_BIRTH_LEVEL` for `DISC_MIN_ACTIVE_MS`; `active` follows a hysteresis around that level; it is marked inactive after `DISC_DEATH_MS` below it.

### 21.8 Optional audio reconstruction
Off by default. For source $s$, map component spectra back to linear bins, $\hat V_k[f,t] = (A^{\top} W_{:,k})[f]\, H[k,t]$, and form the mask

$$
M_s[f,t] = \frac{\sum_{k \in C_s} \hat V_k[f,t]}{\sum_{k} \hat V_k[f,t] + \epsilon}
$$

Apply it to the complex mix spectrogram and invert with overlap-add. Used for the reconstruction check (Section 22.3) and optional solo playback.

### 21.9 Work units, progress and cancel
The core cannot read a clock (Directive 4), so work is measured in **units**: one unit is one STFT frame, one median pass or one NMF iteration. API (language-neutral): `discoverCreate(sampleRate, config)`, `feed(samples)`, `finishInput()`, `step(units) -> { done, progress }`, `result() -> SourceSet`. The adapter calls `step` repeatedly, yields to the browser between calls, and stops calling to cancel.

### 21.10 Cost estimate (to be measured, not promised)
For $F \approx 95$ log bins, $T \approx 10^4$ frames (a 4-minute song at the default settings), $K = 24$ and 60 iterations, each iteration costs on the order of $4 \cdot F \cdot T \cdot K \approx 10^8$ operations, so about $6 \cdot 10^9$ for the tonal layer. That suggests seconds to tens of seconds in plain JavaScript. The Lab (Section 22) measures the real time.

### 21.11 Constants (starting values, tuned in the Lab)
| Parameter | Value | Description |
| ----- | ----- | ----- |
| `DISC_SR` | `22050` | Analysis sample rate (Hz) |
| `DISC_FFT` / `DISC_HOP` | `2048` / `512` | STFT size and hop |
| `DISC_GAMMA` | `0.5` | Magnitude compression exponent |
| `DISC_FMIN` / `DISC_FMAX` | `40` / `10000` | Log-frequency range (Hz) |
| `DISC_BINS_PER_OCT` | `12` | Log bins per octave |
| `DISC_HPSS_ON` / `DISC_HPSS_KERNEL` | `true` / `17` | Harmonic/percussive split and median kernel size |
| `DISC_K_TONAL` / `DISC_K_PERC` | `24` / `8` | Components per layer |
| `DISC_ITERS` / `DISC_TOL` | `60` / `1e-4` | NMF iteration limit and stopping tolerance |
| `DISC_SEED` | `12345` | xorshift32 seed |
| `DISC_MERGE_DIST` | `tuned` | Clustering distance threshold (set by Gate A) |
| `DISC_FEATURE_WEIGHTS` | `tuned` | Weights of the five envelope features |
| `DISC_MIN_ENERGY_DB` | `-40` | Drop sources this far below the strongest |
| `DISC_BIRTH_LEVEL` | `0.1` | Level for birth and activity |
| `DISC_MIN_ACTIVE_MS` | `300` | Time above birth level before birth |
| `DISC_DEATH_MS` | `2000` | Time below birth level before inactive |

Changing a default after Gate A has passed is an OWNER change (Directive 14).

