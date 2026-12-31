"""Floating AI Director dialog and background worker thread (CLI-first + HTTP API)."""
from __future__ import annotations

from collections.abc import Callable
import html
import logging
import threading

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

import config
import llm_director

log = logging.getLogger("dotsengine.llm_ui")

_DIALOG_STYLE = """
QDialog {
    background-color: #16181d;
    color: #e6e8ec;
}
QLabel {
    color: #cfd4dc;
}
QLineEdit {
    background-color: #22262f;
    color: #e6e8ec;
    border: 1px solid #353b48;
    border-radius: 4px;
    padding: 5px 7px;
}
QLineEdit:focus {
    border-color: #5b8ad6;
}
QComboBox, QPushButton {
    background-color: #22262f;
    color: #e6e8ec;
    border: 1px solid #353b48;
    border-radius: 4px;
    padding: 4px 9px;
}
QComboBox:hover, QPushButton:hover {
    border-color: #5b677d;
}
QPushButton:pressed {
    background-color: #2d3340;
}
QPushButton:disabled, QComboBox:disabled {
    background-color: #1b1e24;
    color: #6b7280;
}
QTextEdit {
    background-color: #111318;
    color: #e6e8ec;
    border: 1px solid #2d323e;
    border-radius: 4px;
    padding: 6px;
}
"""

_QUICK_PROMPTS: tuple[tuple[str, str], ...] = (
    (
        "Auto-Choreograph (Cues)",
        "Create a timed visual cue sheet across the song's sections (intro, verse, drop, breakdown) "
        "with contrasting render modes and beat background intensity.",
    ),
    (
        "Cyber Neon",
        "Style all stems for a high-contrast cyber neon show with glow/sparks, chromesthesia neon "
        "palette, and trail echo on leads.",
    ),
    (
        "Calm Ambient",
        "Style all stems for a calm, minimal ambient look with soft washes, slow decay, and clean waves.",
    ),
    (
        "Reset Auto Presets",
        "Apply automatic instrument presets and clear any visual cues.",
    ),
)

_CLI_PROVIDER_BINARIES: dict[str, str] = {
    "opencode": "opencode",
    "junie": "junie",
    "gemini": "gemini",
    "claude": "claude",
    "codex": "codex",
}


class LLMDirectorThread(QThread):
    """Runs an LLM Director request off the UI thread."""

    status = Signal(str)
    result = Signal(object)

    def __init__(
        self,
        user_request: str,
        song_context: dict,
        llm_config: llm_director.LLMConfig,
        valid_stems: list[str],
        parent=None,
    ):
        super().__init__(parent)
        self.user_request = str(user_request)
        self.song_context = dict(song_context or {})
        self.llm_config = llm_config
        self.valid_stems = list(valid_stems)
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    def run(self) -> None:
        try:
            plan = llm_director.run_director_request(
                self.user_request,
                self.song_context,
                self.llm_config,
                valid_stems=self.valid_stems,
                cancel_event=self._cancelled,
                on_status=self.status.emit,
            )
            if self._cancelled.is_set():
                self.result.emit(("cancelled", None))
            else:
                self.result.emit(("ok", plan))
        except llm_director.LLMDirectorCancelled:
            self.result.emit(("cancelled", None))
        except llm_director.LLMDirectorError as exc:
            self.result.emit(("error", str(exc)))
        except Exception as exc:
            log.exception("unexpected error in LLMDirectorThread")
            self.result.emit(("error", str(exc)))


