from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import quote

from .providers.massive import MassiveDataProvider


@dataclass(frozen=True)
class HistoricalOptionContract:
    ticker: str
    underlying: str
    contract_type: str
    strike: float
    expiration: date


@dataclass(frozen=True)
class HistoricalOptionBar:
    trading_date: date
    open: float
    high: float
    low: float
    close: float
    volume: int


class MassiveHistoricalOptionsSource:
    """Cached point-in-time contract metadata and historical option OHLC bars."""

    def __init__(self, provider: MassiveDataProvider, cache_dir: str | Path = "data/historical_options") -> None:
        self.provider = provider
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def contracts(
        self,
        symbol: str,
        contract_type: str,
        as_of: date,
        expiration_start: date,
        expiration_end: date,
        strike_minimum: float,
        strike_maximum: float,
    ) -> tuple[HistoricalOptionContract, ...]:
        cache = self.cache_dir / f"contracts_{symbol.upper()}_{contract_type}_{as_of}_{expiration_start}_{expiration_end}_{strike_minimum:.2f}_{strike_maximum:.2f}.json"
        if cache.exists():
            rows = json.loads(cache.read_text(encoding="utf-8"))
        else:
            rows = self.provider._all_results("/v3/reference/options/contracts", {
            "underlying_ticker": symbol.upper(), "contract_type": contract_type,
            "expiration_date.gte": expiration_start.isoformat(), "expiration_date.lte": expiration_end.isoformat(),
            "strike_price.gte": f"{strike_minimum:.2f}", "strike_price.lte": f"{strike_maximum:.2f}",
            "as_of": as_of.isoformat(), "expired": "false", "limit": "1000",
            "sort": "expiration_date", "order": "asc",
            }, max_pages=4)
            cache.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        return tuple(HistoricalOptionContract(
            ticker=str(row["ticker"]), underlying=symbol.upper(), contract_type=str(row["contract_type"]),
            strike=float(row["strike_price"]), expiration=date.fromisoformat(str(row["expiration_date"])),
        ) for row in rows if row.get("ticker") and row.get("strike_price") and row.get("expiration_date"))

    def daily_bars(self, contract: HistoricalOptionContract, start: date, end: date) -> tuple[HistoricalOptionBar, ...]:
        cache = self.cache_dir / f"{contract.ticker.replace(':', '_')}_{start}_{end}.json"
        if cache.exists():
            rows = json.loads(cache.read_text(encoding="utf-8"))
        else:
            safe_ticker = quote(contract.ticker, safe=":")
            rows = self.provider._all_results(
                f"/v2/aggs/ticker/{safe_ticker}/range/1/day/{start}/{end}",
                {"adjusted": "true", "sort": "asc", "limit": "50000"}, max_pages=2,
            )
            cache.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        bars = []
        for row in rows:
            timestamp = float(row.get("t") or 0)
            if timestamp <= 0:
                continue
            bars.append(HistoricalOptionBar(
                trading_date=datetime.fromtimestamp(timestamp / 1000, tz=timezone.utc).date(),
                open=float(row.get("o") or 0), high=float(row.get("h") or 0),
                low=float(row.get("l") or 0), close=float(row.get("c") or 0),
                volume=int(float(row.get("v") or 0)),
            ))
        return tuple(bar for bar in bars if bar.open > 0 and bar.close > 0)

    def underlying_daily_bars(self, symbol: str, start: date, end: date, *, adjusted: bool = False) -> tuple[HistoricalOptionBar, ...]:
        adjustment = "adjusted" if adjusted else "raw"
        cache = self.cache_dir / f"stock_{adjustment}_{symbol.upper()}_{start}_{end}.json"
        if cache.exists():
            rows = json.loads(cache.read_text(encoding="utf-8"))
        else:
            rows = self.provider._all_results(
                f"/v2/aggs/ticker/{quote(symbol.upper(), safe='')}/range/1/day/{start}/{end}",
                {"adjusted": "true" if adjusted else "false", "sort": "asc", "limit": "50000"}, max_pages=2,
            )
            cache.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        bars = []
        for row in rows:
            timestamp = float(row.get("t") or 0)
            if timestamp <= 0:
                continue
            bars.append(HistoricalOptionBar(
                trading_date=datetime.fromtimestamp(timestamp / 1000, tz=timezone.utc).date(),
                open=float(row.get("o") or 0), high=float(row.get("h") or 0),
                low=float(row.get("l") or 0), close=float(row.get("c") or 0),
                volume=int(float(row.get("v") or 0)),
            ))
        return tuple(bar for bar in bars if bar.open > 0 and bar.close > 0)
