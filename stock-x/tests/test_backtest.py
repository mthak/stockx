import unittest
from datetime import date

import pandas as pd

from stock_options.backtest import HistoricalOptionsBacktester, _fixed_sleeve_portfolio


class BacktestTests(unittest.TestCase):
    def test_fixed_sleeves_bound_drawdown_and_stop_at_bankruptcy(self):
        cohorts = [
            (date(2024, 1, 2), date(2024, 1, 12), -1.0),
            (date(2024, 1, 3), date(2024, 1, 13), -1.0),
            (date(2024, 1, 15), date(2024, 1, 25), 5.0),
        ]
        equity, drawdown, _ = _fixed_sleeve_portfolio(cohorts)
        self.assertEqual(equity, 0.0)
        self.assertEqual(drawdown, -1.0)

    @staticmethod
    def _download(symbols, **kwargs):
        dates = pd.bdate_range("2022-01-03", "2025-03-31")
        columns = []
        values = {}
        for symbol_index, symbol in enumerate(symbols):
            base = 80 + symbol_index * 5
            closes = [base + index * 0.07 + ((index + symbol_index) % 11) * 0.5 for index in range(len(dates))]
            for field in ("Open", "High", "Low", "Close", "Volume"):
                columns.append((symbol, field))
                if field == "Open":
                    values[(symbol, field)] = [value * 0.998 for value in closes]
                elif field == "High":
                    values[(symbol, field)] = [value * 1.01 for value in closes]
                elif field == "Low":
                    values[(symbol, field)] = [value * 0.99 for value in closes]
                elif field == "Volume":
                    values[(symbol, field)] = [2_000_000] * len(dates)
                else:
                    values[(symbol, field)] = closes
        return pd.DataFrame(values, index=dates, columns=pd.MultiIndex.from_tuples(columns))

    @staticmethod
    def _universe(_selection):
        return {f"S{index}": ("sp500",) for index in range(12)}

    def _run(self, strategy):
        tester = HistoricalOptionsBacktester(download=self._download, universe_loader=self._universe, risk_free_rate=0.04)
        return tester.run(
            strategy,
            start=date(2024, 1, 2),
            end=date(2025, 1, 31),
            top_movers=10,
            top_candidates=5,
            rebalance_sessions=20,
        )

    def test_put_backtest_uses_next_session_and_synthetic_puts(self):
        result = self._run("put_sell")
        self.assertGreater(result.trade_count, 0)
        self.assertTrue(all(trade.entry_date > trade.signal_date for trade in result.trades))
        self.assertTrue(all(trade.strike < trade.entry_spot * 1.1 for trade in result.trades))
        self.assertIn("synthetic_options", result.source)
        self.assertGreater(result.volatility_multiplier, 0)

    def test_call_backtest_is_top_ranked_and_loss_is_bounded_to_debit(self):
        result = self._run("long_call")
        self.assertGreater(result.trade_count, 0)
        self.assertTrue(all(trade.return_percent >= -100.01 for trade in result.trades))
        self.assertEqual(result.top_candidates, 5)

    def test_managed_exit_records_profit_stop_or_time_reason(self):
        tester = HistoricalOptionsBacktester(download=self._download, universe_loader=self._universe, risk_free_rate=0.04)
        result = tester.run("long_call", start=date(2024, 1, 2), end=date(2025, 1, 31), top_movers=10, top_candidates=5, rebalance_sessions=20, exit_policy="managed")
        self.assertEqual(result.exit_policy, "managed")
        self.assertTrue(all(trade.exit_reason in {"profit_target", "stop_loss", "time_exit"} for trade in result.trades))
        self.assertTrue(all(trade.days_held < result.target_dte for trade in result.trades))

    def test_short_term_covered_call_models_buy_write_return(self):
        tester = HistoricalOptionsBacktester(download=self._download, universe_loader=self._universe, risk_free_rate=0.04)
        result = tester.run(
            "covered_call", start=date(2024, 1, 2), end=date(2025, 1, 31),
            top_movers=10, top_candidates=5, rebalance_sessions=10,
            version="short_term", horizon="biweekly", exit_policy="expiry",
        )
        self.assertEqual(result.strategy_version, "short_term")
        self.assertEqual(result.horizon, "biweekly")
        self.assertEqual(result.target_dte, 14)
        self.assertGreater(result.trade_count, 0)
        self.assertTrue(all(trade.strategy == "covered_call" for trade in result.trades))

    def test_v3_covered_call_uses_horizon_and_distinct_strategy_version(self):
        tester = HistoricalOptionsBacktester(download=self._download, universe_loader=self._universe, risk_free_rate=0.04)
        result = tester.run(
            "covered_call", start=date(2024, 1, 2), end=date(2025, 1, 31),
            top_movers=10, top_candidates=5, rebalance_sessions=10,
            version="v3", horizon="biweekly", exit_policy="expiry",
        )

        self.assertEqual(result.strategy_version, "v3")
        self.assertEqual(result.horizon, "biweekly")
        self.assertEqual(result.target_dte, 14)
        self.assertGreater(result.trade_count, 0)

    def test_short_term_monthly_long_call_uses_horizon_and_managed_risk_rules(self):
        tester = HistoricalOptionsBacktester(download=self._download, universe_loader=self._universe, risk_free_rate=0.04)
        result = tester.run(
            "long_call", start=date(2024, 1, 2), end=date(2025, 1, 31),
            top_movers=10, top_candidates=5, rebalance_sessions=20,
            version="short_term", horizon="monthly", exit_policy="managed",
        )
        self.assertEqual(result.target_dte, 35)
        self.assertGreater(result.trade_count, 0)
        self.assertTrue(all(trade.strategy == "long_call" for trade in result.trades))
        self.assertTrue(all(trade.exit_reason in {"profit_target", "stop_loss", "time_exit"} for trade in result.trades))

    def test_short_term_income_strategy_rejects_call_only_horizon(self):
        tester = HistoricalOptionsBacktester(download=self._download, universe_loader=self._universe, risk_free_rate=0.04)
        with self.assertRaisesRegex(ValueError, "put_sell horizon"):
            tester.run(
                "put_sell", start=date(2024, 1, 2), end=date(2025, 1, 31),
                version="short_term", horizon="monthly",
            )


if __name__ == "__main__":
    unittest.main()
