import tempfile
import unittest
from pathlib import Path

from stock_options.disk_cache import JsonDiskCache


class JsonDiskCacheTests(unittest.TestCase):
    def test_reuses_fresh_value_without_refetching(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = JsonDiskCache(Path(directory))
            calls = []

            first, first_state = cache.get_or_fetch("prices", {"symbol": "AAPL"}, 60, lambda: calls.append(1) or {"price": 305})
            second, second_state = cache.get_or_fetch("prices", {"symbol": "AAPL"}, 60, lambda: calls.append(2) or {"price": 999})

            self.assertEqual(first, {"price": 305})
            self.assertEqual(second, first)
            self.assertEqual((first_state, second_state), ("miss", "hit"))
            self.assertEqual(calls, [1])

    def test_uses_stale_value_when_refresh_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = JsonDiskCache(Path(directory))
            cache.get_or_fetch("chains", "AAPL", 60, lambda: [1, 2, 3])

            value, state = cache.get_or_fetch("chains", "AAPL", -1, lambda: (_ for _ in ()).throw(RuntimeError("offline")))

            self.assertEqual(value, [1, 2, 3])
            self.assertEqual(state, "stale")


if __name__ == "__main__":
    unittest.main()
