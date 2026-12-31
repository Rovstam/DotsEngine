"""All tunables for the DotsEngine desktop app (Demucs fast CPU default + optional DeFormer)."""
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
PROJECTS_DIR = DATA_ROOT / "projects"
SCHEMA_VERSION = 1

# Exact output order matching deformer.model.deformer.SLOT_NAMES
DEFORMER_STEMS = (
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
DEMUCS_4_STEMS = ("drums", "bass", "other", "vocals")
DEMUCS_6_STEMS = ("drums", "bass", "other", "vocals", "guitar", "piano")
STEM_NAMES = DEFORMER_STEMS

STEM_LABELS = {
    "drums": "Drums",
    "drums_low": "Drums Low",
    "drums_high": "Drums High",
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
    "other": "Other",
    "other_harm": "Other Harm",
    "other_perc": "Other Perc",
    "guitar": "Guitar",
}

_STEM_SUFFIX_LABELS = (
    ("_left", "L"),
    ("_center", "C"),
    ("_right", "R"),
    ("_harm", "Harm"),
    ("_perc", "Perc"),
    ("_low", "Low"),
    ("_high", "High"),
    ("_residual", "Residual"),
)

META_FILE = "meta.json"
TEMP_PREFIX = ".tmp-"
FLAC_SUBTYPE = "PCM_24"
AUDIO_FILTER = "Audio files (*.mp3 *.wav *.flac *.ogg *.aif *.aiff);;All files (*.*)"

# Supported models & separation backends (Demucs fast CPU default, DeFormer optional)
MODELS: dict[str, dict] = {
    "htdemucs_6s": {
        "label": "Demucs htdemucs_6s (6 stems, fast CPU, default)",
        "backend": "demucs",
        "stems": DEMUCS_6_STEMS,
        "checkpoint": None,
        "estimate_factor": 1.2,
    },
    "htdemucs": {
        "label": "Demucs htdemucs (4 stems, fast CPU)",
        "backend": "demucs",
        "stems": DEMUCS_4_STEMS,
        "checkpoint": None,
        "estimate_factor": 1.3,
    },
    "deformer_s": {
        "label": "DeFormer-S (12 stems, slow on CPU)",
        "backend": "deformer",
        "stems": DEFORMER_STEMS,
        "checkpoint": "deformer_s.pt",
        "estimate_factor": 22.0,
    },
    "deformer_m": {
        "label": "DeFormer-M (12 stems, very slow on CPU)",
        "backend": "deformer",
        "stems": DEFORMER_STEMS,
        "checkpoint": "deformer_m.pt",
        "estimate_factor": 65.0,
    },
    "deformer_paper": {
        "label": "DeFormer Paper (12 stems, very slow on CPU)",
        "backend": "deformer",
        "stems": DEFORMER_STEMS,
        "checkpoint": "deformer_paper.pt",
        "estimate_factor": 65.0,
    },
    "deformer_paper_adv": {
        "label": "DeFormer Paper Adv (12 stems, very slow on CPU)",
        "backend": "deformer",
        "stems": DEFORMER_STEMS,
        "checkpoint": "deformer_paper_adv.pt",
        "estimate_factor": 65.0,
    },
}
MODEL_CHECKPOINTS = {
    name: info["checkpoint"]
    for name, info in MODELS.items()
    if info["backend"] == "deformer"
}
MODEL_NAME = (
    os.environ.get("DOTSENGINE_MODEL") or os.environ.get("DEFORMER_MODEL") or "htdemucs_6s"
).strip() or "htdemucs_6s"
DEMUCS_PROVIDER = (os.environ.get("DEMUCS_PROVIDER") or "cpu").strip() or "cpu"

# Dynamic Stems DSP post-processing
DYNAMIC_STEMS_DEFAULT = True
DYNAMIC_MAX_STEMS = 12
DYNAMIC_MIN_RMS = 0.004          # ~ -48 dBFS absolute floor
DYNAMIC_REL_RATIO = 0.04         # ~ -28 dB relative to full mix RMS
DYNAMIC_SPLIT_MIN_RATIO = 0.15   # sub-stem must be >= 15% of parent RMS to keep split
DYNAMIC_DRUMS_CROSSOVER_HZ = 180.0
DYNAMIC_STEREO_SIDE_RATIO = 0.25 # side/mid RMS ratio needed to attempt stereo L/C/R split
DYNAMIC_STFT_NFFT = 2048
DYNAMIC_STFT_HOP = 512
DYNAMIC_HPSS_KERNEL = 17
DYNAMIC_CACHE_DIRNAME = "dynamic"
DYNAMIC_CACHE_VERSION = 1

# Stage-2 Banquet query-by-example instrument extraction (optional complementary tool)
INSTRUMENTS_DIR = DATA_ROOT / "instruments"
STAGE2_CACHE_DIRNAME = "stage2"
STAGE2_CACHE_VERSION = 1
BANQUET_REPO_URL = "https://github.com/kwatcharasupat/query-bandit"
BANQUET_ZENODO_URL = "https://zenodo.org/records/13694558"
BANQUET_DIR = Path(
    os.environ.get("BANQUET_DIR") or (DESKTOP_DIR.parent / "separator" / "query-bandit")
)
BANQUET_PYTHON = Path(
    os.environ.get("BANQUET_PYTHON")
    or (
        DESKTOP_DIR.parent
        / "separator"
        / ".venv-banquet"
        / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
)
BANQUET_WORKER = DESKTOP_DIR.parent / "separator" / "banquet_run.py"
BANQUET_CHECKPOINT = Path(
    os.environ.get("BANQUET_CHECKPOINT")
    or (DESKTOP_DIR.parent / "separator" / "checkpoints" / "ev-pre-aug.ckpt")
)
BANQUET_DEVICE = (os.environ.get("BANQUET_DEVICE") or "cpu").strip() or "cpu"
BANQUET_TIMEOUT_S = int(os.environ.get("BANQUET_TIMEOUT_S") or "3600")

# PaSST OpenMIC instrument tagger (uses separator/.venv-banquet subprocess)
TAGGER_SCRIPT = DESKTOP_DIR.parent / "tag_instruments.py"
TAGGER_CACHE_DIRNAME = "tags"
TAGGER_CACHE_VERSION = 1
TAGGER_DEFAULT_THRESHOLD = 0.35
TAGGER_DEFAULT_HOP_S = 10.0
TAGGER_DEFAULT_MIN_WINDOWS = 2
TAGGER_TIMEOUT_S = int(os.environ.get("TAGGER_TIMEOUT_S") or "1800")

# Stage-2 Sub-Instrument Discovery & Cross-Box Isolation (pure-NumPy NMF)
SUBINST_NMF_NFFT = 2048
SUBINST_NMF_HOP = 512
SUBINST_MAX_COMPONENTS = 4
SUBINST_NMF_MAX_FRAMES = 1200
SUBINST_NMF_ITERS = 35
SUBINST_PREVIEW_SECONDS = 3.0
SUBINST_MIN_ENERGY_SHARE = 0.04
SUBINST_DEFAULT_DONOR_BASES = (
    "other",
    "guitar",
    "ac_guitar",
    "e_guitar",
    "piano",
    "keys",
    "strings",
    "wind",
    "sitar",
)

# LLM Director (CLI-first + optional OpenAI-compatible HTTP API)
LLM_PROVIDERS: tuple[tuple[str, str], ...] = (
    ("opencode", "OpenCode CLI (opencode)"),
    ("junie", "Junie CLI (junie)"),
    ("gemini", "Gemini CLI (gemini)"),
    ("claude", "Claude Code CLI (claude)"),
    ("codex", "Codex CLI (codex)"),
    ("custom_cli", "Custom CLI Command"),
    ("http_api", "HTTP API (OpenAI-compatible / Ollama)"),
)
LLM_PROVIDER_DEFAULT = (os.environ.get("DOTSENGINE_LLM_PROVIDER") or "opencode").strip() or "opencode"
LLM_MODEL_DEFAULT = (os.environ.get("DOTSENGINE_LLM_MODEL") or "").strip()
LLM_CUSTOM_CMD_DEFAULT = (os.environ.get("DOTSENGINE_LLM_CLI") or "").strip()
LLM_HTTP_BASE_URL_DEFAULT = (
    os.environ.get("DOTSENGINE_LLM_BASE_URL") or "http://localhost:11434/v1"
).strip()
LLM_HTTP_API_KEY_DEFAULT = (os.environ.get("DOTSENGINE_LLM_API_KEY") or "").strip()
LLM_TIMEOUT_S = int(os.environ.get("DOTSENGINE_LLM_TIMEOUT_S") or "90")

DEFORMER_REPO_URL = "https://github.com/facebookresearch/DeFormer"
DEFORMER_HF_BASE_URL = "https://huggingface.co/facebook/DeFormer/resolve/main"
DEFORMER_DIR = Path(os.environ.get("DEFORMER_DIR") or (DESKTOP_DIR / "DeFormer"))
CHECKPOINTS_DIR = Path(os.environ.get("DEFORMER_CHECKPOINTS_DIR") or (DESKTOP_DIR / "checkpoints"))
DEFORMER_CHECKPOINT = os.environ.get("DEFORMER_CHECKPOINT") or ""

SCAN_DEVICE = (os.environ.get("DEFORMER_DEVICE") or "cpu").strip() or "cpu"
SCAN_THREADS = int(os.environ.get("DEFORMER_THREADS") or "4")
SCAN_THREADS_MIN = 1
SCAN_THREADS_MAX = max(1, os.cpu_count() or 4)
SCAN_OVERLAP = float(os.environ.get("DEFORMER_OVERLAP") or "0.25")
SCAN_OVERLAP_CHOICES = (
    (0.5, "0.50 (best quality)"),
    (0.25, "0.25 (balanced, 1.5x faster)"),
    (0.0, "0.00 (fastest, 2x faster)"),
)
SCAN_BATCH_SIZE = int(os.environ.get("DEFORMER_BATCH_SIZE") or "1")
SCAN_ESTIMATE_FACTOR = 4.0


def model_info(model_name: str | None = None) -> dict:
    """Return registry metadata for model_name (or default MODEL_NAME)."""
    name = model_name or MODEL_NAME
    if name not in MODELS:
        valid = ", ".join(MODELS)
        raise ValueError(f"Unknown model {name!r}; expected one of: {valid}")
    return MODELS[name]


def model_backend(model_name: str | None = None) -> str:
    """Return the backend identifier ('deformer' or 'demucs') for model_name."""
    return model_info(model_name)["backend"]


def model_stems(model_name: str | None = None) -> tuple[str, ...]:
    """Return the ordered stem tuple for model_name."""
    return model_info(model_name)["stems"]


def model_estimate_factor(model_name: str | None = None) -> float:
    """Return the estimated scan-time multiplier for model_name."""
    return float(model_info(model_name)["estimate_factor"])


def stem_label(name: str) -> str:
    """Return the human-readable display label for a stem name."""
    if name in STEM_LABELS:
        return STEM_LABELS[name]
    if name.startswith("s2_") and len(name) > 3:
        return name[3:].replace("_", " ").title()
    for suffix, label_suffix in _STEM_SUFFIX_LABELS:
        if name.endswith(suffix) and len(name) > len(suffix):
            base = name[: -len(suffix)]
            return f"{stem_label(base)} {label_suffix}"
    return name


def resolve_checkpoint(model_name: str | None = None) -> str:
    """Resolve a DeFormer checkpoint to an explicit override, local file, or HF URL."""
    name = model_name or MODEL_NAME
    info = model_info(name)
    if info["backend"] != "deformer":
        raise ValueError(
            f"Model {name!r} uses backend {info['backend']!r}, not 'deformer'; "
            "no DeFormer checkpoint applies"
        )

    override = (DEFORMER_CHECKPOINT or "").strip()
    if model_name is None and override:
        return override

    filename = info["checkpoint"]
    for candidate in (CHECKPOINTS_DIR / filename, DATA_ROOT / "checkpoints" / filename):
        if candidate.is_file():
            return str(candidate)
    return f"{DEFORMER_HF_BASE_URL}/{filename}"


# Audio playback
AUDIO_BLOCKSIZE = 1024
AUDIO_LATENCY = "low"
AUDIO_DEVICE_POLL_S = 1.0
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
GAIN_RELEASE_S = 0.45
GAIN_FLOOR = 0.0005
DISPLAY_PEAK = 0.9
MIX_ENV_FLOOR = 0.015
MIX_ENV_ATTACK_S = 0.04
MIX_ENV_RELEASE_S = 0.80
DYNAMICS_UPDATE_S = 0.045
SPECTRUM_BANDS = 32
PIANO_KEY_MIDI_MIN = 48  # C3
PIANO_KEY_COUNT = 48     # 4 octaves: C3..B6 (covers shimmering high piano arpeggios)
MAX_HIT_RIPPLES = 4
LINE_COLOR = (216, 216, 216)
LABEL_COLOR = (150, 150, 150)
GRID_COLOR = (38, 38, 38)
CELL_BORDER_COLOR = (56, 56, 56)
CELL_HOVER_BORDER_COLOR = (130, 210, 255)
CELL_ACTIVE_BORDER_COLOR = (255, 204, 92)
CELL_SELECTED_BORDER_COLOR = (165, 130, 255)
CELL_DRAG_TARGET_COLOR = (92, 235, 165)
CELL_DRAG_GHOST_BG = (20, 24, 30, 205)
CHROMESTHESIA_UPDATE_S = 0.05
CHROMESTHESIA_SMOOTH_S = 0.12
CHROMESTHESIA_FFT_SIZE = 2048
CHROMESTHESIA_MIN_HZ = 40.0
CHROMESTHESIA_MAX_HZ = 2400.0
CHROMESTHESIA_MIN_RMS = 0.0008
TRAIL_FRAMES = 3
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

GRAPHICS_QUALITY_DEFAULT = "high"
GRAPHICS_QUALITY_CHOICES: tuple[tuple[str, str], ...] = (
    ("high", "High (Full effects)"),
    ("medium", "Medium (Balanced)"),
    ("low", "Low (Fastest, light effects)"),
)
GRAPHICS_QUALITY_PRESETS: dict[str, dict] = {
    "high": {
        "fps": SCOPE_FPS,
        "max_points": 800,
        "antialiasing": True,
        "gradients": True,
        "glow_passes": 3,
        "trail_frames": 3,
        "max_ripples": 4,
        "analysis_interval_s": 0.045,
        "piano_halos": True,
        "spark_tips": True,
    },
    "medium": {
        "fps": SCOPE_FPS,
        "max_points": 320,
        "antialiasing": False,
        "gradients": False,
        "glow_passes": 2,
        "trail_frames": 1,
        "max_ripples": 2,
        "analysis_interval_s": 0.075,
        "piano_halos": False,
        "spark_tips": False,
    },
    "low": {
        "fps": SCOPE_FPS,
        "max_points": 160,
        "antialiasing": False,
        "gradients": False,
        "glow_passes": 1,
        "trail_frames": 0,
        "max_ripples": 1,
        "analysis_interval_s": 0.11,
        "piano_halos": False,
        "spark_tips": False,
    },
}


def graphics_preset(quality: str | None = None) -> dict:
    """Return rendering preset dict for the requested graphics quality level."""
    return GRAPHICS_QUALITY_PRESETS.get(
        quality or GRAPHICS_QUALITY_DEFAULT,
        GRAPHICS_QUALITY_PRESETS[GRAPHICS_QUALITY_DEFAULT],
    )
