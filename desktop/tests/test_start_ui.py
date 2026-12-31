"""Unit and headless Qt integration tests for desktop/start_ui.py and MainWindow integration."""
from __future__ import annotations

import ast
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

DESKTOP_DIR = Path(__file__).resolve().parents[1]
if str(DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(DESKTOP_DIR))

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

import cache
import config
import projects
import start_ui
import ui


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _top_level_imports(py_path: Path) -> set[str]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                names.add(node.module.split(".")[0])
    return names


def _click_tile(tile: start_ui.TileBox, *, double: bool = False) -> None:
    pos = QPointF(tile.width() / 2.0, tile.height() / 2.0)
    if double:
        ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonDblClick,
            pos,
            pos,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        tile.mouseDoubleClickEvent(ev)
    else:
        ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            pos,
            pos,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        tile.mousePressEvent(ev)


def _make_fake_song(tmp_dir: Path, title: str = "Test Song", sha: str = "b" * 64) -> cache.Song:
    sr = 22050
    frames = sr // 2
    stems = ["drums", "bass", "other", "vocals"]
    stereo = [np.zeros((frames, 2), dtype=np.float32) for _ in stems]
    mono = [np.zeros((frames,), dtype=np.float32) for _ in stems]
    audio_file = tmp_dir / "test.wav"
    audio_file.write_bytes(b"RIFF0000WAVE")
    return cache.Song(
        sha=sha,
        path=str(audio_file),
        title=title,
        duration=frames / float(sr),
        model="htdemucs",
        sr=sr,
        stems=stems,
        stereo=stereo,
        mono=mono,
    )


class TestStartUIDecoupling(unittest.TestCase):
    def test_start_ui_imports_only_allowed_modules(self):
        imports = _top_level_imports(DESKTOP_DIR / "start_ui.py")
        forbidden = {
            "scan",
            "dynamic",
            "stage2",
            "tagger",
            "player",
            "scope",
            "ui",
            "cache",
            "db",
            "config",
            "sub_instruments",
            "llm_director",
        }
        self.assertEqual(imports & forbidden, set())
        self.assertIn("PySide6", imports)
        self.assertIn("projects", imports)


