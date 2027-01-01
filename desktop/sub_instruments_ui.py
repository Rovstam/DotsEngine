"""Qt dialog, audio preview player, and background workers for Sub-Instrument Discovery."""
from __future__ import annotations

import hashlib
import logging
import threading
import traceback
from collections.abc import Callable, Sequence

import numpy as np
from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import config
import stage2
import sub_instruments

log = logging.getLogger("dotsengine.sub_instruments_ui")

_DIALOG_STYLE = """
QDialog {
    background-color: #16181d;
    color: #e6e8ec;
}
QLabel {
    color: #cfd4dc;
}
QCheckBox, QRadioButton {
    color: #dce0e6;
    spacing: 6px;
}
QLineEdit {
    background-color: #22262f;
    color: #e6e8ec;
    border: 1px solid #353b48;
    border-radius: 4px;
    padding: 4px 6px;
}
QLineEdit:focus {
    border-color: #5b8ad6;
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
QPushButton:disabled, QComboBox:disabled, QCheckBox:disabled, QRadioButton:disabled {
    color: #6b7280;
}
QPushButton:disabled, QComboBox:disabled {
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
    background-color: #3a6ea5;
    border-radius: 3px;
}
QScrollArea {
    background-color: #12141a;
    border: 1px solid #2c313d;
    border-radius: 6px;
}
"""


def _coerce_preview_stereo(stereo: np.ndarray, sr: int) -> np.ndarray:
    arr = np.asarray(stereo, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=1)
    elif arr.ndim == 2:
        if arr.shape[1] == 1:
            arr = np.repeat(arr, 2, axis=1)
        elif arr.shape[1] > 2:
            arr = arr[:, :2]
    else:
        return np.zeros((0, 2), dtype=np.float32)
    out = np.ascontiguousarray(np.clip(arr, -1.0, 1.0), dtype=np.float32)
    # Apply a subtle 10 ms fade-in / fade-out to avoid click artifacts.
    fade = min(int(round(max(1, sr) * 0.01)), out.shape[0] // 4)
    if fade > 1:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)[:, None]
        out[:fade] *= ramp
        out[-fade:] *= ramp[::-1]
    return out


