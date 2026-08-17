from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import math
import os
from statistics import median
from typing import Any

import pandas as pd

from .disk_cache import JsonDiskCache
from .providers.massive import MassiveDataProvider
from .scanner_models import ScannerContract, StockScanMetrics
from .scanner_yahoo import YahooDailyScanner, _option_greeks
from .short_term_scoring import horizon_spec


def _has_numeric_greeks(greeks: dict[str, Any]) -> bool:
    for name in ("delta", "gamma", "theta"):
        try:
            if not math.isfinite(float(greeks.get(name))):
                return False
        except (TypeError, ValueError):
            return False
    return True


class MassiveDailyScanner(YahooDailyScanner):
    """Massive-first daily scanner using stock and option REST snapshots."""

    def __init__(self, provider: MassiveDataProvider | None = None, quote_ticker_factory: Any | None = None, cache: JsonDiskCache | None = None, **kwargs: Any) -> None:
        self.provider = provider or MassiveDataProvider(rate_limit_retries=2)
        self.cache = cache or JsonDiskCache()
        self.stock_snapshot_ttl = float(os.getenv("MASSIVE_SCANNER_SNAPSHOT_TTL_SECONDS", "900"))
        self.history_ttl = float(os.getenv("MASSIVE_SCANNER_HISTORY_TTL_SECONDS", "21600"))
        self.option_ttl = float(os.getenv("MASSIVE_SCANNER_OPTION_TTL_SECONDS", "300"))
        self.quote_ttl = float(os.getenv("MASSIVE_SCANNER_QUOTE_TTL_SECONDS", "300"))
        if quote_ticker_factory is None:
            import yfinance as yf

            quote_ticker_factory = yf.Ticker
        self.quote_ticker_factory = quote_ticker_factory
        self._quote_cache: dict[tuple[str, str, str], dict[float, tuple[float, float, int]]] = {}
        self._option_rows_cache: dict[tuple[str, str, date, float], list[dict[str, Any]]] = {}
        self._used_yahoo_quotes = False
        self._used_stale_cache = False
        super().__init__(
            download=lambda *_args, **_kwargs: pd.DataFrame(),
            ticker_factory=lambda symbol: symbol,
            source_prefix="massive",
            **kwargs,
        )

    def scan(self, *args: Any, **kwargs: Any):
        self._used_yahoo_quotes = False
        self._used_stale_cache = False
        result = super().scan(*args, **kwargs)
        if self._used_stale_cache:
            result = replace(result, warnings=result.warnings + ("A provider request failed; the last cached Massive response was used.",))
        if self._used_yahoo_quotes:
            suffix = result.source.removeprefix("massive")
            return replace(result, source=f"massive_yahoo_quotes{suffix}")
        return result

    def _cached(self, namespace: str, key: Any, ttl: float, fetch: Any) -> Any:
        payload, state = self.cache.get_or_fetch(namespace, key, ttl, fetch)
        self._used_stale_cache = self._used_stale_cache or state == "stale"
        return payload

    def _fallback_quote(self, symbol: str, expiration: str, contract_type: str, strike: float) -> tuple[float, float, int] | None:
        key = (symbol, expiration, contract_type)
        if key not in self._quote_cache:
            def fetch_quotes() -> list[list[float | int]]:
                chain = self.quote_ticker_factory(symbol).option_chain(expiration)
                frame = chain.puts if contract_type == "put" else chain.calls
                return [
                    [self._number(getattr(row, "strike", 0)), self._number(getattr(row, "bid", 0)), self._number(getattr(row, "ask", 0)), int(self._number(getattr(row, "volume", 0)))]
                    for row in frame.itertuples(index=False)
                ]

            rows = self._cached("yahoo_option_quotes", key, self.quote_ttl, fetch_quotes)
            quotes: dict[float, tuple[float, float, int]] = {}
            for row_strike, bid, ask, volume in rows:
                if row_strike > 0 and bid > 0 and ask >= bid:
                    quotes[round(float(row_strike), 4)] = (float(bid), float(ask), int(volume))
            self._quote_cache[key] = quotes
        quote = self._quote_cache[key].get(round(strike, 4))
        if quote:
            self._used_yahoo_quotes = True
        return quote

    @staticmethod
    def _history_frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
        records = [
            {
                "timestamp": datetime.fromtimestamp(float(row["t"]) / 1000, tz=timezone.utc),
                "Open": float(row["o"]), "High": float(row["h"]),
                "Low": float(row["l"]), "Close": float(row["c"]),
                "Volume": float(row.get("v") or 0),
            }
            for row in rows
            if all(row.get(key) is not None for key in ("t", "o", "h", "l", "c"))
        ]
        if not records:
            return pd.DataFrame()
        return pd.DataFrame.from_records(records).set_index("timestamp").sort_index()

    def _daily_history(self, symbol: str, end: date) -> pd.DataFrame:
        start = end - timedelta(days=420)
        params = {"adjusted": "true", "sort": "asc", "limit": "50000"}
        rows = self._cached(
            "massive_stock_history", {"symbol": symbol, "start": start, "end": end, "params": params}, self.history_ttl,
            lambda: self.provider._all_results(
                f"/v2/aggs/ticker/{symbol}/range/1/day/{start.isoformat()}/{end.isoformat()}", params, max_pages=2,
            ),
        )
        return self._history_frame(rows)

    def _load_market_frames(
        self, memberships: dict[str, tuple[str, ...]], top_movers: int
    ) -> tuple[dict[str, pd.DataFrame], date, dict[str, float]]:
        payload = self._cached(
            "massive_stock_snapshot", {"endpoint": "full_us_stocks"}, self.stock_snapshot_ttl,
            lambda: self.provider.transport("/v2/snapshot/locale/us/markets/stocks/tickers", {}),
        )
        snapshots = payload.get("tickers") or []
        allowed = set(memberships)
        ranked: list[tuple[float, float, str]] = []
        latest_ms = 0
        for item in snapshots:
            symbol = str(item.get("ticker") or "")
            day = item.get("day") or {}
            price = self._number((item.get("lastTrade") or {}).get("p"), self._number(day.get("c")))
            volume = self._number(day.get("v"))
            change = self._number(item.get("todaysChangePerc")) / 100
            high = self._number(day.get("h"), price)
            proximity_to_high = price / high if high > 0 else 0
            if symbol in allowed and price >= 10 and price * volume >= 25_000_000 and change >= -0.02:
                ranked.append((change, proximity_to_high, symbol))
            latest_ms = max(latest_ms, int(self._number(day.get("t"), self._number(item.get("updated")) / 1_000_000)))
        if not ranked:
            raise RuntimeError("Massive full-market snapshot returned no eligible universe gainers")
        # Coarse snapshot-only pools keep the expensive history union bounded while
        # retaining controlled put setups and extended call setups, not only gainers.
        momentum = sorted(ranked, key=lambda value: (value[0], value[1]), reverse=True)[:top_movers]
        controlled = sorted(ranked, key=lambda value: (abs(value[0] - 0.01), -value[1]))[:top_movers]
        extended = sorted(ranked, key=lambda value: (value[0] + 0.02 * value[1]), reverse=True)[:top_movers]
        selected = list(dict.fromkeys(symbol for _change, _proximity, symbol in momentum + controlled + extended))
        end = datetime.fromtimestamp(latest_ms / 1000, tz=timezone.utc).date() if latest_ms else date.today()
        requested = list(dict.fromkeys(selected + ["SPY", "QQQ"]))
        frames = {symbol: self._daily_history(symbol, end) for symbol in requested}
        market_dates = [pd.Timestamp(frame.index[-1]).date() for frame in frames.values() if not frame.empty]
        market_date = max(market_dates) if market_dates else end
        benchmark_returns = {
            name: self._returns([float(value) for value in frames[symbol]["Close"].dropna()], 20)
            if symbol in frames and "Close" in frames[symbol] else 0
            for name, symbol in {"sp500": "SPY", "nasdaq100": "QQQ"}.items()
        }
        return {symbol: frames.get(symbol, pd.DataFrame()) for symbol in memberships}, market_date, benchmark_returns

    def _earnings_in_days(self, ticker: Any, today: date) -> int | None:
        symbol = str(ticker)
        try:
            return self._cached(
                "yahoo_earnings_calendar", {"symbol": symbol, "today": today}, self.history_ttl,
                lambda: YahooDailyScanner._earnings_in_days(self.quote_ticker_factory(symbol), today),
            )
        except Exception:
            return None

    def _dividend_info(self, ticker: Any, today: date, maximum_days: int = 50) -> tuple[int | None, float | None]:
        symbol = str(ticker)
        params = {
            "ticker": symbol,
            "ex_dividend_date.gte": today.isoformat(),
            "ex_dividend_date.lte": (today + timedelta(days=maximum_days)).isoformat(),
            "limit": "10", "sort": "ex_dividend_date.asc",
        }
        try:
            rows = self._cached(
                "massive_dividend_calendar", {"symbol": symbol, "params": params}, self.history_ttl,
                lambda: self.provider._all_results("/stocks/v1/dividends", params, max_pages=1),
            )
        except Exception:
            return None, None
        for item in rows:
            raw_date = item.get("ex_dividend_date")
            if raw_date:
                return (date.fromisoformat(str(raw_date)) - today).days, self._number(item.get("cash_amount")) or None
        return None, None

    def _contracts(self, ticker: Any, metrics: StockScanMetrics, strategy: str, today: date, *, version: str = "v1", horizon: str = "standard") -> tuple[list[ScannerContract], float | None]:
        if version in {"short_term", "v3"}:
            minimum, maximum, _target = horizon_spec(strategy, horizon)
        elif strategy == "put_sell":
            minimum, maximum = 25, 45
        elif version == "v2":
            minimum, maximum = 60, 120
        else:
            minimum, maximum = 45, 90
        symbol = str(ticker)
        contract_type = "put" if strategy == "put_sell" else "call"
        strike_low, strike_high = (metrics.price * 0.72, metrics.price) if strategy == "put_sell" else (metrics.price * 0.92, metrics.price * (1.25 if strategy == "covered_call" else 1.15))
        broad_minimum, broad_maximum = (5, 45) if contract_type == "put" else (5, 120)
        broad_strike_low = metrics.price * (0.72 if contract_type == "put" else 0.92)
        broad_strike_high = metrics.price * (1.0 if contract_type == "put" else 1.25)
        rows_key = (symbol, contract_type, today, round(metrics.price, 2))
        if rows_key not in self._option_rows_cache:
            params = {
                "contract_type": contract_type,
                "expiration_date.gte": (today + timedelta(days=broad_minimum)).isoformat(),
                "expiration_date.lte": (today + timedelta(days=broad_maximum)).isoformat(),
                "strike_price.gte": f"{broad_strike_low:.2f}", "strike_price.lte": f"{broad_strike_high:.2f}",
                "limit": "250", "sort": "expiration_date", "order": "asc",
            }
            self._option_rows_cache[rows_key] = self._cached(
                "massive_option_snapshot", {"symbol": symbol, "params": params}, self.option_ttl,
                lambda: self.provider._all_results(f"/v3/snapshot/options/{symbol}", params, max_pages=8),
            )
        rows = self._option_rows_cache[rows_key]
        contracts: list[ScannerContract] = []
        atm_ivs: list[float] = []
        for item in rows:
            details, quote, day, greeks = item.get("details") or {}, item.get("last_quote") or {}, item.get("day") or {}, item.get("greeks") or {}
            strike = self._number(details.get("strike_price")); bid = self._number(quote.get("bid")); ask = self._number(quote.get("ask")); iv = self._number(item.get("implied_volatility"))
            expiration_raw = details.get("expiration_date")
            if not expiration_raw or strike <= 0:
                continue
            expiration = date.fromisoformat(str(expiration_raw)); dte = (expiration - today).days; years = max(dte / 365, 1 / 365)
            if not minimum <= dte <= maximum or not strike_low <= strike <= strike_high:
                continue
            if expiration_raw and strike > 0 and (bid <= 0 or ask < bid):
                fallback = self._fallback_quote(symbol, str(expiration_raw), contract_type, strike)
                if fallback:
                    bid, ask, fallback_volume = fallback
                    if not self._number(day.get("volume")):
                        day = {**day, "volume": fallback_volume}
            if not expiration_raw or min(strike, bid, ask, iv) <= 0 or ask < bid:
                continue
            option_type = "put" if strategy == "put_sell" else "call"
            model_delta, model_gamma, model_theta, model_vega = _option_greeks(metrics.price, strike, years, iv, self.risk_free_rate, option_type)
            delta = self._number(greeks.get("delta"), model_delta)
            gamma = self._number(greeks.get("gamma"), model_gamma)
            theta = self._number(greeks.get("theta"), model_theta)
            vega = self._number(greeks.get("vega"), model_vega)
            greeks_source = "massive" if _has_numeric_greeks(greeks) else "black_scholes"
            midpoint = self._number(quote.get("midpoint"), (bid + ask) / 2); premium = midpoint if strategy in {"put_sell", "covered_call"} else ask
            if abs(strike - metrics.price) / metrics.price <= 0.03:
                atm_ivs.append(iv)
            contracts.append(ScannerContract(
                expiration=expiration, strike=round(strike, 4), bid=round(bid, 4), ask=round(ask, 4), premium=round(premium, 4), delta=round(delta, 4), iv=round(iv, 6),
                open_interest=int(self._number(item.get("open_interest"))), volume=int(self._number(day.get("volume"))), spread_ratio=round((ask - bid) / midpoint, 4), dte=dte,
                breakeven=round(strike - premium if strategy == "put_sell" else metrics.price - premium if strategy == "covered_call" else strike + premium, 4),
                return_on_cash=round(premium / (strike if strategy == "put_sell" else metrics.price) * 100, 3) if strategy in {"put_sell", "covered_call"} else None,
                gamma=round(gamma, 6), theta=round(theta, 6), vega=round(vega, 6), greeks_source=greeks_source,
            ))
        positive = [contract.iv for contract in contracts if contract.iv > 0]
        return contracts, median(atm_ivs) if atm_ivs else median(positive) if positive else None
