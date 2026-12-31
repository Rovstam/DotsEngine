#!/usr/bin/env python3
"""Prepare a Stage-2 `other`-splitter dataset from Slakh2100 multitracks.

Maps General MIDI program numbers (0..127) into 6 electronic/orchestral buckets
while skipping stems that Stage-1 `htdemucs_6s` already separates cleanly:
drums, bass, piano, guitar, and vocals/choir.

Writes 24-bit WAV (or FLAC) stems per track plus an exact additive
``mixture.wav = sum(6 buckets)`` and a ``manifest.json`` summary.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import soundfile as sf

try:
    import yaml  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - exercised when pyyaml is unavailable
    yaml = None  # type: ignore[assignment]

STAGE2_STEMS: tuple[str, ...] = (
    "synth_lead",
    "synth_pad",
    "bell_pluck",
    "strings",
    "brass",
    "other_residual",
)

SUPPORTED_AUDIO_EXTS: tuple[str, ...] = (".flac", ".wav", ".ogg", ".aiff", ".aif")


def classify_midi_program(program: int, is_drum: bool = False) -> str | None:
    """Map a General MIDI program (0..127) to a Stage-2 bucket or ``None``.

    Returns ``None`` for drums and instruments already handled by Stage-1
    ``htdemucs_6s`` (piano, guitar, bass, vocals/choir).
    """
    if is_drum:
        return None
    if not (0 <= program <= 127):
        raise ValueError(f"MIDI program must be in 0..127, got {program}")

    # Stage-1 exclusions (handled by htdemucs_6s)
    if 0 <= program <= 7:      # Piano
        return None
    if 24 <= program <= 31:    # Guitar
        return None
    if 32 <= program <= 39:    # Bass
        return None
    if 52 <= program <= 54:    # Choir Aahs, Voice Oohs, Synth Voice
        return None

    # Stage-2 6-stem buckets
    if 80 <= program <= 87:    # Synth Lead
        return "synth_lead"
    if 16 <= program <= 23 or 88 <= program <= 103:  # Organ + Synth Pad + Synth FX
        return "synth_pad"
    if 8 <= program <= 15 or 104 <= program <= 111:  # Chromatic Perc + Ethnic Plucked
        return "bell_pluck"
    if 40 <= program <= 51:    # Strings & Ensemble
        return "strings"
    if 56 <= program <= 79:    # Brass, Reed, Pipe
        return "brass"

    return "other_residual"


def _parse_scalar(raw: str) -> Any:
    text = raw.strip().strip('"').strip("'")
    lower = text.lower()
    if lower in ("true", "yes"):
        return True
    if lower in ("false", "no"):
        return False
    if lower in ("null", "none", "~", ""):
        return None
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def _minimal_parse_slakh_metadata(text: str) -> dict[str, Any]:
    """Minimal fallback parser for Slakh ``metadata.yaml`` when PyYAML is absent."""
    result: dict[str, Any] = {}
    stems: dict[str, dict[str, Any]] = {}
    in_stems = False
    stems_indent = -1
    current_stem: str | None = None
    stem_indent = -1

    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        stripped = raw_line.strip()
        if ":" not in stripped:
            continue
        key, val = stripped.split(":", 1)
        key = key.strip()
        val = val.strip()

        if key == "stems" and val == "":
            in_stems = True
            stems_indent = indent
            current_stem = None
            continue

        if in_stems:
            if indent <= stems_indent:
                in_stems = False
                current_stem = None
            elif val == "":
                current_stem = key
                stem_indent = indent
                stems[current_stem] = {}
                continue
            elif current_stem is not None and indent > stem_indent:
                stems[current_stem][key] = _parse_scalar(val)
                continue

        if indent == 0 and val != "":
            result[key] = _parse_scalar(val)

    result["stems"] = stems
    return result


def load_slakh_metadata(metadata_path: Path) -> dict[str, Any]:
    """Load a Slakh ``metadata.yaml`` file using PyYAML or the built-in fallback."""
    text = metadata_path.read_text(encoding="utf-8")
    if yaml is not None:
        data = yaml.safe_load(text)
        return data if isinstance(data, dict) else {}
    return _minimal_parse_slakh_metadata(text)


def _to_stereo_float32(audio: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        return np.stack([arr, arr], axis=1)
    if arr.shape[1] == 1:
        return np.repeat(arr, 2, axis=1)
    if arr.shape[1] > 2:
        return arr[:, :2]
    return arr


def _resample_linear(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or audio.shape[0] == 0:
        return audio
    n_src = audio.shape[0]
    n_dst = max(1, int(round(n_src * (dst_sr / src_sr))))
    src_x = np.linspace(0.0, 1.0, n_src, endpoint=False)
    dst_x = np.linspace(0.0, 1.0, n_dst, endpoint=False)
    out = np.empty((n_dst, audio.shape[1]), dtype=np.float32)
    for ch in range(audio.shape[1]):
        out[:, ch] = np.interp(dst_x, src_x, audio[:, ch]).astype(np.float32)
    return out


def _find_stem_audio(stems_dir: Path, stem_id: str) -> Path | None:
    for ext in SUPPORTED_AUDIO_EXTS:
        candidate = stems_dir / f"{stem_id}{ext}"
        if candidate.is_file():
            return candidate
    return None


def _rms(audio: np.ndarray) -> float:
    if audio.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))


def build_track_stems(
    track_dir: Path,
    sample_rate: int = 44100,
    min_rms: float = 0.001,
) -> dict[str, np.ndarray] | None:
    """Sum a Slakh track's Stage-2 stems into the 6 buckets plus ``mixture``.

    Returns a dict mapping each name in ``STAGE2_STEMS`` plus ``"mixture"`` to
    a stereo float32 array of shape ``(samples, 2)``, or ``None`` if the track
    has no valid metadata, no matching Stage-2 stems, or a silent mixture.
    """
    metadata_path = track_dir / "metadata.yaml"
    stems_dir = track_dir / "stems"
    if not metadata_path.is_file() or not stems_dir.is_dir():
        return None

    meta = load_slakh_metadata(metadata_path)
    stem_entries = meta.get("stems") or {}
    if not isinstance(stem_entries, dict):
        return None

    loaded: list[tuple[str, np.ndarray]] = []
    max_len = 0

    for stem_id, info in stem_entries.items():
        if not isinstance(info, dict):
            continue
        if info.get("audio_rendered") is False:
            continue
        program = int(info.get("program_num", -1))
        is_drum = bool(info.get("is_drum", False))
        if not is_drum and program < 0:
            continue
        bucket = classify_midi_program(max(0, program), is_drum=is_drum)
        if bucket is None:
            continue

        audio_path = _find_stem_audio(stems_dir, stem_id)
        if audio_path is None:
            continue

        raw, sr = sf.read(str(audio_path), dtype="float32", always_2d=True)
        stereo = _to_stereo_float32(raw)
        if sr != sample_rate:
            stereo = _resample_linear(stereo, sr, sample_rate)
        loaded.append((bucket, stereo))
        if stereo.shape[0] > max_len:
            max_len = stereo.shape[0]

    if not loaded or max_len == 0:
        return None

    buckets: dict[str, np.ndarray] = {
        name: np.zeros((max_len, 2), dtype=np.float32) for name in STAGE2_STEMS
    }
    for bucket, audio in loaded:
        buckets[bucket][: audio.shape[0]] += audio

    mixture = np.zeros((max_len, 2), dtype=np.float32)
    for name in STAGE2_STEMS:
        mixture += buckets[name]

    if _rms(mixture) < min_rms:
        return None

    # Keep exact additivity when preventing digital clipping.
    peak = max(float(np.max(np.abs(mixture))), *(float(np.max(np.abs(buckets[n]))) for n in STAGE2_STEMS))
    if peak > 1.0:
        scale = 0.99 / peak
        for name in STAGE2_STEMS:
            buckets[name] *= scale
        mixture *= scale

    # Final safety clip (only guards against tiny float rounding overshoot).
    for name in STAGE2_STEMS:
        np.clip(buckets[name], -1.0, 1.0, out=buckets[name])
    np.clip(mixture, -1.0, 1.0, out=mixture)

    buckets["mixture"] = mixture
    return buckets


def prepare_dataset(
    slakh_root: Path,
    out_dir: Path,
    splits: Sequence[str] = ("train", "validation", "test"),
    sample_rate: int = 44100,
    min_rms: float = 0.001,
    audio_format: str = "wav",
) -> dict[str, Any]:
    """Process Slakh splits into Stage-2 6-stem folders and write ``manifest.json``."""
    slakh_root = Path(slakh_root)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    ext = audio_format.lower().lstrip(".")
    if ext not in ("wav", "flac"):
        raise ValueError(f"Unsupported audio_format: {audio_format!r} (expected 'wav' or 'flac')")

    manifest: dict[str, Any] = {
        "slakh_root": str(slakh_root),
        "sample_rate": sample_rate,
        "min_rms": min_rms,
        "audio_format": ext,
        "stems": list(STAGE2_STEMS),
        "splits": {},
        "total_kept": 0,
        "total_skipped": 0,
    }

    for split in splits:
        split_in = slakh_root / split
        split_out = out_dir / split
        split_info: dict[str, Any] = {"kept": 0, "skipped": 0, "tracks": []}

        if not split_in.is_dir():
            manifest["splits"][split] = split_info
            continue

        split_out.mkdir(parents=True, exist_ok=True)
        for track_dir in sorted(p for p in split_in.iterdir() if p.is_dir()):
            stems = build_track_stems(track_dir, sample_rate=sample_rate, min_rms=min_rms)
            if stems is None:
                split_info["skipped"] += 1
                manifest["total_skipped"] += 1
                continue

            track_out = split_out / track_dir.name
            track_out.mkdir(parents=True, exist_ok=True)

            stem_rms: dict[str, float] = {}
            for name in (*STAGE2_STEMS, "mixture"):
                out_path = track_out / f"{name}.{ext}"
                sf.write(str(out_path), stems[name], sample_rate, subtype="PCM_24")
                stem_rms[name] = round(_rms(stems[name]), 6)

            split_info["kept"] += 1
            manifest["total_kept"] += 1
            split_info["tracks"].append(
                {
                    "track_id": track_dir.name,
                    "samples": int(stems["mixture"].shape[0]),
                    "duration_sec": round(stems["mixture"].shape[0] / sample_rate, 3),
                    "rms": stem_rms,
                }
            )

        manifest["splits"][split] = split_info

    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Prepare a Stage-2 `other`-splitter dataset from Slakh2100 multitracks."
    )
    parser.add_argument("--slakh-root", required=True, type=Path, help="Path to Slakh2100 root folder.")
    parser.add_argument("--out-dir", required=True, type=Path, help="Output directory for prepared stems.")
    parser.add_argument(
        "--splits",
        nargs="+",
        default=["train", "validation", "test"],
        help="Slakh splits to process (default: train validation test).",
    )
    parser.add_argument("--sr", type=int, default=44100, help="Target sample rate in Hz (default: 44100).")
    parser.add_argument(
        "--min-rms",
        type=float,
        default=0.001,
        help="Skip tracks whose summed mixture RMS is below this threshold (default: 0.001).",
    )
    parser.add_argument(
        "--format",
        choices=("wav", "flac"),
        default="wav",
        help="Output audio container format (default: wav, PCM_24).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    manifest = prepare_dataset(
        slakh_root=args.slakh_root,
        out_dir=args.out_dir,
        splits=args.splits,
        sample_rate=args.sr,
        min_rms=args.min_rms,
        audio_format=args.format,
    )
    print(
        f"Done: kept={manifest['total_kept']} skipped={manifest['total_skipped']} "
        f"manifest={args.out_dir / 'manifest.json'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
