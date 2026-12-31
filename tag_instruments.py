"""Owner-run test: which instruments does the PaSST OpenMIC tagger hear in a song?

Run with the Banquet environment (separator/.venv-banquet). The first run downloads
the OpenMIC weights (internet needed once). It only reads audio; nothing is uploaded.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import io
import json
import os
import sys
import time
import warnings
from pathlib import Path
from typing import Any

import numpy as np

SR = 32000
WINDOW = 10 * SR  # the model was trained on 10 s clips
SILENCE_DBFS = -50.0
MEL_FRAMES = 998  # time frames the network expects
DEFAULT_MODEL = "htdemucs_6s"
SUPPORTED_AUDIO_EXTS = (".wav", ".flac", ".mp3", ".ogg", ".aif", ".aiff")

# OpenMIC-2018 class order (class-map.json)
CLASSES = (
    "accordion", "banjo", "bass", "cello", "clarinet", "cymbals", "drums", "flute",
    "guitar", "mallet_percussion", "mandolin", "organ", "piano", "saxophone",
    "synthesizer", "trombone", "trumpet", "ukulele", "violin", "voice",
)


def file_sha256(path: str | os.PathLike[str], chunk: int = 1 << 20) -> str:
    """Return the SHA-256 hex digest of a file (1 MiB chunks, matching desktop/cache.py)."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def default_cache_root() -> Path:
    """Return DotsEngine's default stem cache directory for the current OS."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "DotsEngine" / "cache-deformer"
        return Path.home() / "AppData" / "Local" / "DotsEngine" / "cache-deformer"
    xdg = os.environ.get("XDG_DATA_HOME")
    base_path = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base_path / "DotsEngine" / "cache-deformer"


def _normalize_cache_name(value: str, label: str, *, strip_flac: bool = False) -> str:
    """Validate and normalize a `--stem` or `--model` cache identifier."""
    cleaned = value.strip()
    if strip_flac:
        cleaned = cleaned.lower()
        if cleaned.endswith(".flac"):
            cleaned = cleaned[:-5]
    if not cleaned or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise ValueError(f"invalid {label} name: {value!r}")
    return cleaned


def resolve_cached_stem(
    source_path: Path,
    stem: str,
    model: str = DEFAULT_MODEL,
    cache_root: Path | None = None,
) -> Path:
    """Resolve `<cache_root>/<model>/<sha256>/<stem>.flac` for an input audio file."""
    clean_stem = _normalize_cache_name(stem, "stem", strip_flac=True)
    clean_model = _normalize_cache_name(model, "model")
    root = cache_root if cache_root is not None else default_cache_root()
    sha = file_sha256(source_path)
    return root / clean_model / sha / f"{clean_stem}.flac"


def load_tagger():
    from hear21passt.models.passt import get_model
    from hear21passt.models.preprocess import AugmentMelSTFT

    # hear21passt prints warnings (e.g. FMAX None) and the full network; silence both.
    with contextlib.redirect_stdout(io.StringIO()):
        mel = AugmentMelSTFT(
            n_mels=128, sr=SR, win_length=800, hopsize=320, n_fft=1024, freqm=48, timem=192,
            htk=False, fmin=0.0, fmax=None, norm=1, fmin_aug_range=10, fmax_aug_range=2000,
        )
        net = get_model(arch="openmic", n_classes=len(CLASSES))
    return mel.eval(), net.eval()


def predict(mel, net, chunk) -> np.ndarray:
    """Probabilities (one per class) for one 10 s mono chunk at 32 kHz."""
    import torch

    with torch.inference_mode(), contextlib.redirect_stdout(io.StringIO()):
        spec = mel(chunk[None, :])[..., :MEL_FRAMES]
        logits, _features = net(spec.unsqueeze(1))
        return torch.sigmoid(logits)[0].numpy()


def load_mono_32k(path: Path):
    import soundfile as sf
    import torch
    import torchaudio

    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    mono = torch.from_numpy(data.mean(axis=1))
    if sr != SR:
        mono = torchaudio.functional.resample(mono, sr, SR)
    return mono


def window_starts(n: int, hop: int) -> list[int]:
    """Start samples of 10 s windows. The last one is aligned to the end of the song."""
    step = max(1, int(hop))
    if n <= WINDOW:
        return [0]
    starts = list(range(0, n - WINDOW + 1, step))
    if starts[-1] + WINDOW < n:
        starts.append(n - WINDOW)
    return starts


def clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def merge_spans(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Merge overlapping or contiguous (start_s, end_s) spans."""
    merged: list[tuple[float, float]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def format_ranges(spans: list[tuple[float, float]]) -> str:
    """Format (start_s, end_s) spans as compact mm:ss-mm:ss ranges."""
    return ", ".join(f"{clock(a)}-{clock(b)}" for a, b in merge_spans(spans))


def _emit_progress(stage: str, fraction: float) -> None:
    print(json.dumps({"stage": stage, "fraction": round(float(fraction), 4)}), flush=True)


def _best_window_for_class(
    rows: list[tuple[float, float, np.ndarray]],
    idx: int,
    threshold: float,
) -> tuple[tuple[float, float], float]:
    """Pick the threshold-passing window maximizing (isolation_score, class_prob)."""
    best_key: tuple[float, float] | None = None
    best_win: tuple[float, float] = (0.0, 0.0)
    best_iso = 0.0
    n_classes = len(CLASSES)
    for a, b, p in rows:
        prob = float(p[idx])
        if prob < threshold:
            continue
        other_max = max((float(p[j]) for j in range(n_classes) if j != idx), default=0.0)
        score = prob - 0.5 * other_max
        key = (score, prob)
        if best_key is None or key > best_key:
            best_key = key
            best_win = (float(a), float(b))
            best_iso = score
    return best_win, best_iso


def _summarize_detailed(
    rows: list[tuple[float, float, np.ndarray]],
    threshold: float,
    min_windows: int = 1,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Return structured (detected, sparse, below_threshold) item lists."""
    if not rows:
        return [], [], []

    table = np.stack([r[2] for r in rows])
    peaks = table.max(axis=0)
    means = table.mean(axis=0)

    detected: list[dict[str, Any]] = []
    sparse: list[dict[str, Any]] = []
    below: list[dict[str, Any]] = []

    for k in np.argsort(-peaks):
        idx = int(k)
        name = CLASSES[idx]
        peak = float(peaks[idx])
        mean = float(means[idx])
        raw_spans = [(float(a), float(b)) for a, b, p in rows if float(p[idx]) >= threshold]
        if raw_spans:
            best_win, best_iso = _best_window_for_class(rows, idx, threshold)
            item: dict[str, Any] = {
                "instrument": name,
                "peak": peak,
                "mean": mean,
                "windows": len(raw_spans),
                "spans": merge_spans(raw_spans),
                "best_window": best_win,
                "best_isolation": best_iso,
            }
            if len(raw_spans) >= min_windows:
                detected.append(item)
            else:
                sparse.append(item)
        elif threshold / 2 <= peak < threshold:
            below.append({
                "instrument": name,
                "peak": peak,
                "mean": mean,
            })

    return detected, sparse, below


def summarize_predictions(
    rows: list[tuple[float, float, np.ndarray]],
    threshold: float,
    min_windows: int = 1,
) -> tuple[list[dict[str, Any]], list[tuple[str, float, int]], list[tuple[str, float]]]:
    """Summarize per-window predictions into (detected, sparse, near) lists.

    - `detected`: dicts with keys `instrument`, `peak`, `mean`, `windows`, `spans`,
      `best_window`, `best_isolation`.
    - `sparse`: `(name, peak, count)` for classes crossing threshold in fewer than `min_windows`.
    - `near`: `(name, peak)` for classes with `threshold / 2 <= peak < threshold`.
    """
    detected, sparse_items, below_items = _summarize_detailed(
        rows, threshold, min_windows=min_windows
    )
    sparse = [(item["instrument"], item["peak"], item["windows"]) for item in sparse_items]
    near = [(item["instrument"], item["peak"]) for item in below_items]
    return detected, sparse, near


def _format_header(source_path: Path, duration: float, stem: str | None, model: str) -> str:
    label = f"{source_path.name} [{model}/{stem}]" if stem else source_path.name
    return f"\n=== {label} ({clock(duration)}) ==="


def tag_song(
    mel,
    net,
    path: Path,
    hop_s: float,
    threshold: float,
    *,
    min_windows: int = 1,
    source_path: Path | None = None,
    stem: str | None = None,
    model: str = DEFAULT_MODEL,
    progress_json: bool = False,
) -> tuple[list[str], list[str], list[list[str]], dict[str, Any]]:
    """Return (report lines, detected names, csv rows, json record)."""
    import torch

    source = source_path if source_path is not None else path
    t0 = time.perf_counter()
    if progress_json:
        _emit_progress("Reading audio", 0.12)
    audio = load_mono_32k(path)
    duration = audio.numel() / SR
    if audio.numel() == 0:
        raise ValueError("file has no audio")

    rows: list[tuple[float, float, np.ndarray]] = []
    hop_samples = max(1, int(round(hop_s * SR)))
    starts = window_starts(audio.numel(), hop_samples)
    total_starts = max(1, len(starts))
    for i, start in enumerate(starts, 1):
        if progress_json:
            _emit_progress(
                f"Tagging window {i}/{len(starts)}",
                0.15 + 0.80 * (i / float(total_starts)),
            )
        else:
            print(f"\r  window {i}/{len(starts)}", end="", file=sys.stderr, flush=True)
        chunk = audio[start:start + WINDOW]
        rms = float(torch.sqrt(torch.mean(chunk ** 2)))
        if 20 * np.log10(rms + 1e-12) < SILENCE_DBFS:
            continue
        if chunk.numel() < WINDOW:
            chunk = torch.nn.functional.pad(chunk, (0, WINDOW - chunk.numel()))
        probs = predict(mel, net, chunk)
        rows.append((start / SR, min((start + WINDOW) / SR, duration), probs))
    if not progress_json:
        print(file=sys.stderr)

    elapsed = time.perf_counter() - t0
    lines = [_format_header(source, duration, stem, model)]
    detected_items, sparse_items, below_items = _summarize_detailed(
        rows, threshold, min_windows=min_windows
    )
    detected_names = [item["instrument"] for item in detected_items]

    if not rows:
        lines.append("Every window is silent.")
    else:
        if detected_items:
            lines.append(f"{'instrument':<18}{'peak':>6}{'mean':>6}{'windows':>10}  where")
            for item in detected_items:
                count = f"{item['windows']}/{len(rows)}"
                where = format_ranges(item["spans"])
                lines.append(
                    f"{item['instrument']:<18}{item['peak']:>6.2f}{item['mean']:>6.2f}{count:>10}  {where}"
                )
        else:
            lines.append(f"Nothing reached the threshold of {threshold} (min windows: {min_windows}).")
        if sparse_items:
            lines.append(
                "Sparse (below --min-windows): "
                + ", ".join(
                    f"{item['instrument']} {item['peak']:.2f} ({item['windows']})"
                    for item in sparse_items
                )
            )
        if below_items:
            lines.append(
                "Below threshold: "
                + ", ".join(f"{item['instrument']} {item['peak']:.2f}" for item in below_items)
            )
    lines.append(f"Took {elapsed:.1f} s ({elapsed / duration:.2f} x song length)")

    csv_label = f"{source.name}[{model}/{stem}]" if stem else source.name
    csv_rows = [[csv_label, f"{a:.1f}", f"{b:.1f}", *(f"{v:.3f}" for v in p)] for a, b, p in rows]

    def _serialize_item(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "instrument": item["instrument"],
            "peak": round(item["peak"], 4),
            "mean": round(item["mean"], 4),
            "windows": item["windows"],
            "spans": [[round(a, 3), round(b, 3)] for a, b in item["spans"]],
            "best_window": [round(item["best_window"][0], 3), round(item["best_window"][1], 3)],
            "best_isolation": round(item["best_isolation"], 4),
        }

    record: dict[str, Any] = {
        "source": str(source),
        "audio_path": str(path),
        "stem": stem,
        "model": model if stem else None,
        "duration_s": round(duration, 3),
        "elapsed_s": round(elapsed, 3),
        "threshold": threshold,
        "hop_s": hop_s,
        "min_windows": min_windows,
        "windows_analyzed": len(rows),
        "windows_total": len(starts),
        "detected": [_serialize_item(item) for item in detected_items],
        "sparse": [_serialize_item(item) for item in sparse_items],
        "below_threshold": [
            {
                "instrument": item["instrument"],
                "peak": round(item["peak"], 4),
                "mean": round(item["mean"], 4),
            }
            for item in below_items
        ],
    }
    return lines, detected_names, csv_rows, record


def _validate_input_path(path: Path) -> str | None:
    """Return a user-friendly error message if `path` is not a supported audio file."""
    exts = ", ".join(SUPPORTED_AUDIO_EXTS)
    if path.is_dir():
        return f"expected an audio file ({exts}), got a directory: {path}"
    if not path.exists():
        return f"file not found: {path}"
    if not path.is_file():
        return f"not a regular file: {path}"
    if path.suffix.lower() not in SUPPORTED_AUDIO_EXTS:
        return f"unsupported file extension '{path.suffix or '(none)'}'; expected one of: {exts}"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="List the instruments heard in audio files.")
    parser.add_argument(
        "files",
        nargs="+",
        type=Path,
        help="songs or stems (wav, flac, mp3, ogg, aif, aiff)",
    )
    parser.add_argument("--threshold", type=float, default=0.5, help="detection cut-off, 0 to 1")
    parser.add_argument("--hop", type=float, default=10.0, help="seconds between windows, 0.1 to 10")
    parser.add_argument(
        "--min-windows",
        type=int,
        default=1,
        help="minimum non-silent windows reaching --threshold to report as detected (default: 1)",
    )
    parser.add_argument(
        "--stem",
        help="tag a DotsEngine cached stem instead of the source mix (e.g. other, guitar, piano)",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"model subfolder for --stem cache lookup (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--cache-root",
        type=Path,
        help="override DotsEngine stem cache root directory",
    )
    parser.add_argument("--threads", type=int, help="CPU threads (default: PyTorch chooses)")
    parser.add_argument("--expect", help='instruments you know are there, e.g. "drums,bass,piano"')
    parser.add_argument("--csv", type=Path, help="also save every window's probabilities")
    parser.add_argument("--json", type=Path, help="also save a structured JSON summary")
    parser.add_argument(
        "--progress-json",
        action="store_true",
        help="emit newline-delimited JSON progress events on stdout (suppresses ASCII table)",
    )
    args = parser.parse_args()

    if not 0.1 <= args.hop <= 10.0:
        parser.error("--hop must be between 0.1 and 10.0 seconds")
    if not 0 < args.threshold < 1:
        parser.error("--threshold must be between 0 and 1")
    if args.min_windows < 1:
        parser.error("--min-windows must be at least 1")
    clean_stem: str | None = None
    clean_model = args.model
    if args.stem is not None:
        try:
            clean_stem = _normalize_cache_name(args.stem, "--stem", strip_flac=True)
            clean_model = _normalize_cache_name(args.model, "--model")
        except ValueError as exc:
            parser.error(str(exc))
    args.stem = clean_stem
    args.model = clean_model
    expected = None
    if args.expect:
        if len(args.files) != 1:
            parser.error("--expect works with one file at a time")
        expected = {name.strip().lower() for name in args.expect.split(",") if name.strip()}
        unknown = expected - set(CLASSES)
        if unknown:
            parser.error(f"unknown instrument(s): {', '.join(sorted(unknown))}. "
                         f"Choose from: {', '.join(CLASSES)}")

    targets: list[tuple[Path, Path]] = []
    failed = 0
    for source_path in args.files:
        err = _validate_input_path(source_path)
        if err:
            print(f"{source_path}: {err}", file=sys.stderr)
            failed += 1
            continue
        if args.stem:
            stem_path = resolve_cached_stem(
                source_path, args.stem, model=args.model, cache_root=args.cache_root
            )
            if not stem_path.is_file():
                print(
                    f"{source_path}: cached stem '{args.stem}' not found at {stem_path}. "
                    "Run a scan in DotsEngine Desktop first, or pass the .flac file directly.",
                    file=sys.stderr,
                )
                failed += 1
                continue
            targets.append((source_path, stem_path))
        else:
            targets.append((source_path, source_path))

    if not targets:
        return 1

    import torch

    if args.threads:
        torch.set_num_threads(max(1, args.threads))
    warnings.filterwarnings("ignore", category=UserWarning)
    warnings.filterwarnings("ignore", category=FutureWarning)
    if args.progress_json:
        _emit_progress("Loading tagger", 0.05)
    else:
        print("Loading tagger...", file=sys.stderr)
    t0 = time.perf_counter()
    mel, net = load_tagger()
    if not args.progress_json:
        print(f"Loaded in {time.perf_counter() - t0:.1f} s", file=sys.stderr)

    all_rows: list[list[str]] = []
    all_records: list[dict[str, Any]] = []
    for source_path, audio_path in targets:
        try:
            lines, detected, rows, record = tag_song(
                mel,
                net,
                audio_path,
                args.hop,
                args.threshold,
                min_windows=args.min_windows,
                source_path=source_path,
                stem=args.stem,
                model=args.model,
                progress_json=args.progress_json,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"\n{source_path}: failed: {exc}", file=sys.stderr)
            failed += 1
            continue
        if not args.progress_json:
            print("\n".join(lines))
        all_rows.extend(rows)
        all_records.append(record)
        if expected is not None and not args.progress_json:
            found = set(detected)
            print("Correct:", ", ".join(sorted(expected & found)) or "none")
            print("Missed: ", ", ".join(sorted(expected - found)) or "none")
            print("Extra:  ", ", ".join(sorted(found - expected)) or "none")

    if args.csv and all_rows:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["file", "start_s", "end_s", *CLASSES])
            writer.writerows(all_rows)
        if not args.progress_json:
            print(f"\nSaved {args.csv}")
    if args.json and all_records:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(all_records, f, indent=2)
        if not args.progress_json:
            print(f"Saved {args.json}")
    if args.progress_json and all_records:
        _emit_progress("Done", 1.0)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
