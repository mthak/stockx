from __future__ import annotations

import csv
import json
import math
import os
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import NormalDist, mean, median, stdev
from typing import Any, Callable

import pandas as pd

from .scanner_models import ScannerContract, StockScanMetrics
from .scanner_scoring import score_scanner_candidate
from .scanner_yahoo import YahooDailyScanner, load_index_universe
from .v2_scoring import evaluate_v2_candidate
from .short_term_scoring import COVERED_CALL_HORIZONS, HORIZONS, LONG_CALL_HORIZONS, LONG_CALL_TIME_EXITS, evaluate_short_term_candidate, horizon_spec
from .covered_call_v3 import evaluate_covered_call_v3_candidate


@dataclass(frozen=True)
class BacktestTrade:
    strategy: str
    symbol: str
    signal_date: date
    entry_date: date
    exit_date: date
    expiration_date: date
    score: float
    entry_spot: float
    exit_spot: float
    strike: float
    implied_volatility: float
    premium: float
    intrinsic_value: float
    net_pnl_per_share: float
    return_percent: float
    won: bool
    exit_reason: str
    days_held: int
    structural_support: float | None


@dataclass(frozen=True)
class BacktestResult:
    strategy: str
    strategy_version: str
    horizon: str
    universe: str
    source: str
    start_date: date
    end_date: date
    generated_at: datetime
    top_movers: int
    top_candidates: int
    rebalance_sessions: int
    target_dte: int
    volatility_multiplier: float
    covered_call_yield_cap_percent: float | None
    exit_policy: str
    signal_count: int
    trade_count: int
    win_rate_percent: float
    average_trade_return_percent: float
    median_trade_return_percent: float
    modeled_portfolio_return_percent: float
    annualized_return_percent: float
    maximum_drawdown_percent: float
    cohort_sharpe: float | None
    profit_factor: float | None
    benchmark_return_percent: float
    assumptions: tuple[str, ...]
    warnings: tuple[str, ...]
    trades: tuple[BacktestTrade, ...]


def _normal_cdf(value: float) -> float:
    return NormalDist().cdf(value)


def _option_price(spot: float, strike: float, years: float, volatility: float, rate: float, option_type: str) -> float:
    if min(spot, strike, years, volatility) <= 0:
        return 0.0
    root_t = math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * volatility * volatility) * years) / (volatility * root_t)
    d2 = d1 - volatility * root_t
    discount = math.exp(-rate * years)
    if option_type == "call":
        return spot * _normal_cdf(d1) - strike * discount * _normal_cdf(d2)
    return strike * discount * _normal_cdf(-d2) - spot * _normal_cdf(-d1)


def _strike_for_delta(spot: float, years: float, volatility: float, rate: float, delta: float, option_type: str) -> float:
    call_delta = delta if option_type == "call" else delta + 1
    d1 = NormalDist().inv_cdf(min(0.999, max(0.001, call_delta)))
    return spot / math.exp(d1 * volatility * math.sqrt(years) - (rate + 0.5 * volatility * volatility) * years)


def _fixed_sleeve_portfolio(cohorts: list[tuple[date, date, float]]) -> tuple[float, float, list[float]]:
    """Apply equal, non-reinvested sleeves without exceeding initial capital.

    Each tuple is (entry date, exit date, decimal cohort return). The sleeve size
    is the reciprocal of maximum observed cohort concurrency. A depleted account
    cannot be resurrected by later hypothetical signals.
    """
    if not cohorts:
        return 1.0, 0.0, []
    points = sorted({point for entry, exit_date, _ in cohorts for point in (entry, exit_date)})
    maximum_concurrency = max(
        sum(entry <= point <= exit_date for entry, exit_date, _ in cohorts)
        for point in points
    )
    sleeve = 1 / max(maximum_concurrency, 1)
    events: dict[date, list[float]] = {}
    scaled = []
    for _, exit_date, cohort_return in cohorts:
        contribution = cohort_return * sleeve
        events.setdefault(exit_date, []).append(contribution)
        scaled.append(contribution)
    equity = peak = 1.0
    drawdown = 0.0
    for exit_date in sorted(events):
        equity = max(0.0, equity + sum(events[exit_date]))
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
        if equity == 0:
            break
    return equity, drawdown, scaled


