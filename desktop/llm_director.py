"""Pure-Python LLM Director core (CLI-first + optional OpenAI-compatible HTTP API).

Zero Qt imports: uses only stdlib, NumPy, config, and chromesthesia so it can be
tested headlessly and run cleanly on background worker threads.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable, Sequence, TYPE_CHECKING
import urllib.error
import urllib.request

import numpy as np

import chromesthesia
import config

if TYPE_CHECKING:
    import cache

# Mirror box_options.py data constants without importing PySide6.
VALID_RENDER_MODES: tuple[str, ...] = (
    "line",
    "glow",
    "filled",
    "ribbon",
    "adaptive_wave",
    "spectrum",
    "piano_keys",
    "sparks",
    "bars",
    "dots",
    "radial",
    "lissajous",
    "polygon",
)
VALID_COLOR_MODES: tuple[str, ...] = ("default", "chromesthesia", "custom")
VALID_LOUDNESS_MODES: tuple[str, ...] = ("expressive", "auto")
VALID_BG_MODES: tuple[str, ...] = ("radial", "wash", "edge", "off")
VALID_PALETTES: tuple[str, ...] = tuple(chromesthesia.PALETTES.keys())

_CLI_NAMES: tuple[str, ...] = ("opencode", "junie", "gemini", "claude", "codex", "ollama")
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")
_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
_SUBPROCESS_POLL_S = 0.05
_MAX_CENTROID_SAMPLES = 65536


class LLMDirectorError(RuntimeError):
    """Raised when an LLM Director request or response parsing fails."""


class LLMDirectorCancelled(Exception):
    """Raised when an in-flight LLM Director request is cancelled."""


@dataclass
class LLMConfig:
    provider: str = config.LLM_PROVIDER_DEFAULT
    model: str = config.LLM_MODEL_DEFAULT
    custom_cmd: str = config.LLM_CUSTOM_CMD_DEFAULT
    http_base_url: str = config.LLM_HTTP_BASE_URL_DEFAULT
    http_api_key: str = config.LLM_HTTP_API_KEY_DEFAULT
    timeout_s: float = float(config.LLM_TIMEOUT_S)


@dataclass
class VisualCue:
    time_s: float
    label: str
    styles: dict[str, dict[str, Any]]  # stem_name -> validated BoxStyle patch


@dataclass
class DirectorPlan:
    reply: str
    actions: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    raw_text: str = ""


class VisualCueTrack:
    """Time-sorted sequence of visual style cues evaluated during playback."""

    def __init__(self, cues: Sequence[VisualCue] = ()) -> None:
        self._cues: list[VisualCue] = []
        self.set_cues(cues)

    def set_cues(self, cues: Sequence[VisualCue]) -> None:
        self._cues = sorted(
            [
                VisualCue(
                    time_s=max(0.0, float(c.time_s)),
                    label=str(c.label or ""),
                    styles={str(k): dict(v) for k, v in (c.styles or {}).items()},
                )
                for c in cues
            ],
            key=lambda c: c.time_s,
        )

    def clear(self) -> None:
        self._cues.clear()

    def __len__(self) -> int:
        return len(self._cues)

    def is_empty(self) -> bool:
        return not self._cues

    def cues(self) -> list[VisualCue]:
        return list(self._cues)

    def cue_for_time(self, t_s: float) -> tuple[int, VisualCue] | None:
        """Return (index, cue) for the latest cue with cue.time_s <= t_s, or None."""
        if not self._cues:
            return None
        t = float(t_s)
        chosen: tuple[int, VisualCue] | None = None
        for idx, cue in enumerate(self._cues):
            if cue.time_s <= t:
                chosen = (idx, cue)
            else:
                break
        return chosen


def resolve_cli_executable(cmd_name: str) -> str | None:
    """Resolve a CLI executable path, preferring .cmd/.exe/.bat over .ps1 on Windows."""
    name = (cmd_name or "").strip()
    if not name:
        return None

    explicit = Path(name)
    if explicit.is_file():
        return str(explicit)

    if os.name == "nt":
        base_name = name
        if Path(name).suffix.lower() in (".exe", ".cmd", ".bat", ".ps1"):
            base_name = str(Path(name).with_suffix(""))
        for ext in (".cmd", ".exe", ".bat"):
            hit = shutil.which(f"{base_name}{ext}")
            if hit:
                return hit
        found = shutil.which(name)
        if found:
            p = Path(found)
            if p.suffix.lower() == ".ps1":
                for ext in (".cmd", ".exe", ".bat"):
                    sibling = p.with_suffix(ext)
                    if sibling.is_file():
                        return str(sibling)
            return found
        return None

    return shutil.which(name)


def detect_available_clis() -> dict[str, str | None]:
    """Probe PATH for known LLM CLIs without spawning subprocesses."""
    return {name: resolve_cli_executable(name) for name in _CLI_NAMES}


def _coarse_centroid_hz(mono: np.ndarray, sr: int) -> int:
    if sr <= 0 or mono.size == 0:
        return 0
    arr = np.asarray(mono, dtype=np.float32).ravel()
    if arr.size > _MAX_CENTROID_SAMPLES:
        step = max(1, arr.size // _MAX_CENTROID_SAMPLES)
        arr = arr[::step][:_MAX_CENTROID_SAMPLES]
        eff_sr = float(sr) / float(step)
    else:
        eff_sr = float(sr)
    n = int(arr.size)
    if n < 16:
        return 0
    mag = np.abs(np.fft.rfft(arr))
    total = float(np.sum(mag))
    if total <= 1e-12:
        return 0
    freqs = np.fft.rfftfreq(n, d=1.0 / eff_sr)
    return int(round(float(np.sum(freqs * mag) / total)))


def summarize_song_for_llm(
    song: cache.Song | None,
    *,
    playhead_s: float = 0.0,
    muted: Sequence[bool] | None = None,
    soloed: Sequence[bool] | None = None,
    current_styles: dict[str, dict[str, Any]] | None = None,
    n_sections: int = 10,
) -> dict[str, Any]:
    """Build a compact purely numerical summary of the loaded song for the LLM."""
    if song is None:
        return {"loaded": False, "stems": [], "sections": []}

    duration_s = float(song.duration)
    stems_out: list[dict[str, Any]] = []
    for idx, name in enumerate(song.stems):
        mono = np.asarray(song.mono[idx], dtype=np.float32) if idx < len(song.mono) else np.zeros(0, dtype=np.float32)
        if mono.size:
            rms = float(np.sqrt(np.mean(mono * mono)))
            peak = float(np.max(np.abs(mono)))
            centroid = _coarse_centroid_hz(mono, int(song.sr))
        else:
            rms = 0.0
            peak = 0.0
            centroid = 0
        entry: dict[str, Any] = {
            "name": name,
            "label": config.stem_label(name),
            "rms": round(rms, 4),
            "peak": round(peak, 3),
            "centroid_hz": centroid,
            "muted": bool(muted[idx]) if muted is not None and idx < len(muted) else False,
            "soloed": bool(soloed[idx]) if soloed is not None and idx < len(soloed) else False,
        }
        if current_styles and name in current_styles:
            st = current_styles[name]
            if isinstance(st, dict):
                if "render_mode" in st:
                    entry["render_mode"] = st["render_mode"]
                if "color_mode" in st:
                    entry["color_mode"] = st["color_mode"]
        stems_out.append(entry)

    sec_count = min(max(1, int(n_sections)), max(1, int(duration_s // 10) or 1))
    sections_out: list[dict[str, Any]] = []
    total_frames = min((len(m) for m in song.mono), default=0)
    if total_frames > 0 and song.stems and duration_s > 0.0:
        raw_energies: list[float] = []
        raw_top_stems: list[list[str]] = []
        edges = np.linspace(0, total_frames, sec_count + 1, dtype=np.int64)
        for i in range(sec_count):
            a = int(edges[i])
            b = max(a + 1, int(edges[i + 1]))
            per_stem_rms: list[tuple[float, str]] = []
            sum_sq = 0.0
            for s_idx, s_name in enumerate(song.stems):
                seg = np.asarray(song.mono[s_idx][a:b], dtype=np.float32)
                s_rms = float(np.sqrt(np.mean(seg * seg))) if seg.size else 0.0
                per_stem_rms.append((s_rms, s_name))
                sum_sq += s_rms * s_rms
            sec_energy = float(np.sqrt(sum_sq))
            raw_energies.append(sec_energy)
            per_stem_rms.sort(key=lambda item: item[0], reverse=True)
            top = [name for val, name in per_stem_rms[:2] if val > 1e-6]
            raw_top_stems.append(top)

        max_energy = max(raw_energies) if raw_energies else 0.0
        for i in range(sec_count):
            t0 = duration_s * (i / sec_count)
            t1 = duration_s * ((i + 1) / sec_count)
            norm = (raw_energies[i] / max_energy) if max_energy > 1e-9 else 0.0
            sections_out.append(
                {
                    "start_s": round(t0, 1),
                    "end_s": round(t1, 1),
                    "energy": round(norm, 2),
                    "top_stems": raw_top_stems[i],
                }
            )

    return {
        "loaded": True,
        "title": song.title,
        "model": song.model,
        "duration_s": round(duration_s, 1),
        "playhead_s": round(max(0.0, float(playhead_s)), 1),
        "stems": stems_out,
        "sections": sections_out,
    }


def build_director_prompt(user_request: str, song_context: dict[str, Any]) -> tuple[str, str]:
    """Build compact (system_prompt, user_prompt) strings for the LLM Director."""
    render_list = ",".join(VALID_RENDER_MODES)
    color_list = ",".join(VALID_COLOR_MODES)
    palette_list = ",".join(VALID_PALETTES)
    loudness_list = ",".join(VALID_LOUDNESS_MODES)
    bg_list = ",".join(VALID_BG_MODES)

    system_prompt = (
        "You are DotsEngine's visual director for a stem oscilloscope visualizer.\n"
        "Output ONLY a single raw JSON object (no markdown, no extra prose):\n"
        '{"reply":"brief summary","actions":[...]}\n'
        "Actions:\n"
        '- {"type":"set_box_style","stem":"<name>","patch":{...}}\n'
        '- {"type":"apply_style_all","patch":{...}}\n'
        '- {"type":"auto_presets"}\n'
        '- {"type":"reorder_boxes","order":["stem1",...]}\n'
        f'- {{"type":"set_columns","columns":{config.SCOPE_COLUMNS_MIN}..{config.SCOPE_COLUMNS_MAX}}}\n'
        '- {"type":"set_mix","mute":[...],"solo":[...]}\n'
        '- {"type":"seek","seconds":float}\n'
        '- {"type":"set_cues","cues":[{"time_s":float,"label":"str","styles":{"<stem>":{...}}}]}\n'
        '- {"type":"clear_cues"}\n'
        '- {"type":"extract_banquet","instrument_name":"str","source_stem":"str","start_s":float,"end_s":float}\n'
        "Style patch fields:\n"
        f"- render_mode: {render_list}\n"
        f"- color_mode: {color_list}\n"
        f"- chromesthesia_palette: {palette_list}\n"
        '- custom_color: [r,g,b] (0..255) or "#RRGGBB"\n'
        "- line_width: 1..5, gain_scale: 0.25..2.5\n"
        "- show_grid, show_note_badge, note_aura, trail_echo, invert, frozen: bool\n"
        f"- loudness_mode: {loudness_list}\n"
        f"- bg_mode: {bg_list}\n"
        "- bg_decay_s: 0.12..2.0, bg_intensity: 0.0..1.0\n"
        "Only use stem names from the song context. Keep reply concise."
    )

    compact_ctx = json.dumps(song_context or {}, separators=(",", ":"), ensure_ascii=False)
    user_prompt = (
        f"Song: {compact_ctx}\n"
        f"Request: {(user_request or '').strip()}\n"
        "Return JSON only."
    )
    return system_prompt, user_prompt


def _extract_balanced_json_objects(text: str) -> list[str]:
    """Scan text for balanced top-level {...} JSON candidates, respecting string literals."""
    candidates: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        if text[i] != "{":
            i += 1
            continue
        depth = 0
        in_str = False
        escaped = False
        start = i
        j = i
        while j < n:
            ch = text[j]
            if in_str:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        candidates.append(text[start : j + 1])
                        i = j
                        break
            j += 1
        i += 1
    return candidates


def _extract_json_dict(raw_text: str) -> dict[str, Any]:
    cleaned = _ANSI_RE.sub("", raw_text or "").strip()
    if not cleaned:
        raise LLMDirectorError("LLM returned an empty response.")

    # Try fenced ```json ... ``` blocks first (from last to first).
    fenced_blocks = _FENCED_JSON_RE.findall(cleaned)
    for block in reversed(fenced_blocks):
        try:
            obj = json.loads(block)
            if isinstance(obj, dict) and ("actions" in obj or "reply" in obj):
                return obj
        except ValueError:
            continue

    # Fall back to balanced-brace scanning from last to first.
    candidates = _extract_balanced_json_objects(cleaned)
    for cand in reversed(candidates):
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict) and ("actions" in obj or "reply" in obj):
                return obj
        except ValueError:
            continue

    preview = cleaned[:240].replace("\n", " ")
    raise LLMDirectorError(f"Could not find valid JSON plan in LLM response: {preview!r}")


def _build_stem_lookup(valid_stems: Sequence[str]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for stem in valid_stems:
        s = str(stem)
        lookup[s] = s
        lookup[s.lower()] = s
        lookup[config.stem_label(s).lower()] = s
    return lookup


def _resolve_stem(name: Any, valid_stems: Sequence[str], lookup: dict[str, str]) -> str | None:
    if not isinstance(name, str):
        return None
    raw = name.strip()
    if not raw:
        return None
    if raw in lookup:
        return lookup[raw]
    low = raw.lower()
    if low in lookup:
        return lookup[low]
    if not valid_stems:
        return raw
    return None


def _clamp_int(value: Any, lo: int, hi: int) -> int | None:
    try:
        if isinstance(value, bool):
            return None
        return max(lo, min(hi, int(round(float(value)))))
    except (TypeError, ValueError):
        return None


def _clamp_float(value: Any, lo: float, hi: float) -> float | None:
    try:
        if isinstance(value, bool):
            return None
        val = float(value)
        if not np.isfinite(val):
            return None
        return max(lo, min(hi, val))
    except (TypeError, ValueError):
        return None


def _parse_rgb_color(value: Any) -> tuple[int, int, int] | None:
    if isinstance(value, str):
        m = _HEX_COLOR_RE.match(value.strip())
        if not m:
            return None
        h = m.group(1)
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    if isinstance(value, (list, tuple)) and len(value) == 3:
        parts = [_clamp_int(c, 0, 255) for c in value]
        if all(p is not None for p in parts):
            return (int(parts[0]), int(parts[1]), int(parts[2]))  # type: ignore[arg-type]
    return None


def _validate_style_patch(raw_patch: Any, warnings: list[str], context: str) -> dict[str, Any]:
    if not isinstance(raw_patch, dict):
        warnings.append(f"{context}: patch is not an object")
        return {}
    out: dict[str, Any] = {}
    for key, val in raw_patch.items():
        if key == "render_mode":
            if isinstance(val, str) and val in VALID_RENDER_MODES:
                out[key] = val
            else:
                warnings.append(f"{context}: invalid render_mode {val!r}")
        elif key == "color_mode":
            if isinstance(val, str) and val in VALID_COLOR_MODES:
                out[key] = val
            else:
                warnings.append(f"{context}: invalid color_mode {val!r}")
        elif key == "chromesthesia_palette":
            if isinstance(val, str) and val in VALID_PALETTES:
                out[key] = val
            else:
                warnings.append(f"{context}: invalid chromesthesia_palette {val!r}")
        elif key == "custom_color":
            rgb = _parse_rgb_color(val)
            if rgb is not None:
                out[key] = rgb
            else:
                warnings.append(f"{context}: invalid custom_color {val!r}")
        elif key == "line_width":
            clamped = _clamp_int(val, 1, 5)
            if clamped is not None:
                out[key] = clamped
            else:
                warnings.append(f"{context}: invalid line_width {val!r}")
        elif key == "gain_scale":
            clamped_f = _clamp_float(val, 0.25, 2.5)
            if clamped_f is not None:
                out[key] = clamped_f
            else:
                warnings.append(f"{context}: invalid gain_scale {val!r}")
        elif key in ("show_grid", "show_note_badge", "note_aura", "trail_echo", "invert", "frozen"):
            if isinstance(val, bool):
                out[key] = val
            else:
                warnings.append(f"{context}: {key} must be boolean, got {val!r}")
        elif key == "loudness_mode":
            if isinstance(val, str) and val in VALID_LOUDNESS_MODES:
                out[key] = val
            else:
                warnings.append(f"{context}: invalid loudness_mode {val!r}")
        elif key == "bg_mode":
            if isinstance(val, str) and val in VALID_BG_MODES:
                out[key] = val
            else:
                warnings.append(f"{context}: invalid bg_mode {val!r}")
        elif key == "bg_decay_s":
            clamped_f = _clamp_float(val, 0.12, 2.0)
            if clamped_f is not None:
                out[key] = clamped_f
            else:
                warnings.append(f"{context}: invalid bg_decay_s {val!r}")
        elif key == "bg_intensity":
            clamped_f = _clamp_float(val, 0.0, 1.0)
            if clamped_f is not None:
                out[key] = clamped_f
            else:
                warnings.append(f"{context}: invalid bg_intensity {val!r}")
        else:
            warnings.append(f"{context}: ignored unknown style field {key!r}")
    return out


def parse_and_validate_response(
    raw_text: str,
    valid_stems: Sequence[str],
    *,
    duration_s: float = 0.0,
) -> DirectorPlan:
    """Parse raw LLM output and return a strictly validated DirectorPlan."""
    obj = _extract_json_dict(raw_text)
    reply = str(obj.get("reply") or "").strip()
    raw_actions = obj.get("actions")
    warnings: list[str] = []
    actions: list[dict[str, Any]] = []

    if raw_actions is None:
        raw_actions = []
    if not isinstance(raw_actions, list):
        warnings.append("actions field is not a list; ignoring")
        raw_actions = []

    stem_lookup = _build_stem_lookup(valid_stems)
    dur = max(0.0, float(duration_s or 0.0))

    for idx, act in enumerate(raw_actions):
        if not isinstance(act, dict):
            warnings.append(f"action[{idx}]: not an object")
            continue
        atype = str(act.get("type") or "").strip()
        ctx = f"action[{idx}]({atype or '?'})"

        if atype == "set_box_style":
            raw_stem = act.get("stem")
            patch = _validate_style_patch(act.get("patch"), warnings, ctx)
            if not patch:
                continue
            if isinstance(raw_stem, str) and raw_stem.strip().lower() in ("*", "all"):
                actions.append({"type": "apply_style_all", "patch": patch})
                continue
            stem = _resolve_stem(raw_stem, valid_stems, stem_lookup)
            if stem is None:
                warnings.append(f"{ctx}: unknown stem {raw_stem!r}")
                continue
            actions.append({"type": "set_box_style", "stem": stem, "patch": patch})

        elif atype == "apply_style_all":
            patch = _validate_style_patch(act.get("patch"), warnings, ctx)
            if patch:
                actions.append({"type": "apply_style_all", "patch": patch})

        elif atype == "auto_presets":
            actions.append({"type": "auto_presets"})

        elif atype == "reorder_boxes":
            raw_order = act.get("order")
            if not isinstance(raw_order, list):
                warnings.append(f"{ctx}: order must be a list")
                continue
            seen: set[str] = set()
            order: list[str] = []
            for item in raw_order:
                stem = _resolve_stem(item, valid_stems, stem_lookup)
                if stem is None:
                    warnings.append(f"{ctx}: unknown stem {item!r}")
                    continue
                if stem not in seen:
                    seen.add(stem)
                    order.append(stem)
            if order:
                actions.append({"type": "reorder_boxes", "order": order})

        elif atype == "set_columns":
            cols = _clamp_int(
                act.get("columns"),
                config.SCOPE_COLUMNS_MIN,
                config.SCOPE_COLUMNS_MAX,
            )
            if cols is None:
                warnings.append(f"{ctx}: invalid columns {act.get('columns')!r}")
                continue
            actions.append({"type": "set_columns", "columns": cols})

        elif atype == "set_mix":
            mute_list: list[str] = []
            solo_list: list[str] = []
            for key, target in (("mute", mute_list), ("solo", solo_list)):
                raw_list = act.get(key)
                if raw_list is None:
                    continue
                if not isinstance(raw_list, list):
                    warnings.append(f"{ctx}: {key} must be a list")
                    continue
                for item in raw_list:
                    stem = _resolve_stem(item, valid_stems, stem_lookup)
                    if stem is None:
                        warnings.append(f"{ctx}: unknown {key} stem {item!r}")
                        continue
                    if stem not in target:
                        target.append(stem)
            actions.append({"type": "set_mix", "mute": mute_list, "solo": solo_list})

        elif atype == "seek":
            hi = dur if dur > 0.0 else 1e9
            sec = _clamp_float(act.get("seconds"), 0.0, hi)
            if sec is None:
                warnings.append(f"{ctx}: invalid seconds {act.get('seconds')!r}")
                continue
            actions.append({"type": "seek", "seconds": sec})

        elif atype == "set_cues":
            raw_cues = act.get("cues")
            if not isinstance(raw_cues, list):
                warnings.append(f"{ctx}: cues must be a list")
                continue
            hi = dur if dur > 0.0 else 1e9
            parsed_cues: list[dict[str, Any]] = []
            for c_idx, raw_cue in enumerate(raw_cues):
                if not isinstance(raw_cue, dict):
                    warnings.append(f"{ctx}.cues[{c_idx}]: not an object")
                    continue
                t_val = _clamp_float(raw_cue.get("time_s"), 0.0, hi)
                if t_val is None:
                    warnings.append(f"{ctx}.cues[{c_idx}]: invalid time_s {raw_cue.get('time_s')!r}")
                    continue
                raw_styles = raw_cue.get("styles")
                styles_out: dict[str, dict[str, Any]] = {}
                if isinstance(raw_styles, dict):
                    for s_key, s_patch in raw_styles.items():
                        patch = _validate_style_patch(s_patch, warnings, f"{ctx}.cues[{c_idx}].{s_key}")
                        if not patch:
                            continue
                        if isinstance(s_key, str) and s_key.strip().lower() in ("*", "all"):
                            for vs in valid_stems:
                                styles_out[vs] = dict(patch)
                        else:
                            resolved = _resolve_stem(s_key, valid_stems, stem_lookup)
                            if resolved is None:
                                warnings.append(f"{ctx}.cues[{c_idx}]: unknown stem {s_key!r}")
                                continue
                            styles_out[resolved] = patch
                parsed_cues.append(
                    {
                        "time_s": t_val,
                        "label": str(raw_cue.get("label") or "").strip(),
                        "styles": styles_out,
                    }
                )
            parsed_cues.sort(key=lambda c: c["time_s"])
            actions.append({"type": "set_cues", "cues": parsed_cues})

        elif atype == "clear_cues":
            actions.append({"type": "clear_cues"})

        elif atype == "extract_banquet":
            inst_name = str(act.get("instrument_name") or "").strip() or "Instrument"
            src_raw = act.get("source_stem")
            src_stem = _resolve_stem(src_raw, valid_stems, stem_lookup)
            if src_stem is None:
                warnings.append(f"{ctx}: unknown source_stem {src_raw!r}")
                continue
            hi = dur if dur > 0.0 else 1e9
            start_s = _clamp_float(act.get("start_s"), 0.0, hi)
            end_s = _clamp_float(act.get("end_s"), 0.0, hi)
            if start_s is None or end_s is None or end_s <= start_s:
                warnings.append(f"{ctx}: invalid range start_s={act.get('start_s')!r}, end_s={act.get('end_s')!r}")
                continue
            actions.append(
                {
                    "type": "extract_banquet",
                    "instrument_name": inst_name,
                    "source_stem": src_stem,
                    "start_s": start_s,
                    "end_s": end_s,
                }
            )

        else:
            warnings.append(f"{ctx}: unknown action type")

    return DirectorPlan(reply=reply, actions=actions, warnings=warnings, raw_text=raw_text)


def _flatten_prompt(system_prompt: str, user_prompt: str) -> str:
    combined = f"{system_prompt}\n\n{user_prompt}"
    return " ".join(line.strip() for line in combined.splitlines() if line.strip())


def _build_subprocess_argv(
    exe: str,
    args: list[str],
) -> tuple[list[str], int]:
    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if Path(exe).suffix.lower() in (".cmd", ".bat"):
            return ["cmd.exe", "/d", "/c", exe, *args], creationflags
    return [exe, *args], creationflags


def _kill_process_tree(proc: subprocess.Popen[bytes]) -> None:
    """Terminate a subprocess and, on Windows, any child processes spawned via cmd.exe."""
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
                timeout=3.0,
            )
            proc.wait(timeout=1.5)
            return
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        proc.terminate()
        proc.wait(timeout=1.5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=1.5)
    except OSError:
        pass


def _run_subprocess(
    exe: str,
    args: list[str],
    *,
    timeout_s: float,
    stdin_text: str | None = None,
    cancel_event: threading.Event | None = None,
) -> str:
    argv, creationflags = _build_subprocess_argv(exe, args)
    with tempfile.TemporaryFile(mode="w+b") as out_f, tempfile.TemporaryFile(mode="w+b") as err_f:
        try:
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                stdout=out_f,
                stderr=err_f,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise LLMDirectorError(f"Failed to launch {exe!r}: {exc}") from exc

        if stdin_text is not None and proc.stdin is not None:
            try:
                proc.stdin.write(stdin_text.encode("utf-8"))
                proc.stdin.close()
            except OSError:
                pass

        deadline = time.monotonic() + max(1.0, float(timeout_s))
        while proc.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                _kill_process_tree(proc)
                raise LLMDirectorCancelled("LLM Director request cancelled.")
            if time.monotonic() >= deadline:
                _kill_process_tree(proc)
                raise LLMDirectorError(f"CLI timed out after {int(timeout_s)}s.")
            time.sleep(_SUBPROCESS_POLL_S)

        out_f.seek(0)
        err_f.seek(0)
        stdout = out_f.read().decode("utf-8", errors="replace")
        stderr = err_f.read().decode("utf-8", errors="replace")

        if proc.returncode != 0:
            detail = (stderr or stdout).strip()[:320]
            raise LLMDirectorError(
                f"CLI exited with code {proc.returncode}: {detail or 'no output'}"
            )
        return stdout


def _run_http_request(
    system_prompt: str,
    user_prompt: str,
    llm_config: LLMConfig,
    *,
    cancel_event: threading.Event | None = None,
) -> str:
    if cancel_event is not None and cancel_event.is_set():
        raise LLMDirectorCancelled("LLM Director request cancelled.")
    base = (llm_config.http_base_url or config.LLM_HTTP_BASE_URL_DEFAULT).rstrip("/")
    url = f"{base}/chat/completions"
    payload = {
        "model": (llm_config.model or "").strip() or "llama3.1",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
    }
    headers = {"Content-Type": "application/json"}
    api_key = (llm_config.http_api_key or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=max(1.0, float(llm_config.timeout_s))) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")[:240]
        raise LLMDirectorError(f"HTTP API error {exc.code}: {err_body}") from exc
    except urllib.error.URLError as exc:
        raise LLMDirectorError(f"HTTP API connection failed ({url}): {exc.reason}") from exc

    if cancel_event is not None and cancel_event.is_set():
        raise LLMDirectorCancelled("LLM Director request cancelled.")

    try:
        data = json.loads(body)
        return str(data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise LLMDirectorError(f"Malformed HTTP API response: {body[:240]!r}") from exc


def _split_custom_cmd(template: str) -> list[str]:
    tokens = shlex.split(template, posix=(os.name != "nt"))
    if os.name == "nt":
        cleaned: list[str] = []
        for tok in tokens:
            if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'"):
                cleaned.append(tok[1:-1])
            else:
                cleaned.append(tok)
        return cleaned
    return tokens


def run_director_request(
    user_request: str,
    song_context: dict[str, Any],
    llm_config: LLMConfig,
    *,
    valid_stems: Sequence[str] = (),
    cancel_event: threading.Event | None = None,
    on_status: Callable[[str], None] | None = None,
) -> DirectorPlan:
    """Execute an LLM Director prompt via CLI or HTTP API and return a validated plan."""
    if cancel_event is not None and cancel_event.is_set():
        raise LLMDirectorCancelled("LLM Director request cancelled.")

    system_prompt, user_prompt = build_director_prompt(user_request, song_context)
    full_prompt = f"{system_prompt}\n\n{user_prompt}"
    flat_prompt = _flatten_prompt(system_prompt, user_prompt)
    provider = (llm_config.provider or config.LLM_PROVIDER_DEFAULT).strip().lower()
    model = (llm_config.model or "").strip()
    timeout_s = max(1.0, float(llm_config.timeout_s or config.LLM_TIMEOUT_S))
    duration_s = float(song_context.get("duration_s") or 0.0) if isinstance(song_context, dict) else 0.0

    def _status(msg: str) -> None:
        if on_status is not None:
            on_status(msg)

    raw_text = ""
    if provider == "http_api":
        _status("Calling HTTP API...")
        raw_text = _run_http_request(system_prompt, user_prompt, llm_config, cancel_event=cancel_event)

    elif provider == "opencode":
        exe = resolve_cli_executable("opencode")
        if not exe:
            raise LLMDirectorError("OpenCode CLI ('opencode') was not found on PATH.")
        _status("Running OpenCode CLI...")
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", encoding="utf-8", delete=False
        ) as tf:
            tf.write(full_prompt)
            prompt_path = Path(tf.name)
        try:
            args = ["run", "--archived", "--log-level", "error"]
            if model:
                args.extend(["--model", model])
            args.extend(
                [
                    "--file",
                    str(prompt_path),
                    "Follow the instructions in the attached file and reply ONLY with the requested JSON object.",
                ]
            )
            raw_text = _run_subprocess(exe, args, timeout_s=timeout_s, cancel_event=cancel_event)
        finally:
            try:
                prompt_path.unlink(missing_ok=True)
            except OSError:
                pass

    elif provider == "junie":
        exe = resolve_cli_executable("junie")
        if not exe:
            raise LLMDirectorError("Junie CLI ('junie') was not found on PATH.")
        _status("Running Junie CLI...")
        args = [
            "--agent-mode=chat",
            "--output-format=text",
            "--skip-update-check",
            "--max-steps=1",
            "--disable-plan-mode",
            "--effort=low",
        ]
        if model:
            args.append(f"--model={model}")
        args.append(f"--task={flat_prompt}")
        raw_text = _run_subprocess(exe, args, timeout_s=timeout_s, cancel_event=cancel_event)

    elif provider == "gemini":
        exe = resolve_cli_executable("gemini")
        if not exe:
            raise LLMDirectorError("Gemini CLI ('gemini') was not found on PATH.")
        _status("Running Gemini CLI...")
        args = []
        if model:
            args.extend(["-m", model])
        args.extend(["-p", flat_prompt])
        raw_text = _run_subprocess(exe, args, timeout_s=timeout_s, cancel_event=cancel_event)

    elif provider == "claude":
        exe = resolve_cli_executable("claude")
        if not exe:
            raise LLMDirectorError("Claude Code CLI ('claude') was not found on PATH.")
        _status("Running Claude Code CLI...")
        args = ["-p", flat_prompt]
        if model:
            args.extend(["--model", model])
        raw_text = _run_subprocess(exe, args, timeout_s=timeout_s, cancel_event=cancel_event)

    elif provider == "codex":
        exe = resolve_cli_executable("codex")
        if not exe:
            raise LLMDirectorError("Codex CLI ('codex') was not found on PATH.")
        _status("Running Codex CLI...")
        args = ["exec"]
        if model:
            args.extend(["-m", model])
        args.append(flat_prompt)
        raw_text = _run_subprocess(exe, args, timeout_s=timeout_s, cancel_event=cancel_event)

    elif provider == "custom_cli":
        template = (llm_config.custom_cmd or "").strip()
        if not template:
            raise LLMDirectorError("Custom CLI command is empty.")
        uses_prompt = "{prompt}" in template
        uses_prompt_file = "{prompt_file}" in template
        tokens = _split_custom_cmd(template)
        if not tokens:
            raise LLMDirectorError("Custom CLI command is empty.")
        exe = resolve_cli_executable(tokens[0]) or tokens[0]
        _status("Running Custom CLI...")
        prompt_path: Path | None = None
        try:
            if uses_prompt_file:
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".txt", encoding="utf-8", delete=False
                ) as tf:
                    tf.write(full_prompt)
                    prompt_path = Path(tf.name)
            args = []
            for tok in tokens[1:]:
                replaced = tok.replace("{model}", model)
                if uses_prompt:
                    replaced = replaced.replace("{prompt}", flat_prompt)
                if uses_prompt_file and prompt_path is not None:
                    replaced = replaced.replace("{prompt_file}", str(prompt_path))
                args.append(replaced)
            stdin_text = None if (uses_prompt or uses_prompt_file) else full_prompt
            raw_text = _run_subprocess(
                exe,
                args,
                timeout_s=timeout_s,
                stdin_text=stdin_text,
                cancel_event=cancel_event,
            )
        finally:
            if prompt_path is not None:
                try:
                    prompt_path.unlink(missing_ok=True)
                except OSError:
                    pass

    else:
        raise LLMDirectorError(f"Unknown LLM provider: {provider!r}")

    _status("Validating response...")
    return parse_and_validate_response(raw_text, valid_stems, duration_s=duration_s)
