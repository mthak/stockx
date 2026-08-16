from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

from ..config import SUPPORTED_SYMBOLS
from ..models import MarketSnapshot, OptionsContract, OptionsSnapshot, PriceBar


_FIXTURES = {
    "AAPL": (226.40, 0.18, 68.0, 1.08, 12),
    "QQQ": (584.70, 0.16, 61.0, 0.94, None),
    "NVDA": (181.20, 0.29, 79.0, 1.22, 28),
    "MSFT": (523.80, 0.17, 55.0, 0.88, 19),
    "SPY": (643.20, 0.14, 48.0, 1.01, None),
}


class MockDataProvider:
    """Stable demo data; never reaches the network."""

    def get_market_snapshot(self, symbol: str) -> MarketSnapshot:
        symbol = symbol.upper()
        if symbol not in SUPPORTED_SYMBOLS:
            raise ValueError(f"Unsupported symbol: {symbol}")
        spot, _, _, _, earnings = _FIXTURES[symbol]
        seed = sum(ord(char) for char in symbol)
        now = datetime(2026, 8, 14, 20, 0, tzinfo=timezone.utc)
        history: list[PriceBar] = []
        for index in range(220):
            progress = index / 219
            trend = spot * (0.82 + 0.18 * progress)
            cycle = math.sin((index + seed) / 8.5) * spot * 0.012
            close = trend + cycle
            opening = close * (1 + math.sin(index + seed) * 0.0015)
            daily_range = spot * (0.008 + abs(math.cos(index / 11)) * 0.004)
            history.append(
                PriceBar(
                    timestamp=now - timedelta(days=219 - index),
                    open=round(opening, 2),
                    high=round(max(opening, close) + daily_range / 2, 2),
                    low=round(min(opening, close) - daily_range / 2, 2),
                    close=round(close, 2),
                    volume=int(32_000_000 * (0.75 + ((index + seed) % 13) / 20)),
                )
            )
        last = history[-1]
        history[-1] = PriceBar(last.timestamp, last.open, max(last.high, spot), min(last.low, spot), spot, last.volume)
        recent = history[-20:]
        vwap = sum(bar.close * bar.volume for bar in recent) / sum(bar.volume for bar in recent)
        return MarketSnapshot(symbol, now, spot, tuple(history), round(vwap, 2), earnings)

    def get_options_snapshot(self, symbol: str, spot: float) -> OptionsSnapshot:
        symbol = symbol.upper()
        _, base_iv, iv_rank, put_call_ratio, _ = _FIXTURES[symbol]
        today = date(2026, 8, 14)
        contracts: list[OptionsContract] = []
        for dte in (24, 31, 38):
            expiration = today + timedelta(days=dte)
            for strike_ratio in (0.92, 0.94, 0.96, 0.98):
                strike = round((spot * strike_ratio) / 5) * 5
                distance = max((spot - strike) / spot, 0.005)
                time_value = spot * base_iv * math.sqrt(dte / 365) * 0.12
                premium = max(0.35, time_value * max(0.28, 1 - distance * 8))
                spread = max(0.08, premium * 0.08)
                delta = -max(0.08, min(0.36, 0.34 - distance * 3.2))
                oi = int(450 + (1 - abs(strike_ratio - 0.96)) * 1700 + dte * 11)
                contracts.append(
                    OptionsContract(
                        expiration=expiration,
                        strike=float(strike),
                        bid=round(max(0.05, premium - spread / 2), 2),
                        ask=round(premium + spread / 2, 2),
                        volume=max(25, oi // 9),
                        open_interest=oi,
                        iv=round(base_iv + distance * 0.35, 3),
                        delta=round(delta, 2),
                        gamma=0.012,
                        theta=round(-premium / max(dte, 1), 3),
                        vega=round(spot * 0.0012, 3),
                    )
                )
        expected_move = spot * base_iv * math.sqrt(31 / 365)
        return OptionsSnapshot(iv_rank, min(99.0, iv_rank + 4), put_call_ratio, round(expected_move, 2), tuple(contracts))