class HistoricalOptionsBacktester:
    """Point-in-time stock-signal test with explicitly synthetic option prices.

    Yahoo supplies adjusted historical OHLCV data, while contracts are modeled from
    trailing realized volatility. This is deliberately not presented as historical
    option-chain or executable fill data.
    """

    def __init__(
        self,
        *,
        download: Callable[..., Any] | None = None,
        universe_loader: Callable[[str], dict[str, tuple[str, ...]]] | None = None,
        risk_free_rate: float | None = None,
        slippage_fraction: float = 0.025,
        round_trip_cost_per_share: float = 0.013,
    ) -> None:
        if download is None:
            import yfinance as yf

            download = yf.download
        self.download = download
        self.universe_loader = universe_loader or load_index_universe
        self.risk_free_rate = risk_free_rate if risk_free_rate is not None else float(os.getenv("RISK_FREE_RATE", "0.045"))
        self.slippage_fraction = slippage_fraction
        self.round_trip_cost_per_share = round_trip_cost_per_share

    @staticmethod
    def _clean_frame(frame: pd.DataFrame) -> pd.DataFrame:
        cleaned = frame.copy()
        cleaned.index = pd.to_datetime(cleaned.index).tz_localize(None)
        return cleaned[~cleaned.index.duplicated(keep="last")].sort_index()

    @staticmethod
    def _row_on_or_after(frame: pd.DataFrame, target: date) -> tuple[date, pd.Series] | None:
        eligible = frame.loc[frame.index >= pd.Timestamp(target)]
        if eligible.empty:
            return None
        index = eligible.index[0]
        return index.date(), eligible.iloc[0]

    @staticmethod
    def _serialize(value: object) -> str:
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        raise TypeError(f"Cannot serialize {type(value).__name__}")

    def run(
        self,
        strategy: str,
        *,
        start: date,
        end: date,
        universe: str = "combined",
        top_movers: int = 50,
        top_candidates: int = 10,
        rebalance_sessions: int = 5,
        volatility_multiplier: float | None = None,
        exit_policy: str = "expiry",
        profit_target: float | None = None,
        stop_loss: float | None = None,
        time_exit_dte: int | None = None,
        version: str = "v1",
        horizon: str = "standard",
        covered_call_yield_cap: float = 0.20,
    ) -> BacktestResult:
        if strategy not in {"put_sell", "long_call", "covered_call"}:
            raise ValueError(f"Unsupported strategy: {strategy}")
        if start >= end:
            raise ValueError("Backtest start must be before end")
        if min(top_movers, top_candidates, rebalance_sessions) < 1:
            raise ValueError("Backtest counts must be positive")
        if exit_policy not in {"expiry", "managed"}:
            raise ValueError(f"Unsupported exit policy: {exit_policy}")
        if version not in {"v1", "v2", "v3", "short_term"}:
            raise ValueError(f"Unsupported strategy version: {version}")
        if version in {"short_term", "v3"}:
            valid_horizons = LONG_CALL_HORIZONS if strategy == "long_call" else COVERED_CALL_HORIZONS if strategy == "covered_call" else HORIZONS
            if horizon not in valid_horizons:
                raise ValueError(f"Unsupported short-term {strategy} horizon: {horizon}")
        if version == "v3" and strategy != "covered_call":
            raise ValueError("v3 is available only for covered_call")
        if covered_call_yield_cap <= 0:
            raise ValueError("Covered-call annualized yield cap must be positive")
        if strategy == "covered_call" and version not in {"short_term", "v3"}:
            raise ValueError("covered_call is available only in the short_term or v3 engine")

        if version in {"short_term", "v3"}:
            target_dte = horizon_spec(strategy, horizon)[2]
            target_delta = -0.20 if strategy == "put_sell" else 0.22 if strategy == "covered_call" else 0.625
        else:
            target_dte = (35 if strategy == "put_sell" else 75) if version == "v2" else (31 if strategy == "put_sell" else 60)
            target_delta = (-0.15 if strategy == "put_sell" else 0.625) if version == "v2" else (-0.20 if strategy == "put_sell" else 0.625)
        profit_target = profit_target if profit_target is not None else 0.50
        if stop_loss is None:
            stop_loss = 0.35 if version == "v2" and strategy == "long_call" else 1.00 if strategy == "put_sell" else 0.50
        time_exit_dte = time_exit_dte if time_exit_dte is not None else (
            LONG_CALL_TIME_EXITS[horizon]
            if version == "short_term" and strategy == "long_call"
            else 2 if version in {"short_term", "v3"}
            else 7 if strategy == "put_sell"
            else 21 if version == "v2"
            else 14
        )
        volatility_multiplier = volatility_multiplier if volatility_multiplier is not None else (1.15 if strategy in {"put_sell", "covered_call"} else 1.05)
        if volatility_multiplier <= 0:
            raise ValueError("Volatility multiplier must be positive")
        memberships = self.universe_loader(universe)
        benchmarks = {"sp500": "SPY", "nasdaq100": "QQQ"}
        symbols = sorted(memberships)
        downloads = sorted(set(symbols) | set(benchmarks.values()))
        raw = self.download(
            downloads,
            start=(start - timedelta(days=420)).isoformat(),
            end=(end + timedelta(days=target_dte + 10)).isoformat(),
            interval="1d",
            auto_adjust=True,
            actions=False,
            group_by="ticker",
            threads=True,
            progress=False,
        )
        frames = {
            symbol: self._clean_frame(YahooDailyScanner._frame(raw, symbol, len(downloads)))
            for symbol in downloads
        }
        calendar_frame = frames.get("SPY", pd.DataFrame())
        if calendar_frame.empty:
            raise RuntimeError("SPY history is unavailable; cannot construct a trading calendar")
        signal_dates = [stamp.date() for stamp in calendar_frame.index if start <= stamp.date() <= end - timedelta(days=target_dte + 2)]
        signal_dates = signal_dates[::rebalance_sessions]
        trades: list[BacktestTrade] = []
        cohort_records: list[tuple[date, date, float]] = []
        warnings: list[str] = []

        metric_engine = YahooDailyScanner(
            download=self.download,
            ticker_factory=lambda symbol: None,
            universe_loader=self.universe_loader,
            risk_free_rate=self.risk_free_rate,
        )
        for signal_date in signal_dates:
            benchmark_returns: dict[str, float] = {}
            for name, symbol in benchmarks.items():
                history = frames[symbol].loc[: pd.Timestamp(signal_date)]
                closes = [float(value) for value in history.get("Close", pd.Series(dtype=float)).dropna()]
                benchmark_returns[name] = metric_engine._returns(closes, 20)

            metrics: list[StockScanMetrics] = []
            for symbol in symbols:
                history = frames.get(symbol, pd.DataFrame()).loc[: pd.Timestamp(signal_date)]
                item = metric_engine._metrics(symbol, memberships[symbol], history, benchmark_returns)
                if item is not None and item.average_dollar_volume >= 25_000_000 and item.daily_change > 0:
                    metrics.append(item)
            movers = sorted(metrics, key=lambda item: item.daily_change, reverse=True)[:top_movers]
            scored: list[tuple[float, StockScanMetrics, ScannerContract]] = []
            for item in movers:
                iv = max(0.12, min(1.50, item.realized_volatility * volatility_multiplier))
                years = target_dte / 365
                option_type = "put" if strategy == "put_sell" else "call"
                strike = _strike_for_delta(item.price, years, iv, self.risk_free_rate, target_delta, option_type)
                theoretical = _option_price(item.price, strike, years, iv, self.risk_free_rate, option_type)
                contract = ScannerContract(
                    expiration=signal_date + timedelta(days=target_dte),
                    strike=round(strike, 4),
                    bid=round(theoretical * 0.96, 4),
                    ask=round(theoretical * 1.04, 4),
                    premium=round(theoretical, 4),
                    delta=target_delta,
                    iv=round(iv, 6),
                    open_interest=2000,
                    volume=250,
                    spread_ratio=0.015 if version == "short_term" and strategy == "long_call" else 0.04 if version in {"short_term", "v3"} else 0.08,
                    dte=target_dte,
                    breakeven=round(strike - theoretical if strategy == "put_sell" else item.price - theoretical if strategy == "covered_call" else strike + theoretical, 4),
                    return_on_cash=round(theoretical / (strike if strategy == "put_sell" else item.price) * 100, 3) if strategy in {"put_sell", "covered_call"} else None,
                )
                if version == "v3":
                    evaluation = evaluate_covered_call_v3_candidate(
                        horizon, item, contract, iv_rank=None, iv_percentile=None,
                        iv_history_samples=0, earnings_in_days=None,
                        annualized_yield_cap=covered_call_yield_cap,
                    )
                    if not evaluation.passed:
                        continue
                    candidate = evaluation.candidate
                elif version == "short_term":
                    evaluation = evaluate_short_term_candidate(
                        strategy, horizon, item, contract, iv_rank=None, iv_percentile=None,
                        iv_history_samples=0, earnings_in_days=None,
                    )
                    if not evaluation.passed:
                        continue
                    candidate = evaluation.candidate
                elif version == "v2":
                    setup = metric_engine._setup(history, item) if strategy == "long_call" else None
                    evaluation = evaluate_v2_candidate(
                        strategy, item, contract, iv_rank=None, iv_percentile=None,
                        iv_history_samples=0, earnings_in_days=None, setup=setup,
                        verify_contract_liquidity=False,
                    )
                    if not evaluation.passed:
                        continue
                    candidate = evaluation.candidate
                else:
                    candidate = score_scanner_candidate(
                        strategy,
                        item,
                        contract,
                        iv_rank=None,
                        iv_percentile=None,
                        iv_history_samples=0,
                        earnings_in_days=None,
                    )
                scored.append((candidate.score, item, contract))
            selected = sorted(scored, key=lambda value: value[0], reverse=True)[:top_candidates]
            cohort: list[BacktestTrade] = []
            for score, item, contract in selected:
                frame = frames[item.symbol]
                entry = self._row_on_or_after(frame, signal_date + timedelta(days=1))
                if entry is None:
                    continue
                entry_date, entry_row = entry
                expiration_date = entry_date + timedelta(days=target_dte)
                exit_point = self._row_on_or_after(frame, expiration_date)
                if exit_point is None or exit_point[0] > end:
                    continue
                entry_spot = float(entry_row["Open"])
                remaining_years = target_dte / 365
                option_type = "put" if strategy == "put_sell" else "call"
                theoretical = _option_price(entry_spot, contract.strike, remaining_years, contract.iv, self.risk_free_rate, option_type)
                premium = theoretical * (1 - self.slippage_fraction) if strategy in {"put_sell", "covered_call"} else theoretical * (1 + self.slippage_fraction)
                exit_reason = "expiration"
                selected_exit = exit_point
                selected_value: float | None = None
                if exit_policy == "managed":
                    path = frame.loc[(frame.index > pd.Timestamp(entry_date)) & (frame.index <= pd.Timestamp(expiration_date))]
                    for stamp, row in path.iterrows():
                        path_date = stamp.date()
                        path_spot = float(row["Close"])
                        remaining_days = max(0, (expiration_date - path_date).days)
                        option_value = max(contract.strike - path_spot, 0) if option_type == "put" and remaining_days == 0 else max(path_spot - contract.strike, 0) if option_type == "call" and remaining_days == 0 else _option_price(path_spot, contract.strike, max(remaining_days / 365, 1 / 365), contract.iv, self.risk_free_rate, option_type)
                        pnl_fraction = (premium - option_value) / premium if strategy in {"put_sell", "covered_call"} else (option_value - premium) / premium
                        structural_break = version == "v2" and strategy == "put_sell" and path_spot < max(contract.strike, item.support)
                        reason = "profit_target" if pnl_fraction >= profit_target else "structural_break" if structural_break else "stop_loss" if strategy == "long_call" and pnl_fraction <= -stop_loss else "time_exit" if remaining_days <= time_exit_dte else None
                        if reason:
                            selected_exit = (path_date, row)
                            selected_value = option_value
                            exit_reason = reason
                            break
                exit_date, exit_row = selected_exit
                exit_spot = float(exit_row["Close"])
                intrinsic = max(contract.strike - exit_spot, 0) if strategy == "put_sell" else max(exit_spot - contract.strike, 0)
                if strategy == "put_sell":
                    exit_debit = intrinsic if exit_reason == "expiration" else float(selected_value) * (1 + self.slippage_fraction)
                    pnl = premium - exit_debit - self.round_trip_cost_per_share
                    trade_return = pnl / contract.strike
                elif strategy == "covered_call":
                    if exit_reason == "expiration":
                        stock_exit = min(exit_spot, contract.strike)
                        pnl = stock_exit - entry_spot + premium - self.round_trip_cost_per_share
                    else:
                        option_debit = float(selected_value) * (1 + self.slippage_fraction)
                        pnl = exit_spot - entry_spot + premium - option_debit - self.round_trip_cost_per_share
                    trade_return = pnl / entry_spot
                else:
                    exit_credit = intrinsic if exit_reason == "expiration" else float(selected_value) * (1 - self.slippage_fraction)
                    pnl = exit_credit - premium - self.round_trip_cost_per_share
                    trade_return = pnl / (premium + self.round_trip_cost_per_share)
                cohort.append(BacktestTrade(
                    strategy=strategy,
                    symbol=item.symbol,
                    signal_date=signal_date,
                    entry_date=entry_date,
                    exit_date=exit_date,
                    expiration_date=expiration_date,
                    score=round(score, 2),
                    entry_spot=round(entry_spot, 4),
                    exit_spot=round(exit_spot, 4),
                    strike=contract.strike,
                    implied_volatility=contract.iv,
                    premium=round(premium, 4),
                    intrinsic_value=round(intrinsic, 4),
                    net_pnl_per_share=round(pnl, 4),
                    return_percent=round(trade_return * 100, 4),
                    won=pnl > 0,
                    exit_reason=exit_reason,
                    days_held=(exit_date - entry_date).days,
                    structural_support=item.support,
                ))
            if cohort:
                trades.extend(cohort)
                cohort_records.append((
                    min(trade.entry_date for trade in cohort),
                    max(trade.exit_date for trade in cohort),
                    mean(trade.return_percent for trade in cohort) / 100,
                ))

        trade_returns = [trade.return_percent / 100 for trade in trades]
        # Each cohort receives a fixed fraction of the original risk budget. We
        # deliberately do not compound synthetic option gains into ever-larger
        # positions; doing so makes convex call tails dominate the report.
        equity, max_drawdown, contributions = _fixed_sleeve_portfolio(cohort_records)
        elapsed_years = max((end - start).days / 365.25, 1 / 365.25)
        annualized = equity ** (1 / elapsed_years) - 1 if equity > 0 else -1
        positive = sum(value for value in trade_returns if value > 0)
        negative = abs(sum(value for value in trade_returns if value < 0))
        sharpe = None
        if len(contributions) > 1 and stdev(contributions) > 0:
            sharpe = mean(contributions) / stdev(contributions) * math.sqrt(252 / rebalance_sessions)
        benchmark = calendar_frame.loc[(calendar_frame.index >= pd.Timestamp(start)) & (calendar_frame.index <= pd.Timestamp(end))]
        benchmark_return = float(benchmark["Close"].iloc[-1] / benchmark["Close"].iloc[0] - 1) if len(benchmark) > 1 else 0
        if not trades:
            warnings.append("No completed trades were produced for the requested period.")

        assumptions = (
            f"Strategy gates and scoring use {version}{f' ({horizon})' if version in {'short_term', 'v3'} else ''}.",
            "Signals use only data available at each signal close; entry occurs at the next session open.",
            f"The current constituent list is used for the full period, creating survivorship bias.",
            f"Options are synthetic: {target_delta:.3f} target delta, {target_dte} DTE, Black-Scholes pricing, and trailing 20-day realized volatility times {volatility_multiplier:.2f}.",
            *((f"Covered-call V3 annualized premium-yield score reaches its 10-point cap at {covered_call_yield_cap:.1%}.",) if version == "v3" else ()),
            (
                f"Managed put exits use a {profit_target:.0%} profit target, close below strike/support structural exit, and {time_exit_dte}-DTE time exit; no option-premium stop."
                if exit_policy == "managed" and version == "v2" and strategy == "put_sell"
                else f"Managed exits use a {profit_target:.0%} profit target, {stop_loss:.0%} stop, and {time_exit_dte}-DTE time exit."
                if exit_policy == "managed"
                else "Positions are held to modeled expiration."
            ),
            f"Fills include {self.slippage_fraction:.1%} slippage and ${self.round_trip_cost_per_share * 100:.2f} round-trip cost per contract.",
            "Historical option liquidity, bid/ask quotes, IV rank, earnings dates, early assignment, dividends, taxes, and margin interest are unavailable and excluded.",
            "Portfolio return uses equal non-reinvested sleeves sized from maximum observed cohort overlap; trading stops if modeled equity reaches zero.",
        )
        return BacktestResult(
            strategy=strategy,
            strategy_version=version,
            horizon=horizon,
            universe=universe,
            source="yfinance_adjusted_ohlcv_plus_synthetic_options",
            start_date=start,
            end_date=end,
            generated_at=datetime.now(timezone.utc),
            top_movers=top_movers,
            top_candidates=top_candidates,
            rebalance_sessions=rebalance_sessions,
            target_dte=target_dte,
            volatility_multiplier=round(volatility_multiplier, 4),
            covered_call_yield_cap_percent=round(covered_call_yield_cap * 100, 3) if version == "v3" else None,
            exit_policy=exit_policy,
            signal_count=len(cohort_records),
            trade_count=len(trades),
            win_rate_percent=round(sum(trade.won for trade in trades) / len(trades) * 100, 2) if trades else 0,
            average_trade_return_percent=round(mean(trade.return_percent for trade in trades), 4) if trades else 0,
            median_trade_return_percent=round(median(trade.return_percent for trade in trades), 4) if trades else 0,
            modeled_portfolio_return_percent=round((equity - 1) * 100, 2),
            annualized_return_percent=round(annualized * 100, 2),
            maximum_drawdown_percent=round(max_drawdown * 100, 2),
            cohort_sharpe=round(sharpe, 3) if sharpe is not None else None,
            profit_factor=round(positive / negative, 3) if negative > 0 else None,
            benchmark_return_percent=round(benchmark_return * 100, 2),
            assumptions=assumptions,
            warnings=tuple(warnings),
            trades=tuple(trades),
        )

    def save(self, result: BacktestResult, output_dir: str | Path | None = None) -> tuple[Path, Path]:
        directory = Path(output_dir or os.getenv("BACKTEST_DATA_DIR", "data/backtest"))
        directory.mkdir(parents=True, exist_ok=True)
        iv_label = str(result.volatility_multiplier).replace(".", "p")
        horizon_label = f"_{result.horizon}" if result.strategy_version in {"short_term", "v3"} else ""
        yield_label = f"_yieldcap{str(result.covered_call_yield_cap_percent).replace('.', 'p')}" if result.strategy_version == "v3" else ""
        stem = f"{result.strategy}_{result.strategy_version}{horizon_label}_{result.universe}_{result.start_date}_{result.end_date}_top{result.top_candidates}_{result.exit_policy}_ivx{iv_label}{yield_label}"
        json_path = directory / f"{stem}.json"
        csv_path = directory / f"{stem}.csv"
        json_path.write_text(json.dumps(asdict(result), default=self._serialize, indent=2), encoding="utf-8")
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(asdict(result.trades[0]).keys()) if result.trades else ["strategy", "symbol"])
            writer.writeheader()
            for trade in result.trades:
                writer.writerow({key: self._serialize(value) if isinstance(value, (date, datetime)) else value for key, value in asdict(trade).items()})
        return json_path, csv_path
