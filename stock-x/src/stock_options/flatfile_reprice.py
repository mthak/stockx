from __future__ import annotations

import csv
import gzip
import json
import math
import os
import re
import subprocess
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean, median

from .backtest import _fixed_sleeve_portfolio, _normal_cdf
from .historical_options import HistoricalOptionBar, MassiveHistoricalOptionsSource
from .massive_reprice import ActualOptionTrade, ActualRepriceResult, _implied_volatility
from .short_term_scoring import LONG_CALL_TIME_EXITS, horizon_spec

_OPTION = re.compile(r"^O:([A-Z0-9.\-]+)(\d{6})([CP])(\d{8})$")


class MassiveFlatFileStore:
    dataset_prefix = "us_options_opra/day_aggs_v1"

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or os.getenv("MASSIVE_FLATFILE_CACHE_DIR", "data/massive_flatfiles/day_aggs"))
        self.root.mkdir(parents=True, exist_ok=True)
        self.access_key = os.getenv("MASSIVE_S3_ACCESS_KEY") or os.getenv("MASSIVE_S3_ACCESS_KEY_ID")
        self.secret_key = os.getenv("MASSIVE_S3_SECRET_KEY") or os.getenv("MASSIVE_S3_SECRET_ACCESS_KEY")
        self.endpoint = os.getenv("MASSIVE_S3_ENDPOINT", "https://files.massive.com")
        self.bucket = os.getenv("MASSIVE_S3_BUCKET", "flatfiles")
        if not self.access_key or not self.secret_key:
            raise ValueError("Massive S3 credentials are required")
        self._month_days: dict[tuple[int, int], tuple[date, ...]] = {}

    def _environment(self) -> dict[str, str]:
        return {**os.environ, "AWS_ACCESS_KEY_ID": self.access_key, "AWS_SECRET_ACCESS_KEY": self.secret_key, "AWS_EC2_METADATA_DISABLED": "true"}

    @classmethod
    def key(cls, day: date) -> str:
        return f"{cls.dataset_prefix}/{day:%Y/%m}/{day}.csv.gz"

    def download(self, day: date) -> Path:
        output = self.root / f"{day}.csv.gz"
        if output.exists() and output.stat().st_size > 0:
            return output
        temporary = output.with_suffix(".csv.gz.part")
        temporary.unlink(missing_ok=True)
        command = ["aws", "s3api", "get-object", "--bucket", self.bucket, "--key", self.key(day), str(temporary), "--endpoint-url", self.endpoint, "--output", "json"]
        result = subprocess.run(command, env=self._environment(), capture_output=True, text=True)
        if result.returncode:
            temporary.unlink(missing_ok=True)
            raise RuntimeError(f"Massive flat-file download failed for {day}: {result.stderr.strip()[:200]}")
        temporary.replace(output)
        return output

    def cache_status(self) -> dict[str, object]:
        files = sorted(path for path in self.root.glob("*.csv.gz") if path.stat().st_size > 0)
        dates = []
        for path in files:
            try:
                dates.append(date.fromisoformat(path.name.removesuffix(".csv.gz")))
            except ValueError:
                continue
        return {
            "directory": str(self.root.resolve()),
            "files": len(files),
            "bytes": sum(path.stat().st_size for path in files),
            "first_date": min(dates).isoformat() if dates else None,
            "last_date": max(dates).isoformat() if dates else None,
        }

    def available_days(self, start: date, end: date) -> tuple[date, ...]:
        months = []
        cursor = date(start.year, start.month, 1)
        while cursor <= end:
            months.append(cursor)
            cursor = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
        days = set()
        for month in months:
            month_key = (month.year, month.month)
            if month_key in self._month_days:
                days.update(day for day in self._month_days[month_key] if start <= day <= end)
                continue
            prefix = f"{self.dataset_prefix}/{month:%Y/%m}/"
            command = ["aws", "s3api", "list-objects-v2", "--bucket", self.bucket, "--prefix", prefix, "--endpoint-url", self.endpoint, "--output", "json"]
            result = subprocess.run(command, env=self._environment(), capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError(f"Unable to list Massive flat files for {month:%Y-%m}: {result.stderr.strip()[:200]}")
            month_days = set()
            for item in json.loads(result.stdout).get("Contents") or []:
                name = str(item.get("Key") or "").rsplit("/", 1)[-1].removesuffix(".csv.gz")
                try:
                    day = date.fromisoformat(name)
                    month_days.add(day)
                except ValueError:
                    pass
            self._month_days[month_key] = tuple(sorted(month_days))
            days.update(day for day in month_days if start <= day <= end)
        return tuple(sorted(days))

    @staticmethod
    def rows(path: Path):
        with gzip.open(path, "rt", encoding="utf-8", newline="") as handle:
            yield from csv.DictReader(handle)


class MassiveStockFlatFileStore(MassiveFlatFileStore):
    dataset_prefix = "us_stocks_sip/day_aggs_v1"

    def __init__(self, root: str | Path | None = None) -> None:
        super().__init__(root or os.getenv("MASSIVE_STOCK_FLATFILE_CACHE_DIR", "data/massive_flatfiles/stock_day_aggs"))
        self._rows_by_day: dict[date, dict[str, HistoricalOptionBar]] = {}

    def day_bars(self, day: date) -> dict[str, HistoricalOptionBar]:
        cached = self._rows_by_day.get(day)
        if cached is not None:
            return cached
        bars: dict[str, HistoricalOptionBar] = {}
        for row in self.rows(self.download(day)):
            ticker = str(row.get("ticker") or "").upper()
            opening, closing = float(row.get("open") or 0), float(row.get("close") or 0)
            if not ticker or opening <= 0 or closing <= 0:
                continue
            bars[ticker] = HistoricalOptionBar(
                trading_date=day, open=opening, high=float(row.get("high") or 0),
                low=float(row.get("low") or 0), close=closing,
                volume=int(float(row.get("volume") or 0)),
            )
        self._rows_by_day[day] = bars
        return bars

    def symbol_bars(self, symbol: str, start: date, end: date) -> tuple[HistoricalOptionBar, ...]:
        ticker = symbol.upper()
        return tuple(
            bar for day in self.available_days(start, end)
            if (bar := self.day_bars(day).get(ticker)) is not None
        )


def _details(ticker: str) -> tuple[str, date, str, float] | None:
    match = _OPTION.match(ticker)
    if not match:
        return None
    underlying, raw_expiry, flag, raw_strike = match.groups()
    expiration = datetime.strptime(raw_expiry, "%y%m%d").date()
    return underlying, expiration, "call" if flag == "C" else "put", int(raw_strike) / 1000


class MassiveFlatFileRepricer:
    def __init__(self, store: MassiveFlatFileStore, historical_source: MassiveHistoricalOptionsSource | None = None, stock_store: MassiveStockFlatFileStore | None = None, *, rate: float = 0.045, slippage: float = 0.025, cost: float = 0.013) -> None:
        self.store, self.historical_source, self.stock_store = store, historical_source, stock_store
        self.rate, self.slippage, self.cost = rate, slippage, cost

    def _stock_bars(self, symbol: str, start: date, end: date) -> tuple[HistoricalOptionBar, ...]:
        if self.stock_store is not None:
            return self.stock_store.symbol_bars(symbol, start, end)
        if self.historical_source is not None:
            return self.historical_source.underlying_daily_bars(symbol, start, end, adjusted=False)
        return ()

    def _select(self, raw: dict, payload: dict) -> dict | None:
        strategy = raw["strategy"]
        version = str(payload.get("strategy_version") or "v1")
        horizon = str(payload.get("horizon") or "standard")
        option_type = "put" if strategy == "put_sell" else "call"
        target_delta = 0.22 if strategy == "covered_call" else (-0.15 if strategy == "put_sell" else 0.625) if version == "v2" else (-0.20 if strategy == "put_sell" else 0.625)
        entry_date = date.fromisoformat(raw["entry_date"])
        if version in {"short_term", "v3"}:
            minimum_dte, maximum_dte, target_dte = horizon_spec(strategy, horizon)
        elif strategy == "put_sell":
            minimum_dte, maximum_dte, target_dte = (25, 45, 35 if version == "v2" else 31)
        else:
            minimum_dte, maximum_dte, target_dte = (60, 120, 75) if version == "v2" else (45, 90, 60)
        modeled_spot = float(raw["entry_spot"])
        spot = modeled_spot
        scale = 1.0
        atr = max(spot * 0.02, 0.01)
        if self.stock_store is not None or self.historical_source is not None:
            target_expiration = date.fromisoformat(raw["expiration_date"]) if raw.get("expiration_date") else entry_date + timedelta(days=target_dte)
            stock_bars = self._stock_bars(raw["symbol"], entry_date - timedelta(days=40), entry_date + timedelta(days=3))
            entry_stock = next((bar for bar in stock_bars if 0 <= (bar.trading_date - entry_date).days <= 3), None)
            if entry_stock is None:
                return None
            spot = entry_stock.open
            scale = spot / modeled_spot if modeled_spot > 0 else 1.0
            prior = [bar for bar in stock_bars if bar.trading_date <= entry_stock.trading_date]
            true_ranges = [
                max(bar.high - bar.low, abs(bar.high - prior[index - 1].close), abs(bar.low - prior[index - 1].close))
                for index, bar in enumerate(prior[1:], start=1)
            ]
            if true_ranges:
                atr = sum(true_ranges[-14:]) / min(14, len(true_ranges))
        strike_minimum, strike_maximum = (spot * 0.65, spot) if strategy == "put_sell" else (spot * 0.75, spot * 1.25)
        candidates = []
        for row in self.store.rows(self.store.download(entry_date)):
            parsed = _details(str(row.get("ticker") or ""))
            if not parsed:
                continue
            underlying, expiration, kind, strike = parsed
            dte = (expiration - entry_date).days
            if underlying != raw["symbol"] or kind != option_type or not minimum_dte <= dte <= maximum_dte or not strike_minimum <= strike <= strike_maximum:
                continue
            opening = float(row.get("open") or 0)
            volume = int(float(row.get("volume") or 0))
            years = max((expiration - entry_date).days / 365, 1 / 365)
            iv = _implied_volatility(opening, spot, strike, years, self.rate, option_type)
            if opening <= 0 or volume <= 0 or iv is None:
                continue
            d1 = (math.log(spot / strike) + (self.rate + 0.5 * iv * iv) * years) / (iv * math.sqrt(years))
            delta = _normal_cdf(d1) - (1 if option_type == "put" else 0)
            if version in {"v2", "short_term", "v3"}:
                realized = float(raw.get("implied_volatility") or 0) / float(payload.get("volatility_multiplier") or 1)
                iv_to_realized = iv / realized if realized > 0 else 0
                if version == "short_term" and strategy == "put_sell":
                    lower_boundary = spot - spot * iv * math.sqrt(dte / 365)
                    if not -0.25 <= delta <= -0.15 or iv_to_realized < 1.10 or strike > lower_boundary + 0.50 * atr:
                        continue
                elif version == "short_term" and strategy == "long_call":
                    if not 0.55 <= delta <= 0.70 or iv_to_realized > 1.10:
                        continue
                elif strategy == "covered_call":
                    upper_boundary = spot + spot * iv * math.sqrt(dte / 365)
                    if not 0.15 <= delta <= 0.30 or iv_to_realized < 1.10 or strike < upper_boundary - 0.50 * atr or strike < spot + 1.50 * atr:
                        continue
                elif strategy == "put_sell":
                    lower_boundary = spot - spot * iv * math.sqrt(dte / 365)
                    if not -0.20 <= delta <= -0.10 or iv_to_realized < 1.15 or strike > lower_boundary + 0.25 * atr:
                        continue
                elif not 0.55 <= delta <= 0.70 or iv_to_realized > 1.10:
                    continue
            candidates.append((abs(delta - target_delta) + abs(dte - target_dte) / 100, -volume, row["ticker"], expiration, strike, opening, iv, delta))
        if not candidates:
            return None
        _, _, ticker, expiration, strike, opening, iv, delta = min(candidates)
        return {"raw": raw, "ticker": ticker, "expiration": expiration, "strike": strike, "opening": opening, "iv": iv, "delta": delta, "scale": scale, "spot": spot}

    def reprice(self, payload: dict, exit_policy: str, max_trades: int | None = None, target_matches: int | None = None) -> ActualRepriceResult:
        if target_matches is not None and target_matches < 1:
            raise ValueError("Target matches must be positive")
        requested = list(payload.get("trades") or [])[:max_trades]
        selected = []
        warnings = []
        processed = 0
        for raw in requested:
            processed += 1
            try:
                item = self._select(raw, payload)
                if item is None:
                    warnings.append(f"{raw['symbol']} {raw['signal_date']}: no matching historical contract")
                else:
                    selected.append(item)
                    if target_matches is not None and len(selected) >= target_matches:
                        break
            except RuntimeError as error:
                warnings.append(f"{raw['symbol']} {raw['signal_date']}: {str(error)[:160]}")
        requested = requested[:processed]
        bars: dict[str, list[dict]] = {item["ticker"]: [] for item in selected}
        if selected:
            wanted = set(bars)
            wanted_days = set()
            for item in selected:
                entry = date.fromisoformat(item["raw"]["entry_date"])
                available = self.store.available_days(entry, item["expiration"])
                if exit_policy == "expiry":
                    wanted_days.add(entry)
                    if available:
                        wanted_days.add(available[-1])
                else:
                    wanted_days.update(available)
            for day in sorted(wanted_days):
                for row in self.store.rows(self.store.download(day)):
                    ticker = str(row.get("ticker") or "")
                    if ticker in wanted:
                        bars[ticker].append({"date": day, "open": float(row.get("open") or 0), "close": float(row.get("close") or 0)})
        strategy = str(payload["strategy"])
        version = str(payload.get("strategy_version") or "v1")
        horizon = str(payload.get("horizon") or "standard")
        target = 0.50
        stop = 0.35 if version in {"v2", "short_term"} and strategy == "long_call" else 1.00 if strategy == "put_sell" else 0.50
        time_dte = (
            LONG_CALL_TIME_EXITS[horizon]
            if version == "short_term" and strategy == "long_call"
            else 2 if version in {"short_term", "v3"}
            else 7 if strategy == "put_sell"
            else 21 if version == "v2"
            else 14
        )
        trades = []
        for item in selected:
            path = bars[item["ticker"]]
            if not path:
                warnings.append(f"{item['raw']['symbol']} {item['raw']['signal_date']}: selected contract has no historical exit path")
                continue
            premium = item["opening"] * (1 - self.slippage if strategy in {"put_sell", "covered_call"} else 1 + self.slippage)
            exit_bar, reason = path[-1], "expiration"
            structural_date = None
            if version == "v2" and strategy == "put_sell" and (self.stock_store is not None or self.historical_source is not None) and item["raw"].get("structural_support") is not None:
                entry = date.fromisoformat(item["raw"]["entry_date"])
                threshold = max(item["strike"], float(item["raw"]["structural_support"]) * item["scale"])
                stock_bars = self._stock_bars(item["raw"]["symbol"], entry, item["expiration"])
                structural_date = next((bar.trading_date for bar in stock_bars if bar.trading_date > entry and bar.close < threshold), None)
            if exit_policy == "managed":
                for bar in path[1:]:
                    pnl_fraction = (premium - bar["close"]) / premium if strategy in {"put_sell", "covered_call"} else (bar["close"] - premium) / premium
                    remaining = (item["expiration"] - bar["date"]).days
                    structural_break = structural_date is not None and bar["date"] >= structural_date
                    detected = (
                        "profit_target" if pnl_fraction >= target
                        else "structural_break" if version == "v2" and strategy == "put_sell" and structural_break
                        else "stop_loss" if strategy == "long_call" and pnl_fraction <= -stop
                        else "time_exit" if remaining <= time_dte
                        else None
                    )
                    if detected:
                        exit_bar, reason = bar, detected
                        break
            exit_price = exit_bar["close"] * (1 + self.slippage if strategy in {"put_sell", "covered_call"} else 1 - self.slippage)
            raw = item["raw"]
            exit_spot = item["spot"]
            if strategy == "covered_call":
                if self.stock_store is None and self.historical_source is None:
                    warnings.append(f"{raw['symbol']} {raw['signal_date']}: underlying source required for covered-call P&L")
                    continue
                stock_path = self._stock_bars(raw["symbol"], date.fromisoformat(raw["entry_date"]), exit_bar["date"])
                exit_stock = next((bar for bar in reversed(stock_path) if bar.trading_date <= exit_bar["date"]), None)
                if exit_stock is None:
                    warnings.append(f"{raw['symbol']} {raw['signal_date']}: no underlying exit bar")
                    continue
                exit_spot = exit_stock.close
            if strategy == "put_sell":
                pnl, denominator = premium - exit_price - self.cost, item["strike"]
            elif strategy == "covered_call":
                pnl, denominator = exit_spot - item["spot"] + premium - exit_price - self.cost, item["spot"]
            else:
                pnl, denominator = exit_price - premium - self.cost, premium + self.cost
            trades.append(ActualOptionTrade(strategy, raw["symbol"], item["ticker"], date.fromisoformat(raw["signal_date"]), date.fromisoformat(raw["entry_date"]), exit_bar["date"], item["expiration"], item["strike"], round(premium, 4), round(exit_price, 4), round(item["delta"], 4), round(item["iv"], 4), round(item["spot"], 4), round(exit_spot, 4), round(pnl / denominator * 100, 4), reason))
        returns = [trade.return_percent for trade in trades]
        grouped: dict[date, list[ActualOptionTrade]] = {}
        for trade in trades:
            grouped.setdefault(trade.signal_date, []).append(trade)
        cohorts = [
            (min(trade.entry_date for trade in cohort), max(trade.exit_date for trade in cohort), mean(trade.return_percent for trade in cohort) / 100)
            for cohort in grouped.values()
        ]
        equity, drawdown, _ = _fixed_sleeve_portfolio(cohorts)
        return ActualRepriceResult(strategy, exit_policy, len(requested), len(trades), round(len(trades) / len(requested) * 100, 2) if requested else 0, round(sum(value > 0 for value in returns) / len(returns) * 100, 2) if returns else 0, round(mean(returns), 4) if returns else 0, round(median(returns), 4) if returns else 0, round((equity - 1) * 100, 2), round(drawdown * 100, 2), "massive_options_day_aggregate_flat_files", tuple(warnings[:100]), tuple(trades))
