from __future__ import annotations

import json
import math
import os
import time
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ..config import CANDIDATE_DTE, SUPPORTED_SYMBOLS
from ..models import MarketSnapshot, OptionsContract, OptionsSnapshot, PriceBar

JsonTransport = Callable[[str, dict[str, str]], dict[str, Any]]


class MassiveDataProvider:
    """Authenticated Massive REST provider for stock aggregates and option snapshots."""

    def __init__(self, api_key: str | None = None, base_url: str | None = None, transport: JsonTransport | None = None, minimum_interval_seconds: float | None = None, rate_limit_retries: int = 0) -> None:
        self.api_key = api_key or os.getenv("MASSIVE_API_KEY") or os.getenv("POLYGON_API_KEY")
        if not self.api_key and transport is None:
            raise ValueError("MASSIVE_API_KEY is required for the Massive provider")
        self.base_url = (base_url or os.getenv("MASSIVE_BASE_URL") or "https://api.massive.com").rstrip("/")
        self.minimum_interval_seconds = minimum_interval_seconds if minimum_interval_seconds is not None else float(os.getenv("MASSIVE_MIN_REQUEST_INTERVAL", "0"))
        self.rate_limit_retries = rate_limit_retries
        self._last_request_at = 0.0
        self.transport = transport or self._request

    def _request(self, path_or_url: str, params: dict[str, str]) -> dict[str, Any]:
        url = path_or_url if path_or_url.startswith("http") else f"{self.base_url}{path_or_url}"
        if params:
            url = f"{url}{'&' if '?' in url else '?'}{urlencode(params)}"
        request = Request(url, headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json", "User-Agent": "stock-options-engine/0.1"})
        for attempt in range(self.rate_limit_retries + 1):
            wait = self.minimum_interval_seconds - (time.monotonic() - self._last_request_at)
            if wait > 0:
                time.sleep(wait)
            try:
                self._last_request_at = time.monotonic()
                with urlopen(request, timeout=25) as response:
                    return json.load(response)
            except HTTPError as error:
                detail = error.read().decode("utf-8", errors="replace")[:400]
                if error.code == 429 and attempt < self.rate_limit_retries:
                    retry_after = float(error.headers.get("Retry-After") or 60)
                    time.sleep(max(retry_after, self.minimum_interval_seconds))
                    continue
                raise RuntimeError(f"Massive returned HTTP {error.code}: {detail}") from error
            except URLError as error:
                raise RuntimeError(f"Unable to reach Massive: {error.reason}") from error
        raise RuntimeError("Massive request retry limit exceeded")

    def _all_results(self, path: str, params: dict[str, str], max_pages: int = 4) -> list[dict[str, Any]]:
        payload = self.transport(path, params)
        results = list(payload.get("results") or [])
        pages = 1
        while payload.get("next_url") and pages < max_pages:
            payload = self.transport(str(payload["next_url"]), {})
            results.extend(payload.get("results") or [])
            pages += 1
        return results

    @staticmethod
    def _number(value: Any, default: float = 0) -> float:
        try:
            result = float(value)
            return result if math.isfinite(result) else default
        except (TypeError, ValueError):
            return default

    def get_market_snapshot(self, symbol: str) -> MarketSnapshot:
        symbol = symbol.upper()
        if symbol not in SUPPORTED_SYMBOLS:
            raise ValueError(f"Unsupported symbol: {symbol}")
        end = date.today()
        start = end - timedelta(days=420)
        aggregates = self._all_results(
            f"/v2/aggs/ticker/{symbol}/range/1/day/{start.isoformat()}/{end.isoformat()}",
            {"adjusted": "true", "sort": "asc", "limit": "50000"},
            max_pages=2,
        )
        bars = tuple(
            PriceBar(
                timestamp=datetime.fromtimestamp(self._number(item.get("t")) / 1000, tz=timezone.utc),
                open=self._number(item.get("o")), high=self._number(item.get("h")), low=self._number(item.get("l")), close=self._number(item.get("c")), volume=int(self._number(item.get("v"))),
            )
            for item in aggregates
            if self._number(item.get("c")) > 0
        )
        if len(bars) < 200:
            raise RuntimeError(f"Massive returned only {len(bars)} daily bars for {symbol}; at least 200 are required")
        try:
            trade_payload = self.transport(f"/v2/last/trade/{symbol}", {})
            trade = trade_payload.get("results") or {}
        except RuntimeError as error:
            if "HTTP 401" not in str(error) and "HTTP 403" not in str(error):
                raise
            trade = {}
        last_price = self._number(trade.get("p"), bars[-1].close)
        trade_ns = self._number(trade.get("t") or trade.get("y"))
        timestamp = datetime.fromtimestamp(trade_ns / 1_000_000_000, tz=timezone.utc) if trade_ns else bars[-1].timestamp
        recent = bars[-20:]
        volume_sum = sum(bar.volume for bar in recent)
        vwap = sum(bar.close * bar.volume for bar in recent) / volume_sum if volume_sum else bars[-1].close
        return MarketSnapshot(symbol, timestamp, round(last_price, 4), bars, round(vwap, 2), None)

    def _option_snapshots(self, symbol: str, spot: float, contract_type: str) -> list[dict[str, Any]]:
        today = date.today()
        minimum = today + timedelta(days=CANDIDATE_DTE[0])
        maximum = today + timedelta(days=CANDIDATE_DTE[1])
        return self._all_results(
            f"/v3/snapshot/options/{symbol}",
            {
                "contract_type": contract_type,
                "expiration_date.gte": minimum.isoformat(),
                "expiration_date.lte": maximum.isoformat(),
                "strike_price.gte": f"{spot * 0.72:.2f}",
                "strike_price.lte": f"{spot * 1.08:.2f}",
                "limit": "250",
                "sort": "expiration_date",
                "order": "asc",
            },
        )

    def get_options_snapshot(self, symbol: str, spot: float) -> OptionsSnapshot:
        puts = self._option_snapshots(symbol, spot, "put")
        calls = self._option_snapshots(symbol, spot, "call")
        contracts: list[OptionsContract] = []
        atm_ivs: list[float] = []
        for item in puts:
            details = item.get("details") or {}
            quote = item.get("last_quote") or {}
            day = item.get("day") or {}
            greeks = item.get("greeks") or {}
            strike = self._number(details.get("strike_price"))
            expiration_raw = details.get("expiration_date")
            if strike <= 0 or not expiration_raw:
                continue
            iv = self._number(item.get("implied_volatility"))
            if abs(strike - spot) / spot <= 0.03 and iv > 0:
                atm_ivs.append(iv)
            contracts.append(OptionsContract(
                expiration=date.fromisoformat(str(expiration_raw)), strike=strike,
                bid=self._number(quote.get("bid")), ask=self._number(quote.get("ask")),
                volume=int(self._number(day.get("volume"))), open_interest=int(self._number(item.get("open_interest"))), iv=iv,
                delta=self._number(greeks.get("delta")), gamma=self._number(greeks.get("gamma")), theta=self._number(greeks.get("theta")), vega=self._number(greeks.get("vega")),
            ))
        if not contracts:
            raise RuntimeError(f"Massive returned no eligible put snapshots for {symbol}")
        positive_ivs = [contract.iv for contract in contracts if contract.iv > 0]
        if not positive_ivs:
            raise RuntimeError(f"Massive returned no implied-volatility values for {symbol}")
        call_oi = sum(int(self._number(item.get("open_interest"))) for item in calls)
        put_oi = sum(contract.open_interest for contract in contracts)
        atm_iv = median(atm_ivs) if atm_ivs else median(positive_ivs)
        expected_move = spot * atm_iv * math.sqrt(31 / 365)
        return OptionsSnapshot(None, None, round(put_oi / call_oi, 3) if call_oi else 1.0, round(expected_move, 2), tuple(contracts), round(atm_iv, 6))
