"""Engine-decoupled PySide6 UI for managing DotsEngine Projects and local caches.

Imports ONLY PySide6 and `projects` (no scan, dynamic, stage2, tagger, player,
scope, ui, cache, db, or config).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import projects

DEFAULT_AUDIO_FILTER = "Audio files (*.mp3 *.wav *.flac *.ogg *.aif *.aiff);;All files (*.*)"


def _format_updated(iso_str: str) -> str:
    text = str(iso_str or "").strip()
    if not text:
        return "-"
    return text.replace("T", " ").rstrip("Z")[:16]


class NewProjectDialog(QDialog):
    """Simple dialog to create a new project entry."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        audio_filter: str = DEFAULT_AUDIO_FILTER,
        initial_name: str = "",
        initial_audio_path: str = "",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Project")
        self.setMinimumWidth(460)
        self._audio_filter = audio_filter
        self._last_auto_stem = ""

        form = QFormLayout(self)

        self.name_edit = QLineEdit(initial_name)
        self.name_edit.setPlaceholderText("e.g., My Song Visuals")
        form.addRow("Project name:", self.name_edit)

        audio_row = QHBoxLayout()
        self.audio_edit = QLineEdit(initial_audio_path)
        self.audio_edit.setPlaceholderText("Optional: choose an audio file...")
        self.audio_edit.textChanged.connect(self._on_audio_changed)
        self.browse_btn = QPushButton("Browse...")
        self.browse_btn.clicked.connect(self._browse_audio)
        audio_row.addWidget(self.audio_edit, 1)
        audio_row.addWidget(self.browse_btn)
        form.addRow("Audio file:", audio_row)

        self.notes_edit = QLineEdit()
        self.notes_edit.setPlaceholderText("Optional notes...")
        form.addRow("Notes:", self.notes_edit)

        self.load_now_check = QCheckBox("Load project immediately")
        self.load_now_check.setChecked(True)
        form.addRow("", self.load_now_check)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

        if initial_audio_path and not initial_name:
            self._on_audio_changed(initial_audio_path)

    def _browse_audio(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select audio file for project",
            "",
            self._audio_filter,
        )
        if path:
            self.audio_edit.setText(path)

    def _on_audio_changed(self, text: str) -> None:
        raw = str(text or "").strip()
        if not raw:
            return
        stem = Path(raw).stem
        if not stem:
            return
        current = self.name_edit.text().strip()
        if not current or current == self._last_auto_stem:
            self.name_edit.setText(stem)
            self._last_auto_stem = stem

    def _on_accept(self) -> None:
        name = self.name_edit.text().strip()
        audio_path = self.audio_edit.text().strip()
        if not name and audio_path:
            stem = Path(audio_path).stem
            if stem:
                self.name_edit.setText(stem)
                name = stem
        if not name:
            QMessageBox.warning(self, "Project name required", "Please enter a name for the project.")
            self.name_edit.setFocus()
            return
        self.accept()

    def values(self) -> dict[str, Any]:
        return {
            "name": self.name_edit.text().strip(),
            "audio_path": self.audio_edit.text().strip(),
            "notes": self.notes_edit.text().strip(),
            "load_now": bool(self.load_now_check.isChecked()),
        }


