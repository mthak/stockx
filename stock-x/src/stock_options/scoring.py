from __future__ import annotations

from .config import PUT_WEIGHTS, rating_for
from .indicators import clamp
from .models import MarketSnapshot, OptionsSnapshot, RiskWarning, SignalResult, StrategyScore, TechnicalSnapshot


def _signal(name: str, value: float, fraction: float, direction: str, explanation: str) -> SignalResult:
    maximum = PUT_WEIGHTS[name]
    return SignalResult(name, round(value, 3), round(clamp(fraction) * maximum, 2), maximum, direction, 0.9, explanation)


def calculate_put_signals(market: MarketSnapshot, technicals: TechnicalSnapshot, options: OptionsSnapshot) -> tuple[SignalResult, ...]:
    spot = market.last_price
    bullish_layers = sum((spot >= technicals.ema20, technicals.ema20 >= technicals.ema50, technicals.ema50 >= technicals.ema200))
    trend = _signal("trend", float(bullish_layers), bullish_layers / 3, "bullish" if bullish_layers >= 2 else "bearish", f"{bullish_layers}/3 bullish EMA relationships hold.")

    rsi_fraction = 1.0 if 38 <= technicals.rsi <= 62 else 0.65 if 30 <= technicals.rsi <= 70 else 0.25
    rsi_result = _signal("rsi", technicals.rsi, rsi_fraction, "neutral" if rsi_fraction == 1 else "extended", f"RSI is {technicals.rsi:.1f}; neutral momentum is preferred for put selling.")

    support_distance = (spot - technicals.support) / spot
    support_fraction = clamp(1 - abs(support_distance - 0.035) / 0.08)
    support = _signal("support", technicals.support, support_fraction, "supportive" if spot > technicals.support else "broken", f"Support at ${technicals.support:.2f} is {support_distance:.1%} below spot.")

    if options.iv_rank is None:
        iv_rank = _signal("iv_rank", 0, 0, "unavailable", f"IV history has {options.iv_history_samples}/20 required observations; a single chain is not treated as IV rank.")
    else:
        iv_rank = _signal("iv_rank", options.iv_rank, options.iv_rank / 75, "elevated" if options.iv_rank >= 50 else "low", f"IV rank is {options.iv_rank:.0f}; higher rank generally improves seller premium.")

    atr_pct = technicals.atr / spot
    expected_pct = options.expected_move / spot
    volatility_fraction = clamp(1 - max(0, atr_pct - 0.025) * 12 - max(0, expected_pct - 0.09) * 5)
    atr = _signal("atr_expected_move", atr_pct, volatility_fraction, "contained" if volatility_fraction >= 0.7 else "high", f"ATR is {atr_pct:.1%} of spot and the 31-day expected move is {expected_pct:.1%}.")

    band_width = max(technicals.bollinger_upper - technicals.bollinger_lower, 0.01)
    band_position = (spot - technicals.bollinger_lower) / band_width
    bollinger_fraction = 1.0 if 0.25 <= band_position <= 0.72 else 0.55 if 0.1 <= band_position <= 0.9 else 0.2
    bollinger = _signal("bollinger", band_position, bollinger_fraction, "balanced" if bollinger_fraction == 1 else "extended", f"Price is at {band_position:.0%} of the Bollinger range.")

    volume_fraction = clamp(1 - abs(technicals.relative_volume - 1.15) / 1.25)
    volume = _signal("relative_volume", technicals.relative_volume, volume_fraction, "confirming" if technicals.relative_volume >= 1 else "quiet", f"Relative volume is {technicals.relative_volume:.2f}x.")

    max_oi = max((contract.open_interest for contract in options.contracts), default=0)
    oi = _signal("put_open_interest", max_oi, max_oi / 2400, "supportive" if max_oi >= 1200 else "light", f"Peak eligible-chain put open interest is {max_oi:,} contracts.")

    macd_spread = technicals.macd - technicals.macd_signal
    macd = _signal("macd", macd_spread, 1.0 if macd_spread > 0 else 0.35, "positive" if macd_spread > 0 else "negative", f"MACD is {macd_spread:.3f} versus its signal line.")

    flow_fraction = clamp(1 - abs(options.put_call_ratio - 1.05) / 1.2)
    flow = _signal("options_flow", options.put_call_ratio, flow_fraction, "balanced" if 0.8 <= options.put_call_ratio <= 1.4 else "skewed", f"Mock put/call positioning ratio is {options.put_call_ratio:.2f}; unusual-flow integration is pending a live provider.")
    return trend, rsi_result, support, iv_rank, atr, bollinger, volume, oi, macd, flow


def risk_warnings(market: MarketSnapshot, technicals: TechnicalSnapshot, options: OptionsSnapshot) -> tuple[RiskWarning, ...]:
    warnings: list[RiskWarning] = []
    if market.earnings_in_days is not None and market.earnings_in_days <= 7:
        warnings.append(RiskWarning("EVENT_RISK", "high", f"Earnings are expected in {market.earnings_in_days} days."))
    last, previous = market.history[-1], market.history[-2]
    gap = abs(last.open - previous.close) / previous.close
    if gap > 0.04:
        warnings.append(RiskWarning("LARGE_GAP", "high", f"Latest opening gap was {gap:.1%}."))
    if technicals.atr / market.last_price > 0.045:
        warnings.append(RiskWarning("HIGH_REALIZED_VOL", "medium", "ATR exceeds 4.5% of spot."))
    liquid = [contract for contract in options.contracts if contract.open_interest >= 100 and contract.spread_ratio <= 0.2]
    if not liquid:
        warnings.append(RiskWarning("OPTIONS_LIQUIDITY", "high", "No option contracts pass initial liquidity checks."))
    if options.iv_rank is None:
        warnings.append(RiskWarning("IV_HISTORY_UNAVAILABLE", "medium", f"IV rank requires 20 observations; {options.iv_history_samples} are currently available."))
    return tuple(warnings)


def score_put_strategy(market: MarketSnapshot, technicals: TechnicalSnapshot, options: OptionsSnapshot) -> StrategyScore:
    components = calculate_put_signals(market, technicals, options)
    total = round(sum(component.score for component in components), 2)
    return StrategyScore("PUT_SELL", total, rating_for(total), components, risk_warnings(market, technicals, options))
