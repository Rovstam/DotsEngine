"""Tests for desktop/scan.py (mocked DeFormer & Demucs separation + ScanJob)."""
from __future__ import annotations

import json
import queue
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

DESKTOP_DIR = Path(__file__).resolve().parents[1]
if str(DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(DESKTOP_DIR))

import config
import scan


def _drain_stages(q: queue.Queue) -> list[str]:
    stages = []
    while True:
        try:
            kind, payload = q.get_nowait()
        except queue.Empty:
            break
        if kind == "stage":
            stages.append(payload)
    return stages


def _make_fake_deformer(captured: dict, peak_value: float = 1.5, n_channels: int = 3, sr: int = 8000):
    mod = types.ModuleType("deformer")
    mod.__version__ = "1.0.0-test"

    def load_model(checkpoint, device="cpu"):
        captured["checkpoint"] = checkpoint
        captured["device"] = device
        return object()

    def read_audio(_src):
        # Return (channels, frames) numpy array with 3 channels to test slicing to stereo
        return np.zeros((n_channels, 128), dtype=np.float32), sr

    class FakeSeparator:
        def __init__(self, model, overlap=0.5, batch_size=1):
            captured["overlap"] = overlap
            captured["batch_size"] = batch_size

        def separate(self, wav, rate, stems=None):
            captured["wav_shape"] = wav.shape
            captured["sr"] = rate
            captured["stems"] = tuple(stems)
            out = {}
            for i, name in enumerate(stems):
                arr = np.full((2, wav.shape[-1]), 0.1, dtype=np.float32)
                if i == 0:
                    arr[0, 0] = peak_value
                    arr[1, 1] = -peak_value
                out[name] = arr
            return out

    mod.load_model = load_model
    mod.read_audio = read_audio
    mod.Separator = FakeSeparator
    return mod


def _make_fake_demucs_modules(captured: dict, raise_exc: Exception | None = None):
    ort_mod = types.ModuleType("onnxruntime")

    class FakeGraphOpt:
        ORT_ENABLE_ALL = 99

    class FakeSessionOptions:
        def __init__(self):
            self.graph_optimization_level = None
            self.intra_op_num_threads = None
            self.inter_op_num_threads = None

    class FakeInferenceSession:
        def __init__(self, path, sess_options=None, providers=None):
            captured["session_threads"] = sess_options.intra_op_num_threads
            captured["session_providers"] = providers

    ort_mod.GraphOptimizationLevel = FakeGraphOpt
    ort_mod.SessionOptions = FakeSessionOptions
    ort_mod.InferenceSession = FakeInferenceSession

    demucs_mod = types.ModuleType("demucs_onnx")
    demucs_mod.__version__ = "0.0.1-test"

    dinf_mod = types.ModuleType("demucs_onnx.inference")

    def orig_make_session(onnx_path, providers):
        return "orig"

    dinf_mod._make_session = orig_make_session

    def fake_separate(src, out_dir, model=None, providers=None, progress=False, verbose=False):
        captured["model"] = model
        captured["providers"] = providers
        captured["patched_make_session"] = dinf_mod._make_session
        # Invoke the patched _make_session to verify SCAN_THREADS wiring
        dinf_mod._make_session("dummy.onnx", [providers])
        if raise_exc is not None:
            raise raise_exc
        stem_names = config.model_stems(model)
        return {
            name: np.full((2, 128), 0.1 * (i + 1), dtype=np.float32)
            for i, name in enumerate(stem_names)
        }

    demucs_mod.separate = fake_separate
    demucs_mod.inference = dinf_mod
    return ort_mod, demucs_mod, dinf_mod, orig_make_session


