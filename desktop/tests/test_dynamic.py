"""Fast headless unit tests for desktop/dynamic.py."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

DESKTOP_DIR = Path(__file__).resolve().parents[1]
if str(DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(DESKTOP_DIR))

import cache
import config
import dynamic


def _make_stereo(left: np.ndarray, right: np.ndarray | None = None) -> np.ndarray:
    l = np.asarray(left, dtype=np.float32)
    r = l if right is None else np.asarray(right, dtype=np.float32)
    return np.ascontiguousarray(np.stack((l, r), axis=-1), dtype=np.float32)


def _make_song(
    stem_arrays: dict[str, np.ndarray],
    sr: int = 16000,
    model: str = "htdemucs_6s",
) -> cache.Song:
    stems = tuple(stem_arrays.keys())
    stereo = [np.ascontiguousarray(stem_arrays[name], dtype=np.float32) for name in stems]
    mono = [np.ascontiguousarray(arr.mean(axis=1, dtype=np.float32), dtype=np.float32) for arr in stereo]
    frames = stereo[0].shape[0] if stereo else 0
    return cache.Song(
        sha="1" * 64,
        path=Path("synthetic.wav"),
        title="Synthetic Song",
        duration=frames / sr if sr else 0.0,
        sr=sr,
        stereo=stereo,
        mono=mono,
        model=model,
        stems=stems,
    )


def _synth_drums(sr: int = 16000, duration_s: float = 1.0) -> np.ndarray:
    t = np.arange(int(sr * duration_s), dtype=np.float32) / sr
    kick = 0.4 * np.sin(2.0 * np.pi * 70.0 * t)
    hihat = 0.35 * np.sin(2.0 * np.pi * 3500.0 * t)
    return _make_stereo(kick + hihat)


def _synth_harm_perc(sr: int = 16000, duration_s: float = 1.0) -> np.ndarray:
    n = int(sr * duration_s)
    t = np.arange(n, dtype=np.float32) / sr
    chord = (
        0.15 * np.sin(2.0 * np.pi * 220.0 * t)
        + 0.15 * np.sin(2.0 * np.pi * 330.0 * t)
        + 0.15 * np.sin(2.0 * np.pi * 440.0 * t)
    )
    impulses = np.zeros(n, dtype=np.float32)
    step = max(1, sr // 10)
    for idx in range(step // 2, n, step):
        impulses[idx : min(n, idx + 4)] = 0.9
    return _make_stereo(chord + impulses)


def _synth_stereo_3way(sr: int = 16000, duration_s: float = 1.0) -> np.ndarray:
    t = np.arange(int(sr * duration_s), dtype=np.float32) / sr
    left_tone = 0.35 * np.sin(2.0 * np.pi * 440.0 * t)
    center_tone = 0.3 * np.sin(2.0 * np.pi * 550.0 * t)
    right_tone = 0.35 * np.sin(2.0 * np.pi * 660.0 * t)
    return _make_stereo(left_tone + center_tone, right_tone + center_tone)


def _synth_stereo_2way(sr: int = 16000, duration_s: float = 1.0) -> np.ndarray:
    t = np.arange(int(sr * duration_s), dtype=np.float32) / sr
    left_tone = 0.4 * np.sin(2.0 * np.pi * 440.0 * t)
    right_tone = 0.4 * np.sin(2.0 * np.pi * 660.0 * t)
    return _make_stereo(left_tone, right_tone)


def _synth_splittable_6_stems(sr: int = 16000, duration_s: float = 1.0, *, silent_vocals: bool = True) -> cache.Song:
    n = int(sr * duration_s)
    t = np.arange(n, dtype=np.float32) / sr
    vocals = (
        np.zeros((n, 2), dtype=np.float32)
        if silent_vocals
        else _make_stereo(0.25 * np.sin(2.0 * np.pi * 392.0 * t))
    )
    return _make_song(
        {
            "drums": _synth_drums(sr, duration_s),
            "bass": _make_stereo(0.35 * np.sin(2.0 * np.pi * 110.0 * t)),
            "other": _synth_harm_perc(sr, duration_s),
            "vocals": vocals,
            "guitar": _synth_stereo_2way(sr, duration_s),
            "piano": _make_stereo(0.25 * np.sin(2.0 * np.pi * 523.25 * t)),
        },
        sr=sr,
        model="htdemucs_6s",
    )


class TestDynamicStems(unittest.TestCase):
    def test_drums_low_high_split_additive(self):
        sr = 16000
        drums = _synth_drums(sr=sr, duration_s=1.0)
        parts = dynamic._split_drums_low_high(drums, sr, config.DYNAMIC_SPLIT_MIN_RATIO)
        self.assertIsNotNone(parts)
        names = [name for name, _ in parts]
        self.assertEqual(names, ["drums_low", "drums_high"])
        low, high = parts[0][1], parts[1][1]
        self.assertLess(float(np.max(np.abs(low + high - drums))), 1e-4)

    def test_hpss_split_additive(self):
        sr = 16000
        other = _synth_harm_perc(sr=sr, duration_s=1.0)
        parts = dynamic._split_hpss(other, sr, "other", config.DYNAMIC_SPLIT_MIN_RATIO)
        self.assertIsNotNone(parts)
        names = [name for name, _ in parts]
        self.assertEqual(names, ["other_harm", "other_perc"])
        harm, perc = parts[0][1], parts[1][1]
        self.assertLess(float(np.max(np.abs(harm + perc - other))), 1e-4)

    def test_stereo_pan_3_way_and_2_way_additive(self):
        sr = 16000
        min_ratio = config.DYNAMIC_SPLIT_MIN_RATIO
        side_ratio = config.DYNAMIC_STEREO_SIDE_RATIO

        # 3-way split
        g3 = _synth_stereo_3way(sr=sr, duration_s=1.0)
        parts3 = dynamic._split_stereo_pan(g3, sr, "guitar", min_ratio, side_ratio)
        self.assertIsNotNone(parts3)
        self.assertEqual([n for n, _ in parts3], ["guitar_left", "guitar_center", "guitar_right"])
        sum3 = sum(arr for _, arr in parts3)
        self.assertLess(float(np.max(np.abs(sum3 - g3))), 1e-4)

        # 2-way split (dropped center redistributed 50/50)
        g2 = _synth_stereo_2way(sr=sr, duration_s=1.0)
        parts2 = dynamic._split_stereo_pan(g2, sr, "guitar", min_ratio, side_ratio)
        self.assertIsNotNone(parts2)
        self.assertEqual([n for n, _ in parts2], ["guitar_left", "guitar_right"])
        sum2 = sum(arr for _, arr in parts2)
        self.assertLess(float(np.max(np.abs(sum2 - g2))), 1e-4)

        # Mono signal (zero side) -> None
        t = np.arange(sr, dtype=np.float32) / sr
        mono = _make_stereo(0.3 * np.sin(2.0 * np.pi * 440.0 * t))
        self.assertIsNone(dynamic._split_stereo_pan(mono, sr, "guitar", min_ratio, side_ratio))

    def test_build_dynamic_stems_pruning_splits_and_additivity(self):
        song = _synth_splittable_6_stems(sr=16000, duration_s=1.0, silent_vocals=True)
        res = dynamic.build_dynamic_stems(song)

        self.assertIn("vocals", res.pruned)
        self.assertNotIn("vocals", res.song.stems)
        for split_name in ("drums", "other", "guitar"):
            self.assertIn(split_name, res.expanded)
        self.assertLessEqual(len(res.song.stems), config.DYNAMIC_MAX_STEMS)

        kept_sum = np.zeros_like(song.stereo[0], dtype=np.float32)
        for name, arr in zip(song.stems, song.stereo):
            if name not in res.pruned:
                kept_sum += arr

        dyn_sum = np.zeros_like(res.song.stereo[0], dtype=np.float32)
        for arr in res.song.stereo:
            dyn_sum += arr
        self.assertLess(float(np.max(np.abs(dyn_sum - kept_sum))), 1e-4)

        for st, mo in zip(res.song.stereo, res.song.mono):
            self.assertEqual(st.dtype, np.float32)
            self.assertEqual(mo.dtype, np.float32)
            self.assertTrue(st.flags["C_CONTIGUOUS"])
            self.assertTrue(mo.flags["C_CONTIGUOUS"])
            np.testing.assert_allclose(mo, st.mean(axis=1), atol=1e-6)

        summary = res.summary()
        self.assertIn("pruned 1 silent", summary)
        for split_name in ("drums", "other", "guitar"):
            self.assertIn(split_name, summary)

    def test_all_silent_safety_fallback(self):
        sr = 16000
        zeros = np.zeros((sr, 2), dtype=np.float32)
        song = _make_song({name: zeros.copy() for name in config.DEMUCS_6_STEMS}, sr=sr)
        res = dynamic.build_dynamic_stems(song)

        self.assertEqual(res.pruned, [])
        self.assertEqual(res.expanded, {})
        self.assertEqual(res.song.stems, song.stems)
        self.assertIn("no pruning or splits needed", res.summary().lower())

    def test_max_stems_cap_enforced(self):
        song = _synth_splittable_6_stems(sr=16000, duration_s=1.0, silent_vocals=False)
        raw_sum = np.zeros_like(song.stereo[0], dtype=np.float32)
        for arr in song.stereo:
            raw_sum += arr

        for cap in (6, 7):
            with self.subTest(max_stems=cap):
                res = dynamic.build_dynamic_stems(song, max_stems=cap)
                self.assertLessEqual(len(res.song.stems), cap)
                dyn_sum = np.zeros_like(res.song.stereo[0], dtype=np.float32)
                for arr in res.song.stereo:
                    dyn_sum += arr
                self.assertLess(float(np.max(np.abs(dyn_sum - raw_sum))), 1e-4)

    def test_empty_and_very_short_audio(self):
        sr = 16000
        min_ratio = config.DYNAMIC_SPLIT_MIN_RATIO
        side_ratio = config.DYNAMIC_STEREO_SIDE_RATIO

        for n in (0, 64):
            with self.subTest(n_samples=n):
                stereo = np.zeros((n, 2), dtype=np.float32)
                if n > 0:
                    t = np.arange(n, dtype=np.float32) / sr
                    stereo[:, 0] = 0.2 * np.sin(2.0 * np.pi * 220.0 * t)
                    stereo[:, 1] = 0.2 * np.sin(2.0 * np.pi * 660.0 * t)

                # Direct helper calls must not raise and any returned arrays must keep shape
                for parts in (
                    dynamic._split_drums_low_high(stereo, sr, min_ratio),
                    dynamic._split_hpss(stereo, sr, "other", min_ratio),
                    dynamic._split_stereo_pan(stereo, sr, "guitar", min_ratio, side_ratio),
                ):
                    if parts is not None:
                        for _, arr in parts:
                            self.assertEqual(arr.shape, (n, 2))

                song = _make_song({"drums": stereo, "other": stereo}, sr=sr)
                res = dynamic.build_dynamic_stems(song)
                for arr in res.song.stereo:
                    self.assertEqual(arr.shape, (n, 2))
                for mo in res.song.mono:
                    self.assertEqual(mo.shape, (n,))

    def test_progress_and_cooperative_cancel(self):
        song = _synth_splittable_6_stems(sr=16000, duration_s=1.0, silent_vocals=True)
        events: list[tuple[float, str]] = []
        dynamic.build_dynamic_stems(song, on_progress=lambda frac, stage: events.append((frac, stage)))

        self.assertGreaterEqual(len(events), 4)
        fractions = [f for f, _ in events]
        stages_lower = " | ".join(s.lower() for _, s in events)
        for f in fractions:
            self.assertGreaterEqual(f, 0.0)
            self.assertLessEqual(f, 1.0)
        for prev, curr in zip(fractions, fractions[1:]):
            self.assertLessEqual(prev, curr)
        self.assertLessEqual(fractions[0], 0.05)
        self.assertEqual(fractions[-1], 1.0)
        for expected in ("drums", "other", "guitar"):
            self.assertIn(expected, stages_lower)

        checks = {"count": 0}

        def cancel_after_two() -> bool:
            checks["count"] += 1
            return checks["count"] > 2

        with self.assertRaises(dynamic.DynamicCancelled):
            dynamic.build_dynamic_stems(song, cancel_check=cancel_after_two)
        self.assertEqual(checks["count"], 3)

    def test_loudest_rms_edge_cases(self):
        sr = 1000
        # Empty audio -> 0.0
        self.assertEqual(dynamic._loudest_rms(np.zeros((0, 2), dtype=np.float32), sr), 0.0)

        # Shorter than 1 second
        short = np.full((sr // 2, 2), 0.25, dtype=np.float32)
        self.assertAlmostEqual(dynamic._loudest_rms(short, sr), 0.25, places=6)

        # Exact multiple of sr (loudest in middle window)
        exact = np.full((3 * sr, 2), 0.05, dtype=np.float32)
        exact[sr : 2 * sr] = 0.4
        self.assertAlmostEqual(dynamic._loudest_rms(exact, sr), 0.4, places=6)

        # Trailing partial window contains the loudest segment
        trailing = np.full((2 * sr + 250, 2), 0.02, dtype=np.float32)
        trailing[2 * sr :] = 0.5
        self.assertAlmostEqual(dynamic._loudest_rms(trailing, sr), 0.5, places=6)

    def test_long_track_keeps_brief_solo_and_prunes_silent_stem(self):
        sr = 1000
        duration_s = 180
        n = sr * duration_s
        t = np.arange(n, dtype=np.float32) / sr

        drums = _make_stereo(0.4 * np.sin(2.0 * np.pi * 60.0 * t))
        bass = _make_stereo(0.3 * np.sin(2.0 * np.pi * 90.0 * t))

        # Guitar is silent everywhere except a 1-second solo at half the level of other stems
        guitar = np.zeros((n, 2), dtype=np.float32)
        solo_t = np.arange(sr, dtype=np.float32) / sr
        solo_wave = 0.2 * np.sin(2.0 * np.pi * 220.0 * solo_t)
        guitar[90 * sr : 91 * sr] = _make_stereo(solo_wave)

        # Vocals are genuinely silent everywhere (well below DYNAMIC_MIN_RMS)
        vocals = np.full((n, 2), 0.0005, dtype=np.float32)

        song = _make_song(
            {
                "drums": drums,
                "bass": bass,
                "guitar": guitar,
                "vocals": vocals,
            },
            sr=sr,
            model="htdemucs_6s",
        )

        # Confirm the test actually exercises the pruning bug scenario
        mix = drums + bass + guitar + vocals
        prune_thresh = max(
            float(config.DYNAMIC_MIN_RMS),
            dynamic._rms(mix) * float(config.DYNAMIC_REL_RATIO),
        )
        self.assertLess(dynamic._rms(guitar), prune_thresh)
        self.assertGreaterEqual(dynamic._loudest_rms(guitar, sr), prune_thresh)
        self.assertLess(dynamic._loudest_rms(vocals, sr), prune_thresh)

        res = dynamic.build_dynamic_stems(song)

        self.assertNotIn("guitar", res.pruned)
        self.assertTrue(
            any(s == "guitar" or s.startswith("guitar_") for s in res.song.stems),
            f"Expected guitar (or split) in {res.song.stems}",
        )
        self.assertIn("vocals", res.pruned)
        self.assertNotIn("vocals", res.song.stems)

        kept_sum = np.zeros_like(song.stereo[0], dtype=np.float32)
        for name, arr in zip(song.stems, song.stereo):
            if name not in res.pruned:
                kept_sum += arr

        dyn_sum = np.zeros_like(res.song.stereo[0], dtype=np.float32)
        for arr in res.song.stereo:
            dyn_sum += arr
        self.assertLess(float(np.max(np.abs(dyn_sum - kept_sum))), 1e-4)


if __name__ == "__main__":
    unittest.main()
