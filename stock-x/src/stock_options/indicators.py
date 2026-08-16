from __future__ import annotations

import math
from statistics import fmean, pstdev

from .models import MarketSnapshot, TechnicalSnapshot


def ema(values: list[float], period: int) -> float:
    if not values:
        raise ValueError("EMA requires at least one value")
    multiplier = 2 / (period + 1)
    result = values[0]
    for value in values[1:]:
        result = value * multiplier + result * (1 - multiplier)
    return result


def rsi(values: list[float], period: int = 14) -> float:
    changes = [current - previous for previous, current in zip(values, values[1:])]
    recent = changes[-period:]
    gains = [max(change, 0) for change in recent]
    losses = [abs(min(change, 0)) for change in recent]
    average_gain = fmean(gains) if gains else 0
    average_loss = fmean(losses) if losses else 0
    if average_loss == 0:
        return 100.0
    relative_strength = average_gain / average_loss
    return 100 - (100 / (1 + relative_strength))


def build_technicals(market: MarketSnapshot) -> TechnicalSnapshot:
    bars = list(market.history)
    closes = [bar.close for bar in bars]
    volumes = [bar.volume for bar in bars]
    ema20 = ema(closes[-80:], 20)
    ema50 = ema(closes[-150:], 50)
    ema200 = ema(closes, 200)
    macd_series = [ema(closes[:index], 12) - ema(closes[:index], 26) for index in range(26, len(closes) + 1)]
    macd = macd_series[-1]
    macd_signal = ema(macd_series[-40:], 9)
    window = closes[-20:]
    middle = fmean(window)
    deviation = pstdev(window)
    true_ranges = []
    for previous, current in zip(bars[-15:-1], bars[-14:]):
        true_ranges.append(max(current.high - current.low, abs(current.high - previous.close), abs(current.low - previous.close)))
    atr = fmean(true_ranges)
    average_volume = fmean(volumes[-21:-1])
    support = min(bar.low for bar in bars[-20:])
    resistance = max(bar.high for bar in bars[-20:])
    return TechnicalSnapshot(
        ema20=round(ema20, 2),
        ema50=round(ema50, 2),
        ema200=round(ema200, 2),
        rsi=round(rsi(closes), 2),
        macd=round(macd, 3),
        macd_signal=round(macd_signal, 3),
        bollinger_upper=round(middle + 2 * deviation, 2),
        bollinger_middle=round(middle, 2),
        bollinger_lower=round(middle - 2 * deviation, 2),
        atr=round(atr, 2),
        relative_volume=round(volumes[-1] / average_volume, 2),
        support=round(support, 2),
        resistance=round(resistance, 2),
    )


def clamp(value: float, lower: float = 0, upper: float = 1) -> float:
    return max(lower, min(upper, value))


def finite(value: float) -> bool:
    return math.isfinite(value)

