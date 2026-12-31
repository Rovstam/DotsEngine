"""Engine-decoupled PySide6 Start Screen widget with a responsive box grid and extensible side panel.

Imports ONLY stdlib, PySide6, and `projects` (zero imports of
scan, dynamic, stage2, tagger, player, scope, ui, cache, db, config,
sub_instruments, or llm_director).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeySequence, QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import projects

DEFAULT_BOX_SIZE = 152
DEFAULT_BOX_SPACING = 14


@dataclass(frozen=True)
class ActionBoxSpec:
    """Declarative specification for a square action tile in the Start Screen grid."""

    key: str
    title: str
    subtitle: str = ""
    glyph: str = ""
    accent: bool = False


def default_action_boxes() -> list[ActionBoxSpec]:
    """Return the default Start Screen action tiles."""
    return [
        ActionBoxSpec(
            key="new_project",
            title="New Project",
            subtitle="Create a project",
            glyph="+",
            accent=True,
        ),
        ActionBoxSpec(
            key="load_project",
            title="Load Project",
            subtitle="Browse all projects",
            glyph="[]",
        ),
        ActionBoxSpec(
            key="open_audio",
            title="Open Audio",
            subtitle="Open a file directly",
            glyph=">",
        ),
    ]


def _resume_workspace_spec() -> ActionBoxSpec:
    return ActionBoxSpec(
        key="resume_workspace",
        title="Workspace",
        subtitle="Return to scopes",
        glyph="<<",
    )


def _tile_stylesheet(
    *,
    accent: bool = False,
    selected: bool = False,
    active: bool = False,
) -> str:
    if selected:
        border = "#63b8ff"
        bg = "#1f2c3a"
        hover_bg = "#253445"
    elif accent:
        border = "#4f86b8"
        bg = "#1a2430"
        hover_bg = "#223040"
    elif active:
        border = "#4a7a99"
        bg = "#182029"
        hover_bg = "#202b36"
    else:
        border = "#3a414d"
        bg = "#1b1f26"
        hover_bg = "#232933"

    return (
        f"QFrame#TileBox {{ background-color: {bg}; border: 1px solid {border}; border-radius: 6px; }}"
        f"QFrame#TileBox:hover {{ background-color: {hover_bg}; border: 1px solid #63b8ff; }}"
        "QFrame#TileBox QLabel { background: transparent; border: none; }"
    )


class TileBox(QFrame):
    """Fixed-size square tile used for both action boxes and saved project boxes."""

    clicked = Signal()
    double_clicked = Signal()
    activated = Signal()

    def __init__(
        self,
        *,
        box_size: int = DEFAULT_BOX_SIZE,
        accent: bool = False,
        active: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TileBox")
        self.setFixedSize(box_size, box_size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._accent = bool(accent)
        self._active = bool(active)
        self._selected = False
        self._apply_style()

    def set_selected(self, selected: bool) -> None:
        selected = bool(selected)
        if self._selected == selected:
            return
        self._selected = selected
        self._apply_style()

    def set_active(self, active: bool) -> None:
        active = bool(active)
        if self._active == active:
            return
        self._active = active
        self._apply_style()

    def _apply_style(self) -> None:
        self.setStyleSheet(
            _tile_stylesheet(
                accent=self._accent,
                selected=self._selected,
                active=self._active,
            )
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.matches(QKeySequence.StandardKey.InsertParagraphSeparator) or event.key() in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
        ):
            self.activated.emit()
            event.accept()
            return
        super().keyPressEvent(event)


def _make_action_tile(spec: ActionBoxSpec, box_size: int, parent: QWidget | None = None) -> TileBox:
    tile = TileBox(box_size=box_size, accent=spec.accent, parent=parent)
    tile.setProperty("box_kind", "action")
    tile.setProperty("action_key", spec.key)
    tile.setToolTip(f"{spec.title}: {spec.subtitle}" if spec.subtitle else spec.title)

    layout = QVBoxLayout(tile)
    layout.setContentsMargins(12, 14, 12, 12)
    layout.setSpacing(6)
    layout.addStretch(1)

    glyph_label = QLabel(spec.glyph or spec.title[:1])
    glyph_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    glyph_color = "#79c2ff" if spec.accent else "#c9d4e3"
    glyph_label.setStyleSheet(
        f"color: {glyph_color}; font-size: 28px; font-weight: bold;"
    )
    layout.addWidget(glyph_label)

    title_label = QLabel(spec.title)
    title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    title_label.setWordWrap(True)
    title_label.setStyleSheet("color: #e8edf5; font-size: 13px; font-weight: bold;")
    layout.addWidget(title_label)

    if spec.subtitle:
        sub_label = QLabel(spec.subtitle)
        sub_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub_label.setWordWrap(True)
        sub_label.setStyleSheet("color: #93a0b3; font-size: 11px;")
        layout.addWidget(sub_label)

    layout.addStretch(1)
    return tile


def _make_project_tile(
    project: projects.Project,
    cache_info: projects.ProjectCacheInfo | None,
    *,
    is_active: bool,
    box_size: int,
    parent: QWidget | None = None,
) -> TileBox:
    tile = TileBox(box_size=box_size, active=is_active, parent=parent)
    tile.setProperty("box_kind", "project")
    tile.setProperty("project_id", project.id)
    tooltip_parts = [project.name]
    if project.audio_path:
        tooltip_parts.append(project.audio_path)
    tile.setToolTip("\n".join(tooltip_parts))

    layout = QVBoxLayout(tile)
    layout.setContentsMargins(12, 10, 12, 10)
    layout.setSpacing(6)

    top_row = QHBoxLayout()
    top_row.setContentsMargins(0, 0, 0, 0)
    top_row.setSpacing(4)
    if is_active:
        active_badge = QLabel("[Active]")
        active_badge.setStyleSheet("color: #78d2ff; font-size: 10px; font-weight: bold;")
        top_row.addWidget(active_badge)
    else:
        kind_badge = QLabel("PROJECT")
        kind_badge.setStyleSheet("color: #6d798c; font-size: 9px; font-weight: bold;")
        top_row.addWidget(kind_badge)
    top_row.addStretch(1)
    layout.addLayout(top_row)

    name_label = QLabel(project.name)
    name_label.setWordWrap(True)
    name_label.setMaximumHeight(42)
    name_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    name_label.setStyleSheet("color: #eef3fa; font-size: 13px; font-weight: bold;")
    name_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    layout.addWidget(name_label)

    audio_name = Path(project.audio_path).name if project.audio_path else "No audio"
    audio_label = QLabel(audio_name)
    audio_label.setWordWrap(True)
    audio_label.setMaximumHeight(30)
    audio_label.setStyleSheet("color: #96a3b5; font-size: 11px;")
    layout.addWidget(audio_label)

    layout.addStretch(1)

    if cache_info is not None and cache_info.has_cache:
        cache_text = projects.format_bytes(cache_info.total_bytes)
        cache_color = "#8fd1b5"
    else:
        cache_text = "No cache"
        cache_color = "#7a8596"
    cache_label = QLabel(cache_text)
    cache_label.setObjectName("CacheBadge")
    cache_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
    cache_label.setStyleSheet(f"color: {cache_color}; font-size: 10px; font-weight: bold;")
    layout.addWidget(cache_label)

    return tile


class SidePanelSection(QFrame):
    """Modular framed section hosted inside the Start Screen right-hand panel."""

    def __init__(
        self,
        key: str,
        title: str,
        content_widget: QWidget,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.key = key
        self.title = title
        self.content_widget = content_widget
        self.setObjectName("SidePanelSection")
        self.setStyleSheet(
            "QFrame#SidePanelSection {"
            "  background-color: #1a1e25;"
            "  border: 1px solid #2f3642;"
            "  border-radius: 6px;"
            "}"
            "QFrame#SidePanelSection QLabel#SectionTitle {"
            "  color: #dce4f0;"
            "  font-size: 12px;"
            "  font-weight: bold;"
            "  border: none;"
            "  background: transparent;"
            "}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("SectionTitle")
        layout.addWidget(self.title_label)

        layout.addWidget(content_widget)


class StartScreenWidget(QWidget):
    """Two-column Start Screen: left responsive square box grid, right extensible panel."""

    action_triggered = Signal(str)
    new_project_requested = Signal()
    load_projects_requested = Signal()
    open_audio_requested = Signal()
    resume_workspace_requested = Signal()
    project_load_requested = Signal(object)
    project_renamed = Signal(object)
    project_cache_deleted = Signal(object)
    project_deleted = Signal(str)
    status_message = Signal(str)

    def __init__(
        self,
        store: projects.ProjectStore,
        *,
        active_project_id: str | None = None,
        has_active_workspace: bool = False,
        action_boxes: list[ActionBoxSpec] | None = None,
        box_size: int = DEFAULT_BOX_SIZE,
        box_spacing: int = DEFAULT_BOX_SPACING,
        can_delete_cache_fn: Callable[[projects.Project], tuple[bool, str]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self._active_project_id = str(active_project_id or "") or None
        self._has_active_workspace = bool(has_active_workspace)
        self._action_specs = list(action_boxes) if action_boxes is not None else default_action_boxes()
        self._box_size = max(96, int(box_size))
        self._box_spacing = max(6, int(box_spacing))
        self._can_delete_cache_fn = can_delete_cache_fn

        self._all_projects: list[projects.Project] = []
        self._cache_info_by_id: dict[str, projects.ProjectCacheInfo] = {}
        self._selected_project_id: str | None = None
        self._tiles: list[TileBox] = []
        self._project_tiles: dict[str, TileBox] = {}
        self._action_tiles: dict[str, TileBox] = {}
        self._grid_cols: int = 0
        self._sections: dict[str, SidePanelSection] = {}

        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        # ---- Left pane: framed responsive grid of square boxes ----
        self.left_pane = QFrame()
        self.left_pane.setObjectName("StartLeftPane")
        self.left_pane.setMinimumWidth(0)
        self.left_pane.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.left_pane.setStyleSheet(
            "QFrame#StartLeftPane {"
            "  background-color: #14171c;"
            "  border: 1px solid #3a414d;"
            "  border-radius: 6px;"
            "}"
        )
        left_layout = QVBoxLayout(self.left_pane)
        left_layout.setContentsMargins(8, 8, 8, 8)
        left_layout.setSpacing(0)

        self.grid_scroll = QScrollArea()
        self.grid_scroll.setWidgetResizable(True)
        self.grid_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.grid_scroll.setMinimumWidth(0)
        self.grid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.grid_scroll.viewport().installEventFilter(self)

        self._grid_container = QWidget()
        self._grid_container.setMinimumWidth(0)
        self._grid_container.setStyleSheet("background: transparent;")
        self._grid_layout = QGridLayout(self._grid_container)
        self._grid_layout.setContentsMargins(10, 10, 10, 10)
        self._grid_layout.setHorizontalSpacing(self._box_spacing)
        self._grid_layout.setVerticalSpacing(self._box_spacing)
        self._grid_layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.grid_scroll.setWidget(self._grid_container)
        left_layout.addWidget(self.grid_scroll, 1)

        # ---- Right pane: framed extensible side panel ----
        self.right_pane = QFrame()
        self.right_pane.setObjectName("StartRightPane")
        self.right_pane.setMinimumWidth(260)
        self.right_pane.setMaximumWidth(360)
        self.right_pane.setStyleSheet(
            "QFrame#StartRightPane {"
            "  background-color: #14171c;"
            "  border: 1px solid #3a414d;"
            "  border-radius: 6px;"
            "}"
        )
        right_layout = QVBoxLayout(self.right_pane)
        right_layout.setContentsMargins(8, 8, 8, 8)
        right_layout.setSpacing(0)

        self.side_scroll = QScrollArea()
        self.side_scroll.setWidgetResizable(True)
        self.side_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.side_scroll.setMinimumWidth(0)
        self.side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.side_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self._side_container = QWidget()
        self._side_container.setMinimumWidth(0)
        self._side_container.setStyleSheet("background: transparent;")
        self._side_layout = QVBoxLayout(self._side_container)
        self._side_layout.setContentsMargins(4, 4, 4, 4)
        self._side_layout.setSpacing(10)
        self._side_layout.addStretch(1)
        self.side_scroll.setWidget(self._side_container)
        right_layout.addWidget(self.side_scroll, 1)

        root.addWidget(self.left_pane, 7)
        root.addWidget(self.right_pane, 3)

        # Built-in "selected_project" section
        self._selected_section_body = self._build_selected_project_body()
        self.add_side_section("selected_project", "Project Details", self._selected_section_body)

    def _build_selected_project_body(self) -> QWidget:
        body = QWidget()
        body.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.sel_summary_label = QLabel("")
        self.sel_summary_label.setWordWrap(True)
        self.sel_summary_label.setMinimumWidth(0)
        self.sel_summary_label.setStyleSheet("color: #c7d1e0; font-size: 12px;")
        layout.addWidget(self.sel_summary_label)

        self.sel_details_label = QLabel("")
        self.sel_details_label.setWordWrap(True)
        self.sel_details_label.setMinimumWidth(0)
        self.sel_details_label.setStyleSheet("color: #93a0b3; font-size: 11px;")
        layout.addWidget(self.sel_details_label)

        self._sel_actions_widget = QWidget()
        self._sel_actions_widget.setStyleSheet("background: transparent;")
        btn_layout = QVBoxLayout(self._sel_actions_widget)
        btn_layout.setContentsMargins(0, 4, 0, 0)
        btn_layout.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(6)
        self.open_proj_btn = QPushButton("Open Project")
        self.open_proj_btn.clicked.connect(self._emit_load_selected)
        self.rename_proj_btn = QPushButton("Rename...")
        self.rename_proj_btn.clicked.connect(self._rename_selected)
        row1.addWidget(self.open_proj_btn, 1)
        row1.addWidget(self.rename_proj_btn)
        btn_layout.addLayout(row1)

        self.delete_cache_btn = QPushButton("Delete Local Cache...")
        self.delete_cache_btn.setStyleSheet(
            "QPushButton { color: #ff9c9c; border: 1px solid #7a3b3b; padding: 4px 10px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #4a2020; }"
            "QPushButton:disabled { color: #666666; border: 1px solid #3a3a3a; }"
        )
        self.delete_cache_btn.clicked.connect(lambda: self.delete_selected_cache(confirm=True))
        btn_layout.addWidget(self.delete_cache_btn)

        self.delete_proj_btn = QPushButton("Delete Project...")
        self.delete_proj_btn.clicked.connect(self._delete_selected_project)
        btn_layout.addWidget(self.delete_proj_btn)

        layout.addWidget(self._sel_actions_widget)
        return body

    # ---- Extensible side-panel API --------------------------------------

    def add_side_section(
        self,
        key: str,
        title: str,
        widget: QWidget,
        *,
        insert_index: int | None = None,
    ) -> SidePanelSection:
        clean_key = str(key).strip()
        if clean_key in self._sections:
            self.remove_side_section(clean_key)
        section = SidePanelSection(clean_key, title, widget, parent=self._side_container)
        self._sections[clean_key] = section
        # Keep trailing stretch at the end of _side_layout
        max_idx = max(0, self._side_layout.count() - 1)
        if insert_index is None:
            pos = max_idx
        else:
            pos = min(max(0, int(insert_index)), max_idx)
        self._side_layout.insertWidget(pos, section)
        return section

    def remove_side_section(self, key: str) -> bool:
        section = self._sections.pop(str(key).strip(), None)
        if section is None:
            return False
        self._side_layout.removeWidget(section)
        section.deleteLater()
        return True

    def side_section(self, key: str) -> SidePanelSection | None:
        return self._sections.get(str(key).strip())

    # ---- Public state & selection API -----------------------------------

    def set_action_boxes(self, specs: list[ActionBoxSpec]) -> None:
        self._action_specs = list(specs)
        self._rebuild_grid()

    def set_active_project_id(self, project_id: str | None) -> None:
        self._active_project_id = str(project_id or "") or None
        self._rebuild_grid()
        self._sync_selected_panel()

    def set_has_active_workspace(self, active: bool) -> None:
        active = bool(active)
        if self._has_active_workspace == active:
            return
        self._has_active_workspace = active
        self._rebuild_grid()

    def selected_project(self) -> projects.Project | None:
        if not self._selected_project_id:
            return None
        for proj in self._all_projects:
            if proj.id == self._selected_project_id:
                return proj
        return None

    def select_project_id(self, project_id: str | None) -> None:
        pid = str(project_id or "") or None
        if pid is not None and not any(p.id == pid for p in self._all_projects):
            pid = None
        self._selected_project_id = pid
        for tile_pid, tile in self._project_tiles.items():
            tile.set_selected(tile_pid == pid)
        self._sync_selected_panel()

    def refresh(self) -> None:
        prev_selected = self._selected_project_id
        self._all_projects = self.store.list_projects()
        self._cache_info_by_id = {
            p.id: self.store.inspect_cache(p, hash_file_if_needed=False)
            for p in self._all_projects
        }
        if prev_selected and not any(p.id == prev_selected for p in self._all_projects):
            self._selected_project_id = None
        self._rebuild_grid()
        self._sync_selected_panel()

    # ---- Responsive grid layout -----------------------------------------

    def _compute_column_count(self) -> int:
        vp_w = self.grid_scroll.viewport().width()
        if vp_w <= 0:
            vp_w = self.left_pane.width() - 36
        if vp_w <= 0:
            return 4
        margins = self._grid_layout.contentsMargins()
        avail = max(self._box_size, vp_w - margins.left() - margins.right())
        return max(1, (avail + self._box_spacing) // (self._box_size + self._box_spacing))

    def _effective_action_specs(self) -> list[ActionBoxSpec]:
        specs = list(self._action_specs)
        if self._has_active_workspace and not any(s.key == "resume_workspace" for s in specs):
            specs.append(_resume_workspace_spec())
        return specs

    def _clear_grid(self) -> None:
        while self._grid_layout.count():
            item = self._grid_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._tiles.clear()
        self._project_tiles.clear()
        self._action_tiles.clear()

    def _rebuild_grid(self) -> None:
        self._clear_grid()

        for spec in self._effective_action_specs():
            tile = _make_action_tile(spec, self._box_size, parent=self._grid_container)
            key = spec.key
            tile.clicked.connect(lambda k=key: self._on_action_clicked(k))
            tile.activated.connect(lambda k=key: self._on_action_clicked(k))
            self._tiles.append(tile)
            self._action_tiles[key] = tile

        for proj in self._all_projects:
            is_active = bool(self._active_project_id and proj.id == self._active_project_id)
            info = self._cache_info_by_id.get(proj.id)
            tile = _make_project_tile(
                proj,
                info,
                is_active=is_active,
                box_size=self._box_size,
                parent=self._grid_container,
            )
            tile.set_selected(proj.id == self._selected_project_id)
            pid = proj.id
            tile.clicked.connect(lambda p_id=pid: self.select_project_id(p_id))
            tile.double_clicked.connect(lambda p=proj: self.project_load_requested.emit(p))
            tile.activated.connect(lambda p=proj: self.project_load_requested.emit(p))
            self._tiles.append(tile)
            self._project_tiles[pid] = tile

        self._relayout_grid(force=True)

    def _relayout_grid(self, *, force: bool = False) -> None:
        cols = self._compute_column_count()
        if not force and cols == self._grid_cols:
            return
        self._grid_cols = cols
        # Detach without deleting, then re-place in order
        for tile in self._tiles:
            self._grid_layout.removeWidget(tile)
        for idx, tile in enumerate(self._tiles):
            row, col = divmod(idx, cols)
            self._grid_layout.addWidget(tile, row, col, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._relayout_grid(force=True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout_grid()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.grid_scroll.viewport() and event.type() == QEvent.Type.Resize:
            self._relayout_grid()
        return super().eventFilter(obj, event)

    # ---- Actions --------------------------------------------------------

    def _on_action_clicked(self, key: str) -> None:
        self.action_triggered.emit(key)
        if key == "new_project":
            self.new_project_requested.emit()
        elif key == "load_project":
            self.load_projects_requested.emit()
        elif key == "open_audio":
            self.open_audio_requested.emit()
        elif key == "resume_workspace":
            self.resume_workspace_requested.emit()

    def _sync_selected_panel(self) -> None:
        proj = self.selected_project()
        if proj is None:
            total_count = len(self._all_projects)
            total_bytes = sum(info.total_bytes for info in self._cache_info_by_id.values())
            proj_word = "project" if total_count == 1 else "projects"
            self.sel_summary_label.setText(
                f"{total_count} saved {proj_word}  |  {projects.format_bytes(total_bytes)} local cache"
            )
            self.sel_details_label.setText(
                "Click a project box to inspect or double-click to open."
            )
            self._sel_actions_widget.setVisible(False)
            return

        is_active = bool(self._active_project_id and proj.id == self._active_project_id)
        title = f"{proj.name} [Active]" if is_active else proj.name
        self.sel_summary_label.setText(title)

        if proj.audio_path:
            status = "Found" if Path(proj.audio_path).is_file() else "Missing"
            audio_desc = f"{proj.audio_path} ({status})"
        else:
            audio_desc = "Not attached"

        info = self._cache_info_by_id.get(proj.id)
        if info is not None and info.has_cache:
            models_desc = ", ".join(info.models) if info.models else "unknown"
            cache_desc = (
                f"{projects.format_bytes(info.total_bytes)} "
                f"({len(info.directories)} folder(s), {models_desc})"
            )
        else:
            cache_desc = "No local cache"

        lines = [f"Audio: {audio_desc}"]
        if proj.model_name:
            lines.append(f"Model: {proj.model_name}")
        lines.append(f"Cache: {cache_desc}")
        if proj.notes:
            lines.append(f"Notes: {proj.notes}")
        self.sel_details_label.setText("\n".join(lines))
        self._sel_actions_widget.setVisible(True)

    def _emit_load_selected(self) -> None:
        proj = self.selected_project()
        if proj is not None:
            self.project_load_requested.emit(proj)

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
        self.select_project_id(updated.id)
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
        self.select_project_id(proj.id)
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
            if self._selected_project_id == proj.id:
                self._selected_project_id = None
            self.refresh()
            self.project_deleted.emit(proj.id)
            if delete_cache and cache_res is not None:
                self.status_message.emit(
                    f"Removed project '{proj.name}' and freed {projects.format_bytes(cache_res.freed_bytes)}."
                )
            else:
                self.status_message.emit(f"Removed project '{proj.name}' (local cache kept).")
