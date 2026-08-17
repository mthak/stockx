from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean, median

from .backtest import _fixed_sleeve_portfolio, _normal_cdf, _option_price
from .historical_options import HistoricalOptionBar, HistoricalOptionContract, MassiveHistoricalOptionsSource
from .short_term_scoring import LONG_CALL_TIME_EXITS, horizon_spec


@dataclass(frozen=True)
class ActualOptionTrade:
    strategy: str
    symbol: str
    option_ticker: str
    signal_date: date
    entry_date: date
    exit_date: date
    expiration: date
    strike: float
    entry_price: float
    exit_price: float
    entry_delta: float
    entry_iv: float
    entry_spot: float
    exit_spot: float
    return_percent: float
    exit_reason: str


@dataclass(frozen=True)
class ActualRepriceResult:
    strategy: str
    exit_policy: str
    requested_trades: int
    repriced_trades: int
    coverage_percent: float
    win_rate_percent: float
    average_return_percent: float
    median_return_percent: float
    modeled_portfolio_return_percent: float
    maximum_drawdown_percent: float
    source: str
    warnings: tuple[str, ...]
    trades: tuple[ActualOptionTrade, ...]


def _implied_volatility(price: float, spot: float, strike: float, years: float, rate: float, option_type: str) -> float | None:
    low, high = 0.01, 5.0
    if price <= 0 or spot <= 0 or strike <= 0 or years <= 0:
        return None
    for _ in range(80):
        middle = (low + high) / 2
        modeled = _option_price(spot, strike, years, middle, rate, option_type)
        if modeled > price:
            high = middle
        else:
            low = middle
    result = (low + high) / 2
    return result if 0.01 < result < 5 else None


