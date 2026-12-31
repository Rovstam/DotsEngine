"""Main window, settings dialog, model selector, and background loader."""
from __future__ import annotations

import json
import logging
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QEvent, QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QStyle,
    QVBoxLayout,
    QWidget,
)

import cache
import config
import db
import dynamic
import scan
import stage2
import stage2_ui
from player import Player, default_output_endpoint_id, refresh_audio_backend
from scope import ScopeGrid

log = logging.getLogger("dotsengine.ui")

STEM_MUTE_KEYS = "1234567890-="
STEM_SOLO_KEYS = "!@#$%^&*()_+"
_SHIFT_SOLO_QT_KEYS = (
    int(Qt.Key.Key_1),
    int(Qt.Key.Key_2),
    int(Qt.Key.Key_3),
    int(Qt.Key.Key_4),
    int(Qt.Key.Key_5),
    int(Qt.Key.Key_6),
    int(Qt.Key.Key_7),
    int(Qt.Key.Key_8),
    int(Qt.Key.Key_9),
    int(Qt.Key.Key_0),
    int(Qt.Key.Key_Minus),
    int(Qt.Key.Key_Equal),
)
_STEM_COLS_PER_ROW = 6

DEFAULT_SETTINGS = {
    "model_name": config.MODEL_NAME,
    "scope_columns": config.SCOPE_COLUMNS_DEFAULT,
    "scope_window_ms": config.SCOPE_WINDOW_MS_DEFAULT,
    "scope_center": config.SCOPE_CENTER_DEFAULT,
    "scope_line_colors": config.SCOPE_COLORS_DEFAULT,
    "graphics_quality": config.GRAPHICS_QUALITY_DEFAULT,
    "deformer_overlap": config.SCAN_OVERLAP,
    "scan_threads": config.SCAN_THREADS,
    "dynamic_stems": config.DYNAMIC_STEMS_DEFAULT,
}


def load_settings() -> dict:
    try:
        raw = json.loads(config.SETTINGS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return dict(DEFAULT_SETTINGS)
    except (OSError, ValueError):
        log.exception("settings file unreadable, using defaults: %s", config.SETTINGS_PATH)
        return dict(DEFAULT_SETTINGS)
    try:
        model_name = raw.get("model_name", DEFAULT_SETTINGS["model_name"])
        if model_name not in config.MODELS:
            model_name = config.MODEL_NAME
        graphics_quality = raw.get("graphics_quality", DEFAULT_SETTINGS["graphics_quality"])
        if graphics_quality not in config.GRAPHICS_QUALITY_PRESETS:
            graphics_quality = config.GRAPHICS_QUALITY_DEFAULT
        return {
            "model_name": model_name,
            "scope_columns": min(
                max(int(raw.get("scope_columns", DEFAULT_SETTINGS["scope_columns"])), config.SCOPE_COLUMNS_MIN),
                config.SCOPE_COLUMNS_MAX,
            ),
            "scope_window_ms": min(
                max(int(raw.get("scope_window_ms", DEFAULT_SETTINGS["scope_window_ms"])), config.SCOPE_WINDOW_MS_MIN),
                config.SCOPE_WINDOW_MS_MAX,
            ),
            "scope_center": bool(raw.get("scope_center", DEFAULT_SETTINGS["scope_center"])),
            "scope_line_colors": bool(raw.get("scope_line_colors", DEFAULT_SETTINGS["scope_line_colors"])),
            "graphics_quality": graphics_quality,
            "deformer_overlap": min(
                max(float(raw.get("deformer_overlap", DEFAULT_SETTINGS["deformer_overlap"])), 0.0),
                0.75,
            ),
            "scan_threads": min(
                max(int(raw.get("scan_threads", DEFAULT_SETTINGS["scan_threads"])), config.SCAN_THREADS_MIN),
                config.SCAN_THREADS_MAX,
            ),
            "dynamic_stems": bool(raw.get("dynamic_stems", DEFAULT_SETTINGS["dynamic_stems"])),
        }
    except (TypeError, ValueError, AttributeError):
        log.exception("settings file has invalid values, using defaults: %s", config.SETTINGS_PATH)
        return dict(DEFAULT_SETTINGS)


def save_settings(settings: dict) -> None:
    config.SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.SETTINGS_PATH.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def _fmt_time(frames: int, sr: int) -> str:
    seconds = int(frames / sr) if sr else 0
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


class LoadThread(QThread):
    """Hashes the file and either loads its cached stems or reports that a scan is needed."""

    result = Signal(object)
    progress = Signal(str)

    def __init__(self, path, model_name, sha=None):
        super().__init__()
        self.path = str(path)
        self.model_name = model_name
        self.sha = sha

    def run(self):
        try:
            name = Path(self.path).name
            if self.sha is None:
                self.progress.emit(f"Hashing {name}...")
                sha = cache.file_sha256(self.path)
            else:
                sha = self.sha
            if cache.is_complete(sha, model=self.model_name):
                self.progress.emit(f"Loading cached {self.model_name} stems for {name}...")
                self.result.emit(("cached", cache.load_song(sha, self.path, model=self.model_name)))
            else:
                self.progress.emit(f"Reading audio duration for {name}...")
                self.result.emit(("scan", (self.path, sha, cache.source_duration(self.path), self.model_name)))
        except Exception:
            self.result.emit(("error", traceback.format_exc()))


class DynamicThread(QThread):
    """Runs Dynamic Stems DSP post-processing off the UI thread."""

    result = Signal(object)
    progress = Signal(float, str)

    def __init__(self, raw_song: cache.Song, preserve_transport: bool = False):
        super().__init__()
        self.raw_song = raw_song
        self.preserve_transport = preserve_transport
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    def run(self):
        try:
            if cache.is_dynamic_complete(self.raw_song.sha, model=self.raw_song.model):
                self.progress.emit(0.15, "Loading cached dynamic stems...")
                try:
                    res = dynamic.load_dynamic_cache(self.raw_song)
                except Exception:
                    log.warning(
                        "failed to load cached dynamic stems for %s (%s); recomputing",
                        self.raw_song.sha,
                        self.raw_song.model,
                        exc_info=True,
                    )
                    res = None
                if self._cancelled.is_set():
                    self.result.emit(("cancelled", None, self.preserve_transport))
                    return
                if res is not None:
                    self.progress.emit(1.0, "Loaded from cache")
                    self.result.emit(("ok", res, self.preserve_transport))
                    return

            res = dynamic.build_dynamic_stems(
                self.raw_song,
                on_progress=lambda frac, stage: self.progress.emit(frac * 0.95, stage),
                cancel_check=self._cancelled.is_set,
            )
            if self._cancelled.is_set():
                raise dynamic.DynamicCancelled()
            self.progress.emit(0.97, "Saving dynamic stems to cache...")
            try:
                dynamic.save_dynamic_cache(res, replace_existing=True)
            except Exception:
                log.warning(
                    "could not save dynamic stems cache for %s (%s)",
                    self.raw_song.sha,
                    self.raw_song.model,
                    exc_info=True,
                )
            self.progress.emit(1.0, "Done")
            self.result.emit(("ok", res, self.preserve_transport))
        except dynamic.DynamicCancelled:
            self.result.emit(("cancelled", None, self.preserve_transport))
        except Exception:
            self.result.emit(("error", traceback.format_exc(), self.preserve_transport))


class ClickSlider(QSlider):
    """Horizontal slider that jumps to the clicked position."""

    clicked_value = Signal(int)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.width() > 0:
            value = QStyle.sliderValueFromPosition(
                self.minimum(), self.maximum(), int(event.position().x()), self.width()
            )
            self.setValue(value)
            self.clicked_value.emit(value)
        super().mousePressEvent(event)


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self._model_name = settings.get("model_name", config.MODEL_NAME)
        self._dynamic_stems = bool(settings.get("dynamic_stems", config.DYNAMIC_STEMS_DEFAULT))
        form = QFormLayout(self)
        self.columns = QSpinBox()
        self.columns.setRange(config.SCOPE_COLUMNS_MIN, config.SCOPE_COLUMNS_MAX)
        self.columns.setValue(settings["scope_columns"])
        self.window_ms = QSpinBox()
        self.window_ms.setRange(config.SCOPE_WINDOW_MS_MIN, config.SCOPE_WINDOW_MS_MAX)
        self.window_ms.setSuffix(" ms")
        self.window_ms.setValue(settings["scope_window_ms"])
        self.center = QCheckBox("Center waveform on one cycle boundary")
        self.center.setChecked(settings["scope_center"])
        self.colors = QCheckBox("Per-stem line colors")
        self.colors.setChecked(settings["scope_line_colors"])
        self.graphics_quality = QComboBox()
        self.graphics_quality.setToolTip(
            "Adjusts visual effects and per-box graphics detail (gradients, antialiasing, "
            "glow passes, beat background style, and waveform detail) without reducing frame rate. "
            "High keeps all full effects."
        )
        for key, label in config.GRAPHICS_QUALITY_CHOICES:
            self.graphics_quality.addItem(label, key)
        gq_key = settings.get("graphics_quality", config.GRAPHICS_QUALITY_DEFAULT)
        gq_idx = self.graphics_quality.findData(gq_key)
        self.graphics_quality.setCurrentIndex(gq_idx if gq_idx >= 0 else 0)
        self.overlap = QComboBox()
        for val, label in config.SCAN_OVERLAP_CHOICES:
            self.overlap.addItem(label, val)
        target_overlap = float(settings.get("deformer_overlap", config.SCAN_OVERLAP))
        best_idx = min(
            range(len(config.SCAN_OVERLAP_CHOICES)),
            key=lambda i: abs(config.SCAN_OVERLAP_CHOICES[i][0] - target_overlap),
        )
        self.overlap.setCurrentIndex(best_idx)
        self.threads = QSpinBox()
        self.threads.setRange(config.SCAN_THREADS_MIN, config.SCAN_THREADS_MAX)
        self.threads.setValue(int(settings.get("scan_threads", config.SCAN_THREADS)))
        form.addRow("Grid columns", self.columns)
        form.addRow("Window length", self.window_ms)
        form.addRow("", self.center)
        form.addRow("", self.colors)
        form.addRow("Graphics quality", self.graphics_quality)
        form.addRow("DeFormer overlap", self.overlap)
        form.addRow("CPU threads", self.threads)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self) -> dict:
        return {
            "model_name": self._model_name,
            "scope_columns": self.columns.value(),
            "scope_window_ms": self.window_ms.value(),
            "scope_center": self.center.isChecked(),
            "scope_line_colors": self.colors.isChecked(),
            "graphics_quality": str(self.graphics_quality.currentData()),
            "deformer_overlap": float(self.overlap.currentData()),
            "scan_threads": self.threads.value(),
            "dynamic_stems": self._dynamic_stems,
        }