class TestScan(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.audio_path = self.root / "input.wav"
        sf.write(str(self.audio_path), np.zeros((128, 2), dtype=np.float32), 8000, format="WAV")

    def test_deformer_separate_file(self):
        captured = {}
        fake_deformer = _make_fake_deformer(captured, peak_value=1.5, n_channels=3, sr=8000)
        q = queue.Queue()
        temp_dir = self.root / ".tmp-def"

        ckpt_dir = self.root / "checkpoints"
        data_root = self.root / "data"
        ckpt_dir.mkdir()
        data_root.mkdir()

        with (
            mock.patch.object(scan, "_import_deformer", return_value=fake_deformer),
            mock.patch.object(config, "CHECKPOINTS_DIR", ckpt_dir),
            mock.patch.object(config, "DATA_ROOT", data_root),
            mock.patch.object(config, "DEFORMER_CHECKPOINT", ""),
            mock.patch.object(config, "MODEL_NAME", "deformer_s"),
        ):
            meta = scan.separate_file(self.audio_path, temp_dir, "a" * 64, model_name="deformer_s", out_queue=q)

        self.assertEqual(_drain_stages(q), ["Loading model", "Reading audio", "Separating", "Writing stems"])
        # 3-channel input sliced down to 2-channel stereo
        self.assertEqual(captured["wav_shape"], (2, 128))
        self.assertEqual(captured["stems"], config.DEFORMER_STEMS)
        # Tracks max_peak > 1.0 and clips written FLAC stems to [-1.0, 1.0]
        self.assertGreater(meta["max_peak"], 1.0)
        first_stem, _ = sf.read(str(temp_dir / f"{config.DEFORMER_STEMS[0]}.flac"), dtype="float32")
        self.assertLessEqual(float(np.max(np.abs(first_stem))), 1.0)
        # All 12 stems and complete meta.json written
        for name in config.DEFORMER_STEMS:
            self.assertTrue((temp_dir / f"{name}.flac").is_file())
        saved_meta = json.loads((temp_dir / config.META_FILE).read_text(encoding="utf-8"))
        self.assertEqual(saved_meta["backend"], "deformer")
        self.assertEqual(saved_meta["model_name"], "deformer_s")
        self.assertEqual(saved_meta["stems"], list(config.DEFORMER_STEMS))
        for key in ("checkpoint", "device", "threads", "overlap", "batch_size"):
            self.assertIn(key, saved_meta)

    def test_deformer_checkpoint_override_behavior(self):
        ckpt_dir = self.root / "checkpoints"
        data_root = self.root / "data"
        ckpt_dir.mkdir()
        data_root.mkdir()
        override = str(self.root / "override.pt")

        # Override applies when model_name is None
        cap_none = {}
        with (
            mock.patch.object(scan, "_import_deformer", return_value=_make_fake_deformer(cap_none)),
            mock.patch.object(config, "CHECKPOINTS_DIR", ckpt_dir),
            mock.patch.object(config, "DATA_ROOT", data_root),
            mock.patch.object(config, "DEFORMER_CHECKPOINT", override),
            mock.patch.object(config, "MODEL_NAME", "deformer_s"),
        ):
            meta_none = scan.separate_file(self.audio_path, self.root / ".tmp-ov1", "b" * 64, model_name=None)
        self.assertEqual(cap_none["checkpoint"], override)
        self.assertEqual(meta_none["checkpoint"], override)

        # Override ignored when explicit model_name="deformer_m"
        cap_exp = {}
        with (
            mock.patch.object(scan, "_import_deformer", return_value=_make_fake_deformer(cap_exp)),
            mock.patch.object(config, "CHECKPOINTS_DIR", ckpt_dir),
            mock.patch.object(config, "DATA_ROOT", data_root),
            mock.patch.object(config, "DEFORMER_CHECKPOINT", override),
            mock.patch.object(config, "MODEL_NAME", "deformer_s"),
        ):
            meta_exp = scan.separate_file(self.audio_path, self.root / ".tmp-ov2", "b" * 64, model_name="deformer_m")
        expected_m = f"{config.DEFORMER_HF_BASE_URL}/deformer_m.pt"
        self.assertEqual(cap_exp["checkpoint"], expected_m)
        self.assertEqual(meta_exp["checkpoint"], expected_m)

    def test_demucs_4_and_6_stem_separate_file(self):
        for model_name, expected_stems in (
            ("htdemucs", config.DEMUCS_4_STEMS),
            ("htdemucs_6s", config.DEMUCS_6_STEMS),
        ):
            with self.subTest(model=model_name):
                captured = {}
                ort_mod, demucs_mod, dinf_mod, orig_ms = _make_fake_demucs_modules(captured)
                q = queue.Queue()
                temp_dir = self.root / f".tmp-{model_name}"
                with mock.patch.dict(
                    sys.modules,
                    {
                        "onnxruntime": ort_mod,
                        "demucs_onnx": demucs_mod,
                        "demucs_onnx.inference": dinf_mod,
                    },
                ):
                    meta = scan.separate_file(
                        self.audio_path, temp_dir, "c" * 64, model_name=model_name, out_queue=q
                    )

                self.assertEqual(
                    _drain_stages(q),
                    ["Loading model", "Reading audio", "Separating", "Writing stems"],
                )
                self.assertIsNot(captured["patched_make_session"], orig_ms)
                self.assertEqual(captured["session_threads"], config.SCAN_THREADS)
                self.assertIs(dinf_mod._make_session, orig_ms)

                for name in expected_stems:
                    self.assertTrue((temp_dir / f"{name}.flac").is_file())
                saved_meta = json.loads((temp_dir / config.META_FILE).read_text(encoding="utf-8"))
                self.assertEqual(saved_meta["backend"], "demucs")
                self.assertEqual(saved_meta["model_name"], model_name)
                self.assertEqual(saved_meta["stems"], list(expected_stems))
                self.assertIn("providers", saved_meta)
                self.assertEqual(saved_meta["threads"], config.SCAN_THREADS)
                self.assertEqual(saved_meta["overlap"], 0.25)

    def test_demucs_reports_fixed_overlap_metadata(self):
        for requested in (0.5, 0.0):
            with self.subTest(requested_overlap=requested):
                captured = {}
                ort_mod, demucs_mod, dinf_mod, _orig_ms = _make_fake_demucs_modules(captured)
                temp_dir = self.root / f".tmp-demucs-ov-{requested}"
                with mock.patch.dict(
                    sys.modules,
                    {
                        "onnxruntime": ort_mod,
                        "demucs_onnx": demucs_mod,
                        "demucs_onnx.inference": dinf_mod,
                    },
                ):
                    meta = scan.separate_file(
                        self.audio_path,
                        temp_dir,
                        "c" * 64,
                        model_name="htdemucs_6s",
                        overlap=requested,
                    )
                self.assertEqual(meta["overlap"], 0.25)
                saved = json.loads((temp_dir / config.META_FILE).read_text(encoding="utf-8"))
                self.assertEqual(saved["overlap"], 0.25)

    def test_demucs_restores_make_session_on_exception(self):
        captured = {}
        ort_mod, demucs_mod, dinf_mod, orig_ms = _make_fake_demucs_modules(
            captured, raise_exc=RuntimeError("boom")
        )
        with mock.patch.dict(
            sys.modules,
            {
                "onnxruntime": ort_mod,
                "demucs_onnx": demucs_mod,
                "demucs_onnx.inference": dinf_mod,
            },
        ):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                scan.separate_file(self.audio_path, self.root / ".tmp-err", "d" * 64, model_name="htdemucs")
        self.assertIs(dinf_mod._make_session, orig_ms)

    def test_demucs_missing_packages_raises_helpful_error(self):
        with mock.patch.dict(
            sys.modules,
            {
                "onnxruntime": None,
                "demucs_onnx": None,
                "demucs_onnx.inference": None,
            },
        ):
            with self.assertRaises(RuntimeError) as ctx:
                scan.separate_file(self.audio_path, self.root / ".tmp-miss", "e" * 64, model_name="htdemucs")
        msg = str(ctx.exception)
        self.assertIn("demucs-onnx", msg)
        self.assertIn("onnxruntime", msg)

    def test_scan_job_estimate_and_cancel(self):
        cache_root = self.root / "cache"
        with mock.patch.object(config, "CACHE_ROOT", cache_root):
            job_s = scan.ScanJob(self.audio_path, "f" * 64, 10.0, model_name="deformer_s")
            job_m = scan.ScanJob(self.audio_path, "f" * 64, 10.0, model_name="deformer_m")
            job_d = scan.ScanJob(self.audio_path, "f" * 64, 10.0, model_name="htdemucs")

            self.assertNotEqual(job_s.estimate_s(), job_m.estimate_s())
            self.assertNotEqual(job_s.estimate_s(), job_d.estimate_s())
            self.assertGreater(job_m.estimate_s(), job_s.estimate_s())
            self.assertGreater(job_s.estimate_s(), job_d.estimate_s())

            job_s.temp_dir.mkdir(parents=True, exist_ok=True)
            (job_s.temp_dir / "partial.flac").write_bytes(b"abc")
            self.assertTrue(job_s.cancel())
            self.assertFalse(job_s.temp_dir.exists())

            self.assertTrue(job_m.cancel())
            self.assertTrue(job_d.cancel())


    def test_separate_file_handles_none_stdio(self):
        captured = {}
        fake_deformer = _make_fake_deformer(captured)
        orig_load_model = fake_deformer.load_model

        def load_model_writing_stdio(checkpoint, device="cpu"):
            sys.stderr.write("downloading...\n")
            sys.stdout.write("ok\n")
            return orig_load_model(checkpoint, device=device)

        fake_deformer.load_model = load_model_writing_stdio

        ckpt_dir = self.root / "checkpoints"
        data_root = self.root / "data"
        ckpt_dir.mkdir()
        data_root.mkdir()
        temp_dir = self.root / ".tmp-none-stdio"

        orig_stdout, orig_stderr = sys.stdout, sys.stderr
        try:
            with (
                mock.patch.object(scan, "_import_deformer", return_value=fake_deformer),
                mock.patch.object(config, "CHECKPOINTS_DIR", ckpt_dir),
                mock.patch.object(config, "DATA_ROOT", data_root),
                mock.patch.object(config, "DEFORMER_CHECKPOINT", ""),
                mock.patch.object(config, "MODEL_NAME", "deformer_s"),
                mock.patch.object(sys, "stdout", None),
                mock.patch.object(sys, "stderr", None),
            ):
                try:
                    meta = scan.separate_file(
                        self.audio_path, temp_dir, "0" * 64, model_name="deformer_s"
                    )
                finally:
                    for stream in (sys.stdout, sys.stderr):
                        if stream is not None and stream not in (orig_stdout, orig_stderr):
                            stream.close()
        finally:
            sys.stdout = orig_stdout
            sys.stderr = orig_stderr

        self.assertEqual(meta["backend"], "deformer")
        self.assertEqual(meta["model_name"], "deformer_s")
        for name in config.DEFORMER_STEMS:
            self.assertTrue((temp_dir / f"{name}.flac").is_file())

    def test_separate_deformer_with_progress_matches_separator(self):
        import torch

        scan._import_deformer()
        from deformer.inference import Separator
        from deformer.model import DeFormerConfig

        class Copy(torch.nn.Module):
            """Stand-in model: every slot returns the input window."""

            def __init__(self):
                super().__init__()
                self.cfg = DeFormerConfig(segment_samples=1000)
                self.p = torch.nn.Parameter(torch.zeros(1))

            def forward(self, x):
                return x[:, None].repeat(1, 12, 1, 1)

        torch.manual_seed(0)
        wav = torch.randn(2, 4321)
        sr = 44100
        stem_names = config.DEFORMER_STEMS
        model = Copy()

        for overlap in (0.25, 0.0):
            with self.subTest(overlap=overlap):
                sep = Separator(model, overlap=overlap, batch_size=2)
                expected = sep.separate(wav.clone(), sr, stems=stem_names)

                events: list[tuple[int, int]] = []
                actual = scan._separate_deformer_with_progress(
                    sep,
                    wav.clone(),
                    sr,
                    stem_names,
                    on_progress=lambda done, total: events.append((done, total)),
                )

                self.assertEqual(set(actual.keys()), set(stem_names))
                for name in stem_names:
                    self.assertTrue(
                        torch.allclose(actual[name], expected[name], atol=1e-5),
                        f"mismatch on stem {name} at overlap={overlap}",
                    )

                self.assertGreaterEqual(len(events), 2)
                total = events[0][1]
                self.assertGreater(total, 0)
                self.assertEqual(events[0], (0, total))
                self.assertEqual(events[-1], (total, total))
                for (d_prev, t_prev), (d_curr, t_curr) in zip(events, events[1:]):
                    self.assertEqual(t_prev, total)
                    self.assertEqual(t_curr, total)
                    self.assertGreaterEqual(d_curr, d_prev)

    def test_scan_job_progress_poll_fraction_and_text(self):
        cache_root = self.root / "cache"
        with mock.patch.object(config, "CACHE_ROOT", cache_root):
            job = scan.ScanJob(self.audio_path, "1" * 64, 100.0, model_name="deformer_s")
            try:
                job._t0 = 0.0
                # Fallback estimate state (total_chunks == 0)
                text_fallback = job.progress_text()
                self.assertIn("estimate", text_fallback)
                self.assertRegex(text_fallback, r"\d+m \d{2}s")

                # Push progress (0, 4) through a fake alive process and local queue
                fake_proc = mock.MagicMock()
                fake_proc.is_alive.return_value = True
                job._proc = fake_proc
                job._queue = queue.Queue()
                job._queue.put(("stage", "Separating"))
                job._queue.put(("progress", (0, 4)))

                self.assertIsNone(job.poll())
                self.assertEqual(job.stage, "Separating")
                self.assertEqual(job.done_chunks, 0)
                self.assertEqual(job.total_chunks, 4)
                self.assertEqual(job.fraction(), 0.0)
                text_measuring = job.progress_text()
                self.assertIn("chunk 0/4", text_measuring)
                self.assertIn("measuring speed", text_measuring)

                # Advance to chunk 2/4 and verify measured ETA formatting
                job._queue.put(("progress", (2, 4)))
                self.assertIsNone(job.poll())
                self.assertEqual(job.done_chunks, 2)
                self.assertAlmostEqual(job.fraction(), 0.5)
                text_measured = job.progress_text()
                self.assertIn("chunk", text_measured)
                self.assertIn("%", text_measured)
                self.assertIn("left", text_measured)
                self.assertIn("s/chunk", text_measured)
            finally:
                scan.cache.discard_temp(job.temp_dir)

    def test_separate_file_clamps_overlap_and_threads(self):
        ckpt_dir = self.root / "checkpoints"
        data_root = self.root / "data"
        ckpt_dir.mkdir()
        data_root.mkdir()

        cases = (
            (-0.5, 0, 0.0, 1),
            (1.5, -3, 0.9899, 1),
            (0.25, 2, 0.25, 2),
        )
        for idx, (in_overlap, in_threads, exp_overlap, exp_threads) in enumerate(cases):
            with self.subTest(in_overlap=in_overlap, in_threads=in_threads):
                captured = {}
                fake_deformer = _make_fake_deformer(captured)
                temp_dir = self.root / f".tmp-clamp-{idx}"
                with (
                    mock.patch.object(scan, "_import_deformer", return_value=fake_deformer),
                    mock.patch.object(config, "CHECKPOINTS_DIR", ckpt_dir),
                    mock.patch.object(config, "DATA_ROOT", data_root),
                    mock.patch.object(config, "DEFORMER_CHECKPOINT", ""),
                    mock.patch.object(config, "MODEL_NAME", "deformer_s"),
                ):
                    meta = scan.separate_file(
                        self.audio_path,
                        temp_dir,
                        "2" * 64,
                        model_name="deformer_s",
                        overlap=in_overlap,
                        threads=in_threads,
                    )
                self.assertAlmostEqual(captured["overlap"], exp_overlap)
                self.assertAlmostEqual(meta["overlap"], exp_overlap)
                self.assertEqual(meta["threads"], exp_threads)
                saved = json.loads((temp_dir / config.META_FILE).read_text(encoding="utf-8"))
                self.assertAlmostEqual(saved["overlap"], exp_overlap)
                self.assertEqual(saved["threads"], exp_threads)


if __name__ == "__main__":
    unittest.main()
