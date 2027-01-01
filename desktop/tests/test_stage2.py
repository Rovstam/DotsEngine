"""Tests for Stage-2 Banquet query-by-example instrument extraction and UI dialog."""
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

import cache
import config
import stage2
import stage2_ui


def _get_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _stereo_sine(freq_hz: float, sr: int = 8000, seconds: float = 1.0, amp: float = 0.4) -> np.ndarray:
    t = np.arange(int(sr * seconds), dtype=np.float32) / float(sr)
    wave = (amp * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)
    return np.stack([wave, wave], axis=1)


class TestStage2Core(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self._patches = [
            mock.patch.object(config, "CACHE_ROOT", self.root / "cache"),
            mock.patch.object(config, "INSTRUMENTS_DIR", self.root / "instruments"),
        ]
        for p in self._patches:
            p.start()
            self.addCleanup(p.stop)

    def test_slugify_and_stem_labels(self):
        self.assertEqual(stage2.slugify_instrument("Lead Synth!"), "lead_synth")
        self.assertEqual(stage2.slugify_instrument("  Solo   Sax #2 "), "solo_sax_2")
        self.assertEqual(stage2.slugify_instrument("???"), "instrument")

        self.assertEqual(config.stem_label("s2_lead_synth"), "Lead Synth")
        self.assertEqual(config.stem_label("other_residual"), "Other Residual")

    def test_save_and_list_reference_clips(self):
        sr = 8000
        stereo = _stereo_sine(440.0, sr=sr, seconds=2.0, amp=0.3)
        saved = stage2.save_reference_clip(stereo, sr, 0.25, 1.25, "Lead Synth!")
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.name, "lead_synth.wav")

        clips = stage2.list_reference_clips()
        self.assertEqual(clips, [saved])

        data, rate = sf.read(str(saved), dtype="float32", always_2d=True)
        self.assertEqual(rate, sr)
        self.assertEqual(data.shape[0], sr)

        with self.assertRaises(ValueError):
            stage2.save_reference_clip(stereo, sr, 1.0, 0.5, "Bad")
        with self.assertRaises(ValueError):
            stage2.save_reference_clip(stereo, sr, 0.5, 0.6, "Too Short")

    def test_find_reference_clip_and_ignore_dirty_queries(self):
        sr = 8000
        stereo = _stereo_sine(440.0, sr=sr, seconds=1.0, amp=0.3)

        # Absent initially
        self.assertIsNone(stage2.find_reference_clip("Mallet Percussion", "mallet_percussion"))

        # Dirty auto-generated *_query.wav must be ignored
        dirty = stage2.save_reference_clip(stereo, sr, 0.0, 0.5, "Flute query")
        self.assertEqual(dirty.name, "flute_query.wav")
        self.assertIsNone(stage2.find_reference_clip("Flute", "flute"))

        # Match by display name
        clean_display = stage2.save_reference_clip(stereo, sr, 0.0, 0.5, "Mallet Percussion")
        self.assertEqual(
            stage2.find_reference_clip("Mallet Percussion", "mallet_percussion"),
            clean_display,
        )

        # Match by raw OpenMIC slug when display name differs
        clean_raw = stage2.save_reference_clip(stereo, sr, 0.0, 0.5, "synth_brass")
        self.assertEqual(
            stage2.find_reference_clip("Brass Lead", "synth_brass"),
            clean_raw,
        )

        # Still ignores dirty clip when clean clip is absent for another name
        dirty2 = stage2.save_reference_clip(stereo, sr, 0.0, 0.5, "Piano query")
        self.assertEqual(dirty2.name, "piano_query.wav")
        self.assertIsNone(stage2.find_reference_clip("Piano", "piano"))

    def test_save_temp_query_clip_avoids_instruments_dir_and_listing(self):
        sha = "e" * 64
        model = "htdemucs_6s"
        sr = 8000
        stereo = _stereo_sine(523.25, sr=sr, seconds=1.5, amp=0.25)

        q_path = stage2.save_temp_query_clip(sha, model, stereo, sr, 0.25, 1.0, "Lead Synth query")
        self.assertTrue(q_path.is_file())
        self.assertEqual(q_path.parent, stage2.stage2_root(sha, model) / "_queries")
        self.assertTrue(q_path.name.startswith("lead_synth_query-"))
        self.assertEqual(q_path.suffix, ".wav")
        self.assertEqual(stage2.list_reference_clips(), [])

        data, rate = sf.read(str(q_path), dtype="float32", always_2d=True)
        self.assertEqual(rate, sr)
        self.assertEqual(data.shape[0], int(round(0.75 * sr)))

        # _queries folder must be skipped by list_stage2_extractions
        self.assertEqual(stage2.list_stage2_extractions(sha, model), [])

    def test_publish_quarantine_list_load_and_additivity(self):
        sha = "a" * 64
        model = "htdemucs_6s"
        sr = 8000
        frames = sr

        other = _stereo_sine(220.0, sr=sr, seconds=1.0, amp=0.3) + _stereo_sine(660.0, sr=sr, seconds=1.0, amp=0.2)
        target = _stereo_sine(660.0, sr=sr, seconds=1.0, amp=0.2)
        residual = other - target

        key = stage2.extraction_key("Lead Synth", "other", "q" * 64, backend="banquet")
        self.assertTrue(key.startswith("lead_synth-"))

        # Simulate an incomplete existing folder -> must be quarantined, not deleted
        dest = stage2.stage2_root(sha, model) / key
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "partial.txt").write_text("leftover", encoding="utf-8")
        self.assertFalse(stage2.is_stage2_complete(sha, key, model))

        temp_dir = stage2.new_stage2_temp_dir(sha, key, model)
        temp_dir.mkdir(parents=True, exist_ok=True)
        sf.write(str(temp_dir / "target.flac"), target, sr, format="FLAC", subtype="PCM_24")
        sf.write(str(temp_dir / "residual.flac"), residual, sr, format="FLAC", subtype="PCM_24")
        meta = {
            "version": config.STAGE2_CACHE_VERSION,
            "key": key,
            "instrument_name": "Lead Synth",
            "stem_key": "s2_lead_synth",
            "source_stem": "other",
            "query_path": "lead_synth.wav",
            "query_sha": "q" * 64,
            "backend": "banquet",
            "created_at": "2026-12-31T12:00:00+00:00",
        }
        (temp_dir / config.META_FILE).write_text(json.dumps(meta), encoding="utf-8")

        published = stage2.publish_stage2(temp_dir, sha, key, model)
        self.assertEqual(published, dest)
        self.assertTrue(stage2.is_stage2_complete(sha, key, model))
        quarantined = list(stage2.stage2_root(sha, model).glob(f"{key}.incomplete-*"))
        self.assertEqual(len(quarantined), 1)
        self.assertTrue((quarantined[0] / "partial.txt").is_file())

        # List & load
        listed = stage2.list_stage2_extractions(sha, model)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["instrument_name"], "Lead Synth")

        ext = stage2.load_stage2_extraction(sha, key, model)
        self.assertEqual(ext.stem_key, "s2_lead_synth")
        self.assertEqual(ext.target_stereo.shape, (frames, 2))

        # Apply to raw Song & verify exact additivity (atol < 1e-4)
        stems = config.DEMUCS_6_STEMS
        raw_stereos = [
            _stereo_sine(110.0, sr=sr, seconds=1.0, amp=0.1) if s != "other" else other
            for s in stems
        ]
        raw_monos = [s.mean(axis=1, dtype=np.float32) for s in raw_stereos]
        raw_song = cache.Song(
            sha=sha,
            path="song.wav",
            title="Song",
            duration=1.0,
            sr=sr,
            stereo=raw_stereos,
            mono=raw_monos,
            model=model,
            stems=stems,
        )
        applied = stage2.apply_stage2_to_song(raw_song, [ext])
        self.assertIn("s2_lead_synth", applied.stems)
        self.assertIn("other_residual", applied.stems)
        self.assertNotIn("other", applied.stems)

        raw_mix = sum(raw_song.stereo)
        new_mix = sum(applied.stereo)
        np.testing.assert_allclose(new_mix, raw_mix, atol=1e-4)

    def test_banquet_job_fake_worker_progress_publish_and_cancel(self):
        sha = "b" * 64
        model = "htdemucs_6s"
        sr = 8000
        inp_path = self.root / "other.flac"
        qry_path = self.root / "query.wav"
        src = _stereo_sine(300.0, sr=sr, seconds=0.5, amp=0.4)
        sf.write(str(inp_path), src, sr, format="FLAC", subtype="PCM_24")
        sf.write(str(qry_path), src[: sr // 4], sr, format="WAV", subtype="PCM_24")

        fake_worker = self.root / "fake_banquet.py"
        fake_worker.write_text(
            textwrap.dedent(
                """\
                import argparse, json, time
                from pathlib import Path
                import numpy as np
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
                p.add_argument("--sleep", type=float, default=0.0)
                args = p.parse_args()

                print(json.dumps({"stage": "Loading fake model", "fraction": 0.25}), flush=True)
                time.sleep(0.05)
                print(json.dumps({"stage": "Separating fake stem", "fraction": 0.70}), flush=True)
                if args.sleep > 0:
                    time.sleep(args.sleep)
                inp, sr = sf.read(args.input, dtype="float32", always_2d=True)
                target = inp * 0.5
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

        # 1) Normal run -> progress -> publish -> cache hit
        job = stage2.BanquetJob(
            sha=sha,
            model_name=model,
            source_stem="other",
            input_path=inp_path,
            query_path=qry_path,
            query_sha="c" * 64,
            instrument_name="Lead Synth",
            python_exe=sys.executable,
            worker_script=fake_worker,
            banquet_dir=self.root,
            checkpoint=fake_worker,
        )
        job.start()
        deadline = time.perf_counter() + 10.0
        result = None
        seen_frac = 0.0
        while time.perf_counter() < deadline:
            seen_frac = max(seen_frac, job.fraction())
            result = job.poll()
            if result is not None:
                break
            time.sleep(0.02)
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "done")
        self.assertGreaterEqual(job.fraction(), 0.99)
        job.finish()
        stage2.publish_stage2(job.temp_dir, sha, job.key, model=model)
        self.assertTrue(stage2.is_stage2_complete(sha, job.key, model=model))

        # 2) Cancel removes only .tmp- directory
        cancel_job = stage2.BanquetJob(
            sha=sha,
            model_name=model,
            source_stem="other",
            input_path=inp_path,
            query_path=qry_path,
            query_sha="d" * 64,
            instrument_name="Pad",
            python_exe=sys.executable,
            worker_script=fake_worker,
            banquet_dir=self.root,
            checkpoint=fake_worker,
        )
        cancel_job.start()
        time.sleep(0.03)
        tmp_path = cancel_job.temp_dir
        removed = cancel_job.cancel()
        self.assertTrue(removed)
        self.assertFalse(tmp_path.exists())
        # Previous completed extraction must remain intact
        self.assertTrue(stage2.is_stage2_complete(sha, job.key, model=model))

    def test_extract_instrument_dialog_headless(self):
        _get_qapp()
        with mock.patch.object(stage2, "check_banquet_ready", return_value=(False, "Missing checkpoint")):
            dlg = stage2_ui.ExtractInstrumentDialog(
                stems=config.DEMUCS_6_STEMS,
                duration_s=120.0,
                playhead_s=10.0,
                cached_extractions=[{"instrument_name": "Lead Synth", "source_stem": "other"}],
            )
            self.addCleanup(dlg.close)
            self.assertFalse(dlg.extract_btn.isEnabled())
            self.assertEqual(dlg.source_combo.currentData(), "other")
            self.assertEqual(dlg.cached_list.count(), 1)
            dlg.name_edit.setText("Solo Horn")
            vals = dlg.values()
            self.assertEqual(vals["instrument_name"], "Solo Horn")
            self.assertEqual(vals["source_stem"], "other")
            self.assertTrue(vals["use_clip"])

        with mock.patch.object(stage2, "check_banquet_ready", return_value=(True, "Ready")):
            dlg2 = stage2_ui.ExtractInstrumentDialog(
                stems=config.DEMUCS_6_STEMS,
                duration_s=120.0,
                playhead_s=15.0,
            )
            self.addCleanup(dlg2.close)
            self.assertTrue(dlg2.extract_btn.isEnabled())
            dlg2._use_playhead()
            self.assertAlmostEqual(dlg2.start_spin.value(), 15.0, places=2)
            self.assertAlmostEqual(dlg2.end_spin.value(), 19.0, places=2)


if __name__ == "__main__":
    unittest.main()
