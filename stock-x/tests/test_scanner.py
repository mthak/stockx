import math
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from stock_options.iv_history import IVHistoryStore
from stock_options.disk_cache import JsonDiskCache
from stock_options.providers.massive import MassiveDataProvider
from stock_options.scanner_massive import MassiveDailyScanner, _has_numeric_greeks
from stock_options.scanner_yahoo import YahooDailyScanner


class ScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.today = date.today()
        self.expirations = tuple((self.today + timedelta(days=days)).isoformat() for days in (31, 60))

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def _download(self, symbols, **_kwargs):
        index = pd.date_range(end=pd.Timestamp(self.today), periods=230, freq="B")
        frames = {}
        for offset, symbol in enumerate(symbols):
            base = 100 + offset * 5
            closes = [base + item * 0.15 + math.sin(item / 8) for item in range(230)]
            closes[-1] = closes[-2] * (1.01 + offset * 0.001)
            frames[symbol] = pd.DataFrame({
                "Open": [value * 0.997 for value in closes],
                "High": [value * 1.012 for value in closes],
                "Low": [value * 0.988 for value in closes],
                "Close": closes,
                "Volume": [2_000_000 + item * 100 for item in range(230)],
            }, index=index)
        return pd.concat(frames, axis=1)

    def _ticker(self, _symbol):
        puts = pd.DataFrame({
            "strike": [100, 110, 120, 130], "bid": [1.0, 1.5, 2.0, 3.3], "ask": [1.1, 1.6, 2.1, 3.4],
            "impliedVolatility": [0.30, 0.29, 0.28, 0.26], "openInterest": [900, 1200, 1800, 2400], "volume": [float("nan"), 300, 400, 500],
        })
        calls = pd.DataFrame({
            "strike": [120, 130, 140, 150], "bid": [12.0, 7.0, 4.5, 2.4], "ask": [12.2, 7.2, 4.7, 2.6],
            "impliedVolatility": [0.26, 0.25, 0.24, 0.25], "openInterest": [1100, 1500, 2200, 1700], "volume": [250, 350, 600, 450],
        })
        expirations = self.expirations
        today = self.today

        class FakeTicker:
            options = expirations
            calendar = {"Earnings Date": [pd.Timestamp(today + timedelta(days=120))]}

            def option_chain(self, _expiration):
                return SimpleNamespace(puts=puts, calls=calls)

        return FakeTicker()

    def _scanner(self):
        return YahooDailyScanner(
            download=self._download,
            ticker_factory=self._ticker,
            universe_loader=lambda _selection: {"AAA": ("sp500",), "BBB": ("nasdaq100",), "CCC": ("sp500", "nasdaq100")},
            iv_store=IVHistoryStore(Path(self.temporary_directory.name) / "iv.sqlite3"),
        )

    def test_put_scanner_ranks_liquid_contracts(self):
        result = self._scanner().scan("put_sell", top_movers=3, candidate_limit=2)
        self.assertEqual(result.discovery_count, 3)
        self.assertEqual(len(result.candidates), 2)
        self.assertEqual([candidate.rank for candidate in result.candidates], [1, 2])
        self.assertTrue(all(candidate.contract.delta < 0 for candidate in result.candidates))
        self.assertTrue(all(candidate.contract.return_on_cash is not None for candidate in result.candidates))

    def test_long_call_scanner_uses_bullish_delta_and_defined_debit(self):
        result = self._scanner().scan("long_call", top_movers=3, candidate_limit=2)
        self.assertEqual(len(result.candidates), 2)
        self.assertTrue(all(0 < candidate.contract.delta < 1 for candidate in result.candidates))
        self.assertTrue(all(candidate.contract.return_on_cash is None for candidate in result.candidates))
        self.assertTrue(all(candidate.contract.breakeven > candidate.contract.strike for candidate in result.candidates))

    def test_v2_scanner_retains_failed_contracts_as_research_watchlist(self):
        result = self._scanner().scan("put_sell", top_movers=3, candidate_limit=2, version="v2")

        self.assertEqual(len(result.watchlist), 2)
        self.assertEqual([candidate.rank for candidate in result.watchlist], [1, 2])
        self.assertTrue(all(not candidate.gates_passed for candidate in result.watchlist))
        self.assertTrue(all(candidate.gate_failures for candidate in result.watchlist))

    def test_massive_scanner_uses_massive_stock_and_option_snapshots(self):
        symbols = ("AAA", "BBB", "CCC")
        expiration = (self.today + timedelta(days=31)).isoformat()

        def transport(path, _params):
            if path == "/v2/snapshot/locale/us/markets/stocks/tickers":
                return {"tickers": [
                    {"ticker": symbol, "todaysChangePerc": 3 - index * 0.5, "updated": int(pd.Timestamp(self.today, tz="UTC").timestamp() * 1_000_000_000), "day": {"c": 135 + index, "v": 3_000_000}}
                    for index, symbol in enumerate(symbols)
                ]}
            if "/v2/aggs/ticker/" in path:
                symbol = path.split("/")[4]
                offset = (symbols + ("SPY", "QQQ")).index(symbol) if symbol in symbols + ("SPY", "QQQ") else 0
                index = pd.date_range(end=pd.Timestamp(self.today, tz="UTC"), periods=230, freq="B")
                rows = []
                for item, timestamp in enumerate(index):
                    close = 100 + offset * 5 + item * 0.15
                    rows.append({"t": int(timestamp.timestamp() * 1000), "o": close * 0.997, "h": close * 1.012, "l": close * 0.988, "c": close, "v": 2_000_000})
                rows[-1]["c"] = rows[-2]["c"] * 1.02
                return {"results": rows}
            if "/v3/snapshot/options/" in path:
                return {"results": [
                    {"details": {"expiration_date": expiration, "strike_price": strike}, "last_quote": {"bid": bid, "ask": ask, "midpoint": (bid + ask) / 2}, "day": {"volume": 500}, "greeks": {"delta": delta, "gamma": 0.0123, "theta": -0.0456, "vega": 0.0789}, "implied_volatility": 0.35, "open_interest": 2500}
                    for strike, bid, ask, delta in ((110, 1.0, 1.05, -0.10), (120, 1.5, 1.55, -0.16), (130, 2.1, 2.15, -0.24))
                ]}
            raise AssertionError(path)

        scanner = MassiveDailyScanner(
            provider=MassiveDataProvider(api_key="test", transport=transport),
            cache=JsonDiskCache(Path(self.temporary_directory.name) / "scanner-cache"),
            universe_loader=lambda _selection: {"AAA": ("sp500",), "BBB": ("nasdaq100",), "CCC": ("sp500", "nasdaq100")},
            iv_store=IVHistoryStore(Path(self.temporary_directory.name) / "massive-iv.sqlite3"),
        )
        result = scanner.scan("put_sell", top_movers=3, candidate_limit=2, version="v2")

        self.assertEqual(result.source, "massive_v2")
        self.assertEqual(result.discovery_count, 3)
        self.assertEqual(result.evaluated_count, 3)
        self.assertTrue(result.candidates or result.watchlist)
        displayed = result.candidates or result.watchlist
        self.assertEqual(displayed[0].contract.greeks_source, "massive")
        self.assertAlmostEqual(displayed[0].contract.gamma or 0, 0.0123)

    def test_massive_greek_provenance_rejects_text_in_delta_field(self):
        malformed = {"delta": "massive", "gamma": 0.0123, "theta": -0.0456}

        self.assertFalse(_has_numeric_greeks(malformed))
        self.assertEqual(MassiveDataProvider._number(malformed["delta"], -0.20), -0.20)


if __name__ == "__main__":
    unittest.main()
