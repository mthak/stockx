import unittest
from dataclasses import replace
from datetime import date, timedelta

from stock_options.scanner_models import ScannerContract, StockScanMetrics
from stock_options.short_term_scoring import evaluate_short_term_candidate


class ShortTermScoringTests(unittest.TestCase):
    def setUp(self):
        self.metrics = StockScanMetrics(
            symbol="TEST", universes=("sp500",), price=100, daily_change=0.025,
            return_5d=0.04, return_20d=0.08, relative_strength_20d=0.04,
            rsi=60, ema20=98, ema50=94, ema200=82, support=93, resistance=104,
            atr_percent=0.025, realized_volatility=0.25,
            average_dollar_volume=200_000_000, gap_percent=0.01,
        )

    @staticmethod
    def contract(**overrides):
        values = dict(
            expiration=date.today() + timedelta(days=7), strike=94, bid=0.95,
            ask=0.99, premium=0.97, delta=-0.20, iv=0.40, open_interest=1800,
            volume=300, spread_ratio=0.0412, dte=7, breakeven=93.03,
            return_on_cash=1.032,
        )
        values.update(overrides)
        return ScannerContract(**values)

    def test_weekly_put_passes_income_and_expected_move_gates(self):
        result = evaluate_short_term_candidate(
            "put_sell", "weekly", self.metrics, self.contract(), iv_rank=65,
            iv_percentile=70, iv_history_samples=30, earnings_in_days=30,
        )
        self.assertTrue(result.passed, result.candidate.gate_failures)
        self.assertEqual(result.candidate.strategy_version, "short_term_weekly")
        self.assertEqual(sum((25, 25, 20, 15, 10, 5)), 100)

    def test_biweekly_covered_call_requires_shares_and_otm_safety(self):
        contract = self.contract(
            expiration=date.today() + timedelta(days=14), strike=108, bid=1.45,
            ask=1.50, premium=1.475, delta=0.22, dte=14, breakeven=98.525,
            return_on_cash=1.475, spread_ratio=0.0339,
        )
        result = evaluate_short_term_candidate(
            "covered_call", "biweekly", self.metrics, contract, iv_rank=65,
            iv_percentile=70, iv_history_samples=30, earnings_in_days=30,
        )
        self.assertTrue(result.passed, result.candidate.gate_failures)
        self.assertIn("share_ownership_required", result.candidate.data_quality)
        self.assertEqual(set(result.candidate.components), {
            "volatility_premium_iv_rank", "strike_expected_move_atr_safety",
            "delta_assignment_fit", "rsi_bollinger_timing",
            "liquidity_spread_oi_volume", "dte_fit",
            "theta_gamma_efficiency", "income_yield",
        })
        self.assertEqual(sum((20, 20, 15, 15, 15, 5, 5, 5)), 100)

    def test_covered_call_timing_indicators_change_recommendation_score(self):
        contract = self.contract(
            expiration=date.today() + timedelta(days=14), strike=108, bid=1.45,
            ask=1.50, premium=1.475, delta=0.225, dte=14, breakeven=98.525,
            return_on_cash=1.475, spread_ratio=0.0339, gamma=0.01, theta=-0.04,
        )
        cool = replace(self.metrics, rsi=50, bollinger_position=0.20)
        hot = replace(self.metrics, rsi=70, bollinger_position=1.00)
        cool_result = evaluate_short_term_candidate(
            "covered_call", "biweekly", cool, contract, iv_rank=65,
            iv_percentile=70, iv_history_samples=30, earnings_in_days=30,
        )
        hot_result = evaluate_short_term_candidate(
            "covered_call", "biweekly", hot, contract, iv_rank=65,
            iv_percentile=70, iv_history_samples=30, earnings_in_days=30,
        )
        self.assertGreater(hot_result.candidate.score, cool_result.candidate.score)
        self.assertGreater(
            hot_result.candidate.components["rsi_bollinger_timing"],
            cool_result.candidate.components["rsi_bollinger_timing"],
        )

    def test_short_term_rejects_earnings_and_wide_spread(self):
        result = evaluate_short_term_candidate(
            "put_sell", "weekly", self.metrics,
            self.contract(spread_ratio=0.08), iv_rank=65, iv_percentile=70,
            iv_history_samples=30, earnings_in_days=5,
        )
        self.assertFalse(result.passed)
        self.assertIn("earnings_inside_trade_window", result.candidate.gate_failures)
        self.assertIn("bid_ask_spread_not_below_5_percent", result.candidate.gate_failures)

    def test_monthly_long_call_passes_momentum_and_cheap_volatility_gates(self):
        contract = self.contract(
            expiration=date.today() + timedelta(days=35), strike=99, bid=5.00,
            ask=5.08, premium=5.08, delta=0.625, iv=0.26,
            open_interest=2500, volume=500, spread_ratio=0.0159, dte=35,
            breakeven=104.08, return_on_cash=None,
        )
        result = evaluate_short_term_candidate(
            "long_call", "monthly", self.metrics, contract, iv_rank=25,
            iv_percentile=30, iv_history_samples=30, earnings_in_days=20,
        )
        self.assertTrue(result.passed, result.candidate.gate_failures)
        self.assertEqual(result.candidate.strategy_version, "short_term_monthly")
        self.assertEqual(sum(result.candidate.components.values()) <= 100, True)
        self.assertIn("earnings_event_inside_contract", result.candidate.data_quality)

    def test_long_call_prefers_catalyst_after_expiration_to_crossing_event(self):
        contract = self.contract(
            expiration=date.today() + timedelta(days=35), strike=99, bid=5.00,
            ask=5.08, premium=5.08, delta=0.625, iv=0.26,
            open_interest=2500, volume=500, spread_ratio=0.0159, dte=35,
            breakeven=104.08, return_on_cash=None,
        )
        through_event = evaluate_short_term_candidate(
            "long_call", "monthly", self.metrics, contract, iv_rank=25,
            iv_percentile=30, iv_history_samples=30, earnings_in_days=20,
        )
        pre_event = evaluate_short_term_candidate(
            "long_call", "monthly", self.metrics, contract, iv_rank=25,
            iv_percentile=30, iv_history_samples=30, earnings_in_days=42,
        )
        self.assertGreater(pre_event.candidate.components["catalyst_runway"], through_event.candidate.components["catalyst_runway"])

    def test_weekly_long_call_rejects_expensive_or_illiquid_contract(self):
        contract = self.contract(
            expiration=date.today() + timedelta(days=10), strike=99, bid=2.50,
            ask=2.70, premium=2.70, delta=0.625, iv=0.40,
            open_interest=900, volume=80, spread_ratio=0.0769, dte=10,
            breakeven=101.70, return_on_cash=None,
        )
        result = evaluate_short_term_candidate(
            "long_call", "weekly", self.metrics, contract, iv_rank=55,
            iv_percentile=60, iv_history_samples=30, earnings_in_days=20,
        )
        self.assertFalse(result.passed)
        self.assertIn("cheap_volatility_gate_failed", result.candidate.gate_failures)
        self.assertIn("bid_ask_spread_not_below_2_percent", result.candidate.gate_failures)

    def test_covered_call_marks_dividend_assignment_check(self):
        contract = self.contract(
            expiration=date.today() + timedelta(days=14), strike=108, bid=1.45,
            ask=1.50, premium=1.475, delta=0.22, dte=14, breakeven=98.525,
            return_on_cash=1.475, spread_ratio=0.0339,
        )
        result = evaluate_short_term_candidate(
            "covered_call", "biweekly", self.metrics, contract, iv_rank=65,
            iv_percentile=70, iv_history_samples=30, earnings_in_days=30,
        )
        self.assertIn("dividend_calendar_unverified", result.candidate.data_quality)

    def test_monthly_covered_call_profile_is_supported(self):
        contract = self.contract(
            expiration=date.today() + timedelta(days=35), strike=115, bid=1.45,
            ask=1.50, premium=1.475, delta=0.22, dte=35, breakeven=98.525,
            return_on_cash=1.475, spread_ratio=0.0339,
        )
        result = evaluate_short_term_candidate(
            "covered_call", "monthly", self.metrics, contract, iv_rank=45,
            iv_percentile=60, iv_history_samples=30, earnings_in_days=60,
        )
        self.assertTrue(result.passed, result.candidate.gate_failures)

    def test_covered_call_blocks_dividend_early_assignment_setup(self):
        contract = self.contract(
            expiration=date.today() + timedelta(days=7), strike=100.5, bid=0.25,
            ask=0.30, premium=0.275, delta=0.22, dte=7, breakeven=99.725,
            return_on_cash=0.275, spread_ratio=0.04,
        )
        result = evaluate_short_term_candidate(
            "covered_call", "weekly", self.metrics, contract, iv_rank=45,
            iv_percentile=60, iv_history_samples=30, earnings_in_days=30,
            ex_dividend_in_days=3, dividend_amount=0.50,
        )
        self.assertIn("early_assignment_dividend_risk", result.candidate.gate_failures)


if __name__ == "__main__":
    unittest.main()
