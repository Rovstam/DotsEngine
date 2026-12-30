"""All tunables for the DotsEngine DeFormer desktop app."""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "DotsEngine"
DESKTOP_DIR = Path(__file__).resolve().parent

if os.name == "nt":
    DATA_ROOT = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / APP_NAME
else:
    DATA_ROOT = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / APP_NAME

LOG_PATH = DATA_ROOT / "dotsengine-deformer.log"
CACHE_ROOT = DATA_ROOT / "cache-deformer"
DB_PATH = CACHE_ROOT / "dotsengine.sqlite3"
SETTINGS_PATH = DATA_ROOT / "settings-deformer.json"
SCHEMA_VERSION = 1

# Exact output order matching deformer.model.deformer.SLOT_NAMES
STEM_NAMES = (
    "drums",
    "bass",
    "vocals",
    "piano",
    "ac_guitar",
    "e_guitar",
    "wind",
    "pitched_perc",
    "keys",
    "sitar",
    "sfx",
    "strings",
)
STEM_LABELS = {
    "drums": "Drums",
    "bass": "Bass",
    "vocals": "Vocals",
    "piano": "Piano",
    "ac_guitar": "Ac Guitar",
    "e_guitar": "El Guitar",
    "wind": "Wind",
    "pitched_perc": "Pitched Perc",
    "keys": "Keys",
    "sitar": "Sitar",
    "sfx": "SFX",
    "strings": "Strings",
}

META_FILE = "meta.json"
TEMP_PREFIX = ".tmp-"
FLAC_SUBTYPE = "PCM_24"
AUDIO_FILTER = "Audio files (*.mp3 *.wav *.flac *.ogg *.aif *.aiff);;All files (*.*)"

# DeFormer model & separation settings
MODEL_CHECKPOINTS = {
    "deformer_s": "deformer_s.pt",
    "deformer_m": "deformer_m.pt",
    "deformer_paper": "deformer_paper.pt",
    "deformer_paper_adv": "deformer_paper_adv.pt",
}
MODEL_NAME = (os.environ.get("DEFORMER_MODEL") or "deformer_s").strip() or "deformer_s"
DEFORMER_REPO_URL = "https://github.com/facebookresearch/DeFormer"
DEFORMER_HF_BASE_URL = "https://huggingface.co/facebook/DeFormer/resolve/main"
DEFORMER_DIR = Path(os.environ.get("DEFORMER_DIR") or (DESKTOP_DIR / "DeFormer"))
CHECKPOINTS_DIR = Path(os.environ.get("DEFORMER_CHECKPOINTS_DIR") or (DESKTOP_DIR / "checkpoints"))
DEFORMER_CHECKPOINT = os.environ.get("DEFORMER_CHECKPOINT") or ""

SCAN_DEVICE = (os.environ.get("DEFORMER_DEVICE") or "cpu").strip() or "cpu"
SCAN_THREADS = int(os.environ.get("DEFORMER_THREADS") or "4")
SCAN_OVERLAP = float(os.environ.get("DEFORMER_OVERLAP") or "0.5")
SCAN_BATCH_SIZE = int(os.environ.get("DEFORMER_BATCH_SIZE") or "1")
SCAN_ESTIMATE_FACTOR = 4.0


def resolve_checkpoint(model_name: str | None = None) -> str:
    """Resolve a DeFormer checkpoint to an explicit override, local file, or HF URL."""
    override = (DEFORMER_CHECKPOINT or "").strip()
    if model_name is None and override:
        return override

    name = model_name or MODEL_NAME
    if name not in MODEL_CHECKPOINTS:
        valid = ", ".join(MODEL_CHECKPOINTS)
        raise ValueError(f"Unknown DeFormer model {name!r}; expected one of: {valid}")

    filename = MODEL_CHECKPOINTS[name]
    for candidate in (CHECKPOINTS_DIR / filename, DATA_ROOT / "checkpoints" / filename):
        if candidate.is_file():
            return str(candidate)
    return f"{DEFORMER_HF_BASE_URL}/{filename}"


# Audio playback
AUDIO_BLOCKSIZE = 1024
AUDIO_LATENCY = "low"
VOLUME_DEFAULT = 0.8
GAIN_RAMP_MS = 8
SEEK_STEPS = 1000

# Oscilloscope rendering & pitch tracking
SCOPE_FPS = 60
SCOPE_MAX_POINTS = 800
SCOPE_MAX_CANDIDATES = 32
SCOPE_DECIMATION = 4
SCOPE_REF_ALPHA = 0.05
SCOPE_MAX_SEARCH_S = 0.1
PERIOD_UPDATE_S = 0.25
PERIOD_ANALYSIS_SAMPLES = 8192
PERIOD_MIN_HZ = 40.0
PERIOD_MAX_HZ = 1000.0
PERIOD_MIN_CORR = 0.3
GAIN_ATTACK_S = 0.01
GAIN_RELEASE_S = 2.0
GAIN_FLOOR = 0.004
DISPLAY_PEAK = 0.9
LINE_COLOR = (216, 216, 216)
LABEL_COLOR = (150, 150, 150)
GRID_COLOR = (38, 38, 38)
STEM_COLORS = (
    (255, 107, 107),  # drums
    (77, 171, 247),   # bass
    (255, 212, 59),   # vocals
    (81, 207, 102),   # piano
    (255, 146, 43),   # ac_guitar
    (240, 101, 149),  # e_guitar
    (34, 184, 207),   # wind
    (204, 93, 232),   # pitched_perc
    (116, 143, 252),  # keys
    (169, 227, 75),   # sitar
    (56, 217, 169),   # sfx
    (255, 184, 140),  # strings
)

SCOPE_COLUMNS_DEFAULT = 4
SCOPE_COLUMNS_MIN = 1
SCOPE_COLUMNS_MAX = 6
SCOPE_WINDOW_MS_DEFAULT = 30
SCOPE_WINDOW_MS_MIN = 5
SCOPE_WINDOW_MS_MAX = 200
SCOPE_CENTER_DEFAULT = True
SCOPE_COLORS_DEFAULT = False
