from __future__ import annotations

import math
from dataclasses import dataclass, replace

from .indicators import clamp
from .scanner_models import OptionSetupMetrics, ScannerCandidate, ScannerContract, StockScanMetrics


@dataclass(frozen=True)
class V2Evaluation:
    candidate: ScannerCandidate
    passed: bool


def expected_move(spot: float, implied_volatility: float, dte: int) -> float:
    """One-standard-deviation move implied by annualized IV."""
    if spot <= 0 or implied_volatility <= 0 or dte <= 0:
        return 0.0
    return spot * implied_volatility * math.sqrt(dte / 365)


def _rating(score: float) -> str:
    if score >= 82:
        return "EXCELLENT"
    if score >= 72:
        return "GOOD"
    if score >= 62:
        return "ACCEPTABLE"
    if score >= 50:
        return "WATCH"
    return "AVOID"


def _trend(metrics: StockScanMetrics) -> float:
    layers = sum((metrics.price >= metrics.ema20, metrics.ema20 >= metrics.ema50, metrics.ema50 >= metrics.ema200)) / 3
    relative = clamp((metrics.relative_strength_20d + 0.03) / 0.13)
    return 0.65 * layers + 0.35 * relative


def _liquidity(contract: ScannerContract, max_spread: float, target_oi: int, target_volume: int) -> float:
    spread = clamp(1 - contract.spread_ratio / max_spread)
    interest = clamp(contract.open_interest / target_oi)
    volume = clamp(contract.volume / target_volume)
    return 0.50 * spread + 0.35 * interest + 0.15 * volume


def _long_call_catalyst_score(earnings_in_days: int | None, dte: int) -> float:
    if earnings_in_days is None:
        return 0.50
    if 0 <= earnings_in_days <= dte:
        return 0.25
    if dte < earnings_in_days <= dte + 14:
        return 1.00
    return 0.35


