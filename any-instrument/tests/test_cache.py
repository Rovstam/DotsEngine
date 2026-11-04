import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from any_instrument import cache, config


class CacheTests(unittest.TestCase):
    def setUp(self):
        self._old_root = config.CACHE_ROOT
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(setattr, config, "CACHE_ROOT", self._old_root)
        config.CACHE_ROOT = Path(self._tmp.name) / "cache"

    def write_entry(self, folder, query="saxophone"):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / config.TARGET_FILE).write_bytes(b"target")
        (folder / config.RESIDUAL_FILE).write_bytes(b"residual")
        (folder / config.META_FILE).write_text(
            json.dumps({"query": query, "model": "fake"}), encoding="utf-8"
        )

    def test_normalize_query(self):
        self.assertEqual(cache.normalize_query("  Electric   Guitar "), "electric guitar")
        self.assertEqual(cache.normalize_query("SAXOPHONE"), "saxophone")

    def test_key_is_normalized_and_parameter_sensitive(self):
        a = cache.cache_key("abc", "  Electric   Guitar ", {"model": "m", "provider": "p"})
        b = cache.cache_key("abc", "electric guitar", {"provider": "p", "model": "m"})
        self.assertEqual(a, b)

        c = cache.cache_key("abc", "electric guitar", {"model": "other", "provider": "p"})
        self.assertNotEqual(a, c)

        d = cache.cache_key("def", "electric guitar", {"model": "m", "provider": "p"})
        self.assertNotEqual(a, d)

    def test_publish_and_read(self):
        key = cache.cache_key("abc", "saxophone", {"model": "m"})
        temp = cache.new_temp_dir(key)
        self.write_entry(temp)
        payload = cache.key_payload("abc", "saxophone", {"model": "m"})

        folder = cache.publish(temp, key, payload=payload)
        self.assertEqual(folder, cache.cache_dir(key))
        self.assertFalse(temp.exists())

        result = cache.read(key)
        self.assertIsNotNone(result)
        self.assertEqual(result.target, folder / config.TARGET_FILE)
        self.assertEqual(result.meta["cache_key"], key)
        self.assertEqual(result.meta["key_payload"]["query"], "saxophone")
        self.assertEqual(result.meta["query_normalized"], "saxophone")

    def test_publish_requires_all_outputs(self):
        key = cache.cache_key("abc", "saxophone", {})
        temp = cache.new_temp_dir(key)
        temp.mkdir(parents=True)
        (temp / config.META_FILE).write_text("{}", encoding="utf-8")
        with self.assertRaises(FileNotFoundError):
            cache.publish(temp, key)
        self.assertTrue(temp.exists())
        self.assertFalse(cache.cache_dir(key).exists())

    def test_complete_entry_is_not_overwritten(self):
        key = cache.cache_key("abc", "saxophone", {})
        first = cache.new_temp_dir(key)
        self.write_entry(first)
        cache.publish(first, key)

        second = cache.new_temp_dir(key)
        self.write_entry(second)
        with self.assertRaises(FileExistsError):
            cache.publish(second, key)
        self.assertTrue(second.exists())

    def test_incomplete_entry_is_quarantined(self):
        key = cache.cache_key("abc", "saxophone", {})
        final = cache.cache_dir(key)
        final.mkdir(parents=True)
        (final / config.TARGET_FILE).write_bytes(b"old")

        temp = cache.new_temp_dir(key)
        self.write_entry(temp)
        cache.publish(temp, key)

        self.assertTrue(cache.is_complete(key))
        quarantined = list(config.CACHE_ROOT.glob(f"{key}.incomplete-*"))
        self.assertEqual(len(quarantined), 1)
        self.assertEqual((quarantined[0] / config.TARGET_FILE).read_bytes(), b"old")

    def test_discard_temp_refuses_non_temporary_folder(self):
        keep = config.CACHE_ROOT / "keep-me"
        keep.mkdir(parents=True)
        (keep / "file").write_text("data", encoding="utf-8")
        with self.assertRaises(ValueError):
            cache.discard_temp(keep)
        self.assertTrue(keep.exists())

    def test_discard_temp_removes_own_folder(self):
        key = cache.cache_key("abc", "saxophone", {})
        temp = cache.new_temp_dir(key)
        temp.mkdir(parents=True)
        (temp / "file").write_text("data", encoding="utf-8")
        self.assertTrue(cache.discard_temp(temp))
        self.assertFalse(temp.exists())


if __name__ == "__main__":
    unittest.main()
