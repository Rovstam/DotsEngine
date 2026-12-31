"""Per-box visual style dataclass and floating right-click options window."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

import chromesthesia

RENDER_MODES: tuple[tuple[str, str], ...] = (
    ("line", "Wave (Line)"),
    ("glow", "Phosphor Glow"),
    ("filled", "Filled Wave"),
    ("ribbon", "Mirrored Ribbon"),
    ("adaptive_wave", "Adaptive Wave (Strings / Voice)"),
    ("spectrum", "Spectral Flow (Harmonics)"),
    ("piano_keys", "Note Bloom (Pitch Keys)"),
    ("sparks", "Transient Sparks (Percussion)"),
    ("bars", "Bars"),
    ("dots", "Dots"),
    ("radial", "Radial Ring"),
    ("lissajous", "Lissajous Orbit"),
    ("polygon", "Harmonic Polygon"),
)

COLOR_MODES: tuple[tuple[str, str], ...] = (
    ("default", "Default (Global)"),
    ("chromesthesia", "Chromesthesia (Note Colors)"),
    ("custom", "Custom Color"),
)

LOUDNESS_MODES: tuple[tuple[str, str], ...] = (
    ("expressive", "Expressive (Mix-Relative)"),
    ("auto", "Classic Auto-Gain"),
)

BG_MODES: tuple[tuple[str, str], ...] = (
    ("radial", "Radial Bloom"),
    ("wash", "Full Wash"),
    ("edge", "Edge Glow"),
    ("off", "Off (Black)"),
)


@dataclass
class BoxStyle:
    """Visual settings for a single stem oscilloscope box."""

    render_mode: str = "line"
    color_mode: str = "default"
    chromesthesia_palette: str = "scriabin"
    custom_color: tuple[int, int, int] = (120, 220, 255)
    line_width: int = 1
    gain_scale: float = 1.0
    show_grid: bool = True
    show_note_badge: bool = False
    note_aura: bool = False
    trail_echo: bool = False
    invert: bool = False
    frozen: bool = False
    loudness_mode: str = "expressive"
    bg_mode: str = "radial"
    bg_decay_s: float = 0.55
    bg_intensity: float = 0.70

    def clone(self) -> BoxStyle:
        return BoxStyle(
            render_mode=self.render_mode,
            color_mode=self.color_mode,
            chromesthesia_palette=self.chromesthesia_palette,
            custom_color=tuple(self.custom_color),
            line_width=int(self.line_width),
            gain_scale=float(self.gain_scale),
            show_grid=bool(self.show_grid),
            show_note_badge=bool(self.show_note_badge),
            note_aura=bool(self.note_aura),
            trail_echo=bool(self.trail_echo),
            invert=bool(self.invert),
            frozen=bool(self.frozen),
            loudness_mode=str(self.loudness_mode),
            bg_mode=str(self.bg_mode),
            bg_decay_s=float(self.bg_decay_s),
            bg_intensity=float(self.bg_intensity),
        )


def preset_for_stem(stem_name: str) -> BoxStyle:
    """Return a smart, instrument-tailored default BoxStyle for a stem name."""
    key = (stem_name or "").strip().lower().replace(" ", "_")

    if key in ("drums_low", "drums"):
        return BoxStyle(
            render_mode="glow",
            color_mode="custom",
            custom_color=(255, 112, 92),
            line_width=2,
            loudness_mode="expressive",
            bg_mode="radial",
            bg_decay_s=0.28,
            bg_intensity=0.80,
            show_grid=True,
            show_note_badge=False,
        )
    if key in ("drums_high", "other_perc", "pitched_perc", "sfx"):
        return BoxStyle(
            render_mode="sparks",
            color_mode="chromesthesia",
            chromesthesia_palette="neon",
            line_width=2,
            loudness_mode="expressive",
            bg_mode="radial",
            bg_decay_s=0.22,
            bg_intensity=0.75,
            show_grid=False,
            show_note_badge=False,
        )
    if key == "bass":
        return BoxStyle(
            render_mode="filled",
            color_mode="chromesthesia",
            chromesthesia_palette="scriabin",
            line_width=2,
            loudness_mode="expressive",
            bg_mode="radial",
            bg_decay_s=0.40,
            bg_intensity=0.65,
            show_grid=True,
            show_note_badge=True,
        )
    if key in ("piano", "keys", "sitar") or key.startswith(("piano_", "keys_")):
        return BoxStyle(
            render_mode="piano_keys",
            color_mode="chromesthesia",
            chromesthesia_palette="scriabin",
            line_width=2,
            loudness_mode="expressive",
            bg_mode="radial",
            bg_decay_s=0.95,
            bg_intensity=0.85,
            show_grid=False,
            show_note_badge=True,
        )
    if key.startswith("other_harm") or key in ("other", "strings", "wind"):
        return BoxStyle(
            render_mode="spectrum",
            color_mode="chromesthesia",
            chromesthesia_palette="neon",
            line_width=2,
            loudness_mode="expressive",
            bg_mode="radial",
            bg_decay_s=0.60,
            bg_intensity=0.70,
            show_grid=False,
            show_note_badge=True,
        )
    if key.startswith("guitar") or key in ("ac_guitar", "e_guitar"):
        return BoxStyle(
            render_mode="adaptive_wave",
            color_mode="chromesthesia",
            chromesthesia_palette="scriabin",
            line_width=2,
            loudness_mode="expressive",
            bg_mode="radial",
            bg_decay_s=0.55,
            bg_intensity=0.65,
            show_grid=False,
            show_note_badge=True,
        )
    if key == "vocals":
        return BoxStyle(
            render_mode="adaptive_wave",
            color_mode="chromesthesia",
            chromesthesia_palette="newton",
            line_width=2,
            loudness_mode="expressive",
            bg_mode="radial",
            bg_decay_s=0.65,
            bg_intensity=0.75,
            show_grid=False,
            show_note_badge=True,
        )
    return BoxStyle(
        render_mode="spectrum",
        color_mode="chromesthesia",
        chromesthesia_palette="neon",
        line_width=2,
        loudness_mode="expressive",
        bg_mode="radial",
        bg_decay_s=0.55,
        bg_intensity=0.70,
        show_grid=False,
        show_note_badge=True,
    )


def apply_quality_to_style(style: BoxStyle, quality: str, stem_name: str = "") -> BoxStyle:
    """Return a cloned BoxStyle adjusted for the global graphics quality level."""
    out = style.clone()
    q = (quality or "").strip().lower()
    if q == "low":
        if out.bg_mode == "radial":
            out.bg_mode = "wash"
        if out.render_mode == "glow":
            out.render_mode = "line"
        out.line_width = 1
        out.trail_echo = False
        out.note_aura = False
        out.bg_intensity = min(out.bg_intensity, 0.55)
    elif q == "medium":
        if out.bg_mode == "radial":
            out.bg_mode = "wash"
        out.line_width = min(out.line_width, 2)
        out.trail_echo = False
    elif q == "high":
        if stem_name:
            preset = preset_for_stem(stem_name)
            if out.bg_mode == "wash" and preset.bg_mode == "radial":
                out.bg_mode = "radial"
            if out.render_mode == "line" and preset.render_mode == "glow":
                out.render_mode = "glow"
            out.line_width = max(out.line_width, preset.line_width)
            out.bg_intensity = max(out.bg_intensity, preset.bg_intensity)
        else:
            if out.bg_mode == "wash":
                out.bg_mode = "radial"
            out.line_width = max(out.line_width, 2)
    return out


class PaletteSwatchBar(QWidget):
    """Compact 12-note visual legend for the selected Chromesthesia palette."""

    def __init__(self, palette: str = "scriabin", parent=None):
        super().__init__(parent)
        self._palette = palette if palette in chromesthesia.PALETTES else "scriabin"
        self.setFixedHeight(26)
        self.setMinimumWidth(240)

    def set_palette(self, palette: str) -> None:
        key = palette if palette in chromesthesia.PALETTES else "scriabin"
        if key != self._palette:
            self._palette = key
            self.update()

    def palette_key(self) -> str:
        return self._palette

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        colors = chromesthesia.PALETTES[self._palette][1]
        n = len(colors)
        w = self.width() / n
        h = self.height()
        font = QFont()
        font.setPointSize(7)
        font.setBold(True)
        painter.setFont(font)

        for i, rgb in enumerate(colors):
            rect = QRectF(i * w + 1.0, 2.0, max(1.0, w - 2.0), max(1.0, h - 4.0))
            color = QColor(*rgb)
            painter.setBrush(color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 3.0, 3.0)

            luminance = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
            text_color = QColor(15, 15, 18) if luminance > 145 else QColor(245, 245, 248)
            painter.setPen(QPen(text_color))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, chromesthesia.NOTE_NAMES[i])
        painter.end()


class BoxOptionsDialog(QDialog):
    """Modeless floating options window for one or more stem oscilloscope boxes."""

    style_changed = Signal(int, object)
    group_fields_changed = Signal(list, dict)
    apply_all_requested = Signal(object)
    auto_presets_requested = Signal()
    reset_box_requested = Signal(int)
    group_reset_requested = Signal(list)
    reset_order_requested = Signal()
    mute_toggled = Signal(int, bool)
    group_mute_toggled = Signal(list, bool)
    solo_toggled = Signal(int, bool)
    group_solo_toggled = Signal(list, bool)
    clear_selection_requested = Signal()
    scan_sub_instruments_requested = Signal(int)
    detect_instruments_requested = Signal(int)
    dialog_closed = Signal()

    def __init__(
        self,
        stem_idx: int,
        label: str,
        style: BoxStyle,
        *,
        muted: bool = False,
        soloed: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.Tool)
        self.setFixedWidth(360)
        self._stem_idx = int(stem_idx)
        self._target_stems: list[int] = [int(stem_idx)]
        self._custom_color: tuple[int, int, int] = tuple(style.custom_color)
        self._updating = False

        self._build_ui()
        self.set_target(stem_idx, label, style, muted=muted, soloed=soloed)

    def _build_ui(self) -> None:
        self.setStyleSheet(
            """
            QDialog {
                background-color: #16181d;
                color: #e6e8ec;
            }
            QLabel {
                color: #cfd4dc;
            }
            QCheckBox {
                color: #dce0e6;
                spacing: 6px;
            }
            QComboBox, QPushButton {
                background-color: #22262f;
                color: #e6e8ec;
                border: 1px solid #353b48;
                border-radius: 4px;
                padding: 4px 8px;
            }
            QComboBox:hover, QPushButton:hover {
                border-color: #5b677d;
            }
            QPushButton:checked {
                background-color: #3a4f7a;
                border-color: #7ea8f8;
                color: #ffffff;
            }
            QPushButton:disabled, QComboBox:disabled {
                color: #6b7280;
                background-color: #1b1e24;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # Header with stem name + live note readout pill
        header = QHBoxLayout()
        self._title_label = QLabel()
        title_font = QFont()
        title_font.setPointSize(11)
        title_font.setBold(True)
        self._title_label.setFont(title_font)
        header.addWidget(self._title_label)
        header.addStretch(1)

        self._note_pill = QLabel("●  —")
        self._note_pill.setStyleSheet(
            "background-color: #20242c; border: 1px solid #343a46; "
            "border-radius: 10px; padding: 2px 9px; font-weight: bold; font-size: 11px;"
        )
        header.addWidget(self._note_pill)
        root.addLayout(header)

        self._group_subtitle = QLabel()
        self._group_subtitle.setStyleSheet("color: #9aa5b8; font-size: 10px;")
        self._group_subtitle.setVisible(False)
        root.addWidget(self._group_subtitle)

        # Primary form controls
        form = QFormLayout()
        form.setSpacing(7)

        self.render_combo = QComboBox()
        for key, label in RENDER_MODES:
            self.render_combo.addItem(label, key)
        self.render_combo.currentIndexChanged.connect(
            lambda: self._on_field_changed("render_mode", str(self.render_combo.currentData() or "line"))
        )
        form.addRow("Wave / Shape", self.render_combo)

        self.loudness_combo = QComboBox()
        for key, label in LOUDNESS_MODES:
            self.loudness_combo.addItem(label, key)
        self.loudness_combo.currentIndexChanged.connect(
            lambda: self._on_field_changed("loudness_mode", str(self.loudness_combo.currentData() or "expressive"))
        )
        form.addRow("Loudness", self.loudness_combo)

        self.bg_mode_combo = QComboBox()
        for key, label in BG_MODES:
            self.bg_mode_combo.addItem(label, key)
        self.bg_mode_combo.currentIndexChanged.connect(
            lambda: self._on_field_changed("bg_mode", str(self.bg_mode_combo.currentData() or "radial"))
        )
        form.addRow("Beat Background", self.bg_mode_combo)

        self.color_combo = QComboBox()
        for key, label in COLOR_MODES:
            self.color_combo.addItem(label, key)
        self.color_combo.currentIndexChanged.connect(self._on_color_mode_changed)
        form.addRow("Color Mode", self.color_combo)

        self.palette_combo = QComboBox()
        for key, (label, _colors) in chromesthesia.PALETTES.items():
            self.palette_combo.addItem(label, key)
        self.palette_combo.currentIndexChanged.connect(self._on_palette_changed)
        form.addRow("Palette", self.palette_combo)

        self.swatch_bar = PaletteSwatchBar()
        root.addLayout(form)
        root.addWidget(self.swatch_bar)

        # Custom color picker row
        custom_row = QHBoxLayout()
        self._custom_label = QLabel("Custom Color")
        custom_row.addWidget(self._custom_label)
        self.custom_color_btn = QPushButton("Choose...")
        self.custom_color_btn.clicked.connect(self._pick_custom_color)
        custom_row.addWidget(self.custom_color_btn, 1)
        root.addLayout(custom_row)

        # Sliders
        sliders = QFormLayout()
        sliders.setSpacing(7)

        width_row = QHBoxLayout()
        self.width_slider = QSlider(Qt.Orientation.Horizontal)
        self.width_slider.setRange(1, 5)
        self.width_slider.valueChanged.connect(
            lambda v: self._on_field_changed("line_width", int(v))
        )
        self._width_val = QLabel("1 px")
        self._width_val.setFixedWidth(44)
        self._width_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        width_row.addWidget(self.width_slider, 1)
        width_row.addWidget(self._width_val)
        sliders.addRow("Line Width", width_row)

        gain_row = QHBoxLayout()
        self.gain_slider = QSlider(Qt.Orientation.Horizontal)
        self.gain_slider.setRange(25, 250)
        self.gain_slider.valueChanged.connect(
            lambda v: self._on_field_changed("gain_scale", float(v) / 100.0)
        )
        self._gain_val = QLabel("1.00x")
        self._gain_val.setFixedWidth(44)
        self._gain_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        gain_row.addWidget(self.gain_slider, 1)
        gain_row.addWidget(self._gain_val)
        sliders.addRow("Visual Gain", gain_row)

        decay_row = QHBoxLayout()
        self.bg_decay_slider = QSlider(Qt.Orientation.Horizontal)
        self.bg_decay_slider.setRange(12, 200)
        self.bg_decay_slider.valueChanged.connect(
            lambda v: self._on_field_changed("bg_decay_s", float(v) / 100.0)
        )
        self._decay_val = QLabel("0.55s")
        self._decay_val.setFixedWidth(44)
        self._decay_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        decay_row.addWidget(self.bg_decay_slider, 1)
        decay_row.addWidget(self._decay_val)
        sliders.addRow("Hit Decay", decay_row)

        intensity_row = QHBoxLayout()
        self.bg_intensity_slider = QSlider(Qt.Orientation.Horizontal)
        self.bg_intensity_slider.setRange(0, 100)
        self.bg_intensity_slider.valueChanged.connect(
            lambda v: self._on_field_changed("bg_intensity", float(v) / 100.0)
        )
        self._intensity_val = QLabel("70%")
        self._intensity_val.setFixedWidth(44)
        self._intensity_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        intensity_row.addWidget(self.bg_intensity_slider, 1)
        intensity_row.addWidget(self._intensity_val)
        sliders.addRow("BG Intensity", intensity_row)
        root.addLayout(sliders)

        # Visual effects checkboxes (2 columns)
        fx_label = QLabel("Visual Effects")
        fx_label.setStyleSheet("font-weight: bold; color: #b8c0cc; margin-top: 2px;")
        root.addWidget(fx_label)

        fx_grid = QGridLayout()
        fx_grid.setHorizontalSpacing(12)
        fx_grid.setVerticalSpacing(5)

        self.grid_check = QCheckBox("Show grid")
        self.note_badge_check = QCheckBox("Show note badge")
        self.aura_check = QCheckBox("Note aura tint")
        self.trail_check = QCheckBox("Glow trail echo")
        self.invert_check = QCheckBox("Invert wave")
        self.freeze_check = QCheckBox("Freeze scope")

        for chk, field in (
            (self.grid_check, "show_grid"),
            (self.note_badge_check, "show_note_badge"),
            (self.aura_check, "note_aura"),
            (self.trail_check, "trail_echo"),
            (self.invert_check, "invert"),
            (self.freeze_check, "frozen"),
        ):
            chk.toggled.connect(lambda checked, f=field: self._on_field_changed(f, bool(checked)))

        fx_grid.addWidget(self.grid_check, 0, 0)
        fx_grid.addWidget(self.note_badge_check, 0, 1)
        fx_grid.addWidget(self.aura_check, 1, 0)
        fx_grid.addWidget(self.trail_check, 1, 1)
        fx_grid.addWidget(self.invert_check, 2, 0)
        fx_grid.addWidget(self.freeze_check, 2, 1)
        root.addLayout(fx_grid)

        # Stem audio row
        audio_row = QHBoxLayout()
        audio_row.addWidget(QLabel("Stem Audio:"))
        self.mute_btn = QPushButton("Mute")
        self.mute_btn.setCheckable(True)
        self.mute_btn.toggled.connect(lambda on: self._emit_audio_toggle("mute", on))
        self.solo_btn = QPushButton("Solo")
        self.solo_btn.setCheckable(True)
        self.solo_btn.toggled.connect(lambda on: self._emit_audio_toggle("solo", on))
        audio_row.addWidget(self.mute_btn, 1)
        audio_row.addWidget(self.solo_btn, 1)
        root.addLayout(audio_row)

        self.scan_subinst_btn = QPushButton("Scan Sub-Instruments...")
        self.scan_subinst_btn.setStyleSheet(
            "QPushButton {"
            "  background-color: #21344a;"
            "  border: 1px solid #4a78b0;"
            "  color: #e8f2ff;"
            "  font-weight: bold;"
            "  padding: 5px 8px;"
            "}"
            "QPushButton:hover {"
            "  background-color: #2a425e;"
            "  border-color: #6b9fd6;"
            "}"
            "QPushButton:disabled {"
            "  background-color: #1b1e24;"
            "  border: 1px solid #353b48;"
            "  color: #6b7280;"
            "  font-weight: normal;"
            "}"
        )
        self.scan_subinst_btn.clicked.connect(
            lambda: self.scan_sub_instruments_requested.emit(self._stem_idx)
        )
        root.addWidget(self.scan_subinst_btn)

        self.detect_inst_btn = QPushButton("Detect Instruments (PaSST)...")
        self.detect_inst_btn.setStyleSheet(
            "QPushButton {"
            "  background-color: #1f332c;"
            "  border: 1px solid #3f8a6e;"
            "  color: #e4fff3;"
            "  font-weight: bold;"
            "  padding: 5px 8px;"
            "}"
            "QPushButton:hover {"
            "  background-color: #264138;"
            "  border-color: #5cb592;"
            "}"
            "QPushButton:disabled {"
            "  background-color: #1b1e24;"
            "  border: 1px solid #353b48;"
            "  color: #6b7280;"
            "  font-weight: normal;"
            "}"
        )
        self.detect_inst_btn.clicked.connect(
            lambda: self.detect_instruments_requested.emit(self._stem_idx)
        )
        root.addWidget(self.detect_inst_btn)

        # Action buttons (2 compact rows)
        btn_row1 = QHBoxLayout()
        self.auto_presets_btn = QPushButton("Auto Presets")
        self.auto_presets_btn.clicked.connect(lambda: self.auto_presets_requested.emit())
        self.apply_all_btn = QPushButton("Apply to All")
        self.apply_all_btn.clicked.connect(lambda: self.apply_all_requested.emit(self.current_style()))
        self.reset_box_btn = QPushButton("Reset Box")
        self.reset_box_btn.clicked.connect(self._on_reset_clicked)
        btn_row1.addWidget(self.auto_presets_btn)
        btn_row1.addWidget(self.apply_all_btn)
        btn_row1.addWidget(self.reset_box_btn)
        root.addLayout(btn_row1)

        btn_row2 = QHBoxLayout()
        self.reset_order_btn = QPushButton("Reset Order")
        self.reset_order_btn.clicked.connect(lambda: self.reset_order_requested.emit())
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.close)
        btn_row2.addWidget(self.reset_order_btn)
        btn_row2.addWidget(self.close_btn)
        root.addLayout(btn_row2)

    @property
    def stem_idx(self) -> int:
        return self._stem_idx

    @property
    def target_stems(self) -> list[int]:
        return list(self._target_stems)

    def current_style(self) -> BoxStyle:
        return BoxStyle(
            render_mode=str(self.render_combo.currentData() or "line"),
            color_mode=str(self.color_combo.currentData() or "default"),
            chromesthesia_palette=str(self.palette_combo.currentData() or "scriabin"),
            custom_color=tuple(self._custom_color),
            line_width=int(self.width_slider.value()),
            gain_scale=float(self.gain_slider.value()) / 100.0,
            show_grid=bool(self.grid_check.isChecked()),
            show_note_badge=bool(self.note_badge_check.isChecked()),
            note_aura=bool(self.aura_check.isChecked()),
            trail_echo=bool(self.trail_check.isChecked()),
            invert=bool(self.invert_check.isChecked()),
            frozen=bool(self.freeze_check.isChecked()),
            loudness_mode=str(self.loudness_combo.currentData() or "expressive"),
            bg_mode=str(self.bg_mode_combo.currentData() or "radial"),
            bg_decay_s=float(self.bg_decay_slider.value()) / 100.0,
            bg_intensity=float(self.bg_intensity_slider.value()) / 100.0,
        )

    def _populate_style_controls(self, style: BoxStyle, *, muted: bool, soloed: bool) -> None:
        self._custom_color = tuple(style.custom_color)

        r_idx = self.render_combo.findData(style.render_mode)
        self.render_combo.setCurrentIndex(r_idx if r_idx >= 0 else 0)

        l_idx = self.loudness_combo.findData(style.loudness_mode)
        self.loudness_combo.setCurrentIndex(l_idx if l_idx >= 0 else 0)

        b_idx = self.bg_mode_combo.findData(style.bg_mode)
        self.bg_mode_combo.setCurrentIndex(b_idx if b_idx >= 0 else 0)

        c_idx = self.color_combo.findData(style.color_mode)
        self.color_combo.setCurrentIndex(c_idx if c_idx >= 0 else 0)

        p_idx = self.palette_combo.findData(style.chromesthesia_palette)
        self.palette_combo.setCurrentIndex(p_idx if p_idx >= 0 else 0)
        self.swatch_bar.set_palette(style.chromesthesia_palette)

        self.width_slider.setValue(max(1, min(5, int(style.line_width))))
        self.gain_slider.setValue(max(25, min(250, int(round(style.gain_scale * 100)))))
        self.bg_decay_slider.setValue(max(12, min(200, int(round(style.bg_decay_s * 100)))))
        self.bg_intensity_slider.setValue(max(0, min(100, int(round(style.bg_intensity * 100)))))

        self.grid_check.setChecked(bool(style.show_grid))
        self.note_badge_check.setChecked(bool(style.show_note_badge))
        self.aura_check.setChecked(bool(style.note_aura))
        self.trail_check.setChecked(bool(style.trail_echo))
        self.invert_check.setChecked(bool(style.invert))
        self.freeze_check.setChecked(bool(style.frozen))

        self.mute_btn.setChecked(bool(muted))
        self.solo_btn.setChecked(bool(soloed))
        self._refresh_labels_and_visibility()

    def set_target(
        self,
        stem_idx: int,
        label: str,
        style: BoxStyle,
        *,
        muted: bool = False,
        soloed: bool = False,
    ) -> None:
        self._updating = True
        try:
            self._stem_idx = int(stem_idx)
            self._target_stems = [int(stem_idx)]
            self.setWindowTitle(f"Box Options — {label}")
            self._title_label.setText(label)
            self._group_subtitle.setVisible(False)
            self._group_subtitle.setText("")
            self.reset_box_btn.setText("Reset Box")
            self.scan_subinst_btn.setEnabled(True)
            self.scan_subinst_btn.setToolTip(
                "Discover 2–4 distinct sub-instruments inside this box and pull matching bleed out of other boxes."
            )
            self.detect_inst_btn.setEnabled(True)
            self.detect_inst_btn.setToolTip(
                "Detect instruments in this box using PaSST OpenMIC and decouple selected ones with Banquet."
            )
            self._note_pill.setText("●  —")
            self._populate_style_controls(style, muted=muted, soloed=soloed)
        finally:
            self._updating = False

    def set_group_target(
        self,
        stem_indices: list[int],
        labels: list[str],
        primary_style: BoxStyle,
        *,
        muted: bool = False,
        soloed: bool = False,
    ) -> None:
        if len(stem_indices) <= 1:
            idx = int(stem_indices[0]) if stem_indices else self._stem_idx
            lbl = labels[0] if labels else ""
            self.set_target(idx, lbl, primary_style, muted=muted, soloed=soloed)
            return
        self._updating = True
        try:
            self._target_stems = [int(i) for i in stem_indices]
            self._stem_idx = self._target_stems[0]
            count = len(self._target_stems)
            self.setWindowTitle(f"Box Options — {count} boxes selected")
            self._title_label.setText(f"{count} Selected Boxes")
            joined = ", ".join(labels)
            elided = self._group_subtitle.fontMetrics().elidedText(
                joined, Qt.TextElideMode.ElideRight, 332
            )
            self._group_subtitle.setText(elided)
            self._group_subtitle.setToolTip(joined)
            self._group_subtitle.setVisible(True)
            self._note_pill.setText("Group Edit")
            self.reset_box_btn.setText("Reset Selected")
            self.scan_subinst_btn.setEnabled(False)
            self.scan_subinst_btn.setToolTip("Select a single box to scan its sub-instruments.")
            self.detect_inst_btn.setEnabled(False)
            self.detect_inst_btn.setToolTip("Select a single box to detect its instruments.")
            self._populate_style_controls(primary_style, muted=muted, soloed=soloed)
        finally:
            self._updating = False

    def sync_stem_state(self, muted: bool, soloed: bool) -> None:
        self._updating = True
        try:
            self.mute_btn.setChecked(bool(muted))
            self.solo_btn.setChecked(bool(soloed))
        finally:
            self._updating = False

    def update_note_readout(self, text: str, rgb: tuple[int, int, int]) -> None:
        if len(self._target_stems) > 1:
            self._note_pill.setText("Group Edit")
            return
        r, g, b = (int(c) for c in rgb)
        self._note_pill.setText(f"<span style='color: rgb({r},{g},{b});'>●</span>&nbsp; {text}")

    def position_near(self, global_pos: QPoint) -> None:
        self.adjustSize()
        size = self.sizeHint()
        x = global_pos.x() + 14
        y = global_pos.y() + 14
        screen = QGuiApplication.screenAt(global_pos) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if x + size.width() > avail.right() - 8:
                x = max(avail.left() + 8, global_pos.x() - size.width() - 14)
            if y + size.height() > avail.bottom() - 8:
                y = max(avail.top() + 8, avail.bottom() - size.height() - 8)
            x = max(avail.left() + 8, x)
            y = max(avail.top() + 8, y)
        self.move(x, y)

    def _refresh_labels_and_visibility(self) -> None:
        self._width_val.setText(f"{self.width_slider.value()} px")
        self._gain_val.setText(f"{self.gain_slider.value() / 100.0:.2f}x")
        self._decay_val.setText(f"{self.bg_decay_slider.value() / 100.0:.2f}s")
        self._intensity_val.setText(f"{self.bg_intensity_slider.value()}%")
        r, g, b = self._custom_color
        self.custom_color_btn.setText(f"#{r:02X}{g:02X}{b:02X}")
        luminance = 0.299 * r + 0.587 * g + 0.114 * b
        fg = "#111318" if luminance > 145 else "#f4f6fa"
        self.custom_color_btn.setStyleSheet(
            f"background-color: rgb({r}, {g}, {b}); color: {fg}; "
            "border: 1px solid #4a5264; border-radius: 4px; padding: 4px 8px; font-weight: bold;"
        )
        is_custom = (self.color_combo.currentData() == "custom")
        self._custom_label.setEnabled(is_custom)
        self.custom_color_btn.setEnabled(is_custom)
        self.custom_color_btn.setVisible(is_custom)
        self._custom_label.setVisible(is_custom)

        is_chroma = (self.color_combo.currentData() == "chromesthesia")
        self.palette_combo.setEnabled(is_chroma)
        self.swatch_bar.setVisible(True)
        self.swatch_bar.setEnabled(is_chroma)

    def _emit_style_change(self, patch: dict[str, object]) -> None:
        if len(self._target_stems) > 1:
            self.group_fields_changed.emit(list(self._target_stems), dict(patch))
        else:
            self.style_changed.emit(self._stem_idx, self.current_style())

    def _on_color_mode_changed(self) -> None:
        if self._updating:
            return
        mode = str(self.color_combo.currentData() or "default")
        patch: dict[str, object] = {"color_mode": mode}
        if mode == "chromesthesia" and not self.note_badge_check.isChecked():
            self._updating = True
            self.note_badge_check.setChecked(True)
            self._updating = False
            patch["show_note_badge"] = True
        self._refresh_labels_and_visibility()
        self._emit_style_change(patch)

    def _on_palette_changed(self) -> None:
        palette = str(self.palette_combo.currentData() or "scriabin")
        self.swatch_bar.set_palette(palette)
        if self._updating:
            return
        self._emit_style_change({"chromesthesia_palette": palette})

    def _on_field_changed(self, field: str, value: object) -> None:
        if self._updating:
            return
        self._refresh_labels_and_visibility()
        self._emit_style_change({field: value})

    def _on_style_control_changed(self) -> None:
        if self._updating:
            return
        self._refresh_labels_and_visibility()
        self.style_changed.emit(self._stem_idx, self.current_style())

    def _pick_custom_color(self) -> None:
        initial = QColor(*self._custom_color)
        chosen = QColorDialog.getColor(initial, self, "Choose Custom Scope Color")
        if chosen.isValid():
            self._custom_color = (chosen.red(), chosen.green(), chosen.blue())
            self._refresh_labels_and_visibility()
            self._emit_style_change({"custom_color": tuple(self._custom_color)})

    def _on_reset_clicked(self) -> None:
        if len(self._target_stems) > 1:
            self.group_reset_requested.emit(list(self._target_stems))
        else:
            self.reset_box_requested.emit(self._stem_idx)

    def _emit_audio_toggle(self, kind: str, on: bool) -> None:
        if self._updating:
            return
        if len(self._target_stems) > 1:
            if kind == "mute":
                self.group_mute_toggled.emit(list(self._target_stems), bool(on))
            else:
                self.group_solo_toggled.emit(list(self._target_stems), bool(on))
        else:
            if kind == "mute":
                self.mute_toggled.emit(self._stem_idx, bool(on))
            else:
                self.solo_toggled.emit(self._stem_idx, bool(on))

    def closeEvent(self, event) -> None:
        self.dialog_closed.emit()
        super().closeEvent(event)