def evaluate_v2_candidate(
    strategy: str,
    metrics: StockScanMetrics,
    contract: ScannerContract,
    *,
    iv_rank: float | None,
    iv_percentile: float | None,
    iv_history_samples: int,
    earnings_in_days: int | None,
    setup: OptionSetupMetrics | None = None,
    verify_contract_liquidity: bool = True,
) -> V2Evaluation:
    """Apply v2 hard gates before scoring a candidate.

    `verify_contract_liquidity=False` exists only for historical aggregate research,
    where OPRA daily bars do not contain bid/ask quotes or open interest. The
    resulting candidate is visibly marked as proxy-verified, never live-eligible.
    """
    if strategy not in {"put_sell", "long_call"}:
        raise ValueError(f"Unsupported scanner strategy: {strategy}")

    failures: list[str] = []
    warnings: list[str] = []
    quality: list[str] = []
    rationale: list[str] = []
    rv = metrics.realized_volatility
    iv_to_realized = contract.iv / rv if rv > 0 else 0.0
    move = expected_move(metrics.price, contract.iv, contract.dte)
    lower_bound = metrics.price - move
    atr_dollars = max(metrics.price * metrics.atr_percent, 0.01)

    if earnings_in_days is None:
        warnings.append("Earnings date unavailable; event gate requires manual verification.")
        quality.append("event_calendar_unverified")

    if verify_contract_liquidity:
        quality.append("contract_liquidity_verified")
    else:
        quality.append("contract_liquidity_proxy_only")
        warnings.append("Historical aggregate data cannot verify bid/ask spread or open interest.")

    if iv_history_samples < 20:
        quality.append("iv_percentile_unverified")
        warnings.append("Fewer than 20 point-in-time IV observations; IV percentile is advisory only.")
    else:
        quality.append("iv_percentile_verified")

    trend = _trend(metrics)
    event_fraction = 0.5 if earnings_in_days is None else 1.0

    if strategy == "put_sell":
        if earnings_in_days is not None and 0 <= earnings_in_days <= contract.dte:
            failures.append("earnings_before_expiration")
        if not 25 <= contract.dte <= 45:
            failures.append("dte_outside_25_45")
        if not -0.20 <= contract.delta <= -0.10:
            failures.append("delta_outside_minus_0.20_minus_0.10")
        if iv_to_realized < 1.15 and (iv_rank is None or iv_rank < 50):
            failures.append("volatility_premium_below_gate")
        if iv_history_samples >= 20 and iv_percentile is not None and iv_percentile < 60:
            failures.append("iv_percentile_below_60")
        # Permit a quarter-ATR tolerance because listed strikes are discrete.
        if contract.strike > lower_bound + 0.25 * atr_dollars:
            failures.append("strike_above_expected_move_boundary")
        if verify_contract_liquidity:
            if contract.spread_ratio >= 0.05:
                failures.append("bid_ask_spread_not_below_5_percent")
            if contract.open_interest <= 1000:
                failures.append("open_interest_not_above_1000")

        vrp = clamp((iv_to_realized - 1.15) / 0.85)
        safety = clamp((lower_bound + 0.25 * atr_dollars - contract.strike) / (1.5 * atr_dollars) + 0.35)
        liquidity = _liquidity(contract, 0.05, 3000, 750) if verify_contract_liquidity else clamp(contract.volume / 1500)
        gap_factor = clamp(1 - metrics.gap_percent / 0.08)
        components = {
            "variance_risk_premium": round(30 * vrp, 2),
            "expected_move_safety": round(30 * safety, 2),
            "trend_market_regime": round(20 * trend, 2),
            "options_liquidity": round(10 * liquidity, 2),
            "event_gap_risk": round(10 * event_fraction * gap_factor, 2),
        }
        rationale.extend((
            f"IV is {iv_to_realized:.2f}x 20-day realized volatility.",
            f"Strike ${contract.strike:.2f} versus one-sigma lower boundary ${lower_bound:.2f}.",
            f"Delta {contract.delta:.2f}, {contract.dte} DTE; ROC is a tie-breaker, not a primary score.",
        ))
    else:
        if earnings_in_days is not None and 0 <= earnings_in_days <= 7:
            failures.append("immediate_earnings_gap_risk")
        elif earnings_in_days is not None and 0 <= earnings_in_days <= contract.dte:
            warnings.append("Contract spans earnings; verify binary gap and post-event IV-crush risk.")
            quality.append("earnings_event_inside_contract")
        if not 60 <= contract.dte <= 120:
            failures.append("dte_outside_60_120")
        if not 0.55 <= contract.delta <= 0.70:
            failures.append("delta_outside_0.55_0.70")
        if iv_to_realized > 1.10 and (iv_rank is None or iv_rank > 30):
            failures.append("iv_to_realized_above_1.10")
        if iv_history_samples >= 20 and iv_percentile is not None and iv_percentile > 40:
            failures.append("iv_percentile_above_40")
        if setup is None:
            failures.append("consolidation_breakout_setup_unavailable")
        else:
            if not 2 <= setup.consolidation_sessions <= 5:
                failures.append("consolidation_not_2_to_5_sessions")
            if setup.consolidation_range_atr > 3.0:
                failures.append("consolidation_range_too_wide")
            if not setup.breakout:
                failures.append("breakout_not_confirmed")
            if setup.relative_volume < 1.20:
                failures.append("relative_volume_below_1.20")
        if verify_contract_liquidity:
            if contract.spread_ratio >= 0.02:
                failures.append("bid_ask_spread_not_below_2_percent")
            if contract.open_interest <= 1000:
                failures.append("open_interest_not_above_1000")
            if contract.volume < 100:
                failures.append("contract_volume_below_100")

        breakout_fraction = 0.0
        if setup is not None:
            compression = clamp(1 - setup.consolidation_range_atr / 3.0)
            breakout_fraction = 0.45 * clamp(setup.relative_volume / 2.0) + 0.30 * compression + 0.25 * clamp(setup.breakout_percent / 0.04)
        iv_value = clamp((1.10 - iv_to_realized) / 0.45)
        if iv_percentile is not None and iv_history_samples >= 20:
            iv_value = 0.65 * iv_value + 0.35 * clamp((40 - iv_percentile) / 40)
        delta_fit = clamp(1 - abs(contract.delta - 0.625) / 0.075)
        dte_fit = clamp(1 - abs(contract.dte - 75) / 45)
        contract_efficiency = 0.65 * delta_fit + 0.35 * dte_fit
        catalyst = _long_call_catalyst_score(earnings_in_days, contract.dte)
        liquidity = _liquidity(contract, 0.02, 3000, 1000) if verify_contract_liquidity else clamp(contract.volume / 2000)
        components = {
            "breakout_volume": round(30 * breakout_fraction, 2),
            "relative_strength_trend": round(20 * trend, 2),
            "iv_value": round(20 * iv_value, 2),
            "contract_efficiency": round(15 * contract_efficiency, 2),
            "catalyst_runway": round(10 * catalyst, 2),
            "options_liquidity": round(5 * liquidity, 2),
        }
        rationale.extend((
            f"IV is {iv_to_realized:.2f}x 20-day realized volatility.",
            f"Call delta {contract.delta:.2f} with {contract.dte} DTE.",
            "Entry requires a completed 2-5 session consolidation and volume-confirmed breakout.",
        ))

    score = round(sum(components.values()), 2)
    candidate = ScannerCandidate(
        rank=0,
        strategy=strategy,
        metrics=metrics,
        contract=contract,
        score=score,
        rating=_rating(score),
        iv_rank=iv_rank,
        iv_percentile=iv_percentile,
        iv_history_samples=iv_history_samples,
        iv_to_realized=round(iv_to_realized, 3),
        earnings_in_days=earnings_in_days,
        components=components,
        rationale=tuple(rationale),
        warnings=tuple(warnings),
        strategy_version="v2",
        gates_passed=not failures,
        gate_failures=tuple(failures),
        data_quality=tuple(quality),
        expected_move=round(move, 4),
        expected_lower_bound=round(lower_bound, 4),
        setup=setup,
    )
    return V2Evaluation(candidate=candidate, passed=not failures)


def rank_v2_candidates(candidates: list[ScannerCandidate], limit: int) -> tuple[ScannerCandidate, ...]:
    eligible = [candidate for candidate in candidates if candidate.gates_passed]
    ordered = sorted(
        eligible,
        key=lambda candidate: (
            candidate.score,
            candidate.contract.return_on_cash or 0,
            candidate.contract.open_interest,
        ),
        reverse=True,
    )[:limit]
    return tuple(replace(candidate, rank=index + 1) for index, candidate in enumerate(ordered))
