import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from stock_options.iv_history import IVHistoryStore, black_scholes_put, implied_volatility_from_put


class IVHistoryTests(unittest.TestCase):
    def test_put_iv_inversion_recovers_original_volatility(self) -> None:
        price = black_scholes_put(spot=305, strike=305, years=30 / 365, rate=0.045, volatility=0.28)
        recovered = implied_volatility_from_put(price, spot=305, strike=305, years=30 / 365, rate=0.045)
        self.assertIsNotNone(recovered)
        self.assertAlmostEqual(recovered or 0, 0.28, places=6)

    def test_rank_remains_unavailable_until_minimum_sample_count(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            store = IVHistoryStore(Path(temporary_directory) / "iv.sqlite3")
            end = date(2026, 8, 14)
            for index in range(19):
                store.record("AAPL", end - timedelta(days=19 - index), 0.20 + index * 0.01, source="test")
            pending = store.stats("AAPL", end, minimum_samples=20)
            self.assertIsNone(pending.rank)
            self.assertEqual(pending.samples, 19)

            store.record("AAPL", end, 0.40, source="test")
            ready = store.stats("AAPL", end, minimum_samples=20)
            self.assertEqual(ready.samples, 20)
            self.assertEqual(ready.rank, 100)
            self.assertEqual(ready.percentile, 100)


if __name__ == "__main__":
    unittest.main()
