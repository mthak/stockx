from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from .iv_history import IVHistoryStats, IVHistoryStore, implied_volatility_from_put
from .providers.massive import MassiveDataProvider


@dataclass(frozen=True)
class BackfillResult:
    symbol: str
    requested_weeks: int
    recorded: int
    skipped: int
    stats: IVHistoryStats


class MassiveIVBackfiller:
    """Reconstruct weekly near-ATM, approximately 30-DTE put IV observations."""

    def __init__(self, provider: MassiveDataProvider, store: IVHistoryStore | None = None, risk_free_rate: float | None = None) -> None:
        self.provider = provider
        self.store = store or IVHistoryStore()
        self.risk_free_rate = risk_free_rate if risk_free_rate is not None else float(os.getenv("RISK_FREE_RATE", "0.045"))
        self.dividend_yield = float(os.getenv("DIVIDEND_YIELD", "0"))

    def _weekly_underlying_bars(self, symbol: str, weeks: int) -> list[tuple[date, float]]:
        end = date.today()
        start = end - timedelta(days=weeks * 7 + 14)
        results = self.provider._all_results(
            f"/v2/aggs/ticker/{symbol}/range/1/day/{start.isoformat()}/{end.isoformat()}",
            {"adjusted": "true", "sort": "asc", "limit": "50000"},
            max_pages=2,
        )
        weekly: dict[tuple[int, int], tuple[date, float]] = {}
        for item in results:
            close = self.provider._number(item.get("c"))
            timestamp_ms = self.provider._number(item.get("t"))
            if close <= 0 or timestamp_ms <= 0:
                continue
            trading_date = datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc).date()
            iso = trading_date.isocalendar()
            weekly[(iso.year, iso.week)] = (trading_date, close)
        return list(weekly.values())[-weeks:]

    def _contracts(self, symbol: str, sample_date: date, spot: float) -> list[dict[str, Any]]:
        minimum_expiry = sample_date + timedelta(days=25)
        maximum_expiry = sample_date + timedelta(days=35)
        results: list[dict[str, Any]] = []
        results.extend(self.provider._all_results(
            "/v3/reference/options/contracts",
            {
                "underlying_ticker": symbol,
                "contract_type": "put",
                "expiration_date.gte": minimum_expiry.isoformat(),
                "expiration_date.lte": maximum_expiry.isoformat(),
                "strike_price.gte": f"{spot * 0.96:.2f}",
                "strike_price.lte": f"{spot * 1.04:.2f}",
                "as_of": sample_date.isoformat(),
                # Status is evaluated at as_of; a contract with 30 DTE was active then.
                "expired": "false",
                "limit": "1000",
                "sort": "expiration_date",
                "order": "asc",
            },
            max_pages=2,
        ))
        return sorted(
            results,
            key=lambda item: (
                abs((date.fromisoformat(str(item["expiration_date"])) - sample_date).days - 30),
                abs(self.provider._number(item.get("strike_price")) - spot),
            ),
        )

    def _option_close(self, ticker: str, sample_date: date) -> float | None:
        safe_ticker = quote(ticker, safe=":")
        payload = self.provider.transport(
            f"/v2/aggs/ticker/{safe_ticker}/range/1/day/{sample_date.isoformat()}/{sample_date.isoformat()}",
            {"adjusted": "true", "sort": "desc", "limit": "10"},
        )
        results = payload.get("results") or []
        if not results:
            return None
        close = self.provider._number(results[0].get("c"))
        return close if close > 0 else None

    def backfill(self, symbol: str, weeks: int = 52) -> BackfillResult:
        symbol = symbol.upper()
        recorded = 0
        skipped = 0
        bars = self._weekly_underlying_bars(symbol, weeks)
        for sample_date, spot in bars:
            if self.store.has_observation(symbol, sample_date):
                continue
            observation_recorded = False
            for contract in self._contracts(symbol, sample_date, spot)[:5]:
                ticker = str(contract.get("ticker") or "")
                strike = self.provider._number(contract.get("strike_price"))
                expiration = date.fromisoformat(str(contract["expiration_date"]))
                if not ticker or strike <= 0:
                    continue
                option_price = self._option_close(ticker, sample_date)
                if option_price is None:
                    continue
                years = max((expiration - sample_date).days / 365, 1 / 365)
                iv = implied_volatility_from_put(option_price, spot, strike, years, self.risk_free_rate, self.dividend_yield)
                if iv is None:
                    continue
                self.store.record(
                    symbol, sample_date, iv, source="massive_backfill", spot=spot, strike=strike,
                    expiration=expiration, option_ticker=ticker, option_price=option_price,
                )
                recorded += 1
                observation_recorded = True
                break
            if not observation_recorded:
                skipped += 1
        stats = self.store.stats(symbol, date.today())
        return BackfillResult(symbol, weeks, recorded, skipped, stats)
