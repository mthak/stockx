import unittest
from datetime import date, timedelta

from stock_options.scanner_models import OptionSetupMetrics, ScannerContract, StockScanMetrics
from stock_options.v2_scoring import evaluate_v2_candidate, expected_move


class V2ScoringTests(unittest.TestCase):
    def setUp(self) -> None:
        self.metrics = StockScanMetrics(
            symbol="TEST", universes=("sp500",), price=100.0, daily_change=0.03,
            return_5d=0.05, return_20d=0.10, relative_strength_20d=0.06,
            rsi=62, ema20=97, ema50=92, ema200=80, support=91,
            resistance=101, atr_percent=0.025, realized_volatility=0.20,
            average_dollar_volume=250_000_000, gap_percent=0.01,
        )

    @staticmethod
    def _contract(**overrides):
        values = dict(
            expiration=date.today() + timedelta(days=35), strike=90.0, bid=1.00,
            ask=1.04, premium=1.02, delta=-0.15, iv=0.30, open_interest=1800,
            volume=400, spread_ratio=0.0392, dte=35, breakeven=88.98,
            return_on_cash=1.13,
        )
        values.update(overrides)
        return ScannerContract(**values)

    def test_expected_move_is_one_standard_deviation_formula(self):
        self.assertAlmostEqual(expected_move(100, 0.30, 35), 9.290, places=3)

    def test_put_passes_v2_gates_and_weights_total_100(self):
        result = evaluate_v2_candidate(
            "put_sell", self.metrics, self._contract(), iv_rank=70, iv_percentile=75,
            iv_history_samples=30, earnings_in_days=60,
        )
        self.assertTrue(result.passed, result.candidate.gate_failures)
        self.assertEqual(sum((30, 30, 20, 10, 10)), 100)
        self.assertEqual(set(result.candidate.components), {
            "variance_risk_premium", "expected_move_safety", "trend_market_regime",
            "options_liquidity", "event_gap_risk",
        })

    def test_put_rejects_liquidity_event_and_expected_move_failures(self):
        contract = self._contract(strike=96, spread_ratio=0.08, open_interest=500)
        result = evaluate_v2_candidate(
            "put_sell", self.metrics, contract, iv_rank=70, iv_percentile=75,
            iv_history_samples=30, earnings_in_days=20,
        )
        self.assertFalse(result.passed)
        self.assertIn("strike_above_expected_move_boundary", result.candidate.gate_failures)
        self.assertIn("earnings_before_expiration", result.candidate.gate_failures)
        self.assertIn("bid_ask_spread_not_below_5_percent", result.candidate.gate_failures)

    def test_call_requires_cheap_iv_and_confirmed_breakout(self):
        contract = self._contract(
            expiration=date.today() + timedelta(days=75), strike=98, bid=8.00, ask=8.12,
            premium=8.12, delta=0.625, iv=0.20, open_interest=2200, volume=600,
            spread_ratio=0.0149, dte=75, breakeven=106.12, return_on_cash=None,
        )
        setup = OptionSetupMetrics(
            consolidation_sessions=3, consolidation_range_atr=1.8, breakout=True,
            breakout_percent=0.025, relative_volume=1.6,
        )
        result = evaluate_v2_candidate(
            "long_call", self.metrics, contract, iv_rank=20, iv_percentile=25,
            iv_history_samples=30, earnings_in_days=50, setup=setup,
        )
        self.assertTrue(result.passed, result.candidate.gate_failures)
        failed = evaluate_v2_candidate(
            "long_call", self.metrics, contract, iv_rank=20, iv_percentile=25,
            iv_history_samples=30, earnings_in_days=50,
            setup=OptionSetupMetrics(3, 1.8, False, 0, 0.9),
        )
        self.assertFalse(failed.passed)
        self.assertIn("breakout_not_confirmed", failed.candidate.gate_failures)

    def test_aggregate_research_is_marked_proxy_not_live_verified(self):
        result = evaluate_v2_candidate(
            "put_sell", self.metrics, self._contract(open_interest=0, spread_ratio=0),
            iv_rank=None, iv_percentile=None, iv_history_samples=0,
            earnings_in_days=None, verify_contract_liquidity=False,
        )
        self.assertTrue(result.passed)
        self.assertIn("contract_liquidity_proxy_only", result.candidate.data_quality)
        self.assertIn("iv_percentile_unverified", result.candidate.data_quality)


if __name__ == "__main__":
    unittest.main()
