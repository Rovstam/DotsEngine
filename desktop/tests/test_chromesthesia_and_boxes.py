"""Tests for Chromesthesia analysis, interactive ScopeGrid boxes, and BoxOptionsDialog."""
from __future__ import annotations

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

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent
from PySide6.QtWidgets import QApplication

import box_options
import cache
import chromesthesia
import config
import player
import scope
import ui
import visual_dynamics


def _get_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _mouse_event(
    event_type,
    pos: QPointF,
    button=Qt.MouseButton.NoButton,
    buttons=Qt.MouseButton.NoButton,
    modifiers=Qt.KeyboardModifier.NoModifier,
):
    return QMouseEvent(
        event_type,
        pos,
        pos,
        pos,
        button,
        buttons,
        modifiers,
    )


def _sine(freq_hz: float, sr: int = 44100, seconds: float = 0.5, amp: float = 0.5) -> np.ndarray:
    t = np.arange(int(sr * seconds), dtype=np.float32) / sr
    return (amp * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)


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

    def start(self):
        pass

    def abort(self):
        pass

    def close(self):
        self.active = False


class TestChromesthesia(unittest.TestCase):
    def test_freq_to_note_reference_pitches(self):
        self.assertEqual(chromesthesia.freq_to_note(0.0), chromesthesia.SILENT_NOTE)
        self.assertEqual(chromesthesia.freq_to_note(-10.0), chromesthesia.SILENT_NOTE)

        a4 = chromesthesia.freq_to_note(440.0)
        self.assertEqual(a4.note_name, "A4")
        self.assertEqual(a4.pitch_class, 9)
        self.assertEqual(a4.octave, 4)

        c4 = chromesthesia.freq_to_note(261.63)
        self.assertEqual(c4.note_name, "C4")
        self.assertEqual(c4.pitch_class, 0)
        self.assertEqual(c4.octave, 4)

        a2 = chromesthesia.freq_to_note(110.0)
        self.assertEqual(a2.note_name, "A2")
        self.assertEqual(a2.octave, 2)

        a5 = chromesthesia.freq_to_note(880.0)
        self.assertEqual(a5.note_name, "A5")
        self.assertEqual(a5.octave, 5)

    def test_note_to_rgb_palettes_and_octave_modulation(self):
        self.assertEqual(chromesthesia.note_to_rgb(-1), config.LINE_COLOR)
        for palette_key in ("scriabin", "newton", "neon"):
            with self.subTest(palette=palette_key):
                base = chromesthesia.note_to_rgb(0, octave=4, palette=palette_key)
                low = chromesthesia.note_to_rgb(0, octave=2, palette=palette_key)
                high = chromesthesia.note_to_rgb(0, octave=6, palette=palette_key)
                for ch in (base, low, high):
                    self.assertEqual(len(ch), 3)
                    for v in ch:
                        self.assertGreaterEqual(v, 0)
                        self.assertLessEqual(v, 255)
                # Lower octave is darker, higher octave is brighter
                self.assertLess(sum(low), sum(base))
                self.assertGreater(sum(high), sum(base))

        # Unknown palette falls back to scriabin
        self.assertEqual(
            chromesthesia.note_to_rgb(9, 4, "does_not_exist"),
            chromesthesia.note_to_rgb(9, 4, "scriabin"),
        )

    def test_estimate_note_synthetic_sines_and_silence(self):
        sr = 44100
        silence = np.zeros(sr // 2, dtype=np.float32)
        self.assertEqual(chromesthesia.estimate_note(silence, sr // 4, sr), chromesthesia.SILENT_NOTE)

        for freq_hz, expected_note in (
            (110.0, "A2"),
            (261.63, "C4"),
            (440.0, "A4"),
            (880.0, "A5"),
        ):
            with self.subTest(freq_hz=freq_hz):
                wave = _sine(freq_hz, sr=sr, seconds=0.5, amp=0.5)
                est = chromesthesia.estimate_note(wave, sr // 4, sr)
                self.assertGreaterEqual(est.pitch_class, 0)
                self.assertEqual(est.note_name, expected_note)
                self.assertGreater(est.confidence, 0.15)

    def test_estimate_note_harmonic_prefers_fundamental(self):
        sr = 44100
        t = np.arange(sr // 2, dtype=np.float32) / sr
        # Stronger 2nd harmonic (440 Hz) than fundamental (220 Hz)
        wave = (0.3 * np.sin(2 * np.pi * 220.0 * t) + 0.6 * np.sin(2 * np.pi * 440.0 * t)).astype(np.float32)
        est = chromesthesia.estimate_note(wave, sr // 4, sr, period_samples=int(round(sr / 220.0)))
        self.assertEqual(est.note_name, "A3")

    def test_tracker_throttling_and_smooth_blending(self):
        sr = 44100
        wave = _sine(440.0, sr=sr, seconds=0.5, amp=0.5)
        tracker = chromesthesia.ChromesthesiaTracker()
        self.assertEqual(tracker.note_label(), "—")

        target = chromesthesia.note_to_rgb(9, 4, "scriabin")
        rgb1 = tracker.update(wave, sr // 4, sr, 0, dt=0.01, palette="scriabin")
        self.assertEqual(tracker.note.note_name, "A4")
        self.assertIn("A4", tracker.note_label())
        # Smooth blending moves partway toward target, not instant jump
        self.assertNotEqual(rgb1, target)
        dist1 = sum(abs(rgb1[i] - target[i]) for i in range(3))

        # Subsequent updates move closer to target
        rgb2 = rgb1
        for _ in range(25):
            rgb2 = tracker.update(wave, sr // 4, sr, 0, dt=0.02, palette="scriabin")
        dist2 = sum(abs(rgb2[i] - target[i]) for i in range(3))
        self.assertLess(dist2, dist1)


class TestScopeBoxesAndOptions(unittest.TestCase):
    def setUp(self):
        self._app = _get_qapp()
        self.sr = 44100
        self.names = ["Drums", "Bass", "Vocals", "Piano"]
        self.monos = [
            _sine(110.0, self.sr),
            _sine(146.83, self.sr),
            _sine(440.0, self.sr),
            _sine(523.25, self.sr),
        ]
        self.grid = scope.ScopeGrid()
        self.grid.resize(800, 400)
        self.grid.set_settings(columns=2, window_ms=30, center=True, colors=False)
        self.grid.set_song(self.names, self.monos, self.sr)
        self.grid.tick(self.sr // 4, 1.0 / 60.0)
        self.addCleanup(self.grid.close_options_dialog)

    def _cell_center(self, slot: int) -> QPointF:
        x0, y0, w, h = self.grid._cell_rect(slot)
        return QPointF(x0 + w / 2.0, y0 + h / 2.0)

    def test_hover_and_leave(self):
        self.grid.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, self._cell_center(1)))
        self.assertEqual(self.grid._hover_slot, 1)

        self.grid.leaveEvent(QEvent(QEvent.Type.Leave))
        self.assertEqual(self.grid._hover_slot, -1)

    def test_drag_reorders_boxes_without_mutating_tracers(self):
        original_tracers = list(self.grid._tracers)
        p0 = self._cell_center(0)
        p3 = self._cell_center(3)

        # Short click below drag threshold must NOT swap
        self.grid.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, p0, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        self.grid.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPointF(p0.x() + 2, p0.y() + 2), buttons=Qt.MouseButton.LeftButton))
        self.grid.mouseReleaseEvent(_mouse_event(QEvent.Type.MouseButtonRelease, QPointF(p0.x() + 2, p0.y() + 2), Qt.MouseButton.LeftButton))
        self.assertEqual(self.grid.box_order(), [0, 1, 2, 3])

        # Real drag from slot 0 to slot 3 swaps boxes
        self.grid.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, p0, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        self.grid.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, p3, buttons=Qt.MouseButton.LeftButton))
        self.assertTrue(self.grid._dragging)
        self.assertEqual(self.grid._drag_target_slot, 3)
        self.grid.mouseReleaseEvent(_mouse_event(QEvent.Type.MouseButtonRelease, p3, Qt.MouseButton.LeftButton))
        self.assertFalse(self.grid._dragging)
        self.assertEqual(self.grid.box_order(), [3, 1, 2, 0])
        self.assertEqual(self.grid._tracers, original_tracers)

        # Reset order restores [0, 1, 2, 3]
        self.grid.reset_order()
        self.assertEqual(self.grid.box_order(), [0, 1, 2, 3])

    def test_right_click_opens_retargets_and_closes_dialog(self):
        p0 = self._cell_center(0)
        p2 = self._cell_center(2)

        self.grid.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, p0, Qt.MouseButton.RightButton, Qt.MouseButton.RightButton))
        dlg = self.grid._options_dialog
        self.assertIsNotNone(dlg)
        self.assertEqual(self.grid._active_stem, 0)
        self.assertIn("Drums", dlg.windowTitle())

        # Right-clicking another box seamlessly retargets the same dialog
        self.grid.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, p2, Qt.MouseButton.RightButton, Qt.MouseButton.RightButton))
        self.assertIs(self.grid._options_dialog, dlg)
        self.assertEqual(self.grid._active_stem, 2)
        self.assertIn("Vocals", dlg.windowTitle())

        # Switching color mode to chromesthesia auto-enables show_note_badge
        idx_chroma = dlg.color_combo.findData("chromesthesia")
        dlg.color_combo.setCurrentIndex(idx_chroma)
        self._app.processEvents()
        self.assertTrue(dlg.note_badge_check.isChecked())
        self.assertEqual(self.grid.box_style(2).color_mode, "chromesthesia")
        self.assertTrue(self.grid.box_style(2).show_note_badge)

        # Closing clears _active_stem
        dlg.close()
        self._app.processEvents()
        self.assertEqual(self.grid._active_stem, -1)
        self.assertIsNone(self.grid._options_dialog)

    def test_all_render_modes_and_effects_paint_cleanly(self):
        img = QImage(self.grid.size(), QImage.Format.Format_ARGB32)
        for mode_key, _label in box_options.RENDER_MODES:
            with self.subTest(render_mode=mode_key):
                st = box_options.BoxStyle(
                    render_mode=mode_key,
                    color_mode="chromesthesia",
                    chromesthesia_palette="neon",
                    line_width=2,
                    gain_scale=1.35,
                    show_grid=True,
                    show_note_badge=True,
                    note_aura=True,
                    trail_echo=True,
                    invert=(mode_key in ("filled", "bars")),
                    frozen=False,
                )
                self.grid.apply_style_to_all(st)
                self.grid.tick(self.sr // 4 + 256, 1.0 / 60.0)
                self.grid.tick(self.sr // 4 + 512, 1.0 / 60.0)
                self.grid.render(img)

        # Also test custom color + frozen snapshot
        custom = box_options.BoxStyle(
            render_mode="radial",
            color_mode="custom",
            custom_color=(255, 80, 180),
            frozen=True,
        )
        self.grid.set_box_style(1, custom)
        self.assertIn(1, self.grid._frozen_norms)
        self.grid.render(img)
        # Unfreezing clears snapshot
        custom.frozen = False
        self.grid.set_box_style(1, custom)
        self.assertNotIn(1, self.grid._frozen_norms)

    def test_apply_all_and_reset_box(self):
        st = box_options.BoxStyle(render_mode="polygon", color_mode="custom", custom_color=(80, 250, 120), line_width=3)
        self.grid.apply_style_to_all(st)
        for i in range(len(self.names)):
            self.assertEqual(self.grid.box_style(i).render_mode, "polygon")
            self.assertEqual(self.grid.box_style(i).line_width, 3)

        self.grid.reset_box_style(0)
        self.assertEqual(self.grid.box_style(0).render_mode, "line")
        self.assertEqual(self.grid.box_style(0).color_mode, "default")
        self.assertEqual(self.grid.box_style(1).render_mode, "polygon")

    def test_set_settings_preserves_order_and_styles(self):
        self.grid.move_box(0, 2)
        self.grid.set_box_style(
            2,
            box_options.BoxStyle(
                render_mode="ribbon",
                color_mode="chromesthesia",
                trail_echo=True,
                frozen=True,
            ),
        )
        self.grid.set_box_style(
            1,
            box_options.BoxStyle(render_mode="line", trail_echo=True, frozen=False),
        )
        self.grid.tick(self.sr // 4 + 128, 1.0 / 60.0)
        self.grid.tick(self.sr // 4 + 256, 1.0 / 60.0)
        self.grid.set_settings(columns=2, window_ms=80, center=False, colors=True)
        self.assertEqual(self.grid.box_order(), [2, 1, 0, 3])
        self.assertEqual(self.grid.box_style(2).render_mode, "ribbon")
        self.assertEqual(len(self.grid._frozen_norms), 0)
        for q in self.grid._trails:
            self.assertEqual(len(q), 0)
        img = QImage(self.grid.size(), QImage.Format.Format_ARGB32)
        self.grid.render(img)

    def test_main_window_mute_solo_sync_with_options_dialog(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        stems = config.DEMUCS_6_STEMS
        stereo = [np.zeros((200, 2), dtype=np.float32) for _ in stems]
        mono = [np.zeros((200,), dtype=np.float32) for _ in stems]
        song = cache.Song(
            sha="c" * 64,
            path="sync_song.wav",
            title="Sync Test",
            duration=0.02,
            sr=8000,
            stereo=stereo,
            mono=mono,
            model="htdemucs_6s",
            stems=stems,
        )
        with (
            mock.patch.object(config, "SETTINGS_PATH", root / "settings.json"),
            mock.patch.object(config, "CACHE_ROOT", root / "cache"),
            mock.patch.object(config, "DB_PATH", root / "cache" / "dotsengine.sqlite3"),
            mock.patch.object(player.sd, "OutputStream", _FakeOutputStream),
            mock.patch.object(ui, "default_output_endpoint_id", return_value="spk-1"),
        ):
            window = ui.MainWindow()
            self.addCleanup(window.close)
            window._set_song(song)
            dlg = window.scope.open_box_options(0)
            self.assertIsNotNone(dlg)

            dlg.mute_btn.setChecked(True)
            self._app.processEvents()
            self.assertTrue(window._mute_btns[0].isChecked())
            self.assertTrue(window._mute[0])

            window._solo_btns[0].setChecked(True)
            self._app.processEvents()
            self.assertTrue(dlg.solo_btn.isChecked())


class TestVisualDynamicsAndPresets(unittest.TestCase):
    def setUp(self):
        self._app = _get_qapp()

    def test_phase_safe_display_mono_preserves_in_phase_and_anti_phase(self):
        sr = 44100
        sig = _sine(440.0, sr=sr, seconds=0.1, amp=0.6)
        orig_rms = float(np.sqrt(np.mean(sig * sig)))

        # In-phase L == R
        stereo_in = np.stack([sig, sig], axis=1)
        out_in = visual_dynamics.phase_safe_display_mono(stereo_in, "piano")
        self.assertEqual(out_in.dtype, np.float32)
        self.assertTrue(out_in.flags["C_CONTIGUOUS"])
        self.assertAlmostEqual(float(np.sqrt(np.mean(out_in * out_in))), orig_rms, places=3)

        # Anti-phase L == -R (the exact Video 1 music-box bug!)
        stereo_anti = np.stack([sig, -sig], axis=1)
        out_anti = visual_dynamics.phase_safe_display_mono(stereo_anti, "other_harm")
        anti_rms = float(np.sqrt(np.mean(out_anti * out_anti)))
        self.assertGreater(anti_rms, orig_rms * 0.9)

        # Hard-panned *_left / *_right
        zeros = np.zeros_like(sig)
        out_l = visual_dynamics.phase_safe_display_mono(np.stack([sig, zeros], axis=1), "other_harm_left")
        out_r = visual_dynamics.phase_safe_display_mono(np.stack([zeros, sig], axis=1), "other_harm_right")
        self.assertAlmostEqual(float(np.sqrt(np.mean(out_l * out_l))), orig_rms, places=4)
        self.assertAlmostEqual(float(np.sqrt(np.mean(out_r * out_r))), orig_rms, places=4)

        # Hard-panned unnamed still keeps 50% of active channel (never zero)
        out_l_only = visual_dynamics.phase_safe_display_mono(np.stack([sig, zeros], axis=1), "piano")
        out_r_only = visual_dynamics.phase_safe_display_mono(np.stack([zeros, sig], axis=1), "piano")
        self.assertAlmostEqual(float(np.sqrt(np.mean(out_l_only * out_l_only))), orig_rms * 0.5, places=3)
        self.assertAlmostEqual(float(np.sqrt(np.mean(out_r_only * out_r_only))), orig_rms * 0.5, places=3)

        # Silence returns zeros
        silent = np.zeros((2048, 2), dtype=np.float32)
        out_s = visual_dynamics.phase_safe_display_mono(silent, "piano")
        self.assertEqual(float(np.max(np.abs(out_s))), 0.0)

    def test_stem_dynamics_tracker_onset_ripple_pitch_and_decay(self):
        sr = 44100
        silence = np.zeros(sr // 2, dtype=np.float32)
        a4 = _sine(440.0, sr=sr, seconds=0.5, amp=0.7)
        audio = np.concatenate([silence, a4])

        tracker = visual_dynamics.StemDynamicsTracker(phase_offset_s=0.0)
        # Prime on silence
        tracker.update(
            audio,
            sr // 4,
            sr,
            dt=config.DYNAMICS_UPDATE_S,
            rel_loudness=0.0,
            decay_s=0.5,
            active_rgb=(255, 180, 60),
        )
        self.assertEqual(tracker.hit_level, 0.0)
        self.assertEqual(len(tracker.ripples), 0)

        # Sudden A4 burst enters
        tracker.update(
            audio,
            sr // 2 + 1500,
            sr,
            dt=config.DYNAMICS_UPDATE_S,
            rel_loudness=0.95,
            decay_s=0.5,
            active_rgb=(255, 180, 60),
        )
        self.assertGreater(tracker.hit_level, 0.25)
        self.assertEqual(len(tracker.ripples), 1)
        self.assertEqual(tracker.hit_rgb, (255, 180, 60))

        # A4 = MIDI 69 -> index 69 - 48 = 21 in C3..B5
        a4_idx = 69 - config.PIANO_KEY_MIDI_MIN
        self.assertGreater(float(tracker.key_levels[a4_idx]), 0.1)

        peak_hit = tracker.hit_level
        peak_key = float(tracker.key_levels[a4_idx])

        # Decay smoothly over subsequent silence updates
        for _ in range(10):
            tracker.update(
                audio,
                sr // 4,
                sr,
                dt=0.05,
                rel_loudness=0.0,
                decay_s=0.4,
                active_rgb=(255, 180, 60),
            )
        self.assertLess(tracker.hit_level, peak_hit * 0.45)
        self.assertLess(float(tracker.key_levels[a4_idx]), peak_key * 0.45)

    def test_fast_60fps_bands_and_spark_energy_not_throttled(self):
        sr = 44100
        dt = 1.0 / 60.0
        # Build a signal with a sharp high-frequency snare/hi-hat burst after brief silence
        silence = np.zeros(sr // 4, dtype=np.float32)
        t = np.arange(sr // 4, dtype=np.float32) / float(sr)
        burst = (0.55 * np.sin(2.0 * np.pi * 440.0 * t) + 0.45 * np.sin(2.0 * np.pi * 4500.0 * t)).astype(np.float32)
        audio = np.concatenate([silence, burst])

        tracker = visual_dynamics.StemDynamicsTracker(phase_offset_s=0.0)
        # Even with Low quality update_interval_s=0.11, fast 512-pt FFT & spark detector must run every 16ms frame!
        tracker.update(
            audio,
            sr // 8,
            sr,
            dt=dt,
            rel_loudness=0.0,
            decay_s=0.35,
            active_rgb=(255, 120, 90),
            update_interval_s=0.11,
        )
        self.assertEqual(tracker.spark_energy, 0.0)
        self.assertLess(float(np.max(tracker.bands)), 0.05)

        # Advance 4 frames (~66ms, well below 0.11s) directly into the active burst
        max_band = 0.0
        max_spark = 0.0
        for step in range(4):
            tracker.update(
                audio,
                sr // 4 + 1024 + step * 512,
                sr,
                dt=dt,
                rel_loudness=0.9,
                decay_s=0.35,
                active_rgb=(255, 120, 90),
                update_interval_s=0.11,
            )
            max_band = max(max_band, float(np.max(tracker.bands)))
            max_spark = max(max_spark, float(tracker.spark_energy))

        self.assertGreater(max_band, 0.45)
        self.assertGreater(max_spark, 0.35)

    def test_preset_for_stem_distinct_instruments(self):
        self.assertEqual(box_options.preset_for_stem("drums_low").render_mode, "glow")
        self.assertEqual(box_options.preset_for_stem("drums_high").render_mode, "sparks")
        self.assertEqual(box_options.preset_for_stem("bass").render_mode, "filled")
        self.assertEqual(box_options.preset_for_stem("piano").render_mode, "piano_keys")
        self.assertEqual(box_options.preset_for_stem("other_harm_left").render_mode, "spectrum")
        self.assertEqual(box_options.preset_for_stem("guitar_center").render_mode, "adaptive_wave")
        self.assertEqual(box_options.preset_for_stem("vocals").render_mode, "adaptive_wave")
        self.assertEqual(box_options.preset_for_stem("vocals").chromesthesia_palette, "newton")

    def test_all_bg_modes_and_loudness_modes_paint_cleanly(self):
        sr = 44100
        grid = scope.ScopeGrid()
        grid.resize(800, 400)
        grid.set_settings(columns=2, window_ms=30, center=True, colors=True)
        grid.set_song(
            ["Drums Low", "Piano", "Other Harm", "Drums High"],
            [_sine(90.0, sr), _sine(440.0, sr), _sine(330.0, sr), _sine(4000.0, sr)],
            sr,
            raw_names=["drums_low", "piano", "other_harm", "drums_high"],
        )
        grid.tick(sr // 4, 0.05)
        # Force visible hit levels to exercise background painting paths
        for dyn in grid._dynamics:
            dyn.hit_level = 0.85
            dyn.hit_rgb = (255, 140, 80)
            dyn.ripples = [visual_dynamics.HitRipple(age=0.35, strength=0.9, rgb=(255, 200, 90))]

        img = QImage(grid.size(), QImage.Format.Format_ARGB32)
        for bg_mode, _ in box_options.BG_MODES:
            for l_mode, _ in box_options.LOUDNESS_MODES:
                with self.subTest(bg_mode=bg_mode, loudness_mode=l_mode):
                    grid.apply_style_to_all(
                        box_options.BoxStyle(
                            render_mode="spectrum",
                            color_mode="chromesthesia",
                            bg_mode=bg_mode,
                            loudness_mode=l_mode,
                            bg_intensity=0.85,
                            bg_decay_s=0.5,
                        )
                    )
                    grid.render(img)

    def test_expressive_vs_auto_loudness_scaling(self):
        sr = 44100
        loud = _sine(220.0, sr=sr, seconds=0.5, amp=0.8)
        quiet_bleed = _sine(220.0, sr=sr, seconds=0.5, amp=0.025)  # ~ -30 dB
        grid = scope.ScopeGrid()
        grid.resize(640, 320)
        grid.set_song(["Loud", "Bleed"], [loud, quiet_bleed], sr)
        for step in range(5):
            grid.tick(sr // 4 + step * 128, 0.02)

        exp_style = box_options.BoxStyle(loudness_mode="expressive")
        auto_style = box_options.BoxStyle(loudness_mode="auto")

        loud_exp = float(np.max(np.abs(grid._prepare_display_norm(0, grid._tracers[0], exp_style))))
        bleed_exp = float(np.max(np.abs(grid._prepare_display_norm(1, grid._tracers[1], exp_style))))
        self.assertLess(bleed_exp, loud_exp * 0.35)

        loud_auto = float(np.max(np.abs(grid._prepare_display_norm(0, grid._tracers[0], auto_style))))
        bleed_auto = float(np.max(np.abs(grid._prepare_display_norm(1, grid._tracers[1], auto_style))))
        self.assertGreater(bleed_auto, loud_auto * 0.75)

    def test_set_song_applies_phase_safe_stereo_and_auto_presets_button(self):
        sr = 44100
        sig = _sine(523.25, sr=sr, seconds=0.5, amp=0.5)
        anti_stereo = np.stack([sig, -sig], axis=1)
        naive_zero_mono = np.zeros_like(sig)

        grid = scope.ScopeGrid()
        grid.resize(640, 320)
        grid.set_song(
            ["Piano", "Drums Low"],
            [naive_zero_mono, naive_zero_mono],
            sr,
            stereos=[anti_stereo, np.stack([sig, sig], axis=1)],
            raw_names=["piano", "drums_low"],
        )
        grid.tick(sr // 4, 0.02)
        self.assertGreater(grid._tracers[0].env, 0.2)
        self.assertGreater(float(np.max(np.abs(grid._tracers[0].norm))), 0.2)

        # Override style, then click Auto Presets button in dialog
        grid.apply_style_to_all(box_options.BoxStyle(render_mode="line", color_mode="default"))
        dlg = grid.open_box_options(0)
        self.assertIsNotNone(dlg)
        self.addCleanup(grid.close_options_dialog)
        dlg.auto_presets_btn.click()
        self._app.processEvents()
        self.assertEqual(grid.box_style(0).render_mode, "piano_keys")
        self.assertEqual(grid.box_style(1).render_mode, "glow")

    def test_graphics_quality_settings_timer_and_render_modes(self):
        # 1) SettingsDialog preserves and returns selected graphics_quality
        for quality in ("low", "medium", "high"):
            with self.subTest(dialog_quality=quality):
                s = dict(ui.DEFAULT_SETTINGS)
                s["graphics_quality"] = quality
                dlg = ui.SettingsDialog(s)
                self.addCleanup(dlg.close)
                self.assertEqual(dlg.values()["graphics_quality"], quality)

        # 2) MainWindow keeps timer interval fixed at 60 FPS while updating scope graphics quality
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        expected_ms = 1000 // config.SCOPE_FPS
        with (
            mock.patch.object(config, "SETTINGS_PATH", root / "settings.json"),
            mock.patch.object(config, "CACHE_ROOT", root / "cache"),
            mock.patch.object(config, "DB_PATH", root / "cache" / "dotsengine.sqlite3"),
        ):
            win = ui.MainWindow()
            self.addCleanup(win.close)
            for quality in ("low", "medium", "high"):
                with self.subTest(window_quality=quality):
                    win.settings["graphics_quality"] = quality
                    win._apply_graphics_quality()
                    self.assertEqual(win.scope.graphics_quality(), quality)
                    self.assertEqual(win._timer.interval(), expected_ms)

        # Unknown quality clamps to default
        grid = scope.ScopeGrid()
        grid.resize(640, 320)
        grid.set_graphics_quality("ultra_bogus")
        self.assertEqual(grid.graphics_quality(), config.GRAPHICS_QUALITY_DEFAULT)

        # 3) Switching quality updates per-box right-click styles cleanly
        sr = 44100
        grid.set_settings(columns=2, window_ms=30, center=True, colors=True)
        grid.set_song(
            ["Drums Low", "Piano", "Other Harm", "Drums High"],
            [_sine(90.0, sr), _sine(440.0, sr), _sine(330.0, sr), _sine(4000.0, sr)],
            sr,
            raw_names=["drums_low", "piano", "other_harm", "drums_high"],
        )
        grid.set_box_style(
            0,
            box_options.BoxStyle(
                render_mode="glow",
                bg_mode="radial",
                line_width=3,
                trail_echo=True,
                note_aura=True,
                bg_intensity=0.85,
            ),
        )
        grid.set_graphics_quality("low")
        low_style = grid.box_style(0)
        self.assertEqual(low_style.bg_mode, "wash")
        self.assertEqual(low_style.render_mode, "line")
        self.assertEqual(low_style.line_width, 1)
        self.assertFalse(low_style.trail_echo)
        self.assertFalse(low_style.note_aura)
        self.assertLessEqual(low_style.bg_intensity, 0.55)

        grid.set_graphics_quality("high")
        high_style = grid.box_style(0)
        self.assertEqual(high_style.bg_mode, "radial")
        self.assertEqual(high_style.render_mode, "glow")
        self.assertEqual(high_style.line_width, 2)

        # 4) All render modes + all bg_modes paint cleanly under low, medium, and high
        img = QImage(grid.size(), QImage.Format.Format_ARGB32)
        for quality in ("low", "medium", "high"):
            grid.set_graphics_quality(quality)
            grid.tick(sr // 4, 0.12)
            for dyn in grid._dynamics:
                dyn.hit_level = 0.85
                dyn.hit_rgb = (255, 140, 80)
                dyn.ripples = [visual_dynamics.HitRipple(age=0.35, strength=0.9, rgb=(255, 200, 90))]
            for mode_key, _ in box_options.RENDER_MODES:
                for bg_mode, _ in box_options.BG_MODES:
                    with self.subTest(quality=quality, render_mode=mode_key, bg_mode=bg_mode):
                        grid.apply_style_to_all(
                            box_options.BoxStyle(
                                render_mode=mode_key,
                                color_mode="chromesthesia",
                                bg_mode=bg_mode,
                                trail_echo=True,
                                show_note_badge=True,
                                note_aura=True,
                            )
                        )
                        grid.render(img)
            if quality == "low":
                for q in grid._trails:
                    self.assertEqual(len(q), 0)

    def test_ctrl_left_click_multiselect_and_group_editing(self):
        sr = 44100
        grid = scope.ScopeGrid()
        grid.resize(800, 400)
        grid.set_settings(columns=2, window_ms=30, center=True, colors=False)
        grid.set_song(
            ["Drums Low", "Bass", "Piano", "Vocals"],
            [_sine(90.0, sr), _sine(110.0, sr), _sine(440.0, sr), _sine(330.0, sr)],
            sr,
            raw_names=["drums_low", "bass", "piano", "vocals"],
        )
        self.addCleanup(grid.close_options_dialog)

        def cell_center(slot: int) -> QPointF:
            x0, y0, w, h = grid._cell_rect(slot)
            return QPointF(x0 + w / 2.0, y0 + h / 2.0)

        # Ctrl+Left-Click boxes 0 and 2 -> multi-selects without swapping
        p0 = cell_center(0)
        p2 = cell_center(2)
        grid.mousePressEvent(
            _mouse_event(
                QEvent.Type.MouseButtonPress,
                p0,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.ControlModifier,
            )
        )
        grid.mouseReleaseEvent(
            _mouse_event(
                QEvent.Type.MouseButtonRelease,
                p0,
                Qt.MouseButton.LeftButton,
                modifiers=Qt.KeyboardModifier.ControlModifier,
            )
        )
        grid.mousePressEvent(
            _mouse_event(
                QEvent.Type.MouseButtonPress,
                p2,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.ControlModifier,
            )
        )
        grid.mouseReleaseEvent(
            _mouse_event(
                QEvent.Type.MouseButtonRelease,
                p2,
                Qt.MouseButton.LeftButton,
                modifiers=Qt.KeyboardModifier.ControlModifier,
            )
        )
        self.assertEqual(grid.selected_stems(), [0, 2])
        self.assertEqual(grid.box_order(), [0, 1, 2, 3])

        # Paint selected boxes cleanly
        img = QImage(grid.size(), QImage.Format.Format_ARGB32)
        grid.render(img)

        # Give box 0 render_mode="glow" and box 2 render_mode="piano_keys"
        st0 = grid.box_style(0)
        st0.render_mode = "glow"
        grid.set_box_style(0, st0)

        st2 = grid.box_style(2)
        st2.render_mode = "piano_keys"
        grid.set_box_style(2, st2)

        # Right-click box 0 opens BoxOptionsDialog in group mode
        grid.mousePressEvent(
            _mouse_event(
                QEvent.Type.MouseButtonPress,
                p0,
                Qt.MouseButton.RightButton,
                Qt.MouseButton.RightButton,
            )
        )
        dlg = grid._options_dialog
        self.assertIsNotNone(dlg)
        self.assertEqual(len(dlg.target_stems), 2)
        self.assertEqual(set(dlg.target_stems), {0, 2})
        self.assertIn("2 boxes selected", dlg.windowTitle())

        # Change ONLY bg_decay_s slider -> updates BOTH without clobbering render_mode
        dlg.bg_decay_slider.setValue(120)
        self._app.processEvents()
        self.assertAlmostEqual(grid.box_style(0).bg_decay_s, 1.20, places=2)
        self.assertAlmostEqual(grid.box_style(2).bg_decay_s, 1.20, places=2)
        self.assertEqual(grid.box_style(0).render_mode, "glow")
        self.assertEqual(grid.box_style(2).render_mode, "piano_keys")

        # Toggle mute_btn in group mode -> emits stem_mute_requested for BOTH 0 and 2
        mutes: list[tuple[int, bool]] = []
        grid.stem_mute_requested.connect(lambda idx, on: mutes.append((idx, on)))
        dlg.mute_btn.setChecked(True)
        self._app.processEvents()
        self.assertEqual(set(mutes), {(0, True), (2, True)})

        # Click Reset Selected -> resets both boxes 0 and 2
        self.assertEqual(dlg.reset_box_btn.text(), "Reset Selected")
        dlg.reset_box_btn.click()
        self._app.processEvents()
        self.assertEqual(grid.box_style(0).render_mode, "line")
        self.assertEqual(grid.box_style(2).render_mode, "line")

        # Plain left-click (no drag) clears selection
        p1 = cell_center(1)
        grid.mousePressEvent(
            _mouse_event(
                QEvent.Type.MouseButtonPress,
                p1,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
            )
        )
        grid.mouseReleaseEvent(
            _mouse_event(
                QEvent.Type.MouseButtonRelease,
                p1,
                Qt.MouseButton.LeftButton,
            )
        )
        self.assertEqual(grid.selected_stems(), [])


if __name__ == "__main__":
    unittest.main()