class MainWindow(QMainWindow):
    def __init__(self, initial_model=None):
        super().__init__()
        self.setWindowTitle(config.APP_NAME)
        self.resize(1280, 780)
        self.setAcceptDrops(True)
        self.settings = load_settings()
        if initial_model is not None:
            config.model_info(initial_model)
            self.settings["model_name"] = initial_model
        self.song = None
        self._raw_song = None
        self._dynamic_result = None
        self._dynamic_worker = None
        self._stage2_job = None
        self._stage2_extractions: list[stage2.Stage2Extraction] = []
        self.player = None
        self.job = None
        self._loader = None
        self._busy = False
        self._replace_existing = False
        self._mute: list[bool] = []
        self._solo: list[bool] = []
        self._mute_btns: list[QPushButton] = []
        self._solo_btns: list[QPushButton] = []
        self._last_tick = time.perf_counter()
        self._audio_endpoint_id = default_output_endpoint_id()
        self._last_device_check = time.perf_counter()
        self._audio_retry_at = 0.0
        self._audio_retries = 0
        self._build_ui()
        self._rebuild_stem_controls(config.model_stems(self._selected_model()))
        self._init_db()
        self._timer = QTimer(self)
        self._apply_graphics_quality()
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    def _selected_model(self) -> str:
        data = self.model_combo.currentData()
        if data in config.MODELS:
            return str(data)
        return self.settings["model_name"]

    def _build_ui(self):
        self._central = QWidget()
        self._central.setObjectName("central")
        self.setCentralWidget(self._central)
        root = QVBoxLayout(self._central)
        self._root = root
        m = root.contentsMargins()
        self._root_margins = (m.left(), m.top(), m.right(), m.bottom())

        self._top_panel = QWidget()
        top_root = QVBoxLayout(self._top_panel)
        top_root.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.open_btn = self._button("Open file...", self.open_dialog)
        self.play_btn = self._button("Play", self.toggle_play)
        self.settings_btn = self._button("Settings...", self.open_settings)

        model_label = QLabel("Model:")
        self.model_combo = QComboBox()
        self.model_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for key, info in config.MODELS.items():
            self.model_combo.addItem(info["label"], key)
        idx = self.model_combo.findData(self.settings["model_name"])
        if idx >= 0:
            self.model_combo.setCurrentIndex(idx)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)

        self.dynamic_check = QCheckBox("Dynamic stems")
        self.dynamic_check.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.dynamic_check.setChecked(bool(self.settings["dynamic_stems"]))
        self.dynamic_check.setToolTip(
            "Toggle between cached Dynamic Stems (checked) and default model stems (unchecked). "
            "Dynamic stems are saved to cache automatically so songs don't rescan every time."
        )
        self.dynamic_check.toggled.connect(self._on_dynamic_toggled)

        self.rescan_btn = self._button("Scan with model", self.rescan_current)
        self.rescan_btn.setVisible(False)
        self.rescan_btn.setEnabled(False)

        self.extract_btn = self._button("Extract instrument...", self.open_extract_instrument)
        self.extract_btn.setEnabled(False)
        self.extract_btn.setToolTip(
            "Extract a specific instrument out of a stem using a reference clip (Stage-2 Banquet)."
        )

        self.title_label = QLabel("No song loaded")
        self.title_label.setStyleSheet("font-weight: bold;")
        self.time_label = QLabel("00:00 / 00:00")
        for w in (
            self.open_btn,
            self.play_btn,
            self.settings_btn,
            model_label,
            self.model_combo,
            self.dynamic_check,
            self.extract_btn,
            self.rescan_btn,
        ):
            top.addWidget(w)
        top.addStretch(1)
        top.addWidget(self.title_label)
        top.addStretch(1)
        top.addWidget(self.time_label)
        top_root.addLayout(top)

        scan_row = QHBoxLayout()
        self.scan_label = QLabel()
        self.scan_bar = QProgressBar()
        self.scan_bar.setRange(0, 1000)
        self.cancel_btn = self._button("Cancel", self._on_cancel_clicked)
        scan_row.addWidget(self.scan_label, 1)
        scan_row.addWidget(self.scan_bar, 2)
        scan_row.addWidget(self.cancel_btn)
        top_root.addLayout(scan_row)
        root.addWidget(self._top_panel)
        self._set_scan_visible(False)

        self.scope = ScopeGrid()
        self.scope.set_settings(
            self.settings["scope_columns"],
            self.settings["scope_window_ms"],
            self.settings["scope_center"],
            self.settings["scope_line_colors"],
        )
        self.scope.stem_mute_requested.connect(self._on_scope_mute_requested)
        self.scope.stem_solo_requested.connect(self._on_scope_solo_requested)
        self.scope.status_message.connect(lambda msg: self.status.showMessage(msg))
        root.addWidget(self.scope, 1)

        self._bottom_panel = QWidget()
        bottom_root = QVBoxLayout(self._bottom_panel)
        bottom_root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self._bottom_panel)

        self._stem_panel = QWidget()
        self._stem_grid = QGridLayout(self._stem_panel)
        self._stem_grid.setContentsMargins(0, 0, 0, 0)
        self._stem_grid.setHorizontalSpacing(12)
        self._stem_grid.setVerticalSpacing(4)
        bottom_root.addWidget(self._stem_panel)

        seek_row = QHBoxLayout()
        self.seek = ClickSlider(Qt.Orientation.Horizontal)
        self.seek.setRange(0, config.SEEK_STEPS)
        self.seek.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.seek.sliderMoved.connect(self._seek_slider)
        self.seek.clicked_value.connect(self._seek_slider)
        seek_row.addWidget(self.seek, 1)
        seek_row.addWidget(QLabel("Volume"))
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(round(config.VOLUME_DEFAULT * 100))
        self.volume.setFixedWidth(160)
        self.volume.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume.valueChanged.connect(self._set_volume)
        seek_row.addWidget(self.volume)
        bottom_root.addLayout(seek_row)

        self.status = self.statusBar()
        self.status.showMessage("Open a music file (button, or drag it here).")

    def _rebuild_stem_controls(self, stem_names):
        while self._stem_grid.count():
            item = self._stem_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        names = list(stem_names)
        self._mute = [False] * len(names)
        self._solo = [False] * len(names)
        self._mute_btns = []
        self._solo_btns = []

        for i, name in enumerate(names):
            row, col = divmod(i, _STEM_COLS_PER_ROW)
            cell = QWidget()
            cell_layout = QHBoxLayout(cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.setSpacing(4)

            key_hint = STEM_MUTE_KEYS[i] if i < len(STEM_MUTE_KEYS) else ""
            label_text = config.stem_label(name)
            display = f"{key_hint} {label_text}" if key_hint else label_text
            cell_layout.addWidget(QLabel(display))

            mute = self._button("M", None, checkable=True)
            mute.setFixedWidth(28)
            mute.setToolTip(
                f"Mute {label_text} (key {key_hint})" if key_hint else f"Mute {label_text}"
            )
            mute.toggled.connect(lambda on, idx=i: self._on_mute(idx, on))

            solo = self._button("S", None, checkable=True)
            solo.setFixedWidth(28)
            solo.setToolTip(
                f"Solo {label_text} (key Shift+{key_hint})" if key_hint else f"Solo {label_text}"
            )
            solo.toggled.connect(lambda on, idx=i: self._on_solo(idx, on))

            self._mute_btns.append(mute)
            self._solo_btns.append(solo)
            cell_layout.addWidget(mute)
            cell_layout.addWidget(solo)
            cell_layout.addStretch(1)
            self._stem_grid.addWidget(cell, row, col)
        if hasattr(self, "scope"):
            self.scope.set_stem_states(self._mute, self._solo)

    def _sync_model_controls(self):
        busy = self._busy or self.job is not None or self._stage2_job is not None
        self.model_combo.setEnabled(not busy)
        self.dynamic_check.setEnabled(not busy)
        if hasattr(self, "extract_btn"):
            self.extract_btn.setEnabled(self.song is not None and not busy)
        selected = self._selected_model()
        if self.song is None:
            self.rescan_btn.setVisible(False)
            self.rescan_btn.setEnabled(False)
        elif self.song.model != selected:
            self.rescan_btn.setText("Scan with model")
            self.rescan_btn.setToolTip(
                "Separate this song with the selected model (caches for other models are kept)."
            )
            self.rescan_btn.setVisible(True)
            self.rescan_btn.setEnabled(not busy)
        else:
            self.rescan_btn.setText("Rescan...")
            self.rescan_btn.setToolTip(
                "Re-run separation for this song (replaces old cached stems for this model)."
            )
            self.rescan_btn.setVisible(True)
            self.rescan_btn.setEnabled(not busy)

    def _apply_chrome(self, visible):
        self._top_panel.setVisible(visible)
        self._bottom_panel.setVisible(visible)
        self.statusBar().setVisible(visible)
        self._root.setContentsMargins(*(self._root_margins if visible else (0, 0, 0, 0)))
        self._central.setStyleSheet("" if visible else "#central { background-color: black; }")

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._apply_chrome(not self.isFullScreen())

    def _button(self, text, slot, checkable=False):
        btn = QPushButton(text)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCheckable(checkable)
        if slot is not None:
            btn.clicked.connect(slot)
        return btn

    def _init_db(self):
        try:
            db.init_db()
        except Exception as exc:
            log.exception("database initialisation failed")
            self.status.showMessage(f"Database unavailable: {exc}")

    def _set_scan_visible(self, visible):
        self.scan_label.setVisible(visible)
        self.scan_bar.setVisible(visible)
        self.cancel_btn.setVisible(visible)

    def _show_activity(
        self,
        text: str,
        *,
        fraction: float | None = None,
        cancellable: bool = False,
        cancel_text: str = "Cancel",
    ):
        self.scan_label.setText(text)
        self.scan_label.setVisible(True)
        self.scan_bar.setVisible(True)
        if fraction is None:
            self.scan_bar.setRange(0, 0)
        else:
            self.scan_bar.setRange(0, 1000)
            self.scan_bar.setValue(int(min(max(float(fraction), 0.0), 1.0) * 1000))
        self.cancel_btn.setText(cancel_text)
        self.cancel_btn.setVisible(cancellable)
        self.cancel_btn.setEnabled(cancellable)

    def _hide_activity(self):
        self.scan_bar.setRange(0, 1000)
        self.scan_bar.setValue(0)
        self._set_scan_visible(False)

    def _on_cancel_clicked(self):
        if self.job is not None:
            self.cancel_scan()
        elif self._stage2_job is not None:
            self.cancel_stage2()
        elif self._dynamic_worker is not None and self._dynamic_worker.isRunning():
            self._dynamic_worker.cancel()
            self.cancel_btn.setEnabled(False)
            self.scan_label.setText("Cancelling dynamic stems analysis...")
            self.status.showMessage("Cancelling dynamic stems analysis...")

    # ----- model switching -----------------------------------------------

    def _on_model_changed(self, _index):
        new_model = self._selected_model()
        label = config.model_info(new_model)["label"]
        self.settings["model_name"] = new_model
        try:
            save_settings(self.settings)
        except OSError:
            log.exception("could not save model setting")

        if self.song is not None:
            if self.song.model == new_model:
                self._sync_model_controls()
                self.status.showMessage(f"Model set to {label}.")
            elif cache.is_complete(self.song.sha, model=new_model) and not (self._busy or self.job is not None):
                self._busy = True
                self._sync_model_controls()
                self.status.showMessage(f"Loading cached {label} stems for {self.song.title}...")
                self._start_loader(self.song.path, new_model, sha=self.song.sha)
            else:
                self._sync_model_controls()
                self.status.showMessage(
                    f"Model set to {label} (not cached for this song — click 'Scan with model' or press R to separate)."
                )
        else:
            self._rebuild_stem_controls(config.model_stems(new_model))
            self._sync_model_controls()
            self.status.showMessage(f"Model set to {label}.")

    def _confirm_rescan(self, title: str, model_name: str) -> bool:
        label = config.model_info(model_name)["label"]
        reply = QMessageBox.question(
            self,
            "Rescan song?",
            f'Rescan "{title}" with {label}?\n\n'
            f"Rescanning will delete and replace your old cached {model_name} stems "
            "for this song once the new scan finishes (stems from other models will be kept).",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return reply == QMessageBox.StandardButton.Yes

    def rescan_current(self):
        if self.song is None or self._busy or self.job is not None:
            return
        selected = self._selected_model()
        already_cached = (self.song.model == selected) or cache.is_complete(self.song.sha, model=selected)
        if already_cached:
            if not self._confirm_rescan(self.song.title, selected):
                self.status.showMessage("Rescan cancelled; existing cached stems were kept.")
                return
            src_path = Path(self.song.path)
            if not src_path.is_file():
                self.status.showMessage(f"Original audio file not found for rescan: {src_path}")
                return
            self._busy = True
            self._begin_scan(str(src_path), self.song.sha, self.song.duration, selected, replace_existing=True)
        else:
            self.open_path(self.song.path)

    # ----- opening songs -------------------------------------------------

    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open music file", "", config.AUDIO_FILTER)
        if path:
            self.open_path(path)

    def open_path(self, path):
        path = Path(path)
        if self._busy or self.job is not None:
            self.status.showMessage("Busy: wait for the current load or scan, or cancel the scan.")
            return
        if not path.is_file():
            self.status.showMessage(f"File not found: {path}")
            log.error("open failed, file not found: %s", path)
            return
        model_name = self._selected_model()
        self._busy = True
        self._sync_model_controls()
        self.status.showMessage(f"Checking cache for {path.name}...")
        self._start_loader(path, model_name)

    def _start_loader(self, path, model_name, sha=None):
        self._show_activity(f"Opening {Path(path).name}...", fraction=None, cancellable=False)
        self._loader = LoadThread(path, model_name, sha)
        self._loader.progress.connect(self._on_load_progress)
        self._loader.result.connect(self._on_loaded)
        self._loader.start()

    def _on_load_progress(self, text: str):
        self._show_activity(text, fraction=None, cancellable=False)
        self.status.showMessage(text)

    def _start_dynamic(self, raw_song, preserve_transport: bool = False):
        self._dynamic_worker = DynamicThread(raw_song, preserve_transport=preserve_transport)
        self._dynamic_worker.progress.connect(self._on_dynamic_progress)
        self._dynamic_worker.result.connect(self._on_dynamic_done)
        self._dynamic_worker.start()

    def _on_dynamic_progress(self, fraction: float, stage: str):
        if self._dynamic_worker is None or self._dynamic_worker.is_cancelled():
            return
        if self._busy and self.job is None:
            title = self._raw_song.title if self._raw_song is not None else "song"
            pct = int(min(max(fraction, 0.0), 1.0) * 100)
            self._show_activity(
                f"{title}: {stage} ({pct}%)",
                fraction=fraction,
                cancellable=True,
                cancel_text="Cancel dynamic",
            )

    def _load_cached_stage2(self, raw_song: cache.Song) -> list[stage2.Stage2Extraction]:
        metas = stage2.list_stage2_extractions(raw_song.sha, model=raw_song.model)
        loaded: list[stage2.Stage2Extraction] = []
        for meta in metas:
            key = str(meta.get("key") or "")
            if not key:
                continue
            try:
                loaded.append(stage2.load_stage2_extraction(raw_song.sha, key, model=raw_song.model))
            except Exception:
                log.warning("could not load cached Stage-2 extraction %s", key, exc_info=True)
        return loaded

    def _on_loaded(self, payload):
        kind, data = payload
        if kind == "cached":
            self._raw_song = data
            self._dynamic_result = None
            self._stage2_extractions = self._load_cached_stage2(data)
            display_song = (
                stage2.apply_stage2_to_song(data, self._stage2_extractions)
                if self._stage2_extractions
                else data
            )
            self._set_song(display_song, preserve_transport=False)
            if self.settings.get("dynamic_stems", False) and not self._stage2_extractions:
                self._busy = True
                self._sync_model_controls()
                has_dyn_cache = cache.is_dynamic_complete(data.sha, model=data.model)
                if has_dyn_cache:
                    self._show_activity(
                        f"{data.title}: Loading cached dynamic stems...",
                        fraction=0.0,
                        cancellable=True,
                        cancel_text="Cancel dynamic",
                    )
                    self.status.showMessage(f"Loading cached dynamic stems for {data.title}...")
                else:
                    self._show_activity(
                        f"{data.title}: Analyzing dynamic stems...",
                        fraction=0.0,
                        cancellable=True,
                        cancel_text="Cancel dynamic",
                    )
                    self.status.showMessage(
                        f"Loaded {len(data.stems)} stems from cache — analyzing dynamic stems in background (you can press Play now)..."
                    )
                self._start_dynamic(data, preserve_transport=True)
            else:
                self._busy = False
                self._hide_activity()
                self._sync_model_controls()
                if self._stage2_extractions:
                    names = ", ".join(ext.instrument_name for ext in self._stage2_extractions)
                    self.status.showMessage(
                        f"Loaded from cache ({data.model} + Stage-2: {names}): {data.title}"
                    )
                else:
                    self.status.showMessage(f"Loaded from cache ({data.model}, no model run): {data.title}")
        elif kind == "scan":
            path, sha, duration, model_name = data
            self._begin_scan(path, sha, duration, model_name)
        else:
            self._busy = False
            self._hide_activity()
            self._sync_model_controls()
            log.error("could not open file:\n%s", data)
            self.status.showMessage("Could not open file. Details in dotsengine-deformer.log.")

    def _on_dynamic_toggled(self, enabled: bool):
        enabled = bool(enabled)
        self.settings["dynamic_stems"] = enabled
        try:
            save_settings(self.settings)
        except OSError:
            log.exception("could not save dynamic stems setting")
        if self._raw_song is None:
            self.status.showMessage("Dynamic stems enabled." if enabled else "Dynamic stems disabled.")
            return
        if self._busy or self.job is not None:
            return
        if enabled:
            if (
                self._dynamic_result is not None
                and self._dynamic_result.song.sha == self._raw_song.sha
                and self._dynamic_result.song.model == self._raw_song.model
            ):
                self._set_song(self._dynamic_result.song, preserve_transport=True)
                self.status.showMessage(self._dynamic_result.summary())
            else:
                self._busy = True
                self._sync_model_controls()
                has_dyn_cache = cache.is_dynamic_complete(self._raw_song.sha, model=self._raw_song.model)
                if has_dyn_cache:
                    self._show_activity(
                        f"{self._raw_song.title}: Loading cached dynamic stems...",
                        fraction=0.0,
                        cancellable=True,
                        cancel_text="Cancel dynamic",
                    )
                    self.status.showMessage(f"Loading cached dynamic stems for {self._raw_song.title}...")
                else:
                    self._show_activity(
                        f"{self._raw_song.title}: Analyzing dynamic stems...",
                        fraction=0.0,
                        cancellable=True,
                        cancel_text="Cancel dynamic",
                    )
                    self.status.showMessage(f"Analyzing dynamic stems for {self._raw_song.title}...")
                self._start_dynamic(self._raw_song, preserve_transport=True)
        else:
            self._set_song(self._raw_song, preserve_transport=True)
            self.status.showMessage(
                f"Showing {len(self._raw_song.stems)} default stems from {self._raw_song.model}."
            )

    def _on_dynamic_done(self, payload):
        kind, data, preserve_transport = payload
        self._busy = False
        self._hide_activity()
        if kind == "cancelled":
            self.dynamic_check.blockSignals(True)
            self.dynamic_check.setChecked(False)
            self.dynamic_check.blockSignals(False)
            self.settings["dynamic_stems"] = False
            try:
                save_settings(self.settings)
            except OSError:
                log.exception("could not save dynamic stems setting")
            self._sync_model_controls()
            self.status.showMessage("Dynamic stems analysis cancelled; showing raw stems.")
        elif kind == "ok":
            if (
                self._raw_song is None
                or data.song.sha != self._raw_song.sha
                or data.song.model != self._raw_song.model
            ):
                self._sync_model_controls()
                return
            self._dynamic_result = data
            if self.settings.get("dynamic_stems", False):
                self._set_song(data.song, preserve_transport=preserve_transport)
                self._sync_model_controls()
                msg = data.summary()
                if data.from_cache:
                    msg = f"{msg} (loaded from cache)"
                elif data.saved_to_cache:
                    msg = f"{msg} (saved to cache)"
                self.status.showMessage(msg)
            else:
                self._set_song(self._raw_song, preserve_transport=preserve_transport)
                self._sync_model_controls()
        else:
            log.error("dynamic stems analysis failed:\n%s", data)
            if self._raw_song is not None and (
                self.song is None
                or self.song.sha != self._raw_song.sha
                or self.song.model != self._raw_song.model
            ):
                self._set_song(self._raw_song, preserve_transport=False)
            self._sync_model_controls()
            self.status.showMessage(
                "Dynamic stems analysis failed; showing raw stems. Details in dotsengine-deformer.log."
            )

    def _set_song(self, song, *, preserve_transport: bool = False):
        prev_pos = self.player.position() if (preserve_transport and self.player is not None) else 0
        was_playing = bool(self.player.playing) if (preserve_transport and self.player is not None) else False
        if self.player is not None:
            self.player.close()
            self.player = None
        is_dynamic_song = self._dynamic_result is not None and song is self._dynamic_result.song
        if not is_dynamic_song:
            self._raw_song = song
            if self._dynamic_result is not None and (
                self._dynamic_result.song.sha != song.sha
                or self._dynamic_result.song.model != song.model
            ):
                self._dynamic_result = None
        self.song = song
        self._rebuild_stem_controls(song.stems)
        self._audio_endpoint_id = default_output_endpoint_id()
        self._audio_retries = 0
        self._audio_retry_at = 0.0
        try:
            self.player = Player(song.stereo, song.sr)
            self.player.set_volume(self.volume.value() / 100.0)
        except Exception:
            try:
                refresh_audio_backend()
                self.player = Player(song.stereo, song.sr)
                self.player.set_volume(self.volume.value() / 100.0)
                self._audio_endpoint_id = default_output_endpoint_id()
            except Exception as exc:
                log.exception("audio output failed")
                self.status.showMessage(f"Audio output failed: {exc}")
        self.scope.set_song(
            [config.stem_label(s) for s in song.stems],
            song.mono,
            song.sr,
            stereos=song.stereo,
            raw_names=song.stems,
        )
        tag = f"{song.model} / {len(song.stems)} dynamic" if is_dynamic_song else song.model
        self.title_label.setText(f"{song.title} [{tag}]")
        self.setWindowTitle(f"{config.APP_NAME} - {song.title} [{tag}]")
        self.play_btn.setEnabled(self.player is not None)
        self._apply_gains()
        if preserve_transport and self.player is not None:
            target_pos = min(max(0, prev_pos), self.player.length)
            self.player.seek(target_pos)
            if was_playing:
                self.player.play()
            self._refresh_transport(target_pos)
        else:
            self.seek.setValue(0)
            self._refresh_transport(0)
        self._sync_model_controls()

    # ----- scanning ------------------------------------------------------

    def _begin_scan(self, path, sha, duration, model_name, *, replace_existing: bool = False):
        self._replace_existing = bool(replace_existing)
        requested_model = None if model_name == config.MODEL_NAME else model_name
        job = scan.ScanJob(
            path,
            sha,
            duration,
            model_name=requested_model,
            overlap=self.settings["deformer_overlap"],
            threads=self.settings["scan_threads"],
        )
        self.job = job
        self._sync_model_controls()
        self._show_activity(
            f"{Path(path).name}: Starting {job.model_name} scan...",
            fraction=0.0,
            cancellable=True,
            cancel_text="Cancel scan",
        )
        try:
            job.start()
        except Exception as exc:
            log.exception("could not start scan process")
            self._fail_scan(job, f"could not start the scan process: {exc}")
            return
        if config.model_backend(model_name) == "deformer" and config.SCAN_DEVICE == "cpu":
            self.status.showMessage(
                f"Scanning {Path(path).name} with {job.model_name} "
                "(CPU — tip: use Demucs htdemucs_6s for faster CPU scans, or lower Overlap in Settings)."
            )
        else:
            self.status.showMessage(
                f"Scanning {Path(path).name} with {job.model_name}. The song plays when the scan finishes."
            )

    def _poll_scan(self, job):
        result = job.poll()
        if result is None:
            self.scan_label.setText(f"{Path(job.src).name}: {job.progress_text()}")
            self.scan_bar.setValue(int(job.fraction() * 1000))
            return
        kind, payload = result
        if kind == "done":
            self._finish_scan(job, payload)
        else:
            self._fail_scan(job, payload)

    def _finish_scan(self, job, meta):
        replace_existing = self._replace_existing
        self._replace_existing = False
        self.job = None
        self._hide_activity()
        job.finish()
        try:
            cache.publish(job.temp_dir, job.sha, model=job.model_name, replace_existing=replace_existing)
        except Exception as exc:
            log.exception("could not publish scan result")
            cache.discard_temp(job.temp_dir)
            self._busy = False
            self._sync_model_controls()
            self.status.showMessage(f"Scan result could not be saved: {exc}")
            return
        try:
            db.record_song(
                job.sha,
                job.src,
                meta["title"],
                meta["duration_s"],
                job.model_name,
                meta["scanned_at"],
                [(name, f"{name}.flac") for name in config.model_stems(job.model_name)],
            )
        except Exception as exc:
            log.exception("database write failed after scan")
            self.status.showMessage(f"Scan saved, but the database write failed: {exc}")
        log.info("scan finished: %s (%s) in %.1f s", job.src, job.model_name, meta["scan_seconds"])
        self.status.showMessage("Scan finished. Loading stems...")
        self._start_loader(job.src, job.model_name, sha=job.sha)

    def _fail_scan(self, job, text):
        self._replace_existing = False
        self.job = None
        self._hide_activity()
        self._busy = False
        self._sync_model_controls()
        job.cancel()
        log.error("scan failed:\n%s", text)
        first = text.strip().splitlines()[-1] if text.strip() else "unknown error"
        self.status.showMessage(f"Scan failed: {first}  (details in dotsengine-deformer.log)")

    def cancel_scan(self):
        if self.job is None:
            return
        self._replace_existing = False
        job = self.job
        self.job = None
        self._hide_activity()
        self._busy = False
        self._sync_model_controls()
        removed = job.cancel()
        if removed:
            self.status.showMessage("Scan cancelled. Its temporary files were removed.")
        else:
            self.status.showMessage(f"Scan cancelled, but {job.temp_dir} could not be fully removed.")

    # ----- audio output device hot-switching -----------------------------

    def _reopen_audio(self, reason: str = "Audio output switched to new default device.") -> bool:
        if self.song is None:
            return False
        try:
            if self.player is not None:
                self.player.reopen(refresh=True)
            else:
                refresh_audio_backend()
                self.player = Player(self.song.stereo, self.song.sr)
                self.player.set_volume(self.volume.value() / 100.0)
                self._apply_gains()
                self.play_btn.setEnabled(True)
        except Exception as exc:
            log.warning("audio output reopen failed: %s", exc)
            self._audio_retries += 1
            if self._audio_retries <= 3:
                self._audio_retry_at = time.perf_counter() + 1.5
                self.status.showMessage("Audio output switching — retrying...")
            else:
                self.status.showMessage(f"Audio output failed: {exc}")
            return False
        self._audio_retries = 0
        self._audio_retry_at = 0.0
        self._audio_endpoint_id = default_output_endpoint_id()
        self.status.showMessage(reason)
        return True

    def _check_audio_device(self, now: float) -> None:
        if self.song is None:
            return
        if self._audio_retry_at > 0.0 and now >= self._audio_retry_at:
            self._audio_retry_at = 0.0
            self._reopen_audio("Audio output reconnected.")
            return
        if now - self._last_device_check < config.AUDIO_DEVICE_POLL_S:
            return
        self._last_device_check = now
        current_id = default_output_endpoint_id()
        if current_id is not None and self._audio_endpoint_id is not None and current_id != self._audio_endpoint_id:
            self._audio_endpoint_id = current_id
            self._audio_retries = 0
            self._reopen_audio("Audio output switched to new default device.")
            return
        if current_id is not None and self._audio_endpoint_id is None:
            self._audio_endpoint_id = current_id
        if self.player is not None and not self.player.is_stream_active():
            self._reopen_audio("Audio output stream reconnected.")

    def open_extract_instrument(self):
        if self.song is None or self._raw_song is None or self._busy or self.job is not None or self._stage2_job is not None:
            return
        playhead_s = (
            self.player.position() / float(self.song.sr)
            if (self.player is not None and self.song.sr)
            else 0.0
        )
        cached = stage2.list_stage2_extractions(self._raw_song.sha, model=self._raw_song.model)
        dlg = stage2_ui.ExtractInstrumentDialog(
            stems=self._raw_song.stems,
            duration_s=self._raw_song.duration,
            playhead_s=playhead_s,
            cached_extractions=cached,
            parent=self,
        )
        if not dlg.exec():
            return
        vals = dlg.values()
        inst_name = vals["instrument_name"]
        source_stem = vals["source_stem"]
        if source_stem not in self._raw_song.stems:
            self.status.showMessage(f"Source stem {source_stem!r} not found.")
            return
        src_idx = self._raw_song.stems.index(source_stem)
        try:
            if vals["use_clip"]:
                query_path = stage2.save_reference_clip(
                    self._raw_song.stereo[src_idx],
                    self._raw_song.sr,
                    vals["start_s"],
                    vals["end_s"],
                    inst_name,
                )
            else:
                query_path = Path(vals["query_path"])
                if not query_path.is_file():
                    self.status.showMessage("Select a valid reference audio file.")
                    return
            query_sha = cache.file_sha256(query_path)
        except Exception as exc:
            log.exception("could not prepare reference query clip")
            self.status.showMessage(f"Reference clip error: {exc}")
            return

        key = stage2.extraction_key(inst_name, source_stem, query_sha, backend="banquet")
        if stage2.is_stage2_complete(self._raw_song.sha, key, model=self._raw_song.model):
            self._apply_stage2_key(key, inst_name, from_cache=True)
            return

        input_path = cache.cache_dir(self._raw_song.sha, model=self._raw_song.model) / f"{source_stem}.flac"
        if not input_path.is_file():
            self.status.showMessage(f"Cached source stem missing: {input_path.name}")
            return

        job = stage2.BanquetJob(
            sha=self._raw_song.sha,
            model_name=self._raw_song.model,
            source_stem=source_stem,
            input_path=input_path,
            query_path=query_path,
            query_sha=query_sha,
            instrument_name=inst_name,
            key=key,
        )
        self._stage2_job = job
        self._busy = True
        self._sync_model_controls()
        self._show_activity(
            f"Extracting {inst_name}: Starting Banquet...",
            fraction=0.0,
            cancellable=True,
            cancel_text="Cancel",
        )
        try:
            job.start()
        except Exception as exc:
            log.exception("could not start Banquet extraction")
            self._fail_stage2(job, str(exc))
            return
        self.status.showMessage(f"Extracting {inst_name} from {source_stem} using Banquet...")

    def _apply_stage2_key(self, key: str, inst_name: str, *, from_cache: bool = False):
        if self._raw_song is None:
            return
        try:
            ext = stage2.load_stage2_extraction(self._raw_song.sha, key, model=self._raw_song.model)
        except Exception as exc:
            log.exception("failed to load Stage-2 extraction %s", key)
            self.status.showMessage(f"Could not load extracted instrument: {exc}")
            return
        self._stage2_extractions = [e for e in self._stage2_extractions if e.key != key]
        self._stage2_extractions.append(ext)
        combined = stage2.apply_stage2_to_song(self._raw_song, self._stage2_extractions)
        self._set_song(combined, preserve_transport=True)
        suffix = " (loaded from cache)" if from_cache else " (saved to cache)"
        self.status.showMessage(f"Extracted {inst_name} from {ext.source_stem}{suffix}.")

    def _poll_stage2(self, job: stage2.BanquetJob):
        result = job.poll()
        if result is None:
            self.scan_label.setText(f"Extracting {job.instrument_name}: {job.progress_text()}")
            self.scan_bar.setValue(int(job.fraction() * 1000))
            return
        kind, payload = result
        if kind == "done":
            self._stage2_job = None
            self._hide_activity()
            job.finish()
            try:
                stage2.publish_stage2(job.temp_dir, job.sha, job.key, model=job.model_name, replace_existing=True)
            except Exception as exc:
                log.exception("could not publish Stage-2 extraction")
                cache.discard_temp(job.temp_dir)
                self._busy = False
                self._sync_model_controls()
                self.status.showMessage(f"Stage-2 result could not be saved: {exc}")
                return
            self._busy = False
            self._sync_model_controls()
            self._apply_stage2_key(job.key, job.instrument_name, from_cache=False)
        elif kind == "cancelled":
            self.cancel_stage2()
        else:
            self._fail_stage2(job, str(payload))

    def _fail_stage2(self, job: stage2.BanquetJob, text: str):
        self._stage2_job = None
        self._hide_activity()
        self._busy = False
        self._sync_model_controls()
        job.cancel()
        log.error("Stage-2 extraction failed: %s", text)
        first = text.strip().splitlines()[-1] if text.strip() else "unknown error"
        self.status.showMessage(f"Extraction failed: {first}")

    def cancel_stage2(self):
        if self._stage2_job is None:
            return
        job = self._stage2_job
        self._stage2_job = None
        self._hide_activity()
        self._busy = False
        self._sync_model_controls()
        removed = job.cancel()
        if removed:
            self.status.showMessage("Instrument extraction cancelled; temporary files removed.")
        else:
            self.status.showMessage(f"Instrument extraction cancelled, but {job.temp_dir} could not be removed.")

    # ----- transport -----------------------------------------------------

    def _on_tick(self):
        now = time.perf_counter()
        dt = min(now - self._last_tick, 0.1)
        self._last_tick = now
        job = self.job
        if job is not None:
            self._poll_scan(job)
        s2_job = self._stage2_job
        if s2_job is not None:
            self._poll_stage2(s2_job)
        self._check_audio_device(now)
        if self.player is not None:
            pos = self.player.position()
            self.scope.tick(pos, dt)
            self._refresh_transport(pos)
            if self.player.consume_ended():
                self.status.showMessage("End of song.")

    def _refresh_transport(self, pos):
        if self.player is not None and self.song is not None:
            self.time_label.setText(
                f"{_fmt_time(pos, self.song.sr)} / {_fmt_time(self.player.length, self.song.sr)}"
            )
            if not self.seek.isSliderDown() and self.player.length:
                self.seek.setValue(pos * config.SEEK_STEPS // self.player.length)
            self.play_btn.setText("Pause" if self.player.playing else "Play")
        else:
            self.time_label.setText("00:00 / 00:00")

    def toggle_play(self):
        if self.player is None:
            if self.song is not None:
                if not self._reopen_audio("Audio output connected."):
                    return
            else:
                if self._busy or self.job is not None:
                    self.status.showMessage("Still loading — please wait a moment.")
                else:
                    self.status.showMessage("Open a song first.")
                return
        self.player.toggle()
        self._refresh_transport(self.player.position())

    def _seek_slider(self, value):
        if self.player is None or not self.player.length:
            return
        self.player.seek(value * self.player.length // config.SEEK_STEPS)
        self._refresh_transport(self.player.position())

    def _set_volume(self, value):
        if self.player is not None:
            self.player.set_volume(value / 100.0)

    def _on_mute(self, i, on):
        if 0 <= i < len(self._mute):
            self._mute[i] = on
            self._apply_gains()

    def _on_solo(self, i, on):
        if 0 <= i < len(self._solo):
            self._solo[i] = on
            self._apply_gains()

    def _on_scope_mute_requested(self, i, on):
        if 0 <= i < len(self._mute_btns):
            self._mute_btns[i].setChecked(bool(on))
        else:
            self._on_mute(i, bool(on))

    def _on_scope_solo_requested(self, i, on):
        if 0 <= i < len(self._solo_btns):
            self._solo_btns[i].setChecked(bool(on))
        else:
            self._on_solo(i, bool(on))

    def _apply_gains(self):
        any_solo = any(self._solo)
        gains = [
            0.0 if (self._mute[i] or (any_solo and not self._solo[i])) else 1.0
            for i in range(len(self._mute))
        ]
        if self.player is not None and len(gains) == self.player.num_stems:
            self.player.set_gains(gains)
        if hasattr(self, "scope"):
            self.scope.set_stem_states(self._mute, self._solo)

    # ----- settings, keys, drag and drop, close --------------------------

    def _apply_graphics_quality(self):
        quality = self.settings.get("graphics_quality", config.GRAPHICS_QUALITY_DEFAULT)
        self._timer.setInterval(1000 // config.SCOPE_FPS)
        self.scope.set_settings(
            self.settings["scope_columns"],
            self.settings["scope_window_ms"],
            self.settings["scope_center"],
            self.settings["scope_line_colors"],
            graphics_quality=quality,
        )

    def open_settings(self):
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec():
            self.settings = dialog.values()
            try:
                save_settings(self.settings)
            except OSError as exc:
                log.exception("could not save settings")
                self.status.showMessage(f"Settings applied, but not saved: {exc}")
            else:
                self.status.showMessage("Scope settings saved.")
            self._apply_graphics_quality()

    def keyPressEvent(self, event):
        if event.isAutoRepeat():
            event.accept()
            return
        key = int(event.key())
        text = event.text()
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if key == int(Qt.Key.Key_Escape) and self.scope.selected_stems():
            self.scope.clear_selection()
            event.accept()
            return
        if key == int(Qt.Key.Key_Space):
            self.toggle_play()
            event.accept()
            return
        if key == int(Qt.Key.Key_F) and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            self.toggle_fullscreen()
            event.accept()
            return
        if key == int(Qt.Key.Key_R) and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            if self.song is not None and not self._busy and self.job is None:
                self.rescan_current()
                event.accept()
                return

        index, solo = None, False
        if len(text) == 1 and text in STEM_MUTE_KEYS:
            index = STEM_MUTE_KEYS.index(text)
        elif len(text) == 1 and text in STEM_SOLO_KEYS:
            index, solo = STEM_SOLO_KEYS.index(text), True
        elif shift and key in _SHIFT_SOLO_QT_KEYS:
            index, solo = _SHIFT_SOLO_QT_KEYS.index(key), True

        if index is not None:
            buttons = self._solo_btns if solo else self._mute_btns
            if index < len(buttons):
                buttons[index].toggle()
                event.accept()
                return

        super().keyPressEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.open_path(url.toLocalFile())
                break

    def closeEvent(self, event):
        if self.job is not None:
            self.cancel_scan()
        if self._stage2_job is not None:
            self.cancel_stage2()
        if self._loader is not None and self._loader.isRunning():
            if not self._loader.wait(30000):
                log.warning("close postponed: the loader is still hashing %s", self._loader.path)
                self.status.showMessage("Still loading the file; close again when it finishes.")
                event.ignore()
                return
        if self._dynamic_worker is not None and self._dynamic_worker.isRunning():
            self._dynamic_worker.cancel()
            if not self._dynamic_worker.wait(30000):
                log.warning("close postponed: dynamic stems analysis is still running")
                self.status.showMessage("Still analyzing dynamic stems; close again when it finishes.")
                event.ignore()
                return
        if self.player is not None:
            self.player.close()
            self.player = None
        if hasattr(self, "scope"):
            self.scope.close_options_dialog()
        self._timer.stop()
        event.accept()
