# Stage-2 Banquet Setup (Optional Query-by-Example Instrument Extractor)

DotsEngine uses `htdemucs_6s` as its fast default Stage-1 separator. **Banquet**
(`kwatcharasupat/query-bandit`) is an optional Stage-2 extractor that pulls a
specific instrument (for example, a lead synth or solo horn) out of any stem
(such as `other`) using a short reference audio clip.

## Windows CPU Setup

1. **Clone `query-bandit`** into `separator/query-bandit`:
   ```powershell
   git clone https://github.com/kwatcharasupat/query-bandit separator/query-bandit
   ```

2. **Create an isolated virtual environment** at `separator/.venv-banquet`:
   ```powershell
   python -m venv separator\.venv-banquet
   separator\.venv-banquet\Scripts\python.exe -m pip install --upgrade pip
   separator\.venv-banquet\Scripts\python.exe -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
   separator\.venv-banquet\Scripts\python.exe -m pip install soundfile numpy
   separator\.venv-banquet\Scripts\python.exe -m pip install -r separator\query-bandit\requirements.txt
   ```

3. **Download the pretrained checkpoint** (`ev-pre-aug.ckpt`) from Zenodo:
   - URL: https://zenodo.org/records/13694558
   - Place it at: `separator/checkpoints/ev-pre-aug.ckpt`

4. **Optional environment overrides** (if you store files elsewhere):
   - `BANQUET_DIR` — path to the cloned `query-bandit` directory
   - `BANQUET_PYTHON` — path to the venv Python executable
   - `BANQUET_CHECKPOINT` — path to `ev-pre-aug.ckpt`
   - `BANQUET_DEVICE` — `cpu` (default) or `cuda`
   - `BANQUET_TIMEOUT_S` — subprocess timeout in seconds (default `900`)

DotsEngine checks these paths read-only and never downloads weights automatically.
