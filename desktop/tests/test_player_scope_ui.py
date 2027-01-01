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

import cache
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

            p.set_volume(0.6)
            p.set_gains([1.0, 0.0, 0.5, 1.0])
            p.seek(120)
            p.play()
            old_stream = p._stream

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

    def test_mid_callback_seek_does_not_overwrite_pos(self):
        # Distinct values per frame so rendered audio proves which frame started the block.
        frames = 200
        ramp = np.arange(frames, dtype=np.float32)[:, np.newaxis] / float(frames)
        stem = np.repeat(ramp, 2, axis=1)
        with mock.patch.object(player.sd, "OutputStream", _FakeOutputStream):
            p = player.Player([stem], 1000)
            self.addCleanup(p.close)
            p.set_volume(1.0)
            p.play()

            target = 120
            real_multiply = np.multiply
            fired = {"done": False}

            def hook_multiply(*args, **kwargs):
                if not fired["done"]:
                    fired["done"] = True
                    p.seek(target)
                return real_multiply(*args, **kwargs)

            out = np.zeros((50, 2), dtype=np.float32)
            with mock.patch.object(player.np, "multiply", side_effect=hook_multiply):
                p._callback(out, 50, None, 0)

            self.assertTrue(fired["done"])
            self.assertEqual(p._pos, target)
            self.assertTrue(p.playing)
            self.assertEqual(p.position(), target)

            out2 = np.zeros((10, 2), dtype=np.float32)
            p._callback(out2, 10, None, 0)
            np.testing.assert_allclose(out2[:, 0], stem[target:target + 10, 0], atol=1e-6)
            self.assertEqual(p._pos, target + 10)

    def test_mid_callback_pause_and_seek_does_not_overwrite_pos(self):
        stems = [np.full((200, 2), 0.25, dtype=np.float32)]
        with mock.patch.object(player.sd, "OutputStream", _FakeOutputStream):
            p = player.Player(stems, 1000)
            self.addCleanup(p.close)
            p.set_volume(1.0)
            p.play()

            target = 80
            real_multiply = np.multiply
            fired = {"done": False}

            def hook_multiply(*args, **kwargs):
                if not fired["done"]:
                    fired["done"] = True
                    p.pause()
                    p.seek(target)
                return real_multiply(*args, **kwargs)

            out = np.zeros((50, 2), dtype=np.float32)
            with mock.patch.object(player.np, "multiply", side_effect=hook_multiply):
                p._callback(out, 50, None, 0)

            self.assertTrue(fired["done"])
            self.assertFalse(p.playing)
            self.assertEqual(p._pos, target)
            self.assertEqual(p.position(), target)

    def test_mid_callback_seek_during_final_block_stays_playing(self):
        stems = [np.full((100, 2), 0.25, dtype=np.float32)]
        with mock.patch.object(player.sd, "OutputStream", _FakeOutputStream):
            p = player.Player(stems, 1000)
            self.addCleanup(p.close)
            p.set_volume(1.0)
            p.seek(60)
            p.play()

            target = 10
            real_multiply = np.multiply
            fired = {"done": False}

            def hook_multiply(*args, **kwargs):
                if not fired["done"]:
                    fired["done"] = True
                    p.seek(target)
                return real_multiply(*args, **kwargs)

            # This block reaches end=100 >= _n=100, but mid-callback seek should keep playing.
            out = np.zeros((60, 2), dtype=np.float32)
            with mock.patch.object(player.np, "multiply", side_effect=hook_multiply):
                p._callback(out, 60, None, 0)

            self.assertTrue(fired["done"])
            self.assertTrue(p.playing)
            self.assertFalse(p.consume_ended())
            self.assertEqual(p._pos, target)

    def test_rapid_consecutive_seeks_while_playing(self):
        frames = 200
        ramp = np.arange(frames, dtype=np.float32)[:, np.newaxis] / float(frames)
        stem = np.repeat(ramp, 2, axis=1)
        with mock.patch.object(player.sd, "OutputStream", _FakeOutputStream):
            p = player.Player([stem], 1000)
            self.addCleanup(p.close)
            p.set_volume(1.0)
            p.play()

            p.seek(40)
            p.seek(130)
            self.assertEqual(p._pos, 130)
            self.assertEqual(p.position(), 130)

            out = np.zeros((10, 2), dtype=np.float32)
            p._callback(out, 10, None, 0)
            np.testing.assert_allclose(out[:, 0], stem[130:140, 0], atol=1e-6)
            self.assertEqual(p._pos, 140)

    def test_player_lazy_stream_lifecycle(self):
        stems = [np.full((120, 2), 0.25, dtype=np.float32)]
        with mock.patch.object(player.sd, "OutputStream", _FakeOutputStream):
            p = player.Player(stems, 1000)
            self.addCleanup(p.close)

            self.assertIsNone(p._stream)
            self.assertFalse(p.is_stream_active())
            self.assertFalse(p.wants_audio)

            p.play()
            stream = p._stream
            self.assertIsNotNone(stream)
            self.assertTrue(p.is_stream_active())
            self.assertTrue(p.wants_audio)

            p.seek(60)
            out = np.zeros((20, 2), dtype=np.float32)
            p._callback(out, 20, None, 0)
            # _pos is 80, latency is 10 frames -> heard position is 70
            p.pause()
            self.assertTrue(stream.aborted)
            self.assertTrue(stream.closed)
            self.assertIsNone(p._stream)
            self.assertFalse(p.is_stream_active())
            self.assertFalse(p.wants_audio)
            self.assertEqual(p.position(), 70)

            # Playing to the end closes the stream on consume_ended()
            p.play()
            end_stream = p._stream
            self.assertIsNotNone(end_stream)
            out_end = np.zeros((80, 2), dtype=np.float32)
            p._callback(out_end, 80, None, 0)
            self.assertFalse(p.playing)
            self.assertTrue(p.consume_ended())
            self.assertTrue(end_stream.aborted)
            self.assertTrue(end_stream.closed)
            self.assertIsNone(p._stream)
            self.assertFalse(p.is_stream_active())

    def test_player_reopen_while_paused_does_not_open_stream(self):
        stems = [np.full((200, 2), 0.25, dtype=np.float32)]
        with mock.patch.object(player.sd, "OutputStream", side_effect=_FakeOutputStream) as mock_stream:
            p = player.Player(stems, 1000)
            self.addCleanup(p.close)

            p.seek(40)
            p.reopen(refresh=True)
            self.assertIsNone(p._stream)
            self.assertFalse(p.is_stream_active())
            self.assertFalse(p.playing)
            self.assertEqual(p.position(), 40)
            mock_stream.assert_not_called()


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
            "graphics_quality": "low",
            "deformer_overlap": 0.5,
            "scan_threads": 2,
            "dynamic_stems": False,
            "llm_provider": "junie",
            "llm_model": "test-model",
            "llm_custom_cmd": "ollama run llama3",
            "llm_http_base_url": "http://localhost:11434/v1",
        }
        ui.save_settings(custom)
        self.assertEqual(ui.load_settings(), custom)

        # Clamping and unknown model / graphics_quality fallback
        self.settings_path.write_text(
            json.dumps({
                "model_name": "bogus_model",
                "scope_columns": 999,
                "scope_window_ms": -5,
                "graphics_quality": "ultra_bogus",
                "deformer_overlap": -1.0,
                "scan_threads": 0,
            }),
            encoding="utf-8",
        )
        loaded = ui.load_settings()
        self.assertEqual(loaded["model_name"], config.MODEL_NAME)
        self.assertEqual(loaded["scope_columns"], config.SCOPE_COLUMNS_MAX)
        self.assertEqual(loaded["scope_window_ms"], config.SCOPE_WINDOW_MS_MIN)
        self.assertEqual(loaded["graphics_quality"], config.GRAPHICS_QUALITY_DEFAULT)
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
        for dynamic_flag in (True, False):
            with self.subTest(dynamic_stems=dynamic_flag):
                settings = dict(ui.DEFAULT_SETTINGS)
                settings["model_name"] = "htdemucs_6s"
                settings["deformer_overlap"] = 0.5
                settings["scan_threads"] = 2
                settings["dynamic_stems"] = dynamic_flag
                dlg = ui.SettingsDialog(settings)
                self.addCleanup(dlg.close)
                vals = dlg.values()
                self.assertEqual(vals["model_name"], "htdemucs_6s")
                self.assertEqual(vals["deformer_overlap"], 0.5)
                self.assertEqual(vals["scan_threads"], 2)
                self.assertEqual(vals["dynamic_stems"], dynamic_flag)

    def test_main_window_dynamic_stems_live_toggle(self):
        sr = 16000
        n = sr
        t = np.arange(n, dtype=np.float32) / sr

        def _stereo(l, r=None):
            l_arr = np.asarray(l, dtype=np.float32)
            r_arr = l_arr if r is None else np.asarray(r, dtype=np.float32)
            return np.ascontiguousarray(np.stack((l_arr, r_arr), axis=-1), dtype=np.float32)

        stem_map = {
            "drums": _stereo(0.4 * np.sin(2.0 * np.pi * 70.0 * t) + 0.35 * np.sin(2.0 * np.pi * 3500.0 * t)),
            "bass": _stereo(0.3 * np.sin(2.0 * np.pi * 110.0 * t)),
            "other": _stereo(0.25 * np.sin(2.0 * np.pi * 330.0 * t)),
            "vocals": np.zeros((n, 2), dtype=np.float32),
            "guitar": _stereo(0.4 * np.sin(2.0 * np.pi * 440.0 * t), 0.4 * np.sin(2.0 * np.pi * 660.0 * t)),
            "piano": _stereo(0.25 * np.sin(2.0 * np.pi * 523.25 * t)),
        }
        stems = tuple(stem_map.keys())
        stereo_list = [stem_map[s] for s in stems]
        mono_list = [np.ascontiguousarray(a.mean(axis=1), dtype=np.float32) for a in stereo_list]
        raw_song = cache.Song(
            sha="f" * 64,
            path=Path("song.wav"),
            title="Live Toggle Song",
            duration=1.0,
            sr=sr,
            stereo=stereo_list,
            mono=mono_list,
            model="htdemucs_6s",
            stems=stems,
        )

        initial = dict(ui.DEFAULT_SETTINGS)
        initial["dynamic_stems"] = False
        ui.save_settings(initial)

        with (
            mock.patch.object(player.sd, "OutputStream", _FakeOutputStream),
            mock.patch.object(ui, "default_output_endpoint_id", return_value="spk-1"),
        ):
            window = ui.MainWindow()
            self.addCleanup(window.close)
            self.assertFalse(window.dynamic_check.isChecked())

            window._set_song(raw_song)
            window.player.seek(4000)
            window.player.play()

            # 1) Toggle ON -> runs DynamicThread asynchronously
            window.dynamic_check.setChecked(True)
            self.assertTrue(window._dynamic_worker.wait(10000))
            for _ in range(50):
                self._app.processEvents()
                if not window._busy:
                    break
            self.assertFalse(window._busy)
            self.assertNotIn("vocals", window.song.stems)
            self.assertIn("drums_low", window.song.stems)
            self.assertIn("drums_high", window.song.stems)
            self.assertEqual(len(window._mute_btns), len(window.song.stems))
            self.assertTrue(window.player.playing)
            self.assertAlmostEqual(window.player._pos, 4000, delta=200)
            self.assertIn("dynamic", window.title_label.text().lower())

            first_worker = window._dynamic_worker

            # 2) Toggle OFF -> immediate swap back to 6 raw stems
            window.dynamic_check.setChecked(False)
            self._app.processEvents()
            self.assertIs(window.song, raw_song)
            self.assertEqual(len(window.song.stems), 6)
            self.assertEqual(len(window._mute_btns), 6)
            self.assertTrue(window.player.playing)

            # 3) Toggle ON again -> reuses cached _dynamic_result immediately without new worker
            window.dynamic_check.setChecked(True)
            self._app.processEvents()
            self.assertIs(window._dynamic_worker, first_worker)
            self.assertIs(window.song, window._dynamic_result.song)
            self.assertTrue(window.player.playing)

    def test_main_window_auto_switches_audio_device(self):
        window = ui.MainWindow()
        self.addCleanup(window.close)

        fake_player = mock.Mock()
        fake_player.playing = True
        fake_player.wants_audio = True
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

    def test_main_window_idle_does_not_poll_or_reopen_audio(self):
        window = ui.MainWindow()
        self.addCleanup(window.close)

        fake_player = mock.Mock()
        fake_player.playing = False
        fake_player.wants_audio = False
        window.song = mock.Mock()
        window.player = fake_player
        window._audio_endpoint_id = "speakers-id"
        window._last_device_check = 0.0
        window._audio_retry_at = 0.5
        window._audio_retries = 2

        with mock.patch.object(ui, "default_output_endpoint_id") as mock_endpoint:
            window._check_audio_device(config.AUDIO_DEVICE_POLL_S + 1.0)

        mock_endpoint.assert_not_called()
        fake_player.reopen.assert_not_called()
        fake_player.release_if_idle.assert_called_once_with()
        self.assertEqual(window._audio_retry_at, 0.0)
        self.assertEqual(window._audio_retries, 0)

    def test_main_window_set_song_lazy_open_and_toggle_play(self):
        sr = 8000
        stems = config.DEMUCS_6_STEMS
        stereo = [np.zeros((80, 2), dtype=np.float32) for _ in stems]
        mono = [np.zeros((80,), dtype=np.float32) for _ in stems]
        song = cache.Song(
            sha="c" * 64,
            path="lazy_song.wav",
            title="Lazy Song",
            duration=0.01,
            sr=sr,
            stereo=stereo,
            mono=mono,
            model="htdemucs_6s",
            stems=stems,
        )

        with (
            mock.patch.object(player.sd, "OutputStream", _FakeOutputStream),
            mock.patch.object(ui, "default_output_endpoint_id", return_value="spk-1"),
        ):
            window = ui.MainWindow()
            self.addCleanup(window.close)
            window._set_song(song)

            self.assertIsNotNone(window.player)
            self.assertIsNone(window.player._stream)
            self.assertFalse(window.player.is_stream_active())

            window.toggle_play()
            stream = window.player._stream
            self.assertTrue(window.player.playing)
            self.assertIsNotNone(stream)
            self.assertTrue(window.player.is_stream_active())

            window.toggle_play()
            self.assertFalse(window.player.playing)
            self.assertIsNone(window.player._stream)
            self.assertTrue(stream.aborted)
            self.assertTrue(stream.closed)

    def test_main_window_rescan_button_and_confirmation(self):
        src_file = Path(self._tmp.name) / "real_song.wav"
        src_file.write_bytes(b"placeholder")
        sr = 8000
        stems = config.DEMUCS_6_STEMS
        stereo = [np.zeros((80, 2), dtype=np.float32) for _ in stems]
        mono = [np.zeros((80,), dtype=np.float32) for _ in stems]
        song = cache.Song(
            sha="a" * 64,
            path=str(src_file),
            title="Rescan Test Song",
            duration=0.01,
            sr=sr,
            stereo=stereo,
            mono=mono,
            model="htdemucs_6s",
            stems=stems,
        )

        with (
            mock.patch.object(player.sd, "OutputStream", _FakeOutputStream),
            mock.patch.object(ui, "default_output_endpoint_id", return_value="spk-1"),
        ):
            window = ui.MainWindow()
            self.addCleanup(window.close)
            window._set_song(song)
            self._app.processEvents()

            self.assertFalse(window.rescan_btn.isHidden())
            self.assertEqual(window.rescan_btn.text(), "Rescan...")

            idx_4 = window.model_combo.findData("htdemucs")
            self.assertGreaterEqual(idx_4, 0)
            window.model_combo.setCurrentIndex(idx_4)
            self._app.processEvents()
            self.assertEqual(window.rescan_btn.text(), "Scan with model")

            idx_6 = window.model_combo.findData("htdemucs_6s")
            self.assertGreaterEqual(idx_6, 0)
            window.model_combo.setCurrentIndex(idx_6)
            self._app.processEvents()
            self.assertEqual(window.rescan_btn.text(), "Rescan...")

            # Cancelled confirmation keeps existing cache and does not start scan
            with (
                mock.patch.object(window, "_confirm_rescan", return_value=False) as mock_confirm,
                mock.patch.object(window, "_begin_scan") as mock_begin,
            ):
                window.rescan_current()
                mock_confirm.assert_called_once_with("Rescan Test Song", "htdemucs_6s")
                mock_begin.assert_not_called()
                status_msg = window.status.currentMessage().lower()
                self.assertIn("cancelled", status_msg)
                self.assertIn("kept", status_msg)

            # Accepted confirmation starts scan with replace_existing=True
            with (
                mock.patch.object(window, "_confirm_rescan", return_value=True) as mock_confirm,
                mock.patch.object(window, "_begin_scan") as mock_begin,
            ):
                window.rescan_current()
                mock_confirm.assert_called_once_with("Rescan Test Song", "htdemucs_6s")
                mock_begin.assert_called_once_with(
                    str(src_file), song.sha, song.duration, "htdemucs_6s", replace_existing=True
                )

    def test_main_window_cached_load_shows_raw_immediately_and_supports_dynamic_cancel(self):
        sr = 8000
        stems = config.DEMUCS_6_STEMS
        stereo = [np.zeros((80, 2), dtype=np.float32) for _ in stems]
        mono = [np.zeros((80,), dtype=np.float32) for _ in stems]
        raw_song = cache.Song(
            sha="b" * 64,
            path="cached_song.wav",
            title="Cached Raw Song",
            duration=0.01,
            sr=sr,
            stereo=stereo,
            mono=mono,
            model="htdemucs_6s",
            stems=stems,
        )

        settings = dict(ui.DEFAULT_SETTINGS)
        settings["dynamic_stems"] = True
        ui.save_settings(settings)

        with (
            mock.patch.object(player.sd, "OutputStream", _FakeOutputStream),
            mock.patch.object(ui, "default_output_endpoint_id", return_value="spk-1"),
            mock.patch.object(ui.MainWindow, "_start_dynamic") as mock_start_dynamic,
        ):
            window = ui.MainWindow()
            self.addCleanup(window.close)
            self.assertTrue(window.dynamic_check.isChecked())

            window._on_loaded(("cached", raw_song))
            self._app.processEvents()

            self.assertIs(window.song, raw_song)
            self.assertIsNotNone(window.player)
            self.assertFalse(window.scan_bar.isHidden())
            self.assertFalse(window.cancel_btn.isHidden())
            self.assertEqual(window.cancel_btn.text(), "Cancel dynamic")
            mock_start_dynamic.assert_called_once_with(raw_song, preserve_transport=True)

            # Simulate cooperative cancellation finishing
            window._on_dynamic_done(("cancelled", None, True))
            self._app.processEvents()
            self.assertFalse(window.dynamic_check.isChecked())
            self.assertTrue(window.settings["dynamic_stems"])
            self.assertTrue(ui.load_settings()["dynamic_stems"])
            self.assertTrue(window.scan_bar.isHidden())
            self.assertFalse(window._busy)
            self.assertIs(window.song, raw_song)

            # Loading a second cached song must still trigger Dynamic Stems and re-check the toolbar box
            raw_song_2 = cache.Song(
                sha="d" * 64,
                path="cached_song_2.wav",
                title="Cached Raw Song 2",
                duration=0.01,
                sr=sr,
                stereo=stereo,
                mono=mono,
                model="htdemucs_6s",
                stems=stems,
            )
            mock_start_dynamic.reset_mock()
            window._on_loaded(("cached", raw_song_2))
            self._app.processEvents()
            self.assertTrue(window.dynamic_check.isChecked())
            mock_start_dynamic.assert_called_once_with(raw_song_2, preserve_transport=True)

    def test_main_window_preserves_mute_solo_across_dynamic_toggles(self):
        sr = 16000
        n = sr
        t = np.arange(n, dtype=np.float32) / sr

        def _stereo(l, r=None):
            l_arr = np.asarray(l, dtype=np.float32)
            r_arr = l_arr if r is None else np.asarray(r, dtype=np.float32)
            return np.ascontiguousarray(np.stack((l_arr, r_arr), axis=-1), dtype=np.float32)

        stem_map = {
            "drums": _stereo(0.4 * np.sin(2.0 * np.pi * 70.0 * t) + 0.35 * np.sin(2.0 * np.pi * 3500.0 * t)),
            "bass": _stereo(0.3 * np.sin(2.0 * np.pi * 110.0 * t)),
            "other": _stereo(0.25 * np.sin(2.0 * np.pi * 330.0 * t)),
            "vocals": np.zeros((n, 2), dtype=np.float32),
            "guitar": _stereo(0.4 * np.sin(2.0 * np.pi * 440.0 * t), 0.4 * np.sin(2.0 * np.pi * 660.0 * t)),
            "piano": _stereo(0.25 * np.sin(2.0 * np.pi * 523.25 * t)),
        }
        stems = tuple(stem_map.keys())
        stereo_list = [stem_map[s] for s in stems]
        mono_list = [np.ascontiguousarray(a.mean(axis=1), dtype=np.float32) for a in stereo_list]
        raw_song = cache.Song(
            sha="9" * 64,
            path="mute_solo.wav",
            title="Mute Solo Song",
            duration=1.0,
            sr=sr,
            stereo=stereo_list,
            mono=mono_list,
            model="htdemucs_6s",
            stems=stems,
        )

        # Pure helper checks for exact, parent->child, and child->parent mapping
        m, s = ui._map_stem_states(
            ("drums", "bass", "other"),
            (True, True, False),
            (True, False, False),
            ("drums_low", "drums_high", "bass", "other_harm_left"),
        )
        self.assertEqual(m, [True, True, True, False])
        self.assertEqual(s, [True, True, False, False])

        # Only one child muted -> parent NOT muted; one child soloed -> parent IS soloed
        m_partial, s_partial = ui._map_stem_states(
            ("drums_low", "drums_high", "bass"),
            (True, False, True),
            (False, True, False),
            ("drums", "bass"),
        )
        self.assertEqual(m_partial, [False, True])
        self.assertEqual(s_partial, [True, False])

        # All children muted -> parent IS muted
        m_all, s_all = ui._map_stem_states(
            ("drums_low", "drums_high", "bass"),
            (True, True, False),
            (False, False, False),
            ("drums", "bass"),
        )
        self.assertEqual(m_all, [True, False])
        self.assertEqual(s_all, [False, False])

        initial = dict(ui.DEFAULT_SETTINGS)
        initial["dynamic_stems"] = False
        ui.save_settings(initial)

        with (
            mock.patch.object(player.sd, "OutputStream", _FakeOutputStream),
            mock.patch.object(ui, "default_output_endpoint_id", return_value="spk-1"),
        ):
            window = ui.MainWindow()
            self.addCleanup(window.close)
            window._set_song(raw_song)

            drums_i = window.song.stems.index("drums")
            bass_i = window.song.stems.index("bass")
            window._mute_btns[drums_i].setChecked(True)
            window._solo_btns[drums_i].setChecked(True)
            window._mute_btns[bass_i].setChecked(True)
            self._app.processEvents()

            # Toggle ON -> parent drums state propagates to drums_low & drums_high; bass stays muted
            window.dynamic_check.setChecked(True)
            self.assertTrue(window._dynamic_worker.wait(10000))
            for _ in range(50):
                self._app.processEvents()
                if not window._busy:
                    break
            d_low = window.song.stems.index("drums_low")
            d_high = window.song.stems.index("drums_high")
            b_dyn = window.song.stems.index("bass")
            self.assertTrue(window._mute[d_low])
            self.assertTrue(window._mute[d_high])
            self.assertTrue(window._solo[d_low])
            self.assertTrue(window._solo[d_high])
            self.assertTrue(window._mute[b_dyn])
            self.assertTrue(window._mute_btns[d_low].isChecked())
            self.assertTrue(window._solo_btns[d_high].isChecked())

            # Unmute only drums_low -> collapsing back to raw should NOT mute drums
            window._mute_btns[d_low].setChecked(False)
            window._solo_btns[d_high].setChecked(False)
            self._app.processEvents()
            window.dynamic_check.setChecked(False)
            self._app.processEvents()
            drums_r = window.song.stems.index("drums")
            bass_r = window.song.stems.index("bass")
            self.assertFalse(window._mute[drums_r])
            self.assertTrue(window._solo[drums_r])
            self.assertTrue(window._mute[bass_r])

    def test_main_window_dynamic_stems_loads_from_disk_cache_without_rescan(self):
        import soundfile as sf
        import dynamic

        sha = "7" * 64
        sr = 16000
        n = sr // 2
        t = np.arange(n, dtype=np.float32) / sr

        def _stereo(l, r=None):
            l_arr = np.asarray(l, dtype=np.float32)
            r_arr = l_arr if r is None else np.asarray(r, dtype=np.float32)
            return np.ascontiguousarray(np.stack((l_arr, r_arr), axis=-1), dtype=np.float32)

        raw_map = {
            "drums": _stereo(0.35 * np.sin(2.0 * np.pi * 70.0 * t) + 0.35 * np.sin(2.0 * np.pi * 3500.0 * t)),
            "bass": _stereo(0.3 * np.sin(2.0 * np.pi * 110.0 * t)),
            "other": _stereo(0.25 * np.sin(2.0 * np.pi * 330.0 * t)),
            "vocals": np.zeros((n, 2), dtype=np.float32),
            "guitar": _stereo(0.2 * np.sin(2.0 * np.pi * 440.0 * t)),
            "piano": _stereo(0.2 * np.sin(2.0 * np.pi * 523.25 * t)),
        }

        t_raw = cache.new_temp_dir(sha, model="htdemucs_6s")
        t_raw.mkdir(parents=True, exist_ok=True)
        for name, arr in raw_map.items():
            sf.write(str(t_raw / f"{name}.flac"), arr, sr, format="FLAC", subtype=config.FLAC_SUBTYPE)
        (t_raw / config.META_FILE).write_text(
            json.dumps({
                "title": "Persistent Dynamic Song",
                "stems": list(config.DEMUCS_6_STEMS),
                "sample_rate": sr,
                "duration_s": n / sr,
            }),
            encoding="utf-8",
        )
        cache.publish(t_raw, sha, model="htdemucs_6s")
        raw_song = cache.load_song(sha, "persist.wav", model="htdemucs_6s")

        settings = dict(ui.DEFAULT_SETTINGS)
        settings["dynamic_stems"] = True
        ui.save_settings(settings)

        with (
            mock.patch.object(player.sd, "OutputStream", _FakeOutputStream),
            mock.patch.object(ui, "default_output_endpoint_id", return_value="spk-1"),
        ):
            # Window #1 computes dynamic stems once and persists them to disk cache
            win1 = ui.MainWindow()
            self.addCleanup(win1.close)
            win1._on_loaded(("cached", raw_song))
            self.assertTrue(win1._dynamic_worker.wait(10000))
            for _ in range(50):
                self._app.processEvents()
                if not win1._busy:
                    break
            self.assertFalse(win1._busy)
            self.assertTrue(cache.is_dynamic_complete(sha, model="htdemucs_6s"))
            self.assertFalse(win1._dynamic_result.from_cache)
            self.assertTrue(win1._dynamic_result.saved_to_cache)
            expected_stems = win1.song.stems

            # Window #2 (fresh instance, empty RAM cache) loads from disk without recomputing
            with mock.patch.object(
                dynamic,
                "build_dynamic_stems",
                side_effect=AssertionError("build_dynamic_stems must not be called on cache hit"),
            ) as mock_build:
                win2 = ui.MainWindow()
                self.addCleanup(win2.close)
                win2._on_loaded(("cached", raw_song))
                self.assertTrue(win2._dynamic_worker.wait(10000))
                for _ in range(50):
                    self._app.processEvents()
                    if not win2._busy:
                        break
                self.assertFalse(win2._busy)
                mock_build.assert_not_called()
                self.assertTrue(win2._dynamic_result.from_cache)
                self.assertEqual(win2.song.stems, expected_stems)
                self.assertIn("loaded from cache", win2.status.currentMessage().lower())

                # Uncheck switches to default stems
                win2.dynamic_check.setChecked(False)
                self._app.processEvents()
                self.assertEqual(win2.song.stems, config.DEMUCS_6_STEMS)
                self.assertIn("default stems", win2.status.currentMessage().lower())

                # Re-check switches right back to cached dynamic stems
                win2.dynamic_check.setChecked(True)
                self._app.processEvents()
                self.assertEqual(win2.song.stems, expected_stems)
                mock_build.assert_not_called()

    def test_load_thread_corrupt_nonempty_flac_quarantines_and_rescans(self):
        sha = "3" * 64
        folder = cache.cache_dir(sha, model="htdemucs")
        folder.mkdir(parents=True, exist_ok=True)
        for name in config.DEMUCS_4_STEMS:
            (folder / f"{name}.flac").write_bytes(b"not a valid flac file payload")
        (folder / config.META_FILE).write_text(
            json.dumps({"title": "Corrupt Song", "stems": list(config.DEMUCS_4_STEMS)}),
            encoding="utf-8",
        )
        self.assertTrue(cache.is_complete(sha, model="htdemucs"))

        src_file = Path(self._tmp.name) / "song.wav"
        src_file.write_bytes(b"dummy")

        emitted = []
        worker = ui.LoadThread(src_file, "htdemucs", sha=sha)
        worker.result.connect(emitted.append)
        with mock.patch.object(cache, "source_duration", return_value=12.5):
            worker.run()

        self.assertEqual(len(emitted), 1)
        kind, payload = emitted[0]
        self.assertEqual(kind, "scan")
        self.assertEqual(payload, (str(src_file), sha, 12.5, "htdemucs"))
        self.assertFalse(folder.exists())
        quarantined = list(folder.parent.glob(f"{sha}.incomplete-*"))
        self.assertEqual(len(quarantined), 1)


if __name__ == "__main__":
    unittest.main()
