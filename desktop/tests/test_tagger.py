"""Headless unit tests for PaSST instrument detection, span gating, and UI wiring."""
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

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

DESKTOP_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = DESKTOP_DIR.parent
SEPARATOR_DIR = REPO_ROOT / "separator"
for _p in (str(DESKTOP_DIR), str(SEPARATOR_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PySide6.QtWidgets import QApplication

import banquet_run
import cache
import config
import stage2
import stage2_ui
import tagger
import tagger_ui

_APP = QApplication.instance() or QApplication([])


def _sample_tag_result(source_stem: str = "other", model: str = "htdemucs_6s") -> tagger.TagResult:
    return tagger.TagResult(
        source_stem=source_stem,
        model=model,
        duration_s=120.0,
        elapsed_s=4.2,
        threshold=0.35,
        hop_s=10.0,
        min_windows=2,
        windows_analyzed=12,
        windows_total=12,
        detected=(
            tagger.DetectedInstrument(
                instrument="mallet_percussion",
                peak=0.86,
                mean=0.53,
                windows=8,
                spans=((10.0, 50.0), (70.0, 100.0)),
                best_window=(20.0, 30.0),
                best_isolation=0.72,
                is_sparse=False,
            ),
        ),
        sparse=(
            tagger.DetectedInstrument(
                instrument="flute",
                peak=0.41,
                mean=0.12,
                windows=1,
                spans=((90.0, 100.0),),
                best_window=(90.0, 100.0),
                best_isolation=0.38,
                is_sparse=True,
            ),
        ),
        below_threshold=(("saxophone", 0.34, 0.08), ("trumpet", 0.29, 0.05)),
    )


class BanquetSpansTests(unittest.TestCase):
    def test_parse_spans_sorts_merges_and_ignores_invalid(self):
        spans = banquet_run._parse_spans("90-110, bad, 10-20, 15-30, 50-40, -5-12, 105-120")
        self.assertEqual(spans, [(10.0, 30.0), (90.0, 120.0)])
        self.assertEqual(banquet_run._parse_spans(""), [])

    def test_chunk_overlaps_spans(self):
        spans = [(30.0, 50.0)]
        self.assertTrue(banquet_run._chunk_overlaps_spans(0.0, 10.0, []))
        self.assertTrue(banquet_run._chunk_overlaps_spans(20.0, 29.0, spans, margin_s=2.0))
        self.assertFalse(banquet_run._chunk_overlaps_spans(0.0, 25.0, spans, margin_s=2.0))
        self.assertTrue(banquet_run._chunk_overlaps_spans(40.0, 60.0, spans, margin_s=0.0))

    def test_build_span_envelope_and_additivity(self):
        sr = 1000
        n = 10 * sr  # 10 seconds
        spans = [(3.0, 6.0)]
        env = banquet_run._build_span_envelope(n, sr, spans, fade_s=1.0)
        self.assertEqual(env.shape, (n,))
        self.assertEqual(env.dtype, np.float32)

        # Zero far outside span
        self.assertTrue(np.allclose(env[:2000], 0.0))
        self.assertTrue(np.allclose(env[7000:], 0.0))

        # 1.0 strictly inside span
        self.assertTrue(np.allclose(env[3000:6000], 1.0))

        # Smooth cosine ramp inside fade regions
        self.assertAlmostEqual(float(env[2500]), 0.5, places=2)
        self.assertAlmostEqual(float(env[6500]), 0.5, places=2)
        self.assertTrue(np.all(np.diff(env[2000:3001]) >= -1e-6))
        self.assertTrue(np.all(np.diff(env[6000:7001]) <= 1e-6))

        # Exact additivity check
        rng = np.random.default_rng(42)
        mix = rng.uniform(-0.5, 0.5, size=(n, 2)).astype(np.float32)
        target = rng.uniform(-0.25, 0.25, size=(n, 2)).astype(np.float32)
        target_masked = target * env[:, None]
        residual = mix - target_masked
        self.assertTrue(np.allclose(target_masked + residual, mix, atol=1e-6))

    def test_resample_stereo_noop_empty_and_roundtrip(self):
        sr = 48000
        t = np.arange(int(0.5 * sr), dtype=np.float32) / float(sr)
        wave = (0.4 * np.sin(2.0 * np.pi * 1000.0 * t)).astype(np.float32)
        stereo = np.stack([wave, -wave], axis=1)

        same = banquet_run._resample_stereo(stereo, 48000, 48000)
        self.assertEqual(same.shape, stereo.shape)
        self.assertEqual(same.dtype, np.float32)
        np.testing.assert_array_equal(same, stereo)

        empty = np.zeros((0, 2), dtype=np.float32)
        empty_out = banquet_run._resample_stereo(empty, 48000, 44100)
        self.assertEqual(empty_out.shape, (0, 2))
        self.assertEqual(empty_out.dtype, np.float32)

        down = banquet_run._resample_stereo(stereo, 48000, 44100)
        self.assertEqual(down.shape, (int(round(stereo.shape[0] * (44100.0 / 48000.0))), 2))
        self.assertEqual(down.dtype, np.float32)

        up = banquet_run._resample_stereo(down, 44100, 48000)
        self.assertEqual(up.shape, stereo.shape)
        self.assertEqual(up.dtype, np.float32)
        corr = float(np.corrcoef(stereo[:, 0], up[:, 0])[0, 1])
        self.assertGreater(corr, 0.99)


class TaggerCoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._cache_patch = mock.patch.object(config, "CACHE_ROOT", Path(self._tmp.name))
        self._cache_patch.start()

    def tearDown(self):
        self._cache_patch.stop()
        self._tmp.cleanup()

    def test_display_instrument_name(self):
        self.assertEqual(tagger.display_instrument_name("mallet_percussion"), "Mallet Percussion")
        self.assertEqual(tagger.display_instrument_name("electric-bass"), "Electric Bass")
        self.assertEqual(tagger.display_instrument_name(""), "Instrument")

    def test_check_tagger_ready(self):
        with mock.patch.object(config, "BANQUET_PYTHON", Path(self._tmp.name) / "missing_python.exe"):
            ready, msg = tagger.check_tagger_ready()
            self.assertFalse(ready)
            self.assertIn("missing", msg.lower())

        fake_py = Path(self._tmp.name) / "python.exe"
        fake_script = Path(self._tmp.name) / "tag.py"
        fake_py.write_text("", encoding="utf-8")
        fake_script.write_text("", encoding="utf-8")
        with (
            mock.patch.object(config, "BANQUET_PYTHON", fake_py),
            mock.patch.object(config, "TAGGER_SCRIPT", fake_script),
        ):
            ready, msg = tagger.check_tagger_ready()
            self.assertTrue(ready)
            self.assertIn("Ready", msg)

    def test_save_and_load_tag_result_roundtrip_and_isolation(self):
        sha = "a" * 64
        res = _sample_tag_result()
        saved = tagger.save_tag_result(sha, res, model="htdemucs_6s", base_mode="raw")
        self.assertTrue(saved.is_file())

        loaded = tagger.load_tag_result(sha, "other", model="htdemucs_6s", base_mode="raw")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded, res)

        # base_mode isolation
        self.assertIsNone(tagger.load_tag_result(sha, "other", model="htdemucs_6s", base_mode="dynamic"))

        # Version mismatch ignored
        payload = json.loads(saved.read_text(encoding="utf-8"))
        payload["version"] = config.TAGGER_CACHE_VERSION + 99
        saved.write_text(json.dumps(payload), encoding="utf-8")
        self.assertIsNone(tagger.load_tag_result(sha, "other", model="htdemucs_6s", base_mode="raw"))

        # Uses config.MODEL_NAME when model is omitted in cached JSON (regression test)
        payload["version"] = config.TAGGER_CACHE_VERSION
        payload.pop("model", None)
        saved.write_text(json.dumps(payload), encoding="utf-8")
        loaded_default = tagger.load_tag_result(sha, "other", model=None, base_mode="raw")
        self.assertIsNotNone(loaded_default)
        self.assertEqual(loaded_default.model, config.MODEL_NAME)

    def test_extract_best_query_clip_picks_loud_section(self):
        sr = 1000
        stereo = np.zeros((30 * sr, 2), dtype=np.float32)
        # Put a loud burst at 12..18s inside best_window (10..20s)
        stereo[12 * sr : 18 * sr, :] = 0.8
        start_s, end_s = tagger.extract_best_query_clip(stereo, sr, (10.0, 20.0), clip_s=6.0)
        self.assertAlmostEqual(start_s, 12.0, places=2)
        self.assertAlmostEqual(end_s, 18.0, places=2)

    def test_tagger_job_lifecycle_and_cancel(self):
        sha = "b" * 64
        worker = Path(self._tmp.name) / "fake_tagger.py"
        worker.write_text(
            textwrap.dedent(
                """
                import argparse, json, sys
                from pathlib import Path

                p = argparse.ArgumentParser()
                p.add_argument("audio")
                p.add_argument("--threshold", type=float, default=0.35)
                p.add_argument("--hop", type=float, default=10.0)
                p.add_argument("--min-windows", type=int, default=2)
                p.add_argument("--json", dest="json_out", required=True)
                p.add_argument("--progress-json", action="store_true")
                args = p.parse_args()

                if args.progress_json:
                    print(json.dumps({"stage": "Scoring", "fraction": 0.5}), flush=True)
                    print(json.dumps({"stage": "Done", "fraction": 1.0}), flush=True)

                record = [{
                    "duration_s": 30.0,
                    "elapsed_s": 0.1,
                    "threshold": args.threshold,
                    "hop_s": args.hop,
                    "min_windows": args.min_windows,
                    "windows_analyzed": 3,
                    "windows_total": 3,
                    "detected": [{
                        "instrument": "piano",
                        "peak": 0.91,
                        "mean": 0.62,
                        "windows": 3,
                        "spans": [[0.0, 30.0]],
                        "best_window": [10.0, 20.0],
                        "best_isolation": 0.85,
                    }],
                    "sparse": [],
                    "below_threshold": [["flute", 0.18, 0.04]],
                }]
                Path(args.json_out).write_text(json.dumps(record), encoding="utf-8")
                """
            ).strip(),
            encoding="utf-8",
        )
        stereo = np.zeros((2000, 2), dtype=np.float32)
        job = tagger.TaggerJob(
            sha=sha,
            model_name="htdemucs_6s",
            source_stem="other",
            stereo=stereo,
            sr=1000,
            python_exe=sys.executable,
            script_path=worker,
            base_mode="raw",
        )
        job.start()
        deadline = time.monotonic() + 10.0
        result = None
        while time.monotonic() < deadline:
            result = job.poll()
            if result is not None:
                break
            time.sleep(0.05)
        self.assertIsNotNone(result)
        kind, payload = result
        self.assertEqual(kind, "done")
        self.assertIsInstance(payload, tagger.TagResult)
        self.assertEqual(payload.detected[0].instrument, "piano")
        self.assertFalse(job.temp_dir.exists())

        cached = tagger.load_tag_result(sha, "other", model="htdemucs_6s", base_mode="raw")
        self.assertIsNotNone(cached)
        self.assertEqual(cached.detected[0].instrument, "piano")

        # Cancel cleanup test
        slow_worker = Path(self._tmp.name) / "slow_tagger.py"
        slow_worker.write_text("import time; time.sleep(30)\n", encoding="utf-8")
        slow_job = tagger.TaggerJob(
            sha=sha,
            model_name="htdemucs_6s",
            source_stem="other",
            stereo=stereo,
            sr=1000,
            python_exe=sys.executable,
            script_path=slow_worker,
        )
        slow_job.start()
        self.assertTrue(slow_job.temp_dir.exists())
        removed = slow_job.cancel()
        self.assertTrue(removed)
        self.assertFalse(slow_job.temp_dir.exists())
        self.assertEqual(slow_job.poll(), ("cancelled", "Cancelled"))


class Stage2SpansTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._cache_patch = mock.patch.object(config, "CACHE_ROOT", Path(self._tmp.name))
        self._cache_patch.start()

    def tearDown(self):
        self._cache_patch.stop()
        self._tmp.cleanup()

    def test_format_spans_arg_and_extraction_key(self):
        self.assertEqual(stage2.format_spans_arg(None), "")
        self.assertEqual(stage2.format_spans_arg([]), "")
        self.assertEqual(
            stage2.format_spans_arg([(10.0, 20.5), (40.0, 55.0)]),
            "10.000-20.500,40.000-55.000",
        )

        k_base = stage2.extraction_key("Synth", "other", "qsha", backend="banquet")
        k_none = stage2.extraction_key("Synth", "other", "qsha", backend="banquet", active_spans=None)
        k_span = stage2.extraction_key(
            "Synth", "other", "qsha", backend="banquet", active_spans=((10.0, 20.0),)
        )
        self.assertEqual(k_base, k_none)
        self.assertNotEqual(k_base, k_span)

    def test_banquet_job_and_crossbox_pass_spans_flag(self):
        captured_cmds: list[list[str]] = []

        def fake_popen(cmd, **_kwargs):
            captured_cmds.append(list(cmd))
            proc = mock.MagicMock()
            proc.stdout = iter(())
            proc.poll.return_value = 0
            return proc

        in_path = Path(self._tmp.name) / "other.flac"
        q_path = Path(self._tmp.name) / "q.wav"
        in_path.write_bytes(b"")
        q_path.write_bytes(b"")

        with mock.patch("stage2.subprocess.Popen", side_effect=fake_popen):
            job = stage2.BanquetJob(
                sha="c" * 64,
                model_name="htdemucs_6s",
                source_stem="other",
                input_path=in_path,
                query_path=q_path,
                query_sha="q1",
                instrument_name="Lead",
                active_spans=((12.0, 24.0), (60.0, 72.0)),
            )
            job.start()
            job.finish()

            cb_job = stage2.CrossBoxBanquetJob(
                sha="c" * 64,
                model_name="htdemucs_6s",
                source_stem="other",
                donor_stereos={"other": np.zeros((1000, 2), dtype=np.float32)},
                sr=1000,
                query_path=q_path,
                query_sha="q1",
                instrument_name="Lead",
                active_spans=((12.0, 24.0),),
            )
            cb_job.start()
            cb_job.finish()

        self.assertEqual(len(captured_cmds), 2)
        self.assertIn("--spans", captured_cmds[0])
        idx0 = captured_cmds[0].index("--spans")
        self.assertEqual(captured_cmds[0][idx0 + 1], "12.000-24.000,60.000-72.000")

        self.assertIn("--spans", captured_cmds[1])
        idx1 = captured_cmds[1].index("--spans")
        self.assertEqual(captured_cmds[1][idx1 + 1], "12.000-24.000")


class TaggerUiTests(unittest.TestCase):
    def test_detect_instruments_dialog_cached_and_payloads(self):
        sr = 1000
        stereo = np.zeros((120 * sr, 2), dtype=np.float32)
        stereo[22 * sr : 28 * sr, :] = 0.7
        cached = _sample_tag_result()
        listen_calls: list[tuple[str, float]] = []

        with (
            mock.patch.object(tagger, "check_tagger_ready", return_value=(True, "Ready")),
            mock.patch.object(stage2, "check_banquet_ready", return_value=(True, "Ready")),
        ):
            dlg = tagger_ui.DetectInstrumentsDialog(
                sha="d" * 64,
                model_name="htdemucs_6s",
                source_stem="other",
                source_label="Other",
                source_stereo=stereo,
                sr=sr,
                all_stems=("drums", "bass", "other", "vocals", "guitar", "piano"),
                cached_result=cached,
                on_listen=lambda stem, ts: listen_calls.append((stem, ts)),
                auto_start=False,
            )

        # Detected row checked, sparse row unchecked
        self.assertEqual(len(dlg._rows), 2)
        self.assertTrue(dlg._rows[0]["check"].isChecked())
        self.assertFalse(dlg._rows[1]["check"].isChecked())
        self.assertTrue(dlg.decouple_btn.isEnabled())

        # Listen button triggers callback with stem and best clip start
        dlg._rows[0]["listen_btn"].click()
        self.assertEqual(len(listen_calls), 1)
        self.assertEqual(listen_calls[0][0], "other")
        self.assertAlmostEqual(listen_calls[0][1], 22.0, places=2)

        # Decouple payload
        dlg._on_decouple_clicked()
        vals = dlg.values()
        self.assertEqual(vals["action"], "decouple")
        self.assertEqual(len(vals["selected"]), 1)
        self.assertEqual(vals["selected"][0]["instrument_raw"], "mallet_percussion")
        self.assertEqual(vals["selected"][0]["instrument_name"], "Mallet Percussion")
        self.assertTrue(vals["crossbox"])
        self.assertIn("other", vals["donor_stems"])
        self.assertTrue(vals["gate_spans"])
        self.assertIsNone(vals["manual_item"])

        # Manual Banquet handoff payload
        dlg._rows[1]["banquet_btn"].click()
        vals_manual = dlg.values()
        self.assertEqual(vals_manual["action"], "manual_banquet")
        self.assertIsNotNone(vals_manual["manual_item"])
        self.assertEqual(vals_manual["manual_item"]["instrument_name"], "Flute")
        self.assertEqual(vals_manual["manual_item"]["source_stem"], "other")
        dlg.close()

    def test_detect_instruments_dialog_query_ref_resolution_and_picker(self):
        sr = 1000
        stereo = np.zeros((120 * sr, 2), dtype=np.float32)
        stereo[22 * sr : 28 * sr, :] = 0.7
        cached = _sample_tag_result()

        with tempfile.TemporaryDirectory() as tmp:
            inst_dir = Path(tmp) / "instruments"
            inst_dir.mkdir(parents=True, exist_ok=True)
            clean_mallet = inst_dir / "mallet_percussion.wav"
            clean_mallet.write_bytes(b"RIFF")
            picked_flute = inst_dir / "solo_flute.wav"
            picked_flute.write_bytes(b"RIFF")

            with (
                mock.patch.object(config, "INSTRUMENTS_DIR", inst_dir),
                mock.patch.object(tagger, "check_tagger_ready", return_value=(True, "Ready")),
                mock.patch.object(stage2, "check_banquet_ready", return_value=(True, "Ready")),
            ):
                dlg = tagger_ui.DetectInstrumentsDialog(
                    sha="f" * 64,
                    model_name="htdemucs_6s",
                    source_stem="other",
                    source_label="Other",
                    source_stereo=stereo,
                    sr=sr,
                    all_stems=("drums", "bass", "other", "vocals"),
                    cached_result=cached,
                    auto_start=False,
                )
                self.assertEqual(dlg._rows[0]["query_path"], str(clean_mallet))
                self.assertIn("Clean ref", dlg._rows[0]["query_label"].text())
                self.assertEqual(dlg._rows[1]["query_path"], "")
                self.assertIn("Mixed stem clip", dlg._rows[1]["query_label"].text())

                dlg._rows[1]["check"].setChecked(True)
                vals_before = dlg.values()
                self.assertEqual(vals_before["selected"][0]["query_path"], str(clean_mallet))
                self.assertEqual(vals_before["selected"][1]["query_path"], "")

                with mock.patch.object(
                    tagger_ui.QFileDialog,
                    "getOpenFileName",
                    return_value=(str(picked_flute), "Audio files"),
                ):
                    dlg._rows[1]["ref_btn"].click()

                self.assertEqual(dlg._rows[1]["query_path"], str(picked_flute))
                self.assertIn("Clean ref (solo_flute.wav)", dlg._rows[1]["query_label"].text())
                vals_after = dlg.values()
                self.assertEqual(vals_after["selected"][1]["query_path"], str(picked_flute))
                dlg.close()

    def test_extract_instrument_dialog_prefill_kwargs(self):
        with mock.patch.object(stage2, "check_banquet_ready", return_value=(True, "Ready")):
            dlg = stage2_ui.ExtractInstrumentDialog(
                stems=("drums", "bass", "other", "vocals"),
                duration_s=120.0,
                initial_name="Mallet Percussion",
                initial_stem="bass",
                initial_start_s=15.5,
                initial_end_s=21.5,
            )
        vals = dlg.values()
        self.assertEqual(vals["instrument_name"], "Mallet Percussion")
        self.assertEqual(vals["source_stem"], "bass")
        self.assertTrue(vals["use_clip"])
        self.assertAlmostEqual(vals["start_s"], 15.5, places=2)
        self.assertAlmostEqual(vals["end_s"], 21.5, places=2)
        dlg.close()


if __name__ == "__main__":
    unittest.main()
