# Stage-2 `other`-Splitter: Cloud GPU Fine-Tuning & ONNX Export Plan

Engineering blueprint for training a lightweight **Stage-2 `other`-Splitter** model that runs after `htdemucs_6s` in DotsEngine and deploys offline as an ONNX model on CPU-only laptops.

---

## 1. Why Stage-2 `other`-Splitter (Not Monolithic 12-Stem)

| Approach | Pros | Cons |
|---|---|---|
| **Stage-2 `other`-Splitter (chosen)** | Keeps `htdemucs_6s`'s already-strong `drums`, `bass`, `vocals`, `guitar`, `piano`. Splits only the `other` stem into 6 focused buckets. **~3× faster/cheaper to train**, smaller model, cleaner gradients. | Two sequential inference passes (`htdemucs_6s` → `other`-splitter). |
| Monolithic 12-stem (DeFormer-like) | Single pass. | Has to re-learn drums/bass/vocals from scratch; much heavier GPU cost; slower on CPU-only laptops. |

Stage-2 output stems (exact order in config & ONNX metadata):

```text
synth_lead, synth_pad, bell_pluck, strings, brass, other_residual
```

Additive invariant: the model is trained so that

$$\sum_{k=1}^{6} \hat{s}_k \approx \text{other}$$

---

## 2. Architecture Choice: SCNet via MSST

- **Model**: **SCNet** (Sparse Compression Network, band-split STFT/time hybrid)
- **Trainer**: ZFTurbo's [Music-Source-Separation-Training (MSST)](https://github.com/ZFTurbo/Music-Source-Separation-Training)
- **Why SCNet**:
  - Exports cleanly to ONNX (`opset 17`) with no custom CUDA ops.
  - Runs roughly **1–2× realtime on CPU-only i3 laptops** (unlike heavy RoFormer / BS-RoFormer / DeFormer models).
  - Compact checkpoint footprint; supports optional dynamic INT8 quantization via ONNX Runtime.

---

## 3. Dataset Recipe

### A. Slakh2100 (primary backbone — 2,100 multitracks)
Download Slakh2100 (`slakh2100_flac_redux`), then run:

```powershell
python training\prepare_slakh_other_dataset.py `
  --slakh-root D:\datasets\slakh2100_flac_redux `
  --out-dir D:\datasets\slakh_other_6s `
  --splits train validation test `
  --sr 44100 `
  --min-rms 0.001
```

This filters out stems that Stage-1 `htdemucs_6s` already separates (`drums`, `piano`, `guitar`, `bass`, `vocals/choir`), sums the remaining General MIDI programs into the 6 Stage-2 buckets, writes 24-bit WAV stems plus an **exact additive** `mixture.wav = sum(6 buckets)`, and saves `manifest.json`.

#### Exact General MIDI Program → Bucket Mapping

| GM Program Range | GM Family | Action / Bucket |
|---|---|---|
| `is_drum: true` | Drums / Percussion kit | Excluded (Stage-1 `drums`) |
| `0–7` | Piano | Excluded (Stage-1 `piano`) |
| `8–15` | Chromatic Percussion (Celesta, Glockenspiel, Music Box, Vibraphone, Marimba, Xylophone, Tubular Bells, Dulcimer) | `bell_pluck` |
| `16–23` | Organ | `synth_pad` |
| `24–31` | Guitar | Excluded (Stage-1 `guitar`) |
| `32–39` | Bass | Excluded (Stage-1 `bass`) |
| `40–51` | Strings & Ensemble | `strings` |
| `52–54` | Choir Aahs, Voice Oohs, Synth Voice | Excluded (Stage-1 `vocals`) |
| `55` | Orchestra Hit | `other_residual` |
| `56–79` | Brass, Reed & Pipe winds | `brass` |
| `80–87` | Synth Lead | `synth_lead` |
| `88–95` | Synth Pad | `synth_pad` |
| `96–103` | Synth Effects / Atmosphere | `synth_pad` |
| `104–111` | Ethnic Plucked (Sitar, Banjo, Shamisen, Koto, Kalimba, etc.) | `bell_pluck` |
| `112–127` | Percussive / Sound Effects | `other_residual` |

### B. MoisesDB (optional studio multitracks)
Add real-world acoustic strings, brass, organs, and synths from MoisesDB to reduce the synthetic MIDI domain gap. Export each track into the same 6-stem + `mixture.wav` directory layout and point MSST's `--data_path` at both folders.

### C. 20–50 EDM / Trance DAW Multitracks (critical!)
Slakh2100 is MIDI-rendered with virtual instruments that lack modern supersaw leads, sidechained trance pads, layered plucks, and white-noise risers. For dense electronic mixes (such as *salvation*), add **20–50 real EDM/trance DAW stem exports** grouped into the same 6 buckets (`synth_lead`, `synth_pad`, `bell_pluck`, `strings`, `brass`, `other_residual`) and oversample them during training.

---

## 4. Cloud GPU Setup & Cost Estimate

- **Recommended hardware**: 1× **RTX 4090 (24 GB)** or **A100 (40/80 GB)**
- **Providers**: RunPod, Vast.ai, or Google Colab Pro
- **Typical hourly rate**: **\$0.40 – \$1.50 / hr**
- **Fine-tuning time**: **4 – 10 hours** (120 epochs on Slakh `other` + EDM stems with AMP fp16)
- **Estimated total cost**: **\$3 – \$10**

### Setup & Training Commands (Linux Cloud Pod)

```bash
git clone https://github.com/ZFTurbo/Music-Source-Separation-Training.git msst
cd msst
pip install -r requirements.txt

