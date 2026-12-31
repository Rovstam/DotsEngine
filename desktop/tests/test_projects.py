"""Unit and headless Qt integration tests for desktop/projects.py, projects_ui.py, and db helpers."""
from __future__ import annotations

import ast
import hashlib
import json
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

from PySide6.QtWidgets import QApplication, QMessageBox

import cache
import config
import db
import projects
import projects_ui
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


class TestDecoupling(unittest.TestCase):
    def test_projects_module_is_stdlib_only_at_top_level(self):
        imports = _top_level_imports(DESKTOP_DIR / "projects.py")
        forbidden = {"PySide6", "numpy", "soundfile", "sounddevice", "torch", "config", "db", "cache", "ui", "scope", "scan"}
        self.assertEqual(imports & forbidden, set())

    def test_projects_ui_only_imports_pyside6_and_projects(self):
        imports = _top_level_imports(DESKTOP_DIR / "projects_ui.py")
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


class TestProjectsCore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.projects_dir = self.root / "projects"
        self.cache_root = self.root / "cache"
        self.deleted_shas: list[str] = []
        self.store = projects.ProjectStore(
            self.projects_dir,
            self.cache_root,
            db_delete_fn=self._fake_db_delete,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _fake_db_delete(self, sha: str) -> int:
        self.deleted_shas.append(sha)
        return 1

    def test_format_bytes(self):
        self.assertEqual(projects.format_bytes(0), "0 B")
        self.assertEqual(projects.format_bytes(512), "512 B")
        self.assertEqual(projects.format_bytes(1024), "1.00 KB")
        self.assertEqual(projects.format_bytes(12 * 1024 + 400), "12.4 KB")
        self.assertEqual(projects.format_bytes(48 * 1024 * 1024), "48.0 MB")
        self.assertEqual(projects.format_bytes(int(1.25 * 1024 ** 3)), "1.25 GB")

    def test_safe_project_id_rejects_traversal(self):
        self.assertEqual(projects.safe_project_id("my-proj_123"), "my-proj_123")
        for bad in ("", " ", "../evil", "a/b", "a\\b", "UpperCase", "bad id", "a..b"):
            with self.assertRaises(ValueError):
                projects.safe_project_id(bad)

    def test_crud_and_corrupt_json_resilience(self):
        p1 = self.store.create_project("First Song", notes="intro")
        p2 = self.store.create_project("Second Song", audio_path="/music/two.wav", song_sha="a" * 64)
        self.assertEqual(len(self.store.list_projects()), 2)
        self.assertIsNotNone(self.store.get_project(p1.id))

        # Write corrupt JSON and temp file; list_projects should skip both cleanly.
        (self.projects_dir / "broken.json").write_text("{not valid json", encoding="utf-8")
        (self.projects_dir / ".tmp-ignored.json").write_text(json.dumps(p1.to_dict()), encoding="utf-8")
        listed = self.store.list_projects()
        self.assertEqual({p.id for p in listed}, {p1.id, p2.id})

        renamed = self.store.rename_project(p1.id, "Renamed First")
        self.assertEqual(renamed.name, "Renamed First")
        self.assertEqual(self.store.get_project(p1.id).name, "Renamed First")

        with self.assertRaises(ValueError):
            self.store.rename_project(p1.id, "   ")

        removed, cache_res = self.store.delete_project(p2.id, delete_cache=False)
        self.assertTrue(removed)
        self.assertIsNone(cache_res)
        self.assertIsNone(self.store.get_project(p2.id))

    def test_inspect_and_delete_cache_across_models_and_subdirs(self):
        sha = "abcdef0123456789" * 4
        audio_file = self.root / "source.wav"
        audio_file.write_bytes(b"original-audio-data")

        # Populate two models with Stage-1, dynamic, stage2, tags, incomplete, and .tmp dirs
        m1_dir = self.cache_root / "htdemucs_6s" / sha
        (m1_dir / "dynamic").mkdir(parents=True)
        (m1_dir / "stage2" / "k1").mkdir(parents=True)
        (m1_dir / "tags").mkdir(parents=True)
        (m1_dir / "drums.flac").write_bytes(b"x" * 1000)
        (m1_dir / "dynamic" / "drums_low.flac").write_bytes(b"y" * 500)
        (m1_dir / "stage2" / "k1" / "lead.flac").write_bytes(b"z" * 400)
        (m1_dir / "tags" / "other.json").write_bytes(b"{}")

        m1_inc = self.cache_root / "htdemucs_6s" / f"{sha}.incomplete-123"
        m1_inc.mkdir(parents=True)
        (m1_inc / "partial.flac").write_bytes(b"p" * 200)

        m1_tmp = self.cache_root / "htdemucs_6s" / f".tmp-{sha[:16]}-abc"
        m1_tmp.mkdir(parents=True)
        (m1_tmp / "work.flac").write_bytes(b"w" * 300)

        m2_dir = self.cache_root / "htdemucs" / sha
        m2_dir.mkdir(parents=True)
        (m2_dir / "bass.flac").write_bytes(b"b" * 600)

        # Unrelated song must stay untouched
        other_sha = "1" * 64
        other_dir = self.cache_root / "htdemucs_6s" / other_sha
        other_dir.mkdir(parents=True)
        (other_dir / "drums.flac").write_bytes(b"o" * 100)

        proj = self.store.create_project("Cleanup Test", audio_path=str(audio_file), song_sha=sha)
        info = self.store.inspect_cache(proj)
        self.assertTrue(info.has_cache)
        self.assertEqual(set(info.models), {"htdemucs", "htdemucs_6s"})
        self.assertEqual(len(info.directories), 4)
        self.assertEqual(info.total_bytes, 1000 + 500 + 400 + 2 + 200 + 300 + 600)

        res = self.store.delete_project_cache(proj)
        self.assertTrue(res.ok)
        self.assertEqual(res.removed_dirs, 4)
        self.assertEqual(res.freed_bytes, info.total_bytes)
        self.assertEqual(res.db_rows_deleted, 1)
        self.assertEqual(self.deleted_shas, [sha])

        self.assertFalse(m1_dir.exists())
        self.assertFalse(m1_inc.exists())
        self.assertFalse(m1_tmp.exists())
        self.assertFalse(m2_dir.exists())
        self.assertTrue(other_dir.exists())
        self.assertTrue(audio_file.is_file())
        self.assertIsNotNone(self.store.get_project(proj.id))

    def test_resolve_sha_from_audio_file_when_song_sha_empty(self):
        audio_file = self.root / "track.wav"
        payload = b"hello-audio-bytes"
        audio_file.write_bytes(payload)
        sha = hashlib.sha256(payload).hexdigest()

        model_dir = self.cache_root / "htdemucs_6s" / sha
        model_dir.mkdir(parents=True)
        (model_dir / "drums.flac").write_bytes(b"d" * 256)

        proj = self.store.create_project("Unlinked SHA", audio_path=str(audio_file), song_sha="")
        self.assertFalse(self.store.inspect_cache(proj, hash_file_if_needed=False).has_cache)
        info = self.store.inspect_cache(proj, hash_file_if_needed=True)
        self.assertTrue(info.has_cache)
        self.assertEqual(info.song_sha, sha)

        res = self.store.delete_project_cache(proj, hash_file_if_needed=True)
        self.assertTrue(res.ok)
        self.assertEqual(res.removed_dirs, 1)
        self.assertFalse(model_dir.exists())
        self.assertTrue(audio_file.is_file())

    def test_projects_sharing_sha(self):
        sha = "c" * 64
        p1 = self.store.create_project("One", song_sha=sha)
        p2 = self.store.create_project("Two", song_sha=sha)
        self.store.create_project("Three", song_sha="d" * 64)

        shared = self.store.projects_sharing_sha(sha, exclude_id=p1.id)
        self.assertEqual([p.id for p in shared], [p2.id])


class TestDbHelpers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "dotsengine.sqlite3"
        self._orig_db = config.DB_PATH
        config.DB_PATH = self.db_path

    def tearDown(self):
        config.DB_PATH = self._orig_db
        self.tmp.cleanup()

    def test_missing_db_does_not_create_file(self):
        self.assertFalse(self.db_path.exists())
        self.assertEqual(db.delete_song_records("a" * 64), 0)
        self.assertEqual(db.find_song_hashes_by_path("C:/song.wav"), [])
        self.assertFalse(self.db_path.exists())

    def test_delete_song_records_cascades_and_lookup_works(self):
        db.init_db()
        sha = "e" * 64
        db.record_song(
            sha,
            "C:/music/test.wav",
            "Test Song",
            12.3,
            "htdemucs_6s",
            "2026-01-01T00:00:00Z",
            [("drums", "drums.flac"), ("bass", "bass.flac")],
        )
        self.assertEqual(db.find_song_hashes_by_path("C:/music/test.wav"), [sha])
        deleted = db.delete_song_records(sha)
        self.assertEqual(deleted, 1)
        self.assertEqual(db.find_song_hashes_by_path("C:/music/test.wav"), [])


class TestProjectsUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _ensure_qapp()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = projects.ProjectStore(self.root / "projects", self.root / "cache")

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_project_dialog_autofill_and_validation(self):
        dlg = projects_ui.NewProjectDialog()
        dlg.audio_edit.setText("C:/music/MyTrack.wav")
        self.assertEqual(dlg.name_edit.text(), "MyTrack")
        dlg.audio_edit.setText("C:/music/OtherTrack.flac")
        self.assertEqual(dlg.name_edit.text(), "OtherTrack")
        dlg.name_edit.setText("Custom Name")
        dlg.audio_edit.setText("C:/music/Third.mp3")
        self.assertEqual(dlg.name_edit.text(), "Custom Name")
        vals = dlg.values()
        self.assertEqual(vals["name"], "Custom Name")
        self.assertEqual(vals["audio_path"], "C:/music/Third.mp3")
        self.assertTrue(vals["load_now"])

    def test_widget_filter_and_delete_cache_and_guard(self):
        sha = "f" * 64
        cdir = self.root / "cache" / "htdemucs_6s" / sha
        cdir.mkdir(parents=True)
        (cdir / "drums.flac").write_bytes(b"a" * 2048)

        p1 = self.store.create_project("Alpha Mix", song_sha=sha)
        p2 = self.store.create_project("Beta Mix", song_sha="9" * 64)

        w = projects_ui.ProjectsWidget(self.store, active_project_id=p1.id)
        self.assertEqual(w.table.rowCount(), 2)
        w.search_edit.setText("Beta")
        self.assertEqual(w.table.rowCount(), 1)
        self.assertEqual(w.selected_project().id, p2.id)
        w.search_edit.setText("")
        self.assertEqual(w.table.rowCount(), 2)
        w._select_project_id(p1.id)

        # Guard blocks deletion when returning False
        w._can_delete_cache_fn = lambda _p: (False, "Busy scanning")
        with mock.patch.object(QMessageBox, "warning") as warn_mock:
            self.assertIsNone(w.delete_selected_cache(confirm=True))
            warn_mock.assert_called_once()
        self.assertTrue(cdir.exists())

        # Allow deletion and confirm
        w._can_delete_cache_fn = None
        emitted: list[projects.CacheDeleteResult] = []
        w.project_cache_deleted.connect(emitted.append)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            res = w.delete_selected_cache(confirm=True)
        self.assertIsNotNone(res)
        self.assertTrue(res.ok)
        self.assertFalse(cdir.exists())
        self.assertEqual(len(emitted), 1)


class TestMainWindowProjectsIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _ensure_qapp()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._orig_cache_root = config.CACHE_ROOT
        self._orig_db_path = config.DB_PATH
        self._orig_projects_dir = config.PROJECTS_DIR
        self._orig_settings_path = config.SETTINGS_PATH
        config.CACHE_ROOT = self.root / "cache"
        config.DB_PATH = config.CACHE_ROOT / "dotsengine.sqlite3"
        config.PROJECTS_DIR = self.root / "projects"
        config.SETTINGS_PATH = self.root / "settings.json"
        self.win = ui.MainWindow(initial_model="htdemucs_6s")

    def tearDown(self):
        self.win.close()
        config.CACHE_ROOT = self._orig_cache_root
        config.DB_PATH = self._orig_db_path
        config.PROJECTS_DIR = self._orig_projects_dir
        config.SETTINGS_PATH = self._orig_settings_path
        self.tmp.cleanup()

    def test_toolbar_buttons_and_state_roundtrip_and_cache_delete_unloads(self):
        self.assertTrue(hasattr(self.win, "projects_btn"))
        self.assertTrue(hasattr(self.win, "new_project_btn"))

        sha = "2" * 64
        sr = 44100
        n = 1024
        stems = ("drums", "bass")
        mono = [np.zeros(n, dtype=np.float32) for _ in stems]
        stereo = [np.zeros((n, 2), dtype=np.float32) for _ in stems]
        song = cache.Song(
            sha=sha,
            path=str(self.root / "demo.wav"),
            title="Demo",
            sr=sr,
            duration=n / float(sr),
            stems=stems,
            mono=mono,
            stereo=stereo,
            model="htdemucs_6s",
        )

        # Create cache dir & DB row
        cdir = config.CACHE_ROOT / "htdemucs_6s" / sha
        cdir.mkdir(parents=True)
        (cdir / "drums.flac").write_bytes(b"d" * 512)
        db.init_db()
        db.record_song(
            sha,
            song.path,
            song.title,
            song.duration,
            song.model,
            "2026-01-01T00:00:00Z",
            [("drums", "drums.flac"), ("bass", "bass.flac")],
        )

        proj = self.win._project_store.create_project("Demo Project", audio_path=song.path)
        self.win._current_project = proj
        with mock.patch.object(ui, "Player", return_value=None):
            self.win._set_song(song)
            self.win.volume.setValue(42)
            self.win.scope.set_box_order([1, 0])
            self.win.scope.update_boxes_fields([0], {"render_mode": "glow"})
            self.win._mute_btns[0].setChecked(True)
            saved = self.win.save_current_project(silent=True)
            self.assertIsNotNone(saved)
            self.assertEqual(saved.song_sha, sha)
            self.assertEqual(saved.state["volume"], 42)
            self.assertEqual(saved.state["box_order"], ["bass", "drums"])
            self.assertEqual(saved.state["mute"], ["drums"])

            # Reset UI state and apply saved project state
            self.win.volume.setValue(80)
            self.win.scope.set_box_order([0, 1])
            self.win.scope.update_boxes_fields([0], {"render_mode": "line"})
            self.win._mute_btns[0].setChecked(False)
            self.win._apply_project_state(saved.state)
            self.assertEqual(self.win.volume.value(), 42)
            self.assertEqual(self.win.scope.box_order(), [1, 0])
            self.assertEqual(self.win.scope.box_style(0).render_mode, "glow")
            self.assertTrue(self.win._mute[0])

        # Deleting local cache should remove cache dirs, DB rows, and unload active song
        res = self.win._project_store.delete_project_cache(saved)
        self.assertTrue(res.ok)
        self.assertFalse(cdir.exists())
        self.assertEqual(db.find_song_hashes_by_path(song.path), [])
        self.win._on_project_cache_deleted(res)
        self.assertIsNone(self.win.song)
        self.assertIn("[Demo Project]", self.win.title_label.text())

    def test_load_empty_project_unloads_active_song_and_saves_previous(self):
        sr = 44100
        n = 512
        stems = ("drums", "bass")
        song = cache.Song(
            sha="3" * 64,
            path=str(self.root / "proj_a.wav"),
            title="Song A",
            sr=sr,
            duration=n / float(sr),
            stems=stems,
            mono=[np.zeros(n, dtype=np.float32) for _ in stems],
            stereo=[np.zeros((n, 2), dtype=np.float32) for _ in stems],
            model="htdemucs_6s",
        )
        proj_a = self.win._project_store.create_project("Project A", audio_path=song.path)
        proj_b = self.win._project_store.create_project(
            "Project B",
            audio_path="",
            state={"volume": 27, "scope_columns": 2},
        )
        self.win._current_project = proj_a
        with mock.patch.object(ui, "Player", return_value=None):
            self.win._set_song(song)
            self.win.volume.setValue(65)
            self.win.load_project(proj_b)

        self.assertIsNone(self.win.song)
        self.assertEqual(self.win._current_project.id, proj_b.id)
        self.assertEqual(self.win.volume.value(), 27)
        self.assertEqual(self.win.settings["scope_columns"], 2)
        self.assertIn("[Project B]", self.win.title_label.text())
        reloaded_a = self.win._project_store.get_project(proj_a.id)
        reloaded_b = self.win._project_store.get_project(proj_b.id)
        self.assertEqual(reloaded_a.song_sha, "3" * 64)
        self.assertEqual(reloaded_a.state["volume"], 65)
        self.assertEqual(reloaded_b.song_sha, "")
        self.assertEqual(reloaded_b.audio_path, "")

    def test_defer_project_state_preserves_dynamic_state_until_dynamic_song(self):
        sr = 44100
        n = 512
        raw_stems = ("drums", "bass")
        dyn_stems = ("drums_low", "drums_high", "bass")
        raw_song = cache.Song(
            sha="4" * 64,
            path=str(self.root / "dyn.wav"),
            title="Dyn Song",
            sr=sr,
            duration=n / float(sr),
            stems=raw_stems,
            mono=[np.zeros(n, dtype=np.float32) for _ in raw_stems],
            stereo=[np.zeros((n, 2), dtype=np.float32) for _ in raw_stems],
            model="htdemucs_6s",
        )
        dyn_song = cache.Song(
            sha="4" * 64,
            path=raw_song.path,
            title="Dyn Song",
            sr=sr,
            duration=n / float(sr),
            stems=dyn_stems,
            mono=[np.zeros(n, dtype=np.float32) for _ in dyn_stems],
            stereo=[np.zeros((n, 2), dtype=np.float32) for _ in dyn_stems],
            model="htdemucs_6s",
        )
        desired_state = {
            "volume": 33,
            "box_order": ["bass", "drums_high", "drums_low"],
            "box_styles": {"drums_high": {"render_mode": "sparks"}},
            "mute": ["drums_low"],
        }
        proj = self.win._project_store.create_project(
            "Dynamic Proj",
            audio_path=raw_song.path,
            song_sha=raw_song.sha,
            model_name="htdemucs_6s",
            dynamic_stems=True,
            state=desired_state,
        )
        self.win._current_project = proj
        self.win._pending_project_state = dict(desired_state)

        with mock.patch.object(ui, "Player", return_value=None):
            # Initial raw song load while dynamic analysis is about to start
            self.win._set_song(raw_song, defer_project_state=True)
            self.assertIsNotNone(self.win._pending_project_state)
            on_disk = self.win._project_store.get_project(proj.id)
            self.assertEqual(on_disk.state["box_order"], ["bass", "drums_high", "drums_low"])

            # Subsequent dynamic song load applies the deferred state and clears it
            self.win._set_song(dyn_song)
            self.assertIsNone(self.win._pending_project_state)
            self.assertEqual(self.win.volume.value(), 33)
            self.assertEqual(self.win.scope.box_order(), [2, 1, 0])
            self.assertEqual(self.win.scope.box_style(1).render_mode, "sparks")
            self.assertTrue(self.win._mute[0])


if __name__ == "__main__":
    unittest.main()
