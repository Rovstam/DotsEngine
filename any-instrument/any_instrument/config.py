"""Configuration for the any-instrument app (Phase 1)."""
import os
from pathlib import Path

APP_NAME = "DotsEngine Any Instrument"
MODEL_NAME = "audiosep_base"
PROVIDER_NAME = "audiosep_cli"

APP_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[2]
SEPARATOR_DIR = REPO_ROOT / "separator"
SEPARATOR_RUN = SEPARATOR_DIR / "run.py"


def _separator_python():
    if os.name == "nt":
        return SEPARATOR_DIR / ".venv" / "Scripts" / "python.exe"
    return SEPARATOR_DIR / ".venv" / "bin" / "python"


SEPARATOR_PYTHON = Path(os.environ.get("DOTSEPARATOR_PYTHON", _separator_python()))
AUDIOSEP_DIR = Path(os.environ.get("AUDIOSEP_DIR", SEPARATOR_DIR / "AudioSep"))
# AudioSep's CLAP encoder loads its weights from <audiosep_dir>/checkpoint, so
# both checkpoints live together there (the upstream layout).
AUDIOSEP_CHECKPOINT = Path(os.environ.get(
    "AUDIOSEP_CHECKPOINT",
    AUDIOSEP_DIR / "checkpoint" / "audiosep_base_4M_steps.ckpt"))
AUDIOSEP_CONFIG = os.environ.get("AUDIOSEP_CONFIG", "config/audiosep_base.yaml")
AUDIOSEP_CLAP_CHECKPOINT = Path(os.environ.get(
    "AUDIOSEP_CLAP_CHECKPOINT",
    AUDIOSEP_DIR / "checkpoint" / "music_speech_audioset_epoch_15_esc_89.98.pt"))
DEVICE = os.environ.get("DOTSEPARATOR_DEVICE", "auto")


def _data_root():
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "DotsEngine" / "any-instrument"


DATA_ROOT = _data_root()
CACHE_ROOT = DATA_ROOT / "cache"
META_FILE = "meta.json"
TEMP_PREFIX = ".tmp-"
TARGET_FILE = "target.flac"
RESIDUAL_FILE = "residual.flac"

PROVIDER_TIMEOUT_S = 900.0
POLL_INTERVAL_S = 0.2