class TestStartScreenWidget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _ensure_qapp()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.projects_dir = self.root / "projects"
        self.cache_root = self.root / "cache"
        self.deleted_shas: list[str] = []
        self.store = projects.ProjectStore(
            self.projects_dir,
            self.cache_root,
            db_delete_fn=lambda sha: (self.deleted_shas.append(sha) or 1),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _create_cache_dir(self, sha: str, model: str = "htdemucs_6s", size_bytes: int = 2048) -> Path:
        d = self.cache_root / model / sha
        d.mkdir(parents=True, exist_ok=True)
        (d / "drums.flac").write_bytes(b"x" * size_bytes)
        (d / "meta.json").write_text("{}", encoding="utf-8")
        return d

    def test_default_action_boxes_emit_signals(self):
        w = start_ui.StartScreenWidget(self.store)
        self.assertEqual(
            list(w._action_tiles.keys()),
            ["new_project", "load_project", "open_audio"],
        )

        emitted: list[str] = []
        w.action_triggered.connect(emitted.append)
        w.new_project_requested.connect(lambda: emitted.append("sig:new"))
        w.load_projects_requested.connect(lambda: emitted.append("sig:load"))
        w.open_audio_requested.connect(lambda: emitted.append("sig:open"))

        _click_tile(w._action_tiles["new_project"])
        _click_tile(w._action_tiles["load_project"])
        _click_tile(w._action_tiles["open_audio"])

        self.assertEqual(
            emitted,
            ["new_project", "sig:new", "load_project", "sig:load", "open_audio", "sig:open"],
        )
        w.deleteLater()

    def test_custom_action_boxes_and_extensible_side_sections(self):
        w = start_ui.StartScreenWidget(self.store)
        custom = [
            start_ui.ActionBoxSpec(key="demo", title="Demo", subtitle="Try demo", glyph="*", accent=True),
        ]
        w.set_action_boxes(custom)
        self.assertEqual(list(w._action_tiles.keys()), ["demo"])

        sec = w.add_side_section("extra", "Extra Tool", QLabel("Hello"), insert_index=0)
        self.assertIsNotNone(w.side_section("extra"))
        self.assertEqual(sec.title, "Extra Tool")
        self.assertTrue(w.remove_side_section("extra"))
        self.assertIsNone(w.side_section("extra"))
        self.assertFalse(w.remove_side_section("missing"))
        w.deleteLater()

    def test_project_boxes_select_double_click_and_delete_cache(self):
        sha = "a" * 64
        cache_dir = self._create_cache_dir(sha, size_bytes=4096)
        proj = self.store.create_project("Night Drive", audio_path="/audio/night.wav", song_sha=sha)

        allow_delete = [False]
        w = start_ui.StartScreenWidget(
            self.store,
            can_delete_cache_fn=lambda _p: (allow_delete[0], "Busy right now"),
        )
        self.assertIn(proj.id, w._project_tiles)
        tile = w._project_tiles[proj.id]
        badge = tile.findChild(QLabel, "CacheBadge")
        self.assertIsNotNone(badge)
        self.assertNotEqual(badge.text(), "No cache")

        # Single click selects and populates details panel
        _click_tile(tile)
        self.assertEqual(w.selected_project().id, proj.id)
        self.assertIn("Night Drive", w.sel_summary_label.text())
        self.assertIn("night.wav", w.sel_details_label.text())

        # Double click emits project_load_requested
        loaded: list[projects.Project] = []
        w.project_load_requested.connect(loaded.append)
        _click_tile(tile, double=True)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].id, proj.id)

        # Cache delete blocked by guard
        with mock.patch.object(QMessageBox, "warning") as warn_mock:
            res = w.delete_selected_cache(confirm=False)
            self.assertIsNone(res)
            warn_mock.assert_called_once()
        self.assertTrue(cache_dir.exists())

        # Allow cache delete and verify badge updates to "No cache"
        allow_delete[0] = True
        deleted_events: list[projects.CacheDeleteResult] = []
        w.project_cache_deleted.connect(deleted_events.append)
        res = w.delete_selected_cache(confirm=False)
        self.assertIsNotNone(res)
        self.assertTrue(res.ok)
        self.assertFalse(cache_dir.exists())
        self.assertEqual(len(deleted_events), 1)

        updated_tile = w._project_tiles[proj.id]
        updated_badge = updated_tile.findChild(QLabel, "CacheBadge")
        self.assertIsNotNone(updated_badge)
        self.assertEqual(updated_badge.text(), "No cache")
        w.deleteLater()


class TestMainWindowStartScreenIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _ensure_qapp()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = projects.ProjectStore(self.root / "projects", self.root / "cache")

    def tearDown(self):
        self.tmp.cleanup()

    def _make_window(self) -> ui.MainWindow:
        with (
            mock.patch.object(ui.projects, "default_store", return_value=self.store),
            mock.patch.object(ui.db, "init_db"),
            mock.patch.object(ui, "load_settings", return_value=dict(ui.DEFAULT_SETTINGS)),
            mock.patch.object(ui, "save_settings"),
            mock.patch.object(ui, "default_output_endpoint_id", return_value=None),
        ):
            win = ui.MainWindow()
        return win

    def test_starts_on_start_screen_and_syncs_side_settings(self):
        win = self._make_window()
        try:
            self.assertTrue(win.is_start_screen_visible())
            self.assertIsNotNone(win.start_screen.side_section("settings"))
            self.assertIsNotNone(win.start_screen.side_section("tools"))
            self.assertNotIn("resume_workspace", win.start_screen._action_tiles)

            with mock.patch.object(ui, "save_settings"):
                # Change model from Start Screen side panel
                idx = win._start_model_combo.findData("htdemucs")
                self.assertGreaterEqual(idx, 0)
                win._start_model_combo.setCurrentIndex(idx)
                self.assertEqual(win.settings["model_name"], "htdemucs")
                self.assertEqual(win.model_combo.currentData(), "htdemucs")

                # Toggle dynamic stems from Start Screen side panel
                want_dyn = not win.dynamic_check.isChecked()
                win._start_dynamic_check.setChecked(want_dyn)
                self.assertEqual(win.settings["dynamic_stems"], want_dyn)
                self.assertEqual(win.dynamic_check.isChecked(), want_dyn)

                # Change graphics quality from Start Screen side panel
                q_idx = win._start_quality_combo.findData("low")
                self.assertGreaterEqual(q_idx, 0)
                win._start_quality_combo.setCurrentIndex(q_idx)
                self.assertEqual(win.settings["graphics_quality"], "low")
        finally:
            win.close()
            win.deleteLater()

    def test_set_song_switches_to_workspace_and_home_returns_with_resume_box(self):
        win = self._make_window()
        try:
            song = _make_fake_song(self.root, title="My Track")
            with mock.patch.object(ui, "Player", return_value=None):
                win._set_song(song)
            self.assertFalse(win.is_start_screen_visible())
            self.assertIs(win.song, song)

            win.show_start_screen()
            self.assertTrue(win.is_start_screen_visible())
            self.assertIn("resume_workspace", win.start_screen._action_tiles)
            self.assertIs(win.song, song)

            _click_tile(win.start_screen._action_tiles["resume_workspace"])
            self.assertFalse(win.is_start_screen_visible())
        finally:
            win.close()
            win.deleteLater()

    def test_main_opens_maximized_and_fullscreen_restores_maximized(self):
        import main as app_main

        fake_app = mock.Mock()
        fake_app.exec.return_value = 0
        fake_win = mock.Mock()
        with (
            mock.patch.object(app_main, "setup_logging"),
            mock.patch("PySide6.QtWidgets.QApplication", return_value=fake_app),
            mock.patch("ui.MainWindow", return_value=fake_win),
        ):
            rc = app_main.main([])
        self.assertEqual(rc, 0)
        fake_win.showMaximized.assert_called_once()
        fake_win.show.assert_not_called()
        fake_win.showFullScreen.assert_not_called()

        win = self._make_window()
        try:
            with (
                mock.patch.object(win, "isFullScreen", side_effect=[False, True]),
                mock.patch.object(win, "isMaximized", return_value=True),
                mock.patch.object(win, "showFullScreen") as mock_fs,
                mock.patch.object(win, "showMaximized") as mock_max,
                mock.patch.object(win, "showNormal") as mock_norm,
            ):
                win.toggle_fullscreen()
                mock_fs.assert_called_once()
                win.toggle_fullscreen()
                mock_max.assert_called_once()
                mock_norm.assert_not_called()
        finally:
            win.close()
            win.deleteLater()

    def test_start_screen_and_workspace_do_not_overflow_after_opening_project(self):
        win = self._make_window()
        try:
            for i in range(6):
                self.store.create_project(f"Project {i} With A Long Title")
            active = self.store.create_project("Salvation Extended Mix Project")

            win.resize(1280, 720)
            win.show()
            self.app.processEvents()

            win.load_project(active)
            self.app.processEvents()
            self.assertLessEqual(win._workspace_page.minimumSizeHint().width(), 1280)

            win.show_start_screen()
            self.app.processEvents()
            self.assertLessEqual(win.minimumSizeHint().width(), 1280)
            left_rect = win.start_screen.left_pane.geometry()
            right_rect = win.start_screen.right_pane.geometry()
            self.assertLess(left_rect.right(), right_rect.left())
            self.assertLessEqual(right_rect.right(), win.width())
            self.assertLessEqual(
                win.start_screen._side_container.minimumSizeHint().width(),
                right_rect.width(),
            )
        finally:
            win.close()
            win.deleteLater()


if __name__ == "__main__":
    unittest.main()
