from __future__ import annotations

from dataclasses import replace

from .indicators import clamp
from .scanner_models import ScannerCandidate, ScannerContract, StockScanMetrics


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


def _trend_fraction(metrics: StockScanMetrics) -> float:
    layers = sum((metrics.price >= metrics.ema20, metrics.ema20 >= metrics.ema50, metrics.ema50 >= metrics.ema200)) / 3
    relative = clamp((metrics.relative_strength_20d + 0.04) / 0.14)
    return 0.65 * layers + 0.35 * relative


def _liquidity_fraction(contract: ScannerContract) -> float:
    spread = clamp(1 - contract.spread_ratio / 0.18)
    interest = clamp(contract.open_interest / 2500)
    volume = clamp(contract.volume / 500)
    return 0.5 * spread + 0.35 * interest + 0.15 * volume


def score_scanner_candidate(
    strategy: str,
    metrics: StockScanMetrics,
    contract: ScannerContract,
    *,
    iv_rank: float | None,
    iv_percentile: float | None,
    iv_history_samples: int,
    earnings_in_days: int | None,
) -> ScannerCandidate:
    iv_to_realized = contract.iv / metrics.realized_volatility if metrics.realized_volatility > 0 else 0
    warnings: list[str] = []
    rationale: list[str] = []
    if earnings_in_days is None:
        warnings.append("Earnings date unavailable; verify before trading.")
    elif earnings_in_days <= contract.dte + 3:
        warnings.append("Earnings occur before or near expiration.")
    if metrics.gap_percent > 0.07:
        warnings.append("Opening gap exceeded 7%; reversal risk is elevated.")
    if metrics.rsi > 72:
        warnings.append("RSI is overextended above 72.")

    trend = _trend_fraction(metrics)
    liquidity = _liquidity_fraction(contract)
    event_fraction = 0.25 if earnings_in_days is not None and earnings_in_days <= contract.dte + 3 else 0.65 if earnings_in_days is None else 1.0

    if strategy == "put_sell":
        trend_score = 20 * trend
        rank_fraction = clamp((iv_rank or 0) / 60) if iv_rank is not None else 0
        premium_fraction = 0.6 * clamp((iv_to_realized - 0.9) / 0.7) + 0.4 * rank_fraction
        support_distance = (metrics.price - metrics.support) / metrics.price
        strike_below_support = clamp((metrics.support - contract.strike) / max(metrics.atr_percent * metrics.price, 0.01) + 0.5)
        rsi_quality = clamp(1 - abs(metrics.rsi - 56) / 25)
        entry_fraction = 0.35 * clamp(support_distance / 0.06) + 0.4 * strike_below_support + 0.25 * rsi_quality
        momentum_fraction = clamp(1 - max(0, metrics.daily_change - 0.055) / 0.06) * clamp((metrics.return_5d + 0.02) / 0.12)
        components = {
            "trend_relative_strength": round(trend_score, 2),
            "premium_richness": round(25 * premium_fraction, 2),
            "support_entry": round(20 * entry_fraction, 2),
            "options_liquidity": round(15 * liquidity, 2),
            "momentum_quality": round(10 * momentum_fraction, 2),
            "event_gap_risk": round(10 * event_fraction * (0.35 if metrics.gap_percent > 0.07 else 1), 2),
        }
        rationale.extend((
            f"{metrics.daily_change:.1%} daily gain with {metrics.relative_strength_20d:.1%} 20-day relative strength.",
            f"Put strike ${contract.strike:.2f} versus modeled support ${metrics.support:.2f}.",
            f"Current IV is {iv_to_realized:.2f}x 20-day realized volatility.",
        ))
    elif strategy == "long_call":
        trend_score = 25 * trend
        support_distance = (metrics.price - metrics.support) / metrics.price
        extension_penalty = clamp(1 - max(0, metrics.daily_change - 0.045) / 0.07)
        entry_fraction = 0.45 * clamp(1 - abs(metrics.rsi - 60) / 26) + 0.25 * clamp(support_distance / 0.07) + 0.30 * extension_penalty
        rank_value = 1 - clamp((iv_rank or 50) / 100) if iv_rank is not None else 0.5
        iv_value = 0.65 * clamp((1.45 - iv_to_realized) / 0.65) + 0.35 * rank_value
        delta_fit = clamp(1 - abs(contract.delta - 0.625) / 0.20)
        dte_fit = clamp(1 - abs(contract.dte - 60) / 40)
        contract_fit = 0.65 * delta_fit + 0.35 * dte_fit
        components = {
            "trend_relative_strength": round(trend_score, 2),
            "entry_quality": round(20 * entry_fraction, 2),
            "iv_value": round(20 * iv_value, 2),
            "options_liquidity": round(15 * liquidity, 2),
            "contract_fit": round(15 * contract_fit, 2),
            "event_gap_risk": round(5 * event_fraction * (0.35 if metrics.gap_percent > 0.07 else 1), 2),
        }
        rationale.extend((
            f"{metrics.return_20d:.1%} 20-day return and {metrics.relative_strength_20d:.1%} relative strength.",
            f"Call delta {contract.delta:.2f} with {contract.dte} DTE.",
            f"Current IV is {iv_to_realized:.2f}x 20-day realized volatility.",
        ))
    else:
        raise ValueError(f"Unsupported scanner strategy: {strategy}")

    score = round(sum(components.values()), 2)
    return ScannerCandidate(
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
    )


def rank_scanner_candidates(candidates: list[ScannerCandidate], limit: int) -> tuple[ScannerCandidate, ...]:
    ordered = sorted(candidates, key=lambda candidate: (candidate.score, candidate.contract.open_interest), reverse=True)[:limit]
    return tuple(replace(candidate, rank=index + 1) for index, candidate in enumerate(ordered))