class PreviewAudioPlayer(QObject):
    """Lightweight non-blocking stereo preview player backed by sounddevice."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock = threading.Lock()
        self._stream = None
        self._backend_held = False
        self._sd_mod = None
        self._buffer: np.ndarray | None = None
        self._pos = 0
        self._finished = False
        self._playing = False
        self._on_finished: Callable[[], None] | None = None

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(50)
        self._poll_timer.timeout.connect(self._check_finished)

    def is_playing(self) -> bool:
        return self._playing

    def play(
        self,
        stereo: np.ndarray,
        sr: int,
        on_finished: Callable[[], None] | None = None,
    ) -> bool:
        """Start playing a short stereo clip; returns False if audio device unavailable."""
        self.stop()
        rate = int(sr)
        if rate <= 0:
            return False
        clip = _coerce_preview_stereo(stereo, rate)
        if clip.shape[0] == 0:
            return False

        try:
            import sounddevice as sd
        except Exception as exc:
            log.warning("sounddevice unavailable for preview playback: %s", exc)
            return False

        import player

        player.acquire_audio_backend(sd)
        self._backend_held = True
        self._sd_mod = sd

        with self._lock:
            self._buffer = clip
            self._pos = 0
            self._finished = False

        def _callback(outdata, frames, _time_info, _status):
            with self._lock:
                buf = self._buffer
                if buf is None or self._finished:
                    outdata.fill(0.0)
                    return
                end = min(self._pos + frames, buf.shape[0])
                n = end - self._pos
                if n > 0:
                    outdata[:n] = buf[self._pos:end]
                if n < frames:
                    outdata[n:] = 0.0
                    self._finished = True
                self._pos = end

        stream = None
        try:
            stream = sd.OutputStream(
                samplerate=rate,
                channels=2,
                dtype="float32",
                callback=_callback,
            )
            stream.start()
        except Exception as exc:
            log.warning("could not open preview audio stream: %s", exc)
            if stream is not None:
                try:
                    stream.abort()
                except Exception:
                    pass
                try:
                    stream.close()
                except Exception:
                    pass
            player.release_audio_backend(sd)
            self._backend_held = False
            self._sd_mod = None
            with self._lock:
                self._buffer = None
                self._pos = 0
                self._finished = False
            return False

        self._stream = stream
        self._playing = True
        self._on_finished = on_finished
        self._poll_timer.start()
        return True

    def stop(self) -> None:
        """Stop and close any active preview stream without raising."""
        self._poll_timer.stop()
        cb = self._on_finished
        self._on_finished = None
        stream = self._stream
        self._stream = None
        self._playing = False
        with self._lock:
            self._buffer = None
            self._pos = 0
            self._finished = True
        if stream is not None:
            try:
                stream.abort()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
        if self._backend_held:
            self._backend_held = False
            sd_mod = self._sd_mod
            self._sd_mod = None
            import player

            player.release_audio_backend(sd_mod)
        # Note: intentionally do not invoke cb on explicit stop().
        del cb

    def _check_finished(self) -> None:
        with self._lock:
            done = self._finished
        if not done:
            return
        cb = self._on_finished
        self.stop()
        if cb is not None:
            cb()


class SubInstrumentDiscoveryThread(QThread):
    """Runs pure-NumPy NMF sub-instrument discovery off the UI thread."""

    progress = Signal(float, str)
    result = Signal(object)

    def __init__(
        self,
        stereo: np.ndarray,
        sr: int,
        source_stem: str,
        max_components: int = 4,
        parent=None,
    ):
        super().__init__(parent)
        self.stereo = stereo
        self.sr = int(sr)
        self.source_stem = str(source_stem)
        self.max_components = int(max_components)
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    def run(self) -> None:
        try:
            discovery = sub_instruments.discover_sub_instruments(
                self.stereo,
                self.sr,
                self.source_stem,
                max_components=self.max_components,
                on_progress=lambda frac, stage: self.progress.emit(float(frac), str(stage)),
                cancel_check=self._cancelled.is_set,
            )
            if self._cancelled.is_set():
                self.result.emit(("cancelled", None))
                return
            self.result.emit(("ok", discovery))
        except sub_instruments.SubInstrumentCancelled:
            self.result.emit(("cancelled", None))
        except Exception as exc:
            log.error("sub-instrument discovery failed:\n%s", traceback.format_exc())
            self.result.emit(("error", str(exc)))


class CrossBoxNmfThread(QThread):
    """Runs cross-box NMF isolation and saves each result atomically to Stage-2 cache."""

    progress = Signal(float, str)
    result = Signal(object)

    def __init__(
        self,
        *,
        sha: str,
        model_name: str,
        discovery: sub_instruments.DiscoveryResult,
        stem_stereos: dict[str, np.ndarray],
        selected: list[tuple[int, str]],
        donor_stems: list[str],
        base_mode: str = "raw",
        parent=None,
    ):
        super().__init__(parent)
        self.sha = str(sha)
        self.model_name = str(model_name)
        self.discovery = discovery
        self.stem_stereos = dict(stem_stereos)
        self.selected = [(int(idx), str(name)) for idx, name in selected]
        self.donor_stems = [str(d) for d in donor_stems]
        self.base_mode = str(base_mode)
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    def run(self) -> None:
        try:
            results = sub_instruments.isolate_cross_box_nmf(
                self.discovery,
                self.stem_stereos,
                self.selected,
                self.donor_stems,
                on_progress=lambda frac, stage: self.progress.emit(float(frac) * 0.85, str(stage)),
                cancel_check=self._cancelled.is_set,
            )
            if self._cancelled.is_set():
                self.result.emit(("cancelled", None))
                return

            keys: list[str] = []
            total = max(1, len(results))
            for i, ((cand_idx, _inst_name), res) in enumerate(zip(self.selected, results)):
                if self._cancelled.is_set():
                    self.result.emit(("cancelled", None))
                    return
                self.progress.emit(
                    0.85 + 0.15 * (i / total),
                    f"Saving {res.instrument_name} to cache...",
                )
                query_sha = hashlib.sha256(self.discovery.W[:, cand_idx].tobytes()).hexdigest()
                key = stage2.save_crossbox_extraction(
                    self.sha,
                    self.model_name,
                    res,
                    query_path="",
                    query_sha=query_sha,
                    base_mode=self.base_mode,
                    replace_existing=True,
                )
                keys.append(key)

            self.progress.emit(1.0, "Done")
            self.result.emit(("ok", (keys, results, list(self.donor_stems), self.base_mode)))
        except sub_instruments.SubInstrumentCancelled:
            self.result.emit(("cancelled", None))
        except Exception as exc:
            log.error("cross-box NMF isolation failed:\n%s", traceback.format_exc())
            self.result.emit(("error", str(exc)))


class ScanSubInstrumentsDialog(QDialog):
    """Right-click dialog to discover, preview, rename, and extract sub-instruments."""

    def __init__(
        self,
        *,
        source_stem: str,
        source_label: str,
        source_stereo: np.ndarray,
        sr: int,
        all_stems: Sequence[str],
        on_preview_start: Callable[[], None] | None = None,
        auto_start: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"Scan Sub-Instruments — {source_label}")
        self.resize(580, 580)
        self.setStyleSheet(_DIALOG_STYLE)

        self._source_stem = str(source_stem)
        self._source_label = str(source_label)
        self._source_stereo = source_stereo
        self._sr = int(sr)
        self._all_stems = list(all_stems)
        self._on_preview_start = on_preview_start

        self._discovery: sub_instruments.DiscoveryResult | None = None
        self._discovery_worker: SubInstrumentDiscoveryThread | None = None
        self._player = PreviewAudioPlayer(self)
        self._active_preview_btn: QPushButton | None = None
        self._candidate_rows: list[dict] = []
        self._donor_checks: dict[str, QCheckBox] = {}
        self._banquet_ready, self._banquet_msg = stage2.check_banquet_ready()

        self._build_ui()
        if auto_start:
            self._start_discovery()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # Header
        title = QLabel(f"Scan Sub-Instruments — {self._source_label}")
        title_font = QFont()
        title_font.setPointSize(12)
        title_font.setBold(True)
        title.setFont(title_font)
        title.setStyleSheet("color: #f0f4fa;")
        root.addWidget(title)

        subtitle = QLabel(
            "Automatically discovers distinct timbres using NMF, previews 3-second snippets, "
            "and pulls matching bleed out of donor boxes."
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color: #9aa5b8; font-size: 11px;")
        root.addWidget(subtitle)

        # Scan controls row
        ctrl_row = QHBoxLayout()
        ctrl_row.addWidget(QLabel("Max components:"))
        self.max_comp_combo = QComboBox()
        for k in (2, 3, 4):
            self.max_comp_combo.addItem(str(k), k)
        self.max_comp_combo.setCurrentIndex(2)  # default 4
        ctrl_row.addWidget(self.max_comp_combo)

        self.rescan_btn = QPushButton("Re-scan")
        self.rescan_btn.clicked.connect(self._start_discovery)
        ctrl_row.addWidget(self.rescan_btn)

        self.scan_bar = QProgressBar()
        self.scan_bar.setRange(0, 1000)
        self.scan_bar.setValue(0)
        ctrl_row.addWidget(self.scan_bar, 1)
        root.addLayout(ctrl_row)

        self.scan_status = QLabel("Ready to scan.")
        self.scan_status.setStyleSheet("color: #9aa5b8; font-size: 11px;")
        root.addWidget(self.scan_status)

        # Step 1: Discovered Sub-Instruments
        step1_label = QLabel("<b>1. Discovered Sub-Instruments</b>")
        step1_label.setStyleSheet("color: #e6e8ec; margin-top: 2px;")
        root.addWidget(step1_label)

        self._scroll_area = QScrollArea()
        self._scroll_area.setWidgetResizable(True)
        self._candidates_container = QWidget()
        self._candidates_container.setStyleSheet("background-color: transparent;")
        self._candidates_layout = QVBoxLayout(self._candidates_container)
        self._candidates_layout.setContentsMargins(8, 8, 8, 8)
        self._candidates_layout.setSpacing(6)
        self._candidates_layout.addStretch(1)
        self._scroll_area.setWidget(self._candidates_container)
        root.addWidget(self._scroll_area, 1)

        # Step 2: Cross-Box Isolation (Donor Boxes)
        step2_label = QLabel("<b>2. Pull matching bleed from donor boxes (100% additive):</b>")
        step2_label.setStyleSheet("color: #e6e8ec; margin-top: 2px;")
        root.addWidget(step2_label)

        donor_grid = QGridLayout()
        donor_grid.setHorizontalSpacing(14)
        donor_grid.setVerticalSpacing(4)
        default_donors = set(sub_instruments.default_donor_stems(self._all_stems, self._source_stem))
        for i, stem in enumerate(self._all_stems):
            row, col = divmod(i, 3)
            label = config.stem_label(stem)
            if stem == self._source_stem:
                chk = QCheckBox(f"{label} (source)")
                chk.setChecked(True)
                chk.setEnabled(False)
            else:
                chk = QCheckBox(label)
                chk.setChecked(stem in default_donors)
            self._donor_checks[stem] = chk
            donor_grid.addWidget(chk, row, col)
        root.addLayout(donor_grid)

        # Extraction Mode
        mode_label = QLabel("<b>Extraction Mode</b>")
        mode_label.setStyleSheet("color: #e6e8ec; margin-top: 2px;")
        root.addWidget(mode_label)

        self._mode_group = QButtonGroup(self)
        self.nmf_radio = QRadioButton(
            "Fast Built-In CPU Mode (NMF + Cross-Box Wiener, ~4–8s, zero installs)"
        )
        self.banquet_radio = QRadioButton(
            "Neural Banquet Mode (auto-uses 3s snippet as query, ~1–2 min CPU)"
        )
        self.nmf_radio.setChecked(True)
        self._mode_group.addButton(self.nmf_radio)
        self._mode_group.addButton(self.banquet_radio)
        root.addWidget(self.nmf_radio)
        root.addWidget(self.banquet_radio)

        if not self._banquet_ready:
            self.banquet_radio.setEnabled(False)
            hint = QLabel(self._banquet_msg)
            hint.setWordWrap(True)
            hint.setStyleSheet("color: #8a94a6; font-size: 10px; margin-left: 20px;")
            root.addWidget(hint)

        # Footer caveat
        caveat = QLabel(
            "Tip: Built-in CPU mode works best when timbres differ in pitch, attack, or timing and caches automatically."
        )
        caveat.setWordWrap(True)
        caveat.setStyleSheet("color: #8a94a6; font-size: 10px; margin-top: 2px;")
        root.addWidget(caveat)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.extract_btn = QPushButton("Extract Selected")
        self.extract_btn.setDefault(True)
        self.extract_btn.setEnabled(False)
        self.extract_btn.setStyleSheet(
            "QPushButton { background-color: #21344a; border: 1px solid #4a78b0; "
            "color: #e8f2ff; font-weight: bold; padding: 5px 14px; } "
            "QPushButton:hover { background-color: #2a425e; border-color: #6b9fd6; } "
            "QPushButton:disabled { background-color: #1b1e24; border: 1px solid #353b48; "
            "color: #6b7280; font-weight: normal; }"
        )
        self.extract_btn.clicked.connect(self.accept)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.extract_btn)
        btn_row.addWidget(self.cancel_btn)
        root.addLayout(btn_row)

    def _clear_candidates_ui(self) -> None:
        self._stop_preview()
        self._candidate_rows.clear()
        while self._candidates_layout.count():
            item = self._candidates_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _start_discovery(self) -> None:
        self._stop_discovery()
        self._clear_candidates_ui()
        self._discovery = None
        self.extract_btn.setEnabled(False)
        self.rescan_btn.setEnabled(False)
        self.max_comp_combo.setEnabled(False)
        self.scan_bar.setValue(0)
        self.scan_status.setText("Analyzing spectrum...")

        max_comp = int(self.max_comp_combo.currentData() or 4)
        worker = SubInstrumentDiscoveryThread(
            self._source_stereo,
            self._sr,
            self._source_stem,
            max_components=max_comp,
            parent=self,
        )
        worker.progress.connect(self._on_discovery_progress)
        worker.result.connect(self._on_discovery_done)
        self._discovery_worker = worker
        worker.start()

    def _stop_discovery(self) -> None:
        worker = self._discovery_worker
        self._discovery_worker = None
        if worker is not None:
            worker.cancel()
            if worker.isRunning():
                worker.wait(10000)

    def _on_discovery_progress(self, fraction: float, stage: str) -> None:
        self.scan_bar.setValue(int(min(max(fraction, 0.0), 1.0) * 1000))
        self.scan_status.setText(stage)

    def _on_discovery_done(self, payload) -> None:
        kind, data = payload
        self._discovery_worker = None
        self.rescan_btn.setEnabled(True)
        self.max_comp_combo.setEnabled(True)
        if kind == "ok":
            self.populate_discovery(data)
        elif kind == "cancelled":
            self.scan_status.setText("Scan cancelled.")
            self.scan_bar.setValue(0)
        else:
            self.scan_status.setText(f"Scan failed: {data}")
            self.scan_bar.setValue(0)

    def populate_discovery(self, discovery: sub_instruments.DiscoveryResult) -> None:
        """Populate candidate rows from a DiscoveryResult (safe to call directly in tests)."""
        self._clear_candidates_ui()
        self._discovery = discovery
        self.scan_bar.setValue(1000)

        if not discovery.candidates:
            self.scan_status.setText("No distinct sub-instruments found (stem appears silent).")
            empty_label = QLabel("No distinct sub-instruments found (stem appears silent).")
            empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_label.setStyleSheet("color: #9aa5b8; padding: 20px;")
            self._candidates_layout.addWidget(empty_label)
            self._candidates_layout.addStretch(1)
            self._sync_extract_enabled()
            return

        count = len(discovery.candidates)
        self.scan_status.setText(
            f"Found {count} sub-instrument{'s' if count != 1 else ''}. Preview, rename, and select which to extract."
        )

        for cand in discovery.candidates:
            row_widget = QWidget()
            row_widget.setStyleSheet(
                "QWidget#cand_row { background-color: #1c2028; border: 1px solid #2d3442; border-radius: 5px; }"
            )
            row_widget.setObjectName("cand_row")
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(8, 6, 8, 6)
            row_layout.setSpacing(8)

            chk = QCheckBox()
            chk.setChecked(bool(cand.default_selected))
            chk.toggled.connect(self._sync_extract_enabled)
            row_layout.addWidget(chk)

            text_col = QVBoxLayout()
            text_col.setSpacing(2)
            name_edit = QLineEdit(cand.suggested_name)
            desc_label = QLabel(cand.description)
            desc_label.setStyleSheet("color: #9aa5b8; font-size: 10px;")
            text_col.addWidget(name_edit)
            text_col.addWidget(desc_label)
            row_layout.addLayout(text_col, 1)

            preview_btn = QPushButton("▶ Preview (3s)")
            preview_btn.setFixedWidth(112)
            preview_btn.clicked.connect(
                lambda _checked=False, c=cand, b=preview_btn: self._toggle_preview(c, b)
            )
            row_layout.addWidget(preview_btn)

            self._candidates_layout.addWidget(row_widget)
            self._candidate_rows.append(
                {
                    "candidate": cand,
                    "check": chk,
                    "name_edit": name_edit,
                    "preview_btn": preview_btn,
                }
            )

        self._candidates_layout.addStretch(1)
        self._sync_extract_enabled()

    def _sync_extract_enabled(self) -> None:
        has_selection = any(row["check"].isChecked() for row in self._candidate_rows)
        self.extract_btn.setEnabled(self._discovery is not None and has_selection)

    def _stop_preview(self) -> None:
        self._player.stop()
        if self._active_preview_btn is not None:
            try:
                self._active_preview_btn.setText("▶ Preview (3s)")
            except RuntimeError:
                pass
            self._active_preview_btn = None

    def _toggle_preview(
        self,
        cand: sub_instruments.SubInstrumentCandidate,
        btn: QPushButton,
    ) -> None:
        if self._active_preview_btn is btn and self._player.is_playing():
            self._stop_preview()
            return
        self._stop_preview()
        if self._on_preview_start is not None:
            self._on_preview_start()

        def _on_done() -> None:
            if self._active_preview_btn is btn:
                try:
                    btn.setText("▶ Preview (3s)")
                except RuntimeError:
                    pass
                self._active_preview_btn = None

        started = self._player.play(cand.preview_stereo, self._sr, on_finished=_on_done)
        if started:
            self._active_preview_btn = btn
            btn.setText("■ Stop")
        else:
            btn.setText("▶ Preview (3s)")
            self.scan_status.setText("Audio preview unavailable on this device.")

    def values(self) -> dict:
        """Return user selections from the dialog."""
        selected: list[tuple[int, str]] = []
        for row in self._candidate_rows:
            if row["check"].isChecked():
                cand = row["candidate"]
                name = row["name_edit"].text().strip() or cand.suggested_name
                selected.append((int(cand.index), name))
        donor_stems = [
            stem for stem, chk in self._donor_checks.items() if chk.isChecked()
        ]
        if self._source_stem not in donor_stems:
            donor_stems.insert(0, self._source_stem)
        return {
            "discovery": self._discovery,
            "selected": selected,
            "donor_stems": donor_stems,
            "mode": "banquet" if self.banquet_radio.isChecked() else "nmf",
        }

    def _cleanup(self) -> None:
        self._stop_preview()
        self._stop_discovery()

    def accept(self) -> None:
        self._cleanup()
        super().accept()

    def reject(self) -> None:
        self._cleanup()
        super().reject()

    def closeEvent(self, event) -> None:
        self._cleanup()
        super().closeEvent(event)
