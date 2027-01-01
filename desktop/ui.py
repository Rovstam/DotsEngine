"""Main window, settings dialog, model selector, and background loader."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
import json
import logging
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, QThread, QTimer, Qt, Signal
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
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QVBoxLayout,
    QWidget,
)

import cache
import config
import db
import dynamic
import llm_director
import llm_ui
import projects
import projects_ui
import scan
import stage2
import stage2_ui
import start_ui
import sub_instruments
import sub_instruments_ui
import tagger
import tagger_ui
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
    "llm_provider": config.LLM_PROVIDER_DEFAULT,
    "llm_model": config.LLM_MODEL_DEFAULT,
    "llm_custom_cmd": config.LLM_CUSTOM_CMD_DEFAULT,
    "llm_http_base_url": config.LLM_HTTP_BASE_URL_DEFAULT,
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
        valid_llm_providers = {key for key, _label in config.LLM_PROVIDERS}
        llm_provider = str(raw.get("llm_provider", DEFAULT_SETTINGS["llm_provider"]) or "").strip()
        if llm_provider not in valid_llm_providers:
            llm_provider = config.LLM_PROVIDER_DEFAULT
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
            "llm_provider": llm_provider,
            "llm_model": str(raw.get("llm_model", DEFAULT_SETTINGS["llm_model"]) or "").strip(),
            "llm_custom_cmd": str(raw.get("llm_custom_cmd", DEFAULT_SETTINGS["llm_custom_cmd"]) or "").strip(),
            "llm_http_base_url": (
                str(raw.get("llm_http_base_url", DEFAULT_SETTINGS["llm_http_base_url"]) or "").strip()
                or config.LLM_HTTP_BASE_URL_DEFAULT
            ),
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


def _stem_ancestors(stem_name: str) -> list[str]:
    """Return [stem_name, parent, ...] by peeling known suffixes from config._STEM_SUFFIX_LABELS."""
    chain = [stem_name]
    cur = stem_name
    while True:
        matched = False
        for suffix, _label in config._STEM_SUFFIX_LABELS:
            if cur.endswith(suffix) and len(cur) > len(suffix):
                cur = cur[: -len(suffix)]
                chain.append(cur)
                matched = True
                break
        if not matched:
            break
    return chain


def _map_stem_states(
    prev_stems: Sequence[str],
    prev_mute: Sequence[bool],
    prev_solo: Sequence[bool],
    new_stems: Sequence[str],
) -> tuple[list[bool], list[bool]]:
    """Map mute/solo states across stem layout changes (exact, parent->child, child->parent)."""
    prev_map: dict[str, tuple[bool, bool]] = {}
    prev_ancestors: list[tuple[str, set[str]]] = []
    for i, s in enumerate(prev_stems):
        m = bool(prev_mute[i]) if i < len(prev_mute) else False
        so = bool(prev_solo[i]) if i < len(prev_solo) else False
        prev_map[s] = (m, so)
        prev_ancestors.append((s, set(_stem_ancestors(s)[1:])))

    out_mute: list[bool] = []
    out_solo: list[bool] = []
    for stem in new_stems:
        if stem in prev_map:
            m, so = prev_map[stem]
            out_mute.append(m)
            out_solo.append(so)
            continue

        matched_anc = None
        for anc in _stem_ancestors(stem)[1:]:
            if anc in prev_map:
                matched_anc = prev_map[anc]
                break
        if matched_anc is not None:
            out_mute.append(matched_anc[0])
            out_solo.append(matched_anc[1])
            continue

        desc_states = [
            prev_map[s]
            for s, ancs in prev_ancestors
            if stem in ancs
        ]
        if desc_states:
            out_mute.append(all(m for m, _so in desc_states))
            out_solo.append(any(so for _m, so in desc_states))
            continue

        out_mute.append(False)
        out_solo.append(False)

    return out_mute, out_solo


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
                try:
                    song = cache.load_song(sha, self.path, model=self.model_name)
                except Exception:
                    log.warning(
                        "failed to load cached %s stems for %s; quarantining and rescanning",
                        self.model_name,
                        sha,
                        exc_info=True,
                    )
                    cache.quarantine_incomplete(sha, model=self.model_name)
                else:
                    self.result.emit(("cached", song))
                    return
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


class _AdaptiveStackedWidget(QStackedWidget):
    """QStackedWidget whose size hints follow only the currently visible page."""

    def sizeHint(self) -> QSize:
        cur = self.currentWidget()
        return cur.sizeHint() if cur is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        cur = self.currentWidget()
        return cur.minimumSizeHint() if cur is not None else super().minimumSizeHint()


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self._model_name = settings.get("model_name", config.MODEL_NAME)
        self._dynamic_stems = bool(settings.get("dynamic_stems", config.DYNAMIC_STEMS_DEFAULT))
        self._extra_settings = {
            k: settings[k]
            for k in ("llm_provider", "llm_model", "llm_custom_cmd", "llm_http_base_url")
            if k in settings
        }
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
        self.overlap.setToolTip(
            "Applies to DeFormer models only. Demucs ONNX always uses a fixed 0.25 overlap."
        )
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
            **self._extra_settings,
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
        self._subinst_worker = None
        self._stage2_job = None
        self._stage2_queue: list[dict] = []
        self._stage2_extractions: list[stage2.Stage2Extraction] = []
        self._llm_dialog: llm_ui.LLMDirectorDialog | None = None
        self._visual_cues = llm_director.VisualCueTrack()
        self._active_cue_idx: int = -1
        self._project_store = projects.default_store()
        self._current_project: projects.Project | None = None
        self._pending_project_state: dict | None = None
        self._projects_dialog: projects_ui.ProjectsDialog | None = None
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
        self._audio_endpoint_id = None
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

        self._workspace_page = QWidget()
        self._workspace_page.setMinimumWidth(0)
        ws_root = QVBoxLayout(self._workspace_page)
        ws_root.setContentsMargins(0, 0, 0, 0)

        self._top_panel = QWidget()
        self._top_panel.setMinimumWidth(0)
        top_root = QVBoxLayout(self._top_panel)
        top_root.setContentsMargins(0, 0, 0, 0)
        top_root.setSpacing(4)
        top_row1 = QHBoxLayout()
        top_row2 = QHBoxLayout()
        self.home_btn = self._button("Home", self.show_start_screen)
        self.home_btn.setToolTip("Return to Start Screen (Home)")
        self.projects_btn = self._button("Projects...", self.open_projects)
        self.projects_btn.setToolTip("Open Projects manager (Ctrl+P)")
        self.new_project_btn = self._button("New project...", self.open_new_project)
        self.new_project_btn.setToolTip("Create a new project (Ctrl+N)")
        self.open_btn = self._button("Open file...", self.open_dialog)
        self.play_btn = self._button("Play", self.toggle_play)
        self.settings_btn = self._button("Settings...", self.open_settings)

        model_label = QLabel("Model:")
        self.model_combo = QComboBox()
        self.model_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.model_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.model_combo.setMinimumContentsLength(8)
        self.model_combo.setMaximumWidth(280)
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

        self.detect_btn = self._button("Detect instruments...", self.open_detect_instruments_toolbar)
        self.detect_btn.setEnabled(False)
        self.detect_btn.setToolTip(
            "Detect instruments in a stem using PaSST OpenMIC and decouple selected ones with Banquet."
        )

        self.ai_btn = self._button("AI Director...", self.open_ai_director)
        self.ai_btn.setToolTip(
            "Open AI Director (Ctrl+K) — style scopes, choreograph cues, or control mix via OpenCode, Junie, or any LLM CLI."
        )

        self.title_label = QLabel("No song loaded")
        self.title_label.setStyleSheet("font-weight: bold;")
        self.title_label.setMinimumWidth(0)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.time_label = QLabel("00:00 / 00:00")
        for w in (
            self.home_btn,
            self.projects_btn,
            self.new_project_btn,
            self.open_btn,
            self.play_btn,
            self.settings_btn,
        ):
            top_row1.addWidget(w)
        top_row1.addWidget(self.title_label, 1)
        top_row1.addWidget(self.time_label)
        top_root.addLayout(top_row1)

        for w in (
            model_label,
            self.model_combo,
            self.dynamic_check,
            self.extract_btn,
            self.detect_btn,
            self.ai_btn,
            self.rescan_btn,
        ):
            top_row2.addWidget(w)
        top_row2.addStretch(1)
        top_root.addLayout(top_row2)

        scan_row = QHBoxLayout()
        self.scan_label = QLabel()
        self.scan_label.setMinimumWidth(0)
        self.scan_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.scan_bar = QProgressBar()
        self.scan_bar.setRange(0, 1000)
        self.cancel_btn = self._button("Cancel", self._on_cancel_clicked)
        scan_row.addWidget(self.scan_label, 1)
        scan_row.addWidget(self.scan_bar, 2)
        scan_row.addWidget(self.cancel_btn)
        top_root.addLayout(scan_row)
        ws_root.addWidget(self._top_panel)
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
        self.scope.scan_sub_instruments_requested.connect(self.open_scan_sub_instruments)
        self.scope.detect_instruments_requested.connect(self.open_detect_instruments)
        self.scope.status_message.connect(lambda msg: self.status.showMessage(msg))
        ws_root.addWidget(self.scope, 1)

        self._bottom_panel = QWidget()
        bottom_root = QVBoxLayout(self._bottom_panel)
        bottom_root.setContentsMargins(0, 0, 0, 0)
        ws_root.addWidget(self._bottom_panel)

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

        self.start_screen = start_ui.StartScreenWidget(
            self._project_store,
            active_project_id=self._current_project.id if self._current_project is not None else None,
            has_active_workspace=False,
            can_delete_cache_fn=self._can_delete_project_cache,
            parent=self,
        )
        self._build_start_screen_sections()
        self.start_screen.new_project_requested.connect(self.open_new_project)
        self.start_screen.load_projects_requested.connect(self.open_projects)
        self.start_screen.open_audio_requested.connect(self.open_dialog)
        self.start_screen.resume_workspace_requested.connect(self.show_workspace)
        self.start_screen.project_load_requested.connect(self.load_project)
        self.start_screen.project_renamed.connect(self._on_project_renamed)
        self.start_screen.project_cache_deleted.connect(self._on_project_cache_deleted)
        self.start_screen.project_deleted.connect(self._on_project_deleted)
        self.start_screen.status_message.connect(lambda msg: self.status.showMessage(msg))

        self._pages = _AdaptiveStackedWidget()
        self._pages.addWidget(self.start_screen)
        self._pages.addWidget(self._workspace_page)
        self._pages.setCurrentWidget(self.start_screen)
        root.addWidget(self._pages, 1)

        self.status = self.statusBar()
        self.status.showMessage("Choose a box to create or load a project, or drop an audio file anywhere.")

    def _build_start_screen_sections(self) -> None:
        settings_body = QWidget()
        settings_body.setStyleSheet("background: transparent;")
        settings_form = QFormLayout(settings_body)
        settings_form.setContentsMargins(0, 0, 0, 0)
        settings_form.setSpacing(6)
        settings_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        settings_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)

        self._start_model_combo = QComboBox()
        self._start_model_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._start_model_combo.setMinimumContentsLength(4)
        self._start_model_combo.setMinimumWidth(0)
        self._start_model_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for key, info in config.MODELS.items():
            self._start_model_combo.addItem(info["label"], key)
        m_idx = self._start_model_combo.findData(self.settings["model_name"])
        if m_idx >= 0:
            self._start_model_combo.setCurrentIndex(m_idx)
        self._start_model_combo.currentIndexChanged.connect(self._on_start_model_changed)
        settings_form.addRow("Model:", self._start_model_combo)

        self._start_dynamic_check = QCheckBox("Dynamic stems")
        self._start_dynamic_check.setChecked(bool(self.settings["dynamic_stems"]))
        self._start_dynamic_check.toggled.connect(self._on_start_dynamic_toggled)
        settings_form.addRow("", self._start_dynamic_check)

        self._start_quality_combo = QComboBox()
        self._start_quality_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._start_quality_combo.setMinimumContentsLength(4)
        self._start_quality_combo.setMinimumWidth(0)
        self._start_quality_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for key, label in config.GRAPHICS_QUALITY_CHOICES:
            self._start_quality_combo.addItem(label, key)
        q_idx = self._start_quality_combo.findData(
            self.settings.get("graphics_quality", config.GRAPHICS_QUALITY_DEFAULT)
        )
        if q_idx >= 0:
            self._start_quality_combo.setCurrentIndex(q_idx)
        self._start_quality_combo.currentIndexChanged.connect(self._on_start_quality_changed)
        settings_form.addRow("Graphics:", self._start_quality_combo)

        all_settings_btn = QPushButton("All Settings...")
        all_settings_btn.clicked.connect(self.open_settings)
        settings_form.addRow(all_settings_btn)
        self.start_screen.add_side_section("settings", "Settings", settings_body)

        tools_body = QWidget()
        tools_body.setStyleSheet("background: transparent;")
        tools_layout = QVBoxLayout(tools_body)
        tools_layout.setContentsMargins(0, 0, 0, 0)
        tools_layout.setSpacing(6)

        manage_projects_btn = QPushButton("Manage All Projects...")
        manage_projects_btn.clicked.connect(self.open_projects)
        tools_layout.addWidget(manage_projects_btn)

        ai_director_btn = QPushButton("AI Director...")
        ai_director_btn.clicked.connect(self.open_ai_director)
        tools_layout.addWidget(ai_director_btn)

        hint_label = QLabel(
            "Drop any audio file anywhere to open.\n"
            "Ctrl+N: New project  |  Ctrl+P: Projects  |  Ctrl+K: AI Director"
        )
        hint_label.setWordWrap(True)
        hint_label.setMinimumWidth(0)
        hint_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hint_label.setStyleSheet("color: #8b96a8; font-size: 11px; padding-top: 4px;")
        tools_layout.addWidget(hint_label)
        self.start_screen.add_side_section("tools", "Tools & Quick Actions", tools_body)

    def _sync_start_screen_settings(self) -> None:
        if hasattr(self, "_start_model_combo"):
            self._start_model_combo.blockSignals(True)
            idx = self._start_model_combo.findData(self._selected_model())
            if idx >= 0:
                self._start_model_combo.setCurrentIndex(idx)
            self._start_model_combo.blockSignals(False)
        if hasattr(self, "_start_dynamic_check"):
            self._start_dynamic_check.blockSignals(True)
            self._start_dynamic_check.setChecked(
                bool(self.settings.get("dynamic_stems", config.DYNAMIC_STEMS_DEFAULT))
            )
            self._start_dynamic_check.blockSignals(False)
        if hasattr(self, "_start_quality_combo"):
            self._start_quality_combo.blockSignals(True)
            q_idx = self._start_quality_combo.findData(
                self.settings.get("graphics_quality", config.GRAPHICS_QUALITY_DEFAULT)
            )
            if q_idx >= 0:
                self._start_quality_combo.setCurrentIndex(q_idx)
            self._start_quality_combo.blockSignals(False)

    def _on_start_model_changed(self, _index: int) -> None:
        model_key = self._start_model_combo.currentData()
        idx = self.model_combo.findData(model_key)
        if idx >= 0 and idx != self.model_combo.currentIndex():
            self.model_combo.setCurrentIndex(idx)

    def _on_start_dynamic_toggled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if bool(self.dynamic_check.isChecked()) != enabled:
            self.dynamic_check.setChecked(enabled)
        elif bool(self.settings.get("dynamic_stems", config.DYNAMIC_STEMS_DEFAULT)) != enabled:
            self.settings["dynamic_stems"] = enabled
            try:
                save_settings(self.settings)
            except OSError:
                log.exception("could not save dynamic stems setting")

    def _on_start_quality_changed(self, _index: int) -> None:
        quality = str(self._start_quality_combo.currentData() or config.GRAPHICS_QUALITY_DEFAULT)
        if quality not in config.GRAPHICS_QUALITY_PRESETS:
            quality = config.GRAPHICS_QUALITY_DEFAULT
        self.settings["graphics_quality"] = quality
        try:
            save_settings(self.settings)
        except OSError:
            log.exception("could not save graphics quality setting")
        self._apply_graphics_quality()

    def is_start_screen_visible(self) -> bool:
        return hasattr(self, "_pages") and self._pages.currentWidget() is self.start_screen

    def show_start_screen(self) -> None:
        self._sync_start_screen_settings()
        has_ws = self.song is not None or self._current_project is not None
        self.start_screen.set_has_active_workspace(has_ws)
        self.start_screen.set_active_project_id(
            self._current_project.id if self._current_project is not None else None
        )
        self.start_screen.refresh()
        self._pages.setCurrentWidget(self.start_screen)
        self._pages.updateGeometry()

    def show_workspace(self) -> None:
        if hasattr(self, "_pages"):
            self._pages.setCurrentWidget(self._workspace_page)
            self._pages.updateGeometry()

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
        busy = (
            self._busy
            or self.job is not None
            or self._stage2_job is not None
            or self._subinst_worker is not None
        )
        self.model_combo.setEnabled(not busy)
        self.dynamic_check.setEnabled(not busy)
        if hasattr(self, "_start_model_combo"):
            self._start_model_combo.setEnabled(not busy)
        if hasattr(self, "_start_dynamic_check"):
            self._start_dynamic_check.setEnabled(not busy)
        if hasattr(self, "extract_btn"):
            self.extract_btn.setEnabled(self.song is not None and not busy)
        if hasattr(self, "detect_btn"):
            self.detect_btn.setEnabled(self.song is not None and not busy)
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
        if not self.is_start_screen_visible():
            self._top_panel.setVisible(visible)
            self._bottom_panel.setVisible(visible)
            self._central.setStyleSheet("" if visible else "#central { background-color: black; }")
        else:
            self._central.setStyleSheet("")
        self.statusBar().setVisible(visible)
        self._root.setContentsMargins(*(self._root_margins if visible else (0, 0, 0, 0)))

    def toggle_fullscreen(self):
        if self.isFullScreen():
            if getattr(self, "_was_maximized_before_fullscreen", False):
                self.showMaximized()
            else:
                self.showNormal()
        else:
            self._was_maximized_before_fullscreen = self.isMaximized()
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
        elif self._subinst_worker is not None and self._subinst_worker.isRunning():
            self._subinst_worker.cancel()
            self.cancel_btn.setEnabled(False)
            self.scan_label.setText("Cancelling sub-instrument isolation...")
            self.status.showMessage("Cancelling sub-instrument isolation...")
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
        self._sync_start_screen_settings()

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
        self.show_workspace()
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

    def _apply_stage2_for_mode(self, base_song: cache.Song, base_mode: str) -> tuple[cache.Song, bool]:
        matching = [e for e in self._stage2_extractions if e.base_mode == base_mode]
        if not matching:
            return base_song, False
        return stage2.apply_stage2_to_song(base_song, matching), True

    def _on_loaded(self, payload):
        kind, data = payload
        if kind == "cached":
            self.show_workspace()
            self._raw_song = data
            self._dynamic_result = None
            self._stage2_queue.clear()
            self._stage2_extractions = self._load_cached_stage2(data)
            raw_exts = [e for e in self._stage2_extractions if e.base_mode == "raw"]
            dyn_exts = [e for e in self._stage2_extractions if e.base_mode == "dynamic"]
            if self.settings.get("dynamic_stems", False) and (not raw_exts or dyn_exts):
                self.dynamic_check.blockSignals(True)
                self.dynamic_check.setChecked(True)
                self.dynamic_check.blockSignals(False)
                self._set_song(data, preserve_transport=False, defer_project_state=True)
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
            elif raw_exts:
                display_song = stage2.apply_stage2_to_song(data, raw_exts)
                self._set_song(display_song, preserve_transport=False, is_derived=True)
                self._busy = False
                self._hide_activity()
                self._sync_model_controls()
                names = ", ".join(ext.instrument_name for ext in raw_exts)
                self.status.showMessage(
                    f"Loaded from cache ({data.model} + Stage-2: {names}): {data.title}"
                )
            else:
                self._set_song(data, preserve_transport=False)
                self._busy = False
                self._hide_activity()
                self._sync_model_controls()
                self.status.showMessage(f"Loaded from cache ({data.model}, no model run): {data.title}")
        elif kind == "scan":
            self.show_workspace()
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
        self._sync_start_screen_settings()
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
                display_song, has_s2 = self._apply_stage2_for_mode(self._dynamic_result.song, "dynamic")
                self._set_song(display_song, preserve_transport=True, is_derived=has_s2)
                msg = self._dynamic_result.summary()
                if has_s2:
                    msg = f"{msg} + Stage-2"
                self.status.showMessage(msg)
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
            display_song, has_s2 = self._apply_stage2_for_mode(self._raw_song, "raw")
            self._set_song(display_song, preserve_transport=True, is_derived=has_s2)
            if has_s2:
                self.status.showMessage(
                    f"Showing {len(display_song.stems)} stems ({self._raw_song.model} + Stage-2)."
                )
            else:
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
            self._sync_model_controls()
            if self._pending_project_state is not None:
                pending = self._pending_project_state
                self._pending_project_state = None
                self._apply_project_state(pending)
                if self._current_project is not None:
                    self.save_current_project(silent=True)
            self.status.showMessage("Dynamic stems analysis cancelled for this song; showing raw stems.")
        elif kind == "ok":
            if (
                self._raw_song is None
                or data.song.sha != self._raw_song.sha
                or data.song.model != self._raw_song.model
            ):
                self._sync_model_controls()
                return
            self._dynamic_result = data
            if self.dynamic_check.isChecked():
                display_song, has_s2 = self._apply_stage2_for_mode(data.song, "dynamic")
                self._set_song(display_song, preserve_transport=preserve_transport, is_derived=has_s2)
                self._sync_model_controls()
                msg = data.summary()
                if has_s2:
                    msg = f"{msg} + Stage-2"
                if data.from_cache:
                    msg = f"{msg} (loaded from cache)"
                elif data.saved_to_cache:
                    msg = f"{msg} (saved to cache)"
                self.status.showMessage(msg)
            else:
                display_song, has_s2 = self._apply_stage2_for_mode(self._raw_song, "raw")
                self._set_song(display_song, preserve_transport=preserve_transport, is_derived=has_s2)
                self._sync_model_controls()
        else:
            log.error("dynamic stems analysis failed:\n%s", data)
            if self._raw_song is not None and (
                self.song is None
                or self.song.sha != self._raw_song.sha
                or self.song.model != self._raw_song.model
            ):
                self._set_song(self._raw_song, preserve_transport=False)
            elif self._pending_project_state is not None:
                pending = self._pending_project_state
                self._pending_project_state = None
                self._apply_project_state(pending)
                if self._current_project is not None:
                    self.save_current_project(silent=True)
            self._sync_model_controls()
            self.status.showMessage(
                "Dynamic stems analysis failed; showing raw stems. Details in dotsengine-deformer.log."
            )

    def _set_song(
        self,
        song,
        *,
        preserve_transport: bool = False,
        is_derived: bool = False,
        defer_project_state: bool = False,
    ):
        prev_pos = self.player.position() if (preserve_transport and self.player is not None) else 0
        was_playing = bool(self.player.playing) if (preserve_transport and self.player is not None) else False
        if self.player is not None:
            self.player.close()
            self.player = None
        is_dynamic_song = self._dynamic_result is not None and song is self._dynamic_result.song
        if not is_dynamic_song and not is_derived:
            prev_sha = self._raw_song.sha if self._raw_song is not None else None
            self._raw_song = song
            if self._dynamic_result is not None and (
                self._dynamic_result.song.sha != song.sha
                or self._dynamic_result.song.model != song.model
            ):
                self._dynamic_result = None
            if prev_sha != song.sha:
                self._visual_cues.clear()
                self._active_cue_idx = -1
                if self._llm_dialog is not None:
                    self._llm_dialog.set_cue_count(0)
        prev_stems = None
        prev_mute = None
        prev_solo = None
        if preserve_transport and self.song is not None and self.song.sha == song.sha:
            prev_stems = list(self.song.stems)
            prev_mute = list(self._mute)
            prev_solo = list(self._solo)
        self.song = song
        if hasattr(self, "start_screen"):
            self.start_screen.set_has_active_workspace(True)
        self.show_workspace()
        self._rebuild_stem_controls(song.stems)
        if prev_stems is not None:
            mapped_mute, mapped_solo = _map_stem_states(prev_stems, prev_mute, prev_solo, song.stems)
            for i, (m_val, s_val) in enumerate(zip(mapped_mute, mapped_solo)):
                self._mute[i] = m_val
                self._solo[i] = s_val
                self._mute_btns[i].blockSignals(True)
                self._mute_btns[i].setChecked(m_val)
                self._mute_btns[i].blockSignals(False)
                self._solo_btns[i].blockSignals(True)
                self._solo_btns[i].setChecked(s_val)
                self._solo_btns[i].blockSignals(False)
        self._audio_endpoint_id = None
        self._audio_retries = 0
        self._audio_retry_at = 0.0
        try:
            self.player = Player(song.stereo, song.sr)
            self.player.set_volume(self.volume.value() / 100.0)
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
        if is_dynamic_song:
            tag = f"{song.model} / {len(song.stems)} dynamic"
        elif is_derived:
            tag = f"{song.model} + Stage-2"
        else:
            tag = song.model
        proj_prefix = f"[{self._current_project.name}] " if self._current_project is not None else ""
        self.title_label.setText(f"{proj_prefix}{song.title} [{tag}]")
        self.setWindowTitle(f"{config.APP_NAME} - {proj_prefix}{song.title} [{tag}]")
        self.play_btn.setEnabled(self.player is not None)
        self._apply_gains()
        if not defer_project_state:
            if self._pending_project_state is not None:
                pending = self._pending_project_state
                self._pending_project_state = None
                self._apply_project_state(pending)
            if self._current_project is not None:
                self.save_current_project(silent=True)
        if preserve_transport and self.player is not None:
            target_pos = min(max(0, prev_pos), self.player.length)
            self.player.seek(target_pos)
            if was_playing:
                self._start_player_playback()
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

    def _player_wants_audio(self) -> bool:
        if self.player is None:
            return False
        wants = getattr(self.player, "wants_audio", None)
        if isinstance(wants, bool):
            return wants
        return bool(self.player.playing)

    def _start_player_playback(self) -> bool:
        if self.player is None:
            return False
        try:
            self.player.play()
        except Exception:
            try:
                refresh_audio_backend()
                self.player.play()
            except Exception as exc:
                log.warning("audio output failed: %s", exc)
                self.status.showMessage(f"Audio output failed: {exc}")
                return False
        self._audio_retries = 0
        self._audio_retry_at = 0.0
        self._audio_endpoint_id = default_output_endpoint_id()
        self._last_device_check = time.perf_counter()
        return True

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
                if self.player is not None:
                    self.player.pause()
                    self._refresh_transport(self.player.position())
                self.status.showMessage(f"Audio output failed: {exc}")
            return False
        self._audio_retries = 0
        self._audio_retry_at = 0.0
        self._audio_endpoint_id = default_output_endpoint_id()
        self.status.showMessage(reason)
        return True

    def _check_audio_device(self, now: float) -> None:
        if self.song is None or self.player is None:
            return
        if not self._player_wants_audio():
            self._audio_retry_at = 0.0
            self._audio_retries = 0
            release = getattr(self.player, "release_if_idle", None)
            if callable(release):
                release()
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

    def open_extract_instrument(self, prefill: dict | None = None):
        if self.song is None or self._raw_song is None or self._busy or self.job is not None or self._stage2_job is not None:
            return
        playhead_s = (
            self.player.position() / float(self.song.sr)
            if (self.player is not None and self.song.sr)
            else 0.0
        )
        cached = stage2.list_stage2_extractions(self._raw_song.sha, model=self._raw_song.model)
        kwargs: dict = {}
        if prefill:
            if prefill.get("instrument_name") is not None:
                kwargs["initial_name"] = str(prefill["instrument_name"])
            if prefill.get("source_stem") is not None:
                kwargs["initial_stem"] = str(prefill["source_stem"])
            if prefill.get("start_s") is not None:
                kwargs["initial_start_s"] = float(prefill["start_s"])
            if prefill.get("end_s") is not None:
                kwargs["initial_end_s"] = float(prefill["end_s"])
        dlg = stage2_ui.ExtractInstrumentDialog(
            stems=self._raw_song.stems,
            duration_s=self._raw_song.duration,
            playhead_s=playhead_s,
            cached_extractions=cached,
            parent=self,
            **kwargs,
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

    def _pause_for_preview(self):
        if self.player is not None and self.player.playing:
            self.player.toggle()
            self._refresh_transport(self.player.position())

    def _listen_to_stem_at(self, source_stem: str, timestamp_s: float) -> None:
        if self.song is None or self.player is None:
            return
        if source_stem not in self.song.stems:
            return
        target_idx = self.song.stems.index(source_stem)
        already_soloed_alone = (
            0 <= target_idx < len(self._solo)
            and self._solo[target_idx]
            and sum(1 for s in self._solo if s) == 1
        )
        if not already_soloed_alone:
            for i, btn in enumerate(self._solo_btns):
                want = (i == target_idx)
                btn.blockSignals(True)
                btn.setChecked(want)
                btn.blockSignals(False)
                if i < len(self._solo):
                    self._solo[i] = want
            self._apply_gains()
        target_pos = min(max(0, int(round(float(timestamp_s) * self.song.sr))), self.player.length)
        self.player.seek(target_pos)
        if not self.player.playing:
            self.player.toggle()
        self._refresh_transport(self.player.position())

    def open_detect_instruments_toolbar(self) -> None:
        if self.song is None or not self.song.stems:
            return
        stems = self.song.stems
        idx = 0
        for candidate in ("other", "other_harm", "other_residual"):
            if candidate in stems:
                idx = stems.index(candidate)
                break
        else:
            for i, name in enumerate(stems):
                if name.startswith("other"):
                    idx = i
                    break
        self.open_detect_instruments(idx)

    def open_detect_instruments(self, stem_idx: int) -> None:
        if (
            self.song is None
            or self._raw_song is None
            or self._busy
            or self.job is not None
            or self._stage2_job is not None
            or self._subinst_worker is not None
        ):
            return
        if not (0 <= stem_idx < len(self.song.stems)):
            return

        active_song = self.song
        source_stem = active_song.stems[stem_idx]
        source_label = config.stem_label(source_stem)
        source_stereo = active_song.stereo[stem_idx]
        base_mode = (
            "dynamic"
            if (
                self._dynamic_result is not None
                and self.dynamic_check.isChecked()
            )
            else "raw"
        )
        input_path: Path | None = None
        if base_mode == "raw":
            candidate = cache.cache_dir(self._raw_song.sha, model=self._raw_song.model) / f"{source_stem}.flac"
            if candidate.is_file():
                input_path = candidate

        cached_result = tagger.load_tag_result(
            self._raw_song.sha,
            source_stem,
            model=self._raw_song.model,
            base_mode=base_mode,
        )
        self.scope.close_options_dialog()

        dlg = tagger_ui.DetectInstrumentsDialog(
            sha=self._raw_song.sha,
            model_name=self._raw_song.model,
            source_stem=source_stem,
            source_label=source_label,
            source_stereo=source_stereo,
            sr=active_song.sr,
            all_stems=active_song.stems,
            base_mode=base_mode,
            input_path=input_path,
            cached_result=cached_result,
            on_listen=self._listen_to_stem_at,
            auto_start=(cached_result is None),
            parent=self,
        )
        if not dlg.exec():
            return

        vals = dlg.values()
        if vals["action"] == "manual_banquet" and vals["manual_item"]:
            self.open_extract_instrument(prefill=vals["manual_item"])
            return
        if vals["action"] != "decouple" or not vals["selected"]:
            return

        donor_stems = list(vals["donor_stems"])
        use_crossbox = bool(vals["crossbox"] and len(donor_stems) > 1)
        if use_crossbox:
            donor_stereos = {
                name: active_song.stereo[i]
                for i, name in enumerate(active_song.stems)
                if name in donor_stems
            }
        else:
            donor_stereos = {source_stem: source_stereo}

        song_duration_s = (
            active_song.stereo[stem_idx].shape[0] / float(active_song.sr)
            if active_song.sr > 0
            else float(active_song.duration)
        )
        queue: list[dict] = []
        for item in vals["selected"]:
            inst_name = item["instrument_name"]
            try:
                raw_q_path = str(item.get("query_path") or "").strip()
                if raw_q_path and Path(raw_q_path).is_file():
                    q_path = Path(raw_q_path)
                else:
                    q_path = stage2.save_temp_query_clip(
                        self._raw_song.sha,
                        self._raw_song.model,
                        source_stereo,
                        active_song.sr,
                        item["clip_start_s"],
                        item["clip_end_s"],
                        f"{inst_name} query",
                    )
                q_sha = cache.file_sha256(q_path)
            except Exception as exc:
                log.exception("could not save Banquet query clip for %s", inst_name)
                self.status.showMessage(f"Query clip error for {inst_name}: {exc}")
                return

            active_spans = None
            if vals["gate_spans"] and item["spans"] and song_duration_s > 0.0:
                covered = sum(max(0.0, float(b) - float(a)) for a, b in item["spans"])
                if covered < 0.95 * song_duration_s:
                    active_spans = tuple((float(a), float(b)) for a, b in item["spans"])

            queue.append(
                {
                    "sha": self._raw_song.sha,
                    "model_name": self._raw_song.model,
                    "source_stem": source_stem,
                    "donor_stereos": dict(donor_stereos),
                    "sr": int(active_song.sr),
                    "query_path": q_path,
                    "query_sha": q_sha,
                    "instrument_name": inst_name,
                    "base_mode": base_mode,
                    "crossbox": use_crossbox,
                    "active_spans": active_spans,
                }
            )
        if not queue:
            return
        self._stage2_queue = queue
        self._start_next_crossbox_banquet()

    def open_scan_sub_instruments(self, stem_idx: int):
        if (
            self.song is None
            or self._raw_song is None
            or self._busy
            or self.job is not None
            or self._stage2_job is not None
            or self._subinst_worker is not None
        ):
            return
        if not (0 <= stem_idx < len(self.song.stems)):
            return

        active_song = self.song
        source_stem = active_song.stems[stem_idx]
        source_label = config.stem_label(source_stem)
        source_stereo = active_song.stereo[stem_idx]
        base_mode = (
            "dynamic"
            if (
                self._dynamic_result is not None
                and self.dynamic_check.isChecked()
            )
            else "raw"
        )
        self.scope.close_options_dialog()

        dlg = sub_instruments_ui.ScanSubInstrumentsDialog(
            source_stem=source_stem,
            source_label=source_label,
            source_stereo=source_stereo,
            sr=active_song.sr,
            all_stems=active_song.stems,
            on_preview_start=self._pause_for_preview,
            auto_start=True,
            parent=self,
        )
        if not dlg.exec():
            return

        vals = dlg.values()
        discovery = vals["discovery"]
        selected = vals["selected"]
        donor_stems = vals["donor_stems"]
        mode = vals["mode"]
        if discovery is None or not selected:
            return

        stem_stereos = {
            name: active_song.stereo[i]
            for i, name in enumerate(active_song.stems)
            if name in donor_stems
        }

        if mode == "nmf":
            worker = sub_instruments_ui.CrossBoxNmfThread(
                sha=self._raw_song.sha,
                model_name=self._raw_song.model,
                discovery=discovery,
                stem_stereos=stem_stereos,
                selected=selected,
                donor_stems=donor_stems,
                base_mode=base_mode,
                parent=self,
            )
            worker.progress.connect(self._on_subinst_nmf_progress)
            worker.result.connect(self._on_subinst_nmf_done)
            self._subinst_worker = worker
            self._busy = True
            self._sync_model_controls()
            self._show_activity(
                f"Isolating sub-instruments from {source_label}...",
                fraction=0.0,
                cancellable=True,
                cancel_text="Cancel",
            )
            worker.start()
            return

        # Banquet cross-box queue
        cand_map = {c.index: c for c in discovery.candidates}
        queue: list[dict] = []
        for cand_idx, inst_name in selected:
            cand = cand_map.get(cand_idx)
            if cand is None:
                continue
            clip = cand.preview_stereo
            min_frames = int(round(active_song.sr * 0.25))
            if clip.shape[0] < min_frames:
                if clip.shape[0] == 0:
                    continue
                import numpy as np
                pad = np.zeros((min_frames - clip.shape[0], clip.shape[1]), dtype=np.float32)
                clip = np.concatenate([clip, pad], axis=0)
            try:
                q_path = stage2.save_temp_query_clip(
                    self._raw_song.sha,
                    self._raw_song.model,
                    clip,
                    active_song.sr,
                    0.0,
                    clip.shape[0] / float(active_song.sr),
                    f"{inst_name} query",
                )
                q_sha = cache.file_sha256(q_path)
            except Exception as exc:
                log.exception("could not save Banquet preview query clip for %s", inst_name)
                self.status.showMessage(f"Query clip error for {inst_name}: {exc}")
                return
            queue.append(
                {
                    "sha": self._raw_song.sha,
                    "model_name": self._raw_song.model,
                    "source_stem": source_stem,
                    "donor_stereos": dict(stem_stereos),
                    "sr": int(active_song.sr),
                    "query_path": q_path,
                    "query_sha": q_sha,
                    "instrument_name": inst_name,
                    "base_mode": base_mode,
                }
            )
        if not queue:
            self.status.showMessage("No valid preview clips available for Banquet extraction.")
            return
        self._stage2_queue = queue
        self._start_next_crossbox_banquet()

    def _on_subinst_nmf_progress(self, fraction: float, stage: str):
        if self._subinst_worker is None or self._subinst_worker.is_cancelled():
            return
        pct = int(min(max(fraction, 0.0), 1.0) * 100)
        self._show_activity(
            f"Sub-instruments: {stage} ({pct}%)",
            fraction=fraction,
            cancellable=True,
            cancel_text="Cancel",
        )

    def _on_subinst_nmf_done(self, payload):
        kind, data = payload
        self._subinst_worker = None
        self._busy = False
        self._hide_activity()
        self._sync_model_controls()
        if kind == "cancelled":
            self.status.showMessage("Sub-instrument isolation cancelled.")
            return
        if kind != "ok":
            log.error("sub-instrument NMF isolation failed: %s", data)
            self.status.showMessage(f"Sub-instrument isolation failed: {data}")
            return
        if self._raw_song is None:
            return
        keys, results, donor_stems, base_mode = data
        loaded: list[stage2.Stage2Extraction] = []
        for key in keys:
            try:
                loaded.append(stage2.load_stage2_extraction(self._raw_song.sha, key, model=self._raw_song.model))
            except Exception:
                log.exception("failed to load saved cross-box extraction %s", key)
        if not loaded:
            self.status.showMessage("Could not load isolated sub-instruments from cache.")
            return
        loaded_keys = {e.key for e in loaded}
        self._stage2_extractions = [e for e in self._stage2_extractions if e.key not in loaded_keys]
        self._stage2_extractions.extend(loaded)
        base_song = (
            self._dynamic_result.song
            if (
                base_mode == "dynamic"
                and self._dynamic_result is not None
                and self.dynamic_check.isChecked()
            )
            else self._raw_song
        )
        matching = [e for e in self._stage2_extractions if e.base_mode == base_mode]
        combined = stage2.apply_stage2_to_song(base_song, matching)
        self._set_song(combined, preserve_transport=True, is_derived=True)
        names = ", ".join(r.instrument_name for r in results)
        donors = ", ".join(config.stem_label(d) for d in donor_stems)
        self.status.showMessage(f"Isolated {names} across {donors} (saved to cache).")

    def _start_next_crossbox_banquet(self):
        while self._stage2_queue:
            item = self._stage2_queue.pop(0)
            donor_stereos = dict(item["donor_stereos"])
            if self.song is not None:
                refreshed: dict[str, object] = {}
                for d, fallback in donor_stereos.items():
                    if d in self.song.stems:
                        refreshed[d] = self.song.stereo[self.song.stems.index(d)]
                    elif f"{d}_residual" in self.song.stems:
                        refreshed[d] = self.song.stereo[self.song.stems.index(f"{d}_residual")]
                    else:
                        refreshed[d] = fallback
                donor_stereos = refreshed
            donor_stems = tuple(donor_stereos.keys())
            active_spans = item.get("active_spans")
            is_crossbox = bool(item.get("crossbox", True)) and len(donor_stems) > 1
            key = stage2.extraction_key(
                item["instrument_name"],
                item["source_stem"],
                item["query_sha"],
                backend="banquet_crossbox",
                donor_stems=donor_stems,
                active_spans=active_spans,
            )
            if stage2.is_stage2_complete(item["sha"], key, model=item["model_name"]):
                self._apply_stage2_key(key, item["instrument_name"], from_cache=True)
                continue
            job = stage2.CrossBoxBanquetJob(
                sha=item["sha"],
                model_name=item["model_name"],
                source_stem=item["source_stem"],
                donor_stereos=donor_stereos,
                sr=item["sr"],
                query_path=item["query_path"],
                query_sha=item["query_sha"],
                instrument_name=item["instrument_name"],
                base_mode=item["base_mode"],
                key=key,
                active_spans=active_spans,
            )
            self._stage2_job = job
            self._busy = True
            self._sync_model_controls()
            self._show_activity(
                f"Extracting {item['instrument_name']}: Starting Banquet...",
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
            if is_crossbox:
                self.status.showMessage(
                    f"Extracting {item['instrument_name']} across {len(donor_stems)} stems using Banquet..."
                )
            else:
                self.status.showMessage(
                    f"Extracting {item['instrument_name']} from {item['source_stem']} using Banquet..."
                )
            return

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
        base_song = (
            self._dynamic_result.song
            if (
                ext.base_mode == "dynamic"
                and self._dynamic_result is not None
                and self.dynamic_check.isChecked()
            )
            else self._raw_song
        )
        matching = [e for e in self._stage2_extractions if e.base_mode == ext.base_mode]
        combined = stage2.apply_stage2_to_song(base_song, matching)
        self._set_song(combined, preserve_transport=True, is_derived=True)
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
                if isinstance(job, stage2.CrossBoxBanquetJob):
                    job.finalize_crossbox()
                stage2.publish_stage2(job.temp_dir, job.sha, job.key, model=job.model_name, replace_existing=True)
            except Exception as exc:
                log.exception("could not publish Stage-2 extraction")
                cache.discard_temp(job.temp_dir)
                self._stage2_queue.clear()
                self._busy = False
                self._sync_model_controls()
                self.status.showMessage(f"Stage-2 result could not be saved: {exc}")
                return
            self._busy = False
            self._sync_model_controls()
            self._apply_stage2_key(job.key, job.instrument_name, from_cache=False)
            if self._stage2_queue:
                self._start_next_crossbox_banquet()
        elif kind == "cancelled":
            self.cancel_stage2()
        else:
            self._fail_stage2(job, str(payload))

    def _fail_stage2(self, job: stage2.BanquetJob, text: str):
        self._stage2_job = None
        self._stage2_queue.clear()
        self._hide_activity()
        self._busy = False
        self._sync_model_controls()
        job.cancel()
        log.error("Stage-2 extraction failed: %s", text)
        first = text.strip().splitlines()[-1] if text.strip() else "unknown error"
        self.status.showMessage(f"Extraction failed: {first}")

    def cancel_stage2(self):
        self._stage2_queue.clear()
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
            if self.song is not None and not self._visual_cues.is_empty():
                t_s = pos / float(self.song.sr) if self.song.sr else 0.0
                self._evaluate_visual_cues(t_s)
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
                try:
                    self.player = Player(self.song.stereo, self.song.sr)
                    self.player.set_volume(self.volume.value() / 100.0)
                    self._apply_gains()
                    self.play_btn.setEnabled(True)
                except Exception as exc:
                    log.exception("audio output failed")
                    self.status.showMessage(f"Audio output failed: {exc}")
                    return
            else:
                if self._busy or self.job is not None:
                    self.status.showMessage("Still loading — please wait a moment.")
                else:
                    self.status.showMessage("Open a song first.")
                return
        if self.player.playing:
            self.player.pause()
            self._audio_retries = 0
            self._audio_retry_at = 0.0
        else:
            if not self._start_player_playback():
                self._refresh_transport(self.player.position())
                return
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

    # ----- AI Director ---------------------------------------------------

    def _current_llm_config(self) -> llm_director.LLMConfig:
        return llm_director.LLMConfig(
            provider=self.settings.get("llm_provider", config.LLM_PROVIDER_DEFAULT),
            model=self.settings.get("llm_model", config.LLM_MODEL_DEFAULT),
            custom_cmd=self.settings.get("llm_custom_cmd", config.LLM_CUSTOM_CMD_DEFAULT),
            http_base_url=self.settings.get("llm_http_base_url", config.LLM_HTTP_BASE_URL_DEFAULT),
            http_api_key=config.LLM_HTTP_API_KEY_DEFAULT,
            timeout_s=float(config.LLM_TIMEOUT_S),
        )

    def _build_llm_context(self) -> tuple[dict, list[str]]:
        if self.song is None:
            return llm_director.summarize_song_for_llm(None), []
        playhead_s = (
            self.player.position() / float(self.song.sr)
            if (self.player is not None and self.song.sr)
            else 0.0
        )
        current_styles: dict[str, dict] = {}
        for idx, stem in enumerate(self.song.stems):
            st = self.scope.box_style(idx)
            current_styles[stem] = {
                "render_mode": st.render_mode,
                "color_mode": st.color_mode,
            }
        ctx = llm_director.summarize_song_for_llm(
            self.song,
            playhead_s=playhead_s,
            muted=self._mute,
            soloed=self._solo,
            current_styles=current_styles,
        )
        return ctx, list(self.song.stems)

    def open_ai_director(self):
        if self._llm_dialog is None:
            dlg = llm_ui.LLMDirectorDialog(
                llm_config=self._current_llm_config(),
                context_provider=self._build_llm_context,
                parent=self,
            )
            dlg.plan_ready.connect(self._apply_director_plan)
            dlg.clear_cues_requested.connect(self._clear_visual_cues)
            dlg.config_changed.connect(self._on_llm_config_changed)
            dlg.dialog_closed.connect(self._on_llm_dialog_closed)
            dlg.set_cue_count(len(self._visual_cues))
            self._llm_dialog = dlg
        self._llm_dialog.show()
        self._llm_dialog.raise_()
        self._llm_dialog.activateWindow()

    def _on_llm_config_changed(self, patch: dict) -> None:
        changed = False
        for key in ("llm_provider", "llm_model", "llm_custom_cmd", "llm_http_base_url"):
            if key in patch and self.settings.get(key) != patch[key]:
                self.settings[key] = patch[key]
                changed = True
        if changed:
            try:
                save_settings(self.settings)
            except OSError:
                log.exception("could not save AI Director settings")

    def _on_llm_dialog_closed(self) -> None:
        self._llm_dialog = None

    def _clear_visual_cues(self) -> None:
        had_cues = not self._visual_cues.is_empty()
        self._visual_cues.clear()
        self._active_cue_idx = -1
        if self._llm_dialog is not None:
            self._llm_dialog.set_cue_count(0)
            if had_cues:
                self._llm_dialog.append_system_note("Cleared all visual cues.")
        self.status.showMessage("AI Director cues cleared." if had_cues else "No active AI Director cues.")

    def _evaluate_visual_cues(self, t_s: float) -> None:
        if self.song is None or self._visual_cues.is_empty():
            return
        hit = self._visual_cues.cue_for_time(t_s)
        if hit is None or hit[0] == self._active_cue_idx:
            return
        idx, cue = hit
        self._active_cue_idx = idx
        stem_to_idx = {name: i for i, name in enumerate(self.song.stems)}
        for stem_name, patch in cue.styles.items():
            s_idx = stem_to_idx.get(stem_name)
            if s_idx is not None:
                self.scope.update_boxes_fields([s_idx], patch)
        label = cue.label or f"#{idx + 1}"
        self.status.showMessage(f"AI Cue: {label}")
        if self._llm_dialog is not None:
            self._llm_dialog.set_cue_count(len(self._visual_cues), label)

    def _start_banquet_from_director(self, action: dict) -> str:
        if self.song is None or self._raw_song is None:
            return "Skipped Banquet extraction (no song loaded)."
        if self._busy or self.job is not None or self._stage2_job is not None:
            return "Skipped Banquet extraction (another job is running)."
        ready, reason = stage2.check_banquet_ready()
        if not ready:
            return f"Skipped Banquet extraction (Banquet unavailable: {reason})."
        inst_name = str(action.get("instrument_name") or "Instrument").strip() or "Instrument"
        source_stem = str(action.get("source_stem") or "")
        if source_stem not in self._raw_song.stems:
            return f"Skipped Banquet extraction (source stem '{source_stem}' not in raw stems)."
        start_s = float(action.get("start_s") or 0.0)
        end_s = float(action.get("end_s") or 0.0)
        if end_s <= start_s:
            return "Skipped Banquet extraction (invalid time range)."
        src_idx = self._raw_song.stems.index(source_stem)
        try:
            query_path = stage2.save_reference_clip(
                self._raw_song.stereo[src_idx],
                self._raw_song.sr,
                start_s,
                end_s,
                inst_name,
            )
            query_sha = cache.file_sha256(query_path)
        except Exception as exc:
            log.exception("could not prepare reference clip for AI Director Banquet extraction")
            return f"Banquet extraction failed preparing clip: {exc}"
        key = stage2.extraction_key(inst_name, source_stem, query_sha, backend="banquet")
        if stage2.is_stage2_complete(self._raw_song.sha, key, model=self._raw_song.model):
            self._apply_stage2_key(key, inst_name, from_cache=True)
            return f"Loaded cached Banquet extraction '{inst_name}'."
        input_path = cache.cache_dir(self._raw_song.sha, model=self._raw_song.model) / f"{source_stem}.flac"
        if not input_path.is_file():
            return f"Skipped Banquet extraction (missing cached stem {input_path.name})."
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
            log.exception("could not start Banquet extraction from AI Director")
            self._fail_stage2(job, str(exc))
            return f"Banquet extraction failed: {exc}"
        return f"Started Banquet extraction for '{inst_name}' from {source_stem} ({start_s:.1f}-{end_s:.1f}s)."

    def _apply_director_plan(self, plan: llm_director.DirectorPlan) -> list[str]:
        summaries: list[str] = []
        stem_to_idx = (
            {name: i for i, name in enumerate(self.song.stems)}
            if self.song is not None
            else {}
        )
        for action in plan.actions:
            atype = action.get("type")
            if atype == "set_box_style":
                stem = action.get("stem")
                idx = stem_to_idx.get(stem)
                if idx is not None:
                    self.scope.update_boxes_fields([idx], action.get("patch", {}))
                    summaries.append(f"Styled {config.stem_label(stem)}")
            elif atype == "apply_style_all":
                if self.song is not None:
                    self.scope.update_boxes_fields(
                        list(range(len(self.song.stems))),
                        action.get("patch", {}),
                    )
                    summaries.append("Styled all stems")
            elif atype == "auto_presets":
                if self.song is not None:
                    self.scope.apply_instrument_presets()
                    summaries.append("Applied auto instrument presets")
            elif atype == "reorder_boxes":
                if self.song is not None:
                    req_order = [
                        stem_to_idx[s] for s in action.get("order", []) if s in stem_to_idx
                    ]
                    if req_order:
                        self.scope.set_box_order(req_order)
                        summaries.append("Reordered boxes")
            elif atype == "set_columns":
                cols = int(action["columns"])
                self.settings["scope_columns"] = cols
                try:
                    save_settings(self.settings)
                except OSError:
                    log.exception("could not save scope_columns setting")
                self._apply_graphics_quality()
                summaries.append(f"Set grid columns to {cols}")
            elif atype == "set_mix":
                if self.song is not None:
                    if "mute" in action and isinstance(action["mute"], list):
                        mute_set = set(action["mute"])
                        for i, btn in enumerate(self._mute_btns):
                            btn.blockSignals(True)
                            btn.setChecked(self.song.stems[i] in mute_set)
                            btn.blockSignals(False)
                            if i < len(self._mute):
                                self._mute[i] = self.song.stems[i] in mute_set
                    if "solo" in action and isinstance(action["solo"], list):
                        solo_set = set(action["solo"])
                        for i, btn in enumerate(self._solo_btns):
                            btn.blockSignals(True)
                            btn.setChecked(self.song.stems[i] in solo_set)
                            btn.blockSignals(False)
                            if i < len(self._solo):
                                self._solo[i] = self.song.stems[i] in solo_set
                    self._apply_gains()
                    summaries.append("Updated mix mute/solo")
            elif atype == "seek":
                if self.player is not None and self.song is not None:
                    target_s = float(action["seconds"])
                    target_pos = min(max(0, int(round(target_s * self.song.sr))), self.player.length)
                    self.player.seek(target_pos)
                    self._refresh_transport(target_pos)
                    if not self._visual_cues.is_empty():
                        self._active_cue_idx = -1
                        self._evaluate_visual_cues(target_pos / float(self.song.sr) if self.song.sr else 0.0)
                    summaries.append(f"Seeked to {target_s:.1f}s")
            elif atype == "set_cues":
                cues = [
                    llm_director.VisualCue(**c) for c in action.get("cues", [])
                ]
                self._visual_cues.set_cues(cues)
                self._active_cue_idx = -1
                if self._llm_dialog is not None:
                    self._llm_dialog.set_cue_count(len(self._visual_cues))
                if self.player is not None and self.song is not None and not self._visual_cues.is_empty():
                    t_s = self.player.position() / float(self.song.sr) if self.song.sr else 0.0
                    self._evaluate_visual_cues(t_s)
                summaries.append(f"Set {len(self._visual_cues)} visual cue(s)")
            elif atype == "clear_cues":
                self._clear_visual_cues()
                summaries.append("Cleared visual cues")
            elif atype == "extract_banquet":
                summaries.append(self._start_banquet_from_director(action))

        if summaries:
            summary_text = "Applied: " + "; ".join(summaries)
            if self._llm_dialog is not None:
                self._llm_dialog.append_system_note(summary_text)
            self.status.showMessage(summary_text)
        return summaries

    # ----- projects ------------------------------------------------------

    def _can_delete_project_cache(self, _project: projects.Project) -> tuple[bool, str]:
        if (
            self._busy
            or self.job is not None
            or self._stage2_job is not None
            or self._subinst_worker is not None
            or (self._dynamic_worker is not None and self._dynamic_worker.isRunning())
            or (self._loader is not None and self._loader.isRunning())
        ):
            return False, "Wait for the active load, scan, or extraction to finish before deleting local cache."
        return True, ""

    def open_projects(self) -> None:
        if self._projects_dialog is not None:
            self._projects_dialog.widget.set_active_project_id(
                self._current_project.id if self._current_project is not None else None
            )
            self._projects_dialog.widget.refresh()
            self._projects_dialog.show()
            self._projects_dialog.raise_()
            self._projects_dialog.activateWindow()
            return

        dlg = projects_ui.ProjectsDialog(
            self._project_store,
            active_project_id=self._current_project.id if self._current_project is not None else None,
            audio_filter=config.AUDIO_FILTER,
            default_model_name=self._selected_model(),
            default_dynamic_stems=bool(self.settings.get("dynamic_stems", config.DYNAMIC_STEMS_DEFAULT)),
            can_delete_cache_fn=self._can_delete_project_cache,
            close_on_load=True,
            parent=self,
        )
        dlg.widget.project_load_requested.connect(self.load_project)
        dlg.widget.project_save_requested.connect(lambda _pid: self.save_current_project(silent=False))
        dlg.widget.project_renamed.connect(self._on_project_renamed)
        dlg.widget.project_cache_deleted.connect(self._on_project_cache_deleted)
        dlg.widget.project_deleted.connect(self._on_project_deleted)
        dlg.widget.status_message.connect(lambda msg: self.status.showMessage(msg))
        dlg.finished.connect(lambda _res: setattr(self, "_projects_dialog", None))
        self._projects_dialog = dlg
        dlg.show()

    def open_new_project(self) -> projects.Project | None:
        if (
            self._busy
            or self.job is not None
            or self._stage2_job is not None
            or self._subinst_worker is not None
        ):
            self.status.showMessage("Busy: wait for the current load or scan before creating a project.")
            return None
        dlg = projects_ui.NewProjectDialog(self, audio_filter=config.AUDIO_FILTER)
        if not dlg.exec():
            return None
        vals = dlg.values()
        proj = self._project_store.create_project(
            vals["name"],
            audio_path=vals["audio_path"],
            model_name=self._selected_model(),
            dynamic_stems=bool(self.settings.get("dynamic_stems", config.DYNAMIC_STEMS_DEFAULT)),
            notes=vals["notes"],
        )
        self.status.showMessage(f"Created project '{proj.name}'.")
        if self._projects_dialog is not None:
            self._projects_dialog.widget.refresh()
        if vals["load_now"]:
            self.load_project(proj)
        elif self.is_start_screen_visible():
            self.start_screen.refresh()
        return proj

    def _snapshot_project_state(self) -> dict:
        state: dict = {
            "scope_columns": int(self.settings.get("scope_columns", config.SCOPE_COLUMNS_DEFAULT)),
            "volume": int(self.volume.value()),
        }
        if self.song is not None and self.song.stems:
            stems = list(self.song.stems)
            order = self.scope.box_order()
            state["box_order"] = [stems[i] for i in order if 0 <= i < len(stems)]
            styles: dict[str, dict] = {}
            for i, stem_name in enumerate(stems):
                style_dict = asdict(self.scope.box_style(i))
                if isinstance(style_dict.get("custom_color"), tuple):
                    style_dict["custom_color"] = list(style_dict["custom_color"])
                styles[stem_name] = style_dict
            state["box_styles"] = styles
            state["mute"] = [stems[i] for i, flag in enumerate(self._mute) if flag and i < len(stems)]
            state["solo"] = [stems[i] for i, flag in enumerate(self._solo) if flag and i < len(stems)]
            if not self._visual_cues.is_empty():
                state["visual_cues"] = [
                    {
                        "time_s": float(c.time_s),
                        "label": str(c.label or ""),
                        "styles": {str(k): dict(v) for k, v in (c.styles or {}).items()},
                    }
                    for c in getattr(self._visual_cues, "_cues", ())
                ]
            else:
                state["visual_cues"] = []
        return state

    def _apply_project_state(self, state: dict) -> None:
        if not isinstance(state, dict):
            return
        if "scope_columns" in state:
            try:
                cols = min(
                    max(int(state["scope_columns"]), config.SCOPE_COLUMNS_MIN),
                    config.SCOPE_COLUMNS_MAX,
                )
                self.settings["scope_columns"] = cols
                self._apply_graphics_quality()
            except (TypeError, ValueError):
                pass
        if "volume" in state:
            try:
                vol = min(max(int(state["volume"]), 0), 100)
                self.volume.setValue(vol)
            except (TypeError, ValueError):
                pass
        if self.song is None or not self.song.stems:
            return
        stem_to_idx = {name: i for i, name in enumerate(self.song.stems)}
        if isinstance(state.get("box_order"), list):
            req_order = [stem_to_idx[s] for s in state["box_order"] if s in stem_to_idx]
            if req_order:
                self.scope.set_box_order(req_order)
        if isinstance(state.get("box_styles"), dict):
            for stem_name, patch in state["box_styles"].items():
                idx = stem_to_idx.get(stem_name)
                if idx is not None and isinstance(patch, dict):
                    clean_patch = dict(patch)
                    if isinstance(clean_patch.get("custom_color"), list) and len(clean_patch["custom_color"]) == 3:
                        clean_patch["custom_color"] = tuple(int(c) for c in clean_patch["custom_color"])
                    self.scope.update_boxes_fields([idx], clean_patch)
        if isinstance(state.get("mute"), list):
            mute_set = set(state["mute"])
            for i, btn in enumerate(self._mute_btns):
                want = self.song.stems[i] in mute_set
                btn.blockSignals(True)
                btn.setChecked(want)
                btn.blockSignals(False)
                if i < len(self._mute):
                    self._mute[i] = want
        if isinstance(state.get("solo"), list):
            solo_set = set(state["solo"])
            for i, btn in enumerate(self._solo_btns):
                want = self.song.stems[i] in solo_set
                btn.blockSignals(True)
                btn.setChecked(want)
                btn.blockSignals(False)
                if i < len(self._solo):
                    self._solo[i] = want
        if isinstance(state.get("visual_cues"), list):
            cues: list[llm_director.VisualCue] = []
            for item in state["visual_cues"]:
                if not isinstance(item, dict):
                    continue
                try:
                    cues.append(
                        llm_director.VisualCue(
                            time_s=float(item.get("time_s", 0.0)),
                            label=str(item.get("label") or ""),
                            styles=dict(item.get("styles") or {}),
                        )
                    )
                except (TypeError, ValueError):
                    continue
            self._visual_cues.set_cues(cues)
            self._active_cue_idx = -1
            if self._llm_dialog is not None:
                self._llm_dialog.set_cue_count(len(self._visual_cues))
        self._apply_gains()

    def save_current_project(self, silent: bool = False) -> projects.Project | None:
        if self._current_project is None:
            if not silent:
                self.status.showMessage("No active project to save.")
            return None
        proj = self._current_project
        existing_state = dict(proj.state) if isinstance(proj.state, dict) else {}
        known_shas = list(existing_state.get("known_shas", [])) if isinstance(existing_state.get("known_shas"), list) else []
        if self.song is not None:
            if self.song.path:
                proj.audio_path = str(self.song.path)
            if self.song.sha:
                proj.song_sha = str(self.song.sha)
                if self.song.sha not in known_shas:
                    known_shas.append(self.song.sha)
            proj.model_name = str(self.song.model)
            proj.dynamic_stems = bool(self.dynamic_check.isChecked())
        snap = self._snapshot_project_state()
        existing_state.update(snap)
        if known_shas:
            existing_state["known_shas"] = known_shas
        proj.state = existing_state
        try:
            saved = self._project_store.save_project(proj, touch=True)
            self._current_project = saved
            if not silent:
                self.status.showMessage(f"Saved project '{saved.name}'.")
            return saved
        except Exception as exc:
            log.exception("could not save project %s", proj.id)
            if not silent:
                self.status.showMessage(f"Could not save project: {exc}")
            return None

    def load_project(self, project: projects.Project) -> None:
        if (
            self._busy
            or self.job is not None
            or self._stage2_job is not None
            or self._subinst_worker is not None
        ):
            self.status.showMessage("Busy: wait for the current load or scan before switching projects.")
            return
        if self._current_project is not None and self._current_project.id != project.id:
            self.save_current_project(silent=True)

        self._current_project = project
        self._pending_project_state = dict(project.state) if isinstance(project.state, dict) else None

        if project.model_name and project.model_name in config.MODELS:
            idx = self.model_combo.findData(project.model_name)
            if idx >= 0 and idx != self.model_combo.currentIndex():
                self.model_combo.blockSignals(True)
                self.model_combo.setCurrentIndex(idx)
                self.model_combo.blockSignals(False)
                self.settings["model_name"] = project.model_name
        if bool(self.dynamic_check.isChecked()) != bool(project.dynamic_stems):
            self.dynamic_check.blockSignals(True)
            self.dynamic_check.setChecked(bool(project.dynamic_stems))
            self.dynamic_check.blockSignals(False)
            self.settings["dynamic_stems"] = bool(project.dynamic_stems)

        if self._projects_dialog is not None:
            self._projects_dialog.widget.set_active_project_id(project.id)
        if hasattr(self, "start_screen"):
            self.start_screen.set_active_project_id(project.id)
            self.start_screen.set_has_active_workspace(True)
        self._sync_start_screen_settings()
        self.show_workspace()

        if project.audio_path and Path(project.audio_path).is_file():
            self.status.showMessage(f"Loading project '{project.name}'...")
            self.open_path(project.audio_path)
            return

        self._unload_song()
        if self._pending_project_state is not None:
            pending = self._pending_project_state
            self._pending_project_state = None
            self._apply_project_state(pending)
        if project.audio_path:
            self.status.showMessage(f"Opened project '{project.name}' (audio file missing: {project.audio_path}).")
        else:
            self.status.showMessage(f"Opened project '{project.name}' (no audio file attached).")

    def _unload_song(self) -> None:
        if self.player is not None:
            self.player.close()
            self.player = None
        self.song = None
        self._raw_song = None
        self._dynamic_result = None
        self._stage2_extractions.clear()
        self._stage2_queue.clear()
        self._visual_cues.clear()
        self._active_cue_idx = -1
        if self._llm_dialog is not None:
            self._llm_dialog.set_cue_count(0)
        self.scope.set_song([], [], 44100)
        self._rebuild_stem_controls(config.model_stems(self._selected_model()))
        self.play_btn.setEnabled(False)
        self.play_btn.setText("Play")
        self.seek.setValue(0)
        self.time_label.setText("00:00 / 00:00")
        if self._current_project is not None:
            self.title_label.setText(f"[{self._current_project.name}] No song loaded")
            self.setWindowTitle(f"{config.APP_NAME} - [{self._current_project.name}]")
        else:
            self.title_label.setText("No song loaded")
            self.setWindowTitle(config.APP_NAME)
        self._sync_model_controls()

    def _on_project_cache_deleted(self, result: projects.CacheDeleteResult) -> None:
        matches_active = False
        if self.song is not None:
            if result.song_sha and self.song.sha == result.song_sha:
                matches_active = True
            elif self._current_project is not None and self._current_project.id == result.project_id:
                matches_active = True
        if matches_active:
            self._unload_song()
            self.status.showMessage(
                f"Local cache deleted ({projects.format_bytes(result.freed_bytes)} freed); unloaded active song."
            )
        if hasattr(self, "start_screen") and self.is_start_screen_visible():
            self.start_screen.refresh()

    def _on_project_deleted(self, project_id: str) -> None:
        if self._current_project is not None and self._current_project.id == project_id:
            self._current_project = None
            self._pending_project_state = None
            if self.song is not None:
                tag = (
                    f"{self.song.model} / {len(self.song.stems)} dynamic"
                    if self._dynamic_result is not None and self.song is self._dynamic_result.song
                    else self.song.model
                )
                self.title_label.setText(f"{self.song.title} [{tag}]")
                self.setWindowTitle(f"{config.APP_NAME} - {self.song.title} [{tag}]")
            else:
                self.title_label.setText("No song loaded")
                self.setWindowTitle(config.APP_NAME)
        if hasattr(self, "start_screen"):
            self.start_screen.set_active_project_id(
                self._current_project.id if self._current_project is not None else None
            )
            self.start_screen.set_has_active_workspace(
                self.song is not None or self._current_project is not None
            )
            if self.is_start_screen_visible():
                self.start_screen.refresh()

    def _on_project_renamed(self, project: projects.Project) -> None:
        if self._current_project is not None and self._current_project.id == project.id:
            self._current_project = project
            if self.song is not None:
                tag = (
                    f"{self.song.model} / {len(self.song.stems)} dynamic"
                    if self._dynamic_result is not None and self.song is self._dynamic_result.song
                    else self.song.model
                )
                self.title_label.setText(f"[{project.name}] {self.song.title} [{tag}]")
                self.setWindowTitle(f"{config.APP_NAME} - [{project.name}] {self.song.title} [{tag}]")
            else:
                self.title_label.setText(f"[{project.name}] No song loaded")
                self.setWindowTitle(f"{config.APP_NAME} - [{project.name}]")
        if hasattr(self, "start_screen") and self.is_start_screen_visible():
            self.start_screen.refresh()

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
            self._sync_start_screen_settings()

    def keyPressEvent(self, event):
        if event.isAutoRepeat():
            event.accept()
            return
        key = int(event.key())
        text = event.text()
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if self.is_start_screen_visible():
            if key == int(Qt.Key.Key_F) and event.modifiers() == Qt.KeyboardModifier.NoModifier:
                self.toggle_fullscreen()
                event.accept()
                return
            if key == int(Qt.Key.Key_K) and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                self.open_ai_director()
                event.accept()
                return
            if key == int(Qt.Key.Key_P) and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                self.open_projects()
                event.accept()
                return
            if key == int(Qt.Key.Key_N) and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                self.open_new_project()
                event.accept()
                return
            super().keyPressEvent(event)
            return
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
        if key == int(Qt.Key.Key_K) and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.open_ai_director()
            event.accept()
            return
        if key == int(Qt.Key.Key_P) and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.open_projects()
            event.accept()
            return
        if key == int(Qt.Key.Key_N) and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.open_new_project()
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
        if self._subinst_worker is not None and self._subinst_worker.isRunning():
            self._subinst_worker.cancel()
            if not self._subinst_worker.wait(30000):
                log.warning("close postponed: sub-instrument isolation is still running")
                self.status.showMessage("Still isolating sub-instruments; close again when it finishes.")
                event.ignore()
                return
        if self._dynamic_worker is not None and self._dynamic_worker.isRunning():
            self._dynamic_worker.cancel()
            if not self._dynamic_worker.wait(30000):
                log.warning("close postponed: dynamic stems analysis is still running")
                self.status.showMessage("Still analyzing dynamic stems; close again when it finishes.")
                event.ignore()
                return
        if self._current_project is not None and self.song is not None:
            self.save_current_project(silent=True)
        if self.player is not None:
            self.player.close()
            self.player = None
        if self._projects_dialog is not None:
            self._projects_dialog.close()
            self._projects_dialog = None
        if self._llm_dialog is not None:
            self._llm_dialog.close()
            self._llm_dialog = None
        if hasattr(self, "scope"):
            self.scope.close_options_dialog()
        self._timer.stop()
        event.accept()
