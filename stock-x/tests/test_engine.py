import math
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from stock_options.config import PUT_WEIGHTS, SUPPORTED_SYMBOLS
from stock_options.engine import analyze_symbol
from stock_options.providers import MassiveDataProvider, TradierDataProvider, YahooFinanceDataProvider


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._temporary_directory = tempfile.TemporaryDirectory()
        cls._environment = patch.dict(os.environ, {"IV_HISTORY_DB": f"{cls._temporary_directory.name}/iv.sqlite3"})
        cls._environment.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._environment.stop()
        cls._temporary_directory.cleanup()

    def test_supported_symbols_produce_deterministic_results(self) -> None:
        for symbol in SUPPORTED_SYMBOLS:
            first = analyze_symbol(symbol)
            second = analyze_symbol(symbol)
            self.assertEqual(first, second)
            self.assertEqual(len(first.strategy_score.components), 10)
            self.assertEqual(len(first.recommendations), 3)

    def test_score_is_bounded_and_weights_sum_to_100(self) -> None:
        self.assertEqual(sum(PUT_WEIGHTS.values()), 100)
        result = analyze_symbol("AAPL")
        self.assertGreaterEqual(result.strategy_score.total_score, 0)
        self.assertLessEqual(result.strategy_score.total_score, 100)
        for component in result.strategy_score.components:
            self.assertTrue(math.isfinite(component.score))
            self.assertGreaterEqual(component.score, 0)
            self.assertLessEqual(component.score, component.max_score)

    def test_ranked_contracts_meet_liquidity_and_dte_rules(self) -> None:
        result = analyze_symbol("NVDA")
        for candidate in result.recommendations:
            self.assertGreaterEqual(candidate.open_interest, 100)
            self.assertLessEqual((candidate.ask - candidate.bid) / candidate.premium, 0.2)
            self.assertGreaterEqual(candidate.estimated_probability_of_profit, 0)
            self.assertLessEqual(candidate.estimated_probability_of_profit, 100)

    def test_unsupported_symbol_fails_explicitly(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unsupported symbol"):
            analyze_symbol("XYZ")

    def test_tradier_provider_parses_quote_history_and_options(self) -> None:
        today = date.today()
        days = []
        for index in range(220):
            close = 270 + index * 0.16
            days.append({"date": (today - timedelta(days=219 - index)).isoformat(), "open": close - 1, "high": close + 2, "low": close - 2, "close": close, "volume": 1_000_000 + index})
        expiration = today + timedelta(days=31)

        def transport(path: str, params: dict[str, str]) -> dict:
            if path.endswith("quotes"):
                return {"quotes": {"quote": {"symbol": "AAPL", "last": 305.0}}}
            if path.endswith("history"):
                return {"history": {"day": days}}
            if path.endswith("expirations"):
                return {"expirations": {"date": expiration.isoformat()}}
            if path.endswith("chains"):
                options = []
                for strike in (285, 290, 295, 300):
                    options.append({"option_type": "put", "strike": strike, "bid": 2.1, "ask": 2.3, "volume": 500, "open_interest": 1800, "greeks": {"mid_iv": 0.25, "delta": -0.2, "gamma": 0.01, "theta": -0.05, "vega": 0.2}})
                    options.append({"option_type": "call", "strike": strike, "open_interest": 1200})
                return {"options": {"option": options}}
            raise AssertionError(path)

        result = analyze_symbol("AAPL", provider=TradierDataProvider(token="test", transport=transport))
        self.assertEqual(result.market.last_price, 305.0)
        self.assertEqual(len(result.recommendations), 3)
        self.assertIsNone(result.options.iv_rank)
        self.assertTrue(any(warning.code == "IV_HISTORY_UNAVAILABLE" for warning in result.strategy_score.warnings))

    def test_yahoo_provider_uses_intraday_price_and_option_chain(self) -> None:
        daily_index = pd.date_range(end=datetime.now(timezone.utc), periods=220, freq="D")
        daily = pd.DataFrame({
            "Open": [270 + index * 0.16 for index in range(220)],
            "High": [272 + index * 0.16 for index in range(220)],
            "Low": [268 + index * 0.16 for index in range(220)],
            "Close": [270.5 + index * 0.16 for index in range(220)],
            "Volume": [1_000_000 + index for index in range(220)],
        }, index=daily_index)
        intraday = pd.DataFrame({"Close": [304.8, 305.0]}, index=pd.date_range(end=datetime.now(timezone.utc), periods=2, freq="min"))
        expiration = date.today() + timedelta(days=31)
        puts = pd.DataFrame({
            "strike": [280.0, 285.0, 290.0, 295.0], "bid": [1.1, 1.6, 2.3, 3.2], "ask": [1.2, 1.7, 2.4, 3.3],
            "volume": [500] * 4, "openInterest": [1500, 1700, 1900, 2100], "impliedVolatility": [0.25] * 4,
        })
        calls = pd.DataFrame({"openInterest": [4000]})

        class FakeTicker:
            options = (expiration.isoformat(),)
            fast_info = {"last_price": 305.0}

            def history(self, **kwargs):
                return intraday if kwargs["interval"] == "1m" else daily

            def option_chain(self, requested_expiration: str):
                self.requested_expiration = requested_expiration
                return SimpleNamespace(puts=puts, calls=calls)

        result = analyze_symbol("AAPL", provider=YahooFinanceDataProvider(ticker_factory=lambda _: FakeTicker()))
        self.assertEqual(result.market.last_price, 305.0)
        self.assertEqual(len(result.options.contracts), 4)
        self.assertEqual(len(result.recommendations), 3)
        self.assertLess(result.options.contracts[0].delta, 0)

    def test_massive_provider_parses_authenticated_rest_shapes(self) -> None:
        today = date.today()
        expiration = today + timedelta(days=31)
        aggregates = []
        for index in range(220):
            close = 270 + index * 0.16
            timestamp = int((datetime.now(timezone.utc) - timedelta(days=219 - index)).timestamp() * 1000)
            aggregates.append({"t": timestamp, "o": close - 1, "h": close + 2, "l": close - 2, "c": close, "v": 1_000_000 + index})

        def transport(path: str, params: dict[str, str]) -> dict:
            if "/aggs/ticker/" in path:
                return {"status": "OK", "results": aggregates}
            if "/last/trade/" in path:
                return {"status": "OK", "results": {"T": "AAPL", "p": 305.0, "t": int(datetime.now(timezone.utc).timestamp() * 1_000_000_000)}}
            if "/snapshot/options/" in path:
                contract_type = params["contract_type"]
                results = []
                for strike in (280, 285, 290, 295):
                    results.append({
                        "details": {"contract_type": contract_type, "expiration_date": expiration.isoformat(), "strike_price": strike, "ticker": f"O:AAPL-{contract_type}-{strike}"},
                        "last_quote": {"bid": 2.1, "ask": 2.3}, "day": {"volume": 500}, "open_interest": 1800,
                        "implied_volatility": 0.25, "greeks": {"delta": -0.2 if contract_type == "put" else 0.8, "gamma": 0.01, "theta": -0.05, "vega": 0.2},
                    })
                return {"status": "OK", "results": results}
            raise AssertionError(path)

        result = analyze_symbol("AAPL", provider=MassiveDataProvider(api_key="test", transport=transport))
        self.assertEqual(result.market.last_price, 305.0)
        self.assertEqual(len(result.options.contracts), 4)
        self.assertEqual(len(result.recommendations), 3)
        self.assertEqual(result.options.contracts[0].delta, -0.2)


if __name__ == "__main__":
    unittest.main()
