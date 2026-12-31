"""Headless unit tests for the CLI-first LLM Director core, dialog, and MainWindow integration."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np

DESKTOP_DIR = Path(__file__).resolve().parents[1]
if str(DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(DESKTOP_DIR))

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import cache
import config
import llm_director
import llm_ui
import ui


def _get_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _mono_sine(freq_hz: float, sr: int = 8000, seconds: float = 1.0, amp: float = 0.5) -> np.ndarray:
    t = np.arange(int(sr * seconds), dtype=np.float32) / float(sr)
    return (amp * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)


def _make_test_song(
    sha: str = "a" * 64,
    title: str = "Test Song",
    stems: tuple[str, ...] = ("drums", "bass", "other_harm", "vocals"),
    sr: int = 8000,
    seconds: float = 4.0,
) -> cache.Song:
    freqs = (100.0, 60.0, 1800.0, 440.0)
    monos: list[np.ndarray] = []
    stereos: list[np.ndarray] = []
    n = int(sr * seconds)
    for i, name in enumerate(stems):
        freq = freqs[i % len(freqs)]
        amp = 0.4 if i == 0 else (0.3 if i == 1 else (0.5 if i == 2 else 0.25))
        wave = _mono_sine(freq, sr=sr, seconds=seconds, amp=amp)
        # Give the song a louder second half so normalized section energies vary.
        if i == 2:
            env = np.ones(n, dtype=np.float32)
            env[: n // 2] = 0.1
            wave = wave * env
        monos.append(wave)
        stereos.append(np.stack([wave, wave], axis=1))
    return cache.Song(
        sha=sha,
        path=str(Path("test.wav")),
        title=title,
        duration=seconds,
        sr=sr,
        stereo=stereos,
        mono=monos,
        model="deformer_s",
        stems=stems,
    )


class _FakePlayer:
    def __init__(self, stereos, sr):
        self.num_stems = len(stereos)
        self.sr = int(sr)
        self.length = len(stereos[0]) if stereos else 0
        self._pos = 0
        self.playing = False
        self.gains = [1.0] * self.num_stems
        self.volume = 1.0
        self.closed = False

    def position(self) -> int:
        return self._pos

    def seek(self, pos: int) -> None:
        self._pos = max(0, min(int(pos), self.length))

    def set_volume(self, v: float) -> None:
        self.volume = float(v)

    def set_gains(self, gains) -> None:
        self.gains = list(gains)

    def toggle(self) -> None:
        self.playing = not self.playing

    def consume_ended(self) -> bool:
        return False

    def close(self) -> None:
        self.closed = True


class TestSongSummaryAndPrompt(unittest.TestCase):
    def test_summarize_none(self):
        self.assertEqual(
            llm_director.summarize_song_for_llm(None),
            {"loaded": False, "stems": [], "sections": []},
        )

    def test_summarize_song_metrics_and_no_raw_audio(self):
        sr = 8000
        low = _mono_sine(80.0, sr=sr, seconds=2.0, amp=0.5)
        high = _mono_sine(2400.0, sr=sr, seconds=2.0, amp=0.25)
        # Quiet first half, loud second half on high stem
        high[:sr] = 0.0
        song = cache.Song(
            sha="1" * 64,
            path="demo.wav",
            title="Demo",
            duration=2.0,
            sr=sr,
            stereo=[np.stack([low, low], axis=1), np.stack([high, high], axis=1)],
            mono=[low, high],
            model="deformer_s",
            stems=("bass", "other_harm"),
        )
        summary = llm_director.summarize_song_for_llm(
            song,
            playhead_s=1.2,
            muted=[True, False],
            soloed=[False, True],
            current_styles={"other_harm": {"render_mode": "glow", "color_mode": "custom"}},
            n_sections=2,
        )
        self.assertTrue(summary["loaded"])
        self.assertEqual(summary["title"], "Demo")
        self.assertEqual(summary["playhead_s"], 1.2)
        self.assertEqual(len(summary["stems"]), 2)

        bass_info, high_info = summary["stems"]
        self.assertEqual(bass_info["name"], "bass")
        self.assertTrue(bass_info["muted"])
        self.assertFalse(bass_info["soloed"])
        self.assertAlmostEqual(bass_info["rms"], 0.5 / np.sqrt(2.0), places=3)
        self.assertAlmostEqual(bass_info["peak"], 0.5, places=2)

        self.assertEqual(high_info["name"], "other_harm")
        self.assertEqual(high_info["label"], config.stem_label("other_harm"))
        self.assertFalse(high_info["muted"])
        self.assertTrue(high_info["soloed"])
        self.assertEqual(high_info["render_mode"], "glow")
        self.assertEqual(high_info["color_mode"], "custom")
        self.assertGreater(high_info["centroid_hz"], bass_info["centroid_hz"])

        # Sections: energy is normalized in [0, 1] and peaks at 1.0
        self.assertTrue(summary["sections"])
        energies = [s["energy"] for s in summary["sections"]]
        self.assertTrue(all(0.0 <= e <= 1.0 for e in energies))
        self.assertAlmostEqual(max(energies), 1.0, places=2)

        # Ensure raw audio arrays are never embedded
        serialized = json.dumps(summary)
        self.assertLess(len(serialized), 4096)
        self.assertNotIn("mono", serialized)
        self.assertNotIn("stereo", serialized)

    def test_build_director_prompt_includes_enums_and_context(self):
        ctx = {"loaded": True, "title": "Track X", "stems": [{"name": "drums"}], "sections": []}
        sys_p, user_p = llm_director.build_director_prompt("Make it glow", ctx)

        for mode in llm_director.VALID_RENDER_MODES:
            self.assertIn(mode, sys_p)
        for c_mode in llm_director.VALID_COLOR_MODES:
            self.assertIn(c_mode, sys_p)
        for bg_mode in llm_director.VALID_BG_MODES:
            self.assertIn(bg_mode, sys_p)
        for pal in llm_director.VALID_PALETTES:
            self.assertIn(pal, sys_p)

        self.assertIn("Make it glow", user_p)
        self.assertIn('"title":"Track X"', user_p)


class TestParsingAndValidation(unittest.TestCase):
    def setUp(self):
        self.stems = ("drums", "bass", "other_harm", "vocals")

    def test_parse_raw_fenced_and_ansi_chatty_json(self):
        payload = {
            "reply": "Styled drums",
            "actions": [
                {"type": "set_box_style", "stem": "drums", "patch": {"render_mode": "sparks"}}
            ],
        }
        raw = json.dumps(payload)
        fenced = f"Here you go:\n```json\n{raw}\n```\nEnjoy!"
        chatty_ansi = (
            "\x1b[32mThinking...\x1b[0m\n"
            "Some note with {not json} inside.\n"
            f"{raw}\n"
            "\x1b[33mDone.\x1b[0m"
        )
        for text in (raw, fenced, chatty_ansi):
            plan = llm_director.parse_and_validate_response(text, self.stems, duration_s=120.0)
            self.assertEqual(plan.reply, "Styled drums")
            self.assertEqual(len(plan.actions), 1)
            self.assertEqual(plan.actions[0]["type"], "set_box_style")
            self.assertEqual(plan.actions[0]["patch"], {"render_mode": "sparks"})
            self.assertEqual(plan.warnings, [])

    def test_stem_resolution_and_wildcards(self):
        raw = json.dumps(
            {
                "reply": "ok",
                "actions": [
                    {"type": "set_box_style", "stem": "drums", "patch": {"render_mode": "bars"}},
                    {"type": "set_box_style", "stem": "BASS", "patch": {"render_mode": "filled"}},
                    {"type": "set_box_style", "stem": "Other Harm", "patch": {"render_mode": "glow"}},
                    {"type": "set_box_style", "stem": "*", "patch": {"show_grid": False}},
                    {"type": "set_box_style", "stem": "all", "patch": {"trail_echo": True}},
                ],
            }
        )
        plan = llm_director.parse_and_validate_response(raw, self.stems, duration_s=60.0)
        self.assertEqual(plan.actions[0], {"type": "set_box_style", "stem": "drums", "patch": {"render_mode": "bars"}})
        self.assertEqual(plan.actions[1], {"type": "set_box_style", "stem": "bass", "patch": {"render_mode": "filled"}})
        self.assertEqual(plan.actions[2], {"type": "set_box_style", "stem": "other_harm", "patch": {"render_mode": "glow"}})
        self.assertEqual(plan.actions[3], {"type": "apply_style_all", "patch": {"show_grid": False}})
        self.assertEqual(plan.actions[4], {"type": "apply_style_all", "patch": {"trail_echo": True}})

    def test_hex_colors_and_clamping(self):
        raw = json.dumps(
            {
                "reply": "clamped",
                "actions": [
                    {
                        "type": "set_box_style",
                        "stem": "vocals",
                        "patch": {
                            "custom_color": "#FF55AA",
                            "line_width": 99,
                            "gain_scale": 10.0,
                            "bg_decay_s": 0.01,
                            "bg_intensity": 5.0,
                        },
                    },
                    {
                        "type": "set_box_style",
                        "stem": "bass",
                        "patch": {
                            "custom_color": [-10, 128, 999],
                            "line_width": 0,
                            "gain_scale": 0.01,
                            "bg_decay_s": 10.0,
                            "bg_intensity": -2.0,
                        },
                    },
                    {"type": "set_columns", "columns": 99},
                    {"type": "seek", "seconds": 999.0},
                ],
            }
        )
        plan = llm_director.parse_and_validate_response(raw, self.stems, duration_s=45.0)
        self.assertEqual(
            plan.actions[0]["patch"],
            {
                "custom_color": (255, 85, 170),
                "line_width": 5,
                "gain_scale": 2.5,
                "bg_decay_s": 0.12,
                "bg_intensity": 1.0,
            },
        )
        self.assertEqual(
            plan.actions[1]["patch"],
            {
                "custom_color": (0, 128, 255),
                "line_width": 1,
                "gain_scale": 0.25,
                "bg_decay_s": 2.0,
                "bg_intensity": 0.0,
            },
        )
        self.assertEqual(plan.actions[2], {"type": "set_columns", "columns": config.SCOPE_COLUMNS_MAX})
        self.assertEqual(plan.actions[3], {"type": "seek", "seconds": 45.0})

    def test_invalid_fields_stems_and_actions_warn_without_crashing(self):
        raw = json.dumps(
            {
                "reply": "partial",
                "actions": [
                    {
                        "type": "set_box_style",
                        "stem": "drums",
                        "patch": {
                            "render_mode": "hologram_3d",
                            "unknown_field": 123,
                            "trail_echo": True,
                        },
                    },
                    {"type": "set_box_style", "stem": "kazoo", "patch": {"render_mode": "line"}},
                    {"type": "teleport_to_mars"},
                ],
            }
        )
        plan = llm_director.parse_and_validate_response(raw, self.stems, duration_s=60.0)
        self.assertEqual(len(plan.actions), 1)
        self.assertEqual(plan.actions[0]["patch"], {"trail_echo": True})
        joined = "\n".join(plan.warnings)
        self.assertIn("hologram_3d", joined)
        self.assertIn("unknown_field", joined)
        self.assertIn("kazoo", joined)
        self.assertIn("teleport_to_mars", joined)

    def test_empty_or_non_json_raises(self):
        with self.assertRaises(llm_director.LLMDirectorError):
            llm_director.parse_and_validate_response("", self.stems)
        with self.assertRaises(llm_director.LLMDirectorError):
            llm_director.parse_and_validate_response("   \x1b[31m   ", self.stems)
        with self.assertRaises(llm_director.LLMDirectorError):
            llm_director.parse_and_validate_response("Sorry, I cannot comply.", self.stems)


class TestVisualCueTrack(unittest.TestCase):
    def test_ordering_lookup_backward_seek_and_clear(self):
        track = llm_director.VisualCueTrack(
            [
                llm_director.VisualCue(30.0, "Drop", {"drums": {"render_mode": "sparks"}}),
                llm_director.VisualCue(10.0, "Intro", {"bass": {"render_mode": "line"}}),
                llm_director.VisualCue(20.0, "Verse", {"vocals": {"render_mode": "glow"}}),
            ]
        )
        self.assertEqual(len(track), 3)
        self.assertEqual([c.label for c in track.cues()], ["Intro", "Verse", "Drop"])
        self.assertIsNone(track.cue_for_time(0.0))
        self.assertIsNone(track.cue_for_time(9.99))

        idx, cue = track.cue_for_time(10.0)
        self.assertEqual((idx, cue.label), (0, "Intro"))
        idx, cue = track.cue_for_time(35.0)
        self.assertEqual((idx, cue.label), (2, "Drop"))
        # Backward seek
        idx, cue = track.cue_for_time(22.5)
        self.assertEqual((idx, cue.label), (1, "Verse"))

        track.clear()
        self.assertTrue(track.is_empty())
        self.assertIsNone(track.cue_for_time(25.0))


class TestCLIAndHTTPBackends(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_resolve_cli_executable(self):
        self.assertIsNone(llm_director.resolve_cli_executable(""))
        self.assertIsNone(llm_director.resolve_cli_executable("definitely_nonexistent_dotsengine_cli_xyz"))
        dummy = self.root / "my_cli.py"
        dummy.write_text("# dummy", encoding="utf-8")
        self.assertEqual(llm_director.resolve_cli_executable(str(dummy)), str(dummy))

    def _write_fake_cli(self) -> Path:
        script = self.root / "fake_cli.py"
        script.write_text(
            textwrap.dedent(
                """\
                import argparse, json, sys, time
                from pathlib import Path

                p = argparse.ArgumentParser()
                p.add_argument("--prompt", default="")
                p.add_argument("--prompt-file", default="")
                p.add_argument("--model", default="")
                p.add_argument("--stdin", action="store_true")
                p.add_argument("--fail", action="store_true")
                p.add_argument("--sleep", type=float, default=0.0)
                args = p.parse_args()

                if args.sleep > 0:
                    time.sleep(args.sleep)
                if args.fail:
                    sys.stderr.write("boom failure\\n")
                    sys.exit(2)

                if args.prompt_file:
                    pf = Path(args.prompt_file)
                    assert pf.is_file(), "prompt file missing"
                    text = pf.read_text(encoding="utf-8")
                    reply = f"file:{len(text)}:{args.model}"
                elif args.stdin:
                    text = sys.stdin.read()
                    reply = f"stdin:{len(text)}"
                else:
                    reply = f"arg:{len(args.prompt)}"

                print(json.dumps({
                    "reply": reply,
                    "actions": [{"type": "set_box_style", "stem": "drums", "patch": {"render_mode": "bars"}}],
                }))
                """
            ),
            encoding="utf-8",
        )
        return script

    def test_custom_cli_prompt_file_stdin_error_and_cancel(self):
        script = self._write_fake_cli()
        ctx = {"loaded": True, "title": "Song", "duration_s": 60.0, "stems": [{"name": "drums"}]}

        # 1) {prompt} mode
        cfg_arg = llm_director.LLMConfig(
            provider="custom_cli",
            custom_cmd=f'"{sys.executable}" "{script}" --prompt {{prompt}}',
            timeout_s=10.0,
        )
        plan = llm_director.run_director_request("Go bars", ctx, cfg_arg, valid_stems=("drums",))
        self.assertTrue(plan.reply.startswith("arg:"))
        self.assertEqual(plan.actions[0]["patch"], {"render_mode": "bars"})

        # 2) {prompt_file} + {model} mode, verifying temp file cleanup
        before_tmp = set(Path(tempfile.gettempdir()).glob("*.txt"))
        cfg_file = llm_director.LLMConfig(
            provider="custom_cli",
            model="test-model-9",
            custom_cmd=f'"{sys.executable}" "{script}" --prompt-file {{prompt_file}} --model {{model}}',
            timeout_s=10.0,
        )
        plan = llm_director.run_director_request("Go bars", ctx, cfg_file, valid_stems=("drums",))
        self.assertTrue(plan.reply.startswith("file:"))
        self.assertTrue(plan.reply.endswith(":test-model-9"))
        after_tmp = set(Path(tempfile.gettempdir()).glob("*.txt"))
        self.assertEqual(after_tmp - before_tmp, set())

        # 3) Stdin pipe mode (no placeholders)
        cfg_stdin = llm_director.LLMConfig(
            provider="custom_cli",
            custom_cmd=f'"{sys.executable}" "{script}" --stdin',
            timeout_s=10.0,
        )
        plan = llm_director.run_director_request("Go bars", ctx, cfg_stdin, valid_stems=("drums",))
        self.assertTrue(plan.reply.startswith("stdin:"))

        # 4) Non-zero exit code -> LLMDirectorError
        cfg_fail = llm_director.LLMConfig(
            provider="custom_cli",
            custom_cmd=f'"{sys.executable}" "{script}" --fail',
            timeout_s=10.0,
        )
        with self.assertRaises(llm_director.LLMDirectorError) as cm:
            llm_director.run_director_request("Fail", ctx, cfg_fail, valid_stems=("drums",))
        self.assertIn("boom failure", str(cm.exception))

        # 5) Cooperative cancellation on slow fake CLI
        cancel = threading.Event()
        timer = threading.Timer(0.2, cancel.set)
        timer.start()
        self.addCleanup(timer.cancel)
        cfg_slow = llm_director.LLMConfig(
            provider="custom_cli",
            custom_cmd=f'"{sys.executable}" "{script}" --sleep 10',
            timeout_s=20.0,
        )
        t0 = time.monotonic()
        with self.assertRaises(llm_director.LLMDirectorCancelled):
            llm_director.run_director_request(
                "Slow", ctx, cfg_slow, valid_stems=("drums",), cancel_event=cancel
            )
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 4.0)

    def test_preset_cli_flags(self):
        ctx = {"loaded": True, "title": "Song", "duration_s": 30.0, "stems": [{"name": "drums"}]}
        sample_resp = json.dumps({"reply": "ok", "actions": []})

        calls: list[tuple[str, list[str]]] = []

        def fake_run(exe, args, *, timeout_s, stdin_text=None, cancel_event=None):
            calls.append((exe, list(args)))
            return sample_resp

        with (
            mock.patch.object(llm_director, "resolve_cli_executable", side_effect=lambda name: f"/bin/{name}"),
            mock.patch.object(llm_director, "_run_subprocess", side_effect=fake_run),
        ):
            for provider, model in (
                ("opencode", "m1"),
                ("junie", "m2"),
                ("gemini", "m3"),
                ("claude", "m4"),
                ("codex", "m5"),
            ):
                llm_director.run_director_request(
                    "test",
                    ctx,
                    llm_director.LLMConfig(provider=provider, model=model),
                    valid_stems=("drums",),
                )

        by_exe = {exe: args for exe, args in calls}
        oc_args = by_exe["/bin/opencode"]
        self.assertEqual(oc_args[:5], ["run", "--archived", "--log-level", "error", "--model"])
        self.assertEqual(oc_args[5], "m1")
        self.assertIn("--file", oc_args)

        junie_args = by_exe["/bin/junie"]
        for expected in (
            "--agent-mode=chat",
            "--output-format=text",
            "--skip-update-check",
            "--max-steps=1",
            "--disable-plan-mode",
            "--effort=low",
            "--model=m2",
        ):
            self.assertIn(expected, junie_args)
        self.assertTrue(any(a.startswith("--task=") for a in junie_args))

        self.assertEqual(by_exe["/bin/gemini"][:3], ["-m", "m3", "-p"])
        self.assertEqual(by_exe["/bin/claude"][0], "-p")
        self.assertEqual(by_exe["/bin/claude"][2:], ["--model", "m4"])
        self.assertEqual(by_exe["/bin/codex"][:3], ["exec", "-m", "m5"])

    def test_http_api_backend(self):
        captured: dict = {}

        class _FakeResp:
            def __init__(self, body: bytes):
                self._buf = io.BytesIO(body)

            def read(self) -> bytes:
                return self._buf.read()

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

        def fake_urlopen(req, timeout=0):
            captured["url"] = req.full_url
            captured["headers"] = dict(req.header_items())
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            captured["timeout"] = timeout
            body = json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "reply": "http ok",
                                        "actions": [
                                            {
                                                "type": "set_box_style",
                                                "stem": "drums",
                                                "patch": {"render_mode": "radial"},
                                            }
                                        ],
                                    }
                                )
                            }
                        }
                    ]
                }
            ).encode("utf-8")
            return _FakeResp(body)

        cfg = llm_director.LLMConfig(
            provider="http_api",
            model="gpt-test",
            http_base_url="http://127.0.0.1:1234/v1/",
            http_api_key="sk-secret-test",
            timeout_s=15.0,
        )
        ctx = {"loaded": True, "title": "Song", "duration_s": 60.0, "stems": [{"name": "drums"}]}
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            plan = llm_director.run_director_request("radial", ctx, cfg, valid_stems=("drums",))

        self.assertEqual(captured["url"], "http://127.0.0.1:1234/v1/chat/completions")
        self.assertEqual(captured["headers"].get("Authorization"), "Bearer sk-secret-test")
        self.assertEqual(captured["payload"]["model"], "gpt-test")
        self.assertEqual(len(captured["payload"]["messages"]), 2)
        self.assertEqual(plan.reply, "http ok")
        self.assertEqual(plan.actions[0]["patch"], {"render_mode": "radial"})


class TestLLMDirectorHeadlessUI(unittest.TestCase):
    def setUp(self):
        self._app = _get_qapp()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_dialog_provider_toggles_config_excludes_key_cue_pill_and_send(self):
        fake_cli = self.root / "dialog_cli.py"
        fake_cli.write_text(
            textwrap.dedent(
                """\
                import json
                print(json.dumps({
                    "reply": "neon applied",
                    "actions": [{"type": "apply_style_all", "patch": {"render_mode": "glow"}}],
                }))
                """
            ),
            encoding="utf-8",
        )
        emitted_configs: list[dict] = []
        plans: list[llm_director.DirectorPlan] = []

        cfg = llm_director.LLMConfig(
            provider="custom_cli",
            custom_cmd=f'"{sys.executable}" "{fake_cli}"',
            http_api_key="never-persist-me",
        )
        with mock.patch.object(llm_director, "detect_available_clis", return_value={}):
            dlg = llm_ui.LLMDirectorDialog(
                llm_config=cfg,
                context_provider=lambda: ({"loaded": True, "duration_s": 30.0}, ["drums"]),
            )
            self.addCleanup(dlg.close)
            dlg.config_changed.connect(emitted_configs.append)
            dlg.plan_ready.connect(plans.append)

            # custom_cli shows command edit, hides HTTP fields
            self.assertFalse(dlg.custom_cmd_edit.isHidden())
            self.assertTrue(dlg.http_url_edit.isHidden())
            self.assertTrue(dlg.http_key_edit.isHidden())

            # Switching to http_api flips visibility
            http_idx = dlg.provider_combo.findData("http_api")
            dlg.provider_combo.setCurrentIndex(http_idx)
            self.assertTrue(dlg.custom_cmd_edit.isHidden())
            self.assertFalse(dlg.http_url_edit.isHidden())
            self.assertFalse(dlg.http_key_edit.isHidden())

            # config_changed must never include http_api_key
            self.assertTrue(emitted_configs)
            for payload in emitted_configs:
                self.assertNotIn("http_api_key", payload)
                self.assertNotIn("llm_http_api_key", payload)

            # Cue pill updates
            dlg.set_cue_count(3, "Drop")
            self.assertIn("3", dlg._cue_pill.text())
            self.assertIn("Drop", dlg._cue_pill.text())
            dlg.set_cue_count(0)
            self.assertEqual(dlg._cue_pill.text(), "Cues: Off")

            # Switch back to custom_cli and run send_prompt -> LLMDirectorThread -> plan_ready
            custom_idx = dlg.provider_combo.findData("custom_cli")
            dlg.provider_combo.setCurrentIndex(custom_idx)
            dlg.send_prompt("Make it neon")
            deadline = time.perf_counter() + 10.0
            while not plans and time.perf_counter() < deadline:
                self._app.processEvents()
                QTest.qWait(20)
            self.assertEqual(len(plans), 1)
            self.assertEqual(plans[0].reply, "neon applied")
            self.assertEqual(plans[0].actions[0]["type"], "apply_style_all")

    def test_mainwindow_integration_and_song_switch_clears_cues(self):
        with (
            mock.patch.object(ui.db, "init_db"),
            mock.patch.object(ui, "load_settings", return_value=dict(ui.DEFAULT_SETTINGS)),
            mock.patch.object(ui, "save_settings"),
            mock.patch.object(ui, "Player", _FakePlayer),
            mock.patch.object(ui, "default_output_endpoint_id", return_value=None),
            mock.patch.object(llm_director, "detect_available_clis", return_value={}),
        ):
            win = ui.MainWindow()
            self.addCleanup(win.close)
            song1 = _make_test_song(sha="1" * 64, title="Song One")
            win._set_song(song1)

            # Open dialog via Ctrl+K
            ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
            win.keyPressEvent(ev)
            self.assertIsNotNone(win._llm_dialog)

            # Execute a plan covering all major UI/scope/cue actions
            plan = llm_director.DirectorPlan(
                reply="Show ready",
                actions=[
                    {"type": "apply_style_all", "patch": {"show_grid": False}},
                    {"type": "set_box_style", "stem": "drums", "patch": {"render_mode": "sparks"}},
                    {"type": "reorder_boxes", "order": ["vocals", "drums", "bass", "other_harm"]},
                    {"type": "set_columns", "columns": 2},
                    {"type": "set_mix", "mute": ["bass"], "solo": ["vocals"]},
                    {"type": "seek", "seconds": 1.5},
                    {
                        "type": "set_cues",
                        "cues": [
                            {
                                "time_s": 1.0,
                                "label": "Verse",
                                "styles": {"vocals": {"render_mode": "glow"}},
                            },
                            {
                                "time_s": 2.5,
                                "label": "Drop",
                                "styles": {"vocals": {"render_mode": "radial"}},
                            },
                        ],
                    },
                ],
            )
            summaries = win._apply_director_plan(plan)
            self.assertTrue(summaries)

            self.assertFalse(win.scope.box_style(1).show_grid)
            self.assertEqual(win.scope.box_style(0).render_mode, "sparks")
            self.assertEqual(win.scope.box_order(), [3, 0, 1, 2])
            self.assertEqual(win.settings["scope_columns"], 2)
            self.assertEqual(win._mute, [False, True, False, False])
            self.assertEqual(win._solo, [False, False, False, True])
            self.assertAlmostEqual(win.player.position() / float(song1.sr), 1.5, places=2)
            # Immediate cue evaluation at playhead 1.5s -> Verse
            self.assertEqual(win.scope.box_style(3).render_mode, "glow")

            # Live transition to Drop at 2.6s
            win._evaluate_visual_cues(2.6)
            self.assertEqual(win.scope.box_style(3).render_mode, "radial")
            self.assertIn("Drop", win._llm_dialog._cue_pill.text())

            # Clear cues explicitly
            win._apply_director_plan(
                llm_director.DirectorPlan(reply="cleared", actions=[{"type": "clear_cues"}])
            )
            self.assertTrue(win._visual_cues.is_empty())
            self.assertEqual(win._llm_dialog._cue_pill.text(), "Cues: Off")

            # Re-add cues, then switch to a different song SHA -> cues must clear
            win._apply_director_plan(
                llm_director.DirectorPlan(
                    reply="cues again",
                    actions=[
                        {
                            "type": "set_cues",
                            "cues": [
                                {
                                    "time_s": 0.5,
                                    "label": "Intro",
                                    "styles": {"drums": {"render_mode": "line"}},
                                }
                            ],
                        }
                    ],
                )
            )
            self.assertEqual(len(win._visual_cues), 1)
            song2 = _make_test_song(sha="2" * 64, title="Song Two")
            win._set_song(song2)
            self.assertTrue(win._visual_cues.is_empty())
            self.assertEqual(win._active_cue_idx, -1)
            self.assertEqual(win._llm_dialog._cue_pill.text(), "Cues: Off")


if __name__ == "__main__":
    unittest.main()
