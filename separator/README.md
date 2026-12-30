# DotsEngine separator spike (owner-run)

This folder is the **owner-run feasibility spike** for text-queried instrument isolation
(AudioSep first). It is not imported by `any-instrument/`, and it is not the app. Read
`guide/24-desktop-stem-expansion.md` before using it.

Agents never install or run this folder. The owner runs the commands below and records
wall time, peak RAM and listening quality.

## Why this exists

The archived 4-stem app is the speed fallback (owner move, 2026-11-03). The product goal
is arbitrary instrument isolation, so the next step is to test whether a text-queried
model is practical on this CPU before any UI or quality claim.

## Setup (Python 3.11 or 3.12, not 3.14)

Run these from the **repository root** (`DotsEngine/`), not from inside `separator/`.
If AudioSep is already cloned, skip the clone.

1. Create a separate environment outside the any-instrument app's Python 3.14 environment:

   ```powershell
   py -3.12 -m venv separator/.venv
   separator\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   ```

   In Git Bash, activation is `source separator/.venv/Scripts/activate`.

2. Install CPU-only PyTorch (do not use the default CUDA wheels on this machine):

   ```powershell
   pip install torch torchaudio torchvision --index-url https://download.pytorch.org/whl/cpu
   ```

3. Clone AudioSep into `separator/AudioSep`:

   ```powershell
   git clone --depth 1 https://github.com/Audio-AGI/AudioSep separator/AudioSep
   ```

   AudioSep has **no `requirements.txt`** (upstream ships a conda `environment.yml`).
   Install what its inference path imports:

   ```powershell
   pip install librosa soundfile scipy numpy pyyaml torchlibrosa transformers `
               lightning huggingface_hub timm h5py braceexpand pandas webdataset `
               pillow wget tqdm
   ```

4. Install the CLI dependencies:

   ```powershell
   pip install -r separator/requirements.txt
   ```

5. Download **both** checkpoints from
   <https://huggingface.co/spaces/Audio-AGI/AudioSep/tree/main/checkpoint>
   into `separator/AudioSep/checkpoint/`:

   - `audiosep_base_4M_steps.ckpt` (about 1.26 GB) — the separation model.
   - `music_speech_audioset_epoch_15_esc_89.98.pt` (about 2.35 GB) — the CLAP
     query encoder. `run.py` stops with the expected path if it is missing.

   AudioSep's `CLAP_Encoder` hardcodes `checkpoint/<clap file>` relative to the
   working directory, so `run.py` runs from `separator/AudioSep/`. That is why
   both files live there and not in `separator/checkpoints/`.

6. Confirm the license of both checkpoints before use. The code license (MIT)
   and the weight licenses can differ.

## Run

```powershell
python separator/run.py `
  --input "C:\path\to\clip-30s.wav" `
  --query "saxophone" `
  --out "separator\out\saxophone"
