from __future__ import annotations

from dataclasses import replace

from .indicators import clamp
from .scanner_models import ScannerCandidate, ScannerContract, StockScanMetrics
from .v2_scoring import V2Evaluation, expected_move


HORIZONS = {
    "weekly": (5, 9, 7),
    "biweekly": (10, 18, 14),
}

# Directional calls need more time than income contracts with the same label.
# Keep this map separate so extending calls cannot silently change wheel rules.
LONG_CALL_HORIZONS = {
    "weekly": (7, 14, 10),
    "biweekly": (14, 25, 21),
    "monthly": (25, 45, 35),
    "long_term": (60, 90, 75),
}

LONG_CALL_TIME_EXITS = {
    "weekly": 2,
    "biweekly": 5,
    "monthly": 10,
    "long_term": 21,
}


def _long_call_catalyst_score(earnings_in_days: int | None, dte: int) -> float:
    """Prefer pre-event IV runway without treating a binary event as free alpha."""
    if earnings_in_days is None:
        return 0.50
    if 0 <= earnings_in_days <= dte:
        return 0.25
    if dte < earnings_in_days <= dte + 14:
        return 1.00
    return 0.35


def horizon_spec(strategy: str, horizon: str) -> tuple[int, int, int]:
    definitions = LONG_CALL_HORIZONS if strategy == "long_call" else HORIZONS
    try:
        return definitions[horizon]
    except KeyError as error:
        supported = ", ".join(definitions)
        raise ValueError(f"Unsupported {strategy} horizon: {horizon}; choose {supported}") from error


def _evaluate_long_call_candidate(
    horizon: str,
    metrics: StockScanMetrics,
    contract: ScannerContract,
    *,
    iv_rank: float | None,
    iv_percentile: float | None,
    iv_history_samples: int,
    earnings_in_days: int | None,
) -> V2Evaluation:
    minimum_dte, maximum_dte, target_dte = horizon_spec("long_call", horizon)
    failures: list[str] = []
    warnings: list[str] = []
    quality = [f"{horizon}_contract", "contract_liquidity_verified"]
    iv_to_realized = contract.iv / metrics.realized_volatility if metrics.realized_volatility > 0 else 0

    if not minimum_dte <= contract.dte <= maximum_dte:
        failures.append(f"dte_outside_{minimum_dte}_{maximum_dte}")
    if contract.spread_ratio >= 0.02:
        failures.append("bid_ask_spread_not_below_2_percent")
    if contract.open_interest <= 1000:
        failures.append("open_interest_not_above_1000")
    if contract.volume < 100:
        failures.append("contract_volume_below_100")
    if not 0.55 <= contract.delta <= 0.70:
        failures.append("delta_outside_0.55_0.70")
    # Either point-in-time IV rank or the IV/RV proxy may establish cheap vol.
    if iv_to_realized > 1.10 and (iv_rank is None or iv_rank > 30):
        failures.append("cheap_volatility_gate_failed")
    if iv_history_samples >= 20 and iv_percentile is not None and iv_percentile > 40:
        failures.append("iv_percentile_above_40")
    if metrics.price < metrics.ema20:
        failures.append("underlying_below_ema20")
    if metrics.ema20 < metrics.ema50:
        failures.append("ema20_below_ema50")
    if metrics.relative_strength_20d <= 0:
        failures.append("relative_strength_not_positive")
    if not 50 <= metrics.rsi <= 78:
        failures.append("rsi_outside_50_78")
    if metrics.return_5d <= 0 or metrics.daily_change <= 0:
        failures.append("momentum_not_positive")
    if earnings_in_days is not None and 0 <= earnings_in_days <= 2:
        failures.append("immediate_earnings_gap_risk")
    elif earnings_in_days is not None and 0 <= earnings_in_days <= contract.dte:
        warnings.append("Contract spans earnings; verify binary gap and post-event IV-crush risk.")
        quality.append("earnings_event_inside_contract")

    if earnings_in_days is None:
        warnings.append("Earnings date unavailable; catalyst runway requires manual verification.")
        quality.append("event_calendar_unverified")
    if iv_history_samples < 20:
        warnings.append("IV rank/percentile has fewer than 20 point-in-time samples.")
        quality.append("iv_history_unverified")

    layers = sum((metrics.price >= metrics.ema20, metrics.ema20 >= metrics.ema50, metrics.ema50 >= metrics.ema200)) / 3
    momentum = 0.35 * clamp(metrics.daily_change / 0.06) + 0.35 * clamp(metrics.return_5d / 0.12) + 0.30 * layers
    relative = 0.60 * clamp(metrics.relative_strength_20d / 0.12) + 0.40 * clamp((metrics.rsi - 50) / 22)
    iv_value = clamp((1.10 - iv_to_realized) / 0.45)
    if iv_rank is not None and iv_history_samples >= 20:
        iv_value = 0.65 * iv_value + 0.35 * clamp((30 - iv_rank) / 30)
    delta_fit = clamp(1 - abs(contract.delta - 0.625) / 0.075)
    dte_fit = clamp(1 - abs(contract.dte - target_dte) / max(target_dte - minimum_dte, maximum_dte - target_dte, 1))
    spread_fit = clamp(1 - contract.spread_ratio / 0.02)
    contract_efficiency = 0.45 * delta_fit + 0.35 * dte_fit + 0.20 * spread_fit
    catalyst = _long_call_catalyst_score(earnings_in_days, contract.dte)
    components = {
        "momentum_velocity": round(35 * momentum, 2),
        "catalyst_runway": round(20 * catalyst, 2),
        "relative_strength_trend": round(20 * relative, 2),
        "iv_value": round(15 * iv_value, 2),
        "contract_efficiency": round(10 * contract_efficiency, 2),
    }
    score = round(sum(components.values()), 2)
    rating = "EXCELLENT" if score >= 82 else "GOOD" if score >= 72 else "ACCEPTABLE" if score >= 62 else "WATCH" if score >= 50 else "AVOID"
    move = expected_move(metrics.price, contract.iv, contract.dte)
    candidate = ScannerCandidate(
        rank=0, strategy="long_call", metrics=metrics, contract=contract, score=score,
        rating=rating, iv_rank=iv_rank, iv_percentile=iv_percentile,
        iv_history_samples=iv_history_samples, iv_to_realized=round(iv_to_realized, 3),
        earnings_in_days=earnings_in_days, components=components,
        rationale=(
            f"{horizon.replace('_', ' ').title()} long call at {contract.dte} DTE and {contract.delta:.2f} delta.",
            f"IV is {iv_to_realized:.2f}x trailing realized volatility.",
            "Momentum, relative strength, cheap volatility, and contract efficiency passed the directional-call matrix.",
        ),
        warnings=tuple(warnings), strategy_version=f"short_term_{horizon}",
        gates_passed=not failures, gate_failures=tuple(failures), data_quality=tuple(quality),
        expected_move=round(move, 4), expected_lower_bound=round(metrics.price - move, 4),
    )
    return V2Evaluation(candidate, not failures)


