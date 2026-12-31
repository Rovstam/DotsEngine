"""Tests for desktop/config.py, desktop/cache.py, and desktop/db.py."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

DESKTOP_DIR = Path(__file__).resolve().parents[1]
if str(DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(DESKTOP_DIR))

import cache
import config
import db


def _import_deformer():
    try:
        import deformer
        return deformer
    except ModuleNotFoundError:
        deformer_dir = str(config.DEFORMER_DIR)
        if deformer_dir not in sys.path:
            sys.path.insert(0, deformer_dir)
        import deformer
        return deformer


def _write_temp_cache(temp_dir: Path, stems: tuple[str, ...], sr: int = 8000, frames: int = 160,
                      channels: int = 2, title: str = "Test Song", sr_overrides: dict[str, int] | None = None) -> None:
    temp_dir.mkdir(parents=True, exist_ok=True)
    sr_overrides = sr_overrides or {}
    for i, name in enumerate(stems):
        rate = sr_overrides.get(name, sr)
        data = np.full((frames, channels), 0.05 * (i + 1), dtype=np.float32)
        sf.write(str(temp_dir / f"{name}.flac"), data, rate, format="FLAC", subtype=config.FLAC_SUBTYPE)
    meta = {
        "title": title,
        "stems": list(stems),
        "sample_rate": sr,
        "duration_s": frames / sr,
    }
    (temp_dir / config.META_FILE).write_text(json.dumps(meta), encoding="utf-8")


class TestConfig(unittest.TestCase):
    def test_deformer_stems_match_package_slot_names(self):
        deformer = _import_deformer()
        self.assertEqual(config.DEFORMER_STEMS, tuple(deformer.SLOT_NAMES))
        self.assertEqual(config.DEFORMER_STEMS, deformer.SLOT_NAMES)
        self.assertEqual(len(config.DEFORMER_STEMS), 12)

    def test_models_registry_and_helpers(self):
        expected = {
            "deformer_s": ("deformer", config.DEFORMER_STEMS),
            "deformer_m": ("deformer", config.DEFORMER_STEMS),
            "deformer_paper": ("deformer", config.DEFORMER_STEMS),
            "deformer_paper_adv": ("deformer", config.DEFORMER_STEMS),
            "htdemucs": ("demucs", config.DEMUCS_4_STEMS),
            "htdemucs_6s": ("demucs", config.DEMUCS_6_STEMS),
        }
        self.assertEqual(set(config.MODELS.keys()), set(expected.keys()))
        self.assertEqual(list(config.MODELS)[0], "htdemucs_6s")

        for name, (backend, stems) in expected.items():
            self.assertEqual(config.model_backend(name), backend)
            self.assertEqual(config.model_stems(name), stems)
            self.assertGreater(config.model_estimate_factor(name), 0.0)

        self.assertEqual(config.stem_label("ac_guitar"), "Ac Guitar")
        self.assertEqual(config.stem_label("drums_low"), "Drums Low")
        self.assertEqual(config.stem_label("drums_high"), "Drums High")
        self.assertEqual(config.stem_label("other_harm_left"), "Other Harm L")
        self.assertEqual(config.stem_label("guitar_right"), "Guitar R")
        self.assertEqual(config.stem_label("piano_center"), "Piano C")
        self.assertEqual(config.stem_label("unknown_stem"), "unknown_stem")

        with self.assertRaises(ValueError):
            config.model_info("does_not_exist")
        with self.assertRaises(ValueError):
            config.model_backend("does_not_exist")
        with self.assertRaises(ValueError):
            config.model_stems("does_not_exist")
        with self.assertRaises(ValueError):
            config.model_estimate_factor("does_not_exist")

    def test_resolve_checkpoint(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ckpt_dir = root / "checkpoints"
            data_root = root / "data"
            ckpt_dir.mkdir()
            data_root.mkdir()

            with (
                mock.patch.object(config, "CHECKPOINTS_DIR", ckpt_dir),
                mock.patch.object(config, "DATA_ROOT", data_root),
                mock.patch.object(config, "MODEL_NAME", "deformer_s"),
                mock.patch.object(config, "DEFORMER_CHECKPOINT", ""),
            ):
                # Default returns HF URL for deformer_s.pt
                self.assertEqual(
                    config.resolve_checkpoint(),
                    f"{config.DEFORMER_HF_BASE_URL}/deformer_s.pt",
                )
                self.assertEqual(
                    config.resolve_checkpoint("deformer_s"),
                    f"{config.DEFORMER_HF_BASE_URL}/deformer_s.pt",
                )

                # Local file in CHECKPOINTS_DIR is preferred over HF URL
                local_ckpt = ckpt_dir / "deformer_s.pt"
                local_ckpt.write_bytes(b"placeholder")
                self.assertEqual(config.resolve_checkpoint(), str(local_ckpt))
                self.assertEqual(config.resolve_checkpoint("deformer_s"), str(local_ckpt))

                # DEFORMER_CHECKPOINT override applies only when model_name is None
                override_path = str(root / "custom.pt")
                with mock.patch.object(config, "DEFORMER_CHECKPOINT", override_path):
                    self.assertEqual(config.resolve_checkpoint(None), override_path)
                    self.assertEqual(
                        config.resolve_checkpoint("deformer_m"),
                        f"{config.DEFORMER_HF_BASE_URL}/deformer_m.pt",
                    )

                # Non-deformer and unknown models raise ValueError
                with self.assertRaises(ValueError):
                    config.resolve_checkpoint("htdemucs")
                with self.assertRaises(ValueError):
                    config.resolve_checkpoint("not_a_model")


class TestCache(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.cache_root = Path(self._tmp.name) / "cache"
        patcher = mock.patch.object(config, "CACHE_ROOT", self.cache_root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_round_trip_coexistence_and_shapes(self):
        sha = "a" * 64
        self.assertFalse(cache.is_complete(sha, model="deformer_s"))
        self.assertFalse(cache.is_complete(sha, model="htdemucs"))

        # Publish 12-stem deformer_s cache
        t_def = cache.new_temp_dir(sha, model="deformer_s")
        _write_temp_cache(t_def, config.DEFORMER_STEMS, sr=8000, frames=120, channels=2, title="Def Song")
        final_def = cache.publish(t_def, sha, model="deformer_s")
        self.assertTrue(final_def.is_dir())
        self.assertTrue(cache.is_complete(sha, model="deformer_s"))
        self.assertFalse(cache.is_complete(sha, model="htdemucs"))

        # Publish 4-stem htdemucs cache for the SAME SHA (mono files to verify mono->stereo repeat)
        t_dem = cache.new_temp_dir(sha, model="htdemucs")
        _write_temp_cache(t_dem, config.DEMUCS_4_STEMS, sr=8000, frames=100, channels=1, title="Dem Song")
        final_dem = cache.publish(t_dem, sha, model="htdemucs")
        self.assertTrue(final_dem.is_dir())
        self.assertTrue(cache.is_complete(sha, model="deformer_s"))
        self.assertTrue(cache.is_complete(sha, model="htdemucs"))

        song_def = cache.load_song(sha, "song.wav", model="deformer_s")
        self.assertEqual(song_def.model, "deformer_s")
        self.assertEqual(song_def.stems, config.DEFORMER_STEMS)
        self.assertEqual(len(song_def.stereo), 12)
        self.assertEqual(len(song_def.mono), 12)
        self.assertEqual(song_def.stereo[0].shape, (120, 2))
        self.assertEqual(song_def.mono[0].shape, (120,))
        self.assertEqual(song_def.sr, 8000)

        song_dem = cache.load_song(sha, "song.wav", model="htdemucs")
        self.assertEqual(song_dem.model, "htdemucs")
        self.assertEqual(song_dem.stems, config.DEMUCS_4_STEMS)
        self.assertEqual(len(song_dem.stereo), 4)
        self.assertEqual(len(song_dem.mono), 4)
        self.assertEqual(song_dem.stereo[0].shape, (100, 2))
        self.assertEqual(song_dem.mono[0].shape, (100,))
        self.assertEqual(song_dem.sr, 8000)

    def test_load_song_sample_rate_mismatch_raises(self):
        sha = "b" * 64
        temp = cache.new_temp_dir(sha, model="htdemucs")
        _write_temp_cache(
            temp,
            config.DEMUCS_4_STEMS,
            sr=8000,
            frames=100,
            sr_overrides={"bass": 16000},
        )
        cache.publish(temp, sha, model="htdemucs")
        with self.assertRaises(ValueError):
            cache.load_song(sha, "song.wav", model="htdemucs")

    def test_publish_errors_and_quarantine(self):
        sha = "c" * 64

        # Missing stem raises FileNotFoundError
        t_missing = cache.new_temp_dir(sha, model="htdemucs")
        _write_temp_cache(t_missing, config.DEMUCS_4_STEMS)
        (t_missing / "vocals.flac").unlink()
        with self.assertRaises(FileNotFoundError):
            cache.publish(t_missing, sha, model="htdemucs")

        # Incomplete final folder is quarantined, not deleted
        final = cache.cache_dir(sha, model="htdemucs")
        final.mkdir(parents=True, exist_ok=True)
        marker = final / "partial.txt"
        marker.write_text("incomplete", encoding="utf-8")

        t_good = cache.new_temp_dir(sha, model="htdemucs")
        _write_temp_cache(t_good, config.DEMUCS_4_STEMS)
        cache.publish(t_good, sha, model="htdemucs")

        quarantined = list(final.parent.glob(f"{sha}.incomplete-*"))
        self.assertEqual(len(quarantined), 1)
        self.assertTrue((quarantined[0] / "partial.txt").is_file())
        self.assertTrue(cache.is_complete(sha, model="htdemucs"))

        # Publishing over an already-complete cache raises FileExistsError
        t_dup = cache.new_temp_dir(sha, model="htdemucs")
        _write_temp_cache(t_dup, config.DEMUCS_4_STEMS)
        with self.assertRaises(FileExistsError):
            cache.publish(t_dup, sha, model="htdemucs")

    def test_is_complete_rejects_corrupt_meta_and_empty_flac_and_publish_quarantines(self):
        # Case 1: corrupt meta.json
        sha_meta = "1" * 64
        t1 = cache.new_temp_dir(sha_meta, model="htdemucs")
        _write_temp_cache(t1, config.DEMUCS_4_STEMS)
        final1 = cache.publish(t1, sha_meta, model="htdemucs")
        (final1 / config.META_FILE).write_text("{bad json", encoding="utf-8")
        self.assertFalse(cache.is_complete(sha_meta, model="htdemucs"))

        t1_new = cache.new_temp_dir(sha_meta, model="htdemucs")
        _write_temp_cache(t1_new, config.DEMUCS_4_STEMS, title="Recovered Meta")
        cache.publish(t1_new, sha_meta, model="htdemucs")
        self.assertEqual(len(list(final1.parent.glob(f"{sha_meta}.incomplete-*"))), 1)
        self.assertTrue(cache.is_complete(sha_meta, model="htdemucs"))
        self.assertEqual(cache.read_meta(sha_meta, model="htdemucs")["title"], "Recovered Meta")

        # Case 2: 0-byte .flac file
        sha_flac = "2" * 64
        t2 = cache.new_temp_dir(sha_flac, model="htdemucs")
        _write_temp_cache(t2, config.DEMUCS_4_STEMS)
        final2 = cache.publish(t2, sha_flac, model="htdemucs")
        (final2 / "vocals.flac").write_bytes(b"")
        self.assertFalse(cache.is_complete(sha_flac, model="htdemucs"))

        t2_new = cache.new_temp_dir(sha_flac, model="htdemucs")
        _write_temp_cache(t2_new, config.DEMUCS_4_STEMS, title="Recovered Flac")
        cache.publish(t2_new, sha_flac, model="htdemucs")
        self.assertEqual(len(list(final2.parent.glob(f"{sha_flac}.incomplete-*"))), 1)
        self.assertTrue(cache.is_complete(sha_flac, model="htdemucs"))
        self.assertEqual(cache.read_meta(sha_flac, model="htdemucs")["title"], "Recovered Flac")

    def test_publish_replace_existing_swaps_atomically_and_rolls_back(self):
        sha = "f" * 64
        t1 = cache.new_temp_dir(sha, model="htdemucs")
        _write_temp_cache(t1, config.DEMUCS_4_STEMS, title="Old Title")
        final = cache.publish(t1, sha, model="htdemucs")
        self.assertEqual(cache.read_meta(sha, model="htdemucs")["title"], "Old Title")

        # Default replace_existing=False still raises FileExistsError
        t2 = cache.new_temp_dir(sha, model="htdemucs")
        _write_temp_cache(t2, config.DEMUCS_4_STEMS, title="New Title")
        with self.assertRaises(FileExistsError):
            cache.publish(t2, sha, model="htdemucs", replace_existing=False)

        # replace_existing=True swaps atomically and leaves no .tmp-old-* backup behind
        swapped = cache.publish(t2, sha, model="htdemucs", replace_existing=True)
        self.assertEqual(swapped, final)
        self.assertTrue(cache.is_complete(sha, model="htdemucs"))
        self.assertEqual(cache.read_meta(sha, model="htdemucs")["title"], "New Title")
        leftovers = list(final.parent.glob(f"{config.TEMP_PREFIX}old-*"))
        self.assertEqual(leftovers, [])

        # Rollback: 1st os.replace (final -> backup) succeeds, 2nd (temp -> final) fails,
        # 3rd (backup -> final) restores the previous complete cache.
        t3 = cache.new_temp_dir(sha, model="htdemucs")
        _write_temp_cache(t3, config.DEMUCS_4_STEMS, title="Failed Title")
        real_replace = os.replace
        calls = {"count": 0}

        def flaky_replace(src, dst):
            calls["count"] += 1
            if calls["count"] == 2:
                raise OSError("disk full")
            return real_replace(src, dst)

        with mock.patch("cache.os.replace", side_effect=flaky_replace):
            with self.assertRaises(OSError):
                cache.publish(t3, sha, model="htdemucs", replace_existing=True)

        self.assertEqual(calls["count"], 3)
        self.assertTrue(cache.is_complete(sha, model="htdemucs"))
        self.assertEqual(cache.read_meta(sha, model="htdemucs")["title"], "New Title")
        self.assertEqual(list(final.parent.glob(f"{config.TEMP_PREFIX}old-*")), [])

    def test_discard_temp_safety(self):
        non_temp = self.cache_root / "regular-folder"
        non_temp.mkdir(parents=True)
        with self.assertRaises(ValueError):
            cache.discard_temp(non_temp)
        self.assertTrue(non_temp.exists())

        temp = cache.new_temp_dir("d" * 64, model="deformer_s")
        temp.mkdir(parents=True)
        (temp / "dummy.txt").write_text("x", encoding="utf-8")
        self.assertTrue(cache.discard_temp(temp))
        self.assertFalse(temp.exists())

    def test_dynamic_cache_round_trip_reuse_raw_and_rescan_invalidation(self):
        import dynamic

        sha = "9" * 64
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
                "title": "Dynamic Cache Song",
                "stems": list(config.DEMUCS_6_STEMS),
                "sample_rate": sr,
                "duration_s": n / sr,
            }),
            encoding="utf-8",
        )
        cache.publish(t_raw, sha, model="htdemucs_6s")

        raw_song = cache.load_song(sha, "dyn.wav", model="htdemucs_6s")
        res = dynamic.build_dynamic_stems(raw_song)
        self.assertIn("vocals", res.pruned)
        self.assertIn("drums", res.expanded)
        self.assertIn("bass", res.song.stems)

        dyn_dir = cache.save_dynamic_stems(res.song, res.pruned, res.expanded)
        self.assertTrue(cache.is_dynamic_complete(sha, model="htdemucs_6s"))
        meta = json.loads((dyn_dir / config.META_FILE).read_text(encoding="utf-8"))
        self.assertIn("bass", meta["reuse_raw"])
        self.assertFalse((dyn_dir / "bass.flac").exists())
        for sub in res.expanded["drums"]:
            self.assertTrue((dyn_dir / f"{sub}.flac").is_file())
            self.assertNotIn(sub, meta["reuse_raw"])

        # Round-trip with raw_song in RAM and with raw_song=None
        for pass_raw in (raw_song, None):
            with self.subTest(pass_raw=pass_raw is not None):
                loaded_song, pruned, expanded = cache.load_dynamic_stems(
                    sha, "dyn.wav", model="htdemucs_6s", raw_song=pass_raw
                )
                self.assertEqual(loaded_song.stems, res.song.stems)
                self.assertEqual(loaded_song.sr, res.song.sr)
                self.assertEqual(pruned, res.pruned)
                self.assertEqual(expanded, res.expanded)
                for a, b in zip(loaded_song.stereo, res.song.stereo):
                    self.assertEqual(a.shape, b.shape)
                    np.testing.assert_allclose(a, b, atol=1e-4)

        # Unsafe stem name in meta.json fails is_dynamic_complete
        bad_meta = dict(meta)
        bad_meta["stems"] = ["../escape"]
        (dyn_dir / config.META_FILE).write_text(json.dumps(bad_meta), encoding="utf-8")
        self.assertFalse(cache.is_dynamic_complete(sha, model="htdemucs_6s"))

        # Incomplete dynamic folder is quarantined (not deleted) on save
        (dyn_dir / "stray.txt").write_text("partial", encoding="utf-8")
        cache.save_dynamic_stems(res.song, res.pruned, res.expanded)
        quarantined = list(dyn_dir.parent.glob(f"{config.DYNAMIC_CACHE_DIRNAME}.incomplete-*"))
        self.assertEqual(len(quarantined), 1)
        self.assertTrue((quarantined[0] / "stray.txt").is_file())
        self.assertTrue(cache.is_dynamic_complete(sha, model="htdemucs_6s"))

        # Rescanning raw cache (replace_existing=True) automatically invalidates dynamic cache
        t_rescan = cache.new_temp_dir(sha, model="htdemucs_6s")
        _write_temp_cache(t_rescan, config.DEMUCS_6_STEMS, sr=sr, frames=n, title="Rescanned Song")
        cache.publish(t_rescan, sha, model="htdemucs_6s", replace_existing=True)
        self.assertFalse(cache.is_dynamic_complete(sha, model="htdemucs_6s"))


class TestDB(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = Path(self._tmp.name) / "dotsengine.sqlite3"
        patcher = mock.patch.object(config, "DB_PATH", self.db_path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_init_schema_mismatch(self):
        db.init_db()
        with closing(sqlite3.connect(self.db_path)) as con, con:
            con.execute("UPDATE schema_version SET version = ?", (config.SCHEMA_VERSION + 99,))
        with self.assertRaises(RuntimeError):
            db.init_db()

    def test_multi_model_coexistence_upsert_and_cascade(self):
        db.init_db()
        sha = "e" * 64

        db.record_song(
            sha, "a.wav", "Song A", 10.0, "deformer_s", "2026-01-01T00:00:00",
            [(s, f"{s}.flac") for s in config.DEFORMER_STEMS],
        )
        db.record_song(
            sha, "a.wav", "Song A", 10.0, "htdemucs", "2026-01-01T00:01:00",
            [(s, f"{s}.flac") for s in config.DEMUCS_4_STEMS],
        )
        # Upsert deformer_s row
        db.record_song(
            sha, "a_renamed.wav", "Song A v2", 12.5, "deformer_s", "2026-01-01T00:02:00",
            [(s, f"{s}.flac") for s in config.DEFORMER_STEMS],
        )

        with closing(sqlite3.connect(self.db_path)) as con:
            con.execute("PRAGMA foreign_keys = ON")
            rows = con.execute("SELECT model, path, title, duration FROM songs ORDER BY model").fetchall()
            self.assertEqual(
                rows,
                [
                    ("deformer_s", "a_renamed.wav", "Song A v2", 12.5),
                    ("htdemucs", "a.wav", "Song A", 10.0),
                ],
            )
            def_stems = con.execute(
                "SELECT COUNT(*) FROM stems WHERE song_hash=? AND model='deformer_s'", (sha,)
            ).fetchone()[0]
            dem_stems = con.execute(
                "SELECT COUNT(*) FROM stems WHERE song_hash=? AND model='htdemucs'", (sha,)
            ).fetchone()[0]
            self.assertEqual(def_stems, 12)
            self.assertEqual(dem_stems, 4)

            # ON DELETE CASCADE removes only the deleted model's stems
            with con:
                con.execute("DELETE FROM songs WHERE hash=? AND model='deformer_s'", (sha,))
            remaining_def = con.execute(
                "SELECT COUNT(*) FROM stems WHERE song_hash=? AND model='deformer_s'", (sha,)
            ).fetchone()[0]
            remaining_dem = con.execute(
                "SELECT COUNT(*) FROM stems WHERE song_hash=? AND model='htdemucs'", (sha,)
            ).fetchone()[0]
            self.assertEqual(remaining_def, 0)
            self.assertEqual(remaining_dem, 4)


if __name__ == "__main__":
    unittest.main()