class LLMDirectorDialog(QDialog):
    """Modeless floating AI Director window."""

    plan_ready = Signal(object)
    clear_cues_requested = Signal()
    config_changed = Signal(dict)
    dialog_closed = Signal()

    def __init__(
        self,
        *,
        llm_config: llm_director.LLMConfig,
        context_provider: Callable[[], tuple[dict, list[str]]],
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("AI Director")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.Tool)
        self.setStyleSheet(_DIALOG_STYLE)
        self.resize(520, 560)

        self._context_provider = context_provider
        self._worker: LLMDirectorThread | None = None
        self._detected_clis: dict[str, str | None] = llm_director.detect_available_clis()
        self._initial_timeout_s = float(llm_config.timeout_s or config.LLM_TIMEOUT_S)
        self._block_config_emit = True

        self._build_ui(llm_config)
        self._block_config_emit = False
        self._update_provider_ui()

    def _build_ui(self, llm_config: llm_director.LLMConfig) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # Header
        header = QHBoxLayout()
        title = QLabel("AI Director")
        title.setStyleSheet("font-size: 15px; font-weight: bold; color: #f0f2f5;")
        self._cue_pill = QLabel("Cues: Off")
        self._set_cue_pill_style(active=False)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self._cue_pill)
        root.addLayout(header)

        # Provider / CLI config form
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)

        prov_row = QHBoxLayout()
        prov_row.setSpacing(8)
        self.provider_combo = QComboBox()
        for key, label in config.LLM_PROVIDERS:
            self.provider_combo.addItem(label, key)
        idx = self.provider_combo.findData(llm_config.provider)
        self.provider_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.cli_status_label = QLabel("")
        self.cli_status_label.setMinimumWidth(135)
        prov_row.addWidget(self.provider_combo, 1)
        prov_row.addWidget(self.cli_status_label)
        form.addRow("Provider:", prov_row)

        self.model_edit = QLineEdit(llm_config.model)
        self.model_edit.setPlaceholderText(
            "Optional (e.g. gpt-6-luna, mix.lite, google/gemini-2.5-flash)"
        )
        form.addRow("Model:", self.model_edit)

        self._custom_cmd_label = QLabel("Command:")
        self.custom_cmd_edit = QLineEdit(llm_config.custom_cmd)
        self.custom_cmd_edit.setPlaceholderText(
            "e.g. ollama run qwen2.5:3b  or  my-cli -p {prompt}"
        )
        form.addRow(self._custom_cmd_label, self.custom_cmd_edit)

        self._http_url_label = QLabel("Base URL:")
        self.http_url_edit = QLineEdit(
            llm_config.http_base_url or config.LLM_HTTP_BASE_URL_DEFAULT
        )
        self.http_url_edit.setPlaceholderText("http://localhost:11434/v1")
        form.addRow(self._http_url_label, self.http_url_edit)

        self._http_key_label = QLabel("API Key:")
        self.http_key_edit = QLineEdit(llm_config.http_api_key)
        self.http_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.http_key_edit.setPlaceholderText("Optional (or set DOTSENGINE_LLM_API_KEY)")
        self.http_key_edit.setToolTip(
            "Kept in memory only; set DOTSENGINE_LLM_API_KEY env var to persist."
        )
        form.addRow(self._http_key_label, self.http_key_edit)
        root.addLayout(form)

        # Quick prompt chips (2-row compact grid)
        chips_grid = QGridLayout()
        chips_grid.setContentsMargins(0, 2, 0, 2)
        chips_grid.setHorizontalSpacing(6)
        chips_grid.setVerticalSpacing(6)
        for i, (label, prompt) in enumerate(_QUICK_PROMPTS):
            btn = QPushButton(label)
            btn.setToolTip(prompt)
            btn.clicked.connect(lambda _checked=False, p=prompt: self._on_quick_prompt(p))
            row, col = divmod(i, 2)
            chips_grid.addWidget(btn, row, col)
        clear_cues_btn = QPushButton("Clear Cues")
        clear_cues_btn.setToolTip("Clear any active timed visual cues immediately (no LLM call).")
        clear_cues_btn.clicked.connect(self.clear_cues_requested.emit)
        chips_grid.addWidget(clear_cues_btn, 0, 2, 2, 1)
        root.addLayout(chips_grid)

        # Log / reply view
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText(
            "Responses, applied visual actions, and timed cue summaries appear here.\n"
            "Only compact numerical song metadata (never raw audio) is sent."
        )
        root.addWidget(self.log_view, 1)

        # Live status line
        self.status_label = QLabel("Ready")
        self.status_label.setStyleSheet("color: #8f98a8; font-size: 11px;")
        root.addWidget(self.status_label)

        # Prompt input row
        input_row = QHBoxLayout()
        input_row.setSpacing(6)
        self.prompt_edit = QLineEdit()
        self.prompt_edit.setPlaceholderText(
            "Ask AI Director... (e.g. 'solo the synth, glowing cyan lead, or cue sheet for drop')"
        )
        self.prompt_edit.returnPressed.connect(self._on_prompt_enter)
        self.send_btn = QPushButton("Send")
        self.send_btn.setMinimumWidth(78)
        self.send_btn.clicked.connect(self._on_send_or_cancel)
        input_row.addWidget(self.prompt_edit, 1)
        input_row.addWidget(self.send_btn)
        root.addLayout(input_row)

        # Signals
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        self.model_edit.textChanged.connect(self._emit_config_changed)
        self.custom_cmd_edit.textChanged.connect(self._emit_config_changed)
        self.http_url_edit.textChanged.connect(self._emit_config_changed)

    def _set_cue_pill_style(self, *, active: bool) -> None:
        if active:
            self._cue_pill.setStyleSheet(
                "background-color: #1f3328; color: #8be9a8; border: 1px solid #356647; "
                "border-radius: 10px; padding: 2px 9px; font-size: 11px; font-weight: bold;"
            )
        else:
            self._cue_pill.setStyleSheet(
                "background-color: #22262f; color: #9aa3b2; border: 1px solid #353b48; "
                "border-radius: 10px; padding: 2px 9px; font-size: 11px;"
            )

    def _on_provider_changed(self, _index: int) -> None:
        self._detected_clis = llm_director.detect_available_clis()
        self._update_provider_ui()
        self._emit_config_changed()

    def _update_provider_ui(self) -> None:
        provider = str(self.provider_combo.currentData() or config.LLM_PROVIDER_DEFAULT)
        is_custom = provider == "custom_cli"
        is_http = provider == "http_api"

        self._custom_cmd_label.setVisible(is_custom)
        self.custom_cmd_edit.setVisible(is_custom)
        self._http_url_label.setVisible(is_http)
        self.http_url_edit.setVisible(is_http)
        self._http_key_label.setVisible(is_http)
        self.http_key_edit.setVisible(is_http)

        if provider in _CLI_PROVIDER_BINARIES:
            exe = self._detected_clis.get(_CLI_PROVIDER_BINARIES[provider])
            if exe:
                self.cli_status_label.setText("● Found on PATH")
                self.cli_status_label.setStyleSheet("color: #8be9a8; font-size: 11px;")
                self.cli_status_label.setToolTip(exe)
            else:
                self.cli_status_label.setText("○ Not found on PATH")
                self.cli_status_label.setStyleSheet("color: #f2c98a; font-size: 11px;")
                self.cli_status_label.setToolTip(
                    f"'{_CLI_PROVIDER_BINARIES[provider]}' was not found on PATH."
                )
        elif is_custom:
            self.cli_status_label.setText("● Custom command")
            self.cli_status_label.setStyleSheet("color: #8be9a8; font-size: 11px;")
            self.cli_status_label.setToolTip("Executes your custom CLI template.")
        elif is_http:
            self.cli_status_label.setText("● HTTP API")
            self.cli_status_label.setStyleSheet("color: #8be9a8; font-size: 11px;")
            self.cli_status_label.setToolTip("Calls an OpenAI-compatible /chat/completions endpoint.")
        else:
            self.cli_status_label.setText("")

    def _emit_config_changed(self) -> None:
        if self._block_config_emit:
            return
        cfg = self.current_config()
        # Never persist raw http_api_key to disk.
        self.config_changed.emit(
            {
                "llm_provider": cfg.provider,
                "llm_model": cfg.model,
                "llm_custom_cmd": cfg.custom_cmd,
                "llm_http_base_url": cfg.http_base_url,
            }
        )

    def current_config(self) -> llm_director.LLMConfig:
        provider = str(self.provider_combo.currentData() or config.LLM_PROVIDER_DEFAULT)
        return llm_director.LLMConfig(
            provider=provider,
            model=self.model_edit.text().strip(),
            custom_cmd=self.custom_cmd_edit.text().strip(),
            http_base_url=(
                self.http_url_edit.text().strip() or config.LLM_HTTP_BASE_URL_DEFAULT
            ),
            http_api_key=self.http_key_edit.text().strip(),
            timeout_s=self._initial_timeout_s,
        )

    def set_cue_count(self, count: int, active_label: str = "") -> None:
        n = max(0, int(count))
        if n <= 0:
            self._cue_pill.setText("Cues: Off")
            self._set_cue_pill_style(active=False)
        elif active_label:
            self._cue_pill.setText(f"Cues: {n} active · {active_label}")
            self._set_cue_pill_style(active=True)
        else:
            self._cue_pill.setText(f"Cues: {n} active")
            self._set_cue_pill_style(active=True)

    def _append_html(self, snippet: str) -> None:
        self.log_view.append(snippet)
        cursor = self.log_view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.log_view.setTextCursor(cursor)

    def append_system_note(self, text: str) -> None:
        msg = (text or "").strip()
        if not msg:
            return
        safe = html.escape(msg).replace("\n", "<br>")
        self._append_html(f'<div style="color:#9aa3b2; margin-top:4px;">{safe}</div>')

    def _append_user(self, text: str) -> None:
        safe = html.escape(text).replace("\n", "<br>")
        self._append_html(
            f'<div style="color:#8cb4ff; margin-top:8px;"><b>You:</b> {safe}</div>'
        )

    def _append_director(self, reply: str, warnings: list[str]) -> None:
        if reply:
            safe = html.escape(reply).replace("\n", "<br>")
            self._append_html(
                f'<div style="color:#e6e8ec; margin-top:4px;"><b>AI Director:</b> {safe}</div>'
            )
        for warn in warnings:
            safe_w = html.escape(str(warn))
            self._append_html(
                f'<div style="color:#f2c98a; font-size:11px; margin-left:10px;">⚠ {safe_w}</div>'
            )

    def _append_error(self, text: str) -> None:
        safe = html.escape(text).replace("\n", "<br>")
        self._append_html(
            f'<div style="color:#ff8f8f; margin-top:6px;"><b>Error:</b> {safe}</div>'
        )

    def _is_running(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _set_running_ui(self, running: bool) -> None:
        self.send_btn.setText("Cancel" if running else "Send")
        self.provider_combo.setEnabled(not running)
        self.model_edit.setEnabled(not running)
        self.custom_cmd_edit.setEnabled(not running)
        self.http_url_edit.setEnabled(not running)
        self.http_key_edit.setEnabled(not running)

    def _on_quick_prompt(self, prompt: str) -> None:
        if self._is_running():
            self.prompt_edit.setText(prompt)
            self.status_label.setText("Request in progress — prompt queued in input box.")
            return
        self.send_prompt(prompt)

    def _on_prompt_enter(self) -> None:
        if self._is_running():
            return
        self.send_prompt()

    def _on_send_or_cancel(self) -> None:
        if self._is_running():
            if self._worker is not None:
                self._worker.cancel()
            self.send_btn.setEnabled(False)
            self.status_label.setText("Cancelling...")
            return
        self.send_prompt()

    def send_prompt(self, text: str | None = None) -> None:
        if self._is_running():
            return
        prompt = (self.prompt_edit.text() if text is None else text).strip()
        if not prompt:
            return
        if text is None:
            self.prompt_edit.clear()

        song_context, valid_stems = self._context_provider()
        llm_cfg = self.current_config()

        self._append_user(prompt)
        self.status_label.setText("Sending request...")
        self._set_running_ui(True)

        worker = LLMDirectorThread(
            user_request=prompt,
            song_context=song_context,
            llm_config=llm_cfg,
            valid_stems=valid_stems,
            parent=self,
        )
        worker.status.connect(self.status_label.setText)
        worker.result.connect(self._on_worker_result)
        self._worker = worker
        worker.start()

    def _on_worker_result(self, payload: object) -> None:
        self._worker = None
        self.send_btn.setEnabled(True)
        self._set_running_ui(False)
        kind, data = payload  # type: ignore[misc]
        if kind == "cancelled":
            self.status_label.setText("Cancelled.")
            self.append_system_note("Request cancelled.")
            return
        if kind == "error":
            err = str(data)
            self.status_label.setText("Error.")
            self._append_error(err)
            return
        plan: llm_director.DirectorPlan = data
        self.status_label.setText(f"Done ({len(plan.actions)} action(s)).")
        self._append_director(plan.reply, plan.warnings)
        self.plan_ready.emit(plan)

    def closeEvent(self, event) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(5000)
        self._worker = None
        self.dialog_closed.emit()
        super().closeEvent(event)