class MassiveHistoricalRepricer:
    def __init__(self, source: MassiveHistoricalOptionsSource, *, risk_free_rate: float = 0.045, slippage: float = 0.025, cost_per_share: float = 0.013) -> None:
        self.source = source
        self.rate = risk_free_rate
        self.slippage = slippage
        self.cost = cost_per_share

    @staticmethod
    def _bar_on_entry(bars: tuple[HistoricalOptionBar, ...], entry: date) -> HistoricalOptionBar | None:
        eligible = [bar for bar in bars if 0 <= (bar.trading_date - entry).days <= 3]
        return eligible[0] if eligible else None

    def _series(self, raw: dict, target_delta: float, target_dte: int, version: str, volatility_multiplier: float, minimum_dte: int, maximum_dte: int) -> tuple[HistoricalOptionContract, tuple[HistoricalOptionBar, ...], float, float, float, float] | None:
        strategy = raw["strategy"]
        option_type = "put" if strategy == "put_sell" else "call"
        signal = date.fromisoformat(raw["signal_date"])
        entry = date.fromisoformat(raw["entry_date"])
        target_expiration = date.fromisoformat(raw["expiration_date"]) if raw.get("expiration_date") else entry + timedelta(days=target_dte)
        stock_bars = self.source.underlying_daily_bars(raw["symbol"], entry - timedelta(days=40), target_expiration, adjusted=False)
        entry_stock = self._bar_on_entry(stock_bars, entry)
        if entry_stock is None:
            return None
        actual_spot = entry_stock.open
        modeled_spot = float(raw["entry_spot"])
        scale = actual_spot / modeled_spot if modeled_spot > 0 else 1.0
        prior = [bar for bar in stock_bars if bar.trading_date <= entry_stock.trading_date]
        true_ranges = [
            max(bar.high - bar.low, abs(bar.high - prior[index - 1].close), abs(bar.low - prior[index - 1].close))
            for index, bar in enumerate(prior[1:], start=1)
        ]
        atr = sum(true_ranges[-14:]) / min(14, len(true_ranges)) if true_ranges else max(actual_spot * 0.02, 0.01)
        strike_minimum, strike_maximum = (actual_spot * 0.65, actual_spot) if option_type == "put" else (actual_spot * 0.75, actual_spot * 1.25)
        contracts = self.source.contracts(
            raw["symbol"], option_type, signal,
            target_expiration.fromordinal(target_expiration.toordinal() - 7),
            target_expiration.fromordinal(target_expiration.toordinal() + 7),
            strike_minimum, strike_maximum,
        )
        ranked = sorted(contracts, key=lambda contract: (abs((contract.expiration - target_expiration).days), abs(contract.strike - actual_spot) / actual_spot))[:12]
        choices = []
        for contract in ranked:
            bars = self.source.daily_bars(contract, entry, contract.expiration)
            entry_bar = self._bar_on_entry(bars, entry)
            if entry_bar is None:
                continue
            years = max((contract.expiration - entry_bar.trading_date).days / 365, 1 / 365)
            dte = (contract.expiration - entry_bar.trading_date).days
            if not minimum_dte <= dte <= maximum_dte:
                continue
            iv = _implied_volatility(entry_bar.open, actual_spot, contract.strike, years, self.rate, option_type)
            if iv is None:
                continue
            d1 = (math.log(actual_spot / contract.strike) + (self.rate + 0.5 * iv * iv) * years) / (iv * math.sqrt(years))
            delta = _normal_cdf(d1) - (1 if option_type == "put" else 0)
            if version in {"v2", "short_term", "v3"}:
                realized = float(raw.get("implied_volatility") or 0) / volatility_multiplier if volatility_multiplier > 0 else 0
                iv_to_realized = iv / realized if realized > 0 else 0
                if version == "short_term" and strategy == "put_sell":
                    lower_boundary = actual_spot - actual_spot * iv * math.sqrt(dte / 365)
                    if not -0.25 <= delta <= -0.15 or iv_to_realized < 1.10 or contract.strike > lower_boundary + 0.50 * atr:
                        continue
                elif version == "short_term" and strategy == "long_call":
                    if not 0.55 <= delta <= 0.70 or iv_to_realized > 1.10:
                        continue
                elif strategy == "covered_call":
                    upper_boundary = actual_spot + actual_spot * iv * math.sqrt(dte / 365)
                    if not 0.15 <= delta <= 0.30 or iv_to_realized < 1.10 or contract.strike < upper_boundary - 0.50 * atr or contract.strike < actual_spot + 1.50 * atr:
                        continue
                elif strategy == "put_sell":
                    lower_boundary = actual_spot - actual_spot * iv * math.sqrt(dte / 365)
                    if not -0.20 <= delta <= -0.10 or iv_to_realized < 1.15 or contract.strike > lower_boundary + 0.25 * atr:
                        continue
                elif not 0.55 <= delta <= 0.70 or iv_to_realized > 1.10:
                    continue
            choices.append((abs(delta - target_delta), contract, bars, iv, delta))
        if not choices:
            return None
        _, contract, bars, iv, delta = min(choices, key=lambda item: item[0])
        return contract, bars, iv, delta, actual_spot, scale

    def reprice(self, payload: dict, exit_policy: str = "expiry", max_trades: int | None = None) -> ActualRepriceResult:
        if exit_policy not in {"expiry", "managed"}:
            raise ValueError("Exit policy must be expiry or managed")
        raw_trades = list(payload.get("trades") or [])[:max_trades]
        strategy = str(payload["strategy"])
        version = str(payload.get("strategy_version") or "v1")
        horizon = str(payload.get("horizon") or "standard")
        volatility_multiplier = float(payload.get("volatility_multiplier") or 1)
        target_dte = int(payload.get("target_dte") or (31 if strategy == "put_sell" else 60))
        if version in {"short_term", "v3"}:
            minimum_dte, maximum_dte, target_dte = horizon_spec(strategy, horizon)
        elif strategy == "put_sell":
            minimum_dte, maximum_dte = (25, 45)
        else:
            minimum_dte, maximum_dte = (60, 120) if version == "v2" else (45, 90)
        target_delta = 0.22 if strategy == "covered_call" else (-0.15 if strategy == "put_sell" else 0.625) if version == "v2" else (-0.20 if strategy == "put_sell" else 0.625)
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
        trades: list[ActualOptionTrade] = []
        warnings: list[str] = []
        for raw in raw_trades:
            try:
                selected = self._series(raw, target_delta, target_dte, version, volatility_multiplier, minimum_dte, maximum_dte)
                if selected is None:
                    warnings.append(f"{raw['symbol']} {raw['signal_date']}: no liquid historical series")
                    continue
                contract, bars, iv, delta, actual_spot, scale = selected
                entry_bar = self._bar_on_entry(bars, date.fromisoformat(raw["entry_date"]))
                assert entry_bar is not None
                premium = entry_bar.open * (1 - self.slippage if strategy in {"put_sell", "covered_call"} else 1 + self.slippage)
                exit_bar = bars[-1]
                reason = "expiration"
                structural_date = None
                if version == "v2" and strategy == "put_sell" and raw.get("structural_support") is not None:
                    threshold = max(contract.strike, float(raw["structural_support"]) * scale)
                    stock_bars = self.source.underlying_daily_bars(raw["symbol"], entry_bar.trading_date, contract.expiration, adjusted=False)
                    structural_date = next((bar.trading_date for bar in stock_bars if bar.trading_date > entry_bar.trading_date and bar.close < threshold), None)
                if exit_policy == "managed":
                    for bar in bars:
                        if bar.trading_date <= entry_bar.trading_date:
                            continue
                        pnl_fraction = (premium - bar.close) / premium if strategy in {"put_sell", "covered_call"} else (bar.close - premium) / premium
                        remaining = (contract.expiration - bar.trading_date).days
                        structural_break = structural_date is not None and bar.trading_date >= structural_date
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
                exit_price = exit_bar.close * (1 + self.slippage if strategy in {"put_sell", "covered_call"} else 1 - self.slippage)
                stock_path = self.source.underlying_daily_bars(raw["symbol"], entry_bar.trading_date, exit_bar.trading_date, adjusted=False)
                exit_stock = next((bar for bar in reversed(stock_path) if bar.trading_date <= exit_bar.trading_date), None)
                if strategy == "covered_call" and exit_stock is None:
                    warnings.append(f"{raw['symbol']} {raw['signal_date']}: no underlying exit bar")
                    continue
                exit_spot = exit_stock.close if exit_stock is not None else actual_spot
                if strategy == "put_sell":
                    pnl, denominator = premium - exit_price - self.cost, contract.strike
                elif strategy == "covered_call":
                    pnl, denominator = exit_spot - actual_spot + premium - exit_price - self.cost, actual_spot
                else:
                    pnl, denominator = exit_price - premium - self.cost, premium + self.cost
                trades.append(ActualOptionTrade(
                    strategy=strategy, symbol=raw["symbol"], option_ticker=contract.ticker,
                    signal_date=date.fromisoformat(raw["signal_date"]), entry_date=entry_bar.trading_date,
                    exit_date=exit_bar.trading_date, expiration=contract.expiration, strike=contract.strike,
                    entry_price=round(premium, 4), exit_price=round(exit_price, 4),
                    entry_delta=round(delta, 4), entry_iv=round(iv, 4),
                    entry_spot=round(actual_spot, 4), exit_spot=round(exit_spot, 4),
                    return_percent=round(pnl / denominator * 100, 4), exit_reason=reason,
                ))
            except RuntimeError as error:
                warnings.append(f"{raw['symbol']} {raw['signal_date']}: {str(error)[:160]}")
        returns = [trade.return_percent for trade in trades]
        grouped: dict[date, list[ActualOptionTrade]] = {}
        for trade in trades:
            grouped.setdefault(trade.signal_date, []).append(trade)
        cohorts = [
            (min(trade.entry_date for trade in cohort), max(trade.exit_date for trade in cohort), mean(trade.return_percent for trade in cohort) / 100)
            for cohort in grouped.values()
        ]
        equity, drawdown, _ = _fixed_sleeve_portfolio(cohorts)
        return ActualRepriceResult(
            strategy=strategy, exit_policy=exit_policy, requested_trades=len(raw_trades), repriced_trades=len(trades),
            coverage_percent=round(len(trades) / len(raw_trades) * 100, 2) if raw_trades else 0,
            win_rate_percent=round(sum(value > 0 for value in returns) / len(returns) * 100, 2) if returns else 0,
            average_return_percent=round(mean(returns), 4) if returns else 0,
            median_return_percent=round(median(returns), 4) if returns else 0,
            modeled_portfolio_return_percent=round((equity - 1) * 100, 2), maximum_drawdown_percent=round(drawdown * 100, 2),
            source="massive_historical_option_daily_ohlc", warnings=tuple(warnings[:100]), trades=tuple(trades),
        )

    @staticmethod
    def save(result: ActualRepriceResult, output: str | Path) -> Path:
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(result), default=lambda value: value.isoformat() if isinstance(value, (date, datetime)) else str(value), indent=2), encoding="utf-8")
        return path
