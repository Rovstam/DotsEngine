"""Qt dialog for Stage-2 complementary instrument extraction (Banquet)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

import config
import stage2


class ExtractInstrumentDialog(QDialog):
    """Configure a Stage-2 query-by-example instrument extraction job."""

    def __init__(
        self,
        *,
        stems: list[str] | tuple[str, ...],
        duration_s: float,
        playhead_s: float = 0.0,
        cached_extractions: list[dict] | None = None,
        initial_name: str | None = None,
        initial_stem: str | None = None,
        initial_start_s: float | None = None,
        initial_end_s: float | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Extract Instrument (Stage-2 Banquet)")
        self.resize(520, 460)
        self._duration_s = max(0.0, float(duration_s))
        self._playhead_s = max(0.0, min(float(playhead_s), self._duration_s))
        self._ready, self._ready_msg = stage2.check_banquet_ready()
        self._local_path: str = ""

        root = QVBoxLayout(self)

        # Readiness banner
        self.status_banner = QLabel(self._ready_msg)
        self.status_banner.setWordWrap(True)
        if self._ready:
            self.status_banner.setStyleSheet(
                "padding: 6px; border-radius: 4px; background: #163022; color: #9be8b5;"
            )
        else:
            self.status_banner.setStyleSheet(
                "padding: 6px; border-radius: 4px; background: #332616; color: #f2c98a;"
            )
        root.addWidget(self.status_banner)

        form = QFormLayout()

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Any label for the new box (e.g. Lead Synth, Music Box)")
        form.addRow("Instrument name", self.name_edit)

        self.source_combo = QComboBox()
        default_idx = 0
        for i, stem in enumerate(stems):
            self.source_combo.addItem(f"{config.stem_label(stem)} ({stem})", stem)
            if stem == "other":
                default_idx = i
        if stems:
            self.source_combo.setCurrentIndex(default_idx)
        form.addRow("Extract from stem", self.source_combo)

        root.addLayout(form)

        # Reference query audio choices
        query_label = QLabel("<b>Reference Query Audio</b>")
        root.addWidget(query_label)
        query_tip = QLabel(
            "Banquet matches audio timbre (no fixed instrument list) — pick a 3–10s clip or sample file below."
        )
        query_tip.setStyleSheet("color: #999; font-size: 11px;")
        query_tip.setWordWrap(True)
        root.addWidget(query_tip)

        self.clip_radio = QRadioButton("Clip from current song")
        self.file_radio = QRadioButton("Saved / Local audio file")
        self.clip_radio.setChecked(True)
        self._radio_group = QButtonGroup(self)
        self._radio_group.addButton(self.clip_radio)
        self._radio_group.addButton(self.file_radio)
        root.addWidget(self.clip_radio)

        clip_row = QHBoxLayout()
        self.start_spin = QDoubleSpinBox()
        self.start_spin.setRange(0.0, max(0.0, self._duration_s))
        self.start_spin.setDecimals(2)
        self.start_spin.setSuffix(" s")
        self.start_spin.setValue(self._playhead_s)

        self.end_spin = QDoubleSpinBox()
        self.end_spin.setRange(0.0, max(0.0, self._duration_s))
        self.end_spin.setDecimals(2)
        self.end_spin.setSuffix(" s")
        self.end_spin.setValue(min(self._duration_s, self._playhead_s + 4.0))

        self.playhead_btn = QPushButton("Use Playhead (+4s)")
        self.playhead_btn.clicked.connect(self._use_playhead)

        clip_row.addWidget(QLabel("Start:"))
        clip_row.addWidget(self.start_spin)
        clip_row.addWidget(QLabel("End:"))
        clip_row.addWidget(self.end_spin)
        clip_row.addWidget(self.playhead_btn)
        root.addLayout(clip_row)

        root.addWidget(self.file_radio)
        file_row = QHBoxLayout()
        self.clip_combo = QComboBox()
        for clip_path in stage2.list_reference_clips():
            self.clip_combo.addItem(clip_path.name, str(clip_path))
        self.browse_btn = QPushButton("Browse...")
        self.browse_btn.clicked.connect(self._browse_file)
        file_row.addWidget(self.clip_combo, 1)
        file_row.addWidget(self.browse_btn)
        root.addLayout(file_row)

        # Cached extractions list
        cached_label = QLabel("<b>Cached Extractions for This Song</b> (automatically re-applied on reload)")
        root.addWidget(cached_label)
        self.cached_list = QListWidget()
        self.cached_list.setMaximumHeight(110)
        for item in (cached_extractions or []):
            inst = item.get("instrument_name") or item.get("key") or "Instrument"
            src = item.get("source_stem") or "other"
            self.cached_list.addItem(f"{inst}  (from {src})")
        if not cached_extractions:
            self.cached_list.addItem("None cached yet for this song.")
        root.addWidget(self.cached_list)

        hint = QLabel("Clear / Use Raw: toggle 'Dynamic stems' or remove cached folders under cache/stage2/.")
        hint.setStyleSheet("color: #999; font-size: 11px;")
        hint.setWordWrap(True)
        root.addWidget(hint)

        # Action buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.extract_btn = QPushButton("Extract")
        self.extract_btn.setDefault(True)
        self.extract_btn.clicked.connect(self.accept)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.extract_btn)
        btn_row.addWidget(self.cancel_btn)
        root.addLayout(btn_row)

        self.clip_radio.toggled.connect(self._sync_enabled)
        self.file_radio.toggled.connect(self._sync_enabled)

        if initial_name is not None:
            self.name_edit.setText(str(initial_name))
        if initial_stem is not None:
            s_idx = self.source_combo.findData(str(initial_stem))
            if s_idx >= 0:
                self.source_combo.setCurrentIndex(s_idx)
        if initial_start_s is not None or initial_end_s is not None:
            if initial_start_s is not None:
                self.start_spin.setValue(max(0.0, min(float(initial_start_s), self._duration_s)))
            if initial_end_s is not None:
                self.end_spin.setValue(max(0.0, min(float(initial_end_s), self._duration_s)))
            self.clip_radio.setChecked(True)

        self._sync_enabled()

    def _use_playhead(self) -> None:
        self.start_spin.setValue(self._playhead_s)
        self.end_spin.setValue(min(self._duration_s, self._playhead_s + 4.0))

    def _browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select reference instrument audio",
            str(config.INSTRUMENTS_DIR),
            config.AUDIO_FILTER,
        )
        if path:
            self._local_path = path
            p = Path(path)
            existing = self.clip_combo.findData(path)
            if existing < 0:
                self.clip_combo.addItem(p.name, path)
                self.clip_combo.setCurrentIndex(self.clip_combo.count() - 1)
            else:
                self.clip_combo.setCurrentIndex(existing)
            self.file_radio.setChecked(True)

    def _sync_enabled(self) -> None:
        use_clip = self.clip_radio.isChecked()
        self.start_spin.setEnabled(use_clip)
        self.end_spin.setEnabled(use_clip)
        self.playhead_btn.setEnabled(use_clip)
        self.clip_combo.setEnabled(not use_clip)
        self.browse_btn.setEnabled(not use_clip)
        self.extract_btn.setEnabled(self._ready)
        if not self._ready:
            self.extract_btn.setToolTip(self._ready_msg)
        else:
            self.extract_btn.setToolTip("Run Stage-2 Banquet extraction (uses cache if already extracted).")

    def values(self) -> dict:
        """Return user selections from the dialog."""
        use_clip = self.clip_radio.isChecked()
        query_path = "" if use_clip else str(self.clip_combo.currentData() or self._local_path or "")
        return {
            "instrument_name": self.name_edit.text().strip() or "Instrument",
            "source_stem": str(self.source_combo.currentData() or "other"),
            "use_clip": use_clip,
            "start_s": float(self.start_spin.value()),
            "end_s": float(self.end_spin.value()),
            "query_path": query_path,
        }
