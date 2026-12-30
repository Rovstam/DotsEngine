import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from any_instrument.providers import CliProvider, ProviderCancelled, ProviderError

SUCCESS = """
import argparse, json
from pathlib import Path

parser = argparse.ArgumentParser()
for name in ("--input", "--query", "--out", "--audiosep-dir", "--checkpoint", "--config", "--device"):
    parser.add_argument(name)
args, _ = parser.parse_known_args()
out = Path(args.out)
out.mkdir(parents=True, exist_ok=True)
print(json.dumps({"stage": "loading_model", "device": args.device or "cpu"}), flush=True)
print(json.dumps({"stage": "separating", "query": args.query, "duration_s": 1.0, "source_sr": 44100}), flush=True)
(out / "target.flac").write_bytes(b"T")
(out / "residual.flac").write_bytes(b"R")
(out / "meta.json").write_text(json.dumps({"query": args.query, "model": "fake", "wall_seconds": 0.1}), encoding="utf-8")
print(json.dumps({"stage": "done"}), flush=True)
"""

STDERR_FAIL = """
import sys
print("boom from the fake separator", file=sys.stderr, flush=True)
raise SystemExit(3)
"""

NO_OUTPUT = """
raise SystemExit(0)
"""

SLOW = """
import json, time
print(json.dumps({"stage": "separating"}), flush=True)
time.sleep(60)
"""


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.audiosep = self.root / "AudioSep"
        self.audiosep.mkdir()
        self.checkpoint = self.root / "fake.ckpt"
        self.checkpoint.write_bytes(b"fake")
        self.clap_checkpoint = self.root / "fake-clap.pt"
        self.clap_checkpoint.write_bytes(b"fake")

    def script(self, text):
        path = self.root / "fake_run.py"
        path.write_text(text, encoding="utf-8")
        return path

    def provider(self, script=None, timeout_s=30):
        return CliProvider(
            python=sys.executable,
            separator_run=script or self.script(SUCCESS),
            audiosep_dir=self.audiosep,
            checkpoint=self.checkpoint,
            clap_checkpoint=self.clap_checkpoint,
            config_yaml="fake.yaml",
            device="cpu",
            timeout_s=timeout_s,
            model="fake",
            name="fake",
        )

    def test_success_parses_stages_and_verifies_outputs(self):
        out = self.root / "out"
        stages = []
        result = self.provider().run(
            Path(sys.executable), "saxophone", out, on_stage=stages.append
        )
        self.assertEqual([p["stage"] for p in stages], ["loading_model", "separating", "done"])
        self.assertEqual(result.target, out / "target.flac")
        self.assertTrue(result.target.is_file())
        self.assertTrue(result.residual.is_file())
        self.assertEqual(result.meta["query"], "saxophone")

    def test_cache_params_exclude_device(self):
        params = self.provider().cache_params()
        self.assertNotIn("device", params)
        self.assertEqual(params["provider"], "fake")
        self.assertEqual(params["model"], "fake")

    def test_check_paths(self):
        rows = self.provider().check_paths()
        names = [name for name, _, _ in rows]
        self.assertEqual(names, ["python", "separator", "AudioSep", "checkpoint",
                                 "clap-checkpoint"])
        self.assertTrue(all(ok for _, _, ok in rows))

    def test_nonzero_exit_includes_stderr(self):
        provider = self.provider(self.script(STDERR_FAIL))
        with self.assertRaises(ProviderError) as caught:
            provider.run(Path(sys.executable), "piano", self.root / "out")
        message = str(caught.exception)
        self.assertIn("code 3", message)
        self.assertIn("boom from the fake separator", message)

    def test_missing_outputs_raise(self):
        provider = self.provider(self.script(NO_OUTPUT))
        with self.assertRaises(ProviderError) as caught:
            provider.run(Path(sys.executable), "piano", self.root / "out")
        self.assertIn("did not write", str(caught.exception))

    def test_cancel_stops_the_process(self):
        cancel = threading.Event()
        stages = []

        def on_stage(payload):
            stages.append(payload["stage"])
            cancel.set()

        provider = self.provider(self.script(SLOW), timeout_s=60)
        with self.assertRaises(ProviderCancelled):
            provider.run(Path(sys.executable), "piano", self.root / "out",
                         on_stage=on_stage, cancel=cancel)
        self.assertEqual(stages, ["separating"])

    def test_timeout_stops_the_process(self):
        provider = self.provider(self.script(SLOW), timeout_s=0.5)
        with self.assertRaises(ProviderError) as caught:
            provider.run(Path(sys.executable), "piano", self.root / "out")
        self.assertIn("timed out", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
