"""Comprehensive headless unit tests for Sub-Instrument Discovery & Cross-Box Isolation."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import soundfile as sf

DESKTOP_DIR = Path(__file__).resolve().parents[1]
if str(DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(DESKTOP_DIR))

from PySide6.QtWidgets import QApplication

import box_options
import cache
import config
import scope
import stage2
import sub_instruments
import sub_instruments_ui
import ui


def _get_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _stereo_sine(
    freq_hz: float,
    sr: int = 8000,
    seconds: float = 2.0,
    amp: float = 0.3,
    pan: float = 0.5,
) -> np.ndarray:
    t = np.arange(int(round(sr * seconds)), dtype=np.float32) / float(sr)
    wave = (amp * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)
    l_gain = float(np.sqrt(max(0.0, 1.0 - pan) * 2.0)) if pan != 0.5 else 1.0
    r_gain = float(np.sqrt(max(0.0, pan) * 2.0)) if pan != 0.5 else 1.0
    return np.ascontiguousarray(np.stack([wave * l_gain, wave * r_gain], axis=1), dtype=np.float32)


def _pulsed_stereo_sine(
    freq_hz: float,
    sr: int = 8000,
    seconds: float = 2.0,
    amp: float = 0.4,
    pulse_hz: float = 2.5,
    decay: float = 10.0,
) -> np.ndarray:
    t = np.arange(int(round(sr * seconds)), dtype=np.float32) / float(sr)
    phase = np.mod(t * pulse_hz, 1.0)
    env = np.exp(-decay * phase).astype(np.float32)
    wave = (amp * env * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)
    return np.ascontiguousarray(np.stack([wave, wave], axis=1), dtype=np.float32)


def _rms(stereo: np.ndarray) -> float:
    arr = np.asarray(stereo, dtype=np.float64)
    if arr.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(arr * arr)))


def _band_energy(stereo: np.ndarray, sr: int, freq_hz: float, bw_hz: float = 120.0) -> float:
    mono = np.asarray(stereo, dtype=np.float64).mean(axis=1)
    if mono.size == 0:
        return 0.0
    win = np.hanning(mono.size)
    spec = np.abs(np.fft.rfft(mono * win))
    freqs = np.fft.rfftfreq(mono.size, d=1.0 / float(sr))
    mask = np.abs(freqs - freq_hz) <= bw_hz
    if not np.any(mask):
        return 0.0
    return float(np.sqrt(np.sum(spec[mask] ** 2)))


def _make_song(
    stems: tuple[str, ...],
    stem_map: dict[str, np.ndarray],
    sr: int = 8000,
    sha: str = "a" * 64,
    model: str = "htdemucs_6s",
) -> cache.Song:
    first = next(iter(stem_map.values()))
    frames = first.shape[0]
    stereos = [
        np.ascontiguousarray(
            stem_map.get(s, np.zeros((frames, 2), dtype=np.float32)),
            dtype=np.float32,
        )
        for s in stems
    ]
    monos = [np.ascontiguousarray(arr.mean(axis=1, dtype=np.float32), dtype=np.float32) for arr in stereos]
    return cache.Song(
        sha=sha,
        path="song.wav",
        title="Test Song",
        duration=frames / float(sr),
        sr=sr,
        stereo=stereos,
        mono=monos,
        model=model,
        stems=stems,
    )


class _FakeOutputStream:
    """Minimal mock of sounddevice.OutputStream for headless preview tests."""

    def __init__(self, samplerate, channels, dtype, callback):
        self.samplerate = samplerate
        self.channels = channels
        self.dtype = dtype
        self.callback = callback
        self.started = False
        self.aborted = False
        self.closed = False

    def start(self):
        self.started = True

    def abort(self):
        self.aborted = True

    def close(self):
        self.closed = True


class _TempConfigMixin:
    def _setup_temp_config(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        for attr, value in (
            ("SETTINGS_PATH", self.root / "settings.json"),
            ("CACHE_ROOT", self.root / "cache"),
            ("DB_PATH", self.root / "cache" / "dotsengine.sqlite3"),
            ("INSTRUMENTS_DIR", self.root / "instruments"),
        ):
            p = mock.patch.object(config, attr, value)
            p.start()
            self.addCleanup(p.stop)


class TestDefaultDonorStems(unittest.TestCase):
    def test_htdemucs_6s_other(self):
        stems = ("drums", "bass", "other", "vocals", "guitar", "piano")
        donors = sub_instruments.default_donor_stems(stems, "other")
        self.assertEqual(donors, ["other", "guitar", "piano"])

    def test_dynamic_stems_other_harm_center(self):
        stems = (
            "drums_low",
            "drums_high",
            "bass",
            "other_harm_left",
            "other_harm_center",
            "other_perc",
            "vocals",
            "guitar",
            "piano",
        )
        donors = sub_instruments.default_donor_stems(stems, "other_harm_center")
        self.assertEqual(
            donors,
            ["other_harm_left", "other_harm_center", "guitar", "piano"],
        )

    def test_always_includes_source_stem_even_vocals(self):
        stems = ("drums", "bass", "other", "vocals", "guitar", "piano")
        donors = sub_instruments.default_donor_stems(stems, "vocals")
        self.assertIn("vocals", donors)
        self.assertEqual(donors, ["other", "vocals", "guitar", "piano"])


class TestSubInstrumentDiscovery(unittest.TestCase):
    def _multi_timbre_clip(self, sr: int = 8000, seconds: float = 3.0) -> np.ndarray:
        pad = _stereo_sine(250.0, sr=sr, seconds=seconds, amp=0.32)
        bell = _pulsed_stereo_sine(2400.0, sr=sr, seconds=seconds, amp=0.45, pulse_hz=2.0, decay=12.0)
        lead = _stereo_sine(900.0, sr=sr, seconds=seconds, amp=0.25)
        t = np.arange(pad.shape[0], dtype=np.float32) / float(sr)
        lead_gate = ((t >= 0.4) & (t <= 2.4)).astype(np.float32)[:, None]
        return np.ascontiguousarray(pad + bell + lead * lead_gate, dtype=np.float32)

    def test_discovery_candidates_and_determinism(self):
        sr = 8000
        clip = self._multi_timbre_clip(sr=sr, seconds=3.0)
        res1 = sub_instruments.discover_sub_instruments(clip, sr, "other")
        res2 = sub_instruments.discover_sub_instruments(clip, sr, "other")

        self.assertGreaterEqual(len(res1.candidates), 2)
        self.assertLessEqual(len(res1.candidates), 4)

        shares = [c.energy_share for c in res1.candidates]
        self.assertEqual(shares, sorted(shares, reverse=True))

        for c in res1.candidates:
            self.assertTrue(c.suggested_name.strip())
            self.assertTrue(c.description.strip())
            self.assertEqual(c.preview_stereo.ndim, 2)
            self.assertEqual(c.preview_stereo.shape[1], 2)
            self.assertEqual(c.preview_stereo.dtype, np.float32)
            self.assertGreater(c.preview_stereo.shape[0], 0)
            self.assertTrue(np.all(np.isfinite(c.preview_stereo)))

        # Determinism across two calls
        np.testing.assert_allclose(res1.W, res2.W, atol=1e-6)
        np.testing.assert_allclose(res1.H_pool, res2.H_pool, atol=1e-6)
        self.assertEqual(
            [c.suggested_name for c in res1.candidates],
            [c.suggested_name for c in res2.candidates],
        )

    def test_silent_audio_returns_empty_cleanly(self):
        sr = 8000
        silent = np.zeros((sr * 2, 2), dtype=np.float32)
        res = sub_instruments.discover_sub_instruments(silent, sr, "other")
        self.assertEqual(len(res.candidates), 0)
        self.assertEqual(res.W.shape[1], 0)
        self.assertTrue(np.all(np.isfinite(res.W)))

    def test_cancel_check_raises(self):
        sr = 8000
        clip = self._multi_timbre_clip(sr=sr, seconds=2.0)
        with self.assertRaises(sub_instruments.SubInstrumentCancelled):
            sub_instruments.discover_sub_instruments(
                clip, sr, "other", cancel_check=lambda: True
            )


class TestCrossBoxIsolationAndSplit(unittest.TestCase):
    def test_isolate_cross_box_nmf_bleed_pulling_and_additivity(self):
        sr = 8000
        seconds = 2.0
        synth_high = _pulsed_stereo_sine(2200.0, sr=sr, seconds=seconds, amp=0.5, pulse_hz=3.0, decay=10.0)
        pad_low = _stereo_sine(260.0, sr=sr, seconds=seconds, amp=0.35)
        real_guitar = _stereo_sine(520.0, sr=sr, seconds=seconds, amp=0.35)
        real_piano = _stereo_sine(1050.0, sr=sr, seconds=seconds, amp=0.30)

        other = (pad_low + 0.60 * synth_high).astype(np.float32)
        guitar = (real_guitar + 0.40 * synth_high).astype(np.float32)
        piano = (real_piano + 0.25 * synth_high).astype(np.float32)

        disc = sub_instruments.discover_sub_instruments(other, sr, "other")
        self.assertGreaterEqual(len(disc.candidates), 2)
        high_cand = max(disc.candidates, key=lambda c: c.centroid_hz)
        self.assertGreater(high_cand.centroid_hz, 1200.0)

        donors = ["other", "guitar", "piano"]
        stem_stereos = {"other": other, "guitar": guitar, "piano": piano}
        results = sub_instruments.isolate_cross_box_nmf(
            disc,
            stem_stereos,
            selected=[(high_cand.index, "High Synth")],
            donor_stems=donors,
        )
        self.assertEqual(len(results), 1)
        res = results[0]

        # sum(donor_pulled.values()) == target_stereo
        pulled_sum = sum(res.donor_pulled.values())
        np.testing.assert_allclose(pulled_sum, res.target_stereo, atol=1e-4)

        # Non-zero bleed pulled from BOTH guitar and piano
        self.assertGreater(_rms(res.donor_pulled["guitar"]), 0.01)
        self.assertGreater(_rms(res.donor_pulled["piano"]), 0.01)

        # Bleed at 2200 Hz in cleaned guitar dropped substantially, real_guitar at 520 Hz preserved
        cleaned_guitar = guitar - res.donor_pulled["guitar"]
        bleed_before = _band_energy(guitar, sr, 2200.0, bw_hz=150.0)
        bleed_after = _band_energy(cleaned_guitar, sr, 2200.0, bw_hz=150.0)
        self.assertLess(bleed_after, bleed_before * 0.45)

        gtr_before = _band_energy(guitar, sr, 520.0, bw_hz=120.0)
        gtr_after = _band_energy(cleaned_guitar, sr, 520.0, bw_hz=120.0)
        self.assertGreater(gtr_after, gtr_before * 0.80)

        # Exact full-mix additivity when applied to cache.Song
        stems = ("drums", "bass", "other", "vocals", "guitar", "piano")
        raw_song = _make_song(stems, stem_stereos, sr=sr)
        ext = stage2.Stage2Extraction(
            key="high_synth-test",
            instrument_name=res.instrument_name,
            stem_key=res.stem_key,
            source_stem=res.source_stem,
            query_path="",
            query_sha="q" * 64,
            backend=res.backend,
            target_stereo=res.target_stereo,
            residual_stereo=res.residual_stereo,
            sr=sr,
            donor_stems=res.donor_stems,
            donor_pulled=res.donor_pulled,
            base_mode="raw",
        )
        applied = stage2.apply_stage2_to_song(raw_song, [ext])
        np.testing.assert_allclose(sum(applied.stereo), sum(raw_song.stereo), atol=1e-4)

    def test_split_target_across_donors_additivity_and_proportionality(self):
        sr = 8000
        tone = _stereo_sine(1000.0, sr=sr, seconds=1.0, amp=0.4)
        # First half has loud donor_a, second half is completely silent in both donors
        half = tone.shape[0] // 2
        donor_a = np.zeros_like(tone)
        donor_b = np.zeros_like(tone)
        donor_a[:half] = tone[:half] * 0.75
        donor_b[:half] = tone[:half] * 0.25
        target = tone.copy()

        parts = sub_instruments.split_target_across_donors(
            target, {"other": donor_a, "guitar": donor_b}
        )
        self.assertEqual(set(parts.keys()), {"other", "guitar"})
        for arr in parts.values():
            self.assertTrue(np.all(np.isfinite(arr)))

        np.testing.assert_allclose(parts["other"] + parts["guitar"], target, atol=1e-4)
        # First half: donor_a has 3x amplitude (9x power) vs donor_b
        self.assertGreater(_rms(parts["other"][:half]), _rms(parts["guitar"][:half]) * 5.0)
        # Second half well past STFT overlap (truly silent bins): finite and split equally
        silent_start = half + config.SUBINST_NMF_NFFT
        self.assertTrue(np.all(np.isfinite(parts["other"][silent_start:])))
        self.assertTrue(np.all(np.isfinite(parts["guitar"][silent_start:])))
        np.testing.assert_allclose(parts["other"][silent_start:], parts["guitar"][silent_start:], atol=1e-5)


class TestCrossBoxStage2CacheAndJob(_TempConfigMixin, unittest.TestCase):
    def setUp(self):
        self._setup_temp_config()

    def test_crossbox_cache_roundtrip_and_missing_pulled_file(self):
        sr = 8000
        sha = "c" * 64
        model = "htdemucs_6s"
        other = _stereo_sine(300.0, sr=sr, seconds=1.0, amp=0.3) + _stereo_sine(1800.0, sr=sr, seconds=1.0, amp=0.2)
        guitar = _stereo_sine(500.0, sr=sr, seconds=1.0, amp=0.3) + _stereo_sine(1800.0, sr=sr, seconds=1.0, amp=0.1)
        piano = _stereo_sine(1000.0, sr=sr, seconds=1.0, amp=0.25) + _stereo_sine(1800.0, sr=sr, seconds=1.0, amp=0.08)

        pulled_other = _stereo_sine(1800.0, sr=sr, seconds=1.0, amp=0.2)
        pulled_guitar = _stereo_sine(1800.0, sr=sr, seconds=1.0, amp=0.1)
        pulled_piano = _stereo_sine(1800.0, sr=sr, seconds=1.0, amp=0.08)
        target = pulled_other + pulled_guitar + pulled_piano
        residual = other - pulled_other

        res = sub_instruments.CrossBoxExtractionResult(
            instrument_name="Lead Bell",
            stem_key="s2_lead_bell",
            source_stem="other",
            donor_stems=("other", "guitar", "piano"),
            target_stereo=target,
            residual_stereo=residual,
            donor_pulled={"other": pulled_other, "guitar": pulled_guitar, "piano": pulled_piano},
            sr=sr,
            backend="nmf_crossbox",
        )

        key = stage2.save_crossbox_extraction(
            sha, model, res, query_sha="1" * 64, base_mode="dynamic"
        )
        self.assertTrue(stage2.is_stage2_complete(sha, key, model))

        loaded = stage2.load_stage2_extraction(sha, key, model)
        self.assertEqual(loaded.base_mode, "dynamic")
        self.assertEqual(loaded.stem_key, "s2_lead_bell")
        self.assertEqual(loaded.donor_stems, ("other", "guitar", "piano"))
        self.assertIsNotNone(loaded.donor_pulled)

        stems = ("drums", "bass", "other", "vocals", "guitar", "piano")
        raw_song = _make_song(stems, {"other": other, "guitar": guitar, "piano": piano}, sr=sr, sha=sha, model=model)
        applied = stage2.apply_stage2_to_song(raw_song, [loaded])

        self.assertIn("s2_lead_bell", applied.stems)
        self.assertIn("other_residual", applied.stems)
        self.assertIn("guitar", applied.stems)
        self.assertIn("piano", applied.stems)
        self.assertNotIn("other", applied.stems)
        np.testing.assert_allclose(sum(applied.stereo), sum(raw_song.stereo), atol=1e-4)

        # Guitar bleed subtracted
        gtr_idx = applied.stems.index("guitar")
        self.assertLess(_band_energy(applied.stereo[gtr_idx], sr, 1800.0), 1e-1)

        # Removing one pulled_*.flac invalidates completeness
        pulled_file = stage2.stage2_root(sha, model) / key / "pulled_piano.flac"
        self.assertTrue(pulled_file.is_file())
        pulled_file.unlink()
        self.assertFalse(stage2.is_stage2_complete(sha, key, model))

    def test_crossbox_banquet_job_fake_worker_and_cancel(self):
        sha = "d" * 64
        model = "htdemucs_6s"
        sr = 8000
        other = _stereo_sine(280.0, sr=sr, seconds=0.6, amp=0.25)
        guitar = _stereo_sine(550.0, sr=sr, seconds=0.6, amp=0.20)
        piano = _stereo_sine(1100.0, sr=sr, seconds=0.6, amp=0.15)
        qry_path = self.root / "query.wav"
        sf.write(str(qry_path), other[: sr // 4], sr, format="WAV", subtype="PCM_24")

        fake_worker = self.root / "fake_cb_banquet.py"
        fake_worker.write_text(
            textwrap.dedent(
                """\
                import argparse, json, time
                from pathlib import Path
                import soundfile as sf

                p = argparse.ArgumentParser()
                p.add_argument("--input")
                p.add_argument("--query")
                p.add_argument("--out")
                p.add_argument("--banquet-dir")
                p.add_argument("--checkpoint")
                p.add_argument("--device")
                p.add_argument("--instrument-name")
                p.add_argument("--stem-key")
                p.add_argument("--source-stem")
                p.add_argument("--query-sha")
                p.add_argument("--key")
                args = p.parse_args()

                print(json.dumps({"stage": "Separating", "fraction": 0.5}), flush=True)
                time.sleep(0.03)
                inp, sr = sf.read(args.input, dtype="float32", always_2d=True)
                target = inp * 0.4
                residual = inp - target
                out = Path(args.out)
                sf.write(str(out / "target.flac"), target, sr, format="FLAC", subtype="PCM_24")
                sf.write(str(out / "residual.flac"), residual, sr, format="FLAC", subtype="PCM_24")
                meta = {
                    "version": 1,
                    "key": args.key,
                    "instrument_name": args.instrument_name,
                    "stem_key": args.stem_key,
                    "source_stem": args.source_stem,
                    "query_path": args.query,
                    "query_sha": args.query_sha,
                    "backend": "banquet",
                    "created_at": "2026-12-31T12:00:00+00:00",
                }
                (out / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
                print(json.dumps({"stage": "Done", "fraction": 1.0}), flush=True)
                """
            ),
            encoding="utf-8",
        )

        donors = {"other": other, "guitar": guitar, "piano": piano}
        job = stage2.CrossBoxBanquetJob(
            sha=sha,
            model_name=model,
            source_stem="other",
            donor_stereos=donors,
            sr=sr,
            query_path=qry_path,
            query_sha="e" * 64,
            instrument_name="Pad Synth",
            base_mode="raw",
            python_exe=sys.executable,
            worker_script=fake_worker,
            banquet_dir=self.root,
            checkpoint=fake_worker,
        )
        job.start()
        deadline = time.perf_counter() + 10.0
        result = None
        while time.perf_counter() < deadline:
            result = job.poll()
            if result is not None:
                break
            time.sleep(0.02)
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "done")
        job.finish()

        meta = job.finalize_crossbox()
        self.assertEqual(meta["backend"], "banquet_crossbox")
        self.assertFalse(job.input_path.exists())  # donor_mix.flac cleaned up

        stage2.publish_stage2(job.temp_dir, sha, job.key, model=model)
        self.assertTrue(stage2.is_stage2_complete(sha, job.key, model=model))

        loaded = stage2.load_stage2_extraction(sha, job.key, model=model)
        raw_song = _make_song(("drums", "bass", "other", "vocals", "guitar", "piano"), donors, sr=sr, sha=sha, model=model)
        applied = stage2.apply_stage2_to_song(raw_song, [loaded])
        np.testing.assert_allclose(sum(applied.stereo), sum(raw_song.stereo), atol=1e-4)

        # Cancel removes only .tmp- directory and keeps completed extraction intact
        cancel_job = stage2.CrossBoxBanquetJob(
            sha=sha,
            model_name=model,
            source_stem="other",
            donor_stereos=donors,
            sr=sr,
            query_path=qry_path,
            query_sha="f" * 64,
            instrument_name="Second Synth",
            python_exe=sys.executable,
            worker_script=fake_worker,
            banquet_dir=self.root,
            checkpoint=fake_worker,
        )
        cancel_job.start()
        time.sleep(0.02)
        tmp_dir = cancel_job.temp_dir
        self.assertTrue(cancel_job.cancel())
        self.assertFalse(tmp_dir.exists())
        self.assertTrue(stage2.is_stage2_complete(sha, job.key, model=model))


class TestSubInstrumentsHeadlessUI(_TempConfigMixin, unittest.TestCase):
    def setUp(self):
        self._app = _get_qapp()
        self._setup_temp_config()

    def _fake_discovery(self, sr: int = 8000) -> sub_instruments.DiscoveryResult:
        n_fft = config.SUBINST_NMF_NFFT
        n_bins = n_fft // 2 + 1
        W = np.full((n_bins, 2), 1.0 / n_bins, dtype=np.float32)
        H = np.ones((2, 10), dtype=np.float32)
        prev = _stereo_sine(440.0, sr=sr, seconds=0.5, amp=0.2)
        cands = [
            sub_instruments.SubInstrumentCandidate(
                index=0,
                suggested_name="Warm Pad",
                description="~300 Hz · Sustained · 60% energy · Best @ 00:00",
                energy_share=0.6,
                centroid_hz=300.0,
                attack_sharpness=0.1,
                flatness=0.1,
                preview_start_s=0.0,
                preview_end_s=0.5,
                preview_stereo=prev,
                default_selected=True,
            ),
            sub_instruments.SubInstrumentCandidate(
                index=1,
                suggested_name="High Bell",
                description="~2.4 kHz · Plucky · 40% energy · Best @ 00:01",
                energy_share=0.4,
                centroid_hz=2400.0,
                attack_sharpness=0.5,
                flatness=0.1,
                preview_start_s=0.5,
                preview_end_s=1.0,
                preview_stereo=prev,
                default_selected=True,
            ),
        ]
        return sub_instruments.DiscoveryResult(
            source_stem="other",
            sr=sr,
            n_fft=n_fft,
            hop=config.SUBINST_NMF_HOP,
            frames=sr,
            W=W,
            H_pool=H,
            pool_factor=1,
            candidates=cands,
        )

    def test_box_options_dialog_and_scope_grid_signal(self):
        dlg = box_options.BoxOptionsDialog(2, "Other", box_options.BoxStyle())
        self.addCleanup(dlg.close)
        self.assertTrue(dlg.scan_subinst_btn.isEnabled())
        emitted: list[int] = []
        dlg.scan_sub_instruments_requested.connect(emitted.append)
        dlg.scan_subinst_btn.click()
        self.assertEqual(emitted, [2])

        # Multi-box mode disables button
        dlg.set_group_target([2, 4], ["Other", "Guitar"], box_options.BoxStyle())
        self.assertFalse(dlg.scan_subinst_btn.isEnabled())

        # ScopeGrid forwards signal
        grid = scope.ScopeGrid()
        self.addCleanup(grid.close)
        stems = ("drums", "bass", "other", "vocals", "guitar", "piano")
        monos = [np.zeros(4000, dtype=np.float32) for _ in stems]
        grid.set_song([config.stem_label(s) for s in stems], monos, 8000, raw_names=list(stems))
        fwd: list[int] = []
        grid.scan_sub_instruments_requested.connect(fwd.append)
        box_dlg = grid.open_box_options(2)
        self.assertIsNotNone(box_dlg)
        self.addCleanup(box_dlg.close)
        box_dlg.scan_subinst_btn.click()
        self.assertEqual(fwd, [2])

    def test_scan_sub_instruments_dialog_headless(self):
        stems = ("drums", "bass", "other", "vocals", "guitar", "piano")
        src = _stereo_sine(440.0, sr=8000, seconds=1.0, amp=0.2)
        disc = self._fake_discovery(sr=8000)

        with mock.patch.object(stage2, "check_banquet_ready", return_value=(False, "Not installed")):
            dlg = sub_instruments_ui.ScanSubInstrumentsDialog(
                source_stem="other",
                source_label="Other",
                source_stereo=src,
                sr=8000,
                all_stems=stems,
                auto_start=False,
            )
            self.addCleanup(dlg.close)
            self.assertFalse(dlg.banquet_radio.isEnabled())
            self.assertFalse(dlg.extract_btn.isEnabled())

            # Donor checkbox defaults
            self.assertTrue(dlg._donor_checks["other"].isChecked())
            self.assertFalse(dlg._donor_checks["other"].isEnabled())
            self.assertTrue(dlg._donor_checks["guitar"].isChecked())
            self.assertTrue(dlg._donor_checks["piano"].isChecked())
            self.assertFalse(dlg._donor_checks["drums"].isChecked())
            self.assertFalse(dlg._donor_checks["bass"].isChecked())
            self.assertFalse(dlg._donor_checks["vocals"].isChecked())

            # Populate discovery
            dlg.populate_discovery(disc)
            self.assertEqual(len(dlg._candidate_rows), 2)
            self.assertTrue(dlg.extract_btn.isEnabled())

            # Rename first candidate
            dlg._candidate_rows[0]["name_edit"].setText("Custom Pad")

            # Uncheck all disables extract_btn
            for row in dlg._candidate_rows:
                row["check"].setChecked(False)
            self.assertFalse(dlg.extract_btn.isEnabled())

            # Re-check both and inspect values()
            for row in dlg._candidate_rows:
                row["check"].setChecked(True)
            self.assertTrue(dlg.extract_btn.isEnabled())
            vals = dlg.values()
            self.assertEqual(vals["selected"], [(0, "Custom Pad"), (1, "High Bell")])
            self.assertEqual(vals["donor_stems"], ["other", "guitar", "piano"])
            self.assertEqual(vals["mode"], "nmf")

            # Preview toggles cleanly with mocked sounddevice.OutputStream
            fake_streams: list[_FakeOutputStream] = []

            def _make_stream(**kwargs):
                st = _FakeOutputStream(**kwargs)
                fake_streams.append(st)
                return st

            fake_sd = mock.MagicMock()
            fake_sd.OutputStream.side_effect = _make_stream
            prev_btn = dlg._candidate_rows[0]["preview_btn"]
            with mock.patch.dict(sys.modules, {"sounddevice": fake_sd}):
                prev_btn.click()
                self.assertEqual(prev_btn.text(), "■ Stop")
                self.assertEqual(len(fake_streams), 1)
                self.assertTrue(fake_streams[0].started)
                prev_btn.click()
                self.assertEqual(prev_btn.text(), "▶ Preview (3s)")
                self.assertTrue(fake_streams[0].closed)

            # Degrades gracefully when OutputStream raises
            bad_sd = mock.MagicMock()
            bad_sd.OutputStream.side_effect = RuntimeError("No audio device")
            with mock.patch.dict(sys.modules, {"sounddevice": bad_sd}):
                prev_btn.click()
                self.assertEqual(prev_btn.text(), "▶ Preview (3s)")
                self.assertIn("unavailable", dlg.scan_status.text().lower())

        with mock.patch.object(stage2, "check_banquet_ready", return_value=(True, "Ready")):
            dlg2 = sub_instruments_ui.ScanSubInstrumentsDialog(
                source_stem="other",
                source_label="Other",
                source_stereo=src,
                sr=8000,
                all_stems=stems,
                auto_start=False,
            )
            self.addCleanup(dlg2.close)
            self.assertTrue(dlg2.banquet_radio.isEnabled())

    def test_main_window_nmf_integration_preserves_raw_song_and_additivity(self):
        sr = 8000
        seconds = 1.5
        synth_high = _pulsed_stereo_sine(2200.0, sr=sr, seconds=seconds, amp=0.45, pulse_hz=3.0, decay=10.0)
        pad_low = _stereo_sine(260.0, sr=sr, seconds=seconds, amp=0.3)
        real_guitar = _stereo_sine(520.0, sr=sr, seconds=seconds, amp=0.25)
        real_piano = _stereo_sine(1050.0, sr=sr, seconds=seconds, amp=0.22)

        other = (pad_low + 0.6 * synth_high).astype(np.float32)
        guitar = (real_guitar + 0.35 * synth_high).astype(np.float32)
        piano = (real_piano + 0.25 * synth_high).astype(np.float32)
        stems = ("drums", "bass", "other", "vocals", "guitar", "piano")
        raw_song = _make_song(stems, {"other": other, "guitar": guitar, "piano": piano}, sr=sr, sha="e" * 64)
        orig_raw_mix = sum(raw_song.stereo).copy()
        orig_raw_stems = raw_song.stems

        disc = sub_instruments.discover_sub_instruments(other, sr, "other")
        high_cand = max(disc.candidates, key=lambda c: c.centroid_hz)

        fake_dlg = mock.MagicMock()
        fake_dlg.exec.return_value = True
        fake_dlg.values.return_value = {
            "discovery": disc,
            "selected": [(high_cand.index, "Synth Lead")],
            "donor_stems": ["other", "guitar", "piano"],
            "mode": "nmf",
        }

        fake_player = mock.MagicMock(playing=False, sr=sr, length=int(sr * seconds))
        fake_player.position.return_value = 0
        with mock.patch.object(ui, "Player", return_value=fake_player):
            win = ui.MainWindow()
            self.addCleanup(win.close)
            win._set_song(raw_song)

            with mock.patch.object(sub_instruments_ui, "ScanSubInstrumentsDialog", return_value=fake_dlg):
                win.open_scan_sub_instruments(2)  # 'other'

            self.assertIsNotNone(win._subinst_worker)
            deadline = time.perf_counter() + 15.0
            while win._subinst_worker is not None and time.perf_counter() < deadline:
                self._app.processEvents()
                time.sleep(0.01)
            self._app.processEvents()

            self.assertIsNone(win._subinst_worker)
            self.assertFalse(win._busy)
            self.assertIn("s2_synth_lead", win.song.stems)
            self.assertIn("other_residual", win.song.stems)
            self.assertNotIn("other", win.song.stems)

            # _raw_song must NOT be overwritten
            self.assertEqual(win._raw_song.stems, orig_raw_stems)
            np.testing.assert_allclose(sum(win._raw_song.stereo), orig_raw_mix, atol=1e-6)

            # Total mix additivity holds
            np.testing.assert_allclose(sum(win.song.stereo), orig_raw_mix, atol=1e-4)

            # Stage-2 cache on disk is complete
            cached = stage2.list_stage2_extractions(raw_song.sha, model=raw_song.model)
            self.assertEqual(len(cached), 1)
            self.assertTrue(stage2.is_stage2_complete(raw_song.sha, cached[0]["key"], model=raw_song.model))


if __name__ == "__main__":
    unittest.main()
