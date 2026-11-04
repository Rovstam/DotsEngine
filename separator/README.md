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

| Clip | Query | Duration | Wall time | Peak RAM | Target quality | Residual | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | |

- **Preferred pass:** 30 s clip and one query in 60 s or less, peak RAM 8 GB or less,
  and the named instrument is clearly audible with acceptable bleed.
- **Conditional pass:** 150 s or less, peak RAM 12 GB or less, and the owner accepts the
  quality.
- **Fail:** more than 300 s, peak RAM above 20 GB, or the target is not recognizable.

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
