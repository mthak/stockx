from __future__ import annotations

import math
import os
import sqlite3
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

from .models import OptionsSnapshot

IV_METHOD = "atm_30d_put_close_v1"


@dataclass(frozen=True)
class IVHistoryStats:
    rank: float | None
    percentile: float | None
    samples: int
    low: float | None
    high: float | None


def _normal_cdf(value: float) -> float:
    return 0.5 * (1 + math.erf(value / math.sqrt(2)))


def black_scholes_put(spot: float, strike: float, years: float, rate: float, volatility: float, dividend_yield: float = 0) -> float:
    if min(spot, strike, years, volatility) <= 0:
        return 0
    root_time = math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate - dividend_yield + 0.5 * volatility**2) * years) / (volatility * root_time)
    d2 = d1 - volatility * root_time
    return strike * math.exp(-rate * years) * _normal_cdf(-d2) - spot * math.exp(-dividend_yield * years) * _normal_cdf(-d1)


def implied_volatility_from_put(price: float, spot: float, strike: float, years: float, rate: float, dividend_yield: float = 0) -> float | None:
    if min(price, spot, strike, years) <= 0:
        return None
    discounted_spot = spot * math.exp(-dividend_yield * years)
    discounted_strike = strike * math.exp(-rate * years)
    lower_bound = max(0.0, discounted_strike - discounted_spot)
    upper_bound = discounted_strike
    if not lower_bound - 1e-6 <= price < upper_bound:
        return None
    low, high = 0.005, 5.0
    if black_scholes_put(spot, strike, years, rate, high, dividend_yield) < price:
        return None
    for _ in range(80):
        midpoint = (low + high) / 2
        estimate = black_scholes_put(spot, strike, years, rate, midpoint, dividend_yield)
        if estimate < price:
            low = midpoint
        else:
            high = midpoint
    result = (low + high) / 2
    return result if 0.01 <= result <= 5 else None


class IVHistoryStore:
    def __init__(self, path: str | Path | None = None) -> None:
        configured = path or os.getenv("IV_HISTORY_DB", "data/iv_history.sqlite3")
        self.path = Path(configured)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS iv_samples (
                    symbol TEXT NOT NULL,
                    sample_date TEXT NOT NULL,
                    iv REAL NOT NULL,
                    method TEXT NOT NULL,
                    source TEXT NOT NULL,
                    spot REAL,
                    strike REAL,
                    expiration TEXT,
                    option_ticker TEXT,
                    option_price REAL,
                    PRIMARY KEY (symbol, sample_date, method)
                )
                """
            )

    def record(
        self,
        symbol: str,
        sample_date: date,
        iv: float,
        *,
        source: str,
        method: str = IV_METHOD,
        spot: float | None = None,
        strike: float | None = None,
        expiration: date | None = None,
        option_ticker: str | None = None,
        option_price: float | None = None,
    ) -> None:
        if not math.isfinite(iv) or iv <= 0:
            raise ValueError("IV observation must be a positive finite number")
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO iv_samples
                    (symbol, sample_date, iv, method, source, spot, strike, expiration, option_ticker, option_price)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol, sample_date, method) DO UPDATE SET
                    iv=excluded.iv, source=excluded.source, spot=excluded.spot,
                    strike=excluded.strike, expiration=excluded.expiration,
                    option_ticker=excluded.option_ticker, option_price=excluded.option_price
                """,
                (
                    symbol.upper(), sample_date.isoformat(), iv, method, source, spot, strike,
                    expiration.isoformat() if expiration else None, option_ticker, option_price,
                ),
            )

    def has_observation(self, symbol: str, sample_date: date, *, method: str = IV_METHOD) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM iv_samples WHERE symbol = ? AND sample_date = ? AND method = ?",
                (symbol.upper(), sample_date.isoformat(), method),
            ).fetchone()
        return row is not None

    def stats(self, symbol: str, as_of: date, *, method: str = IV_METHOD, minimum_samples: int | None = None) -> IVHistoryStats:
        required = minimum_samples if minimum_samples is not None else int(os.getenv("IV_RANK_MIN_SAMPLES", "20"))
        start = as_of - timedelta(days=365)
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT iv FROM iv_samples
                WHERE symbol = ? AND method = ? AND sample_date BETWEEN ? AND ?
                ORDER BY sample_date
                """,
                (symbol.upper(), method, start.isoformat(), as_of.isoformat()),
            ).fetchall()
        values = [float(row["iv"]) for row in rows]
        if not values:
            return IVHistoryStats(None, None, 0, None, None)
        current, low, high = values[-1], min(values), max(values)
        if len(values) < required:
            return IVHistoryStats(None, None, len(values), low, high)
        rank = 50.0 if math.isclose(high, low) else 100 * (current - low) / (high - low)
        percentile = 100 * sum(value <= current for value in values) / len(values)
        return IVHistoryStats(round(rank, 2), round(percentile, 2), len(values), round(low, 6), round(high, 6))


def hydrate_iv_history(symbol: str, sample_date: date, options: OptionsSnapshot, store: IVHistoryStore | None = None) -> OptionsSnapshot:
    if options.iv_rank is not None or options.atm_iv is None:
        return options
    history = store or IVHistoryStore()
    history.record(symbol, sample_date, options.atm_iv, source="live_chain")
    stats = history.stats(symbol, sample_date)
    return replace(
        options,
        iv_rank=stats.rank,
        iv_percentile=stats.percentile,
        iv_history_samples=stats.samples,
        iv_history_low=stats.low,
        iv_history_high=stats.high,
    )
