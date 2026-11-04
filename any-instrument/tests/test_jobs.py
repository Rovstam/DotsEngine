import json
import logging
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from any_instrument import cache, config
from any_instrument.jobs import SeparationJob
from any_instrument.providers import ProviderCancelled, ProviderError, ProviderResult


class FakeProvider:
    name = "fake"
    model = "fake"

    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def cache_params(self):
        return {"schema": 1, "provider": self.name, "model": self.model}

    def run(self, source, query, out_dir, on_stage=None, cancel=None):
        self.calls += 1
        out_dir.mkdir(parents=True, exist_ok=True)
        if on_stage:
            on_stage({"stage": "separating", "query": query})
        (out_dir / config.TARGET_FILE).write_bytes(b"target")
        if self.fail:
            raise ProviderError("boom")
        (out_dir / config.RESIDUAL_FILE).write_bytes(b"residual")
        meta = {"query": query, "model": "fake"}
        (out_dir / config.META_FILE).write_text(json.dumps(meta), encoding="utf-8")
        if on_stage:
            on_stage({"stage": "done"})
        return ProviderResult(
            out_dir / config.TARGET_FILE,
            out_dir / config.RESIDUAL_FILE,
            meta,
        )


class SlowProvider(FakeProvider):
    def run(self, source, query, out_dir, on_stage=None, cancel=None):
        self.calls += 1
        out_dir.mkdir(parents=True, exist_ok=True)
        if on_stage:
            on_stage({"stage": "separating", "query": query})
        while cancel is not None and not cancel.is_set():
            time.sleep(0.01)
        raise ProviderCancelled("cancelled")


class JobTests(unittest.TestCase):
    def setUp(self):
        self._old_root = config.CACHE_ROOT
        self._old_disable = logging.root.manager.disable
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(setattr, config, "CACHE_ROOT", self._old_root)
        self.addCleanup(logging.disable, self._old_disable)
        logging.disable(logging.CRITICAL)
        config.CACHE_ROOT = Path(self._tmp.name) / "cache"
        self.source = Path(self._tmp.name) / "song.wav"
        self.source.write_bytes(b"not real audio")

    def run_job(self, provider, query="saxophone"):
        job = SeparationJob(self.source, query, provider=provider).start()
        self.assertTrue(job.wait(10), "job did not finish")
        return job.snapshot()

    def test_publishes_then_hits_cache(self):
        provider = FakeProvider()
        first = self.run_job(provider)
        self.assertEqual(first.state, "done")
        self.assertFalse(first.cached)
        self.assertIsNotNone(first.result)
        self.assertTrue(first.result.folder.is_dir())
        self.assertEqual(provider.calls, 1)

        second = self.run_job(provider)
        self.assertEqual(second.state, "done")
        self.assertTrue(second.cached)
        self.assertEqual(second.result.key, first.result.key)
        self.assertEqual(provider.calls, 1)

    def test_different_query_does_not_hit_cache(self):
        provider = FakeProvider()
        first = self.run_job(provider, "saxophone")
        second = self.run_job(provider, "piano")
        self.assertNotEqual(first.key, second.key)
        self.assertEqual(provider.calls, 2)

    def test_error_cleans_its_temp_folder(self):
        provider = FakeProvider(fail=True)
        snapshot = self.run_job(provider)
        self.assertEqual(snapshot.state, "error")
        self.assertIn("boom", snapshot.error)
        self.assertEqual(list(config.CACHE_ROOT.glob(".tmp-*")), [])
        self.assertEqual(list(config.CACHE_ROOT.iterdir()), [])

    def test_cancel_cleans_its_temp_folder(self):
        provider = SlowProvider()
        job = SeparationJob(self.source, "saxophone", provider=provider).start()
        deadline = time.monotonic() + 5
        while job.snapshot().stage != "separating" and time.monotonic() < deadline:
            time.sleep(0.01)
        job.cancel()
        self.assertTrue(job.wait(10), "job did not stop")
        snapshot = job.snapshot()
        self.assertEqual(snapshot.state, "cancelled")
        self.assertEqual(list(config.CACHE_ROOT.glob(".tmp-*")), [])


if __name__ == "__main__":
    unittest.main()
