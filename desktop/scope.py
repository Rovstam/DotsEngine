"""Per-stem oscilloscope grid: corrscope-style trigger, period-centred display, auto gain."""
from __future__ import annotations

from collections import deque
import math

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget

from box_options import BoxOptionsDialog, BoxStyle, apply_quality_to_style, preset_for_stem
import chromesthesia
import config
import visual_dynamics

_EPS = 1e-12


def _copy_padded(src, start, out):
    """Copy src[start:start+len(out)] into out, zero-filled outside src."""
    out.fill(0.0)
    a = max(start, 0)
    b = min(start + out.shape[0], src.shape[0])
    if b > a:
        out[a - start:b - start] = src[a:b]


class StemTracer:
    """Display state of one stem. Call update() once per redraw with the playhead frame."""

    def __init__(self, mono, sr, window_ms, center):
        self.mono = mono
        self.center = bool(center)
        dec = config.SCOPE_DECIMATION
        self.dec = dec
        self.dec_sr = sr / dec
        self.W = max(dec, int(round(window_ms * sr / 1000.0)))
        self.half = self.W // 2
        self.Wd = self.W // dec
        self.off = self.half // dec if self.center else 0
        self._hmax = max(self.W, int(config.SCOPE_MAX_SEARCH_S * sr))
        self.period = 0
        self.env = 0.0
        self.rms = 0.0
        self.peak = 0.0
        self._since_period = config.PERIOD_UPDATE_S
        region = 2 * self._hmax + self.W + self.half
        self._region = np.zeros(region, np.float32)
        self._dec = np.zeros(region // dec + 1, np.float32)
        self._seg = np.zeros(config.PERIOD_ANALYSIS_SAMPLES, np.float32)
        self._ref = np.zeros(self.Wd, np.float32)
        self._disp = np.zeros(self.W, np.float32)
        self.step = math.ceil(self.W / config.SCOPE_MAX_POINTS)
        self.npts = math.ceil(self.W / self.step)
        self.xs = np.linspace(0.0, 1.0, self.npts, dtype=np.float32)
        self.norm = np.zeros(self.npts, np.float32)
        self.px = np.zeros(self.npts, np.float32)
        self.py = np.zeros(self.npts, np.float32)

    def update(self, p, dt):
        p = int(p)
        self._since_period += dt
        if self._since_period >= config.PERIOD_UPDATE_S:
            self._since_period = 0.0
            self._estimate_period(p)

        H = self.W if self.period == 0 else max(self.W, min(self.period, self._hmax))
        r0 = p - H - self.half
        L = 2 * H + self.W + self.half
        reg = self._region[:L]
        _copy_padded(self.mono, r0, reg)
        M = L // self.dec
        d = self._dec[:M]
        np.mean(reg[:M * self.dec].reshape(M, self.dec), axis=1, out=d)
        d -= d.mean()

        s = p
        cross = np.flatnonzero((d[:-1] < 0) & (d[1:] >= 0)) + 1
        rel = cross * self.dec - (H + self.half)
        ok = (
            (rel >= -H) & (rel < H)
            & (cross - self.off >= 0)
            & (cross - self.off + self.Wd <= M)
        )
        cand = cross[ok]
        rel_ok = rel[ok]
        if cand.size > config.SCOPE_MAX_CANDIDATES:
            keep = np.argsort(np.abs(rel_ok), kind="stable")[:config.SCOPE_MAX_CANDIDATES]
            cand = cand[keep]
            rel_ok = rel_ok[keep]
        if cand.size and self.Wd <= M:
            starts = cand - self.off
            windows = sliding_window_view(d, self.Wd)[starts]
            ref_e = float(np.dot(self._ref, self._ref))
            if ref_e <= _EPS:
                k = int(np.argmin(np.abs(rel_ok)))
            else:
                norms = np.sqrt(np.einsum("ij,ij->i", windows, windows)) + _EPS
                scores = windows @ self._ref / (norms * math.sqrt(ref_e))
                k = int(np.argmax(scores))
            np.multiply(self._ref, 1.0 - config.SCOPE_REF_ALPHA, out=self._ref)
            np.add(self._ref, config.SCOPE_REF_ALPHA * windows[k], out=self._ref)
            s = r0 + self.dec * int(starts[k])

        _copy_padded(self.mono, s, self._disp)

        peak = float(np.max(np.abs(self._disp)))
        self.peak = peak
        self.rms = float(np.sqrt(np.mean(self._disp * self._disp)))
        self._update_gain(peak, dt)
        if self.env < config.GAIN_FLOOR:
            self.norm.fill(0.0)
        else:
            np.multiply(self._disp[::self.step], config.DISPLAY_PEAK / self.env, out=self.norm)
            np.clip(self.norm, -1.0, 1.0, out=self.norm)

    def _update_gain(self, peak, dt):
        if peak > self.env:
            attack = 1.0 - math.exp(-dt / config.GAIN_ATTACK_S)
            self.env += (peak - self.env) * attack
        else:
            release = math.exp(-dt / config.GAIN_RELEASE_S)
            self.env = max(peak, self.env * release)

    def _estimate_period(self, p):
        """Autocorrelation peak of the next analysis segment, in full-rate samples (0 = none)."""
        seg = self._seg
        _copy_padded(self.mono, p, seg)
        m = seg.shape[0] // self.dec
        d = seg[:m * self.dec].reshape(m, self.dec).mean(axis=1)
        d = d - d.mean()
        ac = np.fft.irfft(np.abs(np.fft.rfft(d, 2 * m)) ** 2, 2 * m)[:m]
        ac0 = float(ac[0])
        lo = max(1, int(math.floor(self.dec_sr / config.PERIOD_MAX_HZ)))
        hi = min(m - 1, int(math.ceil(self.dec_sr / config.PERIOD_MIN_HZ)))
        if ac0 <= _EPS or hi <= lo:
            self.period = 0
            return
        lags = np.arange(lo, hi + 1)
        r = ac[lo:hi + 1] * (m / (m - lags)) / ac0
        k = int(np.argmax(r))
        self.period = int(lags[k]) * self.dec if r[k] >= config.PERIOD_MIN_CORR else 0


class ScopeGrid(QWidget):
    order_changed = Signal(list)
    stem_mute_requested = Signal(int, bool)
    stem_solo_requested = Signal(int, bool)
    scan_sub_instruments_requested = Signal(int)
    detect_instruments_requested = Signal(int)
    status_message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 320)
        self.setMouseTracking(True)
        self._names: list[str] = []
        self._raw_names: list[str] = []
        self._monos: list[np.ndarray] = []
        self._sr = 44100
        self._tracers: list[StemTracer] = []
        self._columns = config.SCOPE_COLUMNS_DEFAULT
        self._window_ms = config.SCOPE_WINDOW_MS_DEFAULT
        self._center = config.SCOPE_CENTER_DEFAULT
        self._colors = config.SCOPE_COLORS_DEFAULT
        self._graphics_quality: str = config.GRAPHICS_QUALITY_DEFAULT
        self._gfx: dict = config.graphics_preset(self._graphics_quality)
        self._last_pos = -1

        self._order: list[int] = []
        self._styles: list[BoxStyle] = []
        self._chroma: list[chromesthesia.ChromesthesiaTracker] = []
        self._dynamics: list[visual_dynamics.StemDynamicsTracker] = []
        self._mix_env: float = config.MIX_ENV_FLOOR
        self._rel_loudness: list[float] = []
        self._trails: list[deque[np.ndarray]] = []
        self._frozen_norms: dict[int, np.ndarray] = {}
        self._phase_angles: list[float] = []
        self._muted: list[bool] = []
        self._soloed: list[bool] = []

        self._hover_slot = -1
        self._active_stem = -1
        self._active_stems: list[int] = []
        self._selected_stems: set[int] = set()
        self._drag_source_slot = -1
        self._drag_target_slot = -1
        self._dragging = False
        self._drag_press_pos: QPointF | None = None
        self._drag_pos: QPointF | None = None
        self._options_dialog: BoxOptionsDialog | None = None

        self._grid_pen = QPen(QColor(*config.GRID_COLOR), 1)
        self._label_pen = QPen(QColor(*config.LABEL_COLOR), 1)
        self._border_pen = QPen(QColor(*config.CELL_BORDER_COLOR), 1)
        self._label_font = QFont()
        self._label_font.setPointSize(9)
        self._badge_font = QFont()
        self._badge_font.setPointSize(8)
        self._badge_font.setBold(True)

    def set_song(self, names, monos, sr, *, stereos=None, raw_names=None):
        self._names = list(names)
        self._raw_names = list(raw_names) if raw_names is not None else list(names)
        if stereos is not None and len(stereos) == len(names):
            self._monos = [
                visual_dynamics.phase_safe_display_mono(st, rn)
                for st, rn in zip(stereos, self._raw_names)
            ]
        else:
            self._monos = list(monos)
        self._sr = int(sr)
        n = len(self._monos)
        self._order = list(range(n))
        self._styles = [
            apply_quality_to_style(preset_for_stem(rn), self._graphics_quality, rn)
            for rn in self._raw_names
        ]
        self._selected_stems.clear()
        self._active_stems = []
        self._chroma = [chromesthesia.ChromesthesiaTracker() for _ in range(n)]
        self._dynamics = [
            visual_dynamics.StemDynamicsTracker(phase_offset_s=(i % 4) * 0.011)
            for i in range(n)
        ]
        self._mix_env = config.MIX_ENV_FLOOR
        self._rel_loudness = [1.0] * n
        self._trails = [deque(maxlen=config.TRAIL_FRAMES) for _ in range(n)]
        self._frozen_norms.clear()
        self._phase_angles = [0.0] * n
        self._muted = [False] * n
        self._soloed = [False] * n
        self._hover_slot = -1
        self._drag_source_slot = -1
        self._drag_target_slot = -1
        self._dragging = False
        self._drag_press_pos = None
        self._drag_pos = None

        if self._options_dialog is not None:
            if n == 0:
                self.close_options_dialog()
            else:
                target = max(0, min(self._active_stem, n - 1))
                self._active_stem = target
                self._active_stems = [target]
                self._options_dialog.set_target(
                    target,
                    self._stem_display_label(target),
                    self._styles[target],
                    muted=self._muted[target],
                    soloed=self._soloed[target],
                )
        self._rebuild()

    def graphics_quality(self) -> str:
        return self._graphics_quality

    def set_graphics_quality(self, quality: str) -> None:
        key = str(quality) if quality in config.GRAPHICS_QUALITY_PRESETS else config.GRAPHICS_QUALITY_DEFAULT
        self._graphics_quality = key
        self._gfx = config.graphics_preset(key)
        for i, st in enumerate(self._styles):
            rn = self._raw_names[i] if i < len(self._raw_names) else self._stem_display_label(i)
            updated = apply_quality_to_style(st, key, rn)
            self._styles[i] = updated
            if (not updated.trail_echo or self._gfx["trail_frames"] <= 0) and i < len(self._trails):
                self._trails[i].clear()
        if self._gfx["trail_frames"] <= 0:
            for q in self._trails:
                q.clear()
        self._sync_open_dialog_targets()
        self.update()

    def set_settings(self, columns, window_ms, center, colors, graphics_quality=None):
        rebuild = (int(window_ms) != self._window_ms) or (bool(center) != self._center)
        self._columns = int(columns)
        self._window_ms = int(window_ms)
        self._center = bool(center)
        self._colors = bool(colors)
        quality_changed = False
        if graphics_quality is not None:
            key = (
                str(graphics_quality)
                if graphics_quality in config.GRAPHICS_QUALITY_PRESETS
                else config.GRAPHICS_QUALITY_DEFAULT
            )
            if key != self._graphics_quality:
                quality_changed = True
                self.set_graphics_quality(key)
        if rebuild:
            self._rebuild()
        elif not quality_changed:
            self.update()

    def _rebuild(self):
        n = len(self._monos)
        self._tracers = [StemTracer(m, self._sr, self._window_ms, self._center) for m in self._monos]
        if len(self._order) != n:
            self._order = list(range(n))
        if len(self._styles) != n:
            self._styles = [BoxStyle() for _ in range(n)]
        if len(self._chroma) != n:
            self._chroma = [chromesthesia.ChromesthesiaTracker() for _ in range(n)]
        if len(self._dynamics) != n:
            self._dynamics = [
                visual_dynamics.StemDynamicsTracker(phase_offset_s=(i % 4) * 0.011)
                for i in range(n)
            ]
        if len(self._rel_loudness) != n:
            self._rel_loudness = [1.0] * n
        if len(self._trails) != n:
            self._trails = [deque(maxlen=config.TRAIL_FRAMES) for _ in range(n)]
        else:
            for q in self._trails:
                q.clear()
        self._frozen_norms.clear()
        if len(self._phase_angles) != n:
            self._phase_angles = [0.0] * n
        if len(self._muted) != n:
            self._muted = [False] * n
        if len(self._soloed) != n:
            self._soloed = [False] * n
        self._last_pos = -1
        self.update()

    # ----- public interaction / customization helpers --------------------

    def _stem_display_label(self, stem_idx: int) -> str:
        if 0 <= stem_idx < len(self._names):
            return config.stem_label(self._names[stem_idx])
        return ""

    def box_order(self) -> list[int]:
        return list(self._order)

    def move_box(self, src_slot: int, dst_slot: int) -> bool:
        n = len(self._order)
        if not (0 <= src_slot < n and 0 <= dst_slot < n) or src_slot == dst_slot:
            return False
        self._order[src_slot], self._order[dst_slot] = self._order[dst_slot], self._order[src_slot]
        src_name = self._stem_display_label(self._order[dst_slot])
        dst_name = self._stem_display_label(self._order[src_slot])
        self.order_changed.emit(self.box_order())
        self.status_message.emit(f"Swapped {src_name} and {dst_name}.")
        self.update()
        return True

    def reset_order(self) -> None:
        n = len(self._tracers)
        if n == 0:
            return
        self._order = list(range(n))
        self.order_changed.emit(self.box_order())
        self.status_message.emit("Reset box order to default.")
        self.update()

    def set_box_order(self, order: list[int]) -> None:
        n = len(self._tracers)
        if n == 0:
            return
        valid: list[int] = []
        seen: set[int] = set()
        for idx in order:
            if 0 <= idx < n and idx not in seen:
                seen.add(idx)
                valid.append(idx)
        for idx in self._order:
            if 0 <= idx < n and idx not in seen:
                seen.add(idx)
                valid.append(idx)
        for idx in range(n):
            if idx not in seen:
                valid.append(idx)
        self._order = valid
        self.order_changed.emit(self.box_order())
        self.update()

    def box_style(self, stem_idx: int) -> BoxStyle:
        if 0 <= stem_idx < len(self._styles):
            return self._styles[stem_idx].clone()
        return BoxStyle()

    def set_box_style(self, stem_idx: int, style: BoxStyle) -> None:
        if not (0 <= stem_idx < len(self._styles)):
            return
        prev = self._styles[stem_idx]
        new_style = style.clone()
        self._styles[stem_idx] = new_style

        if new_style.frozen and not prev.frozen:
            if stem_idx < len(self._tracers):
                self._frozen_norms[stem_idx] = self._tracers[stem_idx].norm.copy()
        elif not new_style.frozen and prev.frozen:
            self._frozen_norms.pop(stem_idx, None)

        if not new_style.trail_echo and stem_idx < len(self._trails):
            self._trails[stem_idx].clear()

        switched_chroma = (new_style.color_mode == "chromesthesia") and (
            prev.color_mode != "chromesthesia"
            or new_style.chromesthesia_palette != prev.chromesthesia_palette
        )
        needs_chroma = (
            new_style.color_mode == "chromesthesia"
            or new_style.show_note_badge
            or new_style.note_aura
            or new_style.render_mode in ("polygon", "piano_keys", "spectrum")
            or (self._options_dialog is not None and self._active_stem == stem_idx)
        )
        if needs_chroma and stem_idx < len(self._monos) and stem_idx < len(self._tracers):
            playhead = max(0, self._last_pos)
            self._chroma[stem_idx].update(
                self._monos[stem_idx],
                playhead,
                self._sr,
                self._tracers[stem_idx].period,
                config.CHROMESTHESIA_UPDATE_S,
                palette=new_style.chromesthesia_palette,
                snap=switched_chroma,
            )
            self._sync_dialog_note()

        self.update()

    def selected_stems(self) -> list[int]:
        return sorted(self._selected_stems)

    def clear_selection(self) -> None:
        if not self._selected_stems:
            return
        self._selected_stems.clear()
        self.status_message.emit("Selection cleared.")
        self.update()

    def toggle_select_stem(self, stem_idx: int) -> None:
        if not (0 <= stem_idx < len(self._styles)):
            return
        if stem_idx in self._selected_stems:
            self._selected_stems.remove(stem_idx)
        else:
            self._selected_stems.add(stem_idx)
        count = len(self._selected_stems)
        if count == 0:
            self.status_message.emit("Selection cleared.")
        elif count == 1:
            only = next(iter(self._selected_stems))
            self.status_message.emit(
                f"Selected {self._stem_display_label(only)} — Ctrl+click more boxes to group edit."
            )
        else:
            self.status_message.emit(
                f"Selected {count} boxes — right-click any selected box to edit as a group."
            )
        if self._options_dialog is not None and count > 0:
            ordered = sorted(self._selected_stems)
            self._set_dialog_targets(ordered)
        self.update()

    def update_boxes_fields(self, stem_indices: list[int], patch: dict[str, object]) -> None:
        if not patch:
            return
        for idx in stem_indices:
            if 0 <= idx < len(self._styles):
                st = self._styles[idx].clone()
                for field, value in patch.items():
                    if hasattr(st, field):
                        setattr(st, field, value)
                self.set_box_style(idx, st)

    def reset_boxes_styles(self, stem_indices: list[int]) -> None:
        valid = [idx for idx in stem_indices if 0 <= idx < len(self._styles)]
        if not valid:
            return
        default_style = BoxStyle()
        for idx in valid:
            self.set_box_style(idx, default_style)
        self._sync_open_dialog_targets()
        self.status_message.emit(f"Reset visual style for {len(valid)} selected boxes.")

    def _on_group_mute_toggled(self, stem_indices: list[int], on: bool) -> None:
        for idx in stem_indices:
            self.stem_mute_requested.emit(int(idx), bool(on))

    def _on_group_solo_toggled(self, stem_indices: list[int], on: bool) -> None:
        for idx in stem_indices:
            self.stem_solo_requested.emit(int(idx), bool(on))

    def apply_style_to_all(self, style: BoxStyle) -> None:
        for i in range(len(self._styles)):
            self.set_box_style(i, style)
        self.status_message.emit("Applied box style to all stems.")

    def apply_instrument_presets(self) -> None:
        for i in range(len(self._styles)):
            rn = self._raw_names[i] if i < len(self._raw_names) else self._stem_display_label(i)
            self.set_box_style(i, apply_quality_to_style(preset_for_stem(rn), self._graphics_quality, rn))
        self._sync_open_dialog_targets()
        self.status_message.emit("Applied instrument presets to all stems.")

    def reset_box_style(self, stem_idx: int) -> None:
        if not (0 <= stem_idx < len(self._styles)):
            return
        default_style = BoxStyle()
        self.set_box_style(stem_idx, default_style)
        if self._options_dialog is not None and self._active_stem == stem_idx:
            self._sync_open_dialog_targets()
        self.status_message.emit(f"Reset visual style for {self._stem_display_label(stem_idx)}.")

    def set_stem_states(self, muted: list[bool], soloed: list[bool]) -> None:
        n = len(self._tracers)
        self._muted = [bool(muted[i]) if i < len(muted) else False for i in range(n)]
        self._soloed = [bool(soloed[i]) if i < len(soloed) else False for i in range(n)]
        if self._options_dialog is not None and 0 <= self._active_stem < n:
            self._options_dialog.sync_stem_state(
                self._muted[self._active_stem],
                self._soloed[self._active_stem],
            )
        self.update()

    def _sync_open_dialog_targets(self) -> None:
        if self._options_dialog is None or not self._active_stems:
            return
        valid = [i for i in self._active_stems if 0 <= i < len(self._styles)]
        if not valid:
            return
        self._set_dialog_targets(valid)

    def _set_dialog_targets(self, stem_indices: list[int]) -> None:
        if not stem_indices:
            return
        self._active_stems = [int(i) for i in stem_indices]
        self._active_stem = self._active_stems[0]
        primary = self._active_stem
        muted = self._muted[primary] if primary < len(self._muted) else False
        soloed = self._soloed[primary] if primary < len(self._soloed) else False
        if self._options_dialog is None:
            return
        if len(self._active_stems) > 1:
            labels = [self._stem_display_label(i) for i in self._active_stems]
            self._options_dialog.set_group_target(
                self._active_stems,
                labels,
                self._styles[primary],
                muted=muted,
                soloed=soloed,
            )
        else:
            self._options_dialog.set_target(
                primary,
                self._stem_display_label(primary),
                self._styles[primary],
                muted=muted,
                soloed=soloed,
            )

    def _ensure_options_dialog(self, primary_stem: int) -> BoxOptionsDialog:
        if self._options_dialog is None:
            label = self._stem_display_label(primary_stem)
            style = self._styles[primary_stem]
            muted = self._muted[primary_stem] if primary_stem < len(self._muted) else False
            soloed = self._soloed[primary_stem] if primary_stem < len(self._soloed) else False
            dlg = BoxOptionsDialog(primary_stem, label, style, muted=muted, soloed=soloed, parent=self)
            dlg.style_changed.connect(self.set_box_style)
            dlg.group_fields_changed.connect(self.update_boxes_fields)
            dlg.apply_all_requested.connect(self.apply_style_to_all)
            dlg.auto_presets_requested.connect(self.apply_instrument_presets)
            dlg.reset_box_requested.connect(self.reset_box_style)
            dlg.group_reset_requested.connect(self.reset_boxes_styles)
            dlg.reset_order_requested.connect(self.reset_order)
            dlg.mute_toggled.connect(self.stem_mute_requested.emit)
            dlg.group_mute_toggled.connect(self._on_group_mute_toggled)
            dlg.solo_toggled.connect(self.stem_solo_requested.emit)
            dlg.group_solo_toggled.connect(self._on_group_solo_toggled)
            dlg.clear_selection_requested.connect(self.clear_selection)
            dlg.scan_sub_instruments_requested.connect(self.scan_sub_instruments_requested.emit)
            dlg.detect_instruments_requested.connect(self.detect_instruments_requested.emit)
            dlg.dialog_closed.connect(self._on_options_closed)
            self._options_dialog = dlg
        return self._options_dialog

    def open_box_options(self, slot_idx: int, global_pos: QPoint | None = None) -> BoxOptionsDialog | None:
        if not (0 <= slot_idx < len(self._order)):
            return None
        stem_idx = self._order[slot_idx]
        if stem_idx in self._selected_stems and len(self._selected_stems) > 1:
            targets = [stem_idx] + sorted(self._selected_stems - {stem_idx})
        else:
            targets = [stem_idx]

        dlg = self._ensure_options_dialog(targets[0])
        self._set_dialog_targets(targets)

        if global_pos is not None:
            dlg.position_near(global_pos)
        if len(targets) == 1 and stem_idx < len(self._monos) and stem_idx < len(self._tracers):
            style = self._styles[stem_idx]
            self._chroma[stem_idx].update(
                self._monos[stem_idx],
                max(0, self._last_pos),
                self._sr,
                self._tracers[stem_idx].period,
                config.CHROMESTHESIA_UPDATE_S,
                palette=style.chromesthesia_palette,
                snap=True,
            )
        self._sync_dialog_note()
        dlg.show()
        dlg.raise_()
        self.update()
        return dlg

    def close_options_dialog(self) -> None:
        dlg = self._options_dialog
        if dlg is not None:
            self._options_dialog = None
            dlg.close()
        self._active_stem = -1
        self._active_stems = []
        self.update()

    def _on_options_closed(self) -> None:
        dlg = self._options_dialog
        self._options_dialog = None
        if dlg is not None:
            dlg.deleteLater()
        self._active_stem = -1
        self._active_stems = []
        self.update()

    def _sync_dialog_note(self) -> None:
        dlg = self._options_dialog
        if dlg is None or not (0 <= self._active_stem < len(self._chroma)):
            return
        tracker = self._chroma[self._active_stem]
        dlg.update_note_readout(tracker.note_label(), tracker.current_rgb())

    # ----- geometry / hit testing ----------------------------------------

    def _grid_dims(self) -> tuple[int, int]:
        n = len(self._order)
        cols = max(1, self._columns)
        rows = max(1, math.ceil(n / cols)) if n else 1
        return cols, rows

    def _cell_rect(self, slot: int) -> tuple[int, int, int, int]:
        cols, rows = self._grid_dims()
        cell_w = self.width() / cols
        cell_h = self.height() / rows
        r, c = divmod(slot, cols)
        x0 = int(c * cell_w)
        y0 = int(r * cell_h)
        w = int((c + 1) * cell_w) - x0
        h = int((r + 1) * cell_h) - y0
        return x0, y0, w, h

    def _slot_at(self, pos: QPointF) -> int:
        n = len(self._order)
        if n == 0 or self.width() <= 0 or self.height() <= 0:
            return -1
        x = pos.x()
        y = pos.y()
        if x < 0 or y < 0 or x >= self.width() or y >= self.height():
            return -1
        cols, rows = self._grid_dims()
        c = min(cols - 1, max(0, int(x * cols / self.width())))
        r = min(rows - 1, max(0, int(y * rows / self.height())))
        slot = r * cols + c
        return slot if 0 <= slot < n else -1

    # ----- mouse events --------------------------------------------------

    def mousePressEvent(self, event) -> None:
        slot = self._slot_at(event.position())
        if event.button() == Qt.MouseButton.LeftButton and slot >= 0:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.toggle_select_stem(self._order[slot])
                event.accept()
                return
            self._drag_source_slot = slot
            self._drag_target_slot = slot
            self._drag_press_pos = event.position()
            self._drag_pos = event.position()
            self._dragging = False
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton and slot >= 0:
            self.open_box_options(slot, event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        slot = self._slot_at(pos)
        if self._drag_source_slot >= 0 and self._drag_press_pos is not None:
            if not self._dragging:
                delta = pos - self._drag_press_pos
                if abs(delta.x()) + abs(delta.y()) >= QApplication.startDragDistance():
                    self._dragging = True
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._dragging:
                self._drag_pos = pos
                self._drag_target_slot = slot
                self.update()
                event.accept()
                return

        if slot != self._hover_slot:
            self._hover_slot = slot
            if slot >= 0:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.unsetCursor()
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_source_slot >= 0:
            if (
                self._dragging
                and self._drag_target_slot >= 0
                and self._drag_target_slot != self._drag_source_slot
            ):
                self.move_box(self._drag_source_slot, self._drag_target_slot)
            elif not self._dragging and self._selected_stems:
                self.clear_selection()
            self._drag_source_slot = -1
            self._drag_target_slot = -1
            self._drag_press_pos = None
            self._drag_pos = None
            self._dragging = False
            slot = self._slot_at(event.position())
            self._hover_slot = slot
            if slot >= 0:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.unsetCursor()
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        if not self._dragging and self._hover_slot != -1:
            self._hover_slot = -1
            self.unsetCursor()
            self.update()
        super().leaveEvent(event)

    # ----- animation tick ------------------------------------------------

    def tick(self, playhead, dt):
        """Advance the scopes to playhead. Does nothing (no redraw) when the playhead has not moved."""
        if not self._tracers or playhead == self._last_pos:
            return
        dt_val = max(float(dt), 0.0)
        for tracer in self._tracers:
            tracer.update(playhead, dt_val)

        # Mix-relative loudness tracking (fast attack, smooth release)
        max_env = max((t.env for t in self._tracers), default=0.0)
        if max_env > self._mix_env:
            attack = 1.0 - math.exp(-dt_val / config.MIX_ENV_ATTACK_S)
            self._mix_env += (max_env - self._mix_env) * attack
        else:
            release = math.exp(-dt_val / config.MIX_ENV_RELEASE_S)
            self._mix_env = max(config.MIX_ENV_FLOOR, max_env, self._mix_env * release)
        mix_ref = max(self._mix_env, config.MIX_ENV_FLOOR)

        for i, tracer in enumerate(self._tracers):
            style = self._styles[i]
            if tracer.env < config.GAIN_FLOOR:
                rel = 0.0
            else:
                ratio = tracer.env / mix_ref
                rel = min(1.15, (ratio ** 0.55) * 1.15)
            self._rel_loudness[i] = rel

            if style.trail_echo and not style.frozen and self._gfx["trail_frames"] > 0:
                self._trails[i].append(tracer.norm.copy())
            needs_chroma = (
                (style.color_mode == "chromesthesia" and style.render_mode != "piano_keys")
                or style.show_note_badge
                or style.note_aura
                or style.render_mode in ("polygon", "spectrum")
                or (self._options_dialog is not None and i == self._active_stem)
            )
            if needs_chroma:
                self._chroma[i].update(
                    self._monos[i],
                    playhead,
                    self._sr,
                    tracer.period,
                    dt_val,
                    palette=style.chromesthesia_palette,
                    update_interval_s=self._gfx["analysis_interval_s"],
                )
            active_qcolor = self._resolve_color(i, style)
            active_rgb = (active_qcolor.red(), active_qcolor.green(), active_qcolor.blue())
            needs_dynamics = (
                style.bg_mode != "off"
                or style.render_mode in ("piano_keys", "sparks", "spectrum")
            )
            if needs_dynamics and i < len(self._dynamics):
                self._dynamics[i].update(
                    self._monos[i],
                    playhead,
                    self._sr,
                    dt_val,
                    rel_loudness=rel,
                    decay_s=style.bg_decay_s,
                    active_rgb=active_rgb,
                    update_interval_s=self._gfx["analysis_interval_s"],
                    max_ripples=self._gfx["max_ripples"],
                )
            if style.render_mode in ("radial", "polygon", "lissajous"):
                speed = 0.55 + min(tracer.env, 1.0) * 1.15
                self._phase_angles[i] = (self._phase_angles[i] + dt_val * speed) % (2.0 * math.pi)
        self._last_pos = playhead
        self._sync_dialog_note()
        self.update()

    # ----- painting ------------------------------------------------------

    def _resolve_color(self, stem_idx: int, style: BoxStyle) -> QColor:
        if style.color_mode == "chromesthesia" and stem_idx < len(self._chroma):
            return QColor(*self._chroma[stem_idx].current_rgb())
        if style.color_mode == "custom":
            return QColor(*style.custom_color)
        if self._colors:
            return QColor(*config.STEM_COLORS[stem_idx % len(config.STEM_COLORS)])
        return QColor(*config.LINE_COLOR)

    def _prepare_display_norm(self, stem_idx: int, tracer: StemTracer, style: BoxStyle) -> np.ndarray:
        base = self._frozen_norms.get(stem_idx, tracer.norm) if style.frozen else tracer.norm
        scale = -style.gain_scale if style.invert else style.gain_scale
        if style.loudness_mode == "expressive" and not style.frozen and stem_idx < len(self._rel_loudness):
            scale *= self._rel_loudness[stem_idx]
        if abs(scale - 1.0) < 1e-4:
            return base
        return np.clip(base * scale, -1.25, 1.25)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0))
        if not self._tracers:
            painter.setPen(self._label_pen)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Open a song to see its stems")
            painter.end()
            return

        painter.setFont(self._label_font)
        for slot, stem_idx in enumerate(self._order):
            x0, y0, w, h = self._cell_rect(slot)
            self._draw_cell(painter, slot, stem_idx, self._tracers[stem_idx], x0, y0, w, h)

        # Draw highlight borders on top so adjacent cell edges never clip them.
        self._draw_overlay_borders(painter)

        # Draw floating translucent ghost preview while dragging a box.
        if self._dragging and self._drag_pos is not None and 0 <= self._drag_source_slot < len(self._order):
            self._draw_drag_ghost(painter, self._order[self._drag_source_slot], self._drag_pos)

        painter.end()

    def _draw_overlay_borders(self, painter: QPainter) -> None:
        for slot, stem_idx in enumerate(self._order):
            x0, y0, w, h = self._cell_rect(slot)
            rect = QRectF(x0 + 1.0, y0 + 1.0, max(1.0, w - 2.0), max(1.0, h - 2.0))
            if self._dragging and slot == self._drag_target_slot and slot != self._drag_source_slot:
                painter.setBrush(QColor(92, 235, 165, 28))
                pen = QPen(QColor(*config.CELL_DRAG_TARGET_COLOR), 2.5)
                painter.setPen(pen)
                painter.drawRect(rect)
            elif self._dragging and slot == self._drag_source_slot:
                painter.setBrush(QColor(0, 0, 0, 105))
                pen = QPen(QColor(*config.CELL_HOVER_BORDER_COLOR), 1.5, Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.drawRect(rect)
            elif stem_idx in self._active_stems and self._options_dialog is not None:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                pen = QPen(QColor(*config.CELL_ACTIVE_BORDER_COLOR), 2.0)
                painter.setPen(pen)
                painter.drawRect(rect)
            elif stem_idx in self._selected_stems:
                sr, sg, sb = config.CELL_SELECTED_BORDER_COLOR
                painter.setBrush(QColor(sr, sg, sb, 22))
                pen = QPen(QColor(sr, sg, sb), 2.0)
                painter.setPen(pen)
                painter.drawRect(rect)
                # Small selection dot badge in bottom-right corner
                bx = x0 + w - 13.0
                by = y0 + h - 13.0
                if w > 28 and h > 28:
                    painter.save()
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    painter.setBrush(QColor(sr, sg, sb, 230))
                    painter.setPen(QPen(QColor(25, 22, 36), 1.0))
                    painter.drawEllipse(QPointF(bx, by), 5.0, 5.0)
                    painter.restore()
            elif slot == self._hover_slot and not self._dragging:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                pen = QPen(QColor(*config.CELL_HOVER_BORDER_COLOR), 1.5)
                painter.setPen(pen)
                painter.drawRect(rect)

    def _draw_drag_ghost(self, painter: QPainter, stem_idx: int, pos: QPointF) -> None:
        gw, gh = 160.0, 62.0
        gx = max(4.0, min(self.width() - gw - 4.0, pos.x() - gw / 2.0))
        gy = max(4.0, min(self.height() - gh - 4.0, pos.y() - gh / 2.0))
        rect = QRectF(gx, gy, gw, gh)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, bool(self._gfx["antialiasing"]))
        painter.setBrush(QColor(*config.CELL_DRAG_GHOST_BG))
        painter.setPen(QPen(QColor(*config.CELL_DRAG_TARGET_COLOR), 1.5))
        painter.drawRoundedRect(rect, 7.0, 7.0)

        color = self._resolve_color(stem_idx, self._styles[stem_idx])
        painter.setPen(QPen(color, 1.5))
        mid_y = gy + gh * 0.62
        mini_pts = [
            QPointF(gx + 14.0 + k * (gw - 28.0) / 16.0, mid_y + math.sin(k * 0.9) * 10.0)
            for k in range(17)
        ]
        painter.drawPolyline(QPolygonF(mini_pts))

        painter.setFont(self._badge_font)
        painter.setPen(QColor(240, 244, 248))
        label = self._stem_display_label(stem_idx)
        painter.drawText(QRectF(gx + 10.0, gy + 6.0, gw - 20.0, 20.0), Qt.AlignmentFlag.AlignLeft, label)
        painter.restore()

    def _draw_cell(self, painter: QPainter, slot: int, stem_idx: int, tracer: StemTracer, x0: int, y0: int, w: int, h: int) -> None:
        if w <= 2 or h <= 2:
            return
        style = self._styles[stem_idx]
        base_color = self._resolve_color(stem_idx, style)

        painter.save()
        painter.setClipRect(x0, y0, w, h)

        dyn = self._dynamics[stem_idx] if stem_idx < len(self._dynamics) else None
        rel_loud = self._rel_loudness[stem_idx] if stem_idx < len(self._rel_loudness) else 1.0
        is_inactive = (
            style.loudness_mode == "expressive"
            and rel_loud < 0.12
            and (dyn is None or dyn.hit_level < 0.08)
        )

        # Dynamic reactive beat/hit background (before grid & shape)
        if dyn is not None and style.bg_mode != "off" and style.bg_intensity > 0.0:
            hit = dyn.hit_level * style.bg_intensity
            if hit > 0.015:
                hr, hg, hb = dyn.hit_rgb
                if style.bg_mode == "radial":
                    cx = x0 + w / 2.0
                    cy = y0 + h / 2.0
                    if self._gfx["gradients"]:
                        radius = max(w, h) * (0.45 + 0.35 * hit)
                        grad = QRadialGradient(cx, cy, max(1.0, radius))
                        grad.setColorAt(0.0, QColor(hr, hg, hb, int(min(170, hit * 145))))
                        grad.setColorAt(0.45, QColor(hr, hg, hb, int(min(85, hit * 65))))
                        grad.setColorAt(1.0, QColor(hr, hg, hb, 0))
                        painter.fillRect(x0, y0, w, h, QBrush(grad))
                    elif self._gfx["glow_passes"] >= 2:
                        painter.fillRect(x0, y0, w, h, QColor(hr, hg, hb, int(min(90, hit * 72))))
                        rx = w * (0.38 + 0.12 * hit)
                        ry = h * (0.42 + 0.12 * hit)
                        painter.save()
                        painter.setPen(Qt.PenStyle.NoPen)
                        painter.setBrush(QColor(hr, hg, hb, int(min(70, hit * 55))))
                        painter.drawEllipse(QPointF(cx, cy), rx, ry)
                        painter.restore()
                    else:
                        painter.fillRect(x0, y0, w, h, QColor(hr, hg, hb, int(min(115, hit * 95))))
                elif style.bg_mode == "wash":
                    painter.fillRect(x0, y0, w, h, QColor(hr, hg, hb, int(min(130, hit * 105))))
                elif style.bg_mode == "edge":
                    inner_rect = QRectF(x0 + 2.0, y0 + 2.0, max(1.0, w - 4.0), max(1.0, h - 4.0))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(QColor(hr, hg, hb, int(min(110, hit * 80))), 5))
                    painter.drawRect(inner_rect)
                    painter.setPen(QPen(QColor(hr, hg, hb, int(min(210, hit * 170))), 2))
                    painter.drawRect(inner_rect)

        # Optional synesthetic aura background tint
        if style.note_aura:
            aura_alpha = int(20 + min(tracer.env * 40.0, 28.0))
            aura = QColor(base_color.red(), base_color.green(), base_color.blue(), aura_alpha)
            painter.fillRect(x0, y0, w, h, aura)

        # Optional 8x4 graticule grid
        if style.show_grid:
            painter.setPen(self._grid_pen)
            for k in range(1, 8):
                x = x0 + w * k // 8
                painter.drawLine(x, y0, x, y0 + h - 1)
            for k in range(1, 4):
                y = y0 + h * k // 4
                painter.drawLine(x0, y, x0 + w - 1, y)

        # Optional trail echo behind the current frame
        trail_limit = int(self._gfx["trail_frames"])
        if style.trail_echo and trail_limit > 0 and self._trails[stem_idx]:
            trails = list(self._trails[stem_idx])[-trail_limit:]
            trail_alphas = (45, 75, 110)
            start_idx = max(0, len(trail_alphas) - len(trails))
            for t_idx, raw_norm in enumerate(trails):
                alpha = trail_alphas[min(len(trail_alphas) - 1, start_idx + t_idx)]
                scale = -style.gain_scale if style.invert else style.gain_scale
                if style.loudness_mode == "expressive" and not style.frozen:
                    scale *= rel_loud
                t_norm = raw_norm if abs(scale - 1.0) < 1e-4 else np.clip(raw_norm * scale, -1.25, 1.25)
                t_color = QColor(base_color.red(), base_color.green(), base_color.blue(), alpha)
                self._render_shape(painter, stem_idx, tracer, style, t_norm, t_color, x0, y0, w, h, is_trail=True)

        # Main live (or frozen) waveform / organic shape
        disp_norm = self._prepare_display_norm(stem_idx, tracer, style)
        self._render_shape(painter, stem_idx, tracer, style, disp_norm, base_color, x0, y0, w, h, is_trail=False)

        # Stem label top-left
        label = self._stem_display_label(stem_idx)
        tags: list[str] = []
        if style.frozen:
            tags.append("FROZEN")
        if stem_idx < len(self._muted) and self._muted[stem_idx]:
            tags.append("M")
        if stem_idx < len(self._soloed) and self._soloed[stem_idx]:
            tags.append("S")
        if tags:
            label = f"{label} [{'/'.join(tags)}]"
        painter.setFont(self._label_font)
        if is_inactive:
            lc = QColor(*config.LABEL_COLOR)
            lc.setAlpha(135)
            painter.setPen(QPen(lc, 1))
        else:
            painter.setPen(self._label_pen)
        painter.drawText(x0 + 7, y0 + 16, label)

        # Optional top-right live note badge pill
        if style.show_note_badge:
            self._draw_note_badge(painter, stem_idx, base_color, x0, y0, w)

        # Resting border
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if style.note_aura:
            resting = QColor(base_color.red(), base_color.green(), base_color.blue(), 85)
            painter.setPen(QPen(resting, 1))
        elif is_inactive:
            bc = QColor(*config.CELL_BORDER_COLOR)
            bc.setAlpha(130)
            painter.setPen(QPen(bc, 1))
        else:
            painter.setPen(self._border_pen)
        painter.drawRect(x0, y0, max(0, w - 1), max(0, h - 1))

        painter.restore()

    def _draw_note_badge(self, painter: QPainter, stem_idx: int, color: QColor, x0: int, y0: int, w: int) -> None:
        tracker = self._chroma[stem_idx] if stem_idx < len(self._chroma) else None
        text = tracker.note_label() if tracker is not None else "—"
        dot_color = (
            QColor(*tracker.current_rgb())
            if (tracker is not None and tracker.note.pitch_class >= 0)
            else color
        )
        painter.setFont(self._badge_font)
        metrics = painter.fontMetrics()
        tw = metrics.horizontalAdvance(text)
        pill_w = tw + 24
        pill_h = 18
        px = x0 + w - pill_w - 6
        py = y0 + 5
        if px < x0 + 60:
            return
        pill_rect = QRectF(px, py, pill_w, pill_h)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, bool(self._gfx["antialiasing"]))
        painter.setBrush(QColor(18, 21, 27, 210))
        painter.setPen(QPen(QColor(dot_color.red(), dot_color.green(), dot_color.blue(), 120), 1))
        painter.drawRoundedRect(pill_rect, pill_h / 2.0, pill_h / 2.0)

        painter.setBrush(QBrush(dot_color))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(px + 9.0, py + pill_h / 2.0), 3.5, 3.5)

        painter.setPen(QColor(235, 238, 244))
        painter.drawText(
            QRectF(px + 16.0, py, tw + 4.0, pill_h),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            text,
        )
        painter.restore()

    # ----- render modes --------------------------------------------------

    def _render_shape(
        self,
        painter: QPainter,
        stem_idx: int,
        tracer: StemTracer,
        style: BoxStyle,
        norm: np.ndarray,
        color: QColor,
        x0: int,
        y0: int,
        w: int,
        h: int,
        *,
        is_trail: bool = False,
    ) -> None:
        mode = style.render_mode
        lw = max(1, int(style.line_width))
        if mode == "radial":
            self._draw_radial(painter, stem_idx, norm, color, lw, x0, y0, w, h, is_trail)
            return
        if mode == "lissajous":
            self._draw_lissajous(painter, tracer, norm, color, lw, x0, y0, w, h, is_trail)
            return
        if mode == "polygon":
            self._draw_polygon(painter, stem_idx, tracer, norm, color, lw, x0, y0, w, h, is_trail)
            return
        if mode == "piano_keys":
            self._draw_piano_keys(painter, stem_idx, style, color, lw, x0, y0, w, h, is_trail)
            return
        if mode == "sparks":
            self._draw_sparks(painter, stem_idx, style, color, lw, x0, y0, w, h, is_trail)
            return
        if mode == "spectrum":
            self._draw_spectrum(painter, stem_idx, style, color, lw, x0, y0, w, h, is_trail)
            return
        if mode == "adaptive_wave":
            self._draw_adaptive_wave(painter, tracer, norm, color, lw, x0, y0, w, h, is_trail)
            return

        if len(norm) != len(tracer.py):
            return
        cy = y0 + h / 2.0
        amp = max(4.0, h / 2.0 - 8.0)
        xs = tracer.xs
        np.multiply(xs, w - 1, out=tracer.px)
        np.add(tracer.px, x0, out=tracer.px)
        np.multiply(norm, -amp, out=tracer.py)
        np.add(tracer.py, cy, out=tracer.py)
        max_pts = max(32, int(self._gfx["max_points"]))
        pt_step = max(1, len(norm) // max_pts) if len(norm) > max_pts else 1
        if pt_step > 1:
            px_list = tracer.px[::pt_step].tolist()
            py_list = tracer.py[::pt_step].tolist()
        else:
            px_list = tracer.px.tolist()
            py_list = tracer.py.tolist()

        if mode == "glow":
            glow_passes = int(self._gfx["glow_passes"])
            poly = QPolygonF([QPointF(a, b) for a, b in zip(px_list, py_list)])
            if not is_trail and glow_passes >= 3:
                outer = QColor(color.red(), color.green(), color.blue(), 55)
                mid = QColor(color.red(), color.green(), color.blue(), 120)
                painter.setPen(QPen(outer, lw + 5))
                painter.drawPolyline(poly)
                painter.setPen(QPen(mid, lw + 2))
                painter.drawPolyline(poly)
                painter.setPen(QPen(color, lw))
                painter.drawPolyline(poly)
            elif not is_trail and glow_passes == 2:
                mid = QColor(color.red(), color.green(), color.blue(), 115)
                painter.setPen(QPen(mid, lw + 2))
                painter.drawPolyline(poly)
                painter.setPen(QPen(color, lw))
                painter.drawPolyline(poly)
            else:
                painter.setPen(QPen(color, lw))
                painter.drawPolyline(poly)
        elif mode == "filled":
            points = [QPointF(a, b) for a, b in zip(px_list, py_list)]
            fill_alpha = max(12, color.alpha() // 4) if is_trail else 65
            fill_poly = [QPointF(x0, cy)] + points + [QPointF(x0 + w - 1, cy)]
            painter.setBrush(QColor(color.red(), color.green(), color.blue(), fill_alpha))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon(QPolygonF(fill_poly))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(color, lw))
            painter.drawPolyline(QPolygonF(points))
        elif mode == "ribbon":
            upper = [QPointF(a, cy - abs(b - cy)) for a, b in zip(px_list, py_list)]
            lower = [QPointF(a, cy + abs(b - cy)) for a, b in zip(px_list, py_list)]
            fill_alpha = max(14, color.alpha() // 3) if is_trail else 75
            painter.setBrush(QColor(color.red(), color.green(), color.blue(), fill_alpha))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon(QPolygonF(upper + list(reversed(lower))))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(color, lw))
            painter.drawPolyline(QPolygonF(upper))
            painter.drawPolyline(QPolygonF(lower))
        elif mode == "bars":
            n_bars = min(96, max(24, w // 4))
            n_pts = len(px_list)
            if n_pts > 0:
                step = max(1, n_pts // n_bars)
                painter.setPen(QPen(color, lw))
                for idx in range(0, n_pts, step):
                    x_val = int(round(px_list[idx]))
                    painter.drawLine(x_val, int(round(cy)), x_val, int(round(py_list[idx])))
        elif mode == "dots":
            pen = QPen(color, max(2, lw + 1))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawPoints(QPolygonF([QPointF(a, b) for a, b in zip(px_list, py_list)]))
        else:
            # Classic "line" oscilloscope trace
            painter.setPen(QPen(color, lw))
            painter.drawPolyline(QPolygonF([QPointF(a, b) for a, b in zip(px_list, py_list)]))

    def _draw_radial(
        self,
        painter: QPainter,
        stem_idx: int,
        norm: np.ndarray,
        color: QColor,
        lw: int,
        x0: int,
        y0: int,
        w: int,
        h: int,
        is_trail: bool,
    ) -> None:
        cx = x0 + w / 2.0
        cy = y0 + h / 2.0
        base_r = max(8.0, min(w, h) * 0.27)
        mod_r = base_r * 0.55
        phase = self._phase_angles[stem_idx] if stem_idx < len(self._phase_angles) else 0.0
        max_pts = max(32, int(self._gfx["max_points"]))
        n = min(180, len(norm), max_pts)
        if n < 3:
            return
        idx = np.linspace(0, len(norm) - 1, n).astype(np.int32)
        samples = norm[idx]
        angles = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False) + phase
        radii = base_r + samples * mod_r
        xs = cx + np.cos(angles) * radii
        ys = cy + np.sin(angles) * radii
        poly = QPolygonF([QPointF(float(a), float(b)) for a, b in zip(xs.tolist(), ys.tolist())])

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, bool(self._gfx["antialiasing"]))
        fill_alpha = 12 if is_trail else 30
        painter.setBrush(QColor(color.red(), color.green(), color.blue(), fill_alpha))
        painter.setPen(QPen(color, lw))
        painter.drawPolygon(poly)
        painter.restore()

    def _draw_lissajous(
        self,
        painter: QPainter,
        tracer: StemTracer,
        norm: np.ndarray,
        color: QColor,
        lw: int,
        x0: int,
        y0: int,
        w: int,
        h: int,
        is_trail: bool,
    ) -> None:
        cx = x0 + w / 2.0
        cy = y0 + h / 2.0
        radius = max(8.0, min(w, h) * 0.40)
        n = len(norm)
        if n < 4:
            return
        if tracer.period > 0 and tracer.step > 0:
            shift = max(1, (tracer.period // 4) // tracer.step) % n
            if shift == 0:
                shift = max(1, n // 4)
        else:
            shift = max(1, n // 4)
        ys_shifted = np.roll(norm, -shift)
        max_pts = max(32, int(self._gfx["max_points"]))
        stride = max(1, n // min(260, max_pts))
        xs = cx + norm[::stride] * radius
        ys = cy - ys_shifted[::stride] * radius
        poly = QPolygonF([QPointF(float(a), float(b)) for a, b in zip(xs.tolist(), ys.tolist())])

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, bool(self._gfx["antialiasing"]))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(color, lw))
        painter.drawPolyline(poly)
        if not is_trail and poly.size() > 0:
            painter.setBrush(QColor(color.red(), color.green(), color.blue(), 190))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(poly.last(), 3.0, 3.0)
        painter.restore()

    def _draw_polygon(
        self,
        painter: QPainter,
        stem_idx: int,
        tracer: StemTracer,
        norm: np.ndarray,
        color: QColor,
        lw: int,
        x0: int,
        y0: int,
        w: int,
        h: int,
        is_trail: bool,
    ) -> None:
        cx = x0 + w / 2.0
        cy = y0 + h / 2.0
        tracker = self._chroma[stem_idx] if stem_idx < len(self._chroma) else None
        if tracker is not None and tracker.note.pitch_class >= 0:
            sides = 3 + (tracker.note.pitch_class % 10)
        else:
            sides = 6
        verts = sides * 2
        phase = self._phase_angles[stem_idx] if stem_idx < len(self._phase_angles) else 0.0
        pulse = 1.0 + min(tracer.env, 1.0) * 0.25
        base_r = max(8.0, min(w, h) * 0.26 * pulse)

        n = len(norm)
        if n == 0:
            return
        points: list[QPointF] = []
        for k in range(verts):
            angle = phase + (2.0 * math.pi * k) / verts
            sample = float(norm[(k * n) // verts])
            is_outer = (k % 2 == 0)
            base_mult = 1.12 if is_outer else 0.72
            r = max(4.0, base_r * (base_mult + sample * 0.35))
            points.append(QPointF(cx + math.cos(angle) * r, cy + math.sin(angle) * r))

        poly = QPolygonF(points)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, bool(self._gfx["antialiasing"]))
        fill_alpha = 18 if is_trail else 45
        painter.setBrush(QColor(color.red(), color.green(), color.blue(), fill_alpha))
        if not is_trail and self._gfx["glow_passes"] > 1:
            glow = QColor(color.red(), color.green(), color.blue(), 75)
            painter.setPen(QPen(glow, lw + 3))
            painter.drawPolygon(poly)
        painter.setPen(QPen(color, lw))
        painter.drawPolygon(poly)
        painter.restore()

    def _draw_piano_keys(
        self,
        painter: QPainter,
        stem_idx: int,
        style: BoxStyle,
        base_color: QColor,
        lw: int,
        x0: int,
        y0: int,
        w: int,
        h: int,
        is_trail: bool,
    ) -> None:
        if is_trail:
            return
        dyn = self._dynamics[stem_idx] if stem_idx < len(self._dynamics) else None
        n_keys = config.PIANO_KEY_COUNT
        midi_min = config.PIANO_KEY_MIDI_MIN
        pad_x = 6.0
        usable_w = max(12.0, w - 2.0 * pad_x)
        col_w = usable_w / n_keys
        y_base = y0 + h - 8.0
        max_col_h = max(12.0, h - 30.0)
        black_pcs = {1, 3, 6, 8, 10}

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, bool(self._gfx["antialiasing"]))

        # Subtle piano-key ticks along the bottom
        for k in range(n_keys):
            pc = (midi_min + k) % 12
            kx = x0 + pad_x + k * col_w
            kw = max(1.0, col_w - 1.0)
            tick_h = 5.0 if pc in black_pcs else 3.0
            tick_col = QColor(28, 30, 38) if pc in black_pcs else QColor(68, 72, 84)
            painter.fillRect(QRectF(kx, y_base + 1.0, kw, tick_h), tick_col)

        if dyn is not None:
            for k in range(n_keys):
                level = float(dyn.key_levels[k])
                if level <= 0.03:
                    continue
                if style.color_mode == "chromesthesia":
                    pc = (midi_min + k) % 12
                    k_rgb = chromesthesia.note_to_rgb(pc, octave=4, palette=style.chromesthesia_palette)
                    k_color = QColor(*k_rgb)
                else:
                    k_color = base_color
                col_h = min(max_col_h, level * style.gain_scale * max_col_h)
                kx = x0 + pad_x + k * col_w
                kw = max(2.0, col_w - 1.0)
                ky = y_base - col_h

                # Soft outer column halo
                if self._gfx["piano_halos"]:
                    halo_rect = QRectF(kx - 1.5, ky - 2.0, kw + 3.0, col_h + 2.0)
                    painter.fillRect(
                        halo_rect,
                        QColor(k_color.red(), k_color.green(), k_color.blue(), int(min(100, 40 + level * 60))),
                    )

                # Vertical glowing light column
                if self._gfx["gradients"]:
                    grad = QLinearGradient(kx, ky, kx, y_base)
                    grad.setColorAt(0.0, QColor(k_color.red(), k_color.green(), k_color.blue(), int(min(245, 130 + level * 115))))
                    grad.setColorAt(1.0, QColor(k_color.red(), k_color.green(), k_color.blue(), 40))
                    painter.fillRect(QRectF(kx, ky, kw, col_h), QBrush(grad))
                else:
                    painter.fillRect(
                        QRectF(kx, ky, kw, col_h),
                        QColor(k_color.red(), k_color.green(), k_color.blue(), int(min(220, 100 + level * 110))),
                    )

                # Bright tip cap
                tip_color = k_color.lighter(135)
                painter.fillRect(QRectF(kx, ky, kw, max(2.0, float(lw) + 1.0)), tip_color)

        painter.restore()

    def _draw_sparks(
        self,
        painter: QPainter,
        stem_idx: int,
        style: BoxStyle,
        base_color: QColor,
        lw: int,
        x0: int,
        y0: int,
        w: int,
        h: int,
        is_trail: bool,
    ) -> None:
        if is_trail:
            return
        dyn = self._dynamics[stem_idx] if stem_idx < len(self._dynamics) else None
        if dyn is None:
            return

        cx = x0 + w / 2.0
        cy = y0 + h / 2.0
        min_dim = min(w, h)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, bool(self._gfx["antialiasing"]))
        painter.setBrush(Qt.BrushStyle.NoBrush)

        # Bold expanding shockwave rings
        for ripple in dyn.ripples:
            age = max(0.0, min(1.0, ripple.age))
            fade = (1.0 - age) ** 1.3
            r_px = min_dim * (0.10 + 0.40 * age)
            alpha = int(min(235, 235 * ripple.strength * fade))
            if alpha <= 4:
                continue
            rc = QColor(ripple.rgb[0], ripple.rgb[1], ripple.rgb[2], alpha)
            pen_w = max(1.5, 3.0 - age * 1.0)
            painter.setPen(QPen(rc, pen_w))
            painter.drawEllipse(QPointF(cx, cy), r_px, r_px)

        # Bold symmetrical percussion burst needles driven by fast 60 FPS spark detector
        spark_e = float(dyn.spark_energy)
        if spark_e > 0.04:
            profile = dyn.spark_profile
            n_sparks = profile.size
            if n_sparks > 0:
                pad_x = 10.0
                usable_w = max(12.0, w - 2.0 * pad_x)
                max_half = max(10.0, h * 0.44)  # up to ~88% of total box height

                # Brief subtle center flash core on impact
                flash_alpha = int(min(180, spark_e * 175))
                if flash_alpha > 8:
                    flash_r = max(4.0, min_dim * (0.04 + 0.08 * spark_e))
                    if self._gfx["gradients"]:
                        fgrad = QRadialGradient(cx, cy, flash_r)
                        fgrad.setColorAt(0.0, QColor(255, 255, 255, flash_alpha))
                        fgrad.setColorAt(0.45, QColor(base_color.red(), base_color.green(), base_color.blue(), int(flash_alpha * 0.7)))
                        fgrad.setColorAt(1.0, QColor(base_color.red(), base_color.green(), base_color.blue(), 0))
                        painter.setBrush(QBrush(fgrad))
                    else:
                        painter.setBrush(QColor(base_color.red(), base_color.green(), base_color.blue(), int(flash_alpha * 0.6)))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawEllipse(QPointF(cx, cy), flash_r, flash_r)
                    painter.setBrush(Qt.BrushStyle.NoBrush)

                center_idx = (n_sparks - 1) * 0.5
                half_span = max(1.0, center_idx)
                for idx in range(n_sparks):
                    val = float(profile[idx])
                    if val < 0.05:
                        continue
                    # Weight taller toward center like an explosive percussion shockburst
                    dist_norm = abs(idx - center_idx) / half_span
                    center_weight = 1.0 - 0.42 * (dist_norm ** 1.35)
                    half_len = min(max_half, val * spark_e * center_weight * style.gain_scale * max_half)
                    if half_len < 2.0:
                        continue
                    sx = x0 + pad_x + (idx + 0.5) * (usable_w / n_sparks)
                    spark_alpha = int(min(255, 95 + spark_e * val * 160))

                    # Outer colored glow stroke
                    sc = QColor(base_color.red(), base_color.green(), base_color.blue(), spark_alpha)
                    painter.setPen(QPen(sc, max(2, lw + 1)))
                    painter.drawLine(QPointF(sx, cy - half_len), QPointF(sx, cy + half_len))

                    # Bright hot core needle
                    if half_len > 6.0:
                        core_col = base_color.lighter(155)
                        core_col.setAlpha(min(255, int(spark_alpha * 0.95)))
                        painter.setPen(QPen(core_col, max(1, lw)))
                        painter.drawLine(QPointF(sx, cy - half_len * 0.72), QPointF(sx, cy + half_len * 0.72))

                    if self._gfx["spark_tips"]:
                        tip = base_color.lighter(165)
                        tip.setAlpha(spark_alpha)
                        painter.setBrush(tip)
                        painter.setPen(Qt.PenStyle.NoPen)
                        painter.drawEllipse(QPointF(sx, cy - half_len), 2.2, 2.2)
                        painter.drawEllipse(QPointF(sx, cy + half_len), 2.2, 2.2)
                        painter.setBrush(Qt.BrushStyle.NoBrush)

        painter.restore()

    def _draw_spectrum(
        self,
        painter: QPainter,
        stem_idx: int,
        style: BoxStyle,
        base_color: QColor,
        lw: int,
        x0: int,
        y0: int,
        w: int,
        h: int,
        is_trail: bool,
    ) -> None:
        if is_trail:
            return
        dyn = self._dynamics[stem_idx] if stem_idx < len(self._dynamics) else None
        if dyn is None or dyn.bands.size == 0:
            return

        bands = dyn.bands
        peaks = dyn.band_peaks
        n = bands.size
        pad_x = 6.0
        usable_w = max(8.0, w - 2.0 * pad_x)
        y_base = y0 + h - 8.0
        max_h = max(12.0, h - 28.0)

        crest_pts: list[QPointF] = []
        peak_pts: list[QPointF] = []
        for i in range(n):
            frac = i / max(1, n - 1)
            px = x0 + pad_x + frac * usable_w
            bh = min(max_h, float(bands[i]) * style.gain_scale * max_h)
            ph = min(max_h, float(peaks[i]) * style.gain_scale * max_h)
            crest_pts.append(QPointF(px, y_base - bh))
            peak_pts.append(QPointF(px, y_base - ph))

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, bool(self._gfx["antialiasing"]))

        # Translucent vertical gradient fill under crest
        fill_pts = [QPointF(x0 + pad_x, y_base)] + crest_pts + [QPointF(x0 + pad_x + usable_w, y_base)]
        if self._gfx["gradients"]:
            grad = QLinearGradient(x0, y_base - max_h, x0, y_base)
            grad.setColorAt(0.0, QColor(base_color.red(), base_color.green(), base_color.blue(), 135))
            grad.setColorAt(1.0, QColor(base_color.red(), base_color.green(), base_color.blue(), 18))
            painter.setBrush(QBrush(grad))
        else:
            painter.setBrush(QColor(base_color.red(), base_color.green(), base_color.blue(), 80))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(QPolygonF(fill_pts))

        # Faint peak-hold contour line
        painter.setBrush(Qt.BrushStyle.NoBrush)
        peak_col = QColor(base_color.red(), base_color.green(), base_color.blue(), 85)
        painter.setPen(QPen(peak_col, 1))
        painter.drawPolyline(QPolygonF(peak_pts))

        # Soft glow + crisp crest polyline
        if self._gfx["glow_passes"] > 1:
            glow_col = QColor(base_color.red(), base_color.green(), base_color.blue(), 75)
            painter.setPen(QPen(glow_col, lw + 3))
            painter.drawPolyline(QPolygonF(crest_pts))
        painter.setPen(QPen(base_color, lw))
        painter.drawPolyline(QPolygonF(crest_pts))

        painter.restore()

    def _draw_adaptive_wave(
        self,
        painter: QPainter,
        tracer: StemTracer,
        norm: np.ndarray,
        color: QColor,
        lw: int,
        x0: int,
        y0: int,
        w: int,
        h: int,
        is_trail: bool,
    ) -> None:
        n = len(norm)
        if n < 2:
            return
        if tracer.period > 0 and tracer.step > 0:
            target_len = int(round((4.0 * tracer.period) / tracer.step))
        else:
            target_len = max(24, n // 3)
        slice_len = max(min(24, n), min(n, target_len))
        start = (n - slice_len) // 2
        sl = norm[start:start + slice_len]
        max_pts = max(32, int(self._gfx["max_points"]))
        if len(sl) > max_pts:
            pt_step = max(1, len(sl) // max_pts)
            sl = sl[::pt_step]
            slice_len = len(sl)

        cy = y0 + h / 2.0
        amp = max(4.0, h / 2.0 - 8.0)
        xs = np.linspace(float(x0), float(x0 + w - 1), slice_len, dtype=np.float32)
        ys = cy - sl * amp
        poly = QPolygonF([QPointF(float(a), float(b)) for a, b in zip(xs.tolist(), ys.tolist())])

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, bool(self._gfx["antialiasing"]))
        if not is_trail and self._gfx["glow_passes"] > 1:
            halo = QColor(color.red(), color.green(), color.blue(), 65)
            painter.setPen(QPen(halo, lw + 4))
            painter.drawPolyline(poly)
        painter.setPen(QPen(color, lw))
        painter.drawPolyline(poly)
        painter.restore()
