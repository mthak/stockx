from __future__ import annotations

import json
import math
import os
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timezone
from io import StringIO
from pathlib import Path
from statistics import median
from typing import Any, Callable
from urllib.request import Request, urlopen

import pandas as pd

from .indicators import ema, rsi
from .iv_history import IVHistoryStore
from .providers.yahoo import _normal_cdf
from .scanner_models import OptionSetupMetrics, PreparedScannerMarket, ScannerContract, ScannerResult, StockScanMetrics
from .scanner_scoring import rank_scanner_candidates, score_scanner_candidate
from .v2_scoring import evaluate_v2_candidate, rank_v2_candidates
from .short_term_scoring import COVERED_CALL_HORIZONS, HORIZONS, LONG_CALL_HORIZONS, evaluate_short_term_candidate, horizon_spec, rank_short_term_candidates
from .covered_call_v3 import evaluate_covered_call_v3_candidate

UniverseLoader = Callable[[str], dict[str, tuple[str, ...]]]

_SP500_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
_NASDAQ100_URL = "https://api.nasdaq.com/api/quote/list-type/nasdaq100"


def load_index_universe(selection: str = "combined", cache_path: str | Path | None = None) -> dict[str, tuple[str, ...]]:
    cache = Path(cache_path or os.getenv("SCANNER_UNIVERSE_CACHE", "data/scanner/universe.json"))
    cache.parent.mkdir(parents=True, exist_ok=True)
    memberships: dict[str, set[str]] = {}
    failures: list[str] = []
    requested = ("sp500", "nasdaq100") if selection == "combined" else (selection,)
    if any(universe not in {"sp500", "nasdaq100"} for universe in requested):
        raise ValueError(f"Unsupported universe: {selection}")
    cached: dict[str, list[str]] = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    for universe in requested:
        try:
            if universe == "sp500":
                request = Request(_SP500_URL, headers={"User-Agent": "stock-options-engine/0.1"})
                with urlopen(request, timeout=25) as response:
                    tables = pd.read_html(StringIO(response.read().decode("utf-8", errors="replace")))
                matching = next(table for table in tables if "Symbol" in table.columns)
                symbols = matching["Symbol"].dropna().astype(str)
            else:
                request = Request(_NASDAQ100_URL, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json, text/plain, */*", "Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"})
                with urlopen(request, timeout=25) as response:
                    payload = json.load(response)
                rows = payload.get("data", {}).get("data", {}).get("rows", [])
                symbols = [str(row.get("symbol") or "") for row in rows]
            loaded = 0
            for raw in symbols:
                symbol = raw.strip().replace(".", "-")
                if symbol and len(symbol) <= 8:
                    memberships.setdefault(symbol, set()).add(universe)
                    loaded += 1
            if loaded < (450 if universe == "sp500" else 90):
                raise RuntimeError(f"only {loaded} constituents returned")
        except Exception as error:
            failures.append(f"{universe}: {error}")
            for symbol, values in cached.items():
                if universe in values:
                    memberships.setdefault(symbol, set()).add(universe)
    missing = [universe for universe in requested if not any(universe in values for values in memberships.values())]
    if missing:
        raise RuntimeError(f"Unable to load index universe: {'; '.join(failures)}")
    serializable = {symbol: sorted(values) for symbol, values in memberships.items()}
    cache.write_text(json.dumps(serializable, indent=2), encoding="utf-8")
    return {symbol: tuple(sorted(values)) for symbol, values in memberships.items() if any(value in requested for value in values)}


def _call_delta(spot: float, strike: float, years: float, iv: float, rate: float) -> float:
    if min(spot, strike, years, iv) <= 0:
        return 0
    d1 = (math.log(spot / strike) + (rate + 0.5 * iv * iv) * years) / (iv * math.sqrt(years))
    return _normal_cdf(d1)


def _option_greeks(spot: float, strike: float, years: float, iv: float, rate: float, option_type: str) -> tuple[float, float, float, float]:
    """Black-Scholes delta, gamma, daily theta, and vega per volatility point."""
    if min(spot, strike, years, iv) <= 0:
        return 0.0, 0.0, 0.0, 0.0
    root_time = math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * iv * iv) * years) / (iv * root_time)
    d2 = d1 - iv * root_time
    density = math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi)
    discount = math.exp(-rate * years)
    gamma = density / (spot * iv * root_time)
    vega = spot * density * root_time / 100
    if option_type == "call":
        delta = _normal_cdf(d1)
        annual_theta = -(spot * density * iv) / (2 * root_time) - rate * strike * discount * _normal_cdf(d2)
    else:
        delta = _normal_cdf(d1) - 1
        annual_theta = -(spot * density * iv) / (2 * root_time) + rate * strike * discount * _normal_cdf(-d2)
    return delta, gamma, annual_theta / 365, vega


def _put_delta(spot: float, strike: float, years: float, iv: float, rate: float) -> float:
    return _call_delta(spot, strike, years, iv, rate) - 1


class YahooDailyScanner:
    def __init__(
        self,
        *,
        download: Callable[..., Any] | None = None,
        ticker_factory: Callable[[str], Any] | None = None,
        universe_loader: UniverseLoader | None = None,
        iv_store: IVHistoryStore | None = None,
        risk_free_rate: float | None = None,
        source_prefix: str = "yfinance",
    ) -> None:
        if download is None or ticker_factory is None:
            import yfinance as yf

            download = download or yf.download
            ticker_factory = ticker_factory or yf.Ticker
        self.download = download
        self.ticker_factory = ticker_factory
        self.universe_loader = universe_loader or load_index_universe
        self.iv_store = iv_store or IVHistoryStore()
        self.risk_free_rate = risk_free_rate if risk_free_rate is not None else float(os.getenv("RISK_FREE_RATE", "0.045"))
        self.source_prefix = source_prefix
        self._ticker_cache: dict[str, Any] = {}
        self._option_chain_cache: dict[tuple[int, str], Any] = {}
        self._earnings_cache: dict[tuple[int, date], int | None] = {}
        self._dividend_cache: dict[tuple[int, date], tuple[int | None, float | None]] = {}

    def prepare_market(self, universe: str = "combined", top_movers: int = 50) -> PreparedScannerMarket:
        memberships = self.universe_loader(universe)
        symbols = sorted(memberships)
        # Fetch a wider preliminary pool once; strategy-specific discovery trims it below.
        frames, market_date, benchmark_returns = self._load_market_frames(memberships, top_movers + 25)
        metrics = tuple(
            item
            for symbol in symbols
            if (item := self._metrics(symbol, memberships[symbol], frames.get(symbol, pd.DataFrame()), benchmark_returns)) is not None
        )
        return PreparedScannerMarket(
            universe=universe,
            memberships=memberships,
            frames=frames,
            market_date=market_date,
            metrics=metrics,
        )

    @staticmethod
    def _discovery_score(strategy: str, item: StockScanMetrics) -> float:
        support_distance = max(0.0, (item.price - item.support) / item.price)
        resistance_distance = max(0.0, (item.resistance - item.price) / item.price)
        bollinger = item.bollinger_position or 0.0
        if strategy == "put_sell":
            trend = 1.0 if item.price >= item.ema200 else -1.0
            controlled_move = max(0.0, 0.04 - abs(item.daily_change - 0.01))
            rsi_quality = max(0.0, 1.0 - abs(item.rsi - 55.0) / 30.0)
            return trend * 0.20 + controlled_move * 8 + rsi_quality * 0.15 - support_distance * 3 - item.gap_percent * 2
        if strategy == "long_call":
            ema_alignment = float(item.price > item.ema20 > item.ema50)
            return item.daily_change * 5 + item.return_5d * 2 + item.relative_strength_20d + max(0.0, bollinger) * 0.04 + ema_alignment * 0.10
        if strategy == "covered_call":
            rsi_peak = max(0.0, 1.0 - abs(item.rsi - 65.0) / 25.0)
            return item.daily_change * 2 + max(0.0, bollinger) * 0.12 + rsi_peak * 0.12 - resistance_distance * 2 - item.gap_percent
        raise ValueError(f"Unsupported scanner strategy: {strategy}")

    def discover(self, strategy: str, prepared: PreparedScannerMarket, limit: int = 50) -> tuple[StockScanMetrics, ...]:
        if strategy not in {"put_sell", "long_call", "covered_call"}:
            raise ValueError(f"Unsupported scanner strategy: {strategy}")
        liquid = [
            item for item in prepared.metrics
            if item.average_dollar_volume >= 25_000_000
            and item.daily_change >= (-0.01 if strategy == "put_sell" else 0.0)
        ]
        return tuple(sorted(liquid, key=lambda item: (self._discovery_score(strategy, item), item.average_dollar_volume), reverse=True)[:limit])

    def _ticker(self, symbol: str) -> Any:
        if symbol not in self._ticker_cache:
            self._ticker_cache[symbol] = self.ticker_factory(symbol)
        return self._ticker_cache[symbol]

    def _load_market_frames(
        self, memberships: dict[str, tuple[str, ...]], top_movers: int
    ) -> tuple[dict[str, pd.DataFrame], date, dict[str, float]]:
        symbols = sorted(memberships)
        benchmarks = {"sp500": "SPY", "nasdaq100": "QQQ"}
        downloads = sorted(set(symbols) | set(benchmarks.values()))
        raw = self.download(downloads, period="1y", interval="1d", auto_adjust=False, actions=False, group_by="ticker", threads=True, progress=False)
        market_date = max((pd.Timestamp(index).date() for index in raw.index), default=date.today())
        benchmark_returns: dict[str, float] = {}
        for name, symbol in benchmarks.items():
            frame = self._frame(raw, symbol, len(downloads))
            closes = [float(value) for value in frame["Close"].dropna()] if "Close" in frame else []
            benchmark_returns[name] = self._returns(closes, 20)
        return {symbol: self._frame(raw, symbol, len(downloads)) for symbol in symbols}, market_date, benchmark_returns

    @staticmethod
    def _frame(raw: pd.DataFrame, symbol: str, symbol_count: int) -> pd.DataFrame:
        if isinstance(raw.columns, pd.MultiIndex):
            if symbol in raw.columns.get_level_values(0):
                return raw[symbol].dropna(how="all")
            if symbol in raw.columns.get_level_values(1):
                return raw.xs(symbol, axis=1, level=1).dropna(how="all")
        return raw.dropna(how="all") if symbol_count == 1 else pd.DataFrame()

    @staticmethod
    def _returns(closes: list[float], periods: int) -> float:
        return closes[-1] / closes[-periods - 1] - 1 if len(closes) > periods else 0

    @staticmethod
    def _number(value: Any, default: float = 0) -> float:
        try:
            result = float(value)
            return result if math.isfinite(result) else default
        except (TypeError, ValueError):
            return default

    def _metrics(self, symbol: str, memberships: tuple[str, ...], frame: pd.DataFrame, benchmark_returns: dict[str, float]) -> StockScanMetrics | None:
        required = {"Open", "High", "Low", "Close", "Volume"}
        if len(frame) < 205 or not required.issubset(frame.columns):
            return None
        valid = frame[list(required)].dropna().tail(260)
        if len(valid) < 205:
            return None
        opens = [float(value) for value in valid["Open"]]
        highs = [float(value) for value in valid["High"]]
        lows = [float(value) for value in valid["Low"]]
        closes = [float(value) for value in valid["Close"]]
        volumes = [float(value) for value in valid["Volume"]]
        price = closes[-1]
        if price < 10:
            return None
        trs = [
            max(highs[index] - lows[index], abs(highs[index] - closes[index - 1]), abs(lows[index] - closes[index - 1]))
            for index in range(1, len(closes))
        ]
        atr = sum(trs[-14:]) / min(14, len(trs))
        log_returns = [math.log(closes[index] / closes[index - 1]) for index in range(1, len(closes)) if closes[index - 1] > 0]
        recent_logs = log_returns[-20:]
        mean_log = sum(recent_logs) / len(recent_logs)
        variance = sum((value - mean_log) ** 2 for value in recent_logs) / max(1, len(recent_logs) - 1)
        realized = math.sqrt(variance) * math.sqrt(252)
        return_20d = self._returns(closes, 20)
        benchmark = max((benchmark_returns.get(value, 0) for value in memberships), default=0)
        avg_dollar_volume = sum(closes[-20 + index] * volumes[-20 + index] for index in range(20)) / 20
        bollinger_window = closes[-20:]
        bollinger_mid = sum(bollinger_window) / len(bollinger_window)
        bollinger_variance = sum((value - bollinger_mid) ** 2 for value in bollinger_window) / len(bollinger_window)
        bollinger_width = 2 * math.sqrt(bollinger_variance)
        return StockScanMetrics(
            symbol=symbol,
            universes=memberships,
            price=round(price, 4),
            daily_change=round(closes[-1] / closes[-2] - 1, 6),
            return_5d=round(self._returns(closes, 5), 6),
            return_20d=round(return_20d, 6),
            relative_strength_20d=round(return_20d - benchmark, 6),
            rsi=round(rsi(closes), 2),
            ema20=round(ema(closes, 20), 4),
            ema50=round(ema(closes, 50), 4),
            ema200=round(ema(closes, 200), 4),
            support=round(min(lows[-20:]), 4),
            resistance=round(max(highs[-20:]), 4),
            atr_percent=round(atr / price, 6),
            realized_volatility=round(realized, 6),
            average_dollar_volume=round(avg_dollar_volume, 2),
            gap_percent=round(abs(opens[-1] / closes[-2] - 1), 6),
            bollinger_position=round((price - bollinger_mid) / bollinger_width, 4) if bollinger_width > 0 else None,
        )

    @staticmethod
    def _earnings_in_days(ticker: Any, today: date) -> int | None:
        try:
            calendar = ticker.calendar
            raw = calendar.get("Earnings Date") if isinstance(calendar, dict) else None
            value = raw[0] if isinstance(raw, (list, tuple)) and raw else raw
            if value is None:
                return None
            timestamp = pd.Timestamp(value)
            return (timestamp.date() - today).days
        except Exception:
            return None

    @staticmethod
    def _dividend_info(ticker: Any, today: date, maximum_days: int = 50) -> tuple[int | None, float | None]:
        try:
            calendar = ticker.calendar
            if not isinstance(calendar, dict):
                return None, None
            raw_date = calendar.get("Ex-Dividend Date") or calendar.get("Ex-Dividend")
            raw_amount = calendar.get("Dividend Rate") or calendar.get("Dividend Amount")
            if raw_date is None:
                return None, None
            value = raw_date[0] if isinstance(raw_date, (list, tuple)) and raw_date else raw_date
            days = (pd.Timestamp(value).date() - today).days
            return (days, YahooDailyScanner._number(raw_amount) or None) if 0 <= days <= maximum_days else (None, None)
        except Exception:
            return None, None

    def _contracts(self, ticker: Any, metrics: StockScanMetrics, strategy: str, today: date, *, version: str = "v1", horizon: str = "standard") -> tuple[list[ScannerContract], float | None]:
        if version in {"short_term", "v3"}:
            minimum, maximum, target = horizon_spec(strategy, horizon)
        elif strategy == "put_sell":
            minimum, maximum, target = 25, 45, 31
        elif version == "v2":
            minimum, maximum, target = 60, 120, 75
        else:
            minimum, maximum, target = 45, 90, 60
        expirations = []
        for value in ticker.options:
            expiration = date.fromisoformat(str(value))
            dte = (expiration - today).days
            if minimum <= dte <= maximum:
                expirations.append(expiration)
        expirations.sort(key=lambda expiration: abs((expiration - today).days - target))
        contracts: list[ScannerContract] = []
        atm_ivs: list[float] = []
        for expiration in expirations[:3]:
            chain_key = (id(ticker), expiration.isoformat())
            if chain_key not in self._option_chain_cache:
                self._option_chain_cache[chain_key] = ticker.option_chain(expiration.isoformat())
            chain = self._option_chain_cache[chain_key]
            frame = chain.puts if strategy == "put_sell" else chain.calls
            years = max((expiration - today).days / 365, 1 / 365)
            for row in frame.itertuples(index=False):
                strike = self._number(getattr(row, "strike", 0))
                bid = self._number(getattr(row, "bid", 0))
                ask = self._number(getattr(row, "ask", 0))
                iv = self._number(getattr(row, "impliedVolatility", 0))
                open_interest = int(self._number(getattr(row, "openInterest", 0)))
                volume = int(self._number(getattr(row, "volume", 0)))
                midpoint = (bid + ask) / 2
                if min(strike, bid, ask, iv, midpoint) <= 0 or ask < bid:
                    continue
                if strategy == "put_sell" and not metrics.price * 0.72 <= strike <= metrics.price:
                    continue
                if strategy == "long_call" and not metrics.price * 0.92 <= strike <= metrics.price * 1.15:
                    continue
                if strategy == "covered_call" and not metrics.price <= strike <= metrics.price * 1.25:
                    continue
                if abs(strike - metrics.price) / metrics.price <= 0.03:
                    atm_ivs.append(iv)
                delta, gamma, theta, vega = _option_greeks(metrics.price, strike, years, iv, self.risk_free_rate, "put" if strategy == "put_sell" else "call")
                premium = midpoint if strategy in {"put_sell", "covered_call"} else ask
                spread_ratio = (ask - bid) / midpoint
                contracts.append(ScannerContract(
                    expiration=expiration,
                    strike=round(strike, 4),
                    bid=round(bid, 4),
                    ask=round(ask, 4),
                    premium=round(premium, 4),
                    delta=round(delta, 4),
                    iv=round(iv, 6),
                    open_interest=open_interest,
                    volume=volume,
                    spread_ratio=round(spread_ratio, 4),
                    dte=(expiration - today).days,
                    breakeven=round(strike - premium if strategy == "put_sell" else metrics.price - premium if strategy == "covered_call" else strike + premium, 4),
                    return_on_cash=round(premium / (strike if strategy == "put_sell" else metrics.price) * 100, 3) if strategy in {"put_sell", "covered_call"} else None,
                    gamma=round(gamma, 6), theta=round(theta, 6), vega=round(vega, 6), greeks_source="black_scholes",
                ))
        positive = [contract.iv for contract in contracts if contract.iv > 0]
        return contracts, median(atm_ivs) if atm_ivs else median(positive) if positive else None

    @staticmethod
    def _contract_sort_key(contract: ScannerContract, metrics: StockScanMetrics, strategy: str) -> tuple[float, float, float]:
        if strategy == "put_sell":
            support_penalty = max(0, contract.strike - metrics.support) / metrics.price
            return (abs(abs(contract.delta) - 0.20) + support_penalty * 3 + contract.spread_ratio, -contract.open_interest, -contract.premium)
        return (abs(contract.delta - 0.625) + contract.spread_ratio + abs(contract.dte - 60) / 200, -contract.open_interest, contract.premium)

    @staticmethod
    def _setup(frame: pd.DataFrame, metrics: StockScanMetrics, sessions: int = 3) -> OptionSetupMetrics | None:
        required = {"High", "Low", "Close", "Volume"}
        valid = frame.dropna(subset=list(required)) if required.issubset(frame.columns) else pd.DataFrame()
        if len(valid) < 22 or not 2 <= sessions <= 5:
            return None
        prior = valid.iloc[-sessions - 1:-1]
        current = valid.iloc[-1]
        prior_high = float(prior["High"].max())
        prior_low = float(prior["Low"].min())
        current_close = float(current["Close"])
        average_volume = float(valid.iloc[-21:-1]["Volume"].mean())
        atr_dollars = max(metrics.price * metrics.atr_percent, 0.01)
        return OptionSetupMetrics(
            consolidation_sessions=sessions,
            consolidation_range_atr=round((prior_high - prior_low) / atr_dollars, 4),
            breakout=current_close > prior_high,
            breakout_percent=round(max(0.0, current_close / prior_high - 1), 6),
            relative_volume=round(float(current["Volume"]) / average_volume, 4) if average_volume > 0 else 0,
        )

    def scan(self, strategy: str, universe: str = "combined", top_movers: int = 50, candidate_limit: int = 25, *, version: str = "v1", horizon: str = "standard", covered_call_yield_cap: float = 0.25, prepared: PreparedScannerMarket | None = None, discovery: tuple[StockScanMetrics, ...] | None = None) -> ScannerResult:
        if strategy not in {"put_sell", "long_call", "covered_call"}:
            raise ValueError(f"Unsupported scanner strategy: {strategy}")
        if version not in {"v1", "v2", "v3", "short_term"}:
            raise ValueError(f"Unsupported scanner version: {version}")
        if version in {"short_term", "v3"}:
            valid_horizons = LONG_CALL_HORIZONS if strategy == "long_call" else COVERED_CALL_HORIZONS if strategy == "covered_call" else HORIZONS
            if horizon not in valid_horizons:
                raise ValueError(f"Unsupported short-term {strategy} horizon: {horizon}")
        if version == "v3" and strategy != "covered_call":
            raise ValueError("v3 is available only for covered_call")
        if strategy == "covered_call" and version not in {"short_term", "v3"}:
            raise ValueError("covered_call is available only with --version short_term or v3")
        prepared = prepared or self.prepare_market(universe, top_movers)
        if prepared.universe != universe:
            raise ValueError(f"Prepared market is for {prepared.universe}, not {universe}")
        symbols = sorted(prepared.memberships)
        frames = prepared.frames
        movers = discovery if discovery is not None else self.discover(strategy, prepared, top_movers)
        today = prepared.market_date
        candidates = []
        near_misses = []
        failures: list[str] = []
        gate_rejections: Counter[str] = Counter()
        evaluated_symbols = 0
        for item in movers:
            try:
                ticker = self._ticker(item.symbol)
                contracts, atm_iv = self._contracts(ticker, item, strategy, today, version=version, horizon=horizon)
                if not contracts or atm_iv is None:
                    continue
                evaluated_symbols += 1
                self.iv_store.record(item.symbol, today, atm_iv, source="scanner_live_chain")
                stats = self.iv_store.stats(item.symbol, today)
                earnings_key = (id(ticker), today)
                if earnings_key not in self._earnings_cache:
                    self._earnings_cache[earnings_key] = self._earnings_in_days(ticker, today)
                earnings = self._earnings_cache[earnings_key]
                dividend_key = (id(ticker), today)
                if strategy == "covered_call" and dividend_key not in self._dividend_cache:
                    self._dividend_cache[dividend_key] = self._dividend_info(ticker, today)
                ex_dividend, dividend_amount = self._dividend_cache.get(dividend_key, (None, None)) if strategy == "covered_call" else (None, None)
                if version == "v3":
                    evaluations = [
                        evaluate_covered_call_v3_candidate(
                            horizon, item, contract, iv_rank=stats.rank,
                            iv_percentile=stats.percentile, iv_history_samples=stats.samples,
                            earnings_in_days=earnings,
                            ex_dividend_in_days=ex_dividend, dividend_amount=dividend_amount,
                            annualized_yield_cap=covered_call_yield_cap,
                        )
                        for contract in contracts
                    ]
                    for evaluation in evaluations:
                        gate_rejections.update(evaluation.candidate.gate_failures)
                    passed = [evaluation.candidate for evaluation in evaluations if evaluation.passed]
                    if passed:
                        candidates.append(max(passed, key=lambda candidate: candidate.score))
                    elif evaluations:
                        near_misses.append(min(
                            (evaluation.candidate for evaluation in evaluations),
                            key=lambda candidate: (
                                len(candidate.gate_failures), -candidate.score,
                                candidate.contract.spread_ratio, -candidate.contract.open_interest,
                            ),
                        ))
                elif version == "short_term":
                    evaluations = [
                        evaluate_short_term_candidate(
                            strategy, horizon, item, contract, iv_rank=stats.rank,
                            iv_percentile=stats.percentile, iv_history_samples=stats.samples,
                            earnings_in_days=earnings,
                            ex_dividend_in_days=ex_dividend, dividend_amount=dividend_amount,
                        )
                        for contract in contracts
                    ]
                    for evaluation in evaluations:
                        gate_rejections.update(evaluation.candidate.gate_failures)
                    passed = [evaluation.candidate for evaluation in evaluations if evaluation.passed]
                    if passed:
                        candidates.append(max(passed, key=lambda candidate: candidate.score))
                    elif evaluations:
                        near_misses.append(min(
                            (evaluation.candidate for evaluation in evaluations),
                            key=lambda candidate: (
                                len(candidate.gate_failures), -candidate.score,
                                candidate.contract.spread_ratio, -candidate.contract.open_interest,
                            ),
                        ))
                elif version == "v2":
                    setup = self._setup(frames[item.symbol], item) if strategy == "long_call" else None
                    evaluations = [
                        evaluate_v2_candidate(
                            strategy, item, contract, iv_rank=stats.rank, iv_percentile=stats.percentile,
                            iv_history_samples=stats.samples, earnings_in_days=earnings, setup=setup,
                        )
                        for contract in contracts
                    ]
                    for evaluation in evaluations:
                        gate_rejections.update(evaluation.candidate.gate_failures)
                    passed = [evaluation.candidate for evaluation in evaluations if evaluation.passed]
                    if passed:
                        candidates.append(max(passed, key=lambda candidate: candidate.score))
                    elif evaluations:
                        near_misses.append(min(
                            (evaluation.candidate for evaluation in evaluations),
                            key=lambda candidate: (
                                len(candidate.gate_failures), -candidate.score,
                                candidate.contract.spread_ratio, -candidate.contract.open_interest,
                            ),
                        ))
                else:
                    eligible = [
                        contract for contract in contracts
                        if contract.open_interest >= 100
                        and contract.spread_ratio <= (0.20 if strategy == "put_sell" else 0.15)
                        and ((-0.30 <= contract.delta <= -0.10) if strategy == "put_sell" else (0.50 <= contract.delta <= 0.75))
                    ]
                    if not eligible:
                        continue
                    selected = min(eligible, key=lambda contract: self._contract_sort_key(contract, item, strategy))
                    candidates.append(score_scanner_candidate(
                        strategy, item, selected, iv_rank=stats.rank, iv_percentile=stats.percentile,
                        iv_history_samples=stats.samples, earnings_in_days=earnings,
                    ))
            except Exception as error:
                failures.append(f"{item.symbol}: {str(error)[:120]}")
        ranked = rank_short_term_candidates(candidates, candidate_limit) if version in {"short_term", "v3"} else rank_v2_candidates(candidates, candidate_limit) if version == "v2" else rank_scanner_candidates(candidates, candidate_limit)
        watchlist = tuple(
            replace(candidate, rank=index + 1)
            for index, candidate in enumerate(sorted(
                near_misses,
                key=lambda candidate: (
                    len(candidate.gate_failures), -candidate.score,
                    candidate.contract.spread_ratio, -candidate.contract.open_interest,
                ),
            )[:candidate_limit])
        )
        return ScannerResult(
            strategy=strategy,
            universe=universe,
            source=f"{self.source_prefix}_{version}_{horizon}" if version in {"short_term", "v3"} else f"{self.source_prefix}_{version}",
            generated_at=datetime.now(timezone.utc),
            market_date=prepared.market_date,
            universe_size=len(symbols),
            discovery_count=len(movers),
            evaluated_count=evaluated_symbols,
            movers=tuple(movers),
            candidates=ranked,
            warnings=tuple(failures[:20]),
            gate_rejections=dict(gate_rejections.most_common()),
            watchlist=watchlist,
        )
