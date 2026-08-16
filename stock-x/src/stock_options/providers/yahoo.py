from __future__ import annotations

import math
import os
from datetime import date, datetime, timezone
from statistics import median
from typing import Any, Callable

from ..config import CANDIDATE_DTE, SUPPORTED_SYMBOLS
from ..models import MarketSnapshot, OptionsContract, OptionsSnapshot, PriceBar

TickerFactory = Callable[[str], Any]


def _normal_cdf(value: float) -> float:
    return 0.5 * (1 + math.erf(value / math.sqrt(2)))


def _normal_pdf(value: float) -> float:
    return math.exp(-0.5 * value * value) / math.sqrt(2 * math.pi)


def _put_greeks(spot: float, strike: float, years: float, iv: float, risk_free_rate: float) -> tuple[float, float, float, float]:
    if min(spot, strike, years, iv) <= 0:
        return 0.0, 0.0, 0.0, 0.0
    root_time = math.sqrt(years)
    d1 = (math.log(spot / strike) + (risk_free_rate + 0.5 * iv * iv) * years) / (iv * root_time)
    d2 = d1 - iv * root_time
    delta = _normal_cdf(d1) - 1
    gamma = _normal_pdf(d1) / (spot * iv * root_time)
    annual_theta = -(spot * _normal_pdf(d1) * iv) / (2 * root_time) + risk_free_rate * strike * math.exp(-risk_free_rate * years) * _normal_cdf(-d2)
    theta = annual_theta / 365
    vega = spot * _normal_pdf(d1) * root_time / 100
    return delta, gamma, theta, vega


class YahooFinanceDataProvider:
    """Near-real-time Yahoo Finance data through the community yfinance client."""

    def __init__(self, ticker_factory: TickerFactory | None = None, risk_free_rate: float | None = None) -> None:
        if ticker_factory is None:
            import yfinance as yf

            ticker_factory = yf.Ticker
        self.ticker_factory = ticker_factory
        self.risk_free_rate = risk_free_rate if risk_free_rate is not None else float(os.getenv("RISK_FREE_RATE", "0.045"))
        self._tickers: dict[str, Any] = {}

    def _ticker(self, symbol: str) -> Any:
        symbol = symbol.upper()
        if symbol not in SUPPORTED_SYMBOLS:
            raise ValueError(f"Unsupported symbol: {symbol}")
        return self._tickers.setdefault(symbol, self.ticker_factory(symbol))

    @staticmethod
    def _value(row: Any, name: str, default: float = 0) -> float:
        value = getattr(row, name, default)
        try:
            if value is None or math.isnan(float(value)):
                return default
            return float(value)
        except (TypeError, ValueError):
            return default

    def get_market_snapshot(self, symbol: str) -> MarketSnapshot:
        symbol = symbol.upper()
        ticker = self._ticker(symbol)
        daily = ticker.history(period="1y", interval="1d", auto_adjust=False, actions=False, repair=False, raise_errors=True)
        intraday = ticker.history(period="1d", interval="1m", prepost=True, auto_adjust=False, actions=False, raise_errors=True)
        if daily is None or daily.empty or len(daily) < 200:
            raise RuntimeError(f"Yahoo Finance returned insufficient daily history for {symbol}")
        bars: list[PriceBar] = []
        for timestamp, row in daily.iterrows():
            close = float(row["Close"])
            if not math.isfinite(close):
                continue
            python_timestamp = timestamp.to_pydatetime() if hasattr(timestamp, "to_pydatetime") else timestamp
            if python_timestamp.tzinfo is None:
                python_timestamp = python_timestamp.replace(tzinfo=timezone.utc)
            bars.append(PriceBar(
                timestamp=python_timestamp.astimezone(timezone.utc), open=float(row["Open"]), high=float(row["High"]), low=float(row["Low"]), close=close, volume=int(row.get("Volume", 0) or 0),
            ))
        if not bars:
            raise RuntimeError(f"Yahoo Finance returned no valid daily bars for {symbol}")
        if intraday is not None and not intraday.empty and intraday["Close"].dropna().size:
            last_price = float(intraday["Close"].dropna().iloc[-1])
            raw_timestamp = intraday["Close"].dropna().index[-1]
            timestamp = raw_timestamp.to_pydatetime() if hasattr(raw_timestamp, "to_pydatetime") else raw_timestamp
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            timestamp = timestamp.astimezone(timezone.utc)
        else:
            fast_info = ticker.fast_info
            last_price = float(fast_info.get("last_price") or fast_info.get("lastPrice") or bars[-1].close)
            timestamp = datetime.now(timezone.utc)
        recent = bars[-20:]
        volume_sum = sum(bar.volume for bar in recent)
        vwap = sum(bar.close * bar.volume for bar in recent) / volume_sum if volume_sum else bars[-1].close
        return MarketSnapshot(symbol, timestamp, round(last_price, 4), tuple(bars), round(vwap, 2), None)

    def get_options_snapshot(self, symbol: str, spot: float) -> OptionsSnapshot:
        ticker = self._ticker(symbol)
        today = date.today()
        eligible = [date.fromisoformat(value) for value in ticker.options if CANDIDATE_DTE[0] <= (date.fromisoformat(value) - today).days <= CANDIDATE_DTE[1]]
        contracts: list[OptionsContract] = []
        put_oi = 0
        call_oi = 0
        atm_ivs: list[float] = []
        for expiration in eligible[:4]:
            chain = ticker.option_chain(expiration.isoformat())
            call_oi += int(chain.calls.get("openInterest", 0).fillna(0).sum()) if "openInterest" in chain.calls else 0
            years = max((expiration - today).days / 365, 1 / 365)
            for row in chain.puts.itertuples(index=False):
                strike = self._value(row, "strike")
                iv = self._value(row, "impliedVolatility")
                open_interest = int(self._value(row, "openInterest"))
                put_oi += open_interest
                if strike <= 0:
                    continue
                if abs(strike - spot) / spot <= 0.03 and iv > 0:
                    atm_ivs.append(iv)
                delta, gamma, theta, vega = _put_greeks(spot, strike, years, iv, self.risk_free_rate)
                contracts.append(OptionsContract(
                    expiration=expiration, strike=strike, bid=self._value(row, "bid"), ask=self._value(row, "ask"),
                    volume=int(self._value(row, "volume")), open_interest=open_interest, iv=iv,
                    delta=round(delta, 4), gamma=round(gamma, 6), theta=round(theta, 4), vega=round(vega, 4),
                ))
        if not contracts:
            raise RuntimeError(f"Yahoo Finance returned no eligible puts for {symbol} in the {CANDIDATE_DTE[0]}-{CANDIDATE_DTE[1]} DTE window")
        positive_ivs = [contract.iv for contract in contracts if contract.iv > 0]
        if not positive_ivs:
            raise RuntimeError(f"Yahoo Finance returned no implied-volatility values for {symbol}")
        atm_iv = median(atm_ivs) if atm_ivs else median(positive_ivs)
        expected_move = spot * atm_iv * math.sqrt(31 / 365)
        return OptionsSnapshot(None, None, round(put_oi / call_oi, 3) if call_oi else 1.0, round(expected_move, 2), tuple(contracts), round(atm_iv, 6))
