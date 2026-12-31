"""Tests for desktop/player.py, desktop/scope.py, desktop/ui.py, and desktop/main.py."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np

DESKTOP_DIR = Path(__file__).resolve().parents[1]
if str(DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(DESKTOP_DIR))

from PySide6.QtWidgets import QApplication

import config
import main as app_main
import player
import scope
import ui


def _get_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


class _FakeOutputStream:
    def __init__(self, samplerate, blocksize, channels, dtype, latency, callback, device=None):
        self.samplerate = samplerate
        self.blocksize = blocksize
        self.channels = channels
        self.dtype = dtype
        self.latency = 0.01
        self.callback = callback
        self.device = device
        self.active = True
        self.started = False
        self.aborted = False
        self.closed = False

    def start(self):
        self.started = True

    def abort(self):
        self.aborted = True

    def close(self):
        self.closed = True
        self.active = False


class TestPlayer(unittest.TestCase):
    def test_ramp(self):
        sr = 1000
        # Constant gain
        buf = np.empty(10, dtype=np.float32)
        end = player._ramp(buf, 0.5, 0.5, sr)
        self.assertAlmostEqual(end, 0.5)
        np.testing.assert_allclose(buf, 0.5)

        # Full ramp completing within buffer (GAIN_RAMP_MS=8 -> ramp_n=8 at 1000 Hz)
        buf2 = np.empty(12, dtype=np.float32)
        end2 = player._ramp(buf2, 0.0, 1.0, sr)
        self.assertAlmostEqual(end2, 1.0)
        self.assertAlmostEqual(float(buf2[7]), 1.0, places=5)
        np.testing.assert_allclose(buf2[8:], 1.0)

        # Partial ramp across blocks (each call ramps from current toward target over ramp_n)
        buf3 = np.empty(4, dtype=np.float32)
        mid = player._ramp(buf3, 0.0, 1.0, sr)
        self.assertAlmostEqual(mid, 0.5, places=5)
        buf4 = np.empty(4, dtype=np.float32)
        end4 = player._ramp(buf4, mid, 1.0, sr)
        self.assertGreater(end4, mid)
        self.assertAlmostEqual(end4, 0.75, places=5)

    def test_player_empty_stems_raises(self):
        with mock.patch.object(player.sd, "OutputStream", _FakeOutputStream):
            with self.assertRaises(ValueError):
                player.Player([], 44100)

    def test_player_callback_12_and_4_stems(self):
        for n_stems in (12, 4):
            with self.subTest(n_stems=n_stems):
                frames = 200
                stems = [np.full((frames, 2), 0.15, dtype=np.float32) for _ in range(n_stems)]
                with mock.patch.object(player.sd, "OutputStream", _FakeOutputStream):
                    p = player.Player(stems, 1000)
                self.addCleanup(p.close)

                self.assertEqual(p.num_stems, n_stems)
                with self.assertRaises(ValueError):
                    p.set_gains([1.0] * (n_stems - 1))

                p.set_volume(1.0)
                p.play()

                # Summing & clamping to +/-1.0 (12 * 0.15 = 1.8 -> clamped to 1.0)
                out = np.zeros((100, 2), dtype=np.float32)
                p._callback(out, 100, None, 0)
                expected = min(1.0, n_stems * 0.15)
                np.testing.assert_allclose(out, expected, atol=1e-5)

                # Mute/solo gain ramp while playing (exercises stereo broadcast (n, 2))
                gains = [1.0] + [0.0] * (n_stems - 1)
                p.set_gains(gains)
                out2 = np.zeros((20, 2), dtype=np.float32)
                p._callback(out2, 20, None, 0)
                # After ramp completes (8 samples at 1000 Hz), only stem 0 contributes
                np.testing.assert_allclose(out2[10:], 0.15, atol=1e-5)

                # Seek while playing applies on next callback
                p.seek(50)
                self.assertEqual(p.position(), 50)
                out3 = np.zeros((160, 2), dtype=np.float32)
                p._callback(out3, 160, None, 0)
                self.assertFalse(p.playing)
                self.assertTrue(p.consume_ended())
                self.assertFalse(p.consume_ended())

                # Seek while paused applies immediately
                p.seek(10)
                self.assertEqual(p.position(), 10)

                # Volume scaling
                p.set_volume(0.5)
                p.set_gains([1.0] + [0.0] * (n_stems - 1))
                p.play()
                out4 = np.zeros((10, 2), dtype=np.float32)
                p._callback(out4, 10, None, 0)
                np.testing.assert_allclose(out4, 0.075, atol=1e-5)

    def test_player_reopen_preserves_state(self):
        stems = [np.full((500, 2), 0.25, dtype=np.float32) for _ in range(4)]
        with mock.patch.object(player.sd, "OutputStream", _FakeOutputStream) as _cls, \
             mock.patch.object(player, "refresh_audio_backend") as mock_refresh:
            p = player.Player(stems, 1000)
            self.addCleanup(p.close)

            old_stream = p._stream
            p.set_volume(0.6)
            p.set_gains([1.0, 0.0, 0.5, 1.0])
            p.seek(120)
            p.play()

            p.reopen(refresh=True)

            self.assertTrue(old_stream.aborted)
            self.assertTrue(old_stream.closed)
            self.assertFalse(old_stream.active)
            mock_refresh.assert_called_once_with()
            self.assertIsNot(p._stream, old_stream)
            self.assertTrue(p._stream.started)
            self.assertTrue(p._stream.active)
            self.assertTrue(p.playing)
            self.assertEqual(p.volume, 0.6)
            self.assertEqual(p.gains, [1.0, 0.0, 0.5, 1.0])
            # reopen() captures position() (120 - 10 latency = 110) and restores _pos = 110;
            # while playing, position() subtracts latency_frames (0.01 * 1000 = 10) again.
            self.assertEqual(p._pos, 110)
            self.assertEqual(p.position(), 100)

    def test_player_reopen_retry_after_failure(self):
        stems = [np.full((500, 2), 0.25, dtype=np.float32) for _ in range(4)]
        attempts = {"count": 0}

        def flaky_stream(*args, **kwargs):
            attempts["count"] += 1
            if attempts["count"] == 2:
                raise RuntimeError("bluetooth busy")
            return _FakeOutputStream(*args, **kwargs)

        with mock.patch.object(player.sd, "OutputStream", side_effect=flaky_stream), \
             mock.patch.object(player, "refresh_audio_backend"):
            p = player.Player(stems, 1000)
            self.addCleanup(p.close)

            p.seek(150)
            p.play()

            # First reopen fails mid-handshake
            with self.assertRaises(RuntimeError):
                p.reopen(refresh=True)

            self.assertIsNone(p._stream)
            self.assertFalse(p.is_stream_active())
            self.assertFalse(p.playing)
            # position() must not crash while disconnected and must keep saved pos (150 - 10 = 140)
            self.assertEqual(p.position(), 140)

            # Second reopen succeeds and restores playing=True and pos
            p.reopen(refresh=True)
            self.assertIsNotNone(p._stream)
            self.assertTrue(p.is_stream_active())
            self.assertTrue(p.playing)
            self.assertEqual(p._pos, 140)
            self.assertEqual(p.position(), 130)

    def test_default_output_endpoint_id_safe(self):
        result = player.default_output_endpoint_id()
        self.assertTrue(result is None or isinstance(result, str))


class TestScope(unittest.TestCase):
    def test_stem_tracer_silence(self):
        sr = 44100
        mono = np.zeros(sr, dtype=np.float32)
        tracer = scope.StemTracer(mono, sr, window_ms=30, center=True)
        tracer.update(sr // 2, 1.0 / 60.0)
        self.assertLess(tracer.env, config.GAIN_FLOOR)
        np.testing.assert_array_equal(tracer.norm, 0.0)

    def test_stem_tracer_sine_220hz(self):
        sr = 44100
        freq = 220.0
        t = np.arange(sr, dtype=np.float32) / sr
        mono = (0.5 * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)
        tracer = scope.StemTracer(mono, sr, window_ms=30, center=True)
        for step in range(3):
            tracer.update(sr // 4 + step * 512, 1.0 / 60.0)
        expected_period = sr / freq
        self.assertGreater(tracer.period, 0)
        self.assertAlmostEqual(tracer.period, expected_period, delta=expected_period * 0.1)
        self.assertGreaterEqual(float(np.min(tracer.norm)), -1.0)
        self.assertLessEqual(float(np.max(tracer.norm)), 1.0)


class TestSettingsAndArgs(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.settings_path = Path(self._tmp.name) / "settings.json"
        patcher = mock.patch.object(config, "SETTINGS_PATH", self.settings_path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_load_and_save_settings(self):
        # Missing file returns defaults
        self.assertEqual(ui.load_settings(), ui.DEFAULT_SETTINGS)

        # Save and reload
        custom = {
            "model_name": "htdemucs",
            "scope_columns": 3,
            "scope_window_ms": 50,
            "scope_center": False,
            "scope_line_colors": True,
            "deformer_overlap": 0.5,
            "scan_threads": 2,
            "dynamic_stems": False,
        }
        ui.save_settings(custom)
        self.assertEqual(ui.load_settings(), custom)

        # Clamping and unknown model fallback
        self.settings_path.write_text(
            json.dumps({
                "model_name": "bogus_model",
                "scope_columns": 999,
                "scope_window_ms": -5,
                "deformer_overlap": -1.0,
                "scan_threads": 0,
            }),
            encoding="utf-8",
        )
        loaded = ui.load_settings()
        self.assertEqual(loaded["model_name"], config.MODEL_NAME)
        self.assertEqual(loaded["scope_columns"], config.SCOPE_COLUMNS_MAX)
        self.assertEqual(loaded["scope_window_ms"], config.SCOPE_WINDOW_MS_MIN)
        self.assertEqual(loaded["deformer_overlap"], 0.0)
        self.assertEqual(loaded["scan_threads"], config.SCAN_THREADS_MIN)

        # Upper clamping for deformer_overlap and scan_threads
        self.settings_path.write_text(
            json.dumps({
                "deformer_overlap": 5.0,
                "scan_threads": 999,
            }),
            encoding="utf-8",
        )
        loaded_high = ui.load_settings()
        self.assertEqual(loaded_high["deformer_overlap"], 0.75)
        self.assertEqual(loaded_high["scan_threads"], config.SCAN_THREADS_MAX)

        # Corrupt JSON recovers to defaults
        self.settings_path.write_text("{not valid json", encoding="utf-8")
        self.assertEqual(ui.load_settings(), ui.DEFAULT_SETTINGS)

    def test_parse_args(self):
        args = app_main.parse_args([])
        self.assertIsNone(args.model)
        self.assertIsNone(args.song)

        args2 = app_main.parse_args(["--model", "htdemucs_6s", "track.wav"])
        self.assertEqual(args2.model, "htdemucs_6s")
        self.assertEqual(args2.song, "track.wav")


class TestOffscreenUI(unittest.TestCase):
    def setUp(self):
        self._app = _get_qapp()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        for attr, value in (
            ("SETTINGS_PATH", root / "settings.json"),
            ("CACHE_ROOT", root / "cache"),
            ("DB_PATH", root / "cache" / "dotsengine.sqlite3"),
        ):
            p = mock.patch.object(config, attr, value)
            p.start()
            self.addCleanup(p.stop)

    def test_main_window_model_switching_rebuilds_buttons(self):
        window = ui.MainWindow()
        self.addCleanup(window.close)

        for model_name, expected_count in (
            ("deformer_s", 12),
            ("htdemucs", 4),
            ("htdemucs_6s", 6),
            ("deformer_s", 12),
        ):
            idx = window.model_combo.findData(model_name)
            self.assertGreaterEqual(idx, 0)
            window.model_combo.setCurrentIndex(idx)
            self._app.processEvents()
            self.assertEqual(len(window._mute_btns), expected_count)
            self.assertEqual(len(window._solo_btns), expected_count)

    def test_settings_dialog_preserves_model_name(self):
        settings = dict(ui.DEFAULT_SETTINGS)
        settings["model_name"] = "htdemucs_6s"
        settings["deformer_overlap"] = 0.5
        settings["scan_threads"] = 2
        dlg = ui.SettingsDialog(settings)
        self.addCleanup(dlg.close)
        vals = dlg.values()
        self.assertEqual(vals["model_name"], "htdemucs_6s")
        self.assertEqual(vals["deformer_overlap"], 0.5)
        self.assertEqual(vals["scan_threads"], 2)

    def test_main_window_auto_switches_audio_device(self):
        window = ui.MainWindow()
        self.addCleanup(window.close)

        fake_player = mock.Mock()
        fake_player.is_stream_active.return_value = True
        fake_player.position.return_value = 0
        fake_player.consume_ended.return_value = False
        window.song = mock.Mock()
        window.player = fake_player
        window._audio_endpoint_id = "speakers-id"
        window._last_device_check = 0.0

        with mock.patch.object(ui, "default_output_endpoint_id", return_value="bluetooth-id"):
            window._check_audio_device(config.AUDIO_DEVICE_POLL_S + 0.1)

        fake_player.reopen.assert_called_once_with(refresh=True)
        self.assertEqual(window._audio_endpoint_id, "bluetooth-id")
        self.assertIn("switched", window.status.currentMessage().lower())


if __name__ == "__main__":
    unittest.main()