class ProjectsWidget(QWidget):
    """Reusable widget for listing, filtering, creating, loading, renaming, and deleting projects."""

    project_created = Signal(object)
    project_load_requested = Signal(object)
    project_save_requested = Signal(str)
    project_renamed = Signal(object)
    project_cache_deleted = Signal(object)
    project_deleted = Signal(str)
    status_message = Signal(str)

    def __init__(
        self,
        store: projects.ProjectStore,
        *,
        active_project_id: str | None = None,
        audio_filter: str = DEFAULT_AUDIO_FILTER,
        default_model_name: str = "",
        default_dynamic_stems: bool = True,
        can_delete_cache_fn: Callable[[projects.Project], tuple[bool, str]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self._active_project_id = str(active_project_id or "") or None
        self._audio_filter = audio_filter
        self._default_model_name = default_model_name
        self._default_dynamic_stems = bool(default_dynamic_stems)
        self._can_delete_cache_fn = can_delete_cache_fn
        self._all_projects: list[projects.Project] = []
        self._visible_projects: list[projects.Project] = []
        self._cache_info_by_id: dict[str, projects.ProjectCacheInfo] = {}

        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        top_bar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter projects...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._apply_filter)
        self.new_btn = QPushButton("+ New Project")
        self.new_btn.clicked.connect(self.open_new_project_dialog)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.refresh)
        top_bar.addWidget(self.search_edit, 1)
        top_bar.addWidget(self.new_btn)
        top_bar.addWidget(self.refresh_btn)
        root.addLayout(top_bar)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Project", "Audio", "Local Cache", "Updated"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._sync_selection_ui)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self._emit_load_selected())
        self.table.installEventFilter(self)
        root.addWidget(self.table, 1)

        self.details_label = QLabel("No project selected.")
        self.details_label.setWordWrap(True)
        self.details_label.setStyleSheet("color: #aaaaaa; padding: 4px 2px;")
        root.addWidget(self.details_label)

        actions = QHBoxLayout()
        self.load_btn = QPushButton("Load Project")
        self.load_btn.clicked.connect(self._emit_load_selected)
        self.save_active_btn = QPushButton("Save Active")
        self.save_active_btn.clicked.connect(self._emit_save_active)
        self.rename_btn = QPushButton("Rename...")
        self.rename_btn.clicked.connect(self._rename_selected)

        self.delete_cache_btn = QPushButton("Delete Local Cache...")
        self.delete_cache_btn.setStyleSheet(
            "QPushButton { color: #ff9c9c; border: 1px solid #7a3b3b; padding: 4px 10px; }"
            "QPushButton:hover { background-color: #4a2020; }"
            "QPushButton:disabled { color: #666666; border: 1px solid #3a3a3a; }"
        )
        self.delete_cache_btn.clicked.connect(lambda: self.delete_selected_cache(confirm=True))

        self.delete_project_btn = QPushButton("Delete Project...")
        self.delete_project_btn.clicked.connect(self._delete_selected_project)

        actions.addWidget(self.load_btn)
        actions.addWidget(self.save_active_btn)
        actions.addWidget(self.rename_btn)
        actions.addStretch(1)
        actions.addWidget(self.delete_cache_btn)
        actions.addWidget(self.delete_project_btn)
        root.addLayout(actions)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.table and event.type() == event.Type.KeyPress:
            if event.matches(QKeySequence.StandardKey.InsertParagraphSeparator) or event.key() in (
                Qt.Key.Key_Return,
                Qt.Key.Key_Enter,
            ):
                if self.selected_project() is not None:
                    self._emit_load_selected()
                    return True
        return super().eventFilter(obj, event)

    def set_active_project_id(self, project_id: str | None) -> None:
        self._active_project_id = str(project_id or "") or None
        self._apply_filter()

    def refresh(self) -> None:
        selected = self.selected_project()
        prev_id = selected.id if selected is not None else self._active_project_id
        self._all_projects = self.store.list_projects()
        self._cache_info_by_id = {
            p.id: self.store.inspect_cache(p, hash_file_if_needed=False)
            for p in self._all_projects
        }
        self._apply_filter(select_id=prev_id)

    def _apply_filter(self, _text: str = "", *, select_id: str | None = None) -> None:
        query = self.search_edit.text().strip().lower()
        if not query:
            visible = list(self._all_projects)
        else:
            visible = [
                p
                for p in self._all_projects
                if query in p.name.lower()
                or query in p.audio_path.lower()
                or query in p.notes.lower()
                or query in p.model_name.lower()
            ]
        self._visible_projects = visible

        target_id = select_id
        if target_id is None:
            cur = self.selected_project()
            target_id = cur.id if cur is not None else self._active_project_id

        self.table.blockSignals(True)
        self.table.setRowCount(len(visible))
        row_to_select = -1
        for row, proj in enumerate(visible):
            is_active = bool(self._active_project_id and proj.id == self._active_project_id)
            name_text = f"{proj.name} [Active]" if is_active else proj.name
            audio_name = Path(proj.audio_path).name if proj.audio_path else "(no audio)"
            info = self._cache_info_by_id.get(proj.id)
            if info and info.has_cache:
                cache_text = f"{projects.format_bytes(info.total_bytes)} ({len(info.models)}m)"
            else:
                cache_text = "None"
            updated_text = _format_updated(proj.updated_at or proj.created_at)

            name_item = QTableWidgetItem(name_text)
            name_item.setData(Qt.ItemDataRole.UserRole, proj.id)
            audio_item = QTableWidgetItem(audio_name)
            cache_item = QTableWidgetItem(cache_text)
            updated_item = QTableWidgetItem(updated_text)

            if is_active:
                active_color = QColor(120, 210, 255)
                name_item.setForeground(active_color)

            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, audio_item)
            self.table.setItem(row, 2, cache_item)
            self.table.setItem(row, 3, updated_item)

            if target_id and proj.id == target_id:
                row_to_select = row

        self.table.blockSignals(False)
        if row_to_select >= 0:
            self.table.selectRow(row_to_select)
        elif visible:
            self.table.selectRow(0)
        self._sync_selection_ui()

    def selected_project(self) -> projects.Project | None:
        row = self.table.currentRow()
        if 0 <= row < len(self._visible_projects):
            return self._visible_projects[row]
        return None

    def _sync_selection_ui(self) -> None:
        proj = self.selected_project()
        has_sel = proj is not None
        self.load_btn.setEnabled(has_sel)
        self.rename_btn.setEnabled(has_sel)
        self.delete_cache_btn.setEnabled(has_sel)
        self.delete_project_btn.setEnabled(has_sel)
        self.save_active_btn.setEnabled(self._active_project_id is not None)

        if proj is None:
            if not self._all_projects:
                self.details_label.setText("No projects yet. Click '+ New Project' to create one.")
            else:
                self.details_label.setText("No matching projects.")
            return

        if proj.audio_path:
            status = "Found" if Path(proj.audio_path).is_file() else "Missing"
            audio_desc = f"{proj.audio_path} ({status})"
        else:
            audio_desc = "Not attached"

        info = self._cache_info_by_id.get(proj.id)
        if info and info.has_cache:
            models_desc = ", ".join(info.models)
            cache_desc = (
                f"{projects.format_bytes(info.total_bytes)} across {len(info.directories)} folder(s) "
                f"[{models_desc}]"
            )
        else:
            cache_desc = "No local cache found"

        parts = [f"Audio: {audio_desc}"]
        if proj.model_name:
            parts.append(f"Model: {proj.model_name}")
        parts.append(f"Cache: {cache_desc}")
        if proj.notes:
            parts.append(f"Notes: {proj.notes}")
        self.details_label.setText("  |  ".join(parts))

    def open_new_project_dialog(self) -> projects.Project | None:
        dlg = NewProjectDialog(self, audio_filter=self._audio_filter)
        if not dlg.exec():
            return None
        vals = dlg.values()
        proj = self.store.create_project(
            vals["name"],
            audio_path=vals["audio_path"],
            model_name=self._default_model_name,
            dynamic_stems=self._default_dynamic_stems,
            notes=vals["notes"],
        )
        self.refresh()
        self._select_project_id(proj.id)
        self.project_created.emit(proj)
        self.status_message.emit(f"Created project '{proj.name}'.")
        if vals["load_now"]:
            self.project_load_requested.emit(proj)
        return proj

    def _select_project_id(self, project_id: str) -> None:
        for row, proj in enumerate(self._visible_projects):
            if proj.id == project_id:
                self.table.selectRow(row)
                return

    def _emit_load_selected(self) -> None:
        proj = self.selected_project()
        if proj is not None:
            self.project_load_requested.emit(proj)

    def _emit_save_active(self) -> None:
        if self._active_project_id:
            self.project_save_requested.emit(self._active_project_id)
            self.refresh()

    def _rename_selected(self) -> None:
        proj = self.selected_project()
        if proj is None:
            return
        new_name, ok = QInputDialog.getText(
            self,
            "Rename Project",
            "New project name:",
            text=proj.name,
        )
        if not ok:
            return
        clean = str(new_name or "").strip()
        if not clean:
            QMessageBox.warning(self, "Invalid name", "Project name cannot be blank.")
            return
        try:
            updated = self.store.rename_project(proj.id, clean)
        except Exception as exc:
            QMessageBox.warning(self, "Rename failed", str(exc))
            return
        self.refresh()
        self._select_project_id(updated.id)
        self.project_renamed.emit(updated)
        self.status_message.emit(f"Renamed project to '{updated.name}'.")

    def delete_selected_cache(self, *, confirm: bool = True) -> projects.CacheDeleteResult | None:
        proj = self.selected_project()
        if proj is None:
            return None
        if self._can_delete_cache_fn is not None:
            allowed, reason = self._can_delete_cache_fn(proj)
            if not allowed:
                QMessageBox.warning(
                    self,
                    "Cannot delete local cache",
                    reason or "Cache deletion is currently unavailable.",
                )
                return None

        info = self.store.inspect_cache(proj, hash_file_if_needed=True)
        if not info.has_cache:
            QMessageBox.information(
                self,
                "No local cache",
                f"No local cache files were found for '{proj.name}'.",
            )
            self.status_message.emit(f"No local cache found for '{proj.name}'.")
            return None

        if confirm:
            models_txt = ", ".join(info.models) if info.models else "(unknown)"
            lines = [
                f"Delete local cache for '{proj.name}'?",
                "",
                f"Space to free: {projects.format_bytes(info.total_bytes)}",
                f"Cache folders: {len(info.directories)} ({info.file_count} files)",
                f"Models: {models_txt}",
            ]
            if info.song_sha:
                shared = self.store.projects_sharing_sha(info.song_sha, exclude_id=proj.id)
                if shared:
                    shared_names = ", ".join(p.name for p in shared)
                    lines.append("")
                    lines.append(
                        f"Warning: {len(shared)} other project(s) share this audio file: {shared_names}"
                    )
            lines.append("")
            lines.append("Your original audio file and project entry will NOT be deleted.")
            reply = QMessageBox.question(
                self,
                "Delete Local Cache",
                "\n".join(lines),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return None

        result = self.store.delete_project_cache(proj, hash_file_if_needed=True)
        self.refresh()
        self._select_project_id(proj.id)
        self.project_cache_deleted.emit(result)
        if result.ok:
            msg = (
                f"Deleted local cache for '{proj.name}' "
                f"({projects.format_bytes(result.freed_bytes)} freed, {result.removed_dirs} folder(s))."
            )
            self.status_message.emit(msg)
        else:
            QMessageBox.warning(
                self,
                "Local cache partially deleted",
                "\n".join(result.errors),
            )
            self.status_message.emit(f"Deleted cache for '{proj.name}' with errors.")
        return result

    def _delete_selected_project(self) -> None:
        proj = self.selected_project()
        if proj is None:
            return
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle("Delete Project")
        msg_box.setText(f"Remove project '{proj.name}'?")
        msg_box.setInformativeText(
            "By default, your local cache files are kept. Your original audio file is never deleted."
        )
        entry_only_btn = msg_box.addButton("Remove Entry Only", QMessageBox.ButtonRole.AcceptRole)
        entry_and_cache_btn = msg_box.addButton(
            "Remove Entry + Local Cache",
            QMessageBox.ButtonRole.DestructiveRole,
        )
        msg_box.addButton(QMessageBox.StandardButton.Cancel)
        msg_box.exec()
        clicked = msg_box.clickedButton()
        if clicked not in (entry_only_btn, entry_and_cache_btn):
            return

        delete_cache = clicked is entry_and_cache_btn
        if delete_cache and self._can_delete_cache_fn is not None:
            allowed, reason = self._can_delete_cache_fn(proj)
            if not allowed:
                QMessageBox.warning(
                    self,
                    "Cannot delete local cache",
                    reason or "Cache deletion is currently unavailable.",
                )
                return

        removed, cache_res = self.store.delete_project(proj.id, delete_cache=delete_cache)
        if cache_res is not None and (cache_res.removed_dirs or cache_res.db_rows_deleted):
            self.project_cache_deleted.emit(cache_res)
        if removed:
            if self._active_project_id == proj.id:
                self._active_project_id = None
            self.refresh()
            self.project_deleted.emit(proj.id)
            if delete_cache and cache_res is not None:
                self.status_message.emit(
                    f"Removed project '{proj.name}' and freed {projects.format_bytes(cache_res.freed_bytes)}."
                )
            else:
                self.status_message.emit(f"Removed project '{proj.name}' (local cache kept).")


class ProjectsDialog(QDialog):
    """Modal/non-modal dialog hosting ProjectsWidget."""

    def __init__(
        self,
        store: projects.ProjectStore,
        *,
        active_project_id: str | None = None,
        audio_filter: str = DEFAULT_AUDIO_FILTER,
        default_model_name: str = "",
        default_dynamic_stems: bool = True,
        can_delete_cache_fn: Callable[[projects.Project], tuple[bool, str]] | None = None,
        close_on_load: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Projects")
        self.resize(780, 460)
        self._close_on_load = bool(close_on_load)

        layout = QVBoxLayout(self)
        self.widget = ProjectsWidget(
            store,
            active_project_id=active_project_id,
            audio_filter=audio_filter,
            default_model_name=default_model_name,
            default_dynamic_stems=default_dynamic_stems,
            can_delete_cache_fn=can_delete_cache_fn,
            parent=self,
        )
        layout.addWidget(self.widget, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.accept)
        buttons.addWidget(self.close_btn)
        layout.addLayout(buttons)

        if self._close_on_load:
            self.widget.project_load_requested.connect(lambda _p: self.accept())
