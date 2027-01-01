"""Qt dialog for PaSST OpenMIC instrument detection & decoupled Banquet extraction."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import config
import stage2
import sub_instruments
import tagger

_DIALOG_STYLE = """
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
QLineEdit, QSpinBox, QDoubleSpinBox {
    background-color: #22262f;
    color: #e6e8ec;
    border: 1px solid #353b48;
    border-radius: 4px;
    padding: 4px 6px;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #5b8ad6;
}
QPushButton {
    background-color: #22262f;
    color: #e6e8ec;
    border: 1px solid #353b48;
    border-radius: 4px;
    padding: 4px 10px;
}
QPushButton:hover {
    border-color: #5b677d;
}
QPushButton:disabled, QCheckBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {
    color: #6b7280;
}
QPushButton:disabled {
    background-color: #1b1e24;
}
QProgressBar {
    background-color: #1b1e24;
    border: 1px solid #353b48;
    border-radius: 4px;
    text-align: center;
    color: #dce0e6;
    height: 16px;
}
QProgressBar::chunk {
    background-color: #3a8f6f;
    border-radius: 3px;
}
QScrollArea {
    background-color: #12141a;
    border: 1px solid #2c313d;
    border-radius: 6px;
}
"""


def _fmt_sec(sec: float) -> str:
    total = max(0, int(round(float(sec))))
    mm, ss = divmod(total, 60)
    return f"{mm}:{ss:02d}"


def _fmt_spans(spans: Sequence[tuple[float, float]], limit: int = 4) -> str:
    if not spans:
        return "full stem"
    parts = [f"{_fmt_sec(a)}-{_fmt_sec(b)}" for a, b in spans[:limit]]
    text = ", ".join(parts)
    if len(spans) > limit:
        text += f" (+{len(spans) - limit} more)"
    return text


class DetectInstrumentsDialog(QDialog):
    """Detect instruments in a stem via PaSST OpenMIC and decouple selected ones with Banquet."""

    def __init__(
        self,
        *,
        sha: str,
        model_name: str,
        source_stem: str,
        source_label: str,
        source_stereo: np.ndarray,
        sr: int,
        all_stems: Sequence[str],
        base_mode: str = "raw",
        input_path: Path | None = None,
        cached_result: tagger.TagResult | None = None,
        on_listen: Callable[[str, float], None] | None = None,
        on_send_to_banquet: Callable[[dict], None] | None = None,
        auto_start: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"Detect Instruments — {source_label}")
        self.resize(680, 560)
        self.setStyleSheet(_DIALOG_STYLE)

        self._sha = str(sha)
        self._model_name = str(model_name)
        self._source_stem = str(source_stem)
        self._source_label = str(source_label)
        self._source_stereo = source_stereo
        self._sr = int(sr)
        self._all_stems = list(all_stems)
        self._base_mode = str(base_mode or "raw")
        self._input_path = Path(input_path) if input_path is not None else None
        self._on_listen = on_listen
        self._on_send_to_banquet = on_send_to_banquet

        self._tagger_ready, self._tagger_msg = tagger.check_tagger_ready()
        self._banquet_ready, self._banquet_msg = stage2.check_banquet_ready()
        self._default_donors = list(
            sub_instruments.default_donor_stems(self._all_stems, self._source_stem)
        )

        self._result: tagger.TagResult | None = None
        self._job: tagger.TaggerJob | None = None
        self._rows: list[dict] = []
        self._action: str = "none"
        self._manual_item: dict | None = None

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(100)
        self._poll_timer.timeout.connect(self._poll_job)

        self._build_ui(cached_result)
        if cached_result is not None:
            self.populate_result(cached_result, from_cache=True)
        elif auto_start and self._tagger_ready:
            self._start_detection()

    def _build_ui(self, cached_result: tagger.TagResult | None) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # 1. Header & readiness banner
        title = QLabel(f"Detect Instruments — {self._source_label} ({self._source_stem})")
        title_font = QFont()
        title_font.setPointSize(12)
        title_font.setBold(True)
        title.setFont(title_font)
        title.setStyleSheet("color: #f0f4fa;")
        root.addWidget(title)

        self.readiness_banner = QLabel()
        self.readiness_banner.setWordWrap(True)
        if self._tagger_ready and self._banquet_ready:
            self.readiness_banner.setText(
                f"Tagger: {self._tagger_msg}  |  Banquet: {self._banquet_msg}"
            )
            self.readiness_banner.setStyleSheet(
                "padding: 6px; border-radius: 4px; background: #163022; color: #9be8b5; font-size: 11px;"
            )
        else:
            self.readiness_banner.setText(
                f"Tagger: {self._tagger_msg}\nBanquet: {self._banquet_msg}"
            )
            self.readiness_banner.setStyleSheet(
                "padding: 6px; border-radius: 4px; background: #332616; color: #f2c98a; font-size: 11px;"
            )
        root.addWidget(self.readiness_banner)

        self.cache_status = QLabel("No cached detection results for this stem yet.")
        self.cache_status.setStyleSheet("color: #9aa5b8; font-size: 11px;")
        root.addWidget(self.cache_status)

        # 2. Detection controls row
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)

        ctrl_row.addWidget(QLabel("Threshold:"))
        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(0.05, 0.95)
        self.threshold_spin.setSingleStep(0.05)
        self.threshold_spin.setDecimals(2)
        self.threshold_spin.setValue(
            float(cached_result.threshold)
            if cached_result is not None
            else float(config.TAGGER_DEFAULT_THRESHOLD)
        )
        ctrl_row.addWidget(self.threshold_spin)

        ctrl_row.addWidget(QLabel("Min windows:"))
        self.min_windows_spin = QSpinBox()
        self.min_windows_spin.setRange(1, 20)
        self.min_windows_spin.setValue(
            int(cached_result.min_windows)
            if cached_result is not None
            else int(config.TAGGER_DEFAULT_MIN_WINDOWS)
        )
        ctrl_row.addWidget(self.min_windows_spin)

        ctrl_row.addWidget(QLabel("Hop:"))
        self.hop_spin = QDoubleSpinBox()
        self.hop_spin.setRange(1.0, 10.0)
        self.hop_spin.setSingleStep(1.0)
        self.hop_spin.setDecimals(1)
        self.hop_spin.setSuffix(" s")
        self.hop_spin.setValue(
            float(cached_result.hop_s)
            if cached_result is not None
            else float(config.TAGGER_DEFAULT_HOP_S)
        )
        ctrl_row.addWidget(self.hop_spin)

        ctrl_row.addStretch(1)

        self.detect_btn = QPushButton("Re-detect" if cached_result is not None else "Detect Instruments")
        self.detect_btn.setEnabled(self._tagger_ready)
        self.detect_btn.clicked.connect(self._start_detection)
        ctrl_row.addWidget(self.detect_btn)

        self.cancel_detect_btn = QPushButton("Cancel")
        self.cancel_detect_btn.setVisible(False)
        self.cancel_detect_btn.clicked.connect(self._cancel_detection)
        ctrl_row.addWidget(self.cancel_detect_btn)

        root.addLayout(ctrl_row)

        prog_row = QHBoxLayout()
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.progress_label = QLabel("Ready.")
        self.progress_label.setStyleSheet("color: #9aa5b8; font-size: 11px;")
        prog_row.addWidget(self.progress_bar, 1)
        prog_row.addWidget(self.progress_label)
        root.addLayout(prog_row)

        # 3. Detected instruments list
        list_header = QLabel("<b>Detected Instruments</b>")
        list_header.setStyleSheet("color: #e6e8ec;")
        root.addWidget(list_header)

        self._scroll_area = QScrollArea()
        self._scroll_area.setWidgetResizable(True)
        self._rows_container = QWidget()
        self._rows_container.setStyleSheet("background-color: transparent;")
        self._rows_layout = QVBoxLayout(self._rows_container)
        self._rows_layout.setContentsMargins(8, 8, 8, 8)
        self._rows_layout.setSpacing(6)
        self._rows_layout.addStretch(1)
        self._scroll_area.setWidget(self._rows_container)
        root.addWidget(self._scroll_area, 1)

        self.below_label = QLabel("")
        self.below_label.setWordWrap(True)
        self.below_label.setStyleSheet("color: #8a94a6; font-size: 11px;")
        self.below_label.setVisible(False)
        root.addWidget(self.below_label)

        # 4. Decoupling options box
        donor_labels = ", ".join(config.stem_label(s) for s in self._default_donors)
        self.crossbox_check = QCheckBox(
            f"Pull bleed from related stems too (cross-box: {donor_labels})"
        )
        if len(self._default_donors) > 1:
            self.crossbox_check.setChecked(True)
        else:
            self.crossbox_check.setChecked(False)
            self.crossbox_check.setEnabled(False)
        root.addWidget(self.crossbox_check)

        self.gate_spans_check = QCheckBox(
            "Gate each decoupled stem to its active spans (less noise & faster CPU)"
        )
        self.gate_spans_check.setChecked(True)
        root.addWidget(self.gate_spans_check)

        note = QLabel(
            "Uses a matching clean reference clip from your Instruments library when available; "
            "otherwise falls back to the strongest detected clip from this stem (which may contain "
            "other instruments). Extracted stems are decoupled additively and cached."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #999; font-size: 11px;")
        root.addWidget(note)

        # 5. Action buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.decouple_btn = QPushButton("Decouple Selected with Banquet")
        self.decouple_btn.setDefault(True)
        self.decouple_btn.setEnabled(False)
        self.decouple_btn.setStyleSheet(
            "QPushButton { background-color: #1f3d32; border: 1px solid #3f8a6e; "
            "color: #e8fff5; font-weight: bold; padding: 5px 14px; } "
            "QPushButton:hover { background-color: #274d3f; border-color: #5cb592; } "
            "QPushButton:disabled { background-color: #1b1e24; border: 1px solid #353b48; "
            "color: #6b7280; font-weight: normal; }"
        )
        self.decouple_btn.clicked.connect(self._on_decouple_clicked)

        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.reject)

        btn_row.addWidget(self.decouple_btn)
        btn_row.addWidget(self.close_btn)
        root.addLayout(btn_row)

    def _clear_rows(self) -> None:
        self._rows.clear()
        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _start_detection(self) -> None:
        if self._job is not None:
            return
        if not self._tagger_ready:
            self.progress_label.setText(self._tagger_msg)
            return

        self.detect_btn.setEnabled(False)
        self.threshold_spin.setEnabled(False)
        self.min_windows_spin.setEnabled(False)
        self.hop_spin.setEnabled(False)
        self.cancel_detect_btn.setVisible(True)
        self.cancel_detect_btn.setEnabled(True)
        self.progress_bar.setValue(0)
        self.progress_label.setText("Starting tagger...")

        job = tagger.TaggerJob(
            sha=self._sha,
            model_name=self._model_name,
            source_stem=self._source_stem,
            input_path=self._input_path,
            stereo=self._source_stereo,
            sr=self._sr,
            threshold=float(self.threshold_spin.value()),
            hop_s=float(self.hop_spin.value()),
            min_windows=int(self.min_windows_spin.value()),
            base_mode=self._base_mode,
        )
        try:
            job.start()
        except Exception as exc:
            self.progress_label.setText(f"Could not start tagger: {exc}")
            self._restore_detect_controls()
            return

        self._job = job
        self._sync_decouple_enabled()
        self._poll_timer.start()

    def _cancel_detection(self) -> None:
        self._poll_timer.stop()
        job = self._job
        self._job = None
        if job is not None:
            job.cancel()
        self.progress_bar.setValue(0)
        self.progress_label.setText("Detection cancelled.")
        self._restore_detect_controls()

    def _restore_detect_controls(self) -> None:
        self.detect_btn.setEnabled(self._tagger_ready)
        self.threshold_spin.setEnabled(True)
        self.min_windows_spin.setEnabled(True)
        self.hop_spin.setEnabled(True)
        self.cancel_detect_btn.setVisible(False)
        self._sync_decouple_enabled()

    def _poll_job(self) -> None:
        job = self._job
        if job is None:
            self._poll_timer.stop()
            return
        status = job.poll()
        if status is None:
            self.progress_bar.setValue(int(min(max(job.fraction(), 0.0), 1.0) * 1000))
            self.progress_label.setText(job.progress_text())
            return

        self._poll_timer.stop()
        self._job = None
        kind, payload = status
        self._restore_detect_controls()
        if kind == "done":
            self.progress_bar.setValue(1000)
            self.progress_label.setText("Detection complete.")
            self.populate_result(payload, from_cache=False)
        elif kind == "cancelled":
            self.progress_bar.setValue(0)
            self.progress_label.setText("Detection cancelled.")
        else:
            self.progress_bar.setValue(0)
            first = str(payload).strip().splitlines()[-1] if str(payload).strip() else "unknown error"
            self.progress_label.setText(f"Detection failed: {first}")

    def populate_result(self, result: tagger.TagResult, *, from_cache: bool = False) -> None:
        """Populate detected and sparse rows from a TagResult."""
        self._clear_rows()
        self._result = result
        self.detect_btn.setText("Re-detect")

        origin = "Loaded from cache" if from_cache else "Fresh detection"
        self.cache_status.setText(
            f"{origin}  ·  {result.windows_analyzed}/{result.windows_total} windows analyzed "
            f"in {result.elapsed_s:.1f}s  ·  threshold {result.threshold:.2f}, hop {result.hop_s:.1f}s"
        )
        self.progress_bar.setValue(1000)

        items = list(result.detected) + list(result.sparse)
        if not items:
            empty = QLabel("No instruments met the detection threshold in this stem.")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #9aa5b8; padding: 20px;")
            self._rows_layout.addWidget(empty)
            self._rows_layout.addStretch(1)
        else:
            for item in items:
                self._add_instrument_row(item, result.windows_analyzed or result.windows_total)
            self._rows_layout.addStretch(1)

        if result.below_threshold:
            top = result.below_threshold[:6]
            summary = ", ".join(f"{name} {peak:.2f}" for name, peak, _mean in top)
            self.below_label.setText(f"Below threshold: {summary}")
            self.below_label.setVisible(True)
        else:
            self.below_label.setVisible(False)

        self._sync_decouple_enabled()

    def _add_instrument_row(self, item: tagger.DetectedInstrument, win_denom: int) -> None:
        is_sparse = bool(item.is_sparse)
        clip_start_s, clip_end_s = tagger.extract_best_query_clip(
            self._source_stereo, self._sr, item.best_window
        )

        row_widget = QWidget()
        row_widget.setObjectName("inst_row")
        border_col = "#2a2f3a" if is_sparse else "#334252"
        bg_col = "#181b21" if is_sparse else "#1c2028"
        row_widget.setStyleSheet(
            f"QWidget#inst_row {{ background-color: {bg_col}; border: 1px solid {border_col}; border-radius: 5px; }}"
        )
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(8, 6, 8, 6)
        row_layout.setSpacing(8)

        chk = QCheckBox()
        chk.setChecked(not is_sparse)
        chk.toggled.connect(self._sync_decouple_enabled)
        row_layout.addWidget(chk)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)

        display_name = tagger.display_instrument_name(item.instrument)
        clean_ref = stage2.find_reference_clip(display_name, item.instrument)

        name_line = QHBoxLayout()
        name_line.setSpacing(6)
        name_edit = QLineEdit(display_name)
        name_line.addWidget(name_edit, 1)
        if is_sparse:
            sparse_lbl = QLabel("[Sparse]")
            sparse_lbl.setStyleSheet("color: #8a94a6; font-size: 10px; font-weight: bold;")
            name_line.addWidget(sparse_lbl)
        text_col.addLayout(name_line)

        denom = max(1, int(win_denom))
        spans_text = _fmt_spans(item.spans)
        metrics_lbl = QLabel(
            f"peak {item.peak:.2f} | mean {item.mean:.2f} | {item.windows}/{denom} win  ·  {spans_text}"
        )
        metrics_lbl.setStyleSheet("color: #8f9bb0; font-size: 10px;" if is_sparse else "color: #9fb0c7; font-size: 10px;")
        text_col.addWidget(metrics_lbl)

        query_lbl = QLabel()
        if clean_ref is not None:
            query_lbl.setText(f"Query: Clean ref ({clean_ref.name})")
            query_lbl.setStyleSheet("color: #8ad6a6; font-size: 10px;")
        else:
            query_lbl.setText(f"Query: Mixed stem clip ({_fmt_sec(clip_start_s)}-{_fmt_sec(clip_end_s)})")
            query_lbl.setStyleSheet("color: #c7a77a; font-size: 10px;")
        text_col.addWidget(query_lbl)
        row_layout.addLayout(text_col, 1)

        listen_btn = QPushButton("Listen")
        listen_btn.setFixedWidth(64)
        listen_btn.setEnabled(self._on_listen is not None)
        listen_btn.clicked.connect(
            lambda _checked=False, ts=clip_start_s: self._on_listen_clicked(ts)
        )
        row_layout.addWidget(listen_btn)

        ref_btn = QPushButton("Ref...")
        ref_btn.setFixedWidth(56)
        ref_btn.setToolTip(
            "Pick a clean solo reference audio file for Banquet (recommended over mixed stem clip)"
        )
        row_layout.addWidget(ref_btn)

        banquet_btn = QPushButton("Banquet...")
        banquet_btn.setFixedWidth(84)
        row_entry = {
            "item": item,
            "check": chk,
            "name_edit": name_edit,
            "listen_btn": listen_btn,
            "ref_btn": ref_btn,
            "query_label": query_lbl,
            "query_path": str(clean_ref) if clean_ref is not None else "",
            "banquet_btn": banquet_btn,
            "clip_start_s": float(clip_start_s),
            "clip_end_s": float(clip_end_s),
        }
        ref_btn.clicked.connect(
            lambda _checked=False, entry=row_entry: self._on_pick_ref_clicked(entry)
        )
        banquet_btn.clicked.connect(
            lambda _checked=False, entry=row_entry: self._on_manual_banquet_clicked(entry)
        )
        row_layout.addWidget(banquet_btn)

        self._rows_layout.addWidget(row_widget)
        self._rows.append(row_entry)

    def _on_pick_ref_clicked(self, entry: dict) -> None:
        start_dir = str(config.INSTRUMENTS_DIR)
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Clean Reference Clip",
            start_dir,
            config.AUDIO_FILTER,
        )
        if not path:
            return
        entry["query_path"] = str(path)
        entry["query_label"].setText(f"Query: Clean ref ({Path(path).name})")
        entry["query_label"].setStyleSheet("color: #8ad6a6; font-size: 10px;")

    def _on_listen_clicked(self, clip_start_s: float) -> None:
        if self._on_listen is not None:
            self._on_listen(self._source_stem, float(clip_start_s))

    def _on_manual_banquet_clicked(self, entry: dict) -> None:
        item: tagger.DetectedInstrument = entry["item"]
        inst_name = entry["name_edit"].text().strip() or tagger.display_instrument_name(item.instrument)
        manual_item = {
            "action": "manual_banquet",
            "instrument_name": inst_name,
            "source_stem": self._source_stem,
            "start_s": float(entry["clip_start_s"]),
            "end_s": float(entry["clip_end_s"]),
        }
        self._manual_item = manual_item
        self._action = "manual_banquet"
        if self._on_send_to_banquet is not None:
            self._on_send_to_banquet(dict(manual_item))
        self.accept()

    def _on_decouple_clicked(self) -> None:
        self._action = "decouple"
        self.accept()

    def _sync_decouple_enabled(self) -> None:
        has_checked = any(row["check"].isChecked() for row in self._rows)
        running = self._job is not None
        self.decouple_btn.setEnabled(has_checked and self._banquet_ready and not running)

    def values(self) -> dict:
        """Return dialog selections and action payload."""
        selected: list[dict] = []
        for row in self._rows:
            if not row["check"].isChecked():
                continue
            item: tagger.DetectedInstrument = row["item"]
            inst_name = row["name_edit"].text().strip() or tagger.display_instrument_name(item.instrument)
            selected.append(
                {
                    "instrument_raw": item.instrument,
                    "instrument_name": inst_name,
                    "spans": list(item.spans),
                    "best_window": item.best_window,
                    "clip_start_s": float(row["clip_start_s"]),
                    "clip_end_s": float(row["clip_end_s"]),
                    "query_path": str(row.get("query_path") or ""),
                }
            )
        use_crossbox = bool(self.crossbox_check.isChecked() and len(self._default_donors) > 1)
        donor_stems = list(self._default_donors) if use_crossbox else [self._source_stem]
        return {
            "action": self._action,
            "result": self._result,
            "selected": selected,
            "crossbox": use_crossbox,
            "donor_stems": donor_stems,
            "gate_spans": bool(self.gate_spans_check.isChecked()),
            "manual_item": dict(self._manual_item) if self._manual_item is not None else None,
        }

    def _cleanup(self) -> None:
        self._poll_timer.stop()
        job = self._job
        self._job = None
        if job is not None:
            job.cancel()

    def accept(self) -> None:
        self._cleanup()
        super().accept()

    def reject(self) -> None:
        self._action = "none"
        self._cleanup()
        super().reject()

    def closeEvent(self, event) -> None:
        self._cleanup()
        super().closeEvent(event)
