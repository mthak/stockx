import unittest
from datetime import date

from stock_options.historical_options import HistoricalOptionBar, HistoricalOptionContract
from stock_options.massive_reprice import MassiveHistoricalRepricer


class FakeHistoricalSource:
    def contracts(self, *args, **kwargs):
        return (HistoricalOptionContract("O:TEST", "TEST", "call", 100, date(2024, 3, 1)),)

    def daily_bars(self, contract, start, end):
        return (
            HistoricalOptionBar(date(2024, 1, 3), 5, 5.5, 4.8, 5.1, 1000),
            HistoricalOptionBar(date(2024, 1, 15), 5.2, 8.5, 5, 8, 1200),
            HistoricalOptionBar(date(2024, 3, 1), 12, 13, 11, 12.5, 1500),
        )

    def underlying_daily_bars(self, symbol, start, end, **kwargs):
        return (HistoricalOptionBar(date(2024, 1, 3), 105, 106, 104, 105, 10000),)


class FakeV2PutSource:
    def contracts(self, *args, **kwargs):
        return (HistoricalOptionContract("O:V2PUT", "TEST", "put", 90, date(2024, 2, 7)),)

    def daily_bars(self, contract, start, end):
        return (
            HistoricalOptionBar(date(2024, 1, 3), 1.5, 1.6, 1.4, 1.5, 2000),
            HistoricalOptionBar(date(2024, 1, 8), 2.4, 2.8, 2.2, 2.5, 1800),
            HistoricalOptionBar(date(2024, 1, 10), 3.0, 3.4, 2.9, 3.2, 2200),
            HistoricalOptionBar(date(2024, 2, 7), 0.1, 0.2, 0.05, 0.1, 1000),
        )

    def underlying_daily_bars(self, symbol, start, end, **kwargs):
        return (
            HistoricalOptionBar(date(2024, 1, 2), 100, 110, 90, 100, 9000),
            HistoricalOptionBar(date(2024, 1, 3), 100, 110, 90, 100, 10000),
            HistoricalOptionBar(date(2024, 1, 8), 92, 93, 90, 90.5, 12000),
        )


class FakeCoveredCallSource:
    def contracts(self, *args, **kwargs):
        return (HistoricalOptionContract("O:COVERED", "TEST", "call", 110, date(2024, 2, 2)),)

    def daily_bars(self, contract, start, end):
        return (
            HistoricalOptionBar(date(2024, 1, 3), 1.2, 1.3, 1.1, 1.2, 2000),
            HistoricalOptionBar(date(2024, 2, 2), 0.1, 0.2, 0.05, 0.1, 1000),
        )

    def underlying_daily_bars(self, symbol, start, end, **kwargs):
        return (
            HistoricalOptionBar(date(2024, 1, 2), 99, 101, 98, 100, 9000),
            HistoricalOptionBar(date(2024, 1, 3), 100, 101, 99, 100, 10000),
            HistoricalOptionBar(date(2024, 2, 2), 105, 106, 104, 105, 12000),
        )

class MassiveRepriceTests(unittest.TestCase):
    def test_reprices_actual_bar_and_managed_profit_target(self):
        payload = {
            "strategy": "long_call", "rebalance_sessions": 5, "target_dte": 60,
            "trades": [{"strategy": "long_call", "symbol": "TEST", "signal_date": "2024-01-02", "entry_date": "2024-01-03", "exit_date": "2024-03-04", "strike": 100, "entry_spot": 105}],
        }
        result = MassiveHistoricalRepricer(FakeHistoricalSource()).reprice(payload, "managed")
        self.assertEqual(result.repriced_trades, 1)
        self.assertEqual(result.trades[0].option_ticker, "O:TEST")
        self.assertEqual(result.trades[0].exit_reason, "profit_target")
        self.assertGreater(result.trades[0].return_percent, 0)

    def test_v2_put_uses_structural_exit_without_premium_stop(self):
        payload = {
            "strategy": "put_sell", "strategy_version": "v2", "rebalance_sessions": 5,
            "target_dte": 35, "volatility_multiplier": 1.15,
            "trades": [{
                "strategy": "put_sell", "symbol": "TEST", "signal_date": "2024-01-02",
                "entry_date": "2024-01-03", "exit_date": "2024-01-08",
                "expiration_date": "2024-02-07", "strike": 90, "entry_spot": 100,
                "structural_support": 91, "implied_volatility": 0.20,
            }],
        }
        result = MassiveHistoricalRepricer(FakeV2PutSource()).reprice(payload, "managed")
        self.assertEqual(result.repriced_trades, 1)
        self.assertEqual(result.trades[0].exit_reason, "structural_break")
        self.assertEqual(result.trades[0].exit_date, date(2024, 1, 8))

    def test_v3_covered_call_uses_stock_and_short_option_pnl(self):
        payload = {
            "strategy": "covered_call", "strategy_version": "v3", "horizon": "monthly",
            "rebalance_sessions": 5, "target_dte": 35, "volatility_multiplier": 1.15,
            "trades": [{
                "strategy": "covered_call", "symbol": "TEST", "signal_date": "2024-01-02",
                "entry_date": "2024-01-03", "exit_date": "2024-02-02",
                "expiration_date": "2024-02-02", "strike": 110, "entry_spot": 100,
                "implied_volatility": 0.25,
            }],
        }
        result = MassiveHistoricalRepricer(FakeCoveredCallSource()).reprice(payload, "expiry")
        self.assertEqual(result.repriced_trades, 1, result.warnings)
        trade = result.trades[0]
        self.assertEqual(trade.entry_spot, 100)
        self.assertEqual(trade.exit_spot, 105)
        self.assertAlmostEqual(trade.entry_price, 1.17)
        self.assertAlmostEqual(trade.exit_price, 0.1025)
        self.assertAlmostEqual(trade.return_percent, 6.0545, places=3)


if __name__ == "__main__":
    unittest.main()