# Copy our config and start training
cp /path/to/DotsEngine/training/configs/scnet_other_splitter.yaml configs/

python train.py \
  --model_type scnet \
  --config_path configs/scnet_other_splitter.yaml \
  --data_path /workspace/datasets/slakh_other_6s/train \
  --valid_path /workspace/datasets/slakh_other_6s/validation \
  --results_path /workspace/runs/scnet_other_splitter \
  --device_ids 0 \
  --num_workers 8
```

To resume or fine-tune from a checkpoint:

```bash
python train.py \
  --model_type scnet \
  --config_path configs/scnet_other_splitter.yaml \
  --start_check_point /workspace/runs/scnet_other_splitter/last_scnet.ckpt \
  --data_path /workspace/datasets/slakh_other_6s/train /workspace/datasets/edm_other_6s/train \
  --valid_path /workspace/datasets/slakh_other_6s/validation \
  --results_path /workspace/runs/scnet_other_splitter_edm \
  --device_ids 0
```

---

## 5. Validation Gates

Before exporting to ONNX and shipping into DotsEngine, verify all three gates:

1. **Objective metrics (held-out `test` split)**:
   - Measure **SI-SDR** and **SDR** per stem (`synth_lead`, `synth_pad`, `bell_pluck`, `strings`, `brass`, `other_residual`) and macro average.
   - Gate: clear positive SI-SDR improvement over baseline/zero-masking and no collapsed stem bucket.
2. **Ear check on dense EDM/trance mixes**:
   - **Synth cohesion**: a main supersaw lead stays together in `synth_lead` (not smeared across `synth_pad` and `other_residual`).
   - **Bleed check**: minimal pumping kick/bass bleed leaking from imperfect Stage-1 `other` separation.
   - **Transient preservation**: `bell_pluck` keeps sharp attack transients without metallic phasiness.
3. **Additivity sanity check**:
   - Re-sum the 6 predicted stems and verify `sum(stems) ≈ other` (low reconstruction error, no clipping).

---

## 6. ONNX Export & Offline Deployment into DotsEngine

### Export FP32 + Verify Numerical Parity

```bash
python training/export_to_onnx.py \
  --checkpoint /workspace/runs/scnet_other_splitter_edm/best_scnet.ckpt \
  --config training/configs/scnet_other_splitter.yaml \
  --out scnet_other_splitter.onnx \
  --model-type scnet \
  --opset 17 \
  --chunk-samples 485100 \
  --verify
```

### Optional Dynamic INT8 Quantization (lower RAM, faster i3 CPU)

```bash
python training/export_to_onnx.py \
  --checkpoint /workspace/runs/scnet_other_splitter_edm/best_scnet.ckpt \
  --config training/configs/scnet_other_splitter.yaml \
  --out scnet_other_splitter_int8.onnx \
  --model-type scnet \
  --opset 17 \
  --chunk-samples 485100 \
  --quantize-int8 \
  --verify
```

Each export writes a sibling `<model>.meta.json` containing `stems`, `sample_rate`, `chunk_samples`, `opset`, `quantized`, and parity metrics (`max_abs_diff`, `mean_abs_diff`).

### Deploy into DotsEngine

1. Copy the exported model and metadata file into:
   - `desktop/checkpoints/scnet_other_splitter.onnx` (or `scnet_other_splitter_int8.onnx`)
   - `desktop/checkpoints/scnet_other_splitter.meta.json`
2. Register the Stage-2 model in `desktop/config.py`:
   - Add its stem labels to `STEM_LABELS` (`synth_lead`, `synth_pad`, `bell_pluck`, `strings`, `brass`, `other_residual`).
   - Add an entry in `MODELS` pointing `checkpoint` to `"scnet_other_splitter.onnx"` with a dedicated ONNX Stage-2 backend entry (once the Stage-2 runner is wired up in the desktop backend).
3. Benchmark end-to-end wall-clock runtime and RAM usage on a CPU-only i3 laptop against a 3-minute track before switching the default preset.