```

Useful options:

- `--audiosep-dir` if AudioSep is not in `separator/AudioSep`
- `--checkpoint` if the weights are elsewhere
- `--device cpu` to force CPU, or `--device cuda`
- `--config` for a different AudioSep YAML

The script prints JSON lines for each stage and writes:

- `target.flac` — the queried instrument, resampled to the source rate
- `residual.flac` — `mix - target`, same length and sample rate
- `meta.json` — query, model, timings, sample rates, peak RAM, source hash

Run three or four clips: saxophone, electric or acoustic guitar, piano, and one dense
mix. Use 15 to 30 second clips. One query per run. Use a new `--out` folder per run; the
script overwrites its own three output files there.

## Pass criteria (from Section 24.3)

Record the numbers here after the run. A claim without a number is not a pass.

Measured 2026-11-10 on the owner machine (i3-10110U, 2 cores, 23.8 GB RAM, CPU only,
torch 2.15.0+cpu, Python 3.12.10). Clip: `Dump/scripts/bench/clip.wav`, 30.00 s, 44.1 kHz
stereo (an excerpt of "Blood Drain -Again-"). Each row is a separate process, so each
includes model and import time.

| Clip | Query | Duration | Wall time | Peak RAM | Target quality | Residual | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| clip.wav | electric guitar | 30 s | 88.1 s / 50.8 s via app | 6919 MB | loudest target (-15.6 dBFS RMS), mid-centred (2364 Hz), 0.75 corr. with mix | -13.5 dBFS RMS | numbers pass; **owner listening pending** |
| clip.wav | drums | 30 s | 59.5 s | 6919 MB | -22.7 dBFS, high-centred (4930 Hz) | -11.9 dBFS | numbers pass; owner listening pending |
| clip.wav | bass | 30 s | 59.8 s | 6918 MB | -22.4 dBFS, **46.9% above 4 kHz** — not bass-like | -11.7 dBFS | **suspect**; owner listening pending |
| clip.wav | vocals | 30 s | 57.9 s | 6918 MB | -24.5 dBFS, mid-centred (1975 Hz) | -11.4 dBFS | numbers pass; owner listening pending |
| clip.wav | saxophone | 30 s | 61.1 s | n/a (psutil added later) | -24.7 dBFS, mid-centred (1625 Hz) | -11.3 dBFS | no saxophone in the clip; only a "does it return silence" check |

All five runs: `reconstruction_max_abs` 3e-08 to 6e-08 (target + residual reconstructs the
mix), so the alignment contract holds.

Interpretation limits: these are level and spectral measurements, not a listening test.
Only the owner can mark "target quality". The `bass` row is the one objective anomaly: a
bass query returned a target whose energy is mostly above 4 kHz, which is not a bass
guitar. Do not treat AudioSep as passing until the owner has listened.

- **Preferred pass:** 30 s clip and one query in 60 s or less, peak RAM 8 GB or less,
  and the named instrument is clearly audible with acceptable bleed.
- **Conditional pass:** 150 s or less, peak RAM 12 GB or less, and the owner accepts the
  quality.
- **Fail:** more than 300 s, peak RAM above 20 GB, or the target is not recognizable.

Against the criteria: CPU time and RAM are inside the **preferred** band (about 58 to 61 s
per query once warm, 6.9 GB). Quality is unjudged.

## Notes

- AudioSep infers at 32 kHz. `run.py` resamples `target` back to the source rate and keeps
  `target + residual` aligned with the original mix. If that sum drifts, stop: the
  alignment contract is broken.
- `run.py` itself has no network code. Two dependencies do:
  - `RobertaTokenizer.from_pretrained("roberta-base")` downloads the tokenizer
    from Hugging Face on first run (a few MB) into the user's HF cache.
  - `huggingface_hub` is imported by AudioSep's model class.

  Run once with network access, then the tokenizer is cached. If offline use
  matters, copy the HF cache into the separator environment deliberately.
- The checkpoint license is the owner's check; code and weights can differ.
- If `pipeline` cannot be imported, the missing package is usually named in the
  traceback; install it with the separator's pip.
- Keep `separator/` out of `any-instrument/`. PyTorch and model runtimes do not go into
  the Python 3.14 app environment.

## Compatibility patches (2026-11-10)

AudioSep was written for Python 3.10, torch 1.13, numpy 1.23, transformers 4.28 and
timm 0.3.2. Running it on Python 3.12 with a current CPU stack needed four changes:

1. **`ftfy` is missing upstream.** `models/CLAP/open_clip/tokenizer.py` imports it but no
   environment file lists it. `pip install ftfy`.
2. **`torch.load` refuses old pickles.** PyTorch 2.6+ defaults `weights_only=True`.
   `run.py` sets `TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1`; it is only safe because both
   checkpoints are verified against the published SHA-256 below.
3. **`pipeline.inference` was renamed.** `run.py` imports `inference` and falls back to
   `separate_audio`.
4. **The CLAP checkpoint no longer loads strictly.** Modern transformers dropped
   `text_branch.embeddings.position_ids`, so `models/CLAP/open_clip/factory.py` uses
   `load_state_dict(ckpt, strict=False)`. A fresh `git clone` must repeat this one-line
   edit; it is marked with a `DotsEngine patch` comment.

Verified checkpoint SHA-256 (from the Hugging Face LFS metadata):

- `audiosep_base_4M_steps.ckpt`:
  `f8cda01bfd0ebd141eef45d41db7a3ada23a56568465840d3cff04b8010ce82c`
- `music_speech_audioset_epoch_15_esc_89.98.pt`:
  `51c68f12f9d7ea25fdaaccf741ec7f81e93ee594455410f3bca4f47f88d8e006`

## Measured behaviour worth knowing

- **The model is mono.** `target.flac` has identical left and right channels, so
  `residual = stereo mix - mono target`. The residual therefore carries the stereo
  difference as well as the "other" instruments. Do not describe the residual as a clean
  complement of a stereo target.
- **The query encoder is built twice.** `models/audiosep.py` instantiates a
  `CLAP_Encoder()` as a *class-definition default*, so importing `pipeline` loads the
  2.35 GB CLAP checkpoint, and `build_audiosep` loads it again. It costs several seconds
  and RAM but is harmless. Do not "fix" it inside the AudioSep clone without recording it.
- **Outputs can clip.** Every run peaked between 1.005 and 1.036 after resampling, so
  `run.py` clipped by up to 3.6%. The warning is emitted on the `clipping_warning` stage.
- **Import time is not in `model_load_seconds`.** `wall_seconds` includes the Python
  import of torch and transformers (roughly 20 to 55 s), so wall time is the number to
  quote for the gate.
