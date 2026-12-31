"""Headless unit tests for the Stage-2 `other`-splitter training kit."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

TRAINING_DIR = Path(__file__).resolve().parent
if str(TRAINING_DIR) not in sys.path:
    sys.path.insert(0, str(TRAINING_DIR))

import prepare_slakh_other_dataset as prep  # noqa: E402


def _make_sine(sr: int, duration_sec: float, freq_hz: float, amp: float = 0.1) -> np.ndarray:
    t = np.linspace(0.0, duration_sec, int(sr * duration_sec), endpoint=False, dtype=np.float32)
    wave = amp * np.sin(2.0 * np.pi * freq_hz * t)
    return np.stack([wave, wave], axis=1)


def _write_synthetic_track(track_dir: Path, sr: int = 44100, silent: bool = False) -> dict[str, np.ndarray]:
    stems_dir = track_dir / "stems"
    stems_dir.mkdir(parents=True, exist_ok=True)
    amp = 0.0 if silent else 0.08

    entries = [
        ("S00", 0, True, 110.0),      # drums -> excluded
        ("S01", 0, False, 220.0),     # piano -> excluded
        ("S02", 25, False, 330.0),    # guitar -> excluded
        ("S03", 33, False, 82.4),     # bass -> excluded
        ("S04", 52, False, 440.0),    # choir -> excluded
        ("S05", 81, False, 523.25),   # synth_lead
        ("S06", 89, False, 261.63),   # synth_pad
        ("S07", 11, False, 659.25),   # bell_pluck
        ("S08", 48, False, 392.0),    # strings
        ("S09", 61, False, 293.66),   # brass
        ("S10", 122, False, 196.0),   # other_residual
    ]

    expected: dict[str, np.ndarray] = {}
    yaml_lines = ["stems:"]
    for stem_id, program, is_drum, freq in entries:
        audio = _make_sine(sr, 0.25, freq, amp=amp)
        sf.write(str(stems_dir / f"{stem_id}.wav"), audio, sr, subtype="PCM_24")
        yaml_lines.extend(
            [
                f"  {stem_id}:",
                "    audio_rendered: true",
                f"    is_drum: {'true' if is_drum else 'false'}",
                f"    program_num: {program}",
            ]
        )
        bucket = prep.classify_midi_program(program, is_drum=is_drum)
        if bucket is not None:
            expected[bucket] = expected.get(bucket, 0.0) + audio

    (track_dir / "metadata.yaml").write_text("\n".join(yaml_lines) + "\n", encoding="utf-8")
    return expected


class TestClassifyMidiProgram(unittest.TestCase):
    def test_stage1_exclusions(self) -> None:
        self.assertIsNone(prep.classify_midi_program(0, is_drum=True))
        self.assertIsNone(prep.classify_midi_program(36, is_drum=True))
        for prog in range(0, 8):       # piano
            self.assertIsNone(prep.classify_midi_program(prog, False))
        for prog in range(24, 32):     # guitar
            self.assertIsNone(prep.classify_midi_program(prog, False))
        for prog in range(32, 40):     # bass
            self.assertIsNone(prep.classify_midi_program(prog, False))
        for prog in range(52, 55):     # vocals / choir
            self.assertIsNone(prep.classify_midi_program(prog, False))

    def test_stage2_six_buckets(self) -> None:
        self.assertEqual(prep.classify_midi_program(80), "synth_lead")
        self.assertEqual(prep.classify_midi_program(87), "synth_lead")
        self.assertEqual(prep.classify_midi_program(16), "synth_pad")
        self.assertEqual(prep.classify_midi_program(88), "synth_pad")
        self.assertEqual(prep.classify_midi_program(100), "synth_pad")
        self.assertEqual(prep.classify_midi_program(8), "bell_pluck")
        self.assertEqual(prep.classify_midi_program(14), "bell_pluck")
        self.assertEqual(prep.classify_midi_program(104), "bell_pluck")
        self.assertEqual(prep.classify_midi_program(40), "strings")
        self.assertEqual(prep.classify_midi_program(51), "strings")
        self.assertEqual(prep.classify_midi_program(56), "brass")
        self.assertEqual(prep.classify_midi_program(79), "brass")
        self.assertEqual(prep.classify_midi_program(55), "other_residual")
        self.assertEqual(prep.classify_midi_program(120), "other_residual")

    def test_out_of_range_raises(self) -> None:
        with self.assertRaises(ValueError):
            prep.classify_midi_program(128)


class TestPrepareDatasetEndToEnd(unittest.TestCase):
    def test_synthetic_slakh_dataset_and_additivity(self) -> None:
        sr = 44100
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            slakh_root = root / "slakh"
            out_dir = root / "out"

            _write_synthetic_track(slakh_root / "train" / "Track00001", sr=sr, silent=False)
            _write_synthetic_track(slakh_root / "train" / "Track00002", sr=sr, silent=True)

            manifest = prep.prepare_dataset(
                slakh_root=slakh_root,
                out_dir=out_dir,
                splits=("train",),
                sample_rate=sr,
                min_rms=0.001,
                audio_format="wav",
            )

            self.assertEqual(manifest["total_kept"], 1)
            self.assertEqual(manifest["total_skipped"], 1)

            manifest_path = out_dir / "manifest.json"
            self.assertTrue(manifest_path.is_file())
            loaded_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(loaded_manifest["stems"], list(prep.STAGE2_STEMS))

            track_out = out_dir / "train" / "Track00001"
            self.assertFalse((out_dir / "train" / "Track00002").exists())

            total = None
            for stem in prep.STAGE2_STEMS:
                stem_path = track_out / f"{stem}.wav"
                self.assertTrue(stem_path.is_file(), f"Missing stem file: {stem_path}")
                data, read_sr = sf.read(str(stem_path), dtype="float32", always_2d=True)
                self.assertEqual(read_sr, sr)
                total = data.copy() if total is None else total + data

            mixture, mix_sr = sf.read(str(track_out / "mixture.wav"), dtype="float32", always_2d=True)
            self.assertEqual(mix_sr, sr)
            assert total is not None
            np.testing.assert_allclose(mixture, total, atol=1e-4)


class TestCliAndConfig(unittest.TestCase):
    def test_prepare_cli_help(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(TRAINING_DIR / "prepare_slakh_other_dataset.py"), "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("--slakh-root", proc.stdout)
        self.assertIn("--min-rms", proc.stdout)

    def test_export_cli_help(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(TRAINING_DIR / "export_to_onnx.py"), "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("--checkpoint", proc.stdout)
        self.assertIn("--quantize-int8", proc.stdout)
        self.assertIn("--verify", proc.stdout)

    def test_scnet_yaml_config_syntax(self) -> None:
        import yaml

        cfg_path = TRAINING_DIR / "configs" / "scnet_other_splitter.yaml"
        self.assertTrue(cfg_path.is_file())
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        self.assertIsInstance(cfg, dict)
        self.assertEqual(cfg["training"]["instruments"], list(prep.STAGE2_STEMS))
        self.assertEqual(cfg["model"]["sources"], list(prep.STAGE2_STEMS))
        self.assertEqual(cfg["audio"]["chunk_size"], 485100)
        self.assertEqual(cfg["audio"]["sample_rate"], 44100)
        self.assertEqual(cfg["training"]["batch_size"], 4)
        self.assertEqual(cfg["training"]["lr"], 3.0e-4)
        self.assertEqual(cfg["inference"]["num_overlap"], 2)


if __name__ == "__main__":
    unittest.main()