def evaluate_short_term_candidate(
    strategy: str,
    horizon: str,
    metrics: StockScanMetrics,
    contract: ScannerContract,
    *,
    iv_rank: float | None,
    iv_percentile: float | None,
    iv_history_samples: int,
    earnings_in_days: int | None,
) -> V2Evaluation:
    if strategy not in {"put_sell", "covered_call", "long_call"}:
        raise ValueError(f"Unsupported short-term strategy: {strategy}")
    if strategy == "long_call":
        return _evaluate_long_call_candidate(
            horizon, metrics, contract, iv_rank=iv_rank, iv_percentile=iv_percentile,
            iv_history_samples=iv_history_samples, earnings_in_days=earnings_in_days,
        )
    if horizon not in HORIZONS:
        raise ValueError(f"Unsupported short-term income horizon: {horizon}")

    minimum_dte, maximum_dte, target_dte = HORIZONS[horizon]
    failures: list[str] = []
    warnings: list[str] = []
    quality = [f"{horizon}_contract", "contract_liquidity_verified"]
    iv_to_realized = contract.iv / metrics.realized_volatility if metrics.realized_volatility > 0 else 0
    move = expected_move(metrics.price, contract.iv, contract.dte)
    lower, upper = metrics.price - move, metrics.price + move
    atr = max(metrics.price * metrics.atr_percent, 0.01)

    if not minimum_dte <= contract.dte <= maximum_dte:
        failures.append(f"dte_outside_{minimum_dte}_{maximum_dte}")
    if contract.spread_ratio >= 0.05:
        failures.append("bid_ask_spread_not_below_5_percent")
    if contract.open_interest <= 1000:
        failures.append("open_interest_not_above_1000")
    if contract.volume < 50:
        failures.append("contract_volume_below_50")
    if iv_to_realized < 1.10 and (iv_rank is None or iv_rank < 50):
        failures.append("volatility_premium_below_gate")
    if earnings_in_days is None:
        warnings.append("Earnings date unavailable; verify before opening a short-dated position.")
        quality.append("event_calendar_unverified")
    elif 0 <= earnings_in_days <= contract.dte + 1:
        failures.append("earnings_inside_trade_window")
    if iv_history_samples < 20:
        warnings.append("IV rank/percentile has fewer than 20 point-in-time samples.")
        quality.append("iv_history_unverified")

    spread_fraction = clamp(1 - contract.spread_ratio / 0.05)
    liquidity = 0.5 * spread_fraction + 0.35 * clamp(contract.open_interest / 3000) + 0.15 * clamp(contract.volume / 750)
    volatility = clamp((iv_to_realized - 1.10) / 0.90)
    event = 0.5 if earnings_in_days is None else 1.0
    gap = clamp(1 - metrics.gap_percent / 0.06)
    layers = sum((metrics.price >= metrics.ema20, metrics.ema20 >= metrics.ema50, metrics.ema50 >= metrics.ema200)) / 3

    if strategy == "put_sell":
        if not -0.25 <= contract.delta <= -0.15:
            failures.append("delta_outside_minus_0.25_minus_0.15")
        if contract.strike > lower + 0.50 * atr:
            failures.append("strike_above_short_term_expected_boundary")
        safety = clamp((lower + 0.5 * atr - contract.strike) / (1.5 * atr) + 0.4)
        trend = 0.7 * layers + 0.3 * clamp((metrics.relative_strength_20d + 0.03) / 0.12)
        rationale = (
            f"{horizon.title()} cash-secured put at {contract.dte} DTE and {contract.delta:.2f} delta.",
            f"Strike ${contract.strike:.2f} versus lower expected boundary ${lower:.2f}.",
            f"IV is {iv_to_realized:.2f}x trailing realized volatility.",
        )
    else:
        if not 0.15 <= contract.delta <= 0.30:
            failures.append("delta_outside_0.15_0.30")
        if contract.strike < upper - 0.50 * atr:
            failures.append("strike_below_short_term_expected_boundary")
        if metrics.price < metrics.ema50:
            failures.append("underlying_below_ema50")
        safety = clamp((contract.strike - (upper - 0.5 * atr)) / (1.5 * atr) + 0.4)
        # Covered calls prefer a positive but not runaway trend.
        extension = clamp(1 - max(0, metrics.daily_change - 0.05) / 0.07)
        trend = 0.55 * layers + 0.25 * extension + 0.20 * clamp((metrics.relative_strength_20d + 0.02) / 0.10)
        warnings.append("Covered-call candidate requires ownership of 100 shares per contract.")
        warnings.append("Verify the ex-dividend date and early-assignment risk before opening the short call.")
        quality.append("share_ownership_required")
        quality.append("dividend_calendar_unverified")
        rationale = (
            f"{horizon.title()} covered call at {contract.dte} DTE and {contract.delta:.2f} delta.",
            f"Strike ${contract.strike:.2f} versus upper expected boundary ${upper:.2f}.",
            f"IV is {iv_to_realized:.2f}x trailing realized volatility.",
        )

    yield_fraction = clamp((contract.return_on_cash or 0) / (1.5 if horizon == "weekly" else 2.5))
    components = {
        "volatility_premium": round(25 * volatility, 2),
        "expected_move_safety": round(25 * safety, 2),
        "options_liquidity": round(20 * liquidity, 2),
        "trend_regime": round(15 * trend, 2),
        "event_gap_risk": round(10 * event * gap, 2),
        "income_yield": round(5 * yield_fraction, 2),
    }
    score = round(sum(components.values()), 2)
    rating = "EXCELLENT" if score >= 82 else "GOOD" if score >= 72 else "ACCEPTABLE" if score >= 62 else "WATCH" if score >= 50 else "AVOID"
    candidate = ScannerCandidate(
        rank=0, strategy=strategy, metrics=metrics, contract=contract, score=score,
        rating=rating, iv_rank=iv_rank, iv_percentile=iv_percentile,
        iv_history_samples=iv_history_samples, iv_to_realized=round(iv_to_realized, 3),
        earnings_in_days=earnings_in_days, components=components, rationale=rationale,
        warnings=tuple(warnings), strategy_version=f"short_term_{horizon}",
        gates_passed=not failures, gate_failures=tuple(failures), data_quality=tuple(quality),
        expected_move=round(move, 4), expected_lower_bound=round(lower, 4),
    )
    return V2Evaluation(candidate, not failures)


def rank_short_term_candidates(candidates: list[ScannerCandidate], limit: int) -> tuple[ScannerCandidate, ...]:
    ordered = sorted(
        (candidate for candidate in candidates if candidate.gates_passed),
        key=lambda candidate: (candidate.score, candidate.contract.return_on_cash or 0, candidate.contract.open_interest),
        reverse=True,
    )[:limit]
    return tuple(replace(candidate, rank=index + 1) for index, candidate in enumerate(ordered))
