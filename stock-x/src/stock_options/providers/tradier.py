from __future__ import annotations

import json
import math
import os
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ..config import CANDIDATE_DTE, SUPPORTED_SYMBOLS
from ..models import MarketSnapshot, OptionsContract, OptionsSnapshot, PriceBar

JsonTransport = Callable[[str, dict[str, str]], dict[str, Any]]


class TradierDataProvider:
    """Tradier-backed quotes, history, and option chains."""

    def __init__(self, token: str | None = None, base_url: str | None = None, transport: JsonTransport | None = None) -> None:
        self.token = token or os.getenv("TRADIER_TOKEN")
        if not self.token and transport is None:
            raise ValueError("TRADIER_TOKEN is required for the Tradier provider")
        self.base_url = (base_url or os.getenv("TRADIER_BASE_URL") or "https://api.tradier.com/v1").rstrip("/")
        self.transport = transport or self._request

    @staticmethod
    def _as_list(value: Any) -> list[Any]:
        if value is None:
            return []
        return value if isinstance(value, list) else [value]

    def _request(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        request = Request(
            f"{self.base_url}{path}?{urlencode(params)}",
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/json", "User-Agent": "stock-options-engine/0.1"},
        )
        try:
            with urlopen(request, timeout=20) as response:
                return json.load(response)
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"Tradier returned HTTP {error.code}: {detail}") from error
        except URLError as error:
            raise RuntimeError(f"Unable to reach Tradier: {error.reason}") from error

    def get_market_snapshot(self, symbol: str) -> MarketSnapshot:
        symbol = symbol.upper()
        if symbol not in SUPPORTED_SYMBOLS:
            raise ValueError(f"Unsupported symbol: {symbol}")
        quote_payload = self.transport("/markets/quotes", {"symbols": symbol, "greeks": "false"})
        quotes = self._as_list(quote_payload.get("quotes", {}).get("quote"))
        if not quotes:
            raise RuntimeError(f"Tradier returned no quote for {symbol}")
        quote = quotes[0]
        end = date.today()
        start = end - timedelta(days=420)
        history_payload = self.transport("/markets/history", {"symbol": symbol, "interval": "daily", "start": start.isoformat(), "end": end.isoformat()})
        days = self._as_list(history_payload.get("history", {}).get("day"))
        history = tuple(
            PriceBar(
                timestamp=datetime.fromisoformat(str(day["date"])).replace(tzinfo=timezone.utc),
                open=float(day["open"]), high=float(day["high"]), low=float(day["low"]), close=float(day["close"]), volume=int(day.get("volume") or 0),
            )
            for day in days
            if day.get("close") is not None
        )
        if len(history) < 200:
            raise RuntimeError(f"Tradier returned only {len(history)} daily bars for {symbol}; at least 200 are required")
        last_price = float(quote.get("last") or quote.get("close") or history[-1].close)
        trade_epoch_ms = quote.get("trade_date")
        timestamp = datetime.fromtimestamp(float(trade_epoch_ms) / 1000, tz=timezone.utc) if trade_epoch_ms else datetime.now(timezone.utc)
        recent = history[-20:]
        volume_sum = sum(bar.volume for bar in recent)
        vwap = sum(bar.close * bar.volume for bar in recent) / volume_sum if volume_sum else history[-1].close
        return MarketSnapshot(symbol, timestamp, last_price, history, round(vwap, 2), None)

    def get_options_snapshot(self, symbol: str, spot: float) -> OptionsSnapshot:
        today = date.today()
        expiration_payload = self.transport("/markets/options/expirations", {"symbol": symbol, "includeAllRoots": "true", "strikes": "false"})
        expiration_values = self._as_list(expiration_payload.get("expirations", {}).get("date"))
        eligible: list[date] = []
        for raw_date in expiration_values:
            expiration = date.fromisoformat(str(raw_date))
            if CANDIDATE_DTE[0] <= (expiration - today).days <= CANDIDATE_DTE[1]:
                eligible.append(expiration)
        contracts: list[OptionsContract] = []
        call_oi = 0
        put_oi = 0
        atm_ivs: list[float] = []
        for expiration in eligible[:4]:
            chain_payload = self.transport("/markets/options/chains", {"symbol": symbol, "expiration": expiration.isoformat(), "greeks": "true"})
            for raw in self._as_list(chain_payload.get("options", {}).get("option")):
                option_type = str(raw.get("option_type") or raw.get("type") or "").lower()
                open_interest = int(raw.get("open_interest") or 0)
                if option_type == "call":
                    call_oi += open_interest
                    continue
                if option_type != "put":
                    continue
                put_oi += open_interest
                greeks = raw.get("greeks") or {}
                iv = float(greeks.get("mid_iv") or greeks.get("smv_vol") or 0)
                strike = float(raw["strike"])
                if abs(strike - spot) / spot <= 0.03 and iv > 0:
                    atm_ivs.append(iv)
                contracts.append(
                    OptionsContract(
                        expiration=expiration, strike=strike, bid=float(raw.get("bid") or 0), ask=float(raw.get("ask") or 0),
                        volume=int(raw.get("volume") or 0), open_interest=open_interest, iv=iv,
                        delta=float(greeks.get("delta") or 0), gamma=float(greeks.get("gamma") or 0), theta=float(greeks.get("theta") or 0), vega=float(greeks.get("vega") or 0),
                    )
                )
        if not contracts:
            raise RuntimeError(f"Tradier returned no eligible puts for {symbol} in the {CANDIDATE_DTE[0]}-{CANDIDATE_DTE[1]} DTE window")
        positive_ivs = [contract.iv for contract in contracts if contract.iv > 0]
        if not positive_ivs:
            raise RuntimeError(f"Tradier returned no implied-volatility values for {symbol}")
        atm_iv = median(atm_ivs) if atm_ivs else median(positive_ivs)
        expected_move = spot * atm_iv * math.sqrt(31 / 365)
        put_call_ratio = put_oi / call_oi if call_oi else 1.0
        return OptionsSnapshot(None, None, round(put_call_ratio, 3), round(expected_move, 2), tuple(contracts), round(atm_iv, 6))
